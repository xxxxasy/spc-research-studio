"""数据体检：在做控制图、过程能力或方法比较之前，先把一份数据集“体检”一遍。

只依赖 numpy 与标准库（分布函数用 spc_lab.stats.dist），不联网。检查项：
  样本量与维数、缺失值（每列个数与模式）、常数 / 近似常数列、离群点（稳健 z / MAD、IQR）、
  分布形状（偏度、超额峰度、Jarque–Bera、Shapiro–Wilk 或 Anderson–Darling）、
  自相关（ACF 到 20 阶、Ljung–Box Q 与卡方 p 值）、平稳性与趋势（线性趋势斜率的 t 检验、
  分段均值 / 方差变化、ADF 型回归的 τ 统计量与近似临界值）、多元的相关矩阵与条件数、
  可能的阶段性变化（均值 CUSUM + 二分分割法）、离散性（整数 / 计数 / 二值 → 计数型控制图）、
  时间列（顺序、重复 → 子组）、标签列（故障比例、首个故障位置 → 建议的第一阶段窗口）。

每项检查给出状态 ok / warn / bad 和中英文说明；同时汇总一组“元特征”（meta），
供实证建议规则（advice_rules.py）和本机元学习器（meta_learner.py）使用。
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..stats.dist import chi2_sf, f_sf, t_sf
from ..stats.normality import anderson_darling, shapiro_wilk
from ..stats._util import StatsError, r

MAX_COLS = 50          # 一次体检最多的数值列
MAX_LAG = 20
PLOT_COLS = 10         # 返回作图数据的列数
PLOT_POINTS = 1000     # 序列图最多的点数
CORR_MATRIX_MAX = 30   # 相关矩阵完整返回的最大维数

STATUS_RANK = {"ok": 0, "info": 0, "warn": 1, "bad": 2}

# ADF（只含常数项）的 MacKinnon (2010) 有限样本临界值：c = c∞ + c1/T + c2/T²
_ADF_CRIT = {"1%": (-3.43035, -6.5393, -16.786), "5%": (-2.86154, -2.8903, -4.234),
             "10%": (-2.56677, -1.5384, -2.809)}

_NORMAL_TOKENS = {"", "0", "0.0", "normal", "正常", "ok", "in", "in-control", "incontrol", "false", "no", "none",
                  "nofault", "no_fault", "无", "否", "受控", "在控", "n", "f", "good", "pass"}
_LABEL_NAMES = re.compile(r"^(fault|faults|label|labels|y_fault|is_fault|anomaly|alarm|class|state|status|故障|标签|"
                          r"异常|状态|类别)$", re.I)
_TIME_NAMES = re.compile(r"^(t|time|times|timestamp|date|datetime|index|idx|step|sample|no|序号|时间|日期|时刻|样本号|编号)$",
                         re.I)
_AUX_TEXT = re.compile(r"^(root_cause|affected)$", re.I)


# ====================================================================== 单项计算（纯函数，便于测试）
def _finite(x: Any) -> np.ndarray:
    a = np.asarray(x, dtype=float).ravel()
    return a[np.isfinite(a)]


def acf(x: Sequence[float], nlags: int) -> np.ndarray:
    """样本自相关 r_0..r_nlags（分母为 Σ(x−x̄)²，与 Box–Jenkins 相同）。"""
    x = np.asarray(x, float)
    x = x - x.mean()
    d = float(np.dot(x, x))
    nlags = int(min(nlags, x.size - 1))
    if d <= 0 or nlags < 1:
        return np.ones(1)
    return np.array([1.0] + [float(np.dot(x[:-k], x[k:]) / d) for k in range(1, nlags + 1)])


def ljung_box(x: Sequence[float], lags: Optional[int] = None) -> Dict[str, Any]:
    """Ljung–Box Q = n(n+2) Σ_{k=1}^{m} r_k² / (n−k)，在 H0（无自相关）下近似 χ²(m)。"""
    x = _finite(x)
    n = x.size
    if lags is None:
        lags = min(MAX_LAG, max(1, n // 5))
    lags = int(min(lags, n - 2))
    if n < 8 or lags < 1 or float(np.var(x)) <= 0:
        return {"lags": None, "Q": None, "df": None, "p": None}
    rho = acf(x, lags)[1:]
    q = n * (n + 2) * float(np.sum(rho ** 2 / (n - np.arange(1, lags + 1))))
    return {"lags": lags, "Q": q, "df": lags, "p": float(chi2_sf(q, lags))}


def jarque_bera(x: Sequence[float]) -> Dict[str, Any]:
    """JB = n/6 (S² + K²/4)，S 为偏度、K 为超额峰度（矩估计）；H0 下 χ²(2)，p = exp(−JB/2)。"""
    x = _finite(x)
    n = x.size
    if n < 8:
        return {"JB": None, "p": None}
    m = x.mean()
    s2 = float(np.mean((x - m) ** 2))
    if s2 <= 0:
        return {"JB": None, "p": None}
    s = float(np.mean((x - m) ** 3)) / s2 ** 1.5
    k = float(np.mean((x - m) ** 4)) / s2 ** 2 - 3.0
    jb = n / 6.0 * (s * s + k * k / 4.0)
    return {"JB": jb, "p": float(math.exp(-jb / 2.0))}


def shape(x: Sequence[float]) -> Dict[str, Optional[float]]:
    """样本偏度 G1 与超额峰度 G2（Joanes & Gill 1998 的 G1/G2 调整公式）。"""
    x = _finite(x)
    n = x.size
    out: Dict[str, Optional[float]] = {"skewness": None, "kurtosis": None}
    if n < 3:
        return out
    m, s = x.mean(), float(np.std(x))
    if s <= 0:
        return out
    g1 = float(np.mean((x - m) ** 3)) / s ** 3
    out["skewness"] = g1 * math.sqrt(n * (n - 1)) / (n - 2)
    if n > 3:
        g2 = float(np.mean((x - m) ** 4)) / s ** 4 - 3
        out["kurtosis"] = ((n + 1) * g2 + 6) * (n - 1) / ((n - 2) * (n - 3))
    return out


def outliers(x: Sequence[float]) -> Dict[str, Any]:
    """稳健 z = 0.6745 (x − 中位数) / MAD，|z| > 3.5 记为离群（Iglewicz–Hoaglin）；
    IQR 法：超出 [Q1 − 1.5 IQR, Q3 + 1.5 IQR] 为离群，超出 3 IQR 为极端离群。返回的位置是 0 起算的有效值序号。"""
    x = np.asarray(x, float)
    ok = np.isfinite(x)
    v = x[ok]
    pos = np.flatnonzero(ok)
    out: Dict[str, Any] = {"robust_z": {"count": 0, "rate": 0.0, "index": []},
                           "iqr": {"count": 0, "extreme": 0, "rate": 0.0, "index": [], "fences": None}}
    if v.size < 5:
        return out
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med)))
    if mad > 0:
        z = 0.6745 * (v - med) / mad
        hit = np.flatnonzero(np.abs(z) > 3.5)
        out["robust_z"] = {"count": int(hit.size), "rate": float(hit.size / v.size),
                           "index": [int(i) for i in pos[hit][:50]], "max_abs_z": float(np.max(np.abs(z)))}
    q1, q3 = (float(q) for q in np.percentile(v, [25, 75]))
    iqr = q3 - q1
    if iqr > 0:
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        hit = np.flatnonzero((v < lo) | (v > hi))
        ext = int(np.sum((v < q1 - 3 * iqr) | (v > q3 + 3 * iqr)))
        out["iqr"] = {"count": int(hit.size), "extreme": ext, "rate": float(hit.size / v.size),
                      "index": [int(i) for i in pos[hit][:50]], "fences": [lo, hi]}
    return out


def linear_trend(x: Sequence[float]) -> Dict[str, Any]:
    """x_t = a + b t + e 的最小二乘斜率、t 统计量与双侧 p 值（假定误差独立；自相关时 p 值偏小）。"""
    y = _finite(x)
    n = y.size
    if n < 6:
        return {"slope": None, "t": None, "p": None, "change_sd": None}
    t = np.arange(n, dtype=float)
    tc = t - t.mean()
    sxx = float(np.dot(tc, tc))
    b = float(np.dot(tc, y - y.mean()) / sxx)
    res = y - y.mean() - b * tc
    s2 = float(np.dot(res, res)) / (n - 2)
    sd = float(np.std(y, ddof=1))
    if s2 <= 0:
        return {"slope": b, "t": None, "p": None, "change_sd": None}
    tt = b / math.sqrt(s2 / sxx)
    return {"slope": b, "t": tt, "p": float(min(1.0, 2 * t_sf(abs(tt), n - 2))),
            "change_sd": (b * (n - 1) / sd) if sd > 0 else None}


def rolling_change(x: Sequence[float], k: int = 4) -> Dict[str, Any]:
    """把序列等分成 k 段：各段均值的极差（以段内合并标准差为单位）、段方差的最大 / 最小比，
    以及 Brown–Forsythe 检验（对 |x − 段中位数| 做单因子方差分析，对非正态稳健）的 p 值。"""
    y = _finite(x)
    n = y.size
    if n < 4 * k:
        return {"segments": None}
    segs = np.array_split(y, k)
    means = np.array([s.mean() for s in segs])
    vars_ = np.array([s.var(ddof=1) for s in segs])
    pooled = float(np.sqrt(np.mean(vars_)))
    out: Dict[str, Any] = {"segments": k, "means": [float(m) for m in means], "vars": [float(v) for v in vars_],
                           "mean_range_sd": float((means.max() - means.min()) / pooled) if pooled > 0 else None,
                           "var_ratio": float(vars_.max() / vars_.min()) if vars_.min() > 0 else None, "var_p": None}
    z = [np.abs(s - np.median(s)) for s in segs]
    zbar = float(np.mean(np.concatenate(z)))
    ssb = sum(len(g) * (g.mean() - zbar) ** 2 for g in z)
    ssw = sum(float(np.sum((g - g.mean()) ** 2)) for g in z)
    if ssw > 0:
        f = (ssb / (k - 1)) / (ssw / (n - k))
        out["var_p"] = float(f_sf(f, k - 1, n - k))
    return out


def adf(x: Sequence[float], lags: Optional[int] = None) -> Dict[str, Any]:
    """ADF 型回归 Δx_t = a + γ x_{t−1} + Σ δ_i Δx_{t−i} + e，报告 τ = γ̂ / se(γ̂) 与 MacKinnon 近似临界值。
    τ 小于（更负于）5% 临界值 → 拒绝单位根，序列可看作平稳；否则不能排除单位根（随机游走型漂移）。
    不计算精确 p 值。"""
    y = _finite(x)
    n = y.size
    if n < 20 or float(np.var(y)) <= 0:
        return {"stat": None, "lags": None, "crit": None, "stationary": None}
    if lags is None:
        lags = int(min(12, max(0, round((n - 1) ** (1 / 3)))))
    dy = np.diff(y)
    rows = dy.size - lags
    if rows < 10:
        return {"stat": None, "lags": None, "crit": None, "stationary": None}
    cols = [np.ones(rows), y[lags:-1]]
    for i in range(1, lags + 1):
        cols.append(dy[lags - i:dy.size - i])
    X = np.column_stack(cols)
    z = dy[lags:]
    coef, _, rank, _ = np.linalg.lstsq(X, z, rcond=None)
    if rank < X.shape[1]:
        return {"stat": None, "lags": lags, "crit": None, "stationary": None}
    res = z - X @ coef
    dof = rows - X.shape[1]
    s2 = float(np.dot(res, res)) / max(dof, 1)
    try:
        cov = s2 * np.linalg.inv(X.T @ X)
    except np.linalg.LinAlgError:
        return {"stat": None, "lags": lags, "crit": None, "stationary": None}
    se = math.sqrt(max(float(cov[1, 1]), 1e-300))
    tau = float(coef[1] / se)
    T = rows
    crit = {k: c0 + c1 / T + c2 / T ** 2 for k, (c0, c1, c2) in _ADF_CRIT.items()}
    return {"stat": tau, "lags": lags, "crit": crit, "stationary": bool(tau < crit["5%"]), "gamma": float(coef[1])}


def _bridge_p(b: float) -> float:
    """P(sup|Brownian bridge| > b) = 2 Σ (−1)^{j−1} exp(−2 j² b²)（Kolmogorov 分布）。"""
    if b <= 0.3:
        return 1.0
    s = sum((-1) ** (j - 1) * math.exp(-2 * j * j * b * b) for j in range(1, 101))
    return float(min(1.0, max(0.0, 2 * s)))


def _cusum_stat(y: np.ndarray) -> Dict[str, Any]:
    """一段数据上的均值 CUSUM 检验。k 为 |S_k| 最大处（前 k 个点为一段），B = max|S_k| / (σ_lr √n)。
    σ_lr 是长期标准差：先按 k 处两段均值去掉偏移，用残差的标准差 s 与一阶自相关 φ̂ 得
    σ_lr = s √((1+φ̂)/(1−φ̂))（φ̂ 截在 [0, 0.95]），使正自相关不至于被当成均值变化。"""
    n = y.size
    s = np.cumsum(y - y.mean())[:-1]
    k = int(np.argmax(np.abs(s))) + 1
    res = np.concatenate([y[:k] - y[:k].mean(), y[k:] - y[k:].mean()])
    sd = float(np.sqrt(np.dot(res, res) / max(n - 2, 1)))
    phi = 0.0
    if sd > 0 and n > 3:
        phi = float(np.dot(res[:-1], res[1:]) / np.dot(res, res))
        phi = min(max(phi, 0.0), 0.95)
    slr = sd * math.sqrt((1 + phi) / (1 - phi))
    b = float(np.abs(s[k - 1]) / (slr * math.sqrt(n))) if slr > 0 else 0.0
    return {"k": k, "B": b, "p": _bridge_p(b), "sd": sd, "phi": phi}


def change_points(x: Sequence[float], alpha: float = 0.01, max_cp: int = 5, min_seg: Optional[int] = None
                  ) -> Dict[str, Any]:
    """均值 CUSUM + 二分分割：在整段上找 |S_k| 最大处，若 B 的 p < alpha 就切开，对两段递归。
    B 用长期标准差标准化（考虑一阶自相关），强自相关时仍可能出现假的变化点，结论只作提示。
    返回位置为 1 起算的“新阶段的第一个点”（在有效值序列中的序号）；shift_sd 以段内标准差为单位。"""
    y = _finite(x)
    n = y.size
    if n < 20 or float(np.var(y)) <= 0:
        return {"found": False, "points": [], "first": None, "main": None}
    min_seg = min_seg or max(8, n // 50)
    found: List[Dict[str, Any]] = []
    top = _cusum_stat(y)

    def split(lo: int, hi: int) -> None:
        if len(found) >= max_cp or hi - lo < 2 * min_seg:
            return
        seg = y[lo:hi]
        c = _cusum_stat(seg)
        k = c["k"]
        if c["p"] >= alpha or k < min_seg or seg.size - k < min_seg or c["sd"] <= 0:
            return
        before, after = float(seg[:k].mean()), float(seg[k:].mean())
        found.append({"index": lo + k + 1, "stat": c["B"], "p": c["p"], "before": before, "after": after,
                      "shift_sd": (after - before) / c["sd"], "phi": c["phi"]})
        split(lo, lo + k)
        split(lo + k, hi)

    split(0, n)
    found.sort(key=lambda c: c["index"])
    main = max(found, key=lambda c: c["stat"]) if found else None
    return {"found": bool(found), "points": found, "first": found[0]["index"] if found else None,
            "main": main, "cusum_stat": top["B"], "cusum_p": top["p"], "cusum_k": top["k"] + 1}


def discreteness(x: Sequence[float]) -> Dict[str, Any]:
    """判断数值列是否为二值 / 计数 / 整数 / 比例 / 低分辨率 / 连续。计数数据给出方差 / 均值比（过度离散）。"""
    v = _finite(x)
    if v.size == 0:
        return {"kind": "empty", "distinct": 0}
    distinct = int(np.unique(v).size)
    integer = bool(np.all(np.abs(v - np.round(v)) < 1e-9))
    nonneg = bool(np.all(v >= 0))
    out: Dict[str, Any] = {"distinct": distinct, "integer": integer, "nonneg": nonneg}
    if distinct <= 2:
        out["kind"] = "binary"
        out["values"] = [float(u) for u in np.unique(v)]
    elif integer and nonneg:
        out["kind"] = "count"
        m = float(v.mean())
        out["mean"] = m
        out["dispersion"] = float(v.var(ddof=1) / m) if m > 0 and v.size > 1 else None
    elif integer:
        out["kind"] = "integer"
    elif nonneg and float(v.max()) <= 1.0 and distinct > 2:
        out["kind"] = "proportion"
    elif distinct <= max(10, int(0.02 * v.size)) and v.size >= 30:
        out["kind"] = "low_resolution"
        steps = np.diff(np.unique(v))
        out["resolution"] = float(np.min(steps)) if steps.size else None
    else:
        out["kind"] = "continuous"
    return out


def _runs(mask: np.ndarray) -> List[Tuple[int, int]]:
    """布尔序列中连续 True 段的 (起点, 长度)。"""
    out, start = [], None
    for i, m in enumerate(mask):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append((start, i - start))
            start = None
    if start is not None:
        out.append((start, len(mask) - start))
    return out


def missing_summary(cols: Dict[str, np.ndarray]) -> Dict[str, Any]:
    names = list(cols)
    M = np.column_stack([~np.isfinite(cols[c]) for c in names]) if names else np.zeros((0, 0), bool)
    n = M.shape[0]
    per: Dict[str, Any] = {}
    for j, c in enumerate(names):
        m = M[:, j]
        runs = _runs(m)
        cnt = int(m.sum())
        longest = max((l for _, l in runs), default=0)
        if cnt == 0:
            pat = "none"
        elif runs and all(s == 0 or s + l == n for s, l in runs):
            pat = "edge"
        elif longest >= max(5, int(0.01 * n)):
            pat = "block"
        else:
            pat = "scattered"
        per[c] = {"count": cnt, "rate": cnt / n if n else 0.0, "longest_run": longest, "runs": len(runs),
                  "pattern": pat, "first": int(np.argmax(m)) + 1 if cnt else None}
    total = int(M.sum())
    rows_any = int(M.any(axis=1).sum()) if n else 0
    rows_all = int(M.all(axis=1).sum()) if n and names else 0
    patterns: Dict[str, int] = {}
    if n and total:
        for row in M[M.any(axis=1)]:
            key = "+".join(names[j] for j in np.flatnonzero(row))
            patterns[key] = patterns.get(key, 0) + 1
    top = sorted(patterns.items(), key=lambda kv: -kv[1])[:5]
    return {"total": total, "rate": total / M.size if M.size else 0.0, "rows_any": rows_any, "rows_all": rows_all,
            "complete_rows": n - rows_any, "per_column": per,
            "patterns": [{"columns": k.split("+"), "rows": v} for k, v in top]}


def multivariate(X: np.ndarray, names: List[str]) -> Dict[str, Any]:
    """完整行上的相关矩阵、特征值、条件数、方差膨胀因子、90% 方差所需主成分数，及 Mardia 多元峰度。"""
    n, p = X.shape
    out: Dict[str, Any] = {"rows": n, "dim": p}
    if p < 2 or n < 3:
        return out
    sd = X.std(axis=0, ddof=1)
    keep = sd > 0
    if keep.sum() < 2:
        out["note"] = "可用的非常数列不足 2 列"
        return out
    Xk = X[:, keep]
    kn = [nm for nm, k in zip(names, keep) if k]
    R = np.corrcoef(Xk, rowvar=False)
    ev = np.sort(np.linalg.eigvalsh(R))[::-1]
    lam_min = float(max(ev[-1], 0.0))
    cond = float(ev[0] / lam_min) if lam_min > 1e-12 * ev[0] else float("inf")
    cum = np.cumsum(ev) / ev.sum()
    pairs = []
    q = Xk.shape[1]
    for i in range(q):
        for j in range(i + 1, q):
            pairs.append((abs(float(R[i, j])), float(R[i, j]), kn[i], kn[j]))
    pairs.sort(reverse=True)
    out.update(columns=kn, eigenvalues=[float(e) for e in ev], cond=cond,
               rank_deficient=bool(not math.isfinite(cond) or n <= q),
               n_pc90=int(np.searchsorted(cum, 0.9) + 1), n_pc95=int(np.searchsorted(cum, 0.95) + 1),
               max_abs_corr=pairs[0][0] if pairs else 0.0,
               top_pairs=[{"a": a, "b": b, "r": rv} for _, rv, a, b in pairs[:10]])
    if q <= CORR_MATRIX_MAX:
        out["corr"] = [[round(float(v), 3) for v in row] for row in R]
    if math.isfinite(cond):
        try:
            out["max_vif"] = float(np.max(np.diag(np.linalg.inv(R))))
        except np.linalg.LinAlgError:
            out["max_vif"] = None
    # Mardia 多元峰度：b₂,p = mean(d⁴)，H0 下 z = (b₂,p − p(p+2)) / √(8p(p+2)/n) ~ N(0,1)
    if n > q + 2 and math.isfinite(cond):
        Z = Xk - Xk.mean(axis=0)
        S = np.cov(Xk, rowvar=False)
        try:
            d2 = np.einsum("ij,jk,ik->i", Z, np.linalg.inv(S), Z)
            b2 = float(np.mean(d2 ** 2)) * ((n - 1) / n) ** 2
            e = q * (q + 2)
            out["mardia_kurtosis"] = {"b2p": b2, "expected": float(e), "z": (b2 - e) / math.sqrt(8 * e / n)}
        except np.linalg.LinAlgError:
            pass
    return out


def label_summary(values: List[Any], numeric: bool) -> Dict[str, Any]:
    """标签列：故障比例、首个故障位置、故障段数、建议的第一阶段窗口（首个故障之前的行）。"""
    n = len(values)
    if numeric:
        arr = np.asarray(values, float)
        fault = np.isfinite(arr) & (arr != 0)
        rule = "非零即故障"
    else:
        toks = [str(v).strip().lower() for v in values]
        normal = np.array([t in _NORMAL_TOKENS for t in toks])
        rule = "取值为 0 / normal / 正常 等视为正常，其余为故障"
        if normal.sum() == 0 and n:
            first = toks[0]
            normal = np.array([t == first for t in toks])
            rule = f"按第一行的取值“{values[0]}”当作正常"
        fault = ~normal
    cnt = int(fault.sum())
    runs = _runs(fault)
    first = int(np.argmax(fault)) + 1 if cnt else None
    levels = sorted({str(v) for v in values})[:20]
    return {"n": n, "faults": cnt, "rate": cnt / n if n else 0.0, "first_fault": first, "episodes": len(runs),
            "rule": rule, "levels": levels,
            "phase1": [1, first - 1] if first and first > 1 else ([1, n] if not cnt else None)}


def time_summary(values: List[Any], numeric: bool) -> Dict[str, Any]:
    """时间列：是否递增、重复（子组）、采样间隔是否均匀。"""
    n = len(values)
    out: Dict[str, Any] = {"n": n}
    if numeric:
        t = np.asarray(values, float)
        ok = np.isfinite(t)
        tt = t[ok]
        d = np.diff(tt)
        out["missing"] = int(n - ok.sum())
        out["sorted"] = bool(np.all(d >= 0)) if d.size else True
        out["duplicates"] = int(np.sum(d == 0))
        pos = d[d > 0]
        out["gap_cv"] = float(pos.std() / pos.mean()) if pos.size > 2 and pos.mean() > 0 else None
        keys = [float(v) for v in tt]
    else:
        keys = [str(v) for v in values if str(v) != ""]
        out["missing"] = n - len(keys)
        out["sorted"] = all(a <= b for a, b in zip(keys, keys[1:]))
        out["duplicates"] = sum(1 for a, b in zip(keys, keys[1:]) if a == b)
        out["gap_cv"] = None
    # 连续重复成块 → 子组；各块大小相同则给出子组大小
    if out["duplicates"]:
        sizes, cur = [], 1
        for a, b in zip(keys, keys[1:]):
            if a == b:
                cur += 1
            else:
                sizes.append(cur)
                cur = 1
        sizes.append(cur)
        out["subgroups"] = len(sizes)
        vals, cnts = np.unique(sizes, return_counts=True)
        mode = int(vals[np.argmax(cnts)])
        out["subgroup_size"] = mode if mode > 1 else None
        out["subgroup_equal"] = bool(len(vals) == 1)
    return out


def histogram(y: np.ndarray, max_bins: int = 40) -> Dict[str, Any]:
    n = y.size
    q1, q3 = np.percentile(y, [25, 75])
    iqr = q3 - q1
    lo, hi = float(y.min()), float(y.max())
    if hi <= lo:
        return {"edges": [lo - 0.5, lo + 0.5], "counts": [int(n)]}
    width = 2 * iqr / n ** (1 / 3) if iqr > 0 else (hi - lo) / 10
    bins = int(min(max_bins, max(8, math.ceil((hi - lo) / width)))) if width > 0 else 10
    counts, edges = np.histogram(y, bins=bins)
    return {"edges": [float(e) for e in edges], "counts": [int(c) for c in counts]}


def _plot(y: np.ndarray, rho: np.ndarray, cp: Dict[str, Any], phase1: Optional[List[int]]) -> Dict[str, Any]:
    n = y.size
    step = max(1, math.ceil(n / PLOT_POINTS))
    idx = np.arange(0, n, step)
    return {"n": n, "idx": [int(i) + 1 for i in idx], "y": [r(v, 5) for v in y[idx]],
            "mean": float(y.mean()), "sd": float(y.std(ddof=1)) if n > 1 else 0.0,
            "acf": [r(v, 4) for v in rho[1:]], "band": 1.96 / math.sqrt(n) if n else None,
            "hist": histogram(y), "change_points": [c["index"] for c in cp.get("points", [])],
            "segments": _segments(y, cp), "phase1": phase1}


def _segments(y: np.ndarray, cp: Dict[str, Any]) -> List[Dict[str, Any]]:
    cuts = [0] + [c["index"] - 1 for c in cp.get("points", [])] + [y.size]
    return [{"from": a + 1, "to": b, "mean": float(y[a:b].mean())} for a, b in zip(cuts, cuts[1:]) if b > a]


# ====================================================================== 单列体检
def column_report(x: np.ndarray, max_lag: int = MAX_LAG) -> Dict[str, Any]:
    v = _finite(x)
    n = v.size
    out: Dict[str, Any] = {"n": int(n), "missing": int(np.asarray(x).size - n)}
    if n == 0:
        out["empty"] = True
        return out
    sd = float(np.std(v, ddof=1)) if n > 1 else 0.0
    mean = float(v.mean())
    out.update(mean=mean, sd=sd, min=float(v.min()), max=float(v.max()), median=float(np.median(v)))
    distinct = int(np.unique(v).size)
    mode_share = float(np.max(np.unique(v, return_counts=True)[1]) / n)
    out["distinct"] = distinct
    out["mode_share"] = mode_share
    out["constant"] = bool(distinct <= 1 or sd <= 1e-12 * max(1.0, abs(mean)))
    out["discrete"] = discreteness(v)
    # 近似常数：连续量绝大多数取同一个值，或相对波动极小（二值、计数、比例列里大量 0 是正常的，不算）
    cont = out["discrete"]["kind"] in ("continuous", "low_resolution", "integer")
    out["near_constant"] = bool(not out["constant"] and ((cont and mode_share >= 0.95) or
                                                         (sd > 0 and abs(mean) > 0 and sd / abs(mean) < 1e-6)))
    if out["constant"] or n < 3:
        return out
    out.update(shape(v))
    out["jarque_bera"] = jarque_bera(v)
    norm: Dict[str, Any] = {}
    try:
        if 3 <= n <= 5000:
            sw = shapiro_wilk(v)
            norm["test"], norm["stat"], norm["p"] = "Shapiro-Wilk", sw["W"], sw["p"]
        else:
            ad = anderson_darling(v)
            norm["test"], norm["stat"], norm["p"] = "Anderson-Darling", ad["A2"], ad["p"]
    except StatsError as e:
        norm["error"] = str(e)
    out["normality"] = norm
    out["outliers"] = outliers(v)
    lags = int(min(max_lag, max(1, n // 4)))
    rho = acf(v, lags)
    out["acf"] = [float(a) for a in rho[1:]]
    out["lag1"] = float(rho[1]) if rho.size > 1 else None
    out["ljung_box"] = ljung_box(v, min(max_lag, max(1, n // 5)))
    out["trend"] = linear_trend(v)
    out["rolling"] = rolling_change(v)
    out["adf"] = adf(v)
    out["change"] = change_points(v)
    return out


# ====================================================================== 状态判定
def _st(*levels: str) -> str:
    return max(levels, key=lambda s: STATUS_RANK[s]) if levels else "ok"


def _norm_status(c: Dict[str, Any]) -> str:
    p = (c.get("normality") or {}).get("p")
    jb = (c.get("jarque_bera") or {}).get("p")
    sk, ku = abs(c.get("skewness") or 0), abs(c.get("kurtosis") or 0)
    ps = [q for q in (p, jb) if q is not None]
    if not ps:
        return "ok"
    if min(ps) >= 0.05:
        return "ok"
    if sk >= 1 or ku >= 3:
        return "bad"
    if sk >= 0.5 or ku >= 1 or min(ps) < 0.01:
        return "warn"
    return "ok"


def _ac_status(c: Dict[str, Any]) -> str:
    lb = c.get("ljung_box") or {}
    p, r1 = lb.get("p"), abs(c.get("lag1") or 0)
    if p is None:
        return "ok"
    if p < 0.01 and r1 >= 0.2:
        return "bad"
    if p < 0.01:
        return "warn"
    return "ok"


def _out_status(c: Dict[str, Any]) -> str:
    rate = ((c.get("outliers") or {}).get("robust_z") or {}).get("rate") or 0.0
    cnt = ((c.get("outliers") or {}).get("robust_z") or {}).get("count") or 0
    if cnt == 0 or rate < 0.001:
        return "ok"
    return "warn" if rate < 0.02 else "bad"


def _trend_status(c: Dict[str, Any]) -> str:
    tr, ad, ro = c.get("trend") or {}, c.get("adf") or {}, c.get("rolling") or {}
    levels = ["ok"]
    if tr.get("p") is not None and tr["p"] < 0.01 and abs(tr.get("change_sd") or 0) >= 0.5:
        levels.append("warn")
    if ad.get("stationary") is False:
        levels.append("warn")
    if ro.get("var_p") is not None and ro["var_p"] < 0.01 and (ro.get("var_ratio") or 1) >= 2:
        levels.append("warn")
    if len([s for s in levels if s == "warn"]) >= 2:
        return "bad"
    return _st(*levels)


def _cp_status(c: Dict[str, Any]) -> str:
    ch = c.get("change") or {}
    m = ch.get("main")
    if not m:
        return "ok"
    return "bad" if abs(m["shift_sd"]) >= 1.0 else "warn"


# ====================================================================== 汇总
def _names(cols: List[str], k: int = 6) -> str:
    return "、".join(cols[:k]) + (f" 等 {len(cols)} 列" if len(cols) > k else "")


def _names_en(cols: List[str], k: int = 6) -> str:
    return ", ".join(cols[:k]) + (f" and {len(cols) - k} more" if len(cols) > k else "")


def _check(key: str, zh: str, en: str, status: str, value_zh: str, value_en: str, explain_zh: str, explain_en: str,
           columns: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"key": key, "name": {"zh": zh, "en": en}, "status": status, "value": {"zh": value_zh, "en": value_en},
            "explain": {"zh": explain_zh, "en": explain_en}, "columns": columns or []}


def _fmt(v: Any, d: int = 3) -> str:
    if v is None:
        return "—"
    if isinstance(v, float) and not math.isfinite(v):
        return "∞"
    if isinstance(v, (int, np.integer)) and not isinstance(v, bool):
        return str(int(v))
    x = float(v)
    if x != 0 and (abs(x) < 1e-3 or abs(x) >= 1e5):
        return f"{x:.2e}"
    s = f"{x:.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def _pfmt(p: Optional[float]) -> str:
    if p is None:
        return "p = —"
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def run(columns: Dict[str, np.ndarray], time: Optional[Tuple[str, List[Any], bool]] = None,
        label: Optional[Tuple[str, List[Any], bool]] = None, max_lag: int = MAX_LAG) -> Dict[str, Any]:
    """columns：{列名: 数值数组}；time / label：(列名, 取值列表, 是否数值列) 或 None。"""
    names = list(columns)
    if not names:
        raise ValueError("请至少选择 1 个数值列")
    n_rows = len(next(iter(columns.values())))
    per = {c: column_report(columns[c], max_lag) for c in names}
    p = len(names)
    miss = missing_summary(columns)
    checks: List[Dict[str, Any]] = []

    # ---- 1. 样本量与维数
    X_full = np.column_stack([np.asarray(columns[c], float) for c in names])
    complete = np.all(np.isfinite(X_full), axis=1)
    n_complete = int(complete.sum())
    if p == 1:
        n_eff = per[names[0]]["n"]
        st = "bad" if n_eff < 30 else ("warn" if n_eff < 100 else "ok")
        ez = ("单变量控制图的参数（均值、σ）要从第一阶段估计；n < 100 时估计误差会让实际 ARL₀ 明显偏离设计值。"
              if st != "ok" else "样本量足以估计均值与 σ，并留出第二阶段做验证。")
        ee = ("Univariate chart parameters (mean, σ) are estimated from Phase I; with n < 100 estimation error moves the "
              "actual ARL₀ well away from its design value." if st != "ok" else
              "Enough data to estimate the mean and σ and still keep a Phase II hold-out.")
    else:
        n_eff = n_complete
        st = "bad" if n_eff <= p + 1 else ("warn" if n_eff < max(100, 10 * p) else "ok")
        ez = (f"多元图要估计 {p}×{p} 协方差矩阵；完整行数少于 max(100, 10p) = {max(100, 10 * p)} 时估计不稳定，"
              "T² 控制限会偏离、误报增多。" if st != "ok" else f"完整行数足以估计 {p} 维协方差矩阵。")
        ee = (f"Multivariate charts estimate a {p}×{p} covariance matrix; with fewer than max(100, 10p) = "
              f"{max(100, 10 * p)} complete rows the estimate is unstable and T² limits drift, raising false alarms."
              if st != "ok" else f"Enough complete rows to estimate a {p}-dimensional covariance matrix.")
    checks.append(_check("size", "样本量与维数", "Sample size and dimension", st,
                         f"{n_rows} 行 × {p} 个数值列（完整行 {n_complete}）",
                         f"{n_rows} rows × {p} numeric columns ({n_complete} complete)", ez, ee))

    # ---- 2. 缺失值
    mc = [c for c in names if miss["per_column"][c]["count"]]
    if not mc:
        checks.append(_check("missing", "缺失值", "Missing values", "ok", "没有缺失", "none",
                             "所有所选列都完整。", "All selected columns are complete."))
    else:
        worst = max(miss["per_column"][c]["rate"] for c in mc)
        blocks = [c for c in mc if miss["per_column"][c]["pattern"] == "block"]
        st = "bad" if worst >= 0.2 or miss["rate"] >= 0.1 else "warn"
        pat_zh = "；成段缺失：" + _names(blocks) if blocks else "；以零散缺失为主"
        pat_en = "; block gaps in " + _names_en(blocks) if blocks else "; mostly scattered"
        if miss["rows_all"]:
            pat_zh += f"；{miss['rows_all']} 行所有列同时缺失（可能是停机或采集中断）"
            pat_en += f"; {miss['rows_all']} rows missing in every column (likely downtime or a logging gap)"
        checks.append(_check(
            "missing", "缺失值", "Missing values", st,
            f"共 {miss['total']} 个（{_fmt(100 * miss['rate'], 2)}%），{miss['rows_any']} 行含缺失{pat_zh}",
            f"{miss['total']} cells ({_fmt(100 * miss['rate'], 2)}%), {miss['rows_any']} rows affected{pat_en}",
            "控制图按时间顺序计算：直接删行会把前后两个时刻拼在一起，影响移动极差、EWMA 和自相关；"
            "成段缺失时宜分段分析或按时间插值，并在论文里说明处理方式。",
            "Control charts are computed in time order: dropping rows splices non-adjacent times and distorts moving "
            "ranges, EWMA and autocorrelation. For block gaps analyse segments separately or interpolate in time, and "
            "report how missing values were handled.", mc))

    # ---- 3. 常数 / 近似常数列
    const = [c for c in names if per[c].get("constant")]
    near = [c for c in names if per[c].get("near_constant")]
    if const or near:
        st = "bad" if const and p > 1 else "warn"
        checks.append(_check(
            "constant", "常数 / 近似常数列", "Constant / near-constant columns", st,
            ("常数列：" + _names(const) if const else "") + ("；" if const and near else "") +
            ("近似常数：" + _names(near) if near else ""),
            ("constant: " + _names_en(const) if const else "") + ("; " if const and near else "") +
            ("near-constant: " + _names_en(near) if near else ""),
            "常数列没有波动，σ 估计为 0，单变量图无法画；放进多元图会使协方差矩阵奇异。建议剔除；"
            "近似常数列多为测量分辨率不足或设定值，先检查测量系统。",
            "A constant column has zero variation (σ = 0) and makes the covariance matrix singular in multivariate "
            "charts; drop it. Near-constant columns usually mean poor measurement resolution or a set-point; check the "
            "measurement system.", const + near))
    else:
        checks.append(_check("constant", "常数 / 近似常数列", "Constant / near-constant columns", "ok", "没有", "none",
                             "各列都有正常波动。", "Every column varies."))

    active = [c for c in names if not per[c].get("constant") and per[c].get("n", 0) >= 3]

    # ---- 4. 离群点
    oc = {c: _out_status(per[c]) for c in active}
    flag = [c for c in active if oc[c] != "ok"]
    tot = sum(((per[c].get("outliers") or {}).get("robust_z") or {}).get("count", 0) for c in active)
    tot_iqr = sum(((per[c].get("outliers") or {}).get("iqr") or {}).get("count", 0) for c in active)
    checks.append(_check(
        "outliers", "离群点", "Outliers", _st(*oc.values()),
        f"稳健 z（|z| > 3.5）共 {tot} 个；IQR 法共 {tot_iqr} 个" + (f"；集中在 {_names(flag)}" if flag else ""),
        f"robust z (|z| > 3.5): {tot}; IQR rule: {tot_iqr}" + (f"; mainly {_names_en(flag)}" if flag else ""),
        "第一阶段里的离群点会抬高 σ 估计、放宽控制限，使第二阶段检出变慢；应先查明原因（可归因原因则剔除），"
        "或改用稳健估计（中位数、MAD、移动极差中位数）。偏态分布的长尾会被误判为离群点，请结合分布形状看。",
        "Outliers in Phase I inflate the σ estimate, widen the limits and slow Phase II detection. Investigate them "
        "(remove those with an assignable cause) or use robust estimates (median, MAD, median moving range). The long "
        "tail of a skewed distribution can look like outliers, so read this together with the shape check.", flag))

    # ---- 5. 分布形状
    ns = {c: _norm_status(per[c]) for c in active}
    nn = [c for c in active if ns[c] != "ok"]
    desc = []
    for c in nn[:4]:
        q = per[c]
        desc.append((f"{c}（偏度 {_fmt(q.get('skewness'), 2)}，超额峰度 {_fmt(q.get('kurtosis'), 2)}，"
                     f"{(q.get('normality') or {}).get('test', 'JB')} {_pfmt((q.get('normality') or {}).get('p'))}）",
                     f"{c} (skewness {_fmt(q.get('skewness'), 2)}, excess kurtosis {_fmt(q.get('kurtosis'), 2)}, "
                     f"{(q.get('normality') or {}).get('test', 'JB')} {_pfmt((q.get('normality') or {}).get('p'))})"))
    checks.append(_check(
        "normality", "分布形状（正态性）", "Distribution shape (normality)", _st(*ns.values()) if ns else "ok",
        ("偏离正态：" + "；".join(d[0] for d in desc) + ("……" if len(nn) > 4 else "")) if nn else "各列与正态没有明显差异",
        ("non-normal: " + "; ".join(d[1] for d in desc) + ("…" if len(nn) > 4 else "")) if nn else "no clear departure",
        "Shewhart 单值图和 T² 图的控制限依赖正态假设：右偏或厚尾时一侧误报增多、实际 ARL₀ 低于设计值。"
        "可做 Box-Cox 变换、用非参数 / 自助法（bootstrap）控制限，或用小 λ 的 EWMA（对非正态较稳健）。"
        "样本很大时轻微偏离也会显著，请同时看偏度和峰度的大小。",
        "Shewhart individuals and T² limits assume normality: with right skew or heavy tails one side alarms more often "
        "and the actual ARL₀ falls below its design value. Use a Box-Cox transform, nonparametric / bootstrap limits, "
        "or an EWMA with small λ (fairly robust to non-normality). With large samples tiny departures are significant, "
        "so look at the size of skewness and kurtosis too.", nn))

    # ---- 6. 自相关
    acs = {c: _ac_status(per[c]) for c in active}
    ac = [c for c in active if acs[c] != "ok"]
    r1s = [abs(per[c].get("lag1") or 0) for c in active]
    lbtxt = []
    for c in ac[:4]:
        lb = per[c]["ljung_box"]
        lbtxt.append((f"{c}（r₁ = {_fmt(per[c].get('lag1'), 2)}，Ljung–Box Q({lb['lags']}) = {_fmt(lb['Q'], 1)}，{_pfmt(lb['p'])}）",
                      f"{c} (r₁ = {_fmt(per[c].get('lag1'), 2)}, Ljung–Box Q({lb['lags']}) = {_fmt(lb['Q'], 1)}, {_pfmt(lb['p'])})"))
    checks.append(_check(
        "autocorr", "自相关", "Autocorrelation", _st(*acs.values()) if acs else "ok",
        ("有自相关：" + "；".join(t[0] for t in lbtxt) + ("……" if len(ac) > 4 else "")) if ac else
        f"没有显著自相关（最大 |r₁| = {_fmt(max(r1s) if r1s else 0, 2)}）",
        ("autocorrelated: " + "; ".join(t[1] for t in lbtxt) + ("…" if len(ac) > 4 else "")) if ac else
        f"no significant autocorrelation (max |r₁| = {_fmt(max(r1s) if r1s else 0, 2)})",
        "常规控制图假设观测相互独立。正自相关时移动极差会低估 σ，控制限偏窄，虚警明显增多（实际 ARL₀ 远低于 370）。"
        "可先拟合 AR / ARIMA 模型，对残差画控制图；或用批均值；或在自相关过程下用模拟重新校准控制限。"
        "注意：均值的阶段性变化也会让 ACF 拖尾，请结合“阶段性变化”一项判断。",
        "Standard charts assume independent observations. With positive autocorrelation the moving range underestimates "
        "σ, the limits are too narrow and false alarms rise sharply (actual ARL₀ far below 370). Fit an AR / ARIMA "
        "model and chart the residuals, use batch means, or recalibrate the limits by simulation under the "
        "autocorrelated process. Note that a step change in the mean also makes the ACF decay slowly; read this "
        "together with the regime-change check.", ac))

    # ---- 7. 平稳性与趋势
    ts = {c: _trend_status(per[c]) for c in active}
    tr = [c for c in active if ts[c] != "ok"]
    ttxt = []
    for c in tr[:4]:
        q = per[c]
        a = q.get("adf") or {}
        ttxt.append((f"{c}（趋势斜率 {_pfmt((q.get('trend') or {}).get('p'))}，全程变化 {_fmt((q.get('trend') or {}).get('change_sd'), 2)}σ；"
                     f"ADF τ = {_fmt(a.get('stat'), 2)}，5% 临界值 {_fmt((a.get('crit') or {}).get('5%'), 2)}）",
                     f"{c} (trend slope {_pfmt((q.get('trend') or {}).get('p'))}, total change {_fmt((q.get('trend') or {}).get('change_sd'), 2)}σ; "
                     f"ADF τ = {_fmt(a.get('stat'), 2)}, 5% critical value {_fmt((a.get('crit') or {}).get('5%'), 2)})"))
    checks.append(_check(
        "stationarity", "平稳性与趋势", "Stationarity and trend", _st(*ts.values()) if ts else "ok",
        ("可能不平稳：" + "；".join(t[0] for t in ttxt) + ("……" if len(tr) > 4 else "")) if tr else "没有明显趋势，ADF 拒绝单位根",
        ("possibly non-stationary: " + "; ".join(t[1] for t in ttxt) + ("…" if len(tr) > 4 else "")) if tr else
        "no clear trend; ADF rejects a unit root",
        "第一阶段要求过程处于统计受控（稳态）状态。有趋势、漂移或方差变化时，估计出的均值和 σ 不代表在控过程；"
        "先查明原因，必要时去趋势 / 差分后对残差监控。ADF 只给出统计量和近似临界值（不含精确 p 值），"
        "自相关会让趋势 t 检验的 p 值偏小。",
        "Phase I requires a process in statistical control. With a trend, drift or changing variance, the estimated "
        "mean and σ do not describe the in-control process; find the cause and, if needed, detrend / difference and "
        "monitor residuals. ADF is reported as a statistic with approximate critical values (no exact p-value); "
        "autocorrelation makes the trend t-test p-value too small.", tr))

    # ---- 8. 阶段性变化
    cps = {c: _cp_status(per[c]) for c in active}
    cpc = [c for c in active if cps[c] != "ok"]
    ctxt = []
    for c in cpc[:4]:
        m = per[c]["change"]["main"]
        ctxt.append((f"{c}：第 {m['index']} 个点附近，均值 {_fmt(m['before'], 3)} → {_fmt(m['after'], 3)}（{_fmt(m['shift_sd'], 2)}σ）",
                     f"{c}: near point {m['index']}, mean {_fmt(m['before'], 3)} → {_fmt(m['after'], 3)} ({_fmt(m['shift_sd'], 2)}σ)"))
    checks.append(_check(
        "change", "可能的阶段性变化", "Possible regime change", _st(*cps.values()) if cps else "ok",
        "；".join(t[0] for t in ctxt) + ("……" if len(cpc) > 4 else "") if cpc else "均值 CUSUM 没有发现显著变化点",
        "; ".join(t[1] for t in ctxt) + ("…" if len(cpc) > 4 else "") if cpc else "mean CUSUM found no significant change point",
        "变化点由均值 CUSUM 与二分分割粗略估计（显著性 0.01，σ 用移动极差中位数估计）。若变化点前的数据稳定，"
        "可作为第一阶段估计参数；变化点本身值得查找可归因原因。自相关会造成假的变化点。",
        "Change points are rough estimates from a mean CUSUM with binary segmentation (level 0.01, σ from the median "
        "moving range). If the data before the change are stable they can serve as Phase I; the change itself is worth "
        "tracing to an assignable cause. Autocorrelation can create spurious change points.", cpc))

    # ---- 9. 多元相关与条件数
    mv: Dict[str, Any] = {}
    if p >= 2:
        mv = multivariate(X_full[complete][:, [names.index(c) for c in names]], names)
        cond, mx = mv.get("cond"), mv.get("max_abs_corr") or 0
        if cond is None:
            st, vz, ve = "warn", mv.get("note", "完整行太少"), "too few usable rows"
        else:
            st = "bad" if (not math.isfinite(cond) or cond > 1000 or mx > 0.95 or mv.get("rank_deficient")) else \
                ("warn" if cond > 30 or mx > 0.8 else "ok")
            top = mv.get("top_pairs") or []
            vz = (f"相关矩阵条件数 {_fmt(cond, 1)}，最大 |r| = {_fmt(mx, 2)}" +
                  (f"（{top[0]['a']} 与 {top[0]['b']}）" if top else "") + f"；前 {mv.get('n_pc90')} 个主成分解释 90% 方差")
            ve = (f"condition number {_fmt(cond, 1)}, max |r| = {_fmt(mx, 2)}" +
                  (f" ({top[0]['a']} vs {top[0]['b']})" if top else "") + f"; {mv.get('n_pc90')} PCs explain 90% of variance")
        checks.append(_check(
            "collinearity", "多元相关与共线性", "Correlation and collinearity", st, vz, ve,
            "变量高度相关（条件数 > 30 或 |r| > 0.8）时，T² 中的协方差逆矩阵不稳定，小样本下尤其严重。"
            "建议用 PCA 监控（主成分 T² + 残差 SPE），并检查是否有重复或可由其他列算出的变量。",
            "With strong correlation (condition number > 30 or |r| > 0.8) the inverse covariance in T² is unstable, "
            "especially with small samples. Monitor with PCA (T² on the retained components plus the residual SPE) "
            "and check for duplicated or derived variables."))

    # ---- 10. 离散性
    kinds = {c: per[c]["discrete"]["kind"] for c in names if per[c].get("n")}
    cnt_cols = [c for c, k in kinds.items() if k == "count"]
    bin_cols = [c for c, k in kinds.items() if k == "binary" and not per[c].get("constant")]
    low = [c for c, k in kinds.items() if k == "low_resolution"]
    prop = [c for c, k in kinds.items() if k == "proportion"]
    over = [c for c in cnt_cols if (per[c]["discrete"].get("dispersion") or 0) > 1.5]
    if cnt_cols or bin_cols or low or prop:
        parts_zh, parts_en = [], []
        if cnt_cols:
            parts_zh.append("计数型：" + _names(cnt_cols) + (f"（{_names(over)} 方差 / 均值 > 1.5，过度离散）" if over else ""))
            parts_en.append("counts: " + _names_en(cnt_cols) + (f" ({_names_en(over)} overdispersed, var/mean > 1.5)" if over else ""))
        if bin_cols:
            parts_zh.append("二值：" + _names(bin_cols))
            parts_en.append("binary: " + _names_en(bin_cols))
        if prop:
            parts_zh.append("比例（0–1）：" + _names(prop))
            parts_en.append("proportions (0–1): " + _names_en(prop))
        if low:
            parts_zh.append("取值很少（分辨率低）：" + _names(low))
            parts_en.append("few distinct values (low resolution): " + _names_en(low))
        checks.append(_check(
            "discrete", "离散 / 计数数据", "Discrete / count data", "warn", "；".join(parts_zh), "; ".join(parts_en),
            "计数（缺陷数）宜用 C / U 图，二值或不合格品比例宜用 P / NP 图，而不是正态假设下的单值图；"
            "过度离散时泊松限过窄，可用 Laney U′ 或负二项限。取值很少的连续量通常是测量分辨率不足，先做测量系统分析。",
            "Counts (defects) call for C / U charts and binary or fraction-defective data for P / NP charts rather "
            "than normal-theory individuals charts; with overdispersion Poisson limits are too narrow (use Laney U′ "
            "or negative-binomial limits). A continuous measurement with very few distinct values usually means poor "
            "resolution; run a measurement-system study first.", cnt_cols + bin_cols + prop + low))
    else:
        checks.append(_check("discrete", "离散 / 计数数据", "Discrete / count data", "ok", "均为连续型测量",
                             "all continuous", "可以按计量型（连续）数据选择控制图。",
                             "Variables (continuous) charts are appropriate."))

    # ---- 11. 时间列
    tinfo = None
    if time is not None:
        tname, tvals, tnum = time
        tinfo = time_summary(tvals, tnum)
        tinfo["column"] = tname
        st = "ok"
        vz, ve = "按时间递增，间隔均匀", "increasing and evenly spaced"
        if not tinfo["sorted"]:
            st, vz, ve = "bad", "没有按时间排序", "not in time order"
        elif tinfo.get("duplicates"):
            st = "warn"
            sz = tinfo.get("subgroup_size")
            vz = f"同一时刻有多个观测（{tinfo.get('subgroups')} 组" + (f"，子组大小 {sz}" if sz else "") + "）"
            ve = f"several observations per time stamp ({tinfo.get('subgroups')} groups" + (f", subgroup size {sz}" if sz else "") + ")"
        elif tinfo.get("gap_cv") is not None and tinfo["gap_cv"] > 0.5:
            st, vz, ve = "warn", f"采样间隔不均匀（变异系数 {_fmt(tinfo['gap_cv'], 2)}）", f"uneven sampling (CV of gaps {_fmt(tinfo['gap_cv'], 2)})"
        checks.append(_check(
            "time", "时间顺序与子组", "Time order and subgroups", st, vz, ve,
            "控制图、自相关和变化点都依赖时间顺序；未排序请先按时间列排序。同一时刻多个观测构成理性子组，"
            "可用 X̄-R / X̄-S 图；采样间隔不均时 EWMA 等记忆型统计量的含义会改变。",
            "Control charts, autocorrelation and change points all rely on time order; sort by the time column first. "
            "Several observations per time stamp form rational subgroups suited to X̄-R / X̄-S charts; with uneven "
            "sampling the meaning of memory-based statistics such as EWMA changes.", [tname]))

    # ---- 12. 标签与第一阶段
    linfo = None
    if label is not None:
        lname, lvals, lnum = label
        linfo = label_summary(lvals, lnum)
        linfo["column"] = lname
    p1 = _phase1(per, active, n_rows, p, linfo, complete)
    need = 100 if p == 1 else max(100, 10 * p)
    plen = p1["length"]
    st = "ok" if plen >= need else ("warn" if plen >= max(30, p + 2) else "bad")
    if linfo is not None:
        if not linfo["faults"]:
            vz = f"标签列「{linfo['column']}」里没有故障，全部 {n_rows} 行可作为第一阶段（或留一部分做验证）"
            ve = f"label column '{linfo['column']}' has no faults; all {n_rows} rows can serve as Phase I (or keep some for validation)"
        else:
            vz = (f"标签列「{linfo['column']}」：故障 {linfo['faults']} 行（{_fmt(100 * linfo['rate'], 1)}%），"
                  f"首个故障在第 {linfo['first_fault']} 行，共 {linfo['episodes']} 段；建议第一阶段为第 1–{p1['end']} 行")
            ve = (f"label column '{linfo['column']}': {linfo['faults']} fault row{'' if linfo['faults'] == 1 else 's'} ({_fmt(100 * linfo['rate'], 1)}%), "
                  f"first at row {linfo['first_fault']}, {linfo['episodes']} episode{'' if linfo['episodes'] == 1 else 's'}; suggested Phase I rows 1–{p1['end']}")
    else:
        src = {"change": ("变化点之前", "before the change point"), "half": ("前一半", "the first half"),
               "all": ("全部", "all rows")}[p1["source"]]
        vz = f"没有标签列；按{src[0]}建议第一阶段为第 1–{p1['end']} 行（{plen} 个有效观测）"
        ve = f"no label column; suggested Phase I = {src[1]}, rows 1–{p1['end']} ({plen} usable observations)"
    checks.append(_check(
        "phase1", "第一阶段（Phase I）窗口", "Phase I window", st, vz, ve,
        f"第一阶段用来估计在控参数并定控制限，至少需要约 {need} 个在控观测（{'单变量' if p == 1 else f'{p} 维'}）；"
        "太短时“参数估计误差”会让条件 ARL₀ 在不同数据集之间差别很大。第二阶段用剩余数据评价检出（检测延迟、误报）。",
        f"Phase I estimates the in-control parameters and sets the limits; aim for about {need} in-control observations "
        f"({'univariate' if p == 1 else f'{p}-dimensional'}). Too short a Phase I makes the conditional ARL₀ vary widely "
        "because of parameter-estimation error. Phase II uses the rest to evaluate detection (delay, false alarms)."))

    # ---- 作图数据
    plots = {}
    for c in names[:PLOT_COLS]:
        q = per[c]
        if q.get("constant") or q.get("n", 0) < 3:
            continue
        y = _finite(columns[c])
        plots[c] = _plot(y, np.concatenate([[1.0], np.asarray(q.get("acf", []), float)]), q.get("change") or {},
                         [1, p1["end"]])

    result = {"n_rows": n_rows, "dim": p, "columns": names, "complete_rows": n_complete, "per_column": per,
              "missing": miss, "multivariate": mv, "time": tinfo, "label": linfo, "phase1": p1,
              "constant": const, "near_constant": near, "plots": plots}
    result["checks"] = checks
    result["meta"] = meta_features(result)
    result["status"] = _st(*[c["status"] for c in checks])
    return result


def _phase1(per: Dict[str, Any], active: List[str], n_rows: int, p: int, linfo: Optional[Dict[str, Any]],
            complete: np.ndarray) -> Dict[str, Any]:
    """建议的第一阶段：有标签 → 首个故障之前；否则 → 主要变化点之前（足够长时）或前一半。"""
    if linfo is not None and linfo.get("phase1"):
        end = linfo["phase1"][1]
        src = "label"
    else:
        firsts = [per[c]["change"]["first"] for c in active if (per[c].get("change") or {}).get("found")]
        cp = min(firsts) - 1 if firsts else None
        if cp is not None and cp >= 30:
            end, src = cp, "change"
        elif n_rows >= 60:
            end, src = n_rows // 2, "half"
        else:
            end, src = n_rows, "all"
        if linfo is not None and not linfo.get("phase1"):
            src = "label"
            end = 0
    end = int(max(0, min(end, n_rows)))
    length = int(complete[:end].sum()) if end else 0
    return {"start": 1, "end": end, "length": length, "source": src, "fraction": end / n_rows if n_rows else 0.0}


def meta_features(res: Dict[str, Any]) -> Dict[str, Any]:
    """把体检结果压缩成一组元特征（规则与元学习器的输入；不含任何原始数据）。"""
    per, names = res["per_column"], res["columns"]
    act = [c for c in names if not per[c].get("constant") and per[c].get("n", 0) >= 3]
    k = max(1, len(act))

    def frac(fn) -> float:
        return sum(1 for c in act if fn(per[c])) / k

    def mx(fn, default=0.0) -> float:
        vals = [fn(per[c]) for c in act]
        vals = [abs(v) for v in vals if v is not None]
        return float(max(vals)) if vals else default

    mv = res.get("multivariate") or {}
    cond = mv.get("cond")
    lab = res.get("label") or {}
    tim = res.get("time") or {}
    miss = res["missing"]
    kinds = [per[c]["discrete"]["kind"] for c in names if per[c].get("n")]
    nk = max(1, len(kinds))
    return {
        "n": res["n_rows"], "p": res["dim"],
        "log_n": math.log10(max(1, res["n_rows"])), "log_p": math.log10(max(1, res["dim"])),
        "missing_rate": miss["rate"],
        "max_col_missing": max((v["rate"] for v in miss["per_column"].values()), default=0.0),
        "missing_block": any(v["pattern"] == "block" for v in miss["per_column"].values()),
        "missing_rows_all": miss["rows_all"],
        "n_constant": len(res["constant"]), "n_near_constant": len(res["near_constant"]),
        "outlier_rate": mx(lambda c: ((c.get("outliers") or {}).get("robust_z") or {}).get("rate")),
        "max_abs_skew": min(mx(lambda c: c.get("skewness")), 20.0),
        "max_abs_kurt": min(mx(lambda c: c.get("kurtosis")), 100.0),
        "frac_nonnormal": frac(lambda c: _norm_status(c) != "ok"),
        "frac_nonnormal_bad": frac(lambda c: _norm_status(c) == "bad"),
        "max_abs_r1": mx(lambda c: c.get("lag1")),
        "frac_autocorr": frac(lambda c: _ac_status(c) != "ok"),
        "frac_trend": frac(lambda c: _trend_status(c) != "ok"),
        "frac_unit_root": frac(lambda c: (c.get("adf") or {}).get("stationary") is False),
        "frac_changepoint": frac(lambda c: _cp_status(c) != "ok"),
        "max_shift_sd": mx(lambda c: ((c.get("change") or {}).get("main") or {}).get("shift_sd")),
        "log_cond": (min(16.0, math.log10(cond)) if cond and math.isfinite(cond) and cond > 0 else
                     (16.0 if cond is not None else 0.0)),
        "cond": cond if cond is None or math.isfinite(cond) else None,
        "rank_deficient": bool(mv.get("rank_deficient")),
        "max_abs_corr": float(mv.get("max_abs_corr") or 0.0),
        "n_pc90": mv.get("n_pc90"),
        "frac_count": sum(1 for x in kinds if x == "count") / nk,
        "frac_binary": sum(1 for x in kinds if x == "binary") / nk,
        "frac_proportion": sum(1 for x in kinds if x == "proportion") / nk,
        "frac_lowres": sum(1 for x in kinds if x == "low_resolution") / nk,
        "overdispersed": any((per[c]["discrete"].get("dispersion") or 0) > 1.5 for c in names
                             if per[c].get("n") and per[c]["discrete"]["kind"] == "count"),
        "has_label": bool(lab),
        "fault_rate": float(lab.get("rate") or 0.0),
        "first_fault": lab.get("first_fault"),
        "has_time": bool(tim),
        "has_subgroups": bool(tim.get("duplicates")),
        "subgroup_size": tim.get("subgroup_size"),
        "time_unsorted": bool(tim) and not tim.get("sorted", True),
        "phase1_len": res["phase1"]["length"], "phase1_frac": res["phase1"]["fraction"],
        "phase1_source": res["phase1"]["source"],
    }


# ====================================================================== 数据集入口
def _auto_cols(ds) -> Tuple[Optional[str], Optional[str]]:
    """按列名猜时间列和标签列（只在调用方没有指定时使用）。"""
    tcol = lcol = None
    for c in ds.columns:
        if lcol is None and _LABEL_NAMES.match(c.strip()):
            if ds.is_numeric(c):
                v = _finite(ds.numeric(c))
                if v.size and np.unique(v).size <= 10:
                    lcol = c
            else:
                if len(set(ds.columns[c])) <= 10:
                    lcol = c
        elif tcol is None and _TIME_NAMES.match(c.strip()):
            tcol = c
    return tcol, lcol


def check_dataset(ds, columns: Optional[List[str]] = None, time_col: Any = None, label_col: Any = None,
                  max_lag: int = MAX_LAG) -> Dict[str, Any]:
    """time_col / label_col：None 表示按列名自动识别，"" 表示不用。"""
    auto_t, auto_l = _auto_cols(ds)
    tcol = auto_t if time_col is None else (time_col or None)
    lcol = auto_l if label_col is None else (label_col or None)
    for nm, c in (("时间列", tcol), ("标签列", lcol)):
        if c is not None and c not in ds.columns:
            raise ValueError(f"{nm}「{c}」不在数据集里")
    excluded: List[Dict[str, str]] = []
    if columns:
        bad = [c for c in columns if c not in ds.columns]
        if bad:
            raise ValueError(f"没有列「{bad[0]}」")
        notnum = [c for c in columns if not ds.is_numeric(c)]
        if notnum:
            raise ValueError(f"列「{notnum[0]}」不是数值列")
        cols = list(dict.fromkeys(columns))
    else:
        cols, excluded = _default_cols(ds, tcol, lcol)
    if not cols:
        raise ValueError("没有可体检的数值列（时间列和标签列不算在内）")
    if len(cols) > MAX_COLS:
        raise ValueError(f"一次最多体检 {MAX_COLS} 个数值列，请少选几列")
    data = {c: ds.numeric(c) for c in cols}
    time = (tcol, ds.numeric(tcol).tolist() if ds.is_numeric(tcol) else ds.text(tcol), ds.is_numeric(tcol)) if tcol else None
    label = (lcol, ds.numeric(lcol).tolist() if ds.is_numeric(lcol) else ds.text(lcol), ds.is_numeric(lcol)) if lcol else None
    res = run(data, time, label, max_lag)
    res["auto"] = {"time_col": tcol if time_col is None else None, "label_col": lcol if label_col is None else None}
    res["input"] = {"dataset": ds.id, "name": ds.name, "columns": cols, "time_col": tcol, "label_col": lcol}
    if excluded:
        # 没有指定列时自动排除的列（日期分量、编号、时间），界面和解读里写明，用户可以自己勾选回来
        res["excluded_cols"] = excluded
    return res


# 日期 / 时间的分量列：year、month、day……，或取值全是 1800–2200 之间整数、名字像“年”的列
_DATE_PART = re.compile(r"^(year|yr|month|mon|day|dd|mm|yyyy|hour|hr|minute|min|second|sec|week|weekday|wk|quarter|qtr|doy|"
                        r"day_?of_?(year|week|month)|年|月|日|时|分|秒|周|星期|季度)$", re.I)


def _default_cols(ds, tcol: Optional[str], lcol: Optional[str]) -> Tuple[List[str], List[Dict[str, str]]]:
    """没有指定列时体检哪些列。内置数据集用它登记的建议列；否则用全部数值列，但去掉时间列、标签列、
    日期分量（year / month / day…）和编号列，这些不是过程变量，放进去会得出“year 与测量值高度相关”“month 是过度离散的计数”这样的误导结论。"""
    num = [c for c in ds.columns if ds.is_numeric(c) and c not in (tcol, lcol) and not _AUX_TEXT.match(c)]
    meta = getattr(ds, "meta", None) or {}
    key = meta.get("builtin")
    if key:
        from .samples import BUILTIN_BY_KEY
        sug = [c for c in (BUILTIN_BY_KEY.get(key) or {}).get("columns") or [] if c in num]
        if sug:
            return sug, [{"column": c, "reason": "date_part" if _DATE_PART.match(c.strip()) else "builtin"}
                         for c in num if c not in sug]
    from .colroles import classify
    keep, out = [], []
    for c in num:
        if _DATE_PART.match(c.strip()):
            out.append({"column": c, "reason": "date_part"})
            continue
        role = classify(c, ds.columns[c])
        if role in ("id", "time"):
            out.append({"column": c, "reason": role})
        else:
            keep.append(c)
    if not keep:            # 全被排除时退回全部数值列，至少有东西可看
        return num, []
    return keep, out


_EXCL_ZH = {"builtin": "不是这份内置数据的测量列", "date_part": "日期分量", "id": "编号列", "time": "时间列"}
_EXCL_EN = {"builtin": "not a measurement column of this built-in dataset", "date_part": "date component",
            "id": "ID column", "time": "time column"}


def note_excluded(it: Any, excluded: List[Dict[str, str]]) -> None:
    """把自动排除的列写进体检解读的注意事项（中英文）。"""
    if not isinstance(it, dict) or not excluded:
        return
    zh = "、".join(f"{e['column']}（{_EXCL_ZH.get(e['reason'], e['reason'])}）" for e in excluded)
    en = ", ".join(f"{e['column']} ({_EXCL_EN.get(e['reason'], e['reason'])})" for e in excluded)
    for lang, txt in (("zh", f"没有选列，自动排除了不是过程变量的列：{zh}；需要时可以在“数值列”里自己选上。"),
                      ("en", f"No columns were chosen, so columns that are not process variables were left out: {en}; select them in the column list if needed.")):
        if isinstance(it.get(lang), dict):
            it[lang].setdefault("cautions", []).insert(0, txt)
