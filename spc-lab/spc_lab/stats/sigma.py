"""组内标准差（σ_within）的估计方法，控制图页和过程能力页共用。

子组大小不等时按 Minitab "Methods and formulas"（Xbar-R / Xbar-S / Normal Capability Analysis）的无偏加权公式：
  - 平均极差法 Rbar：σ̂ = Σ fᵢ·Rᵢ/d₂(nᵢ) / Σ fᵢ，fᵢ = d₂(nᵢ)² / d₃(nᵢ)²
    （每个 Rᵢ/d₂(nᵢ) 都是 σ 的无偏估计，方差为 σ²·d₃²/d₂²，fᵢ 是方差倒数权重）；
  - 平均标准差法 Sbar：σ̂ = Σ hᵢ·sᵢ/c₄(nᵢ) / Σ hᵢ，hᵢ = c₄(nᵢ)² / (1 − c₄(nᵢ)²)；
  - 合并标准差法 Pooled SD：σ̂ = Sp / c₄(d)，Sp = √(Σ(nᵢ−1)sᵢ² / Σ(nᵢ−1))，d = Σ(nᵢ−1) + 1；
  - 单值数据：平均移动极差 MR̄ / d₂(2)。
子组大小全部相同时，前两种分别退化为 R̄/d₂(n) 与 S̄/c₄(n)（Montgomery《统计质量控制导论》第 6 章）。
只有 1 个值的子组没有极差和标准差，不参与这些估计。
d₃(n) 在 n ≤ 25 时取 ASTM E2587 / Montgomery 附表 VI 的值，更大的 n 用极差二阶矩的数值积分
  E(W²) = 2∬_{x<y} [1 − F(y)ⁿ − (1−F(x))ⁿ + (F(y)−F(x))ⁿ] dx dy，d₃ = √(E(W²) − d₂²)。
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, List, Sequence

import numpy as np

from ._util import StatsError
from .capability import c4, d2
from .dist import norm_cdf

# 极差标准差常数 d₃(n) = sd(R/σ)，n = 2…25（ASTM E2587 / Montgomery 附表 VI）。
D3_TABLE = {2: 0.853, 3: 0.888, 4: 0.880, 5: 0.864, 6: 0.848, 7: 0.833, 8: 0.820, 9: 0.808, 10: 0.797,
            11: 0.787, 12: 0.778, 13: 0.770, 14: 0.763, 15: 0.756, 16: 0.750, 17: 0.744, 18: 0.739,
            19: 0.734, 20: 0.729, 21: 0.724, 22: 0.720, 23: 0.716, 24: 0.712, 25: 0.708}

METHODS = ("rbar", "sbar", "pooled")
LABELS = {"rbar": ("平均极差 R̄/d₂（不等子组按 fᵢ = d₂²/d₃² 加权）", "Rbar / d₂ (weights fᵢ = d₂²/d₃² for unequal n)"),
          "sbar": ("平均标准差 S̄/c₄（不等子组按 hᵢ = c₄²/(1−c₄²) 加权）", "Sbar / c₄ (weights hᵢ = c₄²/(1−c₄²) for unequal n)"),
          "pooled": ("合并标准差 Sp/c₄(d)，d = Σ(nᵢ−1)+1", "pooled SD Sp / c₄(d), d = Σ(nᵢ−1)+1"),
          "mr": ("平均移动极差 MR̄ / 1.128", "average moving range MR̄ / 1.128")}


@lru_cache(maxsize=None)
def _d3_numeric(n: int) -> float:
    h, lim = 0.01, 8.0
    x = np.arange(-lim, lim + h / 2, h)
    F = norm_cdf(x)
    X, Y = np.meshgrid(F, F, indexing="ij")
    g = 1 - Y ** n - (1 - X) ** n + np.clip(Y - X, 0, None) ** n
    w = np.triu(np.ones_like(g), 1) + 0.5 * np.eye(x.size)
    ew2 = 2 * float(np.sum(g * w)) * h * h
    return math.sqrt(ew2 - d2(n) ** 2)


def d3(n: int) -> float:
    if n < 2:
        raise StatsError("子组大小至少为 2")
    if n in D3_TABLE:
        return D3_TABLE[n]
    if n > 100:
        raise StatsError("子组大小超过 100，极差法不适用，请用标准差法")
    return _d3_numeric(int(n))


def _usable(subs: Sequence[np.ndarray]) -> List[np.ndarray]:
    out = [np.asarray(s, float) for s in subs]
    out = [s[np.isfinite(s)] for s in out]
    out = [s for s in out if s.size >= 2]
    if not out:
        raise StatsError("每个子组至少要有 2 个值才能估计组内标准差")
    return out


def sigma_rbar(subs: Sequence[np.ndarray]) -> float:
    """Minitab Rbar 法（Xbar-R 图默认）：Σ fᵢRᵢ/d₂(nᵢ) / Σ fᵢ，fᵢ = d₂(nᵢ)²/d₃(nᵢ)²。"""
    s = _usable(subs)
    ns = [x.size for x in s]
    if len(set(ns)) == 1:          # 等子组：R̄ / d₂(n)
        return float(np.mean([np.ptp(x) for x in s])) / d2(ns[0])
    f = np.array([d2(n) ** 2 / d3(n) ** 2 for n in ns])
    est = np.array([np.ptp(x) / d2(x.size) for x in s])
    return float(np.sum(f * est) / np.sum(f))


def sigma_sbar(subs: Sequence[np.ndarray]) -> float:
    """Minitab Sbar 法（Xbar-S 图默认）：Σ hᵢsᵢ/c₄(nᵢ) / Σ hᵢ，hᵢ = c₄(nᵢ)²/(1 − c₄(nᵢ)²)。"""
    s = _usable(subs)
    ns = [x.size for x in s]
    if len(set(ns)) == 1:          # 等子组：S̄ / c₄(n)
        return float(np.mean([np.std(x, ddof=1) for x in s])) / c4(ns[0])
    h = np.array([c4(n) ** 2 / (1 - c4(n) ** 2) for n in ns])
    est = np.array([np.std(x, ddof=1) / c4(x.size) for x in s])
    return float(np.sum(h * est) / np.sum(h))


def sigma_pooled(subs: Sequence[np.ndarray], unbias: bool = True) -> float:
    """合并标准差 Sp / c₄(d)，d = Σ(nᵢ−1) + 1（Minitab 能力分析、EWMA/CUSUM/MA 图的默认）。"""
    s = _usable(subs)
    dfs = sum(x.size - 1 for x in s)
    sp = math.sqrt(sum(float(np.sum((x - x.mean()) ** 2)) for x in s) / dfs)
    return sp / c4(dfs + 1) if unbias else sp


def sigma_mr(x: Sequence[float]) -> float:
    """单值数据：平均移动极差 MR̄ / d₂(2)。"""
    a = np.asarray(x, float)
    a = a[np.isfinite(a)]
    mr = np.abs(np.diff(a))
    if mr.size == 0:
        raise StatsError("数据太少，无法估计组内标准差")
    return float(mr.mean()) / d2(2)


def sigma_subgroups(subs: Sequence[np.ndarray], method: str) -> float:
    if method == "rbar":
        return sigma_rbar(subs)
    if method == "sbar":
        return sigma_sbar(subs)
    if method == "pooled":
        return sigma_pooled(subs)
    raise StatsError("标准差估计方法须为 rbar、sbar 或 pooled")


def describe(method: str) -> Dict[str, str]:
    zh, en = LABELS[method]
    return {"zh": zh, "en": en}
