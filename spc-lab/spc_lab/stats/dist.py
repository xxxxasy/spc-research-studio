"""常用分布的 cdf / sf / ppf，只依赖 math 与 numpy（不引入 scipy）。

正态用 erfc；t、F、二项用正则化不完全贝塔函数（Lentz 连分式）；卡方用正则化不完全伽马函数。
分位数用"扩大区间 + 二分"求反函数，精度约 1e-12，足够统计检验使用。
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np

from ..charts.special import log_gammaincc

SQRT2 = math.sqrt(2.0)


def _vec(f):
    """把标量函数包装成同时接受标量和数组的函数。"""
    vf = np.vectorize(f, otypes=[float])

    def g(x, *args):
        if np.ndim(x) == 0:
            return float(f(float(x), *args))
        return vf(np.asarray(x, dtype=float), *args)
    g.__doc__ = f.__doc__
    g.__name__ = f.__name__
    return g


# ------------------------------------------------------------------ 正态
@_vec
def norm_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / SQRT2)


@_vec
def norm_sf(z: float) -> float:
    return 0.5 * math.erfc(z / SQRT2)


@_vec
def norm_pdf(z: float) -> float:
    return math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


_A = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
      1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
_B = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
      6.680131188771972e+01, -1.328068155288572e+01)
_C = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
      -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
_D = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)


@_vec
def norm_ppf(p: float) -> float:
    """标准正态分位数：Acklam 有理逼近，再做一步 Halley 修正（相对误差约 1e-15）。"""
    if not 0.0 < p < 1.0:
        if p == 0.0:
            return -math.inf
        if p == 1.0:
            return math.inf
        return math.nan
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        x = (((((_C[0] * q + _C[1]) * q + _C[2]) * q + _C[3]) * q + _C[4]) * q + _C[5]) / \
            ((((_D[0] * q + _D[1]) * q + _D[2]) * q + _D[3]) * q + 1)
    elif p > 1 - 0.02425:
        q = math.sqrt(-2 * math.log1p(-p))
        x = -(((((_C[0] * q + _C[1]) * q + _C[2]) * q + _C[3]) * q + _C[4]) * q + _C[5]) / \
            ((((_D[0] * q + _D[1]) * q + _D[2]) * q + _D[3]) * q + 1)
    else:
        q = p - 0.5
        r = q * q
        x = (((((_A[0] * r + _A[1]) * r + _A[2]) * r + _A[3]) * r + _A[4]) * r + _A[5]) * q / \
            (((((_B[0] * r + _B[1]) * r + _B[2]) * r + _B[3]) * r + _B[4]) * r + 1)
    # Halley 修正：尾部用 sf 计算误差以免相减损失精度
    if p < 0.5:
        e = 0.5 * math.erfc(-x / SQRT2) - p
    else:
        e = (1.0 - p) - 0.5 * math.erfc(x / SQRT2)
    u = e * math.sqrt(2 * math.pi) * math.exp(x * x / 2)
    return x - u / (1 + x * u / 2)


# ------------------------------------------------------------------ 不完全贝塔
def _betacf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = tiny if abs(d) < tiny else d
    d = 1.0 / d
    h = d
    for m in range(1, 5000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-15:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """正则化不完全贝塔函数 I_x(a, b)。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1.0 - x) / b


def betaincc(a: float, b: float, x: float) -> float:
    """1 − I_x(a, b)，在上尾保持精度。"""
    return betainc(b, a, 1.0 - x)


# ------------------------------------------------------------------ t、F、卡方
@_vec
def t_sf(t: float, df: float) -> float:
    if math.isinf(df):
        return 0.5 * math.erfc(t / SQRT2)
    x = df / (df + t * t)
    half = 0.5 * betainc(df / 2.0, 0.5, x)
    return half if t >= 0 else 1.0 - half


@_vec
def t_cdf(t: float, df: float) -> float:
    return t_sf(-t, df)


@_vec
def chi2_sf(x: float, df: float) -> float:
    if x <= 0:
        return 1.0
    return float(math.exp(log_gammaincc(df / 2.0, np.array([x / 2.0]))[0]))


@_vec
def chi2_cdf(x: float, df: float) -> float:
    if x <= 0:
        return 0.0
    return float(-math.expm1(log_gammaincc(df / 2.0, np.array([x / 2.0]))[0]))


@_vec
def f_sf(f: float, d1: float, d2: float) -> float:
    if f <= 0:
        return 1.0
    return betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


