"""AI 操作页面：可解释性设计页、定义统计量页（方法设计），以及几个主要生成文字或查资料的页面。

窗口一侧怎么填、怎么点写在 static/pagedrive_explain.js。各参数的默认值都对照过页面刚打开、什么都不改时输入框里的值：
- 可解释性设计页（static/explainability.js 的 explainInit）：统计量第一项是 Hotelling T²（stat = mahal(x)），
  变量个数 p = 4，相关 ρ = 0.5；数据来源“模拟”，长度 200，故障开始 τ = 101，偏移 δ = 1.5，种子 1，偏移变量只勾 x1；
  目标 ARL₀ 200；分解方法“自动”，控制限 h 空着；模型“变量注意力预测器”，训练轮数 800（换成稀疏自编码器时页面改成 1500），
  时间平滑 λ = 1，组 Lasso 强度 γ = 0.3；诊断的确认窗口 30，冷启动不勾。
- 定义统计量页（static/method.js 的 methodInit）：写法“公式”，变量个数 1，报警方向“单侧上限”，参数表空着，
  一句话说明、说明、LaTeX 公式空着（“新建”按钮之后的样子）。
- 文献知识库页“问知识库”（knowledge.js）、研究笔记本“新建研究方案”（notebook.js，路线默认“自动判断”）、绘图页（diagram.js）。
页面上没有对应输入框、或页面的做法和工具不一样的功能（report_draft、paper_autofill、plan_from_text，以及上面几页里
页面填不了的参数），drivable 返回原因，调用方改在后台算并写明。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .. import page_drive as PD
from ..page_drive import _p

# page_drive 载入 page_specs 时，PageInputError、_fmt、_same 还没定义（在载入之后才定义），所以用到时再取


def PageInputError(msg: str) -> Exception:   # noqa: N802 —— 用法同异常类：raise PageInputError(…)
    return PD.PageInputError(msg)


def _fmt(v: Any) -> str:
    return PD._fmt(v)


def _same(a: Any, b: Any) -> bool:
    return PD._same(a, b)

# ====================================================================== 可解释性设计页
# 页面上“统计量”下拉框里的常见统计量（与 explainability.js 的 XPL_PRESETS 一致）
XPL_PRESETS = [
    ("T2", "Hotelling T²（当前观测）", "stat = mahal(x)"),
    ("MEWMA", "MEWMA（λ = 0.2）", "param lam = 0.2\nz = lam*x + (1-lam)*z_prev\nstat = mahal(z)"),
    ("SS", "白化后的平方和（逐变量 EWMA）", "param lam = 0.2\nz = lam*square(white(x)) + (1-lam)*z_prev\nstat = sum(z)"),
    ("MAX", "最大标准化偏离 max|wⱼ|", "stat = max(abs(white(x)))"),
]
XPL_CLASS = {"additive": "精确可加", "quadratic": "二次型（精确求和）", "approx_additive": "近似可加", "general": "不可直接相加"}
DECOMP_METHODS = {"auto": "自动（按检查结果）", "additive": "直接按变量拆分", "quadratic": "二次型分解", "myt": "MYT 分解",
                  "shapley": "Shapley 值"}
MODELS = {"attn_pred": "变量注意力预测器", "sparse_ae": "组 Lasso 稀疏输入自编码器"}
MODEL_PARAMS = ("epochs", "smooth", "group_lasso")
PAGE_XPL = "可解释性设计"


def norm_formula(s: Any) -> str:
    """公式比较用：去掉每行首尾空白、行内多余空格和空行。"""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in str(s or "").replace("\r", "").split("\n")]
    return "\n".join(ln for ln in lines if ln)


def preset_of(text: Any) -> Optional[Tuple[str, str, str]]:
    n = norm_formula(text)
    return next((p for p in XPL_PRESETS if norm_formula(p[2]) == n), None)


def _sim(a: Dict[str, Any]) -> bool:
    return ((a.get("data") or {}).get("source") or "sim") == "sim"


def _never(a: Dict[str, Any]) -> bool:
    return False


_DEFN = [
    _p("method_id", "已保存的统计量编号", kind="text", when=_never),
    _p("text", "统计量公式", kind="text", when=_never),
    _p("kind", "写法", kind="choice", choices={"formula": "公式写法"}, when=_never),
]


def _dimcorr(when=None):
    return [_p("dim", "变量个数 p", 4, kind="int", hard=(2, 20, True, True), warn=(2, 10), when=when),
            _p("corr", "变量间相关 ρ（模拟用）", 0.5, hard=(-1, 0.95, False, True), warn=(-0.5, 0.95), when=when)]


_DATA = [
    _p("data.source", "数据来源", "sim", kind="choice", choices={"sim": "模拟", "dataset": "我的数据集"}),
    _p("data.length", "长度", 200, kind="int", hard=(20, 1500, True, True), when=_sim),
    _p("data.tau", "故障开始 τ", 101, kind="int", hard=(1, 1500, True, True), when=_sim),
    _p("data.delta", "偏移大小 δ（σ）", 1.5, hard=(-10, 10, True, True), warn=(-5, 5), when=_sim),
    _p("data.seed", "随机种子", 1, kind="int", hard=(0, 2 ** 31 - 1, True, True), when=_sim),
    _p("data.shift_vars", "在哪些变量上偏移", [0], kind="list", when=_sim),
    _p("data.dataset", "数据集", kind="dataset", when=_never),
    _p("data.columns", "变量列", kind="column", when=_never),
    _p("data.phase1", "第一阶段行数", kind="int", hard=(20, 5000, True, True), when=_never),
]


def _arl0(hard=(2, 1e5, True, True), warn=(50, 2000)):
    return _p("arl0", "目标 ARL₀", 200, hard=hard, warn=warn)


def _used_set(used: List[Dict[str, Any]], name: str, value: Any, text: str, label: Optional[str] = None) -> None:
    for u in used:
        if u["name"] == name:
            u["value"], u["text"] = value, text
            if label:
                u["label"] = label
            return
    used.append({"name": name, "label": label or name, "value": value, "text": text})


def _var_names(idx: List[int]) -> str:
    return "、".join(f"x{j + 1}" for j in idx) if idx else "不偏移"


def _extra_defn(args: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    """统计量：给了已保存的编号用它（页面选它时变量个数跟着它）；都没给时是页面第一项 Hotelling T²。"""
    mid = args.get("method_id")
    if mid not in (None, ""):
        if not isinstance(mid, str):
            raise PageInputError("已保存的统计量编号须为文字（如 custom_xxx）")
        full.pop("text", None)
        if args.get("dim") is None:
            try:
                from .. import method_api
                m = method_api._get(mid)
                d = int(m.get("dim") or 1)
                if d >= 2:
                    full["dim"] = d
                    _used_set(used, "dim", d, f"{d}（这个统计量的变量个数）", "变量个数 p")
            except Exception:   # noqa: BLE001 —— 编号不对：页面上会说明
                pass
        return
    text = args.get("text")
    if text in (None, ""):
        full["text"] = XPL_PRESETS[0][2]
        used.insert(0, {"name": "text", "label": "统计量", "value": XPL_PRESETS[0][2], "text": XPL_PRESETS[0][1]})
    elif not isinstance(text, str):
        raise PageInputError("统计量公式须为文字（每行“名字 = 表达式”，最后一行 stat = …）")
    full["kind"] = "formula"


def _check_corr(full: Dict[str, Any]) -> None:
    p, corr = full.get("dim"), full.get("corr")
    if isinstance(p, int) and isinstance(corr, (int, float)) and p > 1 and corr <= -0.9 / (p - 1):
        raise PageInputError(f"变量间相关 ρ = {_fmt(corr)} 没法计算：{p} 个变量等相关时 ρ 须大于 {_fmt(round(-0.9 / (p - 1), 4))}"
                             "（协方差矩阵才正定），这一步没有运行")


def _extra_data(args: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    d = full.get("data") or {}
    if d.get("source", "sim") == "sim":
        p = full.get("dim") if isinstance(full.get("dim"), int) else 4
        sv = d.get("shift_vars")
        if not isinstance(sv, list) or not all(isinstance(j, int) and not isinstance(j, bool) for j in sv) \
                or len(set(sv)) != len(sv):
            raise PageInputError("偏移变量须为不重复的变量下标列表（0 表示 x1），这一步没有运行")
        bad = [j for j in sv if not 0 <= j < p]
        if bad:
            raise PageInputError(f"偏移变量须在 x1–x{p} 里选（下标 0–{p - 1}），收到 {bad}，这一步没有运行")
        d["shift_vars"] = sorted(sv)          # 页面上按 x1、x2… 的顺序勾
        if (args.get("data") or {}).get("shift_vars") is None:
            _used_set(used, "data.shift_vars", sv, _var_names(sv), "在哪些变量上偏移")
        T, tau = d.get("length"), d.get("tau")
        if isinstance(T, int) and isinstance(tau, int) and tau > T:
            src = "（页面默认）" if (args.get("data") or {}).get("tau") is None else ""
            raise PageInputError(f"故障开始 τ = {tau}{src}大于长度 {T}，没法计算：τ 须在 [1, {T}] 内，这一步没有运行")
        _check_corr(full)
    else:
        if not d.get("dataset"):
            raise PageInputError("数据来源是数据集时要说明用哪一个数据集（data.dataset），这一步没有运行")
        cols = d.get("columns")
        if cols is None:
            used.append({"name": "data.columns", "label": "变量列", "value": None, "text": "页面自动勾选的测量列（最多 6 个）"})
        elif not isinstance(cols, list) or not 2 <= len(cols) <= 20 or len(set(map(str, cols))) != len(cols) \
                or not all(isinstance(c, str) for c in cols):
            raise PageInputError("变量列须为 2–20 个不重复的列名，这一步没有运行")


def _cmp(items: List[Tuple[str, Any, Any]]) -> List[str]:
    bad = []
    for label, want, got in items:
        if want is None:
            continue
        if isinstance(want, list) and isinstance(got, list):
            same = len(want) == len(got) and all(_same(a, b) for a, b in zip(want, got))
        else:
            same = _same(want, got)
        if not same:
            bad.append(f"{label} 要 {_fmt(want) if not isinstance(want, list) else want}，页面上是 "
                       f"{_fmt(got) if not isinstance(got, list) else got}")
    return bad


def _cmp_defn(params: Dict[str, Any], req: Dict[str, Any]) -> List[Tuple[str, Any, Any]]:
    if params.get("method_id"):
        return [("method_id", params["method_id"], req.get("method_id"))]
    got = norm_formula(req.get("text")) if req.get("method_id") is None else f"已保存的 {req.get('method_id')}"
    return [("统计量公式", norm_formula(params.get("text")), got)]


def _cmp_data(params: Dict[str, Any], req: Dict[str, Any]) -> List[Tuple[str, Any, Any]]:
    d, r = params.get("data") or {}, req.get("data") or {}
    out = [("data.source", d.get("source", "sim"), r.get("source", "sim"))]
    if d.get("source", "sim") == "sim":
        out += [(f"data.{k}", d.get(k), r.get(k)) for k in ("length", "tau", "delta", "seed", "shift_vars")]
        out += [("dim", params.get("dim"), req.get("dim")), ("corr", params.get("corr"), req.get("corr"))]
    else:
        out += [(f"data.{k}", d.get(k), r.get(k)) for k in ("dataset", "phase1")]
        if d.get("columns") is not None:     # 页面按数据集里的列顺序勾，顺序不比
            out.append(("data.columns", sorted(d["columns"]), sorted(r.get("columns") or [])))
    return out


def _first_alarm_text(alarms: List[int], data: Dict[str, Any]) -> str:
    if not alarms:
        return "没有报警点"
    a0 = alarms[0]
    sim = (data or {}).get("source", "sim") == "sim"
    unit = (f"第 {a0} 个点" if sim else f"第 {a0} 行") + "第一次报警"
    tau = (data or {}).get("tau") if sim else None
    if tau and a0 < tau:
        unit += "（在故障开始之前，是误报）"
    elif tau:
        unit += f"（故障开始后第 {a0 - tau + 1} 个点）"
    return unit


def _count_text(alarms: List[int], cap: int = 20) -> str:
    n = len(alarms or [])
    return f"至少 {n} 个报警点（页面只列前 {cap} 个）" if n >= cap else f"共 {n} 个报警点"


def _brief_alarms(at: List[Dict[str, Any]], k: int = 3) -> List[Dict[str, Any]]:
    out = []
    for a in (at or [])[:k]:
        out.append({key: a.get(key) for key in ("t", "contrib", "share", "top", "total") if key in a})
    return out


def sum_check(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    meth = {m.get("key"): m for m in r.get("methods") or [] if isinstance(m, dict)}
    rec = (meth.get(r.get("default_method")) or {}).get("label") or r.get("default_method")
    res = {k: r.get(k) for k in ("class", "memoryless", "p", "errors", "default_method", "verdict", "name") if k in r}
    res["methods"] = [{"key": m.get("key"), "label": m.get("label"), "exact": m.get("exact")} for m in meth.values()]
    res["used_settings"] = {k: req.get(k) for k in ("method_id", "text", "dim", "corr") if req.get(k) is not None}
    name = r.get("name") or req.get("name") or req.get("method_id") or "统计量"
    line = (f"在“{PAGE_XPL}”页检查了统计量“{name}”（p = {r.get('p', req.get('dim'))}）："
            f"{XPL_CLASS.get(r.get('class'), r.get('class'))}，{'只看当前观测' if r.get('memoryless') else '带记忆'}；"
            f"推荐的分解方法：{rec}")
    return res, line


def sum_decompose(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    res = {k: r.get(k) for k in ("names", "method", "label", "exact", "h", "h_note", "alarms", "max_residual", "data",
                                 "check", "n_perm", "order") if r.get(k) is not None}
    res["at_alarm_first_3"] = _brief_alarms(r.get("at_alarm"))
    res["used_settings"] = {k: req.get(k) for k in ("method_id", "text", "dim", "corr", "data", "method", "arl0", "h")
                            if req.get(k) is not None}
    alarms = r.get("alarms") or []
    lab = r.get("label") or DECOMP_METHODS.get(r.get("method"), r.get("method"))
    first = _first_alarm_text(alarms, r.get("data"))
    at = (r.get("at_alarm") or [{}])[0] if alarms else {}
    top = f"，贡献最大的是 {'、'.join(at.get('top') or [])}" if at.get("top") else ""
    hsrc = "你给的" if req.get("h") not in (None, "") else "近似"
    ex = "" if ("精确" in str(lab) or "近似" in str(lab)) else f"，{'精确' if r.get('exact') else '近似'}"
    line = (f"在“{PAGE_XPL}”页按变量分解了统计量（{lab}{ex}）：{first}{top}；"
            f"{_count_text(alarms)}；控制限 h = {_fmt(r.get('h'))}（{hsrc}）")
    return res, line


def sum_model(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    w = r.get("weights") or {}
    res = {k: r.get(k) for k in ("model", "title", "names", "h", "arl0", "alarms", "n_train", "epochs", "epochs_run",
                                 "n_holdout", "data", "h_note") if r.get(k) is not None}
    res["at_alarm_first_3"] = _brief_alarms(r.get("at_alarm"))
    res["weights"] = {k: v for k, v in w.items() if k in ("kind", "input_norm", "pruned", "attention", "effective")}
    res["used_settings"] = {k: req.get(k) for k in ("model", "params", "dim", "corr", "data", "arl0") if req.get(k) is not None}
    alarms = r.get("alarms") or []
    at = (r.get("at_alarm") or [{}])[0] if alarms else {}
    top = f"，贡献最大的是 {'、'.join(at.get('top') or [])}" if at.get("top") else ""
    pruned = f"；被组 Lasso 剪掉的变量：{'、'.join(w.get('pruned'))}" if w.get("pruned") else ""
    ep = r.get("epochs_run", r.get("epochs"))
    line = (f"在“{PAGE_XPL}”页训练了{MODELS.get(r.get('model'), r.get('model'))}（实际训练 {ep} 轮，训练样本 {r.get('n_train')} 个），"
            f"控制限 h = {_fmt(r.get('h'))}（按目标 ARL₀ {_fmt(r.get('arl0'))} 校准）：{_first_alarm_text(alarms, r.get('data'))}{top}；"
            f"{_count_text(alarms)}{pruned}")
    return res, line


def sum_diagnosis(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    ev = r.get("events") or []
    res = {k: r.get(k) for k in ("method", "title", "names", "h", "h_note", "coldstart", "data") if r.get(k) is not None}
    res["n_alarms"] = len(r.get("alarms") or [])
    res["alarms_first_20"] = (r.get("alarms") or [])[:20]
    res["events_first_10"] = [{k: e.get(k) for k in ("t", "text", "type", "vars", "top3", "credible_set", "library_action")
                               if k in e} for e in ev[:10]]
    if r.get("library") is not None:
        res["library"] = r.get("library")
    res["used_settings"] = {k: req.get(k) for k in ("method", "dim", "corr", "data", "arl0", "h", "coldstart", "m_confirm")
                            if req.get(k) is not None}
    alarms = r.get("alarms") or []
    first = _first_alarm_text(alarms, r.get("data"))
    diag = f"，诊断：{ev[0].get('text')}" if ev and ev[0].get("text") else ""
    lib = f"；故障库里有 {len(r['library'])} 类故障" if isinstance(r.get("library"), list) else ""
    n = len(alarms)
    line = (f"在“{PAGE_XPL}”页用“{r.get('title') or r.get('method')}”监控并诊断（控制限 h = {_fmt(r.get('h'))}）："
            f"{first}{diag}；共 {n} 个报警点{lib}")
    return res, line


def drv_check(p: Dict[str, Any]) -> Optional[str]:
    if p.get("param_values"):
        return "“可解释性设计”页没有填统计量参数值（param_values）的输入框"
    return None


def drv_decompose(p: Dict[str, Any]) -> Optional[str]:
    why = drv_check(p)
    if why:
        return why
    if p.get("n_perm") is not None:
        return "“可解释性设计”页没有 Shapley 排列个数（n_perm）的输入框"
    if p.get("order") is not None:
        return "AI 工具没有给 MYT 变量顺序的写法，页面上的顺序框按页面的写法填"
    return None


def drv_model(p: Dict[str, Any]) -> Optional[str]:
    extra = sorted(set((p.get("params") or {})) - set(MODEL_PARAMS))
    if extra:
        return "“可解释性设计”页的模型只能填训练轮数、时间平滑 λ 和组 Lasso 强度 γ，没有这些参数的输入框：" + "、".join(extra)
    return None


def drv_diag(p: Dict[str, Any]) -> Optional[str]:
    if p.get("params"):
        return "“可解释性设计”页没有填诊断统计量自己参数（params）的输入框"
    return None


def chk_check(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    return _cmp(_cmp_defn(params, req) + [("dim", params.get("dim"), req.get("dim")),
                                          ("corr", params.get("corr"), req.get("corr"))])


def chk_decompose(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    return _cmp(_cmp_defn(params, req) + _cmp_data(params, req) +
                [("method", params.get("method"), req.get("method")), ("arl0", params.get("arl0"), req.get("arl0")),
                 ("h", params.get("h"), req.get("h"))])


def chk_model(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    pp, rp = params.get("params") or {}, req.get("params") or {}
    items = [("model", params.get("model"), req.get("model")), ("arl0", params.get("arl0"), req.get("arl0"))]
    items += [(f"params.{k}", pp.get(k), rp.get(k)) for k in MODEL_PARAMS]
    return _cmp(items + _cmp_data(params, req))


def chk_diag(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    items = [("method", params.get("method"), req.get("method")), ("arl0", params.get("arl0"), req.get("arl0")),
             ("h", params.get("h"), req.get("h")), ("coldstart", bool(params.get("coldstart")), bool(req.get("coldstart")))]
    if params.get("coldstart"):
        items.append(("m_confirm", params.get("m_confirm"), req.get("m_confirm")))
    return _cmp(items + _cmp_data(params, req))


def _extra_check(args, full, used, warns):
    _extra_defn(args, full, used, warns)
    _check_corr(full)


def _extra_decompose(args, full, used, warns):
    _extra_defn(args, full, used, warns)
    _extra_data(args, full, used, warns)


def _extra_model(args, full, used, warns):
    pp = full.get("params")
    if pp is not None and not isinstance(pp, dict):
        raise PageInputError("模型参数须为 {参数名: 数值}")
    if full.get("model") == "attn_pred" and (args.get("params") or {}).get("group_lasso") is not None:
        raise PageInputError("变量注意力预测器没有“组 Lasso 强度 γ”这个参数（它只属于稀疏输入自编码器），这一步没有运行")
    if full.get("model") == "attn_pred" and isinstance(pp, dict):
        pp.pop("group_lasso", None)
    _extra_data(args, full, used, warns)


def _extra_diag(args, full, used, warns):
    if not isinstance(full.get("method"), str) or not full["method"]:
        raise PageInputError("请说明用哪一个带诊断功能的统计量（method；可用的见 diagnosis_methods）")
    if not isinstance(full.get("coldstart"), bool):
        raise PageInputError("冷启动故障库（coldstart）须为是或否")
    _extra_data(args, full, used, warns)


_IS_SPARSE = lambda a: a.get("model") == "sparse_ae"   # noqa: E731
_IS_ATTN = lambda a: a.get("model", "attn_pred") == "attn_pred"   # noqa: E731

SPECS: Dict[str, Dict[str, Any]] = {
    "interpret_check": {
        "page": "explain", "title": PAGE_XPL, "api": "/api/interpret/check", "what": "可分解性检查",
        "params": _DEFN + _dimcorr() + [_p("param_values", "参数值", kind="object", when=_never)],
        "resolve_extra": _extra_check, "drivable": drv_check, "check": chk_check, "summarize": sum_check,
        "catalog_note": "统计量：method_id（已保存的多元统计量）或 text（公式）；都不给时用页面第一项 Hotelling T²（stat = mahal(x)）。",
    },
    "interpret_decompose": {
        "page": "explain", "title": PAGE_XPL, "api": "/api/interpret/decompose", "what": "按变量分解",
        "params": _DEFN + _dimcorr(_sim) + _DATA + [
            _p("method", "分解方法", "auto", kind="choice", choices=DECOMP_METHODS),
            _arl0(), _p("h", "控制限 h（不给 = 近似）", hard=(-1e12, 1e12, True, True)),
            _p("n_perm", "Shapley 排列个数", kind="int", when=_never),
            _p("param_values", "参数值", kind="object", when=_never)],
        "resolve_extra": _extra_decompose, "drivable": drv_decompose, "check": chk_decompose, "summarize": sum_decompose,
        "catalog_note": "data：{source: sim, length, tau, delta, seed, shift_vars: [变量下标，0 = x1]} 或 {source: dataset, dataset, "
                        "columns, phase1}；统计量写法同 interpret_check。",
    },
    "interpret_model": {
        "page": "explain", "title": PAGE_XPL, "api": "/api/interpret/model", "what": "训练可解释网络",
        "params": [_p("model", "模型", "attn_pred", kind="choice", choices=MODELS),
                   _p("params.epochs", "训练轮数", 800, kind="int", hard=(50, 20000, True, True), warn=(100, 5000), when=_IS_ATTN),
                   _p("params.epochs", "训练轮数", 1500, kind="int", hard=(50, 20000, True, True), warn=(100, 5000), when=_IS_SPARSE),
                   _p("params.smooth", "时间平滑 λ（1 = 不平滑）", 1.0, hard=(0, 1, False, True), warn=(0.05, 1)),
                   _p("params.group_lasso", "组 Lasso 强度 γ", 0.3, hard=(0, 10, True, True), warn=(0, 2), when=_IS_SPARSE)]
        + _dimcorr(_sim) + _DATA + [_arl0()],
        "resolve_extra": _extra_model, "drivable": drv_model, "check": chk_model, "summarize": sum_model,
        "catalog_note": "params 只能有 epochs（默认 attn_pred 800、sparse_ae 1500）、smooth、group_lasso（只对 sparse_ae）；data 写法同 interpret_decompose。",
    },
    "fault_diagnosis": {
        "page": "explain", "title": PAGE_XPL, "api": "/api/interpret/diagnosis", "what": "报警诊断",
        "params": [_p("method", "带诊断的统计量", kind="text", when=_never),
                   _p("coldstart", "冷启动故障库", False, kind="bool"),
                   _p("m_confirm", "确认窗口长度", 30, kind="int", hard=(5, 500, True, True), when=lambda a: a.get("coldstart") is True),
                   _p("h", "控制限 h（不给 = 按 ARL₀ 校准）", hard=(0, 1e6, False, True)),
                   _p("params", "统计量参数", kind="object", when=_never)]
        + _dimcorr(_sim) + _DATA + [_arl0(hard=(10, 2000, True, True), warn=(50, 1000))],
        "resolve_extra": _extra_diag, "drivable": drv_diag, "check": chk_diag, "summarize": sum_diagnosis,
        "catalog_note": "method 用 diagnosis_methods 列出的键（来自本机插件）；data 写法同 interpret_decompose。",
    },
}

# ====================================================================== 定义统计量页（方法设计）
PAGE_M = "定义统计量"
DIRECTIONS = {"upper": "单侧上限：Sₜ > h", "two_sided": "双侧：|Sₜ| > h"}
_FORMULA = [
    _p("text", "公式", kind="text", when=_never),
    _p("kind", "写法", kind="choice", choices={"formula": "公式写法"}, when=_never),
    _p("direction", "报警方向", "upper", kind="choice", choices=DIRECTIONS),
    _p("dim", "变量个数 p（1 = 单变量）", 1, kind="int", hard=(1, 20, True, True)),
    _p("params", "参数表", kind="params", when=_never),
    _p("corr", "模拟用的变量间相关", kind="number", when=_never),
    _p("init", "初值", kind="object", when=_never),
]


def norm_params(v: Any) -> List[Dict[str, Any]]:
    """参数表：{名字: 默认值} 或 [{name, default, min, max, label}] → 列表（页面参数表的写法）。"""
    if v in (None, "", [], {}):
        return []
    if isinstance(v, dict):
        v = [{"name": k, "default": x} for k, x in v.items()]
    if not isinstance(v, list) or len(v) > 30:
        raise PageInputError("参数须为参数表：{名字: 默认值} 或 [{name, default, min, max, label}]")
    out = []
    for p in v:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip():
            raise PageInputError("参数表里每一项须有参数名 name")
        q = {"name": p["name"].strip()}
        for k in ("default", "min", "max"):
            if p.get(k) not in (None, ""):
                x = p[k]
                if isinstance(x, bool) or not isinstance(x, (int, float)):
                    try:
                        x = float(str(x))
                    except ValueError:
                        raise PageInputError(f"参数 {q['name']} 的{ {'default': '默认值', 'min': '最小', 'max': '最大'}[k]}须为数字")
                q[k] = x
        if p.get("label"):
            q["label"] = str(p["label"])
        out.append(q)
    return out


def _extra_formula(args, full, used, warns, need_name=False):
    if not isinstance(full.get("text"), str) or not full["text"].strip():
        raise PageInputError("缺少公式：每行“名字 = 表达式”，最后一行 stat = …，这一步没有运行")
    if args.get("kind") not in (None, "formula"):
        raise PageInputError("只能用公式写法（kind=formula）；代码写法须用户自己在“定义统计量”页填写")
    full["kind"] = "formula"
    full["params"] = norm_params(full.get("params"))
    if need_name and (not isinstance(full.get("name"), str) or not full["name"].strip()):
        raise PageInputError("请填写名称（name），这一步没有运行")
    tex = full.get("formula_tex")
    if isinstance(tex, str):
        full["formula_tex"] = [t.strip() for t in tex.split("\n") if t.strip()]
    elif tex is not None and not isinstance(tex, list):
        raise PageInputError("formula_tex 须为 LaTeX 公式（每行一个）")


def drv_formula(p: Dict[str, Any]) -> Optional[str]:
    if p.get("init"):
        return "“定义统计量”页没有填初值的输入框（初值请写在公式里：init 名字 = 初值）"
    c = p.get("corr")
    if c is not None and not _same(c, 0.5):
        return "“定义统计量”页没有模拟相关系数的输入框（页面试运行固定用 ρ = 0.5）"
    return None


def _pcmp(want: List[Dict[str, Any]], got: Any) -> Tuple[Any, Any]:
    g = {str(x.get("name")): x.get("default") for x in got} if isinstance(got, list) else {}
    w = {x["name"]: x.get("default") for x in want}
    return (sorted(w.items()), sorted((k, g.get(k)) for k in g)) if w or g else (None, None)


def chk_formula(params: Dict[str, Any], req: Dict[str, Any], keys=("direction", "dim")) -> List[str]:
    items = [("公式", norm_formula(params.get("text")), norm_formula(req.get("text"))),
             ("kind", "formula", req.get("kind"))]
    items += [(k, params.get(k), req.get(k)) for k in keys]
    bad = _cmp(items)
    w, g = _pcmp(params.get("params") or [], req.get("params"))
    if w is not None and [(a, b) for a, b in w] != [(a, b) for a, b in g] and \
            not (len(w) == len(g) and all(a[0] == b[0] and _same(a[1], b[1]) for a, b in zip(w, g))):
        bad.append(f"参数表要 {dict(w)}，页面上是 {dict(g)}")
    return bad


def chk_save(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    bad = chk_formula(params, req)
    if req.get("id"):
        bad.append(f"页面在编辑已保存的统计量 {req.get('id')}，保存会覆盖它（这个工具只能新建）")
    bad += _cmp([("名称", (params.get("name") or "").strip(), (req.get("name") or "").strip()),
                 ("一句话说明", (params.get("description") or "").strip(), (req.get("description") or "").strip()),
                 ("说明", (params.get("notes") or "").strip(), (req.get("notes") or "").strip())])
    if params.get("formula_tex"):
        bad += _cmp([("LaTeX 公式", "\n".join(params["formula_tex"]), "\n".join(req.get("formula_tex") or []))])
    return bad


def sum_validate(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    res = {k: r.get(k) for k in ("ok", "errors", "warnings", "params", "family", "dim", "needs_incontrol", "latex",
                                 "missing_params", "direction", "h_hi", "seconds") if k in r}
    ic, oc = r.get("ic_summary") or {}, r.get("oc_summary") or {}
    res["ic_summary"] = {k: ic.get(k) for k in ("n", "T", "mean", "sd", "median", "q95", "q99", "max") if k in ic}
    res["oc_summary"] = {k: oc.get(k) for k in ("shift", "tau", "mean", "sd", "median", "q95", "q99") if k in oc}
    res["used_settings"] = {k: req.get(k) for k in ("text", "params", "direction", "dim") if k in req}
    kind = "多元" if (req.get("dim") or 1) > 1 else "单变量"
    if not r.get("ok"):
        line = f"在“{PAGE_M}”页验证了公式统计量（{kind}）：没通过——" + "；".join(str(e) for e in (r.get("errors") or [])[:3])
        return res, line
    line = (f"在“{PAGE_M}”页验证了公式统计量（{kind}，{'双侧' if req.get('direction') == 'two_sided' else '单侧上限'}）："
            f"试运行通过（{ic.get('n')} 条在控路径 × {ic.get('T')} 步）；在控时 99% 分位 {_fmt(round(ic.get('q99', 0), 4))}，"
            f"偏移 {_fmt(oc.get('shift'))}σ 后中位数 {_fmt(round(oc.get('median', 0), 4))}")
    if r.get("warnings"):
        line += "；提醒：" + "；".join(str(w) for w in r["warnings"][:2])
    return res, line


def sum_save(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    m = r.get("method") or {}
    res = {"method": {k: m.get(k) for k in ("id", "name", "kind", "dim", "family", "direction", "description", "params",
                                            "latex") if m.get(k) not in (None, "", [])},
           "chart_spec": r.get("chart_spec"),
           "note": "已新建并登记到控制图库：把 chart_spec 放进 run_arl_study 的 charts 即可按同一 ARL₀ 校准比较"}
    ps = "，".join(f"{p.get('name')}={_fmt(p.get('default'))}" for p in m.get("params") or [])
    kind = f"多元 p = {m.get('dim')}" if m.get("family") == "multivariate" else "单变量"
    line = f"在“{PAGE_M}”页把“{m.get('name')}”保存到了控制图库（编号 {m.get('id')}，{kind}" + (f"，参数 {ps}" if ps else "") + "）"
    return res, line


def sum_methods_text(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    from .. import method_api
    try:
        name = method_api._get(req.get("id")).get("name")
    except Exception:   # noqa: BLE001
        name = req.get("id")
    res = {k: r.get(k) for k in ("zh", "en", "equations", "target_arl0") if k in r}
    zh, en = str(r.get("zh") or ""), str(r.get("en") or "")
    line = (f"在“{PAGE_M}”页为“{name}”生成了方法章节草稿（中文约 {len(zh)} 字、英文约 {len(en.split())} 词，"
            f"{len(r.get('equations') or [])} 个公式；控制限一段按目标 ARL₀ = {_fmt(r.get('target_arl0'))} 写）")
    return res, line


def drv_methods_text(p: Dict[str, Any]) -> Optional[str]:
    if not p.get("id"):
        return "“定义统计量”页只能为已保存的统计量生成方法章节（控制图库列表里的“生成方法章节”按钮），没保存的公式没有这个按钮"
    if p.get("calibration"):
        return "“定义统计量”页的“生成方法章节”没有填校准结果（calibration）的地方"
    return None


def _extra_save(args, full, used, warns):
    _extra_formula(args, full, used, warns, need_name=True)


SPECS.update({
    "validate_formula_statistic": {
        "page": "method", "title": PAGE_M, "api": "/api/method/validate", "what": "验证公式统计量",
        "params": _FORMULA, "resolve_extra": _extra_formula, "drivable": drv_formula, "check": chk_formula,
        "summarize": sum_validate,
        "catalog_note": "text 必填；params 可写 {名字: 默认值} 或 [{name, default, min, max, label}]（页面上的参数表）。",
    },
    "save_formula_statistic": {
        "page": "method", "title": PAGE_M, "api": "/api/method/save", "what": "保存公式统计量",
        "params": _FORMULA + [_p("name", "名称", kind="text", when=_never),
                              _p("description", "一句话说明", kind="text", when=_never),
                              _p("notes", "说明", kind="text", when=_never),
                              _p("formula_tex", "LaTeX 公式", kind="text", when=_never)],
        "resolve_extra": _extra_save, "drivable": drv_formula, "check": chk_save, "summarize": sum_save,
        "catalog_note": "text、name 必填；只能新建（同名会报错，不覆盖）；保存在这台电脑上。",
    },
    "methods_section_text": {
        "page": "method", "title": PAGE_M, "api": "/api/method/methods_text", "what": "生成方法章节",
        "params": [_p("id", "已保存的统计量编号", kind="text", when=_never),
                   _p("calibration", "校准结果", kind="object", when=_never)],
        "drivable": drv_methods_text, "summarize": sum_methods_text,
        "check": lambda params, req: _cmp([("id", params.get("id"), req.get("id"))]),
        "catalog_note": "页面上只能用已保存的统计量（id）；给 text 或 calibration 时在后台算。",
    },
})

# ====================================================================== 文字和资料类页面
def _need_text(key: str, msg: str):
    def run(args, full, used, warns):
        v = full.get(key)
        if not isinstance(v, str) or not v.strip():
            raise PageInputError(msg)
    return run


def sum_kn(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    loc = r.get("local") or {}
    cards = [c.get("id") for c in r.get("cards") or [] if isinstance(c, dict)]
    res = {"question": r.get("question"), "answer": loc.get("text"), "cards": r.get("cards"),
           "cited": loc.get("cited"), "no_match": loc.get("no_match", False)}
    q = str(req.get("question") or "")
    q = q if len(q) <= 40 else q[:40] + "…"
    if loc.get("no_match") or not cards:
        line = f"在“文献知识库”页本地回答了“{q}”：知识库里没有能回答这个问题的内容"
    else:
        line = (f"在“文献知识库”页本地回答了“{q}”：依据 {len(cards)} 张最相关的卡片（{'、'.join(cards[:5])}），"
                f"引用了 {len(loc.get('cited') or [])} 张")
    return res, line


PLAN_KINDS = {"auto": "自动判断", "general": "通用 SPC 路线", "causal": "因果效应路线"}


def sum_nb(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    e = r.get("entry") or {}
    res = {"entry": {k: e.get(k) for k in ("kind", "topic", "plan_kind", "content", "claims") if k in e},
           "note": "只生成了模板，没有存进笔记本；页面上的编辑区里是这份草稿，用户改好后点“保存”才会保存"}
    n = len([v for v in (e.get("content") or {}).values() if v])
    line = (f"在“研究笔记本”页按主题“{e.get('topic')}”生成了研究方案模板（{PLAN_KINDS.get(e.get('plan_kind'), e.get('plan_kind'))}，"
            f"{n} 节内容），还没有保存")
    return res, line


def sum_diagram(req: Dict[str, Any], r: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    res = {k: r.get(k) for k in ("title", "warnings", "errors", "direction", "theme") if k in r}
    res["n_nodes"], res["n_edges"] = len(r.get("nodes") or []), len(r.get("edges") or [])
    res["n_groups"] = len(r.get("groups") or [])
    line = f"在“绘图”页排好了图：{res['n_nodes']} 个节点、{res['n_edges']} 条箭头" + \
           (f"、{res['n_groups']} 个分组" if res["n_groups"] else "")
    if r.get("warnings"):
        line += "；提醒：" + "；".join(str(w) for w in r["warnings"][:3])
    return res, line


def _always(reason: str):
    return lambda params: reason


R_REPORT = ("“报告与项目”页的草稿是从各页“加入报告”的结果整理的，页面上没有输入 items 的地方；"
            "AI 给的结果只能在后台写成草稿文字")
R_PAPER = ("“论文初稿”页的“自动填入”会把段落直接写进并保存打开着的论文，输入也取自各页最近的结果；"
           "这个工具只生成段落、不保存，所以在后台算")
R_PLAN = ("没有页面用规则从方案文字抽取模拟设计：“定义统计量 / 复现论文”页的上传入口要读文件并调用你配置的 AI，"
          "和这个工具（只按规则、不调 AI）不同")

SPECS.update({
    "knowledge_ask": {
        "page": "knowledge", "title": "文献知识库", "api": "/api/knowledge/ask", "what": "知识库问答",
        "params": [_p("question", "问题", kind="text", when=_never)],
        "resolve_extra": _need_text("question", "question 须为一句问题（文字），这一步没有运行"),
        "summarize": sum_kn,
        "check": lambda params, req: _cmp([("问题", str(params.get("question") or "").strip(),
                                            str(req.get("question") or "").strip()), ("mode", "local", req.get("mode"))]),
        "catalog_note": "在“问知识库”里点“本地回答”（不调 AI）。",
    },
    "notebook_plan_template": {
        "page": "notebook", "title": "研究笔记本", "api": "/api/notebook/template", "what": "研究方案模板",
        "params": [_p("topic", "研究主题", kind="text", when=_never),
                   _p("plan_kind", "模板路线", "auto", kind="choice", choices=PLAN_KINDS)],
        "resolve_extra": _need_text("topic", "请给研究主题（topic），这一步没有运行"),
        "summarize": sum_nb,
        "check": lambda params, req: _cmp([("研究主题", str(params.get("topic") or "").strip(), str(req.get("topic") or "").strip()),
                                           ("plan_kind", params.get("plan_kind"), req.get("plan_kind"))]),
        "catalog_note": "在“新建研究方案”里填主题、点“按模板生成”；生成的草稿留在编辑区，不保存。",
    },
    "diagram_check": {
        "page": "diagram", "title": "绘图", "api": "/api/diagram", "what": "检查路线图写法",
        "params": [_p("text", "图的内容", kind="text", when=_never)],
        "resolve_extra": _need_text("text", "图的文字是空的：请给流程图 / 技术路线图的文字（每行一句），这一步没有运行"),
        "summarize": sum_diagram,
        "check": lambda params, req: _cmp([("图的内容", str(params.get("text") or "").strip(), str(req.get("text") or "").strip())]),
        "catalog_note": "把文字填进“绘图”页的编辑框并排图；编辑框里原来的文字可以在页面上一键恢复。",
    },
    "report_draft": {"page": "report", "title": "报告与项目", "api": "/api/report/draft", "params": [],
                     "drivable": _always(R_REPORT), "agent": False, "catalog_note": "这一项总在后台算：" + R_REPORT},
    "paper_autofill": {"page": "paper", "title": "论文初稿", "api": "/api/paper/autofill", "params": [],
                       "drivable": _always(R_PAPER), "agent": False, "catalog_note": "这一项总在后台算：" + R_PAPER},
    "plan_from_text": {"page": "method", "title": PAGE_M, "api": "/api/method/plan_upload", "params": [],
                       "drivable": _always(R_PLAN), "agent": False, "catalog_note": "这一项总在后台算：" + R_PLAN},
})

__all__ = ["SPECS", "XPL_PRESETS", "norm_formula", "preset_of", "norm_params"]
