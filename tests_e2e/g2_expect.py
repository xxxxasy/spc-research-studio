"""质量控制图的期望值：只用 numpy 和 g2_stats，按教科书公式独立计算（全部数据当第一阶段，控制限取最后一个点的值）。

出处：Montgomery《统计质量控制导论》（第 6、7、9、11 章，附表 VI 的常数）；Laney (2002) P′/U′ 图；
Benneyan (2001) G 图；Minitab 的 T 图（Weibull / 指数概率限）；Alt (1985) 广义方差图；
Chakraborti 等的符号 / 符号秩图（精确分布）；游程检验的期望游程数和方差（Swed & Eisenhart；Wallis & Moore）。
"""
from __future__ import annotations

import math
from typing import Dict, List

import numpy as np

from g2_stats import TABLE, c4, chi2_ppf, d2, f_ppf, norm_cdf, weibull_mle

A3 = 0.00135   # 双侧 α = 0.0027 的一侧


def _sig_mr(x):
    return np.abs(np.diff(x)).mean() / 1.128


def imr(x):
    mr = np.abs(np.diff(x)).mean()
    s = mr / 1.128
    return [dict(CL=x.mean(), UCL=x.mean() + 3 * s, LCL=x.mean() - 3 * s), dict(CL=mr, UCL=3.267 * mr, LCL=0.0)]


def mr_only(x):
    return imr(x)[1:]


def xbar_r(g):
    xb, rb = g.mean(), (g.max(1) - g.min(1)).mean()
    n = g.shape[1]
    _, _, _, A2, _, D3, D4, _, _ = TABLE[n]
    return [dict(CL=xb, UCL=xb + A2 * rb, LCL=xb - A2 * rb), dict(CL=rb, UCL=D4 * rb, LCL=D3 * rb)]


def xbar_s(g):
    xb, sb = g.mean(), g.std(axis=1, ddof=1).mean()
    n = g.shape[1]
    _, _, _, _, A3_, _, _, B3, B4 = TABLE[n]
    return [dict(CL=xb, UCL=xb + A3_ * sb, LCL=xb - A3_ * sb), dict(CL=sb, UCL=B4 * sb, LCL=B3 * sb)]


def imr_r(g, within="r"):
    m = g.mean(1)
    mr = np.abs(np.diff(m)).mean()
    out = [dict(CL=m.mean(), UCL=m.mean() + 2.66 * mr, LCL=m.mean() - 2.66 * mr), dict(CL=mr, UCL=3.267 * mr, LCL=0.0)]
    out.append(xbar_r(g)[1] if within == "r" else xbar_s(g)[1])
    return out


def ewma(x, lam, L):
    s, n = _sig_mr(x), len(x)
    w = L * s * math.sqrt(lam / (2 - lam) * (1 - (1 - lam) ** (2 * n)))
    return [dict(CL=x.mean(), UCL=x.mean() + w, LCL=x.mean() - w)]


def cusum(x, k, h):
    s = _sig_mr(x)
    return [dict(CL=0.0, UCL=h * s, LCL=-h * s)]


def ma(x, w):
    s = _sig_mr(x)
    return [dict(CL=x.mean(), UCL=x.mean() + 3 * s / math.sqrt(w), LCL=x.mean() - 3 * s / math.sqrt(w))]


def p_chart(d, n):
    pb = d.sum() / n.sum()
    s = math.sqrt(pb * (1 - pb) / n[-1])
    return [dict(CL=pb, UCL=pb + 3 * s, LCL=max(0.0, pb - 3 * s))]


def np_chart(d, n):
    pb = d.mean() / n
    s = math.sqrt(n * pb * (1 - pb))
    return [dict(CL=n * pb, UCL=n * pb + 3 * s, LCL=max(0.0, n * pb - 3 * s))]


def u_chart(c, u):
    ub = c.sum() / u.sum()
    s = math.sqrt(ub / u[-1])
    return [dict(CL=ub, UCL=ub + 3 * s, LCL=max(0.0, ub - 3 * s))]


def c_chart(c):
    cb = c.mean()
    return [dict(CL=cb, UCL=cb + 3 * math.sqrt(cb), LCL=max(0.0, cb - 3 * math.sqrt(cb)))]


def laney_p(d, n):
    pb = d.sum() / n.sum()
    sp = np.sqrt(pb * (1 - pb) / n)
    z = (d / n - pb) / sp
    sz = np.abs(np.diff(z)).mean() / 1.128
    return [dict(CL=pb, UCL=pb + 3 * sp[-1] * sz, LCL=max(0.0, pb - 3 * sp[-1] * sz))], sz


def laney_u(c, u):
    ub = c.sum() / u.sum()
    su = np.sqrt(ub / u)
    z = (c / u - ub) / su
    sz = np.abs(np.diff(z)).mean() / 1.128
    return [dict(CL=ub, UCL=ub + 3 * su[-1] * sz, LCL=max(0.0, ub - 3 * su[-1] * sz))], sz


def g_prob(g):
    p = 1 / (g.mean() + 1)
    q = lambda a: math.log(1 - a) / math.log(1 - p) - 1
    return [dict(CL=q(0.5), UCL=q(1 - A3), LCL=max(0.0, q(A3)))], p


