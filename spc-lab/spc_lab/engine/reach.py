"""目标 ARL₀ 是否可达：在校准之前识别"无论控制限多宽 ARL₀ 都有上限"的控制图。

有些控制图含有不随控制限 h 缩放的报警规则，例如 Shewhart + "连续 r 点在中心线同侧"（西方电气 /
Nelson 规则 4）。令 h → ∞，只剩这条规则起作用，其在控 ARL₀ 有上限：
    观测独立、P(y > 0) = q 时，"连续 r 点同侧"的平均等待时间由马尔可夫链精确求出；
    q = 1/2（对称分布）时为 2^r − 1，r = 8 时为 255（Champ & Woodall 1987, Technometrics 29:393）。
目标 ARL₀ 超过这个上限时校准不可能成功，这里提前给出原因和可选做法，而不是让二分搜索空跑后报错。

其他控制图在校准过程中检测"放大 h 后 ARL 不再增长"的平台（见 simulate.calibrate_h），同样抛出
UnreachableTargetError。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np


class UnreachableTargetError(RuntimeError):
    """目标 ARL₀ 超过该控制图能达到的上限。message 为中文说明，info 为结构化信息（给网页显示）。"""

    def __init__(self, message: str, info: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.info = dict(info or {})


def run_rule_arl(q: float, r: int) -> float:
    """独立观测、每点在中心线上侧的概率为 q（下侧 1 − q，恰为 0 的概率为 0）时，
    "连续 r 点同侧"首次出现所需的平均点数（第一个点计为长度 1 的游程）。

    状态 (+, k)、(−, k)，k = 1..r−1；E⁺_k = 1 + q·E⁺_{k+1} + (1−q)·E⁻_1，E⁺_r = 0（对称地写 E⁻）。
    ARL = 1 + q·E⁺_1 + (1−q)·E⁻_1。"""
    if r < 1:
        raise ValueError("r 须 ≥ 1")
    if r == 1:
        return 1.0
    q = float(q)
    if not 0.0 < q < 1.0:
        return 1.0 if q in (0.0, 1.0) and r >= 1 else math.inf
    k = r - 1
    n = 2 * k  # 0..k-1 为 (+, 1..k)，k..2k-1 为 (−, 1..k)
    a = np.eye(n)
    b = np.ones(n)
    for i in range(k):
        if i + 1 < k:
            a[i, i + 1] -= q              # (+, i+1) → (+, i+2)
            a[k + i, k + i + 1] -= 1 - q  # (−, i+1) → (−, i+2)
        a[i, k] -= 1 - q                  # (+, ·) → (−, 1)
        a[k + i, 0] -= q                  # (−, ·) → (+, 1)
    e = np.linalg.solve(a, b)
    return float(1.0 + q * e[0] + (1 - q) * e[k])


def _sign_prob(process) -> Optional[float]:
    """独立同分布单变量过程中 P(y > 0)；其他情形返回 None（改用模拟）。"""
    if getattr(process, "dim", 1) != 1 or getattr(process, "model", "iid") != "iid":
        return None
    from .calibrate import noise_cdf
    try:
        return float(1.0 - noise_cdf(process)(np.array([0.0]))[0])
    except ValueError:
        return None


def _run_param(chart) -> int:
    if chart.type != "library" or chart.method != "shewhart_rules":
        return 0
    return int((chart.params or {}).get("run", 0) or 0)


def max_arl0(process, chart, n_sim: int = 2000, seed: int = 7) -> Optional[Dict[str, Any]]:
    """控制限 h → ∞ 时的在控 ARL₀ 上限。没有已知上限的控制图返回 None。

    返回 {value, exact, reason_zh, reason_en, rule}。"""
    r = _run_param(chart)
    if r <= 0:
        return None
    q = None if chart.residual else _sign_prob(process)
    if q is not None:
        val, exact = run_rule_arl(q, r), True
    else:  # 自相关或残差：模拟 h = ∞ 时（只剩游程规则）的运行长度
        from .simulate import make_rng, simulate_run_lengths
        horizon = int(min(200_000, 40 * 2 ** min(r, 16)))
        rl = simulate_run_lengths(process, chart, 1e300, n_sim, horizon, make_rng(seed, 77))
        val, exact = float(rl.run_length.mean()), False
    return {"value": val, "exact": exact, "rule": f"run={r}",
            "reason_zh": f"“连续 {r} 点在中心线同侧”规则不随控制限 h 缩放，单独就会在平均约 {val:.0f} 个点后报警"
                         + ("（观测独立时精确值）" if exact else "（自相关过程，模拟估计）"),
            "reason_en": f"the “{r} points in a row on one side” rule does not scale with h and alone signals after about {val:.0f} points on average"
                         + (" (exact for independent data)" if exact else " (simulated, autocorrelated process)")}


def _min_run_for(q: Optional[float], target: float) -> Optional[int]:
    if q is None:
        return None
    for r in range(2, 51):
        if run_rule_arl(q, r) >= 1.5 * target:   # 其他规则还会再降低 ARL₀，留出余量
            return r
    return None


def unreachable_info(process, chart, target: float, cap: float, reason_zh: str, reason_en: str,
                     exact: bool) -> Dict[str, Any]:
    """组织给用户看的说明与建议（中英文）。"""
    name = chart.label()
    sug_zh: List[str] = []
    sug_en: List[str] = []
    r = _run_param(chart)
    lower = max(10, int(math.floor(cap * 0.8 / 10.0) * 10)) if cap and math.isfinite(cap) else None
    if r:
        sug_zh.append("去掉这条规则（把“连续同侧点数”设为 0）")
        sug_en.append("drop the rule (set the run length to 0)")
    if lower:
        sug_zh.append(f"把目标 ARL₀ 降到上限以下，例如 {lower}")
        sug_en.append(f"lower the ARL₀ target below the cap, e.g. {lower}")
    if r:
        rmin = _min_run_for(_sign_prob(process), target)
        if rmin:
            sug_zh.append(f"把连续点数加大到 {rmin} 或以上（单独该规则时上限约 {run_rule_arl(_sign_prob(process), rmin):.0f}）")
            sug_en.append(f"use a longer run of {rmin} or more (cap about {run_rule_arl(_sign_prob(process), rmin):.0f} for that rule alone)")
    if not r:
        sug_zh.append("检查控制图里是否有不随控制限变化的判异规则或固定阈值")
        sug_en.append("check whether the chart has a rule or threshold that does not scale with the limit")
    msg = (f"{name}：目标 ARL₀ = {target:g} 达不到。{reason_zh}，所以无论控制限多宽，ARL₀ 都不超过约 {cap:.0f}。"
           f"可以：" + "；".join(f"{i + 1}. {s}" for i, s in enumerate(sug_zh)) + "。")
    msg_en = (f"{name}: the ARL₀ target {target:g} cannot be reached. {reason_en[0].upper() + reason_en[1:]}, so ARL₀ stays below about {cap:.0f} however wide the limit. "
              "Options: " + "; ".join(f"{i + 1}. {s}" for i, s in enumerate(sug_en)) + ".")
    return {"chart": name, "target": float(target), "max_arl0": float(cap), "exact": bool(exact),
            "reason_zh": reason_zh, "reason_en": reason_en, "suggestions_zh": sug_zh, "suggestions_en": sug_en,
            "message": msg, "message_en": msg_en}


def check_reachable(process, chart, target: float) -> None:
    """已知有上限的控制图：目标超过上限时立即抛出 UnreachableTargetError（不做任何校准）。"""
    cap = max_arl0(process, chart)
    if cap is None:
        return
    if cap["value"] < target:
        info = unreachable_info(process, chart, target, cap["value"], cap["reason_zh"], cap["reason_en"], cap["exact"])
        raise UnreachableTargetError(info["message"], info)
