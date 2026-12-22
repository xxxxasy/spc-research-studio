"""测量系统分析（第 7 批）：交叉型量具 R&R（方差分析法），并给出均值—极差图所需的数据。

按 AIAG《测量系统分析》第 4 版的方差分析法：
- 双因子方差分析（零件、操作员、交互作用，随机效应）。零件、操作员的 F 检验以交互作用均方为分母。
- 交互作用的 p 值大于 alpha_int（默认 0.25）时，把交互作用并入重复性误差，重做不含交互作用的表。
- 方差分量由期望均方解出，负值记为 0。
- %研究变异 = 各分量标准差 / 总标准差；研究变异 = k·σ（k 默认 6，也常用 5.15）；
  %公差 = k·σ / 公差；可区分类别数 ndc = ⌊√2 · σ零件 / σ量具⌋。
要求平衡设计：每个零件 × 操作员组合的重复测量次数相同且 ≥ 2。
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ._util import StatsError, r
from .constants import A2 as _A2, D3 as _D3, D4 as _D4, TABLE_MAX
from .dist import f_sf

def _levels(v: Sequence[Any]) -> List[Any]:
    return list(OrderedDict.fromkeys(v))


def gauge_rr(y: Any, part: Sequence[Any], operator: Sequence[Any], tolerance: Optional[float] = None,
             k: float = 6.0, alpha_int: float = 0.25, process_sd: Optional[float] = None) -> Dict[str, Any]:
    y = np.asarray(y, dtype=float)
    if not (len(y) == len(part) == len(operator)):
        raise StatsError("测量值、零件、操作员三列长度须相同")
    keep = [i for i in range(len(y)) if math.isfinite(y[i]) and part[i] is not None and operator[i] is not None]
    if len(keep) < len(y):
        y = y[keep]
        part = [part[i] for i in keep]
        operator = [operator[i] for i in keep]
    P, O = _levels(part), _levels(operator)
    p, o = len(P), len(O)
    if p < 2:
        raise StatsError("至少需要 2 个零件（建议 10 个）")
    if o < 1:
        raise StatsError("至少需要 1 名操作员")
    if p > 200 or o > 50:
        raise StatsError("零件或操作员太多，请检查是否选错了列")
    pi = {v: i for i, v in enumerate(P)}
    oi = {v: i for i, v in enumerate(O)}
    cells: List[List[List[float]]] = [[[] for _ in range(o)] for _ in range(p)]
    for v, a, b in zip(y, part, operator):
        cells[pi[a]][oi[b]].append(float(v))
    counts = {len(cells[i][j]) for i in range(p) for j in range(o)}
    if len(counts) != 1:
        raise StatsError("需要平衡设计：每个零件由每位操作员测量相同次数（现在各组次数为 "
                         + "、".join(str(c) for c in sorted(counts)) + "）")
    rep = counts.pop()
    if rep < 2:
        raise StatsError("每个零件 × 操作员至少要重复测量 2 次，才能估计重复性")
    if not 0 < k <= 10:
        raise StatsError("研究变异倍数须在 0 到 10 之间（常用 6 或 5.15）")
    if not 0 <= alpha_int <= 1:
        raise StatsError("交互作用的剔除水平须在 0 到 1 之间")

    Y = np.array(cells)                         # p × o × rep
    grand = Y.mean()
    mp, mo, mpo = Y.mean(axis=(1, 2)), Y.mean(axis=(0, 2)), Y.mean(axis=2)
    ss_p = o * rep * np.sum((mp - grand) ** 2)
    ss_o = p * rep * np.sum((mo - grand) ** 2)
    ss_po = rep * np.sum((mpo - mp[:, None] - mo[None, :] + grand) ** 2)
    ss_e = np.sum((Y - mpo[:, :, None]) ** 2)
    ss_t = np.sum((Y - grand) ** 2)
    df_p, df_o, df_po, df_e = p - 1, o - 1, (p - 1) * (o - 1), p * o * (rep - 1)
    if ss_t <= 0:
        raise StatsError("所有测量值都相同，无法分析")

    ms = lambda ss, df: ss / df if df > 0 else float("nan")
    ms_p, ms_o, ms_po, ms_e = ms(ss_p, df_p), ms(ss_o, df_o), ms(ss_po, df_po), ms(ss_e, df_e)

    def row(src, src_en, df, ss, msv, den_ms, den_df):
        f = msv / den_ms if df > 0 and den_ms > 0 and den_df > 0 else None
        pv = float(f_sf(f, df, den_df)) if f is not None else None
        return {"source": src, "source_en": src_en, "df": df, "ss": r(ss), "ms": r(msv) if df > 0 else None,
                "f": r(f) if f is not None else None, "p": r(pv, 4) if pv is not None else None}

    with_int = o > 1
    table_full = None
    p_int = None
    if o > 1:
        den = ms_po if ms_po > 0 else ms_e
        table_full = [row("零件", "Part", df_p, ss_p, ms_p, den, df_po),
                      row("操作员", "Operator", df_o, ss_o, ms_o, den, df_po),
                      row("零件 × 操作员", "Part × Operator", df_po, ss_po, ms_po, ms_e, df_e),
                      row("重复性", "Repeatability", df_e, ss_e, ms_e, 0, 0),
                      {"source": "合计", "source_en": "Total", "df": p * o * rep - 1, "ss": r(ss_t)}]
        p_int = table_full[2]["p"]
        if p_int is not None and p_int > alpha_int:
            with_int = False
    if with_int:
        table = table_full
        var_e = ms_e
        var_po = max(0.0, (ms_po - ms_e) / rep)
        var_o = max(0.0, (ms_o - ms_po) / (p * rep))
        var_p = max(0.0, (ms_p - ms_po) / (o * rep))
    else:
        df_e2 = df_e + df_po
        ms_e2 = (ss_e + ss_po) / df_e2
        rows = [row("零件", "Part", df_p, ss_p, ms_p, ms_e2, df_e2)]
        if o > 1:
            rows.append(row("操作员", "Operator", df_o, ss_o, ms_o, ms_e2, df_e2))
        rows += [row("重复性", "Repeatability", df_e2, ss_e + ss_po, ms_e2, 0, 0),
                 {"source": "合计", "source_en": "Total", "df": p * o * rep - 1, "ss": r(ss_t)}]
        table = rows
        var_e, var_po = ms_e2, 0.0
        var_o = max(0.0, (ms_o - ms_e2) / (p * rep)) if o > 1 else 0.0
        var_p = max(0.0, (ms_p - ms_e2) / (o * rep))

    var_repro = var_o + var_po
    var_grr = var_e + var_repro
    var_part = var_p
    total_from = "study"
    if process_sd is not None:
        if not process_sd > 0:
            raise StatsError("过程标准差须为正数")
        var_total = float(process_sd) ** 2
        var_part = max(0.0, var_total - var_grr)
        total_from = "process"
    else:
        var_total = var_grr + var_part
    comps = [("量具总变异（R&R）", "Total gauge R&R", var_grr), ("重复性", "Repeatability", var_e),
             ("再现性", "Reproducibility", var_repro), ("操作员", "Operator", var_o),
             ("零件 × 操作员", "Part × Operator", var_po), ("零件间", "Part-to-part", var_part),
             ("总变异", "Total variation", var_total)]
    if o == 1:
        comps = [c for c in comps if c[1] not in ("Operator", "Part × Operator")]
    elif not with_int:
        comps = [c for c in comps if c[1] != "Part × Operator"]
    tol = float(tolerance) if tolerance not in (None, "") else None
    if tol is not None and not tol > 0:
        raise StatsError("公差须为正数（规格上限 − 下限）")
    sd_total = math.sqrt(var_total) if var_total > 0 else float("nan")
    components = []
    for zh, en, v in comps:
        sd = math.sqrt(v)
        components.append({"source": zh, "source_en": en, "var": r(v), "pct_contribution": r(100 * v / var_total, 4) if var_total > 0 else None,
                           "sd": r(sd), "study_var": r(k * sd), "pct_study_var": r(100 * sd / sd_total, 4) if var_total > 0 else None,
                           "pct_tolerance": r(100 * k * sd / tol, 4) if tol else None})
    ndc = int(math.floor(math.sqrt(2) * math.sqrt(var_part) / math.sqrt(var_grr))) if var_grr > 0 else None

    # 均值—极差图（按操作员分段，子组 = 一个零件由一名操作员的 rep 次测量）
    R = Y.max(axis=2) - Y.min(axis=2)          # p × o
    rbar = float(R.mean())
    xbarbar = float(grand)
    xr = None
    if 2 <= rep <= TABLE_MAX:                   # 均值—极差图常数取附表 VI（constants.py）
        a2, d3c, d4c = _A2(rep), _D3(rep), _D4(rep)
        xr = {"rbar": r(rbar), "ucl_r": r(d4c * rbar), "lcl_r": r(d3c * rbar),
              "xbarbar": r(xbarbar), "ucl_x": r(xbarbar + a2 * rbar), "lcl_x": r(xbarbar - a2 * rbar),
              "pct_x_outside": r(100 * float(np.mean((mpo > xbarbar + a2 * rbar) | (mpo < xbarbar - a2 * rbar))), 4),
              "r_out": [[int(i), int(j)] for i in range(p) for j in range(o) if R[i, j] > d4c * rbar]}
    by_op = [{"operator": str(O[j]), "mean": r(mo[j]), "sd": r(float(np.std(Y[:, j, :], ddof=1)))} for j in range(o)]
    return {
        "parts": [str(v) for v in P], "operators": [str(v) for v in O], "n_parts": p, "n_operators": o, "replicates": rep,
        "n": int(p * o * rep), "k": k, "tolerance": tol, "alpha_int": alpha_int, "process_sd": process_sd,
        "total_from": total_from, "interaction_kept": bool(with_int and o > 1), "p_interaction": p_int,
        "anova_full": table_full, "anova": table, "components": components, "ndc": ndc,
        "pct_study_grr": components[0]["pct_study_var"], "pct_contrib_grr": components[0]["pct_contribution"],
        "pct_tol_grr": components[0]["pct_tolerance"],
        "cell_means": [[r(v) for v in row_] for row_ in mpo], "ranges": [[r(v) for v in row_] for row_ in R],
        "part_means": [r(v) for v in mp], "by_operator": by_op, "xbar_r": xr,
        "values": [[[r(v) for v in Y[i, j]] for j in range(o)] for i in range(p)],
    }


# ====================================================================== 第 3 轮：嵌套 R&R、属性一致性、线性与偏倚、类型 1 量具研究
from .dist import beta_ppf as _beta_ppf, chi2_sf as _chi2_sf, norm_sf as _norm_sf, t_sf as _t_sf


def _pct_components(comps, var_total, tol, k):
    sd_total = math.sqrt(var_total) if var_total > 0 else float("nan")
    out = []
    for zh, en, v in comps:
        sd = math.sqrt(max(v, 0.0))
        out.append({"source": zh, "source_en": en, "var": r(v), "pct_contribution": r(100 * v / var_total, 4) if var_total > 0 else None,
                    "sd": r(sd), "study_var": r(k * sd), "pct_study_var": r(100 * sd / sd_total, 4) if var_total > 0 else None,
                    "pct_tolerance": r(100 * k * sd / tol, 4) if tol else None})
    return out


def gauge_rr_nested(y: Any, part: Sequence[Any], operator: Sequence[Any], tolerance: Optional[float] = None,
                    k: float = 6.0, process_sd: Optional[float] = None) -> Dict[str, Any]:
    """嵌套型量具 R&R（破坏性试验：每个零件只由一名操作员测量）。
    模型 y = μ + Oᵢ + P(O)ⱼ₍ᵢ₎ + ε（Montgomery《试验设计与分析》第 14 章两级嵌套设计）：
      SS_O = b·n·Σ(ȳᵢ.. − ȳ)²，SS_P(O) = n·ΣΣ(ȳᵢⱼ. − ȳᵢ..)²，SS_E = ΣΣΣ(y − ȳᵢⱼ.)²；
      F_O = MS_O / MS_P(O)，F_P(O) = MS_P(O) / MS_E；
      σ²_重复性 = MS_E，σ²_零件(操作员) = (MS_P(O) − MS_E)/n，σ²_操作员（再现性）= (MS_O − MS_P(O))/(b·n)，负值记 0。
    要求平衡：每名操作员测相同个数的零件（b），每个零件测相同次数（n ≥ 2）。零件标签只需在同一操作员内区分。"""
    y = np.asarray(y, dtype=float)
    if not (len(y) == len(part) == len(operator)):
        raise StatsError("测量值、零件、操作员三列长度须相同")
    keep = [i for i in range(len(y)) if math.isfinite(y[i]) and part[i] is not None and operator[i] is not None]
    y = y[keep]
    part = [part[i] for i in keep]
    operator = [operator[i] for i in keep]
    O = _levels(operator)
    a = len(O)
    if a < 2:
        raise StatsError("嵌套研究至少需要 2 名操作员")
    cells: "OrderedDict[Any, OrderedDict[Any, list]]" = OrderedDict((o, OrderedDict()) for o in O)
    for v, p_, o in zip(y, part, operator):
        cells[o].setdefault(p_, []).append(float(v))
    bs = {len(c) for c in cells.values()}
    if len(bs) != 1:
        raise StatsError("需要平衡设计：每名操作员测量的零件个数相同（现在为 " + "、".join(str(b) for b in sorted(bs)) + "）")
    b = bs.pop()
    if b < 2:
        raise StatsError("每名操作员至少要测 2 个零件")
    ns = {len(v) for c in cells.values() for v in c.values()}
    if len(ns) != 1:
        raise StatsError("需要平衡设计：每个零件的重复测量次数相同")
    n = ns.pop()
    if n < 2:
        raise StatsError("每个零件至少要重复测量 2 次（破坏性试验时用同一批次内非常相近的样品作为“重复”）")
    # 每名操作员测的零件标签完全相同，这在嵌套数据里很常见（每人各自从 1 开始编号），本身不说明是交叉设计。
    # 只有同一编号在不同操作员下的读数明显一致（把操作员当区组、编号当处理，对单元均值做双因素方差分析，
    # 编号效应 p < 0.01）时，才像是同一批零件被每个人都测过，提示改用交叉型 R&R。
    label_sets = [frozenset(str(p_) for p_ in c) for c in cells.values()]
    labels_reused = len(set(label_sets)) == 1 and a >= 2
    crossed_like = False
    p_label = None
    if labels_reused:
        lab_order = [str(p_) for p_ in next(iter(cells.values()))]
        M = np.array([[float(np.mean(dict((str(k_), v_) for k_, v_ in c.items())[lb])) for lb in lab_order]
                      for c in cells.values()])                       # a × b 单元均值，按编号对齐
        gm = M.mean()
        ss_l = a * float(np.sum((M.mean(axis=0) - gm) ** 2))
        ss_r = float(np.sum((M - M.mean(axis=1, keepdims=True) - M.mean(axis=0, keepdims=True) + gm) ** 2))
        df_l, df_r = b - 1, (a - 1) * (b - 1)
        if df_r > 0 and ss_r > 0:
            p_label = float(f_sf((ss_l / df_l) / (ss_r / df_r), df_l, df_r))
            crossed_like = p_label < 0.01
        elif ss_l > 0:
            p_label, crossed_like = 0.0, True
    Y = np.array([[c[p_] for p_ in c] for c in cells.values()])          # a × b × n
    grand = float(Y.mean())
    mo = Y.mean(axis=(1, 2))
    mop = Y.mean(axis=2)
    ss_o = b * n * float(np.sum((mo - grand) ** 2))
    ss_po = n * float(np.sum((mop - mo[:, None]) ** 2))
    ss_e = float(np.sum((Y - mop[:, :, None]) ** 2))
    ss_t = float(np.sum((Y - grand) ** 2))
    if ss_t <= 0:
        raise StatsError("所有测量值都相同，无法分析")
    df_o, df_po, df_e = a - 1, a * (b - 1), a * b * (n - 1)
    ms_o, ms_po, ms_e = ss_o / df_o, ss_po / df_po, ss_e / df_e
    f_o = ms_o / ms_po if ms_po > 0 else None
    f_po = ms_po / ms_e if ms_e > 0 else None
    table = [{"source": "操作员", "source_en": "Operator", "df": df_o, "ss": r(ss_o), "ms": r(ms_o), "f": r(f_o) if f_o else None,
              "p": r(float(f_sf(f_o, df_o, df_po)), 4) if f_o else None},
             {"source": "零件（操作员）", "source_en": "Part (Operator)", "df": df_po, "ss": r(ss_po), "ms": r(ms_po),
              "f": r(f_po) if f_po else None, "p": r(float(f_sf(f_po, df_po, df_e)), 4) if f_po else None},
             {"source": "重复性", "source_en": "Repeatability", "df": df_e, "ss": r(ss_e), "ms": r(ms_e)},
             {"source": "合计", "source_en": "Total", "df": a * b * n - 1, "ss": r(ss_t)}]
    var_e = ms_e
    var_po = max(0.0, (ms_po - ms_e) / n)
    var_o = max(0.0, (ms_o - ms_po) / (b * n))
    var_grr = var_e + var_o
    var_part = var_po
    if process_sd is not None:
        if not process_sd > 0:
            raise StatsError("过程标准差须为正数")
        var_total = float(process_sd) ** 2
        var_part = max(0.0, var_total - var_grr)
    else:
        var_total = var_grr + var_part
    tol = float(tolerance) if tolerance not in (None, "") else None
    if tol is not None and not tol > 0:
        raise StatsError("公差须为正数（规格上限 − 下限）")
    comps = [("量具总变异（R&R）", "Total gauge R&R", var_grr), ("重复性", "Repeatability", var_e),
             ("再现性（操作员）", "Reproducibility (operator)", var_o), ("零件间", "Part-to-part", var_part),
             ("总变异", "Total variation", var_total)]
    components = _pct_components(comps, var_total, tol, k)
    ndc = int(math.floor(math.sqrt(2) * math.sqrt(var_part) / math.sqrt(var_grr))) if var_grr > 0 else None
    return {"design": "nested", "crossed_like": bool(crossed_like), "labels_reused": bool(labels_reused),
            "p_same_label": r(p_label, 4) if p_label is not None else None,
            "operators": [str(o) for o in O], "n_operators": a, "parts_per_operator": b, "replicates": n,
            "n": int(a * b * n), "k": k, "tolerance": tol, "process_sd": process_sd, "anova": table,
            "components": components, "ndc": ndc, "pct_study_grr": components[0]["pct_study_var"],
            "pct_contrib_grr": components[0]["pct_contribution"], "pct_tol_grr": components[0]["pct_tolerance"],
            "operator_means": [r(v) for v in mo], "part_means": [[r(v) for v in row] for row in mop],
            "part_labels": [[str(p_) for p_ in c] for c in cells.values()],
            "values": [[[r(v) for v in cell] for cell in row] for row in Y]}


# ---------------------------------------------------------------- 属性一致性分析
def fleiss_kappa(counts: np.ndarray) -> Dict[str, Any]:
    """Fleiss (1971) 的 κ：counts 为 N × q 矩阵（每个对象在各类别上被评了几次，每行之和都等于 m ≥ 2）。
    各类别 κⱼ 与总 κ 的标准误按 Fleiss, Nee & Landis (1979) 在“无一致性”零假设下的公式；z 检验单侧（κ > 0），
    属性一致性分析的标准做法。"""
    X = np.asarray(counts, dtype=float)
    N, q = X.shape
    m = X.sum(axis=1)
    if np.any(m != m[0]) or m[0] < 2:
        raise StatsError("每个对象的评级次数须相同且至少为 2")
    m = float(m[0])
    pj = X.sum(axis=0) / (N * m)
    qj = 1 - pj
    Pi = (np.sum(X * X, axis=1) - m) / (m * (m - 1))
    Pbar, Pe = float(Pi.mean()), float(np.sum(pj * pj))
    kappa = (Pbar - Pe) / (1 - Pe) if Pe < 1 else 1.0
    per = []
    se_j = math.sqrt(2 / (N * m * (m - 1)))
    for j in range(q):
        if pj[j] <= 0 or pj[j] >= 1:
            per.append({"kappa": None, "se": None, "z": None, "p": None})
            continue
        kj = 1 - float(np.sum(X[:, j] * (m - X[:, j]))) / (N * m * (m - 1) * pj[j] * qj[j])
        z = kj / se_j
        per.append({"kappa": kj, "se": se_j, "z": z, "p": float(_norm_sf(z))})
    spq = float(np.sum(pj * qj))
    if spq > 0:
        se = math.sqrt(2) / (spq * math.sqrt(N * m * (m - 1))) * math.sqrt(max(spq ** 2 - float(np.sum(pj * qj * (qj - pj))), 0.0))
        z = kappa / se if se > 0 else None
    else:
        se, z = None, None
    return {"kappa": kappa, "se": se, "z": z, "p": float(_norm_sf(z)) if z is not None else None, "per_category": per,
            "P_bar": Pbar, "P_e": Pe, "N": N, "m": int(m)}


def _rank(v: np.ndarray) -> np.ndarray:
    o = np.argsort(v, kind="mergesort")
    rk = np.empty(v.size)
    sv = v[o]
    i = 0
    while i < v.size:
        j = i
        while j + 1 < v.size and sv[j + 1] == sv[i]:
            j += 1
        rk[o[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return rk


def kendall_w(R: np.ndarray) -> Dict[str, Any]:
    """Kendall 和谐系数 W（Kendall & Babington Smith 1939，带结的修正）。R 为 m × N（m 个评价、N 个对象的有序评级）。
    W = 12·S / (m²(N³ − N) − m·ΣT)，S = Σ(Rⱼ − R̄)²，T = Σ(t³ − t)；检验 χ² = m(N − 1)W，自由度 N − 1。"""
    R = np.asarray(R, dtype=float)
    m, N = R.shape
    ranks = np.vstack([_rank(row) for row in R])
    Rj = ranks.sum(axis=0)
    S = float(np.sum((Rj - Rj.mean()) ** 2))
    T = 0.0
    for row in R:
        _, c = np.unique(row, return_counts=True)
        T += float(np.sum(c ** 3 - c))
    den = m * m * (N ** 3 - N) - m * T
    if den <= 0:
        return {"W": None, "chi2": None, "df": N - 1, "p": None}
    W = 12 * S / den
    chi = m * (N - 1) * W
    return {"W": W, "chi2": chi, "df": N - 1, "p": float(_chi2_sf(chi, N - 1))}


def kendall_tau_b(x: np.ndarray, y: np.ndarray) -> Dict[str, Any]:
    """Kendall τ_b 与其 S 统计量的零假设方差（有结时的 Kendall 1970 公式）。"""
    x, y = np.asarray(x, float), np.asarray(y, float)
    n = x.size
    dx = np.sign(x[:, None] - x[None, :])
    dy = np.sign(y[:, None] - y[None, :])
    iu = np.triu_indices(n, 1)
    S = float(np.sum(dx[iu] * dy[iu]))
    _, tx = np.unique(x, return_counts=True)
    _, ty = np.unique(y, return_counts=True)
    n0 = n * (n - 1) / 2
    n1 = float(np.sum(tx * (tx - 1) / 2))
    n2 = float(np.sum(ty * (ty - 1) / 2))
    den = math.sqrt((n0 - n1) * (n0 - n2))
    tau = S / den if den > 0 else None
    v0 = n * (n - 1) * (2 * n + 5)
    vt = float(np.sum(tx * (tx - 1) * (2 * tx + 5)))
    vu = float(np.sum(ty * (ty - 1) * (2 * ty + 5)))
    if n < 2:                       # 少于 2 个对象：没有可比较的对
        return {"tau": None, "S": 0.0, "var_S": 0.0}
    # 第二项的分母含 n − 2：n = 2 时这一项的分子（三重结）必为 0，直接略去（以前在此除以 0）
    t3 = (float(np.sum(tx * (tx - 1) * (tx - 2))) * float(np.sum(ty * (ty - 1) * (ty - 2))) / (9 * n * (n - 1) * (n - 2))
          if n > 2 else 0.0)
    var = (v0 - vt - vu) / 18 + t3 + float(np.sum(tx * (tx - 1))) * float(np.sum(ty * (ty - 1))) / (2 * n * (n - 1))
    return {"tau": tau, "S": S, "var_S": max(0.0, var)}


def _clopper(k: int, n: int, conf: float = 0.95):
    a = 1 - conf
    lo = 0.0 if k == 0 else _beta_ppf(a / 2, k, n - k + 1)
    hi = 1.0 if k == n else _beta_ppf(1 - a / 2, k + 1, n - k)
    return [lo, hi]


def _agree_row(label, label_en, k, n, conf):
    ci = _clopper(k, n, conf)
    return {"label": label, "label_en": label_en, "matched": int(k), "inspected": int(n), "pct": r(100 * k / n, 4) if n else None,
            "ci": [r(100 * ci[0], 4), r(100 * ci[1], 4)]}


def _kappa_rows(counts: np.ndarray, cats: List[str]) -> Dict[str, Any]:
    fk = fleiss_kappa(counts)
    return {"overall": {"kappa": r(fk["kappa"], 5), "se": r(fk["se"], 5) if fk["se"] else None, "z": r(fk["z"], 5) if fk["z"] else None,
                        "p": r(fk["p"], 4) if fk["p"] is not None else None},
            "per_category": [{"category": c, "kappa": r(e["kappa"], 5) if e["kappa"] is not None else None, "se": r(e["se"], 5) if e["se"] else None,
                              "z": r(e["z"], 5) if e["z"] is not None else None, "p": r(e["p"], 4) if e["p"] is not None else None}
                             for c, e in zip(cats, fk["per_category"])]}


def attribute_agreement(response: Sequence[Any], sample: Sequence[Any], appraiser: Sequence[Any],
                        standard: Optional[Sequence[Any]] = None, ordinal: bool = False, conf: float = 0.95) -> Dict[str, Any]:
    """属性一致性分析（AIAG MSA 第 4 版第 III 章 C 节；四张一致性表）：
      检验员自身（各次试验之间）、每名检验员 vs 标准、检验员之间、所有检验员 vs 标准。
    一致率给 Clopper–Pearson 精确置信区间；κ 用 Fleiss κ（检验员 vs 标准时，每次试验的评级与标准配成一对作为两个“评价者”）；有序数据另给 Kendall 和谐系数 W 和与标准的 Kendall 相关系数（各次试验 τ_b 的平均，z 用 ΣS/√ΣVar(S)）。"""
    if not (len(response) == len(sample) == len(appraiser)) or (standard is not None and len(standard) != len(response)):
        raise StatsError("评级、样品、检验员（和标准）各列长度须相同")
    rows = [(str(a), s, str(v)) for a, s, v in zip(appraiser, sample, response)
            if a not in (None, "") and s not in (None, "") and v not in (None, "")]
    std_map: Dict[Any, str] = {}
    if standard is not None:
        for s, st in zip(sample, standard):
            if s in (None, "") or st in (None, ""):
                continue
            st = str(st)
            if s in std_map and std_map[s] != st:
                raise StatsError(f"样品 {s} 的标准值前后不一致")
            std_map[s] = st
    A = _levels([a for a, _, _ in rows])
    S = _levels([s for _, s, _ in rows])
    if len(S) < 2:
        raise StatsError("至少需要 2 个样品（建议 30 个以上）")
    cats_set = {v for _, _, v in rows} | set(std_map.values())

    def key(c):
        try:
            return (0, float(c), c)
        except ValueError:
            return (1, 0.0, c)
    cats = sorted(cats_set, key=key)
    if ordinal and any(key(c)[0] for c in cats):
        raise StatsError("有序分析要求评级是数字（例如 1–5 分）")
    data: Dict[str, Dict[Any, List[str]]] = {a: OrderedDict((s, []) for s in S) for a in A}
    for a, s, v in rows:
        data[a][s].append(v)
    trials = {len(v) for a in A for v in data[a].values()}
    if len(trials) != 1 or 0 in trials:
        raise StatsError("需要平衡设计：每名检验员对每个样品评同样次数")
    t = trials.pop()
    has_std = standard is not None
    if has_std and any(s not in std_map for s in S):
        raise StatsError("有样品缺少标准值")
    ci_ = {c: i for i, c in enumerate(cats)}
    q = len(cats)
    out: Dict[str, Any] = {"appraisers": A, "samples": [str(s) for s in S], "categories": cats, "trials": t, "conf": conf,
                           "has_standard": has_std, "ordinal": bool(ordinal)}

    def counts_for(groups: List[List[str]]) -> np.ndarray:
        M = np.zeros((len(groups), q))
        for i, g in enumerate(groups):
            for v in g:
                M[i, ci_[v]] += 1
        return M
    within, kappa_within, kendall_within = [], {}, {}
    if t >= 2:
        for a in A:
            k = sum(len(set(v)) == 1 for v in data[a].values())
            within.append(_agree_row(a, a, k, len(S), conf))
            try:
                kappa_within[a] = _kappa_rows(counts_for(list(data[a].values())), cats)
            except StatsError:
                pass
            if ordinal:
                R = np.array([[float(data[a][s][j]) for s in S] for j in range(t)])
                kw = kendall_w(R)
                kendall_within[a] = {k_: (r(v, 5) if isinstance(v, float) else v) for k_, v in kw.items()}
    out["within"] = within
    out["kappa_within"] = kappa_within
    out["kendall_within"] = kendall_within
    if has_std:
        vs, kappa_vs, kendall_vs = [], {}, {}
        for a in A:
            k = sum(all(v == std_map[s] for v in data[a][s]) for s in S)
            vs.append(_agree_row(a, a, k, len(S), conf))
            pairs = [[v, std_map[s]] for s in S for v in data[a][s]]
            try:
                kappa_vs[a] = _kappa_rows(counts_for(pairs), cats)
            except StatsError:
                pass
            if ordinal:
                st = np.array([float(std_map[s]) for s in S])
                taus, Ssum, Vsum = [], 0.0, 0.0
                for j in range(t):
                    kt = kendall_tau_b(np.array([float(data[a][s][j]) for s in S]), st)
                    if kt["tau"] is not None:
                        taus.append(kt["tau"])
                    Ssum += kt["S"]
                    Vsum += kt["var_S"]
                z = Ssum / math.sqrt(Vsum) if Vsum > 0 else None
                kendall_vs[a] = {"coef": r(float(np.mean(taus)), 5) if taus else None, "z": r(z, 5) if z is not None else None,
                                 "p": r(float(_norm_sf(z)), 4) if z is not None else None}
        # 每名检验员的错误分类：标准为某类却全部判成另一类、混判
        mis = []
        for a in A:
            row = {"appraiser": a, "mixed": 0}
            for s in S:
                vals = data[a][s]
                if len(set(vals)) > 1:
                    row["mixed"] += 1
                elif vals[0] != std_map[s]:
                    kk = f"{std_map[s]} → {vals[0]}"
                    row[kk] = row.get(kk, 0) + 1
            mis.append(row)
        out["vs_standard"] = vs
        out["kappa_vs_standard"] = kappa_vs
        out["kendall_vs_standard"] = kendall_vs
        out["misclassification"] = mis
    k_between = sum(len({v for a in A for v in data[a][s]}) == 1 for s in S)
    out["between"] = _agree_row("全部检验员", "All appraisers", k_between, len(S), conf) if len(A) >= 2 else None
    if len(A) >= 2:
        try:
            out["kappa_between"] = _kappa_rows(counts_for([[v for a in A for v in data[a][s]] for s in S]), cats)
        except StatsError:
            out["kappa_between"] = None
        if ordinal:
            R = np.array([[float(data[a][s][j]) for s in S] for a in A for j in range(t)])
            kw = kendall_w(R)
            out["kendall_between"] = {k_: (r(v, 5) if isinstance(v, float) else v) for k_, v in kw.items()}
    if has_std:
        k_all = sum(all(v == std_map[s] for a in A for v in data[a][s]) for s in S)
        out["all_vs_standard"] = _agree_row("全部检验员 vs 标准", "All appraisers vs standard", k_all, len(S), conf)
        pairs = [[v, std_map[s]] for s in S for a in A for v in data[a][s]]
        try:
            out["kappa_all_vs_standard"] = _kappa_rows(counts_for(pairs), cats)
        except StatsError:
            out["kappa_all_vs_standard"] = None
        if ordinal:
            coefs = [e["coef"] for e in out["kendall_vs_standard"].values() if e["coef"] is not None]
            out["kendall_all_vs_standard"] = {"coef": r(float(np.mean(coefs)), 5) if coefs else None}
    return out


# ---------------------------------------------------------------- 量具线性与偏倚
def linearity_bias(y: Any, reference: Any, part: Optional[Sequence[Any]] = None, process_var: Optional[float] = None,
                   conf: float = 0.95) -> Dict[str, Any]:
    """量具线性与偏倚研究（AIAG MSA 第 4 版第 III 章 B 节）。
    偏倚 = 测量值 − 参考值；对偏倚关于参考值做最小二乘回归：斜率的 t 检验看线性是否显著，
    线性 = |斜率| × 过程变异，%线性 = 100|斜率|；各参考值处的平均偏倚做单样本 t 检验（H₀：偏倚 = 0），
    平均偏倚（全部）也用 t 检验；%偏倚 = 100|平均偏倚| / 过程变异（过程变异 = 6σ_过程，可不填）。"""
    y = np.asarray(y, dtype=float)
    ref = np.asarray(reference, dtype=float)
    if y.size != ref.size:
        raise StatsError("测量值列与参考值列长度须相同")
    ok = np.isfinite(y) & np.isfinite(ref)
    y, ref = y[ok], ref[ok]
    if y.size < 6:
        raise StatsError("数据太少（建议至少 5 个参考件，每件测 10 次以上）")
    refs = sorted(set(ref.tolist()))
    if len(refs) < 2:
        raise StatsError("至少需要 2 个不同的参考值（建议 5 个，覆盖量程）")
    bias = y - ref
    n = y.size
    xm = float(ref.mean())
    sxx = float(np.sum((ref - xm) ** 2))
    slope = float(np.sum((ref - xm) * (bias - bias.mean())) / sxx)
    icpt = float(bias.mean()) - slope * xm
    resid = bias - (icpt + slope * ref)
    df = n - 2
    s = math.sqrt(float(np.sum(resid ** 2)) / df) if df > 0 else float("nan")
    se_b = s / math.sqrt(sxx)
    se_a = s * math.sqrt(1 / n + xm ** 2 / sxx)
    t_b, t_a = slope / se_b if se_b > 0 else None, icpt / se_a if se_a > 0 else None
    sst = float(np.sum((bias - bias.mean()) ** 2))
    r2 = 1 - float(np.sum(resid ** 2)) / sst if sst > 0 else None
    pv = (lambda tv, d: float(2 * _t_sf(abs(tv), d)) if tv is not None and d > 0 else None)
    per = []
    for rv in refs:
        b_ = bias[ref == rv]
        m_, sd_ = float(b_.mean()), float(np.std(b_, ddof=1)) if b_.size > 1 else None
        tv = m_ / (sd_ / math.sqrt(b_.size)) if sd_ else None
        per.append({"reference": r(rv), "n": int(b_.size), "bias": r(m_), "sd": r(sd_) if sd_ is not None else None,
                    "t": r(tv, 5) if tv is not None else None, "p": r(pv(tv, b_.size - 1), 4) if tv is not None else None,
                    "pct_bias": r(100 * abs(m_) / process_var, 4) if process_var else None})
    avg = float(bias.mean())
    sd_all = float(np.std(bias, ddof=1))
    t_all = avg / (sd_all / math.sqrt(n)) if sd_all > 0 else None
    pv_ = None if process_var in (None, "") else float(process_var)
    if pv_ is not None and not pv_ > 0:
        raise StatsError("过程变异须为正数")
    lin = abs(slope) * pv_ if pv_ else None
    from .dist import t_ppf
    tcrit = float(t_ppf(1 - (1 - conf) / 2, df))
    gx = np.linspace(min(refs), max(refs), 41)
    se_fit = s * np.sqrt(1 / n + (gx - xm) ** 2 / sxx)
    band = {"x": [r(v) for v in gx], "fit": [r(icpt + slope * v) for v in gx],
            "lo": [r(icpt + slope * v - tcrit * e) for v, e in zip(gx, se_fit)],
            "hi": [r(icpt + slope * v + tcrit * e) for v, e in zip(gx, se_fit)]}
    return {"n": int(n), "references": [r(v) for v in refs], "process_var": pv_,
            "regression": {"intercept": r(icpt), "slope": r(slope), "se_intercept": r(se_a), "se_slope": r(se_b),
                           "t_intercept": r(t_a, 5) if t_a is not None else None, "t_slope": r(t_b, 5) if t_b is not None else None,
                           "p_intercept": r(pv(t_a, df), 4) if t_a is not None else None, "p_slope": r(pv(t_b, df), 4) if t_b is not None else None,
                           "s": r(s), "r2": r(r2, 4) if r2 is not None else None, "df": df},
            "linearity": r(lin) if lin is not None else None, "pct_linearity": r(100 * abs(slope), 4),
            "bias_avg": {"bias": r(avg), "sd": r(sd_all), "t": r(t_all, 5) if t_all is not None else None,
                         "p": r(pv(t_all, n - 1), 4) if t_all is not None else None,
                         "pct_bias": r(100 * abs(avg) / pv_, 4) if pv_ else None},
            "per_reference": per, "points": {"reference": [r(v) for v in ref], "bias": [r(v) for v in bias]}, "band": band, "conf": conf}


# ---------------------------------------------------------------- 类型 1 量具研究
def type1_gage(y: Any, reference: float, tolerance: Optional[float] = None, lsl: Optional[float] = None,
               usl: Optional[float] = None, k_pct: float = 20.0, width: float = 6.0, resolution: Optional[float] = None,
               alpha: float = 0.05) -> Dict[str, Any]:
    """类型 1 量具研究（Bosch Booklet 10《测量和检验过程的能力》）：
    同一参考件重复测量 n 次（建议 ≥ 25，常用 50），
      Cg = (K/100 · Tol) / (L · s)，Cgk = (K/200 · Tol − |x̄ − Xm|) / (L/2 · s)，
    K = 公差百分比（默认 20%），L = 研究变异的标准差倍数（常用 6；Bosch 旧版与部分企业标准用 4）。
    %变异（重复性）= K / Cg，%变异（重复性与偏倚）= K / Cgk；常用要求 Cg、Cgk ≥ 1.33。
    偏倚用单样本 t 检验（H₀：μ = Xm）。分辨率（可不填）与公差比较：常用要求 ≤ 5% 公差（AIAG 为 10%）。"""
    y = np.asarray(y, dtype=float)
    y = y[np.isfinite(y)]
    n = y.size
    if n < 10:
        raise StatsError("类型 1 研究至少需要 10 次测量（建议 50 次）")
    if tolerance in (None, ""):
        if lsl is None or usl is None:
            raise StatsError("请给出公差，或同时给出规格下限和上限")
        tolerance = float(usl) - float(lsl)
    tol = float(tolerance)
    if not tol > 0:
        raise StatsError("公差须为正数")
    if not 0 < k_pct <= 100:
        raise StatsError("公差百分比 K 须在 0 到 100 之间")
    if not 1 <= width <= 10:
        raise StatsError("研究变异倍数须在 1 到 10 之间")
    m, s = float(y.mean()), float(np.std(y, ddof=1))
    if s <= 0:
        raise StatsError("测量值没有波动（可能是量具分辨率不够）")
    bias = m - float(reference)
    cg = (k_pct / 100 * tol) / (width * s)
    cgk = (k_pct / 200 * tol - abs(bias)) / (width / 2 * s)
    tv = bias / (s / math.sqrt(n))
    p = float(2 * _t_sf(abs(tv), n - 1))
    out = {"n": int(n), "reference": float(reference), "tolerance": tol, "k_pct": k_pct, "width": width, "mean": r(m), "sd": r(s),
           "study_var": r(width * s), "bias": r(bias), "t": r(tv, 5), "p": r(p, 4), "alpha": alpha, "bias_significant": p < alpha,
           "Cg": r(cg, 4), "Cgk": r(cgk, 4), "pct_var_repeat": r(k_pct / cg, 4) if cg > 0 else None,
           "pct_var_repeat_bias": r(k_pct / cgk, 4) if cgk > 0 else None, "values": [r(v) for v in y],
           "limits": {"ref": float(reference), "lo": r(float(reference) - k_pct / 200 * tol), "hi": r(float(reference) + k_pct / 200 * tol),
                      "mean_lo": r(m - width / 2 * s), "mean_hi": r(m + width / 2 * s)}}
    if lsl is not None and usl is not None:
        out["spec"] = {"lsl": float(lsl), "usl": float(usl)}
    if resolution not in (None, ""):
        out["resolution"] = float(resolution)
        out["pct_resolution"] = r(100 * float(resolution) / tol, 4)
    return out
