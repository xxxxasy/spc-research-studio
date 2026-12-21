"""稳态（循环）检测延迟：故障在第 τ 个点出现，τ 之前的误报只"重启"控制图，不终止运行。

三种口径（界面上都会写明）
    零状态 ARL       控制图从初值开始，故障从第 1 个点就存在（τ = 1）。
    条件 CED（τ > 1） 故障从第 τ 个点开始，只统计 τ 之前没有误报的运行，延迟 = 报警时刻 − τ + 1。
                     这是"条件稳态"：控制图状态是"至今没有报警"条件下的分布（τ 足够大时收敛到拟平稳分布）。
    循环稳态（本模块） τ 之前每次误报后控制图重置为初值并继续，故障在 τ 出现时控制图处于"循环"稳态分布，
                     所有运行都计入。适合"误报后查无问题、重新开始监控"的实际流程。
                     （Crosier 1986；Lucas & Saccucci 1990；Knoth 2006 关于零状态/条件稳态/循环稳态的区分。）

实现说明：重启只重置控制图的状态（EWMA 的 z、CUSUM 的 C±、库方法 start() 给出的状态数组），
过程本身不重启（自相关过程的记忆保留）；时间相关的量（如 EWMA 的时变控制限、窗口方法的预热）仍按全局时刻 t 计，
所以稳态比较应使用渐近控制限。插件方法无法逐路径重置，不支持循环稳态。
"""
from __future__ import annotations

import math
from typing import Any, Dict

import numpy as np

from .charts import ChartSpec, ChartState, make_chart_state
from .process import FaultSpec, ProcessSpec, ProcessState
from .simulate import check_stat


def _reset(cs: ChartState, mask: np.ndarray) -> None:
    """把 mask 选中的路径的控制图状态恢复为初值。"""
    if not isinstance(cs, ChartState):
        raise ValueError("插件方法不能逐路径重置，不支持循环稳态")
    s = cs.spec
    if s.residual:
        cs.prev[mask] = 0.0
    if s.type == "ewma":
        cs.z[mask] = 0.0
    elif s.type == "cusum":
        cs.cp[mask] = float(s.headstart)
        cs.cm[mask] = float(s.headstart)
    elif s.type == "library":
        n = mask.shape[0]
        fresh = cs.lib.start(n)
        for k, v in cs.lst.items():
            if isinstance(v, np.ndarray) and v.ndim >= 1 and v.shape[0] == n and k in fresh:
                fv = np.asarray(fresh[k])
                if fv.shape == v.shape:
                    v[mask] = fv[mask]


def cyclic_delays(process: ProcessSpec, chart: ChartSpec, h: float, n: int, horizon: int,
                  rng: np.random.Generator, fault: FaultSpec) -> Dict[str, Any]:
    tau = int(fault.tau or 1)
    if tau <= 1:
        raise ValueError("循环稳态需要故障起点 τ > 1")
    ps, cs = ProcessState(process, n, rng, fault), make_chart_state(chart, n, process)
    if not isinstance(cs, ChartState):
        raise ValueError("插件方法不能逐路径重置，不支持循环稳态")
    idx = np.arange(n)
    delay = np.full(n, np.nan)
    false_alarms = np.zeros(n, dtype=np.int64)
    for t in range(1, horizon + 1):
        x = fault.apply(ps.step(t), t, ps.direction, ps.rng)
        s = cs.update(x, t)
        check_stat(s, chart, t)
        alarm = s > h
        if t < tau:
            if alarm.any():
                false_alarms[idx[alarm]] += 1
                _reset(cs, alarm)
            continue
        if alarm.any():
            hit = idx[alarm]
            delay[hit] = t - tau + 1
            keep = ~alarm
            idx = idx[keep]
            ps.keep(keep)
            cs.keep(keep)
            if idx.size == 0:
                break
    done = np.isfinite(delay)
    d = delay[done]
    cens = int((~done).sum())
    if d.size == 0:
        return {"steady_ced": None, "steady_ced_se": None, "censored": cens, "n": n,
                "false_alarms_before_tau": float(false_alarms.mean())}
    if cens:  # 截尾路径按 horizon − τ + 1 计（下界），并报告比例
        d = np.concatenate([d, np.full(cens, horizon - tau + 1.0)])
    return {"steady_ced": float(d.mean()), "steady_ced_se": float(d.std(ddof=1) / math.sqrt(d.size)) if d.size > 1 else None,
            "censored": cens, "n": n, "false_alarms_before_tau": float(false_alarms.mean())}
