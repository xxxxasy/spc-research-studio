"""第 7 批：多元控制图、量具 R&R、方差分析、可解释报警的解读。"""
from __future__ import annotations

from typing import Any, Dict

from ._common import _B, _f, _pe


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
    if ph2:
        new = r.get("n_flagged_new") if not pca else r.get("n_flag_new")
        n_new = r.get("n_new") or (r["n"] - r["ref_rows"])
        if new:
            first = r.get("first_new_label")
            first_zh = f"，第一次在 {first}" if first is not None else ""
            first_en = f", first at {first}" if first is not None else ""
            b.headline(f"{tag_zh}在 {n_new} 个新观测中报警 {new} 次{first_zh}", f"{tag_en} flags {new} of {n_new} new observations{first_en}", "warn")
        else:
            b.headline(f"{tag_zh}在 {n_new} 个新观测中没有报警，过程与参考数据一致", f"{tag_en} flags none of the {n_new} new observations; the process matches the reference data", "good")
        ref_flag = r.get("n_flagged_ref") if not pca else r.get("n_flag_ref")
        exp = (r.get("alpha") or 0) * m
        if pca and r.get("expected_ref_joint") is not None:
            # PCA：超限数是 T² 或 SPE 任一超限（两图联合），预计数按 1 − (1 − α)²（两图独立近似）
            exp = r["expected_ref_joint"]
            b.check(ref_flag <= max(2, 3 * exp),
                    f"参考数据 {m} 行中有 {ref_flag} 个点在 T² 或 SPE 任一图超限（两图联合，按 1 − (1 − α)² 预计约 {_f(exp, 1)} 个；"
                    "参考数据也用于估计参数，只作粗略对照）",
                    f"{ref_flag} of the {m} reference rows exceed the T² or SPE limit (either chart; about {_f(exp, 1)} expected from "
                    "1 − (1 − α)²; the reference rows were also used for estimation, so this is only a rough comparison)")
        else:
            b.check(ref_flag <= max(2, 3 * exp), f"参考数据 {m} 行中有 {ref_flag} 个点超限（按 α 预计约 {_f(exp, 1)} 个）",
                    f"{ref_flag} of the {m} reference rows exceed the limit (about {_f(exp, 1)} expected from α)")
        if ref_flag and ref_flag > max(2, 3 * exp):
            b.add("cautions", "参考数据本身可能不全是受控状态，建议先用第一阶段检查并剔除异常点，再作为基准",
                  "The reference data may not be fully in control; check it in Phase I and remove special causes before using it as the baseline")
    else:
        exp = (r.get("alpha") or 0) * r["n"]
        if nf > max(2, 3 * exp):
            b.headline(f"第一阶段检查：{nf} 个点超出控制限（按 α 预计约 {_f(exp, 1)} 个），数据里可能有特殊原因",
                       f"Phase I check: {nf} points exceed the limit (about {_f(exp, 1)} expected from α); special causes are likely", "warn")
        else:
            b.headline(f"第一阶段检查：{nf} 个点超出控制限，与随机误报的预计数（约 {_f(exp, 1)} 个）相当，可视为受控",
                       f"Phase I check: {nf} points exceed the limit, in line with chance (about {_f(exp, 1)} expected); the data look in control", "good")
        if r.get("removed"):
            b.add("findings", f"迭代剔除了 {len(r['removed'])} 个报警点后重估均值和协方差（共 {len(r['rounds'])} 轮）",
                  f"{len(r['removed'])} flagged points were removed and the mean and covariance re-estimated ({len(r['rounds'])} rounds)")
    if not pca:
        b.add("findings", f"{p} 个变量，用 {m} 行估计均值和{'逐差' if r.get('cov') == 'successive' else '样本'}协方差；"
                          f"控制限 UCL = {_f(r['ucl_phase1'] if not ph2 else r['ucl_phase2'], 3)}（α = {r['alpha']}）",
              f"{p} variables; mean and {'successive-difference' if r.get('cov') == 'successive' else 'sample'} covariance from {m} rows; "
              f"UCL = {_f(r['ucl_phase1'] if not ph2 else r['ucl_phase2'], 3)} (α = {r['alpha']})")
        if nf:
            lead = r.get("lead_count") or []
            if lead and max(lead) > 0:
                j = max(range(len(lead)), key=lambda i: lead[i])
                b.add("findings", f"报警点中贡献最大的变量最常是「{names[j]}」（{lead[j]}/{nf} 次）；可在下方表格逐点查看前三位贡献变量",
                      f"Among flagged points, “{names[j]}” most often contributes most ({lead[j]}/{nf}); see the table below for the top three per point")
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
        b.add("next", "想更快发现小的持续偏移，可在“模拟与 ARL”页比较 MEWMA、MCUSUM 与 T²",
              "To catch small sustained shifts faster, compare MEWMA, MCUSUM and T² on the Simulation & ARL page")
    return b.out()


