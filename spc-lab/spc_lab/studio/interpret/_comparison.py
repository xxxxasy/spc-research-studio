"""多图对比的解读。"""
from __future__ import annotations

from typing import Any, Dict, List

from ._common import _B, _f, known_params_caution, pct_text


def _pts(v: Any) -> str:
    """英文里的“点”按显示出来的数取单复数：1 point、1.5 points（漏译清单 D）。"""
    return "point" if _f(v, 3) == "1" else "points"


# ---------------------------------------------------------------- 哪张图在哪段偏移最快
def fastest_ranges(rows: List[Any]) -> List[Any]:
    """rows: [(δ, [最快或并列最快的图名, …]), …]，按 δ 从小到大。
    返回 [(起, 止, (图名, …)), …]：相邻且最快的图完全相同的 δ 并成一段。大标题要把每一段都写出来，不能只写两头。"""
    out: List[Any] = []
    for d, names in rows:
        key = tuple(dict.fromkeys(names))
        if out and set(out[-1][2]) == set(key):
            out[-1] = (out[-1][0], d, out[-1][2])
        else:
            out.append((d, d, key))
    return out


def say_ranges(segs: List[Any]) -> Any:
    """把分段写成一句话（中、英）。超过 5 段时只写前 5 段并指明其余见表。"""
    zh, en = [], []
    for a, z, names in segs[:5]:
        rng = _f(a, 2) if a == z else f"{_f(a, 2)}–{_f(z, 2)}"
        if len(names) == 1:
            zh.append(f"δ = {rng} 时 {names[0]} 最快")
            en.append(f"{names[0]} at δ = {rng}")
        else:
            zh.append(f"δ = {rng} 时 {'、'.join(names)} 相当")
            en.append(f"{' and '.join(names) if len(names) == 2 else ', '.join(names)} level at δ = {rng}")
    more = len(segs) > 5
    return "，".join(zh) + ("，其余见表" if more else ""), ", ".join(en) + (", see the table for the rest" if more else "")


