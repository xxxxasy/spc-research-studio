"""方差分析（一般线性模型，第 7 批）：一到三个因子，可含交互作用；调整平方和（第 III 类）；Tukey 多重比较。

- 因子用效应编码（和为零），完整模型用最小二乘拟合。每一项的调整平方和 = 去掉这一项后残差平方和的增加，
  平衡数据时与经典方差分析表一致，不平衡数据时用“调整平方和”（III 型）。
- 交互作用要求每个组合都有数据；有空缺时提示去掉交互作用。
- Tukey 多重比较用学生化极差分布，自己数值积分实现（不用 scipy），组大小不等时为 Tukey–Kramer。
  比较用各水平的最小二乘均值（LS-means，完整模型对其余因子各水平等权平均的预测值）及其标准误
  √(L(X'X)⁻¹L'·MSE)，与 III 型平方和检验的是同一组边际均值；平衡数据和单因子时它就是原始均值。
"""
from __future__ import annotations

import itertools
import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._util import StatsError, r
from .dist import chi2_ppf, f_sf
from .optimize import phi

MAX_LEVELS = 50
MAX_ROWS = 20000


# ---------------------------------------------------------------- 学生化极差分布
_Z = np.linspace(-8.5, 8.5, 341)
_DZ = _Z[1] - _Z[0]
_PDF_Z = np.exp(-_Z ** 2 / 2) / math.sqrt(2 * math.pi)
_CDF_Z = phi(_Z)


def _prange(w: np.ndarray, k: int) -> np.ndarray:
    """k 个独立标准正态的极差小于 w 的概率（w 为数组）。"""
    w = np.atleast_1d(np.asarray(w, float))
    inner = np.clip(_CDF_Z[:, None] - phi(_Z[:, None] - w[None, :]), 0, 1) ** (k - 1)
    vals = k * np.sum(_PDF_Z[:, None] * inner, axis=0) * _DZ
    return np.clip(np.where(w <= 0, 0.0, vals), 0, 1)


def ptukey(q: float, k: int, df: float) -> float:
    """学生化极差 Q = 极差 / s 的分布函数，s² 的自由度为 df（df ≥ 1e5 时按无穷大处理）。"""
    if q <= 0:
        return 0.0
    if k < 2:
        raise StatsError("比较的组数至少为 2")
    if df >= 1e5:
        return float(_prange(np.array([q]), k)[0])
    # 对 s 的积分在 u = log s 上做：df 很小时 s 的密度在 0 附近不衰减，均匀网格在那里点太少（df=1 时 q 偏 0.4%）
    # 积分下限也取 s 的 1e-12 分位数（以前固定为 1e-8：df 大时 s 集中在 1 附近、宽约 1/√(2df)，
    # 401 个点几乎都落在密度为 0 的地方，df ≈ 500–1e5 时 ptukey 绝对误差达 1e-4 到 0.99，见 论文证据/算法核对/stats）
    smax = math.sqrt(float(chi2_ppf(1 - 1e-12, df)) / df)
    smin = max(1e-8, math.sqrt(float(chi2_ppf(1e-12, df)) / df))
    u = np.linspace(math.log(smin), math.log(smax), 401)
    s = np.exp(u)
    logf = (df / 2) * math.log(df) - math.lgamma(df / 2) - (df / 2 - 1) * math.log(2) + (df - 1) * np.log(s) - df * s ** 2 / 2
    f = np.exp(logf) * s                        # ds = s du
    vals = _prange(q * s, k)
    tz = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
    return float(min(1.0, tz(f * vals, u)))


