"""统计模块的公共工具。"""
from __future__ import annotations

from typing import Any

import numpy as np


class StatsError(ValueError):
    """输入不满足检验条件（返回给网页显示）。"""


def clean(x: Any, name: str = "数据", min_n: int = 2) -> np.ndarray:
    """转成一维浮点数组并去掉缺失值；有效值太少时报错。"""
    a = np.asarray(x, dtype=float).ravel()
    a = a[np.isfinite(a)]
    if a.size < min_n:
        raise StatsError(f"{name}的有效值只有 {a.size} 个，至少需要 {min_n} 个")
    return a


def p_from_stat(sf_value: float, cdf_value: float, alternative: str) -> float:
    """由统计量的上尾 sf 与下尾 cdf 得到 p 值。alternative = two-sided / greater / less。"""
    if alternative == "greater":
        return float(sf_value)
    if alternative == "less":
        return float(cdf_value)
    if alternative == "two-sided":
        return float(min(1.0, 2.0 * min(sf_value, cdf_value)))
    raise StatsError("备择假设须为 two-sided、greater 或 less")


def r(v: float, nd: int = 6) -> Any:
    """保留有效数字，便于输出 JSON；非有限值变为 None。"""
    if v is None:
        return None
    v = float(v)
    if not np.isfinite(v):
        return None
    return float(f"{v:.{nd}g}")
