"""因果结构方程（SEM）模拟数据的网页接口（纯函数，便于测试）。

网页"因果模拟"区块通过这些函数解析方程、在图上编辑、实时预览，并把结果存成控制台数据集。
所有输入都交给 engine/causal.py 的白名单解析器检查，不对用户文字调用 eval / exec。
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Any, Dict, List, Optional

import numpy as np

from ..engine import causal
from ..engine.causal import CausalError
from .api import InputError, _num
from .store import STORE, DataError

PREVIEW_MAX = 2000


def _model(req: Dict[str, Any]) -> causal.Model:
    if not isinstance(req, dict):
        raise InputError("请求格式不对")
    try:
        if req.get("model") is not None:
            return causal.from_spec(req["model"])
        if req.get("text") is not None:
            if not isinstance(req["text"], str):
                raise InputError("结构方程须为文字，每行写成「变量 = 表达式」", field="text")
            return causal.parse_text(req["text"], req.get("kind") or None)
    except CausalError as e:
        raise InputError(str(e))
    raise InputError("请填写结构方程（每行写成「变量 = 表达式」）或画出因果图", field="text")


def _fault(req: Dict[str, Any]) -> Any:
    f = req.get("fault")
    if isinstance(f, dict) and (f.get("type") in (None, "", "none") or f.get("root") in (None, "", [])):
        return None
    return f


def causal_templates(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"templates": causal.templates(), "limits": causal.LIMITS,
            "fault_types": [{"key": k, "name": causal.FAULT_NAMES[k]} for k in causal.FAULT_TYPES],
            "functions": list(causal.FUNCS)}


def causal_parse(req: Dict[str, Any]) -> Dict[str, Any]:
    """{text 或 model} → 变量、方程、边、拓扑顺序、模型类型、警告、建议的节点位置。"""
    return _model(req).summary()


def causal_from_graph(req: Dict[str, Any]) -> Dict[str, Any]:
    """{nodes, edges} → 由图生成方程文本并重新解析（非线性项保存在节点 extra 里原样保留）。"""
    try:
        text = causal.graph_to_equations({"nodes": req.get("nodes"), "edges": req.get("edges")})
        m = causal.parse_text(text, req.get("kind") or None)
    except CausalError as e:
        raise InputError(str(e))
    out = m.summary()
    out["text"] = text
    return out


def _run(req: Dict[str, Any], n_default: int, n_max: int):
    m = _model(req)
    n = _num(req, "n", n_default, 10, n_max, int)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    burn_in = _num(req, "burn_in", 200, 0, causal.LIMITS["burn_in"], int)
    try:
        r = causal.simulate(m, n, seed, burn_in, _fault(req))
    except CausalError as e:
        raise InputError(str(e))
    return m, r, n, seed, burn_in


def _labels_summary(r: Dict[str, Any]) -> Dict[str, Any]:
    faults = r["faults"]
    return {"faults": faults, "roots": list(dict.fromkeys(f["root"] for f in faults)),
            "tau": min((f["tau"] for f in faults), default=None), "onset": r["onset"],
            "affected": list(r["onset"]), "mode": faults[0]["mode"] if faults else None}


def causal_preview(req: Dict[str, Any]) -> Dict[str, Any]:
    """实时预览：短序列（默认 300，最多 2000 点）+ 标签 + 相关系数矩阵。"""
    m, r, n, seed, _ = _run(req, 300, PREVIEW_MAX)
    cols = r["columns"]
    series = OrderedDict((v, [round(float(x), 4) for x in cols[v]]) for v in m.names)
    X = np.column_stack([cols[v] for v in m.names])
    with np.errstate(all="ignore"):
        corr = np.corrcoef(X, rowvar=False) if X.shape[0] > 1 else np.full((len(m.names),) * 2, np.nan)
    corr = np.atleast_2d(corr)
    matrix = [[(round(float(v), 3) if np.isfinite(v) else None) for v in row] for row in corr]
    stats = [{"name": v, "mean": round(float(cols[v].mean()), 4), "sd": round(float(cols[v].std(ddof=1)), 4)
              if n > 1 else None} for v in m.names]
    return {"n": n, "seed": seed, "series": series, "labels": _labels_summary(r),
            "fault": [int(v) for v in cols["fault"]], "corr": {"names": m.names, "matrix": matrix},
            "stats": stats, "warnings": r["warnings"], "kind": m.kind, "model": m.summary()}


def causal_simulate(req: Dict[str, Any]) -> Dict[str, Any]:
    """按方程与故障设置生成数据集并存入控制台数据集仓库（元信息里保存完整方程、故障与种子，可精确重现）。"""
    m, r, n, seed, burn_in = _run(req, 1000, causal.LIMITS["n"])
    labels = _labels_summary(r)
    if labels["roots"]:
        fdesc = "，".join(f"{f['root']} {causal.FAULT_NAMES[f['type']]}"
                         f"{'（传感器）' if f['mode'] == 'sensor' else ''} τ={f['tau']}" for f in r["faults"])
    else:
        fdesc = "无故障"
    name = str(req.get("name") or f"因果模拟：{len(m.names)} 个变量（{'动态' if m.kind == 'dynamic' else '静态'}），{fdesc}")
    meta = {"generator": "causal_sem", "model_kind": m.kind, "model_text": r["text"], "fault": r["faults"],
            "seed": seed, "n": n, "burn_in": burn_in, "onset": r["onset"], "roots": labels["roots"],
            "variables": m.names,
            "labels": "fault=1 表示故障已开始（t≥τ）；root_cause 为根因变量；affected 为该时刻分布已改变的变量（逗号分隔）",
            "note": "用同样的 model_text、fault、seed、n、burn_in 调用因果模拟可精确重现本数据集"}
    try:
        ds = STORE.add(name, r["columns"], "simulated", meta)
    except DataError as e:
        raise InputError(str(e))
    return {"dataset": ds.info(), "datasets": STORE.list(), "warnings": r["warnings"], "labels": labels}


ROUTES: Dict[str, Any] = {
    "/api/causal/parse": causal_parse,
    "/api/causal/from_graph": causal_from_graph,
    "/api/causal/preview": causal_preview,
    "/api/causal/simulate": causal_simulate,
    "/api/causal/templates": causal_templates,
}
