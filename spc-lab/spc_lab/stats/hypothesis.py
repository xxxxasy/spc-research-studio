"""假设检验：t 检验、比例检验、方差检验、单因子方差分析与常用非参数检验。

每个函数返回一个字典：name（检验名称）、statistic（统计量名称与值）、df、p、estimate、ci、alternative 等，
alternative 取 two-sided（≠）、greater（>）或 less（<）。单侧检验给出单侧置信界（另一端为 None）。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ._util import StatsError, clean, p_from_stat, r
from .dist import (beta_ppf, binom_cdf, binom_pmf, binom_sf, chi2_cdf, chi2_ppf, chi2_sf, f_cdf, f_ppf, f_sf,
                   norm_cdf, norm_ppf, norm_sf, t_cdf, t_ppf, t_sf)

ALT_SIGN = {"two-sided": "≠", "greater": ">", "less": "<"}


def _check_alt(alternative: str, conf: float) -> None:
    if alternative not in ALT_SIGN:
        raise StatsError("备择假设须为 two-sided、greater 或 less")
    if not 0.5 < conf < 1:
        raise StatsError("置信水平须在 0.5 和 1 之间")


def _ci_sym(est: float, se: float, q_two: float, q_one: float, alternative: str) -> List[Optional[float]]:
    if alternative == "two-sided":
        return [est - q_two * se, est + q_two * se]
    if alternative == "greater":
        return [est - q_one * se, None]
    return [None, est + q_one * se]


_STAT_EN = {"事件数": "number of events", "大于假设值的个数": "number of values above the hypothesised median"}


def _result(name: str, stat_name: str, stat: float, p: float, alternative: str, null: str,
            null_en: Optional[str] = None, stat_name_en: Optional[str] = None, **extra) -> Dict[str, Any]:
    """null / null_en：中英文的原假设与备择假设；stat_name_en：统计量的英文名（缺省时与中文名相同，如 t、F）。"""
    out = {"name": name, "statistic": {"name": stat_name, "name_en": stat_name_en or _STAT_EN.get(stat_name, stat_name),
                                       "value": r(stat) if stat is not None else None}, "p": r(p),
           "alternative": alternative, "hypothesis": null, "hypothesis_en": null_en if null_en is not None else null}
    for k, v in extra.items():
        if isinstance(v, (list, tuple)):
            out[k] = [int(u) if isinstance(u, (int, np.integer)) and not isinstance(u, bool)
                      else r(u) if isinstance(u, (float, np.floating)) else u for u in v]
        elif isinstance(v, (np.integer,)):
            out[k] = int(v)
        elif isinstance(v, (float, np.floating)):
            out[k] = r(v)
        else:
            out[k] = v
    return out


# ------------------------------------------------------------------ t 检验
def t_one(x, mu0: float = 0.0, alternative: str = "two-sided", conf: float = 0.95) -> Dict[str, Any]:
    _check_alt(alternative, conf)
    x = clean(x, min_n=2)
    n, m, s = x.size, float(x.mean()), float(np.std(x, ddof=1))
    if s == 0:
        raise StatsError("数据没有波动，无法做 t 检验")
    se = s / math.sqrt(n)
    t = (m - mu0) / se
    df = n - 1
    p = p_from_stat(t_sf(t, df), t_cdf(t, df), alternative)
    a = 1 - conf
    ci = _ci_sym(m, se, float(t_ppf(1 - a / 2, df)), float(t_ppf(1 - a, df)), alternative)
    return _result("单样本 t 检验", "t", t, p, alternative, f"H₀: μ = {mu0:g}；H₁: μ {ALT_SIGN[alternative]} {mu0:g}",
                   f"H₀: μ = {mu0:g}; H₁: μ {ALT_SIGN[alternative]} {mu0:g}", df=df, n=n, estimate=m, sd=s, se=se, ci=ci, conf=conf)


def t_two(x, y, equal_var: bool = False, diff0: float = 0.0, alternative: str = "two-sided",
          conf: float = 0.95) -> Dict[str, Any]:
    """双样本 t 检验，默认不假定方差相等（Welch）。估计值为 μ₁ − μ₂。"""
    _check_alt(alternative, conf)
    x, y = clean(x, "第 1 组", 2), clean(y, "第 2 组", 2)
    n1, n2 = x.size, y.size
    m1, m2 = float(x.mean()), float(y.mean())
    v1, v2 = float(np.var(x, ddof=1)), float(np.var(y, ddof=1))
    if equal_var:
        df = n1 + n2 - 2
        sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / df
        se = math.sqrt(sp2 * (1 / n1 + 1 / n2))
    else:
        a1, a2 = v1 / n1, v2 / n2
        se = math.sqrt(a1 + a2)
        df = (a1 + a2) ** 2 / (a1 ** 2 / (n1 - 1) + a2 ** 2 / (n2 - 1)) if a1 + a2 > 0 else n1 + n2 - 2
    if se == 0:
        raise StatsError("两组数据都没有波动，无法做 t 检验")
    d = m1 - m2
    t = (d - diff0) / se
    p = p_from_stat(t_sf(t, df), t_cdf(t, df), alternative)
    a = 1 - conf
    ci = _ci_sym(d, se, float(t_ppf(1 - a / 2, df)), float(t_ppf(1 - a, df)), alternative)
    return _result("双样本 t 检验" + ("（假定方差相等）" if equal_var else "（Welch，不假定方差相等）"), "t", t, p,
                   alternative, f"H₀: μ₁ − μ₂ = {diff0:g}；H₁: μ₁ − μ₂ {ALT_SIGN[alternative]} {diff0:g}",
                   f"H₀: μ₁ − μ₂ = {diff0:g}; H₁: μ₁ − μ₂ {ALT_SIGN[alternative]} {diff0:g}", df=df, n=[n1, n2], means=[m1, m2], sds=[math.sqrt(v1), math.sqrt(v2)], estimate=d, se=se,
                   ci=ci, conf=conf)


def _pairs(x, y):
    x, y = np.asarray(x, dtype=float).ravel(), np.asarray(y, dtype=float).ravel()
    if x.size != y.size:
        raise StatsError("配对检验的两列长度须相同")
    ok = np.isfinite(x) & np.isfinite(y)
    return x[ok], y[ok]


def t_paired(x, y, diff0: float = 0.0, alternative: str = "two-sided", conf: float = 0.95) -> Dict[str, Any]:
    x, y = _pairs(x, y)
    res = t_one(x - y, diff0, alternative, conf)
    res["name"] = "配对 t 检验"
    res["hypothesis"] = f"H₀: μ_差 = {diff0:g}；H₁: μ_差 {ALT_SIGN[alternative]} {diff0:g}（差 = 第 1 列 − 第 2 列）"
    res["hypothesis_en"] = f"H₀: μ_d = {diff0:g}; H₁: μ_d {ALT_SIGN[alternative]} {diff0:g} (d = column 1 − column 2)"
    return res


# ------------------------------------------------------------------ 比例
def _cp_ci(k: int, n: int, conf: float, alternative: str) -> List[Optional[float]]:
    a = 1 - conf
    if alternative == "two-sided":
        return [beta_ppf(a / 2, k, n - k + 1) if k > 0 else 0.0, beta_ppf(1 - a / 2, k + 1, n - k) if k < n else 1.0]
    if alternative == "greater":
        return [beta_ppf(a, k, n - k + 1) if k > 0 else 0.0, None]
    return [None, beta_ppf(1 - a, k + 1, n - k) if k < n else 1.0]


def prop_one(k: int, n: int, p0: float = 0.5, alternative: str = "two-sided", conf: float = 0.95,
             method: str = "exact") -> Dict[str, Any]:
    """单比例检验：默认精确二项检验（Clopper-Pearson 置信区间），也可选正态近似。"""
    _check_alt(alternative, conf)
    k, n = int(k), int(n)
    if n < 1 or not 0 <= k <= n:
        raise StatsError("事件数须在 0 和试验数之间")
    if not 0 < p0 < 1:
        raise StatsError("假设比例须在 0 和 1 之间")
    ph = k / n
    hyp = f"H₀: p = {p0:g}；H₁: p {ALT_SIGN[alternative]} {p0:g}"
    hyp_en = f"H₀: p = {p0:g}; H₁: p {ALT_SIGN[alternative]} {p0:g}"
    if method == "exact":
        if alternative == "greater":
            p = binom_sf(k, n, p0)
        elif alternative == "less":
            p = binom_cdf(k, n, p0)
        else:
            d = binom_pmf(k, n, p0) * (1 + 1e-7)
            p = min(1.0, sum(binom_pmf(i, n, p0) for i in range(n + 1) if binom_pmf(i, n, p0) <= d))
        return _result("单比例检验（精确二项）", "事件数", k, p, alternative, hyp, hyp_en, n=n, events=k, estimate=ph,
                       ci=_cp_ci(k, n, conf, alternative), conf=conf, ci_method="Clopper-Pearson 精确区间",
                       param_range=[0, 1])
    if method != "normal":
        raise StatsError("方法须为 exact 或 normal")
    z = (ph - p0) / math.sqrt(p0 * (1 - p0) / n)
    p = p_from_stat(norm_sf(z), norm_cdf(z), alternative)
    a = 1 - conf
    if alternative == "two-sided":
        ci = list(_wilson(k, n, float(norm_ppf(1 - a / 2))))
    else:
        lo1, hi1 = _wilson(k, n, float(norm_ppf(1 - a)))
        ci = [lo1, None] if alternative == "greater" else [None, hi1]
    notes = ["置信区间用 Wilson 得分区间（Wald 区间在 0 或全部事件时会塌缩成一点）。"]
    if min(n * p0, n * (1 - p0)) < 5:
        notes.append("n·p₀ 或 n·(1−p₀) 小于 5，正态近似不可靠，建议用精确检验。")
    return _result("单比例检验（正态近似）", "z", z, p, alternative, hyp, hyp_en, n=n, events=k, estimate=ph, ci=ci, conf=conf,
                   ci_method="Wilson 得分区间", param_range=[0, 1], notes=notes)


def _hyper_pmf(a: int, r1: int, c1: int, n: int) -> float:
    def lc(nn, kk):
        return math.lgamma(nn + 1) - math.lgamma(kk + 1) - math.lgamma(nn - kk + 1)
    return math.exp(lc(c1, a) + lc(n - c1, r1 - a) - lc(n, r1))


def fisher_exact(k1: int, n1: int, k2: int, n2: int, alternative: str = "two-sided") -> float:
    """2×2 表的 Fisher 精确检验 p 值（与 R fisher.test 相同的双侧定义）。"""
    n, c1 = n1 + n2, k1 + k2
    lo, hi = max(0, c1 - n2), min(n1, c1)
    probs = {a: _hyper_pmf(a, n1, c1, n) for a in range(lo, hi + 1)}
    if alternative == "greater":
        return min(1.0, sum(v for a, v in probs.items() if a >= k1))
    if alternative == "less":
        return min(1.0, sum(v for a, v in probs.items() if a <= k1))
    d = probs[k1] * (1 + 1e-7)
    return min(1.0, sum(v for v in probs.values() if v <= d))


def _wilson(k: int, n: int, z: float) -> tuple:
    """Wilson 得分区间 (下限, 上限)，在 k = 0 或 k = n 时也不会塌缩成一点。"""
    ph = k / n
    den = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / den
    h = z / den * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n))
    return max(0.0, c - h), min(1.0, c + h)


def newcombe_ci(k1: int, n1: int, k2: int, n2: int, conf: float = 0.95,
                alternative: str = "two-sided") -> List[Optional[float]]:
    """p₁ − p₂ 的 Newcombe 混合得分区间（Newcombe 1998 方法 10，由两组 Wilson 区间合成）。
    单侧时只给一端（另一端为 None，取值范围的端点是 −1 或 1）。"""
    a = 1 - conf
    z = float(norm_ppf(1 - a / 2)) if alternative == "two-sided" else float(norm_ppf(1 - a))
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = _wilson(k1, n1, z)
    l2, u2 = _wilson(k2, n2, z)
    d = p1 - p2
    lo = max(-1.0, d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2))
    hi = min(1.0, d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))
    if alternative == "greater":
        return [lo, None]
    if alternative == "less":
        return [None, hi]
    return [lo, hi]


def prop_two(k1: int, n1: int, k2: int, n2: int, alternative: str = "two-sided", conf: float = 0.95,
             pooled: bool = True) -> Dict[str, Any]:
    """双比例检验：z 检验（默认合并比例估计标准误）加 Fisher 精确检验。估计值为 p₁ − p₂。
    置信区间用 Newcombe 混合得分法（不用 Wald：Wald 在 0 或全部事件时塌缩成 [0, 0]）。
    2×2 表任一期望频数小于 5 时，以 Fisher 精确检验为主要结论（p 取 Fisher 的值）。"""
    _check_alt(alternative, conf)
    k1, n1, k2, n2 = int(k1), int(n1), int(k2), int(n2)
    if n1 < 1 or n2 < 1 or not (0 <= k1 <= n1 and 0 <= k2 <= n2):
        raise StatsError("事件数须在 0 和试验数之间")
    p1, p2 = k1 / n1, k2 / n2
    d = p1 - p2
    se_u = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    pp = (k1 + k2) / (n1 + n2)
    if pooled:
        se0 = math.sqrt(pp * (1 - pp) * (1 / n1 + 1 / n2))
    else:
        se0 = se_u
    z = d / se0 if se0 > 0 else 0.0
    p_z = p_from_stat(norm_sf(z), norm_cdf(z), alternative) if se0 > 0 else 1.0
    p_f = fisher_exact(k1, n1, k2, n2, alternative)
    ci = newcombe_ci(k1, n1, k2, n2, conf, alternative)
    expected = [n1 * pp, n1 * (1 - pp), n2 * pp, n2 * (1 - pp)]
    small = min(expected) < 5
    notes = ["置信区间用 Newcombe 混合得分法（由两组 Wilson 得分区间合成），在比例接近 0 或 1、样本小时比 Wald 区间可靠。"]
    if small:
        notes.insert(0, f"2×2 表最小期望频数 {min(expected):.3g} < 5，正态近似（z 检验）不可靠，结论以 Fisher 精确检验为准；"
                        f"z 检验 p = {p_z:.4g} 仅供参考。")
    if se0 == 0:
        notes.append("两组事件数都是 0（或都等于试验数），数据里没有差异的信息，z 统计量无定义。")
    if se0 == 0:
        sname, sname_en = "z（无定义：两组没有差异的信息）", "z (undefined: no information on a difference)"
    elif small:
        sname, sname_en = "z（z 检验，仅供参考；结论和 p 值按 Fisher 精确检验）", "z (z test, for reference only; the conclusion and p-value use Fisher's exact test)"
    else:
        sname, sname_en = "z", "z"
    out = _result("双比例检验" + ("（期望频数小，以 Fisher 精确检验为准）" if small else ""), sname, z if se0 > 0 else None,
                  p_f if small else p_z, alternative,
                  f"H₀: p₁ − p₂ = 0；H₁: p₁ − p₂ {ALT_SIGN[alternative]} 0",
                  f"H₀: p₁ − p₂ = 0; H₁: p₁ − p₂ {ALT_SIGN[alternative]} 0", sname_en,
                  n=[n1, n2], events=[k1, k2], props=[p1, p2], estimate=d, ci=ci, conf=conf,
                  ci_method="Newcombe 混合得分区间", param_range=[-1, 1],
                  fisher_p=r(p_f), z_p=r(p_z), primary="fisher" if small else "z", expected_min=r(min(expected)),
                  notes=notes)
    return out


# ------------------------------------------------------------------ 方差
def var_one(x, sigma0: float, alternative: str = "two-sided", conf: float = 0.95) -> Dict[str, Any]:
    """单方差卡方检验（对标准差 σ 表述）。要求数据近似正态。"""
    _check_alt(alternative, conf)
    if not sigma0 > 0:
        raise StatsError("假设标准差须大于 0")
    x = clean(x, min_n=2)
    n = x.size
    s2 = float(np.var(x, ddof=1))
    df = n - 1
    chi = df * s2 / sigma0 ** 2
    p = p_from_stat(chi2_sf(chi, df), chi2_cdf(chi, df), alternative)
    a = 1 - conf
    if alternative == "two-sided":
        ci = [math.sqrt(df * s2 / float(chi2_ppf(1 - a / 2, df))), math.sqrt(df * s2 / float(chi2_ppf(a / 2, df)))]
    elif alternative == "greater":
        ci = [math.sqrt(df * s2 / float(chi2_ppf(1 - a, df))), None]
    else:
        ci = [None, math.sqrt(df * s2 / float(chi2_ppf(a, df)))]
    return _result("单方差检验（卡方）", "χ²", chi, p, alternative,
                   f"H₀: σ = {sigma0:g}；H₁: σ {ALT_SIGN[alternative]} {sigma0:g}",
                   f"H₀: σ = {sigma0:g}; H₁: σ {ALT_SIGN[alternative]} {sigma0:g}", df=df, n=n,
                   estimate=math.sqrt(s2), ci=ci, conf=conf, param_range=[0, None], notes=["卡方检验对非正态数据很敏感（样本大也不会改善）；请先看正态性，但样本很小时正态性检验几乎没有检验力。"])


def anova_oneway(*groups) -> Dict[str, Any]:
    """单因子方差分析（经典 F 检验，假定各组方差相等）。"""
    gs = [clean(g, f"第 {i + 1} 组", 1) for i, g in enumerate(groups)]
    if len(gs) < 2:
        raise StatsError("至少需要 2 组")
    n = sum(g.size for g in gs)
    k = len(gs)
    if n - k < 1:
        raise StatsError("数据太少，无法做方差分析")
    grand = float(np.concatenate(gs).mean())
    ssb = sum(g.size * (float(g.mean()) - grand) ** 2 for g in gs)
    ssw = sum(float(np.sum((g - g.mean()) ** 2)) for g in gs)
    dfb, dfw = k - 1, n - k
    if ssw == 0:
        raise StatsError("组内没有波动，无法做方差分析")
    f = (ssb / dfb) / (ssw / dfw)
    return _result("单因子方差分析", "F", f, f_sf(f, dfb, dfw), "greater", "H₀: 各组均值相等；H₁: 至少有一组均值不同",
                   "H₀: all group means are equal; H₁: at least one group mean differs",
                   df=[dfb, dfw], n=[g.size for g in gs], means=[float(g.mean()) for g in gs],
                   ss=[ssb, ssw], ms=[ssb / dfb, ssw / dfw], r2=ssb / (ssb + ssw))


GH_CI_MAX_GROUPS = 12      # 组数更多时只给 p 值不给区间（每对的临界值要单独数值求解，太慢）


def games_howell(gs: Sequence[np.ndarray], labels: Optional[Sequence[Any]] = None, alpha: float = 0.05) -> List[Dict[str, Any]]:
    """Games–Howell 两两比较（Games & Howell 1976）：不假定方差相等。每对的标准误 √((s²ᵢ/nᵢ + s²ⱼ/nⱼ)/2)，
    自由度按 Welch–Satterthwaite，p 值用学生化极差分布（k 组）。"""
    from .glm import ptukey, qtukey
    k = len(gs)
    with_ci = k <= GH_CI_MAX_GROUPS
    qcache: Dict[float, float] = {}

    def qnode(key: float) -> float:
        if key not in qcache:
            qcache[key] = qtukey(1 - alpha, k, key)
        return qcache[key]

    def qcrit(df: float) -> float:
        # 临界值只在自由度网格（步长 0.1；1000 以上取 1000 与 1e6 两点）上精确计算并缓存，
        # 网格点之间按 1/df 线性插值（q 是 1/df 的光滑函数）。以前直接把 df 取到 0.1，
        # 与 R rstatix::games_howell_test 比，区间端点相对误差达 2e-4（InsectSprays），df ≥ 1000 时一律按 1e6 算
        df = max(float(df), 1.0)
        if df >= 1000:
            lo, hi = 1000.0, 1e6
        else:
            lo = max(1.0, round(math.floor(df * 10) / 10, 1))
            hi = round(lo + 0.1, 1)
        if df == lo or df >= hi:
            return qnode(lo if df == lo else hi)
        ql, qh = qnode(lo), qnode(hi)
        return ql + (qh - ql) * (1 / df - 1 / lo) / (1 / hi - 1 / lo)

    lab = [str(v) for v in (labels or [f"第 {i + 1} 组" for i in range(k)])]
    m = [float(g.mean()) for g in gs]
    a = [float(np.var(g, ddof=1)) / g.size for g in gs]
    out = []
    for i in range(k):
        for j in range(i + 1, k):
            d = m[j] - m[i]
            v = a[i] + a[j]
            se = math.sqrt(v / 2)
            df = v ** 2 / (a[i] ** 2 / (gs[i].size - 1) + a[j] ** 2 / (gs[j].size - 1)) if v > 0 else float("inf")
            q = abs(d) / se if se > 0 else float("inf")
            pv = (1 - ptukey(q, k, df)) if math.isfinite(q) else 0.0
            qc = qcrit(df) if (with_ci and math.isfinite(df)) else None
            out.append({"a": lab[i], "b": lab[j], "diff": r(d), "se": r(se * math.sqrt(2)), "df": r(df), "q": r(q),
                        "lower": r(d - qc * se) if qc is not None else None, "upper": r(d + qc * se) if qc is not None else None,
                        "p": r(max(0.0, pv), 4), "significant": bool(pv < alpha)})
    return out


def welch_anova(*groups, labels: Optional[Sequence[Any]] = None, alpha: float = 0.05, pairwise: bool = True) -> Dict[str, Any]:
    """Welch（1951）单因子方差分析：不假定各组方差相等。wᵢ = nᵢ / s²ᵢ，
    F = [Σwᵢ(x̄ᵢ − x̄_w)² / (k−1)] / [1 + 2(k−2)/(k²−1) · Σ(1 − wᵢ/W)²/(nᵢ−1)]，
    自由度 (k−1, (k²−1) / (3 Σ(1 − wᵢ/W)²/(nᵢ−1)))。两组时就是 Welch t 检验（F = t²）。附 Games–Howell 两两比较。"""
    gs = [clean(g, f"第 {i + 1} 组", 2) for i, g in enumerate(groups)]
    k = len(gs)
    if k < 2:
        raise StatsError("至少需要 2 组")
    v = [float(np.var(g, ddof=1)) for g in gs]
    bad = [i + 1 for i, x in enumerate(v) if x <= 0]
    if bad:
        raise StatsError(f"第 {'、'.join(map(str, bad))} 组组内没有波动，Welch 方差分析要用各组自己的方差，无法计算；"
                         "可改用经典方差分析，或检查数据")
    n = [g.size for g in gs]
    w = [n[i] / v[i] for i in range(k)]
    W = sum(w)
    mw = sum(w[i] * float(gs[i].mean()) for i in range(k)) / W
    A = sum(w[i] * (float(gs[i].mean()) - mw) ** 2 for i in range(k)) / (k - 1)
    tmp = sum((1 - w[i] / W) ** 2 / (n[i] - 1) for i in range(k))
    B = 1 + 2 * (k - 2) / (k * k - 1) * tmp
    f = A / B
    df1, df2 = k - 1, (k * k - 1) / (3 * tmp)
    gh = games_howell(gs, labels, alpha) if pairwise else None
    return _result("Welch 方差分析（不假定方差相等）", "F", f, f_sf(f, df1, df2), "greater",
                   "H₀: 各组均值相等；H₁: 至少有一组均值不同（不要求各组方差相等）",
                   "H₀: all group means are equal; H₁: at least one group mean differs (equal variances not assumed)",
                   df=[df1, df2], n=n, means=[float(g.mean()) for g in gs], sds=[math.sqrt(x) for x in v],
                   games_howell=gh, notes=["Welch 方差分析不要求各组方差相等，组大小不等且方差不等时比经典 F 检验可靠；"
                                           "两两比较用 Games–Howell 法（同样不假定方差相等）。"]
                   + ([f"组数超过 {GH_CI_MAX_GROUPS}，Games–Howell 只给出 p 值，不给置信区间。"] if k > GH_CI_MAX_GROUPS and pairwise else []))


def levene(*groups, center: str = "median") -> Dict[str, Any]:
    """Levene 检验；center = median 时即 Brown-Forsythe 检验（常用的默认），对非正态更稳健。"""
    gs = [clean(g, f"第 {i + 1} 组", 2) for i, g in enumerate(groups)]
    c = np.median if center == "median" else np.mean
    z = [np.abs(g - c(g)) for g in gs]
    res = anova_oneway(*z)
    return _result("Levene 检验（Brown-Forsythe，以中位数为中心）" if center == "median" else "Levene 检验（以均值为中心）",
                   "W", res["statistic"]["value"], res["p"], "two-sided", "H₀: 各组方差相等；H₁: 至少有一组方差不同",
                   "H₀: all group variances are equal; H₁: at least one group variance differs",
                   df=res["df"], n=res["n"], sds=[float(np.std(g, ddof=1)) for g in gs])


def var_two(x, y, ratio0: float = 1.0, alternative: str = "two-sided", conf: float = 0.95) -> Dict[str, Any]:
    """双方差检验：F 检验（σ₁²/σ₂²）加 Brown-Forsythe 检验。"""
    _check_alt(alternative, conf)
    x, y = clean(x, "第 1 组", 2), clean(y, "第 2 组", 2)
    v1, v2 = float(np.var(x, ddof=1)), float(np.var(y, ddof=1))
    if v2 == 0:
        raise StatsError("第 2 组没有波动，无法做 F 检验")
    d1, d2 = x.size - 1, y.size - 1
    ratio = v1 / v2
    f = ratio / ratio0
    p = p_from_stat(f_sf(f, d1, d2), f_cdf(f, d1, d2), alternative)
    a = 1 - conf
    if alternative == "two-sided":
        ci = [ratio / float(f_ppf(1 - a / 2, d1, d2)), ratio / float(f_ppf(a / 2, d1, d2))]
    elif alternative == "greater":
        ci = [ratio / float(f_ppf(1 - a, d1, d2)), None]
    else:
        ci = [None, ratio / float(f_ppf(a, d1, d2))]
    try:
        bf = levene(x, y)
        bf_out = {"W": bf["statistic"]["value"], "p": bf["p"]}
    except (StatsError, ZeroDivisionError, FloatingPointError) as e:
        # 两组都只有 2 个值时，以中位数为中心的绝对离差全部相等，Brown–Forsythe 算不出来；只省略它，F 检验照常给出
        bf_out = {"W": None, "p": None, "error": f"Brown–Forsythe 检验无法计算（{e}）；每组只有 2 个值时常见"}
    return _result("双方差检验（F）", "F", f, p, alternative,
                   f"H₀: σ₁²/σ₂² = {ratio0:g}；H₁: σ₁²/σ₂² {ALT_SIGN[alternative]} {ratio0:g}",
                   f"H₀: σ₁²/σ₂² = {ratio0:g}; H₁: σ₁²/σ₂² {ALT_SIGN[alternative]} {ratio0:g}", df=[d1, d2],
                   n=[x.size, y.size], sds=[math.sqrt(v1), math.sqrt(v2)], estimate=ratio, ci=ci, conf=conf, param_range=[0, None],
                   levene=bf_out,
                   notes=["F 检验要求两组都近似正态，对偏态很敏感。数据偏态时可参考 Brown–Forsythe 检验（基于中位数的 Levene 检验，"
                          "对偏态更稳健）；它同样比较离散程度，也要求观测独立，样本很小时检验力很低。"])


# ------------------------------------------------------------------ 非参数检验
def sign_test(x, m0: float = 0.0, alternative: str = "two-sided", conf: float = 0.95) -> Dict[str, Any]:
    """单样本符号检验（中位数）。等于 m0 的值被去掉。置信区间由次序统计量给出，并报告实际达到的置信度。"""
    _check_alt(alternative, conf)
    x = clean(x, min_n=1)
    d = x - m0
    pos, neg = int(np.sum(d > 0)), int(np.sum(d < 0))
    n = pos + neg
    if n == 0:
        raise StatsError("所有值都等于假设中位数")
    if alternative == "greater":
        p = binom_sf(pos, n, 0.5)
    elif alternative == "less":
        p = binom_cdf(pos, n, 0.5)
    else:
        p = min(1.0, 2 * min(binom_sf(pos, n, 0.5), binom_cdf(pos, n, 0.5)))
    xs = np.sort(x)
    N = xs.size
    ci, achieved = [None, None], None
    tail = (1 - conf) / 2 if alternative == "two-sided" else 1 - conf
    k = 0  # 最大的 k 使 P(B ≤ k−1) ≤ tail
    while k + 1 <= N // 2 and binom_cdf(k, N, 0.5) <= tail:
        k += 1
    if k >= 1:
        miss = binom_cdf(k - 1, N, 0.5)
        lo, hi = float(xs[k - 1]), float(xs[N - k])
        if alternative == "two-sided":
            ci, achieved = [lo, hi], 1 - 2 * miss
        elif alternative == "greater":
            ci, achieved = [lo, None], 1 - miss
        else:
            ci, achieved = [None, hi], 1 - miss
    # N 个值的次序统计量区间最高能达到的置信度：双侧 1 − 2·0.5^N（[最小值, 最大值]），单侧 1 − 0.5^N
    max_conf = 1 - (2 if alternative == "two-sided" else 1) * 0.5 ** N
    return _result("符号检验（单样本中位数）", "大于假设值的个数", pos, p, alternative,
                   f"H₀: 中位数 = {m0:g}；H₁: 中位数 {ALT_SIGN[alternative]} {m0:g}",
                   f"H₀: median = {m0:g}; H₁: median {ALT_SIGN[alternative]} {m0:g}", n=n, n_total=N,
                   counts={"above": pos, "below": neg, "equal": int(N - n)}, estimate=float(np.median(x)),
                   estimate_label="样本中位数", ci=ci,
                   conf=conf, ci_conf=r(achieved) if achieved else None, ci_max_conf=r(max_conf),
                   notes=([f"次序统计量给出的置信区间只能取离散的置信度：实际达到 {achieved * 100:.2f}%"
                           f"（要求 {conf * 100:g}%）；检验本身按 α = {1 - conf:.4g} 判断。"] if achieved else
                          [f"样本太少（{N} 个值），给不出有限的 {conf * 100:g}% 置信区间：{N} 个值的次序统计量区间最高只能达到 "
                           f"{max_conf * 100:.4g}%；检验本身按 α = {1 - conf:.4g} 判断。"])
                   + [f"原始 {N} 个值中 {N - n} 个等于假设中位数，已去掉；检验用其余 n = {n} 个值的正负号。"
                      if N > n else f"共 {n} 个值，没有等于假设中位数的值。"])


def _signed_rank_dist(n: int) -> np.ndarray:
    """无结时符号秩统计量 W⁺ 的精确分布（各取值的计数）。"""
    top = n * (n + 1) // 2
    c = np.zeros(top + 1)
    c[0] = 1
    for i in range(1, n + 1):
        c[i:] = c[i:] + c[:-i].copy()
    return c


def _ranks(a: np.ndarray):
    """平均秩及结（并列）的大小。"""
    order = np.argsort(a, kind="mergesort")
    s = a[order]
    ranks = np.empty(a.size)
    ties = []
    i = 0
    while i < s.size:
        j = i
        while j + 1 < s.size and s[j + 1] == s[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        if j > i:
            ties.append(j - i + 1)
        i = j + 1
    return ranks, ties


def _signed_rank_dist_ties(ranks: np.ndarray) -> Dict[int, float]:
    """有结（平均秩）时 W⁺ 的条件精确分布：在给定的秩（含平均秩）下，每个秩取正、负的概率各一半。
    平均秩是 0.5 的整数倍，乘 2 后做子集和计数。返回 {2·W⁺: 概率}。"""
    r2 = np.round(2 * np.asarray(ranks, float)).astype(int)
    top = int(r2.sum())
    c = np.zeros(top + 1)
    c[0] = 1
    for v in r2:
        c[v:] = c[v:] + c[:-v].copy()
    c /= c.sum()
    return {i: float(c[i]) for i in range(top + 1) if c[i] > 0}


def _hl_one_ci(x: np.ndarray, m0: float, alternative: str, conf: float):
    """单样本 Hodges–Lehmann 估计及其置信区间（Walsh 平均的次序统计量；Hollander & Wolfe 第 3.2 节）。
    N ≤ 50 时临界值取自无结的精确符号秩分布，否则用正态近似。返回 (估计, [下, 上], 实际置信度, 方法说明)。"""
    xi = np.sort(np.asarray(x, float))
    N = xi.size
    walsh = np.sort((xi[:, None] + xi[None, :])[np.triu_indices(N)] / 2)
    M = walsh.size
    hl = float(np.median(walsh))
    tail = (1 - conf) / 2 if alternative == "two-sided" else 1 - conf
    if N <= 50:
        c = _signed_rank_dist(N)
        cdf = np.cumsum(c) / c.sum()
        # 最大的 k 使 P(W⁺ ≤ k − 1) ≤ tail；区间为 [W_(k), W_(M−k+1)]
        k = int(np.sum(cdf <= tail + 1e-12))
        miss = float(cdf[k - 1]) if k >= 1 else 0.0
        how = "精确，按无结的符号秩分布"
    else:
        z = float(norm_ppf(1 - tail))
        k = int(math.floor(M / 2 - 0.5 - z * math.sqrt(N * (N + 1) * (2 * N + 1) / 24))) + 1   # 与检验同样的连续性校正
        miss = None                     # 正态近似：置信度按名义值，不另报“实际达到”
        how = "正态近似"
    if k < 1:
        return hl, [None, None], None, how
    lo, hi = float(walsh[k - 1]), float(walsh[M - k])
    ach = None if miss is None else (1 - 2 * miss if alternative == "two-sided" else 1 - miss)
    if alternative == "two-sided":
        return hl, [lo, hi], ach, how
    if alternative == "greater":
        return hl, [lo, None], ach, how
    return hl, [None, hi], ach, how


def wilcoxon(x, m0: float = 0.0, alternative: str = "two-sided", y=None, conf: float = 0.95) -> Dict[str, Any]:
    """Wilcoxon 符号秩检验（单样本中位数；给出 y 时为配对差 x − y）。
    n ≤ 50 时用精确分布（无结时为通常的精确分布；有结时为给定平均秩下的条件精确分布），否则用带结校正和连续性校正的正态近似。
    估计值为 Hodges-Lehmann 伪中位数，并给出 Walsh 平均次序统计量的置信区间。
    conf：用户选的置信水平，检验按 α = 1 − conf 判断（随结果返回，界面与解读用同一个 α）。"""
    _check_alt(alternative, conf)
    if y is not None:
        x, y = _pairs(x, y)
        x = x - y
    x = clean(x, min_n=1)
    d = x - m0
    d = d[d != 0]
    n = d.size
    if n == 0:
        raise StatsError("所有差值都为 0")
    ranks, ties = _ranks(np.abs(d))
    wplus = float(np.sum(ranks[d > 0]))
    if n <= 50 and not ties:
        c = _signed_rank_dist(n)
        tot = c.sum()
        w = int(round(wplus))
        upper, lower = c[w:].sum() / tot, c[:w + 1].sum() / tot
        p = upper if alternative == "greater" else lower if alternative == "less" else min(1.0, 2 * min(upper, lower))
        method = "精确"
    elif n <= 50:
        dist = _signed_rank_dist_ties(ranks)
        w2 = int(round(2 * wplus))
        upper = sum(v for k_, v in dist.items() if k_ >= w2)
        lower = sum(v for k_, v in dist.items() if k_ <= w2)
        p = upper if alternative == "greater" else lower if alternative == "less" else min(1.0, 2 * min(upper, lower))
        method = "精确（有结：按平均秩的条件分布）"
    else:
        mu = n * (n + 1) / 4
        var = n * (n + 1) * (2 * n + 1) / 24 - sum(t ** 3 - t for t in ties) / 48
        cc = 0.5  # 连续性校正
        if alternative == "greater":
            z = (wplus - mu - cc) / math.sqrt(var)
            p = float(norm_sf(z))
        elif alternative == "less":
            z = (wplus - mu + cc) / math.sqrt(var)
            p = float(norm_cdf(z))
        else:
            z = (abs(wplus - mu) - cc) / math.sqrt(var)
            p = min(1.0, 2 * float(norm_sf(z)))
        method = "正态近似"
    what = "差值" if y is not None else "数据"
    ci, ci_conf, ci_how = [None, None], None, None
    if x.size <= 2000:
        hl, ci, ci_conf, ci_how = _hl_one_ci(x, m0, alternative, conf)
        label = "Hodges–Lehmann 伪中位数（Walsh 平均的中位数）"
        label_en = "Hodges–Lehmann pseudo-median (median of the Walsh averages)"
    else:
        hl = float(np.median(x))
        label = "样本中位数（数据太多，没有计算 Hodges–Lehmann 估计和它的置信区间）"
        label_en = "sample median (too many values to compute the Hodges–Lehmann estimate and its interval)"
    notes = [f"假设：各{'对' if y is not None else '个'}观测相互独立，{what}分布关于其中心对称；"
             "分布不对称时，拒绝原假设不一定说明中位数不等于假设值。",
             (f"{x.size - n} 个{what}正好等于 {m0:g}，已去掉；检验用其余 n = {n} 个。" if x.size > n
              else f"共 {n} 个{what}，没有等于 {m0:g} 的值。")]
    if ci_conf is not None:
        notes.append(f"置信区间由 Walsh 平均的次序统计量给出（{ci_how}，用全部 {x.size} 个{what}），实际达到的置信度 "
                     f"{ci_conf * 100:.2f}%（要求 {conf * 100:g}%）" + ("；数据有并列值，实际置信度是近似的。" if ties else "。"))
    elif x.size <= 2000 and (ci[0] is not None or ci[1] is not None):
        notes.append(f"置信区间由 Walsh 平均的次序统计量给出（{ci_how}，用全部 {x.size} 个{what}），置信度按名义值 {conf * 100:g}%。")
    elif x.size <= 2000:
        notes.append(f"样本太少（{x.size} 个），给不出有限的 {conf * 100:g}% 置信区间。")
    wh_en = "differences" if y is not None else "data"
    return _result("Wilcoxon 符号秩检验" + ("（配对）" if y is not None else ""), "W⁺", wplus, p, alternative,
                   f"H₀: {what}分布关于 {m0:g} 对称（位置 = {m0:g}）；H₁: 位置 {ALT_SIGN[alternative]} {m0:g}",
                   f"H₀: the {wh_en} are symmetric about {m0:g} (location = {m0:g}); H₁: location {ALT_SIGN[alternative]} {m0:g}",
                   n=n, n_total=int(x.size), n_zero=int(x.size - n), n_ties=len(ties), estimate=hl,
                   estimate_label=label, estimate_label_en=label_en, method=method, conf=conf,
                   ci=ci, ci_conf=r(ci_conf) if ci_conf is not None else None,
                   ci_method=("Walsh 平均的次序统计量，" + ci_how) if ci_how and (ci[0] is not None or ci[1] is not None) else None,
                   notes=notes)


def _mw_dist(m: int, n: int) -> np.ndarray:
    """无结时 Mann-Whitney U 的精确分布（计数）：f(m,n) = f(m−1,n) 右移 n 位 + f(m,n−1)。"""
    prev = [np.ones(1) for _ in range(n + 1)]  # m = 0
    for i in range(1, m + 1):
        cur = [np.ones(1)]
        for j in range(1, n + 1):
            a = prev[j]
            b = cur[j - 1]
            out = np.zeros(i * j + 1)
            out[j:j + a.size] += a
            out[:b.size] += b
            cur.append(out)
        prev = cur
    return prev[n]


def mann_whitney(x, y, alternative: str = "two-sided", conf: float = 0.95) -> Dict[str, Any]:
    """Mann-Whitney（Wilcoxon 秩和）检验。两组都 ≤ 50 且无结时用精确分布，否则用正态近似（结校正、连续性校正）。
    估计值为两组差的 Hodges-Lehmann 估计（第 1 组 − 第 2 组）。conf 同 wilcoxon。"""
    _check_alt(alternative, conf)
    x, y = clean(x, "第 1 组", 1), clean(y, "第 2 组", 1)
    n1, n2 = x.size, y.size
    ranks, ties = _ranks(np.concatenate([x, y]))
    r1 = float(ranks[:n1].sum())
    u = r1 - n1 * (n1 + 1) / 2
    if n1 <= 50 and n2 <= 50 and not ties:
        c = _mw_dist(n1, n2)
        tot = c.sum()
        ui = int(round(u))
        upper, lower = c[ui:].sum() / tot, c[:ui + 1].sum() / tot
        p = upper if alternative == "greater" else lower if alternative == "less" else min(1.0, 2 * min(upper, lower))
        method = "精确"
    else:
        N = n1 + n2
        mu = n1 * n2 / 2
        var = n1 * n2 / 12 * ((N + 1) - sum(t ** 3 - t for t in ties) / (N * (N - 1))) if N > 1 else 0.0
        if not var > 0:   # 全部值都相同（或只有 1 个观测）：秩全相同，没有任何信息可检验（以前在这里除以 0）
            raise StatsError("两组的所有值都相同，秩完全一样，无法做 Mann-Whitney 检验（两组位置没有可检出的差别）")
        if alternative == "greater":
            p = float(norm_sf((u - mu - 0.5) / math.sqrt(var)))
        elif alternative == "less":
            p = float(norm_cdf((u - mu + 0.5) / math.sqrt(var)))
        else:
            p = min(1.0, 2 * float(norm_sf((abs(u - mu) - 0.5) / math.sqrt(var))))
        method = "正态近似"
    ci, ci_conf, ci_how = [None, None], None, None
    if n1 * n2 <= 4_000_000:
        diffs = np.sort(np.subtract.outer(x, y).ravel())
        hl = float(np.median(diffs))
        label = "Hodges–Lehmann 两样本位移（第 1 组 − 第 2 组，两组间所有差值的中位数）"
        label_en = "Hodges–Lehmann two-sample shift (group 1 − group 2, median of all between-group differences)"
        M = diffs.size
        tail = (1 - conf) / 2 if alternative == "two-sided" else 1 - conf
        if n1 <= 50 and n2 <= 50:
            cdf = np.cumsum(_mw_dist(n1, n2))
            cdf = cdf / cdf[-1]
            k = int(np.sum(cdf <= tail + 1e-12))         # 最大的 k 使 P(U ≤ k − 1) ≤ tail
            miss = float(cdf[k - 1]) if k >= 1 else 0.0
            ci_how = "精确，按无结的 U 分布"
        else:
            zq = float(norm_ppf(1 - tail))
            k = int(math.floor(M / 2 - 0.5 - zq * math.sqrt(n1 * n2 * (n1 + n2 + 1) / 12))) + 1
            miss = None                 # 正态近似：置信度按名义值
            ci_how = "正态近似"
        if k >= 1:
            lo, hi = float(diffs[k - 1]), float(diffs[M - k])
            ci_conf = None if miss is None else (1 - 2 * miss if alternative == "two-sided" else 1 - miss)
            ci = [lo, hi] if alternative == "two-sided" else ([lo, None] if alternative == "greater" else [None, hi])
    else:
        hl = float(np.median(x) - np.median(y))
        label = "两组中位数之差（数据太多，没有计算 Hodges–Lehmann 估计和它的置信区间）"
        label_en = "difference of the group medians (too many values to compute the Hodges–Lehmann estimate and its interval)"
    notes = ["假设：两组相互独立、组内观测独立；把结论读作“位置（中位数）不同”还需要两组分布形状相近，"
             "形状不同时检验的是 P(X > Y) 是否等于 P(X < Y)。"]
    if ci_conf is not None:
        notes.append(f"位移的置信区间由两组间差值的次序统计量给出（{ci_how}），实际达到的置信度 {ci_conf * 100:.2f}%"
                     f"（要求 {conf * 100:g}%）" + ("；数据有并列值，实际置信度是近似的。" if ties else "。")
                     + "这个区间以两组形状相同（只差一个位移）为前提。")
    elif n1 * n2 <= 4_000_000 and (ci[0] is not None or ci[1] is not None):
        notes.append(f"位移的置信区间由两组间差值的次序统计量给出（{ci_how}），置信度按名义值 {conf * 100:g}%；"
                     "这个区间以两组形状相同（只差一个位移）为前提。")
    elif n1 * n2 <= 4_000_000:
        notes.append(f"样本太少，给不出有限的 {conf * 100:g}% 置信区间。")
    h1 = {"two-sided": ("P(X > Y) ≠ P(X < Y)（一组的值倾向于比另一组大）", "P(X > Y) ≠ P(X < Y) (one group tends to have larger values)"),
          "greater": ("P(X > Y) > P(X < Y)（第 1 组的值倾向于更大）", "P(X > Y) > P(X < Y) (group 1 tends to have larger values)"),
          "less": ("P(X > Y) < P(X < Y)（第 1 组的值倾向于更小）", "P(X > Y) < P(X < Y) (group 1 tends to have smaller values)")}[alternative]
    return _result("Mann-Whitney 检验", "U", u, p, alternative,
                   f"H₀: P(X > Y) = P(X < Y)（X、Y 分别来自第 1、2 组；两组形状相同时等价于位置相同）；H₁: {h1[0]}",
                   f"H₀: P(X > Y) = P(X < Y) (X, Y from groups 1 and 2; equivalent to equal location when the shapes are the same); H₁: {h1[1]}",
                   n=[n1, n2], medians=[float(np.median(x)), float(np.median(y))], estimate=hl,
                   estimate_label=label, estimate_label_en=label_en, method=method, conf=conf,
                   ci=ci, ci_conf=r(ci_conf) if ci_conf is not None else None,
                   ci_method=("两组间差值的次序统计量，" + ci_how) if ci_how and (ci[0] is not None or ci[1] is not None) else None,
                   notes=notes)
