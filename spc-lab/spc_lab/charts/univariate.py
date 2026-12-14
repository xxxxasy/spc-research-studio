"""单变量控制图（第 1 批）。全部只依赖 numpy，统计量越大越异常，报警规则 stat > h。

均值类：shewhart、shewhart_rules、ewma、cusum、adaptive_ewma、glr_mean
波动类：moving_range、ewma_variance、cusum_scale
"""
from __future__ import annotations

import math
from typing import Any, Dict

import numpy as np

from .base import Chart, Param, window_push


class Shewhart(Chart):
    key = "shewhart"
    title = "Shewhart 个体值图"
    detects = "大幅均值偏移"
    reference = "Shewhart (1931)；Montgomery《统计质量控制导论》第 6 章"
    note = "stat = |y|。控制限 h=3 时在控 ARL₀ = 370.4（正态）。"
    h_hi = 4.0

    def start(self, n):
        return {}

    def step(self, st, y, t):
        return np.abs(y)


class ShewhartRules(Chart):
    key = "shewhart_rules"
    title = "Shewhart + 西方电气判异规则"
    detects = "中等均值偏移、局部模式"
    reference = "Western Electric (1956)；Champ & Woodall (1987, Technometrics 29:393)"
    note = ("把三条区域规则按 h/3 缩放，便于校准：规则 1 一点超出 h；规则 2 连续 3 点中 2 点在同侧超出 2h/3；"
            "规则 3 连续 5 点中 4 点在同侧超出 h/3；规则 4（可选）连续 run 点在中心线同侧，不随 h 缩放。"
            "h=3 且四条规则全开时在控 ARL₀ ≈ 91.75。")
    PARAMS = (
        Param("rule2", True, "规则 2（3 点中 2 点超 2σ）", kind="bool"),
        Param("rule3", True, "规则 3（5 点中 4 点超 1σ）", kind="bool"),
        Param("run", 0, "规则 4 连续同侧点数（0 = 关闭）", "开启时常用 8；它不随 h 缩放，会给 ARL₀ 设上限",
              kind="int", lo=0, hi=50),
    )
    h_hi = 4.5

    def check(self):
        if self.run not in (0,) and self.run < 2:
            raise ValueError("run 须为 0（关闭）或不小于 2")

    def start(self, n):
        return {"buf": np.full((n, 5), np.nan), "runlen": np.zeros(n, dtype=np.int64),
                "side": np.zeros(n)}

    @staticmethod
    def _kth(buf: np.ndarray, m: int, k: int) -> np.ndarray:
        """最近 m 点中第 k 大的值，上下两侧取较大者（不足 k 点时为 -inf）。"""
        w = buf[:, -m:]
        up = np.where(np.isnan(w), -np.inf, w)
        lo = np.where(np.isnan(w), -np.inf, -w)
        ku = -np.sort(-up, axis=1)[:, k - 1]
        kl = -np.sort(-lo, axis=1)[:, k - 1]
        return np.maximum(ku, kl)

    def step(self, st, y, t):
        window_push(st["buf"], y)
        stat = np.abs(y).astype(float)
        if self.rule2:
            stat = np.maximum(stat, 1.5 * self._kth(st["buf"], 3, 2))
        if self.rule3:
            stat = np.maximum(stat, 3.0 * self._kth(st["buf"], 5, 4))
        if self.run:
            s = np.sign(y)
            same = (s == st["side"]) & (s != 0)
            st["runlen"] = np.where(same, st["runlen"] + 1, np.where(s != 0, 1, 0))
            st["side"] = s
            stat = np.where(st["runlen"] >= self.run, np.inf, stat)
        return np.maximum(stat, 0.0)


