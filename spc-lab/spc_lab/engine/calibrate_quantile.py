"""按运行长度分布的分位数校准控制限：目标中位运行长度（MRL）或窗口内误报概率 P(RL ≤ m)。

ARL₀ 只是运行长度分布的均值；在控运行长度近似几何分布、右偏很重，均值把"很早误报"的风险掩盖了。
Gan (1993)、Chakraborti (2007) 等建议同时看中位数和分位数：
- 窗口误报概率：α = P(RL₀ ≤ m)，例如"前 m = 100 个样本内误报的概率不超过 5%"；
- 中位运行长度 MRL：分位数 q = 0.5 的运行长度。

两者都归结为同一件事。记 Mᵢ(m) = max_{t≤m} stat_{i,t} 为第 i 条在控路径前 m 步统计量的最大值，则
    RLᵢ(h) ≤ m  ⇔  Mᵢ(m) > h，
所以 P̂(RL ≤ m) = #{Mᵢ(m) > h}/n 是 h 的不增阶梯函数（单调，与对 h 二分的极限相同），
令它等于 α 的 h 就是 {Mᵢ(m)} 的经验 1−α 分位数，一次排序即得，不需要逐个 h 重新模拟。
离散运行长度的 q 分位数 RL_q = min{r : F(r) ≥ q}；令 F_h(M) = q 即得 RL_q = M，所以
"MRL = M" 等价于 m = M、α = 0.5。

路径用 simulate.simulate_records（运行最大值记录）生成：horizon 取窗口 m，统计量超过 h_stop 的路径提前停止
（它们的最大值必然大于所求的 h）；不够时把 h_stop 放大 30% 重来。

不确定度：#{Mᵢ > h} ~ Binomial(n, α)，P̂ 的标准误 sqrt(α(1−α)/n)；h 的 95% 区间用次序统计量
M_(n−j∓1.96·sqrt(nα(1−α)))（分布无关的分位数置信区间，David & Nagaraja 2003 §7.1）。

参考文献
- Gan, F. F. (1993). An optimal design of EWMA control charts based on median run length.
  J. Statist. Comput. Simul. 45: 169–184.
- Chakraborti, S. (2007). Run length distribution and percentiles: the Shewhart X̄ chart with unknown
  parameters. Quality Engineering 19(2): 119–127.
- David, H. A. & Nagaraja, H. N. (2003). Order Statistics, 3rd ed. Wiley.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

import numpy as np

from .charts import ChartSpec
from .process import ProcessSpec
from .simulate import make_rng, simulate_records

CRITERIA = ("arl", "mrl", "quantile", "false_alarm_prob")
CRITERIA_NOTES = {
    "arl": "平均运行长度 ARL₀（均值）",
    "mrl": "中位运行长度 MRL（一半的在控路径在此之前误报）",
    "quantile": "运行长度的 q 分位数（例如 q = 0.1：10% 的在控路径在此之前误报）",
    "false_alarm_prob": "前 m 个样本内误报的概率 P(RL₀ ≤ m)",
}
QCAL_PURPOSE = 31   # 随机流用途编号（与 calibrate.CAL_PURPOSE 的 21–25 区分）


def window_maxima(process: ProcessSpec, chart: ChartSpec, m: int, n: int, rng: np.random.Generator,
                  h_stop: float) -> np.ndarray:
    """n 条在控路径前 m 步统计量的最大值；提前停止的路径（最大值 > h_stop）记为 +inf。"""
    rec = simulate_records(process, chart, n, int(m), rng, h_stop)
    mx = np.full(n, -np.inf)
    if rec.rep.size:
        np.maximum.at(mx, rec.rep, rec.value)
    mx[mx > h_stop] = np.inf
    return mx


def calibrate_false_alarm(process: ProcessSpec, chart: ChartSpec, window: int, alpha: float, n: int = 20000,
                          seed: int = 1, chart_index: int = 0, max_expand: int = 12) -> Dict[str, Any]:
    """求 h 使在控 P(RL ≤ window) = alpha（经验分位数，见模块说明）。"""
    window, n, alpha = int(window), int(n), float(alpha)
    if window < 1:
        raise ValueError("窗口 m 须为正整数")
    if not 0 < alpha < 1:
        raise ValueError("误报概率 α 须在 0 与 1 之间")
    if n < 100:
        raise ValueError("路径数至少 100")
    j = int(round(alpha * n))                      # 超过 h 的路径数
    if not 1 <= j <= n - 1:
        raise ValueError(f"α·n = {alpha * n:.3g} 太小或太大：请增加路径数（至少约 {int(math.ceil(5 / min(alpha, 1 - alpha)))} 条）")
    zj = 1.96 * math.sqrt(n * alpha * (1 - alpha))
    j_lo = max(1, int(math.floor(j - zj)))         # h 区间的上端对应更少的超出路径
    h_stop = chart.initial_h_hi(process)
    for k in range(max_expand):
        mx = window_maxima(process, chart, window, n, make_rng(seed, chart_index, QCAL_PURPOSE), h_stop)
        if int(np.isinf(mx).sum()) < j_lo:      # 所需次序统计量都已落在 h_stop 之下
            break
        h_stop *= 1.3
    else:
        raise RuntimeError(f"{chart.label()}：把 h_stop 放大到 {h_stop:.3g} 仍有过多路径在前 {window} 步报警，"
                           "目标误报概率可能达不到（请检查控制图或增大 α）")
    s = np.sort(mx)                                # 升序；s[n−j] 起为超过 h 的 j 条
    lo_v, hi_v = s[n - j - 1], s[n - j]
    h = float(0.5 * (lo_v + hi_v)) if math.isfinite(hi_v) else float(lo_v)
    i_hi = n - j_lo
    i_lo = max(0, n - int(math.ceil(j + zj)) - 1)
    h_ci = [float(s[i_lo]), float(s[i_hi]) if math.isfinite(s[i_hi]) else None]
    p_hat = float(np.mean(mx > h))
    return {"criterion": "false_alarm_prob", "h": h, "window": window, "alpha": alpha, "p_hat": p_hat,
            "p_se": math.sqrt(alpha * (1 - alpha) / n), "h_ci95": h_ci, "n": n, "h_stop": h_stop,
            "expansions": k, "seed": seed,
            "note": (f"按前 {window} 个样本内误报概率 {alpha:g} 校准：h 取 {n:,} 条在控路径窗口最大值的经验 "
                     f"{1 - alpha:g} 分位数；P̂ 的标准误 {math.sqrt(alpha * (1 - alpha) / n):.2g}，"
                     f"h 的 95% 区间约 [{h_ci[0]:.4g}, {h_ci[1] if h_ci[1] is None else round(h_ci[1], 4)}]。")}


def calibrate_quantile(process: ProcessSpec, chart: ChartSpec, rl_target: float, q: float = 0.5, n: int = 20000,
                       seed: int = 1, chart_index: int = 0) -> Dict[str, Any]:
    """求 h 使在控运行长度的 q 分位数等于 rl_target（q = 0.5 即中位运行长度 MRL）。

    离散运行长度的 q 分位数 RL_q = min{r : P(RL ≤ r) ≥ q}；令 P(RL ≤ M) = q（M = rl_target 取整）即得 RL_q = M。"""
    m = int(round(float(rl_target)))
    if m < 1:
        raise ValueError("目标运行长度须 ≥ 1")
    if not 0 < q < 1:
        raise ValueError("分位数 q 须在 0 与 1 之间")
    res = calibrate_false_alarm(process, chart, m, q, n, seed, chart_index)
    crit = "mrl" if abs(q - 0.5) < 1e-12 else "quantile"
    name = "中位运行长度 MRL" if crit == "mrl" else f"运行长度的 {q:g} 分位数"
    res.update({"criterion": crit, "q": q, "rl_target": m,
                "note": f"按{name} = {m} 校准（等价于前 {m} 个样本内误报概率 = {q:g}）。" + res["note"]})
    return res


def calibrate_target(process: ProcessSpec, chart: ChartSpec, criterion: str = "arl", target: Optional[float] = None,
                     window: Optional[int] = None, q: float = 0.5, n: int = 20000, seed: int = 1,
                     chart_index: int = 0, **arl_kw: Any) -> Dict[str, Any]:
    """统一入口：criterion = arl（转交 calibrate.calibrate，其余参数原样传入）| mrl | quantile | false_alarm_prob。

    mrl / quantile：target 为目标运行长度；false_alarm_prob：target 为 α，window 为 m。"""
    if criterion == "arl":
        from .calibrate import calibrate
        return calibrate(process, chart, target, seed=seed, chart_index=chart_index, **arl_kw)
    if target is None:
        raise ValueError("请给出目标值")
    if criterion == "mrl":
        return calibrate_quantile(process, chart, target, 0.5, n, seed, chart_index)
    if criterion == "quantile":
        return calibrate_quantile(process, chart, target, q, n, seed, chart_index)
    if criterion == "false_alarm_prob":
        if window is None:
            raise ValueError("误报概率准则需要窗口长度 m")
        return calibrate_false_alarm(process, chart, window, target, n, seed, chart_index)
    raise ValueError("校准准则须为“平均运行长度”“中位运行长度”“运行长度分位数”或“窗口内误报概率”之一")


# ====================================================================== 解析核对
def shewhart_mrl(h: float = 3.0) -> int:
    """正态 Shewhart |y| > h 的在控中位运行长度：RL ~ 几何(p)，MRL = ⌈ln 0.5 / ln(1 − p)⌉。"""
    p = math.erfc(h / math.sqrt(2.0))              # 2(1 − Φ(h))
    return int(math.ceil(math.log(0.5) / math.log1p(-p)))


def shewhart_h_for_window(window: int, alpha: float) -> float:
    """正态 Shewhart 使 P(RL ≤ m) = α 的 h：(2Φ(h) − 1)^m = 1 − α，即 erf(h/√2) = (1 − α)^{1/m}。"""
    target = (1.0 - alpha) ** (1.0 / int(window))
    lo, hi = 0.0, 40.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if math.erf(mid / math.sqrt(2.0)) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)
