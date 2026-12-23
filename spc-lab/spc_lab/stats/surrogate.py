"""机器学习辅助的参数优化：高斯过程（GP）代理模型、贝叶斯优化（期望改进 EI），以及用 GP 预筛选候选点的遗传算法 / 粒子群。

只依赖 numpy。三个优化器与 optimize.py 里的 GA / PSO / SA / 网格搜索接口相同（接收一个 _Counter：c(x) 评价并计数，
c.lo / c.hi / c.integer / c.done / c.fix），因此在同样的评价次数预算下可直接比较收敛曲线。

- bo：贝叶斯优化（Jones, Schonlau & Welch 1998 的 EGO 思路）。先用拉丁超立方取初始点，之后每一步用 GP 后验
  的期望改进 EI 选下一个点。GP 用 Matérn 5/2 核、各维独立长度尺度，超参数按对数边际似然在网格上逐维搜索。
  GP 的计算量随点数立方增长，所以贝叶斯优化最多评价 BO_MAX_EVALS 次（它本来就是为"每次评价很贵"设计的）。
- ga_gp / pso_gp：代理模型辅助。每一代先生成几倍的候选，用 GP 的置信下界 μ − κσ 预筛，只真正评价最有希望的那些
  （Emmerich, Giannakoglou & Naujoks 2006, IEEE Trans. Evolutionary Computation 10:421 的"预筛选"思路；综述见
  Jin 2011, Swarm and Evolutionary Computation 1:61）。

出处：EGO 与 EI 见 Jones, Schonlau & Welch (1998, Journal of Global Optimization 13:455)；Matérn 核、对数边际似然与
留一法公式见 Rasmussen & Williams (2006)《Gaussian Processes for Machine Learning》第 4、5 章；带约束的 EI 乘以
可行概率见 Schonlau, Welch & Jones (1998, IMS Lecture Notes 34)。所有随机性来自传入的 numpy Generator，种子相同结果相同。

目标值先取对数（ARL、费用都为正、跨几个数量级）。罚函数造成的不可行点（对数目标值里的"断层"以上）不进目标值的 GP，
另用一个 GP 对 0/1 可行标签回归，估计可行概率。
每个代理模型选中的点都记录"评价前的预测值"和"实际评价值"，用于画预测–实测图（代理模型拟合得好不好）。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

BO_MAX_EVALS = 150
GP_MAX_POINTS = 200      # 辅助 GA / PSO 时用来拟合 GP 的最多点数（最好的一半 + 最近的一半）

NAMES = {
    "bo": {"zh": "贝叶斯优化（GP + EI）", "en": "Bayesian optimization (GP + EI)"},
    "ga_gp": {"zh": "GP 代理辅助遗传算法", "en": "GP-assisted genetic algorithm"},
    "pso_gp": {"zh": "GP 代理辅助粒子群", "en": "GP-assisted particle swarm"},
}


# ---------------------------------------------------------------- 正态分布（EI 用）
def _npdf(z):
    return np.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


def _ncdf(z):
    z = np.asarray(z, float)
    t = 1.0 / (1.0 + 0.5 * np.abs(z) / math.sqrt(2))
    x = np.abs(z) / math.sqrt(2)
    erfc = t * np.exp(-x * x - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (
        -0.18628806 + t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))))
    return np.where(z >= 0, 1 - 0.5 * erfc, 0.5 * erfc)


def expected_improvement(mu: np.ndarray, sd: np.ndarray, best: float, xi: float = 0.0) -> np.ndarray:
    """最小化问题的期望改进 EI = (best − μ − ξ)Φ(z) + σφ(z)，z = (best − μ − ξ)/σ。"""
    sd = np.maximum(sd, 1e-12)
    imp = best - mu - xi
    z = imp / sd
    return np.maximum(imp * _ncdf(z) + sd * _npdf(z), 0.0)


# ---------------------------------------------------------------- 高斯过程
def matern52(A: np.ndarray, B: np.ndarray, ls: np.ndarray) -> np.ndarray:
    """Matérn ν = 5/2 核 k(r) = (1 + √5 r + 5r²/3)·exp(−√5 r)，r 为按长度尺度缩放后的距离
    （Rasmussen & Williams 2006, 式 4.17）。"""
    a, b = A / ls, B / ls
    d2 = np.sum(a * a, axis=1)[:, None] + np.sum(b * b, axis=1)[None, :] - 2.0 * a @ b.T
    d = np.sqrt(np.maximum(d2, 0.0))
    s5 = math.sqrt(5.0) * d
    return (1.0 + s5 + 5.0 / 3.0 * d * d) * np.exp(-s5)


class GP:
    """零均值（对标准化后的 y）Matérn 5/2 高斯过程回归，输入先缩放到 [0, 1]^d。

    超参数：各维长度尺度 ℓ_j 与噪声方差 g（相对信号方差）；信号方差取解析最优值。
    拟合：对数边际似然在 ℓ ∈ [0.03, 3]、g ∈ [1e-8, 0.1] 的对数网格上逐维坐标搜索（2 轮）。"""

    LS_GRID = np.exp(np.linspace(math.log(0.03), math.log(3.0), 13))
    G_GRID = np.array([1e-8, 1e-6, 1e-4, 1e-3, 1e-2, 0.1])

    def __init__(self, lo, hi):
        self.lo, self.hi = np.atleast_1d(np.asarray(lo, float)), np.atleast_1d(np.asarray(hi, float))
        if self.lo.shape != self.hi.shape or np.any(self.hi <= self.lo):
            raise ValueError("GP 的输入范围须满足上限 > 下限")
        self.ls = np.full(self.lo.size, 0.3)
        self.g = 1e-6

    def _u(self, X):
        return (np.asarray(X, float) - self.lo) / (self.hi - self.lo)

    def _nll(self, U, y, ls, g) -> float:
        n = y.size
        K = matern52(U, U, ls) + (g + 1e-10) * np.eye(n)
        try:
            L = np.linalg.cholesky(K)
        except np.linalg.LinAlgError:
            return math.inf
        a = np.linalg.solve(L, y)
        s2 = float(a @ a) / n
        return 0.5 * n * math.log(max(s2, 1e-300)) + float(np.sum(np.log(np.diag(L))))

    def fit(self, X, y, tune: bool = True) -> "GP":
        U = self._u(X)
        y = np.asarray(y, float)
        if U.ndim != 2 or U.shape[1] != self.lo.size or U.shape[0] != y.size or y.size < 1:
            raise ValueError("高斯过程代理模型的输入格式不对：参数须为每行一个设计的表，目标值个数须与行数相同")
        if not (np.all(np.isfinite(U)) and np.all(np.isfinite(y))):
            raise ValueError("GP 的输入和目标值须为有限数")
        self.ym, self.ys = float(y.mean()), float(y.std()) or 1.0
        yn = (y - self.ym) / self.ys
        if tune and y.size >= 4:
            best = self._nll(U, yn, self.ls, self.g)
            for _ in range(2):
                for j in range(self.ls.size):
                    for v in self.LS_GRID:
                        ls = self.ls.copy()
                        ls[j] = v
                        f = self._nll(U, yn, ls, self.g)
                        if f < best:
                            best, self.ls = f, ls
                for g in self.G_GRID:
                    f = self._nll(U, yn, self.ls, g)
                    if f < best:
                        best, self.g = f, g
        n = yn.size
        K = matern52(U, U, self.ls) + (self.g + 1e-10) * np.eye(n)
        jitter = 1e-10
        while True:
            try:
                self.L = np.linalg.cholesky(K + jitter * np.eye(n))
                break
            except np.linalg.LinAlgError:
                jitter *= 100
                if jitter > 1:
                    raise
        self.U, self.yn = U, yn
        self.Linv = np.linalg.solve(self.L, np.eye(n))     # 预测时 v = L⁻¹k*，矩阵乘法比每次解方程快
        self.alpha = self.Linv.T @ (self.Linv @ yn)
        self.s2 = float(yn @ self.alpha) / n
        return self

    def predict(self, X) -> Tuple[np.ndarray, np.ndarray]:
        """后验均值与标准差（原始 y 的尺度）。"""
        Us = self._u(np.atleast_2d(X))
        Ks = matern52(Us, self.U, self.ls)
        mu = Ks @ self.alpha
        v = self.Linv @ Ks.T
        var = np.maximum(self.s2 * (1.0 - np.sum(v * v, axis=0)), 1e-12 * self.s2)
        return self.ym + self.ys * mu, self.ys * np.sqrt(var)

    def loo(self) -> Tuple[np.ndarray, np.ndarray]:
        """留一法预测（Rasmussen & Williams 2006 式 5.12）：μ₋ᵢ = yᵢ − αᵢ/[K⁻¹]ᵢᵢ，σ²₋ᵢ = s²/[K⁻¹]ᵢᵢ（原尺度）。"""
        d = np.sum(self.Linv * self.Linv, axis=0)           # diag(K⁻¹) = diag(L⁻ᵀL⁻¹)
        pred = self.yn - self.alpha / d
        return self.ym + self.ys * pred, self.ys * np.sqrt(np.maximum(self.s2 / d, 0.0))


# ---------------------------------------------------------------- 目标值变换与记录
CLIFF = 2.0   # 对数尺度上的断层（约 7.4 倍）：罚函数把不可行点推到远高于可行值的地方


def infeasible_mask(f: np.ndarray) -> np.ndarray:
    """按罚函数造成的"断层"识别不可行点：对数目标值排序后最大的相邻间隔超过 CLIFF 时，间隔以上的都算不可行。"""
    f = np.asarray(f, float)
    bad = ~np.isfinite(f) | (f <= 0)
    y = np.log(np.where(bad, 1.0, f))
    ys = np.sort(y[~bad])
    if ys.size >= 2:
        gaps = np.diff(ys)
        i = int(np.argmax(gaps))
        if gaps[i] > CLIFF:
            bad |= y > ys[i] + 1e-12
    return bad


class _Log:
    """记录代理模型选中的点：评价前的预测（对数尺度的均值、标准差）与实际评价值。"""

    def __init__(self, kind: str):
        self.kind, self.rows = kind, []
        self.ls: Optional[List[float]] = None

    def add(self, mu: float, sd: float, f: float) -> None:
        if math.isfinite(f) and f > 0:
            self.rows.append((float(mu), float(sd), float(f)))

    def result(self, names: Optional[List[str]] = None) -> Dict[str, Any]:
        rows = self.rows[-200:]
        if not rows:
            return {"kind": self.kind, "n": 0}
        mu = np.array([r[0] for r in rows])
        sd = np.array([r[1] for r in rows])
        f = np.array([r[2] for r in rows])
        y = np.log(f)
        ok = ~infeasible_mask(f)                              # 罚函数点（不可行）不参与拟合优度
        err = y[ok] - mu[ok]
        ss = float(np.sum((y[ok] - y[ok].mean()) ** 2))
        r2 = 1 - float(np.sum(err ** 2)) / ss if ss > 0 else None
        cover = float(np.mean(np.abs(err) <= 1.96 * np.maximum(sd[ok], 1e-12))) if ok.any() else None
        return {"kind": self.kind, "n": len(rows), "pred": [float(math.exp(v)) for v in mu],
                "pred_sd_log": [float(v) for v in sd], "actual": [float(r[2]) for r in rows],
                "r2_log": r2, "coverage95": cover, "rmse_log": float(np.sqrt(np.mean(err ** 2))) if ok.any() else None,
                "length_scales": self.ls}


def _lhs(rng, n, d):
    """拉丁超立方：每维 n 个等宽区间各取一点，再随机配对。"""
    u = (np.arange(n)[:, None] + rng.random((n, d))) / n
    for j in range(d):
        u[:, j] = u[rng.permutation(n), j]
    return u


def _fix_many(c, X: np.ndarray) -> np.ndarray:
    """向量化的 c.fix：截到范围内，整数参数取整。"""
    X = np.clip(np.asarray(X, float), c.lo, c.hi)
    if np.any(c.integer):
        X[:, c.integer] = np.round(X[:, c.integer])
    return X


def _fresh(X: np.ndarray, seen: np.ndarray, span: np.ndarray) -> np.ndarray:
    """候选点中与已评价点都不重合（缩放后距离 > 1e-9）的那些。"""
    if seen.size == 0:
        return np.ones(X.shape[0], bool)
    a, b = X / span, seen / span
    d2 = np.sum(a * a, axis=1)[:, None] + np.sum(b * b, axis=1)[None, :] - 2.0 * a @ b.T
    return np.min(d2, axis=1) > 1e-16


def _evaluated(c) -> Tuple[np.ndarray, np.ndarray]:
    keys = list(c.cache.keys())
    if not keys:
        return np.zeros((0, c.lo.size)), np.zeros(0)
    return np.array(keys, float), np.array([c.cache[k] for k in keys], float)


class Surrogate:
    """目标值的 GP（只用可行点、对数尺度）+ 可行概率的 GP（对 0/1 标签回归后截到 [0, 1]）。"""

    def __init__(self, c, gp: Optional[GP], feas: Optional[GP], best: float):
        self.c, self.gp, self.feas, self.best = c, gp, feas, best

    @property
    def ls(self):
        return self.gp.ls

    def predict(self, X):
        return self.gp.predict(X)

    def p_feasible(self, X) -> np.ndarray:
        if self.feas is None:
            return np.ones(np.atleast_2d(X).shape[0])
        m, _ = self.feas.predict(X)
        return np.clip(m, 0.0, 1.0)


def _subset(X, y, max_points):
    if X.shape[0] <= max_points:
        return X, y
    half = max_points // 2
    best = np.argsort(y)[:half]
    rest = np.setdiff1d(np.arange(X.shape[0]), best)[-(max_points - half):]
    idx = np.r_[best, rest]
    return X[idx], y[idx]


def _fit_gp(c, tune: bool, max_points: int = GP_MAX_POINTS, prev: Optional[Surrogate] = None) -> Optional[Surrogate]:
    X, f = _evaluated(c)
    if X.shape[0] < 3:
        return None
    bad = infeasible_mask(f)
    if (~bad).sum() < 3:
        return None
    Xg, yg = _subset(X[~bad], np.log(f[~bad]), max_points)
    gp = prev.gp if prev is not None else GP(c.lo, c.hi)
    feas = None
    try:
        gp.fit(Xg, yg, tune=tune)
        if bad.any():
            Xf, lf = _subset(X, bad.astype(float), max_points)
            feas = prev.feas if prev is not None and prev.feas is not None else GP(c.lo, c.hi)
            feas.fit(Xf, 1.0 - lf, tune=tune)
    except np.linalg.LinAlgError:
        return None
    return Surrogate(c, gp, feas, float(np.min(np.log(f[~bad]))))


def _finish(c, log: "_Log", gp: Optional[Surrogate]) -> None:
    """收尾：记录长度尺度，并用全部可行点重新拟合一次 GP，给出留一法（LOO）预测–实测，衡量代理模型整体拟合得如何。"""
    out = log.result()
    if gp is not None:
        out["length_scales"] = [float(v) for v in gp.ls]
    X, f = _evaluated(c)
    bad = infeasible_mask(f) if f.size else np.zeros(0, bool)
    if (~bad).sum() >= 5:
        Xg, yg = _subset(X[~bad], np.log(f[~bad]), GP_MAX_POINTS)
        try:
            g = GP(c.lo, c.hi).fit(Xg, yg)
            mu, sd = g.loo()
            ss = float(np.sum((yg - yg.mean()) ** 2))
            out["loo"] = {"pred": [float(math.exp(v)) for v in mu], "actual": [float(math.exp(v)) for v in yg],
                          "r2_log": 1 - float(np.sum((yg - mu) ** 2)) / ss if ss > 0 else None,
                          "coverage95": float(np.mean(np.abs(yg - mu) <= 1.96 * sd)), "n": int(yg.size)}
            out["slices"] = slices(g, c.lo, c.hi, X[~bad], f[~bad])
        except np.linalg.LinAlgError:
            pass
    out["n_infeasible"] = int(bad.sum())
    c.surrogate = out


def slices(gp: GP, lo, hi, X: np.ndarray, f: np.ndarray, n: int = 61, max_points: int = 300) -> List[Dict[str, Any]]:
    """GP 代理模型过最好点的一维剖面：第 j 维从下限走到上限、其余维固定在最好点。

    返回每一维的网格、后验均值与 95% 带（GP 在对数尺度上拟合，换回原尺度即 exp(μ ± 1.96σ)）、期望改进 EI
    （对数尺度，相对最大值归一化），以及已评价的可行点（第 j 维坐标、目标值、其余维到最好点的缩放距离，
    距离越小这个点越"落在剖面上"）。"""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    span = hi - lo
    k = int(np.argmin(f))
    xb, best = X[k], float(np.log(f[k]))
    order = np.argsort(f)[:max_points]
    out = []
    for j in range(lo.size):
        g = np.linspace(lo[j], hi[j], n)
        G = np.repeat(xb[None, :], n, axis=0)
        G[:, j] = g
        mu, sd = gp.predict(G)
        ei = expected_improvement(mu, sd, best)
        others = [i for i in range(lo.size) if i != j]
        dist = (np.sqrt(np.sum(((X[order][:, others] - xb[others]) / span[others]) ** 2, axis=1))
                if others else np.zeros(order.size))
        out.append({"dim": j, "x": [float(v) for v in g], "mean": [float(math.exp(v)) for v in mu],
                    "lo": [float(math.exp(v)) for v in mu - 1.96 * sd], "hi": [float(math.exp(v)) for v in mu + 1.96 * sd],
                    "ei": [float(v) for v in (ei / ei.max() if ei.max() > 0 else ei)],
                    "points": [[float(X[i, j]), float(f[i]), float(d)] for i, d in zip(order, dist)],
                    "best_x": float(xb[j]), "best_f": float(f[k])})
    return out


# ---------------------------------------------------------------- 优化器
def _bo(c, rng: np.random.Generator) -> None:
    """贝叶斯优化：拉丁超立方初始设计（max(5, 2d+2) 个点），之后每步最大化 EI。

    EI 在 2000 个随机点 + 当前最好点附近 300 个高斯扰动点上求最大（维数很低，足够）。超参数每 5 步重估一次。"""
    d, span = c.lo.size, c.hi - c.lo
    budget = min(c.budget, BO_MAX_EVALS)
    n0 = min(budget, max(5, 2 * d + 2))
    for u in _lhs(rng, n0, d):
        c(c.lo + u * span)
    log = _Log("bo")
    gp: Optional[Surrogate] = None
    it = 0
    while c.n < budget and not c.done:
        gp = _fit_gp(c, tune=(it % 5 == 0) or gp is None, max_points=budget, prev=gp)
        it += 1
        if gp is None:
            c(c.lo + rng.random(d) * span)
            continue
        X, f = _evaluated(c)
        best_x = X[int(np.argmin(f))]
        cand = np.vstack([c.lo + rng.random((2000, d)) * span,
                          np.clip(best_x + rng.normal(0, 0.05, (300, d)) * span, c.lo, c.hi)])
        cand = _fix_many(c, cand)
        fresh = _fresh(cand, X, span)
        if not fresh.any():
            c(c.lo + rng.random(d) * span)
            continue
        cand = cand[fresh]
        mu, sd = gp.predict(cand)
        # 带约束的期望改进：EI × P(可行)（Schonlau, Welch & Jones 1998 的思路）
        ei = expected_improvement(mu, sd, gp.best, xi=0.01) * gp.p_feasible(cand)
        k = int(np.argmax(ei))
        n_before = c.n
        v = c(cand[k])
        if c.n > n_before:
            log.add(mu[k], sd[k], v)
    _finish(c, log, gp)


def _screen(c, gp: Optional[Surrogate], cand: np.ndarray, k: int, kappa: float, log: _Log) -> None:
    """用 GP 的置信下界 μ − κσ 从候选里选 k 个评价；没有 GP 时直接评价前 k 个。"""
    if gp is None:
        for x in cand[:k]:
            c(x)
        return
    mu, sd = gp.predict(cand)
    pf = gp.p_feasible(cand)
    order = np.argsort(np.where(pf >= 0.5, mu - kappa * sd, 1e6 - pf))   # 先挑可能可行的，再按置信下界
    picked = 0
    for i in order:
        if c.done or picked >= k:
            break
        n_before = c.n
        v = c(cand[i])
        if c.n > n_before:
            log.add(mu[i], sd[i], v)
            picked += 1


def _ga_gp(c, rng: np.random.Generator, pop: int = 30, factor: int = 4) -> None:
    """GP 代理辅助遗传算法：选择、BLX-α 交叉、高斯变异同 GA，每代生成 factor×pop 个子代，用 GP 置信下界挑出 pop 个评价。"""
    d, span = c.lo.size, c.hi - c.lo
    P = c.lo + rng.random((pop, d)) * span
    F = np.array([c(x) for x in P])
    log = _Log("ga_gp")
    gp: Optional[Surrogate] = None
    gen = 0
    while not c.done:
        gen += 1
        gp = _fit_gp(c, tune=(gen % 3 == 1) or gp is None, prev=gp)
        order = np.argsort(F)
        sigma = 0.1 * span * max(0.15, 1 - gen / 60)
        kids = []
        while len(kids) < factor * pop:
            a = min(rng.integers(pop, size=3), key=lambda i: F[i])
            b = min(rng.integers(pop, size=3), key=lambda i: F[i])
            lo_, hi_ = np.minimum(P[a], P[b]), np.maximum(P[a], P[b])
            ext = 0.3 * (hi_ - lo_)
            child = lo_ - ext + rng.random(d) * (hi_ - lo_ + 2 * ext)
            mut = rng.random(d) < 1.0 / d
            child[mut] += rng.normal(0, sigma[mut])
            kids.append(c.fix(child))
        kids = np.array(kids)
        before = set(c.cache)
        _screen(c, gp, kids, pop - 2, 1.0, log)
        new = [np.array(k_) for k_ in c.cache if k_ not in before]
        cand = [P[order[0]], P[order[1]]] + new
        Fc = [c(x) for x in cand]
        # 新一代：精英 + 新评价的子代，按目标值取前 pop 个（不足时用旧种群补）
        pool = list(zip(Fc, [np.asarray(x, float) for x in cand])) + list(zip(F, P))
        pool.sort(key=lambda t: t[0])
        P = np.array([x for _, x in pool[:pop]])
        F = np.array([v for v, _ in pool[:pop]])
        if not new:
            P[2:] = c.lo + rng.random((pop - 2, d)) * span
            F[2:] = [c(x) for x in P[2:]]
    _finish(c, log, gp)


def _pso_gp(c, rng: np.random.Generator, swarm: int = 24, factor: int = 4) -> None:
    """GP 代理辅助粒子群：每个粒子按收缩系数公式生成 factor 个候选位置（不同的随机系数），用 GP 置信下界选一个去评价。"""
    d, span = c.lo.size, c.hi - c.lo
    X = c.lo + rng.random((swarm, d)) * span
    V = (rng.random((swarm, d)) - 0.5) * span * 0.2
    Pb = X.copy()
    Fb = np.array([c(x) for x in X])
    g = Pb[np.argmin(Fb)].copy()
    vmax = 0.2 * span
    log = _Log("pso_gp")
    gp: Optional[Surrogate] = None
    it = 0
    while not c.done:
        gp = _fit_gp(c, tune=(it % 3 == 0) or gp is None, prev=gp)
        it += 1
        n_start = c.n
        for i in range(swarm):
            if c.done:
                break
            r1, r2 = rng.random((factor, d)), rng.random((factor, d))
            Vc = np.clip(0.729 * V[i] + 1.494 * r1 * (Pb[i] - X[i]) + 1.494 * r2 * (g - X[i]), -vmax, vmax)
            Xc = np.clip(X[i] + Vc, c.lo, c.hi)
            k = 0
            mu = sd = None
            if gp is not None:
                mu, sd = gp.predict(Xc)
                pf = gp.p_feasible(Xc)
                k = int(np.argmin(np.where(pf >= 0.5, mu - sd, 1e6 - pf)))
            V[i], X[i] = Vc[k], Xc[k]
            n_before = c.n
            f = c(X[i])
            if gp is not None and c.n > n_before:
                log.add(mu[k], sd[k], f)
            if f < Fb[i]:
                Fb[i], Pb[i] = f, X[i].copy()
        g = Pb[np.argmin(Fb)].copy()
        if c.n == n_start:          # 粒子都停在评价过的点上（整数参数时可能发生）：一半粒子随机重启，避免空转
            half = rng.permutation(swarm)[: swarm // 2]
            X[half] = c.lo + rng.random((half.size, d)) * span
            V[half] = (rng.random((half.size, d)) - 0.5) * span * 0.2
    _finish(c, log, gp)


RUNNERS = {"bo": _bo, "ga_gp": _ga_gp, "pso_gp": _pso_gp}
