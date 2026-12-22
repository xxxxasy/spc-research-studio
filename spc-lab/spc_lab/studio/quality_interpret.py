"""第 3 轮分析功能的智能解读（中英文，规则式，不联网）。格式与 interpret.py 相同。"""
from __future__ import annotations

from typing import Any, Dict, Optional

from .interpret import ALPHA_DEFAULT, _B, _cap_grade, _f, _pe


def _num(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x


# ---------------------------------------------------------------- 非正态能力
def nonnormal(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    idx = (r.get("indices") or {}).get("percentile") or {}
    ppk = _num(idx.get("Ppk"))
    dz, de = r["dist_name"]["zh"], r["dist_name"]["en"]
    dz_ = (" " + dz) if dz[:1].isascii() and dz[:1].isalnum() else dz     # “按 3 参数……”：中文与数字之间留空格
    if ppk is None:
        b.headline(f"按{dz_}分布拟合，但无法计算 Ppk。", f"Fitted a {de} distribution, but Ppk is not defined.", "info")
    else:
        lvl, gz, ge = _cap_grade(ppk)
        b.headline(f"按{dz_}分布（百分位法）Ppk = {_f(ppk, 2)}，{gz}。",
                   f"With a {de} distribution (percentile method), Ppk = {_f(ppk, 2)}: {ge}.", lvl)
    p = r.get("p")
    ptx = r.get("p_text")
    if p is None and (not ptx or ptx.strip() in ("—", "-", "p = —")):
        three = r.get("dist") in ("lognormal3", "weibull3", "exponential2") or "参数" in dz
        pt = ("没有可用的 AD p 值（" + ("三参数分布" if three else "这个分布") + "的参数是从数据估计的，AD 统计量没有现成的 p 值表；可比较各分布的 A² 大小）")
        pte = ("no AD p-value is available (the " + ("three-parameter " if three else "") + "distribution's parameters are estimated from the data and "
               "there is no p-value table for the AD statistic; compare A² across distributions)")
    else:
        pt = ptx or _pe(p)
        pte = pt
    ok = p is None or p >= ALPHA_DEFAULT
    b.check(ok if p is not None else None, f"{dz}分布的拟合优度：AD = {_f(r.get('A2'), 3)}，{pt}",
            f"Goodness of fit of the {de} distribution: AD = {_f(r.get('A2'), 3)}, {pte}")
    if r.get("auto"):
        b.add("findings", "分布按 Anderson–Darling 统计量 A² 最小选出（A² 越小拟合越好；p 值越大越不能否定该分布）。",
              "The distribution was chosen by the smallest Anderson–Darling A² (smaller A² = better fit; a larger p means the "
              "distribution cannot be rejected).")
    rk = r.get("ranking") or []
    good = [f for f in rk if f.get("p") is not None and f["p"] >= ALPHA_DEFAULT]
    if len(good) > 1:
        names_z = "、".join(f["name"] for f in good[:4])
        names_e = ", ".join(f["name_en"] for f in good[:4])
        b.add("findings", f"有 {len(good)} 个分布都不被拒绝（{names_z}…）。拟合同样好的分布在尾部的分位数可能差别很大，"
                          "能力指数对分布选择很敏感，最好结合过程机理（例如单边有界的量、寿命数据）来选。",
              f"{len(good)} distributions are not rejected ({names_e}…). Distributions that fit equally well can differ a lot in "
              "the tails, so the index depends on the choice; use process knowledge (e.g. a one-sided bounded quantity, life data) to choose.")
    if not ok:
        b.add("cautions", "所选分布被拟合优度检验拒绝，指数和 PPM 不可靠。试试其他分布或 Johnson 变换。",
              "The chosen distribution is rejected by the goodness-of-fit test, so the index and PPM are unreliable. "
              "Try other distributions or the Johnson transform.")
    for f in rk:
        if f.get("lrt_p") is not None and f["dist"] == r.get("dist") and f["lrt_p"] >= ALPHA_DEFAULT:
            b.add("cautions", f"三参数模型相对两参数模型的似然比检验 {_pe(f['lrt_p'])}：阈值参数未必必要。",
                  f"Likelihood-ratio test of the 3-parameter vs the 2-parameter model {_pe(f['lrt_p'])}: the threshold may not be needed.")
    ppm = (r.get("ppm") or {}).get("expected") or {}
    if ppm.get("total") is not None:
        b.add("findings", f"按拟合分布，预计不合格品率 {_f(ppm['total'], 1)} PPM。",
              f"Expected nonconforming rate under the fitted distribution: {_f(ppm['total'], 1)} PPM.")
    zi = (r.get("indices") or {}).get("z") or {}
    if _num(zi.get("Ppk")) is not None and ppk is not None and abs(_num(zi["Ppk"]) - ppk) > 0.1:
        b.add("findings", f"Z 值法（由尾部概率换算）给 Ppk = {_f(zi['Ppk'], 2)}，与百分位法不同：两种定义在偏态分布下本来就不一致，"
                          "报告时注明所用方法。",
              f"The Z-score method (from tail probabilities) gives Ppk = {_f(zi['Ppk'], 2)}, unlike the percentile method; "
              "the two definitions differ for skewed data, so state which one you report.")
    tr = [t for t in (r.get("transforms") or []) if t.get("Ppk") is not None]
    if tr:
        parts_z = "；".join(f"{ {'none': '不变换（正态）', 'boxcox': 'Box-Cox', 'johnson': 'Johnson'}[t['transform']]} Ppk = {_f(t['Ppk'], 2)}"
                           for t in tr)
        parts_e = "; ".join(f"{ {'none': 'no transform (normal)', 'boxcox': 'Box-Cox', 'johnson': 'Johnson'}[t['transform']]} Ppk = {_f(t['Ppk'], 2)}"
                            for t in tr)
        b.add("findings", f"对照：{parts_z}。", f"For comparison: {parts_e}.")
    n = r.get("n") or 0
    if n < 100:
        b.add("cautions", f"样本只有 {n} 个。百分位法要外推到 0.135% 和 99.865% 分位数，样本少时尾部很不确定（建议 ≥ 100）。",
              f"Only {n} values. The percentile method extrapolates to the 0.135% and 99.865% percentiles, which are very "
              "uncertain with small samples (≥ 100 recommended).")
    b.add("next", "先确认过程稳定（控制图），再报告能力；在报告中写明分布、参数和指数的计算方法。",
          "Confirm stability with a control chart before reporting; state the distribution, its parameters and the index method.")
    return b.out()


# ---------------------------------------------------------------- 能力六合图
def sixpack(r: Dict[str, Any]) -> Dict[str, Any]:
    from .interpret import capability as cap_interp
    base = cap_interp(r["capability"])
    b = _B()
    b.level = base["level"]
    for lang in ("zh", "en"):
        b.d[lang] = {k: (list(v) if isinstance(v, list) else v) for k, v in base[lang].items() if k in b.d[lang]}
    top, bot = r["charts"]["top"]["kind"], r["charts"]["bottom"]["kind"]
    nt, nb = r.get("n_out_top", 0), r.get("n_out_bottom", 0)
    tz = {"I": "单值图", "Xbar": "X̄ 图"}[top]
    bz = {"MR": "移动极差图", "R": "极差图", "S": "标准差图"}[bot]
    if nt or nb:
        b.check(False, f"稳定性：{tz}有 {nt} 个点、{bz}有 {nb} 个点超出控制限",
                f"Stability: {nt} point(s) beyond the limits on the {top} chart and {nb} on the {bot} chart")
        b.add("cautions", "控制图上有超限点，过程可能不稳定，能力指数只描述这批数据，不能预测将来。",
              "There are points beyond the control limits; the process may be unstable, so the indices describe this sample "
              "only and do not predict future performance.")
        if b.level == "good":
            b.level = "warn"
    else:
        b.check(True, f"稳定性（只查超出控制限，即规则 1）：{tz}和{bz}都没有超出控制限的点",
                f"Stability (points beyond the limits only, rule 1): none on the {top} or {bot} chart")
    rf = r["charts"]["top"].get("rule_flags")
    if rf is not None:
        pts = sorted({i for ii in rf.values() for i in ii})
        lab = lambda i: str(i + 1)
        rules_z = "、".join(f"规则 {t}" for t in sorted(rf, key=int))
        if pts:
            b.check(False, f"非随机模式（西方电气规则 1、2、5、6，与控制图页的 we 预设相同）：{tz}第 {'、'.join(lab(i) for i in pts[:10])} "
                           f"{'等 ' if len(pts) > 10 else ''}个{'子组' if top == 'Xbar' else '点'}触发{rules_z}",
                    f"Non-random patterns (Western Electric rules 1, 2, 5, 6, as the control-chart page's 'we' preset): "
                    f"{', '.join(lab(i) for i in pts[:10])}{' …' if len(pts) > 10 else ''} on the {top} chart triggered "
                    + ", ".join(f"rule {t}" for t in sorted(rf, key=int)))
            b.add("cautions", "位置图上有连串类信号（没有点超限，但出现了偏移或趋势的模式），过程可能不稳定；"
                              "能力指数只描述这批数据。请到“质量控制图”页用同样的规则核查。",
                  "Run-rule signals on the location chart (a shift or trend pattern without points beyond the limits) suggest "
                  "the process may be unstable; the indices describe this sample only. Check on the control-chart page with the same rules.")
            if b.level == "good":
                b.level = "warn"
            for lang, pre in (("zh", "稳定性：一阶自相关"), ("en", "Stability: lag-1")):   # 能力解读里“没有发现明显不稳定”的勾不再成立
                b.d[lang]["checks"] = [c for c in b.d[lang]["checks"] if not (c[0] is True and str(c[1]).startswith(pre))]
        else:
            b.check(True, f"非随机模式：{tz}按西方电气规则 1、2、5、6 没有信号",
                    f"Non-random patterns: no Western Electric rule 1, 2, 5, 6 signals on the {top} chart")
    b.add("findings", "六合图的读法：先看左边两张控制图和最后 25 个子组（是否稳定、有无趋势），再看概率图（是否正态），"
                      "最后看直方图和能力图（组内 / 整体区间相对规格的位置）。",
          "How to read the sixpack: check the two control charts and the last 25 subgroups first (stability, trends), then the "
          "probability plot (normality), then the histogram and capability plot (within / overall intervals vs the specs).")
    return b.out()


# ---------------------------------------------------------------- 容差区间
def tolerance(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    nm, npar = r["normal"], r["nonparametric"]
    pp, cc = _f(100 * r["p"], 2), _f(100 * r["conf"], 2)
    side = r["sides"]
    if side == "two":
        iz = f"[{_f(nm['lower'], 4)}, {_f(nm['upper'], 4)}]"
    elif side == "lower":
        iz = f"≥ {_f(nm['lower'], 4)}"
    else:
        iz = f"≤ {_f(nm['upper'], 4)}"
    if side == "two":
        sz_, se_ = f"落在 {iz} 内", f"lie in {iz}"
    elif side == "lower":
        sz_, se_ = f"不低于 {_f(nm['lower'], 4)}", f"are at least {_f(nm['lower'], 4)}"
    else:
        sz_, se_ = f"不超过 {_f(nm['upper'], 4)}", f"are at most {_f(nm['upper'], 4)}"
    norm0 = r.get("normality") or {}
    rejected = norm0.get("p") is not None and norm0["p"] < ALPHA_DEFAULT
    if rejected and not npar.get("attained"):
        b.headline(f"数据不像正态（AD {_pe(norm0['p'])}），正态容差区间（{pp}% 的个体{sz_}）不可信；"
                   f"非参数区间需要至少 {npar.get('n_needed')} 个数据，现在不够。",
                   f"The data do not look normal (AD {_pe(norm0['p'])}), so the normal tolerance interval ({pp}% of values {se_}) is not trustworthy; "
                   f"a nonparametric interval needs at least {npar.get('n_needed')} values, which you do not have yet.", "warn")
    elif rejected:
        b.headline(f"数据不像正态（AD {_pe(norm0['p'])}），正态容差区间不可信；请以下面的非参数区间为准。",
                   f"The data do not look normal (AD {_pe(norm0['p'])}), so the normal tolerance interval is not trustworthy; use the nonparametric interval below.",
                   "warn")
        b.add("findings", f"（参考）按正态分布：有 {cc}% 的把握至少 {pp}% 的个体{sz_}（k = {_f(nm['k'], 4)}）。",
              f"(For reference) assuming normality: with {cc}% confidence at least {pp}% of individual values {se_} (k = {_f(nm['k'], 4)}).")
    else:
        b.headline(f"按正态分布，有 {cc}% 的把握至少 {pp}% 的个体{sz_}（k = {_f(nm['k'], 4)}）。",
                   f"Assuming normality, with {cc}% confidence at least {pp}% of individual values {se_} (k = {_f(nm['k'], 4)}).",
                   "info")
    mz = {"exact": "精确法（Odeh–Owen 数值积分）", "howe": "Howe (1969) 近似", "guenther": "Guenther (1977) 修正",
          "noncentral_t": "非中心 t 分布（单侧精确）"}
    me = {"exact": "the exact method (Odeh–Owen numerical integration)", "howe": "Howe's (1969) approximation",
          "guenther": "Guenther's (1977) correction", "noncentral_t": "the noncentral t distribution (exact one-sided)"}
    b.add("findings", f"k 因子用{mz[nm['method']]}计算。", f"The k factor uses {me[nm['method']]}.")
    if nm.get("k_all"):
        ka = nm["k_all"]
        b.add("findings", f"三种双侧 k 对照：精确 {_f(ka['exact'], 4)}，Howe {_f(ka['howe'], 4)}，Guenther {_f(ka['guenther'], 4)}。",
              f"Two-sided k compared: exact {_f(ka['exact'], 4)}, Howe {_f(ka['howe'], 4)}, Guenther {_f(ka['guenther'], 4)}.")
    norm = r.get("normality") or {}
    if norm.get("p") is not None:
        b.check(norm["p"] >= ALPHA_DEFAULT, f"正态性（AD）{_pe(norm['p'])}", f"Normality (AD) {_pe(norm['p'])}")
        if norm["p"] < ALPHA_DEFAULT:
            b.add("cautions", "数据不服从正态，正态容差区间的覆盖率不可信；请看非参数区间，或先做变换。",
                  "The data are not normal, so the normal tolerance interval's coverage is not trustworthy; use the "
                  "nonparametric interval or transform first.")
    if npar.get("attained"):
        lo = npar.get("lower")
        hi = npar.get("upper")
        b.add("findings", f"非参数（顺序统计量）区间：[{_f(lo, 4)}, {_f(hi, 4)}]，实际置信水平 {_f(100 * npar['achieved_conf'], 2)}%。",
              f"Nonparametric (order-statistic) interval: [{_f(lo, 4)}, {_f(hi, 4)}], achieved confidence "
              f"{_f(100 * npar['achieved_conf'], 2)}%.")
    else:
        b.add("cautions", f"样本太少，非参数区间达不到 {cc}% 的置信水平：需要至少 {npar.get('n_needed')} 个数据。",
              f"Too few values for a nonparametric interval at {cc}% confidence: at least {npar.get('n_needed')} are needed.")
    b.add("findings", "容差区间描述个体值的范围（覆盖比例 + 置信水平），不同于均值的置信区间，也不同于单个新值的预测区间。",
          "A tolerance interval bounds individual values (coverage + confidence); it is neither a confidence interval for the "
          "mean nor a prediction interval for one new value.")
    return b.out()


# ---------------------------------------------------------------- 合理子组检验
def rational(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    v = r["verdict"]
    a = r["anova"]
    xb = r["xbar"]
    nout, k = len(xb["out"]), r["k"]
    if v == "ok":
        b.headline("没有检出子组间的异常波动（这不能证明子组划分合理）。",
                   "No unusual between-subgroup variation was detected (this does not prove the subgrouping is rational).", "info")
        b.add("cautions", "这项检验只看两件事：子组均值之间的差异相对组内波动是否过大（方差分析），以及 X̄ 图超限的比例。"
                          f"不显著可能只是子组数或组内样本少、检验把握度不够（本例 {k} 个子组）；它也发现不了组内混入多个流"
                          "（多腔、多台设备）这类问题——那样组内波动反而偏大、组间差异显得更小。是否合理还要结合取样方式判断。",
              "The check looks at only two things: whether subgroup means differ too much relative to within-subgroup variation "
              f"(ANOVA), and the share of points beyond the X̄ limits. A non-significant result may simply reflect low power "
              f"with few subgroups or small subgroups ({k} subgroups here); it also cannot detect several streams mixed within "
              "subgroups (cavities, machines), which inflate within variation and make between-subgroup differences look smaller. "
              "Judge rationality from how the samples were taken as well.")
    elif v == "check":
        b.headline("子组划分需要核查：子组之间有明显差异。", "Check the subgrouping: subgroups differ noticeably.", "warn")
    else:
        b.headline(f"子组很可能不合理：X̄ 图上 {nout}/{k} 个点超限，子组均值的波动远大于组内波动所能解释的。",
                   f"The subgroups are probably not rational: {nout}/{k} points beyond the X̄ limits; subgroup means vary far "
                   "more than within-subgroup variation explains.", "bad")
    b.check(a["p"] >= 0.001, f"方差分析 F = {_f(a['F'], 3)}（df {a['df_between']}, {a['df_within']}），{_pe(a['p'])}",
            f"ANOVA F = {_f(a['F'], 3)} (df {a['df_between']}, {a['df_within']}), {_pe(a['p'])}")
    b.check(xb["frac_out"] <= 0.05, f"X̄ 图（按组内 σ 定限）超限点 {nout}/{k} = {_f(100 * xb['frac_out'], 1)}%（稳定过程约 0.27%）",
            f"X̄ chart (limits from within σ): {nout}/{k} = {_f(100 * xb['frac_out'], 1)}% beyond limits (≈ 0.27% for a stable process)")
    if r.get("ratio_means") is not None:
        b.add("findings", f"子组均值的实际标准差（移动极差法）是组内推算值 σw/√n 的 {_f(r['ratio_means'], 2)} 倍；"
                          f"整体标准差是组内的 {_f(r['ratio_overall_within'], 2)} 倍。",
              f"The actual SD of the subgroup means (moving range) is {_f(r['ratio_means'], 2)} × the value σw/√n implied by "
              f"within-subgroup variation; the overall SD is {_f(r['ratio_overall_within'], 2)} × the within SD.")
    if r.get("icc") is not None:
        b.add("findings", f"子组间方差分量占总方差的 {_f(100 * r['icc'], 1)}%（组内相关系数）。",
              f"The between-subgroup variance component is {_f(100 * r['icc'], 1)}% of the total (intraclass correlation).")
    b.add("findings", "原理：合理子组要求组内只有短期的随机波动，组间才包含可能的过程变化。如果每个子组内的数据来自同一时刻、"
                      "同一模具或同一批料，组内波动偏小，按它算出的 X̄ 图控制限就太窄，几乎所有点都会“超限”——"
                      "这不是过程失控，而是子组取法让控制限失去意义。",
          "Rationale: a rational subgroup contains only short-term random variation, so any process change shows up between "
          "subgroups. If each subgroup comes from the same instant, cavity or batch, within-subgroup variation is too small, the "
          "X̄ limits computed from it are too narrow, and nearly every point 'goes out' — not because the process is out of "
          "control, but because the subgrouping makes the limits meaningless.")
    if v != "ok":
        b.add("next", "检查子组内是否混入了不同的流（多腔模具、多台设备）、或组间是否存在固有的批间差异。"
                      "若批间差异是过程固有的，可改用 I-MR 图监控子组均值，或用三向图（I-MR-R/S）。",
              "Check whether subgroups mix streams (multi-cavity moulds, several machines) or whether batch-to-batch differences "
              "are inherent. If they are, monitor the subgroup means with an I-MR chart or use a three-way (I-MR-R/S) chart.")
    wl = r.get("within_lag1_test") or {}
    if wl.get("p") is not None and wl["p"] < ALPHA_DEFAULT:
        # 组内相关对 s² 的影响：E[s²] = σ²·[1 − (2/(n(n−1)))·Σ_k (n−k)ρ_k]，负相关使 s² 偏大，正相关使 s² 偏小
        e0, cr = wl.get("expected_independent"), wl.get("corrected")
        if cr > 0:
            zh = ("组内相邻值正相关：组内样本方差会偏小，组内 σ 可能被低估，按它定的 X̄ 图控制限偏窄、误报增多。"
                  "常见原因是一个子组的数据取得太近（同一时刻、同一刀具状态）。")
            en = ("Positive within-subgroup correlation: the within-subgroup variance is biased low, so the within-subgroup σ may be "
                  "underestimated and the X̄ limits are too narrow (more false alarms). Values taken too close together "
                  "(same instant, same tool state) are a common cause.")
        else:
            zh = ("组内相邻值负相关（例如高低交替）：组内样本方差会偏大，组内 σ 可能被高估，控制限偏宽、可能漏报。"
                  "可检查子组内是否交替来自两个来源。")
            en = ("Negative within-subgroup correlation (e.g. alternating high/low): the within-subgroup variance is biased "
                  "high, so the within-subgroup σ may be overestimated and the limits too wide (missed signals). Check whether values "
                  "alternate between two sources within a subgroup.")
        b.add("cautions", f"子组内相邻值的自相关 r₁ = {_f(r.get('within_lag1'), 2)}；按子组均值中心化后，即使数据独立 r₁ 的期望也约为 "
                          f"{_f(e0, 2)}，校正后 {_f(cr, 2)}（置换检验 {_pe(wl['p'])}）。" + zh,
              f"Within-subgroup lag-1 autocorrelation r₁ = {_f(r.get('within_lag1'), 2)}; after centring by subgroup means its "
              f"expectation under independence is about {_f(e0, 2)}, so the corrected value is {_f(cr, 2)} (permutation test "
              f"{_pe(wl['p'])}). " + en)
    if k < 20:
        b.add("cautions", f"只有 {k} 个子组，结论不稳（常用建议 20–25 个）。",
              f"Only {k} subgroups; conclusions are tentative (20–25 is the usual advice).")
    return b.out()


# ---------------------------------------------------------------- 测量系统
def _grr_level(pct: Optional[float]):
    if pct is None:
        return "info"
    return "good" if pct < 10 else ("warn" if pct <= 30 else "bad")


def gage_nested(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    pct = r.get("pct_study_grr")
    lvl = _grr_level(pct)
    word = {"good": ("可接受", "acceptable"), "warn": ("勉强可接受", "marginal"), "bad": ("不可接受", "not acceptable"),
            "info": ("—", "—")}[lvl]
    b.headline(f"嵌套型量具 R&R：%研究变异 = {_f(pct, 1)}%，{word[0]}（AIAG：< 10% 好，10–30% 视用途，> 30% 不行）。",
               f"Nested gauge R&R: %study variation = {_f(pct, 1)}%, {word[1]} (AIAG: < 10% good, 10–30% depends, > 30% not acceptable).", lvl)
    if r.get("crossed_like"):
        pz = f"，同编号读数一致性检验 p = {_f(r.get('p_same_label'), 4)}" if r.get("p_same_label") is not None else ""
        pe = f", same-label agreement test p = {_f(r.get('p_same_label'), 4)}" if r.get("p_same_label") is not None else ""
        b.check(False, f"每名操作员测的零件编号完全相同（{r.get('parts_per_operator')} 个），而且同一编号在不同操作员下的读数明显一致{pz}：数据看起来是交叉设计",
                f"Every operator measured the same part labels ({r.get('parts_per_operator')}) and readings with the same label agree across operators{pe}: the data look like a crossed design")
        b.add("cautions", "如果这些编号确实是同一批零件、每个人都测过（非破坏性测量），这是交叉设计，应改用“交叉型量具 R&R”："
                          "嵌套模型把同一零件在不同操作员下当成不同零件，零件 × 操作员交互作用会混进再现性和零件间变异，结果不对。"
                          "只有当编号只是在每名操作员内部重新编号（破坏性试验，各人测的是不同的样品）时，嵌套结果才适用。",
              "If these labels really are the same parts measured by everyone (non-destructive), this is a crossed design and the crossed gauge R&R "
              "should be used: the nested model treats the same part under different operators as different parts, so the part × operator "
              "interaction leaks into reproducibility and part-to-part variation. The nested result applies only when labels are merely "
              "renumbered within each operator (destructive tests, different samples per person).")
        if b.level == "good":
            b.level = "warn"
    elif r.get("labels_reused"):
        b.add("findings", "各操作员的零件都用同一套编号，但同一编号在不同操作员下的读数并不比随机更一致，"
                          "符合“每人各自编号、测的是不同样品”的嵌套设计，按嵌套模型分析。",
              "All operators use the same part labels, but readings with the same label agree no better than chance, which fits a nested "
              "design with labels renumbered per operator; the nested model is used.")
    if r.get("pct_tol_grr") is not None:
        b.check(r["pct_tol_grr"] <= 30, f"%公差 = {_f(r['pct_tol_grr'], 1)}%", f"%tolerance = {_f(r['pct_tol_grr'], 1)}%")
    if r.get("ndc") is not None:
        b.check(r["ndc"] >= 5, f"可区分类别数 ndc = {r['ndc']}（≥ 5 为好）", f"Number of distinct categories ndc = {r['ndc']} (≥ 5 is good)")
    comps = {c.get("source_en"): c for c in r.get("components") or []}
    rep, rpd = comps.get("Repeatability"), comps.get("Reproducibility (operator)")
    if rep and rpd and rep.get("pct_contribution") is not None and rpd.get("pct_contribution") is not None:
        if rpd["pct_contribution"] > rep["pct_contribution"]:
            b.add("findings", "再现性（操作员）大于重复性：操作员之间的差异是主要问题，应统一测量方法、培训。",
                  "Reproducibility (operator) exceeds repeatability: differences between operators dominate; standardise the method and train.")
        else:
            b.add("findings", "重复性大于再现性：量具本身的重复测量波动是主要问题（量具、夹具、环境）。",
                  "Repeatability exceeds reproducibility: the gauge's own repeat variation dominates (gauge, fixture, environment).")
    b.add("findings", "嵌套设计用于破坏性试验：每个零件只由一名操作员测量，所以零件效应嵌套在操作员之下，无法估计操作员 × 零件交互作用；"
                      "重复测量假设同一批（同质）零件可代替同一零件。",
          "The nested design is for destructive tests: each part is measured by one operator only, so parts are nested within "
          "operators and the operator × part interaction cannot be estimated; replicates assume homogeneous parts from one batch.")
    b.add("cautions", "破坏性试验中零件间的“同质”假设一旦不成立，零件差异会被算进重复性，量具变异被高估。",
          "If the parts within a batch are not homogeneous, part differences are counted as repeatability and gauge variation is overstated.")
    return b.out()


def _kappa_word(k: Optional[float]):
    if k is None:
        return "—", "—", None
    if k >= 0.9:
        return "很好", "excellent", True
    if k >= 0.7:
        return "可接受", "acceptable", True
    return "不足", "poor", False


def attribute(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    has_std = r.get("has_standard")
    if has_std:
        kap = ((r.get("kappa_all_vs_standard") or {}).get("overall") or {}).get("kappa")
        agr_row = r.get("all_vs_standard") or {}
        lab_z, lab_e = "所有检验员 vs 标准", "all appraisers vs standard"
    else:
        kap = ((r.get("kappa_between") or {}).get("overall") or {}).get("kappa")
        agr_row = r.get("between") or {}
        lab_z, lab_e = "检验员之间", "between appraisers"
    agr = agr_row.get("pct")
    nsamp = agr_row.get("inspected")
    ci_ = agr_row.get("ci") or [None, None]
    wz, we, ok = _kappa_word(kap)
    lvl = "info" if ok is None else ("good" if ok and kap >= 0.9 else ("warn" if ok else "bad"))
    few = nsamp is not None and nsamp < 30
    if few and lvl == "good":
        lvl = "warn"
    ciz = f"（95% 置信区间 {_f(ci_[0], 1)}%–{_f(ci_[1], 1)}%）" if ci_[0] is not None else ""
    cie = f" (95% CI {_f(ci_[0], 1)}%–{_f(ci_[1], 1)}%)" if ci_[0] is not None else ""
    nz = f"，{nsamp} 个样品" if nsamp is not None else ""
    ne = f", {nsamp} samples" if nsamp is not None else ""
    fz = "；样品太少，“很好”只是这批样品上的结果" if few and wz == "很好" else ("；样品偏少，结论把握有限" if few else "")
    fe = "; with this few samples 'excellent' holds only for these samples" if few and wz == "很好" else ("; few samples, so the conclusion is uncertain" if few else "")
    b.headline(f"属性一致性（{lab_z}{nz}）：Fleiss κ = {_f(kap, 3)}，{wz}；完全一致的样品占 {_f(agr, 1)}%{ciz}{fz}。",
               f"Attribute agreement ({lab_e}{ne}): Fleiss κ = {_f(kap, 3)}, {we}; {_f(agr, 1)}% of samples fully agree{cie}{fe}.", lvl)
    if few:
        b.add("cautions", f"只有 {nsamp} 个样品：一致率的置信区间很宽（下限 {_f(ci_[0], 1)}%），κ 也不稳定。"
                          "AIAG 建议至少 50 个样品，并包含接近判定界限的样品；一般至少要 20–30 个才能下结论。",
              f"Only {nsamp} samples: the agreement CI is wide (lower end {_f(ci_[0], 1)}%) and κ is unstable. AIAG suggests at least 50 samples "
              "including borderline ones; at least 20–30 are usually needed for a conclusion.")
    for row in r.get("within") or []:
        kw = ((r.get("kappa_within") or {}).get(row["label"]) or {}).get("overall", {}).get("kappa")
        b.check(kw is None or kw >= 0.7, f"检验员 {row['label']} 自身一致 {_f(row['pct'], 1)}%（κ = {_f(kw, 3)}）",
                f"Appraiser {row['label']} within: {_f(row['pct'], 1)}% (κ = {_f(kw, 3)})")
    for row in r.get("vs_standard") or []:
        kv = ((r.get("kappa_vs_standard") or {}).get(row["label"]) or {}).get("overall", {}).get("kappa")
        b.check(kv is None or kv >= 0.7, f"检验员 {row['label']} 与标准一致 {_f(row['pct'], 1)}%（κ = {_f(kv, 3)}）",
                f"Appraiser {row['label']} vs standard: {_f(row['pct'], 1)}% (κ = {_f(kv, 3)})")
    if r.get("ordinal"):
        kw = r.get("kendall_between") or {}
        if kw.get("W") is not None:
            b.add("findings", f"有序数据：检验员之间的 Kendall 和谐系数 W = {_f(kw['W'], 3)}（{_pe(kw.get('p'))}），"
                              "W 接近 1 表示各检验员排序一致。",
                  f"Ordinal data: Kendall's coefficient of concordance between appraisers W = {_f(kw['W'], 3)} "
                  f"({_pe(kw.get('p'))}); W near 1 means the appraisers rank the samples alike.")
        kc = r.get("kendall_all_vs_standard") or {}
        if kc.get("coef") is not None:
            b.add("findings", f"与标准的 Kendall 相关系数 = {_f(kc['coef'], 3)}。", f"Kendall's correlation with the standard = {_f(kc['coef'], 3)}.")
    b.add("findings", "κ 扣除了碰巧一致的部分：κ = 1 完全一致，κ = 0 与随机一致相同。AIAG 常用 κ ≥ 0.75 为良好；更严格的标准是 κ ≥ 0.9 为很好、κ < 0.7 需改进。",
          "κ removes chance agreement: κ = 1 is perfect, κ = 0 is no better than chance. AIAG treats κ ≥ 0.75 as good; "
          "a stricter rule reads κ ≥ 0.9 as excellent and κ < 0.7 as needing improvement.")
    mis = [m for m in (r.get("misclassification") or []) if m.get("mixed")]
    if mis:
        b.add("next", "检查评级前后不一致的样品（“混合”评级），通常是边界样品或判定标准不清。",
              "Review samples with mixed ratings; they are usually borderline parts or unclear acceptance criteria.")
    return b.out()


def linearity(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    reg = r["regression"]
    ps, pa = reg.get("p_slope"), (r.get("bias_avg") or {}).get("p")
    lin_sig = ps is not None and ps < ALPHA_DEFAULT
    bias_sig = pa is not None and pa < ALPHA_DEFAULT
    lvl = "good" if not lin_sig and not bias_sig else "warn"
    b.headline(("量具线性不显著、" if not lin_sig else "量具存在显著线性（偏倚随参考值变化）、") +
               ("平均偏倚不显著。" if not bias_sig else "平均偏倚显著。"),
               ("No significant linearity" if not lin_sig else "Significant linearity (bias changes with the reference value)") +
               ("; no significant average bias." if not bias_sig else "; significant average bias."), lvl)
    b.check(not lin_sig, f"斜率 = {_f(reg['slope'], 5)}，{_pe(ps)}（检验斜率是否为 0）",
            f"Slope = {_f(reg['slope'], 5)}, {_pe(ps)} (test of zero slope)")
    b.check(not bias_sig, f"平均偏倚 = {_f(r['bias_avg']['bias'], 5)}，{_pe(pa)}", f"Average bias = {_f(r['bias_avg']['bias'], 5)}, {_pe(pa)}")
    if r.get("linearity") is not None:
        b.add("findings", f"线性 = |斜率| × 过程变异 = {_f(r['linearity'], 4)}，%线性 = {_f(r['pct_linearity'], 2)}%。",
              f"Linearity = |slope| × process variation = {_f(r['linearity'], 4)}; %linearity = {_f(r['pct_linearity'], 2)}%.")
    sig_refs = [p_ for p_ in (r.get("per_reference") or []) if p_.get("p") is not None and p_["p"] < ALPHA_DEFAULT]
    if sig_refs:
        vz = "、".join(_f(p_["reference"], 4) for p_ in sig_refs[:5])
        b.add("findings", f"在参考值 {vz} 处偏倚显著。", f"Bias is significant at reference value(s) {vz}.")
    if reg.get("r2") is not None and reg["r2"] < 0.5 and lin_sig:
        b.add("cautions", f"回归 R² = {_f(reg['r2'], 2)} 较低，偏倚的散布大，线性结论受个别点影响。",
              f"R² = {_f(reg['r2'], 2)} is low; the bias is scattered, so the linearity result depends on a few points.")
    if lin_sig:
        b.add("next", "量具在量程内的偏倚不同：在多个点校准，或只在偏倚可接受的量程内使用。",
              "The bias varies across the range: calibrate at several points or restrict use to the range where bias is acceptable.")
    return b.out()


def type1(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    cg, cgk = r.get("Cg"), r.get("Cgk")
    ok = cg is not None and cgk is not None and cg >= 1.33 and cgk >= 1.33
    b.headline(f"类型 1 量具研究：Cg = {_f(cg, 2)}，Cgk = {_f(cgk, 2)}，" + ("能力足够（均 ≥ 1.33）。" if ok else "能力不足（要求 ≥ 1.33）。"),
               f"Type 1 gauge study: Cg = {_f(cg, 2)}, Cgk = {_f(cgk, 2)}; " + ("capable (both ≥ 1.33)." if ok else "not capable (≥ 1.33 required)."),
               "good" if ok else "bad")
    K, L = r["k_pct"], r["width"]
    b.add("findings", f"Cg = (K/100 × 公差) / (L × s)，Cgk = (K/200 × 公差 − |偏倚|) / (L/2 × s)，K = {_f(K, 1)}%、L = {_f(L, 1)}"
                      "（常用默认 K = 20%、L = 6，见 Bosch Booklet 10）。",
          f"Cg = (K/100 × tolerance) / (L × s), Cgk = (K/200 × tolerance − |bias|) / (L/2 × s), K = {_f(K, 1)}%, L = {_f(L, 1)} "
          "(usual defaults K = 20%, L = 6; see Bosch Booklet 10).")
    b.check(cg is not None and cg >= 1.33, f"Cg = {_f(cg, 2)}（重复性占公差的 {_f(r.get('pct_var_repeat'), 1)}%）",
            f"Cg = {_f(cg, 2)} (repeatability is {_f(r.get('pct_var_repeat'), 1)}% of the tolerance)")
    b.check(not r.get("bias_significant"), f"偏倚 = {_f(r['bias'], 5)}，t 检验 {_pe(r.get('p'))}",
            f"Bias = {_f(r['bias'], 5)}, t test {_pe(r.get('p'))}")
    if r.get("pct_resolution") is not None:
        b.check(r["pct_resolution"] <= 5, f"分辨率占公差 {_f(r['pct_resolution'], 2)}%（建议 ≤ 5%）",
                f"Resolution is {_f(r['pct_resolution'], 2)}% of the tolerance (≤ 5% recommended)")
    if cg is not None and cgk is not None and cg >= 1.33 > cgk:
        b.add("next", "Cg 达标而 Cgk 不达标：重复性够好，但偏倚太大，先校准量具。",
              "Cg passes but Cgk does not: repeatability is fine but bias is too large; calibrate the gauge first.")
    if r["n"] < 50:
        b.add("cautions", f"只测了 {r['n']} 次，Bosch 建议 50 次（至少 25 次）。",
              f"Only {r['n']} measurements; Bosch recommends 50 (at least 25).")
    return b.out()
