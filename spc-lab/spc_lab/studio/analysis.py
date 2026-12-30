"""分析页的计算接口：正态性、过程能力、假设检验。数据来自数据集仓库（模拟或导入）。"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .. import stats
from .api import InputError, _dataset, _num, field_name
from . import interpret
from .store import Dataset

ALTS = ("two-sided", "greater", "less")


def _col(ds: Dataset, name: Any, label: str = "数据列") -> np.ndarray:
    if not isinstance(name, str) or name not in ds.columns:
        raise InputError(f"请选择{label}")
    if not ds.is_numeric(name):
        raise InputError(f"列「{name}」不是数值列")
    return ds.numeric(name)


SPEC_MAX = 1e15   # 规格限、目标值等可选数字的绝对值上限：再大的数在方差、Cpm 里会溢出或算很久，实际测量值不会这么大
_OPT_LABELS = {"lsl": "规格下限", "usl": "规格上限", "target": "目标值", "lambda": "λ", "event": "事件对应的值"}


def _opt_float(req: Dict[str, Any], key: str) -> Optional[float]:
    v = req.get(key)
    if v is None or v == "":
        return None
    label = _OPT_LABELS.get(key) or field_name(key)
    if isinstance(v, bool):
        raise InputError(f"{label}须为数字", field=key)
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        raise InputError(f"{label}须为数字", field=key)
    if not math.isfinite(v):
        raise InputError(f"{label}须为数字（不能是无穷大或“非数”）", field=key)
    if abs(v) > SPEC_MAX:   # 1e308 这样的数在方差、平方里会溢出
        raise InputError(f"{label}太大了（绝对值须不超过 10¹⁵），请检查是否多打了几位", field=key)
    return v


def _spec(req: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """读规格下限、上限和目标值，并检查范围：目标值须落在规格限之间（只给一侧时在合格的一侧）。
    目标值多打或少打一位（例如本该 10.0 写成 74）时直接提示，不去算一个没有意义、还要算很久的 Cpm。"""
    lsl, usl, target = (_opt_float(req, k) for k in ("lsl", "usl", "target"))
    for k, v in (("lsl", lsl), ("usl", usl), ("target", target)):
        if v is not None and abs(v) > SPEC_MAX:
            raise InputError(f"{_OPT_LABELS[k]}太大了（绝对值须不超过 10¹⁵），请检查是否多打了几位", field=k)
    if target is not None:
        if lsl is not None and usl is not None and not lsl <= target <= usl:
            raise InputError(f"目标值 {target:g} 不在规格下限 {lsl:g} 和上限 {usl:g} 之间，请检查是否填错（例如多打或少打了一位）",
                             field="target")
        if usl is not None and lsl is None and target > usl:
            raise InputError(f"目标值 {target:g} 比规格上限 {usl:g} 还大，请检查是否填错", field="target")
        if lsl is not None and usl is None and target < lsl:
            raise InputError(f"目标值 {target:g} 比规格下限 {lsl:g} 还小，请检查是否填错", field="target")
    return lsl, usl, target


def _labels(ds: Dataset, name: Any) -> List[Any]:
    """分组列的值（数值列的缺失值记为 None，文字列的空串记为 None）。"""
    if not isinstance(name, str) or name not in ds.columns:
        raise InputError("请选择分组列")
    col = ds.columns[name]
    if ds.is_numeric(name):
        return [None if not math.isfinite(v) else (int(v) if float(v).is_integer() else float(v)) for v in col]
    return [None if v == "" else v for v in col]


def _groups(ds: Dataset, req: Dict[str, Any], need: Optional[int] = 2) -> List[Tuple[str, np.ndarray]]:
    """两种数据格式：给 by（一列数值 + 一列分组）或 columns（每列一组）。need 为所需组数（None 表示至少 2 组）。"""
    if req.get("by"):
        x = _col(ds, req.get("column"))
        groups: "OrderedDict[Any, list]" = OrderedDict()
        for v, g in zip(x, _labels(ds, req["by"])):
            if g is not None:
                groups.setdefault(g, []).append(v)
        out = [(str(k), np.array(v)) for k, v in groups.items()]
        if len(out) > 50:
            raise InputError("分组太多（超过 50 组），请检查分组列")
    else:
        cols = req.get("columns")
        if not isinstance(cols, list):
            cols = [c for c in (req.get("column"), req.get("column2")) if c]
        out = [(c, _col(ds, c)) for c in cols]
    if need is not None and len(out) != need:
        raise InputError(f"需要正好 {need} 组数据，现在是 {len(out)} 组")
    if need is None and len(out) < 2:
        raise InputError("至少需要 2 组数据")
    return out


def _alt(req: Dict[str, Any]) -> Tuple[str, float]:
    alt = req.get("alternative", "two-sided")
    if alt not in ALTS:
        raise InputError("备择假设须为 two-sided、greater 或 less")
    return alt, _num(req, "conf", 0.95, 0.5, 0.999)


def _counts(ds: Dataset, col: str, event: Any) -> Tuple[int, int, str]:
    """把一列转成（事件数, 有效个数, 事件说明）。数值列默认事件值为 1；文字列须指定事件值。"""
    if not isinstance(col, str) or col not in ds.columns:
        raise InputError("请选择数据列")
    if ds.is_numeric(col):
        x = ds.numeric(col)
        x = x[np.isfinite(x)]
        if event in (None, ""):
            levels = int(np.unique(x).size)
            if not set(np.unique(x).tolist()) <= {0.0, 1.0}:
                raise InputError(f"列「{col}」有 {levels} 个不同的数值，不是 0/1 事件列：请在“事件对应的值”里填写算作事件的值"
                                 "（连续测量值一般应先按规格判成合格 / 不合格再做比例检验）", field="event")
        ev = 1.0 if event in (None, "") else _opt_float({"event": event}, "event")
        return int(np.sum(x == ev)), int(x.size), f"{col} = {ev:g}"
    vals = [v for v in ds.text(col) if v != ""]
    if event in (None, ""):
        raise InputError("文字列请填写“事件”对应的值")
    return sum(v == str(event) for v in vals), len(vals), f"{col} = {event}"


# ------------------------------------------------------------------ 接口
def normality(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    x = _col(ds, req.get("column"))
    try:
        out = stats.normality_report(x)
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {"dataset": ds.name, "column": req["column"], "missing": int(np.sum(~np.isfinite(x)))}
    out["interpretation"] = interpret.normality(out)
    return out


def capability(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    x = _col(ds, req.get("column"))
    sub = req.get("subgroup") or {}
    if not isinstance(sub, dict):
        raise InputError("子组设置的格式不对（应为“按列分组”或“固定子组大小”），请刷新页面后再试", field="subgroup")
    groups, size = None, None
    if sub.get("column"):
        groups = _labels(ds, sub["column"])
        groups = [float("nan") if g is None else g for g in groups]
    elif sub.get("size"):
        # 子组大小至少 2：填 1 时以前把整列当成一个子组，组内 σ 算成整体 σ 还标成“合并标准差”（单值数据请选“单值”）
        size = _num(sub, "size", 2, 2, 1000, int, label="子组大小（单值数据请选“单值”）")
    within = req.get("within", "auto")
    if within not in ("auto", "pooled", "rbar", "sbar", "mr", "median_mr"):
        raise InputError("组内标准差方法无效")
    transform = req.get("transform", "none")
    ci_bound = req.get("ci_bound", "two")
    if ci_bound not in ("two", "lower"):
        raise InputError("置信区间类型须为 two 或 lower")
    lam = _opt_float(req, "lambda")
    if lam is not None and not -5 <= lam <= 5:
        raise InputError("λ 须在 −5 到 5 之间")
    try:
        out = stats.capability(x, *_spec(req),
                               groups=groups, size=size, within=within, transform=transform, lam=lam,
                               conf=_num(req, "conf", 0.95, 0.5, 0.999), ci_bound=ci_bound)
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {"dataset": ds.name, "column": req["column"], "subgroup": sub or None}
    out["interpretation"] = interpret.capability(out)
    return out


TESTS = {
    "t_one": "单样本 t 检验", "t_two": "双样本 t 检验", "t_paired": "配对 t 检验",
    "prop_one": "单比例检验", "prop_two": "双比例检验",
    "var_one": "单方差检验", "var_two": "双方差检验", "anova": "单因子方差分析", "levene": "等方差检验（多组）",
    "welch_anova": "Welch 方差分析（方差不等）",
    "sign": "符号检验", "wilcoxon": "Wilcoxon 符号秩检验", "mann_whitney": "Mann-Whitney 检验",
}


PAIRED = ("t_paired", "wilcoxon")
TWO_GROUP = ("t_two", "var_two", "mann_whitney", "prop_two", "anova", "levene", "welch_anova")


def _same_column_guard(kind: str, req: Dict[str, Any]) -> None:
    """同一列选了两次、或数据列和分组列是同一列：不是两组独立样本（配对时差值全为 0），直接拒绝。"""
    if req.get("summary"):
        return
    col, col2, by = req.get("column"), req.get("column2"), req.get("by")
    if kind in TWO_GROUP or kind in PAIRED:
        if by and by == col:
            raise InputError("数据列和分组列选了同一列：同一列不能既当数值又当分组。请另选一列作分组列。", field="by")
    if kind in PAIRED and col2 and col2 == col:
        raise InputError("两列相同，配对差全为 0，无法检验。请选择另一列作为第 2 列。", field="col2")
    if kind in TWO_GROUP and not by:
        cols = req.get("columns")
        if isinstance(cols, list):
            if len(set(map(str, cols))) != len(cols):
                raise InputError("各组所在的列里有重复的列：同一批观测不是两组独立样本。", field="cols")
        elif col2 and col2 == col:
            raise InputError("两组选了同一列：同一批观测不是两组独立样本，无法比较。请选择另一列作为第 2 列。", field="col2")


def hypothesis_test(req: Dict[str, Any]) -> Dict[str, Any]:
    kind = req.get("test")
    if not isinstance(kind, str) or kind not in TESTS:
        raise InputError("不支持的检验")
    _same_column_guard(kind, req)
    alt, conf = _alt(req)
    info: Dict[str, Any] = {"test": kind}
    try:
        if kind in ("prop_one", "prop_two") and req.get("summary"):
            s = req["summary"]
            if not isinstance(s, dict):
                raise InputError("汇总数据格式不对")
            if kind == "prop_one":
                res = stats.prop_one(_num(s, "k", 0, 0, 1e9, int), _num(s, "n", 1, 1, 1e9, int),
                                     _num(req, "p0", 0.5, 1e-9, 1 - 1e-9), alt, conf, req.get("method", "exact"))
            else:
                res = stats.prop_two(_num(s, "k1", 0, 0, 1e9, int), _num(s, "n1", 1, 1, 1e9, int),
                                     _num(s, "k2", 0, 0, 1e9, int), _num(s, "n2", 1, 1, 1e9, int), alt, conf,
                                     bool(req.get("pooled", True)))
            info["summary"] = s
            res["input"] = info
            res["interpretation"] = interpret.hypothesis(res)
            return res
        ds = _dataset(req)
        info["dataset"] = ds.name
        if kind == "t_one":
            res = stats.t_one(_col(ds, req.get("column")), _num(req, "mu0", 0.0), alt, conf)
        elif kind == "t_two":
            (l1, x), (l2, y) = _groups(ds, req, 2)
            info["groups"] = [l1, l2]
            res = stats.t_two(x, y, bool(req.get("equal_var", False)), _num(req, "diff0", 0.0), alt, conf)
        elif kind == "t_paired":
            res = stats.t_paired(_col(ds, req.get("column")), _col(ds, req.get("column2"), "第 2 列"),
                                 _num(req, "diff0", 0.0), alt, conf)
        elif kind == "prop_one":
            k, n, ev = _counts(ds, req.get("column"), req.get("event"))
            info["event"] = ev
            info["event_counts"] = [[k, n]]
            res = stats.prop_one(k, n, _num(req, "p0", 0.5, 1e-9, 1 - 1e-9), alt, conf, req.get("method", "exact"))
        elif kind == "prop_two":
            if req.get("by"):
                labs = _labels(ds, req["by"])
                col = req.get("column")
                keys = list(OrderedDict.fromkeys(g for g in labs if g is not None))
                if len(keys) != 2:
                    raise InputError(f"分组列须正好有 2 组，现在是 {len(keys)} 组")
                cnt = []
                for key in keys:
                    mask = [g == key for g in labs]
                    sub = Dataset("tmp", "tmp", "tmp",
                                  OrderedDict([(col, ds.columns[col][np.array(mask)] if ds.is_numeric(col)
                                                else [v for v, m in zip(ds.columns[col], mask) if m])]), {})
                    cnt.append(_counts(sub, col, req.get("event")))
                info["groups"] = [str(k) for k in keys]
            else:
                cnt = [_counts(ds, req.get("column"), req.get("event")),
                       _counts(ds, req.get("column2"), req.get("event"))]
                info["groups"] = [req.get("column"), req.get("column2")]
            info["event"] = cnt[0][2]
            info["event_counts"] = [[c[0], c[1]] for c in cnt]
            res = stats.prop_two(cnt[0][0], cnt[0][1], cnt[1][0], cnt[1][1], alt, conf, bool(req.get("pooled", True)))
        elif kind == "var_one":
            res = stats.var_one(_col(ds, req.get("column")), _num(req, "sigma0", 1.0, 1e-300), alt, conf)
        elif kind == "var_two":
            (l1, x), (l2, y) = _groups(ds, req, 2)
            info["groups"] = [l1, l2]
            res = stats.var_two(x, y, 1.0, alt, conf)
        elif kind in ("anova", "levene", "welch_anova"):
            gs = _groups(ds, req, None)
            info["groups"] = [g[0] for g in gs]
            if kind == "welch_anova":
                res = stats.welch_anova(*[g[1] for g in gs], labels=info["groups"], alpha=round(1 - conf, 6))
            elif kind == "levene":
                res = stats.levene(*[g[1] for g in gs])
            else:
                res = stats.anova_oneway(*[g[1] for g in gs])
                # 经典 F 假定方差相等：顺便做 Brown-Forsythe（Levene）检验和 Welch 方差分析，方差不等时解读里推荐 Welch
                try:
                    lv = stats.levene(*[g[1] for g in gs])
                    res["levene"] = {"p": lv["p"], "statistic": lv["statistic"]["value"]}
                    wa = stats.welch_anova(*[g[1] for g in gs], labels=info["groups"], alpha=round(1 - conf, 6), pairwise=False)
                    res["welch"] = {"p": wa["p"], "statistic": wa["statistic"]["value"], "df": wa["df"]}
                except stats.StatsError:
                    pass
        elif kind == "sign":
            res = stats.sign_test(_col(ds, req.get("column")), _num(req, "m0", 0.0), alt, conf)
        elif kind == "wilcoxon":
            y = _col(ds, req.get("column2"), "第 2 列") if req.get("column2") else None
            res = stats.wilcoxon(_col(ds, req.get("column")), _num(req, "m0", 0.0), alt, y, conf)
        else:
            (l1, x), (l2, y) = _groups(ds, req, 2)
            info["groups"] = [l1, l2]
            res = stats.mann_whitney(x, y, alt, conf)
    except stats.StatsError as e:
        raise InputError(str(e))
    try:
        info["data"] = _data_summary(ds, req, kind)
    except Exception:     # 说明性信息，算不出来不影响检验结果
        pass
    res.setdefault("conf", conf)        # 每种检验都带回用户的置信水平：界面结论句与解读按同一个 α = 1 − conf
    for k in ("column", "column2", "by"):
        if req.get(k):
            info[k] = req[k]
    res["input"] = info
    res["interpretation"] = interpret.hypothesis(res)
    return res


def _data_summary(ds: Dataset, req: Dict[str, Any], kind: str) -> Dict[str, Any]:
    """原始行数、因缺失去掉的个数和有效 n（每个检验都报告，界面和解读据此写明用了多少数据）。"""
    rows = ds.rows() if callable(getattr(ds, "rows", None)) else len(next(iter(ds.columns.values())))
    c1, c2, by = req.get("column"), req.get("column2"), req.get("by")
    fin = lambda name: np.isfinite(ds.numeric(name)) if ds.is_numeric(name) else np.array([v != "" for v in ds.text(name)])
    out: Dict[str, Any] = {"rows": int(rows)}
    if kind in ("t_paired",) or (kind == "wilcoxon" and c2):
        a, b = fin(c1), fin(c2)
        both = a & b
        out.update(pairs=int(both.sum()), excluded_pairs=int(rows - both.sum()), columns=[c1, c2])
        out["text_zh"] = (f"原始 {rows} 行，按行配对（同一行的「{c1}」与「{c2}」为一对，差 = 第 1 列 − 第 2 列）；"
                          f"{rows - int(both.sum())} 行至少一列缺失被去掉，有效 {int(both.sum())} 对。")
        out["text_en"] = (f"{rows} rows, paired by row ('{c1}' with '{c2}' in the same row, difference = column 1 − column 2); "
                          f"{rows - int(both.sum())} row(s) with a missing value dropped, {int(both.sum())} pairs used.")
    elif by:
        a = fin(c1)
        g = np.array([v is not None for v in _labels(ds, by)])
        out.update(missing_value=int((~a).sum()), missing_group=int((a & ~g).sum()), used=int((a & g).sum()))
        out["text_zh"] = (f"原始 {rows} 行；数据列「{c1}」缺失 {int((~a).sum())} 个，分组列「{by}」缺失 {int((a & ~g).sum())} 个，"
                          f"有效 {int((a & g).sum())} 个观测。")
        out["text_en"] = (f"{rows} rows; '{c1}' missing {int((~a).sum())}, group column '{by}' missing {int((a & ~g).sum())}; "
                          f"{int((a & g).sum())} observations used.")
    else:
        cols = req.get("columns") if isinstance(req.get("columns"), list) else [c for c in (c1, c2) if c]
        parts_z, parts_e, per = [], [], []
        for c in cols:
            a = fin(c)
            per.append({"column": c, "missing": int((~a).sum()), "used": int(a.sum())})
            parts_z.append(f"「{c}」缺失 {int((~a).sum())} 个、有效 {int(a.sum())} 个")
            parts_e.append(f"'{c}' missing {int((~a).sum())}, used {int(a.sum())}")
        out["columns"] = per
        out["text_zh"] = f"原始 {rows} 行；" + "；".join(parts_z) + "。"
        out["text_en"] = f"{rows} rows; " + "; ".join(parts_e) + "."
    return out


def tests_list(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return {"tests": [{"id": k, "name": v} for k, v in TESTS.items()]}


# ------------------------------------------------------------------ 经典控制图
def control_chart(req: Dict[str, Any]) -> Dict[str, Any]:
    """经典控制图与质量控制图页的其他控制图。req: dataset、chart（见 stats.control.CHARTS）以及各图需要的列和选项；
    第一阶段剔除点、分阶段、给定参数、变换、标注等见 cc_api.py。
    try_only：首页自动挑图用——这份数据画不了（例如一列全相同）时返回 {"error": 原因}，不当作请求出错。"""
    from . import cc_api
    if req.get("try_only"):
        try:
            return cc_api.control_chart({k: v for k, v in req.items() if k != "try_only"})
        except ValueError as e:
            return {"error": str(e)}
    return cc_api.control_chart(req)


def forecast(req: Dict[str, Any]) -> Dict[str, Any]:
    """时间序列预测。req: dataset、column、model（regression / arima / holt_winters / gm11）、h、level 及各模型选项。
    last：只用最后多少个点（可选）。"""
    from ..stats import forecast as fc
    ds = _dataset(req)
    x = _col(ds, req.get("column"))
    model = req.get("model")
    if not isinstance(model, str) or model not in fc.MODELS:
        raise InputError("请选择预测模型", field="model")
    last = req.get("last")
    if last not in (None, ""):
        last = _num(req, "last", None, 4, fc.MAX_N_REG, int)
        x = x[-last:]
    h = _num(req, "h", 12, 0, fc.MAX_H, int, label="预测期数（向后预测几期）")
    level = _num(req, "level", 0.95, 0.5, 0.999, label="预测区间置信水平")
    rules = req.get("rules", "we")
    if not (isinstance(rules, str) or isinstance(rules, list)):
        raise InputError("判异规则格式无效")

    def order(key):
        v = req.get(key, "auto")
        if v in (None, "", "auto"):
            return "auto"
        return _num(req, key, 0, 0, 5, int)

    period = req.get("period")
    period = None if period in (None, "", 0, "0") else _num(req, "period", None, 2, 366, int)
    try:
        if model == "regression":
            trend = req.get("trend", "linear")
            out = fc.regression(x, trend=trend, period=period, h=h, level=level, rules=rules)
        elif model == "arima":
            d = req.get("d", "auto")
            d = "auto" if d in (None, "", "auto") else _num(req, "d", 0, 0, 2, int)
            ic = str(req.get("ic") or "bic").lower()
            if ic not in fc.IC_NAMES:
                raise InputError("选阶准则只能是 BIC、AICc 或 AIC")
            out = fc.arima(x, p=order("p"), d=d, q=order("q"), h=h, level=level, rules=rules,
                           max_order=_num(req, "max_order", 2, 0, 3, int), ic=ic)
        elif model == "holt_winters":
            seasonal = req.get("seasonal", "none")
            out = fc.holt_winters(x, trend=bool(req.get("trend_hw", True)), seasonal=seasonal, period=period, h=h,
                                  level=level, rules=rules, alpha=_opt_float(req, "alpha"),
                                  beta=_opt_float(req, "beta"), gamma=_opt_float(req, "gamma"))
        else:
            out = fc.gm11(x, h=min(h, 50), rules=rules)
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("column", "model", "h", "level", "last", "trend", "period", "p", "d", "q",
                                            "seasonal", "trend_hw", "alpha", "beta", "gamma")
                    if req.get(k) not in (None, "")}
    out["input"]["dataset"] = ds.name
    out["interpretation"] = interpret.forecast(out)
    return out


def optimize(req: Dict[str, Any]) -> Dict[str, Any]:
    """控制图优化设计。problem = statistical（EWMA/CUSUM 统计设计）或 economic（X̄ 图经济 / 经济统计设计）。"""
    from ..stats import optimize as opt
    problem = req.get("problem", "statistical")
    methods = req.get("methods") or ["ga", "pso", "sa", "grid"]
    if not isinstance(methods, list) or not all(isinstance(m, str) for m in methods) or len(methods) > 7:
        raise InputError("请选择优化方法")
    seed = _num(req, "seed", 1, 0, 2 ** 31 - 1, int)

    def rng2(key, a, b):
        v = req.get(key)
        if v in (None, ""):
            return None
        if not isinstance(v, list) or len(v) != 2:
            raise InputError(f"{field_name(key)}须为 [下限, 上限]", field=key)
        try:
            lo, hi = float(v[0]), float(v[1])
        except (TypeError, ValueError):
            raise InputError(f"{field_name(key)}须为数字", field=key)
        if not (math.isfinite(lo) and math.isfinite(hi)):
            raise InputError(f"{field_name(key)}须为有限数", field=key)
        return [lo, hi]

    try:
        if problem == "statistical":
            chart = req.get("chart", "ewma")
            budget = _num(req, "budget", 400, 20, opt.MAX_EVALS_STAT, int)
            delta_hi = _opt_float(req, "delta_hi")
            names = ("λ", "L") if chart == "ewma" else ("k", "h")
            bounds = {names[0]: rng2("bounds1", 0, 0), names[1]: rng2("bounds2", 0, 0)}
            out = opt.statistical_design(chart=chart, delta=_num(req, "delta", 1.0, 0.05, 5),
                                         delta_hi=delta_hi, arl0=_num(req, "arl0", 370, 20, 20000),
                                         methods=methods, budget=budget, seed=seed, bounds=bounds,
                                         verify=_num(req, "verify", 0, 0, 20000, int),
                                         polish=bool(req.get("polish", True)))
        elif problem == "economic":
            params = req.get("params") or {}
            if not isinstance(params, dict):
                raise InputError("费用参数格式无效")
            hr = rng2("h_range", 0, 0) or [0.1, 8.0]
            lr = rng2("L_range", 0, 0) or [1.5, 4.0]
            echart = req.get("econ_chart", "xbar")
            if echart not in ("xbar", "ewma", "cusum"):
                raise InputError("经济设计的控制图须为 X̄、EWMA 或 CUSUM")
            out = opt.economic_design(params=params, methods=methods,
                                      budget=_num(req, "budget", 600, 20, opt.MAX_EVALS, int), seed=seed,
                                      n_max=_num(req, "n_max", 30, 2, 100, int), h_range=hr, L_range=lr,
                                      min_arl0=_opt_float(req, "min_arl0"), max_arl1=_opt_float(req, "max_arl1"),
                                      chart=echart, p1_range=rng2("p1_range", 0, 0), p2_range=rng2("p2_range", 0, 0))
        else:
            raise InputError("未知的优化问题")
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("problem", "chart", "delta", "delta_hi", "arl0", "methods", "budget", "seed",
                                            "params", "n_max", "h_range", "L_range", "min_arl0", "max_arl1",
                                            "bounds1", "bounds2", "verify", "econ_chart", "p1_range", "p2_range") if req.get(k) not in (None, "")}
    out["interpretation"] = interpret.optimize(out)
    return out


# ====================================================================== 第 7 批：多元控制图、量具 R&R、方差分析
def _cols_list(ds, req: Dict[str, Any], key: str, lo: int, hi: int, label: str) -> List[str]:
    cols = req.get(key)
    if not isinstance(cols, list) or not lo <= len(cols) <= hi or not all(isinstance(c, str) for c in cols):
        raise InputError(f"请选择 {lo}–{hi} 个{label}")
    if len(set(cols)) != len(cols):
        raise InputError(f"{label}不能重复")
    for c in cols:
        if c not in ds.columns:
            raise InputError(f"没有列「{c}」")
    return cols


def multivariate(req: Dict[str, Any]) -> Dict[str, Any]:
    """多元控制图（实测数据）。method = hotelling（T²）或 pca（T² + SPE）。
    phase1：全部数据既估计参数又检查；phase2：前 ref_rows 行为参考数据，监控其余各行。"""
    from ..stats import multivariate as mv
    ds = _dataset(req)
    cols = _cols_list(ds, req, "columns", 2, mv.MAX_VARS, "变量列")
    for c in cols:
        if not ds.is_numeric(c):
            raise InputError(f"列「{c}」不是数值列")
    X = np.column_stack([ds.numeric(c) for c in cols])
    labels = None
    if req.get("label"):
        if not isinstance(req["label"], str) or req["label"] not in ds.columns:
            raise InputError("没有所选的标签列")
        labels = ds.text(req["label"])
    method = req.get("method", "hotelling")
    phase = req.get("phase", "phase1")
    alpha = _num(req, "alpha", 0.0027, 1e-6, 0.2)
    ref_rows = None
    if phase == "phase2":
        ref_rows = _num(req, "ref_rows", None, 3, mv.MAX_ROWS, int)
    elif phase != "phase1":
        raise InputError("阶段须为“第一阶段”或“第二阶段”", field="phase")
    elif req.get("phase1_rows") not in (None, ""):
        # 第一阶段只用前 m 行估计并检查（例如故障开始之前的那一段），不用先在界面外截出一份数据
        m = _num(req, "phase1_rows", None, len(cols) + 2, X.shape[0], int, label="第一阶段只用前几行")
        X = X[:m]
        labels = labels[:m] if labels is not None else None
    try:
        if method == "hotelling":
            out = mv.hotelling(X, cols, phase=phase, ref_rows=ref_rows, alpha=alpha, cov=req.get("cov", "classic"),
                               iterate=_num(req, "iterate", 0, 0, 10, int) if phase == "phase1" else 0, labels=labels)
        elif method == "pca":
            nc = req.get("n_components")
            nc = None if nc in (None, "", "auto") else _num(req, "n_components", 1, 1, len(cols) - 1, int)
            out = mv.pca_monitor(X, cols, ref_rows=ref_rows, n_components=nc,
                                 var_target=_num(req, "var_target", 0.85, 0.5, 0.99), alpha=alpha, labels=labels)
        else:
            raise InputError("方法须为 hotelling 或 pca")
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("dataset", "columns", "method", "phase", "ref_rows", "alpha", "cov", "iterate",
                                             "n_components", "var_target", "label", "phase1_rows") if req.get(k) not in (None, "")}
    out["dataset_name"] = ds.name
    out["interpretation"] = interpret.multivariate(out)
    return out


def gauge(req: Dict[str, Any]) -> Dict[str, Any]:
    """交叉型量具 R&R（方差分析法）。req: dataset、column（测量值）、part、operator、tolerance、k、alpha_int、process_sd。"""
    from ..stats import msa
    ds = _dataset(req)
    y = _col(ds, req.get("column"), "测量值列")
    part = _labels(ds, req.get("part"))
    if req.get("operator"):
        op = _labels(ds, req.get("operator"))
    else:
        op = ["—"] * len(y)
    if req.get("part") == req.get("column") or (req.get("operator") and req.get("operator") in (req.get("column"), req.get("part"))):
        raise InputError("测量值、零件、操作员须是三个不同的列")
    try:
        out = msa.gauge_rr(y, part, op, tolerance=_opt_float(req, "tolerance"), k=_num(req, "k", 6.0, 1, 10),
                           alpha_int=_num(req, "alpha_int", 0.25, 0, 1), process_sd=_opt_float(req, "process_sd"))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "part", "operator", "tolerance", "k", "alpha_int", "process_sd")
                    if req.get(k) not in (None, "")}
    out["dataset_name"] = ds.name
    out["interpretation"] = interpret.gauge(out)
    return out


def glm(req: Dict[str, Any]) -> Dict[str, Any]:
    """方差分析（一般线性模型）。req: dataset、column（响应）、factors（1–3 列）、interactions（none/two/all）、alpha。"""
    from ..stats import glm as g
    ds = _dataset(req)
    y = _col(ds, req.get("column"), "响应列")
    fs = _cols_list(ds, req, "factors", 1, 3, "因子列")
    if req.get("column") in fs:
        raise InputError("响应列不能同时作为因子")
    factors = OrderedDict((f, _labels(ds, f)) for f in fs)
    try:
        out = g.anova_glm(y, factors, interactions=req.get("interactions", "two"), alpha=_num(req, "alpha", 0.05, 0.001, 0.2),
                          tukey=bool(req.get("tukey", True)))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["response"] = req.get("column")
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "factors", "interactions", "alpha") if req.get(k) not in (None, "")}
    out["dataset_name"] = ds.name
    out["interpretation"] = interpret.glm(out)
    return out



def _flag(v: Any) -> bool:
    """可选开关：真/假、1/0、"true"/"false"；空着为假。"""
    if v in (None, "", False, 0, "0", "false", "False"):
        return False
    if v in (True, 1, "1", "true", "True"):
        return True
    raise InputError("开关参数须为真或假")


def _label_groups(v: Any) -> Optional[Dict[str, str]]:
    """标签 → 机理大类的对照表（可选）：{"入口阀关闭": "流量下降", ...}。"""
    if v in (None, "", {}):
        return None
    if not isinstance(v, dict) or len(v) > 200 or not all(isinstance(k, str) and isinstance(x, str) and k.strip() and x.strip()
                                                         and len(k) <= 100 and len(x) <= 100 for k, x in v.items()):
        raise InputError("机理大类对照表须是“标签 → 大类名”的文字对照（最多 200 条）", field="label_groups")
    return {k.strip(): x.strip() for k, x in v.items()}

def explain_alarm(req: Dict[str, Any]) -> Dict[str, Any]:
    """可解释报警。req: dataset、columns（1–30 个数值列）、ref_rows（前几行是受控参考数据）、
    alarm（报警所在行，从 1 数；不填就自动找）、after（从第几行起找，从 1 数）、method（auto/shewhart/ewma/cusum/t2）、
    alpha、window、label（历史故障标签列，可选）、row_label（行标签列，如时间，可选）。"""
    from ..stats import alarm as al
    ds = _dataset(req)
    cols = _cols_list(ds, req, "columns", 1, al.MAX_VARS, "变量列")
    for c in cols:
        if not ds.is_numeric(c):
            raise InputError(f"列「{c}」不是数值列")
    X = np.column_stack([ds.numeric(c) for c in cols])
    n = X.shape[0]
    if n - 1 < max(10, len(cols) + 2):   # 数据本身太少：先说清，不报“参考数据行数须在 10 到 0 之间”
        raise InputError(f"数据只有 {n} 行，太少：参考数据至少要 {max(10, len(cols) + 2)} 行，之后还要有监控数据")
    labels = row_labels = None
    if req.get("label"):
        if not isinstance(req["label"], str) or req["label"] not in ds.columns:
            raise InputError("没有所选的故障标签列")
        if req["label"] in cols:
            raise InputError("故障标签列不能同时作为变量列")
        labels = ds.text(req["label"])
    if req.get("row_label"):
        if req["row_label"] not in ds.columns:
            raise InputError("没有所选的行标签列")
        row_labels = ds.text(req["row_label"])
    method = req.get("method") or "auto"
    if method not in ("auto", "shewhart", "ewma", "cusum", "t2"):
        raise InputError("报警方法须为 auto、shewhart、ewma、cusum 或 t2")
    ref_rows = _num(req, "ref_rows", None, 3, al.MAX_ROWS, int, label="参考数据行数")
    alarm = req.get("alarm")
    alarm = None if alarm in (None, "") else _num(req, "alarm", None, 1, al.MAX_ROWS, int, label="报警所在的行") - 1
    after = req.get("after")
    after = None if after in (None, "") else _num(req, "after", None, 1, al.MAX_ROWS, int, label="从第几行起找报警") - 1
    if alarm is not None and isinstance(ref_rows, int) and ref_rows < n and not ref_rows <= alarm < n:
        # 两个界限分开说清楚：报警行要在参考数据之后，也不能超过数据的总行数（界面上的行号从 1 数）
        raise InputError(f"报警所在的行须在 {ref_rows + 1}–{n} 之间（前 {ref_rows} 行是参考数据，数据共 {n} 行）", field="alarm")
    try:
        arl0 = req.get("arl0")
        arl0 = None if arl0 in (None, "") else _num(req, "arl0", 370, 10, 1e5, label="在控 ARL0")
        if arl0 is None and req.get("alpha") in (None, ""):
            arl0 = 200.0 if len(cols) > 1 else 370.0      # 默认：单变量 370、多变量 200
        out = al.explain(X, cols, ref_rows, alarm=alarm, method=method, alpha=_num(req, "alpha", 0.0027, 1e-6, 0.2),
                         window=_num(req, "window", 200, 5, al.MAX_WINDOW, int, label="分析窗口（往前看多少个点）"), labels=labels,
                         row_labels=row_labels, after=after, arl0=arl0,
                         similar_check=_flag(req.get("similar_check")), label_groups=_label_groups(req.get("label_groups")))
    except stats.StatsError as e:
        raise InputError(str(e))
    if out.get("similar"):
        lab = (lambda i: str(row_labels[i]) if row_labels is not None else str(i + 1))
        for e in out["similar"]:
            e["row_labels"] = [lab(e["rows"][0]), lab(e["rows"][1])]
    out["n_rows"] = n
    out["label_column"] = req.get("label") or None
    out["input"] = {k: req.get(k) for k in ("dataset", "columns", "ref_rows", "alarm", "after", "method", "alpha", "arl0", "window",
                                             "label", "row_label") if req.get(k) not in (None, "")}
    out["dataset_name"] = ds.name
    out["interpretation"] = interpret.alarm(out)
    return out
