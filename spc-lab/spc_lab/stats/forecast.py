"""时间序列预测：趋势回归、ARIMA、指数平滑（Holt-Winters）、灰色 GM(1,1)，以及残差检查。

只用 numpy 和标准库。每个模型返回同一种结构，便于网页统一画图和写智能解读：

    {"model", "name": {zh, en}, "n", "x", "fitted", "residuals", "forecast": {h, index, mean, lo, hi, level},
     "params": [...], "metrics": {...}, "ljung_box": {...}, "residual_chart": {...}, "notes": [{"zh", "en"}, ...]}

残差检查：Ljung-Box 检验残差是否还有自相关（有说明模型没有把规律提取干净），残差单值控制图找出模型解释不了的异常点。
这正是“基于模型的控制图”（residual-based / special-cause chart）的做法：先用时间序列模型去掉自相关，再对残差做控制图。
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._util import StatsError, r
from .control import individuals
from .dist import chi2_sf, norm_ppf, t_ppf, t_sf, f_sf

MAX_N = 5000          # 需要迭代估计的模型（ARIMA、指数平滑）每次计算的点数上限
MAX_N_REG = 20000
MAX_H = 200
MODELS = {
    "regression": {"zh": "趋势回归", "en": "Trend regression"},
    "arima": {"zh": "ARIMA", "en": "ARIMA"},
    "holt_winters": {"zh": "指数平滑（Holt-Winters）", "en": "Exponential smoothing (Holt-Winters)"},
    "gm11": {"zh": "灰色模型 GM(1,1)", "en": "Grey model GM(1,1)"},
}


# ---------------------------------------------------------------- 工具
def _series(x: Sequence, min_n: int, max_n: int, name: str = "数据") -> np.ndarray:
    a = np.asarray(x, dtype=float).ravel()
    if a.size and not np.all(np.isfinite(a)):
        raise StatsError(f"{name}里有缺失值或非数字：时间序列模型需要连续的数据，请先在“数据”页删除或补齐缺失值")
    if a.size < min_n:
        raise StatsError(f"{name}只有 {a.size} 个点，这个模型至少需要 {min_n} 个")
    if a.size > max_n:
        raise StatsError(f"{name}有 {a.size} 个点，超过这个模型的上限 {max_n}；可以只取最近的一段")
    if np.ptp(a) == 0:
        raise StatsError(f"{name}全部相同，没有可预测的变化")
    return a


def _h(h: Any) -> int:
    try:
        h = int(h)
    except (TypeError, ValueError):
        raise StatsError("预测步数须为整数")
    if not 0 <= h <= MAX_H:
        raise StatsError(f"预测步数须在 0 到 {MAX_H} 之间")
    return h


def _level(level: Any) -> float:
    try:
        level = float(level)
    except (TypeError, ValueError):
        raise StatsError("置信水平须为数字")
    if not 0.5 <= level <= 0.999:
        raise StatsError("置信水平须在 0.5 到 0.999 之间")
    return level


def nelder_mead(f: Callable[[np.ndarray], float], x0: Sequence[float], step: float = 0.3,
                maxiter: int = 400, tol: float = 1e-9) -> Tuple[np.ndarray, float]:
    """Nelder-Mead 单纯形法求最小值（无约束；约束由目标函数里的惩罚或变量变换实现）。"""
    x0 = np.asarray(x0, float)
    k = x0.size
    if k == 0:
        return x0, float(f(x0))
    pts = [x0] + [x0 + step * np.eye(k)[i] for i in range(k)]
    vals = [float(f(p)) for p in pts]
    for _ in range(maxiter):
        order = np.argsort(vals)
        pts = [pts[i] for i in order]
        vals = [vals[i] for i in order]
        if abs(vals[-1] - vals[0]) <= tol * (abs(vals[0]) + 1e-12) and np.max(np.abs(pts[-1] - pts[0])) < 1e-7:
            break
        c = np.mean(pts[:-1], axis=0)
        xr = c + (c - pts[-1])
        fr = float(f(xr))
        if fr < vals[0]:
            xe = c + 2 * (c - pts[-1])
            fe = float(f(xe))
            pts[-1], vals[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = xr, fr
        else:
            xc = c + 0.5 * (pts[-1] - c) if fr >= vals[-1] else c + 0.5 * (xr - c)
            fc = float(f(xc))
            if fc < min(fr, vals[-1]):
                pts[-1], vals[-1] = xc, fc
            else:                               # 整体收缩
                pts = [pts[0]] + [pts[0] + 0.5 * (p - pts[0]) for p in pts[1:]]
                vals = [vals[0]] + [float(f(p)) for p in pts[1:]]
    i = int(np.argmin(vals))
    return pts[i], vals[i]


def acf(x: np.ndarray, nlags: int) -> np.ndarray:
    x = np.asarray(x, float) - np.mean(x)
    d = float(np.dot(x, x))
    if d == 0:
        return np.zeros(nlags + 1)
    return np.array([1.0] + [float(np.dot(x[:-k], x[k:]) / d) for k in range(1, nlags + 1)])


def ljung_box(res: np.ndarray, lags: Optional[int] = None, fitted_params: int = 0) -> Dict[str, Any]:
    res = np.asarray(res, float)
    res = res[np.isfinite(res)]
    n = res.size
    if lags is None:
        lags = int(min(10, max(1, n // 5)))
    lags = int(min(lags, n - 2))
    if lags < 1 or n < 6:
        return {"lags": None, "Q": None, "df": None, "p": None}
    rho = acf(res, lags)[1:]
    q = n * (n + 2) * float(np.sum(rho ** 2 / (n - np.arange(1, lags + 1))))
    df = max(1, lags - fitted_params)
    return {"lags": lags, "Q": r(q), "df": df, "p": r(chi2_sf(q, df)), "acf": [r(v, 4) for v in rho]}


def _metrics(y: np.ndarray, fit: np.ndarray) -> Dict[str, Any]:
    m = np.isfinite(fit)
    e = y[m] - fit[m]
    out = {"n_fitted": int(m.sum()), "rmse": r(math.sqrt(float(np.mean(e ** 2)))) if e.size else None,
           "mae": r(float(np.mean(np.abs(e)))) if e.size else None, "mape": None}
    if e.size:
        ay = np.abs(y[m])
        if not np.all(ay > 1e-12):
            out["mape_skipped"] = "zero"          # 数据含 0：百分比误差无定义
        elif float(np.min(y[m])) < 0 < float(np.max(y[m])) or float(np.min(ay)) < 0.1 * float(np.mean(ay)):
            # 数据正负都有，或有的值远小于平均量级：分母接近 0，个别点会把 MAPE 放大成几百 %，没有意义
            out["mape_skipped"] = "near_zero"
        else:
            out["mape"] = r(float(np.mean(np.abs(e / y[m]))) * 100)
    return out


def _lst(a: np.ndarray) -> List[Any]:
    return [r(v) for v in np.asarray(a, float)]


_PARAM_EN = [
    (r"^截距$", "Intercept"), (r"^时间 t$", "Time t"), (r"^t²$", "t²"),
    (r"^季节 (\d+)（相对第 1 期）$", r"Season \1 (vs. period 1)"),
    (r"^φ(\d+)（AR）$", r"φ\1 (AR)"), (r"^θ(\d+)（MA）$", r"θ\1 (MA)"),
    (r"^均值 μ$", "Mean μ"), (r"^漂移（每期平均变化）$", "Drift (mean change per period)"),
    (r"^残差方差 σ²$", "Residual variance σ²"), (r"^α（水平）$", "α (level)"), (r"^β（趋势）$", "β (trend)"),
    (r"^γ（季节）$", "γ (season)"), (r"^最后的水平$", "Final level"), (r"^最后的趋势（每期）$", "Final trend (per period)"),
    (r"^发展系数 a$", "Development coefficient a"), (r"^灰作用量 b$", "Grey input b"),
]


def _param_en(name: str) -> str:
    for pat, rep in _PARAM_EN:
        if re.match(pat, name):
            return re.sub(pat, rep, name)
    return name


def _finish(model: str, x: np.ndarray, fitted: np.ndarray, h: int, mean: np.ndarray, lo: Optional[np.ndarray],
            hi: Optional[np.ndarray], level: float, params: List[Dict[str, Any]], n_params: int,
            extra: Dict[str, Any], rules: Any = "we") -> Dict[str, Any]:
    res = x - fitted
    ok = np.isfinite(res)
    for prm in params:
        prm.setdefault("name_en", _param_en(prm["name"]))
    out: Dict[str, Any] = {
        "model": model, "name": dict(MODELS[model]), "n": int(x.size), "x": _lst(x), "fitted": _lst(fitted),
        "residuals": _lst(res),
        "forecast": {"h": h, "index": list(range(x.size + 1, x.size + h + 1)), "mean": _lst(mean),
                     "lo": _lst(lo) if lo is not None else None, "hi": _lst(hi) if hi is not None else None,
                     "level": level},
        "params": params, "metrics": _metrics(x, fitted),
        "ljung_box": ljung_box(res[ok], fitted_params=n_params),
        "residual_sd": r(float(np.std(res[ok], ddof=1))) if ok.sum() > 1 else None,
    }
    idx = [i + 1 for i in range(x.size) if ok[i]]
    if ok.sum() >= 3 and np.ptp(res[ok]) > 0:
        try:
            out["residual_chart"] = individuals(res[ok], rules, labels=idx, mu=0.0)
        except StatsError:
            out["residual_chart"] = None
    else:
        out["residual_chart"] = None
    out.update(extra)
    return out


# ---------------------------------------------------------------- 趋势回归
def regression(x: Sequence, trend: str = "linear", period: Optional[int] = None, h: int = 12,
               level: float = 0.95, rules: Any = "we") -> Dict[str, Any]:
    """y = 截距 + 趋势（线性或二次）+ 季节虚拟变量（可选），普通最小二乘；给出系数检验和预测区间。"""
    y = _series(x, 4, MAX_N_REG)
    h, level = _h(h), _level(level)
    n = y.size
    if trend not in ("none", "linear", "quadratic"):
        raise StatsError("趋势须为 none、linear 或 quadratic")
    if period is not None:
        period = int(period)
        if not 2 <= period <= 366 or period >= n:
            raise StatsError("季节周期须在 2 到 366 之间，且小于数据点数")

    def design(t: np.ndarray) -> Tuple[np.ndarray, List[str]]:
        cols, names = [np.ones_like(t)], ["截距"]
        tc = t - (n + 1) / 2                       # 中心化，二次项更稳
        if trend in ("linear", "quadratic"):
            cols.append(tc); names.append("时间 t")
        if trend == "quadratic":
            cols.append(tc ** 2); names.append("t²")
        if period:
            for s in range(2, period + 1):
                cols.append(((t - 1) % period == s - 1).astype(float)); names.append(f"季节 {s}（相对第 1 期）")
        return np.column_stack(cols), names

    t = np.arange(1, n + 1, dtype=float)
    X, names = design(t)
    k = X.shape[1]
    if n - k < 2:
        raise StatsError("数据点太少，估计不了这么多参数（可去掉季节项或改用线性趋势）")
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    fit = X @ beta
    e = y - fit
    dfe = n - k
    s2 = float(e @ e) / dfe
    XtXi = np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.maximum(np.diag(XtXi) * s2, 0))
    params = []
    for nm, b, s in zip(names, beta, se):
        tv = b / s if s > 0 else None
        params.append({"name": nm, "estimate": r(b), "se": r(s), "t": r(tv) if tv is not None else None,
                       "p": r(2 * t_sf(abs(tv), dfe)) if tv is not None else None})
    sst = float(np.sum((y - y.mean()) ** 2))
    sse = float(e @ e)
    r2 = 1 - sse / sst
    adj = 1 - (1 - r2) * (n - 1) / dfe
    F = ((sst - sse) / (k - 1)) / (sse / dfe) if k > 1 and sse > 0 else None
    dw = float(np.sum(np.diff(e) ** 2) / sse) if sse > 0 else None
    tf = np.arange(n + 1, n + h + 1, dtype=float)
    mean = lo = hi = np.array([])
    if h:
        Xf, _ = design(tf)
        mean = Xf @ beta
        q = t_ppf(0.5 + level / 2, dfe)
        half = q * np.sqrt(s2 * (1 + np.einsum("ij,jk,ik->i", Xf, XtXi, Xf)))
        lo, hi = mean - half, mean + half
    extra = {"regression": {"r2": r(r2), "adj_r2": r(adj), "F": r(F) if F is not None else None,
                            "F_p": r(f_sf(F, k - 1, dfe)) if F is not None else None, "df": [k - 1, dfe],
                            "sigma": r(math.sqrt(s2)), "durbin_watson": r(dw) if dw is not None else None,
                            "trend": trend, "period": period},
             "notes": []}
    return _finish("regression", y, fit, h, mean, lo, hi, level, params, 0, extra, rules)


# ---------------------------------------------------------------- ARIMA（条件平方和估计）
def _poly_ok(coef: Sequence[float], sign: float) -> bool:
    """1 + sign*(c1 z + c2 z² + ...) 的根都在单位圆外（AR 平稳 / MA 可逆）。"""
    if not len(coef):
        return True
    p = [sign * c for c in reversed(list(coef))] + [1.0]
    roots = np.roots(p)
    return bool(np.all(np.abs(roots) > 1.0 + 1e-6))


def _arma_resid(z: List[float], phi: Sequence[float], theta: Sequence[float]) -> List[float]:
    p, q = len(phi), len(theta)
    if q == 0:                                  # 纯 AR：没有递推，直接向量化
        za = np.asarray(z, float)
        e = np.zeros(za.size)
        if za.size > p:
            v = za[p:].copy()
            for i in range(p):
                v -= phi[i] * za[p - 1 - i: za.size - 1 - i]
            e[p:] = v
        return e.tolist()
    e = [0.0] * len(z)
    for t in range(p, len(z)):
        v = z[t]
        for i in range(p):
            v -= phi[i] * z[t - 1 - i]
        for j in range(q):
            if t - 1 - j >= 0:
                v -= theta[j] * e[t - 1 - j]
        e[t] = v
    return e


def _difference(x: np.ndarray, d: int) -> np.ndarray:
    w = x.copy()
    for _ in range(d):
        w = np.diff(w)
    return w


def _arima_fit(x: np.ndarray, p: int, d: int, q: int, start: Optional[int] = None) -> Dict[str, Any]:
    """条件平方和（CSS）估计。start 是开始计误差的位置（默认 p）：自动定阶时所有候选用同一个 start = 最高 AR 阶，
    让每个候选的似然都建立在同一段观测上，AIC 才能互相比较（Ng & Perron 2005）。"""
    w = _difference(x, d)
    with_mean = d <= 1          # d=0 时是均值，d=1 时是漂移（每期平均变化）
    m0 = float(np.mean(w)) if with_mean else 0.0
    nw = w.size
    start = p if start is None else max(int(start), p)
    n_eff = nw - start
    if n_eff < p + q + 5:
        raise StatsError(f"ARIMA({p},{d},{q}) 需要更多数据点")
    # 初值：AR 部分用最小二乘
    phi0 = np.zeros(p)
    if p:
        zc = w - m0
        A = np.column_stack([zc[p - 1 - i: nw - 1 - i] for i in range(p)])
        sol, *_ = np.linalg.lstsq(A, zc[p:], rcond=None)
        phi0 = np.clip(sol, -0.9, 0.9)
        if not _poly_ok(phi0, -1):
            phi0 = phi0 * 0.5
    scale = float(np.std(w)) or 1.0

    def unpack(v):
        phi, theta = v[:p], v[p:p + q]
        mu = (v[p + q] * scale + m0) if with_mean else 0.0
        return phi, theta, mu

    def sse(v):
        phi, theta, mu = unpack(v)
        if not _poly_ok(phi, -1) or not _poly_ok(theta, 1):
            return 1e30
        e = _arma_resid([float(a - mu) for a in w], phi, theta)
        s = sum(a * a for a in e[start:])
        return s if math.isfinite(s) else 1e30

    v0 = np.concatenate([phi0, np.zeros(q), [0.0] if with_mean else []])
    if v0.size:
        best, val = nelder_mead(sse, v0, step=0.2, maxiter=200 * v0.size + 200)
        best2, val2 = nelder_mead(sse, best, step=0.05, maxiter=100 * v0.size + 100)   # 再从最优点重启一次
        if val2 < val:
            best, val = best2, val2
    else:
        best, val = v0, sse(v0)
    phi, theta, mu = unpack(best)
    e = _arma_resid([float(a - mu) for a in w], phi, theta)
    k = p + q + (1 if with_mean else 0)
    sig2_ml = val / n_eff
    sig2 = val / max(1, n_eff - k)
    ll = -0.5 * n_eff * (math.log(2 * math.pi * sig2_ml) + 1)
    kk = k + 1                                   # 加上 σ²
    aicc = -2 * ll + 2 * kk + (2 * kk * (kk + 1) / (n_eff - kk - 1) if n_eff - kk - 1 > 0 else math.inf)
    return {"p": p, "d": d, "q": q, "phi": [float(a) for a in phi], "theta": [float(a) for a in theta], "mu": mu,
            "with_mean": with_mean, "sigma2": sig2, "loglik": ll, "aic": -2 * ll + 2 * kk, "aicc": aicc,
            "bic": -2 * ll + math.log(n_eff) * kk, "k": k, "resid_w": e, "w": w, "n_eff": n_eff, "start": start}


KPSS_CRIT = ((0.10, 0.347), (0.05, 0.463), (0.025, 0.574), (0.01, 0.739))   # Kwiatkowski 等 1992 表 1（水平平稳）


def kpss(w: np.ndarray) -> Dict[str, Any]:
    """KPSS 水平平稳检验（原假设：平稳）。长期方差用 Bartlett 核、截断滞后 l = ⌊3√n/13⌋（Kwiatkowski 等 1992
    的短滞后取法）。p 值在表中临界值之间线性插值，超出表的范围时报 > 0.10 或 < 0.01。"""
    w = np.asarray(w, float)
    n = w.size
    e = w - w.mean()
    S = np.cumsum(e)
    lag = int(math.floor(3 * math.sqrt(n) / 13))
    s2 = float(e @ e) / n
    for j in range(1, lag + 1):
        s2 += 2 * (1 - j / (lag + 1)) * float(e[j:] @ e[:-j]) / n
    if s2 <= 0:
        return {"stat": 0.0, "lag": lag, "p": 0.10, "p_note": ">"}
    eta = float(S @ S) / (n * n * s2)
    ps = [a for a, _ in KPSS_CRIT]
    cs = [c for _, c in KPSS_CRIT]
    if eta <= cs[0]:
        p, note = 0.10, ">"
    elif eta >= cs[-1]:
        p, note = 0.01, "<"
    else:
        p, note = float(np.interp(eta, cs, ps)), ""
    return {"stat": eta, "lag": lag, "p": p, "p_note": note}


def adf(x: np.ndarray) -> Dict[str, Any]:
    """增广 Dickey-Fuller 单位根检验（原假设：有单位根，需要差分），回归里带常数项：
    Δy_t = c + ρ·y_{t−1} + Σ γ_j Δy_{t−j} + e_t。滞后阶数在 0…⌊4(n/100)^{1/4}⌋ 里按 AIC 选（同一段样本上比较），
    5% 临界值用 MacKinnon（2010）表 1 的有限样本响应面。"""
    y = np.asarray(x, float)
    T = y.size
    dy = np.diff(y)
    kmax = max(0, int(4 * (T / 100.0) ** 0.25))
    while kmax > 0 and dy.size - kmax < kmax + 8:
        kmax -= 1
    n0 = kmax + 1
    Y = dy[n0 - 1:]
    if Y.size < 6:
        return {"stat": None, "crit5": None, "lag": 0}
    best = None
    for k in range(kmax + 1):
        cols = [np.ones(Y.size), y[n0 - 1:-1]] + [dy[n0 - 1 - j:-j] for j in range(1, k + 1)]
        X = np.column_stack(cols)
        b, *_ = np.linalg.lstsq(X, Y, rcond=None)
        res = Y - X @ b
        rss = float(res @ res)
        if rss <= 0:
            continue
        aic = Y.size * math.log(rss / Y.size) + 2 * X.shape[1]
        if best is None or aic < best[0]:
            dof = Y.size - X.shape[1]
            try:
                cov = rss / max(1, dof) * np.linalg.inv(X.T @ X)
            except np.linalg.LinAlgError:
                continue
            se = math.sqrt(max(cov[1, 1], 1e-300))
            best = (aic, float(b[1] / se), k)
    if best is None:
        return {"stat": None, "crit5": None, "lag": 0}
    crit5 = -2.86154 - 2.8903 / T - 4.234 / T ** 2 - 40.040 / T ** 3
    return {"stat": best[1], "crit5": crit5, "lag": best[2]}


def _unit_root(w: np.ndarray, alpha: float = 0.05) -> Dict[str, Any]:
    """KPSS（原假设平稳）与 ADF（原假设单位根）一起看（Maddala & Kim 1998 的“确认式”做法）：
    只有 KPSS 拒绝“平稳”而且 ADF 不能拒绝“有单位根”时才判为需要差分。只用 KPSS 时，φ = 0.6 这类
    平稳序列在 80 个点上约 20% 会被差分；只用 ADF 时，φ = 0.9 有 3/4 会被差分。两者一起，平稳序列很少被误差分，
    随机游走仍有约 9 成被识别。"""
    crit = dict(KPSS_CRIT)[alpha]
    kp = kpss(w)
    ad = adf(w)
    kp_rej = kp["stat"] > crit
    adf_rej = ad["stat"] is not None and ad["stat"] < ad["crit5"]
    return {"kpss": kp, "adf": ad, "diff": bool(kp_rej and not adf_rej), "disagree": bool(kp_rej == adf_rej)}


def _auto_d(x: np.ndarray, alpha: float = 0.05) -> int:
    """选差分阶数：KPSS 与 ADF 一起判断（见 _unit_root），需要差分才差分一次，差分后再判断，最多两次。
    旧的“一阶自相关 > 0.8 就差分”会把 φ = 0.9 这类平稳但持续性强的序列也差分掉（80 个点时约 8 成，200 个点时几乎全部）。"""
    d, w = 0, np.asarray(x, float)
    while d < 2 and w.size > 10 and np.ptp(w) > 0 and _unit_root(w, alpha)["diff"]:
        w = np.diff(w)
        d += 1
    return d


IC_NAMES = {"bic": "BIC", "aicc": "AICc", "aic": "AIC"}


def arima(x: Sequence, p: Any = "auto", d: Any = "auto", q: Any = "auto", h: int = 12, level: float = 0.95,
          rules: Any = "we", max_order: int = 2, ic: str = "bic") -> Dict[str, Any]:
    """ic：自动选阶的准则。默认 BIC：模拟里 AR(1)、MA(1)、白噪声在 80 个点上选中真实阶数的比例约 0.74–0.83，
    AICc 只有 0.36–0.50（AICc 偏向多带参数，适合只关心预测、不在意阶数的场合，仍可选）。"""
    y = _series(x, 12, MAX_N)
    ic = str(ic or "bic").lower()
    if ic not in IC_NAMES:
        raise StatsError("选阶准则只能是 BIC、AICc 或 AIC")
    h, level = _h(h), _level(level)
    notes: List[Dict[str, str]] = []
    if d == "auto":
        d = _auto_d(y)
        ur = _unit_root(y)
        kp, ad = ur["kpss"], ur["adf"]
        pz = ("> 0.10" if kp["p_note"] == ">" else "< 0.01" if kp["p_note"] == "<" else f"≈ {kp['p']:.3f}")
        az = (f"ADF = {ad['stat']:.2f}（5% 临界值 {ad['crit5']:.2f}）" if ad["stat"] is not None else "ADF 点数不够未做")
        az_en = (f"ADF = {ad['stat']:.2f} (5% critical value {ad['crit5']:.2f})" if ad["stat"] is not None else "ADF skipped (too few points)")
        notes.append({"zh": f"差分阶数 d={d} 由平稳检验选出：KPSS（原假设平稳）拒绝而 ADF（原假设单位根）不拒绝时才差分；"
                            f"原序列 KPSS = {kp['stat']:.3f}（p {pz}），{az}",
                      "en": f"Differencing order d={d} chosen by stationarity tests: difference only when KPSS (null: stationary) rejects "
                            f"and ADF (null: unit root) does not; for the series KPSS = {kp['stat']:.3f} (p {pz}), {az_en}"})
        if ur["disagree"]:
            notes.append({"zh": "两个检验结论不一致（这段数据上平稳与“随机游走”难以区分），建议分别设 d=0 和 d=1 对照预测区间再决定",
                          "en": "The two tests disagree (stationary and random-walk behaviour are hard to tell apart in this data); "
                                "compare d=0 and d=1 before deciding"})
    d = int(d)
    if not 0 <= d <= 2:
        raise StatsError("差分阶数 d 须为 0、1 或 2")
    auto = p == "auto" or q == "auto"
    if auto:
        mo = int(max_order)
        if not 0 <= mo <= 3:
            raise StatsError("自动选择的最高阶数须在 0 到 3 之间")
        ps = range(mo + 1) if p == "auto" else [int(p)]
        qs = range(mo + 1) if q == "auto" else [int(q)]
        cands = []
        start = max(ps)                          # 所有候选在同一段样本上比较
        for pp in ps:
            for qq in qs:
                try:
                    cands.append(_arima_fit(y, pp, d, qq, start=start))
                except StatsError:
                    continue
        if not cands:
            raise StatsError("数据太短，无法拟合 ARIMA 模型")
        fitm = min(cands, key=lambda c: c[ic])
        table = [{"order": f"({c['p']},{c['d']},{c['q']})", "aic": r(c["aic"]), "aicc": r(c["aicc"]), "bic": r(c["bic"])}
                 for c in sorted(cands, key=lambda c: c[ic])]
        icn = IC_NAMES[ic]
        notes.append({"zh": f"按 {icn} 从 {len(cands)} 个候选模型里选出 ARIMA({fitm['p']},{d},{fitm['q']})；"
                            f"所有候选都从第 {start + d + 1} 个点起计误差，似然建立在同一段数据上才能比较",
                      "en": f"ARIMA({fitm['p']},{d},{fitm['q']}) chosen by {icn} from {len(cands)} candidates; all candidates "
                            f"measure errors from point {start + d + 1} on, so their likelihoods use the same data and are comparable"})
    else:
        p, q = int(p), int(q)
        if not (0 <= p <= 5 and 0 <= q <= 5):
            raise StatsError("p、q 须在 0 到 5 之间")
        fitm = _arima_fit(y, p, d, q)
        table = None
    p, q = fitm["p"], fitm["q"]
    phi, theta, mu = fitm["phi"], fitm["theta"], fitm["mu"]
    ew = fitm["resid_w"]
    # 原尺度上的拟合值：x_t - e_t（前 d+p 个点没有一步预测）
    fitted = np.full(y.size, np.nan)
    for t in range(p, len(ew)):
        fitted[t + d] = y[t + d] - ew[t]
    # 预测：在差分序列上递推，再积分回去
    mean = lo = hi = np.array([])
    if h:
        z = [float(a - mu) for a in fitm["w"]]
        e = list(ew)
        for _ in range(h):
            v = sum(phi[i] * z[-1 - i] for i in range(p)) + sum(theta[j] * e[-1 - j] for j in range(q) if j < len(e))
            z.append(v)
            e.append(0.0)
        wf = np.array(z[-h:]) + mu
        hist = [y.copy()]
        for _ in range(d):
            hist.append(np.diff(hist[-1]))
        cur = wf
        for lev in range(d, 0, -1):             # 逐层积分
            cur = hist[lev - 1][-1] + np.cumsum(cur)
        mean = cur
        # ψ 权重：ARMA 部分，再乘上 (1-B)^-d
        psi = [1.0]
        for j in range(1, h):
            v = (theta[j - 1] if j - 1 < q else 0.0) + sum(phi[i] * psi[j - 1 - i] for i in range(p) if j - 1 - i >= 0)
            psi.append(v)
        psi = np.array(psi)
        for _ in range(d):
            psi = np.cumsum(psi)
        var = fitm["sigma2"] * np.cumsum(psi ** 2)
        z_q = norm_ppf(0.5 + level / 2)
        lo, hi = mean - z_q * np.sqrt(var), mean + z_q * np.sqrt(var)
    params = [{"name": f"φ{i + 1}（AR）", "estimate": r(v)} for i, v in enumerate(phi)]
    params += [{"name": f"θ{j + 1}（MA）", "estimate": r(v)} for j, v in enumerate(theta)]
    if fitm["with_mean"]:
        params.append({"name": "均值 μ" if d == 0 else "漂移（每期平均变化）", "estimate": r(mu)})
    params.append({"name": "残差方差 σ²", "estimate": r(fitm["sigma2"])})
    extra = {"arima": {"order": [p, d, q], "aic": r(fitm["aic"]), "aicc": r(fitm["aicc"]), "bic": r(fitm["bic"]),
                       "loglik": r(fitm["loglik"]), "ic": ic if auto else None,
                       "candidates": table, "auto": auto}, "notes": notes}
    out = _finish("arima", y, fitted, h, mean, lo, hi, level, params, p + q, extra, rules)
    out["name"] = {"zh": f"ARIMA({p},{d},{q})", "en": f"ARIMA({p},{d},{q})"}
    return out


# ---------------------------------------------------------------- 指数平滑（Holt-Winters）
def _logit(v: float) -> float:
    v = min(max(v, 1e-4), 1 - 1e-4)
    return math.log(v / (1 - v))


def _sig(v: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(min(v, 50), -50)))


def _hw_run(y: List[float], a: float, b: Optional[float], g: Optional[float], m: int, seasonal: str,
            init: Tuple[float, float, List[float]]):
    lvl, tr, seas = init[0], init[1], list(init[2])
    fit = []
    for t, v in enumerate(y):
        s = seas[t % m] if m else (0.0 if seasonal != "mul" else 1.0)
        base = lvl + (tr if b is not None else 0.0)
        yh = base * s if seasonal == "mul" else base + s
        fit.append(yh)
        if seasonal == "mul":
            if s == 0:
                s = 1e-9
            new_l = a * (v / s) + (1 - a) * base
        else:
            new_l = a * (v - s) + (1 - a) * base
        if b is not None:
            tr = b * (new_l - lvl) + (1 - b) * tr
        if m:
            if seasonal == "mul":
                seas[t % m] = g * (v / new_l if new_l != 0 else 1.0) + (1 - g) * s
            else:
                seas[t % m] = g * (v - new_l) + (1 - g) * s
        lvl = new_l
    return fit, lvl, tr, seas


def _hw_ls_init(y: np.ndarray, a: float, b: Optional[float], g: Optional[float], m: int, trend: bool):
    """加法误差的 Holt / Holt-Winters：给定平滑系数，一步预测误差 e = (y − c(y)) − A·x₀ 对初始状态 x₀ 是线性的，
    最优 x₀ 就是最小二乘解。A 的各列是“数据为 0、初始状态取单位向量”时的一步预测。"""
    n = y.size
    K = 1 + (1 if trend else 0) + m
    X = np.zeros((K + 1, K))                   # 第 0 组：真实数据、零初值；第 j 组：零数据、第 j 个单位初值
    X[1:, :] = np.eye(K)
    Y = np.zeros(K + 1)
    pred = np.zeros((n, K + 1))
    ab = a * b if trend else 0.0
    gs = g * (1 - a) if m else 0.0
    for t in range(n):
        Y[0] = y[t]
        yh = X[:, 0] + (X[:, 1] if trend else 0.0) + (X[:, K - m + t % m] if m else 0.0)
        pred[t] = yh
        e = Y - yh
        if trend:
            X[:, 0] = X[:, 0] + X[:, 1] + a * e
            X[:, 1] = X[:, 1] + ab * e
        else:
            X[:, 0] = X[:, 0] + a * e
        if m:
            X[:, K - m + t % m] += gs * e
    A = pred[:, 1:]
    x0, *_ = np.linalg.lstsq(A, y - pred[:, 0], rcond=None)
    l0 = float(x0[0])
    b0 = float(x0[1]) if trend else 0.0
    seas = np.array(x0[K - m:]) if m else np.array([])
    if m:                                       # 水平与季节的整体平移不可识别：取季节和为 0
        c = float(seas.mean())
        seas = seas - c
        l0 += c
    return [l0, b0, list(seas)]


def holt_winters(x: Sequence, trend: bool = True, seasonal: str = "none", period: Optional[int] = None,
                 h: int = 12, level: float = 0.95, rules: Any = "we",
                 alpha: Any = None, beta: Any = None, gamma: Any = None) -> Dict[str, Any]:
    """简单指数平滑（无趋势无季节）、Holt 线性趋势、Holt-Winters 加法 / 乘法季节。平滑系数默认按残差平方和最小选出。"""
    if seasonal not in ("none", "add", "mul"):
        raise StatsError("季节项须为 none、add（加法）或 mul（乘法）")
    m = 0
    if seasonal != "none":
        if period is None:
            raise StatsError("有季节项时请填写季节周期（例如月度数据填 12）")
        m = int(period)
        if not 2 <= m <= 366:
            raise StatsError("季节周期须在 2 到 366 之间")
    y = _series(x, max(6, 2 * m + 2), MAX_N)
    if seasonal == "mul" and np.any(y <= 0):
        raise StatsError("乘法季节模型要求数据全部为正，可改用加法季节")
    h, level = _h(h), _level(level)
    # 初值。简单指数平滑保留原做法（l0 = 第 1 个点，误差从第 2 个点起算）。
    # 有趋势或季节时按 Hyndman 等（2008）§2.6.1：对前两个周期（无季节时前 10 个点）做线性回归去趋势，
    # 季节初值取去趋势后各位置的平均（加法和为 0、乘法均值为 1）；加法模型再把初始状态与平滑系数一起优化
    # （给定平滑系数时一步误差对初始状态是线性的，最优初始状态就是一次最小二乘）。这样误差可以从第 1 个点算起，
    # 不再有初值造成的过渡段，σ̂ 不再偏大。
    opt_init = bool(trend or m) and seasonal != "mul"
    if m:
        nn0 = 2 * m
        t0 = np.arange(nn0, dtype=float)
        bb, aa = np.polyfit(t0, y[:nn0], 1) if trend else (0.0, float(np.mean(y[:nn0])))
        tr0 = aa + bb * t0
        if seasonal == "mul":
            rat = (y[:nn0] / tr0).reshape(2, m).mean(axis=0)
            seas0 = list(rat / rat.mean())
        else:
            dev = (y[:nn0] - tr0).reshape(2, m).mean(axis=0)
            seas0 = list(dev - dev.mean())
        b0 = float(bb) if trend else 0.0
        l0 = float(aa - b0)                     # 第 1 个点的预测 = l0 + b0 + s
    elif trend:
        nn0 = min(10, y.size)
        bb, aa = np.polyfit(np.arange(nn0, dtype=float), y[:nn0], 1)
        b0 = float(bb)
        l0 = float(aa - bb)
        seas0 = []
    else:
        l0 = float(y[0])
        b0 = 0.0
        seas0 = []
    yl = [float(v) for v in y]
    fixed = {"alpha": alpha, "beta": beta, "gamma": gamma}
    for k, v in fixed.items():
        if v not in (None, ""):
            v = float(v)
            if not 0 < v < 1:
                raise StatsError(f"{k} 须在 0 和 1 之间")
            fixed[k] = v
        else:
            fixed[k] = None
    free = ["alpha"] + (["beta"] if trend else []) + (["gamma"] if m else [])
    free = [k for k in free if fixed[k] is None]
    if opt_init:
        start = 0                              # 初始状态是估计出来的，所有点都算误差
    else:
        start = m if m else 1                  # 从这里开始算误差（初值用掉的点不算）
    init = [l0, b0, list(seas0)]

    def unpack(v):
        vals = dict(fixed)
        for k, z in zip(free, v):
            vals[k] = _sig(z)
        return vals["alpha"], (vals["beta"] if trend else None), (vals["gamma"] if m else None)

    def sse(v):
        a, b, g = unpack(v)
        fit, *_ = _hw_run(yl, a, b, g, m, seasonal, (init[0], init[1], init[2]))
        s = sum((yl[i] - fit[i]) ** 2 for i in range(start, len(yl)))
        return s if math.isfinite(s) else 1e30

    v0 = [_logit({"alpha": 0.3, "beta": 0.1, "gamma": 0.1}[k]) for k in free]
    best = list(v0)
    prev = math.inf
    for it in range(6 if opt_init else 1):
        if v0:
            best, val = nelder_mead(sse, best, step=0.8 if it == 0 else 0.3, maxiter=300 * len(v0))
        else:
            val = sse(best)
        if not opt_init:
            break
        a, b, g = unpack(best)
        init = _hw_ls_init(y, a, b, g, m, trend)
        val = sse(best)
        if prev - val <= 1e-9 * (abs(val) + 1e-12):
            break
        prev = val
    a, b, g = unpack(best)
    l0, b0, seas0 = init
    fit, lvl, tr, seas = _hw_run(yl, a, b, g, m, seasonal, (l0, b0, seas0))
    fitted = np.array(fit)
    fitted[:start] = np.nan
    res = y[start:] - fitted[start:]
    k = len(free) + 1 + (1 if trend else 0) + (m - 1 if m else 0)   # 季节初值和为 0（或均值为 1），只有 m − 1 个自由
    n_est = len(free) + (k - len(free) if opt_init else 0)            # 用这段误差估计出来的参数个数
    sig2 = float(np.sum(res ** 2)) / max(1, res.size - n_est)
    mean = lo = hi = np.array([])
    if h:
        n = y.size
        mean = np.empty(h)
        for j in range(1, h + 1):
            base = lvl + (j * tr if trend else 0.0)
            s = seas[(n + j - 1) % m] if m else (1.0 if seasonal == "mul" else 0.0)
            mean[j - 1] = base * s if seasonal == "mul" else base + s
        # 预测区间：按加法误差的状态空间模型 ETS(A,A,A) 的公式（乘法季节时为近似）
        b_ec = a * b if trend else 0.0
        g_ec = (1 - a) * g if m else 0.0
        c = [a + b_ec * j + (g_ec if m and j % m == 0 else 0.0) for j in range(1, h)]
        var = sig2 * (1 + np.concatenate([[0.0], np.cumsum(np.array(c) ** 2)]))
        zq = norm_ppf(0.5 + level / 2)
        lo, hi = mean - zq * np.sqrt(var), mean + zq * np.sqrt(var)
    params = [{"name": "α（水平）", "estimate": r(a), "fixed": fixed["alpha"] is not None}]
    if trend:
        params.append({"name": "β（趋势）", "estimate": r(b), "fixed": fixed["beta"] is not None})
    if m:
        params.append({"name": "γ（季节）", "estimate": r(g), "fixed": fixed["gamma"] is not None})
    params += [{"name": "最后的水平", "estimate": r(lvl)}]
    if trend:
        params.append({"name": "最后的趋势（每期）", "estimate": r(tr)})
    kind = ("Holt-Winters " + ("乘法" if seasonal == "mul" else "加法") + "季节") if m else ("Holt 线性趋势" if trend else "简单指数平滑")
    kind_en = ("Holt-Winters " + ("multiplicative" if seasonal == "mul" else "additive") + " seasonal") if m else \
        ("Holt linear trend" if trend else "Simple exponential smoothing")
    sse_v = float(np.sum(res ** 2))
    nn = res.size
    aic = nn * math.log(sse_v / nn) + 2 * k if sse_v > 0 else None
    notes = []
    if seasonal == "mul":
        notes.append({"zh": "乘法季节模型的预测区间是近似值", "en": "Prediction intervals for the multiplicative seasonal model are approximate"})
    if trend or m:
        notes.append({"zh": "预测区间把估计出的平滑系数当作真值，没有计入它们的估计误差：数据少（例如 100 点以内）时，"
                            "远期（5 步以上）区间往往偏窄，实际覆盖率可能只有 85%–92%",
                      "en": "Prediction intervals treat the estimated smoothing parameters as known and ignore their estimation error: "
                            "with little data (say under 100 points) intervals more than about 5 steps ahead tend to be too narrow, "
                            "covering perhaps 85%–92% instead of the nominal level"})
    extra = {"holt_winters": {"kind": kind, "kind_en": kind_en, "trend": trend, "seasonal": seasonal, "period": m or None,
                              "aic": r(aic) if aic is not None else None, "sigma": r(math.sqrt(sig2))}, "notes": notes}
    out = _finish("holt_winters", y, fitted, h, mean, lo, hi, level, params, len(free), extra, rules)
    out["name"] = {"zh": kind, "en": kind_en}
    return out


# ---------------------------------------------------------------- 灰色模型 GM(1,1)
def gm11(x: Sequence, h: int = 5, rules: Any = "we") -> Dict[str, Any]:
    """邓聚龙灰色 GM(1,1)：适合点数少（4 个起）、单调变化的正值序列。精度按后验差比 C 和小误差概率 P 分级。"""
    y = _series(x, 4, 2000)
    if np.any(y <= 0):
        raise StatsError("GM(1,1) 要求数据全部为正（可以先整体加一个常数）")
    h = _h(h)
    n = y.size
    x1 = np.cumsum(y)
    z = 0.5 * (x1[1:] + x1[:-1])
    B = np.column_stack([-z, np.ones(n - 1)])
    (a, b), *_ = np.linalg.lstsq(B, y[1:], rcond=None)
    if abs(a) < 1e-12:
        raise StatsError("发展系数 a 接近 0，GM(1,1) 不适用（序列几乎不变）")
    k = np.arange(n + h)
    x1h = (y[0] - b / a) * np.exp(-a * k) + b / a
    x0h = np.concatenate([[y[0]], np.diff(x1h)])
    fitted = x0h[:n].copy()
    fitted[0] = np.nan                          # 第一个点就是初值，不算拟合
    e = y[1:] - x0h[1:n]
    rel = np.abs(e) / y[1:]
    s1 = float(np.std(y, ddof=0))
    s2 = float(np.std(e, ddof=0))
    C = s2 / s1 if s1 > 0 else None
    P = float(np.mean(np.abs(e - e.mean()) < 0.6745 * s1))
    if C is not None and C <= 0.35 and P >= 0.95:
        grade, grade_en = "一级（好）", "Grade 1 (good)"
    elif C is not None and C <= 0.5 and P >= 0.8:
        grade, grade_en = "二级（合格）", "Grade 2 (acceptable)"
    elif C is not None and C <= 0.65 and P >= 0.7:
        grade, grade_en = "三级（勉强合格）", "Grade 3 (marginal)"
    else:
        grade, grade_en = "四级（不合格）", "Grade 4 (poor)"
    ratio = y[:-1] / y[1:]
    lo_b, hi_b = math.exp(-2 / (n + 1)), math.exp(2 / (n + 1))
    ratio_ok = float(np.mean((ratio > lo_b) & (ratio < hi_b)))
    params = [{"name": "发展系数 a", "estimate": r(a)}, {"name": "灰作用量 b", "estimate": r(b)}]
    extra = {"gm11": {"a": r(a), "b": r(b), "C": r(C) if C is not None else None, "P": r(P), "grade": grade,
                      "grade_en": grade_en, "mean_rel_error": r(float(np.mean(rel)) * 100),
                      "ratio_ok": r(ratio_ok), "ratio_range": [r(lo_b), r(hi_b)]},
             "notes": [{"zh": "GM(1,1) 没有统计意义上的预测区间，只给点预测",
                        "en": "GM(1,1) has no statistical prediction interval; only point forecasts are given"}]}
    return _finish("gm11", y, fitted, h, x0h[n:], None, None, 0.0, params, 0, extra, rules)


def forecast(model: str, x: Sequence, **kw) -> Dict[str, Any]:
    if model not in MODELS:
        raise StatsError("请选择预测模型")
    fn = {"regression": regression, "arima": arima, "holt_winters": holt_winters, "gm11": gm11}[model]
    return fn(x, **kw)
