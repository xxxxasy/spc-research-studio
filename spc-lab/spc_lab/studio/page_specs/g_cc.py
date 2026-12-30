"""AI 操作页面：质量控制图页的判异规则 ARL₀、机器学习监控，“预测”页和“可解释报警”页的参数清单。

质量控制图本身（control_chart）的参数清单在 page_drive.py 里（CC_PARAMS）。窗口那一边怎么填、怎么点在
static/pagedrive_cc.js。参数的 default 都对照页面核对过：
- 判异规则（cc.js / index.html 的 ccRules）：默认“西方电气 4 条”，规则参数按 cc.js 的 RULE_PARAMS / RULE_PRESET_PARAMS。
- 预测（forecast.js / index.html 的 fc*）：模型下拉框第一项“指数平滑（Holt-Winters）”、有趋势、加法季节、
  向后预测 12 期、区间 0.95、判异规则西电；ARIMA 的 p、d、q 自动，选阶最大 2、按 BIC；趋势回归为线性趋势。
- 可解释报警（alarm.js / index.html 的 al*）：参考数据 300 行、方法“自动”、分析窗口 200、ARL₀ 单变量 370 / 多变量 200。
- 机器学习监控（mlcc.js）：方法默认孤立森林、保留比例 0.3、自助法路径数 2000、随机种子 1；第一阶段行数和目标 ARL₀
  空着（接口按前一半、单变量 370 / 多变量 200 算）；方法自己的参数按方法库里的默认值（页面上就是这样填的）。
在这个文件被载入时 page_drive 只定义了 _p 等少数几个名字，其余（PageInputError、jsfmt 等）用时再取。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ..page_drive import _p

RULE_CHOICES = {"1": "只用规则 1（超出控制限）", "we": "西方电气 4 条", "nelson": "Nelson 全部 8 条"}


def _PD():
    from .. import page_drive
    return page_drive


def _rules_extra(a: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    """判异规则：编号列表（自选规则）和规则参数的检查（和页面 / 接口同样的范围）。"""
    PD = _PD()
    from ...stats import runrules as RR
    rules = full.get("rules", "we")
    if isinstance(rules, list):
        try:
            t = sorted({int(v) for v in rules})
        except (TypeError, ValueError):
            raise PD.PageInputError("判异规则编号须为 1–8 的整数，这一步没有运行")
        if not t or any(v not in range(1, 9) for v in t):
            raise PD.PageInputError("判异规则编号须为 1–8（至少 1 条），这一步没有运行")
        full["rules"] = t
    rp = full.get("rule_params")
    if rp not in (None, {}, ""):
        try:
            RR.normalize_params(rp, preset=rules if isinstance(rules, str) else None)
        except Exception as e:   # noqa: BLE001
            raise PD.PageInputError(f"判异规则参数没法用：{e}，这一步没有运行")
        full["rule_params"] = {str(t): dict(v) for t, v in rp.items()}


# ====================================================================== 判异规则组合的在控 ARL₀（质量控制图页“判异规则”一块）
def _rules_text(r: Dict[str, Any], req: Dict[str, Any]) -> str:
    rs = req.get("rules", "we")
    if isinstance(rs, str):
        name = RULE_CHOICES.get(rs, rs)
    else:
        name = "自选规则"
    ts = [str(x.get("t")) for x in r.get("rules") or []]
    return f"{name}（规则 {'、'.join(ts)}）" if ts else name


def _arl_how(a: Dict[str, Any]) -> str:
    PD = _PD()
    m = a.get("method")
    if m == "exact":
        return "解析值"
    if m == "markov":
        return "马尔可夫链精确值（Champ & Woodall 1987）"
    if a.get("reps"):
        return f"{int(a['reps']):,} 次模拟，标准误 {PD.jsfmt(a.get('se'), 2)}"
    return f"标准误 {PD.jsfmt(a.get('se'), 2)}"


def _rules_arl_summary(req: Dict[str, Any], result: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    PD = _PD()
    out = {k: result.get(k) for k in ("arl", "se", "method", "reps", "rules", "dispersion_rules") if k in result}
    out["used_settings"] = {k: req.get(k) for k in ("rules", "rule_params") if k in req}
    line = (f"在“质量控制图”页估计了判异规则组合的在控 ARL₀：{_rules_text(result, req)}，"
            f"ARL₀ ≈ {PD.jsfmt(result.get('arl'), 4)}（{_arl_how(result)}；假定正态、参数已知、各点独立）")
    if req.get("rule_params"):
        line += "；改过的参数：" + "，".join(f"规则 {t} " + "、".join(f"{k}={PD._fmt(v)}" for k, v in (ps or {}).items())
                                    for t, ps in req["rule_params"].items())
    return out, line


def _rules_arl_check(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    PD = _PD()
    try:
        if PD._cc_rules_norm(params.get("rules", "we"), params.get("rule_params")) != \
                PD._cc_rules_norm(req.get("rules", "we"), req.get("rule_params")):
            return [f"判异规则要 {params.get('rules')} {params.get('rule_params') or ''}，页面上是 {req.get('rules')} "
                    f"{req.get('rule_params') or ''}"]
    except Exception:   # noqa: BLE001
        return ["判异规则读不出来"]
    if req.get("reps") not in (None, ""):
        return [f"页面上多了模拟次数 {req.get('reps')}"]
    return []


RULES_ARL = {
    "page": "cc", "title": "质量控制图", "api": "/api/stats/rules_arl", "what": "判异规则的在控 ARL₀",
    "params": [
        _p("rules", "判异规则", "we", kind="choice", choices=RULE_CHOICES),
        _p("rule_params", "判异规则的参数", kind="object", when=lambda a: False),
        _p("reps", "模拟次数", kind="int", hard=(2000, 100000, True, True), when=lambda a: False),
    ],
    "resolve_extra": _rules_extra,
    "drivable": lambda p: ("“质量控制图”页没有“模拟次数”这个输入框（页面按接口默认的 20000 次）"
                           if p.get("reps") is not None else None),
    "summarize": _rules_arl_summary,
    "check": _rules_arl_check,
    "catalog_note": "rules 也可以是规则编号列表（如 [1, 2, 5]，页面上选“自选规则”逐条勾选）；rule_params 如 {\"2\": {\"n\": 8}}。"
                    "结果写在“判异规则”一块的“在控 ARL₀”一行。",
}


# ====================================================================== 预测页
def _is(model):
    return lambda a: a.get("model") == model


def _hw_seasonal(a):
    return a.get("model") == "holt_winters" and a.get("seasonal", "add") != "none"


def _fc_extra(a: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    PD = _PD()
    m = full.get("model")
    # p、d、q：页面下拉框是“自动”或 0–3（d 为 0–2）；接口还能算到 5
    for k, hi in (("p", 5), ("d", 2), ("q", 5)):
        v = full.get(k)
        if v is None or m != "arima":
            continue
        if str(v).strip().lower() in ("auto", ""):
            full[k] = "auto"
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise PD.PageInputError(f"{k} 须为“auto”或整数，收到的是“{v}”")
        if not f.is_integer() or not 0 <= f <= hi:
            raise PD.PageInputError(f"{k} = {PD._fmt(v)} 没法计算：须为 0–{hi} 的整数或 auto，这一步没有运行")
        full[k] = str(int(f))
    if m == "holt_winters" and full.get("trend_hw") is not None and not isinstance(full["trend_hw"], bool):
        raise PD.PageInputError("trend_hw 须为 true（有趋势）或 false（无趋势）")
    if m == "holt_winters" and full.get("seasonal", "none") != "none" and full.get("period") is None:
        if a.get("seasonal") is None:
            # 页面默认选着“加法季节”，但周期空着时页面按输入框旁的说明不加季节项（和用户在页面上直接点“计算”一样）
            full["seasonal"] = "none"
            for u in used:
                if u["name"] == "seasonal":
                    u["value"], u["text"] = "none", "无季节（没给季节周期，按页面说明不加季节项）"
        else:
            raise PD.PageInputError("有季节项时要给季节周期 period（例如月度数据填 12），或说不要季节（seasonal=none）；"
                                    "这一步没有运行")
    if m == "regression" and a.get("period") is None:
        pass   # 页面上季节周期空着就不加季节项
    if isinstance(full.get("rules"), list):
        raise PD.PageInputError("“预测”页的残差控制图判异规则只有 1、we、nelson 三个选项，这一步没有运行")


def _fc_drivable(p: Dict[str, Any]) -> Any:
    if p.get("model") == "arima":
        for k, hi in (("p", 3), ("d", 2), ("q", 3)):
            v = p.get(k)
            if v not in (None, "auto") and int(v) > hi:
                return f"“预测”页的 {k} 下拉框只到 {hi}（接口能算到 {5 if k != 'd' else 2}）"
        if p.get("max_order") is not None and int(p["max_order"]) < 1:
            return "“预测”页“自动选阶时 p、q 最大到”只有 1、2、3 三个选项"
    return None


def _fc_summary(req: Dict[str, Any], result: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    PD = _PD()
    from .. import assistant as A
    res, _ = PD.generic_summary("forecast", req, result)
    for k in ("x", "fitted", "residuals", "residual_chart"):
        res.pop(k, None)
    res = A._strip_deep(res)
    name = result.get("name") or {}
    nm = name.get("zh") if isinstance(name, dict) else str(name)
    if result.get("arima"):
        o = result["arima"].get("order")
        if isinstance(o, list):
            nm = f"ARIMA({','.join(str(x) for x in o)})"
    f = result.get("forecast") or {}
    mean, lo, hi, idx = f.get("mean") or [], f.get("lo"), f.get("hi"), f.get("index") or []
    parts = []
    if mean:
        def one(i):
            s = f"第 {idx[i] if i < len(idx) else i + 1} 期 {PD.jsfmt(mean[i])}"
            if lo and hi:
                s += f"（{PD.jsfmt(100 * (f.get('level') or req.get('level') or 0.95), 1)}% 区间 {PD.jsfmt(lo[i])}–{PD.jsfmt(hi[i])}）"
            return s
        parts.append(f"向后预测 {len(mean)} 期：" + one(0) + ("，" + one(len(mean) - 1) if len(mean) > 1 else ""))
    else:
        parts.append("预测期数为 0，只做了拟合")
    m = result.get("metrics") or {}
    if m.get("rmse") is not None:
        parts.append(f"RMSE {PD.jsfmt(m.get('rmse'))}")
    rc = result.get("residual_chart") or {}
    nflag = sum(int(pn.get("n_flagged") or 0) for pn in rc.get("panels") or [])
    first = PD._first_flag(rc) if rc else None
    if nflag:     # 按面板写（页面上的“触发的规则”表也列出每个面板的报警点；规则解读只看单值图）
        per = "、".join(f"{pn.get('zh')}图 {int(pn.get('n_flagged') or 0)} 个" for pn in rc.get("panels") or [])
        parts.append(f"残差控制图 {nflag} 个报警点（{per}" + (f"；第一个在第 {first[0]} 点，{first[1]}图" if first else "") + "）")
    else:
        parts.append("残差控制图没有报警点")
    res["forecast_first"] = {"period": idx[0] if idx else None, "mean": mean[0] if mean else None,
                             "lo": lo[0] if lo else None, "hi": hi[0] if hi else None}
    res["forecast_last"] = {"period": idx[-1] if idx else None, "mean": mean[-1] if mean else None,
                            "lo": lo[-1] if lo else None, "hi": hi[-1] if hi else None}
    res["residual_alarms"] = nflag
    res["residual_first_alarm"] = first[0] if first else None
    line = f"在“预测”页用 {nm} 预测了 {req.get('column')} 列：" + "；".join(parts)
    return res, line


FORECAST = {
    "page": "forecast", "title": "预测", "api": "/api/stats/forecast", "what": "时间序列预测",
    "params": [
        _p("dataset", "数据集", kind="dataset"),
        _p("column", "时间序列所在的列", kind="column"),
        _p("model", "模型", "holt_winters", kind="choice",
           choices={"holt_winters": "指数平滑（Holt-Winters）", "arima": "ARIMA", "regression": "趋势回归（含季节项）",
                    "gm11": "灰色模型 GM(1,1)"}),
        _p("trend", "趋势", "linear", kind="choice", choices={"linear": "线性趋势", "quadratic": "二次趋势", "none": "无趋势"},
           when=_is("regression")),
        _p("p", "p（自回归阶数）", "auto", kind="order", when=_is("arima")),
        _p("d", "d（差分次数）", "auto", kind="order", when=_is("arima")),
        _p("q", "q（移动平均阶数）", "auto", kind="order", when=_is("arima")),
        _p("max_order", "自动选阶时 p、q 最大到", 2, kind="int", hard=(0, 3, True, True), when=_is("arima")),
        _p("ic", "自动选阶的准则", "bic", kind="choice", choices={"bic": "BIC", "aicc": "AICc", "aic": "AIC"},
           when=_is("arima")),
        _p("trend_hw", "指数平滑的趋势", True, kind="bool", when=_is("holt_winters")),
        _p("seasonal", "季节", "add", kind="choice", choices={"add": "加法季节", "mul": "乘法季节", "none": "无季节"},
           when=_is("holt_winters")),
        _p("alpha", "α（水平平滑系数）", hard=(0, 1, False, False), when=lambda a: False),
        _p("beta", "β（趋势平滑系数）", hard=(0, 1, False, False), when=lambda a: False),
        _p("gamma", "γ（季节平滑系数）", hard=(0, 1, False, False), when=lambda a: False),
        _p("period", "季节周期", kind="int", hard=(2, 366, True, True), when=lambda a: False),
        _p("h", "向后预测几期", 12, kind="int", hard=(0, 200, True, True)),
        _p("level", "预测区间置信水平", 0.95, hard=(0.5, 0.999, True, True), when=lambda a: a.get("model") != "gm11"),
        _p("last", "只用最后多少个点", kind="int", hard=(4, 20000, True, True), when=lambda a: False),
        _p("rules", "残差控制图的判异规则", "we", kind="choice", choices=RULE_CHOICES),
    ],
    "resolve_extra": _fc_extra,
    "drivable": _fc_drivable,
    "summarize": _fc_summary,
    "catalog_note": "holt_winters 默认加法季节，要给 period（或 seasonal=none）；p、d、q 填 0–3（d 为 0–2）或 auto。",
}


# ====================================================================== 可解释报警页
def _al_extra(a: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    PD = _PD()
    cols = full.get("columns")
    if not isinstance(cols, list) or not cols or not all(isinstance(c, str) for c in cols):
        raise PD.PageInputError("可解释报警要选 1–30 个变量列（columns），这一步没有运行")
    if len(cols) > 30:
        raise PD.PageInputError(f"可解释报警最多 30 个变量列，给了 {len(cols)} 个，这一步没有运行")
    if full.get("arl0") is None:      # 页面默认：单变量 370、多变量 200（alarm.js alDefaultArl0）
        v = 200 if len(cols) > 1 else 370
        full["arl0"] = v
        used.append({"name": "arl0", "label": "各方法共同的在控 ARL0", "value": v,
                     "text": f"{v}（{'多变量' if len(cols) > 1 else '单变量'}）"})
    if full.get("alarm") is not None and full.get("after") is not None:
        full.pop("after")
        warns.append("给了报警所在的行，“从第几行起找报警”就用不上了（页面上两者只填一个），没有填")
    if not full.get("label"):
        if full.get("similar_check") or full.get("label_groups"):
            raise PD.PageInputError("旧故障自检和机理大类要用历史故障记录列（label），这一步没有运行")
        full.pop("similar_check", None)
    else:
        if full.get("label") in cols:
            raise PD.PageInputError(f"故障记录列 {full['label']} 同时被选成了监控变量，这一步没有运行")
        lg = full.get("label_groups")
        if lg not in (None, {}) and (not isinstance(lg, dict) or not all(isinstance(k, str) and str(v).strip()
                                                                        for k, v in lg.items())):
            raise PD.PageInputError("机理大类须写成 {标签: 大类}，这一步没有运行")
        if full.get("similar_check") is not None and not isinstance(full["similar_check"], bool):
            raise PD.PageInputError("similar_check 须为 true 或 false")


def _al_drivable(p: Dict[str, Any]) -> Any:
    if p.get("alpha") is not None:
        return "“可解释报警”页没有误报率 alpha 这个输入框（页面按在控 ARL0 定控制限）"
    if p.get("row_label"):
        return "“可解释报警”页没有“行标签列”这个设置"
    return None


def _al_check(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    PD = _PD()
    bad = []
    for k in ("dataset", "ref_rows", "method", "arl0", "window", "alarm", "after", "label"):
        w, g = params.get(k), req.get(k)
        if w is None:
            if k in ("alarm", "after", "label") and g not in (None, ""):
                bad.append(f"{k} 没有要求，页面上是 {PD._fmt(g)}")
            continue
        if g is None or not PD._same(w, g):
            bad.append(f"{k} 要 {PD._fmt(w)}，页面上是 {PD._fmt(g) if g is not None else '空'}")
    if list(req.get("columns") or []) != list(params.get("columns") or []):
        bad.append(f"变量列要 {params.get('columns')}，页面上是 {req.get('columns')}")
    if bool(params.get("similar_check")) != bool(req.get("similar_check")):
        bad.append("旧故障自检的勾选不一样")
    if (params.get("label_groups") or None) != (req.get("label_groups") or None):
        bad.append("机理大类不一样")
    return bad


def _al_summary(req: Dict[str, Any], result: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    PD = _PD()
    from .. import assistant as A
    keep = ("alarm_label", "alarm_auto", "method", "best", "best_info", "lead", "relation_broken", "n_alarms", "limit",
            "lower", "window_start", "window", "ref_rows", "arl0", "names", "shift", "myt", "similar", "similar_check",
            "similar_check_groups", "calibration", "interpretation", "models", "selection")
    res = {k: result[k] for k in keep if k in result}
    res = A._strip_deep(res)
    if "interpretation" in result:
        res["interpretation"] = result["interpretation"]
    res["used_settings"] = req
    methods = {"auto": "自动", "shewhart": "Shewhart 单值图", "ewma": "EWMA 图", "cusum": "CUSUM 图", "t2": "Hotelling T² 图"}
    it = result.get("interpretation") or {}
    z = it.get("zh") if isinstance(it.get("zh"), dict) else it
    head = str((z or {}).get("headline") or "")
    bits = [f"解释了第 {result.get('alarm_label')} 行的报警（{'自动找到' if result.get('alarm_auto') else '指定'}，"
            f"{methods.get(result.get('method'), result.get('method'))}）"]
    if head:
        bits.append(head)
    if result.get("p", 1) > 1 and result.get("lead"):
        bits.append("带头变量 " + "、".join(str(x) for x in result["lead"]))
    if result.get("n_alarms") is not None:
        bits.append(f"之后的报警次数 {result.get('n_alarms')}")
    sim = result.get("similar") or []
    if sim:
        bits.append(f"最像的旧故障“{sim[0].get('label')}”（相似度 {PD.jsfmt(sim[0].get('similarity'), 3)}）")
    return res, "在“可解释报警”页" + "：".join(bits[:2]) + ("；" + "；".join(bits[2:]) if len(bits) > 2 else "")


EXPLAIN_ALARM = {
    "page": "alarm", "title": "可解释报警", "api": "/api/stats/alarm", "what": "报警解释",
    "params": [
        _p("dataset", "数据集", kind="dataset"),
        _p("columns", "变量列", kind="columns"),
        _p("ref_rows", "参考数据行数（前多少行是受控数据）", 300, kind="int", hard=(3, 20000, True, True)),
        _p("method", "用哪种控制图找报警", "auto", kind="choice",
           choices={"auto": "自动（单变量 Shewhart，多变量 T²）", "t2": "Hotelling T² 图", "shewhart": "Shewhart 单值图",
                    "ewma": "EWMA 图（λ = 0.2）", "cusum": "CUSUM 图（k = 0.5）"}),
        _p("after", "从第几行起找报警", kind="int", hard=(1, 20000, True, True), when=lambda a: False),
        _p("alarm", "报警所在的行", kind="int", hard=(1, 20000, True, True), when=lambda a: False),
        _p("window", "往前看多少个点（分析窗口）", 200, kind="int", hard=(5, 1000, True, True)),
        _p("arl0", "各方法共同的在控 ARL0", kind="number", hard=(10, 1e5, True, True), warn=(50, 2000)),
        _p("label", "历史故障记录列", kind="column", when=lambda a: False),
        _p("similar_check", "先用已标的旧故障做自检", kind="bool", when=lambda a: False),
        _p("label_groups", "机理大类", kind="object", when=lambda a: False),
        _p("alpha", "误报率", when=lambda a: False),
        _p("row_label", "行标签列", kind="column", when=lambda a: False),
    ],
    "resolve_extra": _al_extra,
    "drivable": _al_drivable,
    "summarize": _al_summary,
    "check": _al_check,
    "catalog_note": "arl0 不给时页面按单变量 370、多变量 200；alarm 和 after 只给一个。",
}


# ====================================================================== 机器学习监控（质量控制图页下方“机器学习监控”一块）
ML_HIDE = {"n_train"}      # 页面上不显示（mlcc.js MLCC_HIDE）


def _ml_methods() -> Dict[str, Any]:
    from .. import api
    try:
        return {m["key"]: m for m in api.methods().get("methods", []) if m.get("family") == "ml"}
    except Exception:   # noqa: BLE001
        return {}


def _ml_extra(a: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    PD = _PD()
    cols = full.get("columns")
    if not isinstance(cols, list) or not 1 <= len(cols) <= 10 or not all(isinstance(c, str) for c in cols) \
            or len(set(cols)) != len(cols):
        raise PD.PageInputError("机器学习监控要 1–10 个不重复的变量列（columns），这一步没有运行")
    ms = _ml_methods()
    m = ms.get(str(full.get("method")))
    if m is None:
        raise PD.PageInputError(f"机器学习监控没有“{full.get('method')}”这种方法（可选：{'、'.join(ms)}）")
    given = full.get("params") or {}
    if not isinstance(given, dict):
        raise PD.PageInputError("方法参数 params 须为 {参数名: 值}")
    spec = {p["name"]: p for p in m.get("params") or []}
    out: Dict[str, Any] = {}
    for name, v in given.items():
        p = spec.get(name)
        if p is None:
            raise PD.PageInputError(f"{m.get('title')}没有参数“{name}”（有：{'、'.join(x for x in spec if x not in ML_HIDE)}）")
        kind = p.get("kind")
        if kind in ("int", "float"):
            lo, hi = p.get("lo"), p.get("hi")
            q = _p(name, str(p.get("label") or name), kind="int" if kind == "int" else "number",
                   hard=(lo, hi, True, True) if lo is not None and hi is not None else None)
            v, _w = PD._check_value(q, v)
        elif kind == "choice" and str(v) not in (p.get("choices") or []):
            raise PD.PageInputError(f"{p.get('label') or name}没有“{v}”这个选项（可选：{'、'.join(p.get('choices') or [])}）")
        elif kind == "bool" and not isinstance(v, bool):
            raise PD.PageInputError(f"{p.get('label') or name}须为 true 或 false")
        out[name] = v
    full["params"] = out
    dflt = [f"{p.get('label') or p['name']} {PD._fmt(p.get('default'))}" for p in m.get("params") or []
            if p["name"] not in out and p["name"] not in ML_HIDE and p.get("default") not in (None, "")]
    if dflt:
        used.append({"name": "params", "label": f"{m.get('title')}的参数", "value": None, "text": "，".join(dflt)})
    if full.get("phase1") is None:
        used.append({"name": "phase1", "label": "第一阶段行数", "value": None, "text": "空着（前一半）"})
    if full.get("target_arl0") is None:
        used.append({"name": "target_arl0", "label": "目标 ARL₀", "value": None,
                     "text": f"空着（{'多变量 200' if len(cols) > 1 else '单变量 370'}）"})


def _ml_drivable(p: Dict[str, Any]) -> Any:
    hidden = sorted(set(p.get("params") or {}) & ML_HIDE)
    if hidden:
        return "“机器学习监控”页上没有“训练样本量”这个输入框（页面按第一阶段的训练部分）"
    if p.get("smooth") is not None:
        return "“机器学习监控”页的时间平滑在方法参数里（params.smooth），没有单独的 smooth"
    return None


def _ml_check(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    PD = _PD()
    bad = []
    for k in ("dataset", "method", "phase1", "holdout", "target_arl0", "n_paths", "seed"):
        w, g = params.get(k), req.get(k)
        if w is None:
            if k in ("phase1", "target_arl0") and g not in (None, ""):
                bad.append(f"{k} 没有要求，页面上是 {PD._fmt(g)}")
            continue
        if g is None or not PD._same(w, g):
            bad.append(f"{k} 要 {PD._fmt(w)}，页面上是 {PD._fmt(g) if g is not None else '空'}")
    if list(req.get("columns") or []) != list(params.get("columns") or []):
        bad.append(f"变量列要 {params.get('columns')}，页面上是 {req.get('columns')}")
    m = _ml_methods().get(str(params.get("method"))) or {}
    gp = req.get("params") or {}
    for p in m.get("params") or []:
        n = p["name"]
        if n in ML_HIDE:
            continue
        want = (params.get("params") or {}).get(n, p.get("default"))
        got = gp.get(n, p.get("default"))
        if want in (None, "") and got in (None, ""):
            continue
        if not PD._same(want, got):
            bad.append(f"参数 {n} 要 {PD._fmt(want)}，页面上是 {PD._fmt(got)}")
    return bad


def _ml_summary(req: Dict[str, Any], result: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    PD = _PD()
    keep = ("title", "method", "columns", "phase1", "n", "n_train", "n_hold", "h", "target_arl0", "lam", "first_alarm",
            "alarm_rate_phase2", "calibration", "arl0_spread", "settings", "notes", "seed", "dropped")
    res = {k: result[k] for k in keep if k in result}
    al = result.get("alarms") or []
    rows = result.get("rows")
    fa = result.get("first_alarm")
    fa_row = (rows[fa - 1] if rows and fa and fa - 1 < len(rows) else fa) if fa else None
    res["n_alarms_phase2"] = len(al)
    res["first_alarm_row"] = fa_row
    res["alarms_first_20"] = [rows[t - 1] if rows and t - 1 < len(rows) else t for t in al[:20]]
    res["n_phase1_exceed"] = len(result.get("phase1_exceed") or [])
    res["used_settings"] = req
    n2 = int(result.get("n") or 0) - int(result.get("phase1") or 0)
    a = (f"第二阶段首次报警在第 {fa_row} 行，超限 {len(al)} 点（{PD.jsfmt(100 * (result.get('alarm_rate_phase2') or 0), 2)}%）"
         if fa else ("第二阶段没有报警" if n2 > 0 else "没有第二阶段数据"))
    line = (f"在“质量控制图”页的“机器学习监控”里用 {result.get('title')} 监控了 {'、'.join(result.get('columns') or [])}："
            f"第一阶段 {result.get('phase1')} 行（训练 {result.get('n_train')}、保留 {result.get('n_hold')}），"
            f"目标 ARL₀ {PD.jsfmt(result.get('target_arl0'), 0)}，控制限 h = {PD.jsfmt(result.get('h'), 4)}；{a}")
    return res, line


ML_MONITOR = {
    "page": "cc", "title": "质量控制图 · 机器学习监控", "api": ("job:ml_monitor", "/api/ml/monitor"), "what": "机器学习监控",
    "params": [
        _p("dataset", "数据集", kind="dataset"),
        _p("columns", "变量列", kind="columns"),
        _p("method", "方法", "isolation_forest", kind="mlmethod"),
        _p("params", "方法参数", kind="object", when=lambda a: False),
        _p("phase1", "第一阶段行数", kind="int", hard=(30, 10 ** 7, True, True), when=lambda a: False),
        _p("holdout", "其中保留不训练的比例（定控制限用）", 0.3, hard=(0, 0.6, True, True)),
        _p("target_arl0", "目标 ARL₀", hard=(10, 5000, True, True), warn=(50, 2000)),
        _p("n_paths", "自助法路径数", 2000, kind="int", hard=(200, 20000, True, True)),
        _p("seed", "随机种子", 1, kind="int", hard=(0, 2 ** 31 - 1, True, True)),
        _p("smooth", "时间平滑", when=lambda a: False),
    ],
    "resolve_extra": _ml_extra,
    "drivable": _ml_drivable,
    "summarize": _ml_summary,
    "check": _ml_check,
    "catalog_note": "method 为方法库里的机器学习方法（knn、kde、isolation_forest、svdd、autoencoder、rf_contrast、kernel_pca 等），"
                    "params 为这种方法自己的参数（不给的用方法默认值）。",
}

SPECS = {"rules_arl": RULES_ARL, "forecast": FORECAST, "explain_alarm": EXPLAIN_ALARM, "ml_monitor": ML_MONITOR}