def qtukey(p: float, k: int, df: float) -> float:
    if not 0 < p < 1:
        raise StatsError("概率须在 0 到 1 之间")
    lo, hi = 0.0, 50.0
    flo, fhi = -p, 1 - p
    side = 0
    for _ in range(80):      # 试位法（Illinois 改进），区间太宽时先二分
        mid = 0.5 * (lo + hi) if hi - lo > 4 else hi - fhi * (hi - lo) / (fhi - flo)
        fm = ptukey(mid, k, df) - p
        if abs(fm) < 1e-8 or hi - lo < 1e-6:
            return mid
        if fm < 0:
            lo, flo = mid, fm
            if side == -1:
                fhi *= 0.5
            side = -1
        else:
            hi, fhi = mid, fm
            if side == 1:
                flo *= 0.5
            side = 1
    return 0.5 * (lo + hi)


# ---------------------------------------------------------------- 一般线性模型
def _effect_cols(codes: np.ndarray, L: int) -> np.ndarray:
    """效应编码：L 个水平 → L−1 列；最后一个水平取 −1。"""
    M = np.zeros((codes.size, L - 1))
    for j in range(L - 1):
        M[:, j] = (codes == j).astype(float) - (codes == L - 1).astype(float)
    return M


def _sse(X: np.ndarray, y: np.ndarray) -> Tuple[float, int, np.ndarray]:
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ beta
    rank = np.linalg.matrix_rank(X)
    return float(e @ e), int(rank), beta


