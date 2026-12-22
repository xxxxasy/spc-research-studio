"""Johnson 变换：把非正态数据变成近似正态（SB 有界、SL 对数正态、SU 无界三族）。

选族与估参按 Slifker & Shapiro (1980, Technometrics 22, 239–246) 的“四个分位数”法，
搜索 z 与选优按 Chou, Polansky & Mason (1998, JQT 30, 133–141) 的做法：
  1. 对 z = 0.25, 0.26, …, 1.25，取样本在 Φ(−3z)、Φ(−z)、Φ(z)、Φ(3z) 处的分位数 x₋₃z、x₋z、x_z、x₃z；
     m = x₃z − x_z，n = x₋z − x₋₃z，p = x_z − x₋z，分位数比 QR = mn / p²。
  2. QR > 1 用 SU，QR < 1 用 SB，QR ≈ 1 用 SL（这里对每个 z 都另外试 SL）；参数按 Slifker–Shapiro 公式算出。
  3. 每个候选变换把数据变到 z 尺度，做 Anderson-Darling 正态性检验；取 p 值最大者（p 相同时取 A² 小者）。
     p 值低于选择门槛（默认 0.10）时说明没有合适的 Johnson 变换。
样本分位数按秩 n·P + ½ 线性插值（Chou 等 1998）。

变换（都是单调递增的）：
  SB：z = γ + η·ln((x − ε)/(λ + ε − x))，ε < x < ε + λ
  SL：z = γ + η·ln(x − ε)，x > ε（左偏数据先取 −x，再把 z 变号）
  SU：z = γ + η·asinh((x − ε)/λ)
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

import numpy as np

from ._util import StatsError, clean, r
from .dist import norm_cdf
from .normality import anderson_darling

FAMILY_NAMES = {"SB": ("SB（有界）", "SB (bounded)"), "SL": ("SL（对数正态）", "SL (lognormal)"),
                "SU": ("SU（无界）", "SU (unbounded)")}


def _quantile(xs: np.ndarray, prob: float) -> float:
    n = xs.size
    pos = min(max(n * prob + 0.5, 1.0), float(n))       # 秩（从 1 数）
    i = int(math.floor(pos))
    f = pos - i
    if i >= n:
        return float(xs[-1])
    return float(xs[i - 1] + f * (xs[i] - xs[i - 1]))


def _params(family: str, z: float, xz: float, xmz: float, m: float, n: float, p: float) -> Optional[Dict[str, float]]:
    """Slifker–Shapiro 公式；不适用时返回 None。"""
    try:
        if family == "SU":
            mp, np_ = m / p, n / p
            if mp * np_ <= 1 or mp + np_ <= 2:
                return None
            eta = 2 * z / math.acosh(0.5 * (mp + np_))
            gamma = eta * math.asinh((np_ - mp) / (2 * math.sqrt(mp * np_ - 1)))
            lam = 2 * p * math.sqrt(mp * np_ - 1) / ((mp + np_ - 2) * math.sqrt(mp + np_ + 2))
            eps = (xz + xmz) / 2 + p * (np_ - mp) / (2 * (mp + np_ - 2))
            return {"gamma": gamma, "eta": eta, "lambda": lam, "epsilon": eps, "reflect": 0}
        if family == "SB":
            pm, pn = p / m, p / n
            den = pm * pn - 1
            a = (1 + pm) * (1 + pn)
            if den <= 0 or a <= 4:
                return None
            eta = z / math.acosh(0.5 * math.sqrt(a))
            gamma = eta * math.asinh((pn - pm) * math.sqrt(a - 4) / (2 * den))
            lam = p * math.sqrt((a - 2) ** 2 - 4) / den
            eps = (xz + xmz) / 2 - lam / 2 + p * (pn - pm) / (2 * den)
            return {"gamma": gamma, "eta": eta, "lambda": lam, "epsilon": eps, "reflect": 0}
        if family == "SL":
            reflect = 0
            if m < p:                                       # 左偏：对 −x 拟合（m、n 互换，x_z ↔ −x₋z）
                m, n = n, m
                xz, xmz = -xmz, -xz
                reflect = 1
            mp = m / p
            if mp <= 1:
                return None
            eta = 2 * z / math.log(mp)
            gamma = eta * math.log((mp - 1) / (p * math.sqrt(mp)))
            eps = (xz + xmz) / 2 - (p / 2) * (mp + 1) / (mp - 1)
            return {"gamma": gamma, "eta": eta, "lambda": None, "epsilon": eps, "reflect": reflect}
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    return None


def johnson_transform(x, fit: Dict[str, Any]) -> np.ndarray:
    """按拟合结果把 x 变到正态 z 尺度；超出 SB / SL 定义域的值返回 nan。"""
    x = np.asarray(x, dtype=float)
    fam, g, e, lam, eps = fit["family"], fit["params"]["gamma"], fit["params"]["eta"], fit["params"]["lambda"], fit["params"]["epsilon"]
    with np.errstate(all="ignore"):
        if fam == "SU":
            return g + e * np.arcsinh((x - eps) / lam)
        if fam == "SB":
            u = (x - eps) / (lam + eps - x)
            return np.where((x > eps) & (x < eps + lam), g + e * np.log(np.where(u > 0, u, 1.0)), np.nan)
        if fam == "SL":
            if fit["params"].get("reflect"):
                y = -x - eps
                return np.where(y > 0, -(g + e * np.log(np.where(y > 0, y, 1.0))), np.nan)
            y = x - eps
            return np.where(y > 0, g + e * np.log(np.where(y > 0, y, 1.0)), np.nan)
    raise StatsError("未知的 Johnson 族")


def johnson_inverse(z, fit: Dict[str, Any]) -> np.ndarray:
    """johnson_transform 的反函数：从 z 尺度变回原尺度。"""
    z = np.asarray(z, dtype=float)
    fam, g, e, lam, eps = fit["family"], fit["params"]["gamma"], fit["params"]["eta"], fit["params"]["lambda"], fit["params"]["epsilon"]
    with np.errstate(all="ignore"):
        if fam == "SU":
            return eps + lam * np.sinh((z - g) / e)
        if fam == "SB":
            return eps + lam / (1 + np.exp(-(z - g) / e))
        if fam == "SL":
            if fit["params"].get("reflect"):
                return -(eps + np.exp((-z - g) / e))
            return eps + np.exp((z - g) / e)
    raise StatsError("未知的 Johnson 族")


def transform_value(v: Optional[float], fit: Dict[str, Any]) -> Optional[float]:
    """单个值（如规格限）的变换；超出定义域时：低于下界返回 −inf，高于上界返回 +inf。"""
    if v is None:
        return None
    t = float(johnson_transform(np.array([v]), fit)[0])
    if math.isfinite(t):
        return t
    b = fit.get("support") or [None, None]
    if b[0] is not None and v <= b[0]:
        return -math.inf
    if b[1] is not None and v >= b[1]:
        return math.inf
    return math.nan


def _support(fam: str, prm: Dict[str, float]):
    if fam == "SB":
        return [prm["epsilon"], prm["epsilon"] + prm["lambda"]]
    if fam == "SL":
        return [None, -prm["epsilon"]] if prm.get("reflect") else [prm["epsilon"], None]
    return [None, None]


def johnson_fit(x, p_select: float = 0.10, z_grid=None) -> Dict[str, Any]:
    """在 z 网格和三族里选出让 AD 正态性检验 p 值最大的 Johnson 变换。
    返回 {family, params{gamma, eta, lambda, epsilon, reflect}, z, qr, A2, p, ok, support, n_candidates}。"""
    x = clean(x, min_n=8)
    xs = np.sort(x)
    if xs[-1] - xs[0] <= 64 * np.finfo(float).eps * max(abs(xs[-1]), abs(xs[0]), 1e-300):
        raise StatsError("数据没有波动，无法做 Johnson 变换")
    zs = np.round(np.arange(0.25, 1.2501, 0.01), 2) if z_grid is None else np.asarray(z_grid, float)
    best: Optional[Dict[str, Any]] = None
    alt: Dict[str, Optional[Dict[str, Any]]] = {"up": None, "lo": None, "both": None}   # 各侧无界的最好候选
    n_cand = 0
    for z in zs:
        q = [_quantile(xs, float(norm_cdf(v))) for v in (-3 * z, -z, z, 3 * z)]
        xm3, xm1, x1, x3 = q
        m, n_, p = x3 - x1, xm1 - xm3, x1 - xm1
        if m <= 0 or n_ <= 0 or p <= 0:
            continue
        qr = m * n_ / (p * p)
        fams = ["SU"] if qr > 1 else ["SB"]
        fams.append("SL")
        for fam in fams:
            prm = _params(fam, float(z), x1, xm1, m, n_, p)
            if prm is None or not all(math.isfinite(v) for k, v in prm.items() if k != "lambda" and v is not None):
                continue
            if prm["eta"] <= 0 or (prm["lambda"] is not None and prm["lambda"] <= 0):
                continue
            fit = {"family": fam, "params": prm}
            y = johnson_transform(x, fit)
            if not np.all(np.isfinite(y)):
                continue
            try:
                ad = anderson_darling(y)
            except StatsError:
                continue
            n_cand += 1
            key = (ad["p"], -ad["A2"])
            cand = {"_key": key, "family": fam, "params": prm, "z": float(z), "qr": qr, "A2": ad["A2"], "p": ad["p"]}
            if best is None or key > best["_key"]:
                best = cand
            sup = _support(fam, prm)
            for side, ok in (("up", sup[1] is None), ("lo", sup[0] is None), ("both", sup[0] is None and sup[1] is None)):
                if ok and (alt[side] is None or key > alt[side]["_key"]):
                    alt[side] = cand
    if best is None:
        raise StatsError("没有找到可用的 Johnson 变换（数据的分位数结构不适合三族中的任何一族）")
    best = {k: v for k, v in best.items() if k != "_key"}
    best["support"] = _support(best["family"], best["params"])
    # 有界的 SB / SL 的端点是从样本分位数估出来的，不说明真实分布在那以外没有概率；能力分析估尾部时
    # 若规格限落在样本以外的有界尾上，改用该侧无界的最好候选（见 capability.py）
    best["alternatives"] = {side: ({k: v for k, v in c.items() if k != "_key"} | {"support": _support(c["family"], c["params"])}
                                   if c is not None else None) for side, c in alt.items()}
    best["ok"] = bool(best["p"] >= p_select)
    best["p_select"] = p_select
    best["n_candidates"] = n_cand
    try:
        ad0 = anderson_darling(x)
        best["original"] = {"A2": ad0["A2"], "p": ad0["p"]}
    except StatsError:
        best["original"] = None
    return best


def johnson_summary(fit: Dict[str, Any]) -> Dict[str, Any]:
    """给网页用的四舍五入版本。"""
    prm = fit["params"]
    fam = fit["family"]
    def sh(v: float, var: str = "x") -> str:          # “x − a”，a 为负时写成“x + |a|”
        return f"{var} − {v:.6g}" if v >= 0 else f"{var} + {-v:.6g}"
    g, e = f"{prm['gamma']:.4g}", f"{prm['eta']:.4g}"
    if fam == "SU":
        eq = f"z = {g} + {e} × asinh(({sh(prm['epsilon'])}) / {prm['lambda']:.6g})"
    elif fam == "SB":
        eq = f"z = {g} + {e} × ln(({sh(prm['epsilon'])}) / ({prm['lambda'] + prm['epsilon']:.6g} − x))"
    elif prm.get("reflect"):
        eq = f"z = −[{g} + {e} × ln({sh(prm['epsilon'], '−x')})]"
    else:
        eq = f"z = {g} + {e} × ln({sh(prm['epsilon'])})"
    return {"family": fam, "family_name": {"zh": FAMILY_NAMES[fam][0], "en": FAMILY_NAMES[fam][1]},
            "params": {k: (r(v, 8) if isinstance(v, float) else v) for k, v in prm.items()},
            "z": fit["z"], "qr": r(fit["qr"], 5), "A2": r(fit["A2"], 5), "p": r(fit["p"], 4), "ok": fit["ok"],
            "p_select": fit["p_select"], "support": [r(v) if v is not None else None for v in fit["support"]],
            "equation": eq, "n_candidates": fit["n_candidates"],
            "original": {k: r(v, 5) for k, v in fit["original"].items()} if fit.get("original") else None}
