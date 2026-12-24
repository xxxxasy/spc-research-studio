"""慢漂移补偿（可选功能，默认不用）：把“已知的慢漂移”当作过程机理的一部分建模，监控扣掉慢基线之后的偏差。

用途
    有些传感器会随热状态、磨合等缓慢变化（时间尺度几十分钟），短的第一阶段代表不了这种变化，固定中心的控制图
    会把漂移当成失控，误报很多。这里给指定的变量加一条“慢基线”，控制图看的是 x − (基线 − 第一阶段均值)。

慢基线（每个变量各自一条，只用过去的数据，在线可用）
    b ← b + λ · clip((x_{t−G} − b)/s, ±c) · s，     λ = 1/T
    - T（时间常数，单位：采样点）：基线跟随的快慢。应当远大于故障发展的时间、远小于漂移的时间尺度，
      这样漂移被跟上，而正在发展的故障来不及被“吸收”进基线。
    - G（保护期，采样点）：基线只用 G 个点以前的数据更新。故障开始后的前 G 个点完全不会进入基线；
      在 G 以内报警的故障，报警时基线完全没被污染。
    - c（截断，单位：第一阶段标准差）：一次更新最多按 c 个标准差算（Huber 型），大偏移只能很慢地进入基线。
    - s：第一阶段标准差；基线初值 = 第一阶段均值；第一阶段内基线不动。
    基线不依赖控制图的统计量和控制限，所以控制限仍可以用“记录运行最大值 + 二分”的办法校准；
    报警后重启监控时，基线照常继续（排查后确认是误报，继续监控）；要做故障诊断时，用报警时刻冻结的基线
    （frozen_at）计算偏移，避免故障被并进基线。

不补偿的变量（mask 为 False）基线始终等于第一阶段均值，输出与原数据完全相同；全部不补偿时等于不用这个功能。

参考：Montgomery (2019) 第 10 章（自相关数据与 EWMA 预测中心线）；Lucas & Saccucci (1990) 的 FIR 思路之外，
“保护期 + 截断”的做法同稳健 EWMA（Huber 1964 的截断估计）。
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

import numpy as np


class SlowBaseline:
    """n 条并行路径的慢基线。状态是 dict（第一维为 n 的数组在 select 时按路径筛选）。

    mean, scale：第一阶段均值和标准差（长度 p）；mask：哪些变量补偿（长度 p 的真假）；
    time_constant：T（采样点，> 0；可以是长度 p 的数组，每个变量一个，inf 表示不补偿）；guard：G（采样点，≥ 0）；clip：c（> 0，可为 inf 表示不截断）。"""

    def __init__(self, mean: Sequence[float], scale: Sequence[float], mask: Sequence[bool],
                 time_constant: float = 300.0, guard: int = 60, clip: float = 3.0):
        self.mean = np.asarray(mean, dtype=float).ravel()
        self.scale = np.asarray(scale, dtype=float).ravel()
        self.mask = np.asarray(mask, dtype=bool).ravel()
        p = self.mean.size
        if self.scale.size != p or self.mask.size != p:
            raise ValueError("均值、标准差和补偿变量的个数必须相同")
        if not np.all(np.isfinite(self.mean)) or not np.all(self.scale > 0):
            raise ValueError("第一阶段均值须为有限数、标准差须为正")
        T = np.broadcast_to(np.asarray(time_constant, dtype=float), (p,)).copy()
        if not np.all(T > 0):
            raise ValueError("时间常数须为正（可为无穷大，表示该变量不补偿）")
        guard = int(guard)
        if guard < 0:
            raise ValueError("保护期须不小于 0")
        if not clip > 0:
            raise ValueError("截断须为正")
        self.p, self.lam, self.guard, self.clip = p, 1.0 / T, guard, float(clip)
        self.time_constant = T if np.ndim(time_constant) else float(time_constant)

    @classmethod
    def from_phase1(cls, Y1: np.ndarray, mask: Sequence[bool], **kw: Any) -> "SlowBaseline":
        Y1 = np.asarray(Y1, dtype=float)
        if Y1.ndim != 2 or Y1.shape[0] < 2:
            raise ValueError("第一阶段数据须为至少 2 行的矩阵")
        return cls(Y1.mean(axis=0), Y1.std(axis=0, ddof=1), mask, **kw)

    def start(self, n: int) -> Dict[str, Any]:
        return {"b": np.tile(self.mean, (n, 1)), "buf": np.zeros((n, max(self.guard, 1), self.p)),
                "k": 0}   # k：已写入缓冲的点数（所有路径同步推进）

    def select(self, st: Dict[str, Any], keep: np.ndarray) -> Dict[str, Any]:
        return {"b": st["b"][keep], "buf": st["buf"][keep], "k": st["k"]}

    def step(self, st: Dict[str, Any], x: np.ndarray) -> np.ndarray:
        """输入当前观测 x（n×p，原单位），返回补偿后的观测 x − (b − mean)，然后用 G 个点以前的观测更新基线。"""
        x = np.asarray(x, dtype=float)
        b = st["b"]
        out = x - (b - self.mean) * self.mask
        if self.guard == 0:
            old = x
        else:
            slot = st["k"] % self.guard
            old = st["buf"][:, slot, :].copy() if st["k"] >= self.guard else None
            st["buf"][:, slot, :] = x
        st["k"] += 1
        if old is not None and self.mask.any():
            e = np.clip((old - b) / self.scale, -self.clip, self.clip) * self.scale
            st["b"] = b + self.lam * e * self.mask
        return out

    def apply(self, X: np.ndarray, frozen_at: Optional[int] = None) -> Dict[str, np.ndarray]:
        """对一条监控序列（X：m×p，紧接在第一阶段之后）依次计算。返回 corrected（补偿后的观测）和
        baseline（每一行实际用到的基线）。frozen_at（0 起，可选）：从这一行起基线不再更新（报警后冻结）。"""
        X = np.asarray(X, dtype=float)
        st = self.start(1)
        out = np.empty_like(X)
        base = np.empty_like(X)
        for i in range(X.shape[0]):
            if frozen_at is not None and i >= frozen_at:
                base[i] = st["b"][0]
                out[i] = X[i] - (st["b"][0] - self.mean) * self.mask
                continue
            base[i] = st["b"][0]
            out[i] = self.step(st, X[i:i + 1])[0]
        return {"corrected": out, "baseline": base}

    def describe(self) -> Dict[str, Any]:
        tc = self.time_constant
        return {"time_constant": [float(v) for v in tc] if np.ndim(tc) else tc, "guard": self.guard, "clip": self.clip,
                "mask": [bool(v) for v in self.mask]}


class DriftCompensatedChart:
    """把控制图库里的任一控制图（已 fit）与慢基线串起来：统计量 = 原图在补偿后观测上的统计量。
    与库里的控制图接口相同（start / step / select / statistic），step 接收原单位的观测。
    多元图（family = multivariate）在 step 之前减去在控均值，与库的约定一致；其余（机器学习图等）直接用原单位。

    注意：这里的 start 同时重置基线和控制图；“报警后只重启控制图、基线继续”的监控请用 monitor_with_restarts。"""

    def __init__(self, chart: Any, baseline: SlowBaseline):
        self.chart, self.baseline = chart, baseline
        self.key = getattr(chart, "key", "chart") + "+drift"
        self.h_hi = getattr(chart, "h_hi", 10.0)
        self._centred = getattr(chart, "family", "") == "multivariate"

    def _in(self, x: np.ndarray) -> np.ndarray:
        return x - self.chart.mean if self._centred else x

    def start(self, n: int) -> Dict[str, Any]:
        return {"c": self.chart.start(n), "b": self.baseline.start(n)}

    def select(self, st: Dict[str, Any], keep: np.ndarray) -> Dict[str, Any]:
        return {"c": self.chart.select(st["c"], keep), "b": self.baseline.select(st["b"], keep)}

    def step(self, st: Dict[str, Any], x: np.ndarray, t: int) -> np.ndarray:
        xc = self.baseline.step(st["b"], x)
        return np.asarray(self.chart.step(st["c"], self._in(xc), t), dtype=float)

    def statistic(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        st = self.start(1)
        return np.array([self.step(st, X[i:i + 1], i + 1)[0] for i in range(X.shape[0])])

    def monitor_with_restarts(self, X: np.ndarray, h: float, restart_after: Sequence[int] = ()) -> Dict[str, np.ndarray]:
        """报警后（以及 restart_after 中的位置之后）只重启控制图，基线照常继续。"""
        X = np.asarray(X, dtype=float)
        corr = self.baseline.apply(X)["corrected"]
        stops = set(int(i) for i in restart_after)
        st, t = self.chart.start(1), 0
        stat = np.empty(X.shape[0])
        alarm = np.zeros(X.shape[0], dtype=bool)
        Xi = self._in(corr)
        for i in range(X.shape[0]):
            t += 1
            stat[i] = self.chart.step(st, Xi[i:i + 1], t)[0]
            alarm[i] = stat[i] > h
            if alarm[i] or i in stops:
                st, t = self.chart.start(1), 0
        return {"stat": stat, "alarm": alarm, "corrected": corr}

    def label(self) -> str:
        lab = self.chart.label() if hasattr(self.chart, "label") else self.key
        tc = self.baseline.time_constant
        ts = "各变量不同" if np.ndim(tc) else f"{tc:g}"
        return f"{lab}+漂移补偿(T={ts},G={self.baseline.guard})"


__all__ = ["SlowBaseline", "DriftCompensatedChart"]
