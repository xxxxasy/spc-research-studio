"""非正态分布拟合（最大似然）与 Anderson-Darling 拟合优度，供非正态过程能力分析使用。

分布（按常用的位置-尺度-形状参数化）：
  normal          正态 N(μ, σ)
  lognormal       对数正态：ln X ~ N(μ, σ)；3 参数版加阈值 θ（X − θ 服从对数正态）
  exponential     指数（尺度 θ）；2 参数版加阈值（用一致最小方差无偏估计：尺度 = n(x̄ − x₍₁₎)/(n − 1)，阈值 = x₍₁₎ − 尺度/n）
  weibull         威布尔 F = 1 − exp(−(x/η)^β)；3 参数版加阈值 θ
  gamma           伽马（形状 k、尺度 θ），MLE 解 ln k − ψ(k) = ln x̄ − mean(ln x)（Choi & Wette 1969 的方程）
  logistic        逻辑斯蒂 F = 1/(1 + exp(−(x − μ)/s))
  loglogistic     对数逻辑斯蒂：ln X 服从逻辑斯蒂
  sev             最小极值 F = 1 − exp(−exp((x − μ)/β))
  lev             最大极值（Gumbel）F = exp(−exp(−(x − μ)/β))
MLE：正态、对数正态、指数有闭式解；威布尔与极值分布用剖面方程的一维二分；伽马用牛顿法；逻辑斯蒂用
Nelder–Mead；3 参数分布对阈值做剖面似然（网格 + 黄金分割）。

拟合优度：Anderson-Darling 统计量 A² = −n − (1/n)Σ(2i − 1)[ln F(x₍ᵢ₎) + ln(1 − F(x₍ₙ₊₁₋ᵢ₎))]。
p 值（参数由样本估计的情形）取自 D'Agostino & Stephens (1986)《Goodness-of-Fit Techniques》：
  正态 / 对数正态：A²(1 + 0.75/n + 2.25/n²) 的近似公式（表 4.9）；
  指数：A²(1 + 0.6/n) 的临界值表（表 4.11）；
  威布尔 / 最小 / 最大极值：A²(1 + 0.2/√n) 的临界值表（表 4.17）；
  逻辑斯蒂 / 对数逻辑斯蒂：A²(1 + 0.25/n) 的临界值表（表 4.22）。
临界值表之间用 ln p 线性插值，超出表的范围只给界（如 “> 0.25”“< 0.01”）。伽马与 3 参数分布没有通用表，不给 p 值，
3 参数分布另给与对应 2 参数分布的似然比检验（LRT）p 值，判断阈值是否值得加。
分布按 A² 从小到大排序（按 AD 值比较各分布的拟合）。
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from ._util import StatsError, clean, job_progress, r
from .dist import chi2_sf, digamma, gamma_cdf, gamma_ppf, norm_cdf, norm_ppf, norm_sf, trigamma

DIST_NAMES = {
    "normal": ("正态", "Normal"),
    "lognormal": ("对数正态", "Lognormal"),
    "lognormal3": ("3 参数对数正态", "3-parameter lognormal"),
    "exponential": ("指数", "Exponential"),
    "exponential2": ("2 参数指数", "2-parameter exponential"),
    "weibull": ("威布尔", "Weibull"),
    "weibull3": ("3 参数威布尔", "3-parameter Weibull"),
    "gamma": ("伽马", "Gamma"),
    "logistic": ("逻辑斯蒂", "Logistic"),
    "loglogistic": ("对数逻辑斯蒂", "Loglogistic"),
    "sev": ("最小极值", "Smallest extreme value"),
    "lev": ("最大极值", "Largest extreme value"),
}
DIST_ORDER = list(DIST_NAMES)
POSITIVE_ONLY = {"lognormal", "exponential", "weibull", "gamma", "loglogistic"}

# D'Agostino & Stephens (1986) 临界值：(上尾概率, 修正后的 A²)
_AD_TABLES = {
    "exponential": [(0.25, 0.736), (0.15, 0.916), (0.10, 1.062), (0.05, 1.321), (0.025, 1.591), (0.01, 1.959)],
    "ev": [(0.25, 0.474), (0.10, 0.637), (0.05, 0.757), (0.025, 0.877), (0.01, 1.038)],
    "logistic": [(0.25, 0.426), (0.10, 0.563), (0.05, 0.660), (0.025, 0.769), (0.01, 0.906)],
}


# ---------------------------------------------------------------- 每个分布的 cdf / ppf / pdf
def _logistic_cdf(z):
    return 1.0 / (1.0 + np.exp(-z))


def cdf(dist: str, prm: Dict[str, float], x) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    th = prm.get("threshold", 0.0) or 0.0
    with np.errstate(all="ignore"):
        if dist == "normal":
            return norm_cdf((x - prm["mu"]) / prm["sigma"])
        if dist in ("lognormal", "lognormal3"):
            y = x - th
            return np.where(y > 0, norm_cdf((np.log(np.where(y > 0, y, 1.0)) - prm["mu"]) / prm["sigma"]), 0.0)
        if dist in ("exponential", "exponential2"):
            y = x - th
            return np.where(y > 0, -np.expm1(-y / prm["scale"]), 0.0)
        if dist in ("weibull", "weibull3"):
            y = x - th
            return np.where(y > 0, -np.expm1(-np.power(np.where(y > 0, y, 0.0) / prm["scale"], prm["shape"])), 0.0)
        if dist == "gamma":
            return np.asarray(gamma_cdf(x, prm["shape"], prm["scale"]), dtype=float)
        if dist == "logistic":
            return _logistic_cdf((x - prm["mu"]) / prm["s"])
        if dist == "loglogistic":
            return np.where(x > 0, _logistic_cdf((np.log(np.where(x > 0, x, 1.0)) - prm["mu"]) / prm["s"]), 0.0)
        if dist == "sev":
            return -np.expm1(-np.exp((x - prm["mu"]) / prm["beta"]))
        if dist == "lev":
            return np.exp(-np.exp(-(x - prm["mu"]) / prm["beta"]))
    raise StatsError("未知的分布")


def sf(dist: str, prm: Dict[str, float], x) -> np.ndarray:
    """1 − F(x)，在上尾保持精度。"""
    x = np.asarray(x, dtype=float)
    th = prm.get("threshold", 0.0) or 0.0
    with np.errstate(all="ignore"):
        if dist == "normal":
            return norm_sf((x - prm["mu"]) / prm["sigma"])
        if dist in ("lognormal", "lognormal3"):
            y = x - th
            return np.where(y > 0, norm_sf((np.log(np.where(y > 0, y, 1.0)) - prm["mu"]) / prm["sigma"]), 1.0)
        if dist in ("exponential", "exponential2"):
            y = x - th
            return np.where(y > 0, np.exp(-y / prm["scale"]), 1.0)
        if dist in ("weibull", "weibull3"):
            y = x - th
            return np.where(y > 0, np.exp(-np.power(np.where(y > 0, y, 0.0) / prm["scale"], prm["shape"])), 1.0)
        if dist == "logistic":
            return _logistic_cdf(-(x - prm["mu"]) / prm["s"])
        if dist == "loglogistic":
            return np.where(x > 0, _logistic_cdf(-(np.log(np.where(x > 0, x, 1.0)) - prm["mu"]) / prm["s"]), 1.0)
        if dist == "sev":
            return np.exp(-np.exp((x - prm["mu"]) / prm["beta"]))
        if dist == "lev":
            return -np.expm1(-np.exp(-(x - prm["mu"]) / prm["beta"]))
    return 1.0 - cdf(dist, prm, x)


def ppf(dist: str, prm: Dict[str, float], p) -> np.ndarray:
    p = np.asarray(p, dtype=float)
    th = prm.get("threshold", 0.0) or 0.0
    with np.errstate(all="ignore"):
        if dist == "normal":
            return prm["mu"] + prm["sigma"] * norm_ppf(p)
        if dist in ("lognormal", "lognormal3"):
            return th + np.exp(prm["mu"] + prm["sigma"] * norm_ppf(p))
        if dist in ("exponential", "exponential2"):
            return th - prm["scale"] * np.log1p(-p)
        if dist in ("weibull", "weibull3"):
            return th + prm["scale"] * np.power(-np.log1p(-p), 1.0 / prm["shape"])
        if dist == "gamma":
            return np.asarray(gamma_ppf(p, prm["shape"], prm["scale"]), dtype=float)
        if dist == "logistic":
            return prm["mu"] + prm["s"] * np.log(p / (1 - p))
        if dist == "loglogistic":
            return np.exp(prm["mu"] + prm["s"] * np.log(p / (1 - p)))
        if dist == "sev":
            return prm["mu"] + prm["beta"] * np.log(-np.log1p(-p))
        if dist == "lev":
            return prm["mu"] - prm["beta"] * np.log(-np.log(p))
    raise StatsError("未知的分布")


def logpdf(dist: str, prm: Dict[str, float], x) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    th = prm.get("threshold", 0.0) or 0.0
    with np.errstate(all="ignore"):
        if dist == "normal":
            z = (x - prm["mu"]) / prm["sigma"]
            return -0.5 * z * z - math.log(prm["sigma"] * math.sqrt(2 * math.pi))
        if dist in ("lognormal", "lognormal3"):
            y = x - th
            ly = np.log(np.where(y > 0, y, np.nan))
            z = (ly - prm["mu"]) / prm["sigma"]
            return np.where(y > 0, -0.5 * z * z - ly - math.log(prm["sigma"] * math.sqrt(2 * math.pi)), -np.inf)
        if dist in ("exponential", "exponential2"):
            y = x - th
            return np.where(y >= 0, -y / prm["scale"] - math.log(prm["scale"]), -np.inf)
        if dist in ("weibull", "weibull3"):
            y = x - th
            b, e = prm["shape"], prm["scale"]
            yy = np.where(y > 0, y, np.nan) / e
            return np.where(y > 0, math.log(b / e) + (b - 1) * np.log(yy) - np.power(yy, b), -np.inf)
        if dist == "gamma":
            k, s = prm["shape"], prm["scale"]
            xx = np.where(x > 0, x, np.nan)
            return np.where(x > 0, (k - 1) * np.log(xx) - xx / s - math.lgamma(k) - k * math.log(s), -np.inf)
        if dist == "logistic":
            z = (x - prm["mu"]) / prm["s"]
            return -z - 2 * np.log1p(np.exp(-z)) - math.log(prm["s"])
        if dist == "loglogistic":
            xx = np.where(x > 0, x, np.nan)
            z = (np.log(xx) - prm["mu"]) / prm["s"]
            return np.where(x > 0, -z - 2 * np.log1p(np.exp(-z)) - math.log(prm["s"]) - np.log(xx), -np.inf)
        if dist == "sev":
            z = (x - prm["mu"]) / prm["beta"]
            return z - np.exp(z) - math.log(prm["beta"])
        if dist == "lev":
            z = (x - prm["mu"]) / prm["beta"]
            return -z - np.exp(-z) - math.log(prm["beta"])
    raise StatsError("未知的分布")


def loglik(dist: str, prm: Dict[str, float], x: np.ndarray) -> float:
    v = float(np.sum(logpdf(dist, prm, x)))
    return v if math.isfinite(v) else -math.inf


# ---------------------------------------------------------------- MLE
def _bisect(f: Callable[[float], float], lo: float, hi: float, it: int = 200) -> float:
    flo = f(lo)
    for _ in range(it):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
        if hi - lo <= 1e-12 * max(1.0, abs(mid)):
            break
    return 0.5 * (lo + hi)


def _fit_weibull2(y: np.ndarray) -> Dict[str, float]:
    """威布尔 MLE：形状 β 是 Σyᵝ ln y / Σyᵝ − 1/β − mean(ln y) = 0 的根（左边随 β 单调增）。"""
    s = float(y.max())
    u = y / s                      # 缩放，避免 yᵝ 溢出
    lu = np.log(u)
    mlu = float(lu.mean())

    def g(b: float) -> float:
        w = np.power(u, b)
        return float(np.sum(w * lu) / np.sum(w)) - 1.0 / b - mlu
    lo, hi = 0.02, 1.0
    while g(hi) < 0 and hi < 1e4:
        hi *= 2
    b = _bisect(g, lo, hi)
    eta = s * float(np.mean(np.power(u, b))) ** (1.0 / b)
    return {"shape": b, "scale": eta}


def _fit_gamma(y: np.ndarray) -> Dict[str, float]:
    m = float(y.mean())
    sdiff = math.log(m) - float(np.mean(np.log(y)))
    if sdiff <= 0:
        raise StatsError("数据几乎没有波动，无法拟合伽马分布")
    k = (3 - sdiff + math.sqrt((sdiff - 3) ** 2 + 24 * sdiff)) / (12 * sdiff)   # Minka (2002) 的初值
    for _ in range(100):
        f = math.log(k) - digamma(k) - sdiff
        fp = 1.0 / k - trigamma(k)
        nk = k - f / fp
        if nk <= 0:
            nk = k / 2
        if abs(nk - k) < 1e-12 * k:
            k = nk
            break
        k = nk
    return {"shape": k, "scale": m / k}


def _fit_sev(y: np.ndarray) -> Dict[str, float]:
    """最小极值 MLE：β = Σ y·e^{y/β}/Σ e^{y/β} − ȳ，μ = β·ln(mean(e^{y/β}))。"""
    ym, sd = float(y.mean()), float(np.std(y))
    if sd <= 0:
        raise StatsError("数据没有波动")
    top = float(y.max())

    def g(b: float) -> float:
        w = np.exp((y - top) / b)
        return float(np.sum(y * w) / np.sum(w)) - ym - b
    b = _bisect(g, 1e-6 * sd, 20 * sd)
    mu = top + b * math.log(float(np.mean(np.exp((y - top) / b))))
    return {"mu": mu, "beta": b}


def _nelder_mead(f: Callable[[np.ndarray], float], x0: np.ndarray, step: np.ndarray, it: int = 2000) -> np.ndarray:
    d = x0.size
    S = [x0.astype(float)] + [x0 + np.eye(d)[i] * step[i] for i in range(d)]
    F = [f(s) for s in S]
    for _ in range(it):
        o = np.argsort(F)
        S, F = [S[i] for i in o], [F[i] for i in o]
        if abs(F[-1] - F[0]) <= 1e-12 * (abs(F[0]) + 1e-12) and np.max(np.abs(np.array(S) - S[0])) < 1e-10:
            break
        c = np.mean(S[:-1], axis=0)
        xr = c + (c - S[-1]); fr = f(xr)
        if fr < F[0]:
            xe = c + 2 * (c - S[-1]); fe = f(xe)
            S[-1], F[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < F[-2]:
            S[-1], F[-1] = xr, fr
        else:
            xc = c + 0.5 * (S[-1] - c); fc = f(xc)
            if fc < F[-1]:
                S[-1], F[-1] = xc, fc
            else:
                S = [S[0]] + [S[0] + 0.5 * (s - S[0]) for s in S[1:]]
                F = [F[0]] + [f(s) for s in S[1:]]
    return S[int(np.argmin(F))]


def _fit_logistic(y: np.ndarray) -> Dict[str, float]:
    sd = float(np.std(y, ddof=1))
    if sd <= 0:
        raise StatsError("数据没有波动")

    def nll(t: np.ndarray) -> float:
        s = math.exp(t[1])
        z = (y - t[0]) / s
        return float(np.sum(z + 2 * np.logaddexp(0.0, -z)) + y.size * t[1])
    t = _nelder_mead(nll, np.array([float(np.median(y)), math.log(sd * math.sqrt(3) / math.pi)]), np.array([0.2 * sd, 0.2]))
    return {"mu": float(t[0]), "s": math.exp(float(t[1]))}


def _profile_threshold(x: np.ndarray, fit2: Callable[[np.ndarray], Dict[str, float]], dist2: str) -> Optional[Tuple[float, Dict[str, float]]]:
    """对阈值 θ < x₍₁₎ 做剖面似然：θ = x₍₁₎ − R·e^u，先在 u 网格上找内部极大值，再黄金分割细化。
    似然在 θ → x₍₁₎ 处可能无界（形状 < 1 时），所以只取内部的局部极大值。"""
    xmin, rng = float(x.min()), float(np.ptp(x)) or 1.0

    def prof(u: float) -> float:
        th = xmin - rng * math.exp(u)
        y = x - th
        try:
            prm = fit2(y)
        except (StatsError, ValueError, OverflowError, ZeroDivisionError, FloatingPointError):
            return -math.inf
        return loglik(dist2, prm, y)
    us = np.linspace(-9.0, 4.0, 66)
    ll = np.array([prof(u) for u in us])
    cand = [i for i in range(1, len(us) - 1) if np.isfinite(ll[i]) and ll[i] >= ll[i - 1] and ll[i] >= ll[i + 1]]
    if not cand:
        return None
    i = max(cand, key=lambda j: ll[j])
    a, b = us[i - 1], us[i + 1]
    gr = (math.sqrt(5) - 1) / 2
    c, d = b - gr * (b - a), a + gr * (b - a)
    fc, fd = prof(c), prof(d)
    for _ in range(60):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - gr * (b - a); fc = prof(c)
        else:
            a, c, fc = c, d, fd
            d = a + gr * (b - a); fd = prof(d)
        if b - a < 1e-9:
            break
    u = 0.5 * (a + b)
    th = xmin - rng * math.exp(u)
    prm = dict(fit2(x - th))
    prm["threshold"] = th
    return th, prm


def fit(dist: str, x: np.ndarray) -> Dict[str, float]:
    """返回参数字典（MLE）。数据不适合时抛出 StatsError。"""
    x = np.asarray(x, dtype=float)
    n = x.size
    if dist in POSITIVE_ONLY and np.any(x <= 0):
        raise StatsError(f"{DIST_NAMES[dist][0]}分布要求数据全部为正")
    if dist == "normal":
        return {"mu": float(x.mean()), "sigma": float(np.std(x, ddof=1))}
    if dist == "lognormal":
        ly = np.log(x)
        return {"mu": float(ly.mean()), "sigma": float(np.std(ly))}
    if dist == "exponential":
        return {"scale": float(x.mean())}
    if dist == "exponential2":
        sc = n * float(x.mean() - x.min()) / (n - 1)
        if sc <= 0:
            raise StatsError("数据没有波动")
        return {"scale": sc, "threshold": float(x.min()) - sc / n}
    if dist == "weibull":
        return _fit_weibull2(x)
    if dist == "gamma":
        return _fit_gamma(x)
    if dist == "logistic":
        return _fit_logistic(x)
    if dist == "loglogistic":
        return _fit_logistic(np.log(x))
    if dist == "sev":
        return _fit_sev(x)
    if dist == "lev":
        p = _fit_sev(-x)
        return {"mu": -p["mu"], "beta": p["beta"]}
    if dist == "weibull3":
        res = _profile_threshold(x, _fit_weibull2, "weibull")
    elif dist == "lognormal3":
        res = _profile_threshold(x, lambda y: {"mu": float(np.log(y).mean()), "sigma": float(np.std(np.log(y)))}, "lognormal")
    else:
        raise StatsError("未知的分布")
    if res is None:
        raise StatsError(f"{DIST_NAMES[dist][0]}的阈值没有内部最大似然解（阈值趋向最小值），请改用 2 参数分布")
    return res[1]


# ---------------------------------------------------------------- 拟合优度
def ad_statistic(dist: str, prm: Dict[str, float], x: np.ndarray) -> float:
    xs = np.sort(np.asarray(x, dtype=float))
    n = xs.size
    i = np.arange(1, n + 1)
    lF = np.log(np.clip(cdf(dist, prm, xs), 1e-300, 1.0))
    lS = np.log(np.clip(sf(dist, prm, xs), 1e-300, 1.0))
    return float(-n - np.sum((2 * i - 1) * (lF + lS[::-1])) / n)


def _p_from_table(a: float, table: List[Tuple[float, float]]) -> Tuple[Optional[float], str]:
    if a <= table[0][1]:
        return table[0][0], f"> {table[0][0]:g}"
    if a >= table[-1][1]:
        return table[-1][0], f"< {table[-1][0]:g}"
    for (p1, c1), (p2, c2) in zip(table, table[1:]):
        if c1 <= a <= c2:
            lp = math.log(p1) + (a - c1) / (c2 - c1) * (math.log(p2) - math.log(p1))
            v = math.exp(lp)
            return v, f"{v:.3f}"
    return None, "—"


def ad_pvalue(dist: str, a2: float, n: int) -> Tuple[Optional[float], str]:
    """返回 (p 值或界, 文字)。没有可用表的分布返回 (None, "—")。"""
    if dist in ("normal", "lognormal"):
        aa = a2 * (1 + 0.75 / n + 2.25 / n ** 2)
        if aa >= 13:
            p = 0.0
        elif aa >= 0.6:
            p = math.exp(1.2937 - 5.709 * aa + 0.0186 * aa ** 2)
        elif aa >= 0.34:
            p = math.exp(0.9177 - 4.279 * aa - 1.38 * aa ** 2)
        elif aa >= 0.2:
            p = 1 - math.exp(-8.318 + 42.796 * aa - 59.938 * aa ** 2)
        else:
            p = 1 - math.exp(-13.436 + 101.14 * aa - 223.73 * aa ** 2)
        p = min(max(p, 0.0), 1.0)
        return p, (f"{p:.3f}" if p >= 0.005 else "< 0.005")
    if dist == "exponential":
        return _p_from_table(a2 * (1 + 0.6 / n), _AD_TABLES["exponential"])
    if dist in ("weibull", "sev", "lev"):
        return _p_from_table(a2 * (1 + 0.2 / math.sqrt(n)), _AD_TABLES["ev"])
    if dist in ("logistic", "loglogistic"):
        return _p_from_table(a2 * (1 + 0.25 / n), _AD_TABLES["logistic"])
    return None, "—"


_LRT_BASE = {"lognormal3": "lognormal", "weibull3": "weibull", "exponential2": "exponential"}
_N_PARAMS = {"normal": 2, "lognormal": 2, "lognormal3": 3, "exponential": 1, "exponential2": 2, "weibull": 2,
             "weibull3": 3, "gamma": 2, "logistic": 2, "loglogistic": 2, "sev": 2, "lev": 2}


def identify(x, dists: Optional[List[str]] = None) -> Dict[str, Any]:
    """逐个拟合各分布，按 A² 排序。返回 {fits: [...], best, skipped: [...]}。"""
    x = clean(x, min_n=8)
    dists = dists or DIST_ORDER
    fits: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    lls: Dict[str, float] = {}
    for di, d in enumerate(dists):
        if d not in DIST_NAMES:
            raise StatsError(f"未知的分布：{d}")
        job_progress(di / len(dists), f"拟合{DIST_NAMES[d][0]}分布（{di + 1}/{len(dists)}）")
        try:
            prm = fit(d, x)
            ll = loglik(d, prm, x)
            if not math.isfinite(ll):
                raise StatsError("对数似然不是有限数")
            a2 = ad_statistic(d, prm, x)
        except (StatsError, ValueError, OverflowError, ZeroDivisionError) as e:
            skipped.append({"dist": d, "name": DIST_NAMES[d][0], "name_en": DIST_NAMES[d][1], "reason": str(e)})
            continue
        lls[d] = ll
        p, ptxt = ad_pvalue(d, a2, x.size)
        fits.append({"dist": d, "name": DIST_NAMES[d][0], "name_en": DIST_NAMES[d][1], "params": prm,
                     "loglik": ll, "A2": a2, "p": p, "p_text": ptxt, "k": _N_PARAMS[d]})
    for f in fits:
        base = _LRT_BASE.get(f["dist"])
        if base and base in lls:
            stat = max(0.0, 2 * (f["loglik"] - lls[base]))
            f["lrt_p"] = float(chi2_sf(stat, 1))
    fits.sort(key=lambda f: f["A2"])
    if not fits:
        raise StatsError("没有一个分布能拟合这些数据")
    return {"fits": fits, "best": fits[0]["dist"], "skipped": skipped, "n": int(x.size)}


def rounded_params(prm: Dict[str, float]) -> Dict[str, Any]:
    return {k: r(v, 6) for k, v in prm.items()}
