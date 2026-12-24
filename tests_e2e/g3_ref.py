"""g3 组用例的独立参考计算：教科书公式（numpy），分布函数优先用 scipy（GitHub 上的运行环境装了），
没有 scipy 时用这里自己写的不完全 Beta / Gamma 函数（Numerical Recipes 的连分式与级数），都不调用软件的函数。"""
from __future__ import annotations

import math
from typing import Dict, List, Sequence

import numpy as np

try:   # pragma: no cover - 取决于运行环境
    from scipy import stats as _st
except Exception:   # noqa: BLE001
    _st = None


# ---------------------------------------------------------------------------- 分布函数
def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3e-16, 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > FPMIN else FPMIN)
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > FPMIN else FPMIN)
        c = 1 + aa / c; c = c if abs(c) > FPMIN else FPMIN
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > FPMIN else FPMIN)
        c = 1 + aa / c; c = c if abs(c) > FPMIN else FPMIN
        de = d * c
        h *= de
        if abs(de - 1) < EPS:
            break
    return h


def betai(a, b, x):
    """正则化不完全 Beta 函数 I_x(a, b)。"""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def gammainc_p(a, x):
    """正则化下不完全 Gamma 函数 P(a, x)。"""
    if x <= 0:
        return 0.0
    if x < a + 1:
        s = t = 1.0 / a
        ap = a
        for _ in range(1000):
            ap += 1
            t *= x / ap
            s += t
            if abs(t) < abs(s) * 1e-16:
                break
        return s * math.exp(-x + a * math.log(x) - math.lgamma(a))
    # 连分式
    b = x + 1 - a
    c, d = 1e300, 1 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b; d = 1 / (d if abs(d) > 1e-300 else 1e-300)
        c = b + an / c; c = c if abs(c) > 1e-300 else 1e-300
        de = d * c
        h *= de
        if abs(de - 1) < 1e-16:
            break
    return 1 - math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2))


def norm_cdf(z):
    return 0.5 * math.erfc(-z / math.sqrt(2))


def norm_ppf(p):
    if _st is not None:
        return float(_st.norm.ppf(p))
    lo, hi = -40.0, 40.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if norm_cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def t_sf(t, df):
    """P(T > t)。"""
    if _st is not None:
        return float(_st.t.sf(t, df))
    x = df / (df + t * t)
    tail = 0.5 * betai(df / 2, 0.5, x)
    return tail if t > 0 else 1 - tail


def t_ppf(p, df):
    if _st is not None:
        return float(_st.t.ppf(p, df))
    lo, hi = -1e3, 1e3
    for _ in range(300):
        mid = (lo + hi) / 2
        if 1 - t_sf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def f_sf(f, d1, d2):
    if _st is not None:
        return float(_st.f.sf(f, d1, d2))
    if f <= 0:
        return 1.0
    return betai(d2 / 2, d1 / 2, d2 / (d2 + d1 * f))


def f_ppf(p, d1, d2):
    if _st is not None:
        return float(_st.f.ppf(p, d1, d2))
    lo, hi = 0.0, 1e6
    for _ in range(400):
        mid = (lo + hi) / 2
        if 1 - f_sf(mid, d1, d2) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def chi2_sf(x, df):
    if _st is not None:
        return float(_st.chi2.sf(x, df))
    return 1 - gammainc_p(df / 2, x / 2)