# ---------------------------------------------------------------- 多图对比
def compare(r: Dict[str, Any]) -> Dict[str, Any]:
    if r.get("mode") == "labeled":
        return _compare_labeled(r)
    r = _display_view(r)
    b = _B()
    res = r.get("results") or []
    if not res:
        b.headline("没有结果。", "No results.", "info")
        return b.out()
    target, W = r.get("target_arl0"), r.get("window")
    ced = r.get("metric") == "ced"
    mz, me = ("CED", "CED") if ced else ("ARL₁", "ARL₁")
    bad = [x["name"] for x in res if x.get("status") == "off_target"]
    for f in r.get("failed") or []:
        b.add("cautions", f"{f.get('display') or f['name']} 没有结果：{f['error']}",
              f"{f.get('display') or f['name']} has no result: {(f.get('info') or {}).get('message_en') or f['error']}")
    for x in res:
        st = x.get("status")
        b.check(st == "ok" if st != "imprecise" else None,
                f"{x['name']}：ARL₀ = {_f(x.get('arl0'), 1)} ± {_f(x.get('arl0_mcse'), 1)}，为目标 {_f(target, 0)} 的 {_f(x.get('arl0_ratio'), 3)} 倍",
                f"{x['name']}: ARL₀ = {_f(x.get('arl0'), 1)} ± {_f(x.get('arl0_mcse'), 1)}, {_f(x.get('arl0_ratio'), 3)} × the target {_f(target, 0)}")
    if bad and len(bad) == len(res):
        b.headline(f"没有一张图的 ARL₀ 校准到目标 {_f(target, 0)}（{'、'.join(bad)}），误报水平各不相同，不能排名比较。",
                   f"No chart's ARL₀ was calibrated to the target {_f(target, 0)} ({', '.join(bad)}), so their false-alarm levels differ and they cannot be ranked.",
                   "warn")
    _limit_basis(b, res)
    best = r.get("best") or []
    names = [bb["best"] for bb in best if bb.get("best")]
    for j, bb in enumerate(best):
        if not bb.get("best"):
            continue
        i = next(k for k, x in enumerate(res) if x["name"] == bb["best"])
        o = res[i]["oc"][j]
        v = o.get("ced") if ced else o.get("arl")
        tie = bb.get("ties") or []
        dr = o.get("detect_rate")
        zh = f"δ = {_f(bb['delta'], 2)}：{bb['best']} 最快，{mz} = {_f(v, 3)}，{W} 个点内检出 {_pct(dr)}"
        en = f"δ = {_f(bb['delta'], 2)}: {bb['best']} is fastest, {me} = {_f(v, 3)}, detects {_pct(dr)} within {W} points"
        if tie:
            zh += "；" + "、".join(tie) + " 与它的差别在成对比较中不显著，可视为相当。"
            en += "; " + ", ".join(tie) + (" is" if len(tie) == 1 else " are") + " not significantly different in the paired comparison."
        else:
            zh += "，成对比较显著优于其他图。"
            en += ", significantly better than the others in the paired comparison."
        b.add("findings", zh, en)
    rows = [(bb["delta"], [bb["best"], *(bb.get("ties") or [])]) for bb in best if bb.get("best")]
    everywhere = [n for n in (rows[0][1] if rows else []) if all(n in g for _, g in rows)]
    lvl = "good" if not bad else "warn"
    if names and len(set(names)) == 1 and all(len(g) == 1 for _, g in rows):
        b.headline(f"{names[0]} 在所有偏移量下都最快；各图的 ARL₀ 已校准到同一目标 {_f(target, 0)}。",
                   f"{names[0]} is fastest at every shift size; all charts were calibrated to the same ARL₀ target {_f(target, 0)}.", lvl)
    elif everywhere:
        top, top_e = "、".join(everywhere), ", ".join(everywhere)
        b.headline(f"{top} 在所有偏移量下都最快或并列最快；各图的 ARL₀ 已校准到同一目标 {_f(target, 0)}。",
                   f"{top_e} {'is' if len(everywhere) == 1 else 'are'} fastest or tied for fastest at every shift size; all charts were calibrated to the same ARL₀ target {_f(target, 0)}.", lvl)
    elif names:
        sz, se = say_ranges(fastest_ranges(rows))
        b.headline(f"没有一张图处处最好：{sz}。", f"No chart is best everywhere. Fastest: {se}.", lvl)
    fa = [x for x in res if x.get("p_false_in_window") is not None]
    if fa:
        worst = max(fa, key=lambda x: x["p_false_in_window"])
        b.add("findings", f"在控时前 {W} 个点内误报的概率约为 {_pct(worst['p_false_in_window'])}（{worst['name']} 最高），每点误报率约 1/ARL₀。",
              f"In control, the chance of a false alarm within the first {W} points is about {_pct(worst['p_false_in_window'])} (highest for {worst['name']}); the per-point false-alarm rate is about 1/ARL₀.")
    if ced:
        hi = [x["name"] for x in res if any((o.get("p_false_before_tau") or 0) > 0.2 for o in x["oc"])]
        b.add("findings", f"故障从第 τ = {r['tau']} 个点开始，延迟只统计故障前没有误报的运行。",
              f"The fault starts at τ = {r['tau']}; delays count only runs without a false alarm before it.")
        if hi:
            b.add("cautions", "这些图在故障发生前就有超过 20% 的运行误报，实际使用时要考虑：" + "、".join(hi),
                  "These charts false-alarm in over 20% of runs before the fault starts: " + ", ".join(hi))
    loc = r.get("localization")
    if loc:
        if loc.get("trivial"):
            b.add("cautions", "所有变量同时偏移，任何一个变量都算“定位正确”，定位准确率没有参考价值。把偏移方向设为“只移动第 1 个变量”可以评价定位。",
                  "All variables shift together, so any variable counts as correct and localization accuracy is not informative. Set the shift to the first variable only to evaluate localization.")
        else:
            for d in loc["by_delta"]:
                accs = [(c.get("accuracy"), res[i]["name"]) for i, c in enumerate(d["charts"]) if c.get("accuracy") is not None]
                if accs:
                    lo_, hi_ = min(accs), max(accs)
                    tv = "、".join(loc["true_names"]) if loc.get("true_names") else "x" + ",".join(map(str, loc["true_vars"]))
                    tv_en = ", ".join(loc["true_names"]) if loc.get("true_names") else "x" + ",".join(map(str, loc["true_vars"]))
                    b.add("findings", f"δ = {_f(d['delta'], 2)}：报警后判断偏移变量（真实为 {tv}）的准确率 {_pct(lo_[0])}–{_pct(hi_[0])}，{hi_[1]} 最高。",
                          f"δ = {_f(d['delta'], 2)}: after the alarm, the shifted variable (truly {tv_en}) is identified correctly {_pct(lo_[0])}–{_pct(hi_[0])} of the time, best for {hi_[1]}.")
            mz, me = _loc_method_words(loc)
            b.check(None, f"定位方法：{mz}，{loc['n_paths']} 条路径；所有定位方法在同一报警时刻、同一段数据上排序，另给前三位正确率",
                    f"Localization: {me}, {loc['n_paths']} paths; all localization methods rank the variables at the same alarm on the same data, and top-three accuracy is also given")
            _loc_methods_finding(b, loc, res)
            if loc["n_paths"] < 200:
                b.add("cautions", f"定位只用了 {loc['n_paths']} 条路径，准确率的误差约 ±{_pct(0.5 / (loc['n_paths'] ** 0.5) * 2)}。",
                      f"Localization used only {loc['n_paths']} paths; accuracy is uncertain by about ±{_pct(0.5 / (loc['n_paths'] ** 0.5) * 2)}.")
    if bad:
        b.level = "warn"
        b.add("cautions", "这些图的 ARL₀ 没有校准到目标，和其他图比较不公平，表里照常列出数字，但不参与“最快”的排名：" + "、".join(bad),
              "These charts missed the ARL₀ target, so comparing them is unfair; the table still shows their numbers but they are left out of the 'fastest' ranking: " + ", ".join(bad))
    cens = [x["name"] for x in res if any((o.get("censored") or 0) > 0 for o in x["oc"])]
    if cens:
        b.add("cautions", "有运行到最大长度仍未报警，表中是受限均值：" + "、".join(cens),
              "Some runs reached the maximum length without an alarm; the table shows restricted means: " + ", ".join(cens))
    if any(x.get("status") == "imprecise" for x in res):
        b.add("next", "有图的 ARL₀ 验证精度不足（相对误差超过 3%）：把精度调到“标准”或“精细”再跑。",
              "Some ARL₀ checks are imprecise (relative error above 3%): rerun with the standard or fine precision.")
    n_oc = (r.get("sizes") or {}).get("n_oc", 0)
    if n_oc and n_oc < 2000:
        b.add("next", f"现在每个偏移只跑了 {n_oc} 次，正式写论文前把重复次数调大再跑一次。",
              f"Only {n_oc} runs per shift so far; increase the number of runs before reporting results.")
    known_params_caution(b)
    b.add("next", "同一个种子可以完全复现这张表；在“单条路径与 ARL”页改过程、故障或控制图后回到这里重新对比。",
          "The same seed reproduces this table exactly; change the process, fault or charts on the Single path & ARL page and compare again.")
    return b.out()


