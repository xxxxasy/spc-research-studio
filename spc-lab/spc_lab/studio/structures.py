"""文献中常用的模拟数据结构（预设参数）与故障可视化的网页接口（纯函数，便于测试）。

“预设结构”不是事先模拟好的数据，而是一组常用的过程设定（模型 + 参数 + 出处），用户选好后只改参数，
生成的数据和其他模拟数据一样存进数据集仓库，元信息里记下结构、参数、故障、种子和出处，可以精确重现。

每种结构都附带一份“结构图示”的数值描述（viz），网页据此画相关热图 / 网络图、滞后依赖图、廓线形状、
密度与正态对比、计数分布、分层框图或因果图；故障预览返回同一种子下“无故障 / 有故障”两条样本路径，
以及每个变量开始受影响的时刻，网页画出在控段、故障起点和故障窗口。

接口：
  /api/structures/catalog       全部预设结构、参数说明、可用故障与出处
  /api/structures/preview       结构图示 + 小样本（有 / 无故障）预览
  /api/structures/simulate      生成数据集并存入仓库
  /api/structures/dataset_view  已生成数据集的故障视图（故障窗口、受影响变量、故障前后相关）
  /api/fault/preview            “模拟与 ARL”页当前过程与故障的样本路径预览
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..engine import causal
from ..engine.causal import CausalError
from .api import InputError, _num

LIMITS = {"n": 100000, "p": 100, "preview_n": 1000, "view_points": 600, "view_vars": 8, "show_vars": 6}

# ====================================================================== 出处
REFS: Dict[str, str] = {
    "montgomery": "Montgomery, D. C. Introduction to Statistical Quality Control. Wiley（多个版本）.",
    "alwan_roberts": "Alwan, L. C., & Roberts, H. V. (1988). Time-series modeling for statistical process control. "
                     "Journal of Business & Economic Statistics, 6(1), 87–95.",
    "lu_reynolds": "Lu, C.-W., & Reynolds, M. R., Jr. (1999). EWMA control charts for monitoring the mean of "
                   "autocorrelated processes. Journal of Quality Technology, 31(2), 166–188.",
    "bjr": "Box, G. E. P., Jenkins, G. M., & Reinsel, G. C. Time Series Analysis: Forecasting and Control. Wiley.",
    "hotelling": "Hotelling, H. (1947). Multivariate quality control. In C. Eisenhart et al. (Eds.), "
                 "Techniques of Statistical Analysis. McGraw-Hill.",
    "lowry": "Lowry, C. A., Woodall, W. H., Champ, C. W., & Rigdon, S. E. (1992). A multivariate exponentially "
             "weighted moving average control chart. Technometrics, 34(1), 46–53.",
    "crosier": "Crosier, R. B. (1988). Multivariate generalizations of cumulative sum quality-control schemes. "
               "Technometrics, 30(3), 291–303.",
    "zou_qiu": "Zou, C., & Qiu, P. (2009). Multivariate statistical process control using LASSO. "
               "Journal of the American Statistical Association, 104(488), 1586–1596.",
    "lucas": "Lucas, J. M. (1985). Counted data CUSUM's. Technometrics, 27(2), 129–144.",
    "kang_albin": "Kang, L., & Albin, S. L. (2000). On-line monitoring when the process yields a linear profile. "
                  "Journal of Quality Technology, 32(4), 418–426.",
    "kmw": "Kim, K., Mahmoud, M. A., & Woodall, W. H. (2003). On the monitoring of linear profiles. "
           "Journal of Quality Technology, 35(3), 317–328.",
    "woodall2004": "Woodall, W. H., Spitzner, D. J., Montgomery, D. C., & Gupta, S. (2004). Using control charts to "
                   "monitor process and product quality profiles. Journal of Quality Technology, 36(3), 309–320.",
    "borror": "Borror, C. M., Montgomery, D. C., & Runger, G. C. (1999). Robustness of the EWMA control chart to "
              "non-normality. Journal of Quality Technology, 31(3), 309–316.",
    "downs_vogel": "Downs, J. J., & Vogel, E. F. (1993). A plant-wide industrial process control problem. "
                   "Computers & Chemical Engineering, 17(3), 245–255.",
    "pearl": "Pearl, J. (2009). Causality: Models, Reasoning, and Inference (2nd ed.). Cambridge University Press.",
}

# ====================================================================== 故障
UNI_FAULTS = ("mean_shift", "sd_scale", "variance_scale", "drift", "quad_drift", "exp_drift", "cyclic", "spike",
              "mixture", "sawtooth", "meas_error")
MV_FAULTS = UNI_FAULTS + ("sparse_shift", "sequential", "corr_change")
COUNT_FAULTS = ("mean_shift", "drift", "cyclic", "spike", "mixture")
PROFILE_FAULTS = ("mean_shift", "profile_slope", "sd_scale", "drift")
NLPROFILE_FAULTS = ("mean_shift", "profile_shape", "sd_scale", "drift")
CAUSAL_FAULTS = tuple(causal.FAULT_TYPES)
MEANLIKE = ("mean_shift", "sparse_shift", "sequential", "drift", "quad_drift", "exp_drift", "cyclic", "spike",
            "mixture", "sawtooth")

FAULT_NAMES = {
    "mean_shift": ("均值阶跃偏移", "Mean shift"), "sd_scale": ("标准差放大", "SD increase"),
    "variance_scale": ("方差放大", "Variance increase"), "drift": ("线性漂移", "Linear drift"),
    "quad_drift": ("二次漂移（加速）", "Quadratic drift"), "exp_drift": ("指数漂移", "Exponential drift"),
    "cyclic": ("周期波动", "Oscillation"), "spike": ("间歇性离群点", "Intermittent spikes"),
    "mixture": ("分层/混合", "Mixture"), "sawtooth": ("系统性交替（锯齿）", "Alternation"),
    "meas_error": ("测量误差增大", "Measurement error"), "sparse_shift": ("稀疏偏移（指定变量）", "Sparse shift"),
    "sequential": ("依次传播偏移", "Sequential shift"), "corr_change": ("相关结构改变", "Correlation change"),
    "ar_change": ("自相关改变", "Autocorrelation change"), "shape_change": ("分布形状改变（厚尾）", "Shape change"),
    "profile_slope": ("廓线斜率偏移", "Profile slope shift"), "profile_shape": ("廓线局部形状改变", "Local profile shape change"),
    "none": ("无故障", "No fault"),
}
FAULT_HINTS = {
    "mean_shift": "t≥τ 起均值偏移 δ 个标准差（廓线：截距偏移 δσ；计数：速率增加 δ 个标准差）。",
    "sd_scale": "标准差乘以 1+δ。", "variance_scale": "方差乘以 1+δ。",
    "drift": "均值按 δ·(t−τ+1)/漂移周期 线性增长。", "quad_drift": "均值按 δ·((t−τ+1)/漂移周期)² 加速增长。",
    "exp_drift": "均值按 δ·(exp((t−τ+1)/漂移周期)−1) 增长（指数截断在 50）。",
    "cyclic": "均值叠加正弦波 δ·sin(2π(t−τ+1)/周期)。", "spike": "t≥τ 起每个时刻以一定概率出现 ±δ 的离群点。",
    "mixture": "t≥τ 起观测以一定概率来自均值偏移 δ 的第二个总体。", "sawtooth": "均值按 +δ, −δ, +δ… 交替。",
    "meas_error": "t≥τ 起叠加标准差 δ 的测量误差。", "sparse_shift": "只在指定的几个变量上偏移 δ 个标准差。",
    "sequential": "故障沿指定变量依次出现：第 i 个变量从 τ + i·间隔 起偏移。",
    "corr_change": "t≥τ 起变量间相关系数换成新值（结构类型不变）。",
    "ar_change": "t≥τ 起 AR 系数变为新值，边际方差保持不变。",
    "profile_slope": "t≥τ 起廓线斜率增加 δσ（Kang & Albin 2000 中的斜率偏移）。",
    "profile_shape": "t≥τ 起在廓线中部叠加高度 δσ 的局部凸起（形状改变，整体水平基本不变）。",
}


def _P(key, zh, en, default, lo=None, hi=None, kind="float", choices=None, help_zh=""):
    return {"key": key, "label_zh": zh, "label_en": en, "default": default, "lo": lo, "hi": hi, "kind": kind,
            "choices": choices, "help_zh": help_zh}


_MU = _P("mu", "均值 μ", "Mean μ", 0.0, -1e6, 1e6)
_SIG = _P("sigma", "标准差 σ", "SD σ", 1.0, 1e-9, 1e6)

# ---------------------------------------------------------------------- 分层过程（仿 TE 结构的简化示意）
TE_LAYERS = [
    ("进料", "Feeds", ["F_A", "F_D", "F_E", "F_C"]),
    ("反应器", "Reactor", ["R_P", "R_L", "R_T"]),
    ("分离器", "Separator", ["S_T", "S_L", "S_P"]),
    ("汽提塔", "Stripper", ["C_L", "C_P", "C_U"]),
    ("产品质量", "Product", ["Q_G", "Q_H"]),
]
TE_LABELS = {"F_A": "A 进料流量", "F_D": "D 进料流量", "F_E": "E 进料流量", "F_C": "A/C 进料流量",
             "R_P": "反应器压力", "R_L": "反应器液位", "R_T": "反应器温度", "S_T": "分离器温度", "S_L": "分离器液位",
             "S_P": "分离器压力", "C_L": "汽提塔液位", "C_P": "汽提塔压力", "C_U": "汽提塔底流量",
             "Q_G": "产品 G 组分", "Q_H": "产品 H 组分"}
TE_TEXT = "\n".join([
    "F_A = 0.6*F_A[t-1] + e1", "F_D = 0.6*F_D[t-1] + e2", "F_E = 0.6*F_E[t-1] + e3", "F_C = 0.5*F_C[t-1] + e4",
    "R_P = 0.4*F_A + 0.3*F_D + 0.3*F_C + 0.3*R_P[t-1] + e5",
    "R_L = 0.3*F_D + 0.4*F_E + 0.4*R_L[t-1] + e6",
    "R_T = 0.5*R_P - 0.3*R_L + 0.3*R_T[t-1] + e7",
    "S_T = 0.6*R_T[t-1] + 0.3*S_T[t-1] + e8",
    "S_L = 0.5*R_L[t-1] + 0.3*S_L[t-1] + e9",
    "S_P = 0.6*R_P + 0.3*S_T + e10",
    "C_L = 0.5*S_L + 0.3*C_L[t-1] + e11",
    "C_P = 0.6*S_P + e12",
    "C_U = 0.4*C_L + 0.3*C_P + e13",
    "Q_G = 0.5*S_T + 0.4*C_U[t-1] + e14",
    "Q_H = -0.4*S_T + 0.5*C_P + e15",
])


def _causal_template_choices() -> List[str]:
    return [t["key"] for t in causal.TEMPLATES]


# ---------------------------------------------------------------------- 目录
STRUCTURES: List[Dict[str, Any]] = [
    {"key": "iid_normal", "group": "单变量", "name_zh": "独立正态（Shewhart 基本模型）", "name_en": "IID normal",
     "desc_zh": "观测独立同分布 N(μ, σ²)，是 Shewhart、EWMA、CUSUM 控制图的基本假设，常用来检验均值偏移和方差变化。",
     "desc_en": "Independent N(μ, σ²) observations — the textbook assumption behind Shewhart, EWMA and CUSUM charts.",
     "refs": ["montgomery"], "charts_zh": "Shewhart X、EWMA、CUSUM", "viz": "ts",
     "params": [_MU, _SIG], "faults": UNI_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "ar1", "group": "自相关", "name_zh": "AR(1) 自相关过程", "name_en": "AR(1) process",
     "desc_zh": "x_t − μ = φ(x_{t−1} − μ) + a_t，边际标准差为 σ。正自相关会让按独立假设设计的控制图频繁误报。",
     "desc_en": "x_t − μ = φ(x_{t−1} − μ) + a_t with marginal SD σ; positive φ inflates false alarms of iid charts.",
     "refs": ["alwan_roberts", "montgomery"], "charts_zh": "残差图（特殊原因图）、按自相关校准的 EWMA", "viz": "ts",
     "params": [_P("phi", "自回归系数 φ", "AR coefficient φ", 0.5, -0.99, 0.99), _MU, _SIG],
     "faults": UNI_FAULTS + ("ar_change",), "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "ar1_noise", "group": "自相关", "name_zh": "AR(1) 加随机误差（Lu & Reynolds 模型）", "name_en": "AR(1) plus error (Lu & Reynolds)",
     "desc_zh": "x_t = μ_t + ε_t，μ_t 是 AR(1) 过程、ε_t 是独立误差；ψ 为 AR 部分占总方差的比例。"
                "Lu & Reynolds (1999) 用这一模型研究自相关过程的 EWMA 图，它等价于 ARMA(1,1)。",
     "desc_en": "x_t = μ_t + ε_t with AR(1) μ_t and independent error ε_t; ψ = share of variance from the AR part. "
                "Studied by Lu & Reynolds (1999); equivalent to an ARMA(1,1).",
     "refs": ["lu_reynolds"], "charts_zh": "观测值 EWMA、残差 EWMA", "viz": "ts",
     "params": [_P("phi", "自回归系数 φ", "AR coefficient φ", 0.8, -0.99, 0.99),
                _P("psi", "AR 部分方差占比 ψ", "AR variance share ψ", 0.5, 0.0, 1.0), _MU, _SIG],
     "faults": UNI_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "arma11", "group": "自相关", "name_zh": "ARMA(1,1) 过程", "name_en": "ARMA(1,1) process",
     "desc_zh": "x_t − μ = φ(x_{t−1} − μ) + a_t − θ a_{t−1}（Box–Jenkins 记号），边际标准差为 σ。",
     "desc_en": "x_t − μ = φ(x_{t−1} − μ) + a_t − θ a_{t−1} (Box–Jenkins notation), marginal SD σ.",
     "refs": ["bjr", "lu_reynolds"], "charts_zh": "残差图、观测值 EWMA", "viz": "ts",
     "params": [_P("phi", "自回归系数 φ", "AR coefficient φ", 0.7, -0.99, 0.99),
                _P("theta", "移动平均系数 θ", "MA coefficient θ", 0.3, -0.99, 0.99), _MU, _SIG],
     "faults": UNI_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "mvn_cs", "group": "多元", "name_zh": "多元正态 · 等相关（复合对称）", "name_en": "MVN, compound symmetry",
     "desc_zh": "p 个变量两两相关系数都为 ρ。多元 T²、MEWMA、MCUSUM 的标准模拟设定；"
                "MEWMA 的 ARL 只依赖非中心参数，相关结构主要影响“同样的偏移量在马氏距离下有多大”。",
     "desc_en": "All pairs correlated ρ. Standard setting for T², MEWMA and MCUSUM; MEWMA ARL depends only on the "
                "noncentrality, so the structure matters through the Mahalanobis size of a shift.",
     "refs": ["hotelling", "lowry", "crosier"], "charts_zh": "Hotelling T²、MEWMA、MCUSUM", "viz": "corr",
     "params": [_P("p", "变量个数 p", "Variables p", 5, 2, 30, "int"), _P("rho", "相关系数 ρ", "Correlation ρ", 0.5, -0.99, 0.99)],
     "faults": MV_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0, "vars": [0]}},
    {"key": "mvn_toeplitz", "group": "多元", "name_zh": "多元正态 · 递减相关（AR(1) 型 / Toeplitz）", "name_en": "MVN, AR(1)-type (Toeplitz)",
     "desc_zh": "相关系数 ρ^|i−j| 随变量间隔递减，相邻变量最相关，适合传感器沿生产线排列的情形。",
     "desc_en": "Correlation ρ^|i−j| decays with distance — neighbouring sensors are most correlated.",
     "refs": ["lowry", "crosier"], "charts_zh": "MEWMA、MCUSUM", "viz": "corr",
     "params": [_P("p", "变量个数 p", "Variables p", 8, 2, 30, "int"), _P("rho", "相关系数 ρ", "Correlation ρ", 0.5, -0.99, 0.99)],
     "faults": MV_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0, "vars": [0]}},
    {"key": "mvn_block", "group": "多元", "name_zh": "多元正态 · 分块相关", "name_en": "MVN, block correlation",
     "desc_zh": "变量分成若干组：组内相关 ρ_in、组间相关 ρ_out，类似“同一工段的传感器彼此相关、工段之间弱相关”。"
                "（本控制台的常用设定，没有单一出处。）",
     "desc_en": "Variables in blocks: within-block correlation ρ_in, between-block ρ_out (no single source).",
     "refs": ["lowry"], "charts_zh": "MEWMA、分组 T²", "viz": "corr",
     "params": [_P("p", "变量个数 p", "Variables p", 9, 2, 30, "int"), _P("blocks", "组数", "Blocks", 3, 1, 10, "int"),
                _P("rho_in", "组内相关 ρ_in", "Within ρ_in", 0.7, -0.99, 0.99),
                _P("rho_out", "组间相关 ρ_out", "Between ρ_out", 0.1, -0.99, 0.99)],
     "faults": MV_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0, "vars": [0]}},
    {"key": "hd_sparse", "group": "多元", "name_zh": "高维稀疏偏移", "name_en": "High-dimensional sparse shift",
     "desc_zh": "变量很多（默认 p = 30，递减相关），故障只出现在少数几个变量上。Zou & Qiu (2009) 讨论的正是这种"
                "“只有少数变量偏移、事先不知道是哪几个”的情形，它们用 LASSO 先选变量再监控。",
     "desc_en": "Many variables, only a few shift (unknown which) — the setting motivating LASSO-based MSPC (Zou & Qiu 2009).",
     "refs": ["zou_qiu"], "charts_zh": "LASSO-MEWMA（LEWMA）、MEWMA", "viz": "corr",
     "params": [_P("p", "变量个数 p", "Variables p", 30, 5, 100, "int"),
                _P("rho", "递减相关 ρ（ρ^|i−j|）", "Toeplitz ρ", 0.5, -0.99, 0.99)],
     "faults": MV_FAULTS, "default_fault": {"type": "sparse_shift", "delta": 1.0, "vars": [2, 9, 17]}},
    {"key": "poisson", "group": "计数", "name_zh": "泊松计数（c 图）", "name_en": "Poisson counts (c chart)",
     "desc_zh": "每个时刻的缺陷数服从泊松分布 Poisson(λ)。均值类故障按“速率增加 δ 个标准差”施加：λ → λ + δ√λ。",
     "desc_en": "Defect counts ~ Poisson(λ); mean faults raise the rate by δ standard deviations: λ → λ + δ√λ.",
     "refs": ["montgomery", "lucas"], "charts_zh": "c 图、泊松 CUSUM", "viz": "pmf",
     "params": [_P("lam", "平均缺陷数 λ", "Rate λ", 4.0, 0.01, 1e5)],
     "faults": COUNT_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "binomial", "group": "计数", "name_zh": "二项不合格品数（p 图 / np 图）", "name_en": "Binomial nonconforming (p chart)",
     "desc_zh": "每批检验 n 件，不合格品数服从 Binomial(n, p)。均值类故障按 p → p + δ√(p(1−p)/n) 施加。",
     "desc_en": "Nonconforming in samples of n ~ Binomial(n, p); mean faults use p → p + δ√(p(1−p)/n).",
     "refs": ["montgomery"], "charts_zh": "p 图、np 图、二项 CUSUM", "viz": "pmf",
     "params": [_P("n_trials", "每批件数 n", "Sample size n", 50, 1, 100000, "int"),
                _P("p", "不合格品率 p", "Nonconforming rate p", 0.1, 0.0001, 0.9999)],
     "faults": COUNT_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.5}},
    {"key": "linear_profile", "group": "廓线", "name_zh": "线性廓线（Kang & Albin 设定）", "name_en": "Linear profile (Kang & Albin)",
     "desc_zh": "每个时刻测一条廓线 y = β₀ + β₁x + ε，默认 β₀ = 3、β₁ = 2、x = 2, 4, 6, 8、σ = 1，"
                "与 Kang & Albin (2000) 和 Kim, Mahmoud & Woodall (2003) 的模拟设定相同。数据每行是一条廓线，另附截距、斜率和残差标准差的估计。",
     "desc_en": "One profile y = β₀ + β₁x + ε per time; default β₀ = 3, β₁ = 2, x = 2, 4, 6, 8, σ = 1 as in "
                "Kang & Albin (2000) and Kim, Mahmoud & Woodall (2003). Each row is a profile, with fitted intercept, slope and SD.",
     "refs": ["kang_albin", "kmw", "woodall2004"], "charts_zh": "截距 / 斜率 / 方差三个 EWMA 图（KMW）、T² 图", "viz": "profile",
     "params": [_P("b0", "截距 β₀", "Intercept β₀", 3.0, -1e6, 1e6), _P("b1", "斜率 β₁", "Slope β₁", 2.0, -1e6, 1e6),
                _P("x_min", "x 最小值", "x min", 2.0, -1e6, 1e6), _P("x_max", "x 最大值", "x max", 8.0, -1e6, 1e6),
                _P("points", "每条廓线的点数", "Points per profile", 4, 3, 50, "int"), _SIG],
     "faults": PROFILE_FAULTS, "default_fault": {"type": "profile_slope", "delta": 0.2}},
    {"key": "nonlinear_profile", "group": "廓线", "name_zh": "非线性廓线（S 形示例）", "name_en": "Nonlinear profile (S-shaped)",
     "desc_zh": "每条廓线 y = A / (1 + exp(−k(x − x₀))) + ε，x 在 [0, 1] 上等距取点。形状是示例（常见于剂量-响应、升温曲线），"
                "非线性廓线监控的综述见 Woodall et al. (2004)。",
     "desc_en": "Profiles y = A / (1 + exp(−k(x − x₀))) + ε on an equally spaced grid in [0, 1]; an illustrative shape. "
                "See Woodall et al. (2004) for nonlinear profile monitoring.",
     "refs": ["woodall2004"], "charts_zh": "按廓线残差的 T² / EWMA、函数型主成分", "viz": "profile",
     "params": [_P("amp", "幅度 A", "Amplitude A", 10.0, -1e6, 1e6), _P("k", "陡峭程度 k", "Steepness k", 10.0, 0.01, 1000),
                _P("x0", "中点 x₀", "Midpoint x₀", 0.5, 0.0, 1.0), _P("points", "每条廓线的点数", "Points per profile", 20, 5, 100, "int"),
                _P("sigma", "噪声标准差 σ", "Noise SD σ", 0.5, 1e-9, 1e6)],
     "faults": NLPROFILE_FAULTS, "default_fault": {"type": "profile_shape", "delta": 2.0}},
    {"key": "nonnormal_gamma", "group": "非正态", "name_zh": "伽马分布（右偏）", "name_en": "Gamma (skewed)",
     "desc_zh": "观测服从形状为 k 的伽马分布，再标准化到均值 μ、标准差 σ；k 越小越偏。Borror, Montgomery & Runger (1999) "
                "用伽马和 t 分布检验 EWMA 图对非正态的稳健性。",
     "desc_en": "Gamma with shape k, standardised to mean μ and SD σ; smaller k = more skew. Used by Borror et al. (1999).",
     "refs": ["borror"], "charts_zh": "小 λ 的 EWMA（稳健）、Shewhart 个体图（不稳健）", "viz": "density",
     "params": [_P("shape", "形状 k", "Shape k", 2.0, 0.1, 1000), _MU, _SIG],
     "faults": UNI_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "nonnormal_t", "group": "非正态", "name_zh": "t 分布（厚尾）", "name_en": "Student t (heavy tails)",
     "desc_zh": "观测服从自由度为 ν 的 t 分布，标准化到均值 μ、标准差 σ；ν 越小尾部越厚，个体图误报越多。",
     "desc_en": "Student t with ν degrees of freedom, standardised; heavier tails for small ν.",
     "refs": ["borror"], "charts_zh": "小 λ 的 EWMA、稳健控制图", "viz": "density",
     "params": [_P("df", "自由度 ν（> 2）", "Degrees of freedom ν (> 2)", 4.0, 2.1, 1000), _MU, _SIG],
     "faults": UNI_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "nonnormal_lognormal", "group": "非正态", "name_zh": "对数正态（右偏）", "name_en": "Lognormal (skewed)",
     "desc_zh": "log 观测服从 N(0, s²)，再标准化到均值 μ、标准差 σ；s 越大越偏，常见于浓度、粗糙度等只能取正值的指标。",
     "desc_en": "log x ~ N(0, s²), standardised to mean μ and SD σ; larger s = more skew.",
     "refs": ["montgomery"], "charts_zh": "对数变换后的控制图、非参数控制图", "viz": "density",
     "params": [_P("s", "对数尺度 s", "Log-scale s", 0.5, 0.05, 2.0), _MU, _SIG],
     "faults": UNI_FAULTS, "default_fault": {"type": "mean_shift", "delta": 1.0}},
    {"key": "te_like", "group": "过程结构", "name_zh": "分层化工过程（仿 TE 结构的简化示意）", "name_en": "Layered plant (simplified TE-like)",
     "desc_zh": "仿照 Tennessee Eastman 过程的分层结构：进料 → 反应器 → 分离器 → 汽提塔 → 产品质量，共 15 个变量，"
                "用带滞后的线性结构方程连接。注意：这只是简化示意（系数为示意值），不是真实的 TE 仿真器，也不对应 TE 的 21 种故障。",
     "desc_en": "Layered structure inspired by the Tennessee Eastman process: feeds → reactor → separator → stripper → product, "
                "15 variables linked by lagged linear equations. A simplified stand-in, NOT the real TE simulator or its faults.",
     "refs": ["downs_vogel"], "charts_zh": "PCA-T² / SPE、MEWMA、因果根因定位", "viz": "layers",
     "params": [], "faults": CAUSAL_FAULTS, "default_fault": {"type": "mean_shift", "delta": 2.0, "root": "F_A"},
     "roots": [v for _, _, vs in TE_LAYERS for v in vs]},
    {"key": "causal_sem", "group": "过程结构", "name_zh": "因果结构方程（SEM）", "name_en": "Causal SEM",
     "desc_zh": "按结构方程生成数据，故障从根因变量沿因果边传播到下游。这里提供“因果数据集”页的几个模板；"
                "要自己画图、改方程，请到“因果数据集”页。",
     "desc_en": "Structural equations; a fault propagates from its root along causal edges. Templates from the Causal page.",
     "refs": ["pearl"], "charts_zh": "多元控制图 + 因果根因定位", "viz": "dag",
     "params": [_P("template", "因果模板", "Template", "chain", kind="choice", choices=_causal_template_choices())],
     "faults": CAUSAL_FAULTS, "default_fault": {"type": "mean_shift", "delta": 2.0}},
]
BY_KEY = {s["key"]: s for s in STRUCTURES}


def _fault_param_list(ftype: str) -> List[Dict[str, Any]]:
    out = [_P("delta", "幅度 δ", "Size δ", 1.0, -100, 100), _P("tau", "故障起点 τ", "Change point τ", 100, 1, None, "int")]
    if ftype in ("drift", "quad_drift", "exp_drift"):
        out.append(_P("drift_period", "漂移周期", "Drift period", 50.0, 1, 1e6))
    if ftype == "cyclic":
        out.append(_P("period", "周期", "Period", 20.0, 2, 1e6))
    if ftype == "spike":
        out.append(_P("spike_prob", "每步出现概率", "Probability per step", 0.05, 0, 1))
    if ftype == "mixture":
        out.append(_P("mix_prob", "来自偏移总体的概率", "Mixture probability", 0.5, 0, 1))
    if ftype == "ar_change":
        out = [out[1], _P("phi_new", "新的 AR 系数", "New AR coefficient", 0.0, -0.99, 0.99)]
    if ftype == "corr_change":
        out = [out[1], _P("corr_new", "新的相关系数", "New correlation", 0.0, -0.99, 0.99)]
    if ftype == "sequential":
        out.append(_P("seq_gap", "相邻变量间隔（步）", "Gap between variables", 20, 1, 1e6, "int"))
    return out


def catalog_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    items = []
    for s in STRUCTURES:
        it = {k: v for k, v in s.items() if k != "refs"}
        it["refs"] = [{"key": r, "text": REFS[r]} for r in s["refs"]]
        it["faults"] = list(s["faults"])
        if s["key"] == "causal_sem":
            it["templates"] = [{"key": t["key"], "name": t["name"], "name_en": t.get("name_en", t["name"])} for t in causal.TEMPLATES]
        items.append(it)
    faults = {t: {"name_zh": FAULT_NAMES[t][0], "name_en": FAULT_NAMES[t][1], "hint_zh": FAULT_HINTS.get(t, ""),
                  "params": _fault_param_list(t)} for t in FAULT_NAMES if t != "none"}
    return {"structures": items, "faults": faults, "limits": LIMITS}


# ====================================================================== 参数解析
def _structure(req: Dict[str, Any]) -> Dict[str, Any]:
    key = req.get("structure")
    if key not in BY_KEY:
        raise InputError("请选择一种预设结构")
    return BY_KEY[key]


def _params(s: Dict[str, Any], raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    out: Dict[str, Any] = {}
    for p in s["params"]:
        if p["kind"] == "choice":
            v = raw.get(p["key"], p["default"])
            if v not in p["choices"]:
                raise InputError(f"{p['label_zh']} 须为 {', '.join(p['choices'])} 之一")
            out[p["key"]] = v
            continue
        kind = int if p["kind"] == "int" else float
        try:
            out[p["key"]] = _num({p["key"]: raw.get(p["key"], p["default"])}, p["key"], p["default"], p["lo"], p["hi"], kind)
        except InputError as e:
            raise InputError(f"{p['label_zh']}：{e}")
    if s["key"] == "linear_profile" and not out["x_max"] > out["x_min"]:
        raise InputError("x 最大值须大于 x 最小值")
    if s["key"] == "mvn_cs" and not -1.0 / (out["p"] - 1) < out["rho"]:
        raise InputError(f"等相关时 ρ 须大于 −1/(p−1) = {-1.0 / (out['p'] - 1):.3f}，协方差矩阵才正定")
    if s["key"] == "mvn_block":
        if out["blocks"] > out["p"]:
            raise InputError("组数不能多于变量个数")
        _chol(_cov(s, out), "分块相关矩阵不正定：请让组间相关 ρ_out 小于组内相关 ρ_in，或减小 |ρ_out|")
    return out


def _int_list(v: Any, p: int) -> Optional[List[int]]:
    if v is None or v == [] or v == "":
        return None
    if not isinstance(v, (list, tuple)) or len(v) > p:
        raise InputError("指定变量须为下标列表")
    out = []
    for a in v:
        if isinstance(a, bool) or not isinstance(a, (int, float)) or a != a or int(a) != a or not 0 <= int(a) < p:
            raise InputError(f"指定变量的下标须为 0–{p - 1} 之间的整数（0 起算）")
        if int(a) not in out:
            out.append(int(a))
    return out


def _fault(s: Dict[str, Any], raw: Any, n: int, p: int, names: List[str]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or raw.get("type") in (None, "", "none"):
        return None
    ftype = raw["type"]
    if ftype not in s["faults"]:
        raise InputError(f"“{s['name_zh']}”不支持故障类型 {FAULT_NAMES.get(ftype, (ftype,))[0]}")
    g = lambda k, d, lo=None, hi=None, kind=float: _num({k: raw.get(k, d)}, k, d, lo, hi, kind)  # noqa: E731
    f = {"type": ftype, "delta": g("delta", 1.0, -100, 100), "tau": g("tau", max(1, n // 2), 1, n, int),
         "drift_period": g("drift_period", 50.0, 1, 1e6), "period": g("period", 20.0, 2, 1e6),
         "spike_prob": g("spike_prob", 0.05, 0, 1), "mix_prob": g("mix_prob", 0.5, 0, 1),
         "phi_new": g("phi_new", 0.0, -0.99, 0.99), "corr_new": g("corr_new", 0.0, -0.99, 0.99),
         "seq_gap": g("seq_gap", 20, 1, 1e6, int)}
    if ftype in ("sd_scale",) and f["delta"] <= -1:
        raise InputError("标准差放大故障要求 δ > −1")
    if ftype == "variance_scale" and f["delta"] <= -1:
        raise InputError("方差放大故障要求 δ > −1")
    if ftype == "meas_error" and f["delta"] < 0:
        raise InputError("测量误差标准差 δ 须 ≥ 0")
    if s["viz"] in ("layers", "dag"):
        root = raw.get("root") or (s.get("default_fault") or {}).get("root") or names[0]
        roots = root if isinstance(root, list) else [root]
        for r in roots:
            if r not in names:
                raise InputError(f"故障根因「{r}」不是这个结构里的变量")
        f["root"] = roots
        mode = raw.get("mode") or "propagate"
        if mode not in ("propagate", "sensor"):
            raise InputError("故障方式须为 propagate 或 sensor")
        f["mode"] = mode
        return f
    vars_ = _int_list(raw.get("vars"), p)
    if ftype in ("sparse_shift", "sequential") and not vars_:
        raise InputError("这种故障需要指定至少一个变量")
    if p == 1:
        vars_ = [0]
    f["vars"] = vars_ if vars_ else ([0] if ftype in MEANLIKE else list(range(p)))
    if ftype == "corr_change":
        f["vars"] = list(range(p))
    return f


# ====================================================================== 生成
def _cov(s: Dict[str, Any], prm: Dict[str, Any], rho: Optional[float] = None) -> np.ndarray:
    p = int(prm["p"])
    i = np.arange(p)
    if s["key"] == "mvn_cs":
        r = prm["rho"] if rho is None else rho
        C = np.full((p, p), r)
    elif s["key"] in ("mvn_toeplitz", "hd_sparse"):
        r = prm["rho"] if rho is None else rho
        C = r ** np.abs(i[:, None] - i[None, :]).astype(float)
    else:  # mvn_block
        r_in = prm["rho_in"] if rho is None else rho
        b = np.array_split(i, int(prm["blocks"]))
        lab = np.empty(p, int)
        for k, idx in enumerate(b):
            lab[idx] = k
        C = np.where(lab[:, None] == lab[None, :], r_in, prm["rho_out"])
    np.fill_diagonal(C, 1.0)
    return C


def _chol(C: np.ndarray, msg: str) -> np.ndarray:
    try:
        return np.linalg.cholesky(C)
    except np.linalg.LinAlgError:
        raise InputError(msg)


def _std_noise(key: str, prm: Dict[str, Any], rng: np.random.Generator, n: int) -> np.ndarray:
    """均值 0、方差 1 的非正态噪声。"""
    if key == "nonnormal_gamma":
        k = prm["shape"]
        return (rng.gamma(k, 1.0, n) - k) / math.sqrt(k)
    if key == "nonnormal_t":
        df = prm["df"]
        return rng.standard_t(df, n) / math.sqrt(df / (df - 2))
    if key == "nonnormal_lognormal":
        s = prm["s"]
        m, v = math.exp(s * s / 2), (math.exp(s * s) - 1) * math.exp(s * s)
        return (rng.lognormal(0.0, s, n) - m) / math.sqrt(v)
    return rng.standard_normal(n)


def _arma(a: np.ndarray, phi: np.ndarray, theta: float = 0.0) -> np.ndarray:
    """x_t = φ_t x_{t−1} + a_t − θ a_{t−1}（φ 可随时间变化，用于自相关改变故障）。"""
    x = np.empty_like(a)
    prev_x, prev_a = 0.0, 0.0
    for t in range(a.size):
        prev_x = phi[t] * prev_x + a[t] - theta * prev_a
        prev_a = a[t]
        x[t] = prev_x
    return x


def _arma_var(phi: float, theta: float) -> float:
    return (1 + theta * theta - 2 * phi * theta) / (1 - phi * phi)


def _g(f: Dict[str, Any], n: int, frng: np.random.Generator) -> np.ndarray:
    """均值类故障的时间形状 g(t)（t ≥ τ），乘以 δ 后加到受影响变量上。"""
    g = np.zeros(n)
    s = f["tau"] - 1
    k = np.arange(1, n - s + 1, dtype=float)
    t = f["type"]
    if t in ("mean_shift", "sparse_shift", "sequential"):
        g[s:] = 1.0
    elif t == "drift":
        g[s:] = k / f["drift_period"]
    elif t == "quad_drift":
        g[s:] = (k / f["drift_period"]) ** 2
    elif t == "exp_drift":
        g[s:] = np.expm1(np.minimum(k / f["drift_period"], 50.0))
    elif t == "cyclic":
        g[s:] = np.sin(2 * np.pi * k / f["period"])
    elif t == "sawtooth":
        g[s:] = np.where((k - 1) % 2 == 0, 1.0, -1.0)
    elif t == "spike":
        hit = frng.random(n - s) < f["spike_prob"]
        g[s:] = hit * np.where(frng.random(n - s) < 0.5, -1.0, 1.0)
    elif t == "mixture":
        g[s:] = (frng.random(n - s) < f["mix_prob"]).astype(float)
    return g


def _onsets(f: Optional[Dict[str, Any]], names: List[str]) -> Dict[str, int]:
    if not f:
        return {}
    if f["type"] == "sequential":
        return {names[v]: f["tau"] + i * f["seq_gap"] for i, v in enumerate(f["vars"])}
    return {names[v]: f["tau"] for v in f["vars"]}


def _apply_noise_faults(X: np.ndarray, f: Optional[Dict[str, Any]], mu: np.ndarray, sd: np.ndarray, n: int,
                        frng: np.random.Generator) -> np.ndarray:
    """在“均值 + 结构化噪声”的观测上施加均值类、尺度类和测量误差故障。X 形状 (n, p)。"""
    if not f or f["type"] in ("corr_change", "ar_change"):
        return X
    X = X.copy()
    s = f["tau"] - 1
    t = f["type"]
    if t in ("sd_scale", "variance_scale"):
        fac = (1 + f["delta"]) if t == "sd_scale" else math.sqrt(1 + f["delta"])
        for v in f["vars"]:
            X[s:, v] = mu[v] + (X[s:, v] - mu[v]) * fac
        return X
    if t == "meas_error":
        for v in f["vars"]:
            X[s:, v] += f["delta"] * sd[v] * frng.standard_normal(n - s)
        return X
    g = _g(f, n, frng)
    for i, v in enumerate(f["vars"]):
        gi = g
        if t == "sequential":
            gi = g.copy()
            gi[: min(n, s + i * f["seq_gap"])] = 0.0
        X[:, v] += f["delta"] * sd[v] * gi
    return X


def _names(s: Dict[str, Any], prm: Dict[str, Any]) -> List[str]:
    k = s["key"]
    if k in ("mvn_cs", "mvn_toeplitz", "mvn_block", "hd_sparse"):
        return [f"x{j + 1}" for j in range(int(prm["p"]))]
    if k == "te_like":
        return [v for _, _, vs in TE_LAYERS for v in vs]
    if k == "causal_sem":
        return list(causal.parse_text(_template(prm["template"])["text"]).names)
    if k == "poisson":
        return ["count"]
    if k == "binomial":
        return ["defectives"]
    if k in ("linear_profile", "nonlinear_profile"):
        return ["b0_hat", "b1_hat", "sd_hat"] if k == "linear_profile" else ["mean_hat", "mid_hat", "sd_hat"]
    return ["x"]


def _template(key: str) -> Dict[str, Any]:
    for t in causal.TEMPLATES:
        if t["key"] == key:
            return t
    raise InputError("没有这个因果模板")


def _profile_x(s: Dict[str, Any], prm: Dict[str, Any]) -> np.ndarray:
    if s["key"] == "linear_profile":
        return np.linspace(prm["x_min"], prm["x_max"], int(prm["points"]))
    return np.linspace(0.0, 1.0, int(prm["points"]))


def _profile_mean(s: Dict[str, Any], prm: Dict[str, Any], x: np.ndarray) -> np.ndarray:
    if s["key"] == "linear_profile":
        return prm["b0"] + prm["b1"] * x
    return prm["amp"] / (1 + np.exp(-prm["k"] * (x - prm["x0"])))


def _bump(s: Dict[str, Any], prm: Dict[str, Any], x: np.ndarray) -> np.ndarray:
    c = prm.get("x0", 0.5)
    return np.exp(-0.5 * ((x - c) / 0.12) ** 2)


def generate(s: Dict[str, Any], prm: Dict[str, Any], n: int, seed: int, f: Optional[Dict[str, Any]],
             burn_in: int = 200) -> Dict[str, Any]:
    """返回 {columns, names（受监控的变量）, onset, warnings, extra}。同一种子下有无故障共用同一组基础随机数。"""
    key = s["key"]
    rng = np.random.default_rng(seed)
    frng = np.random.default_rng([seed, 7919])
    names = _names(s, prm)
    cols: "OrderedDict[str, Any]" = OrderedDict()
    cols["t"] = np.arange(1, n + 1, dtype=float)
    warnings: List[str] = []
    extra: Dict[str, Any] = {}
    onset = _onsets(f, names) if f and s["viz"] not in ("layers", "dag") else {}

    if s["viz"] in ("layers", "dag"):
        text = TE_TEXT if key == "te_like" else _template(prm["template"])["text"]
        cf = None
        if f:
            cf = [{"root": r, "type": f["type"], "delta": f["delta"], "tau": f["tau"],
                   "period": f["period"] if f["type"] == "cyclic" else f["drift_period"], "prob": f["spike_prob"] or 0.05,
                   "mode": f.get("mode", "propagate")} for r in f["root"]]
        try:
            r = causal.simulate(causal.parse_text(text), n, seed, burn_in, cf)
        except CausalError as e:
            raise InputError(str(e))
        for nm in names:
            cols[nm] = r["columns"][nm]
        onset = {k: int(v) for k, v in r["onset"].items()}
        warnings += r["warnings"]
        extra["model"] = r["model"]
    elif key in ("iid_normal", "ar1", "ar1_noise", "arma11", "nonnormal_gamma", "nonnormal_t", "nonnormal_lognormal"):
        mu, sd = prm["mu"], prm["sigma"]
        if key.startswith("nonnormal") or key == "iid_normal":
            z = _std_noise(key, prm, rng, n)
        elif key == "ar1":
            a = rng.standard_normal(n + burn_in)
            phi = np.full(n + burn_in, prm["phi"])
            scale = np.full(n + burn_in, math.sqrt(1 - prm["phi"] ** 2))
            if f and f["type"] == "ar_change":
                st = burn_in + f["tau"] - 1
                phi[st:] = f["phi_new"]
                scale[st:] = math.sqrt(1 - f["phi_new"] ** 2)
            z = _arma(a * scale, phi)[burn_in:]
        elif key == "ar1_noise":
            phi, psi = prm["phi"], prm["psi"]
            a = rng.standard_normal(n + burn_in) * math.sqrt(1 - phi * phi)
            e = rng.standard_normal(n)
            z = math.sqrt(psi) * _arma(a, np.full(n + burn_in, phi))[burn_in:] + math.sqrt(1 - psi) * e
        else:  # arma11
            phi, th = prm["phi"], prm["theta"]
            a = rng.standard_normal(n + burn_in) / math.sqrt(_arma_var(phi, th))
            z = _arma(a, np.full(n + burn_in, phi), th)[burn_in:]
        X = (mu + sd * z)[:, None]
        X = _apply_noise_faults(X, f, np.array([mu]), np.array([sd]), n, frng)
        cols["x"] = X[:, 0]
    elif key in ("mvn_cs", "mvn_toeplitz", "mvn_block", "hd_sparse"):
        p = int(prm["p"])
        C = _cov(s, prm)
        L = _chol(C, "相关矩阵不正定，请调整 ρ")
        Z = rng.standard_normal((n, p))
        X = Z @ L.T
        if f and f["type"] == "corr_change":
            try:
                C2 = _cov(s, prm, f["corr_new"])
                L2 = _chol(C2, "新的相关系数使相关矩阵不正定，请换一个值")
                if key == "mvn_cs" and not -1.0 / (p - 1) < f["corr_new"]:
                    raise InputError(f"等相关时新的 ρ 须大于 {-1.0 / (p - 1):.3f}")
            except InputError:
                raise
            st = f["tau"] - 1
            X[st:] = Z[st:] @ L2.T
            extra["corr_after"] = C2
        X = _apply_noise_faults(X, f, np.zeros(p), np.ones(p), n, frng)
        for j, nm in enumerate(names):
            cols[nm] = X[:, j]
        extra["corr"] = C
    elif key == "poisson":
        lam = np.full(n, prm["lam"])
        if f:
            lam = np.maximum(lam + f["delta"] * math.sqrt(prm["lam"]) * _g(f, n, frng), 0.0)
        cols["count"] = rng.poisson(lam).astype(float)
    elif key == "binomial":
        m, p0 = int(prm["n_trials"]), prm["p"]
        pp = np.full(n, p0)
        if f:
            pp = np.clip(pp + f["delta"] * math.sqrt(p0 * (1 - p0) / m) * _g(f, n, frng), 0.0, 1.0)
        d = rng.binomial(m, pp).astype(float)
        cols["defectives"] = d
        cols["prop"] = d / m
    else:  # 廓线
        x = _profile_x(s, prm)
        base = _profile_mean(s, prm, x)
        sig = prm["sigma"]
        E = rng.standard_normal((n, x.size)) * sig
        Y = base[None, :] + E
        if f:
            st = f["tau"] - 1
            if f["type"] == "sd_scale":
                Y[st:] = base[None, :] + E[st:] * (1 + f["delta"])
            elif f["type"] == "profile_slope":
                Y[st:] += f["delta"] * sig * x[None, :]
            elif f["type"] == "profile_shape":
                Y[st:] += f["delta"] * sig * _bump(s, prm, x)[None, :]
            else:  # mean_shift / drift：截距（整体水平）变化
                Y += f["delta"] * sig * _g(f, n, frng)[:, None]
        for j in range(x.size):
            cols[f"y{j + 1}"] = Y[:, j]
        Xd = np.column_stack([np.ones_like(x), x])
        if s["key"] == "linear_profile":
            B, *_ = np.linalg.lstsq(Xd, Y.T, rcond=None)
            res = Y - (Xd @ B).T
            cols["b0_hat"], cols["b1_hat"] = B[0], B[1]
            cols["sd_hat"] = np.sqrt((res ** 2).sum(axis=1) / max(x.size - 2, 1))
        else:
            mid = np.abs(x - prm["x0"]) <= 0.15
            if not mid.any():
                mid = np.zeros_like(x, bool)
                mid[x.size // 2] = True
            cols["mean_hat"] = Y.mean(axis=1)
            cols["mid_hat"] = Y[:, mid].mean(axis=1)
            cols["sd_hat"] = (Y - base[None, :]).std(axis=1, ddof=1)
        extra["x"] = x
        if f:
            onset = {nm: f["tau"] for nm in names}
            if f["type"] == "sd_scale":
                onset = {"sd_hat": f["tau"]}
            elif f["type"] == "profile_slope":
                onset = {"b0_hat": f["tau"], "b1_hat": f["tau"]}
            elif f["type"] == "profile_shape":
                onset = {"mean_hat": f["tau"], "mid_hat": f["tau"]}
            elif s["key"] == "linear_profile":
                onset = {"b0_hat": f["tau"]}
            else:
                onset = {"mean_hat": f["tau"], "mid_hat": f["tau"]}
    if f:
        lab = np.zeros(n)
        lab[f["tau"] - 1:] = 1.0
        cols["fault"] = lab
    return {"columns": cols, "names": names, "onset": onset, "warnings": list(dict.fromkeys(warnings)), "extra": extra}


# ====================================================================== 结构图示（数值）
def _r(v, d=4):
    return round(float(v), d) if math.isfinite(v) else None


def _arr(a, d=4) -> List[Any]:
    return [_r(v, d) for v in np.asarray(a, float).ravel()]


def _acf_ts(key: str, prm: Dict[str, Any], lags: int = 15, phi_over: Optional[float] = None) -> List[float]:
    if key == "ar1":
        phi = prm["phi"] if phi_over is None else phi_over
        return [phi ** k for k in range(lags + 1)]
    if key == "ar1_noise":
        return [1.0] + [prm["psi"] * prm["phi"] ** k for k in range(1, lags + 1)]
    if key == "arma11":
        phi, th = prm["phi"], prm["theta"]
        r1 = (1 - phi * th) * (phi - th) / (1 + th * th - 2 * phi * th)
        return [1.0] + [r1 * phi ** (k - 1) for k in range(1, lags + 1)]
    return [1.0] + [0.0] * lags


def _std_pdf(key: str, prm: Dict[str, Any], z: np.ndarray) -> np.ndarray:
    """标准化（均值 0、方差 1）后的密度。"""
    if key == "nonnormal_gamma":
        k = prm["shape"]
        y = z * math.sqrt(k) + k
        with np.errstate(all="ignore"):
            out = np.where(y > 0, np.exp((k - 1) * np.log(np.maximum(y, 1e-300)) - y - math.lgamma(k)), 0.0) * math.sqrt(k)
        return np.minimum(out, 5.0)
    if key == "nonnormal_t":
        df = prm["df"]
        c = math.sqrt(df / (df - 2))
        y = z * c
        logc = math.lgamma((df + 1) / 2) - math.lgamma(df / 2) - 0.5 * math.log(df * math.pi)
        return np.exp(logc - (df + 1) / 2 * np.log1p(y * y / df)) * c
    if key == "nonnormal_lognormal":
        s = prm["s"]
        m, v = math.exp(s * s / 2), (math.exp(s * s) - 1) * math.exp(s * s)
        y = z * math.sqrt(v) + m
        with np.errstate(all="ignore"):
            out = np.where(y > 0, np.exp(-0.5 * (np.log(np.maximum(y, 1e-300)) / s) ** 2) / (np.maximum(y, 1e-300) * s * math.sqrt(2 * math.pi)), 0.0)
        return np.minimum(out * math.sqrt(v), 5.0)
    return np.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


def _pmf(kind: str, prm: Dict[str, Any], shift: float) -> Tuple[List[int], List[float], List[float]]:
    if kind == "poisson":
        lam0 = prm["lam"]
        lam1 = max(lam0 + shift * math.sqrt(lam0), 0.0)
        hi = int(max(lam1, lam0) + 5 * math.sqrt(max(lam1, lam0)) + 5)
        lo = max(0, int(lam0 - 5 * math.sqrt(lam0) - 2))
        hi = min(hi, lo + 80)
        ks = list(range(lo, hi + 1))
        f = lambda lam, k: math.exp(k * math.log(lam) - lam - math.lgamma(k + 1)) if lam > 0 else float(k == 0)  # noqa: E731
        return ks, [f(lam0, k) for k in ks], [f(lam1, k) for k in ks]
    m, p0 = int(prm["n_trials"]), prm["p"]
    p1 = min(max(p0 + shift * math.sqrt(p0 * (1 - p0) / m), 0.0), 1.0)
    sd = math.sqrt(m * max(p0, p1) * (1 - min(p0, p1)))
    lo = max(0, int(m * min(p0, p1) - 5 * sd - 2))
    hi = min(m, int(m * max(p0, p1) + 5 * sd + 3), lo + 80)
    ks = list(range(lo, hi + 1))

    def f(pp, k):
        if pp <= 0:
            return float(k == 0)
        if pp >= 1:
            return float(k == m)
        return math.exp(math.lgamma(m + 1) - math.lgamma(k + 1) - math.lgamma(m - k + 1) + k * math.log(pp) + (m - k) * math.log1p(-pp))
    return ks, [f(p0, k) for k in ks], [f(p1, k) for k in ks]


def viz_spec(s: Dict[str, Any], prm: Dict[str, Any], f: Optional[Dict[str, Any]], gen: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    key, kind = s["key"], s["viz"]
    out: Dict[str, Any] = {"kind": kind}
    if kind == "ts":
        out["acf"] = _arr(_acf_ts(key, prm))
        out["ar"] = [prm["phi"]] if key in ("ar1", "ar1_noise", "arma11") else []
        out["ma"] = [prm["theta"]] if key == "arma11" else []
        out["noise"] = key == "ar1_noise"
        if key == "ar1_noise":
            out["psi"] = prm["psi"]
        if f and f["type"] == "ar_change":
            out["acf_after"] = _arr(_acf_ts(key, prm, phi_over=f["phi_new"]))
            out["ar_after"] = [f["phi_new"]]
    elif kind == "corr":
        C = _cov(s, prm)
        p = C.shape[0]
        out["names"] = [f"x{j + 1}" for j in range(p)]
        out["matrix"] = [_arr(r, 3) for r in C]
        if f:
            out["affected"] = [out["names"][v] for v in f.get("vars") or []]
            if f["type"] == "corr_change":
                try:
                    out["matrix_after"] = [_arr(r, 3) for r in _cov(s, prm, f["corr_new"])]
                except InputError:
                    pass
    elif kind == "density":
        z = np.linspace(-4, 4, 161)
        out["z"] = _arr(z, 3)
        out["pdf"] = _arr(_std_pdf(key, prm, z))
        out["normal"] = _arr(_std_pdf("normal", prm, z))
        out["mu"], out["sigma"] = prm["mu"], prm["sigma"]
        out["note_zh"] = "已标准化为均值 0、方差 1，与标准正态（灰色虚线）比较；横轴单位为 σ。"
        if f and f["type"] in MEANLIKE:
            out["shift"] = f["delta"] if f["type"] in ("mean_shift", "sparse_shift", "sequential", "mixture") else None
    elif kind == "pmf":
        shift = f["delta"] if f and f["type"] in ("mean_shift", "mixture") else (f["delta"] if f else 0.0)
        ks, p0, p1 = _pmf(key, prm, shift if f else 0.0)
        out["k"], out["ic"] = ks, _arr(p0, 5)
        if f:
            out["oc"] = _arr(p1, 5)
            out["oc_label_zh"] = "故障后（δ 达到满幅时）"
        out["label_zh"] = "缺陷数" if key == "poisson" else f"每批 {int(prm['n_trials'])} 件中的不合格品数"
    elif kind == "profile":
        x = _profile_x(s, prm)
        base = _profile_mean(s, prm, x)
        out["x"], out["ic"] = _arr(x), _arr(base)
        out["sigma"] = prm["sigma"]
        if f:
            sig = prm["sigma"]
            if f["type"] == "profile_slope":
                oc = base + f["delta"] * sig * x
            elif f["type"] == "profile_shape":
                oc = base + f["delta"] * sig * _bump(s, prm, x)
            elif f["type"] in ("mean_shift", "drift"):
                oc = base + f["delta"] * sig
            else:
                oc = base
            out["oc"] = _arr(oc)
            out["oc_sd"] = sig * (1 + f["delta"]) if f["type"] == "sd_scale" else sig
            out["oc_label_zh"] = "故障后（漂移为一个周期后）" if f["type"] == "drift" else "故障后"
        rng = np.random.default_rng(11)
        out["samples"] = [_arr(base + prm["sigma"] * rng.standard_normal(x.size)) for _ in range(4)]
    elif kind in ("layers", "dag"):
        text = TE_TEXT if key == "te_like" else _template(prm["template"])["text"]
        m = (gen or {}).get("extra", {}).get("model") or causal.parse_text(text)
        sm = m.summary()
        out["nodes"] = sm["variables"]
        out["edges"] = [{"from": e["from"], "to": e["to"], "lag": e.get("lag", 0),
                         "coef": e.get("coef")} for e in sm["edges"]]
        out["layout"] = sm["layout"]
        if kind == "layers":
            out["layers"] = [{"name_zh": a, "name_en": b, "vars": vs} for a, b, vs in TE_LAYERS]
            out["labels"] = TE_LABELS
            out["note_zh"] = "简化示意：仿 TE 过程的分层结构，系数为示意值，不是真实 TE 仿真器。"
        if f:
            out["roots"] = f["root"]
            out["mode"] = f.get("mode", "propagate")
        if gen is not None:
            out["onset"] = gen["onset"]
    return out


# ====================================================================== 接口
def _common(req: Dict[str, Any], n_default: int, n_max: int):
    if not isinstance(req, dict):
        raise InputError("请求格式不对")
    s = _structure(req)
    prm = _params(s, req.get("params"))
    n = _num(req, "n", n_default, 10, n_max, int)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    names = _names(s, prm)
    p = len(names) if s["viz"] == "corr" else 1
    f = _fault(s, req.get("fault"), n, p, names)
    return s, prm, n, seed, f


def _pick_vars(names: List[str], onset: Dict[str, int], k: int) -> List[str]:
    hit = [v for v in names if v in onset]
    rest = [v for v in names if v not in onset]
    return (hit + rest)[:k]


def _corr(X: np.ndarray) -> Optional[List[List[Any]]]:
    if X.shape[0] < 3 or X.shape[1] < 2:
        return None
    with np.errstate(all="ignore"):
        C = np.corrcoef(X, rowvar=False)
    return [_arr(r, 3) for r in np.atleast_2d(C)]


def fault_desc(f: Optional[Dict[str, Any]], names: Optional[List[str]] = None) -> str:
    if not f:
        return "无故障"
    nm = FAULT_NAMES.get(f["type"], (f["type"],))[0]
    parts = [nm]
    if f["type"] not in ("corr_change", "ar_change"):
        parts.append(f"δ={f['delta']:g}")
    parts.append(f"τ={f['tau']}")
    if f.get("root"):
        parts.append("根因 " + "、".join(f["root"]) + ("（传感器）" if f.get("mode") == "sensor" else ""))
    elif names and f.get("vars") is not None and len(names) > 1 and len(f["vars"]) < len(names):
        parts.append("变量 " + "、".join(names[v] for v in f["vars"][:6]) + ("…" if len(f["vars"]) > 6 else ""))
    return "，".join(parts)


def preview_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """结构图示 + 同一种子下有 / 无故障的小样本（默认 200 点，最多 1000 点）。"""
    s, prm, n, seed, f = _common(req, 200, LIMITS["preview_n"])
    g1 = generate(s, prm, n, seed, f)
    g0 = generate(s, prm, n, seed, None) if f else g1
    shown = _pick_vars(g1["names"], g1["onset"], LIMITS["show_vars"])
    out = {"structure": s["key"], "n": n, "seed": seed, "viz": viz_spec(s, prm, f, g1),
           "sample": {"t": list(range(1, n + 1)), "vars": shown,
                      "series": {v: _arr(g1["columns"][v]) for v in shown},
                      "ic": {v: _arr(g0["columns"][v]) for v in shown} if f else None,
                      "tau": f["tau"] if f else None, "onset": g1["onset"], "total_vars": len(g1["names"])},
           "fault_desc": fault_desc(f, g1["names"]), "warnings": g1["warnings"]}
    if s["viz"] == "profile":
        Ys = [k for k in g1["columns"] if k.startswith("y") and k[1:].isdigit()]
        idx = [0, 1] + ([f["tau"] - 1, min(n - 1, f["tau"])] if f else [n // 2, n // 2 + 1])
        out["viz"]["rows"] = [{"t": i + 1, "after": bool(f and i + 1 >= f["tau"]),
                               "y": _arr([g1["columns"][k][i] for k in Ys])} for i in idx if 0 <= i < n]
    if s["viz"] == "corr" and f and f["type"] == "corr_change":
        X = np.column_stack([g1["columns"][v] for v in g1["names"][:12]])
        out["sample"]["corr_before"] = _corr(X[: f["tau"] - 1])
        out["sample"]["corr_after"] = _corr(X[f["tau"] - 1:])
        out["sample"]["corr_names"] = g1["names"][:12]
    return out


def simulate_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """生成数据集并存入仓库；元信息里保存结构、参数、故障、种子和出处，可精确重现。"""
    from .store import STORE, DataError
    s, prm, n, seed, f = _common(req, 500, LIMITS["n"])
    g = generate(s, prm, n, seed, f)
    fd = fault_desc(f, g["names"])
    name = str(req.get("name") or f"预设结构：{s['name_zh']}，{fd}")[:80]
    meta = {"generator": "structure", "structure": s["key"], "structure_name": s["name_zh"], "params": dict(prm),
            "fault": fd, "fault_spec": f, "tau": f["tau"] if f else None, "onset": g["onset"], "variables": g["names"],
            "seed": seed, "n": n, "references": "；".join(REFS[r] for r in s["refs"]),
            "request": {"structure": s["key"], "params": dict(prm), "fault": req.get("fault"), "n": n, "seed": seed},
            "labels": "fault=1 表示故障已开始（t≥τ）",
            "note": "用同样的结构、参数、故障和种子可精确重现本数据集"}
    if s["viz"] == "profile":
        meta["x"] = _arr(_profile_x(s, prm))
        meta["layout"] = "每行一条廓线：y1…ym 是在 x 各点的观测，另附拟合的截距 / 斜率（或整体水平、中段水平）和残差标准差"
    try:
        ds = STORE.add(name, g["columns"], "simulated", meta)
    except DataError as e:
        raise InputError(str(e))
    return {"dataset": ds.info(), "datasets": STORE.list(), "warnings": g["warnings"], "onset": g["onset"]}


# ---------------------------------------------------------------------- 已生成数据集的故障视图
def _downsample(n: int, k: int) -> np.ndarray:
    if n <= k:
        return np.arange(n)
    return np.unique(np.linspace(0, n - 1, k).round().astype(int))


def _sim_affected(meta: Dict[str, Any], names: List[str]) -> Dict[str, int]:
    """“模拟与 ARL”页生成的数据：按保存的请求算出每个变量的受影响起点。"""
    from . import api
    req = meta.get("request") or {}
    try:
        process = api.parse_process(req.get("process") or {})
        f = api.parse_fault(req.get("fault") or {}, process=process)
    except Exception:
        return {}
    return _sim_onset(process, f, names)


def _sim_onset(process, f, names: List[str]) -> Dict[str, int]:
    from ..engine.process import MEAN_FAULTS
    if f.type == "none":
        return {}
    p = process.dim
    if f.type == "sequential" and f.vars:
        return {names[v]: f.tau + i * f.seq_gap for i, v in enumerate(f.vars) if v < len(names)}
    if f.vars is not None:
        idx = list(f.vars)
    elif f.type in MEAN_FAULTS and p > 1:
        idx = [0] if process.shift_dir == "first" else list(range(p))
    else:
        idx = list(range(p))
    return {names[v]: f.tau for v in idx if v < len(names)}


def dataset_view_api(req: Dict[str, Any]) -> Dict[str, Any]:
    from .store import STORE, DataError
    try:
        ds = STORE.get(req.get("dataset"))
    except DataError as e:
        raise InputError(str(e))
    meta = ds.meta or {}
    skip = {"t", "fault", "fault_type", "root_cause", "affected"}
    names = [c for c in ds.columns if ds.is_numeric(c) and c not in skip]
    gen = meta.get("generator")
    tau, onset = meta.get("tau"), dict(meta.get("onset") or {})
    viz = None
    if gen == "structure" and meta.get("structure") in BY_KEY:
        s = BY_KEY[meta["structure"]]
        try:
            prm = _params(s, meta.get("params"))
            vn = _names(s, prm)
            f = _fault(s, (meta.get("request") or {}).get("fault"), ds.rows, len(vn) if s["viz"] == "corr" else 1, vn)
            viz = viz_spec(s, prm, f, {"onset": onset, "extra": {}})
            names = [v for v in vn if v in ds.columns] or names
        except InputError:
            viz = None
    elif gen == "causal_sem":
        faults = meta.get("fault") or []
        tau = min((x.get("tau", 0) for x in faults), default=None) if faults else None
        try:
            sm = causal.parse_text(meta.get("model_text") or "").summary()
            viz = {"kind": "dag", "nodes": sm["variables"], "layout": sm["layout"],
                   "edges": [{"from": e["from"], "to": e["to"], "lag": e.get("lag", 0), "coef": e.get("coef")} for e in sm["edges"]],
                   "roots": meta.get("roots") or [], "onset": onset,
                   "mode": faults[0].get("mode", "propagate") if faults else "propagate"}
            names = [v for v in sm["variables"] if v in ds.columns] or names
        except CausalError:
            viz = None
    elif ds.source == "simulated" and isinstance(meta.get("request"), dict):
        onset = _sim_affected(meta, names)
    if not names:
        raise InputError("这个数据集没有数值列")
    shown = _pick_vars(names, onset, LIMITS["view_vars"])
    idx = _downsample(ds.rows, LIMITS["view_points"])
    out = {"dataset": ds.id, "name": ds.name, "rows": ds.rows, "tau": tau, "onset": onset, "vars": shown,
           "total_vars": len(names), "t": [int(i) + 1 for i in idx],
           "series": {v: _arr(ds.numeric(v)[idx]) for v in shown}, "viz": viz,
           "fault": meta.get("fault") if isinstance(meta.get("fault"), str) else None}
    if tau and len(names) > 1 and 3 < tau < ds.rows - 3:
        cn = names[:12]
        out["corr_names"] = cn
        out["corr_before"] = _corr(np.column_stack([ds.numeric(v)[: tau - 1] for v in cn]))
        out["corr_after"] = _corr(np.column_stack([ds.numeric(v)[tau - 1:] for v in cn]))
    return out


# ---------------------------------------------------------------------- “模拟与 ARL”页：当前过程与故障的预览
def fault_preview_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """同一种子下无故障 / 有故障两条样本路径（与“单条路径演示”的生成方式一致），以及受影响变量与故障前后相关。"""
    from . import api
    from ..engine.path import simulate_path
    from ..engine.process import IC
    process = api.parse_process(req.get("process") or {})
    f = api.parse_fault(req.get("fault") or {}, process=process)
    tau = f.tau if f.type != "none" else None
    default_n = min(max((tau or 100) + max((tau or 100) // 2, 80), 120), 2000)
    n = _num(req, "n", default_n, 20, 2000, int)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    try:
        x1 = simulate_path(process, n, seed, f)
        x0 = simulate_path(process, n, seed, IC) if f.type != "none" else x1
    except ValueError as e:
        raise InputError(str(e))
    X1 = x1[:, None] if x1.ndim == 1 else x1
    X0 = x0[:, None] if x0.ndim == 1 else x0
    p = X1.shape[1]
    names = ["x"] if p == 1 else [f"x{j + 1}" for j in range(p)]
    onset = _sim_onset(process, f, names)
    shown = _pick_vars(names, onset, LIMITS["show_vars"])
    out = {"n": n, "seed": seed, "tau": tau, "onset": onset, "vars": shown, "total_vars": p,
           "t": list(range(1, n + 1)),
           "series": {v: _arr(X1[:, names.index(v)]) for v in shown},
           "ic": {v: _arr(X0[:, names.index(v)]) for v in shown} if f.type != "none" else None,
           "fault_desc": "无故障" if f.type == "none" else
           "，".join([FAULT_NAMES.get(f.type, (f.type,))[0]]
                    + ([] if f.type in ("corr_change", "ar_change", "shape_change") else [f"δ={f.delta:g}"])
                    + [f"τ={f.tau}"])}
    out["process_viz"] = process_viz(process, f)
    if p > 1:
        out["corr_names"] = names[:12]
        out["corr_theory"] = [_arr(r, 3) for r in process.covariance()[:12, :12]]
        if f.type == "corr_change":
            from dataclasses import replace
            try:
                out["corr_theory_after"] = [_arr(r, 3) for r in replace(process, corr=f.corr_new).covariance()[:12, :12]]
            except ValueError:
                pass
        if tau and 3 < tau < n - 3:
            out["corr_before"] = _corr(X1[: tau - 1, :12])
            out["corr_after"] = _corr(X1[tau - 1:, :12])
    return out


def process_viz(process, f=None) -> Dict[str, Any]:
    """“模拟与 ARL”页当前过程的结构图示：多元 → 相关热图 / 网络图；AR(1) → 滞后依赖与 ACF；非正态 → 密度对比。"""
    from dataclasses import replace
    if process.dim > 1:
        p = process.dim
        out = {"kind": "corr", "names": [f"x{j + 1}" for j in range(p)],
               "matrix": [_arr(r, 3) for r in process.covariance()]}
        if f is not None and f.type == "corr_change":
            try:
                out["matrix_after"] = [_arr(r, 3) for r in replace(process, corr=f.corr_new).covariance()]
            except ValueError:
                pass
        if process.model == "ar1":
            out["note_zh"] = f"每个变量还带 AR(1) 自相关 φ = {process.phi:g}。"
        return out
    if process.noise != "normal":
        key = {"t": "nonnormal_t", "gamma": "nonnormal_gamma", "lognormal": "nonnormal_lognormal"}[process.noise]
        prm = {"df": process.df, "shape": process.gamma_shape, "s": process.lognorm_sigma}
        z = np.linspace(-4, 4, 161)
        return {"kind": "density", "z": _arr(z, 3), "pdf": _arr(_std_pdf(key, prm, z)), "normal": _arr(_std_pdf("normal", prm, z)),
                "note_zh": "噪声已标准化为均值 0、方差 1，与标准正态（灰色虚线）比较。"
                           + (f" 另带 AR(1) 自相关 φ = {process.phi:g}。" if process.model == "ar1" else "")}
    phi = process.phi if process.model == "ar1" else 0.0
    out = {"kind": "ts", "ar": [phi] if process.model == "ar1" else [], "ma": [], "acf": _arr([phi ** k for k in range(16)])}
    if f is not None and f.type == "ar_change":
        out["acf_after"] = _arr([f.phi_new ** k for k in range(16)])
        out["ar_after"] = [f.phi_new]
    return out


ROUTES: Dict[str, Any] = {
    "/api/structures/catalog": catalog_api,
    "/api/structures/preview": preview_api,
    "/api/structures/simulate": simulate_api,
    "/api/structures/dataset_view": dataset_view_api,
    "/api/fault/preview": fault_preview_api,
}
