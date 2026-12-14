"""单条路径演示：生成一条（可含故障的）模拟序列，并计算各控制图在这条序列上的统计量与报警点。

与蒙特卡洛模拟使用同一套过程、故障与控制图定义，保证"看到的那一条"和"算 ARL 的那一万条"口径一致。
"""
from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

from .charts import ChartSpec, ChartState
from .process import IC, FaultSpec, ProcessSpec, ProcessState
from .simulate import make_rng

PATH_PURPOSE = 9  # 与校准(1)/验证(2)/失控评价(3)的随机流区分开


def simulate_path(process: ProcessSpec, length: int, seed: int, fault: FaultSpec = IC) -> np.ndarray:
    """生成长度为 length 的一条观测序列（AR(1) 已预热）。t 从 1 起算，t ≥ τ 时施加故障。
    单变量返回形状 (length,)，多元返回 (length, p)。"""
    if not 1 <= length <= 100_000:
        raise ValueError("序列长度须在 1–100000 之间")
    ps = ProcessState(process, 1, make_rng(seed, PATH_PURPOSE), fault)
    x = np.empty((length,) + ps.shape[1:])
    for t in range(1, length + 1):
        x[t - 1] = fault.apply(ps.step(t), t, ps.direction, ps.rng)[0]
    return x


def chart_on_path(chart: ChartSpec, x: np.ndarray, h: float, process: ProcessSpec = None) -> Dict[str, Any]:
    """在给定序列上运行控制图（不在报警后停止），返回统计量序列与所有超限时刻。"""
    if chart.type == "plugin":
        raise ValueError("单条路径演示不支持插件方法")
    if not h > 0:
        raise ValueError("控制限 h 须为正")
    cs = ChartState(chart, 1, process)
    stats = np.empty(x.shape[0])
    for t in range(1, x.shape[0] + 1):
        stats[t - 1] = cs.update(x[t - 1:t], t)[0]
    alarms: List[int] = [int(i) + 1 for i in np.flatnonzero(stats > h)]
    return {"stat": stats, "h": float(h), "alarms": alarms,
            "first_alarm": alarms[0] if alarms else None}
