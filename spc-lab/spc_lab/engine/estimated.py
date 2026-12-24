"""第一阶段估计参数下的控制图性能：条件 ARL 的分布（AARL、SDARL、分位数、未达标概率）。

为什么需要
    "参数已知"的 ARL 假设在控均值 μ 和标准差 σ（多元时协方差 Σ）是真值。实际中它们由第一阶段样本估计，
    不同的第一阶段样本给出不同的控制限，于是第二阶段的在控 ARL 本身是一个随机变量——条件 ARL（CARL）。
    Quesenberry (1993, JQT 25:237)、Jensen, Jones-Farmer, Champ & Woodall (2006, JQT 38:349，综述)
    指出：只看 CARL 的均值 AARL 不够，还要看它在第一阶段样本之间的波动 SDARL（Zhang, Megahed & Woodall 2014,
    QREI 30:261 等）以及"CARL 低于目标的概率"（Albers & Kallenberg 2004；Saleh, Mahmoud, Keefe & Woodall 2015,
    JQT 47:321；Jardim, Chakraborti & Epprecht 2020, JQT 52:22）。

做法（每次重复 r = 1..B）
    1. 从在控过程抽一份第一阶段样本：m 个子组、每组 n 个观测（n = 1 为个体值）。各控制图用同一份样本（公平）。
    2. 估计 μ̂、σ̂（或 μ̂、Σ̂；机器学习图在这份样本上训练）。
    3. 按所选方法定控制限 h，第二阶段监控子组均值 x̄_t，标准化为 y_t = (x̄_t − μ̂)·√n / σ̂（多元：L̂⁻¹(x̄_t − μ̂)·√n）。
    4. 求这一份估计下的条件 ARL：
       - 精确途径（独立同分布、单变量、Shewhart / EWMA 稳态限 / CUSUM）：
         y = b·z + a，b = σ/σ̂，a = (μ + δσ − μ̂)√n/σ̂，z 为标准化噪声；
         Shewhart 用闭式 1/P(|y| > h)，EWMA、CUSUM 用 Brook–Evans 马尔可夫链（Jones, Champ & Rigdon 2001,
         Technometrics 43:156；Jones, Champ & Rigdon 2004, JQT 36:95）。没有内层蒙特卡洛误差。
       - 模拟途径（其余情形：多元 T²/MEWMA/MCUSUM/MC1、控制图库中的其他图、AR(1)、子组 + 非正态等）：
         每份估计下再模拟 K 条第二阶段路径，CARL 估计值带有内层误差；SDARL 按
         Var(CARL) ≈ Var(CARL̂) − mean(Var 内层/K) 扣除内层噪声，分位数也按同一比例向均值收缩（近似）。
       - 逐份循环（PCA 图、机器学习图）：这类图不是"先白化再算"的，每份估计单独建图。
    偏移 δ 以单个观测的 σ 为单位（子组均值偏移 δ·√n 个 σ_x̄），多元时为马氏距离。失控评价从第 1 个点起（零状态）。

控制限的确定方法 limits
    known     代入法：用"参数已知"时校准好的 h（教科书做法，常见的 3σ 即属此类）
    aarl      无条件调整：找 h 使 AARL = 目标（平均意义上达标，但个别第一阶段样本仍可能很差）
    gicp      保证在控性能（Guaranteed In-Control Performance）：找 h 使 P(CARL ≥ (1−ε)·目标) = 1 − p
              （Albers & Kallenberg 2004；Saleh et al. 2015；Jardim et al. 2020）
    bootstrap Gandy & Kvaløy (2013, Scand. J. Statist. 40:647) 的自助法调整：对每份第一阶段样本做参数自助，
              把估计当作真值，求使 CARL* = (1−ε)·目标的 h*，取 h* 的 1 − p 分位数。只对 Shewhart 图实现
              （闭式 CARL，可向量化）；EWMA / CUSUM 每份样本要上千次马尔可夫链求根，计算量太大，未实现，
              请用 gicp（在参数抽样分布已知的模拟研究中，两者针对同一目标）。

第一阶段样本量建议 phase1_size：找最小的 m，使 SDARL/目标 ≤ c（Zhang et al. 2014 的准则）
或 P(CARL ≥ (1−ε)·目标) ≥ 1 − p（Saleh et al. 2015）。

只依赖 numpy；标准正态分布函数用 Numerical Recipes 的 erfc 切比雪夫近似（相对误差 < 1.2e-7），
做法与公式均为本项目自行实现。
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import jobctl
from .charts import ChartSpec, ChartState
from .process import FaultSpec, ProcessSpec, ProcessState
from .simulate import check_stat, make_rng

PH1_PURPOSE = 41      # 第一阶段样本
PH2_PURPOSE = 42      # 第二阶段路径（模拟途径）
BOOT_PURPOSE = 43     # 自助法
CAL_PURPOSE = 44      # 模拟途径下"参数已知"控制限的校准
LIMIT_METHODS = ("known", "aarl", "gicp", "bootstrap")
SIGMA_EST = ("sd", "mr", "sbar", "rbar", "pooled")
# reps × inner：模拟途径求 CARL 的分布（SDARL、分位数）用的第一阶段样本份数 × 每份的第二阶段路径数；
# paths：模拟途径求控制限、算 AARL₀ 用的路径数（每条路径用自己的一份第一阶段样本）；
# loop：逐份建图的图求 AARL 调整限用的（份数, 每份路径数）。精确途径不分档，见 _exact_reps。
PRECISION = {"fast": {"reps": 200, "inner": 40, "ml_reps": 15, "boot": 200, "paths": 4000, "loop": (200, 8)},
             "std": {"reps": 500, "inner": 80, "ml_reps": 30, "boot": 300, "paths": 20000, "loop": (1000, 8)},
             "fine": {"reps": 2000, "inner": 150, "ml_reps": 60, "boot": 500, "paths": 60000, "loop": (3000, 8)}}
EXACT_STATES = 121    # 估计参数模式下马尔可夫链的状态数（每份估计都要解一次，取得比单次计算略小）
WHITEN_LIB = ("hotelling_t2", "mewma", "mcusum", "mc1")   # 统计量只依赖白化后的数据


# ====================================================================== 正态分布与常数
# 特殊函数与控制图常数统一放在 stats/special.py、stats/constants.py（这里沿用旧名字）
from ..stats.constants import c4, d2  # noqa: E402,F401
from ..stats.special import erfc_nr as _erfc, norm_cdf_nr as norm_cdf, norm_sf_nr as norm_sf  # noqa: E402,F401


# ====================================================================== 设置
def parse_settings(d: Dict[str, Any], dim: int) -> Dict[str, Any]:
    """第一阶段设置（已在接口层做过类型检查）。"""
    m = int(d.get("m", 50))
    n = int(d.get("n", 1))
    if not 2 <= m <= 20000:
        raise ValueError("第一阶段子组数（或个体观测数）m 须在 2–20000 之间")
    if not 1 <= n <= 25:
        raise ValueError("子组大小 n 须在 1–25 之间")
    if m * n > 50000:
        raise ValueError("第一阶段观测总数（子组数 × 子组大小）不能超过 50000")
    est = d.get("sigma_est") or ("mr" if n == 1 else "sbar")
    if est not in SIGMA_EST:
        raise ValueError("σ 估计方法须为 sd、mr、sbar、rbar 或 pooled")
    if n == 1 and est not in ("sd", "mr"):
        raise ValueError("个体值（n = 1）的 σ 只能用样本标准差 sd 或平均移动极差 mr 估计")
    if n > 1 and est not in ("sbar", "rbar", "pooled"):
        raise ValueError("子组（n > 1）的 σ 用 sbar（S̄/c4）、rbar（R̄/d2）或 pooled（合并标准差）估计")
    if dim > 1 and m * n <= dim + 1:
        raise ValueError(f"{dim} 维过程的第一阶段至少需要 {dim + 2} 个观测，才能估计协方差矩阵")
    limits = d.get("limits", "known")
    if limits not in LIMIT_METHODS:
        raise ValueError("控制限方法须为 known、aarl、gicp 或 bootstrap")
    eps = float(d.get("eps", 0.1))
    p = float(d.get("p", 0.1))
    if not 0 <= eps < 1 or not 0 < p < 0.5:
        raise ValueError("ε 须在 [0, 1) 之间，p 须在 (0, 0.5) 之间")
    return {"m": m, "n": n, "sigma_est": est, "limits": limits, "eps": eps, "p": p}


# ====================================================================== 第一阶段
def phase1_sample(process: ProcessSpec, m: int, n: int, B: int, rng: np.random.Generator) -> np.ndarray:
    """B 份第一阶段样本，形状 (B, m, n) 或 (B, m, n, p)。AR(1) 过程按时间顺序连续抽取（已预热）。"""
    ps = ProcessState(process, B, rng)
    xs = np.stack([ps.step() for _ in range(m * n)], axis=1)
    return xs.reshape((B, m, n) + xs.shape[2:])


def estimate_univariate(x: np.ndarray, est: str) -> Tuple[np.ndarray, np.ndarray]:
    """x 形状 (B, m, n)。返回 μ̂、σ̂（均为 (B,)）。σ̂ 均做无偏常数校正（c4 或 d2）。"""
    B, m, n = x.shape
    mu = x.mean(axis=(1, 2))
    if est == "sd":
        sd = x.reshape(B, m * n).std(axis=1, ddof=1) / c4(m * n)
    elif est == "mr":
        flat = x.reshape(B, m * n)
        sd = np.mean(np.abs(np.diff(flat, axis=1)), axis=1) / d2(2)
    elif est == "sbar":
        sd = x.std(axis=2, ddof=1).mean(axis=1) / c4(n)
    elif est == "rbar":
        sd = (x.max(axis=2) - x.min(axis=2)).mean(axis=1) / d2(n)
    else:  # pooled
        sd = np.sqrt(x.var(axis=2, ddof=1).mean(axis=1)) / c4(m * (n - 1) + 1)
    return mu, np.maximum(sd, 1e-12)


def estimate_multivariate(x: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """x 形状 (B, m, n, p)。n = 1 用样本协方差；n > 1 用各子组协方差的平均（合并组内协方差）。"""
    B, m, n, p = x.shape
    mu = x.mean(axis=(1, 2))
    if n == 1:
        d = x[:, :, 0, :] - mu[:, None, :]
        cov = np.einsum("bmi,bmj->bij", d, d) / (m - 1)
    else:
        d = x - x.mean(axis=2, keepdims=True)
        cov = np.einsum("bmki,bmkj->bij", d, d) / (m * (n - 1))
    return mu, cov


# ====================================================================== 途径判定
def _kind(chart: ChartSpec) -> Tuple[str, Dict[str, Any]]:
    """把控制图归为 shewhart / ewma / cusum（内置或控制图库中的同名图）或其他。"""
    if chart.type in ("shewhart", "ewma", "cusum"):
        return chart.type, {"lam": chart.lam, "limits": chart.limits, "k": chart.k, "headstart": chart.headstart}
    if chart.type == "library" and chart.method in ("shewhart", "ewma", "cusum"):
        ch = chart.library_chart()
        return chart.method, {"lam": ch.params.get("lam", 0.1), "limits": ch.params.get("limits", "steady"),
                              "k": ch.params.get("k", 0.5), "headstart": ch.params.get("headstart", 0.0)}
    return "other", {}


def route_for(process: ProcessSpec, chart: ChartSpec, n: int) -> Tuple[str, str]:
    """返回 (途径, 说明)。途径：exact / stack / loop / unsupported。"""
    if chart.type == "plugin":
        return "unsupported", "插件方法暂不支持估计参数模式"
    if chart.residual:
        return "unsupported", "残差图还需要估计自相关系数 φ，估计参数模式暂不支持；请在“参数已知”模式下比较"
    kind, prm = _kind(chart)
    family = chart.library_chart().family if chart.type == "library" else "univariate"
    if family == "ml":
        if n > 1:
            return "unsupported", "机器学习控制图按个体观测训练和监控，估计参数模式下请把子组大小设为 1"
        return "loop", "机器学习图：每份第一阶段样本单独训练（训练样本量 = m，参数 n_train 不再使用）"
    if family == "multivariate":
        if chart.method in WHITEN_LIB:
            return "stack", "模拟途径：用 μ̂、Σ̂ 白化后的数据，每份估计模拟若干条第二阶段路径"
        return "loop", "逐份建图：每份估计单独建图（例如主成分方向随 Σ̂ 改变）"
    if (kind in ("shewhart", "ewma", "cusum") and process.model == "iid" and process.dim == 1
            and not (kind == "ewma" and prm["limits"] != "steady") and not (kind == "cusum" and prm["headstart"] > 0)
            and (process.noise == "normal" or n == 1)):
        return "exact", "精确途径：每份估计的条件 ARL 由" + ("闭式解" if kind == "shewhart" else "马尔可夫链") + "求出，没有内层模拟误差"
    return "stack", "模拟途径：每份估计模拟若干条第二阶段路径，SDARL 已扣除内层模拟噪声"


# ====================================================================== 精确途径
def _obs_cdf(process: ProcessSpec):
    """标准化噪声 z 的分布函数（正态用快速近似）。"""
    if process.noise == "normal":
        return norm_cdf
    from .calibrate import noise_cdf
    return noise_cdf(process)


def _shewhart_p(F, h: float, a: np.ndarray, b: np.ndarray, normal: bool) -> np.ndarray:
    if normal:
        return norm_sf((h - a) / b) + norm_cdf((-h - a) / b)
    return 1.0 - F((h - a) / b) + F((-h - a) / b)


def _ewma_carl(F, lam: float, h: float, a: np.ndarray, b: np.ndarray, states: int) -> np.ndarray:
    n = states if states % 2 == 1 else states + 1
    ucl = h * math.sqrt(lam / (2.0 - lam))
    w = 2.0 * ucl / n
    edges = -ucl + w * np.arange(n + 1)
    c = edges[:-1] + w / 2.0
    base = (edges[None, :] - (1.0 - lam) * c[:, None]) / lam          # (n, n+1)
    out = np.empty(a.size)
    eye = np.eye(n)
    for s in range(0, a.size, 64):
        jobctl.check()
        aa, bb = a[s:s + 64, None, None], b[s:s + 64, None, None]
        gb = F((base[None] - aa) / bb)
        q = np.diff(gb, axis=2)
        out[s:s + 64] = _absorb_batch(q, n // 2)
    return out


def _absorb_batch(q: np.ndarray, start: int) -> np.ndarray:
    """批量吸收时间期望（与 calibrate._absorb_arl 同一口径）：某一份估计下永远离不开继续区间
    （有界噪声、该侧不可达）时记为 ∞，不让整批 np.linalg.solve 因一个奇异矩阵失败。"""
    rows, n = q.shape[0], q.shape[1]
    out = np.full(rows, np.inf)
    ok = np.any(q.sum(axis=2) < 1.0 - 1e-14, axis=1)
    if ok.any():
        m = -(q if ok.all() else q[ok])
        i = np.arange(n)
        m[:, i, i] += 1.0                                  # I − Q
        try:
            arl = np.linalg.solve(m, np.ones((m.shape[0], n, 1)))[:, start, 0]
        except np.linalg.LinAlgError:
            arl = np.array([_absorb_one(qq, start) for qq in q[ok]])
        out[ok] = np.where(np.isfinite(arl) & (arl > 0), arl, np.inf)
    return out


def _absorb_one(q: np.ndarray, start: int) -> float:
    try:
        return float(np.linalg.solve(np.eye(q.shape[0]) - q, np.ones(q.shape[0]))[start])
    except np.linalg.LinAlgError:
        return math.inf


def _cusum_one(G, k: float, h: float, n: int, rows: int) -> np.ndarray:
    """批量上侧 CUSUM（Brook–Evans，与 calibrate._cusum_one_sided 相同的离散化）。G 返回 (rows, 2n)。"""
    w = 2.0 * h / (2 * n - 1)
    mm = np.arange(-n, n)
    v = G((mm + 0.5) * w + k)                                         # (rows, 2n)
    i = np.arange(n)[:, None]
    j = np.arange(n)[None, :]
    up = v[:, j - i + n]
    lo = np.where(j == 0, 0.0, v[:, np.maximum(j - i - 1 + n, 0)])
    q = up - lo
    return _absorb_batch(q, 0)


def _cusum_carl(F, k: float, h: float, a: np.ndarray, b: np.ndarray, states: int) -> np.ndarray:
    n = max(20, states)
    out = np.empty(a.size)
    for s in range(0, a.size, 64):
        jobctl.check()
        aa, bb = a[s:s + 64, None], b[s:s + 64, None]
        up = _cusum_one(lambda x: F((x - aa) / bb), k, h, n, aa.shape[0])
        dn = _cusum_one(lambda x: 1.0 - F((-x - aa) / bb), k, h, n, aa.shape[0])
        with np.errstate(divide="ignore"):
            out[s:s + 64] = 1.0 / (1.0 / up + 1.0 / dn)       # 一侧不可达：该侧 1/ARL = 0；两侧都不可达：∞
    return out


def carl_exact(process: ProcessSpec, chart: ChartSpec, h, a: np.ndarray, b: np.ndarray,
               states: int = EXACT_STATES) -> np.ndarray:
    """y = b·z + a 时（z 为标准化噪声）的条件 ARL，对每个 (a, b) 一个值。h 可为标量或与 a 等长的数组。"""
    kind, prm = _kind(chart)
    F = _obs_cdf(process)
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if kind == "shewhart":
        p = _shewhart_p(F, np.asarray(h, dtype=float), a, b, process.noise == "normal")
        return 1.0 / np.maximum(p, 1e-300)
    hs = np.broadcast_to(np.asarray(h, dtype=float), a.shape)
    if np.all(hs == hs.flat[0]):
        hh = float(hs.flat[0])
        return (_ewma_carl(F, prm["lam"], hh, a, b, states) if kind == "ewma"
                else _cusum_carl(F, prm["k"], hh, a, b, states))
    out = np.empty(a.size)
    for i in range(a.size):
        fn = _ewma_carl if kind == "ewma" else _cusum_carl
        out[i] = fn(F, prm["lam"] if kind == "ewma" else prm["k"], float(hs[i]), a[i:i + 1], b[i:i + 1], states)[0]
    return out


def _solve_increasing(f: Callable[[float], float], target: float, h0: float) -> float:
    from .calibrate import _solve_h
    return _solve_h(f, target, h0)[0]


def known_h_exact(process: ProcessSpec, chart: ChartSpec, target: float, states: int = EXACT_STATES) -> float:
    """参数已知时（a = 0，b = 1）使 ARL₀ = target 的 h，与估计模式使用同一离散化。"""
    one = np.ones(1)
    return _solve_increasing(lambda h: float(carl_exact(process, chart, h, 0 * one, one, states)[0]), target,
                             chart.initial_h_hi(process))


# ====================================================================== 模拟途径（堆叠）
class _Stack:
    """把 B 份估计 × K 条路径堆在一起向量化推进。每条路径用自己那份 μ̂、σ̂（或 μ̂、L̂⁻¹）标准化。"""

    def __init__(self, process: ProcessSpec, chart: ChartSpec, rep: np.ndarray, n: int, fault: FaultSpec,
                 rng: np.random.Generator, mu: np.ndarray, scale: np.ndarray):
        self.n, self.fault = n, fault
        N = rep.size
        self.ps = ProcessState(process, N, rng, fault if fault.type != "none" else None)
        self.mv = process.dim > 1
        proc_std = ProcessSpec(dim=process.dim) if self.mv else ProcessSpec()
        self.cs = ChartState(chart, N, proc_std)
        self.mu = mu[rep]
        self.scale = scale[rep]          # 单变量：√n/σ̂；多元：√n·L̂⁻¹（形状 (N, p, p)）

    def step(self, t: int) -> np.ndarray:
        acc = 0.0
        for _ in range(self.n):
            acc = acc + self.fault.apply(self.ps.step(t), t, self.ps.direction, self.ps.rng)
        d = acc / self.n - self.mu
        y = np.einsum("nq,npq->np", d, self.scale) if self.mv else d * self.scale
        return self.cs.update(y, t)

    def keep(self, mask: np.ndarray) -> None:
        self.ps.keep(mask)
        self.cs.keep(mask)
        self.mu, self.scale = self.mu[mask], self.scale[mask]


class _PcaBatch:
    """PCA 图的向量化版本：每条路径用自己那份 (μ̂, Σ̂) 建的主成分图，与 charts/multivariate.PCAChart 逐份建图同一公式
    （保留主成分数 a 已由 _fix_components 固定）。逐份循环每步要调用几千次小数组运算，慢几十倍。"""

    def __init__(self, process, chart, rep, n, fault, rng, mu, cov):
        from ..stats.special import chi2_logsf
        lib = chart.library_chart()
        p = process.dim
        self.stat, self.n, self.fault, self.rt = lib.params["stat"], n, fault, math.sqrt(n)
        self.ps = ProcessState(process, rep.size, rng, fault if fault.type != "none" else None)
        a = int(lib.params["n_components"])
        if self.stat != "t2" and a >= p:
            a = p - 1
        a = max(1, min(a, p))
        sd = np.sqrt(np.einsum("rii->ri", cov)) if lib.params["use_corr"] else np.ones((cov.shape[0], p))
        vals, vecs = np.linalg.eigh(cov / (sd[:, :, None] * sd[:, None, :]))
        vals, vecs = np.maximum(vals[:, ::-1], 1e-12), vecs[:, :, ::-1]
        self.a, self.rep, self.mu = a, rep, mu
        self.proj = vecs / sd[:, :, None]          # 标准化后投影到全部特征方向
        self.eig = vals[:, :a]
        t1, t2 = vals[:, a:].sum(axis=1), (vals[:, a:] ** 2).sum(axis=1)
        if self.stat == "max":
            self.g, self.df = t2 / t1, t1 ** 2 / t2
            self.tab_a = self._table(chi2_logsf, np.array([float(a)]))
            lo, hi = float(self.df.min()), float(self.df.max())
            self.dfs = np.linspace(lo, hi, 24) if hi - lo > 1e-9 else np.array([lo])
            self.tab = self._table(chi2_logsf, self.dfs)

    XMAX, NX = 200.0, 1200                          # 尾概率表：x 按平方根尺度等距

    def _table(self, logsf, dfs):
        x = (np.linspace(0.0, math.sqrt(self.XMAX), self.NX)) ** 2
        return np.stack([-np.asarray(logsf(x, float(d))) for d in dfs])

    def _tail(self, tab, x, df=None, dfs=None):
        """−ln P(χ²_df > x)：查表线性插值（表很密，误差 < 1e-3）；自由度方向二次插值；超出表的用最后一段外推。"""
        u = np.sqrt(np.maximum(x, 0.0)) * ((self.NX - 1) / math.sqrt(self.XMAX))
        i = np.minimum(u.astype(np.int64), self.NX - 2)
        f = u - i
        if dfs is None or dfs.size < 3:
            return tab[0][i] * (1 - f) + tab[0][i + 1] * f
        step = dfs[1] - dfs[0]
        q = (df - dfs[0]) / step
        j = np.clip(np.round(q).astype(np.int64), 1, dfs.size - 2)
        e = q - j
        out = 0.0
        for dj, w in ((-1, 0.5 * e * (e - 1)), (0, 1 - e * e), (1, 0.5 * e * (e + 1))):
            out = out + w * (tab[j + dj, i] * (1 - f) + tab[j + dj, i + 1] * f)
        return out

    def step(self, t):
        acc = 0.0
        for _ in range(self.n):
            acc = acc + self.fault.apply(self.ps.step(t), t, self.ps.direction, self.ps.rng)
        r = self.rep
        z = np.einsum("np,npq->nq", (acc / self.n - self.mu[r]) * self.rt, self.proj[r]) ** 2
        t2 = np.sum(z[:, :self.a] / self.eig[r], axis=1)
        if self.stat == "t2":
            return t2
        spe = np.sum(z[:, self.a:], axis=1)
        if self.stat == "spe":
            return spe
        return np.maximum(self._tail(self.tab_a, t2), self._tail(self.tab, spe / self.g[r], self.df[r], self.dfs))

    def keep(self, mask):
        self.ps.keep(mask)
        self.rep = self.rep[mask]


def _run(obj, N: int, h: float, horizon: int) -> Tuple[np.ndarray, np.ndarray]:
    idx = np.arange(N)
    rl = np.full(N, horizon, dtype=np.int64)
    ev = np.zeros(N, dtype=bool)
    for t in range(1, horizon + 1):
        if not t & 63:
            jobctl.check()                 # 后台任务被取消时尽快停下（没有当前任务时什么都不做）
        s = obj.step(t)
        check_stat(s, "控制图", t)
        alarm = s > h
        if alarm.any():
            rl[idx[alarm]] = t
            ev[idx[alarm]] = True
            keep = ~alarm
            idx = idx[keep]
            obj.keep(keep)
            if idx.size == 0:
                break
    return rl, ev


def _records(obj, N: int, horizon: int, h_stop: float):
    """运行最大值记录（同 simulate.simulate_records），返回 RL(h) 的计算函数。"""
    idx = np.arange(N)
    runmax = np.full(N, -np.inf)
    reps, times, vals = [], [], []
    for t in range(1, horizon + 1):
        if not t & 63:
            jobctl.check()
        s = obj.step(t)
        check_stat(s, "控制图", t)
        better = s > runmax
        if better.any():
            reps.append(idx[better])
            times.append(np.full(int(better.sum()), t, dtype=np.int64))
            vals.append(s[better])
            runmax[better] = s[better]
        done = runmax > h_stop
        if done.any():
            keep = ~done
            idx, runmax = idx[keep], runmax[keep]
            obj.keep(keep)
            if idx.size == 0:
                break
    R = np.concatenate(reps) if reps else np.zeros(0, np.int64)
    T = np.concatenate(times) if times else np.zeros(0, np.int64)
    V = np.concatenate(vals) if vals else np.zeros(0)

    def rl_at(h: float) -> np.ndarray:
        msk = V > h
        r_, first = np.unique(R[msk], return_index=True)
        rl = np.full(N, horizon, dtype=np.int64)
        rl[r_] = T[msk][first]
        return rl
    return rl_at


def _per_rep(rl: np.ndarray, rep: np.ndarray, B: int, K: int) -> Tuple[np.ndarray, np.ndarray]:
    """每份估计的条件 ARL 估计值及其内层方差（Var/K）。"""
    s1 = np.bincount(rep, weights=rl, minlength=B)
    s2 = np.bincount(rep, weights=rl.astype(float) ** 2, minlength=B)
    mean = s1 / K
    var = np.maximum(s2 / K - mean ** 2, 0.0) * K / max(K - 1, 1)
    return mean, var / K


def _per_rep_ced(rl: np.ndarray, rep: np.ndarray, B: int, tau: int) -> Tuple[np.ndarray, np.ndarray]:
    """每份估计的条件 CED = E[T − tau | T > tau] 及其内层方差；tau 之前全部报警的那份估计不计入。"""
    m = rl > tau
    d = (rl[m] - tau).astype(float)
    cnt = np.bincount(rep[m], minlength=B).astype(float)
    s1 = np.bincount(rep[m], weights=d, minlength=B)
    s2 = np.bincount(rep[m], weights=d ** 2, minlength=B)
    ok = cnt > 0
    mean = np.where(ok, s1 / np.maximum(cnt, 1), np.nan)
    var = np.where(cnt > 1, np.maximum(s2 / np.maximum(cnt, 1) - mean ** 2, 0) * cnt / np.maximum(cnt - 1, 1), 0.0)
    return mean[ok], (var / np.maximum(cnt, 1))[ok]


# ====================================================================== 汇总
def summarize_carl(carl: np.ndarray, target: float, eps: float, noise_var: Optional[np.ndarray] = None,
                   censored: float = 0.0) -> Dict[str, Any]:
    """CARL 分布的汇总。noise_var 给出时（模拟途径）按方差分解扣除内层噪声。"""
    carl = np.asarray(carl, dtype=float)
    B = carl.size
    m = float(carl.mean())
    sd_obs = float(carl.std(ddof=1)) if B > 1 else 0.0
    noise = float(np.mean(noise_var)) if noise_var is not None else 0.0
    sd = math.sqrt(max(sd_obs ** 2 - noise, 0.0))
    vals = carl
    if noise_var is not None and sd_obs > 0:
        vals = m + (carl - m) * (sd / sd_obs)      # 向均值收缩，近似扣除内层噪声
    thr = (1.0 - eps) * target
    p_below = float(np.mean(vals < thr))
    q = np.quantile(vals, [0.1, 0.5, 0.9])
    out = {"aarl": m, "aarl_se": sd_obs / math.sqrt(B) if B > 1 else None, "sdarl": sd,
           "q10": float(q[0]), "q50": float(q[1]), "q90": float(q[2]),
           "p_below": p_below, "p_below_se": math.sqrt(max(p_below * (1 - p_below), 1e-12) / B),
           "threshold": thr, "n_reps": B, "sdarl_ratio": sd / target if target else None,
           "max": float(vals.max()), "min": float(vals.min()),
           "top_share": float(carl.max() / carl.sum()) if m > 0 and noise_var is None else None}
    if noise_var is not None:
        out["inner_noise_sd"] = math.sqrt(noise)
        out["approx"] = True
    if censored:
        out["censored"] = censored
    return out


# ====================================================================== 主流程
def _shift_shift(fault_type: str, delta: float) -> float:
    return delta if fault_type == "mean_shift" else 0.0


def _ab(mu: np.ndarray, sd: np.ndarray, n: int, delta: float) -> Tuple[np.ndarray, np.ndarray]:
    """真值 μ = 0、σ = 1；第二阶段均值偏移 δσ 时 y = b·z + a。"""
    return (delta - mu) * math.sqrt(n) / sd, 1.0 / sd


def _quantile_solve(fn: Callable[[float], np.ndarray], q: float, goal: float, h0: float) -> float:
    """找 h 使 fn(h)（每份估计一个 CARL）的 q 分位数 = goal。"""
    return _solve_increasing(lambda h: float(np.quantile(fn(h), q)), goal, h0)


def _bootstrap_h(process: ProcessSpec, est: str, m: int, n: int, B: int, n_boot: int, goal: float, p: float,
                 rng: np.random.Generator, h0: float) -> np.ndarray:
    """Gandy & Kvaløy (2013) 参数自助：对每份估计抽 n_boot 份自助第一阶段样本，把原估计当作真值，
    求使 CARL* = goal 的 h*_b，取 h* 的 1 − p 分位数。估计量对位置、尺度等变，故自助样本可在
    标准化尺度上生成：μ* = μ̂ + σ̂·μ_e、σ* = σ̂·σ_e，于是 a* = −μ_e·√n/σ_e，b* = 1/σ_e。"""
    proc_iid = ProcessSpec(noise=process.noise, df=process.df, gamma_shape=process.gamma_shape,
                           lognorm_sigma=process.lognorm_sigma)
    F = _obs_cdf(process)
    normal = process.noise == "normal"
    out = np.empty(B)
    p_goal = 1.0 / goal
    for r in range(B):
        jobctl.check()
        jobctl.report(r / B)
        e = phase1_sample(proc_iid, m, n, n_boot, rng)
        mu_e, sd_e = estimate_univariate(e, est)
        a, b = -mu_e * math.sqrt(n) / sd_e, 1.0 / sd_e
        lo, hi = np.full(n_boot, 1e-6), np.full(n_boot, max(h0, 1.0))
        for _ in range(60):                                   # 先放大上界
            bad = _shewhart_p(F, hi, a, b, normal) > p_goal
            if not bad.any():
                break
            hi = np.where(bad, hi * 1.5, hi)
        for _ in range(60):                                   # 向量化二分：P(|y| > h) = 1/goal
            mid = 0.5 * (lo + hi)
            big = _shewhart_p(F, mid, a, b, normal) > p_goal
            lo, hi = np.where(big, mid, lo), np.where(big, hi, mid)
        out[r] = float(np.quantile(hi, 1.0 - p))
    return out


def evaluate(process: ProcessSpec, charts: Sequence[ChartSpec], deltas: Sequence[float], target: float,
             settings: Dict[str, Any], seed: int, precision: str = "fast", fault_type: str = "mean_shift",
             fault_extra: Optional[Dict[str, Any]] = None, known_h: Optional[Sequence[Optional[float]]] = None,
             labels: Optional[Sequence[str]] = None, tau: int = 0) -> Dict[str, Any]:
    """估计参数模式的主入口。known_h：已在"参数已知"模式下算好的控制限（可选，按图给出；None 则在这里算）。
    tau = 0：故障从第 1 个观测起（零态），失控结果是 ARL₁；tau > 0：前 tau 个观测在控，失控结果是
    CED = E[T − tau | T > tau]（tau 之前就报警的路径不计入）。
    表里的在控结果一律来自与求控制限无关的另一批第一阶段样本（ic_independent），调整限另附 validation。"""
    tau = int(tau)
    if tau < 0:
        raise ValueError("tau 不能为负")
    t0 = time.time()
    pre = dict(PRECISION[precision])
    for k in ("reps", "inner", "ml_reps", "boot", "paths", "exact_reps"):
        if settings.get(k):
            pre[k] = int(settings[k])
    m, n, est = settings["m"], settings["n"], settings["sigma_est"]
    limits, eps, p = settings["limits"], settings["eps"], settings["p"]
    B, K = pre["reps"], pre["inner"]
    horizon = int(max(30 * target, 3000))
    P1 = phase1_sample(process, m, n, B, make_rng(seed, PH1_PURPOSE))     # GICP 调整限、机器学习图训练用；所有控制图共用
    mv = process.dim > 1
    if mv:
        mu_hat, cov_hat = estimate_multivariate(P1)
        try:
            L = np.linalg.cholesky(cov_hat)
        except np.linalg.LinAlgError:
            raise ValueError("有的第一阶段样本协方差矩阵不正定：请增大第一阶段样本量 m")
        W = np.linalg.inv(L) * math.sqrt(n)
        sd_hat = None
    else:
        mu_hat, sd_hat = estimate_univariate(P1, est)
        cov_hat = W = None
    extra = dict(fault_extra or {})
    results, failed = [], []
    nch = max(1, len(charts))
    for ci, chart in enumerate(charts):
        name = labels[ci] if labels else chart.label()
        jobctl.check()
        jobctl.report(ci / nch, f"第 {ci + 1}/{nch} 张图：{name}")
        route, why = route_for(process, chart, n)
        if route == "unsupported":
            failed.append({"name": name, "error": why, "route": route})
            continue
        only_mean = tau == 0 and (fault_type == "mean_shift" or all(d == 0 for d in deltas))
        lim, exact_ic = limits, route == "exact"
        if exact_ic and not only_mean:
            route, why = "stack", ("在控结果与控制限用精确途径；失控结果用模拟途径（精确途径只支持从第 1 点起的均值阶跃偏移）："
                                   "每份估计模拟若干条第二阶段路径")
        notes = [why]
        if lim == "bootstrap" and _kind(chart)[0] != "shewhart":
            notes.append("自助法调整限只对 Shewhart 图实现（EWMA/CUSUM 每份样本要上千次马尔可夫链求根），这里改用 GICP 调整限，两者针对同一目标")
            lim = "gicp"
        try:
            with jobctl.scope(ci / nch, (ci + 1) / nch):
                if exact_ic:
                    span = (0.0, 1.0) if route == "exact" else (0.0, 0.3)
                    with jobctl.scope(*span):
                        res = _eval_exact(process, chart, deltas if route == "exact" else [], target, n, lim, eps, p, est, m,
                                          pre, seed, ci, notes)
                    if route == "stack":
                        if lim == "bootstrap":
                            raise ValueError("自助法调整限每份样本的控制限不同，只支持从第 1 点起的均值阶跃偏移；请改用 GICP 调整限")
                        with jobctl.scope(0.3, 1.0):
                            sim = _eval_stack(process, chart, deltas, target, mu_hat, sd_hat, None, n, lim, eps, p, pre, horizon,
                                              seed, ci, notes, fault_type, extra, res["h_known"], tau, m, est, h_fixed=res["h"])
                        res.update(oc=sim["oc"], inner=K)
                elif route == "stack":
                    if lim == "bootstrap":
                        notes.append("自助法调整限只对精确途径的 Shewhart 图实现，这里改用 GICP 调整限")
                        lim = "gicp"
                    res = _eval_stack(process, chart, deltas, target, mu_hat, sd_hat if not mv else None, W, n, lim, eps, p, pre,
                                      horizon, seed, ci, notes, fault_type, extra,
                                      None if known_h is None else known_h[ci], tau, m, est)
                else:
                    is_ml = chart.library_chart().family == "ml"
                    is_pca = chart.type == "library" and chart.method == "pca" and mv
                    if lim != "known" and (is_ml or lim != "aarl") and not (is_pca and lim == "gicp"):
                        notes.append(("机器学习控制图只支持代入法控制限" if is_ml else "这个控制图只支持代入法控制限和 AARL 调整限") + "，已改用 known")
                        lim = "known"
                    if not is_ml:
                        chart = _fix_components(process, chart, notes)
                    if is_pca:
                        res = _eval_stack(process, chart, deltas, target, mu_hat, None, cov_hat, n, lim, eps, p, pre, horizon,
                                          seed, ci, notes, fault_type, extra,
                                          None if known_h is None else known_h[ci], tau, m, est, pca=True)
                    else:
                        res = _eval_loop(process, chart, deltas, target, P1, mu_hat, cov_hat if mv else sd_hat, n, eps,
                                     min(B, pre["ml_reps"]), K, horizon, seed, ci, notes, fault_type, extra,
                                     None if known_h is None else known_h[ci], lim, tau, m, est, pre)
        except (ValueError, RuntimeError, np.linalg.LinAlgError) as e:
            failed.append({"name": name, "error": str(e), "route": route})
            continue
        if lim in ("aarl", "gicp") and res.get("ic_independent"):
            v = {k: res["ic"].get(k) for k in ("aarl", "aarl_se", "p_below", "p_below_se", "q10", "q50", "n_reps", "n_dist")}
            res["validation"] = {**v, "independent": True, "limits": lim, "inner": res["ic"].get("inner")}
            notes.append(_validation_note(lim, v, target, eps, p))
        res["rough"] = precision == "fast" and (route != "exact") and not exact_ic
        _stability_notes(res, target, notes)
        res.update({"name": name, "route": route, "limits": lim, "notes": notes})
        results.append(res)
    return {"settings": {**settings, "reps": B, "inner": K, "precision": precision},
            "target_arl0": target, "deltas": [float(d) for d in deltas], "results": results, "failed": failed,
            "tau": tau, "oc_kind": "ARL1" if tau == 0 else "CED",
            "seconds": round(time.time() - t0, 2), "horizon": horizon}


UNSTABLE_REL_SE = 0.03      # AARL₀ 的标准误超过平均值的 3%：提示这个数还不稳
UNSTABLE_TOP_SHARE = 0.03   # 最大的一份样本占平均的 3% 以上：平均由少数样本决定，标准误也不可靠
REPORT_PURPOSE = 46         # 在控评价（和独立验证）用的第一阶段样本：和求控制限的样本无关，各图共用
EXACT_REPS = 100_000        # 精确途径的第一阶段样本份数（m·n 很大时按抽样量减少，那时各份差别也小）
EXACT_REPS_HEAVY = 1_000_000   # 平均的标准误仍超过 1% 时（m 很小、尾部很重）加到这么多
EXACT_DRAWS = 4.0e7         # 一批样本最多抽这么多个观测


def _exact_reps(m: int, n: int, most: int = EXACT_REPS, draws: float = EXACT_DRAWS) -> int:
    return int(max(500, min(most, draws // max(1, m * n))))


def _phase1_estimates(process, m: int, n: int, B: int, est: str, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
    """B 份第一阶段样本的 (μ̂, σ̂)。分块抽样，不把几千万个观测同时放进内存。"""
    step = int(max(1, 4e6 // (m * n)))
    mus, sds = [], []
    for s0 in range(0, B, step):
        jobctl.check()
        u, v = estimate_univariate(phase1_sample(process, m, n, min(step, B - s0), rng), est)
        mus.append(u)
        sds.append(v)
    return np.concatenate(mus), np.concatenate(sds)


def _phase1_whiten(process, m: int, n: int, B: int, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
    """多元：B 份第一阶段样本的 (μ̂, √n·L̂⁻¹)，分块抽样。"""
    step = int(max(1, 4e6 // (m * n * process.dim)))
    mus, ws = [], []
    for s0 in range(0, B, step):
        jobctl.check()
        mu, cov = estimate_multivariate(phase1_sample(process, m, n, min(step, B - s0), rng))
        try:
            L = np.linalg.cholesky(cov)
        except np.linalg.LinAlgError:
            raise ValueError("有的第一阶段样本协方差矩阵不正定：请增大第一阶段样本量 m")
        mus.append(mu)
        ws.append(np.linalg.inv(L) * math.sqrt(n))
    return np.concatenate(mus), np.concatenate(ws)


def _phase1_cov(process, m: int, n: int, B: int, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
    """多元：B 份第一阶段样本的 (μ̂, Σ̂)，分块抽样。"""
    step = int(max(1, 4e6 // (m * n * process.dim)))
    out = []
    for s0 in range(0, B, step):
        jobctl.check()
        out.append(estimate_multivariate(phase1_sample(process, m, n, min(step, B - s0), rng)))
    return np.concatenate([o[0] for o in out]), np.concatenate([o[1] for o in out])


def _stability_notes(res, target, notes) -> None:
    """CARL 的分布右偏、尾部很重：份数不够时平均常常偏低，标准误也跟着偏小
    （12-24 核对：单值图、m = 50、200 份时，真值 370，约 2% 的种子会算出 303 以下，看上去差了 3 个标准误）。
    所以标准误超过 3%，或最大的一份就占平均的 3% 以上时，写明这个数还不稳。"""
    ic = res["ic"]
    se, share = ic.get("aarl_se"), ic.get("top_share") or 0.0
    if not (se and ic["aarl"] > 0):
        return
    rel = se / ic["aarl"]
    if rel > UNSTABLE_REL_SE or share > UNSTABLE_TOP_SHARE:
        ic["unstable"] = True
        notes.append(f"AARL₀ = {ic['aarl']:.1f} ± {se:.1f}（{ic['n_reps']:,} 份第一阶段样本）：标准误是平均值的 {rel:.1%}，条件 ARL 最大的一份就占平均的 {share:.1%}，"
                     "这个数还不稳。第一阶段样本少时，条件 ARL 在各份样本之间差别极大，平均由少数样本决定；请增大 m，并以中位数和 P(低于) 为准")


VAL_PURPOSE = 45     # 逐份循环途径的独立验证：全新的第一阶段样本与第二阶段路径


def _validation_note(lim, v, target, eps, p) -> str:
    se = v.get("aarl_se")
    se_txt = f" ± {se:.1f}" if se else ""
    if lim == "aarl":
        return (f"独立验证（{v['n_reps']:,} 份全新第一阶段样本，同一个 h）：AARL₀ = {v['aarl']:.1f}{se_txt}。"
                "表中的在控结果就是这批样本上的值，和求控制限用的样本无关")
    return (f"独立验证（{v.get('n_dist') or v['n_reps']:,} 份全新第一阶段样本，同一个 h）：P(CARL < {(1 - eps) * target:.0f}) = "
            f"{v['p_below']:.3f} ± {v['p_below_se']:.3f}（目标 {p:g}），AARL₀ = {v['aarl']:.1f}{se_txt}")


def _carl_of(process, chart, h, a, b, coarse: bool = False) -> np.ndarray:
    """很多份估计下的条件 ARL：Shewhart 是闭式解；EWMA、CUSUM 在网格上精确求解后插值（carl_surface），
    每次都抽一部分直接求解核对。"""
    if _kind(chart)[0] == "shewhart":
        return carl_exact(process, chart, h, a, b)
    from . import carl_surface as cs
    return cs.carl_many(lambda x, y: carl_exact(process, chart, h, x, y), a, b, process.noise in ("normal", "t"),
                        cs.COARSE_NODES if coarse else None)


def _eval_exact(process, chart, deltas, target, n, lim, eps, p, est, m, pre, seed, ci, notes):
    """精确途径：独立同分布、单变量的 Shewhart / EWMA / CUSUM。
    求控制限和评价各用一批互相独立的第一阶段样本（一般各 10 万份，尾部很重时 100 万份），各图共用。"""
    from .carl_surface import SurfaceError, solve_h
    shew = _kind(chart)[0] == "shewhart"
    h_known = known_h_exact(process, chart, target)
    goal = (1.0 - eps) * target
    hvec = None
    cap = pre.get("exact_reps")                 # 样本量建议要反复算很多个 m，份数少一些
    draws = EXACT_DRAWS if not cap else 1.2e7
    B = _exact_reps(m, n, cap or EXACT_REPS, draws)
    heavy = _exact_reps(m, n, cap or EXACT_REPS_HEAVY, draws)
    n_h = 0

    def ab(purpose, size, delta=0.0, tag=0):
        mu, sd = _phase1_estimates(process, m, n, size, est, make_rng(seed, purpose, tag))
        return mu, sd

    def fit(size):
        mu, sd = ab(PH1_PURPOSE, size, tag=1)
        a, b = _ab(mu, sd, n, 0.0)
        cnt = [0]

        def stat(hh, coarse):
            if shew and coarse:
                coarse = False
            c = _carl_of(process, chart, hh, a, b, coarse)
            cnt[0] += 1
            jobctl.report(min(0.5, 0.05 + 0.04 * cnt[0]), "求控制限")
            stat.rel = float(c.std() / max(c.mean(), 1e-300) / math.sqrt(c.size))
            return float(c.mean()) if lim == "aarl" else float(np.quantile(c, p))
        stat.rel = 0.0
        if shew:
            return _solve_increasing(lambda hh: stat(hh, False), target if lim == "aarl" else goal, h_known), stat.rel
        return solve_h(stat, target if lim == "aarl" else goal, h_known), stat.rel

    try:
        if lim == "known":
            h = h_known
        elif lim in ("aarl", "gicp"):
            n_h = B
            h, rel = fit(n_h)
            if lim == "aarl" and rel > 0.01 and heavy > n_h:       # 尾部很重：加份数
                n_h = heavy
                h, rel = fit(n_h)
            notes.append(f"调整限用 {n_h:,} 份第一阶段样本求出（{'每份是闭式解' if shew else '马尔可夫链在网格上精确求解后插值，并抽样核对'}）")
        else:
            nb = pre["reps"]
            hvec = _bootstrap_h(process, est, m, n, nb, pre["boot"], goal, p, make_rng(seed, BOOT_PURPOSE, ci), h_known)
            h = float(np.median(hvec))
            notes.append(f"自助法：每份第一阶段样本做 {pre['boot']} 次参数自助，控制限因样本而异（表中 h 为中位数）")
        jobctl.report(0.55, "在控评价")
        mu, sd = ab(REPORT_PURPOSE, B)
        a0, b0 = _ab(mu, sd, n, 0.0)
        # 自助法的 h* 只取决于自助抽样本身（μ̂、σ̂ 对位置、尺度等变），和这份第一阶段样本无关，
        # 所以可以把 nb 个 h* 轮流配给评价用的样本
        hh = hvec[np.arange(B) % hvec.size] if hvec is not None else h
        c0 = _carl_of(process, chart, hh, a0, b0)
        if hvec is None and lim != "gicp" and heavy > B and c0.std() / c0.mean() / math.sqrt(B) > 0.01:
            B = heavy
            mu, sd = ab(REPORT_PURPOSE, B, tag=1)
            a0, b0 = _ab(mu, sd, n, 0.0)
            c0 = _carl_of(process, chart, hh, a0, b0)
        ic = summarize_carl(c0, target, eps)
        oc = []
        todo = [d for d in deltas if d != 0]
        for i, d in enumerate(todo):
            jobctl.report(0.6 + 0.4 * i / len(todo), f"失控评价 δ = {float(d):g}")
            k = min(B, EXACT_REPS)
            a, b = _ab(mu[:k], sd[:k], n, float(d))
            s = summarize_carl(_carl_of(process, chart, hh if hvec is None else hh[:k], a, b), target, eps)
            oc.append({"delta": float(d), **{q: s[q] for q in ("aarl", "aarl_se", "sdarl", "q10", "q50", "q90")}})
    except SurfaceError as e:
        return _eval_exact_direct(process, chart, deltas, target, n, lim, eps, p, est, m, seed, notes, h_known, goal, str(e))
    out = {"h": h, "h_known": h_known, "ic": ic, "oc": oc, "known_arl1": _known_oc(process, chart, h_known, deltas, n),
           "ic_independent": True}
    if n_h:
        out["fit_reps"] = n_h
    if hvec is not None:
        out["h_range"] = [float(np.quantile(hvec, 0.1)), float(np.quantile(hvec, 0.9))]
    return out


def _known_oc(process, chart, h_known, deltas, n) -> List[float]:
    out = []
    for d in deltas:
        if d != 0:
            a, b = _ab(np.zeros(1), np.ones(1), n, float(d))
            out.append(float(carl_exact(process, chart, h_known, a, b)[0]))
    return out


DIRECT_REPS = 2000      # 网格插值不适用时逐份求解马尔可夫链的份数


def _eval_exact_direct(process, chart, deltas, target, n, lim, eps, p, est, m, seed, notes, h_known, goal, why):
    """插值核对不合格时（例如有界噪声、m 很小）：每份样本直接解马尔可夫链，份数少一些。"""
    notes.append(f"{why}，改为每份第一阶段样本直接解马尔可夫链（{DIRECT_REPS:,} 份），误差比平时大，请看标准误")
    af, bf = _ab(*_phase1_estimates(process, m, n, DIRECT_REPS, est, make_rng(seed, PH1_PURPOSE, 1)), n, 0.0)
    if lim == "aarl":
        h = _solve_increasing(lambda hh: float(np.mean(carl_exact(process, chart, hh, af, bf))), target, h_known)
    elif lim == "gicp":
        h = _quantile_solve(lambda hh: carl_exact(process, chart, hh, af, bf), p, goal, h_known)
    else:
        h = h_known
    mu, sd = _phase1_estimates(process, m, n, DIRECT_REPS, est, make_rng(seed, REPORT_PURPOSE, 0))
    ic = summarize_carl(carl_exact(process, chart, h, *_ab(mu, sd, n, 0.0)), target, eps)
    oc = []
    for d in deltas:
        if d != 0:
            s = summarize_carl(carl_exact(process, chart, h, *_ab(mu, sd, n, float(d))), target, eps)
            oc.append({"delta": float(d), **{q: s[q] for q in ("aarl", "aarl_se", "sdarl", "q10", "q50", "q90")}})
    return {"h": h, "h_known": h_known, "ic": ic, "oc": oc, "known_arl1": _known_oc(process, chart, h_known, deltas, n),
            "ic_independent": True, **({"fit_reps": DIRECT_REPS} if lim in ("aarl", "gicp") else {})}


def _mean_rl(rl: np.ndarray) -> Tuple[float, float]:
    return float(rl.mean()), float(rl.std(ddof=1) / math.sqrt(rl.size))


def _eval_stack(process, chart, deltas, target, mu, sd, W, n, lim, eps, p, pre, horizon, seed, ci, notes, ftype,
                extra, h_known, tau, m, est, h_fixed=None, pca=False):
    """模拟途径。求 AARL（和 AARL 调整限）时每条第二阶段路径各用一份第一阶段样本：同样的路径数，这样平均的误差最小；
    求 CARL 的分布（SDARL、分位数、P(低于)、GICP 调整限）时才用 B 份样本 × K 条路径。
    h_fixed：控制限和在控结果已由精确途径给出，这里只算失控结果。
    pca：主成分图，每条路径用自己那份 Σ̂ 的主成分方向（_PcaBatch）；此时 W 传的是 Σ̂ 本身。"""
    mv = W is not None
    scale = W if mv else math.sqrt(n) / sd
    B, K, N = pre["reps"], pre["inner"], pre["paths"]
    blk = np.repeat(np.arange(B), K)            # 每条路径属于哪一份第一阶段样本
    ic_fault = FaultSpec()

    def stack(rep, fault, rng, mu_, sc_):
        return (_PcaBatch if pca else _Stack)(process, chart, rep, n, fault, rng, mu_, sc_)

    def estimates(purpose, size, tag):          # 新的一批第一阶段样本：(μ̂, 标准化用的矩阵或系数)
        if pca:
            return _phase1_cov(process, m, n, size, make_rng(seed, purpose, tag))
        if mv:
            return _phase1_whiten(process, m, n, size, make_rng(seed, purpose, tag))
        u, v = _phase1_estimates(process, m, n, size, est, make_rng(seed, purpose, tag))
        return u, math.sqrt(n) / v
    h = h_fixed if h_fixed is not None else None
    if h is None:
        # 参数已知的控制限：T² 在多元正态、独立时用精确的 χ² 分位数；其他图用同一套模拟口径校准
        if h_known is None:
            from .calibrate import exact_known_h
            h_known = exact_known_h(process, chart, target)
        if h_known is None:
            jobctl.report(0.02, "校准参数已知时的控制限")
            zero_mu = np.zeros((1,) + mu.shape[1:])
            # 多元：用真实协方差白化（√n·L⁻¹，L 是 Σ 的 Cholesky 因子）。以前这里用单位矩阵，
            # 相关的变量没有白化，T²/MEWMA/MCUSUM 的"参数已知"控制限被校准到了相关数据上，明显偏大。
            one = (np.asarray(process.covariance(), dtype=float)[None] if pca else
                   (np.linalg.inv(np.linalg.cholesky(process.covariance())) * math.sqrt(n))[None] if mv
                   else np.full(1, math.sqrt(n)))

            def known_records(size, h_hi, tag):
                obj = stack(np.zeros(size, dtype=np.int64), ic_fault, make_rng(seed, CAL_PURPOSE, ci, tag), zero_mu, one)
                return _records(obj, size, horizon, h_hi)
            h_known = _fit_mean_h(known_records, N, target, chart.initial_h_hi(process),
                                  f"{chart.label()}：参数已知时也达不到目标 ARL₀")
        goal = (1.0 - eps) * target
        h = h_known
        if lim == "aarl":
            jobctl.report(0.2, "求调整后的控制限")
            muf, scf = estimates(PH1_PURPOSE, N, 1)

            def adj_records(size, h_hi, tag):
                obj = stack(np.arange(size), ic_fault, make_rng(seed, PH2_PURPOSE, ci, 0, tag), muf[:size], scf[:size])
                return _records(obj, size, horizon, h_hi)
            h = _fit_mean_h(adj_records, N, target, h_known * 1.2, f"{chart.label()}：放大控制限后仍达不到调整目标")
            notes.append(f"调整限用 {N:,} 份第一阶段样本、每份一条第二阶段路径的运行最大值记录求出（共同随机数）")
        elif lim == "gicp":
            jobctl.report(0.2, "求调整后的控制限")
            h_hi = h_known * 1.2
            for _ in range(14):
                rl_at = _records(stack(blk, ic_fault, make_rng(seed, PH2_PURPOSE, ci, 0), mu, scale),
                                 B * K, horizon, h_hi)
                if np.quantile(_per_rep(rl_at(h_hi), blk, B, K)[0], p) >= goal:
                    break
                h_hi *= 1.3
            else:
                raise RuntimeError(f"{chart.label()}：放大控制限后仍达不到调整目标")
            h = _quantile_solve(lambda hh: _per_rep(rl_at(min(hh, h_hi)), blk, B, K)[0], p, goal, h_known)
            notes.append(f"调整限由 {B:,} 份第一阶段样本 × 每份 {K} 条路径的运行最大值记录求出（共同随机数）；分位数含内层模拟噪声，结果偏保守")
    # 评价：和求控制限无关的另一批第一阶段样本（各图共用同一批）
    mue, sce = estimates(REPORT_PURPOSE, B, 0)
    nsteps = 1 + sum(1 for d in deltas if d != 0)
    ic = None
    if h_fixed is None:
        jobctl.report(0.4 if lim in ("aarl", "gicp") else 0.2, "在控评价")
        rl, ev = _run(stack(blk, ic_fault, make_rng(seed, PH2_PURPOSE, ci, 1), mue, sce), B * K, h, horizon)
        carl, nv = _per_rep(rl, blk, B, K)
        ic = summarize_carl(carl, target, eps, nv, float(np.mean(~ev)))
        mun, scn = estimates(REPORT_PURPOSE, N, 1)
        rl, _ = _run(stack(np.arange(N), ic_fault, make_rng(seed, PH2_PURPOSE, ci, 2), mun, scn), N, h, horizon)
        ic["aarl"], ic["aarl_se"] = _mean_rl(rl)
        ic.update(n_reps=N, n_dist=B, inner=K)
        notes.append(f"AARL₀ 用 {N:,} 份第一阶段样本（每份一条路径）算出；SDARL、分位数和 P(低于) 用 {B:,} 份样本 × 每份 {K} 条路径")
    oc = []
    for fi, d in enumerate(deltas):
        if d == 0:
            continue
        jobctl.report(0.5 + 0.5 * (fi + 1) / nsteps, f"失控评价 δ = {float(d):g}")
        f = FaultSpec.from_dict({**extra, "type": ftype, "delta": float(d), "tau": tau + 1})
        rl, ev = _run(stack(blk, f, make_rng(seed, PH2_PURPOSE, ci, 10 + fi), mue, sce), B * K, h, horizon + tau)
        c1, v1 = _per_rep(rl, blk, B, K) if tau == 0 else _per_rep_ced(rl, blk, B, tau)
        s = summarize_carl(c1, target, eps, v1)
        oc.append({"delta": float(d), **{k: s[k] for k in ("aarl", "aarl_se", "sdarl", "q10", "q50", "q90")}})
    return {"h": h, "h_known": h_known, "ic": ic, "oc": oc, "inner": K, "ic_independent": True}


def _fit_mean_h(records, N: int, target: float, h_hi: float, fail: str) -> float:
    """找 h 使平均运行长度 = 目标。records(份数, h_hi, 随机流编号) 返回 RL(h) 函数。
    先用 1/10 的路径粗定 h，正式的一批就不必把控制限放得过大（路径长度随 h 指数增长，放大会慢很多）。"""
    def search(size, top, tag, grow):
        for _ in range(16):
            rl_at = records(size, top, tag)
            if rl_at(top).mean() >= target:
                return _solve_increasing(lambda hh: float(rl_at(min(hh, top)).mean()) if hh <= top else 1e300, target, top * 0.9)
            top *= grow
        raise RuntimeError(fail)
    n0 = max(500, N // 10)
    if N <= 2 * n0:
        return search(N, h_hi, 0, 1.3)
    return search(N, search(n0, h_hi, 1, 1.3) * 1.06, 0, 1.1)


def _fit_gauss_h(chart_obj, mu, cov, target, rng, n_cal: int = 1000, horizon: int = 0) -> float:
    """代入法控制限：把估计的正态模型 N(μ̂, Σ̂) 当作真值来校准（机器学习图用）。
    无时间平滑（smooth = 1）时统计量无记忆，取 1 − 1/目标 分位数；否则用运行最大值记录二分。"""
    p = mu.size
    L = np.linalg.cholesky(cov) if p > 1 else np.sqrt(np.atleast_2d(cov))
    smooth = getattr(chart_obj, "params", {}).get("smooth", 1.0)
    if smooth >= 1.0:
        M = int(max(20000, 100 * target))         # 尾概率 1/目标 的分位数：至少约 100 个超出值
        x = mu + rng.standard_normal((M, p)) @ L.T
        s = chart_obj.step(chart_obj.start(M), x if p > 1 else x[:, 0], 1)
        return float(np.quantile(s, 1.0 - 1.0 / target))
    horizon = horizon or int(max(30 * target, 3000))

    class G:
        def __init__(self):
            self.st = chart_obj.start(n_cal)

        def step(self, t):
            x = mu + rng.standard_normal((self.st["z"].shape[0], p)) @ L.T
            return chart_obj.step(self.st, x if p > 1 else x[:, 0], t)

        def keep(self, mask):
            self.st = chart_obj.select(self.st, mask)
    h_hi = float(chart_obj.h_hi) * 2
    for _ in range(14):
        rl_at = _records(G(), n_cal, horizon, h_hi)
        if rl_at(h_hi).mean() >= target:
            break
        h_hi *= 1.3
    return _solve_increasing(lambda hh: float(rl_at(min(hh, h_hi)).mean()), target, h_hi * 0.8)


class _LoopObj:
    """逐份循环途径的一组 K 条第二阶段路径（一份估计、一个已建好的图）。

    子组 n > 1 时送入 (x̄ − μ̂)·√n，图用 Σ̂（单个观测的协方差）建：在控且估计准确时，它与单个观测
    同分布，所以按单个观测校准的控制限对子组同样适用（与模拟途径的 √n·L̂⁻¹ 标准化一致）。
    以前送入 x̄ − μ̂、图用 Σ̂/n 建：尺度不变的统计量（T²、按尾概率合并的 max、标准化 SPE）不受影响，
    但不标准化的 SPE、本机插件的统计量会把控制限用错尺度（PCA SPE、n = 4 时 AARL₀ 显示 6000）。
    机器学习图（raw = True）只支持 n = 1，直接送原始观测。"""

    def __init__(self, ch, ps, fault, n, off, K, raw=False):
        self.ch, self.ps, self.fault, self.n, self.off, self.raw = ch, ps, fault, n, off, raw
        self.rt = math.sqrt(n)
        self.st = ch.start(K)

    def step(self, t):
        acc = 0.0
        for _ in range(self.n):
            acc = acc + self.fault.apply(self.ps.step(t), t, self.ps.direction, self.ps.rng)
        xb = acc / self.n
        return self.ch.step(self.st, xb if self.raw else (xb - self.off) * self.rt, t)

    def keep(self, mask):
        self.ps.keep(mask)
        self.st = self.ch.select(self.st, mask)


def _fix_components(process, chart: ChartSpec, notes: List[str]) -> ChartSpec:
    """逐份建图的降维图（PCA）：保留的主成分数 a 按真实协方差选出后固定，传给每份估计建的图。

    以前每份第一阶段样本按自己的 Σ̂ 重新自动选 a，而控制限 h 是按真实 Σ 选出的 a 校准的：例如等相关
    p = 4、ρ = 0.5 时真实 Σ 有三重特征值，a = 1，但每份 Σ̂ 的特征值互不相同，自动选出 a = 3，
    按 3 维残差校准的 SPE 限被用在 1 维残差上，m = 400 时 AARL₀ 显示 2288（目标 200）。
    固定 a 后，参数已知的控制限与每份估计用的是同一个统计量，估计误差只来自 μ̂、Σ̂ 本身。"""
    if chart.type != "library":
        return chart
    lib = chart.library_chart()
    if "n_components" not in {q.name for q in getattr(type(lib), "PARAMS", ())}:
        return chart
    lib.set_incontrol(np.zeros(process.dim), process.covariance())
    a = int(getattr(lib, "a", 0) or 0)
    if a < 1:
        return chart
    asked = int((chart.params or {}).get("n_components", 0) or 0)
    if asked != a:
        how = "自动选择" if asked == 0 else f"设定的 {asked} 个经重特征值调整后"
        notes.append(f"保留主成分数按真实协方差{how}为 a = {a}，并固定用于每份第一阶段估计"
                     "（不再按各份 Σ̂ 重新选择，否则控制限与统计量的维数对不上）")
    else:
        notes.append(f"保留主成分数 a = {a}，每份第一阶段估计都用同一个 a")
    from dataclasses import replace
    return replace(chart, params={**(chart.params or {}), "n_components": a})


def _loop_known_h(process, chart, n, target, horizon, seed, ci, n_cal=1000) -> float:
    """逐份循环途径、参数已知（估计值 = 真值）的控制限。n = 1 时与"参数已知"模式同一口径（calibrate_h）；
    n > 1 时按同样的子组口径（送入 x̄·√n）校准，非正态或自相关过程的子组均值分布也被如实考虑。"""
    if n == 1:
        from .simulate import calibrate_h
        return calibrate_h(process, chart, target, n_cal, int(max(10 * target, 2000)), seed, ci)["h"]
    ch = chart.library_chart()
    ch.set_incontrol(np.zeros(process.dim), process.covariance())
    h_hi = chart.initial_h_hi(process)
    for _ in range(14):
        ps = ProcessState(process, n_cal, make_rng(seed, CAL_PURPOSE, ci), None)
        rl_at = _records(_LoopObj(ch, ps, FaultSpec(), n, np.zeros(process.dim), n_cal), n_cal, horizon, h_hi)
        if rl_at(h_hi).mean() >= target:
            break
        h_hi *= 1.3
    else:
        raise RuntimeError(f"{chart.label()}：参数已知时也达不到目标 ARL₀")
    return _solve_increasing(lambda hh: float(rl_at(min(hh, h_hi)).mean()) if hh <= h_hi else 1e300,
                             target, h_hi * 0.8)


def _eval_loop(process, chart, deltas, target, P1, mu, disp, n, eps, B, K, horizon, seed, ci, notes, ftype, extra,
               h_known, lim, tau, m, est, pre):
    """PCA、机器学习图：每份第一阶段样本单独建图，再模拟 K 条第二阶段路径。
    机器学习图每份都要训练，只用 ml_reps 份；其余的图用 pre["loop"] 的份数（路径少、份数多，平均更准）。"""
    lib = chart.library_chart()
    ml = lib.family == "ml"

    def estimates(purpose, size, tag):
        if process.dim > 1:
            return _phase1_cov(process, m, n, size, make_rng(seed, purpose, tag))
        return _phase1_estimates(process, m, n, size, est, make_rng(seed, purpose, tag))
    if not ml:
        B, K = pre["loop"]
        mu, disp = estimates(REPORT_PURPOSE, B, 0)
    if not ml and h_known is None:
        h_known = _loop_known_h(process, chart, n, target, int(max(10 * target, 2000)), seed, ci, max(1000, pre["paths"] // 4))
    faults = [FaultSpec()] + [FaultSpec.from_dict({**extra, "type": ftype, "delta": float(d), "tau": tau + 1})
                              for d in deltas if d != 0]
    h_adj = None
    if lim == "aarl" and not ml:      # AARL 调整限：找 h 使各份估计的条件 ARL₀ 平均为目标（共同随机数）
        with jobctl.scope(0.0, 0.45):
            muf, df = estimates(PH1_PURPOSE, B, 1)
            h_adj = _loop_aarl_h(process, chart, muf, df, n, B, K, horizon, seed, ci, target, h_known)
        notes.append(f"调整限用 {B:,} 份第一阶段样本 × 每份 {K} 条路径的运行最大值记录求出，使 AARL₀ = 目标；在控结果用另一批样本")
    carls = np.zeros((len(faults), B))
    nvs = np.zeros((len(faults), B))
    hs = np.zeros(B)
    cens = 0
    for r in range(B):
        jobctl.check()
        jobctl.report(0.5 + 0.5 * r / B, f"第 {r + 1}/{B} 份第一阶段样本")
        ch = chart.library_chart()
        if ml:
            X = P1[r].reshape((-1,) + P1.shape[3:]) if P1.ndim == 4 else P1[r].reshape(-1)
            ch.fit(X)
            cov_r = disp[r] if process.dim > 1 else np.array([[disp[r] ** 2]])
            h = _fit_gauss_h(ch, np.atleast_1d(mu[r]), cov_r, target, make_rng(seed, CAL_PURPOSE, ci, r), horizon=horizon)
        else:
            ch.set_incontrol(np.zeros(process.dim), disp[r])
            h = h_known if h_adj is None else h_adj
        hs[r] = h
        for fi, f in enumerate(faults):
            ps = ProcessState(process, K, make_rng(seed, PH2_PURPOSE, ci, 100 + fi, r), f if f.type != "none" else None)
            rl, ev = _run(_LoopObj(ch, ps, f, n, mu[r], K, raw=ml), K, h, horizon + (tau if fi else 0))
            if fi == 0:
                cens += int((~ev).sum())
            if fi and tau > 0:                      # CED：只算 tau 之后才报警的路径
                d_ = rl[rl > tau] - tau
                carls[fi, r] = d_.mean() if d_.size else np.nan
                nvs[fi, r] = d_.var(ddof=1) / d_.size if d_.size > 1 else 0.0
                continue
            carls[fi, r] = rl.mean()
            nvs[fi, r] = rl.var(ddof=1) / K if K > 1 else 0.0
    ic = summarize_carl(carls[0], target, eps, nvs[0], cens / (B * K))
    oc = []
    for j, d in enumerate([d for d in deltas if d != 0]):
        ok = np.isfinite(carls[j + 1])
        s = summarize_carl(carls[j + 1][ok], target, eps, nvs[j + 1][ok])
        oc.append({"delta": float(d), **{k: s[k] for k in ("aarl", "aarl_se", "sdarl", "q10", "q50", "q90")}})
    if ml:
        notes.append(f"控制限用代入法：把第一阶段估计的正态模型当作真值校准（每份样本各自的 h，范围 {hs.min():.3g}–{hs.max():.3g}）")
    ic["inner"] = K
    return {"h": float(np.median(hs)), "h_known": h_known, "ic": ic, "oc": oc, "inner": K, "ic_independent": True,
            "h_range": [float(np.quantile(hs, 0.1)), float(np.quantile(hs, 0.9))] if ml else None}


def _loop_aarl_h(process, chart, mu, disp, n, B, K, horizon, seed, ci, target, h_known) -> float:
    """逐份循环途径的 AARL 调整限（非机器学习的多元图：PCA、本机插件里的统计量）。先用 1/10 的份数粗定 h。"""
    def rl_mean(size, h_hi, tag):
        fns = []
        for r in range(size):
            jobctl.check()
            jobctl.report((0.1 if tag else 0.2 + 0.8 * r / size), "求调整后的控制限")
            ch = chart.library_chart()
            ch.set_incontrol(np.zeros(process.dim), disp[r])
            ps = ProcessState(process, K, make_rng(seed, PH2_PURPOSE, ci, 99, tag, r), None)
            fns.append(_records(_LoopObj(ch, ps, FaultSpec(), n, mu[r], K), K, horizon, h_hi))
        return lambda h: np.concatenate([f(h) for f in fns])
    return _fit_mean_h(rl_mean, B, target, float(h_known) * 1.2, f"{chart.label()}：放大控制限后仍达不到调整目标")


# ====================================================================== 第一阶段样本量建议
SIZE_SECONDS = 180      # 搜索最多用这么久


def phase1_size(process: ProcessSpec, chart: ChartSpec, target: float, settings: Dict[str, Any], criterion: str,
                level: float, seed: int, precision: str = "fast", m_max: int = 5000) -> Dict[str, Any]:
    """找最小的 m（子组数或个体观测数），满足
       criterion="sdarl"：SDARL/目标 ≤ level（例如 0.1，Zhang et al. 2014 的建议）
       criterion="prob"： P(CARL ≥ (1−ε)·目标) ≥ 1 − p（Saleh et al. 2015；level 不用，用 settings 的 ε、p）
    控制限按 settings["limits"]（通常是代入法 known）。先按几何网格找到第一个满足的 m，再在区间内二分。
    同一种子下各 m 用共同随机数，搜索更稳定。"""
    if criterion not in ("sdarl", "prob"):
        raise ValueError("准则须为 sdarl 或 prob")
    n = settings["n"]
    route, why = route_for(process, chart, n)
    if route == "unsupported":
        raise ValueError(why)
    if route == "loop":
        raise ValueError("样本量建议暂只支持精确途径与模拟途径的控制图（PCA、机器学习图逐份建图太慢）")
    t0 = time.time()
    eps, p = settings["eps"], settings["p"]
    tried: Dict[int, Dict[str, Any]] = {}
    min_m = max(2, process.dim + 2) if process.dim > 1 else (3 if n == 1 else 2)
    if n == 1 and settings["sigma_est"] == "mr":
        min_m = max(min_m, 3)

    def ok(s):
        if criterion == "sdarl":
            return s["sdarl"] / target <= level
        return 1.0 - s["p_below"] >= 1.0 - p

    def run(m):
        if m in tried:
            return tried[m]
        st = dict(settings, m=m, exact_reps=20000)
        r = evaluate(process, [chart], [0.0], target, st, seed, precision)
        if not r["results"]:
            raise ValueError(r["failed"][0]["error"] if r["failed"] else "无法评价")
        ic = r["results"][0]["ic"]
        tried[m] = {"m": m, "aarl": ic["aarl"], "sdarl": ic["sdarl"], "p_below": ic["p_below"],
                    "q10": ic["q10"], "ok": bool(ok(ic))}
        return tried[m]
    grid = [g for g in (10, 20, 30, 50, 75, 100, 150, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 5000)
            if min_m <= g <= m_max]
    if not grid or grid[0] != min_m:
        grid = [max(min_m, 5)] + grid
    lo, hi, late = None, None, None
    for g in grid:
        if time.time() - t0 > SIZE_SECONDS:
            late = g
            break
        if run(g)["ok"]:
            hi = g
            break
        lo = g
    m_star = None
    if hi is not None:
        a = lo if lo is not None else min_m - 1
        b = hi
        while b - a > max(1, b // 50) and time.time() - t0 < SIZE_SECONDS:
            mid = (a + b) // 2
            if run(mid)["ok"]:
                b = mid
            else:
                a = mid
        m_star = b
    table = [tried[k] for k in sorted(tried)]
    if criterion == "sdarl":
        crit_zh = f"SDARL/目标 ≤ {level:g}"
        crit_en = f"SDARL/target ≤ {level:g}"
    else:
        crit_zh = f"P(CARL ≥ {(1 - eps):g}·目标) ≥ {1 - p:g}"
        crit_en = f"P(CARL ≥ {(1 - eps):g}·target) ≥ {1 - p:g}"
    unit_zh = "个体观测" if n == 1 else f"个子组（每组 {n} 个）"
    note = (f"满足“{crit_zh}”的最小第一阶段样本量约为 m = {m_star} {unit_zh}" if m_star
            else f"算了 {SIZE_SECONDS // 60} 分钟，查到 m = {lo} 还没有满足“{crit_zh}”，更大的 m 没有查：可以放宽准则，或改用调整后的控制限再试" if late
            else f"在 m ≤ {m_max} 内没有找到满足“{crit_zh}”的样本量：请放宽准则，或改用调整后的控制限（gicp / 自助法）")
    return {"criterion": criterion, "criterion_zh": crit_zh, "criterion_en": crit_en, "m": m_star, "n": n,
            "route": route, "table": table, "note": note, "seconds": round(time.time() - t0, 2),
            "chart": chart.label(), "limits": settings["limits"]}


# ====================================================================== 独立核对（数值积分）
def aarl_shewhart_integral(m: int, h: float, n: int = 1, est: str = "sd", delta: float = 0.0,
                           nodes: int = 400) -> float:
    """正态 Shewhart 图、μ 用样本均值、σ 用 S/c4（est="sd"，m·n 个观测）或合并标准差（est="pooled"）估计时，
    AARL = E[1/P(|b·z + a| > h)] 的二维数值积分（不依赖模拟，用于核对）。
    μ̂ ~ N(0, 1/(m·n))，ν·S²/σ² ~ χ²_ν 且与 μ̂ 独立（sd：ν = m·n − 1；pooled：ν = m(n − 1)）。"""
    if est == "sd":
        nu, cst = m * n - 1, c4(m * n)
    elif est == "pooled":
        nu, cst = m * (n - 1), c4(m * (n - 1) + 1)
    else:
        raise ValueError("只支持 sd 与 pooled")
    # 对 μ̂ 用 Gauss–Hermite（概率学者版本），对 S 在 log 尺度上用梯形公式
    zu, wu = np.polynomial.hermite_e.hermegauss(80)
    wu = wu / wu.sum()
    mu = zu / math.sqrt(m * n)
    # S/σ 的密度：v = ν·s² ~ χ²_ν
    ls = np.linspace(math.log(1e-3), math.log(5.0), nodes * 10)
    s = np.exp(ls)
    v = nu * s * s
    logpdf_v = (nu / 2 - 1) * np.log(v) - v / 2 - (nu / 2) * math.log(2) - math.lgamma(nu / 2)
    dens_ls = np.exp(logpdf_v) * 2 * nu * s * s           # dv/dlog s = 2ν s²
    sd = s / cst
    erfc = np.vectorize(math.erfc)
    tot, wsum = 0.0, 0.0
    for mui, wi in zip(mu, wu):
        a = (delta - mui) * math.sqrt(n) / sd
        b = 1.0 / sd
        pr = 0.5 * erfc((h - a) / b / math.sqrt(2)) + 0.5 * erfc((h + a) / b / math.sqrt(2))
        g = dens_ls / np.maximum(pr, 1e-300)
        tot += wi * float(np.sum((g[1:] + g[:-1]) * 0.5 * np.diff(ls)))
        wsum += wi * float(np.sum((dens_ls[1:] + dens_ls[:-1]) * 0.5 * np.diff(ls)))
    return tot / wsum
