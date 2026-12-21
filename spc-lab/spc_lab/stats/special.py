"""特殊函数：误差函数与正态分布函数、不完全伽马函数、不完全贝塔函数、t 分布函数。只依赖 math 与 numpy（不引入 scipy）。

全项目共用这一份实现（以前在 stats/dist.py、engine/calibrate.py、engine/estimated.py、stats/optimize.py、
engine/vsi.py、charts/special.py 里各有一份）。

正态分布函数有两种精度：
  norm_cdf / norm_sf        逐元素调用 math.erfc，双精度准确，尾部也不损失精度；
  norm_cdf_erf              0.5·(1 + erf(x/√2))，中心附近准确，尾部（x < −6）有相减误差；马尔可夫链校准沿用这个形式；
  norm_cdf_nr / norm_sf_nr  Numerical Recipes 的 erfcc 切比雪夫近似（相对误差 < 1.2e-7），纯 numpy 向量运算，最快，
                            用于大批量计算（估计参数下的条件 ARL、优化的目标函数）。
不完全伽马、不完全贝塔函数按 Numerical Recipes 第 6.2、6.4 节（级数 + Lentz 连分式）。
"""
from __future__ import annotations

import math
from typing import Any, Optional, Union

import numpy as np

SQRT2 = math.sqrt(2.0)

ArrayLike = Union[float, np.ndarray]

_ERFC = np.frompyfunc(math.erfc, 1, 1)
_ERF = np.frompyfunc(math.erf, 1, 1)


# ====================================================================== 误差函数与正态分布
def erfc(x: Any) -> Any:
    """互补误差函数（逐元素 math.erfc，双精度准确）。标量输入返回 float。"""
    if np.ndim(x) == 0:
        return math.erfc(float(x))
    return np.asarray(_ERFC(np.asarray(x, dtype=float)), dtype=float)


def erf(x: Any) -> Any:
    """误差函数（逐元素 math.erf）。标量输入返回 float。"""
    if np.ndim(x) == 0:
        return math.erf(float(x))
    return np.asarray(_ERF(np.asarray(x, dtype=float)), dtype=float)


def norm_cdf(x: Any) -> Any:
    """标准正态分布函数 Φ(x) = erfc(−x/√2)/2（双精度准确）。标量输入返回 float。"""
    if np.ndim(x) == 0:
        return 0.5 * math.erfc(-float(x) / SQRT2)
    return 0.5 * np.asarray(_ERFC(-np.asarray(x, dtype=float) / SQRT2), dtype=float)


def norm_sf(x: Any) -> Any:
    """标准正态上尾概率 1 − Φ(x) = erfc(x/√2)/2（双精度准确）。标量输入返回 float。"""
    if np.ndim(x) == 0:
        return 0.5 * math.erfc(float(x) / SQRT2)
    return 0.5 * np.asarray(_ERFC(np.asarray(x, dtype=float) / SQRT2), dtype=float)


def _pdf1(z: float) -> float:
    return math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


_PDF = np.frompyfunc(_pdf1, 1, 1)


def norm_pdf(x: Any) -> Any:
    """标准正态密度。标量输入返回 float。"""
    if np.ndim(x) == 0:
        return _pdf1(float(x))
    return np.asarray(_PDF(np.asarray(x, dtype=float)), dtype=float)


def norm_cdf_erf(x: Any) -> np.ndarray:
    """Φ(x) = 0.5·(1 + erf(x/√2))，返回数组。中心附近准确；尾部请用 norm_cdf / norm_sf。"""
    x = np.asarray(x, dtype=float)
    return 0.5 * (1.0 + np.asarray(_ERF(x / SQRT2), dtype=float))


def erfc_nr(x: Any) -> np.ndarray:
    """互补误差函数的切比雪夫近似（Numerical Recipes erfcc，各处相对误差 < 1.2e-7），纯 numpy 向量运算。"""
    x = np.asarray(x, dtype=float)
    z = np.abs(x)
    t = 1.0 / (1.0 + 0.5 * z)
    ans = t * np.exp(-z * z - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (
        -0.18628806 + t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))))
    return np.where(x >= 0, ans, 2.0 - ans)


def norm_cdf_nr(x: Any) -> np.ndarray:
    """Φ(x) 的快速近似（erfc_nr，相对误差 < 1.2e-7）。"""
    return 0.5 * erfc_nr(-np.asarray(x, dtype=float) / SQRT2)


def norm_sf_nr(x: Any) -> np.ndarray:
    """1 − Φ(x) 的快速近似（erfc_nr，相对误差 < 1.2e-7）。"""
    return 0.5 * erfc_nr(np.asarray(x, dtype=float) / SQRT2)


# ====================================================================== 不完全伽马函数
def _gamma_iters(a: float, floor: int = 0) -> int:
    """级数 / 连分式需要的项数：x 靠近 a 时约需 O(√a) 项（相邻项比约为 1 − j/a），上限随形状参数增大。
    以前固定 300 / 1000 项，形状参数很大时静默截断（chi2_sf(50000, 50000) 得 0.528，应约 0.499）。"""
    return max(int(floor), int(30.0 * math.sqrt(max(a, 0.0))) + 100)


