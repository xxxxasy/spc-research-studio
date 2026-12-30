"""预测模型与控制图优化设计的解读。"""
from __future__ import annotations

from typing import Any, Dict

from ._common import ALPHA_DEFAULT, _B, _f, _pe


# ---------------------------------------------------------------- 预测模型
def forecast(r: Dict[str, Any]) -> Dict[str, Any]:
    """拟合好坏看 MAPE；残差白不白看 Ljung-Box；残差控制图有报警说明可能有特殊原因
    （基于模型的残差控制图：先用模型去掉自相关和趋势，再对残差判异）。"""
    b = _B()
    model = r.get("model")
    name = r.get("name") or {}
    nzh, nen = name.get("zh", model), name.get("en", model)
    m = r.get("metrics") or {}
    lb = r.get("ljung_box") or {}
    mape, lbp = m.get("mape"), lb.get("p")
    rc = r.get("residual_chart") or {}
    # 所有面板都算（单值图和移动极差图）：以前只看第一个面板，移动极差图上的报警被说成“没有报警”
    panels = (rc.get("panels") or []) if rc else []
    nflag = sum(int(p.get("n_flagged") or 0) for p in panels)
    firsts = [p.get("first_flag") for p in panels if int(p.get("n_flagged") or 0) and p.get("first_flag") is not None]
    first = min(firsts) if firsts else None
    per_zh = "、".join(f"{p.get('zh') or p.get('key')}图 {int(p.get('n_flagged') or 0)} 个" for p in panels if int(p.get("n_flagged") or 0))
    per_en = ", ".join(f"{int(p.get('n_flagged') or 0)} on the {p.get('en') or p.get('key')} chart" for p in panels if int(p.get("n_flagged") or 0))

    white = lbp is None or lbp >= ALPHA_DEFAULT
    good_fit = mape is not None and mape < 10
    if model == "gm11":
        g = r.get("gm11") or {}
        ok = (g.get("C") is not None and g["C"] < 0.5) and (g.get("P") or 0) >= 0.8
        grade_zh = (f"后验差检验精度等级：{g.get('grade', '—')}（后验差比 C = {_f(g.get('C'))}，"
                    f"小误差概率 P = {_f(g.get('P'))}）")
        grade_en = (f"posterior-variance accuracy grade: {g.get('grade_en', '—')} (variance ratio C = {_f(g.get('C'))}, "
                    f"small-error probability P = {_f(g.get('P'))})")
        ro = g.get("ratio_ok")
        bad_zh, bad_en = [], []
        if ro is not None and ro < 1:
            bad_zh.append(f"级比检验不通过（只有 {_f(ro * 100, 0)}% 的级比落在可容区间）")
            bad_en.append(f"the level-ratio check fails (only {_f(ro * 100, 0)}% of ratios are admissible)")
        if not white:
            bad_zh.append(f"残差有自相关（Ljung-Box {_pe(lbp)}）")
            bad_en.append(f"the residuals are autocorrelated (Ljung-Box {_pe(lbp)})")
        if bad_zh:
            # 级比或残差检验不通过时，后验差等级再好也不能说明模型适用：等级挪到发现栏
            b.headline(f"{nzh} 不适合这组数据：" + "，".join(bad_zh),
                       f"{nen} does not suit these data: " + "; ".join(bad_en), "warn")
            b.add("findings", grade_zh + "；但上面的检验不通过，这个等级不能说明模型适用",
                  grade_en[0].upper() + grade_en[1:] + "; because the checks above fail, the grade does not show the model fits")
        else:
            b.headline(f"{nzh} {grade_zh}", f"{nen} {grade_en}", "good" if ok else "warn")
    elif white and nflag == 0:
        b.headline(f"{nzh} 拟合后残差像白噪声，也没有报警，模型基本可用",
                   f"After fitting {nen}, the residuals look like white noise with no alarms; the model is usable",
                   "good" if (good_fit or mape is None) else "info")
    elif not white:
        b.headline(f"{nzh} 的残差里还剩自相关（Ljung-Box {_pe(lbp)}），模型还没把规律提干净",
                   f"Residuals of {nen} still show autocorrelation (Ljung-Box {_pe(lbp)}); the model has not captured all structure",
                   "warn")
    else:
        b.headline(f"{nzh} 的残差像白噪声，但残差控制图有 {nflag} 个报警点，可能存在特殊原因",
                   f"Residuals of {nen} look like white noise, but the residual chart flags {nflag} point(s): possible special causes",
                   "warn")

    if mape is not None:
        lvl_zh = "很好" if mape < 5 else "较好" if mape < 10 else "一般" if mape < 20 else "较差"
        lvl_en = "very good" if mape < 5 else "good" if mape < 10 else "fair" if mape < 20 else "poor"
        b.add("findings", f"样本内平均绝对百分比误差 MAPE = {_f(mape, 2)}%（{lvl_zh}），RMSE = {_f(m.get('rmse'))}",
              f"In-sample MAPE = {_f(mape, 2)}% ({lvl_en}), RMSE = {_f(m.get('rmse'))}")
    elif m.get("rmse") is not None:
        if m.get("mape_skipped") == "near_zero":
            why_zh, why_en = ("数据接近 0 或正负都有，百分比误差会被个别小值放大，MAPE 没有意义，改看 RMSE/MAE",
                              "the data are near 0 or change sign, so percentage errors blow up at small values and MAPE is meaningless; use RMSE/MAE")
        else:
            why_zh, why_en = "数据含 0，无法算 MAPE", "data contain zeros, so no MAPE"
        b.add("findings", f"样本内 RMSE = {_f(m.get('rmse'))}，MAE = {_f(m.get('mae'))}（{why_zh}）",
              f"In-sample RMSE = {_f(m.get('rmse'))}, MAE = {_f(m.get('mae'))} ({why_en})")

    if model == "regression":
        g = r.get("regression") or {}
        b.add("findings", f"R² = {_f(g.get('r2'))}，调整 R² = {_f(g.get('adj_r2'))}，整体 F 检验 {_pe(g.get('F_p'))}",
              f"R² = {_f(g.get('r2'))}, adjusted R² = {_f(g.get('adj_r2'))}, overall F test {_pe(g.get('F_p'))}")
        sig = [p["name"] for p in r.get("params", []) if p.get("p") is not None and p["p"] < ALPHA_DEFAULT and p["name"] != "截距"]
        sig_en = [p.get("name_en", p["name"]) for p in r.get("params", [])
                  if p.get("p") is not None and p["p"] < ALPHA_DEFAULT and p["name"] != "截距"]
        if sig:
            b.add("findings", "显著的项：" + "、".join(sig[:6]) + ("等" if len(sig) > 6 else ""),
                  "Significant terms: " + ", ".join(sig_en[:6]) + (" …" if len(sig_en) > 6 else ""))
        dw = g.get("durbin_watson")
        if dw is not None:
            ok = 1.5 <= dw <= 2.5
            b.check(ok, f"Durbin-Watson = {_f(dw)}（1.5–2.5 之间大致说明残差无一阶自相关）",
                    f"Durbin-Watson = {_f(dw)} (1.5–2.5 roughly means no lag-1 residual autocorrelation)")
            if not ok:
                b.add("next", "残差有自相关，回归的标准误和区间会偏乐观，可改用 ARIMA 或指数平滑",
                      "Residuals are autocorrelated, so regression standard errors and intervals are optimistic; try ARIMA or exponential smoothing")
    elif model == "arima":
        g = r.get("arima") or {}
        o = g.get("order") or [0, 0, 0]
        icn = {"bic": "BIC", "aicc": "AICc", "aic": "AIC"}.get(g.get("ic") or "", "")
        icv = g.get(g.get("ic")) if g.get("ic") else g.get("aic")
        icn = icn or "AIC"
        b.add("findings", f"模型 ARIMA({o[0]},{o[1]},{o[2]})，{icn} = {_f(icv, 2)}" + (f"（按 {icn} 自动选阶）" if g.get("auto") else ""),
              f"Model ARIMA({o[0]},{o[1]},{o[2]}), {icn} = {_f(icv, 2)}" + (f" (order chosen automatically by {icn})" if g.get("auto") else ""))
        if o[1] >= 1:
            b.add("findings", f"做了 {o[1]} 阶差分，说明原序列有趋势或随机游走成分，单纯用 Shewhart 图监控会频繁误报",
                  f"{o[1]} order(s) of differencing were needed, so the raw series trends or wanders; a plain Shewhart chart on it would raise frequent false alarms")
    elif model == "holt_winters":
        g = r.get("holt_winters") or {}
        b.add("findings", f"模型：{g.get('kind', '—')}，AIC = {_f(g.get('aic'), 2)}",
              f"Model: {g.get('kind_en', '—')}, AIC = {_f(g.get('aic'), 2)}")
        alpha = next((p["estimate"] for p in r.get("params", []) if p["name"].startswith("α")), None)
        if alpha is not None and alpha > 0.9:
            b.add("cautions", f"α = {_f(alpha)} 接近 1，预测几乎只看最后一个点，序列可能接近随机游走",
                  f"α = {_f(alpha)} is close to 1, so forecasts follow the last point; the series may be near a random walk")
    elif model == "gm11":
        g = r.get("gm11") or {}
        a = g.get("a")
        b.add("findings", f"发展系数 a = {_f(a, 4)}，平均相对误差 {_f(g.get('mean_rel_error'), 2)}%",
              f"Development coefficient a = {_f(a, 4)}, mean relative error {_f(g.get('mean_rel_error'), 2)}%")
        if a is not None:
            ok = abs(a) <= 0.3
            b.check(ok, "|a| ≤ 0.3，适合做中长期预测" if ok else "|a| > 0.3，只宜做短期预测",
                    "|a| ≤ 0.3: suitable for medium- to long-term forecasts" if ok else "|a| > 0.3: use for short-term forecasts only")
        ro = g.get("ratio_ok")
        if ro is not None:
            b.check(ro >= 1, f"级比检验：{_f(ro * 100, 0)}% 的级比落在可容区间内",
                    f"Level-ratio check: {_f(ro * 100, 0)}% of ratios fall inside the admissible range")
        b.add("cautions", "GM(1,1) 适合样本少、近似指数增长的正值数据；样本多时更推荐 ARIMA 或指数平滑",
              "GM(1,1) suits short, positive, roughly exponential series; with more data, ARIMA or exponential smoothing is preferable")

    if lbp is not None:
        b.check(white, f"残差 Ljung-Box 检验（{lb.get('lags')} 阶）{_pe(lbp)}" + ("，没有发现剩余自相关" if white else "，残差仍有自相关"),
                f"Residual Ljung-Box test ({lb.get('lags')} lags) {_pe(lbp)}" + (": no remaining autocorrelation" if white else ": residuals still autocorrelated"))
        if not white and model == "gm11":
            b.add("next", "改用 ARIMA 或 Holt-Winters 指数平滑（有季节性时加季节项）再比较",
                  "Try ARIMA or Holt-Winters exponential smoothing (with a seasonal term if the data are seasonal) and compare")
        elif not white:
            b.add("next", "可提高 ARIMA 阶数、加季节项，或换一种模型再比较",
                  "Try higher ARIMA orders, add a seasonal term, or compare another model")
    if rc:
        b.check(nflag == 0, "残差控制图没有报警" if nflag == 0 else f"残差控制图有 {nflag} 个报警点（{per_zh}），第一个在第 {first} 点",
                "No alarms on the residual chart" if nflag == 0 else f"{nflag} alarm(s) on the residual chart ({per_en}), first at point {first}")
        if nflag:
            b.add("next", "去现场核对报警点对应的时间，看是否有换料、换班、设备调整等特殊原因",
                  "Check what happened at the flagged times (material change, shift change, equipment adjustment, …)")

    fc = r.get("forecast") or {}
    mean, lo, hi = fc.get("mean") or [], fc.get("lo"), fc.get("hi")
    if mean:
        if lo and hi and lo[-1] is not None and hi[-1] is not None:
            b.add("findings", f"向后预测 {len(mean)} 期，最后一期预测 {_f(mean[-1])}，{_f(fc.get('level', 0) * 100, 1)}% 预测区间 [{_f(lo[-1])}, {_f(hi[-1])}]",
                  f"Forecast {len(mean)} periods ahead; last forecast {_f(mean[-1])}, {_f(fc.get('level', 0) * 100, 1)}% prediction interval [{_f(lo[-1])}, {_f(hi[-1])}]")
            b.add("cautions", "预测区间随步数变宽，越远的预测越不确定",
                  "Prediction intervals widen with the horizon; distant forecasts are less certain")
        else:
            b.add("findings", f"向后预测 {len(mean)} 期，最后一期预测 {_f(mean[-1])}",
                  f"Forecast {len(mean)} periods ahead; last forecast {_f(mean[-1])}")
    for nt in r.get("notes") or []:
        if isinstance(nt, dict):
            b.add("cautions", nt.get("zh", ""), nt.get("en", ""))
    if r.get("n", 0) < 30 and model != "gm11":
        b.add("cautions", f"只有 {r.get('n')} 个数据点，参数估计不稳定，结论仅供参考",
              f"Only {r.get('n')} points, so estimates are unstable; treat conclusions as indicative")
    return b.out()


