"""统计容差区间（tolerance interval）：以 γ 的置信度，区间至少包含总体的 p 比例。

正态方法（均值、标准差都未知）：
  - 双侧，Howe (1969) 近似：k = z_{(1+p)/2} · √(ν(1 + 1/n) / χ²_{1−γ, ν})，ν = n − 1；
  - 双侧，Guenther (1977) 修正：上式再乘 w = √(1 + (n − 3 − χ²_{1−γ, ν}) / (2(n + 1)²))；
  - 双侧，精确值（Odeh & Owen 1980 的积分式；Krishnamoorthy & Mathew 2009, 式 2.3.3）：
      γ = 2∫₀^∞ φ(u) · P(χ²_ν > ν·r(u/√n)² / k²) du，r(z) 满足 Φ(z + r) − Φ(z − r) = p，
    对 k 二分求解，积分用 Gauss–Legendre 求积。n = 10、p = 0.90、γ = 0.95 时 k = 2.856（与 Odeh 表一致）。
  - 单侧（精确）：k = t′_{γ}(ν, z_p·√n) / √n，t′ 为非中心 t 分布的分位数（dist.nct_ppf）。
非参数方法（只假定连续分布，Wilks 1941）：用次序统计量。
  - 双侧取 [x_(r), x_(n+1−r)]，其覆盖率服从 Beta(n + 1 − 2r, 2r)，达到的置信度 = P(Beta ≥ p)；
  - 单侧取 x_(r)（下界）或 x_(n+1−r)（上界），覆盖率服从 Beta(n + 1 − r, r)。
  取满足置信度 ≥ γ 的最窄区间；样本太少达不到 γ 时给出用最小、最大值时实际达到的置信度。
"""
from __future__ import annotations

import math
from typing import Any, Dict

import numpy as np

from ._util import StatsError, clean, r
from .dist import betaincc, chi2_ppf, chi2_sf, nct_ppf, norm_cdf, norm_pdf, norm_ppf
from .normality import anderson_darling

_GL_X, _GL_W = np.polynomial.legendre.leggauss(96)


def k_howe(n: int, p: float, conf: float) -> float:
    nu = n - 1
    chi = float(chi2_ppf(1 - conf, nu))
    return float(norm_ppf((1 + p) / 2)) * math.sqrt(nu * (1 + 1 / n) / chi)


def k_guenther(n: int, p: float, conf: float) -> float:
    nu = n - 1
    chi = float(chi2_ppf(1 - conf, nu))
    w = math.sqrt(max(1 + (n - 3 - chi) / (2 * (n + 1) ** 2), 1e-12))
    return k_howe(n, p, conf) * w


def _r_of_z(z: np.ndarray, p: float) -> np.ndarray:
    """解 Φ(z + r) − Φ(z − r) = p（对每个 z，牛顿法）。"""
    r_ = np.full(z.shape, float(norm_ppf((1 + p) / 2))) + np.abs(z)
    for _ in range(60):
        f = norm_cdf(z + r_) - norm_cdf(z - r_) - p
        d = norm_pdf(z + r_) + norm_pdf(z - r_)
        step = f / np.maximum(d, 1e-300)
        r_ = np.maximum(r_ - step, 1e-12)
        if np.max(np.abs(step)) < 1e-13:
            break
    return r_


def exact_coverage_conf(k: float, n: int, p: float) -> float:
    """给定 k 时，双侧正态容差区间 x̄ ± k·s 的置信度（Odeh–Owen 积分）。"""
    nu = n - 1
    u = 4.0 * (_GL_X + 1.0)                    # [0, 8] 上的求积节点
    w = 4.0 * _GL_W
    r_ = _r_of_z(u / math.sqrt(n), p)
    q = chi2_sf(nu * r_ ** 2 / (k * k), nu)
    return float(2.0 * np.sum(w * norm_pdf(u) * q))


def k_exact(n: int, p: float, conf: float) -> float:
    lo, hi = float(norm_ppf((1 + p) / 2)) * 0.5, k_howe(n, p, conf) * 2 + 1
    while exact_coverage_conf(hi, n, p) < conf:
        hi *= 2
        if hi > 1e6:
            raise StatsError("容差因子不收敛")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if exact_coverage_conf(mid, n, p) < conf:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-9:
            break
    return 0.5 * (lo + hi)


def k_one_sided(n: int, p: float, conf: float) -> float:
    return nct_ppf(conf, n - 1, float(norm_ppf(p)) * math.sqrt(n)) / math.sqrt(n)