def g_benneyan(g):
    gb = g.mean()
    s = math.sqrt(gb * (gb + 1))
    return [dict(CL=gb, UCL=gb + 3 * s, LCL=max(0.0, gb - 3 * s))]


def t_exp(t):
    th = t.mean()
    return [dict(CL=th * math.log(2), UCL=-th * math.log(A3), LCL=-th * math.log(1 - A3))]


def t_weibull(t):
    k, s = weibull_mle(t)
    q = lambda a: s * (-math.log(1 - a)) ** (1 / k)
    return [dict(CL=q(0.5), UCL=q(1 - A3), LCL=q(A3))], (k, s)


def t_transform(t):
    return imr(t ** (1 / 3.6))


def t2_gv(X, n):
    """Hotelling T²（第一阶段，F 分布限）与广义方差 |S| 图。返回 (T² 值, UCL₁, UCL₂, GV 两种无偏口径的 CL/UCL)。"""
    m, p = X.shape[0] // n, X.shape[1]
    G = X.reshape(m, n, p)
    xb = G.mean(1)
    xbb = xb.mean(0)
    covs = [np.cov(G[j].T, ddof=1) for j in range(m)]
    S = np.mean(covs, axis=0)
    Si = np.linalg.inv(S)
    t2 = np.array([n * (xb[j] - xbb) @ Si @ (xb[j] - xbb) for j in range(m)])
    dfd = m * n - m - p + 1
    F = f_ppf(1 - 0.0027, p, dfd)
    ucl1 = p * (m - 1) * (n - 1) / dfd * F
    ucl2 = p * (m + 1) * (n - 1) / dfd * F
    pr = lambda f: float(np.prod([f(i) for i in range(1, p + 1)]))
    b1 = pr(lambda i: n - i) / (n - 1) ** p
    b2 = pr(lambda i: n - i) * (pr(lambda j: n - j + 2) - pr(lambda j: n - j)) / (n - 1) ** (2 * p)
    dets = np.array([np.linalg.det(c) for c in covs])
    # 口径 A（Alt 1985、Montgomery 11.4 节）：|Σ| 用 mean|Sᵢ| / b₁ 估计，CL = mean|Sᵢ|
    a_sig = dets.mean() / b1
    gvA = dict(CL=b1 * a_sig, UCL=a_sig * (b1 + 3 * math.sqrt(b2)), LCL=max(0.0, a_sig * (b1 - 3 * math.sqrt(b2))))
    # 口径 B：|Σ| 用合并协方差阵的行列式估计，CL = b₁·|S_pooled|（|Sᵢ| 的期望）
    b_sig = float(np.linalg.det(S))
    gvB = dict(CL=b1 * b_sig, UCL=b_sig * (b1 + 3 * math.sqrt(b2)), LCL=max(0.0, b_sig * (b1 - 3 * math.sqrt(b2))))
    return t2, ucl1, ucl2, gvA, gvB, dets, b1, b2, b_sig


def sign_limit(n: int, alpha: float):
    """符号统计量 SN = Σ sign(x − θ₀)（n 个值，无零差）：取最小的 c 使 P(|SN| ≥ c) ≤ α；取不到时用最大值 n。返回 (c, 实际 α)。"""
    from math import comb
    pmf = {2 * k - n: comb(n, k) / 2 ** n for k in range(n + 1)}
    for c in range(0, n + 1):
        a = sum(v for s, v in pmf.items() if abs(s) >= c)
        if a <= alpha:
            return c, a
    return n, sum(v for s, v in pmf.items() if abs(s) >= n)


def runs_test(x):
    med = np.median(x)
    keep = x != med
    a = x[keep] > med
    runs = 1 + int(np.sum(a[1:] != a[:-1]))
    m1, m2 = int(a.sum()), int((~a).sum())
    N = m1 + m2
    e = 1 + 2 * m1 * m2 / N
    v = 2 * m1 * m2 * (2 * m1 * m2 - N) / (N * N * (N - 1))
    z = (runs - e) / math.sqrt(v)
    d = np.sign(np.diff(x))
    d = d[d != 0]
    ud = 1 + int(np.sum(d[1:] != d[:-1]))
    n = len(x)
    eu = (2 * n - 1) / 3
    vu = (16 * n - 29) / 90
    zu = (ud - eu) / math.sqrt(vu)
    return dict(runs=runs, exp=e, p_cluster=norm_cdf(z), p_mix=1 - norm_cdf(z), ud=ud, exp_ud=eu,
                p_trend=norm_cdf(zu), p_osc=1 - norm_cdf(zu), median=float(np.median(x)))


def pareto(cats: List[str], other_after: float = 0.95):
    from collections import Counter
    c = Counter(v for v in cats if v.strip())
    items = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
    tot = sum(c.values())
    out, cum = [], 0
    for i, (k, v) in enumerate(items):
        if other_after < 1 and cum / tot >= other_after:
            rest = sum(vv for _, vv in items[i:])
            out.append(("其他", rest, 100 * rest / tot, 100.0))
            break
        cum += v
        out.append((k, v, 100 * v / tot, 100 * cum / tot))
    return out, tot, sum(1 for v in cats if not v.strip())
