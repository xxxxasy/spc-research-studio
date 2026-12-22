"""数据体检与实证建议的网页接口（纯函数，便于测试）。

  /api/health/check    {dataset, columns?, time_col?, label_col?, max_lag?}
                       → {input, metrics, checks, plots, meta, interpretation, advice, ai_summary}
  /api/health/confirm  {dataset?, columns?, time_col?, label_col?, meta?, choices:{rules, preprocess, charts, outcome}}
                       → 把这次采纳的建议存成一条案例（$SPC_LAB_HOME/cases.jsonl）
  /api/health/cases    {action: "list" | "clear" | "delete", id?} → 案例库
  /api/health/terms    {} → SPC 术语表与规则清单

time_col / label_col 不传表示按列名自动识别，传 "" 表示不用。建议分两层：明确的规则（advice_rules）在前，
案例满 10 条后本机 kNN 元学习器（meta_learner）参与。全部在本机计算，不联网；
ai_summary 是给“问 AI 补充”按钮用的精简摘要（只有统计量和建议编号，没有原始数据），由网页决定是否发送。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List

import numpy as np

from . import advice_rules, health, interpret, meta_learner
from .api import InputError, _dataset, _num, field_name


def _opt_col(req: Dict[str, Any], key: str) -> Any:
    v = req.get(key)
    if v is None:
        return None
    if not isinstance(v, str):
        raise InputError(f"{field_name(key)}须为列名", field=key)
    return v


def _run(req: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(req, dict):
        raise InputError("请求格式不对")
    ds = _dataset(req)
    cols = req.get("columns")
    if cols is not None and (not isinstance(cols, list) or not all(isinstance(c, str) for c in cols)):
        raise InputError("要体检的数值列须为列名列表", field="columns")
    try:
        return health.check_dataset(ds, cols or None, _opt_col(req, "time_col"), _opt_col(req, "label_col"),
                                    _num(req, "max_lag", health.MAX_LAG, 1, 50, int))
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名


def jsonable(v: Any) -> Any:
    """把 numpy 数值换成 Python 数值，把 NaN / ∞ 换成 None（浏览器的 JSON 解析不接受 NaN）。"""
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, np.ndarray):
        return jsonable(v.tolist())
    return v


def _labels(res: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """kNN 推荐项的显示名：规则编号 → 规则标题（规则未触发时也能显示），图名 → 图库标题。"""
    out: Dict[str, Dict[str, str]] = {}
    titles = advice_rules.chart_titles()
    for k, t in titles.items():
        out[k] = {"zh": t, "en": k}
    for k, (zh, en) in advice_rules.CC_CHARTS.items():
        out.setdefault(k, {"zh": zh, "en": en})
    for rid in advice_rules.RULE_INDEX:
        out.setdefault(rid, advice_rules.rule_title(rid, res))
    return out


def _ai_summary(res: Dict[str, Any], advice: Dict[str, Any]) -> Dict[str, Any]:
    m = res["meta"]
    keep = ("n", "p", "missing_rate", "outlier_rate", "max_abs_skew", "max_abs_kurt", "frac_nonnormal", "max_abs_r1",
            "frac_autocorr", "frac_trend", "frac_unit_root", "frac_changepoint", "max_shift_sd", "cond", "max_abs_corr",
            "n_pc90", "frac_count", "frac_binary", "overdispersed", "has_label", "fault_rate", "first_fault",
            "has_subgroups", "phase1_len")
    return {"meta": {k: (round(m[k], 4) if isinstance(m.get(k), float) else m.get(k)) for k in keep},
            "checks": [{"key": c["key"], "status": c["status"], "value": c["value"]["zh"]} for c in res["checks"]],
            "rules": [a["id"] for a in advice["rules"]], "knn": [it["key"] for it in advice.get("knn", [])],
            "plan": advice.get("plan"),
            "question": "请在这些规则建议之外，补充对该数据做 SPC 实证分析时可能遗漏的预处理、对比方法或评价方式，并说明理由。"}


def check(req: Dict[str, Any]) -> Dict[str, Any]:
    res = _run(req)
    rules = advice_rules.evaluate(res)
    try:  # 文献知识库提炼出的规则（至少两篇文献支持；没提炼过时为空）
        from . import knowledge
        rules += knowledge.evaluate_derived(res)
    except Exception:
        pass
    advice = meta_learner.recommend(res["meta"], rules, labels=_labels(res))
    advice["plan"] = advice_rules.plan(res, rules)
    advice["categories"] = {k: {"zh": v[0], "en": v[1]} for k, v in advice_rules.CATEGORIES.items()}
    advice["cards_available"] = bool(advice_rules.load_cards())
    interp = interpret.health(res, advice)
    health.note_excluded(interp, res.get("excluded_cols") or [])
    metrics = {k: res[k] for k in ("n_rows", "dim", "columns", "complete_rows", "per_column", "missing", "multivariate",
                                   "time", "label", "phase1", "constant", "near_constant")}
    return jsonable({"input": res["input"], "auto": res["auto"], "excluded_cols": res.get("excluded_cols") or [],
                     "status": res["status"], "metrics": metrics,
                     "checks": res["checks"], "plots": res["plots"], "meta": res["meta"], "interpretation": interp,
                     "advice": advice, "ai_summary": _ai_summary(res, advice)})


def confirm(req: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(req, dict):
        raise InputError("请求格式不对")
    choices = req.get("choices")
    if not isinstance(choices, dict):
        raise InputError("请给出要采纳的建议（choices）")
    meta = req.get("meta")
    name = ""
    if not isinstance(meta, dict) or not meta_learner.clean_meta(meta):
        res = _run(req)
        meta, name = res["meta"], res["input"]["name"]
    else:
        try:
            name = _dataset(req).name if req.get("dataset") else ""
        except InputError:
            name = ""
    try:
        case = meta_learner.add_case(meta, choices, dataset=name)
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    return {"case": jsonable(case), "n_cases": len(meta_learner.load_cases()), "min_cases": meta_learner.MIN_CASES}


def cases(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    action = req.get("action", "list")
    if action == "clear":
        n = meta_learner.clear_cases()
        return {"cleared": n, "cases": [], "n_cases": 0, "min_cases": meta_learner.MIN_CASES}
    if action == "delete":
        cid = req.get("id")
        if not isinstance(cid, str) or not cid.isalnum():
            raise InputError("请给出要删除的案例编号")
        if not meta_learner.delete_case(cid):
            raise InputError("找不到这条案例")
    elif action != "list":
        raise InputError("不认识的操作：案例库只支持查看、清空和删除一条")
    cs: List[Dict[str, Any]] = meta_learner.load_cases()
    limit = _num(req, "limit", 200, 1, 5000, int)
    return {"cases": list(reversed(cs))[:limit], "n_cases": len(cs), "min_cases": meta_learner.MIN_CASES,
            "path": str(meta_learner.cases_path())}


def terms(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return {"terms": interpret.term_table(), "rules": advice_rules.catalog(),
            "cards": list(advice_rules.load_cards().values())}


ROUTES: Dict[str, Any] = {
    "/api/health/check": check,
    "/api/health/confirm": confirm,
    "/api/health/cases": cases,
    "/api/health/terms": terms,
}
