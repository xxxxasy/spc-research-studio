"""运行长度汇总。口径与研究笔记本的逐次记录审计（studio/notebook.py 的 audit_runs）一致：保留删失、报告受限均值与受限 CED。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

import numpy as np


@dataclass
class RunLengths:
    run_length: np.ndarray   # int，1 起算；未报警时等于 horizon
    event: np.ndarray        # bool，是否报警
    horizon: int
    tau: Optional[int] = None  # OC 记录的第一条失控观测；IC 为 None

    def __post_init__(self):
        if self.run_length.shape != self.event.shape:
            raise ValueError("run_length 与 event 长度不一致")
        if np.any(self.run_length < 1) or np.any(self.run_length > self.horizon):
            raise ValueError("运行长度超出 [1, horizon]")
        if np.any(~self.event & (self.run_length != self.horizon)):
            raise ValueError("未报警记录的运行长度必须等于 horizon")

    @property
    def n(self) -> int:
        return int(self.run_length.size)


def _mean_sd_mcse(v: np.ndarray):
    n = v.size
    if n == 0:
        return None, None, None
    m = float(v.mean())
    if n < 2:
        return m, None, None
    sd = float(v.std(ddof=1))
    return m, sd, sd / np.sqrt(n)


def summarize(r: RunLengths) -> Dict[str, Any]:
    rl = r.run_length.astype(float)
    mean, sd, mcse = _mean_sd_mcse(rl)
    censored = float(np.mean(~r.event))
    out: Dict[str, Any] = {
        "n": r.n, "horizon": r.horizon, "tau": r.tau,
        "restricted_mean": mean, "sd": sd, "mcse": mcse,
        "censored": censored,
        # 删失比例为 0 时受限均值即 ARL 的无偏估计
        "is_complete_arl": censored == 0.0,
    }
    if censored > 0:
        # 有删失时另给几何尾外推的 ARL（受限均值保持不变），见 censoring.py
        from .censoring import tail_adjusted
        out.update(tail_adjusted(r.run_length, r.event, r.horizon) or {})
    # 分位数只在其不受删失影响时报告
    for q, key in ((0.1, "q10"), (0.5, "median"), (0.9, "q90")):
        out[key] = float(np.quantile(rl, q)) if q < 1.0 - censored else None
    if r.tau is not None and r.tau > 1:
        tau = r.tau
        before = r.event & (r.run_length < tau)
        surv = r.run_length >= tau
        delays = (r.run_length[surv] - tau + 1).astype(float)
        dm, dsd, dmcse = _mean_sd_mcse(delays)
        # 延迟中位数：与 CED 同一口径（只计 τ 之后才报警的运行，从故障起点算起）；
        # 存活路径中删失的比例 ≥ 50% 时中位数受删失影响，不报告
        cens_s = float(np.mean(~r.event[surv])) if surv.any() else 1.0
        out.update({
            "p_alarm_before_tau": float(np.mean(before)),
            "n_survivors": int(surv.sum()),
            "restricted_ced": dm, "ced_sd": dsd, "ced_mcse": dmcse,
            "ced_median": float(np.median(delays)) if delays.size and cens_s < 0.5 else None,
        })
    return out


def to_spc_runs_rows(r: RunLengths, method: str, scenario: str, state: str,
                     phase1_id: Optional[str] = None):
    """转为 spc-runs/1 的逐次记录行（研究笔记本可导入审计）。"""
    if state not in ("IC", "OC"):
        raise ValueError("state 须为 IC 或 OC")
    if state == "OC" and r.tau is None:
        raise ValueError("OC 记录需要 τ")
    rows = []
    for rl, ev in zip(r.run_length.tolist(), r.event.tolist()):
        row = {"method": method, "scenario": scenario, "state": state, "phase1_id": phase1_id,
               "run_length": int(rl), "event": bool(ev), "horizon": int(r.horizon)}
        if state == "OC":
            row["tau"] = int(r.tau)
        rows.append(row)
    return rows
