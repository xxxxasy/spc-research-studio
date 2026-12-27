"""可解释报警（第 8 批）：控制图报警以后回答“从什么时候开始、是什么样的变化、哪个变量、像哪类旧故障”。

只用 numpy。参考数据（前 ref_rows 行，假定受控）给出在控均值 μ₀ 和协方差 Σ₀，之后的行是监控数据。

1. 找报警：单变量可用 Shewhart（|z| > L）、EWMA（λ = 0.2）或 CUSUM（k = 0.5，双侧）；多变量用第二阶段 Hotelling T²。
   各方法的控制限都校准到同一个在控 ARL0（默认 370，可调）：Shewhart L = Φ⁻¹(1 − 1/(2·ARL0))；EWMA 的 L 和
   CUSUM 的 h 用马尔可夫链（Brook & Evans 1972，optimize.calibrate_fine）求解；T² 取 α = 1/ARL0。
   这样不同方法的报警才在同一误报水平上比较（固定 h = 5 的 CUSUM 的 ARL0 约 465，比 Shewhart 的 370 更保守）。
   也可以直接指定报警所在的行。
2. 变点与变化类型：在报警之前的一段窗口里，把几种“变化模型”逐一用最大似然拟合（μ₀、Σ₀ 当作已知）：
   - 无变化；单点异常（只有报警这一点不同）；
   - 阶跃：从第 τ 点起均值偏移一个固定向量 δ（Samuel, Pignatiello & Calvin 1998 的变点估计，多元时同
     Nedumaran 等的已知参数情形）；
   - 漂移：从第 τ 点起均值随时间线性增加（Perry & Pignatiello 2006 的思路）；
   - 波动变化：从第 τ 点起协方差变成 c·Σ₀（c 自由估计，可大于 1 也可小于 1；名称按拟合出的 c 写“波动变大 / 变小”）；
   - 阶跃 + 波动变化。
   变点 τ 是在整个窗口里“挑似然最大的那个”，这种最大化后的似然比不服从 χ²，AIC 只给 τ 罚 1 个参数远远不够
   （在控数据会有七成以上被说成“有变化”）。所以罚项改为按零分布校准：μ₀、Σ₀ 已知时白化后的在控数据是独立
   标准正态，按窗口长度 n 和变量数 p 用固定种子模拟各模型“取最大 τ 后”的增益，给所有变化模型加同一个额外罚项 c，
   使在控时至少一个变化模型胜过“无变化”的概率为 5%（与 Worsley 1979、Csörgő & Horváth 1997 的最大型变点检验
   同一思路，用模拟代替渐近分布）；变化类型之间的比较仍是 AIC。模拟里也计入 μ₀、Σ₀ 由 m₀ 行参考数据估计带来的
   误差（每次另抽参考均值和协方差），所以参考数据不太长时误报率也接近名义水平。比较准则 = AIC + 2c（“无变化”
   不加 c），权重 exp(−准则/2) 归一化后作为“证据份额”；另给出考虑选择后的总体 p 值（“有任何变化”对“无变化”）。
   变点的近似 95% 置信集取剖面对数似然比最大值低不到 χ²₁(0.95)/2 = 1.92 的所有 τ。
3. 哪个变量：用阶跃模型估计的变点之后各变量平均偏移（以参考标准差为单位）、z 值，以及 MYT 分解
   （Mason, Tracy & Young 1995）：无条件项 Tⱼ² 看变量单独偏了多少，条件项 T²ⱼ·其余 看在其余变量已知时
   它还“多出来”多少——条件项大而无条件项小，说明是变量之间的关系被破坏。
   这些项是在估计出的变点之后算的（变点本身是挑出来的），χ²₁(0.99) 作临界值会把随机波动判成显著；
   临界值改为同样“先挑 τ 再算”的零分布模拟分位数，使在控时每个变量被判显著的概率约为 1%。
4. 像哪类旧故障：数据里有标签列时，把每段连续相同标签的旧故障算出平均偏移方向，与这次的偏移方向
   比余弦相似度（排除和这次报警重叠的段），给出最相似的几类。这只是提示，不是诊断。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ._util import StatsError, r
from .dist import chi2_ppf, norm_ppf, norm_sf

MAX_VARS = 30
MAX_ROWS = 20000
MAX_WINDOW = 1000
EPISODE_GAP = 20
NORMAL_LABELS = {"", "0", "0.0", "正常", "normal", "none", "ok", "无", "in control", "nan"}

MODEL_NAMES = {
    "none": ("无变化", "No change"),
    "outlier": ("单点异常", "Single outlier"),
    "step": ("均值阶跃", "Step shift in mean"),
    "drift": ("均值漂移（线性趋势）", "Linear drift in mean"),
    "variance": ("波动变化", "Change in variability"),
    "step_variance": ("均值阶跃 + 波动变化", "Step shift plus a change in variability"),
}
# 波动模型的 c 是自由估计的（可大于 1 也可小于 1），名称按拟合出的波动倍数写方向，免得“波动约是平时的 0.46 倍”配上“波动变大”
_VAR_DIR_NAMES = {
    ("variance", True): ("波动变大", "Increase in variability"),
    ("variance", False): ("波动变小", "Decrease in variability"),
    ("step_variance", True): ("均值阶跃 + 波动变大", "Step shift plus more variability"),
    ("step_variance", False): ("均值阶跃 + 波动变小", "Step shift plus less variability"),
}


def model_name(model: str, sd_ratio: Optional[float] = None) -> tuple:
    """变化类型的（中文名，英文名）。波动类模型给了拟合出的波动倍数（标准差之比）时按方向命名。"""
    if model in ("variance", "step_variance") and sd_ratio is not None and math.isfinite(sd_ratio):
        return _VAR_DIR_NAMES[(model, sd_ratio >= 1.0)]
    return MODEL_NAMES[model]


def _sd_ratio(seg: np.ndarray, Sinv: np.ndarray, centered: bool) -> float:
    """变点之后这一段的波动倍数（以参考协方差为单位的标准差之比，√c 的最大似然估计）。"""
    dev = seg - (seg.mean(axis=0) if centered else 0)
    q = np.einsum("ij,jk,ik->i", dev, Sinv, dev)
    return math.sqrt(max(float(q.mean()) / seg.shape[1], 0.0))


# ---------------------------------------------------------------- 控制限校准
_CAL_CACHE: Dict[float, Dict[str, Any]] = {}


def calibration(arl0: float) -> Dict[str, Any]:
    """把 Shewhart、EWMA（λ = 0.2）、CUSUM（k = 0.5）的控制限校准到同一个在控 ARL0（零状态、双侧、已知参数）。
    返回各方法的参数与按显示精度（4 位小数，向上取）算出的 ARL0。"""
    from .optimize import arl_fine, calibrate_fine, snap
    key = round(float(arl0), 6)
    if key in _CAL_CACHE:
        return _CAL_CACHE[key]
    if not 10 <= arl0 <= 1e5:
        raise StatsError("目标 ARL0 须在 10 到 100000 之间")
    Ls = snap(float(norm_ppf(1 - 1 / (2 * arl0))), up=True)
    arl_s = 1 / (2 * float(norm_sf(Ls)))
    Le = snap(calibrate_fine("ewma", 0.2, arl0), up=True)
    he = arl_fine("ewma", 0.2, Le)
    hc = snap(calibrate_fine("cusum", 0.5, arl0), up=True)
    hcu = arl_fine("cusum", 0.5, hc)
    out = {"target": float(arl0),
           "shewhart": {"L": Ls, "arl0": arl_s, "method": "exact"},
           "ewma": {"lambda": 0.2, "L": Le, "arl0": he["arl"], "rel_err": he["rel_err"], "method": "markov"},
           "cusum": {"k": 0.5, "h": hc, "arl0": hcu["arl"], "rel_err": hcu["rel_err"], "method": "markov"},
           "t2": {"alpha": 1 / float(arl0), "arl0": float(arl0), "method": "exact"}}
    if len(_CAL_CACHE) > 64:
        _CAL_CACHE.clear()
    _CAL_CACHE[key] = out
    return out


# ---------------------------------------------------------------- 找报警
def detect(Z: np.ndarray, Sinv: np.ndarray, start: int, method: str, alpha: float, m: int,
           cal: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Z 是减去 μ₀ 后的数据（n×p）。从第 start 行（0 起）开始监控，返回统计量序列、控制限和第一次报警。
    cal 为 calibration() 的结果；不给时用 α 对应的 ARL0 = 1/α 校准。"""
    if cal is None and method in ("shewhart", "ewma", "cusum"):
        cal = calibration(1 / alpha)
    n, p = Z.shape
    stat = np.full(n, np.nan)
    if method == "t2":
        from .multivariate import _ucl_phase2
        stat[start:] = np.einsum("ij,jk,ik->i", Z[start:], Sinv, Z[start:])
        limit = _ucl_phase2(m, p, alpha) if m > p else float(chi2_ppf(1 - alpha, p))
        lo = None
    else:
        if p != 1:
            raise StatsError("Shewhart、EWMA、CUSUM 只用于单变量；多个变量请用 T²")
        z = Z[:, 0] * math.sqrt(Sinv[0, 0])
        if method == "shewhart":
            stat[start:] = z[start:]
            limit = cal["shewhart"]["L"]; lo = -limit
        elif method == "ewma":
            lam, L = cal["ewma"]["lambda"], cal["ewma"]["L"]
            e = 0.0
            for i in range(start, n):
                e = lam * z[i] + (1 - lam) * e
                stat[i] = e
            limit = L * math.sqrt(lam / (2 - lam)); lo = -limit
        elif method == "cusum":
            k, h = cal["cusum"]["k"], cal["cusum"]["h"]
            cp = cm = 0.0
            for i in range(start, n):
                cp = max(0.0, cp + z[i] - k); cm = max(0.0, cm - z[i] - k)
                stat[i] = cp if cp >= cm else -cm
            limit, lo = h, -h
        else:
            raise StatsError("报警方法须为 shewhart、ewma、cusum 或 t2")
    s = stat[start:]
    hit = np.nonzero((s > limit) | ((s < lo) if lo is not None else False))[0]
    first = int(start + hit[0]) if hit.size else None
    return {"method": method, "stat": stat, "limit": float(limit), "lower": lo, "first_alarm": first,
            "n_alarms": int(hit.size)}


