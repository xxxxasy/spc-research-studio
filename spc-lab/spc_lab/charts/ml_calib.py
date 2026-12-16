"""机器学习控制图的"异常分自助法"控制限：只用在控异常分的经验分布，不再调用模型。

对机器学习控制图，单个观测的异常分 s 是观测的确定函数；在控观测独立同分布时，s 也独立同分布，于是
统计量 z_t = λ s_t + (1 − λ) z_{t−1} 的运行长度分布只取决于 s 的分布。这里用平滑自助法估计这个分布：
从在控异常分 s_1…s_n 中有放回地抽，再加上 N(0, b²) 的扰动，b 取 Silverman (1986) 经验带宽
0.9·min(标准差, 四分位距/1.34)·n^(−1/5)。加扰动后的分布就是异常分的高斯核密度估计，因此
上尾可以略微越过样本最大值，保留样本比目标 ARL₀ 少时也能求出控制限（只是要靠核密度外推，结果会提示）。

- λ = 1（不平滑）：ARL(h) = 1 / P(s > h)，P(s > h) = (1/n) Σ Φ̄((h − s_i)/b)，直接解方程。
- λ < 1：蒙特卡洛。N 条路径同时推进 H = 8·目标 步（被截断的路径概率约 e⁻⁸），只记录每条路径统计量的
  "新高"（上记录值），任何 h 的运行长度 = 第一次超过 h 的记录时刻，于是一次模拟就能对 h 二分。

异常分本身前后相关时（时间窗口模型：相邻窗口重叠），逐点独立抽样会低估 EWMA 的波动、控制限偏低。这时用平稳自助法
（Politis & Romano 1994, JASA 89:1303）：每条路径每步以 1/L 的概率跳到随机位置，否则取下一个异常分，
块长服从均值为 L 的几何分布，保留 L 步以内的相关；L = 1 就是普通（平滑）自助法。

出处：平滑自助法见 Efron & Tibshirani (1993)《An Introduction to the Bootstrap》§16.5 与 Silverman (1986) §6.4；
用核密度估计统计量分布来定机器学习控制图的控制限见 Sukchotrat, Kim & Tsung (2010, IIE Transactions 42:107)
和 Kim, Sukchotrat & Kim (2012) 的自助法控制限。注意：自助法假定在控观测之间独立；有自相关时请先建模取残差。
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

import numpy as np


def _sf(z: np.ndarray) -> np.ndarray:
    """标准正态的上尾概率 Φ̄(z) = erfc(z/√2)/2（逐元素，用 math.erfc 保证尾部精度）。"""
    return 0.5 * np.vectorize(math.erfc, otypes=[float])(np.asarray(z, float) / math.sqrt(2.0))


def silverman_bw(s: np.ndarray) -> float:
    s = np.asarray(s, float)
    n = s.size
    sd = float(np.std(s, ddof=1)) if n > 1 else 0.0
    q1, q3 = np.quantile(s, [0.25, 0.75])
    a = min(sd, float(q3 - q1) / 1.34) if q3 > q1 else sd
    return 0.9 * a * n ** (-0.2) if a > 0 else 0.0


def _check(scores) -> np.ndarray:
    s = np.asarray(scores, float).ravel()
    s = s[np.isfinite(s)]
    if s.size < 10:
        raise ValueError("用来定控制限的在控异常分至少需要 10 个")
    if float(np.max(s) - np.min(s)) <= 0:
        raise ValueError("在控异常分全都相同，无法定控制限")
    return s


def tail_h(scores, target: float, bw: Optional[float] = None) -> float:
    """λ = 1 时 ARL₀ = target 的控制限：解 (1/n)ΣΦ̄((h − s_i)/b) = 1/target（核密度上尾）。"""
    s = _check(scores)
    b = silverman_bw(s) if bw is None else float(bw)
    p = 1.0 / float(target)
    if b <= 0:
        return float(np.quantile(s, 1 - p))
    lo, hi = float(s.min()), float(s.max()) + 12 * b
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if float(np.mean(_sf((mid - s) / b))) > p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-10 * max(1.0, abs(hi)):
            break
    return hi


class Records:
    """每条路径统计量的上记录值（时刻、数值），以及路径数与截断步数。"""

    def __init__(self, path, t, z, n, horizon):
        self.path, self.t, self.z, self.n, self.horizon = path, t, z, n, horizon

    def run_lengths(self, h: float) -> np.ndarray:
        rl = np.full(self.n, self.horizon, dtype=float)
        hit = self.z > h
        np.minimum.at(rl, self.path[hit], self.t[hit])
        return rl

    def arl(self, h: float) -> float:
        return float(self.run_lengths(h).mean())


def ewma_records(scores, lam: float, z0: float, n_paths: int, horizon: int, rng: np.random.Generator,
                 bw: Optional[float] = None, block: float = 1.0) -> Records:
    """平滑（平稳）自助法抽异常分、做 EWMA，记录每条路径的上记录值。block = 平均块长 L（1 = 逐点独立抽）。"""
    s = _check(scores)
    b = silverman_bw(s) if bw is None else float(bw)
    z = np.full(n_paths, float(z0))
    best = np.full(n_paths, -np.inf)
    P, T, Z = [], [], []
    pos = rng.integers(s.size, size=n_paths)
    for t in range(1, horizon + 1):
        if block > 1:
            if t > 1:
                jump = rng.random(n_paths) < 1.0 / block
                pos = np.where(jump, rng.integers(s.size, size=n_paths), (pos + 1) % s.size)
        else:
            pos = rng.integers(s.size, size=n_paths)
        x = s[pos]
        if b > 0:
            x = x + b * rng.standard_normal(n_paths)
        z = lam * x + (1 - lam) * z
        up = z > best
        if up.any():
            idx = np.nonzero(up)[0]
            P.append(idx)
            T.append(np.full(idx.size, t))
            Z.append(z[idx].copy())
            best[idx] = z[idx]
    return Records(np.concatenate(P), np.concatenate(T).astype(float), np.concatenate(Z), n_paths, horizon)


def calibrate_scores(scores, lam: float, z0: float, target: float, n_paths: int = 2000, seed: int = 1,
                     horizon: Optional[int] = None, bw: Optional[float] = None, block: float = 1.0) -> Dict[str, Any]:
    """按目标 ARL₀ 定控制限 h。返回 h、自助法下的 ARL₀ 与标准误、带宽、截断比例和方法说明。"""
    s = _check(scores)
    target = float(target)
    if not 2 <= target <= 1e5:
        raise ValueError("目标 ARL₀ 须在 2 到 100000 之间")
    if not 0 < lam <= 1:
        raise ValueError("平滑系数 λ 须在 (0, 1] 内")
    b = silverman_bw(s) if bw is None else float(bw)
    block = max(1.0, float(block))
    out = {"bw": b, "n_scores": int(s.size), "target": target, "lam": float(lam), "block": block}
    if lam >= 1.0 and block <= 1.0:
        h = tail_h(s, target, b)
        out.update(h=h, arl0=target, mcse=0.0, censored=0.0, method="kde_tail",
                   extrapolated=bool(h > float(s.max())))
        return out
    H = int(horizon or min(max(8 * target, 1000), 60000))
    rec = ewma_records(s, lam, z0, int(n_paths), H, np.random.default_rng(int(seed)), b, block)
    lo, hi = float(z0), float(rec.z.max())
    if rec.arl(hi) < target:
        raise ValueError(f"在 {H} 步内达不到目标 ARL₀ = {target:g}：请降低目标或增加在控样本")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if rec.arl(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-9 * max(1.0, abs(hi)):
            break
    rl = rec.run_lengths(hi)
    out.update(h=hi, arl0=float(rl.mean()), mcse=float(rl.std(ddof=1) / math.sqrt(rl.size)),
               censored=float(np.mean(rl >= H)), method="stationary_bootstrap" if block > 1 else "smoothed_bootstrap", n_paths=int(n_paths), horizon=H,
               extrapolated=False)
    return out


def quick_h_hi(scores, lam: float, z0: float, target: float = 500.0, seed: int = 0) -> float:
    """给蒙特卡洛校准用的初始上界：在训练集异常分上快速自助，取 ARL₀ ≈ target 的 h（失败时返回 None）。"""
    try:
        if lam >= 1.0:
            return tail_h(scores, target)
        return calibrate_scores(scores, lam, z0, target, n_paths=300, seed=seed, horizon=int(4 * target))["h"]
    except ValueError:
        return None
