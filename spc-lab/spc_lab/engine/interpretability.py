"""方法设计 → 可解释性：检查一个监控统计量能不能按变量分解，并把统计量拆成每个变量的贡献。

统计量看成整条观测路径 X（T×p，已减去在控均值）的函数 S_t(X)。“去掉变量 j”= 把它整段换成在控均值 0。
记 q(X) = S(X) − S(0)（基准是全部变量都在控时的值）。

检查（在模拟的在控和偏移路径上数值验证，不靠读公式）
- 精确可加：q(X) = Σⱼ q(X⁽ʲ⁾)，X⁽ʲ⁾ 只保留变量 j。这时每个变量的贡献唯一、精确。
- 二次型：q(aX) = a²q(X) 且 q(X+Y) + q(X−Y) = 2q(X) + 2q(Y)（平行四边形律）。T²、MEWMA 都是。
  这时 q = Σᵢⱼ Bᵢⱼ，把交叉项 2Bᵢⱼ 平分给 i 和 j 得到的贡献加起来正好等于 q，并且就是 Shapley 值。
- 无记忆：S_t 只取决于当前观测 x_t。无记忆的二次型还可以做 MYT 分解（Mason, Tracy & Young 1995）。
- 一般情况：Shapley 值（Lundberg & Lee 2017 的 SHAP 思想；基准 = 在控均值）。变量不超过 10 个时
  枚举全部 2ᵖ 个子集，精确；更多时用随机排列抽样，近似，并给出蒙特卡洛标准误。

诚实的标注：“精确”指贡献加起来正好等于统计量；除“精确可加”外，每个变量分到多少还取决于所选的分配规则
（Shapley 平分交互、MYT 依赖变量顺序），不是唯一的“真相”。
"""
from __future__ import annotations

import itertools
import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from . import custom_stat as cs

MAX_P = 20
EXACT_SHAPLEY_P = 10
TOL_EXACT = 1e-6     # 相对误差低于它算“精确”（只差浮点舍入）
TOL_APPROX = 0.05    # 低于它算“近似可加”


class InterpretError(ValueError):
    """中文说明，直接显示给用户。"""


# ====================================================================== 统计量函数
class StatFn:
    """把自定义统计量包装成 f(X) → (n, T)，X 形状 (n, T, p)。"""

    def __init__(self, defn: Dict[str, Any], p: int, cov: np.ndarray, given: Optional[Dict[str, Any]] = None):
        if p < 2:
            raise InterpretError("单变量统计量没有可以按变量拆分的部分；可解释性分解需要至少 2 个变量")
        if p > MAX_P:
            raise InterpretError(f"变量最多 {MAX_P} 个")
        try:
            self.comp = cs.compile_definition(defn)
            self.pvals = cs.param_values(self.comp, given)
        except cs.CustomStatError as e:
            raise InterpretError(str(e))
        self.direction = defn.get("direction", "upper")
        self.p = p
        self.ctx = cs.Ctx(p, cov)
        self.calls = 0

    def __call__(self, X: np.ndarray, chunk: int = 512) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        out = np.empty(X.shape[:2])
        for i in range(0, X.shape[0], chunk):
            try:
                out[i:i + chunk] = cs.run_on_array(self.comp, X[i:i + chunk], self.pvals, self.ctx, self.direction)
            except cs.CustomStatError as e:
                raise InterpretError(str(e))
        self.calls += X.shape[0]
        return out


def cs_cov(p: int, corr: float) -> np.ndarray:
    return np.full((p, p), float(corr)) + (1 - float(corr)) * np.eye(p)


def simulate(p: int, corr: float, T: int, tau: int, shift_vars: Sequence[int], delta: float, seed: int,
             n: int = 1) -> np.ndarray:
    """n 条 p 元正态路径（等相关 corr），第 tau 步（从 1 数）起 shift_vars 上的均值偏移 delta 个标准差。"""
    rng = np.random.default_rng(int(seed))
    L = np.linalg.cholesky(cs_cov(p, corr))
    X = rng.standard_normal((n, T, p)) @ L.T
    if delta and len(shift_vars):
        X[:, max(0, tau - 1):, list(shift_vars)] += float(delta)
    return X


