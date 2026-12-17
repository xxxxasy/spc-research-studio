"""MEWMA 控制图 ARL 的马尔可夫链近似（Runger & Prabhu 1996）。

记号
- 观测已白化：w_t = L⁻¹(x_t − μ₀)，在控时 w_t ~ N(0, I_p)；均值偏移 μ 的非中心参数
  δ = sqrt(μᵀΣ⁻¹μ)，白化后可以旋转成只沿第 1 个坐标偏移 δ。
- z_t = λw_t + (1−λ)z_{t−1}，z_0 = 0；统计量 u_t = z_tᵀz_t / σ_z²，σ_z² = λ/(2−λ)（渐近协方差，
  与控制图库 mewma 的 limits="steady" 一致），报警规则 u_t > h。

在控（δ = 0，一维链）
    z_t/λ = w_t + (1−λ)/λ·z_{t−1} 服从均值为 (1−λ)/λ·z_{t−1} 的 N(·, I_p)，所以
    ‖z_t‖²/λ² ~ χ²_p(c)，非中心参数 c = ((1−λ)/λ)²‖z_{t−1}‖²。
    换成 u 的尺度：P(u_t ≤ x | u_{t−1} = v) = F_{χ²_p(c)}(x/(λ(2−λ)))，c = (1−λ)²v/(λ(2−λ))。
    把继续区间 [0, h] 分成 m+1 段：状态 0 为 [0, g/2]，状态 i 为 ((i−½)g, (i+½)g]，g = 2h/(2m+1)，
    代表点取各段中点 i·g（与 Runger & Prabhu 1996 第 2 节相同）。

失控（δ > 0，二维链）
    a_t = z_{1t}/σ_z（沿偏移方向）与 b_t = ‖z_{2:p,t}‖²/σ_z²（正交的 p−1 维）相互独立：
      a_t | a_{t−1} ~ N((1−λ)a_{t−1} + λδ/σ_z, λ(2−λ))，
      b_t | b_{t−1} 同上式的非中心 χ²，自由度换成 p−1。
    a 的继续区间 [−√h, √h] 分成 2m₁+1 段，b 的 [0, h] 分成 m₂+1 段；只保留 a_i² + b_j ≤ h 的状态对，
    转移概率为两个一维转移概率之积（Runger & Prabhu 1996 第 3 节）。

零状态 ARL 由 (I − Q)·ARL = 1 解出，取 z_0 = 0 所在状态。只有离散化误差，没有蒙特卡洛误差；
在控链 m ≈ 200 时与文献值相差约 0.1%，二维链在默认网格下一般在 1–2% 以内（见测试与 docs/统计方法补充.md）。

注意
- 这里的链对应稳态（渐近）协方差 λ/(2−λ)·Σ。控制图库的 mewma 用 limits="time"（精确时变协方差
  λ/(2−λ)·[1−(1−λ)^{2t}]·Σ，Lowry 等 1992 原文的另一种写法）时，开始几步的统计量更大、更早报警，
  ARL₀ 略低于本模块结果，不能直接套用；校准入口只对 steady 使用本模块。
- 只适用于参数已知、多元正态、独立观测、从第 1 个观测起的持续均值偏移。

参考文献
- Runger, G. C. & Prabhu, S. S. (1996). A Markov chain model for the multivariate exponentially
  weighted moving averages control chart. JASA 91(436): 1701–1706.
- Lowry, C. A., Woodall, W. H., Champ, C. W. & Rigdon, S. E. (1992). A multivariate exponentially
  weighted moving average control chart. Technometrics 34(1): 46–53.
- Prabhu, S. S. & Runger, G. C. (1997). Designing a multivariate EWMA control chart. JQT 29(1): 8–15.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import numpy as np

DEFAULT_STATES_IC = 200          # 在控一维链的 m（共 m+1 个状态）
DEFAULT_STATES_OC = (30, 30)     # 失控二维链的 (m₁, m₂)：a 有 2m₁+1 段，b 有 m₂+1 段
_erf = np.frompyfunc(math.erf, 1, 1)


# ====================================================================== 非中心 χ² 分布函数
def _gamma_p_table(a0: float, y: np.ndarray, n_terms: int) -> np.ndarray:
    """正则化下不完全伽马函数 P(a0 + j, y)，j = 0..n_terms−1（a0 为正整数或半整数，即 df/2）。

    起点用闭式：P(½, y) = erf(√y)，P(1, y) = 1 − e^{−y}；再用
    P(a+1, y) = P(a, y) − yᵃe^{−y}/Γ(a+1) 向上递推（对数空间算每一项，避免溢出）。
    递推是减法，绝对误差约 1e-15，作为转移概率（分布函数之差）足够。"""
    y = np.maximum(np.asarray(y, dtype=float), 0.0)
    ys = np.where(y > 0, y, 1.0)
    base = 0.5 if abs(a0 * 2 - round(a0 * 2)) < 1e-12 and int(round(a0 * 2)) % 2 == 1 else 1.0
    off = int(round(a0 - base))
    if off < 0 or abs(a0 - base - off) > 1e-12:
        raise ValueError("a0 须为正整数或半整数")
    p0 = _erf(np.sqrt(y)).astype(float) if base == 0.5 else -np.expm1(-y)
    total = n_terms + off
    a = base + np.arange(total - 1, dtype=float)
    lg = np.array([math.lgamma(v + 1.0) for v in a])
    terms = np.exp(a[:, None] * np.log(ys)[None, :] - ys[None, :] - lg[:, None])
    out = np.empty((total, y.size))
    out[0] = p0
    if total > 1:
        out[1:] = p0[None, :] - np.cumsum(terms, axis=0)
    out[:, y <= 0] = 0.0
    return np.clip(out[off:], 0.0, 1.0)


def ncx2_cdf_matrix(df: int, nc: np.ndarray, x: np.ndarray) -> np.ndarray:
    """非中心 χ²_df(nc) 在 x 处的分布函数，返回 len(nc) × len(x) 矩阵。

    F(x; df, nc) = Σ_j Pois(j; nc/2)·P(df/2 + j, x/2)（泊松混合），泊松项截断在 nc/2 + 12√(nc/2) + 30。"""
    nc = np.asarray(nc, dtype=float)
    x = np.asarray(x, dtype=float)
    half = nc / 2.0
    n_terms = int(math.ceil(float(half.max(initial=0.0)) + 12.0 * math.sqrt(float(half.max(initial=0.0))) + 30))
    j = np.arange(n_terms, dtype=float)
    lgj = np.array([math.lgamma(v + 1.0) for v in j])
    hs = np.where(half > 0, half, 1.0)
    logw = j[None, :] * np.log(hs)[:, None] - hs[:, None] - lgj[None, :]
    w = np.exp(logw)
    w[half <= 0] = 0.0
    w[half <= 0, 0] = 1.0
    table = _gamma_p_table(df / 2.0, x / 2.0, n_terms)
    return np.clip(w @ table, 0.0, 1.0)


# ====================================================================== 转移矩阵
def _norm_q(lam: float, h: float, m: int, df: int) -> Tuple[np.ndarray, np.ndarray]:
    """平方范数 b = ‖z‖²/σ_z² 的一维链（df 个自由度）：返回 (转移矩阵 Q, 代表点)。"""
    g = 2.0 * h / (2 * m + 1)
    mid = g * np.arange(m + 1)
    edges = np.concatenate(([0.0], g * (np.arange(m + 1) + 0.5)))
    s = 1.0 / (lam * (2.0 - lam))                 # σ_z²/λ²
    nc = (1.0 - lam) ** 2 * mid * s
    cdf = ncx2_cdf_matrix(df, nc, edges * s)
    q = np.diff(cdf, axis=1)
    return q, mid


def _line_q(lam: float, h: float, m1: int, delta: float) -> Tuple[np.ndarray, np.ndarray]:
    """偏移方向分量 a = z₁/σ_z 的一维链：区间 [−√h, √h] 分成 2m₁+1 段。"""
    r = math.sqrt(h)
    n = 2 * m1 + 1
    w = 2.0 * r / n
    edges = -r + w * np.arange(n + 1)
    mid = edges[:-1] + w / 2.0
    sd = math.sqrt(lam * (2.0 - lam))
    shift = lam * delta / math.sqrt(lam / (2.0 - lam))
    arg = (edges[None, :] - (1.0 - lam) * mid[:, None] - shift) / sd
    cdf = 0.5 * (1.0 + _erf(arg / math.sqrt(2.0)).astype(float))
    return np.diff(cdf, axis=1), mid


def _check_args(p: int, lam: float, h: float, delta: float) -> None:
    if not (isinstance(p, (int, np.integer)) and p >= 2):
        raise ValueError("MEWMA 马尔可夫链要求变量个数 p ≥ 2（整数）")
    if not 0 < lam <= 1:
        raise ValueError("MEWMA 需要 0 < λ ≤ 1")
    if not h > 0:
        raise ValueError("控制限 h 须为正")
    if not delta >= 0:
        raise ValueError("非中心参数 δ 须 ≥ 0")


def _arl_ic(p: int, lam: float, h: float, m: int) -> float:
    q, _ = _norm_q(lam, h, m, p)
    arl = np.linalg.solve(np.eye(m + 1) - q, np.ones(m + 1))
    return float(arl[0])


def _arl_oc(p: int, lam: float, h: float, delta: float, m1: int, m2: int) -> float:
    q1, a = _line_q(lam, h, m1, delta)
    q2, b = _norm_q(lam, h, m2, p - 1)
    inside = (a[:, None] ** 2 + b[None, :]) <= h
    ii, jj = np.nonzero(inside)
    q = q1[np.ix_(ii, ii)] * q2[np.ix_(jj, jj)]
    arl = np.linalg.solve(np.eye(ii.size) - q, np.ones(ii.size))
    start = np.nonzero((ii == m1) & (jj == 0))[0]
    return float(arl[start[0]])


def mewma_arl(p: int, lam: float, h: float, delta: float = 0.0, states: Optional[Any] = None) -> float:
    """MEWMA（稳态协方差）的零状态 ARL。

    p      变量个数（≥ 2）
    lam    平滑系数 λ
    h      控制限（统计量 z_tᵀΣ_z⁻¹z_t 的上限）
    delta  均值偏移的非中心参数 δ = sqrt(μᵀΣ⁻¹μ)；0 为在控 ARL₀
    states δ = 0 时为一维链的 m（缺省 200）；δ > 0 时为 (m₁, m₂)（缺省 (30, 30)），也可给一个整数同时作两者。
    """
    p = int(p)
    lam, h, delta = float(lam), float(h), float(delta)
    _check_args(p, lam, h, delta)
    if delta == 0.0:
        m = DEFAULT_STATES_IC if states is None else int(np.ravel(states)[0])
        if not 10 <= m <= 2000:
            raise ValueError("状态数须在 10–2000 之间")
        return _arl_ic(p, lam, h, m)
    if states is None:
        m1, m2 = DEFAULT_STATES_OC
    else:
        v = np.ravel(states).astype(int)
        m1, m2 = (int(v[0]), int(v[0])) if v.size == 1 else (int(v[0]), int(v[1]))
    if not (5 <= m1 <= 120 and 5 <= m2 <= 120):
        raise ValueError("二维链的 m₁、m₂ 须在 5–120 之间（状态总数约 (2m₁+1)(m₂+1)，太大时求解很慢）")
    return _arl_oc(p, lam, h, delta, m1, m2)


def calibrate_mewma_h(p: int, lam: float, target: float, states: Optional[int] = None,
                      tol: float = 1e-10) -> Dict[str, Any]:
    """求使在控 ARL₀ = target 的控制限 h（一维链 + 对 log ARL 求根）。"""
    from .calibrate import _solve_h
    p, lam, target = int(p), float(lam), float(target)
    _check_args(p, lam, 1.0, 0.0)
    if not target > 1:
        raise ValueError("目标 ARL₀ 须大于 1")
    m = int(states or DEFAULT_STATES_IC)
    h, it = _solve_h(lambda hh: mewma_arl(p, lam, hh, 0.0, m), target, p + 5.0 * math.sqrt(2.0 * p), tol)
    return {"h": h, "arl0": mewma_arl(p, lam, h, 0.0, m), "iterations": it, "states": m}


# ====================================================================== 与引擎的衔接
def mewma_spec(chart) -> Optional[Dict[str, Any]]:
    """ChartSpec 是控制图库的 MEWMA 时返回其参数 {lam, limits}，否则 None。"""
    if getattr(chart, "type", None) != "library" or getattr(chart, "method", None) != "mewma":
        return None
    lib = chart.library_chart()
    return {"lam": float(lib.lam), "limits": str(lib.limits)}


def mewma_markov_unsupported(process, chart) -> Optional[str]:
    """多元过程下能否用马尔可夫链：可以时返回 None，否则返回中文原因。"""
    spec = mewma_spec(chart)
    if spec is None:
        return "马尔可夫链方法在多元过程中只支持 MEWMA（稳态控制限）；其他多元控制图请用蒙特卡洛二分或随机逼近"
    if process.model != "iid":
        return "MEWMA 的马尔可夫链方法要求观测独立同分布；VAR(1) 自相关过程请用蒙特卡洛方法"
    if process.noise != "normal":
        return "MEWMA 的马尔可夫链方法只适用于多元正态噪声（ARL 只依赖 p、λ、h、δ 这一性质要求正态）"
    if spec["limits"] != "steady":
        return ("MEWMA 的马尔可夫链方法对应稳态（渐近）协方差 λ/(2−λ)·Σ；时变控制限（limits=time）"
                "请用蒙特卡洛方法")
    if chart.residual:
        return "马尔可夫链方法不支持残差图"
    return None


def calibrate_mewma_markov(process, chart, target: float, tolerance: float = 1.0,
                           states: Optional[int] = None) -> Dict[str, Any]:
    """校准入口（返回字段与 calibrate.calibrate_markov 一致）。"""
    why = mewma_markov_unsupported(process, chart)
    if why:
        raise ValueError(why)
    spec = mewma_spec(chart)
    res = calibrate_mewma_h(process.dim, spec["lam"], target, states)
    arl0 = res["arl0"]
    ok = abs(arl0 - target) <= tolerance
    return {"method": "markov_chain", "h": res["h"], "arl0": arl0, "arl0_se": 0.0, "n_runs": 0,
            "within_tolerance": ok, "consistent": ok, "passed": ok, "pass_band": tolerance,
            "iterations": res["iterations"], "target": target, "tolerance": tolerance, "states": res["states"],
            "budget_reached": False,
            "note": (f"MEWMA 马尔可夫链近似（Runger & Prabhu 1996；p = {process.dim}，在控一维链 {res['states'] + 1} 个状态），"
                     "对应稳态协方差 λ/(2−λ)·Σ、参数已知、多元正态；没有蒙特卡洛误差，只有离散化误差（约 0.1%）。")}


MV_FAULTS = ("mean_shift", "sparse_shift")   # 持续均值偏移：ARL 只依赖非中心参数 δ


def mewma_chart_arl(process, chart, h: float, delta: float = 0.0, fault_type: str = "mean_shift",
                    states: Optional[Any] = None) -> float:
    """arl_markov 的多元分支：δ 为马氏距离意义下的偏移大小（与 process.py 的约定一致）。"""
    why = mewma_markov_unsupported(process, chart)
    if why:
        raise ValueError(why)
    if delta and fault_type not in MV_FAULTS:
        raise ValueError(f"MEWMA 的马尔可夫链只支持持续均值偏移（mean_shift / sparse_shift），不支持 {fault_type}")
    return mewma_arl(process.dim, mewma_spec(chart)["lam"], h, abs(float(delta)), states)
