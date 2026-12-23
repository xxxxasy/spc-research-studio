"""统计模块的公共工具。"""
from __future__ import annotations

import math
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


FULL_DIGITS = 15   # 双精度可靠的有效数字位数：默认输出不再丢信息


def r(v: float, nd: int = FULL_DIGITS) -> Any:
    """转成 JSON 友好的浮点数；非有限值变为 None。

    默认保留 15 位有效数字（相当于完整的双精度）。以前统一保留 6 位：偏移大、波动小的数据
    （例如 125000 ± 0.01、晶圆厚度 125.0034 ± 0.002）的点和控制限会被量化成台阶，甚至画成一条直线，
    和用未取整的值算出的判异结果对不上。显示时的位数由界面按数据的离散程度决定（见 fmt_res）。
    显式给出 nd 的地方（百分比、p 值这类本身就是显示量的输出）照旧。"""
    if v is None:
        return None
    v = float(v)
    if not np.isfinite(v):
        return None
    return float(f"{v:.{nd}g}")


def fmt_res(v: Any, res: Any = None, d: int = 4) -> str:
    """按分辨率 res（例如 σ/100，或数据极差/1000）格式化：小数位数足以区分 res 量级的差异。

    res 缺省或不是正数时按 d 位有效数字。用于说明文字里的中心线、控制限等"位置"量：
    125000.035（σ = 0.01）写成 125000.035，而不是 1.25e+05。"""
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not np.isfinite(x):
        return "—"
    try:
        rr = float(res) if res is not None else 0.0
    except (TypeError, ValueError):
        rr = 0.0
    if not (rr > 0 and np.isfinite(rr)):
        return f"{x:.{d}g}"
    dec = int(min(12, max(0, math.ceil(-math.log10(rr)))))
    if abs(x) < 1e5 and dec <= d:
        if x != 0 and abs(x) < 1e-3:
            return f"{x:.2e}"
        dec = d                       # 普通数据：与原来的写法（d 位小数、去掉末尾的 0）相同
    s = f"{x:.{dec}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def job_progress(frac: float, msg: Any = None) -> None:
    """在后台任务里报告进度并检查“取消”（engine.jobctl；没有后台任务时什么都不做）。统计模块只在长循环里调用。"""
    from ..engine import jobctl
    if jobctl.current() is None:
        return
    jobctl.check()
    jobctl.report(frac, msg)
