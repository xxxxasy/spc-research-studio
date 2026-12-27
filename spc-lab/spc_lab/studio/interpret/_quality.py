"""第 7 批：多元控制图、量具 R&R、方差分析、可解释报警的解读。"""
from __future__ import annotations

import math
from typing import Any, Dict

from ._common import _B, _f, _pe


def _binom_upper(k: int, n: int, q: float) -> float:
    """P(X ≥ k)，X ~ 二项(n, q)：随机误报时出现 k 个或更多超限点的概率。"""
    if k <= 0:
        return 1.0
    if n <= 0 or q <= 0:
        return 0.0
    if q >= 1:
        return 1.0
    lq, l1q = math.log(q), math.log1p(-q)
    lo = 0.0
    for j in range(min(k, n + 1)):
        lo += math.exp(math.lgamma(n + 1) - math.lgamma(j + 1) - math.lgamma(n - j + 1) + j * lq + (n - j) * l1q)
    return max(0.0, min(1.0, 1.0 - lo))


def _excess(k: int, n: int, q: float) -> tuple:
    """(档次, 尾概率)：档次 'many'（P < 0.01）、'some'（P < 0.05）或 'ok'。"""
    tail = _binom_upper(int(k or 0), int(n or 0), float(q or 0))
    if k and k > n * q and tail < 0.01:
        return "many", tail
    if k and k > n * q and tail < 0.05:
        return "some", tail
    return "ok", tail


def _ptxt(p: float) -> str:
    return "< 0.001" if p < 0.001 else f"≈ {p:.3f}" if p < 0.1 else f"≈ {p:.2f}"