def tolerance_factor(n: int, p: float, conf: float, sides: str = "two", method: str = "exact") -> float:
    if n < 2:
        raise StatsError("至少需要 2 个数据")
    if sides != "two":
        return k_one_sided(n, p, conf)
    return {"exact": k_exact, "howe": k_howe, "guenther": k_guenther}[method](n, p, conf)


def nonparametric(x: np.ndarray, p: float, conf: float, sides: str = "two") -> Dict[str, Any]:
    xs = np.sort(x)
    n = xs.size
    if sides == "two":
        best = None
        for rr in range(1, n // 2 + 1):
            a, b = n + 1 - 2 * rr, 2 * rr
            if a <= 0:
                break
            c = betaincc(a, b, p)              # P(Beta(a, b) ≥ p)
            if c >= conf:
                best = (rr, c)
            else:
                break
        if best is None:
            c = betaincc(n - 1, 2, p)
            return {"lower": r(xs[0]), "upper": r(xs[-1]), "r": 1, "achieved_conf": r(c, 5), "attained": False,
                    "order": [1, n], "n_needed": _n_needed(p, conf, 2)}
        rr, c = best
        return {"lower": r(xs[rr - 1]), "upper": r(xs[n - rr]), "r": rr, "achieved_conf": r(c, 5), "attained": True,
                "order": [rr, n + 1 - rr], "n_needed": _n_needed(p, conf, 2)}
    best = None
    for rr in range(1, n + 1):
        c = betaincc(n + 1 - rr, rr, p)
        if c >= conf:
            best = (rr, c)
        else:
            break
    rr, c, ok = (best[0], best[1], True) if best else (1, betaincc(n, 1, p), False)
    out = {"r": rr, "achieved_conf": r(c, 5), "attained": ok, "n_needed": _n_needed(p, conf, 1)}
    if sides == "lower":
        out.update({"lower": r(xs[rr - 1]), "upper": None, "order": [rr, None]})
    else:
        out.update({"lower": None, "upper": r(xs[n - rr]), "order": [None, n + 1 - rr]})
    return out


def _n_needed(p: float, conf: float, m: int) -> int:
    """非参数区间要达到置信度 γ 所需的最小样本量（双侧 m = 2：用最小、最大值；单侧 m = 1）。"""
    for n in range(m, 100001):
        if betaincc(n + 1 - m, m, p) >= conf:
            return n
    return 100001


def tolerance_interval(x, p: float = 0.90, conf: float = 0.95, sides: str = "two",
                       method: str = "exact") -> Dict[str, Any]:
    """返回正态与非参数两种容差区间。sides = two / lower / upper；method（双侧正态）= exact / howe / guenther。"""
    x = clean(x, min_n=3)
    if not 0.5 <= p < 1:
        raise StatsError("覆盖比例 p 须在 0.5 到 1 之间")
    if not 0.5 <= conf < 1:
        raise StatsError("置信水平须在 0.5 到 1 之间")
    if sides not in ("two", "lower", "upper"):
        raise StatsError("区间类型须为双侧、只有下限或只有上限")
    if method not in ("exact", "howe", "guenther"):
        raise StatsError("双侧 k 因子的算法须为精确（Odeh–Owen）、Howe 近似或 Guenther 修正")
    n = x.size
    mean, sd = float(x.mean()), float(np.std(x, ddof=1))
    if sd <= 0:
        raise StatsError("数据没有波动")
    k = tolerance_factor(n, p, conf, sides, method)
    normal = {"k": r(k, 6), "method": method if sides == "two" else "noncentral_t",
              "lower": r(mean - k * sd) if sides in ("two", "lower") else None,
              "upper": r(mean + k * sd) if sides in ("two", "upper") else None}
    if sides == "two":
        normal["k_all"] = {"exact": r(k_exact(n, p, conf), 6), "howe": r(k_howe(n, p, conf), 6),
                           "guenther": r(k_guenther(n, p, conf), 6)}
    out: Dict[str, Any] = {"n": n, "mean": r(mean), "sd": r(sd), "p": p, "conf": conf, "sides": sides,
                           "normal": normal, "nonparametric": nonparametric(x, p, conf, sides),
                           "min": r(float(x.min())), "max": r(float(x.max()))}
    try:
        ad = anderson_darling(x)
        out["normality"] = {"A2": r(ad["A2"]), "p": r(ad["p"], 4)}
    except StatsError:
        out["normality"] = None
    return out
