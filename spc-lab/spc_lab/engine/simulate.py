"""蒙特卡洛运行长度模拟与 ARL0 校准。

校准采用"运行最大值记录"方法：对同一批在控路径，记录每条路径上统计量创新高的时刻和数值。
首次超过 h 的时刻必然是一次创新高，因此任意 h 下的运行长度都能由记录精确求出。
这样校准过程中所有候选 h 共用同一批随机路径（共同随机数），ARL(h) 对 h 单调，二分搜索稳定。
最终控制限再用独立种子的新路径做验证。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

import numpy as np

from .charts import ChartSpec, make_chart_state
from .metrics import RunLengths, summarize
from .process import IC, FaultSpec, ProcessSpec, ProcessState

PURPOSE = {"calibration": 1, "validation": 2, "oc": 3}


def make_rng(seed: int, *path: int) -> np.random.Generator:
    """由根种子和用途路径派生独立随机流，保证可复现且各用途互不重叠。"""
    return np.random.default_rng(np.random.SeedSequence([int(seed), *map(int, path)]))


def simulate_run_lengths(process: ProcessSpec, chart: ChartSpec, h: float, n: int, horizon: int,
                         rng: np.random.Generator, fault: FaultSpec = IC, paired: bool = False) -> RunLengths:
    """paired=True 时每一步都为全部 n 条路径生成观测（已报警的路径也继续推进），
    使不同方法在同一种子下看到完全相同的观测序列，可做逐路径成对比较。"""
    if n < 1 or horizon < 1:
        raise ValueError("n 与 horizon 须为正")
    ps, cs = ProcessState(process, n, rng, fault), make_chart_state(chart, n, process)
    idx = np.arange(n)
    rl = np.full(n, horizon, dtype=np.int64)
    ev = np.zeros(n, dtype=bool)
    for t in range(1, horizon + 1):
        x = fault.apply(ps.step(t), t, ps.direction, ps.rng)
        s = cs.update(x[idx] if paired else x, t)
        alarm = s > h
        if alarm.any():
            hit = idx[alarm]
            rl[hit] = t
            ev[hit] = True
            keep = ~alarm
            idx = idx[keep]
            if not paired:
                ps.keep(keep)
            cs.keep(keep)
            if idx.size == 0:
                break
    return RunLengths(rl, ev, horizon, tau=None if fault.type == "none" else fault.tau)


@dataclass
class Records:
    rep: np.ndarray
    time: np.ndarray
    value: np.ndarray
    n: int
    horizon: int
    h_stop: float

    def run_lengths(self, h: float) -> RunLengths:
        if h > self.h_stop:
            raise ValueError("h 超过记录覆盖范围 h_stop")
        m = self.value > h
        reps, first = np.unique(self.rep[m], return_index=True)  # 记录按时间追加，首次出现即最早
        rl = np.full(self.n, self.horizon, dtype=np.int64)
        ev = np.zeros(self.n, dtype=bool)
        rl[reps] = self.time[m][first]
        ev[reps] = True
        return RunLengths(rl, ev, self.horizon)

    def arl(self, h: float) -> float:
        return float(self.run_lengths(h).run_length.mean())


def simulate_records(process: ProcessSpec, chart: ChartSpec, n: int, horizon: int,
                     rng: np.random.Generator, h_stop: float) -> Records:
    ps, cs = ProcessState(process, n, rng), make_chart_state(chart, n, process)
    idx = np.arange(n)
    runmax = np.full(n, -np.inf)
    reps, times, vals = [], [], []
    for t in range(1, horizon + 1):
        s = cs.update(ps.step(), t)
        better = s > runmax
        if better.any():
            reps.append(idx[better])
            times.append(np.full(int(better.sum()), t, dtype=np.int64))
            vals.append(s[better])
            runmax[better] = s[better]
        done = runmax > h_stop
        if done.any():
            keep = ~done
            idx, runmax = idx[keep], runmax[keep]
            ps.keep(keep)
            cs.keep(keep)
            if idx.size == 0:
                break
    cat = (lambda xs, dt: np.concatenate(xs) if xs else np.zeros(0, dtype=dt))
    return Records(cat(reps, np.int64), cat(times, np.int64), cat(vals, float), n, horizon, h_stop)


def calibrate_h(process: ProcessSpec, chart: ChartSpec, target: float, n: int, horizon: int,
                rng_seed: int, chart_index: int = 0, max_expand: int = 12) -> Dict[str, Any]:
    """搜索使在控受限 ARL 达到 target 的控制限 h（共同随机数 + 二分）。"""
    h_hi = chart.initial_h_hi(process)
    for _ in range(max_expand):
        rec = simulate_records(process, chart, n, horizon,
                               make_rng(rng_seed, chart_index, PURPOSE["calibration"]), h_hi)
        if rec.arl(h_hi) >= target:
            break
        h_hi *= 1.3
    else:
        raise RuntimeError("在搜索范围内达不到目标 ARL0：请增大 horizon 或检查参数")
    lo, hi = 0.0, h_hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if rec.arl(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-7:
            break
    h = hi
    cal = summarize(rec.run_lengths(h))
    return {"h": h, "calibration_arl0": cal["restricted_mean"], "calibration_mcse": cal["mcse"],
            "calibration_censored": cal["censored"], "n_cal": n, "horizon": horizon}


def judge_ic(arl0: float, mcse: Optional[float], target: float, tolerance: float,
             precision: float, mcse_cal: Optional[float] = None) -> str:
    """独立验证的在控判定。

    验证值与目标之差同时含有校准抽样误差和验证抽样误差，故用合成标准误
    se = sqrt(mcse_val² + mcse_cal²)。
    - off_target：偏差超过 3·se（统计上显著）且相对偏差超过 tolerance（实际上不可忽略）
    - imprecise：验证的相对 MCSE 超过 precision
    - ok：其余情况
    """
    if mcse is None:
        return "imprecise"
    se = (mcse ** 2 + (mcse_cal or 0.0) ** 2) ** 0.5
    dev = abs(arl0 - target)
    if dev > 3 * se and dev / target > tolerance:
        return "off_target"
    if mcse / target > precision:
        return "imprecise"
    return "ok"