class MovingRange(Chart):
    key = "moving_range"
    title = "移动极差图（MR）"
    detects = "波动增大"
    reference = "Montgomery《统计质量控制导论》第 6 章"
    note = "stat = |y_t − y_{t−1}|（第 1 个点为 0）。传统控制限 3.267·MR̄ ≈ 3.686σ。"
    h_hi = 4.5

    def start(self, n):
        return {"prev": np.full(n, np.nan)}

    def step(self, st, y, t):
        s = np.abs(y - st["prev"])
        st["prev"] = np.asarray(y, dtype=float).copy()
        return np.where(np.isnan(s), 0.0, s)


class EWMA(Chart):
    key = "ewma"
    title = "EWMA 指数加权移动平均图"
    detects = "小到中等均值偏移"
    reference = "Roberts (1959)；Lucas & Saccucci (1990, Technometrics 32:1)"
    note = "z_t = λy_t + (1−λ)z_{t−1}，stat = |z_t|/σ_z。λ 越小对小偏移越敏感。"
    PARAMS = (
        Param("lam", 0.1, "平滑系数 λ", "常用 0.05–0.25", lo=0.0, hi=1.0, lo_open=True),
        Param("limits", "steady", "控制限", "steady = 稳态限（与 R spc 的 fix 一致）；time = 时变限",
              kind="choice", choices=("steady", "time")),
    )

    def start(self, n):
        return {"z": np.zeros(n)}

    def step(self, st, y, t):
        lam = self.lam
        st["z"] = lam * y + (1 - lam) * st["z"]
        v = lam / (2 - lam)
        if self.limits == "time":
            v *= 1 - (1 - lam) ** (2 * t)
        return np.abs(st["z"]) / math.sqrt(v)


class CUSUM(Chart):
    key = "cusum"
    title = "CUSUM 累积和图（双侧）"
    detects = "小到中等均值偏移"
    reference = "Page (1954, Biometrika 41:100)；Lucas & Crosier (1982) 快速初始响应"
    note = "C⁺ = max(0, C⁺+y−k)，C⁻ = max(0, C⁻−y−k)，stat = max(C⁺, C⁻)。k 约取要检测偏移的一半。"
    PARAMS = (
        Param("k", 0.5, "参考值 k", "约为要检测的偏移量 δ 的一半", lo=0.0, hi=5.0),
        Param("headstart", 0.0, "起点（快速初始响应）", "σ 单位；常用 h/2", lo=0.0, hi=50.0),
    )
    h_hi = 6.0

    def start(self, n):
        return {"cp": np.full(n, float(self.headstart)), "cm": np.full(n, float(self.headstart))}

    def step(self, st, y, t):
        st["cp"] = np.maximum(0.0, st["cp"] + y - self.k)
        st["cm"] = np.maximum(0.0, st["cm"] - y - self.k)
        return np.maximum(st["cp"], st["cm"])


class AdaptiveEWMA(Chart):
    key = "adaptive_ewma"
    title = "自适应 EWMA（AEWMA）"
    detects = "小偏移和大偏移兼顾"
    reference = "Capizzi & Masarotto (2003, Technometrics 45:199)"
    note = ("e_t = y_t − z_{t−1}，z_t = z_{t−1} + φ(e_t)，φ 为 Huber 型得分：|e| ≤ k 时 λe，"
            "否则 e ∓ (1−λ)k。误差小时像 EWMA，误差大时像 Shewhart。k=0 即 Shewhart，k 很大即 EWMA。")
    PARAMS = (
        Param("lam", 0.1, "平滑系数 λ", lo=0.0, hi=1.0, lo_open=True),
        Param("k", 3.0, "切换阈值 k", "σ 单位", lo=0.0, hi=50.0),
    )
    h_hi = 3.5

    def start(self, n):
        return {"z": np.zeros(n)}

    def step(self, st, y, t):
        lam, k = self.lam, self.k
        e = y - st["z"]
        phi = np.where(e > k, e - (1 - lam) * k, np.where(e < -k, e + (1 - lam) * k, lam * e))
        st["z"] = st["z"] + phi
        return np.abs(st["z"])


