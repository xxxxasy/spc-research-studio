"""测量系统分析（第 7 批）：交叉型量具 R&R（方差分析法），并给出均值—极差图所需的数据。

做法与 AIAG《测量系统分析》第 4 版和 Minitab“量具 R&R 研究（交叉）”的方差分析法一致：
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
from .dist import f_sf

# 均值—极差图常数（子组大小 2–10）
_A2 = {2: 1.880, 3: 1.023, 4: 0.729, 5: 0.577, 6: 0.483, 7: 0.419, 8: 0.373, 9: 0.337, 10: 0.308}
_D3 = {2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 7: 0.076, 8: 0.136, 9: 0.184, 10: 0.223}
_D4 = {2: 3.267, 3: 2.574, 4: 2.282, 5: 2.114, 6: 2.004, 7: 1.924, 8: 1.864, 9: 1.816, 10: 1.777}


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
    if rep in _A2:
        xr = {"rbar": r(rbar), "ucl_r": r(_D4[rep] * rbar), "lcl_r": r(_D3[rep] * rbar),
              "xbarbar": r(xbarbar), "ucl_x": r(xbarbar + _A2[rep] * rbar), "lcl_x": r(xbarbar - _A2[rep] * rbar),
              "pct_x_outside": r(100 * float(np.mean((mpo > xbarbar + _A2[rep] * rbar) | (mpo < xbarbar - _A2[rep] * rbar))), 4),
              "r_out": [[int(i), int(j)] for i in range(p) for j in range(o) if R[i, j] > _D4[rep] * rbar]}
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