# ---------------------------------------------------------------- 控制图优化设计
def optimize(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    runs = [x for x in r.get("runs") or [] if x.get("x")]
    best = r.get("best")
    econ = r.get("problem") == "economic"
    unit_zh, unit_en = ("每小时期望费用", "expected cost per hour") if econ else ("ARL1", "ARL1")
    if not best:
        b.headline("没有找到满足约束的设计，请放宽约束或扩大参数范围",
                   "No design met the constraints; relax them or widen the parameter ranges", "bad")
        return b.out()
    bx = best["x"]
    xs = "，".join(f"{k} = {_f(v, 4)}" for k, v in bx.items())
    xs_en = ", ".join(f"{k} = {_f(v, 4)}" for k, v in bx.items())
    mz, me = best["name"]["zh"], best["name"]["en"]
    eq = r.get("equivalence") or {}
    tied = [x for x in runs if x["method"] in (eq.get("tied") or [])]
    # 常用设计（参照）：优化结果不比它好时，标题直接推荐参照设计，不再把优化结果叫“最优”
    ref = r.get("reference")
    ref_obj = (ref.get("cost") if econ else ref.get("arl1")) if ref else None
    tol_pct = 100 * float(eq.get("tol_numeric") or 1e-3)
    gap_pct = ((best["objective"] - ref_obj) / ref_obj * 100) if ref_obj else None   # > 0：优化结果更差
    if gap_pct is not None and gap_pct > tol_pct:
        rx = "，".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
        rx_en = ", ".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
        worse_zh = "每小时费用高" if econ else " ARL1 长"
        worse_en = "hourly cost is higher" if econ else "ARL1 is longer"
        b.headline(f"搜索没有找到比常用设计更好的设计：建议用常用设计 {rx}（{unit_zh} = {_f(ref_obj, 4)}）；"
                   f"优化结果 {xs} 的{worse_zh} {_f(gap_pct, 2)}%",
                   f"The search found nothing better than the common design: use {rx_en} ({unit_en} = {_f(ref_obj, 4)}); "
                   f"the optimized design {xs_en} has a {_f(gap_pct, 2)}% {'higher hourly cost' if econ else 'longer ARL1'}",
                   "info")
    elif gap_pct is not None and gap_pct >= -tol_pct:
        b.headline(f"优化结果与常用设计等价：{xs}，{unit_zh} = {_f(best['objective'], 4)}，与常用设计相差在数值误差（{_f(tol_pct, 2)}%）以内",
                   f"The optimized design matches the common design: {xs_en}, {unit_en} = {_f(best['objective'], 4)}, "
                   f"within the numerical error ({_f(tol_pct, 2)}%) of it", "good")
    elif len(tied) >= 2:
        tz = "、".join(x["name"]["zh"] for x in tied)
        te = ", ".join(x["name"]["en"] for x in tied)
        b.headline(f"最优设计：{xs}，{unit_zh} = {_f(best['objective'], 4)}（{len(tied)} 种方法得到等价设计：{tz}）",
                   f"Best design: {xs_en}, {unit_en} = {_f(best['objective'], 4)} ({len(tied)} methods reached equivalent designs: {te})",
                   "good")
    else:
        b.headline(f"最优设计：{xs}，{unit_zh} = {_f(best['objective'], 4)}（{mz}找到）",
                   f"Best design: {xs_en}, {unit_en} = {_f(best['objective'], 4)} (found by {me})", "good")

    vals = [x["objective"] for x in runs if x.get("feasible")]
    if len(vals) >= 2:
        spread = (max(vals) - min(vals)) / min(vals) * 100 if min(vals) else 0
        b.add("findings", f"{len(vals)} 种方法都找到了可行解，最好与最差相差 {_f(spread, 2)}%",
              f"{len(vals)} methods found feasible designs; best and worst differ by {_f(spread, 2)}%")
        tol = eq.get("tol_numeric")
        if tol is not None:
            b.add("findings", f"相差在数值误差（{_f(100 * tol, 2)}%）以内的设计视为等价，不区分哪个算法“更优”："
                              f"表中的值都是按显示的（取整后的）参数重新计算的"
                              + ("，ARL 用细网格马尔可夫链（误差估计见表）" if r.get("markov_states") or r.get("chart") in ("ewma", "cusum") else "")
                              + "。",
                  f"Designs within the numerical error ({_f(100 * tol, 2)}%) are treated as equivalent; no algorithm is called "
                  "'better' on that basis. Table values are recomputed from the displayed (rounded) parameters"
                  + (", with ARLs from a fine Markov chain (error estimates in the table)" if r.get("markov_states") or r.get("chart") in ("ewma", "cusum") else "")
                  + ".")
        if spread < 1:
            b.add("findings", "各方法结果几乎一致，说明这个问题的最优点比较明确，用哪种算法差别不大",
                  "The methods agree closely, so the optimum is well defined and the choice of algorithm matters little")
        grid = next((x for x in runs if x["method"] == "grid" and x.get("feasible")), None)
        if grid and grid is not best and best["objective"] < grid["objective"] and not grid.get("equivalent"):
            gain = (grid["objective"] - best["objective"]) / grid["objective"] * 100
            who_z = "其他方法" if len(tied) >= 2 else mz
            who_e = "the other methods" if len(tied) >= 2 else me
            b.add("findings", f"相同评价次数下，{who_z}比网格搜索好 {_f(gain, 2)}%",
                  f"With the same number of evaluations, {who_e} beat{'s' if len(tied) < 2 else ''} grid search by {_f(gain, 2)}%")
    bad = [x for x in r.get("runs") or [] if not x.get("feasible")]
    for x in bad:
        b.add("cautions", f"{x['name']['zh']}在预算内没有找到满足约束的解，可增加评价次数",
              f"{x['name']['en']} found no feasible design within the budget; try more evaluations")
    # 高斯过程代理模型（贝叶斯优化、GP 辅助 GA / PSO）：评价次数和代理模型拟合得好不好
    for x in r.get("runs") or []:
        sur = x.get("surrogate") or {}
        loo = sur.get("loo") or {}
        if not loo:
            continue
        r2 = loo.get("r2_log")
        if x["method"] == "bo" and x.get("feasible"):
            b.add("findings", f"{x['name']['zh']}只评价了 {x.get('evals')} 次（高斯过程代理模型，适合每次评价很贵的问题）",
                  f"{x['name']['en']} used only {x.get('evals')} evaluations (Gaussian-process surrogate, meant for expensive evaluations)")
        if r2 is not None and r2 < 0.5:
            b.add("cautions", f"{x['name']['zh']}的代理模型留一法 R² 只有 {_f(r2, 2)}，对目标函数拟合得不好，它给出的剖面图仅供参考",
                  f"The surrogate of {x['name']['en']} has a leave-one-out R² of only {_f(r2, 2)}; its slices are only indicative")

    if econ:
        d = r.get("detail") or {}
        b.check(True, f"最优设计 ARL0 = {_f(d.get('arl0'), 1)}，ARL1 = {_f(d.get('arl1'), 2)}，每个生产周期平均误报 {_f(d.get('false_alarms_per_cycle'), 3)} 次",
                f"Optimal design: ARL0 = {_f(d.get('arl0'), 1)}, ARL1 = {_f(d.get('arl1'), 2)}, {_f(d.get('false_alarms_per_cycle'), 3)} false alarms per cycle on average")
        cons = r.get("constraints") or {}
        if cons.get("min_arl0") is not None:
            b.check(d.get("arl0", 0) >= cons["min_arl0"] * (1 - 1e-9), f"统计约束 ARL0 ≥ {_f(cons['min_arl0'])}",
                    f"Statistical constraint ARL0 ≥ {_f(cons['min_arl0'])}")
        if cons.get("max_arl1") is not None:
            b.check(d.get("arl1", 1e9) <= cons["max_arl1"] * (1 + 1e-9), f"统计约束 ARL1 ≤ {_f(cons['max_arl1'])}",
                    f"Statistical constraint ARL1 ≤ {_f(cons['max_arl1'])}")
        parts = [("quality", "质量损失", "quality loss"), ("sampling", "抽样检测", "sampling"),
                 ("repair", "查找修复", "search and repair"), ("false_alarm", "误报", "false alarms")]
        tot = d.get("cost") or 0
        if tot:
            big = max(parts, key=lambda p_: d.get(p_[0]) or 0)
            b.add("findings", f"费用中占比最大的是{big[1]}（{_f((d.get(big[0]) or 0) / tot * 100, 1)}%）",
                  f"The largest cost component is {big[2]} ({_f((d.get(big[0]) or 0) / tot * 100, 1)}%)")
        if ref and ref.get("cost"):
            save = (ref["cost"] - best["objective"]) / ref["cost"] * 100
            rx = "、".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            rx_en = ", ".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            if save >= 0:
                dz, de = f"每小时费用降低 {_f(save, 2)}%", f"the hourly cost falls by {_f(save, 2)}%"
            else:
                dz, de = f"优化结果的每小时费用反而高 {_f(-save, 2)}%", f"the optimized design costs {_f(-save, 2)}% more per hour"
            b.add("findings", f"与常用设计 {rx}（h 以小时计，每小时 {_f(ref['cost'], 4)}，ARL0 = {_f(ref.get('arl0'), 1)}）相比，{dz}",
                  f"Compared with the common design {rx_en} (h in hours; {_f(ref['cost'], 4)} per hour, ARL0 = {_f(ref.get('arl0'), 1)}), {de}")
        if r.get("chart") in ("ewma", "cusum"):
            cz = r.get("chart_name") or {}
            b.add("findings", f"{cz.get('zh', '')}的经济设计同样用 Lorenzen–Vance 模型，ARL 由马尔可夫链计算，子组均值的偏移按 δ√n 计；"
                              "与 X̄ 图的经济设计比较费用，可以看记忆型控制图在这组费用参数下是否值得。",
                  f"The {cz.get('en', '')} economic design uses the same Lorenzen–Vance model with Markov-chain ARLs and a subgroup-mean "
                  "shift of δ√n; compare its cost with the X̄ economic design to see whether a memory chart pays off for these costs.")
        if (d.get("arl0") or 1e9) < 200 and not (r.get("constraints") or {}).get("min_arl0"):
            b.add("cautions", "纯经济设计的 ARL0 偏低，误报会比较频繁；可以加 ARL0 下限做经济统计设计",
                  "The purely economic design has a low ARL0 and will raise frequent false alarms; add an ARL0 lower bound (economic-statistical design)")
        b.add("cautions", "费用参数对结果影响很大，请用本厂实际数据；可以改几个参数看最优设计是否稳定",
              "Results depend heavily on the cost inputs; use your plant's figures and vary a few to check that the optimum is stable")
    else:
        tgt = r.get("arl0_target")
        b.check(best.get("arl0", 0) >= tgt * (1 - 1e-9), f"ARL0 = {_f(best.get('arl0'), 1)}，满足 ≥ {_f(tgt)} 的约束",
                f"ARL0 = {_f(best.get('arl0'), 1)}, meeting the constraint ≥ {_f(tgt)}")
        if r.get("delta_hi"):
            b.add("findings", f"目标是偏移 {_f(r['delta'])}σ 到 {_f(r['delta_hi'])}σ 之间 8 个点的平均 ARL1，兼顾大小偏移",
                  f"The objective is the mean ARL1 over 8 shifts from {_f(r['delta'])}σ to {_f(r['delta_hi'])}σ, balancing small and large shifts")
        if ref:
            imp = (ref["arl1"] - best["arl1"]) / ref["arl1"] * 100
            rx = "，".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            rx_en = ", ".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            if imp > 0:
                b.add("findings", f"与同一 ARL0 下的常用设计（{rx}，ARL1 = {_f(ref['arl1'], 3)}）相比，ARL1 缩短 {_f(imp, 2)}%",
                      f"Against the conventional design at the same ARL0 ({rx_en}, ARL1 = {_f(ref['arl1'], 3)}), ARL1 is {_f(imp, 2)}% shorter")
            elif imp == 0:
                b.add("findings", f"同一 ARL0 下的常用设计（{rx}，ARL1 = {_f(ref['arl1'], 3)}）在这里已经是最优，优化结果的 ARL1 与它相同",
                      f"The conventional design at the same ARL0 ({rx_en}, ARL1 = {_f(ref['arl1'], 3)}) is already optimal here; the optimized ARL1 is the same")
            else:
                b.add("findings", f"同一 ARL0 下的常用设计（{rx}，ARL1 = {_f(ref['arl1'], 3)}）在这里已经是最优或非常接近最优，优化结果的 ARL1 比它长 {_f(-imp, 2)}%",
                      f"The conventional design at the same ARL0 ({rx_en}, ARL1 = {_f(ref['arl1'], 3)}) is already optimal or nearly so here; the optimized ARL1 is {_f(-imp, 2)}% longer")
            if 0 < imp < 3:
                b.add("findings", "改进不大：常用参数在这个偏移下已经接近最优",
                      "The gain is small: the conventional parameters are already near optimal for this shift")
        if r.get("chart") == "cusum" and not r.get("delta_hi"):
            k = best["x"].get("k")
            if k is not None:
                b.add("findings", f"优化得到的 k = {_f(k, 3)}，理论上针对 δ 的最优 k 约为 δ/2 = {_f(r['delta'] / 2, 3)}，可以用来核对",
                      f"Optimized k = {_f(k, 3)}; theory puts the best k near δ/2 = {_f(r['delta'] / 2, 3)}, a useful check")
        if any(x.get("polished") for x in runs):
            b.add("cautions", "各方法找到的解都做了约束修复：保持第一个参数不变，把第二个参数校准到 ARL0 恰好等于目标；原始结果在表里可以看到",
                  "Each method's design was repaired: the first parameter was kept and the second calibrated so ARL0 equals the target; raw results are in the table")
        ms = r.get("markov_states")
        ms = ms.get("report") if isinstance(ms, dict) else ms
        b.add("cautions", "ARL 用马尔可夫链近似：搜索时用粗网格，表中的值按显示的参数用细网格"
                          + (f"（{ms} 个状态）" if ms else "") + "重算，并给出离散化误差估计；可勾选“蒙特卡洛核对”再用模拟（带标准误）确认",
              "ARLs use a Markov chain approximation: a coarse grid during the search, then the table values are recomputed from the "
              "displayed parameters on a fine grid" + (f" ({ms} states)" if ms else "") + " with a discretisation-error estimate; "
              "tick the Monte Carlo check to confirm by simulation (with standard errors)")
        for v in r.get("verify") or []:
            if v.get("arl_mc") and v.get("arl_markov"):
                diff = abs(v["arl_mc"] - v["arl_markov"]) / v["arl_markov"] * 100
                ok = abs(v["arl_mc"] - v["arl_markov"]) <= 3 * (v.get("se") or 0) + 0.01 * v["arl_markov"]
                b.check(ok, f"δ = {_f(v['delta'])} 时蒙特卡洛 ARL = {_f(v['arl_mc'], 2)}（标准误 {_f(v['se'], 2)}），马尔可夫链 {_f(v['arl_markov'], 2)}，相差 {_f(diff, 1)}%",
                        f"At δ = {_f(v['delta'])}: Monte Carlo ARL = {_f(v['arl_mc'], 2)} (SE {_f(v['se'], 2)}), Markov chain {_f(v['arl_markov'], 2)}, {_f(diff, 1)}% apart")
    b.add("next", "可以换几个随机种子重跑，看各算法是否稳定地找到同一个解",
          "Rerun with a few seeds to see whether each algorithm finds the same design reliably")
    if not econ:
        b.add("next", "把最优参数填到“单条路径与 ARL”页做完整的蒙特卡洛比较，或在“多图对比”页与其他控制图比",
              "Enter the optimal parameters on the Single path & ARL page for a full Monte Carlo study, or compare charts on the Multi-chart page")
    return b.out()
