"""过程与故障生成（向量化：一次推进所有重复的同一时刻）。

约定
- 在控过程边际均值 0、边际方差 1。AR(1) 的创新方差为 1-φ²，先预热 burn_in 步。
- 噪声都标准化为均值 0、方差 1：
    t          按 sqrt((df-2)/df) 缩放（厚尾）
    gamma      (G − k)/sqrt(k)，G ~ Gamma(k, 1)，偏度 2/sqrt(k)（右偏）
    lognormal  (L − E L)/SD(L)，L = exp(σ·Z)，偏度随 σ 增大（右偏、厚尾）
- τ 是第一条失控观测（1 起算）。t < τ 时不施加故障。
- 故障类型（δ 的含义写进名称，避免歧义）：
    mean_shift      x_t + δ
    sd_scale        x_t · (1+δ)            标准差放大 1+δ，方差放大 (1+δ)²
    variance_scale  x_t · sqrt(1+δ)        方差放大 1+δ
    drift           x_t + δ·(t-τ+1)/drift_period

多元过程（dim = p > 1）
- 在控均值 0、协方差 Σ：corr_type="equi" 为等相关 Σ_ij = ρ（i≠j），"ar1" 为 Σ_ij = ρ^|i−j|；对角线均为 1。
- model="ar1" 时为 VAR(1)：x_t = φx_{t−1} + sqrt(1−φ²)·e_t，e_t ~ (0, Σ)，平稳协方差仍为 Σ。
- 噪声：normal 为多元正态；t 为多元 t（同一个卡方因子作用于整个向量，椭圆对称）；
  gamma / lognormal 先对每个分量独立生成标准化偏态噪声 u，再取 Lu（Σ = LLᵀ），协方差为 Σ，边际偏度会被混合。
- 均值类故障沿方向 d 施加：mean_shift 为 x + δ·d，drift 为 x + δ·d·(t−τ+1)/drift_period，
  d 按 dᵀΣ⁻¹d = 1 标准化，所以 δ 就是马氏距离意义下的偏移大小（非中心参数）。
  shift_dir="first" 只移动第 1 个变量，"all" 各变量同向等量移动。尺度类故障作用于全部变量。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

import numpy as np

FAULT_TYPES = ("none", "mean_shift", "sd_scale", "variance_scale", "drift")
NOISE_TYPES = ("normal", "t", "gamma", "lognormal")


@dataclass(frozen=True)
class ProcessSpec:
    model: str = "iid"        # iid | ar1
    phi: float = 0.0
    noise: str = "normal"     # normal | t | gamma | lognormal
    df: float = 5.0           # t 分布自由度
    gamma_shape: float = 2.0  # gamma 形状参数 k，越小越偏
    lognorm_sigma: float = 0.5  # 对数正态的 σ，越大越偏
    burn_in: int = 150
    dim: int = 1              # 变量个数 p；>1 为多元过程
    corr: float = 0.0         # 相关系数 ρ
    corr_type: str = "equi"   # equi（等相关）| ar1（ρ^|i−j|）
    shift_dir: str = "first"  # 均值偏移方向：first | all

    def __post_init__(self):
        if self.model not in ("iid", "ar1"):
            raise ValueError(f"不支持的过程模型 {self.model}")
        if self.model == "ar1" and not abs(self.phi) < 1:
            raise ValueError("AR(1) 需要 |φ| < 1")
        if self.noise not in NOISE_TYPES:
            raise ValueError(f"不支持的噪声分布 {self.noise}")
        if self.noise == "t" and not self.df > 2:
            raise ValueError("t 分布自由度须 > 2 才有有限方差")
        if self.noise == "gamma" and not self.gamma_shape > 0:
            raise ValueError("gamma 形状参数须 > 0")
        if self.noise == "lognormal" and not 0 < self.lognorm_sigma <= 2:
            raise ValueError("对数正态的 σ 须在 (0, 2] 之间")
        if self.burn_in < 0:
            raise ValueError("burn_in 不能为负")
        if not (isinstance(self.dim, int) and 1 <= self.dim <= 50):
            raise ValueError("变量个数 dim 须为 1–50 的整数")
        if self.corr_type not in ("equi", "ar1"):
            raise ValueError("corr_type 须为 equi 或 ar1")
        if self.shift_dir not in ("first", "all"):
            raise ValueError("shift_dir 须为 first 或 all")
        if self.dim > 1:
            lo = -1.0 / (self.dim - 1) if self.corr_type == "equi" else -1.0
            if not lo < self.corr < 1:
                raise ValueError(f"相关系数须在 ({lo:g}, 1) 之间，协方差矩阵才正定")

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ProcessSpec":
        return cls(**d)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        if self.dim == 1:  # 单变量时不写多元字段，保持旧配置与协议哈希不变
            for k in ("dim", "corr", "corr_type", "shift_dir"):
                d.pop(k)
        return d

    def covariance(self) -> np.ndarray:
        p = self.dim
        if self.corr_type == "equi":
            return np.full((p, p), self.corr) + (1 - self.corr) * np.eye(p)
        i = np.arange(p)
        return self.corr ** np.abs(i[:, None] - i[None, :])

    def shift_direction(self) -> np.ndarray:
        """均值偏移方向 d，满足 dᵀΣ⁻¹d = 1。"""
        sigma = self.covariance()
        d = np.zeros(self.dim)
        if self.shift_dir == "first":
            d[0] = 1.0
        else:
            d[:] = 1.0
        return d / np.sqrt(d @ np.linalg.solve(sigma, d))

    def label(self) -> str:
        base = "iid" if self.model == "iid" else f"AR1(phi={self.phi:g})"
        suffix = {"normal": "", "t": f"-t{self.df:g}", "gamma": f"-gamma{self.gamma_shape:g}",
                  "lognormal": f"-lognorm{self.lognorm_sigma:g}"}[self.noise]
        if self.dim > 1:
            base = ("VAR1" if self.model == "ar1" else "MV") + f"(p={self.dim},{self.corr_type} rho={self.corr:g}" + (
                f",phi={self.phi:g})" if self.model == "ar1" else ")")
            suffix += "" if self.shift_dir == "first" else "-dir_all"
        return base + suffix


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

    def apply(self, x: np.ndarray, t: int, direction: Optional[np.ndarray] = None) -> np.ndarray:
        """direction：多元过程的均值偏移方向（单变量时为 None）。"""
        if self.type == "none" or t < self.tau:
            return x
        d = 1.0 if direction is None else direction
        if self.type == "mean_shift":
            return x + self.delta * d
        if self.type == "sd_scale":
            return x * (1.0 + self.delta)
        if self.type == "variance_scale":
            return x * np.sqrt(1.0 + self.delta)
        return x + self.delta * (t - self.tau + 1) / self.drift_period * d


IC = FaultSpec()


class ProcessState:
    def __init__(self, spec: ProcessSpec, n: int, rng: np.random.Generator):
        self.spec = spec
        self.rng = rng
        self.p = spec.dim
        self.innov_sd = np.sqrt(1.0 - spec.phi ** 2) if spec.model == "ar1" else 1.0
        self.shape = (n,) if self.p == 1 else (n, self.p)
        self.chol = np.linalg.cholesky(spec.covariance()) if self.p > 1 else None
        self.direction = spec.shift_direction() if self.p > 1 else None
        self.latent = np.zeros(self.shape)
        if spec.model == "ar1":
            for _ in range(spec.burn_in):
                self.latent = spec.phi * self.latent + self.innov_sd * self._noise(n)

    def _univariate(self, shape) -> np.ndarray:
        sp = self.spec
        if sp.noise == "normal":
            return self.rng.standard_normal(shape)
        if sp.noise == "t":
            return self.rng.standard_t(sp.df, shape) * np.sqrt((sp.df - 2.0) / sp.df)
        if sp.noise == "gamma":
            k = sp.gamma_shape
            return (self.rng.gamma(k, 1.0, shape) - k) / np.sqrt(k)
        s2 = sp.lognorm_sigma ** 2
        mean, sd = np.exp(s2 / 2.0), np.sqrt((np.exp(s2) - 1.0) * np.exp(s2))
        return (np.exp(sp.lognorm_sigma * self.rng.standard_normal(shape)) - mean) / sd

    def _noise(self, m: int) -> np.ndarray:
        if self.p == 1:
            return self._univariate(m)
        sp = self.spec
        if sp.noise == "t":  # 多元 t：整行共用一个卡方因子
            z = self.rng.standard_normal((m, self.p))
            w = self.rng.chisquare(sp.df, (m, 1))
            u = z / np.sqrt(w / sp.df) * np.sqrt((sp.df - 2.0) / sp.df)
        else:
            u = self._univariate((m, self.p))
        return u @ self.chol.T

    def step(self) -> np.ndarray:
        e = self._noise(self.latent.shape[0])
        if self.spec.model == "iid":
            return e
        self.latent = self.spec.phi * self.latent + self.innov_sd * e
        return self.latent

    def keep(self, mask: np.ndarray) -> None:
        self.latent = self.latent[mask]