def _display_view(r: Dict[str, Any]) -> Dict[str, Any]:
    """解读里用界面上的图名（display，如“自定义神经网络控制图（结构编辑器）（结构 #9b061d）”），
    不露出内部名 nn_custom(arch=…)、EWMA(lambda=0.1,steady)。只换解读用的副本；两张图界面名相同时保留内部名以免分不清。"""
    res = r.get("results") or []
    disp = {x["name"]: x.get("display") or x["name"] for x in res if x.get("name")}
    if not disp or len(set(disp.values())) < len(disp):
        return r
    m = lambda n: disp.get(n, n) if isinstance(n, str) else n
    return dict(r, results=[dict(x, name=m(x.get("name"))) for x in res],
                best=[dict(bb, best=m(bb.get("best")), ties=[m(t) for t in bb.get("ties") or []]) for bb in r.get("best") or []])


def _limit_basis(b: _B, res: List[Dict[str, Any]]) -> None:
    """控制限的口径说明（目前是 Hotelling T² 的参数已知 χ² 限，和“报警解释”页的 F 分布限不同），每种写一次。"""
    seen = set()
    for x in res:
        lb = x.get("limit_basis")
        if lb and lb.get("zh") not in seen:
            seen.add(lb.get("zh"))
            b.check(None, lb["zh"], lb.get("en") or lb["zh"])


def _pct(v: Any) -> str:
    return pct_text(v)


def labeled_winner(top: Dict[str, Any], others: List[Dict[str, Any]]):
    """带标签数据的胜者判定：top 胜过某图，当且仅当
       故障段检出率的 95% 区间分开（top 下限 > 对方上限），或检出率区间重叠但平均延迟区间分开（top 上限 < 对方下限）
       且 top 的误报率区间不在对方之上（top 下限 ≤ 对方上限）。
    返回 (是否胜过全部, 区间重叠、无法区分的图)。没有区间的旧结果按点估计比较。"""
    close = []
    for x in others:
        st, sx = top.get("segment_rate_ci"), x.get("segment_rate_ci")
        dt, dx = top.get("mean_delay_ci"), x.get("mean_delay_ci")
        ft, fx = top.get("false_alarm_ci"), x.get("false_alarm_ci")
        if st is None or sx is None:
            continue
        if st[0] > sx[1]:
            continue
        fa_ok = ft is None or fx is None or ft[0] <= fx[1]
        if dt and dx and dt[1] < dx[0] and fa_ok:
            continue
        close.append(x)
    return (not close), close


def _labeled_extra_checks(b: _B, r: Dict[str, Any]) -> None:
    """慢漂移补偿、第二阶段重新开始：用了就写进“检查”，结果和解读里都看得到。"""
    d = r.get("drift")
    if d:
        b.check(None, f"用了慢漂移补偿：{'、'.join(d['columns'])}（时间常数 {_f(d['time_constant'], 4)} 点，保护期 {d['guard']} 点，"
                      f"截断 {_f(d['clip'], 3)} 个标准差）；控制图看的是扣掉慢基线后的偏差，校准路径经过同样的基线",
                f"Slow-drift compensation used on {', '.join(d['columns'])} (time constant {_f(d['time_constant'], 4)} points, "
                f"guard {d['guard']} points, clip {_f(d['clip'], 3)} SDs); charts monitor deviations from the slow baseline and "
                "calibration paths go through the same baseline")
    if r.get("restart_phase2"):
        b.check(None, f"监控从第 {r['phase1'] + 1} 行（第一阶段之后）重新开始，有记忆的图不带第一阶段末尾的状态",
                f"Monitoring restarts at row {r['phase1'] + 1} (after phase I), so charts with memory do not carry the end-of-phase-I state")
    rf = r.get("reference") or {}
    if rf.get("overlap"):
        b.add("cautions", f"参考数据里有 {rf['overlap']} 行也是评价用的行：这部分校准不是样本外的，误报会显得偏少。",
              f"{rf['overlap']} reference rows are also evaluation rows: that part of the calibration is not out-of-sample and false alarms will look too rare.")


