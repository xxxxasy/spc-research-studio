"""删失运行长度的 ARL 估计：几何尾外推与 Kaplan–Meier 受限均值。

模拟时每条路径最多看 horizon 步，没报警的记为删失（run_length = horizon）。受限均值
E[min(RL, H)] 低估 ARL。若运行长度的尾部近似几何分布（统计量进入准平稳状态后每步报警概率近似常数 q，
这是 ARL 远大于统计量记忆长度时的常见情形，见 Brook & Evans 1972 的特征根论证），则

    E[RL] = E[min(RL, H)] + P(RL > H)·E[RL − H | RL > H] = 受限均值 + c / q，

c 为删失比例。q 用窗口 (t₀, H] 内的离散风险估计：在 t₀ 仍未报警的路径上，
q̂ = 窗口内报警数 D / 窗口内暴露步数 E（几何分布风险的极大似然估计）。
t₀ 取 ⌊H/2⌋：前半段让统计量离开初始状态，后半段近似平稳；后半段报警少于 MIN_EVENTS 次时
退回 t₀ = 0（整段），并在 note 里说明。

标准误用 delta 方法：θ = ā + b̄·ē/d̄（a=运行长度，b=是否删失，e=窗口内暴露步数，d=窗口内是否报警，
均为逐路径量的样本均值），影响函数
    ψᵢ = (aᵢ − ā) + (ē/d̄)(bᵢ − b̄) + (b̄/d̄)(eᵢ − ē) − (b̄ē/d̄²)(dᵢ − d̄)，SE = sd(ψ)/√n，
同时计入四个量之间的协方差。

交叉核对：Kaplan–Meier 受限均值 Σ_{t<H} Ŝ(t)（所有路径在同一 horizon 删失时与受限均值相同，
删失时刻不同时更一般），以及用 KM 生存曲线的比值估计尾部风险
    q_KM = 1 − (Ŝ(H)/Ŝ(t₀))^{1/(H−t₀)}，ARL_KM = KM 受限均值 + Ŝ(H)/q_KM。
两种风险估计在几何尾下一致；明显不一致说明尾部不是几何的（例如漂移故障），外推只能作参考。

参考文献
- Brook, D. & Evans, D. A. (1972). An approach to the probability distribution of CUSUM run length.
  Biometrika 59(3): 539–549.（运行长度尾部按最大特征根几何衰减）
- Kaplan, E. L. & Meier, P. (1958). Nonparametric estimation from incomplete observations. JASA 53: 457–481.
- Klein, J. P. & Moeschberger, M. L. (2003). Survival Analysis, 2nd ed., §4.5（受限均值）.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

import numpy as np

MIN_EVENTS = 5


def km_survival(run_length: np.ndarray, event: np.ndarray, horizon: int) -> np.ndarray:
    """离散 Kaplan–Meier：返回 S[t] = P̂(RL > t)，t = 0..horizon（S[0] = 1）。"""
    rl = np.asarray(run_length, dtype=np.int64)
    ev = np.asarray(event, dtype=bool)
    d = np.bincount(rl[ev], minlength=horizon + 1)[: horizon + 1].astype(float)
    exits = np.bincount(rl, minlength=horizon + 1)[: horizon + 1].astype(float)   # 在 t 报警或删失
    at_risk = rl.size - np.concatenate(([0.0], np.cumsum(exits)[:-1]))             # t 时刻前仍在观察
    haz = np.divide(d, at_risk, out=np.zeros_like(d), where=at_risk > 0)
    s = np.cumprod(1.0 - haz)
    s[0] = 1.0
    return s


def tail_adjusted(run_length: np.ndarray, event: np.ndarray, horizon: int) -> Optional[Dict[str, Any]]:
    """删失比例 > 0 时返回几何尾外推的 ARL 及其标准误等；无删失或无法估计时返回 None。"""
    rl = np.asarray(run_length, dtype=float)
    ev = np.asarray(event, dtype=bool)
    n = rl.size
    cens = ~ev
    if n < 2 or not cens.any():
        return None
    H = int(horizon)
    t0 = H // 2
    fallback = False

    def window(t0_):
        expo = np.clip(rl - t0_, 0.0, None)              # 在 t₀ 后暴露的步数（含报警那一步）
        hit = (ev & (rl > t0_)).astype(float)
        return expo, hit

    expo, hit = window(t0)
    if hit.sum() < MIN_EVENTS:
        t0, fallback = 0, True
        expo, hit = window(t0)
    D, E = float(hit.sum()), float(expo.sum())
    if D <= 0 or E <= 0:
        return None
    q = D / E
    a, b = rl.mean(), float(cens.mean())
    e_bar, d_bar = E / n, D / n
    est = a + b / q
    psi = (rl - a) + (e_bar / d_bar) * (cens - b) + (b / d_bar) * (expo - e_bar) \
        - (b * e_bar / d_bar ** 2) * (hit - d_bar)
    se = float(psi.std(ddof=1) / math.sqrt(n))

    s = km_survival(rl.astype(np.int64), ev, H)
    km_rmst = float(s[:H].sum())
    km_tail = None
    if s[H] > 0 and s[t0] > s[H] and H > t0:
        q_km = 1.0 - (s[H] / s[t0]) ** (1.0 / (H - t0))
        if q_km > 0:
            km_tail = km_rmst + float(s[H]) / q_km
    note = (f"几何尾外推：在 t₀ = {t0} 之后的窗口内估计每步报警概率 q̂ = {q:.3g}（{int(D)} 次报警 / {int(E)} 步暴露），"
            f"删失比例 {b:.1%}，每条删失路径再加 1/q̂ ≈ {1 / q:.4g} 步。")
    if fallback:
        note += f"后半段报警少于 {MIN_EVENTS} 次，改用整段估计 q̂，外推更依赖几何分布假设。"
    if b > 0.5:
        note += "删失超过一半，估计主要来自外推，请增大 horizon。"
    return {"arl_tail_adjusted": float(est), "arl_tail_adjusted_se": se, "tail_hazard": float(q),
            "tail_window_start": int(t0), "tail_events": int(D),
            "km_restricted_mean": km_rmst, "arl_tail_km": km_tail,
            "arl_tail_label": "删失外推 ARL（几何尾）", "arl_tail_note": note}
