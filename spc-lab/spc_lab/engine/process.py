"""过程与故障生成（向量化：一次推进所有重复的同一时刻）。

约定
- 在控过程边际均值 0、边际方差 1。AR(1) 的创新方差为 1-φ²，先预热 burn_in 步。
- t 分布噪声按 sqrt((df-2)/df) 标准化为单位方差。
- τ 是第一条失控观测（1 起算）。t < τ 时不施加故障。
- 故障类型（δ 的含义写进名称，避免歧义）：
    mean_shift      x_t + δ
    sd_scale        x_t · (1+δ)            标准差放大 1+δ，方差放大 (1+δ)²
    variance_scale  x_t · sqrt(1+δ)        方差放大 1+δ
    drift           x_t + δ·(t-τ+1)/drift_period
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict

import numpy as np

FAULT_TYPES = ("none", "mean_shift", "sd_scale", "variance_scale", "drift")


@dataclass(frozen=True)
class ProcessSpec:
    model: str = "iid"        # iid | ar1
    phi: float = 0.0
    noise: str = "normal"     # normal | t
    df: float = 5.0
    burn_in: int = 150

    def __post_init__(self):
        if self.model not in ("iid", "ar1"):
            raise ValueError(f"不支持的过程模型 {self.model}")
        if self.model == "ar1" and not abs(self.phi) < 1:
            raise ValueError("AR(1) 需要 |φ| < 1")
        if self.noise not in ("normal", "t"):
            raise ValueError(f"不支持的噪声分布 {self.noise}")
        if self.noise == "t" and not self.df > 2:
            raise ValueError("t 分布自由度须 > 2 才有有限方差")
        if self.burn_in < 0:
            raise ValueError("burn_in 不能为负")

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ProcessSpec":
        return cls(**d)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def label(self) -> str:
        base = "iid" if self.model == "iid" else f"AR1(phi={self.phi:g})"
        return base + ("" if self.noise == "normal" else f"-t{self.df:g}")


@dataclass(frozen=True)
class FaultSpec:
    type: str = "none"
    delta: float = 0.0
    tau: int = 1
    drift_period: float = 50.0

    def __post_init__(self):
        if self.type not in FAULT_TYPES:
            raise ValueError(f"不支持的故障类型 {self.type}")
        if not (isinstance(self.tau, int) and self.tau >= 1):
            raise ValueError("τ 须为 ≥1 的整数")
        if self.type in ("sd_scale", "variance_scale") and self.delta <= -1:
            raise ValueError("尺度故障要求 δ > -1")
        if self.type == "drift" and self.drift_period <= 0:
            raise ValueError("drift_period 须为正")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def label(self) -> str:
        if self.type == "none":
            return "IC"
        s = f"{self.type}(delta={self.delta:g})"
        return s + (f",tau={self.tau}" if self.tau > 1 else "")

    def apply(self, x: np.ndarray, t: int) -> np.ndarray:
        if self.type == "none" or t < self.tau:
            return x
        if self.type == "mean_shift":
            return x + self.delta
        if self.type == "sd_scale":
            return x * (1.0 + self.delta)
        if self.type == "variance_scale":
            return x * np.sqrt(1.0 + self.delta)
        return x + self.delta * (t - self.tau + 1) / self.drift_period


IC = FaultSpec()


class ProcessState:
    def __init__(self, spec: ProcessSpec, n: int, rng: np.random.Generator):
        self.spec = spec
        self.rng = rng
        self.innov_sd = np.sqrt(1.0 - spec.phi ** 2) if spec.model == "ar1" else 1.0
        self.latent = np.zeros(n)
        if spec.model == "ar1":
            for _ in range(spec.burn_in):
                self.latent = spec.phi * self.latent + self.innov_sd * self._noise(n)

    def _noise(self, m: int) -> np.ndarray:
        if self.spec.noise == "normal":
            return self.rng.standard_normal(m)
        df = self.spec.df
        return self.rng.standard_t(df, m) * np.sqrt((df - 2.0) / df)

    def step(self) -> np.ndarray:
        e = self._noise(self.latent.size)
        if self.spec.model == "iid":
            return e
        self.latent = self.spec.phi * self.latent + self.innov_sd * e
        return self.latent

    def keep(self, mask: np.ndarray) -> None:
        self.latent = self.latent[mask]