class GammaConvergenceError(ArithmeticError):
    """不完全伽马函数的级数或连分式在迭代上限内没有收敛。"""


def gammp(a: float, x: float) -> float:
    """正则化下不完全伽马函数 P(a, x)（标量；级数 / 连分式，Numerical Recipes 6.2）。
    迭代上限随 a 增大；不收敛时抛 GammaConvergenceError，不再返回截断后的错误值。"""
    if x <= 0.0:
        return 0.0
    gln = math.lgamma(a)
    iters = _gamma_iters(a, 1000)
    if x < a + 1.0:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(iters):
            ap += 1.0
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-15:
                break
        else:
            raise GammaConvergenceError(f"不完全伽马函数 P({a:g}, {x:g}) 的级数未收敛")
        return min(1.0, s * math.exp(-x + a * math.log(x) - gln))
    b, c, d = x + 1.0 - a, 1e300, 1.0 / (x + 1.0 - a)
    hh = d
    for i in range(1, iters):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        de = d * c
        hh *= de
        if abs(de - 1.0) < 1e-15:
            break
    else:
        raise GammaConvergenceError(f"不完全伽马函数 P({a:g}, {x:g}) 的连分式未收敛")
    return max(0.0, 1.0 - math.exp(-x + a * math.log(x) - gln) * hh)


def log_gammaincc(s: float, x: Any, iters: Optional[int] = None) -> np.ndarray:
    """正则化上不完全伽马函数的对数 ln Q(s, x)，s > 0，x ≥ 0（向量化）。

    x < s + 1 用级数求 P = 1 − Q；否则用 Lentz 连分式直接求 Q，后者在尾部不会下溢。
    迭代上限默认随 s 增大（约 30√s + 300）；不收敛时抛 GammaConvergenceError。
    """
    iters = _gamma_iters(s, 300) if iters is None else int(iters)
    x = np.asarray(x, dtype=float)
    out = np.zeros_like(x)
    lg = math.lgamma(s)
    pos = x > 0
    xs = np.where(pos, x, 1.0)
    lead = -xs + s * np.log(xs) - lg

    ser = pos & (x < s + 1)
    if ser.any():
        xv = xs[ser]
        term = np.full(xv.shape, 1.0 / s)
        total = term.copy()
        a = s
        for _ in range(iters):
            a += 1.0
            term = term * xv / a
            total += term
            if np.all(term < total * 1e-16):
                break
        else:
            raise GammaConvergenceError(f"不完全伽马函数 Q({s:g}, x) 的级数未收敛")
        p = np.exp(lead[ser]) * total
        out[ser] = np.log1p(-np.minimum(p, 1.0 - 1e-300))

    cf = pos & ~(x < s + 1)
    if cf.any():
        xv = xs[cf]
        tiny = 1e-300
        b = xv + 1.0 - s
        c = np.full(xv.shape, 1.0 / tiny)
        d = 1.0 / b
        h = d.copy()
        for i in range(1, iters + 1):
            an = -i * (i - s)
            b = b + 2.0
            d = an * d + b
            d = np.where(np.abs(d) < tiny, tiny, d)
            c = b + an / c
            c = np.where(np.abs(c) < tiny, tiny, c)
            d = 1.0 / d
            delta = d * c
            h = h * delta
            if np.all(np.abs(delta - 1.0) < 1e-15):
                break
        else:
            raise GammaConvergenceError(f"不完全伽马函数 Q({s:g}, x) 的连分式未收敛")
        out[cf] = lead[cf] + np.log(h)
    return out


def chi2_logsf(x: Any, df: float) -> np.ndarray:
    """卡方分布的对数生存函数 ln P(χ²_df > x)。"""
    return log_gammaincc(df / 2.0, np.asarray(x, dtype=float) / 2.0)


# ====================================================================== 不完全贝塔函数
def betacf(a: float, b: float, x: float) -> float:
    """不完全贝塔函数的连分式（修正 Lentz 法，Numerical Recipes 6.4）。"""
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
    """正则化不完全贝塔函数 I_x(a, b)（标量）。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbt) * betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * betacf(b, a, 1.0 - x) / b


def betaincc(a: float, b: float, x: float) -> float:
    """1 − I_x(a, b)，在上尾保持精度。"""
    return betainc(b, a, 1.0 - x)


# ====================================================================== t 分布
def t_sf_scalar(t: float, df: float) -> float:
    """t 分布上尾概率 P(T > t)（标量；df = ∞ 时为正态）。"""
    if math.isinf(df):
        return 0.5 * math.erfc(t / SQRT2)
    x = df / (df + t * t)
    half = 0.5 * betainc(df / 2.0, 0.5, x)
    return half if t >= 0 else 1.0 - half


def t_cdf_scalar(t: float, df: float) -> float:
    """t 分布函数 P(T ≤ t)（标量）。"""
    return t_sf_scalar(-t, df)


__all__ = ["SQRT2", "erfc", "erf", "norm_cdf", "norm_sf", "norm_pdf", "norm_cdf_erf", "erfc_nr", "norm_cdf_nr",
           "norm_sf_nr", "gammp", "GammaConvergenceError", "log_gammaincc", "chi2_logsf", "betacf", "betainc", "betaincc", "t_sf_scalar",
           "t_cdf_scalar"]
