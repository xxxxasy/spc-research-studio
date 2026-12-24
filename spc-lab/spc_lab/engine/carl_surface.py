"""大量第一阶段样本上的条件 ARL：先在规则网格上精确求解，再高阶插值。

为什么需要
    估计参数下的控制限要使条件 ARL（CARL）的平均等于目标。CARL 的分布右偏、尾部很重（单值图、m = 50 时标准差约为
    平均的 1.5–7 倍），200–500 份第一阶段样本求出的控制限自身就有 10% 以上的误差：目标 370 时，换一批样本核对常得 400 多。
    要把误差压到 1% 左右需要几万份，而 EWMA、CUSUM 的 CARL 每份都要解一次马尔可夫链方程组，直接算要几分钟。

做法
    y = b·z + a 时，CARL 只取决于 (a, b) 两个数，而且 log CARL 对 r = a/b、v = log b 很光滑。所以：
    1. 在 (r, v) 覆盖全部样本的矩形网格上（每边 30 个点）用原来的马尔可夫链精确求解；
    2. 每份样本的 log CARL 用 6 × 6 点局部拉格朗日插值得到（误差约为网格间距的 6 次方）；
    3. 每次都另取一批样本（对平均影响最大的 60 份 + 随机 60 份）直接解方程组核对；误差大就把网格加密，
       加密后仍不合格（例如有界噪声让曲面有折角）就报错，由调用方改为少一些份数、逐份精确求解。
    噪声对称时 CARL 对 r 是偶函数，只算 r ≥ 0 的一半。
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np

from . import jobctl

NODES = (30, 46)          # 每边网格点数：先用第一个，核对不合格再用第二个
COARSE_NODES = 14         # 求控制限时先用粗网格定初值
STENCIL = 6
TOL_MEAN = 2e-3           # 核对：插值误差对平均的影响不超过 0.2%
TOL_ONE = 0.05            # 核对：随机抽到的单份误差不超过 5%
LOG_CAP = 690.0           # exp 的上限，避免溢出


class SurfaceError(RuntimeError):
    """插值核对不合格：这个设置不适合用网格插值。"""


def _weights(x: np.ndarray, x0: float, step: float, n: int, mirror: bool) -> Tuple[np.ndarray, np.ndarray]:
    """局部拉格朗日插值的起始下标与权重。mirror：x0 = 0 且函数关于 0 对称，负下标按对称取。"""
    k = STENCIL
    t = (x - x0) / step
    i = np.floor(t).astype(np.int64) - (k // 2 - 1)
    i = np.clip(i, -(k // 2 - 1) if mirror else 0, n - k)
    u = t - i
    w = np.ones((x.size, k))
    for j in range(k):
        for l in range(k):
            if l != j:
                w[:, j] *= (u - l) / (j - l)
    return i, w


class Surface:
    """给定 h 的 log CARL 曲面。carl(a, b)：直接求解的函数。"""

    def __init__(self, carl: Callable[[np.ndarray, np.ndarray], np.ndarray], r_rng: Tuple[float, float],
                 v_rng: Tuple[float, float], nodes: int, symmetric: bool):
        self.mirror = bool(symmetric)
        if self.mirror:
            r_rng = (0.0, max(abs(r_rng[0]), abs(r_rng[1])))
        self.n = nodes
        self.r0, self.v0 = r_rng[0], v_rng[0]
        self.dr = max(r_rng[1] - r_rng[0], 1e-9) / (nodes - 1)
        self.dv = max(v_rng[1] - v_rng[0], 1e-9) / (nodes - 1)
        R = np.repeat(self.r0 + self.dr * np.arange(nodes), nodes)
        V = np.tile(self.v0 + self.dv * np.arange(nodes), nodes)
        b = np.exp(V)
        c = carl(R * b, b)
        if not np.all(np.isfinite(c)) or np.any(c <= 0):
            raise SurfaceError("有的网格点条件 ARL 是无穷大")
        self.G = np.log(c).reshape(nodes, nodes)

    def log_carl(self, r: np.ndarray, v: np.ndarray) -> np.ndarray:
        ir, wr = _weights(np.abs(r) if self.mirror else r, self.r0, self.dr, self.n, self.mirror)
        iv, wv = _weights(v, self.v0, self.dv, self.n, False)
        out = np.zeros(r.size)
        flat = self.G.ravel()
        for p in range(STENCIL):
            at = np.abs(ir + p) * self.n + iv
            row = np.zeros(r.size)
            for q in range(STENCIL):
                row += wv[:, q] * flat[at + q]
            out += wr[:, p] * row
        return out


def carl_many(carl: Callable[[np.ndarray, np.ndarray], np.ndarray], a: np.ndarray, b: np.ndarray, symmetric: bool,
              nodes: Optional[int] = None, info: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """每份样本 (a, b) 的条件 ARL。nodes 给出时只用这个粗网格、不核对（求初值用）；否则自动核对并加密。"""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    r, v = a / b, np.log(b)
    rr, vr = (float(r.min()), float(r.max())), (float(v.min()), float(v.max()))
    if nodes is not None:
        return np.exp(np.minimum(Surface(carl, rr, vr, nodes, symmetric).log_carl(r, v), LOG_CAP))
    if a.size <= NODES[0] ** 2:                       # 份数少：直接逐份求解
        return carl(a, b)
    for k in NODES:
        jobctl.check()
        s = np.exp(np.minimum(Surface(carl, rr, vr, k, symmetric).log_carl(r, v), LOG_CAP))
        top = np.argsort(-s)[:60]
        rnd = np.linspace(0, a.size - 1, 60).astype(np.int64)      # 样本本来就是随机的：等距取即随机取
        idx = np.concatenate([top, rnd])
        ex = carl(a[idx], b[idx])
        if not np.all(np.isfinite(ex)):
            raise SurfaceError("有的样本条件 ARL 是无穷大")
        rel = s[idx] / ex - 1.0
        s[idx] = ex
        # 对平均的影响：最大的 60 份直接换成精确值；其余部分用随机 60 份的平均相对误差衡量
        bias = abs(float(np.mean(rel[60:])))
        if info is not None:
            info.update(nodes=k, check_max=float(np.abs(rel).max()), check_bias=bias)
        if bias <= TOL_MEAN and float(np.abs(rel[60:]).max()) <= TOL_ONE and float(np.abs(rel[:60]).max()) <= TOL_ONE:
            return s
    raise SurfaceError(f"网格插值核对不合格（最大误差 {float(np.abs(rel).max()):.1%}）")


def solve_h(stat: Callable[[float, bool], float], goal: float, h0: float, tol: float = 2e-4) -> float:
    """找 h 使 stat(h, coarse) = goal。先用粗网格（coarse=True）求初值，再用核对过的细网格在 log 尺度上割线迭代；
    log 平均 ARL 对 h 近似线性，一般 2–4 次就够。割线走出括号区间时退回二分。"""
    from .calibrate import _solve_h
    h = _solve_h(lambda x: max(stat(x, True), 1e-9), goal, h0, tol=1e-6)[0]
    g = lambda x: math.log(max(stat(x, False), 1e-9)) - math.log(goal)
    lo: Optional[Tuple[float, float]] = None
    hi: Optional[Tuple[float, float]] = None
    x, prev = h, None
    for _ in range(40):
        jobctl.check()
        gx = g(x)
        if abs(gx) <= tol:
            return x
        if gx < 0:
            lo = (x, gx)
        else:
            hi = (x, gx)
        slope = (gx - prev[1]) / (x - prev[0]) if prev is not None and x != prev[0] else 5.0 / max(x, 1e-6)
        prev = (x, gx)
        nx = x - gx / slope if slope > 0 else math.nan
        if lo and hi and not (lo[0] < nx < hi[0]):
            nx = 0.5 * (lo[0] + hi[0])
        elif not math.isfinite(nx) or nx <= 0:
            nx = x * (0.95 if gx > 0 else 1.05)
        if lo and hi and hi[0] - lo[0] < 1e-9:
            return nx
        x = nx
    return x
