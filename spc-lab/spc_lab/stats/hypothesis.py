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


def _result(name: str, stat_name: str, stat: float, p: float, alternative: str, null: str, **extra) -> Dict[str, Any]:
    out = {"name": name, "statistic": {"name": stat_name, "value": r(stat)}, "p": r(p),
           "alternative": alternative, "hypothesis": null}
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
                   df=df, n=n, estimate=m, sd=s, se=se, ci=ci, conf=conf)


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
                   df=df, n=[n1, n2], means=[m1, m2], sds=[math.sqrt(v1), math.sqrt(v2)], estimate=d, se=se,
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
    if method == "exact":
        if alternative == "greater":
            p = binom_sf(k, n, p0)
        elif alternative == "less":
            p = binom_cdf(k, n, p0)
        else:
            d = binom_pmf(k, n, p0) * (1 + 1e-7)
            p = min(1.0, sum(binom_pmf(i, n, p0) for i in range(n + 1) if binom_pmf(i, n, p0) <= d))
        return _result("单比例检验（精确二项）", "事件数", k, p, alternative, hyp, n=n, estimate=ph,
                       ci=_cp_ci(k, n, conf, alternative), conf=conf)
    if method != "normal":
        raise StatsError("方法须为 exact 或 normal")
    z = (ph - p0) / math.sqrt(p0 * (1 - p0) / n)
    p = p_from_stat(norm_sf(z), norm_cdf(z), alternative)
    a = 1 - conf
    se = math.sqrt(ph * (1 - ph) / n)
    ci = _ci_sym(ph, se, float(norm_ppf(1 - a / 2)), float(norm_ppf(1 - a)), alternative)
    notes = []
    if min(n * p0, n * (1 - p0)) < 5:
        notes.append("n·p₀ 或 n·(1−p₀) 小于 5，正态近似不可靠，建议用精确检验。")
    return _result("单比例检验（正态近似）", "z", z, p, alternative, hyp, n=n, estimate=ph, ci=ci, conf=conf,
                   notes=notes)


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


def prop_two(k1: int, n1: int, k2: int, n2: int, alternative: str = "two-sided", conf: float = 0.95,
             pooled: bool = True) -> Dict[str, Any]:
    """双比例检验：z 检验（默认合并比例估计标准误）加 Fisher 精确检验。估计值为 p₁ − p₂。"""
    _check_alt(alternative, conf)
    k1, n1, k2, n2 = int(k1), int(n1), int(k2), int(n2)
    if n1 < 1 or n2 < 1 or not (0 <= k1 <= n1 and 0 <= k2 <= n2):
        raise StatsError("事件数须在 0 和试验数之间")
    p1, p2 = k1 / n1, k2 / n2
    d = p1 - p2
    se_u = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    if pooled:
        pp = (k1 + k2) / (n1 + n2)
        se0 = math.sqrt(pp * (1 - pp) * (1 / n1 + 1 / n2))
    else:
        se0 = se_u
    z = d / se0 if se0 > 0 else 0.0
    p = p_from_stat(norm_sf(z), norm_cdf(z), alternative) if se0 > 0 else 1.0
    a = 1 - conf
    ci = _ci_sym(d, se_u, float(norm_ppf(1 - a / 2)), float(norm_ppf(1 - a)), alternative)
    return _result("双比例检验", "z", z, p, alternative,
                   f"H₀: p₁ − p₂ = 0；H₁: p₁ − p₂ {ALT_SIGN[alternative]} 0",
                   n=[n1, n2], props=[p1, p2], estimate=d, ci=ci, conf=conf,
                   fisher_p=r(fisher_exact(k1, n1, k2, n2, alternative)))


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
                   f"H₀: σ = {sigma0:g}；H₁: σ {ALT_SIGN[alternative]} {sigma0:g}", df=df, n=n,
                   estimate=math.sqrt(s2), ci=ci, conf=conf, notes=["卡方检验对非正态数据很敏感，请先看正态性检验。"])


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
    return _result("单因子方差分析", "F", f, f_sf(f, dfb, dfw), "greater", "H₀: 各组均值相等；H₁: 至少有一组不同",
                   df=[dfb, dfw], n=[g.size for g in gs], means=[float(g.mean()) for g in gs],
                   ss=[ssb, ssw], ms=[ssb / dfb, ssw / dfw], r2=ssb / (ssb + ssw))