def gauge(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    sv, ct, tol, ndc = r.get("pct_study_grr"), r.get("pct_contrib_grr"), r.get("pct_tol_grr"), r.get("ndc")
    key = tol if tol is not None else sv
    basis_zh = "%公差" if tol is not None else "%研究变异"
    basis_en = "%tolerance" if tol is not None else "%study variation"
    if key is None:
        b.headline("无法计算量具变异占比", "Gauge share of variation could not be computed", "warn")
        return b.out()
    if key < 10:
        b.headline(f"测量系统可以接受：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，< 10%）",
                   f"Measurement system acceptable: gauge R&R is {_f(key, 1)}% ({basis_en}, < 10%)", "good")
    elif key <= 30:
        b.headline(f"测量系统勉强可用：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，10%–30%），视用途和改进成本决定",
                   f"Measurement system marginal: gauge R&R is {_f(key, 1)}% ({basis_en}, 10%–30%); acceptability depends on use and cost", "warn")
    else:
        b.headline(f"测量系统不可接受：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，> 30%）",
                   f"Measurement system unacceptable: gauge R&R is {_f(key, 1)}% ({basis_en}, > 30%)", "bad")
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
    b.check(sv is not None and sv < 30, f"%研究变异 = {_f(sv, 1)}%（AIAG：< 10% 好，10%–30% 勉强，> 30% 不可接受）",
            f"%study variation = {_f(sv, 1)}% (AIAG: < 10% good, 10%–30% marginal, > 30% unacceptable)")
    b.check(ct is not None and ct < 9, f"%贡献 = {_f(ct, 2)}%（< 1% 好，1%–9% 勉强）", f"%contribution = {_f(ct, 2)}% (< 1% good, 1%–9% marginal)")
    if tol is not None:
        b.check(tol < 30, f"%公差 = {_f(tol, 1)}%", f"%tolerance = {_f(tol, 1)}%")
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
    b.add("next", "改进测量系统后重新做一次 R&R，再用这个量具的数据做控制图和能力分析",
          "After improving the gauge, repeat the study before using its data for control charts or capability")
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
        b.add("findings", f"「{e['factor']}」各水平中均值最高的是 {best['level']}（{_f(best['mean'], 4)}），最低的是 {worst['level']}（{_f(worst['mean'], 4)}）；"
                          f"Tukey 比较中 {nsig}/{len(tk['pairs'])} 对差异显著，不共享字母的水平之间差异显著",
              f"For “{e['factor']}” the highest mean is {best['level']} ({_f(best['mean'], 4)}) and the lowest {worst['level']} ({_f(worst['mean'], 4)}); "
              f"{nsig}/{len(tk['pairs'])} Tukey pairs differ, and levels not sharing a letter differ")
    nl = r.get("n_large_resid") or 0
    b.check(nl <= max(1, 0.05 * r["n"]), f"标准化残差绝对值 > 2 的点有 {nl} 个（约 5% 属正常）",
            f"{nl} standardised residuals exceed 2 in absolute value (about 5% is normal)")
    if (r.get("max_abs_std_resid") or 0) > 3.5:
        b.add("cautions", f"最大标准化残差 {_f(r['max_abs_std_resid'], 2)}，可能有异常值，请核对", f"Largest standardised residual is {_f(r['max_abs_std_resid'], 2)}; check for outliers")
    if not r.get("balanced"):
        b.add("cautions", "各组合的数据个数不相等（不平衡），表中为调整平方和；Tukey 比较用的是原始均值，只是近似",
              "Cell counts differ (unbalanced); the table uses adjusted sums of squares and Tukey uses raw means, which is approximate")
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
        b.add("findings", f"波动约是平时的 {_f(bi['sd_ratio'], 2)} 倍", f"Variability is about {_f(bi['sd_ratio'], 2)} times the usual level")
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
    # 检查与注意
    n_after = (r.get("shift") or {}).get("n_after") or 0
    ws = {m.get("model"): m.get("weight") or 0 for m in models}
    b.check(r.get("ref_rows", 0) >= max(50, 5 * p), f"参考数据 {r.get('ref_rows')} 行（建议至少 {max(50, 5 * p)} 行，参数才估得稳）",
            f"{r.get('ref_rows')} reference rows (at least {max(50, 5 * p)} recommended for stable estimates)")
    b.check(n_after >= 5, f"变点之后有 {n_after} 个点用于估计偏移", f"{n_after} points after the change point are used to estimate the shift")
    if best in ("step", "drift") and abs(ws.get("step", 0) - ws.get("drift", 0)) < 0.3:
        b.add("cautions", f"阶跃和漂移的证据接近（{_f(ws.get('step', 0) * 100, 0)}% 对 {_f(ws.get('drift', 0) * 100, 0)}%），变点之后的点少时两者很难区分",
              f"Step and drift have similar support ({_f(ws.get('step', 0) * 100, 0)}% vs {_f(ws.get('drift', 0) * 100, 0)}%); they are hard to tell apart with few points after the change")
    if n_after < 5 and best not in ("none", "outlier"):
        b.add("cautions", "变点之后的点很少，偏移大小和方向的估计不确定性较大", "Few points follow the change point, so the size and direction of the shift are uncertain")
    if r.get("window_cut_by_alarm"):
        b.add("cautions", f"分析窗口从第 {r.get('window_start', 0) + 1} 行开始，以免把上一段报警混进来",
              f"The analysis window starts at row {r.get('window_start', 0) + 1} so that the previous alarm episode is left out")
    b.add("cautions", "计算把参考数据的均值和协方差当作真值；参考数据本身若不受控，结论会偏",
          "The reference mean and covariance are treated as known; if the reference data were not in control the conclusions will be biased")
    if sim:
        b.add("cautions", "和历史故障的相似度只是一个提示，不能代替现场排查", "Similarity to past faults is a hint, not a diagnosis; confirm on site")
    # 下一步
    if best not in ("none",):
        b.add("next", f"到第 {bi.get('change_label', al_lab)} 行前后查看操作记录、换料、维护和传感器校准",
              f"Check operating logs, material changes, maintenance and sensor calibration around row {bi.get('change_label', al_lab)}")
    if p > 1 and lead:
        b.add("next", f"在“质量控制图”页对「{lead[0]}」单独画图，确认偏移", f"Plot {lead[0]} alone on the Control charts page to confirm the shift")
    if best == "outlier":
        b.add("next", "如果之后几个点仍在报警，说明是持续变化：把报警行往后填几行再解释一次",
              "If the next few points also alarm, the change is sustained: enter a later alarm row and explain again")
    b.add("next", "排除原因后，用“从第几行起找”跳过这次报警，继续解释下一次", "After resolving it, set “search from row” past this alarm to explain the next one")
    return b.out()
