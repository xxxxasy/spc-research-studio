"""正态性检验：Shapiro-Wilk（Royston 1992/1995 算法，即 R shapiro.test 的算法）、
Anderson-Darling（参数估计情形，D'Agostino & Stephens 1986 的 p 值公式）、
以及正态概率图的数据。"""
from __future__ import annotations

import math
from typing import Any, Dict

import numpy as np

from ._util import StatsError, clean, r
from .dist import norm_cdf, norm_ppf, norm_sf


def _poly(c, x):
    out = 0.0
    for v in reversed(c):
        out = out * x + v
    return out


def shapiro_wilk(x) -> Dict[str, Any]:
    """返回 {W, p, n}。适用 3 ≤ n ≤ 5000。"""
    x = np.sort(clean(x, min_n=3))
    n = x.size
    if n > 5000:
        raise StatsError("Shapiro-Wilk 检验适用于 n ≤ 5000，请改用 Anderson-Darling 检验")
    rng = x[-1] - x[0]
    # 只有在极差小到与浮点舍入同量级时才算"全部相同"（以前用 1e-12·|x|：1e9 量级、波动 1e-4 的数据被误判为常数）
    if rng <= 64 * np.finfo(float).eps * max(abs(x[-1]), abs(x[0]), 1e-300):
        raise StatsError("数据全部相同，无法做正态性检验")
    x = x - float(np.median(x))      # 先减去中位数再算，偏移很大时也不丢精度
    nn2 = n // 2
    if n == 3:
        a = np.array([math.sqrt(0.5)])
    else:
        m = norm_ppf((np.arange(1, nn2 + 1) - 0.375) / (n + 0.25))  # 前一半（负值）
        m = -m[::-1]  # 改为后一半正值，从中间到末端：m[-1] 最大
        m = m[::-1]   # m[0] 为最大值
        summ2 = 2.0 * float(np.sum(m ** 2))
        ssumm2 = math.sqrt(summ2)
        rsn = 1.0 / math.sqrt(n)
        a1 = _poly([0.0, 0.221157, -0.147981, -2.071190, 4.434685, -2.706056], rsn) + m[0] / ssumm2
        if n > 5:
            a2 = _poly([0.0, 0.042981, -0.293762, -1.752461, 5.682633, -3.582633], rsn) + m[1] / ssumm2
            fac = math.sqrt((summ2 - 2 * m[0] ** 2 - 2 * m[1] ** 2) / (1 - 2 * a1 ** 2 - 2 * a2 ** 2))
            a = np.concatenate([[a1, a2], m[2:] / fac])
        else:
            fac = math.sqrt((summ2 - 2 * m[0] ** 2) / (1 - 2 * a1 ** 2))
            a = np.concatenate([[a1], m[1:] / fac])
    # a[i] 对应 x 的第 i 大与第 i 小之差
    top = x[::-1][:nn2]
    bot = x[:nn2]
    num = float(np.sum(a * (top - bot))) ** 2
    ssq = float(np.sum((x - x.mean()) ** 2))
    w = min(num / ssq, 1.0)
    if n == 3:
        p = max(0.0, 6.0 / math.pi * (math.asin(math.sqrt(w)) - math.asin(math.sqrt(0.75))))
        return {"W": w, "p": min(p, 1.0), "n": n}
    w1 = math.log1p(-w) if w < 1 else -math.inf
    if n <= 11:
        gamma = _poly([-2.273, 0.459], n)
        if w1 >= gamma:
            return {"W": w, "p": 1e-19, "n": n}
        y = -math.log(gamma - w1)
        mu = _poly([0.5440, -0.39978, 0.025054, -6.714e-4], n)
        sigma = math.exp(_poly([1.3822, -0.77857, 0.062767, -0.0020322], n))
    else:
        xx = math.log(n)
        y = w1
        mu = _poly([-1.5861, -0.31082, -0.083751, 0.0038915], xx)
        sigma = math.exp(_poly([-0.4803, -0.082676, 0.0030302], xx))
    p = float(norm_sf((y - mu) / sigma)) if math.isfinite(y) else 1.0
    return {"W": w, "p": p, "n": n}