def _mask(X: np.ndarray, keep: Sequence[int]) -> np.ndarray:
    Y = np.zeros_like(X)
    k = list(keep)
    Y[..., k] = X[..., k]
    return Y


def _rel(err: np.ndarray, scale: float) -> float:
    return float(np.quantile(np.abs(err), 0.99) / scale) if err.size else 0.0


# ====================================================================== 检查
def check(f: StatFn, seed: int = 20261217, n: int = 12, T: int = 80) -> Dict[str, Any]:
    p = f.p
    rng = np.random.default_rng(seed)
    X = simulate(p, 0.0, T, 1, [], 0.0, seed, n) @ np.linalg.cholesky(np.linalg.inv(f.ctx.Sinv)).T
    half = n // 2
    for i in range(half, n):  # 一半路径加上随机变量上的偏移
        vars_ = rng.choice(p, size=rng.integers(1, min(3, p) + 1), replace=False)
        X[i, T // 2:, vars_] += rng.choice([-2.0, 2.0], size=len(vars_))[:, None]
    Y = simulate(p, 0.0, T, 1, [], 0.0, seed + 1, n) @ np.linalg.cholesky(np.linalg.inv(f.ctx.Sinv)).T
    f0 = f(np.zeros((1, T, p)))
    fX = f(X)
    q = fX - f0
    scale = float(np.std(fX[:half])) or float(np.std(fX)) or 1.0
    # 可加
    singles = f(np.concatenate([_mask(X, [j]) for j in range(p)])).reshape(p, n, T) - f0
    add_err = _rel(q - singles.sum(axis=0), scale)
    # 二次型
    q2 = f(2 * X) - f0
    hom_err = _rel(q2 - 4 * q, 4 * scale)
    qp, qm, qy = f(X + Y) - f0, f(X - Y) - f0, f(Y) - f0
    par_err = _rel(qp + qm - 2 * q - 2 * qy, scale)
    quad_err = max(hom_err, par_err)
    # 无记忆
    ts = sorted({1, T // 3, T // 2 + 1, T - 1})
    cur = np.stack([f(X[:, t:t + 1])[:, 0] for t in ts], axis=1)
    mem_err = _rel(fX[:, ts] - cur, scale)
    memoryless = mem_err < TOL_EXACT
    additive = add_err < TOL_EXACT
    quadratic = quad_err < TOL_EXACT
    if additive:
        cls = "additive"
    elif quadratic:
        cls = "quadratic"
    elif add_err < TOL_APPROX:
        cls = "approx_additive"
    else:
        cls = "general"
    methods = recommended_methods(cls, memoryless, p)
    return {"class": cls, "memoryless": bool(memoryless), "p": p,
            "errors": {"additive": add_err, "quadratic": quad_err, "homogeneity": hom_err,
                       "parallelogram": par_err, "memoryless": mem_err},
            "methods": methods, "default_method": methods[0]["key"], "verdict": verdict(cls, memoryless, add_err),
            "n_paths": n, "length": T}


def recommended_methods(cls: str, memoryless: bool, p: int) -> List[Dict[str, Any]]:
    shap_exact = p <= EXACT_SHAPLEY_P
    shap = {"key": "shapley", "exact": shap_exact,
            "label": "Shapley 值" + ("（枚举全部子集，精确）" if shap_exact else "（随机排列抽样，近似）"),
            "note": "贡献加起来等于统计量减去在控基准；交互部分在变量间平分，份额取决于这个规则。"
            + ("" if shap_exact else f"变量超过 {EXACT_SHAPLEY_P} 个，用抽样估计，有蒙特卡洛误差。")}
    out: List[Dict[str, Any]] = []
    if cls == "additive":
        out.append({"key": "additive", "exact": True, "label": "直接按变量拆分（精确，唯一）",
                    "note": "统计量本来就是每个变量一项的和，每个变量的贡献唯一确定。"})
    if cls == "approx_additive":
        out.append({"key": "additive", "exact": False, "label": "按变量拆分（近似，余下部分单列）",
                    "note": "各变量单独的贡献加起来和统计量只差一点，差的部分作为“交互/未分配”单独画出。"})
    if cls == "quadratic":
        out.append({"key": "quadratic", "exact": True, "label": "二次型分解（交叉项平分，精确求和）",
                    "note": "统计量是观测的二次型，交叉项平分给两个变量；结果与 Shapley 值相同，只要 p(p+1)/2 次计算。"})
        if memoryless:
            out.append({"key": "myt", "exact": True, "label": "MYT 分解（精确求和，依赖变量顺序）",
                        "note": "Mason–Tracy–Young：第 j 项是已知前面变量时 xⱼ 的条件异常程度；换一个顺序结果不同。"})
    out.append(shap)
    if cls == "general":
        out.append({"key": "additive", "exact": False, "label": "只看各变量单独的作用（不含交互）",
                    "note": "每个变量单独偏离时统计量升高多少；加起来一般不等于统计量，差额单列为“交互/未分配”。"})
    return out


def verdict(cls: str, memoryless: bool, add_err: float) -> str:
    mem = "只取决于当前观测" if memoryless else "带记忆（取决于过去的观测）"
    if cls == "additive":
        return f"可以精确按变量分解：统计量就是每个变量一项的和，{mem}。"
    if cls == "quadratic":
        return (f"统计量是观测的二次型，{mem}：不能直接按变量相加，但交叉项平分后的分解加起来精确等于统计量"
                + ("；也可以做 MYT 分解。" if memoryless else "。MYT 分解只适用于无记忆的情况，这里不提供。"))
    if cls == "approx_additive":
        return f"近似可加（各变量单独作用之和与统计量相差约 {add_err:.1%}），{mem}；差额作为交互单独列出。"
    return (f"不能按变量直接相加（相差约 {add_err:.0%}），{mem}：建议用 Shapley 值，加起来等于统计量，"
            "但每个变量的份额取决于分配规则。")


# ====================================================================== 分解
def decompose(f: StatFn, X: np.ndarray, method: str, order: Optional[Sequence[int]] = None,
              n_perm: int = 64, seed: int = 1) -> Dict[str, Any]:
    """X：一条路径 (T, p)。返回 {stat, base, contrib (T,p), residual (T,), method, exact, se?}。"""
    T, p = X.shape
    X1 = X[None]
    f0 = f(np.zeros((1, T, p)))[0]
    s = f(X1)[0]
    q = s - f0
    out: Dict[str, Any] = {"stat": s, "base": f0, "method": method}
    if method == "additive":
        C = (f(np.concatenate([_mask(X1, [j]) for j in range(p)]))[:, :] - f0).T
        out.update(contrib=C, exact=False)
    elif method == "quadratic":
        singles = f(np.concatenate([_mask(X1, [j]) for j in range(p)])) - f0
        pairs = list(itertools.combinations(range(p), 2))
        B = np.zeros((p, p, T))
        for j in range(p):
            B[j, j] = singles[j]
        if pairs:
            both = f(np.concatenate([_mask(X1, [i, j]) for i, j in pairs])) - f0
            for k, (i, j) in enumerate(pairs):
                B[i, j] = B[j, i] = 0.5 * (both[k] - singles[i] - singles[j])
        out.update(contrib=B.sum(axis=0).T, exact=True)
    elif method == "shapley":
        if p <= EXACT_SHAPLEY_P:
            out.update(contrib=_shapley_exact(f, X1, f0), exact=True)
        else:
            C, se = _shapley_perm(f, X1, f0, n_perm, seed)
            out.update(contrib=C, exact=False, se=se, n_perm=n_perm)
    elif method == "myt":
        C, o = _myt(f, X, f0, order)
        out.update(contrib=C, exact=True, order=o)
    else:
        raise InterpretError("分解方法须为 additive、quadratic、shapley 或 myt")
    out["residual"] = q - out["contrib"].sum(axis=1)
    if method == "additive":   # 只有余下部分在浮点误差以内，才算精确
        out["exact"] = bool(np.max(np.abs(out["residual"])) <= 1e-8 * max(1.0, float(np.max(np.abs(q)))))
    return out


def _shapley_exact(f: StatFn, X1: np.ndarray, f0: np.ndarray) -> np.ndarray:
    T, p = X1.shape[1:]
    subsets = np.arange(1 << p)
    bits = (subsets[:, None] >> np.arange(p)) & 1                       # (2^p, p)
    Xs = X1 * bits[:, None, :]                                          # (2^p, T, p)
    v = f(Xs) - f0                                                       # (2^p, T)
    size = bits.sum(axis=1)
    w = np.array([math.factorial(k) * math.factorial(p - k - 1) / math.factorial(p) for k in range(p)])
    C = np.zeros((T, p))
    for j in range(p):
        without = subsets[bits[:, j] == 0]
        C[:, j] = (w[size[without]][:, None] * (v[without | (1 << j)] - v[without])).sum(axis=0)
    return C


def _shapley_perm(f: StatFn, X1: np.ndarray, f0: np.ndarray, n_perm: int, seed: int):
    T, p = X1.shape[1:]
    rng = np.random.default_rng(seed)
    samples = np.zeros((n_perm, T, p))
    for m in range(n_perm):
        perm = rng.permutation(p)
        masks = np.zeros((p + 1, 1, p))
        for k in range(1, p + 1):
            masks[k, 0, perm[:k]] = 1
        v = f(X1 * masks) - f0                                           # (p+1, T)
        samples[m][:, perm] = (v[1:] - v[:-1]).T
    C = samples.mean(axis=0)
    se = samples.std(axis=0, ddof=1) / math.sqrt(n_perm) if n_perm > 1 else np.zeros_like(C)
    return C, se


def _myt(f: StatFn, X: np.ndarray, f0: np.ndarray, order: Optional[Sequence[int]]):
    """无记忆二次型 q(x) = xᵀMx：用单步路径极化得到 M，再按变量顺序做 MYT 条件分解。"""
    T, p = X.shape
    E = np.eye(p)
    unit = f(E[:, None, :]) - f0[0]
    pairs = list(itertools.combinations(range(p), 2))
    M = np.diag(unit[:, 0])
    if pairs:
        both = f(np.stack([E[i] + E[j] for i, j in pairs])[:, None, :]) - f0[0]
        for k, (i, j) in enumerate(pairs):
            M[i, j] = M[j, i] = 0.5 * (both[k, 0] - unit[i, 0] - unit[j, 0])
    try:
        np.linalg.cholesky(M)
    except np.linalg.LinAlgError:
        raise InterpretError("这个二次型不是正定的，不能做 MYT 分解；请改用二次型分解或 Shapley 值")
    o = list(range(p)) if order is None else [int(j) for j in order]
    if sorted(o) != list(range(p)):
        raise InterpretError("变量顺序须是全部变量的一个排列")
    S = np.linalg.inv(M)
    C = np.zeros((T, p))
    for k, j in enumerate(o):
        prev = o[:k]
        if prev:
            Spp = S[np.ix_(prev, prev)]
            r = np.linalg.solve(Spp, S[prev, j])
            mean = X[:, prev] @ r
            var = S[j, j] - S[j, prev] @ r
        else:
            mean, var = 0.0, S[j, j]
        C[:, j] = (X[:, j] - mean) ** 2 / var
    return C, o


# ====================================================================== 控制限（近似）
def approx_h(f: StatFn, cov: np.ndarray, arl0: float, seed: int = 7, n: int = 200, T: int = 300,
             burn: int = 50) -> float:
    """按单点超限概率 1/ARL₀ 取在控统计量的分位数。带记忆的统计量各时刻相关，所以这只是近似，
    正式的控制限请在“仿真实验”里按目标 ARL₀ 校准后填进来。"""
    rng = np.random.default_rng(seed)
    X = rng.standard_normal((n, T, f.p)) @ np.linalg.cholesky(cov).T
    s = f(X)[:, burn:].ravel()
    return float(np.quantile(s, 1 - 1 / float(arl0)))
