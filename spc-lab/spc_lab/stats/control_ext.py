"""质量控制图页的其余控制图（实测数据，参数由第一阶段数据估计或直接给定）：

时间加权图（Montgomery《统计质量控制导论》第 9 章）
  - EWMA：zᵢ = λx̄ᵢ + (1−λ)zᵢ₋₁，z₀ = μ₀；Var(zᵢ) = λ²σ²·Σⱼ(1−λ)^{2(i−j)}/nⱼ（子组大小相同时即
    σ²/n·λ/(2−λ)·[1−(1−λ)^{2i}]），控制限 μ₀ ± L·√Var(zᵢ)（精确的时变限）。
    在控 ARL₀ 用 Brook & Evans (1972) 的马尔可夫链（Lucas & Saccucci 1990 的做法，稳态限）。
  - 表格 CUSUM：标准化值 zᵢ = (x̄ᵢ − μ₀)/(σ/√nᵢ)，C⁺ᵢ = max(0, zᵢ − k + C⁺ᵢ₋₁)，C⁻ᵢ = max(0, −zᵢ − k + C⁻ᵢ₋₁)，
    超过决策区间 h 报警；快速初始响应（FIR，Lucas & Crosier 1982）取 C±₀ = fir·h。
    偏移估计 μ̂ = μ₀ + σ_x̄·(k + C⁺ᵢ/N⁺ᵢ)（Montgomery 式 9.6）。在控 ARL₀ 用 Siegmund (1985) 近似。
  - 移动平均 MA：Mᵢ = 最近 w 个 x̄ 的平均（开头不足 w 个时用已有的），控制限 μ₀ ± 3σ·√(Σ 1/nⱼ)/wᵢ。
子组数据的组间/组内图
  - I-MR-R/S（组间/组内图）：子组均值的单值图与移动极差图（σ_B/W = MR̄/d₂(2)），
    加上组内的 R 或 S 图（σ_within 用 Rbar / Sbar / 合并标准差）。
多元子组图（Montgomery 第 11.3 节）
  - Hotelling T²：T²ᵢ = n(x̄ᵢ − x̿)ᵀS̄⁻¹(x̄ᵢ − x̿)，S̄ 为各子组协方差的平均；
    第一阶段 UCL = p(m−1)(n−1)/(mn−m−p+1)·F_α(p, mn−m−p+1)，第二阶段把 (m−1) 换成 (m+1)（式 11.19–11.20）。
  - 广义方差 |S| 图：E|S| = b₁|Σ|，Var|S| = b₂|Σ|²，
    b₁ = Π(n−i)/(n−1)^p，b₂ = Π(n−i)·[Π(n−j+2) − Π(n−j)]/(n−1)^{2p}（i, j = 1…p）；
    |Σ| 用 |Σ̂| = mean|Sᵢ|/b₁ 估计（估计用子组；无偏，Alt 1985），CL = b₁|Σ̂| = mean|Sᵢ|，
    UCL/LCL = |Σ̂|·(b₁ ± 3√b₂)（式 11.27–11.28，LCL 截为 0）。
稀有事件图（Benneyan 2001；Nelson 1994）
  - G 图：两次事件之间的机会数（几何分布，从 0 起），p̂ = 1/(ḡ+1)；概率限
    x_q = ln(1−q)/ln(1−p̂) − 1，CL 为中位数（q = 0.5），UCL/LCL 取 q = 1 − α/2、α/2，α = 2Φ(−3) = 0.0027；
    也可选 Benneyan 的 3σ 限 ḡ ± 3√(ḡ(ḡ+1))。
  - T 图：两次事件之间的时间。Weibull（默认，形状、尺度用极大似然估计）或指数分布的概率限，CL 为中位数；
    或者按 Nelson (1994) 把时间做 x^(1/3.6) 变换后画 I-MR 图。
非参数图（不要求正态）
  - 符号图（Amin, Reynolds & Bakir 1995）：SNᵢ = Σ sign(xᵢⱼ − θ₀)，在控时 (SN + n)/2 ~ B(n, 1/2)；
  - Wilcoxon 符号秩图（Bakir 2004）：SRᵢ = Σ sign(xᵢⱼ − θ₀)·Rᵢⱼ（Rᵢⱼ 为 |xᵢⱼ − θ₀| 在子组内的秩），
    在控分布用精确的符号秩分布（动态规划）。
  两者的控制限都取满足 P(|统计量| ≥ c) ≤ α 的最小 c，并给出实际的误报率和 ARL₀ = 1/α_实际。
  θ₀ 为已知的目标中位数；不给时用第一阶段数据的中位数（这时只是近似的分布无关）。
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._util import StatsError, r
from .capability import c4, d2
from .control import (TestList, _base_mask, _excl, _labels, _lag1, _limit_n, _panel, _phase, _subgroups, _tests,
                      d3, gap_before, missing_note, sigma_label)
from .dist import f_ppf, norm_cdf, norm_sf
from .sigma import sigma_mr, sigma_pooled, sigma_rbar, sigma_sbar
from . import runrules as RR

ALPHA3 = 2 * float(norm_sf(3.0))      # 0.0026998，与 3σ 限相同的双侧误报率


# ------------------------------------------------------------------ 公共
def _panel_custom(key: str, zh: str, en: str, y, cl, ucl, lcl, labels: Sequence, phase1: Optional[int],
                  hit, rule_zh: str, rule_en: str, exclude: Optional[Sequence[int]] = None,
                  y2=None, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """统计量不是"中心线 ± kσ"型（CUSUM、符号图、概率限）时用：报警点由 hit 直接给出，记为规则 1。"""
    y = np.asarray(y, float)
    n = len(y)
    arr = lambda v: np.broadcast_to(np.asarray(v, float), (n,)).copy()
    cl, ucl, lcl = arr(cl), arr(ucl), arr(lcl)
    hit = np.asarray(hit, bool)
    idx = [int(i) for i in np.flatnonzero(hit)]
    fin = np.isfinite(ucl)
    out = {"key": key, "zh": zh, "en": en,
           "y": [r(v) for v in y], "cl": [r(v) for v in cl], "ucl": [r(v) for v in ucl], "lcl": [r(v) for v in lcl],
           "x": [str(v) for v in labels],
           "constant_limits": bool(np.allclose(ucl[fin], ucl[fin][0])) if fin.any() else True,
           "tests": [1], "violations": {"1": idx} if idx else {},
           "flagged": [{"i": i, "label": str(labels[i]), "value": r(y[i]), "tests": [1]} for i in idx],
           "n_flagged": len(idx), "first_flag": idx[0] if idx else None, "phase1": phase1,
           "excluded": sorted(int(i) for i in (exclude or []) if 0 <= int(i) < n),
           "tests_text": [{"t": 1, "zh": rule_zh, "en": rule_en}], "custom_rule": True,
           "zone_sigma": None}     # 不是“中心线 ± kσ”型，没有 1σ、2σ 区
    if y2 is not None:
        out["y2"] = [r(v) for v in np.asarray(y2, float)]
    if extra:
        out.update(extra)
    return out


def _prob_rule1(pn: Dict[str, Any], dist_zh: str) -> None:
    """概率限的图（G 图、T 图）：规则 1 不是“3σ 控制限外”，而是超出按分布算的概率控制限。"""
    dist_en = {"几何分布": "geometric", "Weibull 分布": "Weibull", "指数分布": "exponential"}.get(dist_zh, dist_zh)
    for d in pn.get("tests_text") or []:
        if d.get("t") == 1:
            d["zh"] = f"1 个点超出概率控制限（{dist_zh}，α = 0.0027）"
            d["en"] = f"1 point beyond the probability limits ({dist_en}, α = 0.0027)"


def _only(rules: Any, allowed: Sequence[int]) -> TestList:
    t = _tests(rules)
    return TestList([v for v in t if v in allowed] or [1], t.params)


def _series(x, groups, size, partial, info, labels):
    """单值或子组：返回（每点的值、每点的子组大小、标签、子组列表或 None）。"""
    x = np.asarray(x, float)
    if groups is not None or (size and size >= 2):
        subs, lab = _subgroups(x, groups, size, partial, info)
        return np.array([s.mean() for s in subs]), np.array([s.size for s in subs], float), lab, subs
    keep = np.isfinite(x)
    lab = [l for l, k in zip(_labels(labels, len(x)), keep) if k]
    v = x[keep]
    if v.size < 3:
        raise StatsError("至少需要 3 个有效值")
    if info is not None:
        info["_gap"] = gap_before(keep)
        info["_n_missing"] = int((~keep).sum())
    return v, np.ones(v.size), lab, None


def _sigma_for(v: np.ndarray, subs, base: np.ndarray, method: str,
               gap: Optional[np.ndarray] = None) -> Tuple[float, str, str]:
    """组内 σ：单值用 MR̄/d₂（只用两端都参与估计、且中间没有缺失值的移动极差）；子组默认合并标准差（EWMA/CUSUM/MA 的默认）。"""
    if subs is None:
        ok = base[1:] & base[:-1]
        if gap is not None:
            ok &= ~gap[1:]
        if not ok.any():
            raise StatsError("剔除（及在缺失处断开）之后没有相邻的两个点，无法估计标准差")
        return float(np.mean(np.abs(np.diff(v))[ok])) / d2(2), "MR̄ / 1.128", "MR̄ / 1.128"
    bs = [s for s, b in zip(subs, base) if b]
    if method in ("auto", "pooled"):
        method = "pooled"
    fn = {"pooled": sigma_pooled, "rbar": sigma_rbar, "sbar": sigma_sbar}.get(method)
    if fn is None:
        raise StatsError("标准差估计方法须为 auto、rbar、sbar 或 pooled")
    zh, en = sigma_label(method, len({s.size for s in bs if s.size >= 2}) > 1)
    return fn(bs), zh, en


def _prep(x, groups, size, partial, labels, phase1, exclude, mu, sigma, method, missing="break"):
    if missing not in ("break", "connect"):
        raise StatsError("缺失值处理方式须为 break（在缺失处断开）或 connect（跨缺失连接）")
    info: Dict[str, Any] = {}
    v, ns, lab, subs = _series(x, groups, size, partial, info, labels)
    gap = info.pop("_gap", None)
    n_missing = info.pop("_n_missing", 0)
    n = v.size
    _limit_n(n)
    m = _phase(n, phase1, "子组" if subs is not None else "点")
    ex = _excl(exclude, n)
    base = _base_mask(n, m, ex, unit="子组" if subs is not None else "点")
    # 单值数据有缺失值时：σ 不用跨缺失的移动极差（break）；EWMA/CUSUM/MA 的递推照常跳过缺失点继续
    est, zh, en = _sigma_for(v, subs, base, method, gap if missing == "break" else None)
    sig = float(sigma) if sigma is not None else est
    if not sig > 0:
        raise StatsError("标准差估计为 0（数据全部相同？），无法画控制图")
    if mu is not None:
        mu0 = float(mu)
    elif subs is not None:
        bs = [s for s, b in zip(subs, base) if b]
        mu0 = float(np.sum([s.sum() for s in bs]) / sum(s.size for s in bs))
    else:
        mu0 = float(v[base].mean())
    return {"v": v, "ns": ns, "lab": lab, "subs": subs, "n": n, "m": m, "ex": ex, "base": base, "sig": sig,
            "est": est, "mu0": mu0, "sig_zh": "已知 σ" if sigma is not None else zh,
            "sig_en": "known σ" if sigma is not None else en, "info": info,
            "mu_known": mu is not None, "sigma_known": sigma is not None,
            "missing": _missing_info(n_missing, missing)}


def _with_missing(out: Dict[str, Any], d: Dict[str, Any]) -> Dict[str, Any]:
    if d.get("missing"):
        out["missing"] = d["missing"]
        out["notes"] = [d["missing"]["note"]["zh"]]
        out["estimates"]["n_missing"] = d["missing"]["n"]
    return out


def _missing_info(n_missing: int, missing: str) -> Optional[Dict[str, Any]]:
    if not n_missing:
        return None
    if missing == "connect":
        note = missing_note(n_missing, missing)
    else:
        note = {"zh": f"有 {n_missing} 个缺失值，已在缺失处断开：估计 σ 时不用跨缺失的移动极差；统计量的递推跳过缺失点继续。",
                "en": f"{n_missing} missing value(s); σ is estimated without moving ranges that span a gap, and the statistic's recursion skips the missing points."}
    return {"n": n_missing, "mode": missing, "note": note}


def _common_est(d: Dict[str, Any]) -> Dict[str, Any]:
    e = {"mean": r(d["mu0"]), "sigma": r(d["sig"]), "sigma_estimated": r(d["est"]),
         "sigma_method": d["sig_zh"], "sigma_method_en": d["sig_en"], "mean_known": d["mu_known"],
         "sigma_known": d["sigma_known"], "n_points": int(d["ns"].sum()) if d["subs"] is not None else d["n"],
         "phase1": d["m"], "n_excluded": int(d["ex"].sum()), "n_base": int(d["base"].sum())}
    if d["subs"] is not None:
        e["n_subgroups"] = d["n"]
        e["subgroup_size_range"] = [int(d["ns"].min()), int(d["ns"].max())]
    lag = _lag1(d["v"])
    e["lag1"] = r(lag) if lag is not None else None
    return e


# ------------------------------------------------------------------ EWMA
def ewma_arl(lam: float, L: float, shift: float = 0.0, states: int = 151) -> float:
    """EWMA（单值、稳态限 ±L√(λ/(2−λ))）的 ARL，Brook & Evans (1972) 马尔可夫链，Lucas & Saccucci (1990)。"""
    h = L * math.sqrt(lam / (2 - lam))
    w = h / states                       # 每个状态的半宽
    u = -h + (2 * np.arange(states) + 1) * w
    cen = (1 - lam) * u[:, None]
    Q = norm_cdf((u[None, :] + w - cen) / lam - shift) - norm_cdf((u[None, :] - w - cen) / lam - shift)
    arl = np.linalg.solve(np.eye(states) - Q, np.ones(states))
    return float(arl[states // 2])


def ewma_arl_time(lam: float, L: float, shift: float = 0.0, states: int = 201, eps: float = 1e-9) -> float:
    """EWMA（单值、时变限 ±L√(λ/(2−λ)·(1 − (1−λ)^{2t}))，即图上实际画的限）的零状态 ARL。

    前 T 步按每一步自己的控制限把状态分布向前推（落在限外的概率记为报警），(1−λ)^{2T} < eps 之后
    限已等于稳态限，剩余部分用稳态的 Brook–Evans 链求和：ARL = Σ_{t<T} P(N > t) + p_T·(I − Q)⁻¹·1。
    λ = 0.05、L = 2.6 时稳态限的 ARL₀ 为 483，时变限为 451（复核用独立蒙特卡洛核对）。"""
    h = L * math.sqrt(lam / (2 - lam))
    w = h / states
    u = -h + (2 * np.arange(states) + 1) * w
    lo_e, hi_e = u - w, u + w
    cen = (1 - lam) * u[:, None]
    Q = norm_cdf((hi_e[None, :] - cen) / lam - shift) - norm_cdf((lo_e[None, :] - cen) / lam - shift)
    T = 1 if lam >= 1 else int(min(5000, max(1, math.ceil(math.log(eps) / (2 * math.log(1 - lam))))))
    p = np.zeros(states)
    p[states // 2] = 1.0                  # z₀ = 0（中心格）
    arl = 0.0
    for t in range(1, T + 1):
        arl += float(p.sum())             # P(N > t − 1)
        ell = h * math.sqrt(max(0.0, 1 - (1 - lam) ** (2 * t)))
        inside = (lo_e >= -ell) & (hi_e <= ell)
        part = np.flatnonzero(~inside & (hi_e > -ell) & (lo_e < ell))     # 跨过控制限的格（至多两格）
        q = p @ (Q * inside[None, :])
        if part.size:
            a, b = np.clip(lo_e[part], -ell, ell), np.clip(hi_e[part], -ell, ell)
            q[part] = p @ (norm_cdf((b[None, :] - cen) / lam - shift) - norm_cdf((a[None, :] - cen) / lam - shift))
        p = q
    rest = np.linalg.solve(np.eye(states) - Q.T, p) if p.sum() > 0 else np.zeros(states)
    return float(arl + rest.sum())


def cusum_arl_markov(k: float, h: float, fir: float = 0.0, shift: float = 0.0, states: int = 200) -> float:
    """两侧 CUSUM（C± 从 s = fir·h 起）的 ARL：每一侧用 Brook–Evans 马尔可夫链（状态 0 为原子）求出
    从 s 出发与从 0 出发的单侧 ARL（L⁺(s)、L⁺(0)、L⁻(s)、L⁻(0)），两侧合成：
        无 FIR（s = 0）：1/ARL = 1/L⁺(0) + 1/L⁻(0)（Lucas & Crosier 1982）
        有 FIR：         ARL = [L⁺(s)·L⁻(0) + L⁻(s)·L⁺(0) − L⁺(0)·L⁻(0)] / [L⁺(0) + L⁻(0)]
    第二式在 s = 0 时退化为第一式。以前有 FIR 时也直接用 1/L⁺(s) + 1/L⁻(s) 合成，k = 0.5、h = 4、s = h/2 时
    在控 ARL 给出 158.1，而 R spc 的 xcusum.arl(sided = "two", hs = 2) 为 148.7、Lucas & Crosier (1982) 表 1 为 149、
    蒙特卡洛（10⁶ 次）为 148.5 ± 0.2；现在给出 148.6。"""
    w = 2 * h / (2 * states - 1)
    c = np.arange(states) * w

    def one(sh):
        d = c[None, :] - c[:, None] + k - sh
        Q = norm_cdf(d + w / 2) - norm_cdf(np.where(np.arange(states)[None, :] == 0, -np.inf, d - w / 2))
        arl = np.linalg.solve(np.eye(states) - Q, np.ones(states))
        i0 = int(min(states - 1, round(fir * h / w)))
        return float(arl[i0]), float(arl[0])
    (up_s, up_0), (dn_s, dn_0) = one(shift), one(-shift)
    if not fir:
        return 1.0 / (1.0 / up_0 + 1.0 / dn_0)
    return (up_s * dn_0 + dn_s * up_0 - up_0 * dn_0) / (up_0 + dn_0)


def ewma_chart(x, groups=None, size=None, lam: float = 0.2, L: float = 3.0, phase1: Any = None,
               mu: Optional[float] = None, sigma: Optional[float] = None, method: str = "auto",
               exclude: Optional[Sequence[int]] = None, labels=None, partial: str = "drop",
               missing: str = "break") -> Dict[str, Any]:
    if not 0 < lam <= 1:
        raise StatsError("λ 须在 0 和 1 之间")
    if not 0.5 <= L <= 6:
        raise StatsError("L 须在 0.5 到 6 之间")
    d = _prep(x, groups, size, partial, labels, phase1, exclude, mu, sigma, method, missing)
    v, ns, mu0, sig = d["v"], d["ns"], d["mu0"], d["sig"]
    z = np.empty(d["n"])
    var = np.empty(d["n"])
    zp, vp = mu0, 0.0
    for i in range(d["n"]):
        zp = lam * v[i] + (1 - lam) * zp
        vp = lam * lam * sig * sig / ns[i] + (1 - lam) ** 2 * vp
        z[i], var[i] = zp, vp
    sd = np.sqrt(var)
    exl = np.flatnonzero(d["ex"]).tolist()
    p = _panel("EWMA", "EWMA", "EWMA", z, mu0, mu0 + L * sd, mu0 - L * sd, sd, [1], d["lab"], d["m"], exclude=exl)
    p["tests_text"] = [{"t": 1, "zh": f"EWMA 超出 $\\pm {L:g}\\sigma_z$ 控制限", "en": f"EWMA beyond $\\pm {L:g}\\sigma_z$"}]
    p["custom_rule"] = True
    p["raw"] = [r(t) for t in v]
    est = _common_est(d)
    asym = sig * math.sqrt(lam / (2 - lam) / float(np.mean(ns)))
    # 图上画的是时变限，ARL₀ 也按时变限算（以前给的是稳态限的 ARL₀：λ = 0.05、L = 2.6 时 483 对实际 451）
    est.update(lam=lam, L=L, ucl_steady=r(mu0 + L * asym), lcl_steady=r(mu0 - L * asym),
               arl0=r(ewma_arl_time(lam, L), 4), arl0_steady=r(ewma_arl(lam, L), 4),
               arl0_method="Brook & Evans 马尔可夫链（按图上的时变限）",
               arl0_method_en="Brook–Evans Markov chain (time-varying limits, as drawn)")
    return _with_missing({"panels": [p], "estimates": est, "subgroups": d["info"] or None}, d)


# ------------------------------------------------------------------ CUSUM
def cusum_arl_siegmund(k: float, h: float, delta: float = 0.0) -> float:
    """单侧 CUSUM 的 ARL，Siegmund (1985) 近似：(e^{−2Δb} + 2Δb − 1)/(2Δ²)，Δ = δ − k，b = h + 1.166。"""
    b = h + 1.166
    D = delta - k
    if abs(D) < 1e-9:
        return b * b
    return (math.exp(-2 * D * b) + 2 * D * b - 1) / (2 * D * D)


def _cusum_rule_text(h: float, scale: float, const: bool, sub: bool) -> Tuple[str, str]:
    """CUSUM 的报警规则文字：单值数据以 σ 为单位，子组数据以 σ/√n 为单位；子组大小相同时再给出数据单位的 H。"""
    u = "σ/√n" if sub else "σ"
    if const:
        return (f"C⁺ 或 C⁻ 超过决策区间 H = {h:g}{u} = {scale * h:.4g}（数据单位）",
                f"C⁺ or C⁻ beyond the decision interval H = {h:g}{u} = {scale * h:.4g} (data units)")
    return (f"标准化的 C⁺ 或 C⁻ 超过决策区间 h = {h:g}（以 {u} 为单位）",
            f"standardized C⁺ or C⁻ beyond the decision interval h = {h:g} (in units of {u})")


def cusum_chart(x, groups=None, size=None, k: float = 0.5, h: float = 4.0, fir: float = 0.0, phase1: Any = None,
                mu: Optional[float] = None, sigma: Optional[float] = None, method: str = "auto",
                exclude: Optional[Sequence[int]] = None, labels=None, partial: str = "drop",
                missing: str = "break") -> Dict[str, Any]:
    if not 0 <= k <= 3:
        raise StatsError("参考值 k 须在 0 到 3 之间")
    if not 0.5 <= h <= 20:
        raise StatsError("决策区间 h 须在 0.5 到 20 之间")
    if not 0 <= fir <= 1:
        raise StatsError("快速初始响应（FIR）须在 0 到 1 之间（C±₀ = FIR × h，常用 0.5）")
    d = _prep(x, groups, size, partial, labels, phase1, exclude, mu, sigma, method, missing)
    v, ns, mu0, sig = d["v"], d["ns"], d["mu0"], d["sig"]
    zs = (v - mu0) / (sig / np.sqrt(ns))
    n = d["n"]
    cp, cm = np.empty(n), np.empty(n)
    np_, nm = np.zeros(n, int), np.zeros(n, int)
    a, b, na, nb = fir * h, fir * h, 0, 0
    for i in range(n):
        a = max(0.0, zs[i] - k + a)
        b = max(0.0, -zs[i] - k + b)
        na = na + 1 if a > 0 else 0
        nb = nb + 1 if b > 0 else 0
        cp[i], cm[i], np_[i], nm[i] = a, b, na, nb
    const = len(set(ns.tolist())) == 1
    scale = sig / math.sqrt(ns[0]) if const else 1.0    # 子组大小相同时用数据单位画，否则画标准化值
    hit = (cp > h) | (cm > h)
    exl = np.flatnonzero(d["ex"]).tolist()
    p = _panel_custom("CUSUM", "累积和 C⁺ / −C⁻" if const else "标准化累积和 C⁺ / −C⁻",
                      "CUSUM C⁺ / −C⁻" if const else "Standardized CUSUM C⁺ / −C⁻",
                      cp * scale, 0.0, h * scale, -h * scale, d["lab"], d["m"], hit,
                      *(_cusum_rule_text(h, scale, const, bool(np.max(ns) > 1))),
                      exl, y2=-cm * scale)
    shifts = []
    for i in np.flatnonzero(hit)[:20]:
        se = sig / math.sqrt(ns[i])
        if cp[i] > h:
            shifts.append({"i": int(i), "label": str(d["lab"][i]), "side": "up", "run": int(np_[i]),
                           "start": str(d["lab"][max(0, i - np_[i] + 1)]),
                           "mean_est": r(mu0 + se * (k + cp[i] / max(np_[i], 1)))})
        if cm[i] > h:
            shifts.append({"i": int(i), "label": str(d["lab"][i]), "side": "down", "run": int(nm[i]),
                           "start": str(d["lab"][max(0, i - nm[i] + 1)]),
                           "mean_est": r(mu0 - se * (k + cm[i] / max(nm[i], 1)))})
    p["shifts"] = shifts
    p["raw"] = [r(t) for t in v]
    est = _common_est(d)
    est.update(k=k, h=h, fir=fir, K=r(k * scale), H=r(h * scale), units="data" if const else "standardized",
               arl0=r(cusum_arl_markov(k, h, fir), 4), arl0_siegmund=r(cusum_arl_siegmund(k, h) / 2, 4),
               arl0_method="Brook–Evans 马尔可夫链（双侧，按 1/ARL⁺ + 1/ARL⁻ 合成" + ("；含 FIR 起点，按 [L⁺(s)L⁻(0) + L⁻(s)L⁺(0) − L⁺(0)L⁻(0)]/[L⁺(0) + L⁻(0)] 合成）" if fir else "）"),
               arl0_method_en="Brook–Evans Markov chain (two-sided, 1/ARL⁺ + 1/ARL⁻" + ("; with FIR head start s: [L⁺(s)L⁻(0) + L⁻(s)L⁺(0) − L⁺(0)L⁻(0)]/[L⁺(0) + L⁻(0)])" if fir else ")"))
    return _with_missing({"panels": [p], "estimates": est, "subgroups": d["info"] or None}, d)


# ------------------------------------------------------------------ 移动平均
def ma_chart(x, groups=None, size=None, span: int = 3, phase1: Any = None, mu: Optional[float] = None,
             sigma: Optional[float] = None, method: str = "auto", exclude: Optional[Sequence[int]] = None,
             labels=None, partial: str = "drop", missing: str = "break") -> Dict[str, Any]:
    span = int(span)
    if not 2 <= span <= 50:
        raise StatsError("移动平均的跨度 w 须在 2 到 50 之间")
    d = _prep(x, groups, size, partial, labels, phase1, exclude, mu, sigma, method, missing)
    v, ns, mu0, sig = d["v"], d["ns"], d["mu0"], d["sig"]
    n = d["n"]
    M, sd = np.empty(n), np.empty(n)
    for i in range(n):
        lo = max(0, i - span + 1)
        w = i - lo + 1
        M[i] = v[lo:i + 1].mean()
        sd[i] = sig * math.sqrt(float(np.sum(1 / ns[lo:i + 1]))) / w
    exl = np.flatnonzero(d["ex"]).tolist()
    p = _panel("MA", f"移动平均（跨度 {span}）", f"Moving average (span {span})", M, mu0, mu0 + 3 * sd, mu0 - 3 * sd,
               sd, [1], d["lab"], d["m"], exclude=exl)
    p["tests_text"] = [{"t": 1, "zh": "移动平均超出 3σ 控制限（相邻移动平均相关，不套用其他规则）",
                        "en": "moving average beyond 3σ (successive averages are correlated, so no run rules)"}]
    p["custom_rule"] = True
    est = _common_est(d)
    est["span"] = span
    return _with_missing({"panels": [p], "estimates": est, "subgroups": d["info"] or None}, d)


# ------------------------------------------------------------------ I-MR-R/S（组间/组内）
def between_within(x, groups=None, size=None, spread: str = "r", rules: Any = "we", phase1: Any = None,
                   mu: Optional[float] = None, method: str = "auto", exclude: Optional[Sequence[int]] = None,
                   partial: str = "drop") -> Dict[str, Any]:
    info: Dict[str, Any] = {}
    subs, lab = _subgroups(x, groups, size, partial, info)
    k = len(subs)
    if k < 3:
        raise StatsError("I-MR-R/S 图至少需要 3 个子组")
    _limit_n(k)
    m = _phase(k, phase1, "子组")
    ex = _excl(exclude, k)
    base = _base_mask(k, m, ex, unit="子组")
    means = np.array([s.mean() for s in subs])
    ns = np.array([s.size for s in subs])
    if spread == "r" and ns.max() > 25:
        raise StatsError("子组大小超过 25，请选 I-MR-S 图")
    ok = base[1:] & base[:-1]
    if not ok.any():
        raise StatsError("剔除之后没有相邻的两个子组，无法估计组间波动")
    mrbar = float(np.mean(np.abs(np.diff(means))[ok]))
    s_bw = mrbar / d2(2)
    center = float(mu) if mu is not None else float(means[base].mean())
    bsubs = [s for s, b in zip(subs, base) if b and s.size >= 2]
    if method == "auto":
        method = "rbar" if spread == "r" else "sbar"
    s_w = {"rbar": sigma_rbar, "sbar": sigma_sbar, "pooled": sigma_pooled}[method](bsubs)
    nbar = float(np.mean([s.size for s in bsubs]))
    s_between = math.sqrt(max(0.0, s_bw ** 2 - s_w ** 2 / nbar))
    exl = np.flatnonzero(ex).tolist()
    mr = np.concatenate([[np.nan], np.abs(np.diff(means))])
    panels = [_panel("I", "子组均值（单值图）", "Subgroup means (individuals)", means, center, center + 3 * s_bw,
                     center - 3 * s_bw, s_bw, _tests(rules), lab, m, exclude=exl),
              _panel("MR", "子组均值的移动极差", "Moving range of means", mr, d2(2) * s_bw, (d2(2) + 3 * d3(2)) * s_bw,
                     (d2(2) - 3 * d3(2)) * s_bw, d3(2) * s_bw, [1], lab, m, clip_low=0.0, exclude=exl)]
    nn = np.where(ns >= 2, ns, 2)
    if spread == "r":
        d2n = np.array([d2(int(v)) for v in nn])
        d3n = np.array([d3(int(v)) for v in nn])
        rng_ = np.array([np.ptp(s) if s.size >= 2 else np.nan for s in subs])
        panels.append(_panel("R", "子组极差（组内）", "Subgroup range (within)", rng_, d2n * s_w, (d2n + 3 * d3n) * s_w,
                             (d2n - 3 * d3n) * s_w, d3n * s_w, _tests(rules, True), lab, m, clip_low=0.0, exclude=exl))
    else:
        c4n = np.array([c4(int(v)) for v in nn])
        sds = np.array([np.std(s, ddof=1) if s.size >= 2 else np.nan for s in subs])
        ssd = np.sqrt(1 - c4n ** 2) * s_w
        panels.append(_panel("S", "子组标准差（组内）", "Subgroup SD (within)", sds, c4n * s_w, c4n * s_w + 3 * ssd,
                             c4n * s_w - 3 * ssd, ssd, _tests(rules, True), lab, m, clip_low=0.0, exclude=exl))
    one = [str(lab[i]) for i in np.flatnonzero(ns < 2)]
    if one:
        panels[2]["not_computable"] = one
    zh, en = sigma_label(method, len({s.size for s in bsubs}) > 1)
    return {"panels": panels, "subgroups": info, "estimates": {
        "mean": r(center), "sigma": r(s_bw), "sigma_method": "子组均值的 MR̄ / 1.128，即子组均值本身的标准差",
        "sigma_method_en": "MR̄ of subgroup means / 1.128, i.e. the SD of the subgroup means", "mean_known": mu is not None,
        "sigma_within": r(s_w), "sigma_within_method": zh, "sigma_within_method_en": en,
        "sigma_between": r(s_between), "sigma_bw_total": r(math.sqrt(s_between ** 2 + s_w ** 2)),
        "n_subgroups": k, "subgroup_size_range": [int(ns.min()), int(ns.max())], "n_points": int(ns.sum()),
        "phase1": m, "n_excluded": int(ex.sum()), "n_base": int(base.sum()),
        "lag1": r(_lag1(means)) if _lag1(means) is not None else None}}


# ------------------------------------------------------------------ 多元子组图
def _mv_subgroups(X: np.ndarray, groups, size) -> Tuple[List[np.ndarray], List[Any]]:
    X = np.asarray(X, float)
    rows_ok = np.all(np.isfinite(X), axis=1)
    if groups is not None:
        from collections import OrderedDict
        out: "OrderedDict[Any, list]" = OrderedDict()
        for i, g in enumerate(groups):
            if g is None or g == "" or not rows_ok[i]:
                continue
            out.setdefault(g, []).append(X[i])
        subs = [(k, np.array(v)) for k, v in out.items()]
    elif size and size >= 2:
        subs = [(i // size + 1, X[i:i + size][rows_ok[i:i + size]]) for i in range(0, len(X), size)]
    else:
        raise StatsError("请指定子组：选一列子组标签，或填写子组大小（至少 2）")
    subs = [(k, s) for k, s in subs if len(s) >= 2]
    if len(subs) < 3:
        raise StatsError("至少需要 3 个子组（每个子组至少 2 行完整数据）")
    return [s for _, s in subs], [k for k, _ in subs]


def gv_constants(n: int, p: int) -> Tuple[float, float]:
    """广义方差的常数 b₁、b₂（Montgomery 式 11.26）。"""
    if n <= p:
        raise StatsError(f"广义方差图要求子组大小 n 大于变量个数 p（现在 n = {n}，p = {p}）")
    prod = lambda f: float(np.prod([f(i) for i in range(1, p + 1)]))
    b1 = prod(lambda i: n - i) / (n - 1) ** p
    b2 = prod(lambda i: n - i) * (prod(lambda j: n - j + 2) - prod(lambda j: n - j)) / (n - 1) ** (2 * p)
    return b1, b2


def gv_false_alarm(n: int, p: int, draws: int = 400_000) -> float:
    """在控时单个子组的 |S| 落在 |Σ|(b₁ ± 3√b₂) 之外的概率（模拟，固定种子）。

    (n−1)^p·|S|/|Σ| 与 p 个独立卡方 χ²(n−1), χ²(n−2), …, χ²(n−p) 的乘积同分布（Anderson 2003，定理 7.5.3），
    所以不用模拟协方差阵；|S| 偏态，这个概率常比 3σ 限名义的 0.27% 大得多（n = 5、p = 3 时约 1.9%）。
    """
    b1, b2 = gv_constants(n, p)
    rng = np.random.default_rng(20261224)
    logp = np.zeros(draws)
    for i in range(1, p + 1):
        logp += np.log(rng.chisquare(n - i, draws))
    v = np.exp(logp - p * math.log(n - 1))
    hi = b1 + 3 * math.sqrt(b2)
    lo = b1 - 3 * math.sqrt(b2)
    return float(np.mean((v > hi) | (v < lo)))


def multivariate_subgroups(X, names: Sequence[str], groups=None, size=None, alpha: float = ALPHA3,
                           phase1: Any = None, exclude: Optional[Sequence[int]] = None,
                           panels_wanted: Sequence[str] = ("t2", "gv")) -> Dict[str, Any]:
    X = np.asarray(X, float)
    p = X.shape[1]
    if not 2 <= p <= 10:
        raise StatsError("多元子组图须选 2 到 10 个变量")
    subs, lab = _mv_subgroups(X, groups, size)
    sizes = {len(s) for s in subs}
    if len(sizes) != 1:
        raise StatsError("Hotelling T² 子组图要求每个子组的行数相同（现在有 "
                         + "、".join(str(v) for v in sorted(sizes)) + "）；请检查子组列或改用“每几行一个子组”")
    n = sizes.pop()
    k = len(subs)
    _limit_n(k)
    m_ph = _phase(k, phase1, "子组")
    ex = _excl(exclude, k)
    base = _base_mask(k, m_ph, ex, need=3, unit="子组")
    bs = [s for s, b in zip(subs, base) if b]
    mb = len(bs)
    means = np.array([s.mean(axis=0) for s in subs])
    covs = [np.cov(s, rowvar=False, ddof=1) for s in subs]
    S = np.mean([c for c, b in zip(covs, base) if b], axis=0)
    xbb = means[base].mean(axis=0)
    dfd = mb * n - mb - p + 1
    if dfd < 1:
        need = -(-p // max(n - 1, 1))            # m(n − 1) − p + 1 ≥ 1 ⇔ m ≥ p / (n − 1)
        raise StatsError(f"子组太少：{p} 个变量、每组 {n} 个时，用来估计控制限的子组至少需要 {need} 个（现在 {mb} 个）")
    sd = np.sqrt(np.diag(S))
    if np.any(sd <= 0):
        raise StatsError("有变量在子组内没有波动")
    if np.linalg.cond(S / np.outer(sd, sd)) > 1e10:
        raise StatsError("变量之间几乎完全线性相关（协方差矩阵接近奇异），请去掉重复的变量")
    Sinv = np.linalg.inv(S)
    D = means - xbb
    W = D @ Sinv
    t2 = n * np.einsum("ij,ij->i", D, W)
    contrib = n * D * W
    F = float(f_ppf(1 - alpha, p, dfd))
    ucl1 = p * (mb - 1) * (n - 1) / dfd * F
    ucl2 = p * (mb + 1) * (n - 1) / dfd * F
    ucl = np.full(k, ucl1)
    if m_ph:
        ucl[m_ph:] = ucl2
    exl = np.flatnonzero(ex).tolist()
    panels = []
    est: Dict[str, Any] = {"n_subgroups": k, "subgroup_size": n, "n_vars": p, "variables": list(names), "alpha": alpha,
                           "phase1": m_ph, "n_excluded": int(ex.sum()), "n_base": mb, "n_points": k * n,
                           "ucl_phase1": r(ucl1), "ucl_phase2": r(ucl2), "means": [r(v) for v in xbb]}
    if "t2" in panels_wanted:
        hit = t2 > ucl
        pt = _panel_custom("T2", "Hotelling T²", "Hotelling T²", t2, float("nan"), ucl, 0.0, lab, m_ph, hit,
                           f"T² 超出控制限（α = {alpha:.4g}，F 分布）", f"T² beyond the UCL (α = {alpha:.4g}, F distribution)",
                           exl)
        pt["cl"] = [None] * k
        tops = []
        for i in np.flatnonzero(hit)[:30]:
            order = np.argsort(-contrib[i])
            tops.append({"i": int(i), "label": str(lab[i]),
                         "top": [{"var": names[j], "contrib": r(contrib[i, j], 4),
                                  "share": r(contrib[i, j] / t2[i], 3) if t2[i] > 0 else None} for j in order[:3]]})
        pt["contributions"] = tops
        panels.append(pt)
    if "gv" in panels_wanted:
        b1, b2 = gv_constants(n, p)
        dets = np.array([np.linalg.det(c) for c in covs])
        detS = float(np.linalg.det(S))
        # E|Sᵢ| = b₁|Σ|：|Σ| 用估计用子组的 |Sᵢ| 平均除以 b₁（无偏，Alt 1985；Montgomery 11.3.1 的 |S|/b₁ 指单个子组的 |S|）。
        # 不能用合并协方差阵的行列式 |S̄_pooled| 除以 b₁：合并阵自由度 m(n−1)，E|S̄_pooled| ≈ |Σ|，再除以 b₁ 会把中心线和限都抬高约 1/b₁ 倍。
        det_bar = float(np.mean(dets[base]))
        sig_det = det_bar / b1
        cl = det_bar
        u = sig_det * (b1 + 3 * math.sqrt(b2))
        lo = max(0.0, sig_det * (b1 - 3 * math.sqrt(b2)))
        hit = (dets > u) | (dets < lo)
        panels.append(_panel_custom("GV", "广义方差 |S|", "Generalized variance |S|", dets, cl, u, lo, lab, m_ph, hit,
                                    "|S| 超出 3σ 控制限", "|S| beyond the 3σ limits", exl))
        est.update(b1=r(b1), b2=r(b2), det_S=r(det_bar), det_Sigma_hat=r(sig_det), det_S_pooled=r(detS),
                   gv_false_alarm=r(gv_false_alarm(n, p), 5))
    return {"panels": panels, "estimates": est}


# ------------------------------------------------------------------ G 图、T 图
def _quant_geom(q: float, p: float) -> float:
    return math.log(1 - q) / math.log(1 - p) - 1


def g_chart(counts, method: str = "prob", rules: Any = "we", phase1: Any = None, p0: Optional[float] = None,
            exclude: Optional[Sequence[int]] = None, labels=None) -> Dict[str, Any]:
    g = np.asarray(counts, float)
    keep = np.isfinite(g)
    lab = [l for l, k in zip(_labels(labels, len(g)), keep) if k]
    g = g[keep]
    if g.size < 3:
        raise StatsError("G 图至少需要 3 个有效值")
    if (g < 0).any():
        raise StatsError("两次事件之间的数量不能为负")
    n = g.size
    _limit_n(n)
    m = _phase(n, phase1)
    ex = _excl(exclude, n)
    base = _base_mask(n, m, ex)
    gbar = float(g[base].mean())
    if p0 is None and gbar <= 0:
        raise StatsError("用于估计的间隔全部是 0：相邻两次事件之间没有不发生事件的机会（例如事件序号是 1, 2, 3, …，每个机会都发生了事件），"
                         "几何分布退化（事件概率 = 1），无法画 G 图")
    p = float(p0) if p0 is not None else 1.0 / (gbar + 1.0)
    if not 0 < p < 1:
        raise StatsError("事件概率须在 0 和 1 之间")
    notes = [("G 图的量是两次事件之间没有发生事件的机会数 X（取 0, 1, 2, …），按几何分布 P(X = x) = (1 − p)ˣ·p，"
              "p 由 1/(ḡ + 1) 估计；画出的点、中心线、控制限和判异规则都按这一口径。",
              "The G chart plots X, the number of non-event opportunities between events (0, 1, 2, …), modelled as "
              "geometric P(X = x) = (1 − p)ˣ·p with p estimated by 1/(ḡ + 1); points, centre line, limits and rules all use this.")]
    if method == "prob":
        cl_raw = _quant_geom(0.5, p)
        cl = max(0.0, cl_raw)
        ucl = _quant_geom(1 - ALPHA3 / 2, p)
        lcl = max(0.0, _quant_geom(ALPHA3 / 2, p))
        mz, me = "概率限（几何分布，α = 0.0027，CL 为中位数）", "probability limits (geometric, α = 0.0027, CL = median)"
        if cl_raw <= 1e-12:
            notes.append(("事件很频繁（估计的事件概率 p ≥ 0.5），至少一半的间隔为 0，所以中位数（中心线）是 0；"
                          "上控制限来自几何分布 99.865% 分位数，并不以中心线为对称中心。",
                          "Events are frequent (estimated p ≥ 0.5), so at least half the gaps are 0 and the median (centre line) is 0; "
                          "the UCL is the 99.865% geometric quantile and is not symmetric about the centre line."))
    elif method == "benneyan":
        mean = (1 - p) / p
        s = math.sqrt((1 - p) / (p * p))
        cl, ucl, lcl = mean, mean + 3 * s, max(0.0, mean - 3 * s)
        mz, me = "Benneyan 3σ 限（CL 为均值）", "Benneyan 3σ limits (CL = mean)"
    else:
        raise StatsError("G 图的控制限须为 prob 或 benneyan")
    tests = _only(rules, (1, 2))
    exl = np.flatnonzero(ex).tolist()
    sig = (ucl - cl) / 3
    pn = _panel("G", "两次事件之间的数量", "Count between events", g, cl, ucl, lcl, sig, tests, lab, m,
                clip_low=0.0, exclude=exl)
    if method == "prob":
        _prob_rule1(pn, "几何分布")
    pn["tests_note"] = ("G 图只套用规则 1 和规则 2（同侧连串）；低于中心线的连串表示事件变频繁",
                        "Only rules 1 and 2 apply on a G chart; a run below the centre line means events became more frequent")
    return {"panels": [pn], "estimates": {"center": r(cl), "center_label": "中位数" if method == "prob" else "ḡ",
                                          "convention": "non_events_between", "notes": [z for z, _ in notes],
                                          "notes_en": [e for _, e in notes],
                                          "gbar": r(gbar), "p_event": r(p), "limits": mz, "limits_en": me,
                                          "n_points": n, "phase1": m, "n_excluded": int(ex.sum()),
                                          "n_base": int(base.sum()), "p_known": p0 is not None}}


def weibull_mle(x: np.ndarray) -> Tuple[float, float]:
    """Weibull 极大似然：形状 β 满足 Σxᵝln x/Σxᵝ − 1/β − mean(ln x) = 0（对 β 单调），尺度 η = (mean xᵝ)^{1/β}。"""
    x = np.asarray(x, float)
    if x.size < 3 or np.any(x <= 0):
        raise StatsError("Weibull 拟合要求至少 3 个正数")
    if np.ptp(x) == 0:
        raise StatsError("数据全部相同（没有波动），无法拟合 Weibull 分布；分布拟合可能不合适，请检查数据是否被取整或录入有误")
    s = x / x.max()
    ls = np.log(s)

    def g(b):
        w = s ** b
        return float(np.sum(w * ls) / np.sum(w)) - 1 / b - float(ls.mean())

    lo, hi = 1e-3, 1.0
    while g(hi) < 0 and hi < 1e4:
        hi *= 2
    for _ in range(200):
        mid = math.sqrt(lo * hi)
        if g(mid) < 0:
            lo = mid
        else:
            hi = mid
        if hi / lo < 1 + 1e-12:
            break
    beta = math.sqrt(lo * hi)
    eta = float(np.mean(s ** beta)) ** (1 / beta) * x.max()
    return beta, eta


def t_chart(times, dist: str = "weibull", rules: Any = "we", phase1: Any = None, mu: Optional[float] = None,
            exclude: Optional[Sequence[int]] = None, labels=None) -> Dict[str, Any]:
    t = np.asarray(times, float)
    keep = np.isfinite(t)
    lab = [l for l, k in zip(_labels(labels, len(t)), keep) if k]
    t = t[keep]
    if t.size < 3:
        raise StatsError("T 图至少需要 3 个有效值")
    if (t <= 0).any():
        raise StatsError("两次事件之间的时间须为正数（有 0 时可以加一个很小的数，或改用 G 图）")
    n = t.size
    _limit_n(n)
    if dist == "transform":
        from .control import individuals
        y = t ** (1 / 3.6)
        out = individuals(y, rules, phase1, None, None, labels=lab, exclude=exclude)
        out["panels"][0].update(zh="时间的 x^(1/3.6) 变换值", en="Time transformed x^(1/3.6)")
        out["estimates"].update(transform="x^(1/3.6)", dist="transform")
        return out
    m = _phase(n, phase1)
    ex = _excl(exclude, n)
    base = _base_mask(n, m, ex, need=3)
    if dist == "weibull":
        beta, eta = weibull_mle(t[base])
        q = lambda a: eta * (-math.log(1 - a)) ** (1 / beta)
        est = {"shape": r(beta), "scale": r(eta)}
        mz, me = f"Weibull 概率限（形状 {beta:.3g}，尺度 {eta:.4g}）", f"Weibull probability limits (shape {beta:.3g}, scale {eta:.4g})"
    elif dist == "exponential":
        theta = float(mu) if mu is not None else float(t[base].mean())
        q = lambda a: -theta * math.log(1 - a)
        est = {"mean_time": r(theta), "mean_known": mu is not None}
        mz, me = f"指数分布概率限（平均间隔 {theta:.4g}）", f"exponential probability limits (mean {theta:.4g})"
    else:
        raise StatsError("T 图的分布须为 weibull、exponential 或 transform")
    cl, ucl, lcl = q(0.5), q(1 - ALPHA3 / 2), q(ALPHA3 / 2)
    tests = _only(rules, (1, 2))
    exl = np.flatnonzero(ex).tolist()
    pn = _panel("T", "两次事件之间的时间", "Time between events", t, cl, ucl, lcl, (ucl - cl) / 3, tests, lab, m,
                exclude=exl)
    _prob_rule1(pn, "Weibull 分布" if dist == "weibull" else "指数分布")
    pn["tests_note"] = ("T 图只套用规则 1 和规则 2；低于中心线的连串表示事件变频繁",
                        "Only rules 1 and 2 apply on a T chart; a run below the centre line means events became more frequent")
    est.update(center=r(cl), center_label="中位数", limits=mz, limits_en=me, dist=dist, n_points=n, phase1=m,
               n_excluded=int(ex.sum()), n_base=int(base.sum()))
    tb = t[base]
    if np.ptp(tb) == 0:
        est["notes"] = ["分布拟合可能不合适：用来估计的时间间隔全部相同（数据没有波动），而指数分布的间隔本应有很大波动"
                        "（标准差等于均值）；控制限只是形式上算出来的，请检查数据是否被取整或录入有误。"]
        est["notes_en"] = ["The distribution fit may be inappropriate: all time gaps used for estimation are identical (no variation), "
                           "whereas exponential gaps vary a lot (SD equals the mean); the limits are only formal. Check for rounding or entry errors."]
    elif dist == "exponential" and tb.size >= 5 and float(np.std(tb, ddof=1) / np.mean(tb)) < 0.3:
        cv = float(np.std(tb, ddof=1) / np.mean(tb))
        est["notes"] = [f"分布拟合可能不合适：时间间隔的变异系数只有 {cv:.2f}，远小于指数分布的 1，间隔比指数分布规则得多；可改用 Weibull。"]
        est["notes_en"] = [f"The exponential fit may be inappropriate: the coefficient of variation of the gaps is only {cv:.2f}, far below the "
                           "exponential's 1, so the gaps are much more regular; consider the Weibull option."]
    return {"panels": [pn], "estimates": est}


# ------------------------------------------------------------------ 非参数图
@lru_cache(maxsize=None)
def signrank_dist(n: int) -> Tuple[Tuple[int, ...], Tuple[float, ...]]:
    """无结时 SR = 2T⁺ − n(n+1)/2 的精确分布（T⁺ 为正号秩和；动态规划数子集和）。"""
    if not 1 <= n <= 60:
        raise StatsError("Wilcoxon 符号秩图的子组大小须在 1 到 60 之间")
    tot = n * (n + 1) // 2
    cnt = np.zeros(tot + 1)
    cnt[0] = 1
    for k in range(1, n + 1):
        cnt[k:] = cnt[k:] + cnt[:-k].copy()
    prob = cnt / cnt.sum()
    return tuple(2 * t - tot for t in range(tot + 1)), tuple(float(v) for v in prob)


def _two_sided_limit(vals: Sequence[int], prob: Sequence[float], alpha: float) -> Tuple[float, float]:
    """最小的 c（c > 0）使 P(|S| ≥ c) ≤ α；返回（c, 实际误报率）。都达不到时取最大值 c_max（误报率 = P(|S| = c_max)）。"""
    v = np.abs(np.asarray(vals, float))
    pr = np.asarray(prob, float)
    for c in sorted(set(v[v > 0].tolist())):
        a = float(pr[v >= c - 1e-9].sum())
        if a <= alpha:
            return c, a
    c = float(v.max())
    return c, float(pr[v >= c - 1e-9].sum())


def _arl_cycle(a: Sequence[float]) -> Optional[float]:
    """各点误报率依次为 a₁…a_k（独立）、按这个顺序循环重复时，从第 1 点起的平均运行长度：
    ARL = Σ_{t=1}^{k} Π_{i<t}(1 − aᵢ) / (1 − Π_{i≤k}(1 − aᵢ))。"""
    a = [float(v) for v in a if v == v]
    if not a:
        return None
    surv, s_ = 1.0, 0.0
    for v in a:
        s_ += surv
        surv *= 1 - v
    return s_ / (1 - surv) if surv < 1 else None


def _np_alpha_theta_estimated(kind: str, n1: int, n: int, alpha: float, reps: int = 40000, seed: int = 20261222):
    """θ₀ 由第一阶段 n1 个观测的中位数估计时，第二阶段单个子组（大小 n）的平均误报率（把 θ̂ 的误差算在内）。

    给定 θ₀ 时误报率就是精确分布给出的 α；θ₀ 是估计的时，所有第二阶段子组都和同一个 θ̂ 比较，
    实际误报率偏高（复核：20 个子组、n = 10 时第二阶段实际 0.00300，按精确分布显示 0.00195）。
    符号图只用到观测与 θ̂ 的大小关系：对连续分布这个值与分布无关，用 Beta-二项分布直接算出；
    Wilcoxon 图还依赖分布形状，这里按正态模拟，只是近似。返回 (平均误报率, 模拟标准误)。"""
    if n < 2 or n1 < 2 or n > 60:
        return None
    if kind == "sign":
        # 精确：U = F(θ̂) 近似服从 Beta(a, a)，a = (n1 + 1)/2（n1 为奇数时精确）；给定 U 时正号个数 ~ 二项(n, U)，
        # 对 U 积分得 Beta-二项分布：P(J = j) = C(n, j)·B(a + j, a + n − j)/B(a, a)
        a = (n1 + 1) / 2.0
        lb = lambda x, y: math.lgamma(x) + math.lgamma(y) - math.lgamma(x + y)
        bvals = [2 * j - n for j in range(n + 1)]
        bp = [math.comb(n, j) / 2 ** n for j in range(n + 1)]
        c, _ = _two_sided_limit(bvals, bp, alpha)
        tot = sum(math.comb(n, j) * math.exp(lb(a + j, a + n - j) - lb(a, a)) for j in range(n + 1) if abs(2 * j - n) >= c - 1e-9)
        return float(tot), 0.0
    rng = np.random.default_rng(seed)
    reps = int(min(reps, max(2000, 20_000_000 // max(n1, 1))))
    th = np.median(rng.standard_normal((reps, n1)), axis=1)
    d = rng.standard_normal((reps, n)) - th[:, None]
    if kind == "sign":
        val = np.sum(np.sign(d), axis=1)
        bvals = [2 * j - n for j in range(n + 1)]
        bp = [math.comb(n, j) / 2 ** n for j in range(n + 1)]
        c, _ = _two_sided_limit(bvals, bp, alpha)
    else:
        rk = np.argsort(np.argsort(np.abs(d), axis=1), axis=1) + 1
        val = np.sum(np.sign(d) * rk, axis=1)
        vals, pr = signrank_dist(n)
        c, _ = _two_sided_limit(vals, pr, alpha)
    hit = np.abs(val) >= c - 1e-9
    a = float(hit.mean())
    return a, math.sqrt(max(a * (1 - a), 1e-12) / reps)


def nonparametric_chart(x, groups=None, size=None, kind: str = "sign", theta0: Optional[float] = None,
                        alpha: float = ALPHA3, phase1: Any = None, exclude: Optional[Sequence[int]] = None,
                        partial: str = "drop") -> Dict[str, Any]:
    """符号图 / Wilcoxon 符号秩图（Amin、Reynolds & Bakir 1995；Bakir 2004）。
    给定目标中位数 θ₀ 时控制限只来自精确分布、不从数据估计任何量，所以没有第一阶段，整张图都是监控；
    θ₀ 留空时用前 phase1 个子组（剔除点除外）的中位数估计 θ₀。
    与 θ₀ 相等的值不计（有效子组大小 n_eff 因此可能变小）；n_eff = 1 的子组任何结果都“达到控制限”（误报率 1），不判异。"""
    info: Dict[str, Any] = {}
    subs, lab = _subgroups(x, groups, size, partial, info)
    k = len(subs)
    _limit_n(k)
    m = _phase(k, phase1, "子组")
    phase1_ignored = None
    if theta0 is not None and m:
        phase1_ignored, m = m, None              # 给定 θ₀：没有要估计的量，不分第一 / 第二阶段
    ex = _excl(exclude, k)
    base = _base_mask(k, m, ex, unit="子组")
    th = float(theta0) if theta0 is not None else float(np.median(np.concatenate([s for s, b in zip(subs, base) if b])))
    stat, ucl, lcl, act, neff = [], [], [], [], []
    ties = 0
    for s in subs:
        dlt = s - th
        dlt = dlt[np.abs(dlt) > 1e-12]          # 与 θ₀ 相等的值不计（符号检验的惯例）
        nn = dlt.size
        neff.append(nn)
        if nn <= 1:                              # n_eff = 0 或 1：无法控制误报率（n_eff = 1 时误报率为 1），不判异
            stat.append(float(np.sum(np.sign(dlt))) if nn else 0.0)
            ucl.append(np.nan); lcl.append(np.nan); act.append(np.nan); continue
        if kind == "sign":
            val = float(np.sum(np.sign(dlt)))
            bvals = [2 * j - nn for j in range(nn + 1)]
            bp = [math.comb(nn, j) / 2 ** nn for j in range(nn + 1)]
            c, a = _two_sided_limit(bvals, bp, alpha)
        elif kind == "wilcoxon":
            a_ = np.abs(dlt)
            order = np.argsort(a_)
            ranks = np.empty(nn)
            ranks[order] = np.arange(1, nn + 1)
            for u in np.unique(a_):                 # 结用平均秩
                idx = a_ == u
                if idx.sum() > 1:
                    ranks[idx] = ranks[idx].mean()
                    ties += 1
            val = float(np.sum(np.sign(dlt) * ranks))
            vals, pr = signrank_dist(nn)
            c, a = _two_sided_limit(vals, pr, alpha)
        else:
            raise StatsError("非参数图须为 sign 或 wilcoxon")
        stat.append(val); ucl.append(c); lcl.append(-c); act.append(a)
    stat = np.array(stat)
    ucl_a, lcl_a = np.array(ucl, float), np.array(lcl, float)
    hit = np.isfinite(ucl_a) & ((stat >= ucl_a - 1e-9) | (stat <= lcl_a + 1e-9))
    exl = np.flatnonzero(ex).tolist()
    nm = ("符号统计量 SN", "Sign statistic SN") if kind == "sign" else ("符号秩统计量 SR", "Signed-rank statistic SR")
    pn = _panel_custom("SN" if kind == "sign" else "SR", nm[0], nm[1], stat, 0.0, ucl_a, lcl_a, lab, m, hit,
                       "统计量达到或超过控制限（精确分布）", "statistic at or beyond the limit (exact distribution)", exl)
    small = [str(lab[i]) for i, v in enumerate(neff) if v <= 1]
    if small:
        pn["not_computable"] = small
    acts = np.array([a for a in act if a == a])
    a_mean = float(np.mean(acts)) if acts.size else float("nan")
    varying = acts.size > 0 and float(np.ptp(acts)) > 1e-12
    arl = _arl_cycle(act) if acts.size else None
    ns = np.array([s.size for s in subs])
    # 两种统计量最极端的取值（全正或全负）双侧概率都是 2·0.5^n：n_eff 小于这个值时误报率无法压到名义值以下
    nmin_ctrl = next((nn for nn in range(2, 61) if 2 * 0.5 ** nn <= alpha), None)
    over = sorted({int(v) for v, a in zip(neff, act) if a == a and a > alpha + 1e-12})
    est_th = None
    if theta0 is None and kind in ("sign", "wilcoxon"):
        n_typ = int(np.bincount(ns).argmax())
        est_th = _np_alpha_theta_estimated(kind, int(sum(s.size for s, b in zip(subs, base) if b)), n_typ, alpha)
    return {"panels": [pn], "subgroups": info, "estimates": {
        "alpha_theta_estimated": r(est_th[0]) if est_th else None,
        "alpha_theta_estimated_se": r(est_th[1]) if est_th else None,
        "alpha_theta_estimated_note": (("符号图只用到大小关系，对连续分布与分布无关" if kind == "sign"
                                        else "按正态分布计算的近似（Wilcoxon 图还依赖分布形状）") if est_th else None),
        "theta0": r(th), "theta0_known": theta0 is not None, "kind": kind, "alpha_target": alpha,
        "alpha_actual": r(a_mean), "alpha_actual_varies": bool(varying),
        "alpha_actual_range": [r(float(acts.min())), r(float(acts.max()))] if acts.size else None,
        "arl0": r(1 / a_mean) if a_mean > 0 and not varying else None,
        "arl0_sequence": r(arl) if arl is not None else None,
        "n_eff": [int(v) for v in neff], "n_eff_range": [int(min(neff)), int(max(neff))],
        "not_evaluated": small, "n_eff_over_alpha": over, "n_eff_needed": nmin_ctrl, "ties": int(ties),
        "n_zero": int(ns.sum() - sum(neff)),
        "phase1_ignored": phase1_ignored,
        "n_subgroups": k, "subgroup_size_range": [int(ns.min()), int(ns.max())], "n_points": int(ns.sum()),
        "phase1": m, "n_excluded": int(ex.sum()), "n_base": int(base.sum())}}