@_vec
def f_cdf(f: float, d1: float, d2: float) -> float:
    if f <= 0:
        return 0.0
    return betaincc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def _invert(cdf: Callable[[float], float], p: float, lo: float, hi: float, positive: bool) -> float:
    """求单调递增 cdf 的反函数：先扩大区间直到包住 p，再二分。"""
    if not 0.0 < p < 1.0:
        if p == 0.0:
            return 0.0 if positive else -math.inf
        if p == 1.0:
            return math.inf
        return math.nan
    while cdf(hi) < p:
        lo, hi = hi, hi * 2 if hi > 0 else 1.0
        if hi > 1e300:
            return math.inf
    while cdf(lo) > p:
        if positive:
            hi, lo = lo, lo / 2
            if lo < 1e-300:
                return 0.0
        else:
            hi, lo = lo, lo * 2 if lo < 0 else -1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if cdf(mid) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-13 * max(1.0, abs(mid)):
            break
    return 0.5 * (lo + hi)


@_vec
def t_ppf(p: float, df: float) -> float:
    z = float(norm_ppf(p))
    if math.isinf(df):
        return z
    if p == 0.5:
        return 0.0
    # t 的分位数比正态更远，用正态值作为起点（上尾时 hi 从 z 向外扩）
    if p > 0.5:
        return _invert(lambda v: t_cdf(v, df), p, 0.0, max(z, 1e-3) * 1.5, False)
    return -_invert(lambda v: t_cdf(v, df), 1 - p, 0.0, max(-z, 1e-3) * 1.5, False)


@_vec
def chi2_ppf(p: float, df: float) -> float:
    return _invert(lambda v: chi2_cdf(v, df), p, df / 4 + 1e-3, df + 3 * math.sqrt(2 * df) + 1, True)


@_vec
def f_ppf(p: float, d1: float, d2: float) -> float:
    return _invert(lambda v: f_cdf(v, d1, d2), p, 0.1, 4.0, True)


def beta_ppf(p: float, a: float, b: float) -> float:
    if p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if betainc(a, b, mid) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-15:
            break
    return 0.5 * (lo + hi)


