"""正态性、过程能力、假设检验、蒙特卡洛 ARL、单条路径的解读。"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from ._common import ALPHA_DEFAULT, _B, _f, _pe, pct_text, phrase, known_params_caution


# ---------------------------------------------------------------- 正态性
def normality(r: Dict[str, Any]) -> Dict[str, Any]:
    """按样本量分级：n < 8 无法判断；8 ≤ n < 30 把握度低；n ≥ 30 正常；n 很大时轻微偏离也会显著。
    “没有拒绝”从不写成“是正态”。"""
    b = _B()
    sw, ad, ds = r.get("shapiro_wilk") or {}, r.get("anderson_darling") or {}, r.get("describe") or {}
    n = ds.get("n") or ad.get("n") or sw.get("n") or 0
    p_sw, p_ad = sw.get("p"), ad.get("p")
    ps = [p for p in (p_sw, p_ad) if p is not None]
    reject = any(p < ALPHA_DEFAULT for p in ps)
    tiny = (not ps) or (n and n < 8)
    if n and n >= 2 and ds.get("sd") == 0:
        # 常数列：问题是数据没有波动，不是样本少（第 43 条）
        b.headline(f"数据没有波动（{n} 个值全部等于 {_f(ds.get('mean'))}），无法判断分布。",
                   f"The data do not vary (all {n} values equal {_f(ds.get('mean'))}), so the distribution cannot be judged.", "warn")
        b.add("next", "检查量具分辨率是否太粗、数据是否被取整或录入时填了同一个值；数据有波动后再做正态性检验",
              "Check whether the gauge resolution is too coarse, the data were rounded, or one value was entered for every row; test normality once the data vary")
        return b.out()
    if reject:
        if n and n < 8:
            b.headline(f"数据很可能不服从正态分布（只有 {n} 个值，结论仍需更多数据确认）。",
                       f"The data are probably not normally distributed (only {n} values; more data are needed to confirm).", "warn")
        else:
            b.headline("数据很可能不服从正态分布。", "The data are probably not normally distributed.", "warn")
    elif tiny:
        b.headline(f"样本太少（{n} 个值），无法判断分布。" if n else "样本太少，无法判断分布。",
                   f"Too few values ({n}) to judge the distribution." if n else "Too few values to judge the distribution.", "warn")
    elif n < 30:
        b.headline(f"没有拒绝正态假设（样本较少，n = {n}，把握度低）。",
                   f"Normality is not rejected (small sample, n = {n}, so the test has little power).", "info")
    else:
        b.headline("没有拒绝正态假设。", "Normality is not rejected.", "good")
    if p_sw is not None:
        if p_sw >= ALPHA_DEFAULT:
            b.check(True, f"Shapiro-Wilk {_pe(p_sw)}（≥ 0.05：没有拒绝正态）",
                    f"Shapiro-Wilk {_pe(p_sw)} (≥ 0.05: normality not rejected)")
        else:
            b.check(False, f"Shapiro-Wilk {_pe(p_sw)}（< 0.05：拒绝正态）",
                    f"Shapiro-Wilk {_pe(p_sw)} (< 0.05: normality rejected)")
    if p_ad is not None:
        if p_ad >= ALPHA_DEFAULT:
            b.check(True, f"Anderson-Darling {_pe(p_ad)}（≥ 0.05：没有拒绝正态）",
                    f"Anderson-Darling {_pe(p_ad)} (≥ 0.05: normality not rejected)")
        else:
            b.check(False, f"Anderson-Darling {_pe(p_ad)}（< 0.05：拒绝正态）",
                    f"Anderson-Darling {_pe(p_ad)} (< 0.05: normality rejected)")
    elif n and n < 8:
        b.check(None, "Anderson-Darling 检验需要至少 8 个值，没有计算", "The Anderson-Darling test needs at least 8 values and was not run")
    sk, ku = ds.get("skewness"), ds.get("kurtosis")
    if sk is not None:
        if abs(sk) >= 1:
            b.add("findings", f"偏度 {_f(sk, 2)}，分布明显{'右' if sk > 0 else '左'}偏。",
                  f"Skewness {_f(sk, 2)}: clearly {'right' if sk > 0 else 'left'}-skewed.")
        elif abs(sk) >= 0.5:
            b.add("findings", f"偏度 {_f(sk, 2)}，有轻度{'右' if sk > 0 else '左'}偏。",
                  f"Skewness {_f(sk, 2)}: mildly {'right' if sk > 0 else 'left'}-skewed.")
        else:
            b.add("findings", f"偏度 {_f(sk, 2)}，大致对称。", f"Skewness {_f(sk, 2)}: roughly symmetric.")
    if ku is not None and abs(ku) >= 1:
        b.add("findings", f"超额峰度 {_f(ku, 2)}，尾部比正态{'更厚' if ku > 0 else '更薄'}。",
              f"Excess kurtosis {_f(ku, 2)}: tails are {'heavier' if ku > 0 else 'lighter'} than normal.")
    if n and n < 30 and reject:
        b.add("cautions", f"样本只有 {n} 个，拒绝正态可能只是一两个极端值造成的：请先在概率图上看是哪几个点偏离，查明它们是否为录入或测量错误，再决定是否按非正态处理。",
              f"Only {n} values: the rejection may be caused by one or two extreme values. Find the departing points on the probability plot and check them for recording or measurement errors before treating the data as non-normal.")
    elif n and n < 30:
        b.add("cautions", f"样本只有 {n} 个，检验的把握度低：“没有拒绝”不等于“证明是正态”。",
              f"Only {n} values: the test has little power, so 'not rejected' does not prove normality.")
    elif not reject:
        b.add("cautions", "“没有拒绝正态假设”只说明数据和正态不矛盾，不等于证明数据就是正态；请结合正态概率图看。",
              "'Normality not rejected' only means the data do not contradict normality; it does not prove it. Check the probability plot.")
    if n and n > 2000:
        b.add("cautions", f"样本有 {n} 个，很轻微的偏离也会被判为显著；请结合概率图看偏离是否有实际影响。",
              f"With {n} values even tiny departures are significant; check the probability plot for practical impact.")
    b.add("cautions", "如果数据有时间顺序，先看控制图：过程不稳定（有偏移、漂移或自相关）时，正态性检验的结论没有意义。",
          "If the data are time-ordered, check a control chart first: when the process is unstable (shifts, drift, autocorrelation), a normality test is not meaningful.")
    if reject:
        b.add("next", "算过程能力时选“Box-Cox 变换”，或改用非参数检验。",
              "For capability analysis choose the Box-Cox transform, or use nonparametric tests.")
        b.add("next", "画单值控制图时注意误报会增多；EWMA 对非正态更稳健。",
              "Individuals charts give more false alarms on non-normal data; EWMA is more robust.")
        if n and n > 2000:
            b.add("next", "样本很大时先看概率图：如果偏离很轻微，按正态计算的结果可能仍然够用。",
                  "With a very large sample, look at the probability plot first: if the departure is slight, normal-theory results may still be adequate.")
    elif tiny:
        b.add("next", "先多收集数据（至少 8 个才能做 Anderson-Darling 检验，30 个以上结论才比较可靠），或改用不依赖正态的方法（如符号检验、Wilcoxon 检验）。",
              "Collect more data first (at least 8 for the Anderson-Darling test, 30+ for a reliable conclusion), or use methods that do not assume normality (sign or Wilcoxon tests).")
        b.add("next", "这么少的数据不建议直接做过程能力分析。", "With this few values, do not go straight to a capability analysis.")
    elif n < 30:
        b.add("next", "结合正态概率图看点是否大致落在直线上；能多收集数据就多收集，再重新检验。",
              "Check whether the points on the probability plot lie roughly on a line; collect more data if you can and test again.")
        b.add("next", "可以做 t 检验；做过程能力分析时注意样本偏少，指数的置信区间会很宽。",
              "A t-test is reasonable; for capability analysis note the small sample, so the index intervals will be wide.")
    else:
        b.add("next", "可以继续做过程能力分析或 t 检验；正态概率图可以帮助确认尾部有没有偏离。",
              "You can go on to capability analysis or t-tests; the probability plot helps confirm the tails do not depart.")
    return b.out()


# ---------------------------------------------------------------- 过程能力
def _cap_grade(v: float) -> tuple:
    if v >= 1.67:
        return "good", "很好（≥ 1.67）", "excellent (≥ 1.67)"
    if v >= 1.33:
        return "good", "达标（≥ 1.33）", "capable (≥ 1.33)"
    if v >= 1.0:
        return "warn", "勉强（1.00–1.33）", "marginal (1.00–1.33)"
    return "bad", "不达标（< 1.00）", "not capable (< 1.00)"


def _confirm(lo: Optional[float], est: float) -> tuple:
    """按置信下限能确认到哪一档：(中文, 英文, 是否确认 ≥ 1.33)。"""
    if lo is None:
        return "", "", est >= 1.33
    if lo >= 1.67:
        return "置信下限也 ≥ 1.67", "the lower limit is also ≥ 1.67", True
    if lo >= 1.33:
        return (("可以确认 ≥ 1.33，不能确认 ≥ 1.67" if est >= 1.67 else "可以确认 ≥ 1.33"),
                ("confirms ≥ 1.33 but not ≥ 1.67" if est >= 1.67 else "confirms ≥ 1.33"), True)
    if lo >= 1.0:
        return (("只能确认 ≥ 1.00，不能确认 ≥ 1.33" if est >= 1.33 else "可以确认 ≥ 1.00"),
                ("confirms only ≥ 1.00, not ≥ 1.33" if est >= 1.33 else "confirms ≥ 1.00"), False)
    return "置信下限低于 1.00，还不能确认达标", "the lower limit is below 1.00, so capability is not confirmed", False


def _conf_pct(c: Any) -> str:
    try:
        return f"{float(c) * 100:g}%"
    except (TypeError, ValueError):
        return "95%"


def _ci_row(r: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    for row in (r.get("ci") or {}).get("rows") or []:
        if row.get("index") == name:
            return row
    return None


def capability(r: Dict[str, Any]) -> Dict[str, Any]:
    """按样本量分级（n < 30 只作参考，30 ≤ n < 100 标“样本偏少”）；过程不稳定或有明显自相关时降为警告并以 Ppk 为主。"""
    b = _B()
    w, o = r.get("within") or {}, r.get("overall") or {}
    cpk, ppk, cp, pp = w.get("Cpk"), o.get("Ppk"), w.get("Cp"), o.get("Pp")
    main = cpk if cpk is not None else ppk
    if main is None:
        if r.get("johnson_tail_unestimable"):
            b.headline("规格限在拟合的 Johnson 有界分布的端点之外，尾部无法估计，没有给出能力指数。",
                       "The specification limit lies beyond the bound of the fitted bounded Johnson distribution; "
                       "the tail cannot be estimated, so no capability index is given.", "warn")
            b.add("cautions", "这个端点是从样本估出的，不说明真实过程在规格限以外没有不合格品；不要把它读成 0 ppm。请改用非正态分布拟合或增加数据。",
                  "The bound is estimated from the sample and does not mean the process has no nonconforming parts beyond the limit; "
                  "do not read it as 0 ppm. Use a non-normal distribution fit or collect more data.")
            return b.out()
        b.headline("没有规格限，无法计算能力指数。", "No specification limits, so no capability index.", "info")
        return b.out()
    n = r.get("n") or 0
    stab = r.get("stability") or {}
    unstable = bool(stab.get("unstable"))
    citab = r.get("ci") or {}
    conf = citab.get("conf") or o.get("conf") or 0.95
    cpct = _conf_pct(conf)
    one_sided = citab.get("bound") == "lower"
    lvl, gz, ge = _cap_grade(main)
    name = "Cpk" if cpk is not None else "Ppk"
    if unstable and ppk is not None:
        # 不稳定时组内（短期）σ 不代表实际波动，Cpk 会高估；以整体的 Ppk 为主
        plvl = _cap_grade(ppk)[0]
        cz = f"（Cpk = {_f(cpk, 2)} 只反映短期波动，会高估实际能力）" if cpk is not None else ""
        ce = f" (Cpk = {_f(cpk, 2)} reflects only short-term variation and overstates the real capability)" if cpk is not None else ""
        b.headline(f"过程不稳定或有明显自相关，能力指数不可靠：以 Ppk = {_f(ppk, 2)} 为准{cz}。",
                   f"The process is unstable or clearly autocorrelated, so the indices are unreliable: rely on Ppk = {_f(ppk, 2)}{ce}.",
                   "bad" if plvl == "bad" else "warn")
    elif n and n < 30:
        row = _ci_row(r, name)
        lo = row.get("lower") if row else None
        lz = ((f"，单侧 {cpct} 置信下限 {_f(lo, 2)}" if one_sided else f"，{cpct} 置信区间下限 {_f(lo, 2)}") if lo is not None else "")
        le = ((f", one-sided {cpct} lower confidence limit {_f(lo, 2)}" if one_sided else f", lower end of the {cpct} CI {_f(lo, 2)}") if lo is not None else "")
        b.headline(f"样本太少（n = {n}），能力指数只作参考：{name} = {_f(main, 2)}{lz}。",
                   f"Too few values (n = {n}); treat the index as a rough guide only: {name} = {_f(main, 2)}{le}.",
                   "bad" if lvl == "bad" else "warn")
    else:
        sz = "（样本偏少）" if n and n < 100 else ""
        se = " (small sample)" if n and n < 100 else ""
        row_m = _ci_row(r, name)
        lo_m = row_m.get("lower") if row_m else None
        if lvl == "good" and lo_m is not None:
            cz_, ce_, ok_ = _confirm(lo_m, main)
            bz = f"单侧 {cpct} 置信下限" if one_sided else f"{cpct} 置信下限"
            be = f"one-sided {cpct} lower confidence limit" if one_sided else f"{cpct} lower confidence limit"
            if ok_:
                gw = "很好" if lo_m >= 1.67 else "达标"
                pt = "（点估计在“很好”档）" if gw != gz[:2] else ""
                pte = " (the estimate is in the 'excellent' band)" if gw != gz[:2] else ""
                b.headline(f"过程能力{gw}：{name} = {_f(main, 2)}{pt}，{bz} {_f(lo_m, 2)}，{cz_}{sz}。",
                           f"The process is capable: {name} = {_f(main, 2)}{pte}, {be} {_f(lo_m, 2)}, which {ce_}{se}.", lvl)
            else:
                b.headline(f"{name} 的点估计 {_f(main, 2)} 达标，但{bz}只有 {_f(lo_m, 2)}：{cz_}，需要更多数据确认{sz}。",
                           f"The {name} estimate {_f(main, 2)} meets the target, but the {be} is only {_f(lo_m, 2)}: it {ce_}; more data are needed to confirm{se}.", "warn")
        elif lvl == "good":
            b.headline(f"过程能力{gz[:2]}：{name} = {_f(main, 2)}{sz}。", f"The process is capable: {name} = {_f(main, 2)}{se}.", lvl)
        elif lvl == "warn":
            b.headline(f"过程能力勉强：{name} = {_f(main, 2)}，低于常用的 1.33{sz}。",
                       f"Capability is marginal: {name} = {_f(main, 2)}, below the usual 1.33{se}.", lvl)
        else:
            b.headline(f"过程能力不足：{name} = {_f(main, 2)}，会产生较多不合格品{sz}。",
                       f"The process is not capable: {name} = {_f(main, 2)}; expect many nonconforming parts{se}.", lvl)
    if unstable:
        why_z, why_e = [], []
        if stab.get("lag1_notable"):
            why_z.append(f"一阶自相关 {_f(stab.get('lag1'), 2)}")
            why_e.append(f"lag-1 autocorrelation {_f(stab.get('lag1'), 2)}")
        if stab.get("beyond_notable"):
            cz_ = "单值图" if stab.get("chart") == "I" else "X̄ 图"
            ce_ = "individuals chart" if stab.get("chart") == "I" else "X̄ chart"
            why_z.append(f"{cz_}有 {stab.get('n_beyond')} 个点超出 3σ 控制限（在控时预计约 {_f(stab.get('expected_beyond'), 1)} 个）")
            why_e.append(f"{stab.get('n_beyond')} point(s) beyond the 3σ limits of the {ce_} (about {_f(stab.get('expected_beyond'), 1)} expected in control)")
        b.check(False, "稳定性：" + "；".join(why_z), "Stability: " + "; ".join(why_e))
        b.add("cautions", "能力指数假设过程稳定、各点独立。正自相关或均值漂移时，组内（移动极差或子组内）σ 偏小，Cpk 会明显高于实际能力；这时 Ppk 更接近实际，但也只描述这批数据。",
              "Capability indices assume a stable process with independent points. With positive autocorrelation or a drifting mean the within (moving-range or subgroup) σ is too small and Cpk overstates the real capability; Ppk is closer to reality but describes only this data set.")
        b.add("next", "先用控制图（单值图或 X̄ 图）找出不稳定的原因并消除；有自相关时可到“预测”页用时间序列模型处理，再评价能力。",
              "First find and remove the causes of instability with a control chart (individuals or X̄); for autocorrelation, model it on the Forecast page, then assess capability.")
    elif stab.get("lag1") is not None:
        b.check(True, f"稳定性：一阶自相关 {_f(stab.get('lag1'), 2)}，超出 3σ 的点 {stab.get('n_beyond', 0)} 个，没有发现明显不稳定",
                f"Stability: lag-1 autocorrelation {_f(stab.get('lag1'), 2)}, {stab.get('n_beyond', 0)} point(s) beyond 3σ, no clear instability")
    if cpk is not None:
        g = _cap_grade(cpk)
        crow = _ci_row(r, "Cpk")
        clo = crow.get("lower") if crow else None
        lz = (f"，{'单侧 ' if one_sided else ''}{cpct} 置信下限 {_f(clo, 2)}" if clo is not None else "")
        le = (f", {'one-sided ' if one_sided else ''}{cpct} lower confidence limit {_f(clo, 2)}" if clo is not None else "")
        if n and n < 30:
            ok_c = None if cpk >= 1.0 else False       # 样本太少：点估计达标也只作参考，用中性标记
        elif clo is not None and cpk >= 1.33 and clo < 1.33:
            ok_c = None
            lz += "，还不能确认 ≥ 1.33"
            le += ", not yet confirming ≥ 1.33"
        else:
            ok_c = cpk >= 1.33
            if clo is not None and cpk >= 1.33:
                cz2, ce2, _ = _confirm(clo, cpk)
                lz, le = lz + f"，{cz2}", le + f", which {ce2}"
        b.check(ok_c, f"Cpk（组内，短期）= {_f(cpk, 2)}，{g[1]}{lz}", f"Cpk (within, short-term) = {_f(cpk, 2)}, {g[2]}{le}")
    if ppk is not None:
        g = _cap_grade(ppk)
        row = _ci_row(r, "Ppk")
        if row and (row.get("lower") is not None or row.get("upper") is not None):
            lo, hi = row.get("lower"), row.get("upper")
        else:
            ci = o.get("Ppk_ci")
            lo, hi = (ci[0], ci[1]) if ci else (None, None)
            one_sided = False
        if lo is not None and hi is None or one_sided and lo is not None:
            cz, ce = f"，单侧 {cpct} 置信下限 {_f(lo, 2)}", f", one-sided {cpct} lower confidence limit {_f(lo, 2)}"
        elif lo is not None and hi is not None:
            cz, ce = f"，{cpct} 置信区间 {_f(lo, 2)}–{_f(hi, 2)}", f", {cpct} CI {_f(lo, 2)}–{_f(hi, 2)}"
        else:
            cz = ce = ""
        if n and n < 30:
            ok_p = None if ppk >= 1.0 else False
        elif lo is not None and ppk >= 1.33 and lo < 1.33:
            ok_p = None
        else:
            ok_p = ppk >= 1.33
            if lo is not None and ppk >= 1.33:
                cz2, ce2, _ = _confirm(lo, ppk)
                cz, ce = cz + f"，{cz2}", ce + f", which {ce2}"
        b.check(ok_p, f"Ppk（整体，长期）= {_f(ppk, 2)}，{g[1]}{cz}", f"Ppk (overall, long-term) = {_f(ppk, 2)}, {g[2]}{ce}")
        if lo is not None and lo < 1.33 <= ppk:
            b.add("cautions", "Ppk 的点估计达标，但置信下限低于 1.33，样本还不足以确认达标。",
                  "The Ppk estimate meets 1.33 but its lower confidence limit does not; more data are needed to confirm.")
    sgi = r.get("subgroups") or {}
    if sgi.get("singletons"):
        labs = "、".join(sgi.get("singleton_labels") or [])
        b.add("cautions", f"有 {sgi['singletons']} 个子组只有 1 个值（子组 {labs}{' 等' if sgi['singletons'] > len(sgi.get('singleton_labels') or []) else ''}）："
                          "单个值提供不了组内波动（自由度 0），没有参与组内 σ 和 Cp / Cpk 的计算，只计入整体 σ。",
              f"{sgi['singletons']} subgroup(s) have a single value (subgroup {', '.join(sgi.get('singleton_labels') or [])}): a single value carries no "
              "within-subgroup variation (0 degrees of freedom), so it is left out of the within σ and Cp / Cpk and only enters the overall σ.")
    if cp is not None and cpk is not None and cp - cpk > 0.2:
        b.add("findings", f"Cp = {_f(cp, 2)} 明显高于 Cpk = {_f(cpk, 2)}：过程均值偏离规格中心。把均值调回中心，Cpk 最多可升到 {_f(cp, 2)}。",
              f"Cp = {_f(cp, 2)} is well above Cpk = {_f(cpk, 2)}: the mean is off-center. Re-centering could raise Cpk up to {_f(cp, 2)}.")
    elif cp is not None and cpk is not None:
        b.add("findings", "过程基本居中（Cp 与 Cpk 接近）；要提高能力需要减小波动。",
              "The process is roughly centered (Cp ≈ Cpk); improving capability means reducing variation.")
    if cpk and ppk and ppk < 0.85 * cpk:
        b.add("findings", f"Ppk（{_f(ppk, 2)}）比 Cpk（{_f(cpk, 2)}）低很多：长期波动大于短期波动，过程可能有偏移、漂移或自相关。",
              f"Ppk ({_f(ppk, 2)}) is much lower than Cpk ({_f(cpk, 2)}): long-term variation exceeds short-term, suggesting shifts, drift or autocorrelation.")
        if not unstable:
            b.add("next", "先用控制图检查过程是否稳定，找到并消除偏移原因后再评价能力。",
                  "Check stability with a control chart first; remove the causes of shifts before judging capability.")
    ppm = (r.get("ppm") or {}).get("expected_overall") or {}
    if ppm.get("total") is not None:
        b.add("findings", f"按整体正态模型预计不合格品率约 {_f(ppm['total'], 1)} PPM（每百万件）。",
              f"Expected nonconforming rate (overall normal model): about {_f(ppm['total'], 1)} PPM.")
    obs = (r.get("ppm") or {}).get("observed") or {}
    if obs.get("total"):
        b.add("findings", f"样本中实际超出规格的比例折合 {_f(obs['total'], 1)} PPM。",
              f"Observed out-of-spec rate in the sample: {_f(obs['total'], 1)} PPM.")
    norm = r.get("normality") or {}
    p = norm.get("p")
    transformed = bool(r.get("boxcox") or r.get("johnson"))
    if p is not None:
        b.check(p >= ALPHA_DEFAULT, f"{'变换后' if transformed else ''}正态性（{norm.get('test', 'AD')}）{_pe(p)}",
                f"Normality{' after transform' if transformed else ''} ({norm.get('test', 'AD')}) {_pe(p)}")
        if p < ALPHA_DEFAULT:
            b.add("cautions", "数据不服从正态，能力指数和 PPM 可能不准。" + ("" if transformed else "可以选“Box-Cox 变换”或“Johnson 变换”重算。"),
                  "The data are not normal, so the indices and PPM may be inaccurate." + ("" if transformed else " Try the Box-Cox or Johnson transform."))
    if r.get("boxcox"):
        lam = (r.get("boxcox") or {}).get("lambda_used")
        b.add("findings", f"已做 Box-Cox 变换（λ = {_f(lam, 2)}），指数在变换后的尺度上计算。",
              f"Box-Cox transform applied (λ = {_f(lam, 2)}); indices are on the transformed scale.")
    elif r.get("johnson"):
        fam = (r.get("johnson") or {}).get("family") or ""
        b.add("findings", f"已做 Johnson {fam} 变换，指数在变换后的尺度上计算。",
              f"Johnson {fam} transform applied; indices are on the transformed scale.")
    if n and n < 100:
        b.add("cautions", f"样本只有 {n} 个，能力指数的不确定性较大，常用建议是至少 100 个数据。",
              f"Only {n} values: the indices are uncertain; at least 100 is a common recommendation.")
    spec = r.get("spec") or {}
    if (spec.get("lsl") is None) != (spec.get("usl") is None):
        b.add("cautions", "只给了单侧规格限，所以没有 Cp / Pp，只看单侧指数。",
              "Only one specification limit, so Cp/Pp are not defined; read the one-sided index.")
    if n and n < 30:
        b.add("next", "继续收集数据（至少 30 个，最好 100 个以上）再下结论；在那之前只看置信下限。",
              "Collect more data (at least 30, preferably 100+) before drawing conclusions; until then rely on the lower confidence limit.")
    if lvl != "good":
        b.add("next", "找出波动的主要来源（量具、原料、设备、班次），用假设检验或方差分析比较各因素。",
              "Look for the main sources of variation (gauge, material, machine, shift) and compare them with tests or ANOVA.")
    b.add("next", "导出报告前确认数据来自稳定的过程。", "Before reporting, confirm the data come from a stable process.")
    if cpk is not None:
        b.alts("cpk", skip=-1)
    if cpk is not None and ppk is not None:
        b.alts("cp_vs_pp", skip=-1)
    return b.out()


# ---------------------------------------------------------------- 假设检验
TEST_EN = {
    "t_one": "one-sample t-test", "t_two": "two-sample t-test", "t_paired": "paired t-test",
    "prop_one": "one-proportion test", "prop_two": "two-proportion test", "var_one": "one-variance test",
    "var_two": "two-variance test", "anova": "one-way ANOVA", "levene": "test for equal variances",
    "welch_anova": "Welch's ANOVA",
    "sign": "sign test", "wilcoxon": "Wilcoxon signed-rank test", "mann_whitney": "Mann-Whitney test",
}


# 各检验的参数名（用于按备择假设的方向写结论）：(中文, 英文, 参数非负)
_PARAM = {
    "t_one": ("均值", "the mean", False), "t_paired": ("配对差值的均值", "the mean paired difference", False),
    "t_two": ("两组均值之差（μ₁ − μ₂）", "the difference in means (μ₁ − μ₂)", False),
    "prop_one": ("比例", "the proportion", True), "prop_two": ("两组比例之差（p₁ − p₂）", "the difference in proportions (p₁ − p₂)", False),
    "var_one": ("标准差", "the standard deviation", True), "var_two": ("方差比（σ₁²/σ₂²）", "the variance ratio (σ₁²/σ₂²)", True),
    "sign": ("中位数", "the median", False), "wilcoxon": ("位置（伪中位数）", "the location (pseudo-median)", False),
}
_PARAM_PAIRED_WIL = ("配对差值的位置（伪中位数）", "the location (pseudo-median) of the paired differences", False)


def _ci_digits(lo: Optional[float], hi: Optional[float], est: Optional[float] = None) -> int:
    """置信区间显示的小数位数：至少 3 位，并让区间宽度保留 2 位有效数字（与结果表一致，量纲小的数据不被取整）。"""
    vals = [v for v in (lo, hi) if v is not None]
    width = abs(hi - lo) if lo is not None and hi is not None else None
    if width is None or width == 0:
        ref = abs(est - vals[0]) if est is not None and vals else None
        width = ref if ref else (abs(vals[0]) if vals and vals[0] else None)
    if not width or not math.isfinite(width):
        return 3
    return int(min(10, max(3, math.ceil(-math.log10(width)) + 1)))


def _fx(v: Any, d: int) -> str:
    """按固定小数位显示（不用科学计数法），去掉末尾的 0。"""
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if x != 0 and (abs(x) >= 1e5 or abs(x) < 10 ** (-d)):
        return _f(x, d)
    return f"{x:.{d}f}"


def _df_txt(df: Any) -> str:
    if isinstance(df, (list, tuple)):
        return "(" + ", ".join(_f(v) for v in df) + ")"
    return _f(df)


def _n_txt(n: Any) -> tuple:
    """(中文, 英文) 样本量：多组时写“25 组，每组 n = 5”或“25 组，n = 3–7”。"""
    if isinstance(n, (list, tuple)) and n:
        if len(n) <= 3:
            return "各组 n = " + ", ".join(str(v) for v in n), "group n = " + ", ".join(str(v) for v in n)
        lo, hi = min(n), max(n)
        if lo == hi:
            return f"{len(n)} 组，每组 n = {lo}", f"{len(n)} groups, n = {lo} each"
        return f"{len(n)} 组，n = {lo}–{hi}", f"{len(n)} groups, n = {lo}–{hi}"
    return f"n = {n}", f"n = {n}"


def _group_claim(tid: str, alt: str, g1: str, g2: str) -> Optional[tuple]:
    """Mann-Whitney / 方差分析 / Levene 的备择假设说法（中英文），按方向写。"""
    if tid == "mann_whitney":
        if alt == "greater":
            return f"「{g1}」组的值倾向于比「{g2}」组大", f"values in “{g1}” tend to be larger than in “{g2}”"
        if alt == "less":
            return f"「{g1}」组的值倾向于比「{g2}」组小", f"values in “{g1}” tend to be smaller than in “{g2}”"
        return f"「{g1}」组和「{g2}」组的值有大小差异", f"one of “{g1}” and “{g2}” tends to have larger values"
    if tid in ("anova", "welch_anova"):
        return "至少有一组均值不同", "at least one group mean differs"
    if tid == "levene":
        return "至少有一组方差不同", "at least one group variance differs"
    return None
_REL = {"greater": ("大于", "greater than"), "less": ("小于", "less than"), "two-sided": ("不等于", "different from")}


def _null_value(hyp: str) -> Optional[str]:
    """从 “H₀: μ = 1.3；H₁: …” 里取出原假设的数值。"""
    m = re.search(r"H₀:\s*[^=；;]*=\s*([-+0-9.eE]+)", hyp or "")
    return m.group(1) if m else None


def _claim(tid: str, alt: str, hyp: str, paired: bool = False) -> Optional[tuple]:
    """(中文, 英文) 备择假设的说法，例如 (“均值大于 1.3”, “the mean is greater than 1.3”)。"""
    par, rel, v = (_PARAM_PAIRED_WIL if tid == "wilcoxon" and paired else _PARAM.get(tid)), _REL.get(alt), _null_value(hyp)
    if not par or not rel or v is None:
        return None
    return f"{par[0]}{rel[0]} {v}", f"{par[1]} is {rel[1]} {v}"


def _n_min(n: Any) -> Optional[int]:
    if isinstance(n, bool):
        return None
    if isinstance(n, (int, float)):
        return int(n)
    if isinstance(n, (list, tuple)) and n and all(isinstance(v, (int, float)) for v in n):
        return int(min(n))
    return None


def hypothesis(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    tid = (r.get("input") or {}).get("test") or ""
    name_zh, name_en = r.get("name") or tid, TEST_EN.get(tid, tid)
    p = r.get("p")
    conf = r.get("conf") or 0.95
    alpha = round(1 - conf, 4) if 0 < conf < 1 else ALPHA_DEFAULT
    if p is None:
        b.headline(f"{name_zh}没有得到 p 值。", f"The {name_en} returned no p-value.", "info")
        return b.out()
    sig = p < alpha
    hyp = r.get("hypothesis") or ""
    hyp_en = r.get("hypothesis_en") or ("" if re.search(r"[\u4e00-\u9fff]", hyp) else hyp)
    alt = r.get("alternative") or "two-sided"
    inp = r.get("input") or {}
    paired = bool(inp.get("column2")) and tid == "wilcoxon"
    groups = [str(g) for g in (inp.get("groups") or [])]
    claim = _claim(tid, alt, hyp, paired)
    if claim is None and tid in ("mann_whitney", "anova", "levene", "welch_anova"):
        claim = _group_claim(tid, alt, groups[0] if groups else "第 1 组", groups[1] if len(groups) > 1 else "第 2 组")
    nmin = _n_min(r.get("n"))
    small = nmin is not None and nmin < 20
    multi = isinstance(r.get("n"), (list, tuple)) and len(r.get("n")) > 2
    cz, ce = claim if claim else (None, None)
    if cz is None and "H₁:" in hyp:   # 没有参数名的检验：直接用 H₁ 的说法
        cz = hyp.split("H₁:", 1)[1].strip() or None
    if ce is None and "H₁:" in hyp_en:
        ce = hyp_en.split("H₁:", 1)[1].strip() or None
    if sig:
        hz = f"有证据表明{cz}" if cz else "差异有统计学意义"
        he = f"there is evidence that {ce}" if ce else "the difference is statistically significant"
        b.headline(f"在 {alpha:g} 水平上拒绝原假设：{hz}（{_pe(p)}）。",
                   f"Reject the null hypothesis at the {alpha:g} level: {he} ({_pe(p)}).", "warn")
    else:
        if small and isinstance(r.get("n"), (list, tuple)) and (multi or tid in ("levene", "anova", "welch_anova")):
            sz, se = f"（各组最少只有 {nmin} 个，检验力有限）", f" (the smallest group has only {nmin} values, so power is limited)"
        else:
            sz = "（可能是样本太少）" if small else ""
            se = " (possibly because the sample is small)" if small else ""
        hz = f"没有足够证据说明{cz}" if cz else "没有足够证据说明存在差异"
        he = f"not enough evidence that {ce}" if ce else "not enough evidence of a difference"
        b.headline(f"在 {alpha:g} 水平上不能拒绝原假设（{_pe(p)}）：{hz}{sz}。",
                   f"Fail to reject the null hypothesis at the {alpha:g} level ({_pe(p)}): {he}{se}.", "info")
    if hyp:
        b.add("findings", f"检验：{name_zh}；{hyp}", f"Test: {name_en}; {hyp_en}" if hyp_en else f"Test: {name_en}")
    if len(groups) == 2 and tid in ("t_two", "var_two", "mann_whitney", "prop_two"):
        sym = {"t_two": ("μ", "μ"), "var_two": ("σ", "σ"), "prop_two": ("p", "p")}.get(tid)
        if sym:
            b.add("findings", f"第 1 组（{sym[0]}₁）=「{groups[0]}」，第 2 组（{sym[0]}₂）=「{groups[1]}」。",
                  f"Group 1 ({sym[1]}₁) = “{groups[0]}”, group 2 ({sym[1]}₂) = “{groups[1]}”.")
        else:
            b.add("findings", f"第 1 组（X）=「{groups[0]}」，第 2 组（Y）=「{groups[1]}」。",
                  f"Group 1 (X) = “{groups[0]}”, group 2 (Y) = “{groups[1]}”.")
    st = r.get("statistic") or {}
    df_z = f"，自由度 {_df_txt(r['df'])}" if r.get("df") is not None else ""
    df_e = f", df = {_df_txt(r['df'])}" if r.get("df") is not None else ""
    st_en = st.get("name_en") or st.get("name", "")
    if st.get("value") is not None:
        b.add("findings", f"统计量 {st.get('name', '')} = {_f(st['value'])}" + df_z,
              f"Statistic {st_en} = {_f(st['value'])}" + df_e)
    elif st.get("name"):
        b.add("findings", f"统计量 {st.get('name', '')}：—（无定义）", f"Statistic {st_en}: — (undefined)")
    if tid == "anova" and isinstance(r.get("levene"), dict) and r["levene"].get("p") is not None:
        lp = r["levene"]["p"]
        wl = r.get("welch") or {}
        if lp < alpha:
            wz = f"；Welch 方差分析的 {_pe(wl['p'])}" if wl.get("p") is not None else ""
            we = f"; Welch's ANOVA gives {_pe(wl['p'])}" if wl.get("p") is not None else ""
            b.add("cautions", f"各组方差不相等（Brown-Forsythe 检验 {_pe(lp)}）：经典 F 检验假定方差相等，结论可能不可靠{wz}。"
                              "建议改用“Welch 方差分析（方差不等）”，两两比较用 Games–Howell 法。",
                  f"Group variances differ (Brown-Forsythe {_pe(lp)}): the classical F test assumes equal variances, so its conclusion may be "
                  f"unreliable{we}. Use Welch's ANOVA (unequal variances) with Games–Howell pairwise comparisons.")
        else:
            b.add("findings", f"各组方差没有明显差异（Brown-Forsythe 检验 {_pe(lp)}），经典 F 检验的等方差前提大致成立。",
                  f"No clear difference in group variances (Brown-Forsythe {_pe(lp)}), so the equal-variance assumption of the F test looks reasonable.")
    if tid == "welch_anova" and r.get("games_howell"):
        gh = r["games_howell"]
        sg = [g for g in gh if g.get("significant")]
        if sg:
            lst = "、".join(f"「{g['b']}」−「{g['a']}」= {_f(g['diff'], 4)}（p = {_f(g['p'], 3)}）" for g in sg[:4])
            lst_en = "; ".join(f"“{g['b']}” − “{g['a']}” = {_f(g['diff'], 4)} (p = {_f(g['p'], 3)})" for g in sg[:4])
            b.add("findings", f"Games–Howell 两两比较：{len(sg)}/{len(gh)} 对差异显著：{lst}" + ("等" if len(sg) > 4 else ""),
                  f"Games–Howell pairwise comparisons: {len(sg)}/{len(gh)} pairs differ: {lst_en}" + (" …" if len(sg) > 4 else ""))
        else:
            b.add("findings", f"Games–Howell 两两比较：{len(gh)} 对中没有一对差异显著。",
                  f"Games–Howell pairwise comparisons: none of the {len(gh)} pairs differ significantly.")
    ds_ = (r.get("input") or {}).get("data") or {}
    if ds_.get("text_zh"):
        b.add("findings", "数据：" + ds_["text_zh"], "Data: " + ds_.get("text_en", ""))
    ci = r.get("ci")
    ci_ok = isinstance(ci, (list, tuple)) and len(ci) == 2 and (ci[0] is not None or ci[1] is not None)
    dg = _ci_digits(ci[0], ci[1], r.get("estimate")) if ci_ok else 4
    if r.get("estimate") is not None and r.get("estimate_label"):
        el_en = r.get("estimate_label_en") or {"样本中位数": "sample median"}.get(
            r["estimate_label"], "Hodges–Lehmann estimate" if "Hodges" in r["estimate_label"] else "estimate")
        b.add("findings", f"估计值 {_fx(r['estimate'], max(4, dg))}：{r['estimate_label']}。", f"Estimate {_fx(r['estimate'], max(4, dg))}: {el_en}.")
    if tid == "wilcoxon" and r.get("n_total") is not None:
        unit_z, unit_e = ("对", "pairs") if paired else ("个值", "values")
        nz0 = r.get("n_zero") if r.get("n_zero") is not None else r["n_total"] - (r.get("n") or 0)
        if nz0:
            what_z = "差值为 0" if paired else "等于假设值"
            what_e = "with a zero difference" if paired else "equal to the hypothesised value"
            b.add("findings", f"原始 {r['n_total']} {unit_z}，{nz0} {('对' if paired else '个')}{what_z}，已去掉，检验用 n = {r['n']}。",
                  f"{r['n_total']} {unit_e}; {nz0} {what_e} dropped; the test uses n = {r['n']}.")
            if nz0 > r["n_total"] / 2:
                b.add("cautions", f"一半以上（{nz0}/{r['n_total']}）的{'配对差值为 0' if paired else '值等于假设值'}：Wilcoxon 检验只用剩下的 {r['n']} 个，"
                                  "信息损失很大；大量 0 往往说明测量分辨率不够，结论要谨慎，可以同时看符号检验或直接描述 0 的比例。",
                      f"More than half ({nz0}/{r['n_total']}) are {'zero differences' if paired else 'equal to the hypothesised value'}: the Wilcoxon test uses only the remaining {r['n']}, "
                      "losing a lot of information; many zeros often mean the gauge resolution is too coarse, so be cautious and also look at the sign test or the share of zeros.")
        meth = r.get("method") or ""
        if "正态近似" in meth and (r.get("n") or 0) <= 50:
            b.add("cautions", "样本小且有并列值，p 值用了正态近似，只作参考。", "Small sample with ties: the p-value uses a normal approximation; treat it as a guide only.")
        elif "有结" in meth:
            b.add("findings", "数据有并列值（平局），p 值按平均秩的条件精确分布计算。",
                  "There are tied values; the p-value uses the exact conditional distribution of the average ranks.")
    if tid in ("wilcoxon", "mann_whitney") and isinstance(ci, (list, tuple)) and ci[0] is None and ci[1] is None \
            and r.get("estimate_label") and "没有计算" not in r["estimate_label"]:
        b.add("findings", f"样本太少，给不出有限的 {_conf_pct(conf)} 置信区间。", f"Too few values for a finite {_conf_pct(conf)} confidence interval.")
    if tid == "sign" and isinstance(ci, (list, tuple)) and ci[0] is None and ci[1] is None:
        mc = r.get("ci_max_conf")
        b.add("findings", f"样本太少，给不出有限的 {_conf_pct(conf)} 置信区间（{r.get('n_total', '')} 个值最多只能给出 {_f(100 * mc, 4)}% 的区间）。" if mc else
              f"样本太少，给不出有限的 {_conf_pct(conf)} 置信区间。",
              f"Too few values for a finite {_conf_pct(conf)} confidence interval ({r.get('n_total', '')} values allow at most {_f(100 * mc, 4)}%)." if mc else
              f"Too few values for a finite {_conf_pct(conf)} confidence interval.")
    if tid == "sign" and r.get("n_total") is not None and r["n_total"] != r.get("n"):
        b.add("findings", f"原始 {r['n_total']} 个值，{r['n_total'] - r['n']} 个等于假设中位数被去掉，检验用 n = {r['n']} 个。",
              f"{r['n_total']} values, {r['n_total'] - r['n']} equal to the hypothesised median dropped; the test uses n = {r['n']}.")
    if ci_ok:
        # 符号检验、Wilcoxon、Mann-Whitney：次序统计量区间实际达到的置信度（保留 2 位小数，与备注一致）
        cp = f"{float(r['ci_conf']) * 100:.2f}%" if r.get("ci_conf") else _conf_pct(conf)
        cp_en = cp
        nonneg = (_PARAM.get(tid) or ("", "", False))[2]
        rng = r.get("param_range") if isinstance(r.get("param_range"), (list, tuple)) else [0 if nonneg else None, None]
        ach_z = "实际达到的置信度" if r.get("ci_conf") else ""
        meth_z = ("（" + "；".join(v for v in (ach_z, r.get("ci_method") or "") if v) + "）") if (ach_z or r.get("ci_method")) else ""
        cm = r.get("ci_method") or ""
        meth_e = {"Newcombe 混合得分区间": " (Newcombe hybrid score)", "Clopper-Pearson 精确区间": " (Clopper-Pearson exact)",
                  "Wilson 得分区间": " (Wilson score)"}.get(cm, "")
        if not meth_e and cm.startswith("Walsh"):
            meth_e = " (order statistics of the Walsh averages" + (", exact)" if "精确" in cm else ", normal approximation)")
        elif not meth_e and cm.startswith("两组间差值"):
            meth_e = " (order statistics of the between-group differences" + (", exact)" if "精确" in cm else ", normal approximation)")
        if r.get("ci_conf"):
            meth_e = " (achieved confidence" + ("; " + meth_e.strip()[1:-1] if meth_e else "") + ")"
        F = lambda v: _fx(v, dg)
        if ci[0] is not None and ci[1] is not None:
            b.add("findings", f"{cp} 置信区间{meth_z}：{F(ci[0])} 到 {F(ci[1])}。",
                  f"{cp_en} confidence interval{meth_e}: {F(ci[0])} to {F(ci[1])}.")
        elif ci[0] is not None:
            hi_z, hi_e = (f"（上限为 {_f(rng[1])}）", f" (upper end {_f(rng[1])})") if rng[1] is not None else ("（上限为正无穷）", " (no upper limit)")
            b.add("findings", f"单侧 {cp} 下置信限 {F(ci[0])}{hi_z}{meth_z}。",
                  f"One-sided {cp_en} lower confidence bound {F(ci[0])}{hi_e}{meth_e}.")
            if tid == "prop_one" and r.get("events") == 0 and ci[0] <= 0:
                v0 = _null_value(hyp)
                b.add("findings", f"样本中没有事件，下界只能取 0" + (f"：数据不支持比例大于 {v0}。" if v0 else "。"),
                      "There are no events in the sample, so the lower bound can only be 0" + (f": the data give no support for a proportion above {v0}." if v0 else "."))
        else:
            lo_z, lo_e = (f"（下限为 {_f(rng[0])}）", f" (lower end {_f(rng[0])})") if rng[0] is not None else ("（下限为负无穷）", " (no lower limit)")
            b.add("findings", f"单侧 {cp} 上置信限 {F(ci[1])}{lo_z}{meth_z}。", f"One-sided {cp_en} upper confidence bound {F(ci[1])}{lo_e}{meth_e}.")
    if tid == "prop_two" and r.get("primary") == "fisher":
        b.add("cautions", f"2×2 表有期望频数小于 5（最小 {_f(r.get('expected_min'))}），z 检验的正态近似不可靠，"
                          f"上面的结论按 Fisher 精确检验（p = {_f(r.get('fisher_p'))}）；z 检验 p = {_f(r.get('z_p'))} 仅供参考。",
              f"An expected cell count is below 5 (smallest {_f(r.get('expected_min'))}), so the z test's normal approximation is unreliable; "
              f"the conclusion uses Fisher's exact test (p = {_f(r.get('fisher_p'))}); the z-test p = {_f(r.get('z_p'))} is for reference only.")
    b.check(not sig, f"{_pe(p)}，显著性水平 α = {alpha:g}", f"{_pe(p)}, significance level α = {alpha:g}")
    n = r.get("n")
    weak = "样本这么小时，正态性检验几乎没有检验力，不显著也不能说明数据正态，主要靠对数据来源的了解和图形判断。" if nmin is not None and nmin < 8 else ""
    weak_e = " With so few values a normality test has almost no power: a non-significant result does not show normality, so rely on subject knowledge and plots." if nmin is not None and nmin < 8 else ""
    if tid == "t_paired" and nmin is not None and nmin < 30:
        b.add("cautions", f"样本较小（n = {nmin} 对）：配对 t 检验要求的是配对差值近似正态、各对之间相互独立（两列各自是否正态并不重要）；"
                          "请看差值的分布，或改用 Wilcoxon 符号秩检验（要求差值对称）。" + weak,
              f"Small sample (n = {nmin} pairs): the paired t-test needs the paired differences to be roughly normal and the pairs to be "
              "independent (normality of each column does not matter); look at the differences or use the Wilcoxon signed-rank test (needs symmetric differences)." + weak_e)
    elif tid in ("t_one", "t_two", "anova") and nmin is not None and nmin < 30:
        nz, ne = _n_txt(n) if isinstance(n, (int, list, tuple)) else (f"n = {nmin}", f"n = {nmin}")
        b.add("cautions", f"样本较小（{nz}），t 检验和方差分析要求数据近似正态、观测相互独立；可先看数据分布，或改用非参数检验。" + weak,
              f"Small sample ({ne}): t-tests and ANOVA assume approximate normality and independent observations; look at the distribution or use a nonparametric test." + weak_e)
    if tid == "var_one":
        b.add("cautions", "卡方检验对非正态很敏感，样本再大也不会改善；数据明显偏态或有离群值时结论不可靠。" + weak,
              "The chi-square test is very sensitive to non-normality, and a larger sample does not fix this; with skew or outliers the result is unreliable." + weak_e)
    if tid == "var_two":
        b.add("cautions", "F 检验对非正态很敏感；数据偏态时可参考 Brown–Forsythe（基于中位数的 Levene 检验，对偏态更稳健）。"
                          "它比较的也是离散程度，同样要求观测独立，样本很小时检验力很低。",
              "The F test is very sensitive to non-normality; with skewed data refer to Brown–Forsythe (the median-centred Levene test, more robust to skew). "
              "It also compares spread, still assumes independent observations, and has little power in very small samples.")
    if tid == "wilcoxon":
        b.add("cautions", "Wilcoxon 符号秩检验不要求正态，但要求观测（配对时为各对）相互独立、差值分布关于中心对称；不对称时结论不能读作“中位数不同”。",
              "The Wilcoxon signed-rank test needs no normality but assumes independent observations (pairs) and a distribution symmetric about its centre; "
              "without symmetry the result cannot be read as 'the median differs'.")
    if tid == "mann_whitney":
        b.add("cautions", "Mann-Whitney 检验要求两组独立；只有两组分布形状相近时，才能把结论读作“中位数（位置）不同”。",
              "The Mann-Whitney test assumes independent groups; only when the two distributions have similar shapes can the result be read as a difference in medians (location).")
    if tid == "anova" and sig:
        b.add("next", "方差分析只说明“至少有一组不同”；要知道是哪几组，请两两比较并校正多重比较。",
              "ANOVA only says at least one group differs; use pairwise comparisons with a multiple-comparison correction to find which.")
    if tid == "anova":
        b.add("next", "评估各组方差差异：比较各组标准差、看残差图，并结合各组样本量和观测独立性判断；"
                      "方差相差明显（尤其各组样本量不等）时改用 Welch 方差分析。等方差检验不显著不能证明方差相等，不要只凭预检验下结论。",
              "Assess differences in group variances: compare the group SDs and residual plots, considering group sizes and independence; "
              "if they differ clearly (especially with unequal group sizes) use Welch's ANOVA. A non-significant equal-variance test does not prove equal variances, so do not rely on a pre-test alone.")
    if sig:
        b.add("cautions", "统计显著不等于实际重要：请看估计值和置信区间，判断差异是否大到有工程意义。",
              "Statistical significance is not practical importance: judge from the estimate and interval whether the difference matters in practice.")
    else:
        b.add("cautions", "“不能拒绝”不等于“证明相同”；样本小时检验的把握度可能不够。",
              "Failing to reject is not proof of equality; with small samples the test may lack power.")
        if small:
            b.add("next", "如果这个差别在实际中重要，先估算需要多少样本才能检出它，再收集更多数据重新检验。",
                  "If such a difference matters in practice, work out the sample size needed to detect it and collect more data before testing again.")
    return b.out()


# ---------------------------------------------------------------- 蒙特卡洛 ARL
def _tie_group(vals: list) -> list:
    """vals = [(值, 名称, 标准误)]，已按值排好。返回和最小值相差在 2·√(SE₁² + SE₂²) 以内的所有图（含最小者）。"""
    best = vals[0]
    return [v for v in vals if v is best or v[0] - best[0] <= 2 * math.hypot(best[2], v[2])]


from ...engine.simulate import PASS_K_SE, PASS_REL_TOL   # noqa: E402  统一判据（引擎、偏移扫描、多图对比共用）


def _arl0_status(x: Dict[str, Any], target: Any) -> Optional[str]:
    """没有 status 的旧结果：按统一判据 |ARL₀ − 目标| ≤ max(5%×目标, 3×标准误) 补上（ok / off_target）。"""
    a0 = x.get("arl0")
    if a0 is None or target is None:
        return None
    se = x.get("arl0_mcse") or 0
    return "ok" if abs(a0 - target) <= max(PASS_REL_TOL * target, PASS_K_SE * se) else "off_target"


def _chart_kind(x: Dict[str, Any]) -> str:
    c = x.get("chart") or {}
    t = c.get("type") or ""
    if t == "library":
        t = str(c.get("method") or "")
    return t


def arl_study(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    res = r.get("results") or []
    if not res:
        b.headline("没有结果。", "No results.", "info")
        return b.out()
    target = r.get("target_arl0")
    ced = (r.get("tau") or 1) > 1
    cyc = ced and r.get("steady") == "cyclic"
    if cyc:
        metric_zh, metric_en = "循环稳态检测延迟", "cyclic steady-state delay"
        vk, sk = "steady_ced", "steady_ced_se"
    elif ced:
        metric_zh, metric_en = "条件检测延迟 CED", "conditional expected delay (CED)"
        vk, sk = "ced", "ced_mcse"
    else:
        metric_zh, metric_en = "失控 ARL₁", "out-of-control ARL₁"
        vk, sk = "arl", "mcse"
    # 结果里用界面上的图名（EWMA（λ=0.1）），不用内部写法 EWMA(lambda=0.1,steady)
    res = [dict(x, name=x.get("display") or x.get("name")) for x in res]
    bad = [x for x in res if x.get("status") == "off_target"]
    imp = [x for x in res if x.get("status") == "imprecise"]
    # 达标与否只用一个判据（与引擎、偏移扫描、多图对比相同）：|ARL₀ − 目标| ≤ max(5%×目标, 3×标准误)。
    # 引擎给了 status 就用它；旧结果没有 status 时按同一判据补上，免得“判断依据”说达标、“注意事项”又说偏离。
    res = [dict(x, status=x.get("status") or _arl0_status(x, target)) for x in res]
    uneven = [x for x in res if x.get("status") in ("imprecise", "off_target")]
    # 达标、但离目标超过 3 个标准误的图：误报水平与目标有不超过 5% 的小差别（真实存在、但在容差内）
    near = [x for x in res if x.get("status") == "ok" and x.get("arl0") is not None and target is not None
            and abs(x["arl0"] - target) > PASS_K_SE * (x.get("arl0_mcse") or 0)]
    for x in res:
        a0, se = x.get("arl0"), x.get("arl0_mcse") or 0
        st = x.get("status")
        b.check(st == "ok" if st != "imprecise" else None,
                f"{x['name']}：验证 ARL₀ = {_f(a0, 1)} ± {_f(se, 1)}（目标 {_f(target, 0)}）" + {"ok": "，达标", "imprecise": "，精度不足", "off_target": "，偏离目标"}.get(st, ""),
                f"{x['name']}: validated ARL₀ = {_f(a0, 1)} ± {_f(se, 1)} (target {_f(target, 0)})" + {"ok": ", on target", "imprecise": ", imprecise", "off_target": ", off target"}.get(st, ""))
    for lb in {x["limit_basis"]["zh"]: x["limit_basis"] for x in res if x.get("limit_basis")}.values():
        b.check(None, lb["zh"], lb.get("en") or lb["zh"])     # T² 控制限的口径（参数已知 χ² 限）
    deltas = [o["delta"] for o in res[0].get("oc", [])]
    # ARL₀ 偏离目标的图误报水平不同，检出快慢不能公平比较：不参与“最快”的排名（表里照常列出）
    off = [x["name"] for x in res if x.get("status") == "off_target"]
    if off and len(off) == len(res):
        b.headline(f"没有一张图的验证 ARL₀ 达到目标 {_f(target, 0)}（{'、'.join(off)}），误报水平各不相同，不能排名比较。",
                   f"No chart's validated ARL₀ met the target {_f(target, 0)} ({', '.join(off)}), so their false-alarm levels differ and they cannot be ranked.",
                   "warn")
    winners, per_delta = [], []
    for j, d in enumerate(deltas):
        vals = []
        for x in res:
            o = x["oc"][j] if j < len(x.get("oc", [])) else {}
            v = o.get(vk)
            if v is not None and x.get("status") != "off_target":
                vals.append((v, x["name"], o.get(sk) or 0))
        if not vals:
            continue
        vals.sort()
        group = _tie_group(vals)
        names = [g[1] for g in group]
        winners.append(set(names))
        per_delta.append((d, names, vals[0]))
        if len(group) > 1:
            lst = "、".join(f"{g[1]}（{_f(g[0], 2)}）" for g in group)
            lst_en = ", ".join(f"{g[1]} ({_f(g[0], 2)})" for g in group)
            b.add("findings", f"δ = {_f(d, 2)}：{lst} 相差在蒙特卡洛误差内，视为相当。",
                  f"δ = {_f(d, 2)}: {lst_en} are within Monte Carlo error; treat them as tied.")
        else:
            best = vals[0]
            b.add("findings", f"δ = {_f(d, 2)}：{best[1]} 最快，{metric_zh} = {_f(best[0], 2)}。",
                  f"δ = {_f(d, 2)}: {best[1]} is fastest, {metric_en} = {_f(best[0], 2)}.")
    common = set.intersection(*winners) if winners else set()
    lvl = "good" if not bad else "warn"
    q_zh = "（各图验证得到的 ARL₀ 不完全相同，比较只作参考）" if uneven else ""
    q_en = " (the validated ARL₀ values differ between charts, so treat the comparison as indicative)" if uneven else ""
    if uneven:
        lvl = "warn"
    if common:
        top = sorted(common)[0]
        b.headline(f"在所有偏移量下 {top} 都最快或并列最快（{metric_zh}最小）{q_zh}。",
                   f"{top} is fastest or tied for fastest at every shift size (smallest {metric_en}){q_en}.", lvl)
    elif winners:
        from ._comparison import fastest_ranges, say_ranges
        sz, se = say_ranges(fastest_ranges([(d, names) for d, names, _ in per_delta]))
        b.headline(f"没有一张图处处最好：{sz}{q_zh}。", f"No chart is best everywhere. Fastest: {se}{q_en}.", lvl)
    if near:
        b.add("cautions", "这些图的验证 ARL₀ 在容差内（达标），但和目标的差别比蒙特卡洛误差略大，"
                          "误报水平与目标略有差别（仍在容差内）；检出快慢相近时可把精度调到“精细”再确认："
              + "、".join(f"{x['name']}（{_f(x['arl0'], 1)}）" for x in near),
              f"These charts' validated ARL₀ is within the tolerance (on target), but its distance from the target is a little larger "
              "than the Monte Carlo error, so the false-alarm level differs slightly from the target (still within the tolerance); "
              "when detection speeds are close, rerun with the 'fine' precision to confirm: "
              + ", ".join(f"{x['name']} ({_f(x['arl0'], 1)})" for x in near))
    if bad:
        b.level = "warn"
        b.add("cautions", "有控制图的验证 ARL₀ 偏离目标，它的检测延迟不能和其他图公平比较，表里照常列出数字，但不参与“最快”的排名：" + "、".join(x["name"] for x in bad),
              "Some charts missed the ARL₀ target, so their detection delay is not a fair comparison; the table still shows their numbers but they are left out of the 'fastest' ranking: " + ", ".join(x["name"] for x in bad))
    if imp:
        b.add("next", "有图的 ARL₀ 精度不足：把“精度”调到“精细”再跑一次。",
              "Some ARL₀ estimates are imprecise: rerun with the 'fine' precision setting.")
    if cyc:
        b.add("findings", f"故障从第 τ = {r['tau']} 个点开始，表中是循环稳态检测延迟（τ 之前误报后把控制图重置为初值继续，所有运行都计入）。",
              f"The fault starts at τ = {r['tau']}; the table shows the cyclic steady-state delay (a false alarm before τ resets the chart and the run continues, so every run counts).")
    elif ced:
        b.add("findings", f"故障从第 τ = {r['tau']} 个点开始，表中是条件检测延迟（只统计故障前没有误报的运行）。",
              f"The fault starts at τ = {r['tau']}; the table shows conditional expected delay (runs without a false alarm before τ).")
    cens = [x["name"] for x in res if any((o.get("censored") or 0) > 0 for o in x.get("oc", []))]
    if cens:
        b.add("cautions", "部分运行到最大长度仍未报警（截断），表中是受限均值，真实值会更大：" + "、".join(cens),
              "Some runs hit the maximum length without an alarm (censored); the table shows restricted means and the true value is larger: " + ", ".join(cens))
    for f in r.get("failed") or []:
        b.level = "warn"
        b.add("cautions", f"{f.get('display') or f.get('name')} 没有结果：{f.get('error')}",
              f"{f.get('display') or f.get('name')} has no result: {(f.get('info') or {}).get('message_en') or f.get('error')}")
    for x in res:
        if x.get("ml"):
            b.add("cautions", f"{x['name']}：{x['ml']['note']}", f"{x['name']}: {x['ml']['note_en']}")
    b.add("cautions", "相差在 2 倍合成标准误（√(SE₁² + SE₂²)）以内的图视为并列；多个偏移、多张图同时比较时没有做多重比较校正。",
          "Charts within 2 combined standard errors (√(SE₁² + SE₂²)) are treated as tied; no multiple-comparison adjustment is made across shifts and charts.")
    known_params_caution(b)
    b.add("next", "用“单条路径演示”看一条具体数据上各图何时报警；用相同种子可以复现这组结果。",
          "Use the single-path demo to see when each chart alarms on one series; the same seed reproduces these results.")
    b.alts("arl1_small", skip=-1)
    b.alts("fair_compare", skip=-1)
    if ced:
        b.alts("ced", skip=-1)
    # 只有结果和经典结论一致时才写“小偏移记忆型图快、大偏移 Shewhart 快”
    kinds = {x["name"]: _chart_kind(x) for x in res}
    sole = [(d, n[0]) for d, n, _ in per_delta if len(n) == 1]
    if len(deltas) > 1 and not common and sole:
        lo, hi = min(sole, key=lambda t: abs(t[0])), max(sole, key=lambda t: abs(t[0]))
        if abs(lo[0]) <= 1.0 and kinds.get(lo[1]) in ("ewma", "cusum"):
            b.alt(*phrase("small_shift"))
        if abs(hi[0]) >= 2.0 and kinds.get(hi[1]) == "shewhart":
            b.alt(*phrase("large_shift"))
    return b.out()


# ---------------------------------------------------------------- 单条路径
def path_demo(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    tau = r.get("tau")
    rows = []
    # 用界面上的图名（EWMA（λ=0.1）），不用内部写法 EWMA(lambda=0.1,steady)
    for c in [dict(x, name=x.get("display") or x.get("name")) for x in r.get("charts") or []]:
        fa = c.get("first_alarm")
        if fa is None:
            b.add("findings", f"{c['name']}：整段没有报警。", f"{c['name']}: no alarm in the whole series.")
            rows.append((None, c["name"]))
        elif tau and fa < tau:
            again = next((t for t in c.get("alarms") or [] if t >= tau), None)
            b.add("findings", f"{c['name']}：第 {fa} 点报警，在故障开始（τ = {tau}）之前，属于误报" + (f"；故障后第 {again} 点又报警。" if again else "。"),
                  f"{c['name']}: alarm at point {fa}, before the fault starts (τ = {tau}): a false alarm" + (f"; it alarms again at point {again}, after the fault." if again else "."))
            rows.append((None, c["name"]))
        elif tau:
            delay = fa - tau + 1
            b.add("findings", f"{c['name']}：第 {fa} 点报警，故障开始后第 {delay} 个点发现。",
                  f"{c['name']}: alarm at point {fa}, {delay} points after the fault started.")
            rows.append((delay, c["name"]))
        else:
            b.add("findings", f"{c['name']}：第 {fa} 点报警（数据无故障，属于误报）。",
                  f"{c['name']}: alarm at point {fa} (no fault in the data, so a false alarm).")
    hits = sorted([x for x in rows if x[0] is not None])
    # 故障前就误报的图不参加“谁先发现”的比较：标题里写明，免得看成它们没报警
    early = [c.get("display") or c.get("name") for c in r.get("charts") or [] if tau and c.get("first_alarm") and c["first_alarm"] < tau]
    ez = f"；{'、'.join(early)} 在故障前就误报，不算检出" if early else ""
    ee = f"; {', '.join(early)} false-alarmed before the fault and {'does' if len(early) == 1 else 'do'} not count" if early else ""
    if tau and hits:
        first = [x[1] for x in hits if x[0] == hits[0][0]]
        if len(first) > 1:
            b.headline(f"这条数据上 {'、'.join(first)} 同时最先发现故障（延迟 {hits[0][0]} 个点）{ez}。",
                       f"On this series {', '.join(first)} tied for first detection ({hits[0][0]} points after the fault began){ee}.", "good")
        else:
            b.headline(f"这条数据上 {first[0]} 最先发现故障（延迟 {hits[0][0]} 个点）{ez}。",
                       f"On this series {first[0]} detected the fault first ({hits[0][0]} points after it began){ee}.", "good")
    elif tau:
        # 误报过的图在故障后又报警时照实写出来，不能说“故障后没有报警”
        agains = sorted((next(t for t in c["alarms"] if t >= tau), c.get("display") or c.get("name")) for c in r.get("charts") or []
                        if (c.get("display") or c.get("name")) in early and any(t >= tau for t in c.get("alarms") or []))
        if agains:
            who = "、".join(early)
            b.headline(f"{who} 在故障前就误报，故障后最早在第 {agains[0][0]} 点又报警，不算检出" + (f"；其余 {len(rows) - len(early)} 张图没有报警。" if len(rows) > len(early) else "。"),
                       f"{', '.join(early)} false-alarmed before the fault; the next alarm after it came at point {agains[0][0]}, which does not count as detection"
                       + (f"; the other {len(rows) - len(early)} chart(s) never alarmed." if len(rows) > len(early) else "."), "warn")
        else:
            b.headline(f"这条数据上没有控制图在故障后报警{ez}。", f"No chart alarmed after the fault on this series{ee}.", "warn")
    else:
        b.headline("这是一条无故障数据，报警都是误报。", "This series has no fault, so any alarm is false.", "info")
    b.add("cautions", "这只是一条随机路径，报警早晚有偶然性；要比较方法，请看蒙特卡洛 ARL。",
          "This is one random path, so alarm times vary by chance; compare methods with the Monte Carlo ARL study.")
    b.add("next", "换几个随机种子看看结论是否稳定，或运行蒙特卡洛比较。",
          "Try a few seeds to see if the picture holds, or run the Monte Carlo comparison.")
    return b.out()


def _share(v: Any) -> str:
    return pct_text(v)


AARL_HIGH_REL = 0.05   # AARL₀ 高出目标 5% 以上（且超过 2 个标准误）时不再打 ✓

_LIM_ZH = {"known": "代入法", "aarl": "AARL 调整限", "gicp": "GICP 调整限", "bootstrap": "自助法调整限"}
_LIM_EN = {"known": "plug-in", "aarl": "AARL-adjusted", "gicp": "GICP-adjusted", "bootstrap": "bootstrap-adjusted"}


def arl_estimated(r: Dict[str, Any]) -> Dict[str, Any]:
    """估计参数模式（/api/arl_estimated）的解读。规则：
    - 在控：代入法看 AARL₀ 与目标、SDARL₀/目标（≤ 0.1 视为不同第一阶段样本之间足够一致，Zhang et al. 2014）、
      P(CARL₀ < (1−ε)·目标) 与 p（Saleh et al. 2015）；调整限的 AARL₀ 或 P 是按构造等于目标，不当作独立验证。
    - 失控：各偏移量下 AARL₁（或条件 CED）最小的图，相差在 2 倍合成标准误内视为并列。"""
    b = _B()
    res = r.get("results") or []
    if not res:
        b.headline("没有结果。", "No results.", "info")
        for f in r.get("failed") or []:
            b.add("cautions", f"{f.get('name')} 没有结果：{f.get('error')}", f"{f.get('name')} has no result: {f.get('error')}")
        return b.out()
    st = r.get("settings") or {}
    target = float(r.get("target_arl0") or 0)
    eps, pp = float(st.get("eps", 0.1)), float(st.get("p", 0.1))
    m, n = st.get("m"), st.get("n", 1)
    thr = (1 - eps) * target
    risky, spread, highs = [], [], []
    for x in res:
        ic, lim = x.get("ic") or {}, x.get("limits")
        a0, se, sd, pb = ic.get("aarl"), ic.get("aarl_se") or 0, ic.get("sdarl"), ic.get("p_below")
        ratio = (sd / target) if (sd is not None and target) else None
        nm = x.get("name", "?")
        v = x.get("validation") or {}
        if v.get("aarl") is not None:
            # 调整限的独立验证（全新第一阶段样本、同一个 h）：引用时用这个值
            vse = v.get("aarl_se") or 0
            okv = abs(v["aarl"] - target) <= max(0.05 * target, 3 * vse) if lim == "aarl" else None
            b.check(okv, f"{nm}（{_LIM_ZH.get(lim, lim)}）：独立验证 AARL₀ = {_f(v['aarl'], 1)} ± {_f(vse, 1)}"
                         f"（{v.get('n_reps')} 份全新第一阶段样本，目标 {_f(target, 0)}）",
                    f"{nm} ({_LIM_EN.get(lim, lim)}): independent check AARL₀ = {_f(v['aarl'], 1)} ± {_f(vse, 1)}"
                    f" ({v.get('n_reps')} fresh Phase I samples, target {_f(target, 0)})")
        if ic.get("unstable"):
            b.add("cautions", f"{nm} 的 AARL₀ 还不稳：{_f(a0, 1)} ± {_f(se, 1)}（{ic.get('n_reps')} 份第一阶段样本），平均由少数样本决定。请增大 m，并同时看中位数",
                  f"The AARL₀ of {nm} is not yet stable: {_f(a0, 1)} ± {_f(se, 1)} ({ic.get('n_reps')} Phase I samples), a few samples drive the mean. Raise m and read the median too")
        if x.get("rough"):
            b.add("cautions", f"{nm} 是快速估计（粗估）：控制限和 ARL 的误差较大，正式比较请把“精度”改成“标准”或“精细”",
                  f"{nm} is a quick, rough estimate: its limit and ARLs carry larger errors; use Standard or Fine precision for a real comparison")
        if x.get("ic_independent") and v.get("aarl") is not None:
            pass          # 表里的值就是上面那条独立验证
        elif lim == "aarl" and not x.get("fit_reps"):
            b.check(None, f"{nm}（{_LIM_ZH[lim]}）：AARL₀ = {_f(a0, 1)} 按构造等于目标 {_f(target, 0)}，不是独立验证",
                    f"{nm} ({_LIM_EN[lim]}): AARL₀ = {_f(a0, 1)} equals the target {_f(target, 0)} by construction, not an independent check")
        else:
            low = a0 is None or a0 < target - 2 * se
            # 明显高于目标（超过 2 个标准误，且至少高出 5%）：不是“达标”，用中性标记
            high = a0 is not None and a0 - target > max(2 * se, AARL_HIGH_REL * target)
            mark = False if low else (None if high else True)
            b.check(mark, f"{nm}（{_LIM_ZH.get(lim, lim)}）：AARL₀ = {_f(a0, 1)} ± {_f(se, 1)}（± 为蒙特卡洛标准误；目标 {_f(target, 0)}）"
                          + ("，明显高于目标" if high else ""),
                    f"{nm} ({_LIM_EN.get(lim, lim)}): AARL₀ = {_f(a0, 1)} ± {_f(se, 1)} (± is the Monte Carlo SE; target {_f(target, 0)})"
                    + (", well above the target" if high else ""))
            if high:
                highs.append(nm)
                b.add("cautions", f"{nm}（{_LIM_ZH.get(lim, lim)}）的 AARL₀ 明显高于目标：平均看误报更少，但检出会变慢；"
                                  "这个平均常被少数条件 ARL 极大的第一阶段样本拉高，不同样本之间分散很大，"
                                  "多数样本下的误报水平请看 P(CARL₀ 低于) 和 SDARL₀。它不是“更好地达标”",
                      f"{nm} ({_LIM_EN.get(lim, lim)}) has an AARL₀ well above the target: fewer false alarms on average, but slower "
                      "detection; the average is often pulled up by a few Phase I samples with huge conditional ARLs, so the spread "
                      "is wide — see P(CARL₀ below) and SDARL₀ for the typical false-alarm level. It is not 'better than on target'")
        if lim == "gicp" and v.get("p_below") is not None:
            okv = v["p_below"] <= pp + 3 * (v.get("p_below_se") or 0)
            b.check(okv, f"{nm}：独立验证 P(CARL₀ < {_f(thr, 1)}) = {_f(v['p_below'], 3)} ± {_f(v.get('p_below_se'), 3)}（目标 p = {_f(pp, 2)}）",
                    f"{nm}: independent check P(CARL₀ < {_f(thr, 1)}) = {_f(v['p_below'], 3)} ± {_f(v.get('p_below_se'), 3)} (target p = {_f(pp, 2)})")
        elif lim == "gicp":
            b.check(None, f"{nm}：P(CARL₀ < {_f(thr, 1)}) = {_f(pb, 3)} 按构造约等于 p = {_f(pp, 2)}",
                    f"{nm}: P(CARL₀ < {_f(thr, 1)}) = {_f(pb, 3)} is about p = {_f(pp, 2)} by construction")
        elif pb is not None:
            okp = pb <= pp + 2 * (ic.get("p_below_se") or 0)
            b.check(okp, f"{nm}：{_share(pb)} 的第一阶段样本让在控条件 ARL 低于 {_f(thr, 1)}（容许 p = {_f(pp, 2)}）",
                    f"{nm}: {_share(pb)} of Phase I samples give an in-control conditional ARL below {_f(thr, 1)} (allowed p = {_f(pp, 2)})")
            if not okp:
                risky.append(nm)
        if ratio is not None:
            b.check(ratio <= 0.1, f"{nm}：SDARL₀ / 目标 = {_f(ratio, 2)}（≤ 0.1 时不同第一阶段样本给出的误报水平足够一致）",
                    f"{nm}: SDARL₀ / target = {_f(ratio, 2)} (≤ 0.1 means different Phase I samples give similar false-alarm rates)")
            if ratio > 0.1:
                spread.append(nm)
    # 失控比较
    oc_kind = r.get("oc_kind") or "ARL1"
    mzh, men = ("条件检测延迟 CED", "conditional expected delay (CED)") if oc_kind == "CED" else ("AARL₁", "AARL₁")
    deltas = [o["delta"] for o in res[0].get("oc", [])]
    winners = []
    for j, d in enumerate(deltas):
        vals = []
        for x in res:
            o = x["oc"][j] if j < len(x.get("oc", [])) else {}
            if o.get("aarl") is not None:
                vals.append((o["aarl"], x["name"], o.get("aarl_se") or 0))
        if not vals:
            continue
        vals.sort()
        group = _tie_group(vals)
        winners.append({g[1] for g in group})
        if len(group) > 1:
            b.add("findings", f"δ = {_f(d, 2)}：" + "、".join(f"{g[1]}（{_f(g[0], 2)}）" for g in group) + " 相差在蒙特卡洛误差内，视为相当。",
                  f"δ = {_f(d, 2)}: " + ", ".join(f"{g[1]} ({_f(g[0], 2)})" for g in group) + " are within Monte Carlo error; treat them as tied.")
        else:
            b.add("findings", f"δ = {_f(d, 2)}：{vals[0][1]} 最快，{mzh} = {_f(vals[0][0], 2)}（各第一阶段样本的平均）。",
                  f"δ = {_f(d, 2)}: {vals[0][1]} is fastest, {men} = {_f(vals[0][0], 2)} (averaged over Phase I samples).")
    lvl = "warn" if (risky or spread) else "good"
    if risky:
        b.headline(f"估计参数会让误报明显多于设计：{'、'.join(risky)} 有超过 p = {_f(pp, 2)} 的第一阶段样本使在控 ARL 低于 {_f(thr, 1)}。",
                   f"Estimating the parameters makes false alarms clearly more frequent than designed: for {', '.join(risky)} more than p = {_f(pp, 2)} of Phase I samples give an in-control ARL below {_f(thr, 1)}.", lvl)
    elif spread:
        b.headline(f"平均误报水平达标，但不同第一阶段样本之间差别大（SDARL₀ / 目标 > 0.1）：{'、'.join(spread)}。",
                   f"The average false-alarm level is on target, but it varies a lot between Phase I samples (SDARL₀ / target > 0.1): {', '.join(spread)}.", lvl)
    elif highs:
        b.headline(f"误报没有偏多，但 {'、'.join(highs)} 的平均在控 ARL 明显高于目标 {_f(target, 0)}：检出会比设计慢。",
                   f"False alarms are not more frequent, but the average in-control ARL of {', '.join(highs)} is well above the target "
                   f"{_f(target, 0)}: detection will be slower than designed.", "warn")
    else:
        b.headline(f"第一阶段 m = {m}{'' if n == 1 else f'（子组大小 {n}）'} 时，所有图的在控表现都稳定达标。",
                   f"With m = {m} Phase I {'observations' if n == 1 else f'subgroups of size {n}'}, every chart's in-control performance is on target and stable.", lvl)
    common = set.intersection(*winners) if winners else set()
    if common and len(res) > 1:
        top = sorted(common)[0]
        b.add("findings", f"在所有偏移量下 {top} 都最快或并列最快。", f"{top} is fastest or tied for fastest at every shift size.")
    for x in res:
        if x.get("known_arl1") and x.get("oc"):
            k1 = x["known_arl1"][0]
            o1 = x["oc"][0]
            if k1 and o1.get("aarl"):
                b.add("findings", f"{x['name']}：δ = {_f(o1['delta'], 2)} 时，参数已知的 ARL₁ = {_f(k1, 2)}，估计参数下平均为 {_f(o1['aarl'], 2)}。",
                      f"{x['name']}: at δ = {_f(o1['delta'], 2)} the known-parameter ARL₁ is {_f(k1, 2)}; with estimated parameters it averages {_f(o1['aarl'], 2)}.")
                break
    if any(x.get("limits") in ("aarl", "gicp") for x in res):
        b.add("cautions", "调整限是用一批第一阶段样本求出来的，在这批样本上的 AARL₀ 或 P(低于) 按构造接近目标；"
              "结果另用全新的第一阶段样本做了独立验证（见“独立验证”一行），引用在控水平时请用独立验证值及其标准误。"
              "CARL 的分布尾部很重，标准误可能偏小，不同控制图之间相差几个百分点属于正常的模拟误差。",
              "Adjusted limits are solved on one set of Phase I samples, so on those samples the AARL₀ or P(below) is close to the target by construction; "
              "the result also has an independent check on fresh Phase I samples (see the 'independent check' line), which is the value to quote. "
              "CARL is heavy-tailed, so the standard error may be optimistic; differences of a few percent between charts are ordinary simulation error.")
    b.add("cautions", "AARL₀ 的标准误按各份第一阶段样本 CARL 的样本标准差算出；CARL 的分布右尾很重，样本里很少抽到极端的大值，"
          "标准误往往偏小（例如 Shewhart 图、m = 100、σ 用平均移动极差估计时，显示 528.8 ± 14.8，20 万份独立模拟为 576.8）。"
          "判断实际误报水平时请同时看中位数、10% 分位数和 P(CARL₀ 低于阈值)。",
          "The standard error of AARL₀ uses the sample SD of the per-sample CARLs; CARL is strongly right-skewed and extreme values are rarely drawn, "
          "so the standard error is often optimistic (e.g. Shewhart, m = 100, σ from the average moving range: 528.8 ± 14.8 shown vs 576.8 from 200,000 independent runs). "
          "Look at the median, the 10% quantile and P(CARL₀ below the threshold) as well.")
    if any((x.get("ic") or {}).get("approx") for x in res):
        b.add("cautions", "模拟途径的 SDARL 和分位数扣除了内层模拟噪声（近似）；内层路径越多越准。",
              "On the simulation route the SDARL and quantiles have the inner simulation noise removed (approximate); more inner paths make them more accurate.")
    cens = [x["name"] for x in res if (x.get("ic") or {}).get("censored")]
    if cens:
        b.add("cautions", "有在控路径到最大长度仍未报警（截断），AARL₀ 是受限均值，真实值会更大：" + "、".join(cens),
              "Some in-control runs hit the maximum length without an alarm (censored); AARL₀ is a restricted mean and the true value is larger: " + ", ".join(cens))
    for f in r.get("failed") or []:
        b.level = "warn"
        b.add("cautions", f"{f.get('name')} 没有结果：{f.get('error')}", f"{f.get('name')} has no result: {f.get('error')}")
    b.add("cautions", "第一阶段样本假定来自在控过程、相互独立；实际第一阶段里混入失控点时，估计偏差会更大。",
          "The Phase I sample is assumed in control and independent; if real Phase I data contain out-of-control points, the estimation error is larger.")
    if risky:
        b.add("next", "把“控制限方法”改成 GICP 调整限（保证大多数第一阶段样本下误报不明显偏多），或增大第一阶段样本量 m。",
              "Switch the limit method to GICP-adjusted limits (so that most Phase I samples do not give clearly more false alarms), or increase the Phase I size m.")
    if spread:
        b.add("next", "点“第一阶段样本量建议”，找让 SDARL₀ / 目标 ≤ 0.1 的最小 m。",
              "Use 'Phase I sample size' to find the smallest m with SDARL₀ / target ≤ 0.1.")
    b.add("next", "用相同种子可以复现这组结果；比较两种设置时保持种子相同（共同随机数）。",
          "The same seed reproduces these results; keep the seed fixed when comparing two settings (common random numbers).")
    return b.out()