def anderson_darling(x) -> Dict[str, Any]:
    """均值与标准差由样本估计时的 Anderson-Darling 正态性检验。返回 {A2, A2_adj, p, n}。"""
    x = np.sort(clean(x, min_n=8))
    n = x.size
    if x[-1] - x[0] <= 64 * np.finfo(float).eps * max(abs(x[-1]), abs(x[0]), 1e-300):
        raise StatsError("数据全部相同，无法做正态性检验")
    x = x - float(np.median(x))
    s = float(np.std(x, ddof=1))
    if s <= 0:
        raise StatsError("数据全部相同，无法做正态性检验")
    z = (x - x.mean()) / s
    i = np.arange(1, n + 1)
    lcdf = np.log(np.clip(norm_cdf(z), 1e-300, None))
    lsf = np.log(np.clip(norm_sf(z), 1e-300, None))
    a2 = float(-n - np.sum((2 * i - 1) * (lcdf + lsf[::-1])) / n)
    aa = a2 * (1 + 0.75 / n + 2.25 / n ** 2)
    if aa >= 13:   # 近似公式在 A² 很大时会往回升甚至溢出；这里 p 已小于 1e-30
        p = 0.0
    elif aa >= 0.6:
        p = math.exp(1.2937 - 5.709 * aa + 0.0186 * aa ** 2)
    elif aa >= 0.34:
        p = math.exp(0.9177 - 4.279 * aa - 1.38 * aa ** 2)
    elif aa >= 0.2:
        p = 1 - math.exp(-8.318 + 42.796 * aa - 59.938 * aa ** 2)
    else:
        p = 1 - math.exp(-13.436 + 101.14 * aa - 223.73 * aa ** 2)
    return {"A2": a2, "A2_adj": aa, "p": float(min(max(p, 0.0), 1.0)), "n": n}


def probability_plot(x, max_points: int = 2000) -> Dict[str, Any]:
    """正态概率图：横轴为数据，纵轴为中位秩 (i−0.3)/(n+0.4) 对应的标准正态分位数；
    直线是按样本均值、标准差画的正态拟合。点太多时等间隔抽取。"""
    x = np.sort(clean(x, min_n=3))
    n = x.size
    q = norm_ppf((np.arange(1, n + 1) - 0.3) / (n + 0.4))
    idx = np.unique(np.linspace(0, n - 1, min(n, max_points)).round().astype(int))
    mean, sd = float(x.mean()), float(np.std(x, ddof=1))
    return {"x": [r(v) for v in x[idx]], "q": [r(v, 5) for v in q[idx]],
            "line": {"mean": r(mean), "sd": r(sd)}, "n": n}


def describe(x) -> Dict[str, Any]:
    x = clean(x, min_n=1)
    n = x.size
    out = {"n": n, "mean": r(x.mean()), "sd": r(np.std(x, ddof=1)) if n > 1 else None,
           "min": r(x.min()), "q1": r(np.percentile(x, 25)), "median": r(np.median(x)),
           "q3": r(np.percentile(x, 75)), "max": r(x.max())}
    if n > 2:
        m, s = x.mean(), np.std(x, ddof=0)
        if s > 0:
            g1 = float(np.mean((x - m) ** 3) / s ** 3)
            out["skewness"] = r(g1 * math.sqrt(n * (n - 1)) / (n - 2))
            if n > 3:
                g2 = float(np.mean((x - m) ** 4) / s ** 4) - 3
                out["kurtosis"] = r(((n + 1) * g2 + 6) * (n - 1) / ((n - 2) * (n - 3)))
    return out


def normality_report(x) -> Dict[str, Any]:
    """一次给出描述统计、两种检验和概率图数据；样本不满足某个检验的条件时该项给出原因。"""
    x = clean(x, min_n=3)
    out: Dict[str, Any] = {"describe": describe(x), "plot": probability_plot(x)}
    for key, fn in (("shapiro_wilk", shapiro_wilk), ("anderson_darling", anderson_darling)):
        try:
            res = fn(x)
            out[key] = {k: (r(v) if isinstance(v, float) else v) for k, v in res.items()}
        except StatsError as e:
            out[key] = {"error": str(e)}
    return out
