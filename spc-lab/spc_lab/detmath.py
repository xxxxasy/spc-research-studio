"""训练神经网络时用的、与计算机无关的基本运算（只用 numpy 的逐元素加减乘除和固定顺序的求和）。

为什么需要：numpy 的矩阵乘交给系统的线性代数库（Linux、Windows 上是 OpenBLAS，苹果电脑上是 Accelerate），
tanh、exp 也随处理器选不同的实现，同样的输入在不同计算机上末位可能差一点。多数统计量对这种差别不敏感，
但用 Adam 训练很多轮的网络（尤其是全批训练的自编码器）会把末位差别一轮轮放大，最后控制限、报警位置都可能不同。
训练时改用这里的运算，同样的数据、同样的种子在各种计算机上得到同样的网络；数学上和原来的运算完全相同，
不改变方法本身，只是舍入的顺序固定下来。打分（蒙特卡洛校准里给成千上万条路径打分）仍用快速的矩阵乘，
那里的末位差别不会被放大。
"""
from __future__ import annotations

import numpy as np

_LN2_HI = 6.93147180369123816490e-01   # ln 2 的高位（末尾若干位为 0，k·_LN2_HI 没有舍入误差）
_LN2_LO = 1.90821492927058770002e-10   # ln 2 − _LN2_HI
_INV_LN2 = 1.44269504088896338700e+00
_EXP_COEF = [1.0 / np.prod(np.arange(1, k + 1, dtype=float)) for k in range(14)]       # 1/k!，k = 0…13
_EM1_COEF = [1.0 / np.prod(np.arange(1, k + 1, dtype=float)) for k in range(1, 20)]    # 1/k!，k = 1…19


def _pairwise_sum0(P: np.ndarray) -> np.ndarray:
    """沿第 0 轴两两相加（第 0 与 1 项、2 与 3 项……，再对结果重复），每一步都是逐元素加法，顺序由这里写死，
    不取决于 numpy 内部怎样安排求和循环。"""
    while P.shape[0] > 1:
        if P.shape[0] % 2:
            head = P[:-1:2] + P[1::2]
            P = np.concatenate([head, P[-1:]], axis=0)
        else:
            P = P[0::2] + P[1::2]
    return P[0]


def mean_std0(X: np.ndarray):
    """按列的均值和样本标准差（ddof = 1），求和用上面的固定两两相加顺序，不取决于 numpy 版本怎样安排求和。"""
    X = np.asarray(X, dtype=float)
    n = X.shape[0]
    mu = _pairwise_sum0(X) / n
    D = X - mu
    return mu, np.sqrt(_pairwise_sum0(D * D) / (n - 1))


def mm_tn(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """aᵀ·b（a 为 r×k₁，b 为 r×k₂），按固定的两两相加顺序求和，不经过线性代数库。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if a.shape[0] == 0:
        return np.zeros((a.shape[1], b.shape[1]))
    return _pairwise_sum0(a[:, :, None] * b[:, None, :])


def mm(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """a @ b（a 为 …×k，b 为 k×m），求和顺序固定。"""
    a = np.asarray(a, dtype=float)
    k = a.shape[-1]
    out = mm_tn(a.reshape(-1, k).T, b)
    return out.reshape(a.shape[:-1] + (out.shape[1],))


def _exp_reduced(y: np.ndarray) -> np.ndarray:
    """exp(y)，y ≥ 0 且不太大：y = k·ln2 + r，|r| ≤ ln2/2，exp(r) 用 13 阶泰勒多项式，再乘 2^k（精确）。"""
    k = np.rint(y * _INV_LN2)
    r = (y - k * _LN2_HI) - k * _LN2_LO
    p = np.full_like(r, _EXP_COEF[-1])
    for c in reversed(_EXP_COEF[:-1]):
        p = p * r + c
    return np.ldexp(p, k.astype(np.int64))


def _expm1_pos(y: np.ndarray) -> np.ndarray:
    """exp(y) − 1，0 ≤ y ≤ 40；y ≤ 1 时用泰勒多项式（避免相减损失精度），否则 exp(y) − 1。"""
    small = y <= 1.0
    ys = np.where(small, y, 0.0)
    p = np.full_like(ys, _EM1_COEF[-1])
    for c in reversed(_EM1_COEF[:-1]):
        p = p * ys + c
    p = p * ys
    big = _exp_reduced(np.where(small, 0.0, y)) - 1.0
    return np.where(small, p, big)


def exp(x: np.ndarray) -> np.ndarray:
    """exp(x)，任意 x（−∞ → 0）。"""
    x = np.asarray(x, dtype=float)
    y = _exp_reduced(np.clip(np.where(np.isfinite(x), x, 0.0), -745.0, 709.0))
    y = np.where(x < -745.0, 0.0, y)
    return np.where(x == np.inf, np.inf, y)


def powi(b: float, n: int) -> float:
    """b 的 n 次方（n 为非负整数），用平方-乘法算，不经过数学库的幂函数。"""
    out, base, n = 1.0, float(b), int(n)
    while n:
        if n & 1:
            out *= base
        base *= base
        n >>= 1
    return out


def tanh(x: np.ndarray) -> np.ndarray:
    """tanh(x) = t / (t + 2)，t = exp(2|x|) − 1；|x| > 20 时为 ±1（误差小于 1e-17）。"""
    x = np.asarray(x, dtype=float)
    ax = np.minimum(np.abs(x), 20.0)
    t = _expm1_pos(2.0 * ax)
    y = t / (t + 2.0)
    y = np.where(np.abs(x) > 20.0, 1.0, y)
    return np.where(x < 0, -y, y)


def sigmoid(x: np.ndarray) -> np.ndarray:
    return 0.5 * (1.0 + tanh(0.5 * np.asarray(x, dtype=float)))


def round_inputs(Z: np.ndarray, decimals: int = 9) -> np.ndarray:
    """标准化数据四舍五入到 1e-9（单位是训练集标准差）：不同计算机算标准化、模拟相关数据时末位的差别被抹掉，
    取值相同的观测也保持相同。1e-9 个标准差远小于任何有意义的差别，不影响统计结果。"""
    return np.round(np.asarray(Z, dtype=float), decimals) + 0.0     # + 0.0 把 −0 变成 0
