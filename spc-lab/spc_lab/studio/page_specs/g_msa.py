"""AI 操作页面：“多元与测量系统”页（data-tab = msa）上要填参数、点运行的功能。

页面在 static/msa.js（表单、请求构造函数 msaRequest、运行函数 msaRun），窗口一侧怎么填写在 static/pagedrive_msa.js。
参数默认值逐项对照 index.html 里 #tab-msa 的输入框（页面刚打开、什么都不改时框里的值）：
- 多元图：分析类型第一项 hotelling；阶段第一项“第二阶段”；参考行数 600；α 0.0027；协方差“样本协方差”；
  剔除轮数 0；主成分数 auto；累计方差目标 0.85
- 量具 R&R：k 6；交互作用并入误差的 p 阈值 0.25；公差、历史过程标准差空着
- 属性一致性：评级类型“名义”；置信水平 0.95
- 类型 1：公差百分比 K 20；研究变异倍数 L 6（下拉框只有 6 和 4）
- 方差分析：交互作用“两两交互”；α 0.05
列（测量值列、零件列……）是数据本身，不当作可补的默认值：必填的列没给时不运行，可选的列没给时页面上选“不用”。
页面上没有输入框的参数（线性研究的置信水平、类型 1 的显著性水平）给了非默认值时改在后台算，并写明原因。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from .. import page_drive as _PD     # 载入本文件时 page_drive 还没执行完：除 _p 外的名字用时再取
from ..page_drive import _p


def PageInputError(msg: str) -> Exception:      # noqa: N802 —— 和 page_drive.PageInputError 同一个异常
    return _PD.PageInputError(msg)


def _fmt(v: Any) -> str:
    return _PD._fmt(v)


def _flat(v: Any) -> Dict[str, Any]:
    return _PD._flat(v)


def _same(a: Any, b: Any) -> bool:
    return _PD._same(a, b)

PAGE = "msa"
TITLE = "多元与测量系统"
API_T2 = "/api/stats/t2"
API_GAGE = "/api/stats/gage"
API_GLM = "/api/stats/glm"
API_NESTED = "/api/stats/gage_nested"
API_ATTR = "/api/stats/attribute"
API_LIN = "/api/stats/gage_linearity"
API_T1 = "/api/stats/gage_type1"

POS = (0, 1e12, False, True)          # 正数（公差、标准差、过程变异）


# ====================================================================== 参数清单
def _hot(a):
    return a.get("method", "hotelling") == "hotelling"


def _pca(a):
    return a.get("method") == "pca"


MV_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("columns", "变量列", kind="column"),
    _p("method", "分析类型", "hotelling", kind="choice",
       choices={"hotelling": "Hotelling T² 多元控制图", "pca": "PCA 监控（T² + SPE）"}),
    _p("phase", "阶段", "phase2", kind="choice",
       choices={"phase2": "第二阶段（前若干行作参考，监控其余各行）", "phase1": "第一阶段（用数据估计并检查）"}),
    _p("ref_rows", "参考数据行数", 600, kind="int", hard=(3, 10 ** 7, True, True), when=lambda a: a.get("phase") == "phase2"),
    _p("alpha", "显著性水平 α", 0.0027, hard=(1e-6, 0.2, True, True), warn=(0.0001, 0.05)),
    _p("cov", "协方差估计", "classic", kind="choice", choices={"classic": "样本协方差", "successive": "相邻差分法"}, when=_hot),
    _p("iterate", "剔除报警点后重算的轮数", 0, kind="int", hard=(0, 10, True, True),
       when=lambda a: _hot(a) and a.get("phase") == "phase1"),
    _p("n_components", "保留主成分数（auto 或正整数）", "auto", kind="auto_int", when=_pca),
    _p("var_target", "自动选择时的累计方差目标", 0.85, hard=(0.5, 0.99, True, True),
       when=lambda a: _pca(a) and str(a.get("n_components", "auto")) in ("auto", "", "None")),
    _p("label", "行标签列", kind="column", when=lambda a: False),
    _p("phase1_rows", "第一阶段只用前几行", kind="int", hard=(4, 10 ** 7, True, True), when=lambda a: False),
]

GAGE_COMMON = [
    _p("dataset", "数据集", kind="dataset"),
    _p("column", "测量值列", kind="column"),
    _p("part", "零件列", kind="column"),
    _p("operator", "操作员列", kind="column"),
    _p("tolerance", "公差（规格上限 − 下限）", hard=POS, when=lambda a: False),
    _p("process_sd", "历史过程标准差", hard=POS, when=lambda a: False),
    _p("k", "研究变异倍数 k", 6.0, hard=(1, 10, True, True), warn=(5.15, 6)),
]
GAGE_PARAMS = GAGE_COMMON + [
    _p("alpha_int", "交互作用并入误差的 p 阈值", 0.25, hard=(0, 1, True, True), warn=(0.05, 0.25)),
]
NESTED_PARAMS = list(GAGE_COMMON)

ATTR_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("column", "评级列", kind="column"),
    _p("sample", "样品列", kind="column"),
    _p("appraiser", "检验员列", kind="column"),
    _p("standard", "标准（参考评级）列", kind="column"),
    _p("ordinal", "评级按有序处理（另给 Kendall 系数）", False, kind="bool"),
    _p("conf", "一致率置信水平", 0.95, hard=(0.5, 0.999, True, True), warn=(0.9, 0.99)),
]

LIN_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("column", "测量值列", kind="column"),
    _p("reference", "参考值列", kind="column"),
    _p("part", "零件列", kind="column"),
    _p("process_var", "过程变异（6σ 或公差）", hard=POS, when=lambda a: False),
    _p("conf", "置信水平", 0.95, hard=(0.5, 0.999, True, True), when=lambda a: False),
]

T1_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("column", "测量值列", kind="column"),
    _p("reference", "参考值（标准件的值）", hard=(-1e15, 1e15, True, True), when=lambda a: False),
    _p("tolerance", "公差", hard=POS, when=lambda a: False),
    _p("lsl", "规格下限", hard=(-1e15, 1e15, True, True), when=lambda a: False),
    _p("usl", "规格上限", hard=(-1e15, 1e15, True, True), when=lambda a: False),
    _p("resolution", "分辨率", hard=(0, 1e12, True, True), when=lambda a: False),
    _p("k_pct", "公差百分比 K", 20.0, hard=(0.1, 100, True, True), warn=(10, 20)),
    _p("width", "研究变异倍数 L", 6.0, hard=(1, 10, True, True), warn=(4, 6)),
    _p("alpha", "偏倚检验的显著性水平", 0.05, hard=(0.001, 0.2, True, True), when=lambda a: False),
]

GLM_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("column", "响应列", kind="column"),
    _p("factors", "因子列", kind="column"),
    _p("interactions", "交互作用", "two", kind="choice", choices={"two": "两两交互", "all": "全部交互", "none": "不含交互"}),
    _p("alpha", "显著性水平 α", 0.05, hard=(0.001, 0.2, True, True), warn=(0.01, 0.1)),
]


# ====================================================================== 补默认值之后再整理：必填的列、列表、开关、相互约束
def _need(a: Dict[str, Any], names: List[tuple]) -> None:
    """必填的数据集和列：没给时不运行（页面会自己猜一列，那就不是用户说的了）。"""
    for name, label in [("dataset", "数据集（dataset）")] + names:
        v = a.get(name)
        if v in (None, "") or (isinstance(v, list) and not v):
            raise PageInputError(f"没有指明{label}，这一步没有运行")


def _str_list(a: Dict[str, Any], full: Dict[str, Any], name: str, label: str) -> None:
    v = a.get(name)
    if isinstance(v, str):
        v = [x.strip() for x in v.replace("，", ",").split(",") if x.strip()]
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise PageInputError(f"{label}须是列名的列表")
    if len(set(v)) != len(v):
        raise PageInputError(f"{label}里有重复的列")
    full[name] = v


def _bool(v: Any, label: str) -> bool:
    if isinstance(v, bool):
        return v
    if v in (0, 1, "0", "1", "true", "false", "True", "False"):
        return str(v).lower() in ("1", "true")
    raise PageInputError(f"{label}须为是或否，收到的是“{v}”")


def _mv_extra(a, full, used, warns):
    _need(a, [("columns", "变量列（columns）")])
    _str_list(a, full, "columns", "变量列")
    nc = full.get("n_components")
    if _pca(full) and nc not in (None, "", "auto"):
        try:
            n = float(str(nc).strip())
        except ValueError:
            raise PageInputError(f"保留主成分数须为正整数或 auto，收到的是“{nc}”")
        if n != int(n) or n < 1:
            raise PageInputError(f"保留主成分数 = {_fmt(nc)} 没法计算：须为正整数（且小于变量数），这一步没有运行")
        if n >= len(full["columns"]):
            raise PageInputError(f"保留主成分数 = {int(n)} 没法计算：须小于变量数 {len(full['columns'])}（要留出 SPE 的残差），这一步没有运行")
        full["n_components"] = int(n)


def _gage_extra(a, full, used, warns):
    _need(a, [("column", "测量值列（column）"), ("part", "零件列（part）")])


def _nested_extra(a, full, used, warns):
    _need(a, [("column", "测量值列（column）"), ("part", "零件列（part）"), ("operator", "操作员列（operator）")])


def _attr_extra(a, full, used, warns):
    _need(a, [("column", "评级列（column）"), ("sample", "样品列（sample）"), ("appraiser", "检验员列（appraiser）")])
    full["ordinal"] = _bool(full.get("ordinal", False), "评级按有序处理")


def _lin_extra(a, full, used, warns):
    _need(a, [("column", "测量值列（column）"), ("reference", "参考值列（reference）")])


def _t1_extra(a, full, used, warns):
    _need(a, [("column", "测量值列（column）")])
    if full.get("reference") is None:
        raise PageInputError("没有给参考值（标准件的值，reference），这一步没有运行")
    tol, lsl, usl = full.get("tolerance"), full.get("lsl"), full.get("usl")
    if tol is None and (lsl is None or usl is None):
        raise PageInputError("没有给公差（tolerance），也没有同时给规格下限和上限，这一步没有运行")
    if tol is None and lsl is not None and usl is not None and not usl > lsl:
        raise PageInputError(f"规格上限 {_fmt(usl)} 须大于规格下限 {_fmt(lsl)}，这一步没有运行")


def _glm_extra(a, full, used, warns):
    _need(a, [("column", "响应列（column）"), ("factors", "因子列（factors）")])
    _str_list(a, full, "factors", "因子列")


# ====================================================================== 页面能不能填
def _lin_drivable(p):
    if p.get("conf") is not None and abs(float(p["conf"]) - 0.95) > 1e-12:
        return "“多元与测量系统”页的线性与偏倚研究没有置信水平的输入框（固定 95%）"
    return None


def _t1_drivable(p):
    if p.get("alpha") is not None and abs(float(p["alpha"]) - 0.05) > 1e-12:
        return "“多元与测量系统”页的类型 1 研究没有显著性水平的输入框（固定 0.05）"
    if float(p.get("width", 6)) not in (4.0, 6.0):
        return f"“多元与测量系统”页的研究变异倍数 L 只能选 6 或 4，不能填 {_fmt(p.get('width'))}"
    return None


# ====================================================================== 核对页面实际发出的请求
def _check_with_sets(list_names=()):
    """同名参数逐项核对；列表参数（变量列、因子列）按集合比：页面多选框按数据集里列的顺序读出，和 AI 给的先后可能不同。"""
    def check(params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
        req = req if isinstance(req, dict) else {}
        bad = []
        for k in list_names:
            if params.get(k) is not None and k in req and sorted(map(str, params[k])) != sorted(map(str, req[k] or [])):
                bad.append(f"{k} 要 {params[k]}，页面上是 {req[k]}")
        fr = _flat({k: v for k, v in req.items() if k not in list_names})
        for k, v in _flat({k: v for k, v in params.items() if k not in list_names}).items():
            if v is None or k not in fr:
                continue
            if not _same(v, fr[k]):
                bad.append(f"{k} 要 {_fmt(v)}，页面上是 {_fmt(fr[k])}")
        return bad
    return check


# ====================================================================== 结果 → 给 AI 的精简结果 + 一句话
def _headline(r: Dict[str, Any]) -> str:
    it = r.get("interpretation")
    if isinstance(it, dict):
        z = it.get("zh") if isinstance(it.get("zh"), dict) else it
        return str((z or {}).get("headline") or "")
    return ""


def _num(v: Any, d: int = 4) -> str:
    """和页面表格一样的写法：整数原样，其余保留 d 位小数（页面 fmt 的规则）。"""
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "—"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) < 1e15):
        return str(int(v))
    if abs(v) < 1e-3 and v != 0 or abs(v) >= 1e15:
        return f"{v:.3e}"
    return f"{v:.{d}f}"


def _pv(p: Any) -> str:
    if p is None:
        return "p = —"
    return "p < 0.001" if p < 0.001 else f"p = {p:.4f}"


def _pct(v: Any, d: int = 2) -> str:
    return "—" if v is None else f"{v:.{d}f}%"


def _used(req: Dict[str, Any], keys) -> Dict[str, Any]:
    return {k: req.get(k) for k in keys if req.get(k) not in (None, "")}


def _mv_summary(req: Dict[str, Any], r: Dict[str, Any]):
    names = r.get("names") or req.get("columns") or []
    vars_ = "、".join(map(str, names))
    ph2 = r.get("ref_rows") is not None
    flagged = r.get("flagged") or []
    out = {"method": r.get("method"), "phase": r.get("phase") or req.get("phase"), "variables": names, "n": r.get("n"),
           "m": r.get("m"), "ref_rows": r.get("ref_rows"), "alpha": r.get("alpha"), "dataset_name": r.get("dataset_name"),
           "interpretation": r.get("interpretation"), "used_settings": _used(req, (
               "dataset", "columns", "method", "phase", "ref_rows", "alpha", "cov", "iterate", "n_components", "var_target",
               "label", "phase1_rows"))}
    if r.get("method") == "pca":
        cs = r.get("counts") or {}
        mon = [f for f in flagged if not ph2 or f.get("i", 0) >= (r.get("ref_rows") or 0)]
        first = mon[0] if mon else None
        out.update({"n_components": r.get("k"), "explained_cumulative": r.get("achieved_var"),
                    "ucl_t2": r.get("ucl_t2"), "ucl_t2_ref": r.get("ucl_t2_ref"), "ucl_spe": r.get("ucl_spe"),
                    "counts": cs, "first_alarm_label": first.get("label") if first else None,
                    "first_alarm_in": ([x for x, on in (("T²", first.get("in_t2")), ("SPE", first.get("in_spe"))) if on]
                                       if first else None),
                    "alarms_first_10": [{"label": f.get("label"), "t2": f.get("t2"), "spe": f.get("spe"),
                                         "in_t2": f.get("in_t2"), "in_spe": f.get("in_spe"),
                                         "top_spe_var": ((f.get("top_spe") or [{}])[0]).get("var"),
                                         "top_t2_var": ((f.get("top_t2") or [{}])[0]).get("var")} for f in mon[:10]]})
        seg = cs.get("monitor") if ph2 else cs.get("ref")
        seg = seg or {}
        head = (f"在“{TITLE}”页做了 PCA 监控（{vars_}，保留 {r.get('k')} 个主成分，"
                + (f"第二阶段，前 {r.get('ref_rows')} 行作参考" if ph2 else f"第一阶段，{r.get('m')} 行")
                + f"，α={_fmt(r.get('alpha'))}）：")
        where = "监控数据中" if ph2 else ""
        if first:
            body = (f"{where}第 {first.get('label')} 行第一次报警（{'、'.join(out['first_alarm_in'])} 超限），"
                    f"{'监控段 ' if ph2 else ''}T² 超限 {seg.get('t2', 0)} 个、SPE 超限 {seg.get('spe', 0)} 个")
        else:
            body = f"{where}没有报警点"
        out["first_alarm_point"] = out["first_alarm_label"]
        return out, head + body
    # Hotelling T²
    if ph2:
        first = r.get("first_new_label")
    else:
        first = flagged[0].get("label") if flagged else None
    out.update({"ucl_phase1": r.get("ucl_phase1"), "ucl_phase2": r.get("ucl_phase2"), "cov": r.get("cov"),
                "n_flagged": r.get("n_flagged"), "n_flagged_ref": r.get("n_flagged_ref"), "n_flagged_new": r.get("n_flagged_new"),
                "first_alarm_label": first, "first_alarm_point": first, "removed_points": len(r.get("removed") or []),
                "mean_share": dict(zip(names, r.get("mean_share") or [])) if r.get("mean_share") else None,
                "alarms_first_10": [{"label": f.get("label"), "t2": f.get("t2"),
                                     "top_var": ((f.get("top") or [{}])[0]).get("var"),
                                     "top_share": ((f.get("top") or [{}])[0]).get("share")} for f in flagged[:10]]})
    head = (f"在“{TITLE}”页画了 Hotelling T² 图（{vars_}；"
            + (f"第二阶段，前 {r.get('ref_rows')} 行作参考" if ph2 else f"第一阶段，{r.get('m')} 行")
            + f"，α={_fmt(r.get('alpha'))}）：")
    if ph2:
        body = (f"监控数据中第 {first} 行第一次报警，监控段共 {r.get('n_flagged_new')} 个报警点（参考段 {r.get('n_flagged_ref')} 个）"
                if first is not None else f"监控数据中没有报警点（参考段 {r.get('n_flagged_ref')} 个）")
    else:
        body = f"第 {first} 行第一次报警，共 {r.get('n_flagged')} 个报警点" if first is not None else "没有报警点"
        if r.get("removed"):
            body += f"（迭代剔除了 {len(r['removed'])} 个点）"
    return out, head + body


def _gage_line(kind: str, req: Dict[str, Any], r: Dict[str, Any]) -> str:
    cols = f"{req.get('column')}，零件 {req.get('part')}" + (f"，操作员 {req.get('operator')}" if req.get("operator") else "，只有一名操作员")
    if req.get("tolerance") not in (None, ""):
        cols += f"，公差 {_fmt(req.get('tolerance'))}"
    line = (f"在“{TITLE}”页做了{kind}（{cols}）：量具 R&R 的 %研究变异 = {_pct(r.get('pct_study_grr'))}，"
            f"%贡献 = {_pct(r.get('pct_contrib_grr'))}")
    if r.get("pct_tol_grr") is not None:
        line += f"，%公差 = {_pct(r.get('pct_tol_grr'))}"
    line += f"，可区分类别数 ndc = {r.get('ndc') if r.get('ndc') is not None else '—'}"
    return line


def _gage_out(req, r, keys):
    comps = [{"source": c.get("source"), "var": c.get("var"), "pct_contribution": c.get("pct_contribution"),
              "pct_study_var": c.get("pct_study_var"), "pct_tolerance": c.get("pct_tolerance")} for c in r.get("components") or []]
    return {"pct_study_grr": r.get("pct_study_grr"), "pct_contrib_grr": r.get("pct_contrib_grr"), "pct_tol_grr": r.get("pct_tol_grr"),
            "ndc": r.get("ndc"), "components": comps, "anova": r.get("anova"), "k": r.get("k"), "tolerance": r.get("tolerance"),
            "interpretation": r.get("interpretation"), "used_settings": _used(req, keys)}


def _gage_summary(req, r):
    out = _gage_out(req, r, ("dataset", "column", "part", "operator", "tolerance", "process_sd", "k", "alpha_int"))
    out.update({"n_parts": r.get("n_parts"), "n_operators": r.get("n_operators"), "replicates": r.get("replicates"),
                "interaction_kept": r.get("interaction_kept"), "p_interaction": r.get("p_interaction"),
                "by_operator": r.get("by_operator")})
    line = _gage_line("交叉型量具 R&R", req, r)
    if r.get("n_operators", 1) > 1 and r.get("p_interaction") is not None:
        line += ("；操作员 × 零件交互作用 " + _pv(r.get("p_interaction"))
                 + ("，保留在模型里" if r.get("interaction_kept") else "，已并入重复性"))
    return out, line


def _nested_summary(req, r):
    out = _gage_out(req, r, ("dataset", "column", "part", "operator", "tolerance", "process_sd", "k"))
    out.update({"n_operators": r.get("n_operators"), "parts_per_operator": r.get("parts_per_operator"),
                "replicates": r.get("replicates"), "crossed_like": r.get("crossed_like"), "operator_means": r.get("operator_means")})
    line = _gage_line("嵌套型量具 R&R", req, r)
    if r.get("crossed_like"):
        line += "；数据看起来像交叉设计（每名操作员测了同样的零件），页面上提醒了改用交叉型"
    return out, line


def _kappa(k: Optional[Dict[str, Any]]) -> Optional[float]:
    return ((k or {}).get("overall") or {}).get("kappa")


def _attr_summary(req, r):
    out = {"appraisers": r.get("appraisers"), "n_samples": len(r.get("samples") or []), "trials": r.get("trials"),
           "categories": r.get("categories"), "ordinal": r.get("ordinal"), "conf": r.get("conf"),
           "within": [{"appraiser": w.get("label"), "pct": w.get("pct"), "ci": w.get("ci"),
                       "kappa": _kappa((r.get("kappa_within") or {}).get(w.get("label")))} for w in r.get("within") or []],
           "vs_standard": [{"appraiser": w.get("label"), "pct": w.get("pct"), "ci": w.get("ci"),
                            "kappa": _kappa((r.get("kappa_vs_standard") or {}).get(w.get("label")))}
                           for w in r.get("vs_standard") or []] or None,
           "between": ({"pct": r["between"].get("pct"), "ci": r["between"].get("ci"), "kappa": _kappa(r.get("kappa_between"))}
                       if r.get("between") else None),
           "all_vs_standard": ({"pct": r["all_vs_standard"].get("pct"), "ci": r["all_vs_standard"].get("ci"),
                                "kappa": _kappa(r.get("kappa_all_vs_standard"))} if r.get("all_vs_standard") else None),
           "kendall_between": r.get("kendall_between"), "interpretation": r.get("interpretation"),
           "used_settings": _used(req, ("dataset", "column", "sample", "appraiser", "standard", "ordinal", "conf"))}
    cols = f"评级 {req.get('column')}，样品 {req.get('sample')}，检验员 {req.get('appraiser')}" + \
        (f"，标准 {req.get('standard')}" if req.get("standard") else "")
    bits = []
    if out["between"]:
        bits.append(f"检验员之间一致率 {_pct(out['between']['pct'])}（Fleiss κ = {_num(out['between']['kappa'])}）")
    if out["all_vs_standard"]:
        bits.append(f"全部检验员与标准一致率 {_pct(out['all_vs_standard']['pct'])}（κ = {_num(out['all_vs_standard']['kappa'])}）")
    if not bits and out["within"]:
        bits.append("检验员自身一致率 " + "、".join(f"{w['appraiser']} {_pct(w['pct'])}" for w in out["within"]))
    if not bits and out["vs_standard"]:
        bits.append("与标准一致率 " + "、".join(f"{w['appraiser']} {_pct(w['pct'])}" for w in out["vs_standard"]))
    line = (f"在“{TITLE}”页做了属性一致性分析（{cols}；{len(r.get('appraisers') or [])} 名检验员 × "
            f"{out['n_samples']} 个样品 × {r.get('trials')} 次）：" + ("；".join(bits) if bits else _headline(r)))
    return out, line


def _lin_summary(req, r):
    g = r.get("regression") or {}
    ba = r.get("bias_avg") or {}
    out = {"n": r.get("n"), "references": r.get("references"), "process_var": r.get("process_var"),
           "regression": {k: g.get(k) for k in ("intercept", "slope", "se_slope", "p_slope", "p_intercept", "s", "r2", "df")},
           "linearity": r.get("linearity"), "pct_linearity": r.get("pct_linearity"), "bias_avg": ba,
           "per_reference": r.get("per_reference"), "interpretation": r.get("interpretation"),
           "used_settings": _used(req, ("dataset", "column", "reference", "part", "process_var"))}
    line = (f"在“{TITLE}”页做了量具线性与偏倚研究（测量值 {req.get('column')}，参考值 {req.get('reference')}，"
            f"{len(r.get('references') or [])} 个参考值）：偏倚对参考值的斜率 = {_num(g.get('slope'), 5)}（{_pv(g.get('p_slope'))}），"
            f"%线性 = {_pct(r.get('pct_linearity'))}；平均偏倚 = {_num(ba.get('bias'), 5)}（{_pv(ba.get('p'))}）")
    if ba.get("pct_bias") is not None:
        line += f"，%偏倚 = {_pct(ba.get('pct_bias'))}"
    return out, line


def _t1_summary(req, r):
    out = {k: r.get(k) for k in ("n", "reference", "tolerance", "k_pct", "width", "mean", "sd", "study_var", "bias", "t", "p",
                                 "bias_significant", "Cg", "Cgk", "pct_var_repeat", "pct_var_repeat_bias", "pct_resolution")}
    out["interpretation"] = r.get("interpretation")
    out["used_settings"] = _used(req, ("dataset", "column", "reference", "tolerance", "lsl", "usl", "resolution", "k_pct", "width"))
    line = (f"在“{TITLE}”页做了类型 1 量具研究（{req.get('column')}，参考值 {_fmt(req.get('reference'))}，公差 {_fmt(r.get('tolerance'))}，"
            f"K = {_fmt(r.get('k_pct'))}%，L = {_fmt(r.get('width'))}，{r.get('n')} 次测量）：Cg = {_num(r.get('Cg'))}，"
            f"Cgk = {_num(r.get('Cgk'))}；偏倚 = {_num(r.get('bias'))}（{_pv(r.get('p'))}）")
    return out, line


def _glm_summary(req, r):
    rows = [a for a in r.get("table") or [] if a.get("p") is not None]
    out = {"response": r.get("response"), "factors": r.get("factors"), "n": r.get("n"), "df_error": r.get("df_error"),
           "s": r.get("s"), "r2": r.get("r2"), "r2_adj": r.get("r2_adj"), "r2_pred": r.get("r2_pred"),
           "anova": [{"source": a.get("source"), "df": a.get("df"), "f": a.get("f"), "p": a.get("p"),
                      "significant": a.get("significant")} for a in r.get("table") or []],
           "tukey_groups": {e.get("factor"): (e.get("tukey") or {}).get("groups") for e in r.get("effects") or [] if e.get("tukey")},
           "interpretation": r.get("interpretation"),
           "used_settings": _used(req, ("dataset", "column", "factors", "interactions", "alpha"))}
    inter = {"two": "两两交互", "all": "全部交互", "none": "不含交互"}.get(str(req.get("interactions")), str(req.get("interactions")))
    terms = "；".join(f"{a.get('source')} {_pv(a.get('p'))}" for a in rows)
    line = (f"在“{TITLE}”页做了方差分析（{r.get('response')} ~ {' + '.join(map(str, r.get('factors') or []))}，{inter}，"
            f"α={_fmt(req.get('alpha'))}）：{terms}；R² = {_pct(100 * r['r2'] if r.get('r2') is not None else None, 1)}")
    return out, line


# ====================================================================== 说明
def _spec(title_what, api, params, **kw):
    d = {"page": PAGE, "title": TITLE, "api": api, "params": params, "what": title_what}
    d.update(kw)
    return d


SPECS = {
    "multivariate_chart": _spec("多元控制图", API_T2, MV_PARAMS, resolve_extra=_mv_extra, summarize=_mv_summary,
                                check=_check_with_sets(("columns",)),
                                catalog_note="columns 给 2 列以上数值列；第二阶段默认前 600 行作参考（行数要少于数据集行数，"
                                             "不够时请按用户的意思给 ref_rows，或改用 phase1）。"),
    "gauge_rr": _spec("交叉型量具 R&R", API_GAGE, GAGE_PARAMS, resolve_extra=_gage_extra, summarize=_gage_summary,
                      check=_check_with_sets(),
                      catalog_note="column、part 必填；operator 不给时按只有一名操作员算；tolerance、process_sd 不给时页面上空着。"),
    "gauge_nested": _spec("嵌套型量具 R&R", API_NESTED, NESTED_PARAMS, resolve_extra=_nested_extra, summarize=_nested_summary,
                          check=_check_with_sets()),
    "attribute_agreement": _spec("属性一致性分析", API_ATTR, ATTR_PARAMS, resolve_extra=_attr_extra, summarize=_attr_summary,
                                 check=_check_with_sets()),
    "gauge_linearity": _spec("量具线性与偏倚研究", API_LIN, LIN_PARAMS, resolve_extra=_lin_extra, summarize=_lin_summary,
                             drivable=_lin_drivable, check=_check_with_sets(),
                             catalog_note="页面上没有置信水平的输入框（固定 95%），给了别的 conf 会改在后台算。"),
    "gauge_type1": _spec("类型 1 量具研究", API_T1, T1_PARAMS, resolve_extra=_t1_extra, summarize=_t1_summary,
                         drivable=_t1_drivable, check=_check_with_sets(),
                         catalog_note="reference 必填；tolerance 不给时须同时给 lsl 和 usl。width 页面上只能选 6 或 4；"
                                      "页面上没有偏倚检验的 alpha（固定 0.05）。"),
    "anova_glm": _spec("方差分析", API_GLM, GLM_PARAMS, resolve_extra=_glm_extra, summarize=_glm_summary,
                       check=_check_with_sets(("factors",)), catalog_note="factors 给 1–3 个因子列。"),
}
