"""数据中心的数据预览（参考 Positron 的 Data Explorer）：每列概况条和临时排序 / 筛选。

- /api/data/profile：在整列上算每列的类型、缺失率、均值 / 标准差或不同取值个数，以及一个小直方图
  （数值列等宽分箱；文字列取出现最多的几个取值），网页画成每列一个小卡片。
- /api/data/explore：按筛选条件（列、运算符、值）和排序在整份数据上挑出行，只返回前几百行给预览表；
  不改动数据集本身。

两个接口都只读，数组运算一次过，百万行也只要零点几秒。
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Any, Dict, List

import numpy as np

from .api import InputError, _cell, _dataset, _num

HIST_BINS = 16
TOP_LEVELS = 6
MAX_FILTERS = 6
NUM_OPS = ("=", "!=", ">", ">=", "<", "<=", "missing", "present")
TEXT_OPS = ("=", "!=", "contains", "missing", "present")


def _f(v) -> Any:
    return float(v) if v is not None and math.isfinite(float(v)) else None


def column_profile(name: str, col) -> Dict[str, Any]:
    total = len(col)
    if isinstance(col, np.ndarray):
        ok = col[np.isfinite(col)]
        p: Dict[str, Any] = {"name": name, "kind": "number", "n": int(ok.size), "missing": int(total - ok.size),
                             "missing_rate": (total - ok.size) / total if total else 0.0}
        if ok.size:
            lo, hi = float(ok.min()), float(ok.max())
            distinct = int(np.unique(ok).size) if ok.size <= 200_000 else None
            p.update(mean=_f(ok.mean()), sd=_f(ok.std(ddof=1)) if ok.size > 1 else None, min=lo, max=hi,
                     distinct=distinct)
            # 取值很少（例如 0/1 标签、整数编码的分组）时按取值画条形，否则等宽分箱
            if distinct is not None and distinct <= 8:
                vals, cnt = np.unique(ok, return_counts=True)
                p["bars"] = [[_cell(v), int(c)] for v, c in zip(vals, cnt)]
            elif hi > lo:
                cnt, edges = np.histogram(ok, bins=HIST_BINS, range=(lo, hi))
                p["hist"] = {"lo": lo, "hi": hi, "counts": [int(c) for c in cnt]}
            else:
                p["hist"] = {"lo": lo, "hi": hi, "counts": [int(ok.size)]}
        return p
    filled = [v for v in col if v != ""]
    cnt = Counter(filled)
    top = cnt.most_common(TOP_LEVELS)
    other = len(filled) - sum(c for _, c in top)
    p = {"name": name, "kind": "text", "n": len(filled), "missing": total - len(filled),
         "missing_rate": (total - len(filled)) / total if total else 0.0, "distinct": len(cnt),
         "bars": [[k, int(c)] for k, c in top]}
    if other > 0:
        p["other"] = int(other)
    return p


def data_profile(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    cols = [column_profile(n, c) for n, c in ds.columns.items()]
    labels = set(ds.label_columns()) if hasattr(ds, "label_columns") else set()
    for p in cols:
        if p["name"] in labels:     # 事件标签列：故障前为空表示“不适用”，不算缺失
            p.update(role="label", not_applicable=p["missing"], missing=0, missing_rate=0.0)
    return {"dataset": ds.id, "rows": ds.rows, "columns": cols}


def _mask(ds, flt: Dict[str, Any]) -> np.ndarray:
    if not isinstance(flt, dict):
        raise InputError("筛选条件格式不对")
    name, op = flt.get("column"), str(flt.get("op", "="))
    if name not in ds.columns:
        raise InputError(f"没有列「{name}」")
    col = ds.columns[name]
    raw = flt.get("value", "")
    if isinstance(col, np.ndarray):
        if op not in NUM_OPS:
            raise InputError(f"数值列不支持运算符「{op}」")
        fin = np.isfinite(col)
        if op == "missing":
            return ~fin
        if op == "present":
            return fin
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise InputError(f"「{name}」是数值列，筛选值须为数字")
        with np.errstate(invalid="ignore"):
            m = {"=": col == v, "!=": col != v, ">": col > v, ">=": col >= v, "<": col < v, "<=": col <= v}[op]
        return m & fin
    if op not in TEXT_OPS:
        raise InputError(f"文字列不支持运算符「{op}」")
    arr = np.array(col, dtype=object)
    present = arr != ""
    if op == "missing":
        return ~present
    if op == "present":
        return present
    v = str(raw)
    if op == "=":
        return arr == v
    if op == "!=":
        return (arr != v) & present
    low = v.lower()
    return np.array([low in s.lower() for s in col], dtype=bool)


def data_explore(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    limit = _num(req, "limit", 200, 1, 500, int)
    filters = req.get("filters") or []
    if not isinstance(filters, list) or len(filters) > MAX_FILTERS:
        raise InputError(f"筛选条件最多 {MAX_FILTERS} 个")
    n = ds.rows
    mask = np.ones(n, dtype=bool)
    for f in filters:
        mask &= _mask(ds, f)
    idx = np.flatnonzero(mask)
    sort = req.get("sort") or None
    if sort:
        if not isinstance(sort, dict) or sort.get("column") not in ds.columns:
            raise InputError("排序的列不存在")
        desc = bool(sort.get("desc"))
        col = ds.columns[sort["column"]]
        if isinstance(col, np.ndarray):
            vals = col[idx]
            fin = np.isfinite(vals)
            good, bad = idx[fin], idx[~fin]
            order = np.argsort(-vals[fin] if desc else vals[fin], kind="stable")
            idx = np.concatenate([good[order], bad])          # 缺失值总排在最后
        else:
            good = [i for i in idx if col[i] != ""]
            bad = [i for i in idx if col[i] == ""]
            good.sort(key=lambda i: col[i], reverse=desc)
            idx = np.array(good + bad, dtype=int)
    total = int(idx.size)
    show = idx[:limit]
    names = list(ds.columns)
    rows = [[_cell(ds.columns[c][i]) for c in names] for i in show]
    return {"dataset": ds.id, "columns": names, "rows": rows, "index": [int(i) + 1 for i in show],
            "total": total, "all": n}


ROUTES = {
    "/api/data/profile": data_profile,
    "/api/data/explore": data_explore,
}
