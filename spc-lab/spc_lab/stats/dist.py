"""常用分布的 cdf / sf / ppf，只依赖 math 与 numpy（不引入 scipy）。

正态用 erfc；t、F、二项用正则化不完全贝塔函数（Lentz 连分式）；卡方用正则化不完全伽马函数。
分位数用"扩大区间 + 二分"求反函数，精度约 1e-12，足够统计检验使用。
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np

from .special import SQRT2, betainc, betaincc, log_gammaincc, norm_cdf, norm_pdf, norm_sf
from .special import t_cdf_scalar as _t_cdf_scalar, t_sf_scalar as _t_sf_scalar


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


# ------------------------------------------------------------------ 正态（norm_cdf、norm_sf、norm_pdf 见 special.py）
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


# ------------------------------------------------------------------ t、F、卡方
@_vec
def t_sf(t: float, df: float) -> float:
    return _t_sf_scalar(t, df)


@_vec
def t_cdf(t: float, df: float) -> float:
    return _t_cdf_scalar(t, df)


def _logq_vec(x, shape, scale):
    """ln Q(shape, x/scale)，x 可为标量或数组（形状参数是标量时整批一次算，不再逐个元素调用）。
    返回 (ndarray, 是否标量输入)；x ≤ 0 处 ln Q = 0。"""
    scalar = np.ndim(x) == 0
    xa = np.atleast_1d(np.asarray(x, dtype=float))
    out = np.zeros_like(xa)
    pos = xa > 0
    nan = np.isnan(xa)
    if pos.any():
        out[pos] = log_gammaincc(float(shape), xa[pos] / float(scale))
    out[nan] = np.nan
    return out, scalar


def _gamma_tail(x, shape, scale, upper):
    if np.ndim(shape) or np.ndim(scale):        # 形状参数是数组：逐个元素
        return np.vectorize(lambda a, b, c: float(_gamma_tail(a, b, c, upper)), otypes=[float])(x, shape, scale)
    lq, scalar = _logq_vec(x, shape, scale)
    with np.errstate(over="ignore", under="ignore"):
        v = np.exp(lq) if upper else -np.expm1(lq)
    return float(v[0]) if scalar else v.reshape(np.shape(x))


def chi2_sf(x, df):
    """P(χ²_df > x)。"""
    return _gamma_tail(x, np.asarray(df, dtype=float) / 2.0 if np.ndim(df) else float(df) / 2.0, 2.0, True)


def chi2_cdf(x, df):
    """P(χ²_df ≤ x)。"""
    return _gamma_tail(x, np.asarray(df, dtype=float) / 2.0 if np.ndim(df) else float(df) / 2.0, 2.0, False)


@_vec
def f_sf(f: float, d1: float, d2: float) -> float:
    if f <= 0:
        return 1.0
    return betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


@_vec
def f_cdf(f: float, d1: float, d2: float) -> float:
    if f <= 0:
        return 0.0
    # 直接用 I_x(d1/2, d2/2)，x = d1·f/(d1·f + d2)：下尾很小时也保持相对精度
    # （以前用 1 − I 的补，f_ppf(1e-6, 1, 1000) 处 cdf 有约 3% 的误差）
    x = d1 * f / (d1 * f + d2)
    if x >= 1.0:
        # d1·f 比 d2 大 2⁵³ 倍以上时 x 舍入成 1，cdf 恒为 1（f_ppf(1 − 1e-9, 1, 1) 停在 2⁵³ ≈ 9.0e15，R qf 4.05e17）；
        # 这时上尾 sf 很小，用 1 − sf 不损失精度
        return 1.0 - float(betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f)))
    return betainc(d1 / 2.0, d2 / 2.0, x)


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
    # 停止条件用相对容差（以前是 1e-13·max(1, |x|) 的绝对容差：chi2_ppf(1e-8, 1) ≈ 1.4e-16 这类很小的分位数
    # 只剩一两位有效数字，cdf 误差 −5.8%）。正值变量且下端大于 0 时在 log x 上二分，几十步就达到相对精度。
    for _ in range(400):
        # √lo·√hi 而不是 √(lo·hi)：分位数小于 1e-154 时 lo·hi 下溢成 0，二分会来回跳，
        # 结果只剩一两位有效数字（gamma_ppf(1e-12, 0.05) 相对误差 28%）
        mid = math.sqrt(lo) * math.sqrt(hi) if positive and lo > 0 else 0.5 * (lo + hi)
        if cdf(mid) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-14 * max(abs(mid), 1e-300):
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
    # 下尾直接对 cdf 求反（以前用对称性算 1 − p 的上尾分位数，p = 1e-8 时 1 − p 的舍入带来约 1e-8 的相对误差）
    return _invert(lambda v: t_cdf(v, df), p, min(z, -1e-3) * 1.5, 0.0, False)


@_vec
def chi2_ppf(p: float, df: float) -> float:
    if df > 1000 and 1e-12 < p < 1 - 1e-12:
        # 大自由度：每次算 cdf 都较慢（df = 1e7 时约 0.1 秒），二分要几十次（以前 chi2_ppf(0.5, 1e7) 要 3.7 秒）。
        # 用 Wilson–Hilferty 近似作起点，再做几步牛顿迭代（导数是 χ² 密度）；不收敛时退回二分
        z = float(norm_ppf(p))
        c = 2.0 / (9.0 * df)
        x = df * (1 - c + z * math.sqrt(c)) ** 3
        for _ in range(8):
            if not x > 0:
                break
            logpdf = (df / 2 - 1) * math.log(x) - x / 2 - (df / 2) * math.log(2) - math.lgamma(df / 2)
            f = float(chi2_cdf(x, df)) - p
            step = f / math.exp(logpdf)
            x -= step
            if abs(step) <= 1e-13 * abs(x):
                return x
    return _invert(lambda v: chi2_cdf(v, df), p, df / 4 + 1e-3, df + 3 * math.sqrt(2 * df) + 1, True)


@_vec
def f_ppf(p: float, d1: float, d2: float) -> float:
    return _invert(lambda v: f_cdf(v, d1, d2), p, 0.1, 4.0, True)


def beta_ppf(p: float, a: float, b: float) -> float:
    if p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    # 相对容差：很小的分位数（例如 a = b = 0.5、p = 1e-6 时约 2.5e-12）也要有完整的有效数字。
    # 先按 10³ 倍缩小上端找到下端 lo > 0，再在 log x 上二分（x < 0.5 时）
    lo, hi = 0.0, 1.0
    while hi > 1e-300 and betainc(a, b, hi * 1e-3) >= p:
        hi *= 1e-3
    lo = hi * 1e-3 if hi > 1e-300 else 0.0
    for _ in range(400):
        mid = math.sqrt(lo) * math.sqrt(hi) if lo > 0 and hi < 0.5 else 0.5 * (lo + hi)   # 防止 lo·hi 下溢
        if betainc(a, b, mid) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-15 * max(min(abs(mid), abs(1 - mid)), 1e-300):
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


def gamma_cdf(x, shape: float, scale: float = 1.0):
    """伽马分布 P(X ≤ x)，P(X ≤ x) = P(χ²_{2k} ≤ 2x/θ)。"""
    return _gamma_tail(x, shape, scale, False)


def gamma_sf(x, shape: float, scale: float = 1.0):
    return _gamma_tail(x, shape, scale, True)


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
