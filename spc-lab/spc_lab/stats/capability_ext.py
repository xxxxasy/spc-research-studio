"""过程能力的扩展分析（第 3 轮）：能力指数置信区间、非正态能力（分布拟合 / Johnson）、能力六合图、合理子组检验。

1. 置信区间（conf 可选，双侧区间或单侧下限）
   - Cp、Pp：卡方法 Ĉ·√(χ²_{α/2,ν}/ν) ~ Ĉ·√(χ²_{1−α/2,ν}/ν)（Kane 1986；Montgomery《统计质量控制导论》8.3.6）。
     Pp 的 ν = N − 1；Cp 的 ν 是组内标准差估计量的“有效自由度”：
       合并标准差 Sp：ν = Σ(nᵢ − 1)（卡方分布的自由度）；
       R̄/d₂、S̄/c₄、MR̄/d₂ 等：按 Patnaik (1949) 的卡方近似 ν ≈ 1/(2·CV²)，CV 为估计量的变异系数：
         R̄/d₂：Var(R) = d₃²σ²；S̄/c₄：Var(s) = (1 − c₄²)σ²；
         MR̄/d₂（相邻移动极差相关）：Var(MR̄) = [m·v + 2(m − 1)·c]/m²，m = n − 1，v = 2 − 4/π，
         c = (4/π)(√3/2 + ½·asin ½) − 4/π（|U|、|V| 的协方差，U、V 相关系数 −½；Cryer & Ryan 1990 的思路），
         大样本时 ν ≈ 0.605(n − 1)；移动极差中位数：用样本中位数的渐近方差（忽略相关），是粗略近似。
   - Cpk、Ppk：Bissell (1990) 的正态近似 Ĉpk ± z·√(1/(9N) + Ĉpk²/(2ν))（第一项来自均值的方差 σ²/N）。
   - Cpm：Boyles (1991) 的卡方近似，ν = N(1 + a²)²/(1 + 2a²)，a = (x̄ − T)/s。
2. 非正态能力：分布按 MLE 拟合（distfit），指数用百分位法（ISO 22514-2:2017；Clements 1989）：
     Pp = (USL − LSL)/(X₀.₉₉₈₆₅ − X₀.₀₀₁₃₅)，PPU = (USL − X₀.₅)/(X₀.₉₉₈₆₅ − X₀.₅)，PPL = (X₀.₅ − LSL)/(X₀.₅ − X₀.₀₀₁₃₅)；
   另给 Z 值法（与预期不合格品率等价）：PPU = Φ⁻¹(F(USL))/3，PPL = Φ⁻¹(1 − F(LSL))/3。预期 PPM 由拟合分布直接算。
3. 能力六合图（六幅图的常见布局）：X̄ 图（或单值图）、R / S 图（或移动极差图）、最后 25 个子组、
   能力直方图（组内、整体正态曲线）、正态概率图（含 AD 检验）、能力图（组内 / 整体 ±3σ 区间与规格限）和汇总表。
   控制图用与能力分析相同的组内标准差：X̄ 限 x̿ ± 3σ/√nᵢ；R 图 d₂σ ± 3d₃σ；S 图 c₄σ ± 3σ√(1 − c₄²)。
   子组大小 ≤ 8 时用 R 图，否则用 S 图（常用的经验分界）。
4. 合理子组检验：单因子方差分析（子组间 vs 子组内）、方差分量、子组均值的移动极差估计、
   X̄ 图上超限点占比（理想情形约 0.27%）与二项检验，以及子组内相邻值的自相关。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ._util import StatsError, clean, job_progress, r
from .capability import split_subgroups
from .constants import c4, d2, d3_exact
from .dist import binom_sf, chi2_ppf, f_sf, norm_ppf
from .normality import anderson_darling, probability_plot
from . import distfit

P_LO, P_MID, P_HI = 0.00134989803163, 0.5, 0.99865010196837   # Φ(−3)、½、Φ(3)


# d₃(n) 在这里总用数值积分值（不取三位小数的表值），见 constants.d3_exact
d3 = d3_exact


# ---------------------------------------------------------------- 组内标准差的有效自由度
def within_df(method: str, subs: Optional[List[np.ndarray]], n_single: int) -> Dict[str, Any]:
    """返回 {df, how}。method 为 sigma_within 返回的 method 键（pooled / rbar / sbar / mr / median_mr）。"""
    if method == "pooled":
        return {"df": float(sum(len(s) - 1 for s in subs if len(s) >= 2)), "how": "Σ(nᵢ − 1)"}
    if method in ("rbar", "sbar"):
        # 与 sigma.py 一致的逆方差加权：每个子组的估计量 CV² 为 (d₃/d₂)² 或 (1 − c₄²)/c₄²，
        # 加权平均的 CV² = 1/Σ(1/CVᵢ²)，于是 ν = Σ(1/CVᵢ²)/2。
        ss = [s for s in subs if len(s) >= 2]
        if method == "rbar":
            info = sum((d2(len(s)) / d3(len(s))) ** 2 for s in ss)
        else:
            info = sum(c4(len(s)) ** 2 / (1 - c4(len(s)) ** 2) for s in ss)
        return {"df": info / 2, "how": "Patnaik 近似 1/(2·CV²)"}
    m = max(n_single - 1, 1)
    if method == "mr":
        v = 2 - 4 / math.pi
        c = (4 / math.pi) * (math.sqrt(3) / 2 + 0.5 * math.asin(0.5)) - 4 / math.pi
        var = (m * v + 2 * (m - 1) * c) / m ** 2
        cv2 = var / (4 / math.pi)
        return {"df": 1 / (2 * cv2), "how": "Patnaik 近似（相邻移动极差相关）"}
    if method == "median_mr":
        med = math.sqrt(2) * 0.6744897501960817
        dens = math.sqrt(2) * math.exp(-0.5 * 0.6744897501960817 ** 2) / math.sqrt(2 * math.pi)
        cv2 = 1 / (4 * m * dens ** 2) / med ** 2
        return {"df": 1 / (2 * cv2), "how": "中位数渐近方差（粗略）"}
    raise StatsError("未知的组内标准差方法")


def _chi_ci(est: Optional[float], nu: float, alpha: float, lower_only: bool):
    if est is None or not nu > 0:
        return None
    if lower_only:
        return [est * math.sqrt(float(chi2_ppf(alpha, nu)) / nu), None]
    return [est * math.sqrt(float(chi2_ppf(alpha / 2, nu)) / nu), est * math.sqrt(float(chi2_ppf(1 - alpha / 2, nu)) / nu)]


def _bissell(est: Optional[float], N: int, nu: float, alpha: float, lower_only: bool):
    if est is None or not nu > 0:
        return None
    z = float(norm_ppf(1 - (alpha if lower_only else alpha / 2)))
    se = math.sqrt(1 / (9 * N) + est ** 2 / (2 * nu))
    return [est - z * se, None if lower_only else est + z * se]


def ci_table(*, N: int, mean: float, so: float, nu_within: float, within: Dict[str, Optional[float]],
             overall: Dict[str, Optional[float]], cpm: Optional[float], target: Optional[float],
             conf: float = 0.95, bound: str = "two") -> Dict[str, Any]:
    """within = {Cp, Cpk}，overall = {Pp, Ppk}。bound = two（双侧区间）或 lower（单侧下限）。"""
    alpha = 1 - conf
    lo = bound == "lower"
    rows = []

    def add(name, est, ci, method):
        rows.append({"index": name, "estimate": r(est, 4), "lower": r(ci[0], 4) if ci and ci[0] is not None else None,
                     "upper": r(ci[1], 4) if ci and ci[1] is not None else None, "method": method})
    add("Cp", within.get("Cp"), _chi_ci(within.get("Cp"), nu_within, alpha, lo), f"卡方，ν = {nu_within:.1f}")
    add("Cpk", within.get("Cpk"), _bissell(within.get("Cpk"), N, nu_within, alpha, lo), f"Bissell 正态近似，N = {N}，ν = {nu_within:.1f}")
    add("Pp", overall.get("Pp"), _chi_ci(overall.get("Pp"), N - 1, alpha, lo), f"卡方，ν = {N - 1}")
    add("Ppk", overall.get("Ppk"), _bissell(overall.get("Ppk"), N, N - 1, alpha, lo), f"Bissell 正态近似，ν = {N - 1}")
    if cpm is not None and target is not None:
        a = (mean - target) / so
        nu = N * (1 + a * a) ** 2 / (1 + 2 * a * a)
        add("Cpm", cpm, _chi_ci(cpm, nu, alpha, lo), f"Boyles 卡方近似，ν = {nu:.1f}")
    return {"conf": conf, "bound": bound, "rows": rows,
            "method_note": {"zh": "Cp、Pp、Cpm 用卡方法，Cpk、Ppk 用 Bissell (1990) 正态近似；Cp、Cpk 的自由度是组内标准差估计量的有效自由度",
                            "en": "Cp, Pp and Cpm use the chi-square method; Cpk and Ppk use Bissell's (1990) normal approximation; "
                                  "Cp and Cpk use the effective degrees of freedom of the within-subgroup SD estimator"}}


# ---------------------------------------------------------------- 非正态能力
def _pct_indices(q_lo: float, q_mid: float, q_hi: float, lsl, usl) -> Dict[str, Optional[float]]:
    pp = (usl - lsl) / (q_hi - q_lo) if lsl is not None and usl is not None else None
    ppu = (usl - q_mid) / (q_hi - q_mid) if usl is not None else None
    ppl = (q_mid - lsl) / (q_mid - q_lo) if lsl is not None else None
    ppk = min(v for v in (ppu, ppl) if v is not None)
    return {"Pp": pp, "PPL": ppl, "PPU": ppu, "Ppk": ppk}


def _z_indices(F_lsl, S_usl, lsl, usl) -> Dict[str, Optional[float]]:
    zu = float(-norm_ppf(S_usl)) if usl is not None else None      # Φ⁻¹(F(USL))，上尾用 sf 保精度
    zl = float(-norm_ppf(F_lsl)) if lsl is not None else None
    ppu = zu / 3 if zu is not None and math.isfinite(zu) else (None if zu is None else (math.inf if zu > 0 else -math.inf))
    ppl = zl / 3 if zl is not None and math.isfinite(zl) else (None if zl is None else (math.inf if zl > 0 else -math.inf))
    pp = (zu + zl) / 6 if zu is not None and zl is not None and math.isfinite(zu + zl) else None
    ppk = min(v for v in (ppu, ppl) if v is not None)
    return {"Pp": pp, "PPL": ppl, "PPU": ppu, "Ppk": ppk}


def _boot_tail(x: np.ndarray, dist: str, lsl: Optional[float], usl: Optional[float], seed: int = 20261222,
               budget_s: float = 1.0, level: float = 0.90) -> Optional[Dict[str, Any]]:
    """预期 ppm 与 Ppk（百分位法）的自助区间：有放回重抽数据，按同一分布族重新拟合。

    尾部 ppm 是拟合分布在规格限处的外推，点估计的误差往往是数量级的（复核：lognormal(0, 0.5)、n = 300，
    自动选分布后 ppm 估计 / 真实的 10%–90% 分位数为 0.46–8.6；gamma 数据为 0.2–5.1）。
    区间固定了所选的分布族，不含"选哪个分布"本身的不确定性，所以仍偏窄。重抽次数按耗时自动定（30–200 次）。"""
    import time as _time
    rng = np.random.default_rng(seed)
    t0 = _time.time()
    ppm, ppk = [], []
    B_max, n = 200, x.size
    for b in range(B_max):
        if b % 10 == 0:
            job_progress(min(1.0, (_time.time() - t0) / max(budget_s, 1e-3)), f"自助重抽估计 ppm 区间（{b} 次）")
        xb = x[rng.integers(n, size=n)]
        try:
            prm = distfit.fit(dist, xb)
            F = float(distfit.cdf(dist, prm, lsl)) if lsl is not None else 0.0
            S = float(distfit.sf(dist, prm, usl)) if usl is not None else 0.0
            ql, qm, qh = (float(v) for v in distfit.ppf(dist, prm, [P_LO, P_MID, P_HI]))
            k = _pct_indices(ql, qm, qh, lsl, usl)["Ppk"]
        except (StatsError, ValueError, FloatingPointError, ZeroDivisionError, OverflowError):
            continue
        if math.isfinite(F + S):
            ppm.append((F + S) * 1e6)
            if k is not None and math.isfinite(k):
                ppk.append(k)
        if b >= 29 and _time.time() - t0 > budget_s:
            break
    if len(ppm) < 20:
        return None
    a = (1 - level) / 2
    q = lambda v: [r(float(np.quantile(v, a)), 4), r(float(np.quantile(v, 1 - a)), 4)]
    return {"level": level, "n_boot": len(ppm), "total": q(ppm), "Ppk": q(ppk) if len(ppk) >= 20 else None,
            "note": {"zh": f"自助区间（{len(ppm)} 次重抽、同一分布族重新拟合）：不含选择分布本身的不确定性，尾部外推的真实误差通常更大",
                     "en": f"Bootstrap interval ({len(ppm)} resamples, same family refitted); it ignores the uncertainty of choosing the "
                           "distribution, so the real error of the tail extrapolation is usually larger"}}


def nonnormal_capability(x, lsl: Optional[float] = None, usl: Optional[float] = None, dist: str = "auto",
                         dists: Optional[List[str]] = None) -> Dict[str, Any]:
    """非正态过程能力。dist = auto（按 A² 选最好的分布）或某个分布名。"""
    x = clean(x, min_n=8)
    if lsl is None and usl is None:
        raise StatsError("请至少给出规格下限或上限")
    if lsl is not None and usl is not None and not lsl < usl:
        raise StatsError("规格下限须小于上限")
    from ..engine import jobctl
    with jobctl.scope(0.0, 0.75):
        ident = distfit.identify(x, dists)
    chosen = ident["best"] if dist == "auto" else dist
    fit = next((f for f in ident["fits"] if f["dist"] == chosen), None)
    if fit is None:
        reason = next((s["reason"] for s in ident["skipped"] if s["dist"] == chosen), "该分布不适用")
        raise StatsError(f"无法拟合所选分布：{reason}")
    prm = fit["params"]
    q_lo, q_mid, q_hi = (float(v) for v in distfit.ppf(chosen, prm, [P_LO, P_MID, P_HI]))
    pct = _pct_indices(q_lo, q_mid, q_hi, lsl, usl)
    F_lsl = float(distfit.cdf(chosen, prm, lsl)) if lsl is not None else 0.0
    S_usl = float(distfit.sf(chosen, prm, usl)) if usl is not None else 0.0
    zi = _z_indices(F_lsl, S_usl, lsl, usl)
    n = x.size
    obs_b = float(np.mean(x < lsl)) * 1e6 if lsl is not None else 0.0
    obs_a = float(np.mean(x > usl)) * 1e6 if usl is not None else 0.0
    # 直方图 + 拟合密度、概率图（拟合分布的分位数）
    lo_ = min([x.min()] + [v for v in (lsl, usl) if v is not None])
    hi_ = max([x.max()] + [v for v in (lsl, usl) if v is not None])
    bins = int(min(40, max(6, math.ceil(math.log2(n) + 1) * 1.5)))
    counts, edges = np.histogram(x, bins=bins)
    span = hi_ - lo_ or 1.0
    grid = np.linspace(lo_ - 0.08 * span, hi_ + 0.08 * span, 161)
    dens = np.exp(distfit.logpdf(chosen, prm, grid))
    dens = np.where(np.isfinite(dens), dens, 0.0)
    scale = n * (edges[1] - edges[0])
    xs = np.sort(x)
    pp_ = (np.arange(1, n + 1) - 0.3) / (n + 0.4)
    idx = np.unique(np.linspace(0, n - 1, min(n, 1500)).round().astype(int))
    fq = distfit.ppf(chosen, prm, pp_[idx])

    def rd(d):
        return {k: (r(v, 4) if v is not None and math.isfinite(v) else (None if v is None else ("∞" if v > 0 else "−∞")))
                for k, v in d.items()}
    with jobctl.scope(0.75, 1.0):
        boot = _boot_tail(x, chosen, lsl, usl)
    ranking = [{"dist": f["dist"], "name": f["name"], "name_en": f["name_en"], "A2": r(f["A2"], 4), "p": r(f["p"], 4) if f["p"] is not None else None,
                "p_text": f["p_text"], "lrt_p": r(f.get("lrt_p"), 4) if f.get("lrt_p") is not None else None,
                "params": distfit.rounded_params(f["params"]), "loglik": r(f["loglik"], 6)} for f in ident["fits"]]
    return {
        "n": int(n), "spec": {"lsl": lsl, "usl": usl}, "dist": chosen, "dist_name": {"zh": fit["name"], "en": fit["name_en"]},
        "auto": dist == "auto", "params": distfit.rounded_params(prm), "A2": r(fit["A2"], 4), "p": r(fit["p"], 4) if fit["p"] is not None else None,
        "p_text": fit["p_text"], "ranking": ranking, "skipped": ident["skipped"],
        "percentiles": {"p00135": r(q_lo), "p50": r(q_mid), "p99865": r(q_hi)},
        "indices": {"percentile": rd(pct), "z": rd(zi)},
        "ppm": {"observed": {"below": r(obs_b), "above": r(obs_a), "total": r(obs_b + obs_a)},
                "expected": {"below": r(F_lsl * 1e6), "above": r(S_usl * 1e6), "total": r((F_lsl + S_usl) * 1e6)},
                "expected_boot": boot},
        "mean": r(float(x.mean())), "sd": r(float(np.std(x, ddof=1))), "median": r(float(np.median(x))),
        "histogram": {"edges": [r(v) for v in edges], "counts": counts.tolist(), "grid": [r(v) for v in grid],
                      "fit": [r(v * scale, 5) for v in dens]},
        "probplot": {"x": [r(v) for v in xs[idx]], "fitted": [r(v) for v in fq], "p": [r(v, 5) for v in pp_[idx]]},
        "method_note": {"zh": "指数用百分位法（ISO 22514-2；Clements 1989）：用拟合分布的 0.135%、50%、99.865% 分位数代替 μ ± 3σ",
                        "en": "Indices by the percentile method (ISO 22514-2; Clements 1989): the fitted 0.135%, 50% and 99.865% "
                              "percentiles replace μ ± 3σ"},
    }


# ---------------------------------------------------------------- 能力六合图
def _subgroups(raw: np.ndarray, groups, size) -> List[np.ndarray]:
    subs = split_subgroups(raw, groups, size)
    return [s for s in subs if s.size]


def sixpack(x, lsl: Optional[float] = None, usl: Optional[float] = None, target: Optional[float] = None,
            groups: Optional[Sequence] = None, size: Optional[int] = None, within: str = "auto",
            conf: float = 0.95) -> Dict[str, Any]:
    from .capability import capability
    raw = np.asarray(x, dtype=float)
    cap = capability(raw, lsl, usl, target, groups=groups, size=size, within=within, conf=conf)
    sw = float(cap["sd_within"])
    subs = _subgroups(raw, groups, size)
    single = cap["subgroups"] is None
    charts: Dict[str, Any] = {}
    if single:
        y = raw[np.isfinite(raw)]
        mr = np.abs(np.diff(y))
        cl = float(y.mean())
        flags = [int(i) for i in np.nonzero((y > cl + 3 * sw) | (y < cl - 3 * sw))[0]]
        charts["top"] = {"kind": "I", "values": [r(v) for v in y], "cl": r(cl), "ucl": [r(cl + 3 * sw)] * y.size,
                         "lcl": [r(cl - 3 * sw)] * y.size, "flags": flags}
        d2_, d3_ = d2(2), d3(2)
        ucl = (d2_ + 3 * d3_) * sw
        charts["bottom"] = {"kind": "MR", "values": [None] + [r(v) for v in mr], "cl": r(d2_ * sw), "ucl": [r(ucl)] * y.size,
                            "lcl": [0.0] * y.size, "flags": [int(i) + 1 for i in np.nonzero(mr > ucl)[0]]}
        last = [[r(v)] for v in y[-25:]]
        last_idx = list(range(max(1, y.size - 24), y.size + 1))
    else:
        means = np.array([s.mean() for s in subs])
        ns = np.array([s.size for s in subs])
        cl = float(np.sum(means * ns) / ns.sum())
        ucl, lcl = cl + 3 * sw / np.sqrt(ns), cl - 3 * sw / np.sqrt(ns)
        charts["top"] = {"kind": "Xbar", "values": [r(v) for v in means], "cl": r(cl), "ucl": [r(v) for v in ucl],
                         "lcl": [r(v) for v in lcl], "flags": [int(i) for i in np.nonzero((means > ucl) | (means < lcl))[0]]}
        use_s = ns.max() > 8
        if use_s:
            vals = np.array([np.std(s, ddof=1) if s.size > 1 else np.nan for s in subs])
            c4s = np.array([c4(int(m)) if m > 1 else np.nan for m in ns])
            clv = c4s * sw
            u = clv + 3 * sw * np.sqrt(1 - c4s ** 2)
            l_ = np.maximum(clv - 3 * sw * np.sqrt(1 - c4s ** 2), 0)
            kind = "S"
        else:
            vals = np.array([np.ptp(s) if s.size > 1 else np.nan for s in subs])
            d2s = np.array([d2(int(m)) if m > 1 else np.nan for m in ns])
            d3s = np.array([d3(int(m)) if m > 1 else np.nan for m in ns])
            clv = d2s * sw
            u = clv + 3 * d3s * sw
            l_ = np.maximum(clv - 3 * d3s * sw, 0)
            kind = "R"
        charts["bottom"] = {"kind": kind, "values": [r(v) for v in vals], "cl": [r(v) for v in clv], "ucl": [r(v) for v in u],
                            "lcl": [r(v) for v in l_], "flags": [int(i) for i in np.nonzero(np.isfinite(vals) & (vals > u))[0]]}
        last = [[r(v) for v in s] for s in subs[-25:]]
        last_idx = list(range(max(1, len(subs) - 24), len(subs) + 1))
    # 位置图（单值 / X̄）另按西方电气规则（与“质量控制图”页的 we 预设相同）检查非随机模式；
    # 上面的 flags 只是规则 1（超出控制限）
    from .control import _tests as _cc_tests, run_rules as _cc_run_rules
    top = charts["top"]
    tv = np.array([np.nan if v is None else v for v in top["values"]], float)
    tsig = (np.array(top["ucl"], float) - float(top["cl"])) / 3
    we = _cc_tests("we")
    viol = _cc_run_rules(tv, np.full(tv.size, float(top["cl"])), tsig, we, np.array(top["ucl"], float),
                         np.array(top["lcl"], float), we.params)
    top["rules_checked"] = list(we)
    top["rule_flags"] = {str(t): ii for t, ii in viol.items() if t != 1}
    y_all = raw[np.isfinite(raw)]
    try:
        ad = anderson_darling(y_all)
        norm = {"A2": r(ad["A2"]), "p": r(ad["p"], 4)}
    except StatsError:
        norm = None
    mean, so = float(cap["mean"]), float(cap["sd_overall"])
    return {
        "capability": cap, "charts": charts, "last": {"index": last_idx, "values": last},
        "probplot": probability_plot(y_all), "normality": norm,
        "capplot": {"within": [r(mean - 3 * sw), r(mean + 3 * sw)], "overall": [r(mean - 3 * so), r(mean + 3 * so)],
                    "spec": {"lsl": lsl, "usl": usl, "target": target}, "mean": r(mean)},
        "n_out_top": len(charts["top"]["flags"]), "n_out_bottom": len(charts["bottom"]["flags"]),
    }


# ---------------------------------------------------------------- 合理子组检验
def within_lag1_test(subs: Sequence[np.ndarray], n_perm: int = 4000, seed: int = 20261221) -> Optional[Dict[str, Any]]:
    """子组内相邻值的合并一阶自相关 r₁ = Σ d_t·d_{t+1} / Σ d²（d 为减去本子组均值后的值），
    及其在“组内独立（顺序可交换）”下的期望、置换标准误与双侧置换 p 值。只用大小 ≥ 3 的子组。"""
    use = [np.asarray(s, float) for s in subs if np.asarray(s).size >= 3]
    if not use:
        return None
    ds = [s - s.mean() for s in use]
    den = float(sum(np.sum(d * d) for d in ds))
    if den <= 0:
        return None
    num = float(sum(np.sum(d[1:] * d[:-1]) for d in ds))
    r1 = num / den
    expected = -float(sum(np.sum(d * d) / d.size for d in ds)) / den
    rng = np.random.default_rng(seed)
    sims = np.zeros(n_perm)
    for d in ds:                                   # 每个子组各自置换，向量化
        P = np.argsort(rng.random((n_perm, d.size)), axis=1)
        v = d[P]
        sims += np.sum(v[:, 1:] * v[:, :-1], axis=1)
    sims /= den
    se = float(np.std(sims, ddof=1))
    dev = abs(r1 - expected)
    p = float((1 + np.sum(np.abs(sims - expected) >= dev - 1e-12)) / (n_perm + 1))
    return {"r1": r1, "expected_independent": expected, "corrected": r1 - expected, "se": se, "p": p,
            "n_perm": n_perm, "n_subgroups": len(use)}


def rational_subgroups(x, groups: Optional[Sequence] = None, size: Optional[int] = None) -> Dict[str, Any]:
    raw = np.asarray(x, dtype=float)
    subs = [s for s in _subgroups(raw, groups, size) if s.size >= 1]
    if len(subs) < 2 or max(s.size for s in subs) < 2:
        raise StatsError("合理子组检验需要至少 2 个子组，且子组大小至少为 2")
    use = [s for s in subs if s.size >= 2]
    k = len(use)
    if k < 5:
        raise StatsError("子组太少（至少 5 个，建议 20–25 个）")
    ns = np.array([s.size for s in use], dtype=float)
    N = float(ns.sum())
    means = np.array([s.mean() for s in use])
    grand = float(np.sum(means * ns) / N)
    ssb = float(np.sum(ns * (means - grand) ** 2))
    ssw = float(sum(np.sum((s - s.mean()) ** 2) for s in use))
    dfb, dfw = k - 1, int(N - k)
    msb, msw = ssb / dfb, ssw / dfw
    if msw <= 0:
        raise StatsError("子组内没有波动，无法检验")
    F = msb / msw
    pF = float(f_sf(F, dfb, dfw))
    n0 = (N - float(np.sum(ns ** 2)) / N) / (k - 1)
    var_b = max(0.0, (msb - msw) / n0)
    sw = math.sqrt(sum(float(np.sum((s - s.mean()) ** 2)) for s in use) / dfw) / c4(dfw + 1)
    all_ = np.concatenate(use)
    so = float(np.std(all_, ddof=1))
    nbar = float(ns.mean())
    # X̄ 图（组内 σ）上的超限点
    ucl, lcl = grand + 3 * sw / np.sqrt(ns), grand - 3 * sw / np.sqrt(ns)
    out_idx = [int(i) for i in np.nonzero((means > ucl) | (means < lcl))[0]]
    frac = len(out_idx) / k
    p_out = binom_sf(len(out_idx), k, 0.0027) if out_idx else 1.0
    # 子组均值的移动极差 → 子组均值的实际标准差，与组内推算值 σw/√n̄ 比较
    mr = np.abs(np.diff(means))
    sd_means_mr = float(mr.mean()) / d2(2)
    sd_means_expected = sw / math.sqrt(nbar)
    ratio_means = sd_means_mr / sd_means_expected if sd_means_expected > 0 else None
    # 子组内相邻值的自相关（合并）。按各自子组均值中心化后，即使数据独立，r₁ 也偏负：
    # 子组内数值可交换时 E[Σd_t·d_{t+1}] = −SS/n（Moran 1948），所以独立时 E[r₁] = −Σ(SSᵢ/nᵢ)/ΣSSᵢ（等子组即 −1/n）。
    # 用组内随机置换（固定种子）得到独立时 r₁ 的分布，报告偏差校正值和双侧置换 p 值。
    wl = within_lag1_test(use)
    r1 = wl["r1"] if wl else None
    verdict = "ok"
    if frac > 0.2 and (ratio_means or 0) > 2:
        verdict = "not_rational"
    elif frac > 0.05 or pF < 0.001:
        verdict = "check"
    return {
        "k": k, "N": int(N), "sizes": sorted({int(v) for v in ns}), "nbar": r(nbar, 4),
        "anova": {"ss_between": r(ssb), "ss_within": r(ssw), "df_between": dfb, "df_within": dfw,
                  "ms_between": r(msb), "ms_within": r(msw), "F": r(F, 5), "p": r(pF, 4)},
        "var_between": r(var_b), "var_within": r(msw), "icc": r(var_b / (var_b + msw), 4) if var_b + msw > 0 else None,
        "sd_within": r(sw), "sd_overall": r(so), "ratio_overall_within": r(so / sw, 4) if sw > 0 else None,
        "xbar": {"cl": r(grand), "ucl": [r(v) for v in ucl], "lcl": [r(v) for v in lcl], "means": [r(v) for v in means],
                 "out": out_idx, "frac_out": r(frac, 4), "expected_frac": 0.0027, "p_binom": r(p_out, 4)},
        "sd_means_mr": r(sd_means_mr), "sd_means_expected": r(sd_means_expected),
        "ratio_means": r(ratio_means, 4) if ratio_means is not None else None,
        "within_lag1": r(r1, 4) if r1 is not None else None,
        "within_lag1_test": ({k_: r(v_, 4) if isinstance(v_, float) else v_ for k_, v_ in wl.items()} if wl else None),
        "verdict": verdict,
    }
