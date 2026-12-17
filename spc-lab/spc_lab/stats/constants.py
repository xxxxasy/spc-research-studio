"""控制图常数：d₂、d₃、c₄ 以及由它们导出的 A₂、A₃、B₃、B₄、D₃、D₄（全项目共用这一份）。

  d₂(n) = E[R/σ]，d₃(n) = SD[R/σ]（n 个独立正态观测的极差 R），c₄(n) = E[s/σ]（样本标准差 s）。

数值来源：
  c₄  闭式解 √(2/(n−1))·Γ(n/2)/Γ((n−1)/2)，用 lgamma 计算，对任意 n 精确；
  d₂  数值积分 d₂ = ∫ [1 − Φ(x)ⁿ − (1 − Φ(x))ⁿ] dx（被积函数是偶函数，在 [0, 14] 上用梯形法，步长 0.005；
      被积函数解析且衰减很快，梯形法误差约 1e-14），对任意 n 精确；
  d₃  n ≤ 25 用公开表值（Montgomery《统计质量控制导论》附表 VI / ASTM E2587，三位小数），
      n > 25 用二重积分 E[R²] = 2∫∫_{x<y} [1 − Φ(y)ⁿ − (1 − Φ(x))ⁿ + (Φ(y) − Φ(x))ⁿ] dx dy 求 d₃ = √(E[R²] − d₂²)
      （两种步长的梯形法 + Richardson 外推，误差约 1e-12）；
      d3_exact(n) 对所有 n 都用积分（不取三位小数的表值）。
  A₂、A₃、B₃、B₄、D₃、D₄  n ≤ 25 用附表 VI 的三位小数表值（与教科书、商业软件的输出一致），
      n > 25 按定义式计算：A₂ = 3/(d₂√n)，A₃ = 3/(c₄√n)，B₃,₄ = 1 ∓ 3√(1 − c₄²)/c₄，D₃,₄ = 1 ∓ 3d₃/d₂（下限截到 0）。

所有函数对同一个 n 只算一次（functools.lru_cache）；参数也可以是整数数组，返回同形状的数组。
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Dict

import numpy as np

from ._util import StatsError
from .special import norm_cdf, norm_sf

TABLE_MAX = 25   # 附表 VI 覆盖的最大子组大小

# Montgomery 附表 VI（n = 2…25）。d₂、c₄ 的表值只用于核对（函数返回精确值）。
D2_TABLE: Dict[int, float] = {
    2: 1.128, 3: 1.693, 4: 2.059, 5: 2.326, 6: 2.534, 7: 2.704, 8: 2.847, 9: 2.970, 10: 3.078, 11: 3.173,
    12: 3.258, 13: 3.336, 14: 3.407, 15: 3.472, 16: 3.532, 17: 3.588, 18: 3.640, 19: 3.689, 20: 3.735,
    21: 3.778, 22: 3.819, 23: 3.858, 24: 3.895, 25: 3.931}
D3_TABLE: Dict[int, float] = {
    2: 0.853, 3: 0.888, 4: 0.880, 5: 0.864, 6: 0.848, 7: 0.833, 8: 0.820, 9: 0.808, 10: 0.797, 11: 0.787,
    12: 0.778, 13: 0.770, 14: 0.763, 15: 0.756, 16: 0.750, 17: 0.744, 18: 0.739, 19: 0.734, 20: 0.729,
    21: 0.724, 22: 0.720, 23: 0.716, 24: 0.712, 25: 0.708}
C4_TABLE: Dict[int, float] = {
    2: 0.7979, 3: 0.8862, 4: 0.9213, 5: 0.9400, 6: 0.9515, 7: 0.9594, 8: 0.9650, 9: 0.9693, 10: 0.9727,
    11: 0.9754, 12: 0.9776, 13: 0.9794, 14: 0.9810, 15: 0.9823, 16: 0.9835, 17: 0.9845, 18: 0.9854,
    19: 0.9862, 20: 0.9869, 21: 0.9876, 22: 0.9882, 23: 0.9887, 24: 0.9892, 25: 0.9896}
FACTOR_TABLE: Dict[str, Dict[int, float]] = {
    "A2": {2: 1.880, 3: 1.023, 4: 0.729, 5: 0.577, 6: 0.483, 7: 0.419, 8: 0.373, 9: 0.337, 10: 0.308,
           11: 0.285, 12: 0.266, 13: 0.249, 14: 0.235, 15: 0.223, 16: 0.212, 17: 0.203, 18: 0.194,
           19: 0.187, 20: 0.180, 21: 0.173, 22: 0.167, 23: 0.162, 24: 0.157, 25: 0.153},
    "A3": {2: 2.659, 3: 1.954, 4: 1.628, 5: 1.427, 6: 1.287, 7: 1.182, 8: 1.099, 9: 1.032, 10: 0.975,
           11: 0.927, 12: 0.886, 13: 0.850, 14: 0.817, 15: 0.789, 16: 0.763, 17: 0.739, 18: 0.718,
           19: 0.698, 20: 0.680, 21: 0.663, 22: 0.647, 23: 0.633, 24: 0.619, 25: 0.606},
    "B3": {2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.030, 7: 0.118, 8: 0.185, 9: 0.239, 10: 0.284,
           11: 0.321, 12: 0.354, 13: 0.382, 14: 0.406, 15: 0.428, 16: 0.448, 17: 0.466, 18: 0.482,
           19: 0.497, 20: 0.510, 21: 0.523, 22: 0.534, 23: 0.545, 24: 0.555, 25: 0.565},
    "B4": {2: 3.267, 3: 2.568, 4: 2.266, 5: 2.089, 6: 1.970, 7: 1.882, 8: 1.815, 9: 1.761, 10: 1.716,
           11: 1.679, 12: 1.646, 13: 1.618, 14: 1.594, 15: 1.572, 16: 1.552, 17: 1.534, 18: 1.518,
           19: 1.503, 20: 1.490, 21: 1.477, 22: 1.466, 23: 1.455, 24: 1.445, 25: 1.435},
    "D3": {2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.076, 8: 0.136, 9: 0.184, 10: 0.223,
           11: 0.256, 12: 0.283, 13: 0.307, 14: 0.328, 15: 0.347, 16: 0.363, 17: 0.378, 18: 0.391,
           19: 0.403, 20: 0.415, 21: 0.425, 22: 0.434, 23: 0.443, 24: 0.451, 25: 0.459},
    "D4": {2: 3.267, 3: 2.574, 4: 2.282, 5: 2.114, 6: 2.004, 7: 1.924, 8: 1.864, 9: 1.816, 10: 1.777,
           11: 1.744, 12: 1.717, 13: 1.693, 14: 1.672, 15: 1.653, 16: 1.637, 17: 1.622, 18: 1.608,
           19: 1.597, 20: 1.585, 21: 1.575, 22: 1.566, 23: 1.557, 24: 1.548, 25: 1.541},
}


def _n(n: Any) -> int:
    if isinstance(n, (bool, np.bool_)) or int(n) != n:
        raise StatsError("子组大小须为整数")
    k = int(n)
    if k < 2:
        raise StatsError("子组大小至少为 2")
    return k


def _elementwise(f):
    """让 f(n) 同时接受整数和整数数组（数组时逐个查缓存）。"""
    def g(n: Any) -> Any:
        if np.ndim(n) == 0:
            return f(_n(n))
        arr = np.asarray(n)
        return np.array([f(_n(v)) for v in arr.ravel()], dtype=float).reshape(arr.shape)
    g.__name__ = f.__name__
    g.__doc__ = f.__doc__
    g.cache_info = getattr(f, "cache_info", None)   # type: ignore[attr-defined]
    return g


# ====================================================================== c₄、d₂、d₃
@lru_cache(maxsize=None)
def _c4(n: int) -> float:
    return math.sqrt(2.0 / (n - 1)) * math.exp(math.lgamma(n / 2) - math.lgamma((n - 1) / 2))


_D2_STEP, _D2_LIM = 0.005, 14.0


@lru_cache(maxsize=None)
def _d2(n: int) -> float:
    x = np.arange(0.0, _D2_LIM + _D2_STEP / 2, _D2_STEP)
    q = norm_sf(x)                                     # 1 − Φ(x)，尾部精确
    g = -np.expm1(n * np.log1p(-q)) - q ** n           # 1 − Φⁿ − (1 − Φ)ⁿ，避免 1 − (1 − q)ⁿ 的相减误差
    # 偶函数：∫_{−∞}^{∞} = 2∫_0^∞；全直线上的梯形法在 0 处没有端点修正，取 g(0) 的一半
    return float(2.0 * _D2_STEP * (np.sum(g) - 0.5 * g[0]))


def _er2_grid(n: int, h: float, lim: float = 9.0) -> float:
    """E[(R/σ)²] 的二重积分，在 [−lim, lim]² 的三角形区域上用梯形法（对角线取一半权重）。误差为 O(h²)。"""
    g = np.linspace(-lim, lim, int(round(2 * lim / h)) + 1)
    h = g[1] - g[0]
    F = norm_cdf(g)
    Fy, Fx = F[None, :], F[:, None]
    integ = 1 - Fy ** n - (1 - Fx) ** n + np.clip(Fy - Fx, 0, None) ** n
    integ = integ * ((g[None, :] > g[:, None]) + 0.5 * np.eye(g.size))
    w = np.full(g.size, h)
    w[0] = w[-1] = h / 2
    return 2 * float(w @ integ @ w)


@lru_cache(maxsize=None)
def _d3_exact(n: int) -> float:
    # 步长 0.02 与 0.01 两次积分做 Richardson 外推，消去 O(h²) 的对角线误差（n = 2 时与精确值 √(2 − 4/π) 相差约 1e-13；
    # 只用 h = 0.01 一次积分时误差约 1e-5）
    er2 = (4 * _er2_grid(n, 0.01) - _er2_grid(n, 0.02)) / 3
    return math.sqrt(max(er2 - _d2(n) ** 2, 0.0))


@lru_cache(maxsize=None)
def _d3(n: int) -> float:
    return D3_TABLE[n] if n <= TABLE_MAX else _d3_exact(n)


c4 = _elementwise(_c4)
c4.__doc__ = "标准差的无偏常数 c₄(n) = E[s/σ]（闭式解，任意 n）。"
d2 = _elementwise(_d2)
d2.__doc__ = "极差的无偏常数 d₂(n) = E[R/σ]（数值积分，误差约 1e-14，任意 n）。"
d3 = _elementwise(_d3)
d3.__doc__ = "极差的标准差常数 d₃(n) = SD[R/σ]：n ≤ 25 取附表 VI 的三位小数，更大的 n 用数值积分。"
d3_exact = _elementwise(_d3_exact)
d3_exact.__doc__ = "d₃(n) 的数值积分值（所有 n 都不取表值）。"


# ====================================================================== 由 d₂、d₃、c₄ 导出的控制限系数
def _factor(name: str, n: int) -> float:
    if n <= TABLE_MAX:
        return FACTOR_TABLE[name][n]
    if name == "A2":
        return 3.0 / (_d2(n) * math.sqrt(n))
    if name == "A3":
        return 3.0 / (_c4(n) * math.sqrt(n))
    if name in ("B3", "B4"):
        c = _c4(n)
        w = 3.0 * math.sqrt(1.0 - c * c) / c
        return max(0.0, 1.0 - w) if name == "B3" else 1.0 + w
    w = 3.0 * _d3(n) / _d2(n)
    return max(0.0, 1.0 - w) if name == "D3" else 1.0 + w


@lru_cache(maxsize=None)
def _A2(n: int) -> float:
    return _factor("A2", n)


@lru_cache(maxsize=None)
def _A3(n: int) -> float:
    return _factor("A3", n)


@lru_cache(maxsize=None)
def _B3(n: int) -> float:
    return _factor("B3", n)


@lru_cache(maxsize=None)
def _B4(n: int) -> float:
    return _factor("B4", n)


@lru_cache(maxsize=None)
def _D3(n: int) -> float:
    return _factor("D3", n)


@lru_cache(maxsize=None)
def _D4(n: int) -> float:
    return _factor("D4", n)


A2 = _elementwise(_A2)
A2.__doc__ = "均值—极差图的系数 A₂：X̄ ± A₂·R̄。"
A3 = _elementwise(_A3)
A3.__doc__ = "均值—标准差图的系数 A₃：X̄ ± A₃·S̄。"
B3 = _elementwise(_B3)
B3.__doc__ = "标准差图的下限系数 B₃：LCL = B₃·S̄。"
B4 = _elementwise(_B4)
B4.__doc__ = "标准差图的上限系数 B₄：UCL = B₄·S̄。"
D3 = _elementwise(_D3)
D3.__doc__ = "极差图的下限系数 D₃：LCL = D₃·R̄。"
D4 = _elementwise(_D4)
D4.__doc__ = "极差图的上限系数 D₄：UCL = D₄·R̄。"

__all__ = ["TABLE_MAX", "D2_TABLE", "D3_TABLE", "C4_TABLE", "FACTOR_TABLE", "c4", "d2", "d3", "d3_exact",
           "A2", "A3", "B3", "B4", "D3", "D4"]