class GLRMean(Chart):
    key = "glr_mean"
    title = "GLR 广义似然比图（均值，窗口）"
    detects = "未知大小的均值偏移"
    reference = "Reynolds & Lou (2010, Journal of Quality Technology 42:287)"
    note = ("在控参数已知时，对最近 window 个可能的变点取似然比最大值："
            "stat = max_j S_j²/(2j)，S_j 为最近 j 个观测之和。不用事先指定偏移大小。")
    PARAMS = (
        Param("window", 50, "窗口长度 m", "文献常用 400；越大越接近完整 GLR，但计算更慢", kind="int", lo=1, hi=1000),
    )
    h_hi = 6.0

    def start(self, n):
        return {"buf": np.zeros((n, self.window))}

    def step(self, st, y, t):
        window_push(st["buf"], y)
        m = min(t, self.window)
        s = np.cumsum(st["buf"][:, ::-1][:, :m], axis=1)
        j = np.arange(1, m + 1)
        return np.max(s * s / (2 * j), axis=1)


class EWMAVariance(Chart):
    key = "ewma_variance"
    title = "EWMS 指数加权均方图（波动）"
    detects = "波动增大或减小"
    reference = "MacGregor & Harris (1993, Journal of Quality Technology 25:106)"
    note = ("S²_t = λy_t² + (1−λ)S²_{t−1}，S²_0 = 1。stat 取 ln S²_t（upper）、−ln S²_t（lower）或 |ln S²_t|（two）。"
            "均值偏移也会抬高 S²，需与均值图配合解读。")
    PARAMS = (
        Param("lam", 0.1, "平滑系数 λ", lo=0.0, hi=1.0, lo_open=True),
        Param("side", "upper", "方向", "upper = 只报波动增大；lower = 只报减小；two = 双侧",
              kind="choice", choices=("upper", "lower", "two")),
    )
    h_hi = 2.0

    def start(self, n):
        return {"s2": np.ones(n)}

    def step(self, st, y, t):
        st["s2"] = self.lam * y * y + (1 - self.lam) * st["s2"]
        ls = np.log(np.maximum(st["s2"], 1e-300))
        if self.side == "upper":
            s = ls
        elif self.side == "lower":
            s = -ls
        else:
            s = np.abs(ls)
        return np.maximum(s, 0.0)


class CUSUMScale(Chart):
    key = "cusum_scale"
    title = "尺度 CUSUM（波动）"
    detects = "标准差变为 σ₁ 倍"
    reference = "Hawkins & Olwell (1998)《Cumulative Sum Charts and Charting for Quality Improvement》第 6 章"
    note = ("基于正态方差似然比：σ₁>1 时 S = max(0, S + y² − k)，σ₁<1 时 S = max(0, S + k − y²)，"
            "k = σ₁²·ln(σ₁²)/(σ₁²−1)。")
    PARAMS = (
        Param("sigma1", 1.5, "要检测的标准差倍数 σ₁", "大于 1 检测波动增大，小于 1 检测减小",
              lo=0.1, hi=5.0),
    )
    h_hi = 8.0

    def check(self):
        if abs(self.sigma1 - 1.0) < 1e-6:
            raise ValueError("σ₁ 不能等于 1")

    @property
    def kref(self) -> float:
        s2 = self.sigma1 ** 2
        return s2 * math.log(s2) / (s2 - 1)

    def start(self, n):
        return {"c": np.zeros(n)}

    def step(self, st, y, t):
        inc = y * y - self.kref
        if self.sigma1 < 1:
            inc = -inc
        st["c"] = np.maximum(0.0, st["c"] + inc)
        return st["c"]


UNIVARIATE = (Shewhart, ShewhartRules, MovingRange, EWMA, CUSUM, AdaptiveEWMA, GLRMean,
              EWMAVariance, CUSUMScale)
