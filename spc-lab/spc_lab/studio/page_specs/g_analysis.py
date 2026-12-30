"""AI 操作页面：“统计分析”页（data-tab="analysis"，页面在 static/analysis.js，结果显示一部分在 static/quality.js）。

七个工具都在这一页上做：先在“分析”下拉框里选好分析，再填数据集、列和各项设置，点“计算”。
窗口那一边怎么填、怎么点在 static/pagedrive_analysis.js。

默认值都对照页面核对过（index.html 里 tab-analysis 的输入框、analysis.js 的 TEST_FORM 和 analysisRequest）：
- 置信水平 0.95（anConf、anCapConf、anTolConf）；备择假设“不等于（双侧）”；方差“不假定相等”；比例检验“精确二项检验”
- 假设值：换检验时页面填 TEST_FORM 的 h0Default，没有就填 0（μ₀ 0、差 0、中位数 0、p₀ 0.5、σ₀ 1）
- 过程能力：子组“单值数据”；组内标准差“默认”（auto）；非正态处理“不变换”；置信区间“双侧区间”；规格限、目标值空着
- 非正态能力：分布“自动”；容差区间：覆盖比例 0.90、置信水平 0.95、双侧、k 因子“精确（Odeh–Owen）”
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from ..page_drive import _p
# page_drive.py 在载入 page_specs 之后才定义 PageInputError 和 _fmt：PageInputError 用时再取，_fmt 照抄一份


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def PageInputError(msg: str) -> Exception:
    """抛 page_drive.PageInputError（没法算、不运行）。"""
    from .. import page_drive
    return page_drive.PageInputError(msg)

PAGE = "analysis"
TITLE = "统计分析"

# ---------------------------------------------------------------- 和页面一样的数字写法（common.js 的 fmt）


def _jsnum(v: float) -> str:
    """JS 里 `${数字}` 的写法：整数不带小数点。"""
    v = float(v)
    if v.is_integer():
        return str(int(v))
    return repr(v)


def jsfmt(v: Any, d: int = 4) -> str:
    """和页面 common.js 的 fmt(v, d) 一样：整数原样；1e5–1e15 之间 10 位有效数字；很大或很小（< 0.001）用 3 位科学计数；
    其余保留 d 位小数。一句话里的数字照这个写，和页面上显示的一致。"""
    if v is None or isinstance(v, bool):
        return "—" if v is None else str(v)
    if not isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, float) and math.isnan(v):
        return "—"
    if isinstance(v, int) or (math.isfinite(v) and float(v).is_integer()):
        return str(int(v))
    a = abs(v)
    if 1e5 <= a < 1e15:
        return _jsnum(float(f"{v:.10g}"))
    if a >= 1e15 or (a < 1e-3 and v != 0):
        m, e = f"{v:.3e}".split("e")
        e = int(e)
        return f"{m}e{'+' if e >= 0 else '-'}{abs(e)}"
    return f"{v:.{d}f}"


# ---------------------------------------------------------------- 共用的参数
def _ds():
    return _p("dataset", "数据集", kind="dataset")


def _col():
    return _p("column", "数据列", kind="column")


def _spec_params(target: bool = True):
    out = [_p("lsl", "规格下限"), _p("usl", "规格上限")]
    if target:
        out.append(_p("target", "目标值"))
    return out


def _sub_params():
    return [_p("subgroup_column", "子组列", kind="column"),
            _p("subgroup_size", "子组大小（每几行一个子组）", kind="int", hard=(2, 1000, True, True), warn=(2, 25))]


WITHIN = {"auto": "默认（单值：平均移动极差；有子组：合并标准差）", "median_mr": "单值：移动极差中位数",
          "rbar": "有子组：平均极差 R̄", "sbar": "有子组：平均标准差 S̄", "pooled": "合并标准差", "mr": "平均移动极差"}
WITHIN_ON_PAGE = ("auto", "median_mr", "rbar", "sbar")
CONF_HARD = (0.5, 0.999, True, True)
CONF_WARN = (0.8, 0.995)


def _conf(label="置信水平", when=None):
    return _p("conf", label, 0.95, hard=CONF_HARD, warn=CONF_WARN, when=when)


def _spec_check(a: Dict[str, Any], need: bool = True) -> None:
    lsl, usl = a.get("lsl"), a.get("usl")
    if need and lsl is None and usl is None:
        raise PageInputError("过程能力至少要给出规格下限 lsl 或规格上限 usl 中的一个，这一步没有运行")
    if lsl is not None and usl is not None and float(lsl) >= float(usl):
        raise PageInputError(f"规格下限 {_fmt(lsl)} 不小于规格上限 {_fmt(usl)}，没法计算，这一步没有运行")


def _sub_extra(args, full, used, warns, *, need: bool = False, note_default: bool = True):
    col, size = args.get("subgroup_column"), args.get("subgroup_size")
    if col and size is not None:
        warns.append(f"同时给了子组列“{col}”和子组大小 {_fmt(size)}：按子组列分组，子组大小没用上")
        full.pop("subgroup_size", None)
    if not col and size is None:
        if need:
            raise PageInputError("合理子组检验要给出子组列 subgroup_column 或子组大小 subgroup_size，这一步没有运行")
        if note_default:
            used.append({"name": "subgroup", "label": "子组", "value": "none", "text": "单值数据（每个值一个子组）"})


def _need_data(args):
    if not args.get("dataset"):
        raise PageInputError("没有指定数据集（dataset），这一步没有运行")
    if not args.get("column"):
        raise PageInputError("没有指定数据列（column），这一步没有运行")


def _subgroup_req(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if p.get("subgroup_column"):
        return {"column": p["subgroup_column"]}
    if p.get("subgroup_size") is not None:
        return {"size": p["subgroup_size"]}
    return None


def _cmp(want: Dict[str, Any], req: Dict[str, Any], strict=()) -> List[str]:
    """want 里每一项和页面请求里同名的值核对；strict 里的项要求请求里也一样（want 是 None 时请求里也须是空）。"""
    bad = []
    for k, v in want.items():
        g = req.get(k) if isinstance(req, dict) else None
        if v is None:
            if k in strict and g not in (None, ""):
                bad.append(f"{k} 应空着，页面上是 {g}")
            continue
        if isinstance(v, bool) or isinstance(g, bool):
            same = bool(v) == bool(g) and isinstance(g, bool)
        elif isinstance(v, (int, float)):
            try:
                same = g is not None and abs(float(g) - float(v)) <= 1e-9 * max(1.0, abs(float(v)))
            except (TypeError, ValueError):
                same = False
        elif isinstance(v, dict):
            same = isinstance(g, dict) and not _cmp(v, g, tuple(v))
        elif isinstance(v, list):
            same = isinstance(g, list) and sorted(str(x) for x in g) == sorted(str(x) for x in v)   # 多选框按页面顺序
        else:
            same = str(g) == str(v)
        if not same:
            bad.append(f"{k} 要 {v}，页面上是 {g}")
    return bad


def _slim(result: Dict[str, Any], drop=()) -> Dict[str, Any]:
    from .. import ai_tools
    return ai_tools._slim(result, tuple(drop) + ("histogram", "plot", "probplot", "charts", "last", "capplot"))


def _headline(result: Dict[str, Any]) -> str:
    it = result.get("interpretation")
    if isinstance(it, dict):
        z = it.get("zh") if isinstance(it.get("zh"), dict) else it
        return str((z or {}).get("headline") or "")
    return ""


def _colname(req, result):
    inp = result.get("input") if isinstance(result.get("input"), dict) else {}
    return inp.get("column") or req.get("column")


# ====================================================================== 正态性检验
NORMALITY_PARAMS = [_ds(), _col()]


def _normality_extra(args, full, used, warns):
    _need_data(args)


def _normality_check(p, req):
    return _cmp({"dataset": p.get("dataset"), "column": p.get("column")}, req)


def _normality_sum(req, result):
    sw, ad = result.get("shapiro_wilk") or {}, result.get("anderson_darling") or {}
    concl = lambda pv: "不像正态分布" if pv < 0.05 else "与正态分布相容"
    parts = []
    if sw.get("error") or sw.get("p") is None:
        parts.append(f"Shapiro-Wilk 没有算出（{sw.get('error') or '—'}）")
    else:
        parts.append(f"Shapiro-Wilk W = {jsfmt(sw.get('W'))}，p = {jsfmt(sw['p'])}（{concl(sw['p'])}）")
    if ad.get("error") or ad.get("p") is None:
        parts.append(f"Anderson-Darling 没有算出（{ad.get('error') or '—'}）")
    else:
        parts.append(f"Anderson-Darling A² = {jsfmt(ad.get('A2'))}，p = {jsfmt(ad['p'])}（{concl(ad['p'])}）")
    d = result.get("describe") or {}
    line = (f"在“统计分析”页做了 {_colname(req, result)} 列的正态性检验（n = {d.get('n')}，α = 0.05）：" + "；".join(parts))
    out = _slim(result)
    out["used_settings"] = {"dataset": req.get("dataset"), "column": req.get("column")}
    return out, line


# ====================================================================== 过程能力
CAP_PARAMS = [_ds(), _col(), *_spec_params(), *_sub_params(),
              _p("within", "组内标准差的估计方法", "auto", kind="choice", choices=WITHIN),
              _p("transform", "非正态处理", "none", kind="choice",
                 choices={"none": "不变换", "boxcox": "Box-Cox 变换", "johnson": "Johnson 变换"}),
              _p("lambda", "Box-Cox λ（空着则自动估计）", hard=(-5, 5, True, True), warn=(-2, 2),
                 when=lambda a: a.get("transform") == "boxcox"),
              _conf("能力指数置信水平"),
              _p("ci_bound", "置信区间", "two", kind="choice", choices={"two": "双侧区间", "lower": "单侧下限"})]


def _cap_extra(args, full, used, warns):
    _need_data(args)
    _spec_check(full)
    _sub_extra(args, full, used, warns)
    if full.get("transform") == "boxcox" and args.get("lambda") is None:
        used.append({"name": "lambda", "label": "Box-Cox λ", "value": None, "text": "自动估计（最大似然）"})
    if full.get("transform") != "boxcox" and args.get("lambda") is not None:
        warns.append(f"λ = {_fmt(args.get('lambda'))} 只在 Box-Cox 变换时用，这次没用上")
        full.pop("lambda", None)


def _within_drivable(p):
    if p.get("within") not in WITHIN_ON_PAGE:
        return (f"“统计分析”页的“组内标准差的估计方法”下拉框里没有“{WITHIN.get(p.get('within'), p.get('within'))}”"
                "（页面上是：默认、移动极差中位数、平均极差 R̄、平均标准差 S̄）")
    return None


def _cap_check(p, req):
    want = {"dataset": p.get("dataset"), "column": p.get("column"), "lsl": p.get("lsl"), "usl": p.get("usl"),
            "target": p.get("target"), "subgroup": _subgroup_req(p), "within": p.get("within"),
            "transform": p.get("transform"), "lambda": p.get("lambda"), "conf": p.get("conf"), "ci_bound": p.get("ci_bound")}
    bad = _cmp(want, req, strict=("lsl", "usl", "target", "subgroup", "lambda"))
    return bad


def _idx_text(pairs, d=3):
    return "，".join(f"{k} = {jsfmt(v, d)}" for k, v in pairs if v is not None)


def _cap_sum(req, result):
    w, o = result.get("within") or {}, result.get("overall") or {}
    idx = _idx_text([("Cp", w.get("Cp")), ("Cpk", w.get("Cpk")), ("Pp", o.get("Pp")), ("Ppk", o.get("Ppk"))])
    ppm = ((result.get("ppm") or {}).get("expected_overall") or {}).get("total")
    sub = result.get("subgroups")
    bits = []
    if sub:
        bits.append(f"{sub.get('count')} 个子组")
    if result.get("boxcox"):
        bits.append(f"Box-Cox λ = {jsfmt(result['boxcox'].get('lambda_used'), 3)}")
    if result.get("johnson"):
        bits.append(f"Johnson {result['johnson'].get('family')} 变换")
    line = (f"在“统计分析”页算了 {_colname(req, result)} 列的过程能力（n = {result.get('n')}"
            + (("，" + "，".join(bits)) if bits else "") + f"）：{idx}"
            + (f"；预期不合格品率（整体）{jsfmt(ppm, 1)} PPM" if ppm is not None else ""))
    out = _slim(result)
    out["used_settings"] = {k: req.get(k) for k in ("dataset", "column", "lsl", "usl", "target", "subgroup", "within",
                                                    "transform", "lambda", "conf", "ci_bound")}
    return out, line


# ====================================================================== 假设检验
TEST_NAMES = {"t_one": "单样本 t 检验", "t_two": "双样本 t 检验", "t_paired": "配对 t 检验",
              "anova": "单因子方差分析（多组均值）", "welch_anova": "Welch 方差分析（多组均值，方差不等）",
              "prop_one": "单比例检验", "prop_two": "双比例检验", "var_one": "单方差检验（卡方）",
              "var_two": "双方差检验（F 与 Levene）", "levene": "等方差检验（多组 Levene）",
              "sign": "符号检验（中位数）", "wilcoxon": "Wilcoxon 符号秩检验", "mann_whitney": "Mann-Whitney 检验（两组）"}
# 和 analysis.js 的 TEST_FORM 一样：哪些检验要两组 / 配对 / 多组、有没有备择假设、假设值叫什么
ALT_TESTS = ("t_one", "t_two", "t_paired", "prop_one", "prop_two", "var_one", "var_two", "sign", "wilcoxon", "mann_whitney")
TWO_GROUP = ("t_two", "var_two", "mann_whitney", "prop_two")
MULTI = ("anova", "levene", "welch_anova")
PAIRED = ("t_paired",)
OPT_PAIRED = ("wilcoxon",)
PROP = ("prop_one", "prop_two")
H0_KEY = {"t_one": "mu0", "t_two": "diff0", "t_paired": "diff0", "prop_one": "p0", "var_one": "sigma0", "sign": "m0",
          "wilcoxon": "m0"}
_t = lambda *names: (lambda a: a.get("test") in names)

TEST_PARAMS = [
    _p("test", "检验", "t_one", kind="choice", choices=TEST_NAMES),
    _ds(), _col(),
    _p("column2", "第 2 列", kind="column"), _p("columns", "各组所在的列", kind="column"),
    _p("by", "分组列", kind="column"),
    _p("alternative", "备择假设", "two-sided", kind="choice",
       choices={"two-sided": "不等于（双侧）", "greater": "大于", "less": "小于"}, when=_t(*ALT_TESTS)),
    _conf(when=lambda a: a.get("test") != "levene"),
    _p("mu0", "假设均值 μ₀", 0.0, when=_t("t_one")),
    _p("diff0", "假设的均值差", 0.0, when=_t("t_two", "t_paired")),
    _p("sigma0", "假设标准差 σ₀", 1.0, hard=(0, 1e12, False, True), when=_t("var_one")),
    _p("m0", "假设中位数", 0.0, when=_t("sign", "wilcoxon")),
    _p("p0", "假设比例 p₀", 0.5, hard=(0, 1, False, False), when=_t("prop_one")),
    _p("equal_var", "假定方差相等", False, kind="bool", when=_t("t_two")),
    _p("method", "比例检验的计算方法", "exact", kind="choice", choices={"exact": "精确二项检验", "normal": "正态近似"},
       when=lambda a: a.get("test") == "prop_one"),
    _p("event", "“事件”对应的值", kind="text"),
    _p("pooled", "双比例检验合并比例", kind="bool", when=lambda a: False),
    _p("summary", "比例检验的汇总数（事件数 / 试验数）", kind="object", when=lambda a: False),
]


def _as_bool(v, name):
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.strip().lower() in ("true", "false", "1", "0", "是", "否"):
        return v.strip().lower() in ("true", "1", "是")
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    raise PageInputError(f"{name} 须为 true 或 false，收到的是“{v}”")


def _count(s, k, lo, label):
    v = s.get(k)
    if isinstance(v, bool) or v is None:
        raise PageInputError(f"汇总数里缺少{label}（{k}），这一步没有运行")
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise PageInputError(f"汇总数里的{label}（{k}）须为整数，收到的是“{v}”")
    if not math.isfinite(f) or not f.is_integer() or f < lo:
        raise PageInputError(f"汇总数里的{label}（{k}）须为不小于 {lo} 的整数，收到的是 {_fmt(v)}，这一步没有运行")
    return int(f)


def _test_extra(args, full, used, warns):
    t = full.get("test")
    for k in ("equal_var", "pooled"):
        if full.get(k) is not None:
            full[k] = _as_bool(full[k], k)
    if full.get("event") is not None:
        ev = full["event"]
        full["event"] = str(int(ev)) if isinstance(ev, (int, float)) and not isinstance(ev, bool) and float(ev).is_integer() \
            else str(ev)
    summ = full.get("summary")
    if summ is not None:
        if t not in PROP:
            raise PageInputError(f"汇总数（summary）只用于比例检验，{TEST_NAMES[t]}要用数据集里的列，这一步没有运行")
        if not isinstance(summ, dict):
            raise PageInputError("汇总数（summary）的格式不对，应为 {k, n} 或 {k1, n1, k2, n2}")
        keys = (("k", "n"),) if t == "prop_one" else (("k1", "n1"), ("k2", "n2"))
        fixed = {}
        for i, (kk, nn) in enumerate(keys):
            g = "" if t == "prop_one" else f"第 {i + 1} 组"
            fixed[kk] = _count(summ, kk, 0, g + "事件数")
            fixed[nn] = _count(summ, nn, 1, g + "试验数")
            if fixed[kk] > fixed[nn]:
                raise PageInputError(f"{g}事件数 {fixed[kk]} 比试验数 {fixed[nn]} 还大，没法计算，这一步没有运行")
        full["summary"] = fixed
        return
    cols = full.get("columns")
    if cols is not None and not isinstance(cols, list):
        raise PageInputError("“各组所在的列”须为列名的列表，这一步没有运行")
    if t in TWO_GROUP + MULTI:
        if full.get("by"):
            if full.get("column2") or cols:
                warns.append(f"同时给了分组列“{full['by']}”和别的列：按分组列分组，"
                             + ("第 2 列" if full.get("column2") else "columns") + "没用上")
                full.pop("column2", None)
                full.pop("columns", None)
        elif t in TWO_GROUP and isinstance(cols, list) and len(cols) == 2 and not full.get("column2"):
            full["column"], full["column2"] = cols        # 两组检验：页面上是第 1 列 + 第 2 列
            full.pop("columns")
        elif t in MULTI and not cols and full.get("column2"):
            full["columns"] = [full["column"], full.pop("column2")]   # 多组检验每组一列：页面上是“各组所在的列”多选
        elif not full.get("column2") and not cols:
            raise PageInputError(f"{TEST_NAMES[t]}要两组以上的数据：请给出分组列 by，或第 2 列 column2"
                                 + ("、各组所在的列 columns" if t in MULTI else "") + "，这一步没有运行")
    if not (full.get("columns") and not full.get("by")):      # 每组一列时不用 column
        _need_data(full)
    elif not full.get("dataset"):
        raise PageInputError("没有指定数据集（dataset），这一步没有运行")
    if t in PAIRED and not full.get("column2"):
        raise PageInputError("配对 t 检验要给出第 2 列 column2，这一步没有运行")


def _test_drivable(p):
    t = p.get("test")
    if p.get("summary") is not None:
        return None
    if t in PAIRED + OPT_PAIRED and (p.get("by") or p.get("columns")):
        return f"“统计分析”页上{TEST_NAMES[t]}只能选第 1 列和第 2 列配对，不能按分组列或多列"
    if t in TWO_GROUP and isinstance(p.get("columns"), list):
        return f"{TEST_NAMES[t]}要正好两组，columns 给了 {len(p['columns'])} 列，页面上只能选第 1 列和第 2 列"
    if t not in TWO_GROUP + MULTI + PAIRED + OPT_PAIRED and (p.get("by") or p.get("columns") or p.get("column2")):
        return f"“统计分析”页上{TEST_NAMES[t]}只用一列数据，没有第 2 列或分组列的输入框"
    if t == "prop_two" and p.get("pooled") is False:
        return "“统计分析”页的双比例检验没有“不合并比例”的选项（页面总按合并比例算）"
    return None


def test_page_request(p: Dict[str, Any]) -> Dict[str, Any]:
    """这组参数在页面上应该发出的请求（和 analysis.js 的 analysisRequest 同一种写法）。"""
    t = p.get("test")
    want: Dict[str, Any] = {"test": t, "alternative": p.get("alternative") or "two-sided", "conf": p.get("conf") or 0.95}
    summ = p.get("summary")
    if summ is not None:
        want["summary"] = summ
    else:
        want["dataset"] = p.get("dataset")
        if not (t in MULTI and p.get("columns") and not p.get("by")):
            want["column"] = p.get("column")
        if t in TWO_GROUP + MULTI and p.get("by"):
            want["by"] = p["by"]
        elif t in MULTI:
            want["columns"] = p.get("columns")
        elif t in TWO_GROUP + PAIRED + OPT_PAIRED:
            want["column2"] = p.get("column2")
    if t in PROP:
        if summ is None:          # 用汇总数时页面不带“事件”（12-30 起）
            want["event"] = p.get("event") or ""
        want["method"] = p.get("method") or "exact"
    if t == "t_two":
        want["equal_var"] = bool(p.get("equal_var"))
    if t in H0_KEY:
        want[H0_KEY[t]] = p.get(H0_KEY[t])
    return want


def _test_check(p, req):
    want = test_page_request(p)
    bad = _cmp(want, req, strict=("column2",) if p.get("test") in OPT_PAIRED else ())
    # 汇总数时页面请求里留着的分组列等后台不用，不核对
    for k in (("summary",) if p.get("summary") is not None else ("by", "columns", "column2", "summary")):
        if k not in want and req.get(k) not in (None, "", []):
            bad.append(f"{k} 不该有，页面上是 {req.get(k)}")
    return bad


def verdict(p, conf) -> str:
    """和页面（analysis.js 的 verdict）一样的结论句。"""
    if p is None:
        return ""
    alpha = 1 - (conf if isinstance(conf, (int, float)) and 0.5 < conf < 1 else 0.95)
    a = round(alpha, 4)
    pct = round(a * 100, 2)
    if p < a:
        return f"p = {jsfmt(p, 4)} < {_jsnum(a)}：在 {_jsnum(pct)}% 水平上拒绝原假设。"
    return f"p = {jsfmt(p, 4)} ≥ {_jsnum(a)}：没有足够证据拒绝原假设。"


def _test_sum(req, result):
    t = req.get("test")
    st = result.get("statistic") or {}
    sv = st.get("value")
    stat = f"{st.get('name')} = {jsfmt(sv, 4)}" if sv is not None else f"{st.get('name')} 无定义"
    if req.get("summary"):
        data = "汇总数 " + "，".join(f"{k}={v}" for k, v in req["summary"].items())
    elif req.get("by"):
        data = f"{req.get('column')} 列按 {req['by']} 分组"
    elif req.get("columns"):
        data = "、".join(map(str, req["columns"])) + " 列"
    elif req.get("column2"):
        data = f"{req.get('column')} 列与 {req['column2']} 列"
    else:
        data = f"{req.get('column')} 列"
    h0 = H0_KEY.get(t)
    h0txt = f"，{dict(mu0='μ₀', diff0='假设差', sigma0='σ₀', m0='假设中位数', p0='p₀')[h0]} = {_fmt(req.get(h0))}" if h0 else ""
    v = verdict(result.get("p"), result.get("conf"))
    data = (" " + data + " ") if data[:1].isascii() else data
    line = f"在“统计分析”页对{data}做了{result.get('name') or TEST_NAMES.get(t, t)}{h0txt}：{stat}，{v.rstrip('。')}"
    out = _slim(result)
    out["used_settings"] = dict(req)
    out["conclusion"] = v
    return out, line


# ====================================================================== 非正态过程能力
DISTS = {"auto": "自动（按 Anderson-Darling 拟合优度选最好的）", "normal": "正态", "lognormal": "对数正态",
         "lognormal3": "三参数对数正态", "exponential": "指数", "exponential2": "双参数指数", "weibull": "Weibull",
         "weibull3": "三参数 Weibull", "gamma": "Gamma", "logistic": "Logistic", "loglogistic": "对数 Logistic",
         "sev": "最小极值", "lev": "最大极值"}
NONNORMAL_PARAMS = [_ds(), _col(), *_spec_params(target=False),
                    _p("dist", "分布", "auto", kind="choice", choices=DISTS),
                    _p("dists", "参与比较的分布", kind="object", when=lambda a: False)]


def _nonnormal_extra(args, full, used, warns):
    _need_data(args)
    _spec_check(full)


def _nonnormal_drivable(p):
    if p.get("dists"):
        return "“统计分析”页没有“参与比较的分布”这一项（页面上只能选一种分布或“自动”在全部分布里选）"
    return None


def _nonnormal_check(p, req):
    return _cmp({"dataset": p.get("dataset"), "column": p.get("column"), "lsl": p.get("lsl"), "usl": p.get("usl"),
                 "dist": p.get("dist")}, req, strict=("lsl", "usl"))


def _nonnormal_sum(req, result):
    pi = (result.get("indices") or {}).get("percentile") or {}
    dn = result.get("dist_name") or {}
    name = dn.get("zh") if isinstance(dn, dict) else dn
    how = "自动选出" if result.get("auto") else "指定"
    idx = _idx_text([("Pp", pi.get("Pp")), ("Ppk", pi.get("Ppk"))])
    ppm = ((result.get("ppm") or {}).get("expected") or {}).get("total")
    line = (f"在“统计分析”页算了 {_colname(req, result)} 列的非正态过程能力（{name}分布，{how}；百分位法）：{idx}"
            + (f"；预期不合格品率 {jsfmt(ppm, 1)} PPM" if ppm is not None else ""))
    out = _slim(result, drop=("ranking_full",))
    out["used_settings"] = {k: req.get(k) for k in ("dataset", "column", "lsl", "usl", "dist")}
    return out, line


# ====================================================================== 能力六合图
SIXPACK_PARAMS = [_ds(), _col(), *_spec_params(), *_sub_params(),
                  _p("within", "组内标准差的估计方法", "auto", kind="choice", choices=WITHIN),
                  _conf("能力指数置信水平")]


def _sixpack_extra(args, full, used, warns):
    _need_data(args)
    _spec_check(full)
    _sub_extra(args, full, used, warns)


def _sixpack_check(p, req):
    return _cmp({"dataset": p.get("dataset"), "column": p.get("column"), "lsl": p.get("lsl"), "usl": p.get("usl"),
                 "target": p.get("target"), "subgroup": _subgroup_req(p), "within": p.get("within"), "conf": p.get("conf")},
                req, strict=("lsl", "usl", "target", "subgroup"))


SIX_KIND = {"I": "单值图", "Xbar": "X̄ 图", "MR": "移动极差图", "R": "极差图", "S": "标准差图"}


def _sixpack_sum(req, result):
    c = result.get("capability") or {}
    w, o = c.get("within") or {}, c.get("overall") or {}
    ch = result.get("charts") or {}
    top, bot = (ch.get("top") or {}).get("kind"), (ch.get("bottom") or {}).get("kind")
    idx = _idx_text([("Cp", w.get("Cp")), ("Cpk", w.get("Cpk")), ("Pp", o.get("Pp")), ("Ppk", o.get("Ppk"))])
    sub = c.get("subgroups")
    line = (f"在“统计分析”页画了 {_colname(req, result)} 列的能力六合图（n = {c.get('n')}"
            + (f"，{sub.get('count')} 个子组" if sub else "") + f"）：{idx}；"
            f"{SIX_KIND.get(top, top)}超限 {result.get('n_out_top')} 点，{SIX_KIND.get(bot, bot)}超限 {result.get('n_out_bottom')} 点")
    out = _slim(result)
    out["used_settings"] = {k: req.get(k) for k in ("dataset", "column", "lsl", "usl", "target", "subgroup", "within", "conf")}
    return out, line


# ====================================================================== 容差区间
SIDES = {"two": "双侧", "lower": "单侧下限", "upper": "单侧上限"}
TOL_PARAMS = [_ds(), _col(),
              _p("p", "覆盖比例 p", 0.9, hard=(0.5, 0.9999, True, True), warn=(0.8, 0.999)),
              _p("conf", "置信水平", 0.95, hard=(0.5, 0.9999, True, True), warn=CONF_WARN),
              _p("sides", "区间", "two", kind="choice", choices=SIDES),
              _p("method", "双侧 k 因子", "exact", kind="choice",
                 choices={"exact": "精确（Odeh–Owen）", "howe": "Howe 近似", "guenther": "Guenther 修正"},
                 when=lambda a: a.get("sides", "two") == "two")]


def _tol_extra(args, full, used, warns):
    _need_data(args)
    if full.get("sides") != "two" and args.get("method") is not None:
        warns.append(f"双侧 k 因子的算法（{args['method']}）只用于双侧区间，这次是{SIDES.get(full.get('sides'))}，没用上")


def _tol_check(p, req):
    want = {"dataset": p.get("dataset"), "column": p.get("column"), "p": p.get("p"), "conf": p.get("conf"),
            "sides": p.get("sides")}
    if p.get("sides") == "two":
        want["method"] = p.get("method")
    return _cmp(want, req)


def _iv(lo, hi):
    return f"[{'−∞' if lo is None else jsfmt(lo, 4)}, {'+∞' if hi is None else jsfmt(hi, 4)}]"


def _tol_sum(req, result):
    nm, np_ = result.get("normal") or {}, result.get("nonparametric") or {}
    sides = SIDES.get(result.get("sides"), result.get("sides"))
    np_txt = _iv(np_.get("lower"), np_.get("upper")) if np_.get("attained") else \
        f"给不出（样本不足，至少需要 {np_.get('n_needed')} 个）"
    line = (f"在“统计分析”页算了 {_colname(req, result)} 列的容差区间（{sides}，p = {jsfmt(result.get('p'), 4)}，"
            f"置信水平 {jsfmt(result.get('conf'), 4)}，n = {result.get('n')}）：正态 {_iv(nm.get('lower'), nm.get('upper'))}"
            f"（k = {jsfmt(nm.get('k'), 4)}），非参数 {np_txt}")
    out = _slim(result)
    out["used_settings"] = {k: req.get(k) for k in ("dataset", "column", "p", "conf", "sides", "method")}
    return out, line


# ====================================================================== 合理子组检验
RATIONAL_PARAMS = [_ds(), _col(), *_sub_params()]


def _rational_extra(args, full, used, warns):
    _need_data(args)
    _sub_extra(args, full, used, warns, need=True)


def _rational_check(p, req):
    return _cmp({"dataset": p.get("dataset"), "column": p.get("column"), "subgroup": _subgroup_req(p)}, req,
                strict=("subgroup",))


def _rational_sum(req, result):
    a, xb = result.get("anova") or {}, result.get("xbar") or {}
    frac = xb.get("frac_out")
    line = (f"在“统计分析”页做了 {_colname(req, result)} 列的合理子组检验（{result.get('k')} 个子组，{result.get('N')} 个观测）："
            f"子组均值实际标准差 / 组内推算值 = {jsfmt(result.get('ratio_means'), 3)}，"
            f"X̄ 图超限比例 {jsfmt(100 * frac, 1) + '%' if isinstance(frac, (int, float)) else '—'}，"
            f"子组间 F = {jsfmt(a.get('F'), 4)}，p = {jsfmt(a.get('p'), 4)}"
            + (f"；{_headline(result).rstrip('。')}" if _headline(result) else ""))
    out = _slim(result)
    out["used_settings"] = {k: req.get(k) for k in ("dataset", "column", "subgroup")}
    return out, line


# ====================================================================== 汇总
_NOTE_SUB = "子组：给 subgroup_column（子组列）或 subgroup_size（每几行一个子组，≥ 2）；都不给时按单值数据。"
SPECS = {
    "normality_test": {"page": PAGE, "title": TITLE, "api": "/api/stats/normality", "params": NORMALITY_PARAMS,
                       "resolve_extra": _normality_extra, "check": _normality_check, "summarize": _normality_sum,
                       "what": "正态性检验"},
    "capability_analysis": {"page": PAGE, "title": TITLE, "api": "/api/stats/capability", "params": CAP_PARAMS,
                            "resolve_extra": _cap_extra, "drivable": _within_drivable, "check": _cap_check,
                            "summarize": _cap_sum, "what": "过程能力",
                            "catalog_note": "至少给出 lsl 或 usl；" + _NOTE_SUB + "within 的 pooled、mr 页面上没有，会在后台算。"},
    "hypothesis_test": {"page": PAGE, "title": TITLE, "api": "/api/stats/test", "params": TEST_PARAMS,
                        "resolve_extra": _test_extra, "drivable": _test_drivable, "check": _test_check,
                        "summarize": _test_sum, "what": "假设检验",
                        "catalog_note": "假设值按检验：t_one 用 mu0，t_two / t_paired 用 diff0，var_one 用 sigma0，sign / wilcoxon 用 m0，"
                                        "prop_one 用 p0；两组检验给 by（分组列）或 column2，多组检验给 by 或 columns；"
                                        "比例检验可给 summary {k, n} 或 {k1, n1, k2, n2} 代替数据列。"},
    "capability_nonnormal": {"page": PAGE, "title": TITLE, "api": ("job:nonnormal", "/api/stats/capability_nonnormal"),
                             "params": NONNORMAL_PARAMS, "resolve_extra": _nonnormal_extra,
                             "drivable": _nonnormal_drivable, "check": _nonnormal_check, "summarize": _nonnormal_sum,
                             "what": "非正态过程能力", "catalog_note": "至少给出 lsl 或 usl。"},
    "capability_sixpack": {"page": PAGE, "title": TITLE, "api": "/api/stats/sixpack", "params": SIXPACK_PARAMS,
                           "resolve_extra": _sixpack_extra, "drivable": _within_drivable, "check": _sixpack_check,
                           "summarize": _sixpack_sum, "what": "能力六合图",
                           "catalog_note": "至少给出 lsl 或 usl；" + _NOTE_SUB},
    "tolerance_interval": {"page": PAGE, "title": TITLE, "api": "/api/stats/tolerance", "params": TOL_PARAMS,
                           "resolve_extra": _tol_extra, "check": _tol_check, "summarize": _tol_sum, "what": "容差区间",
                           "catalog_note": "method 只有 exact、howe、guenther 三种（双侧正态区间的 k 因子算法）；"
                                           "正态与非参数两种区间每次都会算。"},
    "rational_subgroup": {"page": PAGE, "title": TITLE, "api": "/api/stats/rational", "params": RATIONAL_PARAMS,
                          "resolve_extra": _rational_extra, "check": _rational_check, "summarize": _rational_sum,
                          "what": "合理子组检验", "catalog_note": "必须给出 subgroup_column 或 subgroup_size（≥ 2）。"},
}
