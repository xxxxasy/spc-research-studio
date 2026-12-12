"""成对比较与"严格更优"判定（确定性闸门，不依赖大模型）。

对每个 (过程, δ) 单元：新方法与各基线在同一随机流上逐路径成对模拟，
最佳基线 b* 取该单元观测 ARL1 最小者（事后挑选对基线有利，判定因此偏保守）。
相对改进 r = (ARL_b* − ARL_new) / ARL_b*，其标准误由成对差的方差按 delta 方法近似。
主指标为预先登记的焦点单元上 r 的平均；判定"严格更优"需同时满足：
  1. 主指标的 95% 下界 > margin；
  2. 新方法在所有过程上的独立在控验证状态为 ok。
显著变差的单元单独列出，交给评审与人工审核，不被平均值掩盖。
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

import numpy as np

from .charts import ChartSpec
from .process import FaultSpec, ProcessSpec
from .simulate import PURPOSE, make_rng, simulate_run_lengths


def paired_cell(process: ProcessSpec, methods: Dict[str, ChartSpec], h: Dict[str, float],
                fault: FaultSpec, n: int, horizon: int, seed: int, cell_id: int) -> Dict[str, np.ndarray]:
    rls = {}
    for name, spec in methods.items():
        r = simulate_run_lengths(process, spec, h[name], n, horizon,
                                 make_rng(seed, PURPOSE["oc"], 1000 + cell_id), fault, paired=True)
        rls[name] = r.run_length.astype(float)
    return rls


def relative_improvement(new: np.ndarray, base: np.ndarray) -> Dict[str, float]:
    mb, mn = base.mean(), new.mean()
    d = base - new
    se_d = d.std(ddof=1) / np.sqrt(d.size)
    return {"arl_new": float(mn), "arl_base": float(mb), "r": float((mb - mn) / mb), "se_r": float(se_d / mb)}


def strict_superiority(process_grid: Sequence[ProcessSpec], new_name: str, new_spec: ChartSpec,
                       baselines: Dict[str, ChartSpec], h_by_process: List[Dict[str, float]],
                       ic_status_new: List[str], deltas: Sequence[float], focus: Sequence[float],
                       n: int, horizon: int, seed: int, margin: float = 0.0,
                       worse_threshold: float = 0.10, tau: int = 1) -> Dict[str, Any]:
    cells, focus_r, focus_se, losses = [], [], [], []
    cid = 0
    for pi, proc in enumerate(process_grid):
        methods = {new_name: new_spec, **baselines}
        for d in deltas:
            rls = paired_cell(proc, methods, h_by_process[pi], FaultSpec("mean_shift", float(d), tau=tau),
                              n, horizon, seed, cid)
            cid += 1
            best = min(baselines, key=lambda b: rls[b].mean())
            imp = relative_improvement(rls[new_name], rls[best])
            cell = {"process": proc.label(), "delta": float(d), "best_baseline": best, **imp,
                    "baseline_arls": {b: float(rls[b].mean()) for b in baselines}}
            cells.append(cell)
            if any(abs(float(d) - f) < 1e-12 for f in focus):
                focus_r.append(imp["r"])
                focus_se.append(imp["se_r"])
            if imp["r"] + 2 * imp["se_r"] < -worse_threshold:
                losses.append(cell)
    k = len(focus_r)
    primary = float(np.mean(focus_r)) if k else float("nan")
    primary_se = float(np.sqrt(np.sum(np.square(focus_se))) / k) if k else float("nan")
    lower = primary - 1.96 * primary_se
    ic_ok = all(s == "ok" for s in ic_status_new)
    return {
        "primary_metric": "焦点 δ 上相对最佳基线的平均 ARL1 相对改进",
        "primary": primary, "primary_se": primary_se, "lower_95": lower, "margin": margin,
        "ic_ok": ic_ok, "passed": bool(k and lower > margin and ic_ok),
        "significant_losses": losses, "cells": cells, "n": n, "horizon": horizon,
    }
