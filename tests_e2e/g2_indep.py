"""g2 组的独立计算（不调软件的函数）：EWMA / CUSUM 的马尔可夫链 ARL、X̄ 图 Lorenzen–Vance 经济设计费用、
神经网络各层参数个数（教科书公式）、Hotelling T² 与 MYT 第一项。

- EWMA：Lucas & Saccucci (1990) 的马尔可夫链，渐近控制限 ±L·sqrt(λ/(2−λ))，z₀ = 0，m 个状态。
- CUSUM：Brook & Evans (1972) 的马尔可夫链（单侧），双侧按 1/ARL = 1/ARL⁺ + 1/ARL⁻ 合成。
- 经济设计：Lorenzen & Vance (1986)，Montgomery《统计质量控制导论》第 10 章的写法。
"""
from __future__ import annotations

import math
from typing import Dict, List

import numpy as np

from g2_stats import norm_cdf


def _ncdf(a: np.ndarray) -> np.ndarray:
    return 0.5 * (1.0 + np.vectorize(math.erf)(a / math.sqrt(2.0)))


def ewma_arl(lam: float, L: float, delta: float = 0.0, m: int = 301) -> float:
    ucl = L * math.sqrt(lam / (2.0 - lam))
    w = 2.0 * ucl / m
    c = -ucl + w * (np.arange(m) + 0.5)                      # 各状态中点
    lo = (-ucl + w * np.arange(m))                           # 各状态下沿
    hi = lo + w
    # P[i, j] = P(z_next ∈ 状态 j | z = c_i)，z_next = (1−λ) c_i + λ x，x ~ N(δ, 1)
    base = (1.0 - lam) * c[:, None]
    P = _ncdf((hi[None, :] - base) / lam - delta) - _ncdf((lo[None, :] - base) / lam - delta)
    arl = np.linalg.solve(np.eye(m) - P, np.ones(m))
    return float(arl[m // 2])


def cusum_arl_one_sided(k: float, h: float, delta: float = 0.0, m: int = 200) -> float:
    """上侧 CUSUM C⁺ = max(0, C + x − k)，报警 C⁺ > h，从 0 出发。状态 0 = 0，其余宽 w = 2h/(2m−1)。"""
    w = 2.0 * h / (2 * m - 1)
    c = np.arange(m) * w                                     # 状态 i 的代表值
    P = np.zeros((m, m))
    for i in range(m):
        # 到状态 0：C + x − k ≤ w/2
        P[i, 0] = norm_cdf(w / 2 - c[i] + k - delta)
        for j in range(1, m):
            P[i, j] = norm_cdf((j + 0.5) * w - c[i] + k - delta) - norm_cdf((j - 0.5) * w - c[i] + k - delta)
    arl = np.linalg.solve(np.eye(m) - P, np.ones(m))
    return float(arl[0])


def cusum_arl_two_sided(k: float, h: float, delta: float = 0.0, m: int = 200) -> float:
    up = cusum_arl_one_sided(k, h, delta, m)
    dn = cusum_arl_one_sided(k, h, -delta, m)
    return 1.0 / (1.0 / up + 1.0 / dn)


def xbar_lv_cost(n: int, h: float, L: float, P: Dict[str, float]) -> Dict[str, float]:
    """X̄ 图 Lorenzen–Vance 每小时期望费用，P 是页面上的 14 个参数（theta, delta, E, T0, T1, T2, C0, C1, Y, W, a, b, gamma1, gamma2）。"""
    th, d = P["theta"], P["delta"]
    alpha = 2.0 * norm_cdf(-L)
    power = norm_cdf(-L + d * math.sqrt(n)) + norm_cdf(-L - d * math.sqrt(n))
    arl0, arl1 = 1.0 / alpha, 1.0 / power
    e = math.exp(-th * h)
    s = e / (1.0 - e)
    tau = (1.0 - (1.0 + th * h) * e) / (th * (1.0 - e))
    g1, g2 = P["gamma1"], P["gamma2"]
    oc = -tau + n * P["E"] + h * arl1 + g1 * P["T1"] + g2 * P["T2"]
    ET = 1.0 / th + (1.0 - g1) * s * P["T0"] / arl0 - tau + n * P["E"] + h * arl1 + P["T1"] + P["T2"]
    EC = P["C0"] / th + P["C1"] * oc + s * P["Y"] / arl0 + P["W"] + (P["a"] + P["b"] * n) / h * (1.0 / th + oc)
    return {"cost": EC / ET, "alpha": alpha, "power": power, "arl0": arl0, "arl1": arl1, "cycle": ET}


def dense_params(i: int, o: int) -> int:
    return i * o + o


def lstm_params(i: int, u: int) -> int:
    return 4 * (u * (i + u) + u)


def conv1d_params(cin: int, filters: int, k: int) -> int:
    return filters * k * cin + filters


def nn_params_template(key: str, p: int = 1) -> int:
    """控制台 5 个模板里 3 个的参数个数（输出层：自编码器还原 window×p，一步预测输出 p）。"""
    if key == "mlp_ae":
        w = 8
        return dense_params(w * p, 16) + dense_params(16, 4) + dense_params(4, 16) + dense_params(16, w * p)
    if key == "lstm_pred":
        return lstm_params(p, 16) + dense_params(16, 16) + dense_params(16, p)
    if key == "cnn_ae":
        w = 12
        return (conv1d_params(p, 8, 3) + conv1d_params(8, 8, 3) + dense_params(w * 8, 6) + dense_params(6, 24)
                + dense_params(24, w * p))
    raise KeyError(key)


def t2_and_myt(X: np.ndarray, phase1: int, row: int, order: List[int]) -> Dict[str, object]:
    """第一阶段均值、样本协方差（n−1）下第 row 行（1 起）的 T²、二次型分解各项、MYT 各项（按 order 的条件项）。"""
    mu = X[:phase1].mean(axis=0)
    S = np.cov(X[:phase1], rowvar=False)
    d = X[row - 1] - mu
    Si = np.linalg.inv(S)
    t2 = float(d @ Si @ d)
    quad = (d * (Si @ d)).tolist()
    myt = []
    prev: List[int] = []
    for j in order:
        if not prev:
            myt.append(float(d[j] ** 2 / S[j, j]))
        else:
            idx = prev
            b = np.linalg.solve(S[np.ix_(idx, idx)], S[idx, j])
            cond_mean = b @ d[idx]
            cond_var = S[j, j] - S[j, idx] @ b
            myt.append(float((d[j] - cond_mean) ** 2 / cond_var))
        prev = prev + [j]
    return {"t2": t2, "quad": quad, "myt": myt}
