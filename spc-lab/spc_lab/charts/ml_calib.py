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
    """标准正态的上尾概率 Φ̄(z) = erfc(z/√2)/2（向量化 erfc，各处相对误差 < 1.2e-7，尾部也保持相对精度）。"""
    from ..engine.estimated import norm_sf
    return norm_sf(np.asarray(z, float))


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


def arl0_spread(scores, lam: float, z0: float, h: float, target: float, n_boot: int = 0, seed: int = 1,
                block: float = 1.0, n_paths: int = 300) -> Dict[str, Any]:
    """外层自助：标称 ARL₀ 的不确定性。

    控制限 h 是在一份有限的保留样本上求出的，真实的在控 ARL₀（固定 h，按真实在控分布算）因样本而异，
    常见第一阶段样本量下可以差好几倍（复核：kNN、第一阶段 500 行、保留 30%、目标 370 时，
    真实 ARL₀ 的中位数 584，范围 43–2532）。这里把保留样本有放回重抽 n_boot 次，每次用重抽样本的
    核密度（λ = 1，闭式）或自助路径（λ < 1，n_paths 条）算出同一个 h 下的 ARL₀，报告它的分位数。

    注意：重抽只能看到样本里已有的尾部，抽不到样本外更远的右尾，所以这个区间仍可能偏窄、偏乐观
    （复核：kNN λ = 0.2 时 4 份模型的真实 ARL₀ 全部低于 370）。它是不确定性的下限，不是保证。"""
    s = _check(scores)
    rng = np.random.default_rng(int(seed))
    lam = float(lam)
    if n_boot <= 0:
        n_boot = 200 if lam >= 1.0 and block <= 1.0 else 20
    H = int(min(max(8 * target, 1000), 30000))
    vals = np.empty(n_boot)
    for i in range(n_boot):
        if block > 1:                       # 平稳自助：按块重抽，保留相邻异常分的相关
            L = float(block)
            idx = np.empty(s.size, dtype=int)
            pos = int(rng.integers(s.size))
            for t in range(s.size):
                if t and rng.random() < 1.0 / L:
                    pos = int(rng.integers(s.size))
                idx[t] = pos
                pos = (pos + 1) % s.size
            sb = s[idx]
        else:
            sb = s[rng.integers(s.size, size=s.size)]
        if float(np.max(sb) - np.min(sb)) <= 0:
            vals[i] = np.nan
            continue
        b = silverman_bw(sb)
        if lam >= 1.0 and block <= 1.0:
            pe = float(np.mean(_sf((h - sb) / b))) if b > 0 else float(np.mean(sb > h))
            # 重抽样本恰好没抽到最大的几个异常分时，h 落在核密度高斯尾的很远处，1/pe 可以大到 10¹⁷，
            # 这只是核函数外推的数值，不是能信的 ARL₀；和 λ < 1 的路径一样截在 H 步（报告为“≥ H”）
            vals[i] = min(1.0 / pe, float(H)) if pe > 0 else float(H)
        else:
            rec = ewma_records(sb, lam, z0, int(n_paths), H, rng, b, block)
            vals[i] = rec.arl(h)                       # 截断在 H 步：是下界
    v = vals[np.isfinite(vals) | np.isinf(vals)]
    v = v[~np.isnan(v)]
    if not v.size:
        return {}
    q = np.quantile(v, [0.1, 0.5, 0.9])
    return {"n_boot": int(v.size), "q10": float(q[0]), "q50": float(q[1]), "q90": float(q[2]),
            "frac_below_half": float(np.mean(v < 0.5 * target)), "frac_below_target": float(np.mean(v < target)),
            "censored_at": H,
            "method": "外层自助（重抽保留样本，同一个 h 下重算 ARL₀）"}


def score_sup_probe(chart, n_dir: int = 64, seed: int = 0) -> Optional[float]:
    """远离数据处的异常分（近似上确界）。有上界的异常分（孤立森林的 s ∈ (0, 1)）在离数据很远时取到最大值；
    控制限 h 高于它时，这张图对任何观测都不会报警。只对逐点打分的模型做（时间窗口模型返回 None）。"""
    if int(getattr(chart, "win", 1) or 1) > 1:
        return None
    p = int(getattr(chart, "p", 1) or 1)
    rng = np.random.default_rng(seed)
    D = np.vstack([np.eye(p), -np.eye(p), rng.standard_normal((n_dir, p))])
    D /= np.linalg.norm(D, axis=1, keepdims=True)
    try:
        U = np.vstack([r * D for r in (8.0, 30.0, 200.0)])
        s = chart.score_std(chart.encode(U))
    except Exception:  # noqa: BLE001 — 只是附带的检查
        return None
    s = s[np.isfinite(s)]
    return float(np.max(s)) if s.size else None
