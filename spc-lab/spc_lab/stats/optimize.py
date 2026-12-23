"""控制图的优化设计：用遗传算法、粒子群、模拟退火（和网格搜索作对照）选控制图参数。

两类问题：
  统计设计   EWMA（λ, L）或 CUSUM（k, h）：在 ARL0 ≥ 目标的约束下，让某个偏移（或一段偏移的平均）的 ARL1 最小。
             ARL 用 Brook–Evans 马尔可夫链近似（零状态、渐近控制限），比蒙特卡洛快几个数量级，结果确定。
  经济设计   X̄ 图（样本量 n、抽样间隔 h、控制限宽度 L）、EWMA 图（n、h、λ、L）或 CUSUM 图（n、h、k、H）：
             Lorenzen–Vance（1986）单位时间期望费用最小；EWMA / CUSUM 的 ARL 用马尔可夫链。
             可加统计约束（ARL0 下限、ARL1 上限），即经济统计设计（Saniga 1989）。
  报告       表中参数按显示精度取整，ARL 和费用按取整后的参数重算（参数代回去即可复现表中数值）；
             各算法的结果差异在数值误差以内时视为等价（见 _equivalence）。
优化器全部自己实现（只用 numpy），给定随机种子结果可复现；每种方法用同样的评价次数预算，便于公平比较。
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._util import StatsError, r

MAX_EVALS = 5000
MAX_EVALS_STAT = 1500     # 统计设计每次评价要解几个马尔可夫链，预算小一些
METHODS = {
    "ga": {"zh": "遗传算法", "en": "Genetic algorithm"},
    "pso": {"zh": "粒子群算法", "en": "Particle swarm"},
    "sa": {"zh": "模拟退火", "en": "Simulated annealing"},
    "grid": {"zh": "网格搜索（对照）", "en": "Grid search (baseline)"},
}


# ---------------------------------------------------------------- 正态分布函数（向量化）
# Numerical Recipes 的 erfcc 近似（相对误差 < 1.2e-7），实现见 special.py
from .special import erfc_nr as _erfc, norm_cdf_nr as phi  # noqa: E402,F401


# ---------------------------------------------------------------- ARL（马尔可夫链近似）
def _solve_arl(Q: np.ndarray, start: int) -> float:
    m = Q.shape[0]
    try:
        v = np.linalg.solve(np.eye(m) - Q, np.ones(m))
    except np.linalg.LinAlgError:
        return float("inf")
    a = float(v[start])
    return a if math.isfinite(a) and a > 0 else float("inf")


def arl_ewma(lam: float, L: float, delta: float = 0.0, m: int = 101) -> float:
    """EWMA 图（z0 = 0，控制限 ±L·σ·√(λ/(2−λ))）的零状态 ARL，Brook–Evans 马尔可夫链，m 个状态。"""
    if not (0 < lam <= 1) or L <= 0:
        raise StatsError("EWMA 参数须满足 0 < λ ≤ 1、L > 0")
    m = int(m) | 1
    h = L * math.sqrt(lam / (2 - lam))
    w = 2 * h / m
    u = -h + (np.arange(m) + 0.5) * w
    base = (1 - lam) * u[:, None]
    Q = phi((u[None, :] + w / 2 - base) / lam - delta) - phi((u[None, :] - w / 2 - base) / lam - delta)
    return _solve_arl(Q, m // 2)


def _arl_cusum_one(k: float, h: float, delta: float, m: int) -> float:
    """单侧上 CUSUM（C0 = 0）的 ARL：状态 0 表示 C 在 0 附近，第 i 个状态中点为 i·w。"""
    w = 2 * h / (2 * m - 1)
    i = np.arange(m)
    Q = np.empty((m, m))
    Q[:, 0] = phi(w / 2 - i * w + k - delta)
    d = (i[None, 1:] - i[:, None]) * w
    Q[:, 1:] = phi(d + w / 2 + k - delta) - phi(d - w / 2 + k - delta)
    return _solve_arl(Q, 0)


def arl_cusum(k: float, h: float, delta: float = 0.0, m: int = 80) -> float:
    """双侧表格 CUSUM 的零状态 ARL：1/ARL = 1/ARL⁺ + 1/ARL⁻（k > 0 时是很好的近似）。"""
    if k < 0 or h <= 0:
        raise StatsError("CUSUM 参数须满足 k ≥ 0、h > 0")
    up = _arl_cusum_one(k, h, delta, m)
    dn = _arl_cusum_one(k, h, -delta, m)
    inv = 1.0 / up + 1.0 / dn
    return 1.0 / inv if inv > 0 else float("inf")


def arl_shewhart(L: float, delta: float = 0.0, n: int = 1) -> float:
    p = float(phi(-L + delta * math.sqrt(n)) + phi(-L - delta * math.sqrt(n)))
    return 1.0 / p if p > 0 else float("inf")


# 马尔可夫链状态数：搜索时用较少状态（快），最后报告时用较多状态（误差约为 1/m²，见 arl_fine）
ARL_COARSE = {"ewma": 101, "cusum": 80}
ARL_FINE = {"ewma": 301, "cusum": 300}


def arl_chain(chart: str, a: float, b: float, delta: float = 0.0, m: Optional[int] = None) -> float:
    """EWMA（a = λ，b = L）或 CUSUM（a = k，b = h）的零状态 ARL，m 为马尔可夫链状态数。"""
    if chart == "ewma":
        return arl_ewma(a, b, delta, m or ARL_COARSE["ewma"])
    return arl_cusum(a, b, delta, m or ARL_COARSE["cusum"])


def arl_fine(chart: str, a: float, b: float, delta: float = 0.0) -> Dict[str, float]:
    """细网格 ARL 及其离散化误差估计：Brook–Evans 近似的误差约与 1/m² 成正比，
    用粗、细两个网格的差按 Richardson 外推估计细网格的剩余误差 |A_f − A_c|·m_c²/(m_f² − m_c²)。"""
    mc, mf = ARL_COARSE[chart], ARL_FINE[chart]
    ac, af = arl_chain(chart, a, b, delta, mc), arl_chain(chart, a, b, delta, mf)
    err = abs(af - ac) * mc ** 2 / (mf ** 2 - mc ** 2) if math.isfinite(af) and math.isfinite(ac) else float("inf")
    return {"arl": af, "err": err, "rel_err": err / af if af and math.isfinite(af) else float("inf")}


def calibrate(kind: str, fixed: float, target: float, lo: float = 0.5, hi: float = 6.0, m: Optional[int] = None) -> float:
    """给定 λ（EWMA）或 k（CUSUM），用二分法求让 ARL0 等于目标的 L 或 h（m 为马尔可夫链状态数，默认粗网格）。"""
    f = (lambda v: arl_chain(kind, fixed, v, 0.0, m))
    if kind == "cusum":
        hi = 30.0
    if f(hi) < target:
        raise StatsError("在搜索范围内达不到目标 ARL0")
    for _ in range(60):
        mid = (lo + hi) / 2
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-5:
            break
    return (lo + hi) / 2


def calibrate_fine(kind: str, fixed: float, target: float) -> float:
    """先用粗网格二分，再用细网格做几步割线法，让细网格 ARL0 等于目标。"""
    v0 = calibrate(kind, fixed, target)
    g = lambda v: math.log(arl_chain(kind, fixed, v, 0.0, ARL_FINE[kind])) - math.log(target)
    a, b = v0, v0 * 1.003
    ga, gb = g(a), g(b)
    for _ in range(8):
        if gb == ga:
            break
        c = b - gb * (b - a) / (gb - ga)
        a, ga, b, gb = b, gb, c, g(c)
        if abs(b - a) < 1e-7:
            break
    return b


def snap(v: float, nd: int = 4, up: bool = False) -> float:
    """把参数取到 nd 位小数（显示的就是计算用的）；up = True 时向上取（控制限宽度向上取保证 ARL0 不低于目标）。"""
    f = 10 ** nd
    return math.ceil(v * f - 1e-9) / f if up else round(v * f) / f


# ---------------------------------------------------------------- 优化器
class _Counter:
    """包住目标函数：数评价次数，记录到目前为止的最好值（收敛曲线）。"""

    def __init__(self, f: Callable[[np.ndarray], float], budget: int, lo: np.ndarray, hi: np.ndarray,
                 integer: np.ndarray) -> None:
        self.f, self.budget, self.lo, self.hi, self.integer = f, budget, lo, hi, integer
        self.n = 0
        self.best_x: Optional[np.ndarray] = None
        self.best_f = float("inf")
        self.hist: List[Tuple[int, float]] = []
        self.cache: Dict[Tuple[float, ...], float] = {}

    def fix(self, x: np.ndarray) -> np.ndarray:
        x = np.clip(np.asarray(x, float), self.lo, self.hi)
        x[self.integer] = np.round(x[self.integer])
        return x

    @property
    def done(self) -> bool:
        return self.n >= self.budget

    def __call__(self, x: np.ndarray) -> float:
        x = self.fix(x)
        key = tuple(np.round(x, 10))
        if key in self.cache:
            return self.cache[key]
        if self.done:
            return float("inf")
        self.n += 1
        try:
            v = float(self.f(x))
        except (StatsError, FloatingPointError, OverflowError, ValueError, ZeroDivisionError):
            v = float("inf")
        if not math.isfinite(v):
            v = float("inf")
        self.cache[key] = v
        if v < self.best_f:
            self.best_f, self.best_x = v, x.copy()
        if math.isfinite(self.best_f):
            self.hist.append((self.n, self.best_f))
        return v


def _ga(c: _Counter, rng: np.random.Generator, pop: int = 30) -> None:
    """实数编码遗传算法：锦标赛选择、BLX-α 交叉（α=0.3）、高斯变异、保留两个精英。"""
    d, span = c.lo.size, c.hi - c.lo
    P = c.lo + rng.random((pop, d)) * span
    F = np.array([c(x) for x in P])
    gen = 0
    while not c.done:
        gen += 1
        order = np.argsort(F)
        new = [P[order[0]].copy(), P[order[1]].copy()]
        sigma = 0.1 * span * max(0.15, 1 - gen / 60)
        while len(new) < pop:
            a = min(rng.integers(pop, size=3), key=lambda i: F[i])
            b = min(rng.integers(pop, size=3), key=lambda i: F[i])
            lo_, hi_ = np.minimum(P[a], P[b]), np.maximum(P[a], P[b])
            ext = 0.3 * (hi_ - lo_)
            child = lo_ - ext + rng.random(d) * (hi_ - lo_ + 2 * ext)
            mut = rng.random(d) < 1.0 / d
            child[mut] += rng.normal(0, sigma[mut])
            new.append(c.fix(child))
        P = np.array(new)
        F = np.array([c(x) for x in P])


def _pso(c: _Counter, rng: np.random.Generator, swarm: int = 24) -> None:
    """全局最优粒子群（Clerc–Kennedy 收缩系数 w=0.729、c1=c2=1.494），速度限制为范围的 20%。"""
    d, span = c.lo.size, c.hi - c.lo
    X = c.lo + rng.random((swarm, d)) * span
    V = (rng.random((swarm, d)) - 0.5) * span * 0.2
    Pb = X.copy()
    Fb = np.array([c(x) for x in X])
    g = Pb[np.argmin(Fb)].copy()
    vmax = 0.2 * span
    while not c.done:
        r1, r2 = rng.random((swarm, d)), rng.random((swarm, d))
        V = np.clip(0.729 * V + 1.494 * r1 * (Pb - X) + 1.494 * r2 * (g - X), -vmax, vmax)
        X = np.clip(X + V, c.lo, c.hi)
        for i in range(swarm):
            f = c(X[i])
            if f < Fb[i]:
                Fb[i], Pb[i] = f, X[i].copy()
        g = Pb[np.argmin(Fb)].copy()


def _sa(c: _Counter, rng: np.random.Generator) -> None:
    """模拟退火：高斯邻域（步长随温度缩小），Metropolis 接受准则，几何降温；温度由初始若干步的差值自动定。"""
    d, span = c.lo.size, c.hi - c.lo
    x = c.lo + rng.random(d) * span
    fx = c(x)
    probe = []
    for _ in range(min(10, max(1, c.budget // 20))):
        y = c.fix(x + rng.normal(0, 0.1 * span))
        fy = c(y)
        if math.isfinite(fy) and math.isfinite(fx):
            probe.append(abs(fy - fx))
        if fy < fx:
            x, fx = y, fy
    probe = [v for v in probe if v < 1e3]               # 跨越约束边界的跳变（罚函数造成）不用来定温度
    T0 = (float(np.median(probe)) if probe else 1.0) or 1.0
    steps = max(1, c.budget - c.n)
    cool = (1e-4) ** (1.0 / steps)
    T = T0
    while not c.done:
        frac = T / T0
        y = c.fix(x + rng.normal(0, span * (0.02 + 0.2 * frac)))
        fy = c(y)
        if fy <= fx or (math.isfinite(fy) and rng.random() < math.exp(-(fy - fx) / max(T, 1e-300))):
            x, fx = y, fy
        T *= cool
        if not math.isfinite(fx):           # 从不可行点出发时，随机重启
            x = c.lo + rng.random(d) * span
            fx = c(x)


def _grid(c: _Counter, rng: np.random.Generator) -> None:
    d = c.lo.size
    k = max(2, int(c.budget ** (1.0 / d)))
    axes = []
    for j in range(d):
        if c.integer[j]:
            vals = np.unique(np.round(np.linspace(c.lo[j], c.hi[j], k)))
        else:
            vals = np.linspace(c.lo[j], c.hi[j], k)
        axes.append(vals)
    for pt in np.array(np.meshgrid(*axes, indexing="ij")).reshape(d, -1).T:
        if c.done:
            break
        c(pt)


_RUNNERS = {"ga": _ga, "pso": _pso, "sa": _sa, "grid": _grid}
# 机器学习辅助优化（贝叶斯优化、GP 代理辅助 GA / PSO），见 surrogate.py
from .surrogate import NAMES as _SUR_NAMES, RUNNERS as _SUR_RUNNERS  # noqa: E402
METHODS.update(_SUR_NAMES)
_RUNNERS.update(_SUR_RUNNERS)


def minimize(method: str, f: Callable[[np.ndarray], float], lo: Sequence[float], hi: Sequence[float],
             integer: Optional[Sequence[bool]] = None, budget: int = 600, seed: int = 1) -> Dict[str, Any]:
    if method not in _RUNNERS:
        raise StatsError("未知的优化方法")
    lo_, hi_ = np.asarray(lo, float), np.asarray(hi, float)
    if lo_.shape != hi_.shape or np.any(hi_ <= lo_):
        raise StatsError("每个参数的上限须大于下限")
    budget = int(budget)
    if not 20 <= budget <= MAX_EVALS:
        raise StatsError(f"评价次数须在 20 到 {MAX_EVALS} 之间")
    integer_ = np.asarray(integer if integer is not None else [False] * lo_.size, bool)
    c = _Counter(f, budget, lo_, hi_, integer_)
    rng = np.random.default_rng(int(seed))
    t0 = time.perf_counter()
    _RUNNERS[method](c, rng)
    return {"method": method, "x": c.best_x, "f": c.best_f, "evals": c.n,
            "seconds": time.perf_counter() - t0, "history": _thin(c.hist),
            "surrogate": getattr(c, "surrogate", None)}


def _tracked(f: Callable[[np.ndarray], float], i: int, nm: int, budget: int, name: str) -> Callable[[np.ndarray], float]:
    """给目标函数加上后台任务的进度和取消检查（第 i 种方法，共 nm 种；没有后台任务时什么都不做）。"""
    from ..engine import jobctl
    if jobctl.current() is None:
        return f
    cnt = [0]
    msg = f"{name}（第 {i + 1}/{nm} 种方法）"
    jobctl.report(i / nm, msg)

    def g(x: np.ndarray) -> float:
        cnt[0] += 1
        if cnt[0] % 5 == 0:
            jobctl.check()
            jobctl.report(min(1.0, (i + min(1.0, cnt[0] / max(budget, 1)) * 0.95) / nm), msg)
        return f(x)
    return g


def _thin(hist: List[Tuple[int, float]], keep: int = 120) -> List[List[float]]:
    """收敛曲线只保留“最好值变化”的点，再均匀抽到最多 keep 个。"""
    pts, last = [], None
    for n, v in hist:
        if last is None or v < last:
            pts.append([n, v])
            last = v
    if hist:
        pts.append([hist[-1][0], hist[-1][1]])
    if len(pts) > keep:
        idx = np.unique(np.round(np.linspace(0, len(pts) - 1, keep)).astype(int))
        pts = [pts[i] for i in idx]
    return [[int(n), r(v)] for n, v in pts]


# ---------------------------------------------------------------- 问题一：EWMA / CUSUM 统计设计
def _shifts(delta: float, delta_hi: Optional[float]) -> np.ndarray:
    if delta_hi is None or delta_hi <= delta:
        return np.array([delta])
    return np.linspace(delta, delta_hi, 8)


def statistical_design(chart: str = "ewma", delta: float = 1.0, delta_hi: Optional[float] = None,
                       arl0: float = 370.0, methods: Sequence[str] = ("ga", "pso", "sa", "grid"),
                       budget: int = 400, seed: int = 1, bounds: Optional[Dict[str, Sequence[float]]] = None,
                       verify: int = 0, polish: bool = True) -> Dict[str, Any]:
    """EWMA（变量 λ、L）或 CUSUM（变量 k、h）的统计最优设计。
    目标：ARL1(δ) 最小（给 delta_hi 时取 δ 到 delta_hi 之间 8 个偏移的平均 ARL1）；约束：ARL0 ≥ arl0（罚函数）。"""
    if chart not in ("ewma", "cusum"):
        raise StatsError("统计设计目前支持 EWMA 和 CUSUM")
    delta, arl0 = float(delta), float(arl0)
    if not 0.05 <= delta <= 5:
        raise StatsError("偏移 δ 须在 0.05 到 5 之间")
    if delta_hi is not None and not delta < float(delta_hi) <= 6:
        raise StatsError("偏移范围的上端须大于 δ 且不超过 6")
    if not 20 <= arl0 <= 20000:
        raise StatsError("目标 ARL0 须在 20 到 20000 之间")
    if not 20 <= int(budget) <= MAX_EVALS_STAT:
        raise StatsError(f"统计设计的评价次数须在 20 到 {MAX_EVALS_STAT} 之间")
    shifts = _shifts(delta, delta_hi)
    if chart == "ewma":
        names, default = ["λ", "L"], {"λ": (0.02, 1.0), "L": (1.5, 3.8)}
        arl = lambda x, d: arl_ewma(x[0], x[1], d)
    else:
        names, default = ["k", "h"], {"k": (0.0, 2.0), "h": (0.5, 12.0)}
        arl = lambda x, d: arl_cusum(x[0], x[1], d)
    b = dict(default)
    for k_, v in (bounds or {}).items():
        if k_ in b and v is not None:
            lo_, hi_ = float(v[0]), float(v[1])
            if not (default[k_][0] <= lo_ < hi_ <= default[k_][1] * (1.5 if k_ == "h" else 1.0)):
                raise StatsError(f"{k_} 的范围须在 {default[k_][0]} 到 {default[k_][1]} 之内，且下限小于上限")
            b[k_] = (lo_, hi_)
    lo = [b[n][0] for n in names]
    hi = [b[n][1] for n in names]

    def objective(x: np.ndarray) -> float:
        a0 = arl(x, 0.0)
        a1 = float(np.mean([arl(x, d) for d in shifts]))
        if a0 < arl0:                               # 不满足 ARL0 约束：按差距加罚，保证不可行解总比可行解差
            return 1e4 + 1e4 * (1 - a0 / arl0) + a1
        return a1

    def fine_eval(x: Sequence[float]) -> Dict[str, float]:
        f0 = arl_fine(chart, x[0], x[1], 0.0)
        f1 = [arl_fine(chart, x[0], x[1], d) for d in shifts]
        a1 = float(np.mean([f["arl"] for f in f1]))
        e1 = float(np.mean([f["err"] for f in f1]))
        return {"arl0": f0["arl"], "arl1": a1, "err0": f0["err"], "err1": e1, "rel_err": e1 / a1 if a1 else float("inf")}

    methods = _methods(methods)
    runs = []
    for mi, mth in enumerate(methods):
        res = minimize(mth, _tracked(objective, mi, len(methods), budget, METHODS[mth]), lo, hi, budget=budget, seed=seed)
        x = res["x"]
        row = {"method": mth, "name": METHODS[mth], "evals": res["evals"], "seconds": r(res["seconds"], 3),
               "history": res["history"], "feasible": False,
               **({"surrogate": res["surrogate"]} if res.get("surrogate") else {})}
        if x is not None:
            # 报告用的设计：参数取到 4 位小数，ARL 用细网格马尔可夫链按这组取整后的参数重算，
            # 所以表里的参数代回去就能复现表里的 ARL0、ARL1（审计第 14、15 条）。
            raw_x = np.array([snap(x[0]), snap(x[1])])
            fr = fine_eval(raw_x)
            raw = {"x": {n: float(v) for n, v in zip(names, raw_x)}, "arl0": r(fr["arl0"]), "arl1": r(fr["arl1"]),
                   "feasible": fr["arl0"] >= arl0 * (1 - 1e-9), "search_objective": r(res["f"])}
            row.update({"x": raw["x"], "objective": r(fr["arl1"]), "arl0": raw["arl0"], "arl1": raw["arl1"],
                        "feasible": raw["feasible"], "markov_err": r(fr["err1"], 3), "markov_rel_err": r(fr["rel_err"], 3)})
            # 约束修复：第一个参数不变，把第二个参数（L 或 h）用细网格校准到 ARL0 = 目标，再向上取到 4 位小数。
            # 罚函数法很难正好停在约束边界上，修复后通常还能再降一点 ARL1；原始结果保留在 raw 里。
            if polish:
                try:
                    v2 = snap(calibrate_fine(chart, float(raw_x[0]), arl0), up=True)
                    if lo[1] <= v2 <= hi[1]:
                        px = np.array([raw_x[0], v2])
                        fp = fine_eval(px)
                        if fp["arl0"] >= arl0 * (1 - 1e-9) and (not raw["feasible"] or fp["arl1"] < fr["arl1"]):
                            row["raw"] = raw
                            row.update({"x": {n: float(v) for n, v in zip(names, px)}, "objective": r(fp["arl1"]),
                                        "arl0": r(fp["arl0"]), "arl1": r(fp["arl1"]), "feasible": True, "polished": True,
                                        "markov_err": r(fp["err1"], 3), "markov_rel_err": r(fp["rel_err"], 3)})
                except StatsError:
                    pass
        runs.append(row)
    feasible = [rw for rw in runs if rw["feasible"]]
    best = min(feasible, key=lambda rw: rw["objective"]) if feasible else None
    equivalence = _equivalence(runs, best, numeric_floor=1e-3)

    # 参照：按惯例取一组常用参数，校准到同一个 ARL0 再比较
    ref_fixed = 0.2 if chart == "ewma" else 0.5
    ref = None
    try:
        ref_v = snap(calibrate_fine(chart, ref_fixed, arl0), up=True)
        rx = np.array([ref_fixed, ref_v])
        fr = fine_eval(rx)
        ref = {"x": {names[0]: ref_fixed, names[1]: ref_v}, "arl0": r(fr["arl0"]), "arl1": r(fr["arl1"])}
    except StatsError:
        pass

    # ARL 曲线：最优设计与参照设计在 0–3σ 偏移上的 ARL
    grid_d = [r(v, 3) for v in np.linspace(0, 3, 25)]
    curves = []
    if best:
        bx = np.array([best["x"][n] for n in names])
        curves.append({"label": {"zh": "最优设计", "en": "Optimal design"}, "arl": [r(arl(bx, d)) for d in grid_d]})
    if ref:
        rx = np.array([ref["x"][n] for n in names])
        curves.append({"label": {"zh": "常用设计", "en": "Conventional design"}, "arl": [r(arl(rx, d)) for d in grid_d]})

    # 目标函数地形图（两维）：网格上算 log10(ARL1)，不可行区域标为空
    land = _landscape(arl, lo, hi, shifts, arl0)

    out = {"problem": "statistical", "chart": chart, "names": names, "bounds": {n: [lo[i], hi[i]] for i, n in enumerate(names)},
           "delta": delta, "delta_hi": float(delta_hi) if delta_hi is not None else None, "shifts": [r(v, 3) for v in shifts],
           "arl0_target": arl0, "runs": runs, "best": best, "reference": ref, "equivalence": equivalence,
           "markov_states": {"search": ARL_COARSE[chart], "report": ARL_FINE[chart]},
           "curve": {"delta": grid_d, "series": curves}, "landscape": land, "budget": int(budget), "seed": int(seed), "polish": bool(polish),
           "method_note": {"zh": f"ARL 用 Brook–Evans 马尔可夫链近似（零状态、渐近控制限）；搜索时 {ARL_COARSE[chart]} 个状态，"
                                 f"表中数值按显示的（4 位小数）参数用 {ARL_FINE[chart]} 个状态重算",
                           "en": f"ARL by the Brook–Evans Markov chain approximation (zero state, asymptotic limits); {ARL_COARSE[chart]} states "
                                 f"during the search, table values recomputed with {ARL_FINE[chart]} states from the displayed (4-decimal) parameters"}}
    if verify and best:
        bx = np.array([best["x"][n] for n in names])
        out["verify"] = simulate_arl(chart, bx, [0.0, delta], reps=int(verify), seed=seed)
    return out


def _equivalence(runs: List[Dict[str, Any]], best: Optional[Dict[str, Any]], numeric_floor: float = 1e-3,
                 practical: float = 0.01) -> Optional[Dict[str, Any]]:
    """各方法结果之间的差异是否超出数值误差（审计第 15 条）。
    数值容差 = max(3 × 最优设计的马尔可夫链相对误差估计, numeric_floor)；差异在容差内视为“等价”，
    在 1% 以内视为“实际意义上等价”。给每个可行的运行写上 rel_gap、equivalent。"""
    if not best:
        return None
    b = float(best["objective"])
    tol = max(3 * float(best.get("markov_rel_err") or 0.0), numeric_floor)
    tied, close = [], []
    for rw in runs:
        if not rw.get("feasible"):
            continue
        gap = (float(rw["objective"]) - b) / b if b else 0.0
        rw["rel_gap"] = r(gap, 4)
        rw["equivalent"] = gap <= tol
        rw["practically_equivalent"] = gap <= practical
        (tied if gap <= tol else close if gap <= practical else []).append(rw["method"])
    feas = [rw for rw in runs if rw.get("feasible")]
    return {"tol_numeric": r(tol, 3), "tol_practical": practical, "tied": tied, "close": close,
            "all_tied": len(tied) == len(feas) and len(feas) > 1, "n_feasible": len(feas),
            "max_gap": r(max(float(rw.get("rel_gap") or 0) for rw in feas), 4) if feas else None}


def _landscape(arl: Callable, lo: Sequence[float], hi: Sequence[float], shifts: np.ndarray, arl0: float,
               k: int = 21) -> Dict[str, Any]:
    xs, ys = np.linspace(lo[0], hi[0], k), np.linspace(lo[1], hi[1], k)
    z: List[List[Optional[float]]] = []
    feas: List[List[bool]] = []
    d_mid = float(np.mean(shifts))
    for yv in ys:
        row, frow = [], []
        for xv in xs:
            x = np.array([xv, yv])
            try:
                a0 = arl(x, 0.0)
                a1 = arl(x, d_mid)
                row.append(r(math.log10(a1), 4) if math.isfinite(a1) and a1 > 0 else None)
                frow.append(bool(a0 >= arl0))
            except StatsError:
                row.append(None)
                frow.append(False)
        z.append(row)
        feas.append(frow)
    return {"x": [r(v, 4) for v in xs], "y": [r(v, 4) for v in ys], "log10_arl1": z, "feasible": feas, "delta": r(d_mid, 3)}


def simulate_arl(chart: str, x: Sequence[float], deltas: Sequence[float], reps: int = 2000, seed: int = 1,
                 max_len: int = 200000) -> List[Dict[str, Any]]:
    """用蒙特卡洛核对马尔可夫链给出的 ARL（同样的定义：零状态、渐近控制限）。"""
    if not 100 <= reps <= 20000:
        raise StatsError("核对用的重复次数须在 100 到 20000 之间")
    marks = [arl_chain(chart, x[0], x[1], d, ARL_FINE[chart]) for d in deltas]
    if reps * max(marks) > 3e7:
        raise StatsError("蒙特卡洛核对的计算量太大（重复次数 × ARL 超过 3000 万），请减少重复次数")
    rng = np.random.default_rng(int(seed) + 7919)
    out = []
    for d in deltas:
        run = np.zeros(reps, dtype=np.int64)
        alive = np.ones(reps, bool)
        if chart == "ewma":
            lam, L = x
            h = L * math.sqrt(lam / (2 - lam))
            z = np.zeros(reps)
        else:
            k, h = x
            cp = np.zeros(reps)
            cm = np.zeros(reps)
        t = 0
        while alive.any() and t < max_len:
            t += 1
            e = rng.normal(d, 1.0, reps)
            if chart == "ewma":
                z = (1 - lam) * z + lam * e
                sig = np.abs(z) > h
            else:
                cp = np.maximum(0, cp + e - k)
                cm = np.maximum(0, cm - e - k)
                sig = (cp > h) | (cm > h)
            hit = alive & sig
            run[hit] = t
            alive &= ~sig
        run[alive] = max_len
        mean = float(run.mean())
        se = float(run.std(ddof=1) / math.sqrt(reps))
        mk = arl_chain(chart, x[0], x[1], d, ARL_FINE[chart])
        out.append({"delta": d, "arl_mc": r(mean), "se": r(se), "arl_markov": r(mk), "z": r((mean - mk) / se, 3) if se > 0 else None,
                    "reps": reps, "censored": int(alive.sum())})
    return out


# ---------------------------------------------------------------- 问题二：X̄ 图经济设计（Lorenzen–Vance）
ECON_DEFAULT = {
    "theta": 0.05,   # 每小时发生可查明原因的概率（指数分布的率）
    "delta": 2.0,    # 偏移大小（σ 的倍数）
    "E": 0.0833,     # 抽取并检测一个产品的时间（小时）
    "T0": 0.0833,    # 查找一次误报所需时间（小时）
    "T1": 1.0,       # 找到可查明原因所需时间（小时）
    "T2": 1.0,       # 修复所需时间（小时）
    "C0": 10.0,      # 受控时每小时质量损失
    "C1": 100.0,     # 失控时每小时质量损失
    "Y": 50.0,       # 每次误报的费用
    "W": 25.0,       # 查找并修复一次可查明原因的费用
    "a": 0.5,        # 每次抽样的固定费用
    "b": 0.1,        # 每个产品的检测费用
    "gamma1": 1,     # 查找原因期间是否继续生产（1 是 0 否）
    "gamma2": 1,     # 修复期间是否继续生产
}
ECON_LABELS = {
    "theta": ("可查明原因发生率 θ（每小时）", "Assignable-cause rate θ (per hour)"),
    "delta": ("偏移大小 δ（σ 的倍数）", "Shift size δ (in σ)"),
    "E": ("抽检一个产品的时间 E（小时）", "Time to sample and test one unit E (h)"),
    "T0": ("查找一次误报的时间 T0（小时）", "Time to investigate a false alarm T0 (h)"),
    "T1": ("找到可查明原因的时间 T1（小时）", "Time to find the assignable cause T1 (h)"),
    "T2": ("修复时间 T2（小时）", "Time to repair T2 (h)"),
    "C0": ("受控时每小时质量损失 C0", "Quality cost per hour in control C0"),
    "C1": ("失控时每小时质量损失 C1", "Quality cost per hour out of control C1"),
    "Y": ("每次误报的费用 Y", "Cost per false alarm Y"),
    "W": ("查找并修复一次的费用 W", "Cost to locate and repair W"),
    "a": ("每次抽样的固定费用 a", "Fixed cost per sample a"),
    "b": ("每个产品的检测费用 b", "Cost per unit sampled b"),
    "gamma1": ("查找原因时继续生产 γ1", "Production continues during search γ1"),
    "gamma2": ("修复时继续生产 γ2", "Production continues during repair γ2"),
}


def econ_cost_arl(n: float, h: float, arl0: float, arl1: float, p: Dict[str, float]) -> Dict[str, float]:
    """Lorenzen–Vance (1986) 单位时间期望费用，用控制图的 ARL0、ARL1（以样本数计）表示，适用于任何控制图。
    n 样本量、h 抽样间隔（小时）。"""
    th = p["theta"]
    e = math.exp(-th * h)
    s = e / (1 - e)                                           # 受控期间平均抽样次数
    tau = (1 - (1 + th * h) * e) / (th * (1 - e))             # 原因发生时刻在两次抽样之间的平均位置
    g1, g2 = p["gamma1"], p["gamma2"]
    out_time = -tau + n * p["E"] + h * arl1 + g1 * p["T1"] + g2 * p["T2"]
    ET = 1 / th + (1 - g1) * s * p["T0"] / arl0 - tau + n * p["E"] + h * arl1 + p["T1"] + p["T2"]
    quality = p["C0"] / th + p["C1"] * out_time
    false_alarm = s * p["Y"] / arl0
    repair = p["W"]
    sampling = (p["a"] + p["b"] * n) / h * (1 / th - tau + n * p["E"] + h * arl1 + g1 * p["T1"] + g2 * p["T2"])
    EC = quality + false_alarm + repair + sampling
    return {"cost": EC / ET, "cycle": ET, "quality": quality / ET, "false_alarm": false_alarm / ET,
            "repair": repair / ET, "sampling": sampling / ET, "arl0": arl0, "arl1": arl1,
            "false_alarms_per_cycle": s / arl0}


def econ_cost(n: float, h: float, L: float, p: Dict[str, float]) -> Dict[str, float]:
    """X̄ 图（控制限 ±L·σ/√n）的 Lorenzen–Vance 费用：ARL0 = 1/α、ARL1 = 1/(1 − β) 是精确值。"""
    alpha = float(phi(-L) * 2)
    power = float(phi(-L + p["delta"] * math.sqrt(n)) + phi(-L - p["delta"] * math.sqrt(n)))
    out = econ_cost_arl(n, h, 1 / alpha, 1 / power, p)
    out.update({"alpha": alpha, "power": power})
    return out


# 经济设计的控制图：变量名、第 3、4 个变量的默认搜索范围、搜索 / 报告用的马尔可夫链状态数
ECON_CHARTS = {
    "xbar": {"names": ["n", "h", "L"], "zh": "X̄ 图", "en": "X̄ chart"},
    "ewma": {"names": ["n", "h", "λ", "L"], "zh": "EWMA 图", "en": "EWMA chart", "p1": (0.02, 1.0), "p2": (1.5, 3.8),
             "m_search": 61, "m_report": 301},
    "cusum": {"names": ["n", "h", "k", "H"], "zh": "CUSUM 图", "en": "CUSUM chart", "p1": (0.0, 3.0), "p2": (0.5, 12.0),
              "m_search": 50, "m_report": 300},
}


def econ_eval(chart: str, x: Sequence[float], p: Dict[str, float], m: Optional[int] = None) -> Dict[str, float]:
    """按控制图计算 Lorenzen–Vance 费用。EWMA / CUSUM 的 ARL 用 Brook–Evans 马尔可夫链（零状态），
    子组均值的偏移为 δ·√n（Montgomery, Torng, Cochran & Lawrence 1995 的 EWMA 经济设计也这样处理）。"""
    n, h = float(x[0]), float(x[1])
    if chart == "xbar":
        return econ_cost(n, h, float(x[2]), p)
    spec = ECON_CHARTS[chart]
    m = m or spec["m_search"]
    a, b = float(x[2]), float(x[3])
    arl0 = arl_chain(chart, a, b, 0.0, m)
    arl1 = arl_chain(chart, a, b, p["delta"] * math.sqrt(n), m)
    if not (math.isfinite(arl0) and math.isfinite(arl1)):
        raise StatsError("ARL 无法计算")
    return econ_cost_arl(n, h, arl0, arl1, p)


def _econ_snap(chart: str, x: Sequence[float]) -> List[float]:
    """报告用的设计：n 取整，h 取 3 位小数，其余参数取 4 位小数；费用和 ARL 都按这组取整后的值重算（审计第 14 条）。"""
    out = [float(int(round(x[0]))), max(snap(float(x[1]), 3), 0.001)]
    out += [snap(float(v), 4) for v in x[2:]]
    return out


def economic_design(params: Optional[Dict[str, Any]] = None, methods: Sequence[str] = ("ga", "pso", "sa", "grid"),
                    budget: int = 600, seed: int = 1, n_max: int = 30, h_range: Sequence[float] = (0.1, 8.0),
                    L_range: Sequence[float] = (1.5, 4.0), min_arl0: Optional[float] = None,
                    max_arl1: Optional[float] = None, chart: str = "xbar",
                    p1_range: Optional[Sequence[float]] = None, p2_range: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """Lorenzen–Vance 经济设计（可加统计约束成为经济统计设计）。chart = xbar（n, h, L）、ewma（n, h, λ, L）、cusum（n, h, k, H）。
    EWMA / CUSUM 时 p1_range、p2_range 是 λ / k 与 L / H 的搜索范围（L_range 只用于 X̄ 图；EWMA / CUSUM 时若给了
    p2_range 以外的 L_range 也按 p2_range 处理）。"""
    if chart not in ECON_CHARTS:
        raise StatsError("经济设计的控制图须为 xbar、ewma 或 cusum")
    p = dict(ECON_DEFAULT)
    for k, v in (params or {}).items():
        if k not in p or v is None or v == "":
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            raise StatsError(f"参数 {k} 须为数字")
        if not math.isfinite(fv) or fv < 0:
            raise StatsError(f"参数 {k} 须为非负数")
        p[k] = fv
    if p["theta"] <= 0 or p["theta"] > 10:
        raise StatsError("θ 须在 0 到 10 之间（每小时）")
    if not 0.1 <= p["delta"] <= 6:
        raise StatsError("偏移大小须在 0.1 到 6 之间")
    p["gamma1"] = 1 if p["gamma1"] else 0
    p["gamma2"] = 1 if p["gamma2"] else 0
    n_max = int(n_max)
    if not 2 <= n_max <= 100:
        raise StatsError("样本量上限须在 2 到 100 之间")
    h_lo, h_hi = float(h_range[0]), float(h_range[1])
    if not (0.01 <= h_lo < h_hi <= 48):
        raise StatsError("抽样间隔范围须在 0.01 到 48 小时之间")
    for nm, v in (("min_arl0", min_arl0), ("max_arl1", max_arl1)):
        if v is not None and not 1 <= float(v) <= 1e6:
            raise StatsError("统计约束须在 1 到 1000000 之间")
    spec = ECON_CHARTS[chart]
    names = spec["names"]
    if chart == "xbar":
        L_lo, L_hi = float(L_range[0]), float(L_range[1])
        if not (0.5 <= L_lo < L_hi <= 6):
            raise StatsError("控制限宽度范围须在 0.5 到 6 之间")
        lo, hi, integer = [1, h_lo, L_lo], [n_max, h_hi, L_hi], [True, False, False]
        bounds_extra = {"L": [L_lo, L_hi]}
    else:
        r1 = [float(v) for v in (p1_range or spec["p1"])]
        r2 = [float(v) for v in (p2_range or spec["p2"])]
        if not (spec["p1"][0] <= r1[0] < r1[1] <= spec["p1"][1]):
            raise StatsError(f"{names[2]} 的范围须在 {spec['p1'][0]} 到 {spec['p1'][1]} 之内，且下限小于上限")
        if not (spec["p2"][0] <= r2[0] < r2[1] <= spec["p2"][1] * 1.5):
            raise StatsError(f"{names[3]} 的范围须在 {spec['p2'][0]} 到 {spec['p2'][1] * 1.5:g} 之内，且下限小于上限")
        if chart == "ewma" and r1[0] <= 0:
            raise StatsError("λ 须大于 0")
        lo, hi, integer = [1, h_lo, r1[0], r2[0]], [n_max, h_hi, r1[1], r2[1]], [True, False, False, False]
        bounds_extra = {names[2]: r1, names[3]: r2}
    m_report = spec.get("m_report")

    def penalty(c: Dict[str, float]) -> float:
        pen = 0.0
        if min_arl0 is not None and c["arl0"] < float(min_arl0):
            pen += 1 - c["arl0"] / float(min_arl0)
        if max_arl1 is not None and c["arl1"] > float(max_arl1):
            pen += c["arl1"] / float(max_arl1) - 1
        return pen

    def objective(x: np.ndarray) -> float:
        c = econ_eval(chart, x, p)
        pen = penalty(c)
        return c["cost"] * (1 + 10 * pen) + (1e3 * pen if pen else 0.0)

    def report(x: Sequence[float]) -> Dict[str, float]:
        c = econ_eval(chart, x, p, m_report)
        if chart != "xbar":          # 马尔可夫链误差估计：搜索网格与报告网格的费用差（Richardson 外推，误差 ∝ 1/m²）
            cs = econ_eval(chart, x, p)
            ms = spec["m_search"]
            c["rel_err"] = abs(c["cost"] - cs["cost"]) * ms ** 2 / (m_report ** 2 - ms ** 2) / c["cost"]
        else:
            c["rel_err"] = 0.0
        return c

    methods = _methods(methods)
    runs = []
    for mi, mth in enumerate(methods):
        res = minimize(mth, _tracked(objective, mi, len(methods), budget, METHODS[mth]), lo, hi, integer=integer,
                       budget=budget, seed=seed)
        x = res["x"]
        row = {"method": mth, "name": METHODS[mth], "evals": res["evals"], "seconds": r(res["seconds"], 3),
               "history": res["history"], "feasible": False,
               **({"surrogate": res["surrogate"]} if res.get("surrogate") else {})}
        if x is not None:
            sx = _econ_snap(chart, x)
            try:
                c = report(sx)
            except StatsError:
                runs.append(row)
                continue
            ok = (min_arl0 is None or c["arl0"] >= float(min_arl0) * (1 - 1e-9)) and \
                 (max_arl1 is None or c["arl1"] <= float(max_arl1) * (1 + 1e-9))
            xd = {nm: (int(v) if nm == "n" else v) for nm, v in zip(names, sx)}
            row.update({"x": xd, "objective": r(c["cost"], 8), "arl0": r(c["arl0"], 8), "arl1": r(c["arl1"], 8),
                        "feasible": ok, "search_objective": r(res["f"]), "markov_rel_err": r(c["rel_err"], 3)})
        runs.append(row)
    feasible = [rw for rw in runs if rw["feasible"]]
    best = min(feasible, key=lambda rw: rw["objective"]) if feasible else None
    equivalence = _equivalence(runs, best, numeric_floor=1e-4 if chart == "xbar" else 1e-3)
    detail = None
    sens = None
    if best:
        bx = [best["x"][nm] for nm in names]
        c = report(bx)
        detail = {k: r(v, 8) for k, v in c.items()}
        # 灵敏度：其余变量固定在最优值时，费用随 h、随 n 的变化（EWMA / CUSUM 用搜索网格的马尔可夫链）
        hs = np.linspace(h_lo, h_hi, 40)
        ns = list(range(1, n_max + 1))
        sens = {"h": [r(v, 4) for v in hs], "cost_h": [r(econ_eval(chart, [bx[0], v] + bx[2:], p)["cost"]) for v in hs],
                "n": ns, "cost_n": [r(econ_eval(chart, [v, bx[1]] + bx[2:], p)["cost"]) for v in ns]}
    # 参照：X̄ 图 n=5、h=1、L=3；EWMA λ=0.2、CUSUM k=0.5，第二个参数校准到 ARL0 ≈ 370（细网格）
    ref = None
    if 5 <= n_max and h_lo <= 1 <= h_hi:
        if chart == "xbar":
            rx = [5, 1.0, 3.0]
        else:
            a = 0.2 if chart == "ewma" else 0.5
            rx = [5, 1.0, a, snap(calibrate_fine(chart, a, 370.0), up=True)]
        rc = report(rx)
        ref = {"x": {nm: v for nm, v in zip(names, rx)}, "cost": r(rc["cost"], 8), "arl0": r(rc["arl0"]), "arl1": r(rc["arl1"])}
    note_zh = "Lorenzen–Vance（1986）单位时间期望费用模型，假定过程失控后保持偏移直到修复"
    note_en = "Lorenzen–Vance (1986) expected cost per hour; the shift persists until repair"
    if chart != "xbar":
        note_zh += f"；ARL 用马尔可夫链（零状态，搜索时 {spec['m_search']} 个状态，表中按显示的参数用 {m_report} 个状态重算）"
        note_en += f"; ARLs by Markov chain (zero state; {spec['m_search']} states during the search, table values recomputed " \
                   f"with {m_report} states from the displayed parameters)"
    return {"problem": "economic", "chart": chart, "chart_name": {"zh": spec["zh"], "en": spec["en"]}, "names": names, "params": p,
            "labels": {k: {"zh": v[0], "en": v[1]} for k, v in ECON_LABELS.items()},
            "bounds": dict({"n": [1, n_max], "h": [h_lo, h_hi]}, **bounds_extra),
            "constraints": {"min_arl0": min_arl0, "max_arl1": max_arl1}, "runs": runs, "best": best, "equivalence": equivalence,
            "detail": detail, "sensitivity": sens, "reference": ref, "budget": int(budget), "seed": int(seed),
            "method_note": {"zh": note_zh, "en": note_en}}


def _methods(methods: Sequence[str]) -> List[str]:
    if isinstance(methods, str):
        methods = [methods]
    ms = [m for m in methods if m in METHODS]
    if not ms or len(ms) != len(list(methods)):
        raise StatsError("请选择至少一种有效的优化方法（ga、pso、sa、grid、bo、ga_gp、pso_gp）")
    return list(dict.fromkeys(ms))
