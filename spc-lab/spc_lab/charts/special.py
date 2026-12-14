"""只依赖 numpy 和 math 的特殊函数（避免引入 scipy）。"""
from __future__ import annotations

import math

import numpy as np

_LGAMMA = np.vectorize(math.lgamma)


def log_gammaincc(s: float, x: np.ndarray, iters: int = 300) -> np.ndarray:
    """正则化上不完全伽马函数的对数 ln Q(s, x)，s > 0，x ≥ 0（向量化）。

    x < s + 1 用级数求 P = 1 − Q；否则用 Lentz 连分式直接求 Q，后者在尾部不会下溢。
    """
    x = np.asarray(x, dtype=float)
    out = np.zeros_like(x)
    lg = math.lgamma(s)
    pos = x > 0
    xs = np.where(pos, x, 1.0)
    lead = -xs + s * np.log(xs) - lg

    ser = pos & (x < s + 1)
    if ser.any():
        xv = xs[ser]
        term = np.full(xv.shape, 1.0 / s)
        total = term.copy()
        a = s
        for _ in range(iters):
            a += 1.0
            term = term * xv / a
            total += term
            if np.all(term < total * 1e-16):
                break
        p = np.exp(lead[ser]) * total
        out[ser] = np.log1p(-np.minimum(p, 1.0 - 1e-300))

    cf = pos & ~(x < s + 1)
    if cf.any():
        xv = xs[cf]
        tiny = 1e-300
        b = xv + 1.0 - s
        c = np.full(xv.shape, 1.0 / tiny)
        d = 1.0 / b
        h = d.copy()
        for i in range(1, iters + 1):
            an = -i * (i - s)
            b = b + 2.0
            d = an * d + b
            d = np.where(np.abs(d) < tiny, tiny, d)
            c = b + an / c
            c = np.where(np.abs(c) < tiny, tiny, c)
            d = 1.0 / d
            delta = d * c
            h = h * delta
            if np.all(np.abs(delta - 1.0) < 1e-15):
                break
        out[cf] = lead[cf] + np.log(h)
    return out


def chi2_logsf(x: np.ndarray, df: float) -> np.ndarray:
    """卡方分布的对数生存函数 ln P(χ²_df > x)。"""
    return log_gammaincc(df / 2.0, np.asarray(x, dtype=float) / 2.0)