# ====================================================================== 第 7 批：多元控制图、量具 R&R、方差分析
def multivariate(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    names = r.get("names") or []
    p, m = r.get("p"), r.get("m")
    ph2 = r.get("phase") == "phase2" or r.get("ref_rows") is not None
    pca = r.get("method") == "pca"
    if pca:
        nf = len({f["i"] for f in r.get("flagged") or []})
        tag_zh, tag_en = f"PCA（{r['k']} 个主成分）", f"PCA ({r['k']} components)"
    else:
        nf = r.get("n_flagged", 0)
        tag_zh, tag_en = "T² 图", "The T² chart"
    alpha = r.get("alpha") or 0
    q = (r.get("joint_alpha") or (1.0 - (1.0 - alpha) ** 2)) if pca else alpha
    lab_user = bool((r.get("input") or {}).get("label"))
    if ph2:
        new = r.get("n_flagged_new") if not pca else r.get("n_flag_new")
        n_new = r.get("n_new") or (r["n"] - r["ref_rows"])
        if new:
            first = r.get("first_new_label")
            if first is None:
                first_zh = first_en = ""
            elif lab_user:
                first_zh, first_en = f"，第一次在「{first}」", f", first at “{first}”"
            else:
                first_zh, first_en = f"，第一次在第 {first} 行", f", first at row {first}"
            b.headline(f"{tag_zh}在 {n_new} 个新观测中报警 {new} 次{first_zh}", f"{tag_en} flags {new} of {n_new} new observations{first_en}", "warn")
        else:
            b.headline(f"{tag_zh}在 {n_new} 个新观测中没有报警，过程与参考数据一致", f"{tag_en} flags none of the {n_new} new observations; the process matches the reference data", "good")
        ref_flag = r.get("n_flagged_ref") if not pca else r.get("n_flag_ref")
        n_ref = ((r.get("counts") or {}).get("ref") or {}).get("rows") if pca else None
        n_ref = n_ref or m
        exp = q * n_ref
        grade, tail = _excess(ref_flag, n_ref, q)
        tz = f"；随机误报时出现这么多或更多的概率 P {_ptxt(tail)}" if ref_flag else ""
        te = f"; probability of this many or more by chance P {_ptxt(tail)}" if ref_flag else ""
        if pca and r.get("expected_ref_joint") is not None:
            # PCA：超限数是 T² 或 SPE 任一超限（两图联合），预计数按 1 − (1 − α)²（两图独立近似）
            exp = r["expected_ref_joint"]
            b.check(grade == "ok",
                    f"参考数据 {m} 行中有 {ref_flag} 个点在 T² 或 SPE 任一图超限（两图联合，按 1 − (1 − α)² 预计约 {_f(exp, 1)} 个{tz}；"
                    "参考数据也用于估计参数，只作粗略对照）",
                    f"{ref_flag} of the {m} reference rows exceed the T² or SPE limit (either chart; about {_f(exp, 1)} expected from "
                    f"1 − (1 − α)²{te}; the reference rows were also used for estimation, so this is only a rough comparison)")
        else:
            b.check(grade == "ok", f"参考数据 {m} 行中有 {ref_flag} 个点超限（按 α 预计约 {_f(exp, 1)} 个{tz}）",
                    f"{ref_flag} of the {m} reference rows exceed the limit (about {_f(exp, 1)} expected from α{te})")
        if grade != "ok":
            b.add("cautions", "参考数据本身可能不全是受控状态，建议先用第一阶段检查并剔除异常点，再作为基准",
                  "The reference data may not be fully in control; check it in Phase I and remove special causes before using it as the baseline")
    else:
        n_chk = (r.get("n") or 0) - (r.get("missing_rows") or 0)
        exp = q * n_chk
        grade, tail = _excess(nf, n_chk, q)
        pz, pe_ = f"随机误报时出现这么多或更多的概率 P {_ptxt(tail)}", f"probability of this many or more by chance P {_ptxt(tail)}"
        if grade == "many":
            b.headline(f"第一阶段检查：{nf} 个点超出控制限，明显多于随机误报的预计数（约 {_f(exp, 1)} 个；{pz}），数据里很可能有特殊原因",
                       f"Phase I check: {nf} points exceed the limit, clearly more than expected by chance (about {_f(exp, 1)}; {pe_}); special causes are likely", "warn")
        elif grade == "some":
            b.headline(f"第一阶段检查：{nf} 个点超出控制限，多于随机误报的预计数（约 {_f(exp, 1)} 个；{pz}），可能有特殊原因，请逐个查看报警点",
                       f"Phase I check: {nf} points exceed the limit, more than expected by chance (about {_f(exp, 1)}; {pe_}); there may be special causes, so check each flagged point", "warn")
        else:
            b.headline(f"第一阶段检查：{nf} 个点超出控制限，与随机误报的预计数（约 {_f(exp, 1)} 个）相比没有明显偏多（不能证明受控）",
                       f"Phase I check: {nf} points exceed the limit, not clearly more than expected by chance (about {_f(exp, 1)}); this does not prove the process is in control", "info")
        if r.get("removed"):
            b.add("findings", f"迭代剔除了 {len(r['removed'])} 个报警点后重估均值和协方差（共 {len(r['rounds'])} 轮）",
                  f"{len(r['removed'])} flagged points were removed and the mean and covariance re-estimated ({len(r['rounds'])} rounds)")
    if not pca:
        b.add("findings", f"{p} 个变量，用 {m} 行估计均值和{'逐差' if r.get('cov') == 'successive' else '样本'}协方差；"
                          f"控制限 UCL = {_f(r['ucl_phase1'] if not ph2 else r['ucl_phase2'], 3)}（α = {r['alpha']}）",
              f"{p} variables; mean and {'successive-difference' if r.get('cov') == 'successive' else 'sample'} covariance from {m} rows; "
              f"UCL = {_f(r['ucl_phase1'] if not ph2 else r['ucl_phase2'], 3)} (α = {r['alpha']})")
        if nf:
            if ph2 and r.get("lead_count_new") is not None:
                lead, n_lead = r["lead_count_new"], r.get("n_flagged_new") or 0
                sc_z, sc_e = f"新观测的 {n_lead} 次报警中，", f"Among the {n_lead} alarms on new observations, "
            else:
                lead, n_lead = r.get("lead_count") or [], nf
                sc_z, sc_e = "报警点中", "Among flagged points, "
            if lead and max(lead) > 0:
                j = max(range(len(lead)), key=lambda i: lead[i])
                b.add("findings", f"{sc_z}贡献最大的变量最常是「{names[j]}」（{lead[j]}/{n_lead} 次）；可在下方表格逐点查看前三位贡献变量",
                      f"{sc_e}“{names[j]}” most often contributes most ({lead[j]}/{n_lead}); see the table below for the top three per point")
            b.add("cautions", "贡献值 = (x−均值)·[S⁻¹(x−均值)]，可以为负；某变量贡献大但单变量 t² 不大，说明问题在于变量之间的关系被破坏，而不是这个变量本身越界",
                  "Contribution = (x−mean)·[S⁻¹(x−mean)] and can be negative; a large contribution with a small univariate t² means the relationship between variables broke, not that this variable alone is out of range")
        corr = r.get("corr") or []
        strong = [(names[i], names[j], corr[i][j]) for i in range(len(corr)) for j in range(i + 1, len(corr)) if abs(corr[i][j] or 0) >= 0.9]
        if strong:
            a, c, v = strong[0]
            b.add("cautions", f"「{a}」与「{c}」高度相关（ρ = {_f(v, 2)}），协方差矩阵可能不稳，可考虑 PCA",
                  f"“{a}” and “{c}” are highly correlated (ρ = {_f(v, 2)}); the covariance matrix may be unstable, consider PCA")
        if m and p and m < max(20, 5 * p):
            b.add("cautions", f"估计参数只用了 {m} 行，对 {p} 个变量偏少（建议至少 {max(20, 5 * p)} 行），控制限和贡献都不太稳",
                  f"Only {m} rows for {p} variables (at least {max(20, 5 * p)} recommended); limits and contributions are unstable")
        if r.get("cov") == "successive":
            b.add("cautions", "逐差协方差下的控制限沿用了普通公式，是近似值", "With the successive-difference covariance the limit uses the usual formula and is approximate")
    else:
        cum_k = r.get("achieved_var") if r.get("achieved_var") is not None else r["cumulative"][r["k"] - 1]
        tgt = r.get("var_target")
        b.add("findings", f"保留 {r['k']} 个主成分，累计解释 {100 * cum_k:.2f}% 的方差",
              f"{r['k']} components kept, explaining {100 * cum_k:.2f}% of the variance in total")
        if r.get("k_capped"):
            miss_zh = f"，未达到目标 {100 * tgt:g}%" if tgt is not None and r.get("target_met") is False else ""
            miss_en = f", short of the {100 * tgt:g}% target" if tgt is not None and r.get("target_met") is False else ""
            b.add("cautions", f"为保留 SPE 残差，主成分最多取 p−1 = {r['p'] - 1} 个；实际累计 {100 * cum_k:.2f}%{miss_zh}",
                  f"To keep a residual space for SPE, at most p−1 = {r['p'] - 1} components are used; cumulative {100 * cum_k:.2f}%{miss_en}")
        c = r.get("counts") or {}
        seg = lambda d: f"T² {d['t2']} 次、SPE {d['spe']} 次、任一图 {d['joint']} 次"
        seg_en = lambda d: f"T² {d['t2']}, SPE {d['spe']}, either chart {d['joint']}"
        if c.get("ref"):
            if c.get("monitor"):
                b.add("findings", f"超限次数——参考段（{c['ref']['rows']} 行）：{seg(c['ref'])}；监控段（{c['monitor']['rows']} 行）：{seg(c['monitor'])}",
                      f"Points beyond the limits — reference ({c['ref']['rows']} rows): {seg_en(c['ref'])}; monitoring ({c['monitor']['rows']} rows): {seg_en(c['monitor'])}")
            else:
                b.add("findings", f"超限次数（{c['ref']['rows']} 行）：{seg(c['ref'])}",
                      f"Points beyond the limits ({c['ref']['rows']} rows): {seg_en(c['ref'])}")
        else:
            b.add("findings", f"T² 报警 {r['n_flag_t2']} 次，SPE 报警 {r['n_flag_spe']} 次", f"T² flags {r['n_flag_t2']}, SPE flags {r['n_flag_spe']}")
        b.add("findings", "T² 报警说明观测在主成分方向上偏离（变量一起变大或变小）；SPE 报警说明变量之间的相关结构被破坏",
              "A T² alarm means a move along the main directions (variables shifting together); an SPE alarm means the correlation structure broke")
        b.add("cautions", "SPE 控制限用 Jackson–Mudholkar 近似；主成分个数会影响两张图的分工，可以换个数比较",
              "The SPE limit uses the Jackson–Mudholkar approximation; the number of components changes how the two charts share the work, so try other values")
    if r.get("missing_rows"):
        b.add("cautions", f"{r['missing_rows']} 行有缺失值，未参与计算", f"{r['missing_rows']} rows have missing values and were skipped")
    b.add("cautions", "T² 假定各行相互独立且近似多元正态；有自相关时误报会增多", "T² assumes independent rows and approximate multivariate normality; autocorrelation inflates false alarms")
    if not ph2:
        b.add("next", "确认参考数据受控后，改用第二阶段，用前若干行做基准监控新数据",
              "Once the reference data are in control, switch to Phase II and monitor new data against the first rows")
    if not pca:
        b.add("next", "想更快发现小的持续偏移，可在“单条路径与 ARL”页比较 MEWMA、MCUSUM 与 T²",
              "To catch small sustained shifts faster, compare MEWMA, MCUSUM and T² on the Single path & ARL page")
    return b.out()


def gauge(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    sv, ct, tol, ndc = r.get("pct_study_grr"), r.get("pct_contrib_grr"), r.get("pct_tol_grr"), r.get("ndc")
    if tol is None and sv is None:
        b.headline("无法计算量具变异占比", "Gauge share of variation could not be computed", "warn")
        return b.out()

    def grade(v, lo=10, hi=30):
        if v is None:
            return None
        return "good" if v < lo else ("warn" if v <= hi else "bad")

    word = {"good": ("可以接受", "acceptable"), "warn": ("勉强", "marginal"), "bad": ("不可接受", "unacceptable")}
    g_tol, g_sv = grade(tol), grade(sv)
    if tol is not None and sv is not None and g_tol != g_sv:
        worst = max((g_tol, g_sv), key=["good", "warn", "bad"].index)
        use_z = {"good": "", "warn": "，用于过程控制（区分零件）需谨慎", "bad": "，不能用于过程控制（区分零件）"}
        use_e = {"good": "", "warn": "; use with care for process control (telling parts apart)", "bad": "; not usable for process control (telling parts apart)"}
        b.headline(f"按 %公差 {_f(tol, 1)}% {word[g_tol][0]}（判断零件合格与否）；按 %研究变异 {_f(sv, 1)}% {word[g_sv][0]}{use_z[g_sv] if g_sv != 'good' else ''}",
                   f"By %tolerance {_f(tol, 1)}% the gauge is {word[g_tol][1]} (for judging conformance); by %study variation {_f(sv, 1)}% it is {word[g_sv][1]}{use_e[g_sv] if g_sv != 'good' else ''}",
                   worst)
    else:
        key = tol if tol is not None else sv
        basis_zh = "%公差" if tol is not None else "%研究变异"
        basis_en = "%tolerance" if tol is not None else "%study variation"
        both_z = f"（%公差与 %研究变异都在这一档）" if tol is not None and sv is not None else ""
        both_e = " (both %tolerance and %study variation)" if tol is not None and sv is not None else ""
        if key < 10:
            b.headline(f"测量系统可以接受：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，< 10%）{both_z}",
                       f"Measurement system acceptable: gauge R&R is {_f(key, 1)}% ({basis_en}, < 10%){both_e}", "good")
        elif key <= 30:
            b.headline(f"测量系统勉强可用：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，10%–30%），视用途和改进成本决定{both_z}",
                       f"Measurement system marginal: gauge R&R is {_f(key, 1)}% ({basis_en}, 10%–30%); acceptability depends on use and cost{both_e}", "warn")
        else:
            b.headline(f"测量系统不可接受：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，> 30%）{both_z}",
                       f"Measurement system unacceptable: gauge R&R is {_f(key, 1)}% ({basis_en}, > 30%){both_e}", "bad")
    b.add("findings", f"{r['n_parts']} 个零件 × {r['n_operators']} 名操作员 × {r['replicates']} 次重复，共 {r['n']} 个测量值",
          f"{r['n_parts']} parts × {r['n_operators']} operators × {r['replicates']} replicates, {r['n']} measurements")
    comps = {c["source_en"]: c for c in r["components"]}
    rep, repro = comps.get("Repeatability"), comps.get("Reproducibility")
    if rep and repro:
        if (rep["var"] or 0) >= (repro["var"] or 0):
            b.add("findings", f"重复性（同一人重复测量的差异）是量具变异的主要部分（%贡献 {_f(rep['pct_contribution'], 1)}% 对 {_f(repro['pct_contribution'], 1)}%）：多半是量具本身、夹具或测量方法的问题",
                  f"Repeatability (same operator, repeated measurements) dominates ({_f(rep['pct_contribution'], 1)}% vs {_f(repro['pct_contribution'], 1)}% contribution): look at the gauge, fixture or method")
        else:
            b.add("findings", f"再现性（不同操作员之间的差异）是量具变异的主要部分（%贡献 {_f(repro['pct_contribution'], 1)}% 对 {_f(rep['pct_contribution'], 1)}%）：多半需要统一操作方法或培训",
                  f"Reproducibility (differences between operators) dominates ({_f(repro['pct_contribution'], 1)}% vs {_f(rep['pct_contribution'], 1)}% contribution): standardise the procedure or train operators")
    mark = {"good": True, "warn": None, "bad": False, None: False}      # “勉强”用中性标记，不打勾
    b.check(mark[grade(sv)], f"%研究变异 = {_f(sv, 1)}%（AIAG：< 10% 好，10%–30% 勉强，> 30% 不可接受）",
            f"%study variation = {_f(sv, 1)}% (AIAG: < 10% good, 10%–30% marginal, > 30% unacceptable)")
    b.check(mark[grade(ct, 1, 9)], f"%贡献 = {_f(ct, 2)}%（< 1% 好，1%–9% 勉强，> 9% 不可接受）",
            f"%contribution = {_f(ct, 2)}% (< 1% good, 1%–9% marginal, > 9% unacceptable)")
    if tol is not None:
        b.check(mark[grade(tol)], f"%公差 = {_f(tol, 1)}%（< 10% 好，10%–30% 勉强，> 30% 不可接受）",
                f"%tolerance = {_f(tol, 1)}% (< 10% good, 10%–30% marginal, > 30% unacceptable)")
    if ndc is not None:
        b.check(ndc >= 5, f"可区分类别数 ndc = {ndc}（AIAG 建议 ≥ 5）", f"Number of distinct categories ndc = {ndc} (AIAG recommends ≥ 5)")
        if ndc < 2:
            b.add("cautions", "ndc < 2：这个测量系统分不出零件之间的差异，不能用于过程控制",
                  "ndc < 2: the gauge cannot tell parts apart and cannot be used for process control")
    if r.get("n_operators", 1) > 1:
        pi = r.get("p_interaction")
        if r.get("interaction_kept"):
            b.add("findings", f"零件 × 操作员交互作用显著（{_pe(pi)}）：不同操作员测不同零件时的偏差不一样，看交互作用图找出是谁、哪些零件",
                  f"Part × operator interaction is significant ({_pe(pi)}): operators disagree differently on different parts; check the interaction plot")
        elif pi is not None:
            b.add("findings", f"交互作用不显著（{_pe(pi)} > {r['alpha_int']}），已并入重复性误差", f"Interaction not significant ({_pe(pi)} > {r['alpha_int']}); pooled into repeatability")
        tab = r.get("anova") or []
        op = next((t for t in tab if t.get("source_en") == "Operator"), None)
        if op and op.get("p") is not None and op["p"] < 0.05:
            ms = [o["mean"] for o in r.get("by_operator") or []]
            b.add("findings", f"操作员之间的平均读数有显著差异（{_pe(op['p'])}），读数范围 {_f(min(ms), 4)}–{_f(max(ms), 4)}",
                  f"Operators differ significantly on average ({_pe(op['p'])}); mean readings {_f(min(ms), 4)}–{_f(max(ms), 4)}")
    xr = r.get("xbar_r") or {}
    if xr:
        if xr.get("r_out"):
            b.add("cautions", f"极差图上有 {len(xr['r_out'])} 个组合超出上限：这些零件的重复测量不一致，先查这些测量是否读错或零件有问题",
                  f"{len(xr['r_out'])} part–operator ranges exceed the R chart limit: check those readings or parts first")
        pct = xr.get("pct_x_outside")
        if pct is not None:
            b.check(pct >= 50, f"均值图上 {_f(pct, 0)}% 的点落在控制限外（希望多数点在外，说明量具分得清零件）",
                    f"{_f(pct, 0)}% of points fall outside the X̄ chart limits (most should, showing the gauge separates parts)")
    if r.get("total_from") == "process":
        b.add("findings", "总变异用的是给定的过程标准差，零件间变异 = 总变异 − 量具变异", "Total variation uses the given process standard deviation; part-to-part = total − gauge")
    if r["n_parts"] < 10:
        b.add("cautions", f"只用了 {r['n_parts']} 个零件（AIAG 建议 10 个，并覆盖过程的实际范围）；零件差异小会让 %研究变异 偏大",
              f"Only {r['n_parts']} parts (AIAG suggests 10 spanning the process range); a narrow part range inflates %study variation")
    if r.get("k") not in (6, 6.0):
        b.add("findings", f"研究变异按 {_f(r['k'], 2)} 倍标准差计算", f"Study variation uses {_f(r['k'], 2)} standard deviations")
    grades = [g for g in (grade(sv), grade(ct, 1, 9), grade(tol)) if g]
    if grades and all(g == "good" for g in grades):
        b.add("next", "测量系统可以接受，可以用这个量具的数据做控制图和能力分析",
              "The gauge is acceptable; its data can be used for control charts and capability")
    else:
        b.add("next", "有指标不在“好”的档：如果要用于过程控制或能力分析，先找出主要变异来源并改进测量系统，再重新做一次 R&R",
              "Some metrics are not in the 'good' band: before using the gauge for process control or capability, address the main source of variation and repeat the study")
    return b.out()


def glm(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    a = r.get("alpha", 0.05)
    terms = [t for t in r.get("table") or [] if t.get("term")]
    sig = [t for t in terms if t.get("significant")]
    resp = r.get("response") or "响应"
    if sig:
        names = "、".join(f"「{t['source']}」" for t in sig)
        names_en = ", ".join(f"“{t['source']}”" for t in sig)
        b.headline(f"{names}对{resp}有显著影响（α = {a}）", f"{names_en} significantly affect {resp} (α = {a})", "info")
    else:
        b.headline(f"没有发现哪个因子对{resp}有显著影响（α = {a}）", f"No factor significantly affects {resp} (α = {a})", "info")
    if r.get("n") is not None:
        nd = r.get("n_dropped") or 0
        tot = r["n"] + nd
        dsn = r.get("dataset_name")
        dz = f"数据集「{dsn}」：" if dsn else ""
        de = f"Data set “{dsn}”: " if dsn else ""
        b.add("findings", f"{dz}原始 {tot} 行，响应或因子缺失 {nd} 行未参与，有效 n = {r['n']}",
              f"{de}{tot} rows, {nd} with a missing response or factor left out, n = {r['n']} used")
    for t in terms:
        b.add("findings", f"{t['source']}：F = {_f(t['f'], 3)}，{_pe(t['p'])}", f"{t['source']}: F = {_f(t['f'], 3)}, {_pe(t['p'])}")
    b.add("findings", f"模型解释了 {_f(100 * (r['r2'] or 0), 1)}% 的波动（调整 R² = {_f(100 * (r['r2_adj'] or 0), 1)}%，S = {_f(r['s'], 4)}）",
          f"The model explains {_f(100 * (r['r2'] or 0), 1)}% of the variation (adjusted R² = {_f(100 * (r['r2_adj'] or 0), 1)}%, S = {_f(r['s'], 4)})")
    inter_sig = [t for t in sig if len(t["term"]) > 1]
    if inter_sig:
        b.add("cautions", f"交互作用「{inter_sig[0]['source']}」显著：一个因子的效果取决于另一个因子的水平，单看主效应可能误导，请看交互作用图",
              f"The interaction “{inter_sig[0]['source']}” is significant: one factor's effect depends on the other's level, so main effects alone can mislead; see the interaction plot")
    for e in r.get("effects") or []:
        tk = e.get("tukey")
        term = next((t for t in terms if t["term"] == [e["factor"]]), None)
        if not tk or not term or not term.get("significant"):
            continue
        grp = tk["groups"]
        best, worst = grp[0], grp[-1]
        nsig = sum(1 for pr in tk["pairs"] if pr["significant"])
        mw = "最小二乘均值" if (not r.get("balanced") and len(r.get("factors") or []) > 1) else "均值"
        b.add("findings", f"「{e['factor']}」各水平中{mw}最高的是 {best['level']}（{_f(best['mean'], 4)}），最低的是 {worst['level']}（{_f(worst['mean'], 4)}）；"
                          f"Tukey 比较中 {nsig}/{len(tk['pairs'])} 对差异显著，不共享字母的水平之间差异显著",
              f"For “{e['factor']}” the highest mean is {best['level']} ({_f(best['mean'], 4)}) and the lowest {worst['level']} ({_f(worst['mean'], 4)}); "
              f"{nsig}/{len(tk['pairs'])} Tukey pairs differ, and levels not sharing a letter differ")
    nl = r.get("n_large_resid") or 0
    b.check(nl <= max(1, 0.05 * r["n"]), f"标准化残差绝对值 > 2 的点有 {nl} 个（约 5% 属正常）",
            f"{nl} standardised residuals exceed 2 in absolute value (about 5% is normal)")
    if (r.get("max_abs_std_resid") or 0) > 3.5:
        b.add("cautions", f"最大标准化残差 {_f(r['max_abs_std_resid'], 2)}，可能有异常值，请核对", f"Largest standardised residual is {_f(r['max_abs_std_resid'], 2)}; check for outliers")
    if not r.get("balanced"):
        if len(r.get("factors") or []) > 1:
            b.add("cautions", "各组合的数据个数不相等（不平衡）：表中为调整平方和（III 型），Tukey 比较用最小二乘均值（对其余因子等权平均），"
                              "与原始均值可能不同，两者都列在结果里",
                  "Cell counts differ (unbalanced): the table uses adjusted (Type III) sums of squares and Tukey compares least-squares means "
                  "(averaging equally over the other factors), which can differ from the raw means; both are listed")
    if r.get("df_error", 0) < 10:
        b.add("cautions", f"误差自由度只有 {r['df_error']}，检验功效低；增加重复可以提高发现差异的能力",
              f"Only {r['df_error']} error degrees of freedom, so power is low; more replicates help")
    b.add("cautions", "方差分析假定残差独立、近似正态、各组方差相近；可在“统计分析”页对残差做正态性检验和等方差检验",
          "ANOVA assumes independent, roughly normal residuals with similar variances; test them on the Statistical analysis page")
    if r.get("n_dropped"):
        b.add("cautions", f"{r['n_dropped']} 行有缺失，未参与计算", f"{r['n_dropped']} rows with missing values were skipped")
    b.add("next", "确认显著因子后，可以用实验设计（DOE）进一步寻找最优的水平组合", "Once the key factors are known, a designed experiment (DOE) can locate the best settings")
    return b.out()


ALARM_TIE = 0.10   # 证据份额相差不到 10 个百分点：两种变化类型证据相当


def alarm(r: Dict[str, Any]) -> Dict[str, Any]:
    """可解释报警：从什么时候开始、是什么样的变化、哪个变量、像哪类旧故障。"""
    b = _B()
    names = r.get("names") or []
    p = r.get("p") or len(names)
    bi = r.get("best_info") or {}
    best = r.get("best")
    models = r.get("models") or []
    bm = next((m for m in models if m.get("model") == best), {})
    w = bm.get("weight") or 0
    al_lab = r.get("alarm_label")
    meth = {"shewhart": ("Shewhart 单值图", "Shewhart chart"), "ewma": ("EWMA 图", "EWMA chart"),
            "cusum": ("CUSUM 图", "CUSUM chart"), "t2": ("Hotelling T² 图", "Hotelling T² chart")}.get(r.get("method"), ("控制图", "control chart"))
    found_zh = "自动找到的" if r.get("alarm_auto") else "指定的"
    found_en = "detected" if r.get("alarm_auto") else "selected"
    if best == "none":
        b.headline(f"第 {al_lab} 行的报警看不出持续的变化，更像偶然误报",
                   f"The alarm at row {al_lab} shows no sustained change; it looks like a false alarm", "info")
    elif best == "outlier":
        b.headline(f"第 {al_lab} 行更像单个异常点，而不是过程发生了持续变化（证据份额 {_f(w * 100, 0)}%）",
                   f"The alarm at row {al_lab} looks like a single outlier rather than a sustained change ({_f(w * 100, 0)}% of the evidence)", "warn")
    else:
        ci = bm.get("ci_labels") or [bi.get("change_label"), bi.get("change_label")]
        ci_zh = f"（大致在第 {ci[0]}–{ci[1]} 行之间）" if ci[0] != ci[1] else ""
        ci_en = f" (roughly rows {ci[0]}–{ci[1]})" if ci[0] != ci[1] else ""
        # 第二名的证据和第一名相差不到 ALARM_TIE 时，标题不下“类型是 X”的结论，两种都写
        rival = max((m for m in models if m.get("model") not in (best, "none")),
                    key=lambda m: m.get("weight") or 0, default=None)
        w2 = (rival.get("weight") or 0) if rival else 0
        if rival is not None and w - w2 < ALARM_TIE:
            b.headline(f"变化很可能从第 {bi.get('change_label')} 行开始{ci_zh}，类型是「{bm.get('name')}」或「{rival.get('name')}」，"
                       f"证据相当（{_f(w * 100, 0)}% 对 {_f(w2 * 100, 0)}%），比报警早 {bi.get('delay')} 个点",
                       f"The change most likely began at row {bi.get('change_label')}{ci_en}: either {str(bm.get('name_en', '')).lower()} "
                       f"or {str(rival.get('name_en', '')).lower()}, with similar evidence ({_f(w * 100, 0)}% vs {_f(w2 * 100, 0)}%), "
                       f"{bi.get('delay')} points before the alarm", "warn")
        else:
            b.headline(f"变化很可能从第 {bi.get('change_label')} 行开始{ci_zh}，类型是{bm.get('name')}，"
                       f"比报警早 {bi.get('delay')} 个点（证据份额 {_f(w * 100, 0)}%）",
                       f"The change most likely began at row {bi.get('change_label')}{ci_en}: {str(bm.get('name_en', '')).lower()}, "
                       f"{bi.get('delay')} points before the alarm ({_f(w * 100, 0)}% of the evidence)", "bad" if w >= 0.6 else "warn")
    b.add("findings", f"{meth[0]}在{found_zh}第 {al_lab} 行报警；参考数据为前 {r.get('ref_rows')} 行，之后共报警 {r.get('n_alarms')} 次",
          f"The {meth[1]} alarm {found_en} at row {al_lab}; reference data are the first {r.get('ref_rows')} rows, with {r.get('n_alarms')} alarms after them")
    sel = r.get("selection") or {}
    if sel.get("p_any_change") is not None:
        pa = sel["p_any_change"]
        if best == "none":
            b.add("findings", f"变点位置是挑出来的；考虑这一点后，窗口里的数据与“无变化”相容（p = {_f(pa, 3)}），"
                              "单凭这些数据不能断定过程变了",
                  f"The change point is selected; allowing for that, the window is consistent with “no change” (p = {_f(pa, 3)}), "
                  "so these data alone do not show that the process changed")
        else:
            b.add("findings", f"考虑了变点位置的挑选和多种变化类型后，“有变化”对“无变化”的 p = {_f(pa, 3)}"
                              f"（在控数据被误判为有变化的概率已校准到 {_f(100 * (sel.get('alpha') or 0.05), 0)}%）",
                  f"Allowing for the selected change point and the several change types, the p-value of “some change” versus “no change” "
                  f"is {_f(pa, 3)} (the chance of wrongly reporting a change on in-control data is calibrated to "
                  f"{_f(100 * (sel.get('alpha') or 0.05), 0)}%)")
    cal = r.get("calibration") or {}
    used = next((rw for rw in cal.get("rows") or [] if rw.get("used")), None)
    if used:
        b.add("findings", f"控制限校准到在控 ARL0 = {_f(r.get('arl0'), 1)}（{used['params']}，按此参数 ARL0 = {_f(used['arl0'], 1)}）；"
                          "其他方法也校准到同一 ARL0，换方法时误报水平不变，见校准表。",
              f"Control limits are calibrated to an in-control ARL0 = {_f(r.get('arl0'), 1)} ({used['params']}, giving ARL0 = "
              f"{_f(used['arl0'], 1)}); the other methods are calibrated to the same ARL0, so switching methods keeps the "
              "false-alarm rate fixed (see the calibration table).")
    # 偏移大小
    if best in ("step", "step_variance", "outlier") and bi.get("shift_sd"):
        parts = sorted(zip(names, bi["shift_sd"]), key=lambda t: -abs(t[1] or 0))[:3]
        txt_zh = "、".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        txt_en = ", ".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        b.add("findings", f"变化后的平均偏移（以参考标准差 σ 计）：{txt_zh}", f"Average shift after the change (in reference SDs): {txt_en}")
    if best == "drift" and bi.get("total_drift_sd"):
        parts = sorted(zip(names, bi["total_drift_sd"]), key=lambda t: -abs(t[1] or 0))[:3]
        txt_zh = "、".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        txt_en = ", ".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        b.add("findings", f"从变点到报警，均值线性漂移了：{txt_zh}（缓慢变化，常见于磨损、结垢、传感器老化）",
              f"From the change point to the alarm the mean drifted by: {txt_en} (a slow change, typical of wear, fouling or sensor ageing)")
    if best in ("variance", "step_variance") and bi.get("sd_ratio"):
        up = bi["sd_ratio"] >= 1.0      # 方向与变化类型的名称一致（alarm.model_name 按同一个倍数命名）
        b.add("findings", f"波动{'变大' if up else '变小'}：标准差约是平时的 {_f(bi['sd_ratio'], 2)} 倍",
              f"Variability {'increased' if up else 'decreased'}: the SD is about {_f(bi['sd_ratio'], 2)} times the usual level")
    # 哪个变量
    lead = r.get("lead") or []
    rb = r.get("relation_broken") or []
    if p > 1:
        if lead:
            b.add("findings", f"MYT 分解显示主要是「{'、'.join(lead)}」出了问题，建议先查{'它' if len(lead) == 1 else '它们'}", 
                  f"The MYT decomposition points mainly to {', '.join(lead)}; check these first")
        else:
            b.add("findings", "MYT 分解里没有哪个变量单独显著，变化可能分散在多个变量上",
                  "No single variable is significant in the MYT decomposition; the change may be spread over several variables")
        if rb:
            b.add("findings", f"「{'、'.join(rb)}」单看没有明显偏离，但和其他变量的正常关系被打破了（条件项大、无条件项小）",
                  f"{', '.join(rb)} looks normal on its own, but its usual relationship with the other variables is broken (large conditional, small unconditional term)")
    # 像哪类旧故障
    sim = r.get("similar")
    if sim is not None:
        if sim:
            top = sim[0]
            s = top.get("similarity") or 0
            rl = top.get("row_labels") or [top["rows"][0] + 1, top["rows"][1] + 1]
            if s >= 0.8:
                b.add("findings", f"偏移方向和历史故障「{top['label']}」（第 {rl[0]}–{rl[1]} 行）很像，相似度 {s:.2f}",
                      f"The shift pattern closely matches the past fault “{top['label']}” (rows {rl[0]}–{rl[1]}), similarity {s:.2f}")
            elif s >= 0.5:
                b.add("findings", f"最接近的历史故障是「{top['label']}」，相似度 {s:.2f}，只算部分相似",
                      f"The closest past fault is “{top['label']}”, similarity {s:.2f}, only a partial match")
            else:
                b.add("findings", f"和 {r.get('n_cases')} 段历史故障记录都不太像（最高相似度 {s:.2f}），可能是新的故障类型",
                      f"None of the {r.get('n_cases')} past fault records is a close match (best similarity {s:.2f}); this may be a new kind of fault")
        else:
            b.add("findings", "标签列里没有可比对的历史故障段（需要连续至少 3 行相同的非正常标签）",
                  "The label column has no past fault segments to compare with (at least 3 consecutive rows with the same non-normal label are needed)")
        if r.get("label_at_alarm"):
            b.add("findings", f"标签列在报警行记录的是「{r['label_at_alarm']}」", f"The label column records “{r['label_at_alarm']}” at the alarm row")
        for key, zh_lv, en_lv in (("similar_check", "标签", "label"), ("similar_check_groups", "机理大类", "mechanism group")):
            chk = r.get(key)
            if not chk:
                continue
            if not chk.get("checked"):
                b.check(None, f"历史故障段太少或只有一种{zh_lv}，没法自检“像哪类旧故障”靠不靠得住",
                      f"Too few past fault segments (or only one {en_lv}) to self-check the past-fault match")
                continue
            k, n, m, ml = chk["correct"], chk["n_cases"], chk["majority_correct"], chk["majority_label"]
            if chk["verdict"] == "better":
                b.check(True, f"自检（按{zh_lv}）：把每段历史故障当作新报警、用其余各段去比，判对 {k}/{n} 段，"
                                f"总猜最常见的「{ml}」判对 {m}/{n} 段，明显更好（p = {chk['p_vs_majority']:.3f}）",
                      f"Self-check ({en_lv} level): treating each past fault as a new alarm and matching it against the rest gets "
                      f"{k}/{n} right, versus {m}/{n} for always guessing “{ml}” — clearly better (p = {chk['p_vs_majority']:.3f})")
            else:
                b.check(False, f"自检（按{zh_lv}）：把每段历史故障当作新报警、用其余各段去比，只判对 {k}/{n} 段，"
                                f"总猜最常见的「{ml}」也能判对 {m}/{n} 段，"
                                + ("并不更好" if chk["verdict"] == "not_better" else "差别不显著")
                                + "；这份数据里“像哪类旧故障”只能作参考，不能当作诊断",
                      f"Self-check ({en_lv} level): treating each past fault as a new alarm and matching it against the rest gets only "
                      f"{k}/{n} right, while always guessing “{ml}” gets {m}/{n} — "
                      + ("no better" if chk["verdict"] == "not_better" else "not significantly better")
                      + "; on these data the past-fault match is a hint, not a diagnosis")
            if chk.get("small_labels"):
                b.check(None, f"这些{zh_lv}的历史段少于 3 段，比对结果不稳：{'、'.join(chk['small_labels'])}"
                                + (f"（只有 1 段的 {'、'.join(chk['single_labels'])} 在自检里不可能判对）" if chk.get("single_labels") else ""),
                      f"These {en_lv}s have fewer than 3 past segments, so matches are unstable: {', '.join(chk['small_labels'])}"
                      + (f" ({', '.join(chk['single_labels'])} with a single segment can never be right in the self-check)"
                         if chk.get("single_labels") else ""))
        grp = r.get("similar_groups")
        if grp:
            g0 = grp[0]
            b.add("findings", f"按机理大类看，最接近的是「{g0['group']}」（经由标签「{g0['via_label']}」，相似度 {g0['similarity']:.2f}）",
                  f"By mechanism group, the closest is “{g0['group']}” (via label “{g0['via_label']}”, similarity {g0['similarity']:.2f})")
    # 检查与注意
    n_after = (r.get("shift") or {}).get("n_after") or 0
    ws = {m.get("model"): m.get("weight") or 0 for m in models}
    b.check(r.get("ref_rows", 0) >= max(50, 5 * p), f"参考数据 {r.get('ref_rows')} 行（建议至少 {max(50, 5 * p)} 行，参数才估得稳）",
            f"{r.get('ref_rows')} reference rows (at least {max(50, 5 * p)} recommended for stable estimates)")
    b.check(n_after >= 5, f"变点之后有 {n_after} 个点用于估计偏移", f"{n_after} points after the change point are used to estimate the shift")
    if best in ("step", "drift") and abs(ws.get("step", 0) - ws.get("drift", 0)) < 0.3:
        b.add("cautions", f"阶跃和漂移的证据接近（{_f(ws.get('step', 0) * 100, 0)}% 对 {_f(ws.get('drift', 0) * 100, 0)}%），变点之后的点少时两者很难区分",
              f"Step and drift have similar support ({_f(ws.get('step', 0) * 100, 0)}% vs {_f(ws.get('drift', 0) * 100, 0)}%); they are hard to tell apart with few points after the change")
    if bi.get("few_after"):
        b.add("cautions", f"最可能的变点之后只有 {bi.get('n_after')} 个点，变化类型的证据不足：先当作“有变化、类型待定”，"
                          "等更多数据再解释一次",
              f"Only {bi.get('n_after')} points follow the most likely change point, so the evidence for the type of change is weak: "
              "treat it as “changed, type undetermined” and explain again once more data arrive")
    elif n_after < 5 and best not in ("none", "outlier"):
        b.add("cautions", "变点之后的点很少，偏移大小和方向的估计不确定性较大", "Few points follow the change point, so the size and direction of the shift are uncertain")
    if r.get("window_cut_by_alarm"):
        b.add("cautions", f"分析窗口从第 {r.get('window_start', 0) + 1} 行开始，以免把上一段报警混进来",
              f"The analysis window starts at row {r.get('window_start', 0) + 1} so that the previous alarm episode is left out")
    b.add("cautions", "参考数据本身若不受控，结论会偏；参考数据越短，判断“有变化”所需的证据越多（参数估计误差已计入校准）",
          "If the reference data were not in control the conclusions will be biased; the shorter the reference data, the more "
          "evidence is needed to report a change (estimation error in the reference parameters is included in the calibration)")
    if r.get("ref_rows", 0) < 100:
        b.add("cautions", f"参考数据只有 {r.get('ref_rows')} 行：控制限按“参数已知”校准到 ARL0，参数估计误差会让实际误报率偏离显示的 ARL0"
                          "（参考数据越短偏离越大），建议至少用 100 行",
              f"Only {r.get('ref_rows')} reference rows: the control limits are calibrated to ARL0 as if the parameters were known, so "
              "estimation error makes the real false-alarm rate differ from the ARL0 shown (more so for shorter reference data); "
              "at least 100 rows are recommended")
    if sim:
        b.add("cautions", "和历史故障的相似度只是一个提示，不能代替现场排查", "Similarity to past faults is a hint, not a diagnosis; confirm on site")
    # 下一步
    if best not in ("none",):
        b.add("next", f"到第 {bi.get('change_label', al_lab)} 行前后查看操作记录、换料、维护和传感器校准",
              f"Check operating logs, material changes, maintenance and sensor calibration around row {bi.get('change_label', al_lab)}")
    if p > 1 and lead:
        b.add("next", f"在“质量控制图”页对「{lead[0]}」单独画图，确认偏移", f"Plot {lead[0]} alone on the Control charts page to confirm the shift")
    if best == "none":
        b.add("next", "继续监控；如果后面几个点又报警，把报警行往后填再解释一次，数据多了才分得清是不是持续变化",
              "Keep monitoring; if the next few points alarm again, enter a later alarm row and explain again — more data are needed to tell a sustained change")
    if best == "outlier":
        b.add("next", "如果之后几个点仍在报警，说明是持续变化：把报警行往后填几行再解释一次",
              "If the next few points also alarm, the change is sustained: enter a later alarm row and explain again")
    b.add("next", "排除原因后，用“从第几行起找”跳过这次报警，继续解释下一次", "After resolving it, set “search from row” past this alarm to explain the next one")
    return b.out()