def anova_glm(y: Any, factors: "OrderedDict[str, Sequence[Any]]", interactions: str = "two",
              alpha: float = 0.05, tukey: bool = True) -> Dict[str, Any]:
    """interactions：none（只要主效应）、two（主效应 + 两两交互）、all（含三阶交互）。"""
    y = np.asarray(y, dtype=float)
    names = list(factors.keys())
    if not 1 <= len(names) <= 3:
        raise StatsError("因子须为 1 到 3 个")
    if len(set(names)) != len(names):
        raise StatsError("因子不能重复")
    if interactions not in ("none", "two", "all"):
        raise StatsError("交互作用须为 none、two 或 all")
    if not 0 < alpha < 0.5:
        raise StatsError("显著性水平须在 0 到 0.5 之间")
    n0 = y.size
    if n0 > MAX_ROWS:
        raise StatsError(f"最多 {MAX_ROWS} 行")
    for nm in names:
        if len(factors[nm]) != n0:
            raise StatsError("响应列和因子列的长度须相同")
    keep = np.array([math.isfinite(y[i]) and all(factors[nm][i] is not None and factors[nm][i] != "" for nm in names)
                     for i in range(n0)])
    y = y[keep]
    labs = {nm: [factors[nm][i] for i in range(n0) if keep[i]] for nm in names}
    n = y.size
    levels = {nm: list(OrderedDict.fromkeys(labs[nm])) for nm in names}
    codes = {}
    for nm in names:
        L = len(levels[nm])
        if L < 2:
            all_lv = list(OrderedDict.fromkeys(v for v in factors[nm] if v is not None and v != ""))
            if n0 > n and len(all_lv) >= 2:
                raise StatsError(f"去掉缺失值后（{n0} 行中去掉了 {n0 - n} 行），因子「{nm}」只剩 1 个水平"
                                 f"（「{levels[nm][0] if levels[nm] else ''}」），无法比较；原数据里有 {len(all_lv)} 个水平")
            raise StatsError(f"因子「{nm}」只有 1 个水平")
        if L > MAX_LEVELS:
            raise StatsError(f"因子「{nm}」有 {L} 个水平，超过 {MAX_LEVELS} 个，请检查是否选了数值测量列")
        idx = {v: i for i, v in enumerate(levels[nm])}
        codes[nm] = np.array([idx[v] for v in labs[nm]])

    terms: List[Tuple[str, ...]] = [(nm,) for nm in names]
    if interactions in ("two", "all") and len(names) >= 2:
        terms += list(itertools.combinations(names, 2))
    if interactions == "all" and len(names) == 3:
        terms.append(tuple(names))
    cols = {(nm,): _effect_cols(codes[nm], len(levels[nm])) for nm in names}
    for t in terms:
        if len(t) > 1:
            mats = [cols[(nm,)] for nm in t]
            M = mats[0]
            for B in mats[1:]:
                M = np.einsum("ij,ik->ijk", M, B).reshape(n, -1)
            cols[t] = M
    # 交互作用需要每个组合都有数据
    for t in terms:
        if len(t) > 1:
            combos = {tuple(codes[nm][i] for nm in t) for i in range(n)}
            need = int(np.prod([len(levels[nm]) for nm in t]))
            if len(combos) < need:
                raise StatsError(f"「{' × '.join(t)}」有 {need - len(combos)} 个组合没有数据，无法估计这个交互作用；请去掉交互作用")
    X = np.column_stack([np.ones(n)] + [cols[t] for t in terms])
    p_full = X.shape[1]
    if n <= p_full:
        raise StatsError(f"数据只有 {n} 行，模型有 {p_full} 个参数，没有剩余自由度估计误差；请减少交互作用或增加重复")
    sse, rank, beta = _sse(X, y)
    if rank < p_full:
        raise StatsError("设计矩阵不满秩（因子之间完全混杂），请检查因子列")
    df_e = n - p_full
    mse = sse / df_e
    sst = float(np.sum((y - y.mean()) ** 2))
    if sst <= 0:
        raise StatsError("响应值全都相同，无法分析")

    table = []
    start = 1
    spans = {}
    for t in terms:
        w = cols[t].shape[1]
        spans[t] = (start, start + w)
        start += w
    for t in terms:
        a, b = spans[t]
        Xr = np.delete(X, list(range(a, b)), axis=1)
        sse_r, _, _ = _sse(Xr, y)
        ss = max(0.0, sse_r - sse)
        df = b - a
        ms = ss / df
        f = ms / mse if mse > 0 else float("inf")
        pv = float(f_sf(f, df, df_e)) if mse > 0 else 0.0
        table.append({"source": " × ".join(t), "term": list(t), "df": df, "ss": r(ss), "ms": r(ms), "f": r(f), "p": r(pv, 4),
                      "significant": bool(pv < alpha)})
    ss_model = sst - sse
    table.append({"source": "误差", "source_en": "Error", "df": df_e, "ss": r(sse), "ms": r(mse)})
    table.append({"source": "合计", "source_en": "Total", "df": n - 1, "ss": r(sst)})

    fitted = X @ beta
    resid = y - fitted
    H_diag = np.einsum("ij,ij->i", X @ np.linalg.pinv(X.T @ X), X)
    lev_ok = H_diag < 1 - 1e-10
    press = float(np.sum((resid[lev_ok] / (1 - H_diag[lev_ok])) ** 2)) if lev_ok.all() else None
    std_resid = resid / np.sqrt(mse * np.clip(1 - H_diag, 1e-12, None))
    r2 = ss_model / sst
    r2_adj = 1 - (sse / df_e) / (sst / (n - 1))
    r2_pred = 1 - press / sst if press is not None else None

    # 各因子水平均值与 Tukey 比较（Tukey–Kramer，基于最小二乘均值）
    XtXi = np.linalg.inv(X.T @ X)
    effects = []
    for nm in names:
        lv = levels[nm]
        k = len(lv)
        a0, b0 = spans[(nm,)]
        # 效应编码下，对其余因子各水平等权平均时，其余主效应列与含其余因子的交互列的平均都是 0，
        # 所以第 i 个水平的最小二乘均值 = 截距 + 该因子第 i 个水平的效应编码 · 系数。
        Lm = np.zeros((k, p_full))
        Lm[:, 0] = 1.0
        Lm[:, a0:b0] = _effect_cols(np.arange(k), k)
        ls = Lm @ beta
        ls_se = np.sqrt(np.clip(np.einsum("ij,jk,ik->i", Lm, XtXi, Lm) * mse, 0, None))
        rows = []
        for i, v in enumerate(lv):
            g = y[codes[nm] == i]
            rows.append({"level": str(v), "n": int(g.size), "mean": r(g.mean()), "sd": r(g.std(ddof=1)) if g.size > 1 else None,
                         "ls_mean": r(float(ls[i])), "ls_se": r(float(ls_se[i]))})
        item = {"factor": nm, "levels": rows}
        if tukey and k >= 2:
            qcrit = qtukey(1 - alpha, k, df_e)
            pairs = []
            for i, j in itertools.combinations(range(k), 2):
                Ld = Lm[j] - Lm[i]
                d = float(ls[j] - ls[i])
                se = math.sqrt(max(0.0, float(Ld @ XtXi @ Ld) * mse / 2))
                q = abs(d) / se if se > 0 else float("inf")
                pv = 1 - ptukey(q, k, df_e) if math.isfinite(q) else 0.0
                pairs.append({"a": str(lv[i]), "b": str(lv[j]), "diff": r(d), "lower": r(d - qcrit * se), "upper": r(d + qcrit * se),
                              "p": r(max(0.0, pv), 4), "significant": bool(pv < alpha)})
            item["tukey"] = {"q_crit": r(qcrit, 5), "pairs": pairs, "basis": "ls_means",
                             "groups": _letters([float(v) for v in ls], pairs, lv)}
        effects.append(item)

    inter_plot = None
    if len(names) >= 2:
        a, b = names[0], names[1]
        grid = []
        for i in range(len(levels[a])):
            row_ = []
            for j in range(len(levels[b])):
                g = y[(codes[a] == i) & (codes[b] == j)]
                row_.append(r(g.mean()) if g.size else None)
            grid.append(row_)
        inter_plot = {"x": a, "trace": b, "x_levels": [str(v) for v in levels[a]], "trace_levels": [str(v) for v in levels[b]],
                      "means": grid}
    cell_n = {}
    for i in range(n):
        key = tuple(int(codes[nm][i]) for nm in names)
        cell_n[key] = cell_n.get(key, 0) + 1
    balanced = len(set(cell_n.values())) == 1 and len(cell_n) == int(np.prod([len(levels[nm]) for nm in names]))
    cap = 5000
    return {
        "factors": names, "levels": {nm: [str(v) for v in levels[nm]] for nm in names}, "interactions": interactions,
        "alpha": alpha, "n": int(n), "n_dropped": int(n0 - n), "balanced": balanced,
        "table": table, "s": r(math.sqrt(mse)), "r2": r(r2, 5), "r2_adj": r(r2_adj, 5),
        "r2_pred": r(r2_pred, 5) if r2_pred is not None else None, "df_error": df_e, "mse": r(mse),
        "effects": effects, "interaction_plot": inter_plot,
        "fitted": [r(v) for v in fitted[:cap]], "residuals": [r(v) for v in resid[:cap]],
        "std_residuals": [r(v, 4) for v in std_resid[:cap]],
        "n_large_resid": int(np.sum(np.abs(std_resid) > 2)), "max_abs_std_resid": r(float(np.max(np.abs(std_resid))), 4),
    }


def _letters(means: Sequence[float], pairs: List[Dict[str, Any]], levels: Sequence[Any]) -> List[Dict[str, Any]]:
    """分组字母：共享同一字母的水平之间差异不显著（按均值从大到小）。"""
    k = len(means)
    order = sorted(range(k), key=lambda i: -means[i])
    lv = [str(v) for v in levels]
    sig = set()
    for pr in pairs:
        if pr["significant"]:
            a, b = lv.index(pr["a"]), lv.index(pr["b"])
            sig.add((a, b))
            sig.add((b, a))
    groups: List[List[int]] = []
    for s_ in range(k):
        g = [order[s_]]
        for t in range(s_ + 1, k):
            if all((order[t], m) not in sig for m in g):
                g.append(order[t])
            else:
                break
        if not any(set(g) <= set(h) for h in groups):
            groups.append(g)
    letters = {i: "" for i in range(k)}
    for gi, g in enumerate(groups):
        ch = chr(ord("A") + gi) if gi < 26 else "*"
        for i in g:
            letters[i] += ch
    return [{"level": lv[i], "mean": r(means[i]), "group": letters[i]} for i in order]