def _cal_table(cal: Dict[str, Any], used: str, m: Optional[int] = None, p: Optional[int] = None) -> Dict[str, Any]:
    """m：估计参数用的参考行数，p：变量个数（给出时 T² 一行写出本页的 F 分布限和参数已知时的 χ² 限，
    说明为什么和单条路径与 ARL、多图对比等模拟页的 T² 控制限不同）。"""
    a = cal["t2"]["alpha"]
    t2_zh = t2_en = ""
    t2_par = f"α = {a:.6g}"
    if m is not None and p is not None and p >= 1:
        from .multivariate import _ucl_phase2
        chi = float(chi2_ppf(1 - a, p))
        if m > p:
            f_lim = _ucl_phase2(m, p, a)
            t2_par += f", UCL = {f_lim:.5g}"
            t2_zh = (f"。本页 UCL = p(m+1)(m−1)/(m(m−p))·F(1−α; p, m−p) = {f_lim:.5g}（p = {p}，m = {m} 行参考数据）；"
                     f"把参数当作已知时为 χ²_{p}(1−α) = {chi:.5g}，单条路径与 ARL、多图对比、偏移扫描等模拟页用的是这个参数已知口径，"
                     "所以同一 ARL0 下两边的 T² 控制限不同，两者都对，假设不同")
            t2_en = (f". Here UCL = p(m+1)(m−1)/(m(m−p))·F(1−α; p, m−p) = {f_lim:.5g} (p = {p}, m = {m} reference rows); "
                     f"with the parameters taken as known it would be χ²_{p}(1−α) = {chi:.5g}, which is what the simulation pages "
                     "(single path & ARL, chart comparison, shift sweep) use, so the T² limits differ at the same ARL0: both are "
                     "right under different assumptions")
    rows = [
        {"method": "shewhart", "name": "Shewhart（单值）", "name_en": "Shewhart (individuals)", "params": f"L = {cal['shewhart']['L']:.4f}",
         "arl0": r(cal["shewhart"]["arl0"], 6), "how": "精确：1/(2Φ(−L))", "how_en": "exact: 1/(2Φ(−L))"},
        {"method": "ewma", "name": "EWMA", "name_en": "EWMA", "params": f"λ = 0.2, L = {cal['ewma']['L']:.4f}",
         "arl0": r(cal["ewma"]["arl0"], 6), "rel_err": r(cal["ewma"]["rel_err"], 3),
         "how": "马尔可夫链（301 个状态）", "how_en": "Markov chain (301 states)"},
        {"method": "cusum", "name": "CUSUM（双侧）", "name_en": "CUSUM (two-sided)", "params": f"k = 0.5, h = {cal['cusum']['h']:.4f}",
         "arl0": r(cal["cusum"]["arl0"], 6), "rel_err": r(cal["cusum"]["rel_err"], 3),
         "how": "马尔可夫链（300 个状态）", "how_en": "Markov chain (300 states)"},
        {"method": "t2", "name": "Hotelling T²", "name_en": "Hotelling T²", "params": t2_par,
         "arl0": r(cal["t2"]["arl0"], 6), "how": "α = 1/ARL0（第二阶段 F 分布控制限）：逐点误报率精确等于 1/ARL0；均值和协方差由参考数据估计，"
                "各点不独立，实际平均 ARL0 会偏大（例如目标 200、参考样本 50 个、2 个变量时约 420），参考样本越多越接近目标" + t2_zh,
         "how_en": "α = 1/ARL0 (phase II F-based limit): the per-point false-alarm rate is exactly 1/ARL0; because the mean "
                   "and covariance are estimated from the reference data the points are dependent and the actual average "
                   "ARL0 is larger (about 420 for a target of 200 with 50 reference rows and 2 variables), approaching the target as the "
                   "reference sample grows" + t2_en},
    ]
    for rw in rows:
        rw["used"] = rw["method"] == used
    return {"target": cal["target"], "rows": rows,
            "note": {"zh": "各方法的控制限都对准同一个在控 ARL0，报警才在同一误报水平上可比：Shewhart、EWMA、CUSUM 按零状态、"
                           "参数已知校准，参数按 4 位小数向上取整，表中 ARL0 是按显示的参数重算的；T² 用第二阶段 F 分布限，"
                           "已经计入了用参考数据估计均值和协方差的影响。",
                     "en": "All methods target the same in-control ARL0 so their alarms are comparable at one false-alarm rate: "
                           "Shewhart, EWMA and CUSUM are calibrated for the zero state with known parameters, rounded up to "
                           "4 decimals, and the ARL0 shown is recomputed from the displayed values; T² uses the phase II F "
                           "limit, which accounts for estimating the mean and covariance from the reference data."}}