def levene(*groups, center: str = "median") -> Dict[str, Any]:
    """Levene 检验；center = median 时即 Brown-Forsythe 检验（常用的默认），对非正态更稳健。"""
    gs = [clean(g, f"第 {i + 1} 组", 2) for i, g in enumerate(groups)]
    c = np.median if center == "median" else np.mean
    z = [np.abs(g - c(g)) for g in gs]
    res = anova_oneway(*z)
    return _result("Levene 检验（Brown-Forsythe，以中位数为中心）" if center == "median" else "Levene 检验（以均值为中心）",
                   "W", res["statistic"]["value"], res["p"], "two-sided", "H₀: 各组方差相等；H₁: 至少有一组不同",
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
    bf = levene(x, y)
    return _result("双方差检验（F）", "F", f, p, alternative,
                   f"H₀: σ₁²/σ₂² = {ratio0:g}；H₁: σ₁²/σ₂² {ALT_SIGN[alternative]} {ratio0:g}", df=[d1, d2],
                   n=[x.size, y.size], sds=[math.sqrt(v1), math.sqrt(v2)], estimate=ratio, ci=ci, conf=conf,
                   levene={"W": bf["statistic"]["value"], "p": bf["p"]},
                   notes=["F 检验要求两组都近似正态；数据偏态时以 Brown-Forsythe（Levene）检验的 p 值为准。"])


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
    return _result("符号检验（单样本中位数）", "大于假设值的个数", pos, p, alternative,
                   f"H₀: 中位数 = {m0:g}；H₁: 中位数 {ALT_SIGN[alternative]} {m0:g}", n=n,
                   counts={"above": pos, "below": neg, "equal": int(N - n)}, estimate=float(np.median(x)), ci=ci,
                   conf=conf, ci_conf=r(achieved) if achieved else None,
                   notes=([f"次序统计量给出的置信区间只能取离散的置信度：实际达到 {achieved * 100:.2f}%"
                           f"（要求 {conf * 100:g}%）；检验本身按 α = {1 - conf:.4g} 判断。"] if achieved else
                          [f"样本太少，给不出 {conf * 100:g}% 置信区间；检验本身按 α = {1 - conf:.4g} 判断。"]))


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


def wilcoxon(x, m0: float = 0.0, alternative: str = "two-sided", y=None, conf: float = 0.95) -> Dict[str, Any]:
    """Wilcoxon 符号秩检验（单样本中位数；给出 y 时为配对差 x − y）。
    n ≤ 50 且无结时用精确分布，否则用带结校正和连续性校正的正态近似。估计值为 Hodges-Lehmann 中位数。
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
    if x.size <= 2000:
        xi = x - m0
        walsh = (xi[:, None] + xi[None, :])[np.triu_indices(xi.size)] / 2
        hl = float(np.median(walsh)) + m0
    else:
        hl = float(np.median(x))
    return _result("Wilcoxon 符号秩检验" + ("（配对）" if y is not None else ""), "W⁺", wplus, p, alternative,
                   f"H₀: 中位数 = {m0:g}；H₁: 中位数 {ALT_SIGN[alternative]} {m0:g}", n=n, estimate=hl, method=method,
                   conf=conf)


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
        var = n1 * n2 / 12 * ((N + 1) - sum(t ** 3 - t for t in ties) / (N * (N - 1)))
        if alternative == "greater":
            p = float(norm_sf((u - mu - 0.5) / math.sqrt(var)))
        elif alternative == "less":
            p = float(norm_cdf((u - mu + 0.5) / math.sqrt(var)))
        else:
            p = min(1.0, 2 * float(norm_sf((abs(u - mu) - 0.5) / math.sqrt(var))))
        method = "正态近似"
    hl = float(np.median(np.subtract.outer(x, y))) if n1 * n2 <= 4_000_000 else float(np.median(x) - np.median(y))
    return _result("Mann-Whitney 检验", "U", u, p, alternative,
                   f"H₀: 两组分布相同；H₁: 第 1 组 {'偏大或偏小' if alternative == 'two-sided' else ('偏大' if alternative == 'greater' else '偏小')}",
                   n=[n1, n2], medians=[float(np.median(x)), float(np.median(y))], estimate=hl, method=method,
                   conf=conf)
