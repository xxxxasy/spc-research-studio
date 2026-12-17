"""控制变量法（control variates）降低成对 ARL 估计的蒙特卡洛方差。

做法：在同一随机流上（成对设计，simulate_run_lengths(..., paired=True)）同时跑目标控制图 Y 与一张
ARL 精确已知的"控制图"X（Shewhart 闭式解，或 EWMA / CUSUM 的 Brook–Evans 马尔可夫链 arl_markov，
多元正态 MEWMA 用 markov_mv）。两者看到同一串观测，运行长度正相关，于是

    θ̂_CV = Ȳ − β̂·(X̄ − μ_X)，β̂ = Σ(Xᵢ−X̄)(Yᵢ−Ȳ) / Σ(Xᵢ−X̄)²，

即在 x = μ_X 处的最小二乘回归预测。标准误按回归预测公式
    SE² = s²·(1/n + (X̄ − μ_X)²/Sxx)，s² = Σ残差²/(n−2)，
已计入 β 是估计出来的（β̂ 带来的偏倚是 O(1/n)，相对 SE 可忽略）。方差缩减倍数约为 1/(1−ρ²)，
ρ 为两张图运行长度的相关系数；ρ = 0.9 时约 5 倍，相当于少跑 80% 的重复。

删失：受限均值配受限均值。目标图有删失时，估计的是它的受限均值 E[min(RL, H)]；控制图有删失时，
μ_X 也必须是受限均值（Shewhart 有闭式 (1 − (1−p)^H)/p），否则拒绝计算。

参考文献
- Lavenberg, S. S. & Welch, P. D. (1981). A perspective on the use of control variables to increase the
  efficiency of Monte Carlo simulations. Management Science 27(3): 322–335.
- Nelson, B. L. (1990). Control variate remedies. Operations Research 38(6): 974–992.
- Glasserman, P. (2004). Monte Carlo Methods in Financial Engineering, §4.1（控制变量）.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

CV_FAULTS = ("mean_shift", "sd_scale", "variance_scale")


def _arr(x) -> np.ndarray:
    return np.asarray(getattr(x, "run_length", x), dtype=float).ravel()


def _event(x) -> Optional[np.ndarray]:
    ev = getattr(x, "event", None)
    return None if ev is None else np.asarray(ev, dtype=bool)


def control_variate_estimate(target, control, control_mean: float,
                             control_mean_is_restricted: bool = False) -> Dict[str, Any]:
    """target、control：同一批成对路径上的运行长度（RunLengths 或数组，长度相同）；
    control_mean：控制图的精确 ARL（或 horizon 下的受限均值，此时 control_mean_is_restricted=True）。

    返回 {arl, se, arl_plain, se_plain, beta, rho, variance_reduction, n, ...}。"""
    y, x = _arr(target), _arr(control)
    if y.size != x.size:
        raise ValueError("目标图与控制图的运行长度须成对（长度相同）")
    n = y.size
    if n < 3:
        raise ValueError("控制变量法至少需要 3 条成对路径")
    mu = float(control_mean)
    if not math.isfinite(mu) or mu < 1:
        raise ValueError("控制图的精确 ARL 须为 ≥ 1 的有限数")
    ev_x, ev_y = _event(control), _event(target)
    x_cens = float(np.mean(~ev_x)) if ev_x is not None else 0.0
    if x_cens > 0 and not control_mean_is_restricted:
        raise ValueError(f"控制图有 {x_cens:.1%} 的路径删失，其样本均值是受限均值，不能和完整 ARL 对比："
                         "请增大 horizon，或给出控制图在该 horizon 下的受限均值")
    yb, xb = y.mean(), x.mean()
    dx, dy = x - xb, y - yb
    sxx, syy = float(dx @ dx), float(dy @ dy)
    se_plain = math.sqrt(syy / (n - 1) / n)
    if sxx <= 0:   # 控制图运行长度全相同（例如全部第 1 步报警）：无信息，退回普通均值
        return {"arl": float(yb), "se": se_plain, "arl_plain": float(yb), "se_plain": se_plain, "beta": 0.0,
                "rho": None, "variance_reduction": 1.0, "n": n, "control_mean": mu, "control_sample_mean": float(xb),
                "target_censored": float(np.mean(~ev_y)) if ev_y is not None else 0.0, "control_censored": x_cens,
                "note": "控制图的运行长度没有变化，控制变量不起作用，结果即普通均值。"}
    beta = float(dx @ dy) / sxx
    est = float(yb - beta * (xb - mu))
    resid = dy - beta * dx
    s2 = float(resid @ resid) / (n - 2)
    se = math.sqrt(s2 * (1.0 / n + (xb - mu) ** 2 / sxx))
    rho = float(dx @ dy) / math.sqrt(sxx * syy) if syy > 0 else None
    vr = (se_plain / se) ** 2 if se > 0 else math.inf
    y_cens = float(np.mean(~ev_y)) if ev_y is not None else 0.0
    note = (f"控制变量法：成对相关系数 ρ = {rho:.3f}，β̂ = {beta:.3g}，方差缩减约 {vr:.2g} 倍"
            f"（相当于普通均值需要 {vr:.2g} 倍的重复次数）。") if rho is not None else ""
    if y_cens > 0:
        note += f"目标图有 {y_cens:.1%} 的路径删失，估计的是受限均值。"
    return {"arl": est, "se": se, "arl_plain": float(yb), "se_plain": se_plain, "beta": beta, "rho": rho,
            "variance_reduction": vr, "n": n, "control_mean": mu, "control_sample_mean": float(xb),
            "target_censored": y_cens, "control_censored": x_cens, "note": note}


# ====================================================================== 精确已知的控制图
def shewhart_arl(h: float, delta: float = 0.0) -> float:
    """单变量 Shewhart |y| > h 在正态均值偏移 δ 下的 ARL = 1/p，p = 1 − Φ(h−δ) + Φ(−h−δ)。"""
    p = _shewhart_p(h, delta)
    return math.inf if p <= 0 else 1.0 / p


def _shewhart_p(h: float, delta: float) -> float:
    phi = lambda v: 0.5 * (1.0 + math.erf(v / math.sqrt(2.0)))
    return 1.0 - phi(h - delta) + phi(-h - delta)


def shewhart_restricted_mean(h: float, horizon: int, delta: float = 0.0) -> float:
    """几何运行长度在 horizon 处截断的均值 E[min(RL, H)] = (1 − (1−p)^H)/p。"""
    p = _shewhart_p(h, delta)
    return float(horizon) if p <= 0 else (1.0 - (1.0 - p) ** int(horizon)) / p


def exact_arl(chart, process, h: float, delta: float = 0.0, fault_type: str = "mean_shift") -> Optional[float]:
    """能精确（或用马尔可夫链）算出 ARL 时返回它，否则 None。只适用于从第 1 个观测起的持续故障。"""
    from .calibrate import arl_markov, markov_unsupported
    if markov_unsupported(process, chart) is not None:
        return None
    if delta and fault_type not in CV_FAULTS + ("sparse_shift",):
        return None
    try:
        return float(arl_markov(chart, process, h, delta, fault_type if delta else "mean_shift"))
    except (ValueError, RuntimeError, ArithmeticError):
        return None


def control_variate_table(process, charts: Sequence, hs: Sequence[float], faults: Sequence,
                          raws: Sequence[Sequence], names: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """多图成对对比的控制变量附加结果。

    charts/hs：各控制图与其控制限；faults：故障列表；raws[ci][fi]：成对路径上的 RunLengths。
    在参加对比的图里找第一张 ARL 可精确计算的图当控制图（如稳态 EWMA、CUSUM、Shewhart），
    对其余各图给出控制变量调整后的 ARL。返回 {control, cells: [[...per fault] per chart], note}；
    没有可用的控制图时 control 为 None。"""
    names = list(names or [c.label() for c in charts])
    ctrl, exact = None, None
    for ci, (c, h) in enumerate(zip(charts, hs)):
        vals = []
        for f in faults:
            if getattr(f, "tau", 1) != 1:
                vals = None
                break
            vals.append(exact_arl(c, process, float(h), float(f.delta), f.type))
            if vals[-1] is None:
                vals = None
                break
        if vals is not None:
            ctrl, exact = ci, vals
            break
    if ctrl is None:
        return {"control": None, "cells": None,
                "note": "参加对比的图里没有 ARL 可精确计算的图（需要单变量独立同分布下的 Shewhart、稳态 EWMA、"
                        "CUSUM，或多元正态的稳态 MEWMA；故障须从第 1 个观测起），控制变量法不可用。"}
    cells: List[List[Optional[Dict[str, Any]]]] = []
    for ci in range(len(charts)):
        row = []
        for fi in range(len(faults)):
            if ci == ctrl:
                row.append({"arl": exact[fi], "se": 0.0, "exact": True})
                continue
            try:
                r = control_variate_estimate(raws[ci][fi], raws[ctrl][fi], exact[fi])
                row.append({k: r[k] for k in ("arl", "se", "arl_plain", "se_plain", "rho", "variance_reduction",
                                              "target_censored")})
            except ValueError as e:
                row.append({"error": str(e)})
        cells.append(row)
    return {"control": names[ctrl], "control_index": ctrl, "control_exact_arl": exact, "cells": cells,
            "note": f"以 {names[ctrl]} 为控制图（ARL 由闭式解或马尔可夫链精确算出），各图在同一随机流上的运行长度"
                    "与之成对，按控制变量法调整（Lavenberg & Welch 1981）。普通均值与标准误保持不变，调整结果另列。"}