def _labeled_false_alarm_split(b: _B, r: Dict[str, Any], res: List[Dict[str, Any]], nm, target: float) -> None:
    """误报按第一段故障之前 / 之后分开写（G10）：故障前最接近在控状态；故障后的正常点里过程可能还没回到原状。"""
    npre, npost = r.get("n_ic_pre"), r.get("n_ic_post")
    if npre is None or npost is None or not res or "false_alarms_pre" not in res[0]:
        return
    row = r.get("first_fault_row")
    zh, en = [], []
    for x in res:
        zh.append(f"{nm(x)} 故障前 {x['false_alarms_pre']} 次（{_pct(x.get('false_alarm_rate_pre'))}）、故障后 {x['false_alarms_post']} 次（{_pct(x.get('false_alarm_rate_post'))}）")
        en.append(f"{nm(x)} {x['false_alarms_pre']} before ({_pct(x.get('false_alarm_rate_pre'))}) and {x['false_alarms_post']} after ({_pct(x.get('false_alarm_rate_post'))})")
    b.add("findings", f"误报按故障前后分开：第一段故障（第 {row} 行起）之前有 {npre} 个正常点、之后有 {npost} 个正常点。" + "；".join(zh) + "。",
          f"False alarms split at the first fault (row {row}): {npre} normal points before it and {npost} after. " + "; ".join(en) + ".")
    worse = [nm(x) for x in res if x.get("false_alarm_rate_post") is not None and x.get("false_alarm_rate_pre") is not None
             and x["false_alarms_post"] >= 5 and x["false_alarm_rate_post"] > 3 * max(x["false_alarm_rate_pre"], 1.0 / target)]
    if worse:
        b.add("cautions", "这些图在故障之后的正常点上误报明显多于故障之前（过程在故障间隙或故障结束后可能还没回到原状，"
                          "或标签把仍受影响的点标成了正常）；比较误报时以故障前为准：" + "、".join(worse),
              "These charts false-alarm much more on normal points after the first fault than before it (the process may not have "
              "recovered between or after faults, or labels mark still-affected points as normal); compare false alarms on the "
              "pre-fault part: " + ", ".join(worse))
    if npre == 0:
        b.add("next", "第一阶段一直到第一段故障为止，故障前没有留出评价用的正常点：表里的误报全部来自故障之后。"
                          "想看故障前的误报，请把第一阶段行数设得小一些。",
              "Phase I runs right up to the first fault, so there are no pre-fault normal points for evaluation and every false "
              "alarm in the table comes after the first fault. Set a smaller phase I to see pre-fault false alarms.")


