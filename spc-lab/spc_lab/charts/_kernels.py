"""经典单变量控制图的更新公式（纯函数，向量化）。

引擎的 ChartSpec(type="shewhart" / "ewma" / "cusum")（engine/charts.py 的 ChartState）与控制图库里的
同名方法（charts/univariate.py 的 Shewhart、EWMA、CUSUM）共用这几个函数，两边的统计量逐位相同。
统计量都按在控边际方差 1 标准化，报警规则统一为 stat > h。
"""
from __future__ import annotations

import math
from typing import Tuple

import numpy as np


def shewhart_stat(y: np.ndarray) -> np.ndarray:
    """Shewhart 个体值图：stat = |y_t|。"""
    return np.abs(y)


def ewma_var(lam: float, limits: str = "steady", t: int = 1) -> float:
    """EWMA 统计量 z_t 的方差（σ = 1）：稳态 λ/(2−λ)；limits="time" 时再乘 1 − (1−λ)^{2t}。"""
    v = lam / (2.0 - lam)
    if limits == "time":
        v = v * (1.0 - (1.0 - lam) ** (2 * t))
    return v


def ewma_update(z: np.ndarray, y: np.ndarray, lam: float) -> np.ndarray:
    """z_t = λy_t + (1−λ)z_{t−1}。"""
    return lam * y + (1.0 - lam) * z


def ewma_stat(z: np.ndarray, lam: float, limits: str = "steady", t: int = 1) -> np.ndarray:
    """stat = |z_t| / √Var(z_t)。"""
    return np.abs(z) / math.sqrt(ewma_var(lam, limits, t))


def cusum_update(cp: np.ndarray, cm: np.ndarray, y: np.ndarray, k: float
                 ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """两侧表格 CUSUM：C⁺ = max(0, C⁺ + y − k)，C⁻ = max(0, C⁻ − y − k)，返回 (C⁺, C⁻, max(C⁺, C⁻))。"""
    cp = np.maximum(0.0, cp + y - k)
    cm = np.maximum(0.0, cm - y - k)
    return cp, cm, np.maximum(cp, cm)


__all__ = ["shewhart_stat", "ewma_var", "ewma_update", "ewma_stat", "cusum_update"]