# ---------------------------------------------------------------- 变化模型
def _whiten(Sinv: np.ndarray) -> np.ndarray:
    """返回 L，使 L Lᵀ = Σ₀⁻¹；W·L 的各行在在控时是独立的标准正态向量。"""
    try:
        return np.linalg.cholesky(Sinv)
    except np.linalg.LinAlgError:
        w, V = np.linalg.eigh(Sinv)
        return V * np.sqrt(np.maximum(w, 0.0))


def _gains_white(G: np.ndarray, min_seg: int = 2) -> Dict[str, np.ndarray]:
    """G：白化后的窗口数据（n×p，或一批 B×n×p）。对每个候选 τ（0 … n−min_seg）用累积和一次算出各变化模型相对
    “无变化”的对数似然增益（与逐点求和完全相同，只是向量化）。"""
    n, p = G.shape[-2], G.shape[-1]
    taus = np.arange(0, n - min_seg + 1)
    m = (n - taus).astype(float)
    rc = lambda a: np.flip(np.cumsum(np.flip(a, axis=-2), axis=-2), axis=-2)   # 从后往前的累积和
    tail = rc(G)[..., taus, :]                                          # Σ_{i≥τ} G_i
    idx = np.arange(n, dtype=float)[:, None]
    tail_i = rc(idx * G)[..., taus, :]                                  # Σ_{i≥τ} i·G_i
    q = np.einsum("...ij,...ij->...i", G, G)
    tail_q = np.flip(np.cumsum(np.flip(q, axis=-1), axis=-1), axis=-1)[..., taus]
    t2 = np.einsum("...ij,...ij->...i", tail, tail)
    step = 0.5 * t2 / m
    sv = tail_i - (taus - 1.0)[:, None] * tail                          # Σ u·G，u = i − τ + 1
    uu = m * (m + 1) * (2 * m + 1) / 6.0
    drift = 0.5 * np.einsum("...ij,...ij->...i", sv, sv) / uu
    var = np.full(step.shape, -np.inf)
    sv2 = np.full(step.shape, -np.inf)
    ok = m >= 3
    if ok.any():
        mp = m[ok] * p
        tq = tail_q[..., ok]
        c = np.maximum(tq / mp, 1e-12)
        var[..., ok] = -0.5 * mp * np.log(c) - 0.5 * mp + 0.5 * tq
        c2 = np.maximum((tq - t2[..., ok] / m[ok]) / mp, 1e-12)
        sv2[..., ok] = -0.5 * mp * np.log(c2) - 0.5 * mp + 0.5 * tq
    return {"taus": taus, "q": q, "step": step, "drift": drift, "variance": var, "step_variance": sv2}


