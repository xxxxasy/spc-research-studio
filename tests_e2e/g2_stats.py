"""g2 用例自己的统计函数（只用 numpy 和标准库，不调用软件里的任何函数）。

正态分位数用 Acklam 有理逼近再做一步牛顿修正；F、Beta 分位数用正则化不完全 Beta 函数（Lentz 连分式，
Numerical Recipes 6.4）二分求根。用来独立核对控制限。
"""
from __future__ import annotations

import math
from math import comb, erf, exp, lgamma, log, sqrt
from typing import List

import numpy as np


def norm_cdf(x: float) -> float:
    return 0.5 * (1 + erf(x / sqrt(2)))


def norm_ppf(p: float) -> float:
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    pl = 0.02425
    if p < pl:
        q = sqrt(-2 * log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    elif p <= 1 - pl:
        q = p - 0.5
        r = q * q
        x = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    else:
        q = sqrt(-2 * log(1 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    e = norm_cdf(x) - p
    u = e * sqrt(2 * math.pi) * exp(x * x / 2)
    return x - u / (1 + x * u / 2)


def _betacf(a: float, b: float, x: float) -> float:
    tiny, qab, qap, qam = 1e-300, a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c; c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c; c = c if abs(c) > tiny else tiny
        de = d * c
        h *= de
        if abs(de - 1) < 1e-15:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """正则化不完全 Beta 函数 I_x(a, b)。"""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = lgamma(a + b) - lgamma(a) - lgamma(b) + a * log(x) + b * log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return exp(lbt) * _betacf(a, b, x) / a
    return 1 - exp(lbt) * _betacf(b, a, 1 - x) / b


def beta_ppf(p: float, a: float, b: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if betainc(a, b, mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def f_ppf(p: float, d1: float, d2: float) -> float:
    x = beta_ppf(p, d1 / 2, d2 / 2)
    return d2 * x / (d1 * (1 - x))


def chi2_ppf(p: float, k: float) -> float:
    """卡方分位数：正则化下不完全 Gamma 函数二分求根（级数 + 连分式，NR 6.2）。"""
    def gammp(a, x):
        if x <= 0:
            return 0.0
        if x < a + 1:
            s = t = 1 / a
            ap = a
            for _ in range(1000):
                ap += 1; t *= x / ap; s += t
                if abs(t) < abs(s) * 1e-15:
                    break
            return s * exp(-x + a * log(x) - lgamma(a))
        b = x + 1 - a; c = 1e300; d = 1 / b; h = d
        for i in range(1, 1000):
            an = -i * (i - a); b += 2
            d = an * d + b; d = 1 / (d if abs(d) > 1e-300 else 1e-300)
            c = b + an / c; c = c if abs(c) > 1e-300 else 1e-300
            de = d * c; h *= de
            if abs(de - 1) < 1e-15:
                break
        return 1 - exp(-x + a * log(x) - lgamma(a)) * h
    lo, hi = 0.0, max(10.0, 10 * k)
    for _ in range(200):
        mid = (lo + hi) / 2
        if gammp(k / 2, mid / 2) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def binom_pmf(n: int, p: float) -> List[float]:
    return [comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(n + 1)]


def signed_rank_pmf(n: int) -> np.ndarray:
    """Wilcoxon 符号秩统计量 T⁺（0…n(n+1)/2）的精确分布（各点独立、无平局、对称于 θ₀）。"""
    m = n * (n + 1) // 2
    cnt = np.zeros(m + 1)
    cnt[0] = 1
    for r in range(1, n + 1):
        new = cnt.copy()
        new[r:] += cnt[:-r] if r <= m else 0
        cnt = new
    return cnt / 2 ** n


# 控制图常数（Montgomery《统计质量控制导论》附表 VI），也按定义用数值积分核对
def d2(n: int) -> float:
    """极差的期望 / σ：d₂(n) = ∫ [1 − (1−Φ(x))ⁿ − Φ(x)ⁿ] dx。"""
    x = np.linspace(-9, 9, 36001)
    Phi = np.array([norm_cdf(v) for v in x])
    return float(np.trapezoid(1 - (1 - Phi) ** n - Phi ** n, x))


def c4(n: int) -> float:
    return sqrt(2 / (n - 1)) * exp(lgamma(n / 2) - lgamma((n - 1) / 2))


TABLE = {   # n: (d2, d3, c4, A2, A3, D3, D4, B3, B4)
    2: (1.128, 0.853, 0.7979, 1.880, 2.659, 0, 3.267, 0, 3.267),
    3: (1.693, 0.888, 0.8862, 1.023, 1.954, 0, 2.574, 0, 2.568),
    4: (2.059, 0.880, 0.9213, 0.729, 1.628, 0, 2.282, 0, 2.266),
    5: (2.326, 0.864, 0.9400, 0.577, 1.427, 0, 2.114, 0, 2.089),
}


def weibull_mle(t) -> tuple:
    """两参数 Weibull 的极大似然估计（形状 k 的似然方程用二分求根），返回 (形状, 尺度)。"""
    t = np.asarray(t, float)
    lt = np.log(t)

    def g(k):
        tk = t ** k
        return (tk * lt).sum() / tk.sum() - 1 / k - lt.mean()
    lo, hi = 0.01, 50.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if g(mid) < 0:
            lo = mid
        else:
            hi = mid
    k = (lo + hi) / 2
    return k, float((t ** k).mean() ** (1 / k))
