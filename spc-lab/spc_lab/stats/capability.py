"""过程能力分析（正态模型，可选 Box-Cox 变换）。

组内标准差（用于 Cp、Cpk）：
  - 单值数据：平均移动极差 MR̄/d₂(2)（默认）或移动极差中位数/0.954；
  - 有子组：合并标准差 Sp/c₄(d)（默认，d = Σ(nᵢ−1)+1）、平均极差 R̄/d₂ 或平均标准差 S̄/c₄。
整体标准差（用于 Pp、Ppk）：样本标准差 s。
这些是正态能力分析的常用默认设置（Montgomery《统计质量控制导论》第 8 章）。
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ._util import StatsError, clean, r
from .constants import c4, d2  # noqa: F401（d2、c4 也从这里导出，兼容旧的导入路径）
from .dist import chi2_ppf, norm_cdf, norm_pdf, norm_ppf, norm_sf
from .normality import anderson_darling

D2_MEDIAN_MR = 0.954  # 移动极差（跨度 2）中位数的无偏常数


# ------------------------------------------------------------------ 子组与组内标准差
def split_subgroups(x: np.ndarray, groups: Optional[Sequence] = None, size: Optional[int] = None) -> List[np.ndarray]:
    """按子组标签（按首次出现的顺序）或固定大小把数据分成子组；缺失值在分组后去掉。"""
    x = np.asarray(x, dtype=float)
    if groups is not None:
        if len(groups) != len(x):
            raise StatsError("子组列与数据列长度不同")
        out: "OrderedDict[Any, list]" = OrderedDict()
        for v, g in zip(x, groups):
            if isinstance(g, float) and not math.isfinite(g):
                continue
            if g == "":
                continue
            out.setdefault(g, []).append(v)
        subs = [np.array(v) for v in out.values()]
    elif size and size > 1:
        subs = [x[i:i + size] for i in range(0, len(x), size)]
    else:
        subs = [x]
    return [s[np.isfinite(s)] for s in subs if np.isfinite(s).any()]


def _singleton_labels(x: np.ndarray, groups: Optional[Sequence] = None, size: Optional[int] = None) -> List[Any]:
    """只有 1 个有效值的子组的标签（按子组标签分组时为标签，按固定大小分组时为子组序号，从 1 数）。"""
    x = np.asarray(x, dtype=float)
    cnt: "OrderedDict[Any, int]" = OrderedDict()
    if groups is not None and len(groups) == len(x):
        for v, g in zip(x, groups):
            if (isinstance(g, float) and not math.isfinite(g)) or g == "":
                continue
            cnt[g] = cnt.get(g, 0) + (1 if math.isfinite(v) else 0)
    elif size and size > 1:
        for i in range(0, len(x), size):
            cnt[i // size + 1] = int(np.isfinite(x[i:i + size]).sum())
    return [k for k, c in cnt.items() if c == 1]


def sigma_within(x: np.ndarray, subgroups: Optional[List[np.ndarray]] = None, method: str = "auto") -> Dict[str, Any]:
    """返回 {sigma, method, label}。subgroups 为 None 或全部大小为 1 时按单值数据处理。"""
    if not subgroups or max(len(s) for s in subgroups) <= 1:
        x = x[np.isfinite(x)]
        mr = np.abs(np.diff(x))
        if mr.size == 0:
            raise StatsError("数据太少，无法估计组内标准差")
        if method == "median_mr":
            return {"sigma": float(np.median(mr)) / D2_MEDIAN_MR, "method": method,
                    "label": "移动极差中位数 / 0.954"}
        return {"sigma": float(mr.mean()) / d2(2), "method": "mr", "label": "平均移动极差 MR̄ / 1.128"}
    subs = [s for s in subgroups if len(s) >= 2]
    if not subs:
        raise StatsError("每个子组至少要有 2 个值")
    if method in ("auto", "pooled"):
        dfs = sum(len(s) - 1 for s in subs)
        sp = math.sqrt(sum(float(np.sum((s - s.mean()) ** 2)) for s in subs) / dfs)
        return {"sigma": sp / c4(dfs + 1), "method": "pooled", "label": "合并标准差 Sp / c₄"}
    if method in ("rbar", "sbar"):   # 与控制图页共用：不等子组按无偏加权公式（见 sigma.py）
        from .sigma import sigma_rbar, sigma_sbar
        sig = sigma_rbar(subs) if method == "rbar" else sigma_sbar(subs)
        return {"sigma": sig, "method": method, "label": "平均极差 R̄ / d₂" if method == "rbar" else "平均标准差 S̄ / c₄"}
    raise StatsError("组内标准差方法须为 pooled、rbar、sbar、mr 或 median_mr")


# ------------------------------------------------------------------ Box-Cox
def boxcox(x: np.ndarray, lam: float) -> np.ndarray:
    """Box-Cox 变换 (x^λ − 1)/λ（λ = 0 时为 ln x），对所有 λ 都是单调递增的。"""
    x = np.asarray(x, dtype=float)
    if abs(lam) < 1e-12:
        return np.log(x)
    return (np.power(x, lam) - 1.0) / lam


def boxcox_loglik(x: np.ndarray, lam: float) -> float:
    y = boxcox(x, lam)
    return -0.5 * x.size * math.log(float(np.var(y))) + (lam - 1.0) * float(np.sum(np.log(x)))


def boxcox_lambda(x: np.ndarray, lo: float = -5.0, hi: float = 5.0) -> Dict[str, Any]:
    """用最大似然估计 λ（先在网格上找，再用黄金分割细化），并给出 95% 置信区间。"""
    x = clean(x, min_n=3)
    if np.any(x <= 0):
        raise StatsError("Box-Cox 变换要求数据全部为正数")
    grid = np.linspace(lo, hi, 1001)
    ll = np.array([boxcox_loglik(x, g) for g in grid])
    k = int(np.argmax(ll))
    a, b = grid[max(k - 1, 0)], grid[min(k + 1, grid.size - 1)]
    gr = (math.sqrt(5) - 1) / 2
    c, d = b - gr * (b - a), a + gr * (b - a)
    for _ in range(80):
        if boxcox_loglik(x, c) > boxcox_loglik(x, d):
            b = d
        else:
            a = c
        c, d = b - gr * (b - a), a + gr * (b - a)
    lam = (a + b) / 2
    best = boxcox_loglik(x, lam)
    cut = best - 0.5 * float(chi2_ppf(0.95, 1))
    inside = grid[ll >= cut]
    return {"lambda": float(lam), "ci": [float(inside.min()), float(inside.max())] if inside.size else None,
            "rounded": round(lam * 2) / 2}


# ------------------------------------------------------------------ 能力指数
def _johnson_tail_guard(jf: Dict[str, Any], x: np.ndarray, lsl: Optional[float], usl: Optional[float]):
    """Johnson 变换选中了有界的一族（SB，或 SL 的有界一侧），而规格限落在样本的极端尾部以外时，
    有界端点（从样本分位数估出）会让尾部 ppm 被严重低估甚至为 0（复核：gamma(2)、n = 200、USL = 9，
    20 次里 12 次选 SB，ppm 估计 / 真实的 10% 分位数为 0.01）。这时改用该侧无界、正态性检验仍可接受的最好候选。
    返回 (拟合, 说明)。"""
    n = x.size
    sup = jf.get("support") or [None, None]
    hi_q, lo_q = float(np.quantile(x, 1 - 2.0 / n)), float(np.quantile(x, 2.0 / n))
    need_up = usl is not None and sup[1] is not None and usl > hi_q
    need_lo = lsl is not None and sup[0] is not None and lsl < lo_q
    if not (need_up or need_lo):
        return jf, None
    side = "both" if need_up and need_lo else ("up" if need_up else "lo")
    alt = (jf.get("alternatives") or {}).get(side)
    where = "规格上限" if side == "up" else "规格下限" if side == "lo" else "规格限"
    if alt is None or alt["p"] < min(jf.get("p_select", 0.10), jf["p"]):
        return jf, (f"选中的 Johnson {jf['family']} 分布在{where}一侧有界（端点从样本估出），而{where}落在样本的极端尾部以外，"
                    "尾部 ppm 很可能被低估；没有正态性检验可以接受的无界候选，请改用非正态分布拟合，并把 ppm 当作下限看待。")
    new = dict(alt, ok=bool(alt["p"] >= jf.get("p_select", 0.10)), p_select=jf.get("p_select", 0.10),
               n_candidates=jf.get("n_candidates"), original=jf.get("original"), alternatives=jf.get("alternatives"),
               switched_from={"family": jf["family"], "p": jf["p"], "support": sup})
    return new, (f"正态性检验最好的是 Johnson {jf['family']}（AD p = {jf['p']:.3g}），但它在{where}一侧有界，端点是从样本估出的，"
                 f"{where}又落在样本的极端尾部以外，用它估尾部会严重低估 ppm。已改用该侧无界的 Johnson {alt['family']}"
                 f"（AD p = {alt['p']:.3g}）。尾部 ppm 仍是外推，样本少时不确定性很大。")


def _indices(mean: float, sigma: float, lsl: Optional[float], usl: Optional[float]) -> Dict[str, Optional[float]]:
    lower = (mean - lsl) / (3 * sigma) if lsl is not None else None
    upper = (usl - mean) / (3 * sigma) if usl is not None else None
    both = (usl - lsl) / (6 * sigma) if lsl is not None and usl is not None else None
    vals = [v for v in (lower, upper) if v is not None]
    k = min(vals) if vals else None          # 两侧都无法估计时（Johnson 有界端点以外）没有 k
    return {"both": both, "lower": lower, "upper": upper, "k": k}


def _ppm(mean: float, sigma: float, lsl: Optional[float], usl: Optional[float]) -> Dict[str, float]:
    below = float(norm_cdf((lsl - mean) / sigma)) * 1e6 if lsl is not None else 0.0
    above = float(norm_sf((usl - mean) / sigma)) * 1e6 if usl is not None else 0.0
    return {"below": below, "above": above, "total": below + above}


def _ppm_out(pp: Dict[str, float], unest: Dict[str, bool]) -> Dict[str, Any]:
    """无法估计的一侧（规格限在 Johnson 有界端点之外）给 None，不写 0；总数也随之为 None。"""
    out = {k: r(v) for k, v in pp.items()}
    for side in ("below", "above"):
        if unest.get(side):
            out[side] = None
            out["total"] = None
    if any(unest.values()):
        out["unestimable"] = [s for s in ("below", "above") if unest.get(s)]
    return out


def _histogram(x: np.ndarray, mean: float, sw: float, so: float, lsl, usl) -> Dict[str, Any]:
    lo = min([x.min()] + [v for v in (lsl, usl) if v is not None])
    hi = max([x.max()] + [v for v in (lsl, usl) if v is not None])
    bins = int(min(40, max(6, math.ceil(math.log2(x.size) + 1) * 1.5)))
    edges = np.linspace(x.min(), x.max(), bins + 1) if x.max() > x.min() else np.array([x.min() - .5, x.min() + .5])
    counts, edges = np.histogram(x, bins=edges)
    width = edges[1] - edges[0]
    span = hi - lo if hi > lo else 1.0
    grid = np.linspace(lo - 0.08 * span, hi + 0.08 * span, 121)
    scale = x.size * width  # 把密度换成与直方图同一尺度的频数
    return {"edges": [r(v) for v in edges], "counts": counts.tolist(), "grid": [r(v) for v in grid],
            "within": [r(v, 5) for v in norm_pdf((grid - mean) / sw) / sw * scale],
            "overall": [r(v, 5) for v in norm_pdf((grid - mean) / so) / so * scale]}


def _binom_tail(k: int, n: int, p: float) -> float:
    """P(X ≥ k)，X ~ 二项(n, p)。"""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    lp, lq = math.log(p), math.log1p(-p)
    tot = 0.0
    for i in range(k):
        tot += math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq)
    return float(max(0.0, 1.0 - tot))


def stability_check(subs: List[np.ndarray], sw: float, single: bool) -> Dict[str, Any]:
    """能力分析前的简易稳定性检查（数据按给定顺序）：
    一阶自相关（|r₁| ≥ 0.3 且超过 2/√n 视为明显）；单值图（单值数据）或 X̄ 图（有子组时）超出 3σ 控制限的点数，
    超限点数在在控时出现的概率（二项尾概率，单点概率 0.0027）低于 0.05 视为不稳定。σ 用能力分析的组内 σ。"""
    seq = np.concatenate([s[np.isfinite(s)] for s in subs]) if subs else np.array([])
    out: Dict[str, Any] = {"lag1": None, "lag1_notable": False}
    if seq.size >= 10:
        d = seq - seq.mean()
        den = float(np.sum(d * d))
        if den > 0:
            r1 = float(np.sum(d[1:] * d[:-1]) / den)
            out["lag1"] = r(r1, 4)
            out["lag1_notable"] = bool(abs(r1) >= 0.3 and abs(r1) > 2 / math.sqrt(seq.size))
    if single:
        pts, center = seq, float(seq.mean()) if seq.size else 0.0
        width = 3 * sw * np.ones(seq.size)
        chart = "I"
    else:
        ok = [s[np.isfinite(s)] for s in subs]
        ok = [s for s in ok if s.size]
        pts = np.array([s.mean() for s in ok])
        center = float(np.concatenate(ok).mean()) if ok else 0.0
        width = np.array([3 * sw / math.sqrt(s.size) for s in ok])
        chart = "Xbar"
    k = int(np.sum(np.abs(pts - center) > width)) if pts.size else 0
    m = int(pts.size)
    tail = _binom_tail(k, m, 0.0027) if m else 1.0
    out.update({"chart": chart, "n_points": m, "n_beyond": k, "expected_beyond": r(m * 0.0027, 3),
                "p_excess": r(tail, 4), "beyond_notable": bool(k > 0 and tail < 0.05)})
    out["unstable"] = bool(out["lag1_notable"] or out["beyond_notable"])
    return out


def capability(x, lsl: Optional[float] = None, usl: Optional[float] = None, target: Optional[float] = None,
               groups: Optional[Sequence] = None, size: Optional[int] = None, within: str = "auto",
               transform: str = "none", lam: Optional[float] = None, conf: float = 0.95,
               ci_bound: str = "two") -> Dict[str, Any]:
    """过程能力分析。transform = none / boxcox / johnson；boxcox 时 lam 为 None 表示用最大似然估计值。
    ci_bound = two（双侧置信区间）或 lower（单侧置信下限）。"""
    raw = np.asarray(x, dtype=float)
    if lsl is None and usl is None:
        raise StatsError("请至少给出规格下限或上限")
    if lsl is not None and usl is not None and not lsl < usl:
        raise StatsError("规格下限须小于上限")
    if not 0.5 < conf < 1:
        raise StatsError("置信水平须在 0.5 和 1 之间")
    notes: List[str] = []
    out: Dict[str, Any] = {"spec": {"lsl": lsl, "usl": usl, "target": target}}
    data = raw
    t_lsl, t_usl, t_target = lsl, usl, target
    if transform == "boxcox":
        pos = raw[np.isfinite(raw)]
        bc = boxcox_lambda(pos)
        use = bc["lambda"] if lam is None else float(lam)
        for name, v in (("规格下限", lsl), ("规格上限", usl), ("目标值", target)):
            if v is not None and v <= 0:
                raise StatsError(f"Box-Cox 变换要求{name}为正数")
        data = np.where(np.isfinite(raw), boxcox(np.where(raw > 0, raw, 1.0), use), np.nan)
        t_lsl = float(boxcox(lsl, use)) if lsl is not None else None
        t_usl = float(boxcox(usl, use)) if usl is not None else None
        t_target = float(boxcox(target, use)) if target is not None else None
        out["boxcox"] = {"lambda_mle": r(bc["lambda"]), "lambda_ci": [r(v, 4) for v in bc["ci"]] if bc["ci"] else None,
                         "lambda_rounded": bc["rounded"], "lambda_used": r(use),
                         "spec_transformed": {"lsl": r(t_lsl), "usl": r(t_usl), "target": r(t_target)}}
        notes.append(f"已对数据和规格限做 Box-Cox 变换（λ = {use:.3g}），下面的指数都是在变换后的尺度上算的。")
    elif transform == "johnson":   # 第 3 轮：Johnson 变换（Chou 等 1998，见 johnson.py）
        from .johnson import johnson_fit, johnson_summary, johnson_transform, transform_value
        fin = raw[np.isfinite(raw)]
        jf = johnson_fit(fin)
        jf, switch_note = _johnson_tail_guard(jf, fin, lsl, usl)
        if switch_note:
            notes.append(switch_note)
        data = np.where(np.isfinite(raw), johnson_transform(np.where(np.isfinite(raw), raw, 0.0), jf), np.nan)
        t_lsl, t_usl, t_target = (transform_value(v, jf) for v in (lsl, usl, target))
        unest = {"below": t_lsl is not None and t_lsl == -math.inf, "above": t_usl is not None and t_usl == math.inf}
        for nm, v in (("规格下限", t_lsl), ("规格上限", t_usl)):
            if v is not None and math.isinf(v):
                # 端点是从样本估出的：不能据此说该侧不合格品率为 0（以前写"为 0，指数按无穷大"，只给一侧规格时还直接报错）
                notes.append(f"{nm}在拟合的 Johnson {jf['family']} 分布的有界端点之外。这个端点是从样本估出的，"
                             "不说明真实过程在那以外没有不合格品：该侧的尾部（ppm、指数）无法估计，结果里不给出，"
                             "建议改用非正态分布拟合或增加数据。")
        t_lsl = None if t_lsl is not None and t_lsl == -math.inf else t_lsl
        t_usl = None if t_usl is not None and t_usl == math.inf else t_usl
        if t_target is not None and not math.isfinite(t_target):
            t_target = None
        if any(v is not None and not math.isfinite(v) for v in (t_lsl, t_usl)):
            raise StatsError("规格限的 Johnson 变换值无法计算，无法计算能力指数")
        if t_lsl is None and t_usl is None:
            out["johnson_tail_unestimable"] = True
        out["johnson"] = dict(johnson_summary(jf), spec_transformed={"lsl": r(t_lsl), "usl": r(t_usl), "target": r(t_target)})
        notes.append(f"已对数据和规格限做 Johnson {jf['family']} 变换（{out['johnson']['equation']}），下面的指数都是在变换后的尺度上算的。")
        if not jf["ok"]:
            notes.append(f"最好的 Johnson 变换后正态性检验 p = {jf['p']:.3g}，低于选择门槛 {jf['p_select']}，变换效果不理想，建议改用非正态分布拟合。")
    elif transform != "none":
        raise StatsError("变换方式须为 none、boxcox 或 johnson")
    if transform != "johnson":
        unest = {"below": False, "above": False}

    subs = split_subgroups(data, groups, size)
    y = clean(np.concatenate(subs) if subs else data, min_n=5)
    n = y.size
    mean = float(y.mean())
    so = float(np.std(y, ddof=1))
    single = max(len(s) for s in subs) <= 1 or len(subs) == 1 and groups is None and not size
    sw_info = sigma_within(data if single else y, None if single else subs, within)
    sw = sw_info["sigma"]
    if so <= 0 or sw <= 0:
        raise StatsError("数据没有波动，无法计算能力指数")
    pi, ci = _indices(mean, so, t_lsl, t_usl), _indices(mean, sw, t_lsl, t_usl)
    alpha = 1 - conf
    z = float(norm_ppf(1 - alpha / 2))
    pk_ci = ([pi["k"] - z * math.sqrt(1 / (9 * n) + pi["k"] ** 2 / (2 * (n - 1))),
              pi["k"] + z * math.sqrt(1 / (9 * n) + pi["k"] ** 2 / (2 * (n - 1)))] if pi["k"] is not None else None)
    pp_ci = None
    if pi["both"] is not None:
        pp_ci = [pi["both"] * math.sqrt(float(chi2_ppf(alpha / 2, n - 1)) / (n - 1)),
                 pi["both"] * math.sqrt(float(chi2_ppf(1 - alpha / 2, n - 1)) / (n - 1))]
    cpm = None
    if t_target is not None and t_lsl is not None and t_usl is not None:
        cpm = (t_usl - t_lsl) / (6 * math.sqrt(float(np.sum((y - t_target) ** 2)) / (n - 1)))
    obs_below = float(np.mean(y < t_lsl)) * 1e6 if t_lsl is not None else 0.0
    obs_above = float(np.mean(y > t_usl)) * 1e6 if t_usl is not None else 0.0
    try:
        ad = anderson_darling(y)
        out["normality"] = {"test": "Anderson-Darling", "A2": r(ad["A2"]), "p": r(ad["p"])}
        if ad["p"] < 0.05:
            notes.append(f"{'变换后的数据' if transform == 'boxcox' else '数据'}正态性检验 p = {ad['p']:.3g} < 0.05，"
                         "按正态模型算的能力指数和不合格品率可能不准；" +
                         ("可以试试 Box-Cox 变换。" if transform == "none" else "请谨慎解读。"))
    except StatsError:
        pass
    n_subs = len(subs) if not single else n
    if not single and n_subs < 20:
        notes.append(f"只有 {n_subs} 个子组，组内标准差的估计不够稳定（一般建议至少 20–25 个子组）。")
    if n < 30:
        notes.append(f"样本量只有 {n}，能力指数的置信区间较宽。")
    sub_info = None
    if not single:
        sub_info = {"count": n_subs, "sizes": sorted({len(s) for s in subs})}
        one = _singleton_labels(data, groups, size)
        if one:
            # 只有 1 个值的子组没有组内波动（自由度 0），不参与组内 σ 的估计
            sub_info.update(singletons=len(one), singleton_labels=[str(v) for v in one[:10]])
            notes.append(f"有 {len(one)} 个子组只有 1 个有效值（子组 {'、'.join(str(v) for v in one[:6])}"
                         f"{' 等' if len(one) > 6 else ''}）：单个值没有组内波动（自由度 0），不参与组内标准差的估计，"
                         "但计入整体标准差。")
    out.update({
        "n": n, "subgroups": sub_info,
        "mean": r(mean), "sd_overall": r(so), "sd_within": r(sw), "within_method": sw_info["label"],
        "within": {"Cp": r(ci["both"], 4), "CPL": r(ci["lower"], 4), "CPU": r(ci["upper"], 4), "Cpk": r(ci["k"], 4)},
        "overall": {"Pp": r(pi["both"], 4), "PPL": r(pi["lower"], 4), "PPU": r(pi["upper"], 4), "Ppk": r(pi["k"], 4),
                    "Cpm": r(cpm, 4), "Pp_ci": [r(v, 4) for v in pp_ci] if pp_ci else None,
                    "Ppk_ci": [r(v, 4) for v in pk_ci] if pk_ci else None, "conf": conf},
        "ppm": {"observed": {"below": r(obs_below), "above": r(obs_above), "total": r(obs_below + obs_above)},
                "expected_overall": _ppm_out(_ppm(mean, so, t_lsl, t_usl), unest),
                "expected_within": _ppm_out(_ppm(mean, sw, t_lsl, t_usl), unest)},
        "histogram": _histogram(y, mean, sw, so, t_lsl, t_usl),
        "notes": notes,
    })
    out["stability"] = stability_check(subs, sw, single)
    # 第 3 轮：Cp、Cpk、Pp、Ppk、Cpm 的置信区间（方法见 capability_ext.ci_table）
    from .capability_ext import ci_table, within_df
    wdf = within_df(sw_info["method"], None if single else subs, int(np.isfinite(data).sum()) if single else n)
    out["within_df"] = {"df": r(wdf["df"], 5), "how": wdf["how"]}
    out["ci"] = ci_table(N=n, mean=mean, so=so, nu_within=wdf["df"], within={"Cp": ci["both"], "Cpk": ci["k"]},
                         overall={"Pp": pi["both"], "Ppk": pi["k"]}, cpm=cpm, target=t_target, conf=conf, bound=ci_bound)
    return out