def chi2_ppf(p, df):
    if _st is not None:
        return float(_st.chi2.ppf(p, df))
    lo, hi = 0.0, 1e5
    for _ in range(400):
        mid = (lo + hi) / 2
        if 1 - chi2_sf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def beta_ppf(p, a, b):
    if _st is not None:
        return float(_st.beta.ppf(p, a, b))
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if betai(a, b, mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def binom_two_sided_p(k, n, p0):
    """精确二项检验的双侧 p 值（把概率不超过观测值概率的结果都加起来，Minitab / R binom.test 的口径）。"""
    pmf = [math.comb(n, i) * p0 ** i * (1 - p0) ** (n - i) for i in range(n + 1)]
    obs = pmf[k]
    return min(1.0, sum(v for v in pmf if v <= obs * (1 + 1e-7)))


# ---------------------------------------------------------------------------- 假设检验（教科书公式）
def t_one(x, mu0):
    x = np.asarray(x, float); n = len(x)
    t = (x.mean() - mu0) / (x.std(ddof=1) / math.sqrt(n))
    return {"t": t, "df": n - 1, "p": 2 * t_sf(abs(t), n - 1), "mean": x.mean()}


def welch(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    v1, v2, n1, n2 = x.var(ddof=1), y.var(ddof=1), len(x), len(y)
    se = math.sqrt(v1 / n1 + v2 / n2)
    t = (x.mean() - y.mean()) / se
    df = (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    return {"t": t, "df": df, "p": 2 * t_sf(abs(t), df)}


def pooled_t(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    n1, n2 = len(x), len(y)
    sp = math.sqrt(((n1 - 1) * x.var(ddof=1) + (n2 - 1) * y.var(ddof=1)) / (n1 + n2 - 2))
    t = (x.mean() - y.mean()) / (sp * math.sqrt(1 / n1 + 1 / n2))
    return {"t": t, "df": n1 + n2 - 2, "p": 2 * t_sf(abs(t), n1 + n2 - 2)}


def anova_oneway(groups: Sequence[Sequence[float]]):
    g = [np.asarray(v, float) for v in groups]
    allv = np.concatenate(g); k, N = len(g), len(allv)
    gm = allv.mean()
    ssb = sum(len(v) * (v.mean() - gm) ** 2 for v in g)
    ssw = sum(((v - v.mean()) ** 2).sum() for v in g)
    F = (ssb / (k - 1)) / (ssw / (N - k))
    return {"F": F, "df": (k - 1, N - k), "p": f_sf(F, k - 1, N - k), "r2": ssb / (ssb + ssw)}


def welch_anova(groups):
    g = [np.asarray(v, float) for v in groups]
    k = len(g)
    n = np.array([len(v) for v in g]); m = np.array([v.mean() for v in g]); s2 = np.array([v.var(ddof=1) for v in g])
    w = n / s2; W = w.sum(); mw = (w * m).sum() / W
    A = (w * (m - mw) ** 2).sum() / (k - 1)
    lam = ((1 - w / W) ** 2 / (n - 1)).sum()
    B = 1 + 2 * (k - 2) / (k ** 2 - 1) * lam
    F = A / B
    df2 = (k ** 2 - 1) / (3 * lam)
    return {"F": F, "df": (k - 1, df2), "p": f_sf(F, k - 1, df2)}


def levene_bf(groups):
    """Brown–Forsythe（以中位数为中心的 Levene）。"""
    z = [np.abs(np.asarray(v, float) - np.median(v)) for v in groups]
    return anova_oneway(z)


def var_one(x, sigma0):
    x = np.asarray(x, float); n = len(x)
    c = (n - 1) * x.var(ddof=1) / sigma0 ** 2
    p_up = chi2_sf(c, n - 1)
    return {"chi2": c, "df": n - 1, "p": 2 * min(p_up, 1 - p_up)}


def var_two(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    F = x.var(ddof=1) / y.var(ddof=1)
    d1, d2 = len(x) - 1, len(y) - 1
    p_up = f_sf(F, d1, d2)
    return {"F": F, "df": (d1, d2), "p": 2 * min(p_up, 1 - p_up)}


def sign_test(x, m0):
    x = np.asarray(x, float)
    a, b = int((x > m0).sum()), int((x < m0).sum())
    n = a + b
    k = min(a, b)
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)
    return {"above": a, "below": b, "n": n, "p": p}


def wilcoxon_signed(x, m0):
    """正态近似（带平局校正、不带连续性校正）的 Wilcoxon 符号秩检验：返回 W+、n 和 p。"""
    d = np.asarray(x, float) - m0
    d = d[d != 0]
    n = len(d)
    r = _rank(np.abs(d))
    wp = r[d > 0].sum()
    mu = n * (n + 1) / 4
    _, cnt = np.unique(np.abs(d), return_counts=True)
    var = n * (n + 1) * (2 * n + 1) / 24 - (cnt ** 3 - cnt).sum() / 48
    z = (wp - mu) / math.sqrt(var)
    return {"W": wp, "n": n, "z": z, "p_normal": 2 * norm_sf(abs(z))}


def _rank(a):
    a = np.asarray(a, float)
    order = np.argsort(a, kind="mergesort")
    r = np.empty(len(a))
    i = 0
    while i < len(a):
        j = i
        while j + 1 < len(a) and a[order[j + 1]] == a[order[i]]:
            j += 1
        r[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return r


def mann_whitney(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    n1, n2 = len(x), len(y)
    r = _rank(np.concatenate([x, y]))
    U1 = r[:n1].sum() - n1 * (n1 + 1) / 2
    mu = n1 * n2 / 2
    _, cnt = np.unique(np.concatenate([x, y]), return_counts=True)
    N = n1 + n2
    var = n1 * n2 / 12 * ((N + 1) - (cnt ** 3 - cnt).sum() / (N * (N - 1)))
    z = (U1 - mu) / math.sqrt(var)
    return {"U": U1, "U_min": min(U1, n1 * n2 - U1), "z": z, "p_normal": 2 * norm_sf(abs(z))}


def shapiro(x):
    if _st is None:
        return None
    w, p = _st.shapiro(np.asarray(x, float))
    return {"W": float(w), "p": float(p)}


# ---------------------------------------------------------------------------- 过程能力（Montgomery 第 8 章）
D2 = {2: 1.128, 3: 1.693, 4: 2.059, 5: 2.326, 6: 2.534, 7: 2.704, 8: 2.847, 9: 2.970, 10: 3.078}


def c4(n):
    return math.sqrt(2 / (n - 1)) * math.exp(math.lgamma(n / 2) - math.lgamma((n - 1) / 2))


def capability_individuals(x, lsl, usl):
    """单值数据：组内 σ = MR̄ / d₂（d₂ = 1.128），整体 σ = S（Minitab 的整体 σ 不除 c₄）。"""
    x = np.asarray(x, float)
    mr = np.abs(np.diff(x)).mean()
    sw = mr / 1.128
    so = x.std(ddof=1)
    m = x.mean()
    return {"sd_within": sw, "sd_overall": so, "Cp": (usl - lsl) / (6 * sw), "Cpk": min(usl - m, m - lsl) / (3 * sw),
            "Pp": (usl - lsl) / (6 * so), "Ppk": min(usl - m, m - lsl) / (3 * so), "mean": m}


def tolerance_k_howe(n, p, conf):
    """双侧正态容差区间 k 因子的 Howe（1969）近似。"""
    z = norm_ppf((1 + p) / 2)
    chi = chi2_ppf(1 - conf, n - 1)
    return z * math.sqrt((n - 1) * (1 + 1 / n) / chi)


def tolerance_k_one_sided(n, p, conf):
    """单侧正态容差限的 k：非中心 t 分布分位数 / √n（需要 scipy）。"""
    if _st is None:
        return None
    zp = norm_ppf(p)
    return float(_st.nct.ppf(conf, n - 1, zp * math.sqrt(n)) / math.sqrt(n))


def tolerance_k_exact(n, p, conf):
    """双侧正态容差区间的精确 k（Odeh–Owen / Wald–Wolfowitz 积分方程的数值解，需要 scipy）。"""
    if _st is None:
        return None
    from scipy import integrate, optimize
    df = n - 1

    def cover(k):
        def f(z):
            # r 满足 Φ(z/√n + r) − Φ(z/√n − r) = p
            a = z / math.sqrt(n)
            r = optimize.brentq(lambda r: _st.norm.cdf(a + r) - _st.norm.cdf(a - r) - p, 1e-9, 50)
            return _st.chi2.sf(df * r * r / (k * k), df) * _st.norm.pdf(z)
        return integrate.quad(f, -12, 12, limit=200)[0]
    return optimize.brentq(lambda k: cover(k) - conf, 0.5, 20)


# ---------------------------------------------------------------------------- 多元
def hotelling_phase2(Xref, Xnew):
    """前 m 行估计 μ、S；第二阶段 T² 与 UCL = p(m+1)(m−1)/(m(m−p)) · F_{1−α}(p, m−p)（Montgomery 11.3）。"""
    m, p = Xref.shape
    mu = Xref.mean(0); S = np.cov(Xref, rowvar=False)
    Si = np.linalg.inv(S)
    d = Xnew - mu
    t2 = np.einsum("ij,jk,ik->i", d, Si, d)
    return t2, mu, S


def t2_ucl_phase2(p, m, alpha):
    return p * (m + 1) * (m - 1) / (m * (m - p)) * f_ppf(1 - alpha, p, m - p)


def t2_ucl_phase1(p, m, alpha):
    return (m - 1) ** 2 / m * beta_ppf(1 - alpha, p / 2, (m - p - 1) / 2)


# ---------------------------------------------------------------------------- 量具 R&R（AIAG MSA 第 4 版，ANOVA 法）
def gage_anova(y: np.ndarray, alpha_int: float = 0.25):
    """y[零件, 操作员, 重复]。返回各均方、方差分量；交互作用 p > alpha_int 时并入重复性（AIAG / Minitab 默认 0.25）。"""
    a, b, r = y.shape
    gm = y.mean()
    pm, om, cm = y.mean((1, 2)), y.mean((0, 2)), y.mean(2)
    ssp = b * r * ((pm - gm) ** 2).sum()
    sso = a * r * ((om - gm) ** 2).sum()
    ssi = r * ((cm - pm[:, None] - om[None, :] + gm) ** 2).sum()
    sse = ((y - cm[:, :, None]) ** 2).sum()
    dfp, dfo, dfi, dfe = a - 1, b - 1, (a - 1) * (b - 1), a * b * (r - 1)
    msp, mso, msi, mse = ssp / dfp, sso / dfo, ssi / dfi, sse / dfe
    p_int = f_sf(msi / mse, dfi, dfe)
    if p_int > alpha_int:
        mse2 = (ssi + sse) / (dfi + dfe)
        rep = mse2
        op = max(0.0, (mso - mse2) / (a * r))
        inter = 0.0
        part = max(0.0, (msp - mse2) / (b * r))
    else:
        rep = mse
        op = max(0.0, (mso - msi) / (a * r))
        inter = max(0.0, (msi - mse) / r)
        part = max(0.0, (msp - msi) / (b * r))
    grr = rep + op + inter
    tot = grr + part
    return {"repeat": rep, "operator": op, "interaction": inter, "part": part, "grr": grr, "total": tot,
            "pct_contrib_grr": 100 * grr / tot, "pct_sv_grr": 100 * math.sqrt(grr / tot),
            "ndc": int(math.floor(math.sqrt(2) * math.sqrt(part) / math.sqrt(grr))), "p_int": p_int,
            "ms": {"part": msp, "operator": mso, "inter": msi, "error": mse}}


def glm_two_way(Y: np.ndarray):
    """平衡两因子（含交互）的方差分析：Y[a, b, r]。返回各项 F 和 p。"""
    a, b, r = Y.shape
    gm = Y.mean()
    am, bm, cm = Y.mean((1, 2)), Y.mean((0, 2)), Y.mean(2)
    ssa = b * r * ((am - gm) ** 2).sum()
    ssb = a * r * ((bm - gm) ** 2).sum()
    ssab = r * ((cm - am[:, None] - bm[None, :] + gm) ** 2).sum()
    sse = ((Y - cm[:, :, None]) ** 2).sum()
    dfa, dfb, dfab, dfe = a - 1, b - 1, (a - 1) * (b - 1), a * b * (r - 1)
    mse = sse / dfe
    out = {}
    for k, ss, df in (("A", ssa, dfa), ("B", ssb, dfb), ("AB", ssab, dfab)):
        F = ss / df / mse
        out[k] = {"SS": ss, "df": df, "F": F, "p": f_sf(F, df, dfe)}
    out["E"] = {"SS": sse, "df": dfe, "MS": mse}
    return out


# ---------------------------------------------------------------------------- 预测
def gm11(x0: Sequence[float], h: int = 3):
    """GM(1,1)（邓聚龙）：一次累加、紧邻均值、最小二乘求 a、b，时间响应式还原。"""
    x0 = np.asarray(x0, float); n = len(x0)
    x1 = np.cumsum(x0)
    z = 0.5 * (x1[1:] + x1[:-1])
    B = np.column_stack([-z, np.ones(n - 1)])
    a, b = np.linalg.lstsq(B, x0[1:], rcond=None)[0]
    k = np.arange(n + h)
    x1h = (x0[0] - b / a) * np.exp(-a * k) + b / a
    x0h = np.concatenate([[x0[0]], np.diff(x1h)])
    res = x0 - x0h[:n]
    C = res[1:].std() / x0.std() if n > 2 else float("nan")   # 后验差比（按教材：残差标准差 / 原始数据标准差）
    return {"a": a, "b": b, "fit": x0h[:n], "forecast": x0h[n:], "C": C}


def holt_linear_trend_ls(y):
    """线性趋势回归 y = b0 + b1 t（t 从 1 起）。"""
    y = np.asarray(y, float); t = np.arange(1, len(y) + 1)
    b1, b0 = np.polyfit(t, y, 1)
    return b0, b1


def trend_season_reg(y, period):
    """线性趋势 + 季节虚拟变量的最小二乘：返回拟合残差的标准差（无偏）和 R²。"""
    y = np.asarray(y, float); n = len(y); t = np.arange(1, n + 1)
    cols = [np.ones(n), t] + [((t - 1) % period == s).astype(float) for s in range(1, period)]
    X = np.column_stack(cols)
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    res = y - X @ beta
    r2 = 1 - (res ** 2).sum() / ((y - y.mean()) ** 2).sum()
    return {"beta": beta, "r2": r2, "sd": math.sqrt((res ** 2).sum() / (n - X.shape[1]))}


# ---------------------------------------------------------------------------- 测量系统其他研究
def type1_cg(y, ref, tol, K=20, L=6):
    y = np.asarray(y, float); s = y.std(ddof=1); m = y.mean()
    cg = (K / 100 * tol) / (L * s)
    cgk = (K / 200 * tol - abs(m - ref)) / (L / 2 * s)
    return {"Cg": cg, "Cgk": cgk, "bias": m - ref, "sd": s}


def linearity_fit(ref, y):
    bias = np.asarray(y, float) - np.asarray(ref, float)
    slope, icpt = np.polyfit(ref, bias, 1)
    return {"slope": slope, "intercept": icpt, "avg_bias": bias.mean()}


# ---------------------------------------------------------------------------- ARL（已知参数，独立正态）
def shewhart_arl(h, delta=0.0, n=1):
    """|z| > h 报警、z 为 n 个观测均值的标准化值：ARL = 1 / P(报警)。"""
    s = delta * math.sqrt(n)
    p = norm_sf(h - s) + norm_cdf(-h - s)
    return 1 / p


def shewhart_h_for(arl0):
    return norm_ppf(1 - 1 / (2 * arl0))


def ewma_arl_markov(lam, L, delta=0.0, m=201):
    """EWMA（稳态限 ±L·√(λ/(2−λ))）的零状态 ARL：Brook–Evans 马尔可夫链，m 个状态。"""
    h = L * math.sqrt(lam / (2 - lam))
    w = 2 * h / m
    c = -h + w * (np.arange(m) + 0.5)
    lo = c[None, :] - w / 2
    hi = c[None, :] + w / 2
    mu = (1 - lam) * c[:, None]
    P = np.vectorize(norm_cdf)((hi - mu) / lam - delta) - np.vectorize(norm_cdf)((lo - mu) / lam - delta)
    arl = np.linalg.solve(np.eye(m) - P, np.ones(m))
    return float(arl[m // 2])


def cusum_arl_markov(k, h, delta=0.0, m=201):
    """一侧 CUSUM 的零状态 ARL（Brook–Evans），两侧按 1/ARL = 1/ARL⁺ + 1/ARL⁻ 合成（Montgomery 第 9 章）。"""
    def one(d):
        w = 2 * h / (2 * m - 1)
        c = np.arange(m) * w
        P = np.zeros((m, m))
        for i in range(m):
            for j in range(m):
                if j == 0:
                    P[i, j] = norm_cdf(w / 2 - c[i] + k - d)
                else:
                    P[i, j] = norm_cdf(c[j] + w / 2 - c[i] + k - d) - norm_cdf(c[j] - w / 2 - c[i] + k - d)
        return float(np.linalg.solve(np.eye(m) - P, np.ones(m))[0])
    a, b = one(delta), one(-delta)
    return 1 / (1 / a + 1 / b)


def fleiss_kappa(table: np.ndarray):
    """table[样品, 类别] = 评为该类的次数（每个样品评价次数相同）。"""
    N, k = table.shape
    n = table[0].sum()
    p = table.sum(0) / (N * n)
    P = ((table ** 2).sum(1) - n) / (n * (n - 1))
    Pb, Pe = P.mean(), (p ** 2).sum()
    return (Pb - Pe) / (1 - Pe)