def _batches(R: int, n: int, p: int):
    b = int(max(1, min(R, 2_000_000 // max(1, n * p))))
    i = 0
    while i < R:
        yield i, min(R, i + b)
        i += b


def _profiles(W: np.ndarray, Sinv: np.ndarray, min_seg: int) -> Dict[str, Any]:
    """W：窗口内减去 μ₀ 的数据（n×p，最后一行是报警点）。对每个候选 τ 计算各模型相对“无变化”的对数似然增益。"""
    n, p = W.shape
    gw = _gains_white(W @ _whiten(Sinv), min_seg)
    taus = gw["taus"]
    tail = np.cumsum(W[::-1], axis=0)[::-1][taus]
    deltas = tail / (n - taus)[:, None]
    gains = {k: gw[k] for k in ("step", "drift", "variance", "step_variance")}
    return {"taus": taus, "gains": gains, "deltas": deltas, "q": gw["q"]}


# ---------------------------------------------------------------- 选择校正（零分布模拟）
CHANGE_MODELS = ("outlier", "step", "drift", "variance", "step_variance")
SEL_ALPHA = 0.05          # 在控时把“无变化”以外的模型判为最可能的概率（族错误率）
MYT_ALPHA = 0.01          # 在控时单个变量被 MYT 判为显著的概率
_NULL_CACHE: Dict[Any, np.ndarray] = {}
_MYT_CACHE: Dict[Any, float] = {}
_CHI2_1_95 = float(norm_ppf(0.975)) ** 2          # χ²₁(0.95) = z²(0.975)


def _null_reps(n: int, p: int) -> int:
    return int(min(2000, max(400, 4_000_000 // max(1, n * p))))


def _null_gains(n: int, p: int, m0: int = 0) -> np.ndarray:
    """μ₀、Σ₀ 已知且过程在控时，窗口长度 n、p 个变量下各变化模型“取最大 τ 后”的似然增益的零分布（R×5）。
    白化后在控数据就是独立标准正态，所以零分布只与 (n, p) 有关；固定种子，结果可复现。
    m0 > p + 1 时把“μ₀、Σ₀ 是由 m0 行参考数据估计的”也算进去：每次模拟另抽参考数据的样本均值和样本协方差
    （协方差用 Wishart 分布的 Bartlett 分解直接抽），用它们去中心化、白化窗口。整个流程对仿射变换不变，
    所以在正态假定下这就是本方法在控时的精确零分布，与真实的 μ、Σ 无关。"""
    key = (int(n), int(p), int(m0))
    if key in _NULL_CACHE:
        return _NULL_CACHE[key]
    R = _null_reps(n, p)
    rng = np.random.default_rng(20261222 + 1000 * n + p)
    out = np.empty((R, len(CHANGE_MODELS)))
    for i0, i1 in _batches(R, n, p):
        G = rng.standard_normal((i1 - i0, n, p))
        if m0 > p + 1:
            mb, Lb = _ref_draw(rng, i1 - i0, p, m0)
            G = (G - mb) @ Lb
        g = _gains_white(G, 2)
        out[i0:i1, 0] = 0.5 * g["q"][:, -1]
        for j, k in enumerate(CHANGE_MODELS[1:], start=1):
            out[i0:i1, j] = np.max(g[k], axis=1)
    if len(_NULL_CACHE) > 64:
        _NULL_CACHE.clear()
    _NULL_CACHE[key] = out
    return out


def _ref_draw(rng: np.random.Generator, B: int, p: int, m0: int):
    """抽 B 组“m0 行标准正态参考数据”的样本均值（B×1×p）和白化矩阵 L（B×p×p，L Lᵀ = S⁻¹）。"""
    mb = rng.standard_normal((B, 1, p)) / math.sqrt(m0)
    df = m0 - 1
    A = np.zeros((B, p, p))
    il = np.tril_indices(p, -1)
    A[:, il[0], il[1]] = rng.standard_normal((B, il[0].size))
    di = np.arange(p)
    A[:, di, di] = np.sqrt(rng.chisquare(df - di, size=(B, p)))
    Lb = math.sqrt(df) * np.transpose(np.linalg.inv(A), (0, 2, 1))   # S = A Aᵀ/df ⇒ S⁻¹ = df·A⁻ᵀA⁻¹
    return mb, Lb


def _penalties(null: np.ndarray, k_extra: Dict[str, int], alpha: float = SEL_ALPHA) -> Dict[str, Any]:
    """两步：变化模型之间仍按 AIC 比较（它们都“挑了 τ”，AIC 的相对罚项照旧）；再给所有变化模型加同一个
    额外罚项 c，取 c 为在控时 max_k(增益_k − 参数个数_k) 的 (1 − alpha) 分位数。
    这样在控时有 1 − alpha 的概率判为“无变化”，而一旦有变化，几种变化类型之间的比较与 AIC 完全相同。"""
    R = null.shape[0]
    ks = np.array([k_extra[k] for k in CHANGE_MODELS], float)
    mx = np.max(null - ks, axis=1)
    c = float(max(np.quantile(mx, 1 - alpha), 0.0))
    return {"pen": {k: float(ks[j] + c) for j, k in enumerate(CHANGE_MODELS)}, "extra": c,
            "family_rate": float(np.mean(mx > c)), "reps": R, "max_stat": mx}


def _fit_models(W: np.ndarray, Sinv: np.ndarray, m0: int = 0) -> Dict[str, Any]:
    n, p = W.shape
    pr = _profiles(W, Sinv, min_seg=2)
    q = pr["q"]
    k_extra = {"none": 0, "outlier": p, "step": p + 1, "drift": p + 1, "variance": 2, "step_variance": p + 2}
    null = _null_gains(n, p, m0)
    cal = _penalties(null, k_extra)
    pen = dict(cal["pen"], none=0.0)
    models: List[Dict[str, Any]] = []
    base = -0.5 * float(q.sum())                      # 无变化时的对数似然（略去常数）
    models.append({"model": "none", "gain": 0.0, "tau": None})
    models.append({"model": "outlier", "gain": 0.5 * float(q[-1]), "tau": n - 1})
    for key in ("step", "drift", "variance", "step_variance"):
        g = pr["gains"][key]
        if not np.isfinite(g).any():
            continue
        j = int(np.nanargmax(np.where(np.isfinite(g), g, -np.inf)))
        thr = _CHI2_1_95 / 2
        ok = np.nonzero(g >= g[j] - thr)[0]
        models.append({"model": key, "gain": float(g[j]), "tau": int(pr["taus"][j]),
                       "tau_lo": int(pr["taus"][ok.min()]), "tau_hi": int(pr["taus"][ok.max()]),
                       "profile": g})
    for mdl in models:
        k = k_extra[mdl["model"]]
        mdl["k"] = k
        mdl["loglik"] = base + mdl["gain"]
        mdl["aic"] = 2 * k - 2 * mdl["loglik"]
        mdl["penalty"] = pen[mdl["model"]]
        # 校准准则：AIC + 2c（c 是考虑“取最大 τ”和多个模型后校准的共同额外罚项，“无变化”不加）；越小越好
        mdl["crit"] = -2 * mdl["loglik"] + 2 * mdl["penalty"]
        if mdl["model"] != "none":
            col = null[:, CHANGE_MODELS.index(mdl["model"])]
            mdl["p_value"] = float((1 + np.sum(col >= mdl["gain"])) / (1 + col.size))
    a = np.array([m_["crit"] for m_ in models])
    w = np.exp(-0.5 * (a - a.min()))
    w /= w.sum()
    for m_, wi in zip(models, w):
        m_["weight"] = float(wi)
    models.sort(key=lambda m_: m_["crit"])
    # 总体检验（考虑了 τ 的选择和多个模型）：在控时 max_k(增益_k − 参数个数_k) 不小于这次观察值的概率
    obs = max(m_["gain"] - m_["k"] for m_ in models if m_["model"] != "none")
    mx = cal["max_stat"]
    p_any = float((1 + np.sum(mx >= obs)) / (1 + mx.size))
    return {"models": models, "profiles": pr, "selection": {"alpha": SEL_ALPHA, "reps": cal["reps"],
            "extra_penalty": cal["extra"], "family_rate": cal["family_rate"], "p_any_change": p_any}}


def _myt_terms(D: np.ndarray, mlen: np.ndarray, S0: np.ndarray, Sinv: np.ndarray) -> np.ndarray:
    """D：R×p 的平均偏移，mlen：R 个变点之后的点数。返回 R×p 的 max(无条件项, 条件项)。"""
    R, p = D.shape
    sd2 = np.diag(S0)
    unc = mlen[:, None] * D ** 2 / sd2
    if p == 1:
        return unc
    total = mlen * np.einsum("ij,jk,ik->i", D, Sinv, D)
    out = np.empty_like(unc)
    for j in range(p):
        rest = [i for i in range(p) if i != j]
        Sri = np.linalg.pinv(S0[np.ix_(rest, rest)])
        Dr = D[:, rest]
        cond = total - mlen * np.einsum("ij,jk,ik->i", Dr, Sri, Dr)
        out[:, j] = np.maximum(unc[:, j], cond)
    return out


def _myt_crit(n: int, S0: np.ndarray, Sinv: np.ndarray, alpha: float = MYT_ALPHA, m0: int = 0) -> float:
    """MYT 临界值：在控时在“阶跃模型取似然最大的 τ”之后计算的各变量 MYT 项（无条件、条件取大者）的零分布
    的 (1 − alpha) 分位数（各变量合并）。这样在控时每个变量被判为显著的概率约为 alpha。"""
    p = S0.shape[0]
    sd = np.sqrt(np.diag(S0))
    corr = S0 / np.outer(sd, sd)                       # 临界值只与相关结构有关（与尺度无关）
    key = (int(n), p, float(alpha), int(m0), np.round(corr, 3).tobytes())
    if key in _MYT_CACHE:
        return _MYT_CACHE[key]
    R = _null_reps(n, p)
    rng = np.random.default_rng(7 + 31 * n + p)
    Lw = _whiten(Sinv)
    try:
        Lc = np.linalg.cholesky(S0)
    except np.linalg.LinAlgError:
        w, V = np.linalg.eigh(S0)
        Lc = V * np.sqrt(np.maximum(w, 0.0))
    D = np.empty((R, p))
    ml = np.empty(R)
    for i0, i1 in _batches(R, n, p):
        Gn = rng.standard_normal((i1 - i0, n, p))
        if m0 > 0:
            Gn -= rng.standard_normal((i1 - i0, 1, p)) / math.sqrt(m0)
        Wd = Gn @ Lc.T
        g = _gains_white(Wd @ Lw, 2)
        t = g["taus"][np.argmax(g["step"], axis=1)]
        csum = np.flip(np.cumsum(np.flip(Wd, axis=1), axis=1), axis=1)
        D[i0:i1] = csum[np.arange(i1 - i0), t] / (n - t)[:, None]
        ml[i0:i1] = n - t
    terms = _myt_terms(D, ml, S0, Sinv)
    crit = float(np.quantile(terms.ravel(), 1 - alpha))
    if len(_MYT_CACHE) > 64:
        _MYT_CACHE.clear()
    _MYT_CACHE[key] = crit
    return crit


# ---------------------------------------------------------------- 主函数
def explain(X: Any, names: Sequence[str], ref_rows: int, alarm: Optional[int] = None, method: str = "auto",
            alpha: float = 0.0027, window: int = 200, labels: Optional[Sequence[Any]] = None,
            row_labels: Optional[Sequence[Any]] = None, after: Optional[int] = None,
            arl0: Optional[float] = None, similar_check: bool = False,
            label_groups: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """X：n×p 数据；前 ref_rows 行是受控参考数据。alarm：报警所在行（0 起），不给就自动找第 after 行
    （默认参考数据之后）以后的第一次报警。arl0：各方法共同的在控 ARL0 目标（给出时 α = 1/ARL0；不给时 ARL0 = 1/α）。
    similar_check（可选，默认不做）：有标签列时，先在历史故障段之间做留一自检（每段按同样的余弦规则去比其余各段），
    给出自检正确率、总猜最常见标签的正确率、每个标签有几段，用来判断“像哪类旧故障”这一项在这份数据上靠不靠得住。
    label_groups（可选）：标签 → 机理大类的对照表（例如 {"入口阀关闭": "流量下降", "转子不平衡": "振动"}），
    给出时同时在大类层面给出最相似的类和自检结果。不给这两个参数时输出与以前完全相同。"""
    if arl0 is None:
        arl0 = 1 / alpha
    else:
        alpha = 1 / float(arl0)
    A = np.asarray(X, dtype=float)
    if A.ndim == 1:
        A = A[:, None]
    n, p = A.shape
    if p != len(names) or not 1 <= p <= MAX_VARS:
        raise StatsError(f"变量须在 1 到 {MAX_VARS} 个之间")
    if n > MAX_ROWS:
        raise StatsError(f"最多 {MAX_ROWS} 行")
    if not np.isfinite(A).all():
        raise StatsError("数据里有缺失值或非数字，请先在“数据”页处理")
    if not (max(10, p + 2) <= ref_rows < n):
        raise StatsError(f"参考数据行数须在 {max(10, p + 2)} 到 {n - 1} 之间（之后要留有监控数据）")
    ref = A[:ref_rows]
    mu0 = ref.mean(axis=0)
    S0 = np.atleast_2d(np.cov(ref, rowvar=False, ddof=1))
    sd0 = np.sqrt(np.diag(S0))
    if np.any(sd0 <= 0):
        bad = [nm for nm, v in zip(names, sd0) if v <= 0]
        raise StatsError(f"变量「{'、'.join(bad)}」在参考数据里没有波动")
    if p > 1:
        from .multivariate import _inv
        Sinv = _inv(S0, names)
    else:
        Sinv = np.array([[1 / S0[0, 0]]])
    Z = A - mu0
    if method == "auto":
        method = "shewhart" if p == 1 else "t2"
    cal = calibration(float(arl0))
    det = detect(Z, Sinv, ref_rows, method, alpha, ref_rows, cal)
    if alarm is None:
        a0 = max(ref_rows, int(after or 0))
        st = det["stat"]
        hit = np.nonzero((st[a0:] > det["limit"]) | ((st[a0:] < det["lower"]) if det["lower"] is not None else False))[0]
        if not hit.size:
            raise StatsError("指定范围内没有报警；如果想看某一行，请直接填报警所在的行号")
        alarm = int(a0 + hit[0])
        auto = True
    else:
        alarm = int(alarm)
        if not ref_rows <= alarm < n:   # alarm 从 0 起；报错里换成从 1 数的行号
            raise StatsError(f"报警行须在 {ref_rows + 1}–{n} 之间（从 1 数：前 {ref_rows} 行是参考数据，数据共 {n} 行）")
        auto = False
    window = int(min(max(window, 5), MAX_WINDOW))
    s = max(ref_rows, alarm - window + 1)
    # 窗口不跨过上一段报警：把相隔不超过 EPISODE_GAP 个点的报警看成同一段，从上一段结束之后开始
    st = det["stat"]
    flags = np.nonzero((st > det["limit"]) | ((st < det["lower"]) if det["lower"] is not None else False))[0]
    prev = flags[flags < alarm]
    cut = None
    k = alarm
    for q in prev[::-1]:
        if k - q <= EPISODE_GAP:
            k = int(q)
            continue
        cut = int(q)
        break
    if cut is not None and cut + 1 > s:
        s = cut + 1
    Wd = Z[s:alarm + 1]
    if Wd.shape[0] < 3:
        raise StatsError("报警离参考数据太近（窗口少于 3 个点），无法估计变点")
    fit = _fit_models(Wd, Sinv, ref_rows)
    models = fit["models"]
    best = models[0]
    step = next(m_ for m_ in models if m_["model"] == "step")
    tau = step["tau"]
    seg = Wd[tau:]
    mlen = seg.shape[0]
    d = seg.mean(axis=0)
    dz = d / sd0
    zstat = dz * math.sqrt(mlen)
    out: Dict[str, Any] = {
        "names": list(names), "p": p, "n": n, "ref_rows": ref_rows, "method": method, "alpha": alpha,
        "arl0": r(float(arl0), 6), "calibration": _cal_table(cal, method, ref_rows, p),
        "mu0": [r(v, 6) for v in mu0], "sd0": [r(v, 6) for v in sd0],
        "stat": [None if not np.isfinite(v) else r(float(v), 5) for v in det["stat"]],
        "limit": r(det["limit"], 5), "lower": None if det["lower"] is None else r(det["lower"], 5),
        "n_alarms": det["n_alarms"], "first_alarm": det["first_alarm"],
        "alarm": alarm, "alarm_auto": auto, "window_start": s, "window": int(Wd.shape[0]),
        "window_cut_by_alarm": cut is not None and s == cut + 1,
        "models": [], "best": best["model"], "selection": {k: r(v, 6) if isinstance(v, float) else v
                                                             for k, v in fit["selection"].items()},
    }
    lab = (lambda i: str(row_labels[i]) if row_labels is not None else str(i + 1))
    out["alarm_label"] = lab(alarm)
    for m_ in models:
        ratio = (_sd_ratio(Wd[m_["tau"]:], Sinv, m_["model"] == "step_variance")
                 if m_["model"] in ("variance", "step_variance") and m_["tau"] is not None else None)
        nm = model_name(m_["model"], ratio)
        e = {"model": m_["model"], "name": nm[0], "name_en": nm[1],
             "k": m_["k"], "loglik_gain": r(m_["gain"], 4), "aic": r(m_["aic"], 3), "penalty": r(m_["penalty"], 3),
             "crit": r(m_["crit"], 3), "weight": r(m_["weight"], 4)}
        if "p_value" in m_:
            e["p_value"] = r(m_["p_value"], 4)
        if ratio is not None:
            e["sd_ratio"] = r(ratio, 4)
        if m_["tau"] is not None:
            e["change_row"] = s + m_["tau"]
            e["change_label"] = lab(s + m_["tau"])
        if "tau_lo" in m_:
            e["ci_rows"] = [s + m_["tau_lo"], s + m_["tau_hi"]]
            e["ci_labels"] = [lab(s + m_["tau_lo"]), lab(s + m_["tau_hi"])]
        out["models"].append(e)
    # 最可能的变化：参数与拟合路径
    bm = best["model"]
    btau = best["tau"]
    info: Dict[str, Any] = {"model": bm}
    if bm in ("step", "drift", "variance", "step_variance"):
        bseg = Wd[btau:]
        info["change_row"] = s + btau
        info["change_label"] = lab(s + btau)
        info["delay"] = alarm - (s + btau)
        info["n_after"] = int(bseg.shape[0])
        info["few_after"] = bseg.shape[0] < 5             # 变点之后点太少：变化类型的证据不足
        info["ci_rows"] = [s + best["tau_lo"], s + best["tau_hi"]]
        if bm in ("step", "step_variance"):
            info["shift_sd"] = [r(v, 4) for v in bseg.mean(axis=0) / sd0]
        if bm == "drift":
            u = np.arange(1, bseg.shape[0] + 1, dtype=float)
            b = (u @ bseg) / float(u @ u)
            info["slope_sd"] = [r(v, 5) for v in b / sd0]
            info["total_drift_sd"] = [r(v, 4) for v in b * bseg.shape[0] / sd0]
        if bm in ("variance", "step_variance"):
            info["sd_ratio"] = r(_sd_ratio(bseg, Sinv, bm == "step_variance"), 4)
    elif bm == "outlier":
        info["change_row"] = alarm
        info["change_label"] = lab(alarm)
        info["delay"] = 0
        info["shift_sd"] = [r(v, 4) for v in Wd[-1] / sd0]
    out["best_info"] = info
    # 拟合路径（每个变量、以参考标准差为单位）供画图
    path = np.zeros_like(Wd)
    if bm in ("step", "step_variance"):
        path[btau:] = Wd[btau:].mean(axis=0)
    elif bm == "drift":
        u = np.arange(1, Wd.shape[0] - btau + 1, dtype=float)
        b = (u @ Wd[btau:]) / float(u @ u)
        path[btau:] = np.outer(u, b)
    elif bm == "outlier":
        path[-1] = Wd[-1]
    out["window_z"] = [[r(float(v), 4) for v in col] for col in (Wd / sd0).T]
    out["window_fit"] = [[r(float(v), 4) for v in col] for col in (path / sd0).T]
    sp = step.get("profile")
    out["step_profile"] = [r(float(v), 4) for v in sp] if sp is not None else []
    bp = best.get("profile")
    out["best_profile"] = [None if not np.isfinite(v) else r(float(v), 4) for v in bp] if bp is not None else []
    # 哪个变量：阶跃模型变点之后的平均偏移与 MYT 分解
    out["shift"] = {"change_row": s + tau, "change_label": lab(s + tau), "n_after": int(mlen),
                    "ci_rows": [s + step["tau_lo"], s + step["tau_hi"]],
                    "mean_after": [r(v, 6) for v in (mu0 + d)],
                    "delta_sd": [r(v, 4) for v in dz], "z": [r(v, 3) for v in zstat],
                    "t2_total": r(float(mlen * d @ Sinv @ d), 4)}
    crit = _myt_crit(int(Wd.shape[0]), S0, Sinv, m0=ref_rows)
    myt = []
    total = mlen * float(d @ Sinv @ d)
    for j in range(p):
        uncond = float(zstat[j] ** 2)
        if p > 1:
            rest = [i for i in range(p) if i != j]
            Sr = S0[np.ix_(rest, rest)]
            dr = d[rest]
            cond = total - mlen * float(dr @ np.linalg.solve(Sr, dr))
        else:
            cond = uncond
        myt.append({"var": names[j], "uncond": r(uncond, 4), "cond": r(max(cond, 0.0), 4),
                    "uncond_sig": uncond > crit, "cond_sig": cond > crit})
    out["myt"] = myt
    out["myt_crit"] = r(crit, 4)
    out["myt_crit_naive"] = r(float(norm_ppf(1 - MYT_ALPHA / 2)) ** 2, 4)     # 不考虑选择 τ 时的 χ²₁(0.99)，仅供对照
    out["myt_alpha"] = MYT_ALPHA
    # 哪个变量带头：条件项（再参考无条件项）最大者
    order = sorted(range(p), key=lambda j: (-myt[j]["cond"], -myt[j]["uncond"]))
    out["lead"] = [names[j] for j in order if myt[j]["cond_sig"] or myt[j]["uncond_sig"]][:3]
    out["relation_broken"] = [names[j] for j in range(p) if myt[j]["cond_sig"] and not myt[j]["uncond_sig"]]
    # 像哪类旧故障
    if labels is not None:
        out["similar"], out["label_at_alarm"], out["n_cases"] = _similar(Z, sd0, labels, dz, s + tau, alarm, p)
        if similar_check or label_groups:
            segs = _label_segments(Z, sd0, labels, s + tau, alarm)
            groups = {str(k).strip(): str(v).strip() for k, v in (label_groups or {}).items()}
            if similar_check:
                out["similar_check"] = similar_selfcheck(segs, p)
                if groups:
                    out["similar_check_groups"] = similar_selfcheck(segs, p, groups)
            if groups:
                out["similar_groups"] = _group_rank(segs, dz, p, groups)
    return out


def _similar(Z: np.ndarray, sd0: np.ndarray, labels: Sequence[Any], dz: np.ndarray, c0: int, alarm: int,
             p: int):
    lab = ["" if v is None else str(v).strip() for v in labels]
    at = lab[alarm] if lab[alarm].lower() not in NORMAL_LABELS else ""
    segs: List[Dict[str, Any]] = []
    i, n = 0, len(lab)
    while i < n:
        if lab[i].lower() in NORMAL_LABELS:
            i += 1
            continue
        j = i
        while j + 1 < n and lab[j + 1] == lab[i]:
            j += 1
        if j - i + 1 >= 3 and not (i <= alarm and j >= c0):     # 与这次报警重叠的段不参与比对
            v = Z[i:j + 1].mean(axis=0) / sd0
            segs.append({"label": lab[i], "rows": [i, j], "v": v})
        i = j + 1
    nd = float(np.linalg.norm(dz))
    res = []
    for sg in segs:
        nv = float(np.linalg.norm(sg["v"]))
        if nd == 0 or nv == 0:
            continue
        if p > 1:
            sim = float(dz @ sg["v"]) / (nd * nv)
        else:
            sim = (1.0 if dz[0] * sg["v"][0] > 0 else -1.0) * min(nd, nv) / max(nd, nv)
        res.append({"label": sg["label"], "rows": sg["rows"], "similarity": r(sim, 4),
                    "shift_sd": [r(float(x), 3) for x in sg["v"]]})
    # 同一标签只留最相似的一段
    best: Dict[str, Dict[str, Any]] = {}
    for e in res:
        if e["label"] not in best or e["similarity"] > best[e["label"]]["similarity"]:
            best[e["label"]] = e
    top = sorted(best.values(), key=lambda e: -e["similarity"])[:5]
    return top, at, len(segs)


# ---------------------------------------------------------------- “像哪类旧故障”的自检（可选）
SMALL_LABEL = 3


def _label_segments(Z: np.ndarray, sd0: np.ndarray, labels: Sequence[Any], c0: int, alarm: int) -> List[Dict[str, Any]]:
    """与 _similar 相同的历史故障段（连续 ≥ 3 行相同的非正常标签，排除与这次报警重叠的段）及其平均偏移方向。"""
    lab = ["" if v is None else str(v).strip() for v in labels]
    segs: List[Dict[str, Any]] = []
    i, n = 0, len(lab)
    while i < n:
        if lab[i].lower() in NORMAL_LABELS:
            i += 1
            continue
        j = i
        while j + 1 < n and lab[j + 1] == lab[i]:
            j += 1
        if j - i + 1 >= 3 and not (i <= alarm and j >= c0):
            segs.append({"label": lab[i], "rows": [i, j], "v": Z[i:j + 1].mean(axis=0) / sd0})
        i = j + 1
    return segs


def _sim(a: np.ndarray, b: np.ndarray, p: int) -> Optional[float]:
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0 or nb == 0:
        return None
    if p > 1:
        return float(a @ b) / (na * nb)
    return (1.0 if a[0] * b[0] > 0 else -1.0) * min(na, nb) / max(na, nb)


def _exact_sign_p(n01: int, n10: int) -> float:
    n = n01 + n10
    if n == 0:
        return 1.0
    k = min(n01, n10)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def similar_selfcheck(segs: List[Dict[str, Any]], p: int, groups: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """留一自检：每段历史故障都当作“新报警”，用其余各段按 _similar 的规则（余弦相似度，最相似的那段的标签）去判，
    数判对几段；并与“总猜最常见的标签”比（配对精确符号检验）。groups 给出时在机理大类层面做同样的事。
    段数太少（< 2 段）或只有一种标签时不做判断。"""
    key = (lambda lb: groups.get(lb, lb)) if groups else (lambda lb: lb)
    lab = [key(sg["label"]) for sg in segs]
    n = len(segs)
    counts: Dict[str, int] = {}
    for lb in lab:
        counts[lb] = counts.get(lb, 0) + 1
    out: Dict[str, Any] = {"level": "group" if groups else "label", "n_cases": n,
                           "counts": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
                           "small_labels": sorted(k for k, v in counts.items() if v < SMALL_LABEL),
                           "single_labels": sorted(k for k, v in counts.items() if v == 1)}
    if n < 2 or len(counts) < 2:
        out.update({"checked": False, "verdict": "too_few"})
        return out
    major = max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
    pred, conf = [], {}
    for i, sg in enumerate(segs):
        best, bl = None, None
        for j, other in enumerate(segs):
            if j == i:
                continue
            s = _sim(sg["v"], other["v"], p)
            if s is not None and (best is None or s > best):
                best, bl = s, lab[j]
        pred.append(bl)
        if bl is not None and bl != lab[i]:
            conf[(lab[i], bl)] = conf.get((lab[i], bl), 0) + 1
    ok = [pr == t for pr, t in zip(pred, lab)]
    okm = [t == major for t in lab]
    n01 = sum(1 for a, b in zip(okm, ok) if b and not a)
    n10 = sum(1 for a, b in zip(okm, ok) if a and not b)
    k, m = int(sum(ok)), int(sum(okm))
    strat = float(np.mean([(counts[t] - 1) / (n - 1) for t in lab]))
    per = {lb: {"n": counts[lb], "correct": int(sum(1 for t, o in zip(lab, ok) if t == lb and o))} for lb in counts}
    verdict = "better" if k > m and _exact_sign_p(n01, n10) < 0.05 else ("not_better" if k <= m else "unclear")
    out.update({"checked": True, "correct": k, "accuracy": r(k / n, 4), "majority_label": major, "majority_correct": m,
                "majority_accuracy": r(m / n, 4), "stratified_accuracy": r(strat, 4),
                "p_vs_majority": r(_exact_sign_p(n01, n10), 4), "per_label": per,
                "confused": [{"true": a, "pred": b, "count": c} for (a, b), c in sorted(conf.items(), key=lambda kv: -kv[1])[:5]],
                "verdict": verdict})
    return out


def _group_rank(segs: List[Dict[str, Any]], dz: np.ndarray, p: int, groups: Dict[str, str]) -> List[Dict[str, Any]]:
    """这次报警的偏移方向与历史各段比（与 _similar 同一规则），按机理大类合并：每个大类取其中最高的相似度。
    没写进对照表的标签自成一类。"""
    best: Dict[str, Dict[str, Any]] = {}
    for sg in segs:
        sim = _sim(dz, sg["v"], p)
        if sim is None:
            continue
        g = groups.get(sg["label"], sg["label"])
        if g not in best or sim > best[g]["similarity"]:
            best[g] = {"group": g, "similarity": r(sim, 4), "via_label": sg["label"], "rows": sg["rows"]}
    return sorted(best.values(), key=lambda e: -e["similarity"])
