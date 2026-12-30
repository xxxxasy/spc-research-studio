"""分析页与“多元与测量”页的第 3 轮功能：非正态能力、能力六合图、容差区间、合理子组检验，
嵌套型量具 R&R、属性一致性分析、量具线性与偏倚、类型 1 量具研究。

每个接口都返回计算结果和智能解读（quality_interpret.py）。路由见 ROUTES，由 server.py 合并。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from .. import stats
from ..stats import capability_ext as cx
from ..stats import distfit, msa, tolerance
from .analysis import _col, _labels, _opt_float, _spec
from .api import InputError, _dataset, _num
from . import quality_interpret as qi


def _subgroup(ds, req: Dict[str, Any]):
    sub = req.get("subgroup") or {}
    if not isinstance(sub, dict):
        raise InputError("子组设置格式无效")
    groups, size = None, None
    if sub.get("column"):
        groups = [float("nan") if g is None else g for g in _labels(ds, sub["column"])]
    elif sub.get("size"):
        # 子组大小至少 2：填 1 时以前把整列当成一个子组，组内 σ 算成整体 σ 还标成“合并标准差”（单值数据请选“单值”）
        size = _num(sub, "size", 2, 2, 1000, int, label="子组大小（单值数据请选“单值”）")
    return groups, size, sub


def _within(req: Dict[str, Any]) -> str:
    w = req.get("within", "auto")
    if not isinstance(w, str) or w not in ("auto", "pooled", "rbar", "sbar", "mr", "median_mr"):
        raise InputError("组内标准差方法无效")
    return w


# ---------------------------------------------------------------- 非正态过程能力
def nonnormal(req: Dict[str, Any]) -> Dict[str, Any]:
    """req: dataset、column、lsl、usl、dist（auto 或 distfit.DIST_NAMES 之一）、dists（参与比较的分布，可不填）。"""
    ds = _dataset(req)
    x = _col(ds, req.get("column"))
    dist = req.get("dist", "auto")
    if not isinstance(dist, str) or (dist != "auto" and dist not in distfit.DIST_NAMES):
        raise InputError("未知的分布，请在下拉框里选一种", field="dist")
    dists = req.get("dists") or None
    if dists is not None and (not isinstance(dists, list)
                              or not all(isinstance(d, str) and d in distfit.DIST_NAMES for d in dists)):
        raise InputError("参与比较的分布列表无效", field="dists")
    xf = x[np.isfinite(x)]
    if xf.size and float(np.ptp(xf)) == 0:   # 常数列：拟合分布时会出现 log(0)，先说清原因
        raise InputError("数据没有波动（所有值都相同），无法拟合分布，也算不出过程能力")
    lsl, usl = _opt_float(req, "lsl"), _opt_float(req, "usl")
    try:
        out = cx.nonnormal_capability(x, lsl, usl, dist=dist, dists=dists)
    except stats.StatsError as e:
        raise InputError(str(e))
    # 对照：变换后按正态计算的整体能力（Box-Cox、Johnson），失败的不列
    alt: List[Dict[str, Any]] = []
    for tr in ("none", "boxcox", "johnson"):
        try:
            c = stats.capability(x, lsl, usl, None, transform=tr)
            o = c.get("overall") or {}
            alt.append({"transform": tr, "Pp": o.get("Pp"), "Ppk": o.get("Ppk"),
                        "ppm": ((c.get("ppm") or {}).get("expected_overall") or {}).get("total"),
                        "normal_p": (c.get("normality") or {}).get("p"),
                        "detail": (c.get("johnson") or {}).get("equation") if tr == "johnson" else
                        ((c.get("boxcox") or {}).get("lambda_used") if tr == "boxcox" else None)})
        except stats.StatsError as e:
            alt.append({"transform": tr, "error": str(e)})
    out["transforms"] = alt
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "lsl", "usl", "dist") if req.get(k) not in (None, "")}
    out["interpretation"] = qi.nonnormal(out)
    return out


# ---------------------------------------------------------------- 能力六合图
def sixpack(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    x = _col(ds, req.get("column"))
    groups, size, sub = _subgroup(ds, req)
    try:
        out = cx.sixpack(x, *_spec(req),
                         groups=groups, size=size, within=_within(req), conf=_num(req, "conf", 0.95, 0.5, 0.999))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {"dataset": ds.name, "column": req.get("column"), "subgroup": sub or None}
    out["interpretation"] = qi.sixpack(out)
    return out


# ---------------------------------------------------------------- 容差区间
def tolerance_interval(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    x = _col(ds, req.get("column"))
    sides = req.get("sides", "two")
    method = req.get("method", "exact")
    try:
        out = tolerance.tolerance_interval(x, p=_num(req, "p", 0.90, 0.5, 0.9999), conf=_num(req, "conf", 0.95, 0.5, 0.9999),
                                           sides=sides, method=method)
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "p", "conf", "sides", "method") if req.get(k) not in (None, "")}
    out["interpretation"] = qi.tolerance(out)
    return out


# ---------------------------------------------------------------- 合理子组检验
def rational(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    x = _col(ds, req.get("column"))
    groups, size, sub = _subgroup(ds, req)
    if groups is None and size is None:
        raise InputError("请给出子组列或子组大小")
    try:
        out = cx.rational_subgroups(x, groups, size)
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {"dataset": ds.name, "column": req.get("column"), "subgroup": sub}
    out["interpretation"] = qi.rational(out)
    return out


# ---------------------------------------------------------------- 测量系统分析（第 3 轮）
def gage_nested(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    y = _col(ds, req.get("column"), "测量值列")
    if not req.get("operator"):
        raise InputError("嵌套型研究需要操作员列")
    for k, what in (("part", "零件列"), ("operator", "操作员列")):
        if not isinstance(req.get(k), str):
            raise InputError(f"请选择{what}", field=k)
    if len({req.get("column"), req.get("part"), req.get("operator")}) < 3:
        raise InputError("测量值、零件、操作员须是三个不同的列")
    try:
        out = msa.gauge_rr_nested(y, _labels(ds, req.get("part")), _labels(ds, req.get("operator")),
                                  tolerance=_opt_float(req, "tolerance"), k=_num(req, "k", 6.0, 1, 10),
                                  process_sd=_opt_float(req, "process_sd"))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "part", "operator", "tolerance", "k", "process_sd")
                    if req.get(k) not in (None, "")}
    out["interpretation"] = qi.gage_nested(out)
    return out


def _text_col(ds, name, label):
    if not isinstance(name, str) or name not in ds.columns:
        raise InputError(f"请选择{label}")
    return _labels(ds, name)


def attribute(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    resp = _text_col(ds, req.get("column"), "评级列")
    sample = _text_col(ds, req.get("sample"), "样品列")
    app = _text_col(ds, req.get("appraiser"), "检验员列")
    std = _text_col(ds, req.get("standard"), "标准列") if req.get("standard") else None
    cols = [c for c in (req.get("column"), req.get("sample"), req.get("appraiser"), req.get("standard")) if c]
    if len(set(cols)) != len(cols):
        raise InputError("评级、样品、检验员、标准须是不同的列")
    try:
        out = msa.attribute_agreement(resp, sample, app, std, ordinal=bool(req.get("ordinal")),
                                      conf=_num(req, "conf", 0.95, 0.5, 0.999))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "sample", "appraiser", "standard", "ordinal", "conf")
                    if req.get(k) not in (None, "")}
    out["interpretation"] = qi.attribute(out)
    return out


def linearity(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    y = _col(ds, req.get("column"), "测量值列")
    ref = _col(ds, req.get("reference"), "参考值列")
    part = _labels(ds, req["part"]) if req.get("part") else None
    try:
        out = msa.linearity_bias(y, ref, part, process_var=_opt_float(req, "process_var"),
                                 conf=_num(req, "conf", 0.95, 0.5, 0.999))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "reference", "part", "process_var") if req.get(k) not in (None, "")}
    out["interpretation"] = qi.linearity(out)
    return out


def type1(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    y = _col(ds, req.get("column"), "测量值列")
    ref = _opt_float(req, "reference")
    if ref is None:
        raise InputError("请填写参考值（标准件的值）")
    try:
        out = msa.type1_gage(y, ref, tolerance=_opt_float(req, "tolerance"), lsl=_opt_float(req, "lsl"), usl=_opt_float(req, "usl"),
                             k_pct=_num(req, "k_pct", 20.0, 0.1, 100), width=_num(req, "width", 6.0, 1, 10),
                             resolution=_opt_float(req, "resolution"), alpha=_num(req, "alpha", 0.05, 0.001, 0.2))
    except stats.StatsError as e:
        raise InputError(str(e))
    out["input"] = {k: req.get(k) for k in ("dataset", "column", "reference", "tolerance", "lsl", "usl", "k_pct", "width",
                                            "resolution") if req.get(k) not in (None, "")}
    out["interpretation"] = qi.type1(out)
    return out


ROUTES = {
    "/api/stats/capability_nonnormal": nonnormal,
    "/api/stats/sixpack": sixpack,
    "/api/stats/tolerance": tolerance_interval,
    "/api/stats/rational": rational,
    "/api/stats/gage_nested": gage_nested,
    "/api/stats/attribute": attribute,
    "/api/stats/gage_linearity": linearity,
    "/api/stats/gage_type1": type1,
}
