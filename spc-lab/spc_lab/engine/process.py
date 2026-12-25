"""过程与故障生成（向量化：一次推进所有重复的同一时刻）。

约定
- 在控过程边际均值 0、边际方差 1。AR(1) 的创新方差为 1-φ²，先预热 burn_in 步。
- 噪声都标准化为均值 0、方差 1：
    t          按 sqrt((df-2)/df) 缩放（厚尾）
    gamma      (G − k)/sqrt(k)，G ~ Gamma(k, 1)，偏度 2/sqrt(k)（右偏）
    lognormal  (L − E L)/SD(L)，L = exp(σ·Z)，偏度随 σ 增大（右偏、厚尾）
- τ 是第一条失控观测（1 起算）。t < τ 时不施加故障。
- 故障类型（δ 的含义写进名称，避免歧义；k = t−τ+1 为失控后的第几步，d 为偏移方向，单变量时 d = 1）：
  均值类（沿方向 d 施加）
    mean_shift      x_t + δ·d                         阶跃偏移
    drift           x_t + δ·d·k/drift_period          线性漂移
    quad_drift      x_t + δ·d·(k/drift_period)²       二次（加速）漂移
    exp_drift       x_t + δ·d·(exp(k/drift_period)−1) 指数漂移；指数截断在 50，避免溢出
    cyclic          x_t + δ·d·sin(2πk/period)          周期波动；period 须 > 2（period 默认 20）
    sawtooth        x_t + δ·d·(−1)^(t−τ)               系统性交替（锯齿）：t=τ 时为 +δ，之后正负交替
    spike           以概率 spike_prob（默认 0.05）在每个 t≥τ 加 ±δ·d（符号随机）  间歇性离群点
    mixture         以概率 mix_prob（默认 0.5）观测来自偏移总体 x_t + δ·d    分层/混合（两个总体交替出现）
    meas_error      x_t + δ·ε_t，ε_t 为独立标准正态     叠加测量误差，δ 为测量误差的标准差（δ ≥ 0）
    sparse_shift    只在 vars 指定的变量上做 mean_shift（必须给出 vars，多元专用）
    sequential      vars[i] 从 τ + i·seq_gap 起依次加入偏移（seq_gap 默认 20，必须给出 vars，多元专用）；
                    全部加入后与 sparse_shift 相同，此前的马氏距离小于 δ
  尺度类
    sd_scale        x_t · (1+δ)            标准差放大 1+δ，方差放大 (1+δ)²；−1 < δ < 0 即方差减小
    variance_scale  x_t · sqrt(1+δ)        方差放大 1+δ；−1 < δ < 0 即方差减小
  过程结构类（在 ProcessState 中实现，δ 不使用）
    ar_change       t≥τ 起 AR 系数变为 phi_new（默认 0.5），创新标准差 sqrt(1−phi_new²)，边际方差仍为 1；
                    iid 过程视为原 φ = 0
    shape_change    t≥τ 起噪声换为标准化 t 分布（自由度 shape_df，默认 3；均值 0、方差 1），分布变厚尾
    corr_change     t≥τ 起噪声相关系数 ρ 变为 corr_new（默认 0，相关结构类型不变，对角线仍为 1，须正定；多元专用）；
                    给出 vars（恰好两个变量 i、j）时只把这一对的相关系数改成 corr_new，其余不变
- 指定变量 vars（0 起算的变量下标元组，默认 None = 原有行为）：
  均值类故障给出 vars 时，方向 d 只在这些变量上非零，取值为 var_deltas（各变量的相对大小，默认全为 1，可为负），
  再整体标准化使 dᵀΣ⁻¹d = 1，所以 δ 仍是马氏距离意义下的偏移大小；var_deltas 只决定偏移的“形状”。
  尺度类故障给出 vars 时只缩放这些变量；meas_error 给出 vars 时只在这些变量上叠加测量误差。
- spike / mixture / meas_error 需要随机数：FaultSpec.apply 的 rng 参数，由 ProcessState 的随机流传入，保证可复现。

多元过程（dim = p > 1）
- 在控均值 0、协方差 Σ：corr_type="equi" 为等相关 Σ_ij = ρ（i≠j），"ar1" 为 Σ_ij = ρ^|i−j|；对角线均为 1。
- model="ar1" 时为 VAR(1)：x_t = φx_{t−1} + sqrt(1−φ²)·e_t，e_t ~ (0, Σ)，平稳协方差仍为 Σ。
- 噪声：normal 为多元正态；t 为多元 t（同一个卡方因子作用于整个向量，椭圆对称）；
  gamma / lognormal 先对每个分量独立生成标准化偏态噪声 u，再取 Lu（Σ = LLᵀ），协方差为 Σ，边际偏度会被混合。
- 均值类故障沿方向 d 施加：mean_shift 为 x + δ·d，drift 为 x + δ·d·(t−τ+1)/drift_period，
  d 按 dᵀΣ⁻¹d = 1 标准化，所以 δ 就是马氏距离意义下的偏移大小（非中心参数）。
  shift_dir="first" 只移动第 1 个变量，"all" 各变量同向等量移动；给出 vars 时以 vars 为准（见上）。
  尺度类故障默认作用于全部变量，给出 vars 时只作用于这些变量。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from typing import Any, Dict, Optional, Tuple

import numpy as np

FAULT_TYPES = ("none", "mean_shift", "sd_scale", "variance_scale", "drift",
               "cyclic", "spike", "mixture", "sawtooth", "quad_drift", "exp_drift",
               "ar_change", "shape_change", "meas_error", "corr_change", "sparse_shift", "sequential")
# 沿方向 d 施加的均值类故障（可用 vars / var_deltas）
MEAN_FAULTS = ("mean_shift", "drift", "cyclic", "spike", "mixture", "sawtooth", "quad_drift", "exp_drift",
               "sparse_shift", "sequential")
SCALE_FAULTS = ("sd_scale", "variance_scale")
PROCESS_FAULTS = ("ar_change", "shape_change", "corr_change")  # 改变过程本身，在 ProcessState 中实现
RANDOM_FAULTS = ("spike", "mixture", "meas_error")              # apply 需要 rng
VARS_FAULTS = MEAN_FAULTS + SCALE_FAULTS + ("meas_error", "corr_change")       # 可以指定变量
MULTIVARIATE_ONLY = ("corr_change", "sparse_shift", "sequential")
# 每种故障除 type/delta/tau/drift_period 外用到的参数（to_dict 只额外写这些，旧故障类型的输出与协议哈希保持不变）
FAULT_PARAMS = {
    "cyclic": ("period",), "spike": ("spike_prob",), "mixture": ("mix_prob",),
    "ar_change": ("phi_new",), "shape_change": ("shape_df",), "corr_change": ("corr_new",),
    "sequential": ("seq_gap",),
}
FAULT_EXTRA_FIELDS = ("period", "spike_prob", "mix_prob", "phi_new", "shape_df", "corr_new", "vars",
                      "var_deltas", "seq_gap")
NOISE_TYPES = ("normal", "t", "gamma", "lognormal")
# 报错里用的故障中文名（与界面一致，不露出内部代码）
FAULT_ZH = {"none": "无故障", "mean_shift": "均值阶跃偏移", "sd_scale": "标准差放大/减小", "variance_scale": "方差放大/减小",
            "drift": "线性漂移", "cyclic": "周期波动", "spike": "间歇性离群点", "mixture": "分层/混合",
            "sawtooth": "系统性交替（锯齿）", "quad_drift": "二次漂移（加速）", "exp_drift": "指数漂移",
            "ar_change": "自相关改变", "shape_change": "分布形状改变（厚尾）", "meas_error": "测量误差增大",
            "corr_change": "相关结构改变", "sparse_shift": "稀疏偏移（指定变量）", "sequential": "依次传播偏移"}


# 引擎接受的变量个数上限。“多图对比·带标签数据”按所选列数建过程（studio/compare.py 的 MAX_COLS 不超过它）；
# 模拟页另有更小的上限（studio/api.py 的 LIMITS["dim"]）。100 个变量时校准一张多元图单线程约几秒到一分钟，
# 内存不到 1 GB（测量见论文证据 01-TEP/放宽上限评估.md）。
MAX_DIM = 100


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
            raise ValueError("伽马分布的形状参数须大于 0")
        if self.noise == "lognormal" and not 0 < self.lognorm_sigma <= 2:
            raise ValueError("对数正态的 σ 须在 (0, 2] 之间")
        if self.burn_in < 0:
            raise ValueError("预热期长度不能为负")
        if not (isinstance(self.dim, int) and 1 <= self.dim <= MAX_DIM):
            raise ValueError(f"变量个数须为 1–{MAX_DIM} 的整数")
        if self.corr_type not in ("equi", "ar1"):
            raise ValueError("相关结构须为“等相关”或“AR(1) 型”")
        if self.shift_dir not in ("first", "all"):
            raise ValueError("偏移方向须为“只偏移第 1 个变量”或“所有变量”")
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
    period: float = 20.0                          # cyclic 的周期
    spike_prob: float = 0.05                      # spike 每步出现离群点的概率
    mix_prob: float = 0.5                         # mixture 来自偏移总体的概率
    phi_new: float = 0.5                          # ar_change 之后的 AR 系数
    shape_df: float = 3.0                         # shape_change 之后 t 分布的自由度
    corr_new: float = 0.0                         # corr_change 之后的相关系数
    vars: Optional[Tuple[int, ...]] = None        # 指定变量（0 起算）；None = 原有行为
    var_deltas: Optional[Tuple[float, ...]] = None  # 各指定变量的相对偏移大小（与 vars 等长）
    seq_gap: int = 20                             # sequential 相邻变量开始偏移的间隔

    def __post_init__(self):
        if self.type not in FAULT_TYPES:
            raise ValueError(f"不认识的故障类型「{self.type}」")
        if not (isinstance(self.tau, int) and self.tau >= 1):
            raise ValueError("τ 须为 ≥1 的整数")
        if self.type in SCALE_FAULTS and self.delta <= -1:
            raise ValueError("尺度故障要求 δ > -1")
        if self.type in ("drift", "quad_drift", "exp_drift") and self.drift_period <= 0:
            raise ValueError("漂移周期须大于 0")
        if self.type == "cyclic" and not self.period > 2:
            raise ValueError("周期须大于 2（周期 ≤ 2 时正弦项在整数时刻恒为 0）")
        if self.type == "spike" and not 0 < self.spike_prob <= 1:
            raise ValueError("离群点概率须大于 0、不超过 1")
        if self.type == "mixture" and not 0 < self.mix_prob <= 1:
            raise ValueError("混合概率须大于 0、不超过 1")
        if self.type == "ar_change" and not abs(self.phi_new) < 1:
            raise ValueError("新的自相关系数 φ 须在 −1 和 1 之间（不含端点）")
        if self.type == "shape_change" and not self.shape_df > 2:
            raise ValueError("形状参数（自由度）须大于 2 才有有限方差")
        if self.type == "corr_change" and not -1 < self.corr_new < 1:
            raise ValueError("新的相关系数须在 −1 和 1 之间（不含端点）")
        if self.type == "meas_error" and self.delta < 0:
            raise ValueError("测量误差的标准差 δ 不能为负")
        if self.type == "sequential" and not (isinstance(self.seq_gap, int) and self.seq_gap >= 1):
            raise ValueError("序列间隔须为 ≥ 1 的整数")
        # vars / var_deltas：转成元组，保持 frozen 数据类可哈希
        if self.vars is not None:
            try:
                v = tuple(int(i) for i in self.vars)
            except (TypeError, ValueError):
                raise ValueError("指定变量须为变量编号（整数）列表")
            if any(int(a) != a for a in self.vars if isinstance(a, float)):
                raise ValueError("指定变量须为整数编号")
            if not v:
                v = None
            elif min(v) < 0 or len(set(v)) != len(v):
                raise ValueError("指定变量须为不重复的变量编号")
            object.__setattr__(self, "vars", v)
        if self.vars is not None and self.type not in VARS_FAULTS:
            raise ValueError(f"“{FAULT_ZH.get(self.type, self.type)}”故障不能只作用在指定变量上")
        if self.type in ("sparse_shift", "sequential") and self.vars is None:
            raise ValueError(f"“{FAULT_ZH.get(self.type, self.type)}”故障需要指定至少一个变量")
        if self.var_deltas is not None:
            try:
                w = tuple(float(a) for a in self.var_deltas)
            except (TypeError, ValueError):
                raise ValueError("各变量的偏移大小须为数字列表")
            if self.vars is None:
                raise ValueError("给出各变量的偏移大小时，须同时指定是哪几个变量")
            if self.type not in MEAN_FAULTS:
                raise ValueError("各变量的偏移大小只用于均值类故障（阶跃、漂移、周期波动等）")
            if len(w) != len(self.vars):
                raise ValueError("各变量偏移大小的个数须与指定变量的个数相同")
            if not all(np.isfinite(w)) or not any(a != 0 for a in w):
                raise ValueError("各变量的偏移大小须为有限数字，且不能全为 0")
            object.__setattr__(self, "var_deltas", w)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FaultSpec":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})

    def to_dict(self) -> Dict[str, Any]:
        """旧故障类型（且未指定变量）时与原来完全相同；新参数只在用到时写出。FaultSpec.from_dict 可还原。"""
        d: Dict[str, Any] = {"type": self.type, "delta": self.delta, "tau": self.tau,
                             "drift_period": self.drift_period}
        for k in FAULT_PARAMS.get(self.type, ()):
            d[k] = getattr(self, k)
        if self.vars is not None:
            d["vars"] = list(self.vars)
        if self.var_deltas is not None:
            d["var_deltas"] = list(self.var_deltas)
        return d

    def label(self) -> str:
        if self.type == "none":
            return "IC"
        s = f"{self.type}(delta={self.delta:g})"
        extra = {"cyclic": f",period={self.period:g}", "spike": f",p={self.spike_prob:g}",
                 "mixture": f",p={self.mix_prob:g}", "ar_change": f",phi_new={self.phi_new:g}",
                 "shape_change": f",df={self.shape_df:g}", "corr_change": f",rho_new={self.corr_new:g}",
                 "sequential": f",gap={self.seq_gap}"}.get(self.type, "")
        if self.type in ("ar_change", "shape_change", "corr_change"):
            s = f"{self.type}(" + extra[1:] + ")"
        else:
            s += extra
        if self.vars is not None:
            s += ",vars=" + "+".join(f"x{i + 1}" for i in self.vars)
            if self.var_deltas is not None and any(w != 1 for w in self.var_deltas):
                s += "*(" + ",".join(f"{w:g}" for w in self.var_deltas) + ")"
        return s + (f",tau={self.tau}" if self.tau > 1 else "")

    def check_process(self, process: "ProcessSpec") -> None:
        """检查故障与过程是否匹配（变量下标、多元专用故障、新相关矩阵正定），不匹配时抛 ValueError。"""
        p = process.dim
        if self.type in MULTIVARIATE_ONLY and p == 1:
            raise ValueError(f"“{FAULT_ZH.get(self.type, self.type)}”故障只用于多元过程（变量个数 ≥ 2）")
        if self.vars is not None and max(self.vars) >= p:
            raise ValueError(f"指定变量须在第 1–{p} 个变量之间")
        if self.type == "corr_change" and self.vars is not None:
            if len(self.vars) != 2:
                raise ValueError("相关变化指定变量时须恰好给出两个变量（一对）")
            try:
                np.linalg.cholesky(self.new_covariance(process))
            except np.linalg.LinAlgError:
                raise ValueError("把这一对变量的相关系数改成新值后协方差矩阵不正定，请换一个新的相关系数")
        elif self.type == "corr_change":
            lo = -1.0 / (p - 1) if process.corr_type == "equi" else -1.0
            if not lo < self.corr_new < 1:
                raise ValueError(f"新的相关系数须在 {lo:g} 和 1 之间（不含端点），协方差矩阵才正定")

    def new_covariance(self, process: "ProcessSpec") -> np.ndarray:
        """corr_change 之后的协方差：指定一对变量时只改这一对，否则整体换成 corr_new。"""
        if self.vars is not None:
            S = process.covariance().copy()
            i, j = self.vars
            S[i, j] = S[j, i] = self.corr_new
            return S
        return replace(process, corr=self.corr_new).covariance()

    def direction_for(self, process: "ProcessSpec"):
        """均值类故障的偏移方向。未指定 vars 时与 ProcessSpec.shift_direction 相同（单变量为 None）；
        指定 vars 时 d 在 vars 上取 var_deltas（默认 1），并标准化使 dᵀΣ⁻¹d = 1。"""
        if self.vars is None:
            return process.shift_direction() if process.dim > 1 else None
        w_s = self.var_deltas if self.var_deltas is not None else (1.0,) * len(self.vars)
        if process.dim == 1:
            return None if w_s[0] > 0 else -1.0
        w = np.zeros(process.dim)
        w[list(self.vars)] = w_s
        return w / np.sqrt(w @ np.linalg.solve(process.covariance(), w))

    def _mask(self, x: np.ndarray) -> np.ndarray:
        """指定变量的 0/1 掩码（多元且给出 vars 时），否则为 1。"""
        if self.vars is None or x.ndim < 2:
            return 1.0
        m = np.zeros(x.shape[-1])
        m[list(self.vars)] = 1.0
        return m

    def apply(self, x: np.ndarray, t: int, direction: Optional[np.ndarray] = None,
              rng: Optional[np.random.Generator] = None) -> np.ndarray:
        """direction：多元过程的均值偏移方向（单变量时为 None），给出 vars 时应为 direction_for(process)；
        rng：spike / mixture / meas_error 需要的随机数发生器（由 ProcessState 的随机流传入）。
        过程结构类故障（ar_change / shape_change / corr_change）在 ProcessState 中实现，这里原样返回。"""
        if self.type == "none" or t < self.tau or self.type in PROCESS_FAULTS:
            return x
        if self.type in RANDOM_FAULTS and rng is None:
            raise ValueError(f"{self.type} 故障需要随机数发生器 rng")
        d = 1.0 if direction is None else direction
        k = t - self.tau + 1
        if self.type in ("mean_shift", "sparse_shift"):
            return x + self.delta * d
        if self.type in SCALE_FAULTS:
            f = (1.0 + self.delta) if self.type == "sd_scale" else np.sqrt(1.0 + self.delta)
            if self.vars is None or x.ndim < 2:
                return x * f
            m = self._mask(x)
            return x * (1.0 + (f - 1.0) * m)
        if self.type == "drift":
            return x + self.delta * k / self.drift_period * d
        if self.type == "quad_drift":
            return x + self.delta * (k / self.drift_period) ** 2 * d
        if self.type == "exp_drift":
            return x + self.delta * np.expm1(min(k / self.drift_period, 50.0)) * d
        if self.type == "cyclic":
            return x + self.delta * np.sin(2.0 * np.pi * k / self.period) * d
        if self.type == "sawtooth":
            return x + self.delta * (1.0 if (k - 1) % 2 == 0 else -1.0) * d
        if self.type == "sequential":
            if x.ndim < 2:
                return x + self.delta * d
            m = np.zeros(x.shape[-1])
            for i, v in enumerate(self.vars):
                if t >= self.tau + i * self.seq_gap:
                    m[v] = 1.0
            return x + self.delta * d * m
        n = x.shape[0]
        if self.type == "meas_error":
            return x + self.delta * rng.standard_normal(x.shape) * self._mask(x)
        if self.type == "spike":
            hit = rng.random(n) < self.spike_prob
            sign = np.where(rng.random(n) < 0.5, -1.0, 1.0)
            a = hit * sign
        else:  # mixture
            a = (rng.random(n) < self.mix_prob).astype(float)
        if x.ndim > 1:
            a = a[:, None]
        return x + self.delta * a * d


IC = FaultSpec()


class ProcessState:
    """fault（可选）：给出时，过程结构类故障（ar_change / shape_change / corr_change）在 step(t) 中 t ≥ τ 起生效，
    direction 也按 fault.direction_for 计算（指定变量时）。不给 fault 或 step() 不带 t 时与原来完全相同。"""

    def __init__(self, spec: ProcessSpec, n: int, rng: np.random.Generator, fault: Optional[FaultSpec] = None):
        self.spec = spec
        self.rng = rng
        self.p = spec.dim
        self.innov_sd = np.sqrt(1.0 - spec.phi ** 2) if spec.model == "ar1" else 1.0
        self.shape = (n,) if self.p == 1 else (n, self.p)
        self.chol = np.linalg.cholesky(spec.covariance()) if self.p > 1 else None
        self.fault = fault if fault is not None and fault.type != "none" else None
        if self.fault is not None:
            self.fault.check_process(spec)
            self.direction = self.fault.direction_for(spec)
        else:
            self.direction = spec.shift_direction() if self.p > 1 else None
        self.chol_new = None
        if self.fault is not None and self.fault.type == "corr_change":
            self.chol_new = np.linalg.cholesky(self.fault.new_covariance(spec))
        self.latent = np.zeros(self.shape)
        if spec.model == "ar1":
            for _ in range(spec.burn_in):
                self.latent = spec.phi * self.latent + self.innov_sd * self._noise(n)

    def _univariate(self, shape, df: Optional[float] = None) -> np.ndarray:
        sp = self.spec
        if df is not None:  # shape_change：标准化 t 分布
            return self.rng.standard_t(df, shape) * np.sqrt((df - 2.0) / df)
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

    def _noise(self, m: int, df: Optional[float] = None, chol: Optional[np.ndarray] = None) -> np.ndarray:
        """df：给出时改用标准化 t 噪声（shape_change）；chol：给出时改用该协方差因子（corr_change）。"""
        if self.p == 1:
            return self._univariate(m, df)
        sp = self.spec
        chol = self.chol if chol is None else chol
        tdf = df if df is not None else (sp.df if sp.noise == "t" else None)
        if tdf is not None:  # 多元 t：整行共用一个卡方因子
            z = self.rng.standard_normal((m, self.p))
            w = self.rng.chisquare(tdf, (m, 1))
            u = z / np.sqrt(w / tdf) * np.sqrt((tdf - 2.0) / tdf)
        else:
            u = self._univariate((m, self.p))
        return u @ chol.T

    def step(self, t: Optional[int] = None) -> np.ndarray:
        """t：当前时刻（1 起算）；只有给出 t 且 t ≥ τ 时才施加过程结构类故障。"""
        f = self.fault
        on = f is not None and t is not None and t >= f.tau and f.type in PROCESS_FAULTS
        m = self.latent.shape[0]
        if on and f.type == "shape_change":
            e = self._noise(m, df=f.shape_df)
        elif on and f.type == "corr_change":
            e = self._noise(m, chol=self.chol_new)
        else:
            e = self._noise(m)
        if on and f.type == "ar_change":  # iid 过程的上一时刻值存在 latent 中，视为原 φ = 0
            self.latent = f.phi_new * self.latent + np.sqrt(1.0 - f.phi_new ** 2) * e
            return self.latent
        if self.spec.model == "iid":
            if f is not None and f.type == "ar_change":
                self.latent = e
            return e
        self.latent = self.spec.phi * self.latent + self.innov_sd * e
        return self.latent

    def keep(self, mask: np.ndarray) -> None:
        self.latent = self.latent[mask]
