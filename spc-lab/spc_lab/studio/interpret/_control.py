"""经典控制图（含运行图、帕累托图）的解读。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ...stats._util import fmt_res
from ._common import ALPHA_DEFAULT, _B, _f, _pe


# ---------------------------------------------------------------- 经典控制图
_TEST_TXT = {
    1: ("1 个点落在 3σ 控制限外", "1 point beyond 3σ"),
    2: ("连续 9 点落在中心线同一侧", "9 points in a row on one side of the centre line"),
    3: ("连续 6 点持续上升或下降", "6 points in a row steadily increasing or decreasing"),
    4: ("连续 14 点上下交替", "14 points in a row alternating up and down"),
    5: ("3 点中有 2 点落在同侧 2σ 外", "2 of 3 points beyond 2σ on the same side"),
    6: ("5 点中有 4 点落在同侧 1σ 外", "4 of 5 points beyond 1σ on the same side"),
    7: ("连续 15 点落在 ±1σ 以内", "15 points in a row within ±1σ"),
    8: ("连续 8 点落在 ±1σ 以外", "8 points in a row beyond ±1σ"),
}
_TEST_MEANING = {
    1: ("通常是突发的特殊原因（换料、设备故障、测量错误）", "usually a sudden special cause (material change, equipment fault, measurement error)"),
    2: ("过程均值可能已经偏移", "the process mean has probably shifted"),
    3: ("可能有逐渐的漂移，如刀具磨损、温度变化", "a gradual drift such as tool wear or temperature change"),
    4: ("可能是两台设备或两个来源交替，或过度调整", "two alternating machines or sources, or over-adjustment"),
    5: ("中等大小的偏移", "a moderate shift"),
    6: ("较小但持续的偏移", "a small but sustained shift"),
    7: ("波动比控制限所假设的小，常见于分层抽样或控制限算错", "less variation than the limits assume, often stratified sampling or wrong limits"),
    8: ("数据可能来自两个不同的分布（混合）", "the data may come from two different distributions (a mixture)"),
}


def _lbls(items: List[Dict[str, Any]], k: int = 6, unit: str = "点") -> str:
    if unit == "子组":
        s = "子组 " + "、".join(str(it["label"]) for it in items[:k])
        return s + (f" 等 {len(items)} 个子组" if len(items) > k else "")
    s = "第 " + "、".join(str(it["label"]) for it in items[:k])
    return s + (f" 等 {len(items)} 个点" if len(items) > k else " 点")


def _lbls_en(items: List[Dict[str, Any]], k: int = 6, unit: str = "点") -> str:
    w = ("subgroups " if len(items) > 1 else "subgroup ") if unit == "子组" else ("points " if len(items) > 1 else "point ")
    s = w + ", ".join(str(it["label"]) for it in items[:k])
    return s + (f" and {len(items) - k} more" if len(items) > k else "")


def _at(label: Any, unit: str) -> tuple:
    """“第 17 点” / “子组 30”（中英文）。"""
    return (f"子组 {label}", f"subgroup {label}") if unit == "子组" else (f"第 {label} 点", f"point {label}")


_DISPERSION_KEYS = {"R", "S", "MR", "GV"}
_ATTR_KEYS = {"P", "NP", "U", "C"}
_RARE_KEYS = {"G", "T"}


def _panel_kind(p: Dict[str, Any]) -> str:
    """位置图 location / 离散度图 dispersion / 计数图 attribute / 稀有事件图 rare：判异规则的含义不同。"""
    key = p.get("key")
    if key in _DISPERSION_KEYS:
        return "dispersion"
    if key in _ATTR_KEYS:
        return "attribute"
    if key in _RARE_KEYS and "变换" not in (p.get("zh") or ""):
        return "rare"
    return "location"


def _side(p: Dict[str, Any], items: List[Dict[str, Any]]) -> Optional[str]:
    """一串报警点多数在中心线的上方（up）还是下方（down）。"""
    up = dn = 0
    cl = p.get("cl") or []
    for it in items:
        c = cl[it["i"]] if it["i"] < len(cl) else None
        v = it.get("value")
        if c is None or v is None:
            continue
        if v > c:
            up += 1
        elif v < c:
            dn += 1
    if up == dn:
        return None
    return "up" if up > dn else "down"


def _meaning(p: Dict[str, Any], t: int, items: List[Dict[str, Any]]) -> tuple:
    """规则 t 在这个面板上的可能含义（按面板类型和偏离方向）。"""
    kind = _panel_kind(p)
    side = _side(p, items)
    if kind == "location":
        if t == 2 and side:
            return ((f"过程均值可能已经{'上移' if side == 'up' else '下移'}"),
                    (f"the process mean has probably shifted {'up' if side == 'up' else 'down'}"))
        return _TEST_MEANING[t]
    if kind == "dispersion":
        mr = p.get("key") == "MR"
        what_z = "相邻点之间的跳动幅度" if mr else ("总体离散度（广义方差）" if p.get("key") == "GV" else "组内波动")
        what_e = "the point-to-point jumps" if mr else ("overall spread (generalized variance)" if p.get("key") == "GV" else "within-subgroup variation")
        big = {"up": ("变大", "increased"), "down": ("变小", "decreased")}
        if t == 1:
            if side == "down":
                return (f"{what_z}异常小（如测量分辨率不够、数据被取整或混入了重复记录）",
                        f"{what_e} unusually small (gauge resolution, rounded data or duplicated records)")
            return (f"{what_z}突然变大（如测量错误、个别异常件、换料或设备不稳）",
                    f"{what_e} suddenly larger (measurement error, an odd part, material change or unstable equipment)")
        if t == 2:
            if side:
                return f"{what_z}可能已经持续{big[side][0]}", f"{what_e} has probably {big[side][1]}"
            return f"{what_z}可能已经变大或变小", f"{what_e} has probably changed"
        if t == 3:
            return f"{what_z}在逐渐变大或变小（如刀具磨损、设备老化）", f"{what_e} is gradually growing or shrinking (tool wear, ageing equipment)"
        if t == 4:
            return ("可能是两台设备或两个来源交替，或过度调整", "two alternating machines or sources, or over-adjustment")
        return (f"{what_z}发生了变化", f"{what_e} has changed")
    if kind == "attribute":
        rate_z, rate_e = ("缺陷率", "defect rate") if p.get("key") in ("U", "C") else ("不合格品率", "nonconforming rate")
        if t == 1:
            if side == "down":
                return (f"{rate_z}突然变低：可能是改进见效，也可能是检验漏检或记录有误",
                        f"the {rate_e} dropped suddenly: an improvement, or missed inspections / recording errors")
            return (f"{rate_z}突然升高（如换料、设备故障、检验标准变化）",
                    f"the {rate_e} rose suddenly (material change, equipment fault, changed inspection criteria)")
        if t == 2:
            if side:
                return (f"{rate_z}可能已经持续{'升高' if side == 'up' else '降低'}",
                        f"the {rate_e} has probably {'risen' if side == 'up' else 'fallen'}")
            return f"{rate_z}可能已经改变", f"the {rate_e} has probably changed"
        if t == 3:
            return f"{rate_z}在逐渐上升或下降", f"the {rate_e} is gradually rising or falling"
        if t == 4:
            return ("可能是两个来源（班次、设备、检验员）交替", "two alternating sources (shifts, machines, inspectors)")
        return f"{rate_z}发生了变化", f"the {rate_e} has changed"
    # 稀有事件图：点是两次事件之间的间隔，高于中心线 = 事件变少（变好），低于中心线 = 事件变频繁（变差）
    if t == 1:
        if side == "down":
            return ("事件来得特别密，过程可能变差", "events came unusually close together; the process may have deteriorated")
        return ("两次事件之间隔得特别久，事件变少（好的变化，值得找出原因并保持）",
                "an unusually long gap between events, i.e. fewer events (a favourable change worth keeping)")
    if t == 2:
        if side == "down":
            return ("事件可能已经变得更频繁（过程变差）", "events have probably become more frequent (the process got worse)")
        if side == "up":
            return ("事件可能已经变少（好的变化）", "events have probably become rarer (a favourable change)")
        return ("事件发生的频率可能已经改变", "the event rate has probably changed")
    return ("事件发生的频率可能已经改变", "the event rate has probably changed")


def _rule_txt(p: Dict[str, Any], t: int) -> tuple:
    for d in p.get("tests_text") or []:
        if d.get("t") == t:
            return d["zh"], d["en"]
    return _TEST_TXT[t]


_ATTR = ("p", "np", "u", "c", "laney_p", "laney_u")
_FEW = 20          # 点数（或子组数）少于这个数时不说“受控”
_INDIV = ("imr", "mr", "zmr")


def _n_valid(p: Dict[str, Any]) -> int:
    return sum(1 for v in p.get("y") or [] if v is not None)


def _rule_need(p: Dict[str, Any], t: int) -> int:
    """规则 t 至少需要几个点才能触发（规则 1 一个点；连串和“n 点中 m 点”类规则需要 n 个点）。"""
    if t == 1:
        return 1
    from ...stats.runrules import RULE_DEFAULTS
    q = dict(RULE_DEFAULTS.get(t, {}))
    q.update((p.get("rule_params") or {}).get(str(t)) or {})
    return int(q.get("n", 1) or 1)


def _unevaluated(panels: List[Dict[str, Any]]) -> List[tuple]:
    """[(面板, 规则号, 需要的点数, 现有点数)]：点数不够、根本无法触发的规则。"""
    out = []
    for p in panels:
        if p.get("custom_rule"):
            continue
        k = _n_valid(p)
        for t in p.get("tests") or []:
            need = _rule_need(p, int(t))
            if k < need:
                out.append((p, int(t), need, k))
    return out


def _indiv_normality(r: Dict[str, Any], panels: List[Dict[str, Any]]):
    """单值图：用 Anderson-Darling 检验单值数据是否近似正态；返回 (p, n) 或 None。"""
    if r.get("chart") not in ("imr", "zmr") or r.get("transform"):
        return None
    p0 = next((p for p in panels if p.get("key") in ("I", "Z")), None)
    if p0 is None:
        return None
    y = [v for v in p0.get("y") or [] if v is not None]
    if len(y) < 8:
        return None
    from ...stats import StatsError
    from ...stats.normality import anderson_darling
    try:
        ad = anderson_darling(y)
    except (StatsError, ValueError, FloatingPointError):
        return None
    return ad["p"], len(y)
_RARE = ("g", "t")


def control_chart(r: Dict[str, Any]) -> Dict[str, Any]:
    chart = r.get("chart")
    if chart == "run":
        return _run_chart(r)
    if chart == "pareto":
        return _pareto(r)
    b = _B()
    panels = r.get("panels") or []
    est = r.get("estimates") or {}
    m = est.get("phase1")
    excluded = set(r.get("excluded_points") or [])
    given = r.get("params_given")
    if given is None:   # 旧结果没有这个字段：按估计值里的标记判断
        any_k = est.get("mean_known") or est.get("sigma_known") or est.get("p_known") or est.get("theta0_known")
        given = "all" if any_k and not m else ("partial" if any_k else "none")
    # 已剔除的点仍画在图上、仍按规则计算，但它们是“已处理的历史异常”，不计入当前异常（S9）
    act = {id(p): [f for f in p["flagged"] if (f["i"] + 1) not in excluded] for p in panels}
    ex_flag = {id(p): [f for f in p["flagged"] if (f["i"] + 1) in excluded] for p in panels}
    any1 = any(any(1 in f["tests"] for f in act[id(p)]) for p in panels)
    anyf = any(act[id(p)] for p in panels)
    first = [(p, act[id(p)][0]) for p in panels if act[id(p)]]
    unit = "子组" if (r.get("axis") or {}).get("unit") == "子组" else "点"
    unit_en = "subgroups" if unit == "子组" else "points"
    npts = _n_valid(panels[0]) if panels else 0
    unev = _unevaluated(panels)
    disp_only = bool(panels) and all(_panel_kind(p) == "dispersion" for p in panels)
    if not anyf and npts < _FEW:
        b.headline(f"当前 {npts} 个{unit}没有触发所选判异规则；点数太少，不能据此认定受控。",
                   f"None of the current {npts} {unit_en} triggered the selected rules, but that is too few to conclude the process is in control.", "info")
    elif not anyf:
        miss = "（有的规则点数不够，未评估）" if unev else ""
        miss_en = " (some rules could not be evaluated with this many points)" if unev else ""
        if disp_only:
            b.headline(f"离散度没有失控信号：{npts} 个{unit}都没有触发所选判异规则{miss}；这张图只看离散度，过程位置（均值）请另看均值图。",
                       f"No out-of-control signal in the spread: none of the {npts} {unit_en} triggered the selected rules{miss_en}; this chart shows spread only, so check the location (mean) on a mean chart.", "good")
        else:
            b.headline(f"没有发现失控信号：{npts} 个{unit}都没有触发所选判异规则{miss}。这只说明没有发现失控的证据，不能证明过程受控。",
                       f"No out-of-control signal: none of the {npts} {unit_en} triggered the selected rules{miss_en}. This means no evidence of special causes was found; it does not prove the process is in control.", "good")
    else:
        p0, it = min(first, key=lambda t: t[1]["i"])
        az, ae = _at(it["label"], unit)
        if chart == "cusum":
            segs = _segments_of([f["i"] for p in panels for f in act[id(p)]])
            k = sum(1 for p in panels for f in act[id(p)])
            b.headline(f"过程失控：CUSUM 在{az}首次报警（超过决策区间 H），之后共有 {len(segs)} 段连续高于 H 的区间（合计 {k} 个{unit}；"
                       "报警后累积和不会自动归零，所以一段里每个点都在 H 以上）。",
                       f"Out of control: the CUSUM first signals at {ae} (beyond the decision interval H); there are {len(segs)} stretch(es) above H "
                       f"({k} {unit_en} in total; the sums do not reset after an alarm, so every point in a stretch stays above H).", "bad")
        elif any1:
            k = sum(1 for p in panels for f in act[id(p)] if 1 in f["tests"])
            b.headline(f"过程失控：共有 {k} 处超出控制限，最早的信号在{az}（{p0['zh']}图）。",
                       f"Out of control: {k} {unit_en if unit == '子组' else 'point(s)'} beyond the control limits; the first signal is at {ae} ({p0['en']} chart).", "bad")
        else:
            b.headline(f"没有{unit}超出控制限，但有非随机模式，最早在{az}（{p0['zh']}图）。",
                       f"No {unit_en[:-1] if unit == '子组' else 'point'} is beyond the limits, but there are non-random patterns, first at {ae} ({p0['en']} chart).", "warn")
    # 判断依据：每个面板实际套用的规则
    rules = r.get("rules_set")
    for p in panels:
        tt = p.get("tests") or []
        if not tt:
            continue
        if p.get("custom_rule"):
            zh, en = _rule_txt(p, 1)
            b.check(None, f"{p['zh']}图的报警规则：{zh}", f"{p['en']} chart alarm rule: {en}")
            continue
        names_zh = "；".join(f"{t}. {_rule_txt(p, t)[0]}" for t in tt)
        names_en = "; ".join(f"{t}. {_rule_txt(p, t)[1]}" for t in tt)
        note_zh = note_en = ""
        if p["key"] in ("R", "S", "MR") or chart in _ATTR:
            note_zh, note_en = "（极差、标准差、移动极差和计数型图只做规则 1–4 中所选的几条）", " (range, SD, moving-range and attribute charts use only the selected rules among 1–4)"
        if p.get("tests_note"):
            note_zh, note_en = "（" + p["tests_note"][0] + "）", " (" + p["tests_note"][1] + ")"
        b.check(None, f"{p['zh']}图套用的判异规则：{names_zh}{note_zh}", f"{p['en']} chart rules applied: {names_en}{note_en}")
    if est.get("sigma") is not None and chart == "mr":
        mrp = next((p for p in panels if p.get("key") == "MR"), None)
        mrbar = est.get("mrbar") if est.get("mrbar") is not None else (mrp["cl"][-1] if mrp and mrp.get("cl") else None)
        b.check(None, f"中心线 MR̄ = {_f(mrbar, 4)}（σ = MR̄ / 1.128 = {_f(est.get('sigma'), 4)}；过程均值 {_f(est.get('mean'), 4)} 不画在这张图上）",
                f"Centre line MR̄ = {_f(mrbar, 4)} (σ = MR̄ / 1.128 = {_f(est.get('sigma'), 4)}; the process mean {_f(est.get('mean'), 4)} is not on this chart)")
    elif est.get("sigma") is not None and chart == "cusum":
        sub_ = unit == "子组"
        b.check(None, f"目标值 μ₀ = {_f(est.get('mean'), 4)}，σ = {_f(est.get('sigma'), 4)}（{est.get('sigma_method')}）"
                      + ("，累积和按子组均值的标准差 σ/√n 标准化" if sub_ else "") + "；C⁺ / −C⁻ 图的中心线为 0",
                f"Target μ₀ = {_f(est.get('mean'), 4)}, σ = {_f(est.get('sigma'), 4)} ({est.get('sigma_method_en')})"
                + ("; the sums are standardized by σ/√n, the SD of a subgroup mean" if sub_ else "") + "; the C⁺ / −C⁻ chart's centre line is 0")
    elif est.get("sigma") is not None and chart in ("imr_r", "imr_s"):
        b.check(None, f"子组均值图：中心线 {fmt_res(est.get('mean'), (est.get('sigma') or 0) / 1000, 4)}，$\\sigma_{{\\bar{{x}}}}$ = {_f(est.get('sigma'), 4)}（{est.get('sigma_method')}）",
                f"Subgroup-mean chart: centre {_f(est.get('mean'), 4)}, $\\sigma_{{\\bar{{x}}}}$ = {_f(est.get('sigma'), 4)} ({est.get('sigma_method_en')})")
    elif est.get("sigma") is not None and chart not in _ATTR:
        cl_txt = fmt_res(est.get('mean'), (est.get('sigma') or 0) / 1000, 4)   # 中心线按 σ 的尺度写位数（大偏移小波动不丢信息）
        b.check(None, f"中心线 {cl_txt}，σ = {_f(est.get('sigma'), 4)}（{est.get('sigma_method')}）",
                f"Centre {cl_txt}, σ = {_f(est.get('sigma'), 4)} ({est.get('sigma_method_en')})")
    elif est.get("np_center") is not None:
        b.check(None, f"{est.get('center_label')} = {_f(est.get('center'), 4)}；NP 图中心线 n·p̄ = {_f(est.get('np_center'), 4)}",
                f"{est.get('center_label_en') or 'p̄'} = {_f(est.get('center'), 4)}; NP chart centre line n·p̄ = {_f(est.get('np_center'), 4)}")
    elif est.get("center") is not None:
        b.check(None, f"中心线 {est.get('center_label')} = {_f(est.get('center'), 4)}",
                f"Centre line {est.get('center_label')} = {_f(est.get('center'), 4)}")
    for z, e in zip(est.get("notes") or [], est.get("notes_en") or []):     # 各图自带的口径说明（如 G 图的计数口径）
        b.add("findings", z, e)
    n_all = _n_valid(panels[0]) if panels else 0
    for p in panels:
        nc = p.get("not_computable") or []
        nval = sum(1 for v, x in zip(p.get("y") or [], p.get("x") or []) if v is not None and str(x) not in nc) if nc else _n_valid(p)
        scope_z = f"（可评估的 {nval} 个{unit}；{'、'.join(nc[:6])} 号{unit}算不出该统计量，未参与判异）" if nc else ""
        scope_e = f" ({nval} evaluable {unit_en}; the statistic cannot be computed for {', '.join(nc[:6])}, so not evaluated)" if nc else ""
        na = len(act[id(p)])
        if na and chart == "cusum":
            ns_ = len(_segments_of([f["i"] for f in act[id(p)]]))
            b.check(False, f"{p['zh']}图：{na} 个{unit}高于决策区间 H（分 {ns_} 段）{scope_z}",
                    f"{p['en']} chart: {na} {unit_en} above the decision interval H ({ns_} stretch(es)){scope_e}")
        elif na:
            b.check(False, f"{p['zh']}图：{na} 个{unit}触发规则{scope_z}",
                    f"{p['en']} chart: {na} {unit_en if unit == '子组' else 'point(s)'} flagged{scope_e}")
        else:
            b.check(True, f"{p['zh']}图：没有异常{scope_z}", f"{p['en']} chart: no signals{scope_e}")
    for p, t, need, k in unev:
        zh, en = _rule_txt(p, t)
        b.check(None, f"{p['zh']}图 规则 {t}（{zh}）：未评估（需要至少 {need} 个{unit}，现有 {k} 个）",
                f"{p['en']} chart rule {t} ({en}): not evaluated (needs at least {need} {unit_en}, only {k})")
    if not anyf and npts < _FEW:
        b.add("cautions", f"只有 {npts} 个{unit}：控制限本身误差很大，连串类规则也需要足够多的点才可能触发；没有信号不等于过程受控，通常要 {_FEW} 个以上{unit}才能下结论。",
              f"Only {npts} {unit_en}: the limits themselves are very uncertain and run rules need enough points to trigger at all; no signal does not mean in control. At least {_FEW} {unit_en} are usually needed.")
    nt = _indiv_normality(r, panels)
    if nt and nt[0] < ALPHA_DEFAULT:
        b.check(False, f"单值数据的正态性（Anderson-Darling）{_pe(nt[0])}，n = {nt[1]}：不像正态分布",
                f"Normality of the individual values (Anderson-Darling) {_pe(nt[0])}, n = {nt[1]}: not normal")
        b.add("cautions", "单值数据明显不服从正态（也可能是过程有偏移造成的）。单值图的 ±3σ 控制限按正态计算，这时每个点的误报率不再是约 1/370，"
                          "偏态时一侧会误报偏多，报出的失控点里可能有不少是分布形状造成的。建议先做 Box-Cox 或 Johnson 变换再画，或改用非参数控制图。",
              "The individual values are clearly not normal (a shifting process can also cause this). Individuals-chart ±3σ limits assume normality, so the per-point false-alarm rate "
              "is no longer about 1/370; with skew one side gives extra false alarms and some flagged points may reflect the distribution's shape. Transform the data (Box-Cox or Johnson) first, or use a nonparametric chart.")
    # 主要发现
    for p in panels:
        for t in sorted({t for f in act[id(p)] for t in f["tests"]}):
            items = [f for f in act[id(p)] if t in f["tests"]]
            zh, en = _rule_txt(p, t)
            if p.get("custom_rule") and chart == "cusum":
                segs = _segments_of([f["i"] for f in items])
                lab_ = p.get("x") or []
                sz = "；".join(f"{lab_[a] if a < len(lab_) else a + 1}–{lab_[c] if c < len(lab_) else c + 1}" if c > a
                               else f"{lab_[a] if a < len(lab_) else a + 1}" for a, c in segs[:6])
                b.add("findings", f"{p['zh']}图（{zh}）：{len(segs)} 段连续高于 H（{'子组' if unit == '子组' else '第'} {sz}{'' if unit == '子组' else ' 点'}"
                                  f"{' 等' if len(segs) > 6 else ''}）。",
                      f"{p['en']} chart ({en}): {len(segs)} stretch(es) above H ({unit_en} {sz.replace('；', '; ')}{' …' if len(segs) > 6 else ''}).")
                continue
            if p.get("custom_rule"):
                b.add("findings", f"{p['zh']}图（{zh}）：{_lbls(items, unit=unit)}。", f"{p['en']} chart ({en}): {_lbls_en(items, unit=unit)}.")
                continue
            mz, me = _meaning(p, t, items)
            b.add("findings", f"{p['zh']}图 规则 {t}（{zh}）：{_lbls(items, unit=unit)}。可能的含义：{mz}。",
                  f"{p['en']} chart, rule {t} ({en}): {_lbls_en(items, unit=unit)}. Possible meaning: {me}.")
    for p in panels:
        exf = ex_flag[id(p)]
        if exf:
            b.add("findings", f"{p['zh']}图：已剔除的{_lbls(exf, unit=unit)}仍触发规则——它们作为已处理的历史异常画在图上（空心），"
                              "不计入异常数，也不参与估计控制限。",
                  f"{p['en']} chart: excluded {_lbls_en(exf, unit=unit)} still trigger rules; they stay on the chart (hollow) as handled "
                  "historical signals, are not counted as current signals and do not enter the limits.")
    if m:
        for p in panels:
            a = sum(1 for f in act[id(p)] if f["i"] < m)
            c = len(act[id(p)]) - a
            if act[id(p)]:
                xz, xz2, xe, xe2 = ("（剔除的除外）", "未剔除的", " except excluded ones", " retained") if excluded else ("", "", "", "")
                what_z, what_e = ("目标中位数 θ₀", "the target median θ₀") if chart in ("np_sign", "np_wilcoxon") else ("控制限", "limits")
                b.add("findings", f"{p['zh']}图：用前 {m} 个{unit}{xz}估计{what_z}（第一阶段），第一阶段{xz2}有 {a} 个{unit}报警；"
                                  f"之后的第二阶段（监控）有 {c} 个{unit}报警。",
                      f"{p['en']} chart: {what_e} estimated from the first {m} {unit_en}{xe} (phase I), with {a}{xe2} "
                      f"{unit_en} flagged; {c} flagged in phase II (monitoring).")
    if excluded:
        nb = est.get("n_base")
        b.add("findings", f"估计控制限用的是{'前 ' + str(m) + ' 个' if m else '全部'}{unit}中未剔除的 {nb if nb is not None else '其余'} 个；"
                          f"判异对图上所有{unit}都做，但只统计未剔除的。",
              f"The limits come from the {nb if nb is not None else 'remaining'} non-excluded {unit_en} among "
              f"{'the first ' + str(m) if m else 'all'}; rules are evaluated on every plotted point but only non-excluded ones are counted.")
    # 三图 / 均值-离散度图：按具体子图写结论（S4）
    if chart in ("xbar_r", "xbar_s", "imr_r", "imr_s"):
        for p in panels:
            if not act[id(p)]:
                continue
            if p["key"] == "MR" and chart in ("imr_r", "imr_s"):
                b.add("findings", "子组均值的移动极差图有信号：相邻子组均值之间出现了异常跳变，说明组间（子组与子组之间）的波动不稳定；"
                                  "这不是组内波动的问题，组内波动看极差 / 标准差图。",
                      "The moving range of subgroup means shows signals: unusual jumps between consecutive subgroup means, i.e. "
                      "between-subgroup variation is unstable. This is not about within-subgroup spread, which the R/S chart shows.")
            elif p["key"] in ("R", "S") and chart in ("xbar_r", "xbar_s"):
                nm = "极差" if p["key"] == "R" else "标准差"
                b.add("findings", f"组内{nm}图有信号：组内波动本身不稳定。组内波动不稳定时，均值图的控制限（由组内波动估计）也不可靠，"
                                  "应先找组内离散度变化的原因。",
                      f"The within-subgroup {'range' if p['key'] == 'R' else 'SD'} chart shows signals: within-subgroup variation is "
                      "unstable. The mean chart's limits are based on it, so they are unreliable too; investigate the spread first.")
            elif p["key"] in ("R", "S"):
                nm = "极差" if p["key"] == "R" else "标准差"
                b.add("findings", f"组内{nm}图有信号：组内波动本身不稳定，应先找组内离散度变化的原因。"
                                  "（这张三图里子组均值图的控制限来自子组均值的移动极差，不直接依赖组内波动，但组内 σ 的估计不可靠。）",
                      f"The within-subgroup {'range' if p['key'] == 'R' else 'SD'} chart shows signals: within-subgroup variation is "
                      "unstable; investigate the spread first. (In this three-way chart the subgroup-mean limits come from the moving "
                      "range of means, so they do not depend directly on within variation, but the within σ estimate is unreliable.)")
    _cc_extra(b, r, panels, est)
    # 第一阶段：剔除、迭代、分阶段
    if excluded:
        pts = sorted(excluded)
        shown = "、".join(str(v) for v in pts[:12]) + (" 等" if len(pts) > 12 else "")
        b.add("findings", f"剔除了 {len(pts)} 个{unit}（第 {shown} 个）：它们仍画在图上（空心标记），但不参与估计控制限。",
              f"{len(pts)} {unit_en} were excluded (no. {', '.join(str(v) for v in pts[:12])}{' …' if len(pts) > 12 else ''}): still plotted (hollow markers) but not used to estimate the limits.")
    rounds = r.get("rounds") or []
    if len(rounds) > 1:
        n_new = sum(len(x.get("excluded_new", [])) for x in rounds[1:])
        last = rounds[-1]
        b.add("findings", f"自动迭代剔除做了 {len(rounds) - 1} 轮，共剔除 {n_new} 个失控{unit}；"
                          + ("最后一轮之后第一阶段已没有新的失控点。" if anyf is False or not _phase1_signals(panels, m, excluded) else "达到轮数上限时仍有失控点。"),
              f"Iterative exclusion ran {len(rounds) - 1} round(s), removing {n_new} out-of-control {unit_en}; "
              + ("no new phase I signals remain." if anyf is False or not _phase1_signals(panels, m, excluded) else "signals remained when the round limit was reached."))
        if last.get("error"):
            b.add("cautions", f"迭代在第 {last['round']} 轮停止：{last['error']}", f"Iteration stopped at round {last['round']}: {last['error']}")
        b.add("cautions", "只在找到并消除了原因的点上剔除才合理；不问原因地反复剔除会让控制限越来越窄、误报变多（Montgomery 第 6.2 节）。",
              "Exclude points only when their cause has been found and removed; dropping points blindly narrows the limits and raises false alarms (Montgomery §6.2).")
    stg = r.get("stages") or []
    if stg:
        names = "、".join(s["name"] for s in stg[:8])
        b.add("findings", f"分 {len(stg)} 个阶段（{names}{' 等' if len(stg) > 8 else ''}）各自估计控制限，图上的台阶就是阶段之间控制限的变化。",
              f"{len(stg)} stages ({', '.join(s['name'] for s in stg[:8])}{' …' if len(stg) > 8 else ''}) each have their own limits; the steps in the limits mark the stage changes.")
        mus = [s["estimates"].get("mean", s["estimates"].get("center")) for s in stg]
        if all(v is not None for v in mus) and len(mus) >= 2:
            b.add("findings", "各阶段的中心线：" + "；".join(f"{s['name']} {_f(v, 4)}" for s, v in zip(stg, mus)) + "。",
                  "Centre line by stage: " + "; ".join(f"{s['name']} {_f(v, 4)}" for s, v in zip(stg, mus)) + ".")
    sg = r.get("subgroups") or {}
    if sg.get("dropped"):
        d = sg["dropped"]
        b.add("cautions", f"有 {len(d)} 个子组只有 1 个有效值，没有画进图里（子组 {', '.join(x['label'] for x in d[:6])}）。"
                          "如果想保留，可以把“不完整的子组”改成“保留（子组大小可变）”。",
              f"{len(d)} subgroup(s) had a single valid value and were left out (subgroup {', '.join(x['label'] for x in d[:6])}). "
              "To keep them, set 'incomplete subgroups' to 'keep (variable size)'.")
    lp = sg.get("last_partial")
    if lp and lp.get("kept") and lp["n"] < lp["size"]:
        if lp["n"] == 1:
            spread = [p for p in panels if p["key"] in ("R", "S")]
            sz, se_ = (("极差" if spread[0]["key"] == "R" else "标准差"), ("range" if spread[0]["key"] == "R" else "SD")) if spread else ("", "")
            b.add("cautions", f"最后一个子组（第 {lp['label']} 组）只有 1 个值：均值图按 n = 1 画（控制限更宽，σ 仍由第一阶段子组估计）；"
                              + (f"单个值算不出{sz}，{sz}图在这一组留空，不参与判异，“没有异常”只针对能计算的子组。" if spread else ""),
                  f"The last subgroup (no. {lp['label']}) has a single value: the mean chart plots it with n = 1 (wider limits, σ still from the phase I subgroups)"
                  + (f"; a {se_} cannot be computed from one value, so the {se_} chart has a gap there and that subgroup is not evaluated." if spread else "."))
        else:
            b.add("cautions", f"最后一个子组只有 {lp['n']} 个值（不足 {lp['size']} 个），按较小的子组大小画（控制限更宽）。"
                              "“不完整的子组：丢弃”只丢弃只有 1 个值的子组；有 2 个及以上值的子组仍能估计组内波动，所以保留。",
                  f"The last subgroup has only {lp['n']} values (fewer than {lp['size']}), so it is plotted with its own wider limits. "
                  "'Incomplete subgroups: drop' only drops subgroups with a single value; a subgroup with 2 or more values still gives within-subgroup variation, so it is kept.")
    tr = r.get("transform")
    if tr:
        if tr.get("kind") == "boxcox":
            b.add("findings", f"画图前做了 Box-Cox 变换（λ = {_f(tr['lambda_used'], 3)}，极大似然估计 {_f(tr['lambda_mle'], 3)}），控制限和规则都在变换后的尺度上。",
                  f"Data were Box-Cox transformed first (λ = {_f(tr['lambda_used'], 3)}, MLE {_f(tr['lambda_mle'], 3)}); limits and rules are on the transformed scale.")
        else:
            fam = tr.get("family", "")
            pa = tr.get("p_after")
            pz = f"，变换后 Anderson-Darling 正态性检验 p = {_f(pa, 3)}" if pa is not None else ""
            pe = f"; Anderson-Darling p = {_f(pa, 3)} after transforming" if pa is not None else ""
            b.add("findings", f"画图前做了 Johnson {fam} 变换{pz}，控制限和规则都在变换后的尺度上。",
                  f"Data were Johnson {fam} transformed first{pe}; limits and rules are on the transformed scale.")
            if tr.get("ok") is False:
                b.add("cautions", "Johnson 变换后的数据仍不够接近正态（p 值低于 0.10），控制限的误报率可能与名义值不同；可考虑非参数控制图。",
                      "Even after the Johnson transform the data are not close to normal (p below 0.10), so the false-alarm rate may differ from nominal; consider a nonparametric chart.")
    # 注意事项
    lag = est.get("lag1")
    if lag is not None and abs(lag) >= 0.3:
        nsub = est.get("n_subgroups")
        lz = f"子组均值的一阶自相关 {_f(lag, 2)}（{nsub} 个子组）" if unit == "子组" and nsub else f"一阶自相关 {_f(lag, 2)}"
        le = f"lag-1 autocorrelation of the subgroup means {_f(lag, 2)}, {nsub} subgroups" if unit == "子组" and nsub else f"lag-1 autocorrelation {_f(lag, 2)}"
        b.add("cautions", f"数据有明显自相关（{lz}）。控制图假设各点独立，正自相关会使误报增多、负自相关会漏报。建议到“预测”页用 ARIMA 模型拟合，再看它的残差控制图（基于模型的残差图）。",
              f"The data are clearly autocorrelated ({le}). Control charts assume independent points: positive autocorrelation causes extra false alarms, negative causes missed signals. Fit an ARIMA model on the Forecast page and use its residual control chart.")
    if anyf and not m and not excluded and given != "all" and not est.get("sigma_known") and not est.get("p_known") and not stg:
        b.add("cautions", "控制限是用含异常点的全部数据估计的。找到并消除原因后，剔除这些点（点图上的点或用“剔除失控点后重算”）重新计算，控制限会更准。",
              "The limits were estimated from all data, including the flagged points. After finding the causes, exclude those points (click them on the chart or use 'exclude signals and recompute') and recompute.")
    npts = est.get("n_subgroups") or est.get("n_points") or 0
    base_n = est.get("n_base") or m or npts
    p1_tip = "可以用“单条路径与 ARL”页（参数选“估计参数”）里的“第一阶段样本量建议”估算需要多少。"
    p1_tip_en = "Use 'Phase I sample-size advice' on the Single path & ARL page (with parameters set to 'estimated') to see how many you need."
    indiv = chart in _INDIV or (chart in ("ewma", "cusum", "ma") and unit == "点")
    known = given == "all" or est.get("sigma_known") or est.get("mean_known") or est.get("p_known")
    if chart in ("xbar_r", "xbar_s", "imr_r", "imr_s", "t2", "gv") and base_n < 25 and given != "all":
        b.add("cautions", f"只用 {base_n} 个子组估计控制限，少于常用的 25 个，控制限误差较大，实际误报率可能和名义值差很多。" + p1_tip,
              f"Only {base_n} subgroups were used to estimate the limits, fewer than the usual 25, so the limits are imprecise and the actual false-alarm rate may differ a lot from nominal. " + p1_tip_en)
    elif indiv and base_n < 100 and not known:
        b.add("cautions", f"只用 {base_n} 个点估计控制限。单值数据估计的 σ 误差大，要让实际误报率接近名义值通常需要上百个点；点数少时，不同的第一阶段样本给出的误报率差别很大。" + p1_tip,
              f"Only {base_n} points were used to estimate the limits. σ estimated from individual values is noisy, and keeping the actual false-alarm rate near nominal usually takes 100 or more points; with fewer, different Phase I samples give very different false-alarm rates. " + p1_tip_en)
    elif chart in ("np_sign", "np_wilcoxon") and base_n < 25 and not known:
        b.add("cautions", f"只用 {base_n} 个子组估计目标中位数 θ₀，少于常用的 25 个，θ₀ 的误差会让第二阶段误报偏多。",
              f"Only {base_n} subgroups were used to estimate the target median θ₀, fewer than the usual 25; its error inflates phase II false alarms.")
    elif not indiv and chart not in ("xbar_r", "xbar_s", "imr_r", "imr_s", "t2", "gv") and base_n < 25 and not known:
        b.add("cautions", f"只用 {base_n} 个{unit}估计控制限，少于常用的 25 个，控制限误差较大。",
              f"Only {base_n} {unit_en} were used to estimate the limits, fewer than the usual 25, so the limits are imprecise.")
    a0 = r.get("arl0")
    if a0 and a0.get("arl"):
        how = ("解析值" if a0.get("method") == "exact" else "马尔可夫链精确值（Champ & Woodall 1987）" if a0.get("method") == "markov"
               else f"模拟估计，标准误 {_f(a0.get('se'), 2)}")
        how_en = ("exact" if a0.get("method") == "exact" else "exact Markov-chain value (Champ & Woodall 1987)" if a0.get("method") == "markov"
                  else f"simulated, SE {_f(a0.get('se'), 2)}")
        ts = "、".join(str(t) for t in a0.get("tests", []))
        b.add("cautions", f"规则越多，误报越多：{_ARL_PANEL.get(a0.get('panel'), ('位置', 'location'))[0]}图用规则 {ts} 时，在控时平均约每 {_f(a0['arl'], 1)} 个{unit}误报一次（{how}；正态、参数已知、各{unit}独立）。",
              f"More rules mean more false alarms: with rules {', '.join(str(t) for t in a0.get('tests', []))} on the {_ARL_PANEL.get(a0.get('panel'), ('位置', 'location'))[1]} chart, a false alarm occurs about every {_f(a0['arl'], 1)} {unit_en} when in control ({how_en}; normal data, known parameters, independent {unit_en}).")
        if len(a0.get("tests", [])) >= 6:
            b.add("cautions", "规则开得多适合第一阶段找问题；长期监控建议少用几条。",
                  "Many rules suit phase I studies; use fewer rules for routine monitoring.")
    elif rules == "nelson" and chart in _ATTR:
        b.add("cautions", "计数型图只做规则 1–4，Nelson 预设在这里等于规则 1–4。",
              "Attribute charts use only rules 1–4, so the Nelson preset means rules 1–4 here.")
    disp_ratio = est.get("dispersion")
    if disp_ratio is not None:
        if disp_ratio > 1.5:
            b.add("cautions", f"批与批之间的波动比二项/泊松分布预期的大（离散比 $\\sigma_z$ ≈ {_f(disp_ratio, 2)}），普通 P/U 图会误报很多，建议改用 Laney P′/U′ 图。",
                  f"Batch-to-batch variation exceeds what the binomial/Poisson model expects (dispersion $\\sigma_z$ ≈ {_f(disp_ratio, 2)}), so a plain P/U chart will raise many false alarms; consider a Laney P′/U′ chart.")
        elif disp_ratio < 0.67:
            b.add("cautions", f"波动比二项/泊松分布预期的小（离散比 $\\sigma_z$ ≈ {_f(disp_ratio, 2)}），控制限偏宽，可能漏报；也可改用 Laney 图。",
                  f"Variation is smaller than the binomial/Poisson model expects (dispersion $\\sigma_z$ ≈ {_f(disp_ratio, 2)}), so the limits are too wide; a Laney chart may fit better.")
    if est.get("sigma_z") is not None:
        b.add("findings", f"Laney 调整系数 $\\sigma_z$ = {_f(est['sigma_z'], 3)}：控制限按它放宽（>1）或收窄（<1）。$\\sigma_z$ 接近 1 时普通 P/U 图就够了。",
              f"Laney adjustment $\\sigma_z$ = {_f(est['sigma_z'], 3)}: the limits are widened (>1) or narrowed (<1) by this factor. If $\\sigma_z$ is close to 1, a plain P/U chart is enough.")
    if chart in ("p", "np", "laney_p") and est.get("center") is not None:
        nmin = (est.get("size_range") or [None])[0]
        if nmin and est["center"] * nmin < 5:
            b.add("cautions", f"n·p̄ 小于 5（约 {_f(est['center'] * nmin, 2)}），正态近似不太准，下限常被截为 0，对改善（不合格率下降）不敏感。",
                  f"n·p̄ is below 5 (about {_f(est['center'] * nmin, 2)}), so the normal approximation is rough and the lower limit is often 0, making improvements hard to detect.")
    if chart in ("c", "u", "laney_u") and est.get("center") is not None:
        nmin = (est.get("size_range") or [1])[0] or 1
        if est["center"] * nmin < 5:
            b.add("cautions", "平均缺陷数小于 5，泊松分布偏态明显，3σ 控制限的误报率与名义值差别较大；缺陷很少时可以改用 G 图或 T 图。",
                  "The average count is below 5, so the Poisson distribution is skewed and the 3σ limits' false-alarm rate differs from nominal; for rare defects consider a G or T chart.")
    if given == "all":
        ign = r.get("phase1_ignored") or est.get("phase1_ignored")
        b.add("cautions", "控制限用的是你给定的历史或标准参数（没有从这批数据估计任何量），所以没有第一阶段，整张图都是第二阶段（监控）"
                          + (f"；“用前 {ign} 个估计控制限”的设置没有用到" if ign else "") + "。请确认这些参数来自稳定时期。",
              "The limits use the historical or standard parameters you entered (nothing is estimated from these data), so there is no phase I and the whole chart is phase II monitoring"
              + (f"; the 'first {ign} estimate the limits' setting was not used" if ign else "") + ". Make sure the parameters come from a stable period.")
    elif given == "partial":
        src_z = f"前 {m} 个{unit}" if m else f"全部{unit}"
        src_e = f"the first {m} {unit_en}" if m else f"all {unit_en}"
        b.add("cautions", f"部分参数用了你给定的值，其余参数仍从{src_z}（剔除的除外）估计；请确认给定值来自稳定时期。",
              f"Some parameters use the values you entered; the rest are still estimated from {src_e} (except excluded ones). Make sure the given values come from a stable period.")
    # 下一步
    if anyf:
        b.add("next", "在生产记录里查异常点前后发生了什么（换班、换料、调机），把原因记下来；可以点图上的点加标注。",
              "Check production records around the flagged points (shift change, new material, adjustments) and note the causes; click a point to annotate it.")
        if given != "all" and _phase1_signals(panels, m, excluded):
            b.add("next", "第一阶段里未剔除的异常点找到原因后再剔除并重新估计控制限（“剔除失控点后重算”），直到第一阶段数据受控，再用这组控制限做第二阶段监控；已剔除的点不用再处理。",
                  "Once the causes of the retained phase I signals are found, exclude them and re-estimate the limits ('exclude signals and recompute') until phase I is in control, then use those limits for phase II monitoring; already-excluded points need no further action.")
        else:
            b.add("next", "信号出现在监控阶段（控制限不是由这些点估计的）：按失控处理找原因、采取措施；不要为了让图“受控”而剔除这些点去重算控制限。",
                  "The signals are in the monitoring phase (the limits were not estimated from these points): treat them as out-of-control and act on the causes; do not exclude them just to make the chart look in control.")
    elif npts < _FEW:
        b.add("next", f"继续收集数据，至少 {_FEW}–25 个{unit}后再判断是否受控；在那之前不建议用这组控制限做长期监控或能力分析。",
              f"Keep collecting data and judge control once you have at least {_FEW}–25 {unit_en}; until then do not use these limits for long-term monitoring or capability analysis.")
    else:
        if chart in ("imr", "xbar_r", "xbar_s", "imr_r", "imr_s"):
            b.add("next", "没有发现失控信号时，可以到“统计分析”页做过程能力分析，看是否满足规格。",
                  "With no out-of-control signal, you can run a capability analysis on the Analysis page against the specs.")
        if chart in ("imr", "xbar_r", "xbar_s", "zmr"):
            b.add("next", "Shewhart 图对小于 1.5σ 的偏移反应慢；如果关心小偏移，可以在本页改画 EWMA 或 CUSUM 图，或在“单条路径与 ARL”页比较它们的检测速度。",
                  "Shewhart charts react slowly to shifts below about 1.5σ; to catch small shifts, draw an EWMA or CUSUM chart on this page, or compare them on the Single path & ARL page.")
    return b.out()


def _segments_of(idx: List[int]) -> List[tuple]:
    """连续的下标段 [(起, 止)]。"""
    out: List[tuple] = []
    for i in sorted(set(idx)):
        if out and i == out[-1][1] + 1:
            out[-1] = (out[-1][0], i)
        else:
            out.append((i, i))
    return out


_ARL_PANEL = {"I": ("单值", "individuals"), "Xbar": ("均值", "mean"), "Z": ("标准化值", "standardized")}


def _phase1_signals(panels, m, excluded) -> bool:
    for p in panels:
        for f in p["flagged"]:
            if (not m or f["i"] < m) and (f["i"] + 1) not in excluded:
                return True
    return False


def _cc_extra(b: "_B", r: Dict[str, Any], panels: List[Dict[str, Any]], est: Dict[str, Any]) -> None:
    """各种新图特有的解读。"""
    chart = r.get("chart")
    if chart == "ewma":
        b.add("findings", f"EWMA 参数 λ = {_f(est.get('lam'), 3)}、L = {_f(est.get('L'), 3)}：在控 ARL₀ ≈ {_f(est.get('arl0'), 1)}（{est.get('arl0_method')}）。λ 越小越能发现小偏移，但对大偏移反应变慢。",
              f"EWMA with λ = {_f(est.get('lam'), 3)}, L = {_f(est.get('L'), 3)}: in-control ARL₀ ≈ {_f(est.get('arl0'), 1)} (Brook & Evans Markov chain, steady-state limits). Smaller λ catches smaller shifts but reacts more slowly to large ones.")
        b.add("cautions", "EWMA 的相邻点高度相关，只用“超出控制限”判异，不套用连串类规则。",
              "Successive EWMA values are strongly correlated, so only 'beyond the limits' is used, not run rules.")
    if chart == "cusum":
        sub_ = (r.get("axis") or {}).get("unit") == "子组"
        uz, ue = ("以子组均值的标准差 $\\sigma_{\\bar{x}}$ = σ/√n 为单位", "in units of $\\sigma_{\\bar{x}}$ = σ/√n, the SD of a subgroup mean") if sub_ else ("以 σ 为单位", "in units of σ")
        if est.get("units") == "data" and est.get("K") is not None:
            dz = f"；折算到数据单位 K = {_f(est.get('K'), 4)}、H = {_f(est.get('H'), 4)}"
            de = f"; in data units K = {_f(est.get('K'), 4)}, H = {_f(est.get('H'), 4)}"
        else:
            dz = "；子组大小不同，图上画的是标准化的累积和" if sub_ else ""
            de = "; subgroup sizes differ, so the chart shows standardized sums" if sub_ else ""
        fz = '，FIR 起点 ' + _f(est.get('fir'), 2) + 'h' if est.get('fir') else ''
        fe = ', FIR head start ' + _f(est.get('fir'), 2) + 'h' if est.get('fir') else ''
        b.add("findings", f"CUSUM 参数 k = {_f(est.get('k'), 3)}、h = {_f(est.get('h'), 3)}（{uz}{dz}）{fz}：在控 ARL₀ ≈ {_f(est.get('arl0'), 1)}（Brook–Evans 马尔可夫链）。k 约取要检测偏移量的一半。",
              f"CUSUM with k = {_f(est.get('k'), 3)}, h = {_f(est.get('h'), 3)} ({ue}{de}){fe}: in-control ARL₀ ≈ {_f(est.get('arl0'), 1)} (Brook–Evans Markov chain). Choose k about half the shift to detect.")
        sh = [s for p in panels for s in p.get("shifts", [])]
        if sh:
            s0 = sh[0]
            dz = "上升" if s0["side"] == "up" else "下降"
            a1, a2 = _at(s0['label'], "子组" if sub_ else "点"), _at(s0['start'], "子组" if sub_ else "点")
            b.add("findings", f"第一次报警在{a1[0]}（均值{dz}），累积和从{a2[0]}开始增长，可能就是偏移开始的位置；偏移后的均值估计约 {_f(s0['mean_est'], 4)}（Montgomery 式 9.6）。",
                  f"The first alarm is at {a1[1]} (mean {'increase' if s0['side'] == 'up' else 'decrease'}); the sum started rising at {a2[1]}, the likely start of the shift; the shifted mean is estimated at {_f(s0['mean_est'], 4)} (Montgomery eq. 9.6).")
    if chart == "ma":
        b.add("cautions", "移动平均图的相邻点相关，只用“超出控制限”判异。", "Successive moving averages are correlated, so only 'beyond the limits' is used.")
    if chart in ("imr_r", "imr_s") and est.get("sigma_within") is not None:
        sw, sb = est["sigma_within"], est.get("sigma_between") or 0.0
        head_z = (f"单个值的波动：组内 σ = {_f(sw, 4)}，组间 σ ≈ {_f(sb, 4)}，组间/组内合成 σ = √(组间² + 组内²) = {_f(est.get('sigma_bw_total'), 4)}"
                  f"（子组均值图用的是另一个量 $\\sigma_{{\\bar{{x}}}}$ = {_f(est.get('sigma'), 4)}，即子组均值本身的标准差）。")
        head_e = (f"Variation of single values: within σ = {_f(sw, 4)}, between σ ≈ {_f(sb, 4)}, between/within σ = √(between² + within²) = {_f(est.get('sigma_bw_total'), 4)} "
                  f"(the subgroup-mean chart uses a different quantity, $\\sigma_{{\\bar{{x}}}}$ = {_f(est.get('sigma'), 4)}, the SD of the subgroup means themselves).")
        if sw and sb < 0.25 * sw:
            b.add("findings", head_z + "本例组间波动可以忽略，普通 X̄-R / X̄-S 图即可。",
                  head_e + " Here the between-subgroup variation is negligible, so an ordinary X̄-R / X̄-S chart is enough.")
        else:
            b.add("findings", head_z + "组间波动明显：普通 X̄ 图的控制限只按组内波动算，会过窄、误报很多，这时 I-MR-R/S 图更合适。",
                  head_e + " The between-subgroup variation is noticeable: an ordinary X̄ chart's limits use only the within variation and would be too narrow, so the I-MR-R/S chart is the better choice.")
    if chart in ("t2", "gv"):
        any_c = False
        nv = est.get("n_vars") or 0
        for p in panels:
            for c in (p.get("contributions") or [])[:3]:
                any_c = True
                yv = (p.get("y") or [])
                t2v = yv[c["i"]] if c.get("i") is not None and c["i"] < len(yv) else None
                top = "、".join(f"{t['var']} {_f(t.get('contrib'), 3)}" for t in c["top"])
                top_en = ", ".join(f"{t['var']} {_f(t.get('contrib'), 3)}" for t in c["top"])
                more_z, more_e = ("前三位" if nv > 3 else ""), ("top three " if nv > 3 else "")
                b.add("findings", f"子组 {c['label']} 的 T² = {_f(t2v, 3)}，各变量的{more_z}贡献项：{top}。",
                      f"Subgroup {c['label']}: T² = {_f(t2v, 3)}; {more_e}contribution terms: {top_en}.")
        if any_c:
            b.add("cautions", "贡献项 = n·dⱼ·(S⁻¹d)ⱼ，各变量相加等于 T²，但单项可以为负，不能读成“占百分之几”；"
                              "负值表示该变量与其他变量的相关关系抵消了一部分偏离。想按变量拆成非负的部分，可用 MYT 分解。",
                  "Contribution term = n·dⱼ·(S⁻¹d)ⱼ; the terms add up to T² but a single term can be negative, so they are not percentage shares. "
                  "A negative term means that variable's correlation with the others offsets part of the deviation. For a non-negative split, use the MYT decomposition.")
        keys_ = {p.get("key") for p in panels}
        if "T2" in keys_:
            b.add("cautions", "多元子组图假设各变量联合正态、子组之间独立；变量太多而子组太少时 T² 的控制限误差很大。",
                  "Multivariate subgroup charts assume joint normality and independent subgroups; with many variables and few subgroups the T² limits are imprecise.")
        if "GV" in keys_:
            b.add("cautions", "广义方差图假设各变量联合正态、子组之间独立；|S| 的控制限用的是均值 ± 3 倍标准差的近似（|S| 的分布偏态），"
                              "下限常被截为 0，误报率和名义值会有差别；子组少时控制限误差很大。",
                  "The generalized-variance chart assumes joint normality and independent subgroups; the |S| limits use a mean ± 3 SD approximation "
                  "(|S| is skewed), the lower limit is often 0 and the false-alarm rate differs from nominal; with few subgroups the limits are imprecise.")
            fa = est.get("gv_false_alarm")
            if isinstance(fa, (int, float)) and fa > 0:
                n_, p_ = est.get("subgroup_size"), est.get("n_vars")
                b.add("cautions", f"本次每组 {n_} 行、{p_} 个变量：即使离散度没变，每个子组超出这组 |S| 控制限的概率约 {fa * 100:.2g}%"
                                  f"（3σ 限名义是 0.27%），平均约每 {1 / fa:.0f} 个子组误报一次；只有个别点超限时先别下结论。",
                      f"Here n = {n_} rows per subgroup and p = {p_} variables: even with unchanged dispersion each subgroup falls outside these |S| limits "
                      f"with probability about {fa * 100:.2g}% (nominal 3σ: 0.27%), i.e. one false alarm every {1 / fa:.0f} subgroups on average; "
                      "do not conclude from a single point beyond the limits.")
    if chart in _RARE:
        hi = sum(1 for p in panels for f in p["flagged"] if f["value"] is not None and f["value"] > (p["ucl"][f["i"]] or 0))
        lo = sum(1 for p in panels for f in p["flagged"] if 1 in f["tests"]) - hi
        if hi:
            b.add("findings", f"{hi} 个点高于上限：两次事件之间隔得特别久，是好的变化（事件变少），值得找出原因并保持。",
                  f"{hi} point(s) above the UCL: unusually long gaps between events, a favourable change worth understanding and keeping.")
        if lo > 0:
            b.add("findings", f"{lo} 个点低于下限：事件来得特别密，过程可能变差。", f"{lo} point(s) below the LCL: events came unusually close together; the process may have deteriorated.")
        b.add("cautions", "G 图、T 图适合很少发生的事件（如不良、事故、停机）；控制限是按几何 / Weibull 等分布算的概率限，不对称，中心线是中位数。",
              "G and T charts suit rare events (defects, incidents, stoppages); the limits are asymmetric probability limits from the geometric / Weibull distribution and the centre line is the median.")
    if chart in ("np_sign", "np_wilcoxon"):
        wil = chart == "np_wilcoxon"
        if est.get("alpha_actual_varies"):
            rg = est.get("alpha_actual_range") or [None, None]
            b.add("findings", f"非参数图不要求正态，控制限按精确分布取，名义误报率 {_f(est.get('alpha_target'), 4)}。各子组的有效大小（去掉等于目标值的观测后）不同，"
                              f"单点误报率在 {_f(rg[0], 4)} 到 {_f(rg[1], 4)} 之间，平均 {_f(est.get('alpha_actual'), 4)}；平均单点误报率的倒数不是 ARL₀。"
                              f"按本次各子组的有效大小依次循环计算，在控 ARL₀ ≈ {_f(est.get('arl0_sequence'), 1)}（近似：有效大小本身也是随机的）。",
                  f"Nonparametric charts need no normality; the limits use the exact distribution, nominal false-alarm rate {_f(est.get('alpha_target'), 4)}. "
                  f"Effective subgroup sizes (after dropping values equal to the target) differ, so the per-point false-alarm rate ranges from {_f(rg[0], 4)} to {_f(rg[1], 4)}, "
                  f"average {_f(est.get('alpha_actual'), 4)}; the reciprocal of the average rate is not ARL₀. Cycling through this sequence of effective sizes gives "
                  f"in-control ARL₀ ≈ {_f(est.get('arl0_sequence'), 1)} (approximate: the effective sizes are themselves random).")
        else:
            b.add("findings", f"非参数图不要求正态。控制限按精确分布取，名义误报率 {_f(est.get('alpha_target'), 4)}，离散分布下实际误报率 {_f(est.get('alpha_actual'), 4)}，即在控 ARL₀ ≈ {_f(est.get('arl0'), 1)}。",
                  f"Nonparametric charts need no normality. The limits use the exact distribution: nominal false-alarm rate {_f(est.get('alpha_target'), 4)}, actual {_f(est.get('alpha_actual'), 4)} because the statistic is discrete, i.e. in-control ARL₀ ≈ {_f(est.get('arl0'), 1)}.")
        ne = est.get("not_evaluated") or []
        if ne:
            b.add("cautions", f"第 {'、'.join(ne[:8])} 个子组去掉等于目标值的观测后只剩 0 或 1 个有效值：任何结果都会“达到控制限”（误报率为 1），所以没有判异。",
                  f"Subgroup(s) {', '.join(ne[:8])} have 0 or 1 effective values after dropping values equal to the target: any outcome would 'reach the limit' (false-alarm rate 1), so they were not evaluated.")
        if est.get("n_eff_over_alpha"):
            b.add("cautions", f"有效大小为 {'、'.join(str(v) for v in est['n_eff_over_alpha'])} 的子组，最极端的结果概率也超过名义误报率，误报率无法控制在名义值以下"
                              f"（要做到 {_f(est.get('alpha_target'), 4)} 需要有效大小至少 {est.get('n_eff_needed')}）；上面的实际误报率才是真实水平。",
                  f"For effective sizes {', '.join(str(v) for v in est['n_eff_over_alpha'])} even the most extreme outcome is more likely than the nominal rate, so false alarms cannot be held at nominal "
                  f"(an effective size of at least {est.get('n_eff_needed')} is needed for {_f(est.get('alpha_target'), 4)}); the actual rate above is the real level.")
        nz = est.get("n_zero") or 0
        zero_z = f"等于目标值的观测（零差）不计，有效子组变小（本次 {nz} 个）"
        zero_e = f"values equal to the target (zero differences) are dropped, so effective subgroups shrink ({nz} here)"
        tie_z, tie_e = zero_z, zero_e
        if wil:
            nt = est.get("ties") or 0
            tie_z += ("；绝对差相同的观测（平局）取平均秩，控制限仍按无平局的分布取，有平局时误报率是近似的"
                      + (f"（本次 {nt} 处平局）" if nt else "（本次没有平局）"))
            tie_e += ("; tied absolute differences get average ranks while the limits still use the no-tie distribution, so with ties the rate is approximate"
                      + (f" ({nt} tie set(s) here)" if nt else " (no ties here)"))
        b.add("cautions", ("假设：各观测相互独立，在控时" + ("分布关于目标值对称（符号秩统计量需要对称性）" if wil else "目标值是分布的中位数") + "；零差和平局：" + tie_z + "。"),
              ("Assumptions: independent observations and, when in control, " + ("a distribution symmetric about the target (the signed-rank statistic needs symmetry)" if wil else "the target is the median") + "; zeros and ties: " + tie_e + "."))
        if not est.get("theta0_known"):
            ae = est.get("alpha_theta_estimated")
            num_z = (f"把 θ₀ 的估计误差算在内，第二阶段每个子组的平均误报率约 {_f(ae, 4)}（{est.get('alpha_theta_estimated_note')}），"
                     f"高于上面按精确分布给出的 {_f(est.get('alpha_actual'), 4)}；") if ae is not None else ""
            num_e = (f"Allowing for the error in θ₀, the average false-alarm rate per phase II subgroup is about {_f(ae, 4)}, "
                     f"above the exact-distribution value {_f(est.get('alpha_actual'), 4)} shown above; ") if ae is not None else ""
            b.add("cautions", f"目标中位数 θ₀ 用第一阶段数据的中位数 {_f(est.get('theta0'), 4)} 估计（控制限本身来自精确分布，不需要估计）。"
                              + num_z + "第一阶段子组越少，偏高越多。有标准值时请填写。",
                  f"The target median θ₀ was estimated from the phase I data ({_f(est.get('theta0'), 4)}); the limits themselves come from the exact distribution. "
                  + num_e + "the fewer phase I subgroups, the larger the excess. Enter a standard value if you have one.")


def _run_chart(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    mr, ud = r.get("median_runs") or {}, r.get("updown_runs") or {}
    tests = [("p_clustering", mr, "聚集", "clustering", "数据成段聚在中位线一侧，可能有均值偏移或批次效应", "points bunch on one side of the median: a shift or batch effect"),
             ("p_mixtures", mr, "混合", "mixtures", "数据在中位线两侧来回跳，可能来自两个来源", "points flip across the median too often: data may come from two sources"),
             ("p_trends", ud, "趋势", "trends", "上下游程太少，存在持续上升或下降的趋势", "too few up/down runs: a sustained trend"),
             ("p_oscillation", ud, "振荡", "oscillation", "上下游程太多，数据快速振荡", "too many up/down runs: rapid oscillation")]
    sig = [(zh, en, mz, me, d[k]) for k, d, zh, en, mz, me in tests if d.get(k) is not None and d[k] < ALPHA_DEFAULT]
    if sig:
        b.headline("数据不像随机波动：" + "、".join(s[0] for s in sig) + "检验显著。",
                   "The data do not look random: significant " + ", ".join(s[1] for s in sig) + ".", "warn")
    else:
        b.headline("没有发现非随机模式（聚集、混合、趋势、振荡都不显著）。",
                   "No non-random pattern (clustering, mixtures, trends and oscillation are all non-significant).", "good")
    for k, d, zh, en, mz, me in tests:
        p = d.get(k)
        if p is not None:
            b.check(p >= ALPHA_DEFAULT, f"{zh}：{_pe(p)}", f"{en.capitalize()}: {_pe(p)}")
    if mr:
        b.add("findings", f"围绕中位数 {_f(r.get('median'), 4)} 的游程数 {mr['observed']}（随机时期望 {_f(mr['expected'], 1)}）。",
              f"Runs about the median ({_f(r.get('median'), 4)}): {mr['observed']} (expected {_f(mr['expected'], 1)} if random).")
    if ud:
        b.add("findings", f"上下游程数 {ud['observed']}（期望 {_f(ud['expected'], 1)}）。",
              f"Runs up or down: {ud['observed']} (expected {_f(ud['expected'], 1)}).")
    for zh, en, mz, me, p in sig:
        b.add("findings", mz + "。", me.capitalize() + ".")
    b.add("cautions", "运行图不需要控制限，也不要求正态，适合在画控制图之前先看数据有没有明显的模式；p 值用正态近似，点数少于 20 时只作参考。",
          "A run chart needs no control limits or normality and is a good first look before a control chart; p-values use a normal approximation, so treat them as rough below 20 points.")
    b.add("next", "没有模式时可以接着画 I-MR 图；有模式时先找原因。", "If there is no pattern, go on to an I-MR chart; otherwise look for the cause first.")
    return b.out()


def _pareto(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    bars = r.get("bars") or []
    k = r.get("vital_few") or 0
    nc = r.get("n_categories") or len(bars)
    top = bars[:k]
    names_zh = "、".join(x["name"] if not x.get("other") else "其他" for x in top)
    names_en = ", ".join(x["name"] if not x.get("other") else "Other" for x in top)
    cum = top[-1]["cum_pct"] if top else 0
    even = k > max(3, nc * 0.5)
    if even:
        b.headline(f"各类占比接近，前 {k} 类才达到 {_f(cum, 1)}%，没有明显的“少数关键类”。",
                   f"The categories are fairly even: it takes the top {k} to reach {_f(cum, 1)}%, so there is no clear vital few.", "info")
    elif k >= nc or nc <= 3:
        lead = bars[0] if bars else None
        lz = f"占比最大的是「{lead['name'] if not lead.get('other') else '其他'}」（{_f(lead['pct'], 1)}%）" if lead else ""
        le = f"the largest is “{lead['name'] if not lead.get('other') else 'Other'}” ({_f(lead['pct'], 1)}%)" if lead else ""
        b.headline(f"只有 {nc} 类，要用到前 {k} 类才达到 80%，谈不上“少数关键类”；{lz}。",
                   f"There are only {nc} categories and it takes {k} of them to reach 80%, so there is no real vital few; {le}.", "info")
    else:
        b.headline(f"前 {k} 类（{names_zh}）占全部的 {_f(cum, 1)}%，应优先处理。",
                   f"The top {k} categor{'y' if k == 1 else 'ies'} ({names_en}) account for {_f(cum, 1)}% of the total; tackle these first.",
                   "info")
    b.check(None, f"共 {nc} 类，合计 {_f(r.get('total'), 6)}", f"{nc} categories, total {_f(r.get('total'), 6)}")
    nr, nb, nm = r.get("n_rows"), r.get("n_blank") or 0, r.get("n_count_missing") or 0
    if nr is not None and (nb or nm):
        used = nr - nb - nm
        mz = f"，{nm} 行频数缺失" if nm else ""
        me = f", {nm} with a missing count" if nm else ""
        b.check(None, f"原始 {nr} 行，其中 {nb} 行类别为空{mz}，未计入；实际统计 {used} 行",
                f"{nr} rows in total; {nb} with an empty category{me} were not counted; {used} rows used")
        if nb and nb >= 0.5 * nr:
            b.add("cautions", f"一半以上的行（{nb}/{nr}）类别为空：如果空值表示“没有缺陷 / 没有记录原因”，帕累托图只反映有记录的 {used} 行，"
                              "不代表全部数据；如果空值是漏记，先补全再画。",
                  f"More than half of the rows ({nb}/{nr}) have an empty category: if blank means 'no defect / no recorded cause', the chart covers only "
                  f"the {used} recorded rows, not all data; if they are missing entries, complete them first.")
    for x in bars[:5]:
        nm = x["name"] if not x.get("other") else "其他"
        nme = x["name"] if not x.get("other") else "Other"
        b.add("findings", f"{nm}：{_f(x['count'], 6)}（{_f(x['pct'], 1)}%，累计 {_f(x['cum_pct'], 1)}%）",
              f"{nme}: {_f(x['count'], 6)} ({_f(x['pct'], 1)}%, cumulative {_f(x['cum_pct'], 1)}%)")
    if even:
        b.add("cautions", "各类占比比较平均，没有明显的“少数关键类”；可以换一种分类方式（按工序、设备、原因）再看。",
              "The categories are fairly even, with no clear vital few; try another breakdown (by process step, machine or cause).")
    b.add("cautions", "帕累托图按频数排序；如果各类缺陷的损失差别很大，可以把“频数列”换成成本再画一次。",
          "Bars are ranked by frequency; if defect types differ greatly in cost, redraw with cost as the count column.")
    b.add("next", "针对前几类做原因分析（鱼骨图、5 个为什么），改进后再画一次比较。",
          "Analyse causes for the top categories (fishbone, 5 whys), then redraw after improvement to compare.")
    return b.out()