def _compare_labeled(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    res = r.get("results") or []
    if not res:
        b.headline("没有结果。", "No results.", "info")
        return b.out()
    b.check(None, f"用前 {r['phase1']} 行正常数据估计均值和{'协方差' if len(r['columns']) > 1 else '标准差'}，之后 {r['n_ic']} 个正常点、{r['n_oc']} 个故障点（{r['n_segments']} 段故障）用于评价",
            f"The first {r['phase1']} normal rows estimate the mean and {'covariance' if len(r['columns']) > 1 else 'SD'}; the remaining {r['n_ic']} normal points and {r['n_oc']} fault points ({r['n_segments']} fault segments) are used for evaluation")
    if r["calibration"] == "reference":
        rf = r.get("reference") or {}
        b.check(None, f"控制限按目标 ARL₀ 校准，在控数据从样本外参考数据（{'、'.join(rf.get('datasets') or [])}，{rf.get('rows')} 行）重抽样，平均块长 {_f(r.get('block'), 3)}",
                f"Limits calibrated to the ARL₀ target with in-control data resampled from out-of-sample reference data ({', '.join(rf.get('datasets') or [])}, {rf.get('rows')} rows), mean block length {_f(r.get('block'), 3)}")
    else:
        b.check(None, "控制限" + ("按目标 ARL₀ 用蒙特卡洛校准（假设标准化后近似独立正态）" if r["calibration"] == "simulated" else f"按目标 ARL₀ 校准，在控数据从第一阶段数据里重抽样（平稳自助法，平均块长 {_f(r.get('block') or 1, 3)}）"),
                "Limits " + ("calibrated by Monte Carlo to the ARL₀ target (assuming roughly independent normal data after standardizing)" if r["calibration"] == "simulated" else f"calibrated to the ARL₀ target with in-control data resampled from phase I (stationary bootstrap, mean block length {_f(r.get('block') or 1, 3)})"))
    _labeled_extra_checks(b, r)
    target = r.get("target_arl0") or 370
    nm = lambda x: x.get("display") or x["name"]
    # 没校准到目标 ARL₀ 的图：误报水平和其他图不同，检出快慢不能公平比较，不参与排名（旧结果没有这个字段，按校准到了处理）
    off = [x for x in res if x.get("calibration_status") in ("off_target", "capped")]
    for x in res:
        st = x.get("calibration_status")
        if st is None or x.get("calibration_arl0") is None:
            continue
        cap = st == "capped"
        b.check(st == "ok",
                f"{nm(x)}：校准 ARL₀ = {_f(x['calibration_arl0'], 1)}（目标 {_f(target, 0)}）"
                + ("，校准到了" if st == "ok" else "，到达模拟上限，没有校准到目标 ARL₀" if cap else "，没有校准到目标 ARL₀"),
                f"{nm(x)}: calibrated ARL₀ = {_f(x['calibration_arl0'], 1)} (target {_f(target, 0)})"
                + (", on target" if st == "ok" else ", hit the simulation limit, not calibrated to the target ARL₀" if cap else ", not calibrated to the target ARL₀"))
    _limit_basis(b, res)
    pool = [x for x in res if x not in off]

    def score(x):
        return ((x.get("segments_detected") or 0), -(x.get("mean_delay") or 1e9), -(x.get("false_alarm_rate") or 0))
    ranked = sorted(pool or res, key=score, reverse=True)
    top = ranked[0]
    ci_txt = lambda c, pct: (f"（95% 区间 {_pct(c[0])}–{_pct(c[1])}）" if pct else f"（95% 区间 {_f(c[0], 3)}–{_f(c[1], 3)}）") if c else ""
    ci_en = lambda c, pct: (f" (95% CI {_pct(c[0])}–{_pct(c[1])})" if pct else f" (95% CI {_f(c[0], 3)}–{_f(c[1], 3)})") if c else ""
    for x in res:
        far = x.get("false_alarm_rate")
        b.add("findings",
              f"{nm(x)}：检出 {x['segments_detected']}/{x['n_segments']} 段故障{ci_txt(x.get('segment_rate_ci'), True)}，平均延迟 {_f(x.get('mean_delay'), 3)} 点{ci_txt(x.get('mean_delay_ci'), False)}，故障点检出率 {_pct(x.get('detect_rate_points'))}，正常点误报率 {_pct(far)}（{x['false_alarms']} 次）{ci_txt(x.get('false_alarm_ci'), True)}。",
              f"{nm(x)}: detects {x['segments_detected']}/{x['n_segments']} fault segments{ci_en(x.get('segment_rate_ci'), True)}, mean delay {_f(x.get('mean_delay'), 3)} {_pts(x.get('mean_delay'))}{ci_en(x.get('mean_delay_ci'), False)}, {_pct(x.get('detect_rate_points'))} of fault points flagged, {_pct(far)} false alarms on normal points ({x['false_alarms']}){ci_en(x.get('false_alarm_ci'), True)}.")
    _labeled_false_alarm_split(b, r, res, nm, target)
    hi_fa = [nm(x) for x in res if (x.get("false_alarm_rate") or 0) > 3.0 / target and x["false_alarms"] >= 3]
    level = "good" if top["segments_detected"] == top["n_segments"] and not hi_fa and not off else "warn"
    clear, close = labeled_winner(top, [x for x in pool if x is not top])
    off_z = "、".join(nm(x) for x in off)
    off_e = ", ".join(nm(x) for x in off)
    if not pool and len(res) == 1:
        b.headline(f"{off_z} 没有校准到目标 ARL₀ {_f(target, 0)}（校准 ARL₀ = {_f(top.get('calibration_arl0'), 1)}），误报水平和目标不同，"
                   "结果不能和按同一 ARL₀ 校准的图比较；请多留第一阶段数据，或把控制限校准改成“按目标 ARL₀ 蒙特卡洛校准”。",
                   f"{off_e} was not calibrated to the target ARL₀ {_f(target, 0)} (calibrated ARL₀ = {_f(top.get('calibration_arl0'), 1)}), so its "
                   "false-alarm level differs from the target and the result cannot be compared with charts calibrated to the same ARL₀; "
                   "use more phase I data or Monte Carlo calibration to the target ARL₀.", "warn")
    elif not pool:
        b.headline(f"没有一张图校准到目标 ARL₀ {_f(target, 0)}（{off_z}），误报水平各不相同，不能排名比较；"
                   "请多留第一阶段数据，或把控制限校准改成“按目标 ARL₀ 蒙特卡洛校准”再对比。",
                   f"No chart was calibrated to the target ARL₀ {_f(target, 0)} ({off_e}), so their false-alarm levels differ and "
                   "they cannot be ranked; use more phase I data or switch to Monte Carlo calibration to the target ARL₀ and compare again.",
                   "warn")
    elif len(pool) == 1:
        b.headline(f"{nm(top)}：检出 {top['segments_detected']}/{top['n_segments']} 段故障，平均延迟 {_f(top.get('mean_delay'), 3)} 点。",
                   f"{nm(top)}: detects {top['segments_detected']}/{top['n_segments']} fault segments with a mean delay of {_f(top.get('mean_delay'), 3)} {_pts(top.get('mean_delay'))}.", level)
    elif r.get("n_segments") == 1:
        # 只有一段故障：检出率只能是 0 或 1，延迟只有一个数，不写“排在第一”（论文引用时容易误读成“最好”）
        b.headline(f"只有 1 段故障，各图分不出好坏：{nm(top)} 的检测延迟最短（{_f(top.get('mean_delay'), 3)} 点），"
                   "但一段故障的延迟偶然性很大，不能据此说它最好；要比较请用多段故障（多个试验）或蒙特卡洛对比。",
                   f"Only one fault segment, so the charts cannot be told apart: {nm(top)} has the shortest delay "
                   f"({_f(top.get('mean_delay'), 3)} {_pts(top.get('mean_delay'))}), but a single delay is largely chance and does not show it is best; "
                   "compare on many fault segments (several runs) or with the Monte Carlo comparison.", "warn")
    elif clear:
        b.headline(f"{nm(top)} 综合最好，且 95% 区间与其他图分开：检出 {top['segments_detected']}/{top['n_segments']} 段故障，平均延迟 {_f(top.get('mean_delay'), 3)} 点。",
                   f"{nm(top)} does best overall and its 95% intervals separate from the other charts: detects {top['segments_detected']}/{top['n_segments']} fault segments with a mean delay of {_f(top.get('mean_delay'), 3)} {_pts(top.get('mean_delay'))}.", level)
    else:
        b.headline(f"差异不显著：{nm(top)} 排在第一，但与 {'、'.join(nm(x) for x in close)} 的检出率和延迟区间重叠，不能判定谁更好。",
                   f"No significant difference: {nm(top)} ranks first, but its detection-rate and delay intervals overlap with {', '.join(nm(x) for x in close)}, so no winner can be declared.", "warn")
    if off and pool:
        hz, he = b.d["zh"]["headline"], b.d["en"]["headline"]
        b.headline(hz + f"（{off_z} 没有校准到目标 ARL₀，不参与排名。）",
                   he + f" ({off_e} {'was' if len(off) == 1 else 'were'} not calibrated to the target ARL₀ and {'is' if len(off) == 1 else 'are'} left out of the ranking.)")
    if off:
        b.add("cautions", f"这些图的控制限没有校准到目标 ARL₀ {_f(target, 0)}，误报水平和其他图不同（ARL₀ 偏高的图检出会显得偏慢），"
                          f"表里照常列出数字，但不参与排名：{off_z}。多留第一阶段数据，或改用“按目标 ARL₀ 蒙特卡洛校准”，就能公平比较。",
              f"These charts were not calibrated to the target ARL₀ {_f(target, 0)}, so their false-alarm level differs from the others "
              f"(a higher ARL₀ makes detection look slower); the table still shows their numbers but they are left out of the ranking: {off_e}. "
              "Use more phase I data or Monte Carlo calibration to the target ARL₀ for a fair comparison.")
    if r.get("ci_note"):
        b.add("cautions", r["ci_note"]["zh"], r["ci_note"]["en"])
    b.add("cautions", "检测延迟 = 第一次报警的行 − 故障开始的行 + 1：故障的第 1 个点就报警记为 1；没检出的故障段不计入平均延迟。",
          "Detection delay = first alarm row − fault start row + 1, so an alarm on the first fault point counts as 1; "
          "undetected fault segments are left out of the mean delay.")
    if hi_fa:
        b.add("cautions", "这些图在正常数据上的误报率明显高于 1/ARL₀，说明第一阶段数据不能很好代表正常状态，或数据有自相关、非正态：" + "、".join(hi_fa),
              "These charts false-alarm on normal data far more often than 1/ARL₀, so phase I may not represent normal operation well, or the data are autocorrelated or non-normal: " + ", ".join(hi_fa))
    if r.get("lag1") is not None and abs(r["lag1"]) >= 0.3:
        b.add("cautions", f"第一阶段数据的一阶自相关为 {_f(r['lag1'], 2)}，按独立数据校准的控制限会误报偏多；可以考虑残差图或改用经验校准。",
              f"Phase I data have lag-1 autocorrelation {_f(r['lag1'], 2)}; limits calibrated for independent data will false-alarm too often. Consider residual charts or empirical calibration.")
    if r["phase1"] < 100:
        b.add("cautions", f"第一阶段只有 {r['phase1']} 行，参数估计误差会让实际误报率偏离目标。",
              f"Phase I has only {r['phase1']} rows; estimation error will make the actual false-alarm rate differ from the target.")
    if r.get("has_ml"):
        b.add("cautions", "机器学习控制图用第一阶段数据（标准化后）训练；按第一阶段数据校准时只用前 2/3 训练，后 1/3 留出来算异常分校准控制限。",
              "Machine-learning charts are trained on the (standardized) phase I data; with phase I calibration only the first two thirds "
              "train the model and the held-out third gives the anomaly scores used to set the limits.")
    if r.get("calibration") == "empirical" and r["phase1"] < 5 * target:
        b.add("cautions", f"按第一阶段数据重抽样校准时，第一阶段只有 {r['phase1']} 行，少于 5 × ARL₀，控制限不太稳定。",
              f"With limits calibrated by resampling phase I, phase I has only {r['phase1']} rows, under 5 × ARL₀, so the limits are unstable.")
    locs = [(nm(x), x["localization"]) for x in res if x.get("localization")]
    if locs:
        chk = [(n, l) for n, l in locs if l.get("accuracy") is not None]
        if chk:
            n_, l_ = max(chk, key=lambda t: t[1]["accuracy"])
            b.add("findings", f"故障定位：按故障变量列核对，{n_} 报警后判对的比例最高，为 {_pct(l_['accuracy'])}（{l_['checked']} 段）。",
                  f"Fault localization checked against the cause column: {n_} is right most often, {_pct(l_['accuracy'])} ({l_['checked']} segments).")
        else:
            b.add("next", "如果数据里有一列写明每段故障是哪个变量引起的，选为“故障变量列”就能评价定位准确率。",
                  "If the data have a column naming the variable behind each fault, choose it as the cause column to score localization.")
    if r.get("dropped"):
        b.add("cautions", f"有 {r['dropped']} 行因缺失值或标签为空被去掉。", f"{r['dropped']} rows with missing values or empty labels were dropped.")
    return b.out()


# ---------------------------------------------------------------- 多个试验一起做（带标签对比）
def compare_batch(r: Dict[str, Any]) -> Dict[str, Any]:
    """各控制图在所有试验上的合计：检出段数（Clopper–Pearson 区间）、延迟中位数、故障前 / 后误报率。
    排名只在“检出段数的区间分开”时下结论；延迟和误报一起写，免得只看延迟（误报多的图延迟自然短）。"""
    b = _B()
    res = r.get("results") or []
    nm = lambda x: x.get("display") or x["name"]
    if not res:
        b.headline("没有结果。", "No results.", "info")
        return b.out()
    fails = [t for t in r.get("trials") or [] if t.get("error")]
    b.check(None, f"{r['n_done']}/{r['n_trials']} 个试验完成，每个试验用同样的列、标签、控制图和校准设置分别评价，再按控制图合计",
            f"{r['n_done']}/{r['n_trials']} runs finished; each run was evaluated with the same columns, labels, charts and calibration, then totalled per chart")
    ro = r.get("reference_others")
    if ro == "oos":
        b.check(None, "每个试验的控制限用其余各试验“第一阶段之后、第一个故障之前”的正常数据重抽样校准，这些数据按各自第一阶段的均值和协方差"
                      "标准化：它们没有用来估计任何参数，和监控时遇到的新数据一样带着第一阶段估计的误差和之后的慢变化（样本外，SKAB 案例论文的主方案）；"
                      "自己的数据不进自己的校准",
                "Each run's limits are calibrated by resampling the other runs' normal data after phase I and before their first fault, "
                "standardized by each run's own phase I mean and covariance: these rows were never used to estimate anything, so, like new data "
                "met during monitoring, they carry the phase I estimation error and later slow changes (out-of-sample; the main scheme of the "
                "SKAB case in the paper); a run never calibrates itself")
    elif ro:
        b.check(None, "每个试验的控制限用其余各试验的第一阶段重抽样校准（这些行在各自试验里已用来估计均值和协方差，属于样本内数据，"
                      "比真正没见过的数据更“像在控”，实际误报往往比目标多）；自己的数据不进自己的校准",
                "Each run's limits are calibrated by resampling the phase I of all the other runs (these rows already estimated each run's mean "
                "and covariance, so they are in-sample and look more in control than unseen data; actual false alarms tend to exceed the "
                "target); a run never calibrates itself")
    dr = r.get("drift")
    if dr:
        b.check(None, f"每个试验都对「{'、'.join(dr['columns'])}」做了慢漂移补偿（时间常数 {dr['time_constant']:g}、保护期 {dr['guard']}、"
                      f"截断 {dr['clip']:g}），校准路径经过同样的基线",
                f"Slow-drift compensation on {', '.join(dr['columns'])} in every run (time constant {dr['time_constant']:g}, guard "
                f"{dr['guard']}, clip {dr['clip']:g}); calibration paths go through the same baseline")
    if r.get("restart_phase2"):
        b.check(None, "每个试验的监控都从第一阶段之后重新开始", "In every run monitoring restarts after phase I")
    for t in fails:
        b.add("cautions", f"试验「{t['dataset']}」没有完成：{t['error']}", f"Run “{t['dataset']}” did not finish: {t['error']}")
    for x in res:
        b.add("findings",
              f"{nm(x)}：{x['trials']} 个试验共检出 {x['segments_detected']}/{x['n_segments']} 段故障，延迟中位数 {_f(x.get('median_delay'), 3)} 点；"
              f"故障前误报 {x['false_alarms_pre']} 次（{x['n_ic_pre']} 个正常点，{_pct(x.get('false_alarm_rate_pre'))}），"
              f"故障后误报 {x['false_alarms_post']} 次（{x['n_ic_post']} 个正常点，{_pct(x.get('false_alarm_rate_post'))}）。",
              f"{nm(x)}: over {x['trials']} runs detects {x['segments_detected']}/{x['n_segments']} fault segments, median delay "
              f"{_f(x.get('median_delay'), 3)} {_pts(x.get('median_delay'))}; {x['false_alarms_pre']} false alarms before the fault ({x['n_ic_pre']} normal points, "
              f"{_pct(x.get('false_alarm_rate_pre'))}) and {x['false_alarms_post']} after ({x['n_ic_post']} normal points, {_pct(x.get('false_alarm_rate_post'))}).")
    off = [nm(x) for x in res if x.get("off_target")]
    if off:
        b.add("cautions", "这些图在部分试验里没有校准到目标 ARL₀（括号里是试验数），误报水平和其他图不同：" +
              "、".join(f"{nm(x)}（{x['off_target']}）" for x in res if x.get("off_target")),
              "These charts missed the target ARL₀ in some runs (number of runs in brackets), so their false-alarm level differs: " +
              ", ".join(f"{nm(x)} ({x['off_target']})" for x in res if x.get("off_target")))
    nr = r.get("n_ranked") or 0
    rk = [x for x in res if x.get("mean_rank") is not None]
    if rk and nr:
        best = sorted(rk, key=lambda x: x["mean_rank"])
        b.add("findings",
              f"平均排名（{nr} 个试验，每段故障按延迟给 {len(res)} 张图排名，漏检排在最后，同名次取平均）："
              + "、".join(f"{nm(x)} {_f(x['mean_rank'], 3)}" for x in best) + "；数字越小越快。",
              f"Mean rank ({nr} runs; in each fault segment the {len(res)} charts are ranked by delay, misses last, ties averaged): "
              + ", ".join(f"{nm(x)} {_f(x['mean_rank'], 3)}" for x in best) + "; smaller is faster.")
    pairs = r.get("pairs") or []
    if pairs:
        nm_i = lambda i: nm(res[i])
        sig = [pr for pr in pairs if pr.get("p") is not None and pr["p"] < 0.05]
        meth = {"exact": ("精确分布", "exact distribution"), "normal": ("正态近似", "normal approximation")}
        used = sorted({pr["method"] for pr in pairs if pr.get("method") in meth})
        mz = "、".join(meth[m][0] for m in used) or "—"
        me = ", ".join(meth[m][1] for m in used) or "—"
        b.check(None, f"两两配对检验：每两张图按故障段逐段比较延迟，漏检当作很大的延迟，Wilcoxon 符号秩检验（双侧，{mz}），"
                      f"共 {len(pairs)} 对，另给 Holm 校正后的 p",
                f"Paired tests: every two charts are compared segment by segment on delay, a miss counting as a very long delay; "
                f"Wilcoxon signed-rank test (two-sided, {me}), {len(pairs)} pairs, with Holm-adjusted p as well")
        if sig:
            def side(pr, zh):
                fa, fb = pr["a_faster"], pr["b_faster"]
                if fa >= fb:
                    return (f"{nm_i(pr['a'])} 比 {nm_i(pr['b'])} 快（{fa} 段更快、{fb} 段更慢，p = {_f(pr['p'], 3)}，Holm 校正后 {_f(pr['p_holm'], 3)}）" if zh else
                            f"{nm_i(pr['a'])} is faster than {nm_i(pr['b'])} ({fa} segments faster, {fb} slower, p = {_f(pr['p'], 3)}, Holm {_f(pr['p_holm'], 3)})")
                return (f"{nm_i(pr['b'])} 比 {nm_i(pr['a'])} 快（{fb} 段更快、{fa} 段更慢，p = {_f(pr['p'], 3)}，Holm 校正后 {_f(pr['p_holm'], 3)}）" if zh else
                        f"{nm_i(pr['b'])} is faster than {nm_i(pr['a'])} ({fb} segments faster, {fa} slower, p = {_f(pr['p'], 3)}, Holm {_f(pr['p_holm'], 3)})")
            sig = sorted(sig, key=lambda pr: pr["p"])
            b.add("findings", f"配对检验 p < 0.05 的有 {len(sig)} 对：" + "；".join(side(pr, True) for pr in sig[:6]) + ("等。" if len(sig) > 6 else "。"),
                  f"{len(sig)} pairs have p < 0.05: " + "; ".join(side(pr, False) for pr in sig[:6]) + ("; …" if len(sig) > 6 else "."))
        else:
            b.add("findings", f"配对检验里没有一对图的延迟差别达到 p < 0.05（共 {len(pairs)} 对）。",
                  f"No pair of charts differs in delay at p < 0.05 ({len(pairs)} pairs).")
        b.add("cautions", "配对检验和平均排名只看延迟：误报多的图延迟自然短，要和故障前误报一起读；比较的对数多时，"
                          "单个 p < 0.05 可能是碰巧，请看 Holm 校正后的 p。",
              "Paired tests and mean ranks look at delay only: charts that false-alarm more are naturally faster, so read them with "
              "the pre-fault false alarms; with many pairs a single p < 0.05 can be chance, so check the Holm-adjusted p.")
    ranked = sorted(res, key=lambda x: (x["segments_detected"], -(x.get("median_delay") or 1e9)), reverse=True)
    top = ranked[0]
    ci = top.get("segment_rate_ci")
    sep = [x for x in ranked[1:] if x.get("segment_rate_ci") and ci and x["segment_rate_ci"][1] < ci[0]]
    tz = (f"{nm(top)} 检出的故障段最多（{top['segments_detected']}/{top['n_segments']}），延迟中位数 {_f(top.get('median_delay'), 3)} 点")
    te = (f"{nm(top)} detects the most fault segments ({top['segments_detected']}/{top['n_segments']}), median delay {_f(top.get('median_delay'), 3)} {_pts(top.get('median_delay'))}")
    if len(sep) == len(ranked) - 1 and len(ranked) > 1:
        b.headline(tz + "，检出段数的 95% 区间与其他图分开。", te + ", and its 95% interval for the detection rate separates from the other charts.", "good")
    else:
        b.headline(f"{r['n_done']} 个试验合计：" + tz + "；检出段数的区间和其他图重叠，比较时请同时看延迟和故障前误报。",
                   f"Over {r['n_done']} runs: " + te + "; its detection-rate interval overlaps the others, so weigh delay and pre-fault false alarms too.",
                   "warn")
    b.add("cautions", "误报多的图延迟自然短：比较延迟时要同时看故障前的误报率（最接近在控状态）。",
          "Charts that false-alarm more look faster: read delays together with the pre-fault false-alarm rate (closest to in control).")
    return b.out()


def _loc_method_words(loc):
    """定位主方法的说法（中、英）。"""
    m = loc.get("method")
    if m == "conditional":
        return "报警前各变量 EWMA（λ=0.2）的条件标准化值取最大者", "largest conditional standardized EWMA (λ=0.2) before the alarm"
    if m == "marginal":
        return "报警前各变量 EWMA（λ=0.2）的边际标准化值取最大者", "largest marginal standardized EWMA (λ=0.2) before the alarm"
    meta = next((x for x in loc.get("methods") or [] if x.get("key") == m), {})
    return (f"{meta.get('label', '网络变量贡献')}（网络按变量拆开的统计量做 EWMA，λ=0.2，取最大者）",
            f"{meta.get('label_en', 'network variable contributions')} (EWMA, λ=0.2, of the network statistic split by variable; largest wins)")


def _loc_methods_finding(b, loc, res):
    """几种定位方法在最大偏移下、同一张报警图上的首位 / 前三位正确率：哪种最高。"""
    meta = {x["key"]: x for x in loc.get("methods") or []}
    if len(meta) < 2 or not loc.get("by_delta"):
        return
    d = loc["by_delta"][-1]
    for i, c in enumerate(d["charts"]):
        bm = c.get("by_method") or {}
        got = [(v["top1"], v.get("top3"), k) for k, v in bm.items() if v.get("top1") is not None and k in meta]
        if len(got) < 2:
            continue
        t1, t3, k = max(got, key=lambda g: (g[0], g[1] or 0))
        lz = "；".join(f"{meta[kk]['label']} {_pct(a)} / {_pct(c3)}" for a, c3, kk in got)
        le = "; ".join(f"{meta[kk]['label_en']} {_pct(a)} / {_pct(c3)}" for a, c3, kk in got)
        b.add("findings", f"δ = {_f(d['delta'], 2)}，按 {res[i]['name']} 的报警定位，首位 / 前三位正确率：{lz}；首位最高的是{meta[k]['label']}。",
              f"δ = {_f(d['delta'], 2)}, localizing at the alarms of {res[i]['name']}, top-1 / top-3 accuracy: {le}; the highest top-1 is {meta[k]['label_en']}.")
        break