# ------------------------------------------------------------------ 离散分布
def binom_pmf(k: int, n: int, p: float) -> float:
    if k < 0 or k > n:
        return 0.0
    if p == 0.0:
        return 1.0 if k == 0 else 0.0
    if p == 1.0:
        return 1.0 if k == n else 0.0
    return math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                    + k * math.log(p) + (n - k) * math.log1p(-p))


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(X ≤ k)。"""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return betaincc(k + 1.0, n - k, p)


def binom_sf(k: int, n: int, p: float) -> float:
    """P(X ≥ k)。"""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return betainc(float(k), n - k + 1.0, p)


# ------------------------------------------------------------------ 第 3 轮：伽马、双伽马、非中心 t
def digamma(x: float) -> float:
    """双伽马函数 ψ(x)（x > 0）：小 x 用递推 ψ(x) = ψ(x+1) − 1/x 抬到 x ≥ 10，再用渐近展开
    （Abramowitz & Stegun 6.3.18）。相对误差约 1e-14。"""
    if x <= 0:
        raise ValueError("digamma 只用于 x > 0")
    acc = 0.0
    while x < 10.0:
        acc -= 1.0 / x
        x += 1.0
    f = 1.0 / (x * x)
    return acc + math.log(x) - 0.5 / x - f * (1 / 12 - f * (1 / 120 - f * (1 / 252 - f * (1 / 240 - f * 5 / 660))))


def trigamma(x: float) -> float:
    """三伽马函数 ψ′(x)（x > 0），同样递推 + 渐近展开（A&S 6.4.12）。"""
    if x <= 0:
        raise ValueError("trigamma 只用于 x > 0")
    acc = 0.0
    while x < 10.0:
        acc += 1.0 / (x * x)
        x += 1.0
    f = 1.0 / (x * x)
    return acc + 1.0 / x + 0.5 * f + (1.0 / x) * f * (1 / 6 - f * (1 / 30 - f * (1 / 42 - f / 30)))


@_vec
def gamma_cdf(x: float, shape: float, scale: float = 1.0) -> float:
    """伽马分布 P(X ≤ x)，P(X ≤ x) = P(χ²_{2k} ≤ 2x/θ)。"""
    if x <= 0:
        return 0.0
    return float(-math.expm1(log_gammaincc(shape, np.array([x / scale]))[0]))


@_vec
def gamma_sf(x: float, shape: float, scale: float = 1.0) -> float:
    if x <= 0:
        return 1.0
    return float(math.exp(log_gammaincc(shape, np.array([x / scale]))[0]))


@_vec
def gamma_ppf(p: float, shape: float, scale: float = 1.0) -> float:
    return float(chi2_ppf(p, 2.0 * shape)) * scale / 2.0


def nct_cdf(t: float, df: float, nc: float) -> float:
    """非中心 t 分布的分布函数 P(T ≤ t)，T = (Z + δ)/√(χ²_ν/ν)。

    按 Lenth (1989, Applied Statistics 38, 185–189，算法 AS 243) 的级数（自行实现）：t ≥ 0 时
      F(t) = Φ(−δ) + ½ Σⱼ [Pⱼ·I_x(j+½, ν/2) + Qⱼ·I_x(j+1, ν/2)]，x = t²/(t²+ν)，
      Pⱼ = e^{−δ²/2}(δ²/2)ʲ/j!，Qⱼ = e^{−δ²/2}(δ²/2)ʲ·δ/(√2·Γ(j+3/2))；
    t < 0 时 F(t; ν, δ) = 1 − F(−t; ν, −δ)。从泊松权重的众数 j₀ 出发，正则化不完全贝塔函数用递推
    I_x(a+1, b) = I_x(a, b) − x^a(1−x)^b / (a·B(a, b)) 向两边展开，每次只调用两次不完全贝塔函数。"""
    t, df, nc = float(t), float(df), float(nc)
    if not df > 0:
        raise ValueError("自由度须为正")
    if math.isinf(t):
        return 1.0 if t > 0 else 0.0
    if t < 0:
        return 1.0 - nct_cdf(-t, df, -nc)
    if nc == 0.0:
        return float(t_cdf(t, df))
    base = 0.5 * math.erfc(nc / SQRT2)               # Φ(−δ)
    if t == 0.0:
        return base
    lam = 0.5 * nc * nc
    b = df / 2.0
    lt = math.log(t * t + df)
    lx, l1x = 2.0 * math.log(t) - lt, math.log(df) - lt
    llam = math.log(lam)
    ldel = math.log(abs(nc)) - 0.5 * math.log(2.0)
    sgn = 1.0 if nc > 0 else -1.0
    lgb = math.lgamma(b)

    def wp(j: int) -> float:
        return math.exp(-lam + j * llam - math.lgamma(j + 1.0))

    def wq(j: int) -> float:
        return sgn * math.exp(-lam + j * llam - math.lgamma(j + 1.5) + ldel)

    def g(a: float) -> float:                          # x^a (1−x)^b / (a·B(a, b))
        return math.exp(math.lgamma(a + b) - math.lgamma(a + 1.0) - lgb + a * lx + b * l1x)

    j0 = int(lam)
    x = math.exp(lx)
    ia0, ib0 = betainc(j0 + 0.5, b, x), betainc(j0 + 1.0, b, x)
    total = 0.0
    ia, ib = ia0, ib0
    j = j0
    while True:                                        # 向上
        pj, qj = wp(j), wq(j)
        term = pj * ia + qj * ib
        total += term
        if j > j0 + 5 and (pj + abs(qj)) < 1e-16 and abs(term) < 1e-16:
            break
        if j > j0 + 100000:
            break
        ia -= g(j + 0.5)
        ib -= g(j + 1.0)
        ia, ib = max(ia, 0.0), max(ib, 0.0)
        j += 1
    ia, ib = ia0, ib0
    j = j0
    while j > 0:                                       # 向下：I_x(a−1, b) = I_x(a, b) + g(a−1)
        j -= 1
        ia += g(j + 0.5)
        ib += g(j + 1.0)
        pj, qj = wp(j), wq(j)
        term = pj * ia + qj * ib
        total += term
        if (pj + abs(qj)) < 1e-16 and j < j0 - 5:
            break
    return float(min(1.0, max(0.0, base + 0.5 * total)))


def nct_ppf(p: float, df: float, nc: float) -> float:
    """非中心 t 分布的分位数（二分法求 nct_cdf 的反函数）。"""
    p = float(p)
    if not 0.0 < p < 1.0:
        return -math.inf if p <= 0 else math.inf
    z = float(norm_ppf(p))
    guess = nc + z * math.sqrt(1.0 + nc * nc / (2.0 * df))
    lo, hi = guess - 2.0 - abs(guess), guess + 2.0 + abs(guess)
    f = lambda v: nct_cdf(v, df, nc)
    while f(lo) > p:
        lo -= 2.0 * (hi - lo)
    while f(hi) < p:
        hi += 2.0 * (hi - lo)
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f(mid) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-12 * max(1.0, abs(mid)):
            break
    return 0.5 * (lo + hi)
