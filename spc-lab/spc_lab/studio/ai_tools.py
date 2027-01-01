"""AI 助手的扩展工具与按需加载的工具组。

assistant.py 里原有 19 个工具；这里补上控制台其余“只读或只生成新结果”的功能（可调神经网络、因果数据设计、
过程能力扩展、第一阶段 / VSI / 估计参数 ARL、可解释性、案例一键分析、知识库检索、报告与论文草稿等），
并把全部工具分成组：每次请求只带“核心组 + 当前页面相关的组 + 这段对话里已经用过 / 加载过的组”，
模型需要别的功能时调用 load_tool_group。这样工具变多以后，每次请求的 token 不跟着翻几倍，小模型也不容易选错。

约束（与 assistant.py 相同，工具清单里根本没有这些操作）
- 每个工具调用的都是 server.py ROUTES 里同一个接口函数，参数检查也是同一套；这里只做“去掉画图用的大数组、
  去掉本机路径”的精简，不另写算法。
- 自定义统计量只接受白名单公式写法（kind 固定为 formula），代码写法的统计量不给 AI。唯一能运行代码的是
  run_data_code（datacode_api.py）：只处理数据、结果存成新数据集，在受限的子进程里运行（不能联网、不能读写文件，
  见 spc_lab/sandbox/datacode.py），用户可以在“数据”页关掉；
  可解释性接口要么用已保存的统计量编号，要么用公式。
- 不删除、不覆盖：保存只能新建（不接受 id），删除数据集、改设置、改密钥、导入 / 确认插件、联网下载、
  读写本机任意文件的接口都不在这里。删数据集只能用 request_delete_datasets 提出请求（见 ai_delete.py）：
  它只登记，网页弹确认框，用户点“确认删除”后网页调 /api/ai/delete_confirm 才删；这个接口不在工具里。
- 原始数据行：沿用 assistant 的同意开关（_RAW），没勾选时只给摘要。

工具组和页面的对照见 GROUPS、PAGE_GROUPS。token 估算见 token_report()（python -m spc_lab.studio.ai_tools）。
"""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .api import InputError

Tool = Tuple[str, str, Dict[str, Any], Callable[[Dict[str, Any]], Dict[str, Any]]]

# ====================================================================== 通用小件
_OBJ = {"type": "object"}
_STR = {"type": "string"}
_NUM = {"type": "number"}
_INT = {"type": "integer"}
_BOOL = {"type": "boolean"}
_STRS = {"type": "array", "items": {"type": "string"}}
_NUMS = {"type": "array", "items": {"type": "number"}}
_DS = {"type": "string", "description": "数据集编号，如 d1"}
_COL = {"type": "string", "description": "列名"}
_SEED_SIM = {"type": "integer", "description": "随机种子；不填时用模拟页的默认种子 20261212（结果的 used_settings 里写着实际用的）"}
_TARGET_SIM = {"type": "number", "description": "目标在控 ARL₀；不填时单变量 370、多元 200（同模拟页）"}
_FORMULA_KIND = {"type": "string", "enum": ["formula"], "description": "只能是 formula（公式写法）；代码写法须用户自己在网页上填写"}


def _schema(props: Dict[str, Any], required: Sequence[str] = ()) -> Dict[str, Any]:
    s: Dict[str, Any] = {"type": "object", "properties": props}
    if required:
        s["required"] = list(required)
    return s


def _A():
    from . import assistant
    return assistant


def _raw_ok() -> bool:
    return _A()._RAW.get()


def _pick(a: Dict[str, Any], keys: Iterable[str]) -> Dict[str, Any]:
    return {k: a[k] for k in keys if k in a}


MAX_NUMS = 20   # 新工具结果里长于这个的数字列表（画图用的逐点数值）只报个数


def _zh(v: Any) -> Any:
    """中英双语的结果只留中文（{zh, en} → zh；去掉 *_en 和 en 字段），省一半篇幅。"""
    if isinstance(v, dict):
        if "zh" in v and set(v) <= {"zh", "en"}:
            return _zh(v["zh"])
        return {k: _zh(x) for k, x in v.items() if k != "en" and not k.endswith("_en")}
    if isinstance(v, list):
        return [_zh(x) for x in v]
    return v


def _short_nums(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _short_nums(x) for k, x in v.items()}
    if isinstance(v, list):
        if len(v) > MAX_NUMS and all((isinstance(x, (int, float)) and not isinstance(x, bool)) or x is None for x in v):
            return f"（{len(v)} 个数值，已省略）"
        return [_short_nums(x) for x in v]
    return v


def _slim(r: Any, drop: Sequence[str] = ()) -> Any:
    """去掉画图用的大数组（与 assistant._strip_deep 同一规则，另把长数字列表缩成个数）、只留中文，保留规则解读。"""
    if not isinstance(r, dict):
        return r
    r = {k: v for k, v in r.items() if k not in drop}
    it = r.pop("interpretation", None)
    r = _short_nums(_zh(_A()._strip_deep(r)))
    if it is not None:
        r["interpretation"] = it
    return r


def _wrap(fn: Callable[[Dict[str, Any]], Dict[str, Any]], drop: Sequence[str] = (),
          fix: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None) -> Callable[[Dict[str, Any]], Dict[str, Any]]:
    def run(a):
        req = dict(a)
        if fix:
            req = fix(req)
        return _slim(fn(req), drop)
    return run


def _subgroup(a: Dict[str, Any]) -> Dict[str, Any]:
    """subgroup_column / subgroup_size（与 capability_analysis 相同的写法）→ 接口的 subgroup 对象。"""
    a = dict(a)
    col, size = a.pop("subgroup_column", None), a.pop("subgroup_size", None)
    if col:
        a["subgroup"] = {"column": col}
    elif size:
        a["subgroup"] = {"size": size}
    return a


def _nn_arch_text(arch: Any) -> Any:
    from . import nnarch
    try:
        return nnarch.canonical(arch)
    except nnarch.NNArchError as e:
        raise InputError(str(e))


def fix_charts(req: Dict[str, Any]) -> Dict[str, Any]:
    """charts / chart 里 nn_custom 的 arch 若是 JSON 对象，换成规范文本（控制图库的参数是文字）。"""
    def one(c):
        if isinstance(c, dict) and c.get("method") == "nn_custom" and isinstance(c.get("params"), dict):
            arch = c["params"].get("arch")
            if isinstance(arch, (dict, list)):
                c = dict(c, params=dict(c["params"], arch=_nn_arch_text(arch)))
        return c
    if isinstance(req.get("charts"), list):
        req["charts"] = [one(c) for c in req["charts"]]
    if isinstance(req.get("chart"), dict):
        req["chart"] = one(req["chart"])
    return req


# ====================================================================== 数据中心
def _t_profile(a):
    from . import datapreview
    r = datapreview.data_profile({"dataset": a.get("dataset")})
    for c in r.get("columns", []):
        c.pop("hist", None)
        if not _raw_ok():
            c.pop("top", None)   # 文字列出现最多的取值也是原始内容
    return r


def _t_explore(a):
    from . import datapreview
    req = _pick(a, ("dataset", "filters", "sort", "limit"))
    if not _raw_ok():
        req["limit"] = 1
    else:
        req["limit"] = min(int(a.get("limit") or 20), _A().MAX_RAW_ROWS)
    r = datapreview.data_explore(req)
    out = {"dataset": r["dataset"], "columns": r["columns"], "matched": r["total"], "rows_total": r["all"]}
    if _raw_ok():
        out.update(rows=r["rows"], row_numbers=r["index"])
    else:
        out["note"] = _A().RAW_OFF_NOTE
    return out


def _t_health(a):
    from . import health_api
    r = health_api.check(_pick(a, ("dataset", "columns", "time_col", "label_col", "max_lag")))
    adv = r.get("advice") or {}
    rules = [{"id": x.get("id"), "priority": x.get("priority"), **{k: (x.get("zh") or {}).get(k) for k in ("title", "action", "why")},
              "charts": [c.get("key") for c in x.get("cc_charts") or []], "cites": x.get("cite_ids")}
             for x in adv.get("rules") or []]
    out = {"input": r.get("input"), "status": r.get("status"),
           "checks": [{k: c.get(k) for k in ("key", "name", "status", "value", "explain")} for c in r.get("checks") or []],
           "summary": (r.get("ai_summary") or {}).get("meta"),
           "advice": {"rules": rules, "plan": adv.get("plan"), "note": adv.get("note")}}
    if r.get("interpretation") is not None:
        out["interpretation"] = r["interpretation"]
    return _slim(out)


def _t_time_merge(a):
    from . import timemerge_api
    r = timemerge_api.time_merge(a)
    rep = r["report"]
    for i in rep.get("inputs") or []:
        i.pop("bad_examples", None)          # 读不出来的时间原文也是原始数据
        i["warnings"] = [w.get("text") for w in (i.get("warnings") or [])][:10]
    return _slim({"dataset": _A()._ds_brief(r["dataset"]), "note": r["note"], "report": rep})


def _t_data_code(a):
    from . import datacode_api
    return datacode_api.ai_tool(a)


def _t_struct_catalog(a):
    from . import structures
    c = structures.catalog_api()
    key = a.get("key")
    if key:
        s = next((s for s in c["structures"] if s["key"] == key), None)
        if s is None:
            raise InputError(f"没有这种预设结构：{str(key)[:40]}（不带 key 调用可看全部）")
        faults = {k: {"name": c["faults"][k]["name_zh"],
                      "params": {p["key"]: p["default"] for p in c["faults"][k]["params"]}}
                  for k in s["faults"] if k in c["faults"]}
        return {"key": s["key"], "group": s["group"], "name": s["name_zh"], "desc": s["desc_zh"],
                "params": [{k: p[k] for k in ("key", "label_zh", "default", "lo", "hi", "kind", "choices")
                            if p.get(k) not in (None, [], "")} for p in s["params"]],
                "faults": faults, "default_fault": s.get("default_fault"),
                "refs": [r.get("text") for r in s.get("refs") or []], "limits": c["limits"]}
    return {"structures": [{"key": s["key"], "group": s["group"], "name": s["name_zh"]} for s in c["structures"]],
            "how": "structure_catalog(key) 看某种结构的参数、可用故障和出处，再用 structure_simulate 生成"}


def _t_struct_sim(a):
    from . import structures
    r = structures.simulate_api(_pick(a, ("structure", "params", "fault", "n", "seed", "name")))
    return {"dataset": _A()._ds_brief(r["dataset"]), **{k: r[k] for k in ("warnings",) if k in r}}


def _t_fault_view(a):
    from . import structures
    r = structures.dataset_view_api({"dataset": a.get("dataset")})
    return _slim(r, drop=("series", "paths", "x", "y"))


# ====================================================================== 因果数据设计
_CAUSAL_FAULT = {"description": "故障：{root 根因变量（可为列表）, type, delta, tau, period, prob, mode: propagate 沿方程传播 | sensor 只改观测}，"
                                "或这样的列表（最多 10 个）；不填为无故障",
                 "type": ["object", "array"]}


def _causal_summary(r: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("variables", "equations", "edges", "order", "kind", "max_lag", "linear", "warnings", "text", "spectral_radius")
    out = {k: r[k] for k in keep if k in r}
    out["noise"] = {n["name"]: {k: n[k] for k in ("noise", "noise_sd") if k in n} for n in r.get("nodes") or []}
    return out


def _t_causal_templates(a):
    from . import causal_api
    r = causal_api.causal_templates()
    return {"templates": [{k: t.get(k) for k in ("key", "name", "description", "text", "fault", "kind", "variables")}
                          for t in r["templates"]],
            "fault_types": r["fault_types"], "functions": r["functions"], "limits": r["limits"]}


EDIT_OPS = ("add_edge", "remove_edge", "set_coef", "add_variable", "remove_variable", "set_noise")


def _apply_edits(summary: Dict[str, Any], edits: Any) -> Dict[str, Any]:
    """在解析出的图（nodes, edges）上做小改动，再由 causal_from_graph 生成方程（非线性项在节点 extra 里原样保留）。"""
    if not isinstance(edits, list) or not 1 <= len(edits) <= 50:
        raise InputError("edits 须为 1–50 条改动的列表，每条形如 {op: add_edge, from: x1, to: x2, coef: 0.5, lag: 0}")
    nodes = [dict(n) for n in summary.get("nodes") or []]
    edges = [dict(e) for e in summary.get("edges") or []]
    names = [n["name"] for n in nodes]
    for i, e in enumerate(edits, 1):
        if not isinstance(e, dict) or e.get("op") not in EDIT_OPS:
            raise InputError(f"第 {i} 条改动的 op 须为 {'、'.join(EDIT_OPS)} 之一")
        op, a, b = e["op"], e.get("from"), e.get("to")
        lag = e.get("lag", 0) or 0
        if op in ("add_edge", "remove_edge", "set_coef"):
            if a not in names or b not in names:
                raise InputError(f"第 {i} 条改动：from / to 须为已有变量（{'、'.join(names)}）")
            same = [x for x in edges if x["from"] == a and x["to"] == b and int(x.get("lag") or 0) == int(lag)]
            if op == "remove_edge":
                if not same:
                    raise InputError(f"第 {i} 条改动：没有 {a} → {b}（滞后 {lag}）这条边")
                if same[0].get("nonlinear"):   # 非线性部分在方程里，只删边删不掉
                    raise InputError(f"第 {i} 条改动：{a} → {b} 含非线性项，请直接改方程文本")
                edges = [x for x in edges if x not in same]
            else:
                if not isinstance(e.get("coef"), (int, float)) or isinstance(e.get("coef"), bool):
                    raise InputError(f"第 {i} 条改动：coef 须为数字")
                if op == "set_coef" and not same:
                    raise InputError(f"第 {i} 条改动：没有 {a} → {b}（滞后 {lag}）这条边，要新加请用 add_edge")
                if same and same[0].get("nonlinear"):
                    if op == "set_coef" and same[0].get("coef") is not None:
                        # 同一父变量既有线性项又有非线性项：只改线性部分的系数，非线性部分留在方程里
                        same[0]["coef"] = float(e["coef"])
                        continue
                    raise InputError(f"第 {i} 条改动：{a} → {b} 是非线性项，请直接改方程文本")
                edges = [x for x in edges if x not in same] + [{"from": a, "to": b, "coef": float(e["coef"]), "lag": int(lag)}]
        elif op == "add_variable":
            nm = e.get("name")
            if not isinstance(nm, str) or nm in names:
                raise InputError(f"第 {i} 条改动：新变量须有一个不重复的名字 name")
            nodes.append({"name": nm, "noise_sd": e.get("noise_sd", 1.0), "noise": e.get("noise", "normal")})
            names.append(nm)
        elif op == "remove_variable":
            nm = e.get("name")
            if nm not in names:
                raise InputError(f"第 {i} 条改动：没有变量 {nm}")
            if any(nm in str(n.get("extra") or "") for n in nodes if n["name"] != nm):
                raise InputError(f"第 {i} 条改动：{nm} 出现在别的变量的非线性项里，请直接改方程文本")
            nodes = [n for n in nodes if n["name"] != nm]
            edges = [x for x in edges if nm not in (x["from"], x["to"])]
            names.remove(nm)
        else:   # set_noise
            nm = e.get("name")
            node = next((n for n in nodes if n["name"] == nm), None)
            if node is None:
                raise InputError(f"第 {i} 条改动：没有变量 {nm}")
            for k in ("noise_sd", "noise", "df"):
                if k in e:
                    node[k] = e[k]
    return {"nodes": nodes, "edges": edges}


def _t_causal_check(a):
    from . import causal_api
    if a.get("nodes") is not None:
        r = causal_api.causal_from_graph({"nodes": a.get("nodes"), "edges": a.get("edges") or [], "kind": a.get("kind")})
    else:
        r = causal_api.causal_parse(_pick(a, ("text", "kind")))
        if a.get("edits") is not None:
            r = causal_api.causal_from_graph({**_apply_edits(r, a["edits"]), "kind": a.get("kind")})
    return _causal_summary(r)


def _t_causal_preview(a):
    from . import causal_api
    r = causal_api.causal_preview(_pick(a, ("text", "kind", "fault", "n", "seed", "burn_in")))
    return {k: r[k] for k in ("n", "seed", "labels", "corr", "stats", "warnings", "kind") if k in r}


def _t_causal_sim(a):
    from . import causal_api
    r = causal_api.causal_simulate(_pick(a, ("text", "kind", "fault", "n", "seed", "burn_in", "name")))
    return {"dataset": _A()._ds_brief(r["dataset"]), "labels": r["labels"], "warnings": r["warnings"]}


# ====================================================================== 可调神经网络
def _nn_req(a: Dict[str, Any]) -> Dict[str, Any]:
    from . import nnarch
    req = dict(a)
    if req.get("arch") in (None, "", {}):
        key = req.pop("template", None) or "mlp_ae"
        if key not in nnarch.TEMPLATES:
            raise InputError(f"没有这个网络模板：{key}（可选 {'、'.join(nnarch.TEMPLATES)}）")
        req["arch"] = nnarch.template_arch(key)
    return req


def _t_nn_templates(a):
    from . import nnarch, nnarch_api
    r = nnarch_api.templates_api({})
    key = a.get("key")
    if key:
        t = next((t for t in r["templates"] if t["key"] == key), None)
        if t is None:
            raise InputError(f"没有这个网络模板：{key}（可选 {'、'.join(x['key'] for x in r['templates'])}）")
        chk = _t_nn_check({"arch": t["arch"], "p": a.get("p", 1)})
        return {"template": {k: t[k] for k in ("key", "name", "desc", "ref", "arch")}, "check": chk}
    return {"templates": [{"key": t["key"], "name": t["name"], "desc": t["desc"], "task": t["arch"]["task"],
                           "window": t["arch"]["window"], "n_layers": len(t["arch"]["layers"])} for t in r["templates"]],
            "layer_types": r["layer_types"], "activations": r["activations"], "limits": r["limits"],
            "how": "nn_templates(key) 看模板的完整结构 arch；改好后 nn_check 检查，nn_train 训练校准，"
                   "或把 {type: library, method: nn_custom, params: {arch, n_train, epochs}} 放进 run_arl_study 的 charts 与其他图比较"}


def _t_nn_check(a):
    from . import nnarch_api
    r = nnarch_api.validate_api(_pick(_nn_req(a), ("arch", "p", "n_train", "epochs", "batch")))
    r.pop("layout", None)
    r["layers"] = [{k: v for k, v in L.items() if k in ("id", "type", "out_shape", "params", "explain", "out", "shape",
                                                           "n_params", "summary")} or L for L in r["layers"]]
    return r


def _t_nn_train(a):
    from . import nnarch_api
    req = _pick(_nn_req(a), ("arch", "source", "process", "fault", "target_arl0", "train", "length", "dataset", "columns",
                             "phase1", "train_frac", "budget"))
    if req.get("budget") not in (None, "fast", "std"):
        raise InputError("budget 须为 std（标准，默认）或 fast（快速粗估）")
    req["budget"] = req.get("budget") or "std"
    r = nnarch_api.train_api(req)
    r["train"] = {k: v for k, v in r["train"].items() if k not in ("loss", "val_loss")}
    path = r.get("path") or {}
    r["path"] = {k: v for k, v in path.items() if k not in ("stat", "alarms")}
    r["path"]["n_alarms"] = len(path.get("alarms") or [])
    r["path"]["alarms_first_20"] = (path.get("alarms") or [])[:20]
    r["chart_spec"]["params"] = dict(r["chart_spec"]["params"])
    r["use_in_arl"] = "把 chart_spec 原样放进 run_arl_study / compare_charts / arl_sweep 的 charts，就能和其他控制图在同一 ARL₀ 下比较"
    return _slim(r)


def _t_nn_export(a):
    from . import nnarch_api
    fmt = a.get("format", "pytorch")
    if fmt not in ("pytorch", "numpy"):
        raise InputError("这里只能导出 PyTorch 或 numpy 代码（format 填 pytorch 或 numpy）；结构图 draw.io / PPTX 请用户在“神经网络结构”页导出")
    r = nnarch_api.export_api({**_pick(_nn_req(a), ("arch", "p", "train", "h")), "format": fmt})
    return {"filename": r["filename"], "text": r["text"],
            "note": "这是生成的代码文字，控制台没有运行它；用户可在“神经网络结构”页下载同样的文件"}


# ====================================================================== 方法设计（公式写法的自定义统计量）
def _formula(a: Dict[str, Any]) -> Dict[str, Any]:
    req = dict(a)
    if req.get("kind") not in (None, "formula"):
        raise InputError("AI 助手只能用公式写法（kind=formula）；代码写法请用户自己在“定义统计量”页填写")
    req["kind"] = "formula"
    req.pop("id", None)
    return req


def _method_brief(m: Dict[str, Any], text: bool = False) -> Dict[str, Any]:
    keys = ("id", "name", "kind", "dim", "family", "direction", "description", "params", "latex", "created", "updated")
    out = {k: m.get(k) for k in keys if m.get(k) not in (None, "", [])}
    if text:
        out["text"] = m.get("text")
    return out


def _t_methods_list(a):
    from . import method_api
    r = method_api.list_api({})
    return {"methods": [_method_brief(m) for m in r["methods"]], "errors": r.get("errors") or [],
            "how": "这些统计量也在 list_chart_methods 里（键即 id），可直接放进 run_arl_study 的 charts：{type: library, method: id}"}


def _t_method_get(a):
    from . import method_api
    return {"method": _method_brief(method_api.get_api({"id": a.get("id")})["method"], text=True)}


def _t_formula_validate(a):
    from . import method_api
    r = method_api.validate_api(_pick(_formula(a), ("kind", "text", "params", "init", "direction", "dim", "corr")))
    r.pop("preview", None)
    return _slim(r)


def _t_formula_save(a):
    from . import method_api
    r = method_api.save_api(_pick(_formula(a), ("kind", "text", "params", "init", "direction", "dim", "corr", "name",
                                                "description", "formula_tex", "notes")))
    return {"method": _method_brief(r["method"]), "chart_spec": r["chart_spec"],
            "note": "已新建并登记到控制图库：把 chart_spec 放进 run_arl_study 的 charts 即可按同一 ARL₀ 校准比较"}


def _t_methods_text(a):
    from . import method_api
    if a.get("id"):   # 给了 id：按已保存的统计量写，公式那一支的参数用不上（结果里写明）
        r = method_api.methods_text_api(_pick(a, ("id", "calibration")))
        skipped = [k for k in ("text", "params", "init", "direction", "dim", "name", "kind") if k in a]
        if skipped:
            r = dict(r, unused_args={"params": skipped})
        return r
    return method_api.methods_text_api(_pick(_formula(a), ("kind", "text", "params", "init", "direction", "dim", "name",
                                                           "calibration")))


def _t_plan_text(a):
    from . import method_api
    return _slim(method_api.plan_upload_api({"text": a.get("text"), "use_ai": False}))


# ====================================================================== 可解释性
def _defn_req(a: Dict[str, Any]) -> Dict[str, Any]:
    return dict(a) if a.get("method_id") else _formula(a)


def _t_interp_check(a):
    from . import interpret_api
    return _slim(interpret_api.check_api(_defn_req(a)))


def _t_interp_decompose(a):
    from . import interpret_api
    return _slim(interpret_api.decompose_api(_defn_req(a)), drop=("contrib", "series", "t"))


def _t_interp_model(a):
    from . import interpret_api
    return _slim(interpret_api.model_api(dict(a)), drop=("contrib", "series", "t"))


def _t_diag_methods(a):
    from . import interpret_api
    return {"methods": interpret_api.diagnosis_methods_api({})["methods"]}


def _t_diagnosis(a):
    from . import interpret_api
    return _slim(interpret_api.diagnosis_api(dict(a)), drop=("t",))


# ====================================================================== 仿真实验
def _t_sweep(a):
    from . import sweep
    A = _A()
    req = fix_charts(dict(a))
    req.pop("format", None)
    req.pop("result", None)
    req, filled = A.page_defaults(req, {"seed": A.PAGE_SEED})   # 扫描页读“单条路径与 ARL”页的种子；目标 ARL₀ 接口已按维数取 370 / 200
    r = sweep.sweep_api(req)
    cfg = r.get("config") or {}
    used = {k: cfg.get(k) for k in ("seed", "target_arl0", "method", "precision", "n_runs", "max_runs", "n_oc", "rel_tol")}
    used["steady"] = r.get("steady")
    return A.with_used(_slim(r, drop=("curves", "exports", "config")), used, filled)


def _t_arl_est(a):
    from . import phase1_api
    A = _A()
    req, filled = A.page_defaults(fix_charts(dict(a)), {"seed": A.PAGE_SEED,
                                                       "target_arl0": A.sim_page_target(a.get("process"))})
    r = _slim(phase1_api.arl_estimated(req))
    return A.with_used(r, {"seed": req["seed"], "target_arl0": req["target_arl0"],
                           "precision": req.get("precision", "std")}, filled) if filled else r


def _t_phase1_size(a):
    from . import phase1_api
    A = _A()
    req, filled = A.page_defaults(fix_charts(dict(a)), {"seed": A.PAGE_SEED,
                                                       "target_arl0": A.sim_page_target(a.get("process"))})
    r = _slim(phase1_api.phase1_size(req))
    return A.with_used(r, {"seed": req["seed"], "target_arl0": req["target_arl0"]}, filled) if filled else r


def _t_vsi(a):
    from . import phase1_api
    A = _A()
    req, filled = A.page_defaults(dict(a), {"seed": A.PAGE_SEED, "target_arl0": A.VSI_PAGE_TARGET})
    r = _slim(phase1_api.vsi_api(req))
    return A.with_used(r, {"seed": req["seed"], "target_arl0": req["target_arl0"]}, filled) if filled else r


def _t_simfigs(a):
    from . import simfigs
    A = _A()
    req = fix_charts(dict(a))
    if not req.get("figures"):
        req["figures"] = ["arl"]
    req, filled = A.page_defaults(req, {"seed": A.PAGE_SEED})   # 论文图页读“单条路径与 ARL”页的种子
    r = _slim(simfigs.simfigs_api(req))
    return A.with_used(r, {"seed": req["seed"]}, filled) if filled else r


def _qa(fname: str) -> Callable[[Dict[str, Any]], Dict[str, Any]]:
    """quality_api 里的同名接口函数（用时再导入）。"""
    def call(req):
        from . import quality_api
        return getattr(quality_api, fname)(req)
    return call


# ====================================================================== 质量控制图（扩展）
def _t_rules_arl(a):
    from . import cc_api
    return cc_api.rules_arl(_pick(a, ("rules", "rule_params", "reps")))


def _t_ml_monitor(a):
    from . import ml_api
    return _slim(ml_api.ml_monitor(_pick(a, ("dataset", "columns", "phase1", "holdout", "method", "params", "target_arl0",
                                             "n_paths", "seed", "smooth"))), drop=("explain",))


# ====================================================================== 案例应用
def _t_case_list(a):
    from . import realcases
    r = realcases.datasets_api({})
    def brief(d):
        return {k: d.get(k) for k in ("kind", "key", "id", "name", "rows", "cols", "suggest", "license", "hidden", "loaded")
                if d.get(k) not in (None, "", [])}
    return {k: [brief(d) for d in r.get(k) or []] for k in ("builtin", "public", "mine", "library")}


def _t_case_open(a):
    from . import realcases
    r = realcases.open_api(_pick(a, ("kind", "key", "name", "id")))
    return {"dataset": _A()._ds_brief(r["dataset"]), "plan": r.get("plan")}


def _t_case_run(a):
    from . import realcases
    r = realcases.run_api(_pick(a, ("dataset", "column", "by", "chart", "phase1", "label_col")))
    out = {"plan": r.get("plan"), "chart": _A().slim_chart(r.get("result") or {}), "diagnosis": r.get("diagnosis"),
           "arl0": r.get("arl0"), "next": r.get("next")}
    ci = r.get("case_interpretation")
    out = _slim(out)
    if ci is not None:
        out["interpretation"] = ci
    return out


# ====================================================================== 文献知识库（只读、只在本机）
def _t_kn_search(a):
    from . import knowledge_api
    r = knowledge_api.list_api(_pick(a, ("q", "chart", "data_type", "year", "source")))
    cards = [{k: c.get(k) for k in ("id", "title", "authors", "year", "venue", "charts", "data_type", "source", "excluded")
              if c.get(k) not in (None, "", [])} for c in r.get("cards") or []]
    facets = {k: [f.get("key") if isinstance(f, dict) else f for f in v] for k, v in (r.get("facets") or {}).items()
              if isinstance(v, list)}
    return {"cards": cards[:40], "n_cards": len(cards), "total": r.get("total"), "facets": facets}


def _t_kn_get(a):
    from . import knowledge_api
    r = knowledge_api.get_api({"id": a.get("id")})
    return {"markdown": r.get("markdown"), "related": [c.get("id") for c in (r.get("card") or {}).get("related") or []
                                                       if isinstance(c, dict)]}


def _t_kn_ask(a):
    from . import knowledge_api
    if not isinstance(a.get("question"), str) or not a["question"].strip():
        raise InputError("question 须为一句问题（文字）")
    return _slim(knowledge_api.ask_api({"question": a.get("question"), "mode": "local"}))


def _t_kn_patterns(a):
    from . import knowledge_api
    r = knowledge_api.patterns_api({})
    facets = {}
    for k, f in (r.get("facets") or {}).items():
        if isinstance(f, dict) and isinstance(f.get("items"), list):
            facets[k] = {"label": f.get("label"), "items": [{"value": i.get("label") or i.get("value"), "count": i.get("count")}
                                                            for i in f["items"] if isinstance(i, dict)]}
    return _slim({"n_cards": r.get("n_cards"), "facets": facets, "stats": r.get("stats"),
                  "observations": r.get("observations")})


def _t_public_catalog(a):
    from . import samples
    r = samples.catalog_api({})
    keep = ("name", "title_zh", "use", "kind", "license", "in_repo", "downloaded", "loaded", "rows", "size", "source_page")
    return {"datasets": [{k: d.get(k) for k in keep if d.get(k) not in (None, "", [])} for d in r.get("datasets") or []],
            "note": "in_repo / downloaded 为真的可用 open_real_dataset（kind=builtin 或 public）载入；其余需要用户自己在“数据”页下载"}


# ====================================================================== 研究笔记本（只读；模板只生成不保存）
def _t_nb_list(a):
    from . import notebook
    r = notebook.list_api(_pick(a, ("kind",)))
    ents = [{k: e.get(k) for k in ("id", "kind", "title", "topic", "status", "updated", "frozen", "stage", "done")
             if e.get(k) not in (None, "", [])} for e in r.get("entries") or []]
    return {"entries": ents[:60], "n": len(ents), "counts": r.get("counts"), "project": r.get("project")}


def _t_nb_get(a):
    from . import notebook
    r = notebook.markdown_api({"id": a.get("id")})
    return {"text": r.get("text")}


def _t_nb_template(a):
    from . import notebook
    r = notebook.template_api(_pick(a, ("topic", "plan_kind")))
    r["note"] = "只生成了模板，没有存进笔记本；用户可在“研究笔记本”页新建方案时使用"
    return r


# ====================================================================== 报告与论文（只生成文字，不保存、不导出文件）
_INSIGHT_SECS = (("checks", "判断依据", "Criteria"), ("findings", "主要发现", "Findings"),
                 ("cautions", "注意事项", "Cautions"), ("next", "下一步建议", "Next steps"))


def _insight_block(it: Any, lang: str) -> Optional[Dict[str, Any]]:
    """模型交来的 interpretation（工具结果里的规则解读，交给模型时是 {level, headline, findings, checks: [[对否, 文字]…],
    cautions, next}；也接受 {zh, en} 两种语言的原样和网页报告的 {headline, sections}）→ 报告草稿认的“智能解读”块。"""
    if not isinstance(it, dict):
        return None
    if isinstance(it.get("zh"), dict) or isinstance(it.get("en"), dict):
        it = {**(it.get("zh") or {}), **(it.get(lang) or {})} if lang == "en" else (it.get("zh") or it.get("en"))
    if isinstance(it.get("sections"), list):
        return {"type": "insight", "headline": it.get("headline"), "sections": it["sections"]}
    secs = []
    for key, zh, en in _INSIGHT_SECS:
        items = []
        for x in it.get(key) or []:
            if isinstance(x, (list, tuple)) and len(x) == 2:
                items.append({"ok": x[0] if isinstance(x[0], bool) else None, "text": str(x[1])})
            elif isinstance(x, dict) and x.get("text"):
                items.append({"ok": x.get("ok"), "text": str(x["text"])})
            elif isinstance(x, str):
                items.append({"ok": None, "text": x})
        if items:
            secs.append({"title": en if lang == "en" else zh, "items": items})
    if not it.get("headline") and not secs:
        return None
    return {"type": "insight", "headline": it.get("headline") or "", "sections": secs}


def _t_report_draft(a):
    """items 的每一项：title，interpretation（工具结果里的 interpretation 原样给），tool + input（这项结果来自哪个工具、
    当时的参数：用来写“方法”一句）；也接受网页报告的 config {api, request} 和 blocks。"""
    from . import draft
    req = _pick(a, ("items", "lang"))
    lang = "en" if req.get("lang") == "en" else "zh"
    routes = {}
    for api_path, tool in ROUTE_TOOLS.items():
        routes.setdefault(tool, api_path)
    items = req.get("items")
    if isinstance(items, list):
        out = []
        for it in items:
            if isinstance(it, dict):
                it = dict(it)
                blk = _insight_block(it.get("interpretation"), lang)
                if blk and not any(isinstance(b, dict) and b.get("type") == "insight" for b in it.get("blocks") or []):
                    it["blocks"] = [blk] + [b for b in (it.get("blocks") or []) if isinstance(b, dict)]
                tool = it.get("tool")
                inp = it.get("input")
                if isinstance(tool, str) and tool in routes and not isinstance(it.get("config"), dict) \
                        and isinstance(inp, dict) and inp:   # 没给参数时不写“方法”一句（缺的项会写成空白）
                    it["config"] = {"api": routes[tool], "request": inp}
            out.append(it)
        req["items"] = out
    return draft.draft_api(req)


def _t_paper_list(a):
    from . import paper_api
    r = paper_api.list_api({})
    return {"papers": r["papers"], "chapters": [c["key"] for c in r["chapters"]]}


def _t_paper_get(a):
    from . import paper_api
    r = paper_api.get_api({"id": a.get("id")})
    p = r.get("paper") or {}
    chapters = []
    for ch in p.get("chapters") or []:
        blocks = []
        for b in ch.get("blocks") or []:
            if not isinstance(b, dict):
                continue
            blocks.append({k: (v[:1500] if isinstance(v, str) else v) for k, v in b.items()
                           if k not in ("svg", "png", "jpeg", "raster", "image", "data")})
        chapters.append({"key": ch.get("key"), "title": ch.get("title"), "blocks": blocks})
    return _slim({"id": p.get("id"), "title": p.get("title"), "lang": p.get("lang"), "chapters": chapters})


AUTOFILL_SOURCES = ("builtin", "method", "health", "analysis", "sweep")


def _t_paper_autofill(a):
    from . import paper_api
    if a.get("source") not in AUTOFILL_SOURCES:
        raise InputError("要生成段落的结果来源只能是：控制图库方法（builtin）、自定义统计量（method）、数据体检（health）、"
                         "分析结果（analysis）或偏移扫描（sweep）")
    req = _pick(a, ("source", "lang", "chart", "id", "calibration", "dataset", "columns", "results", "result"))
    r = paper_api.autofill_api(req)
    r = _slim(r, drop=("svg",))
    r["note"] = "只生成了段落，没有写进论文：请用户在“论文初稿”页用“从分析结果填入”插入，或复制这些文字"
    return r


def _t_diagram(a):
    from . import diagram
    r = diagram.diagram_api({"text": a.get("text", "")})
    out = {k: r[k] for k in ("title", "warnings", "errors", "direction") if k in r}
    out["n_nodes"] = len(r.get("nodes") or [])
    out["n_edges"] = len(r.get("edges") or [])
    out["note"] = "写法检查通过时，用户把同一段文字粘贴到“绘图”页即可得到图"
    return out


# ====================================================================== 帮助
def _sections(md: str) -> List[Tuple[str, str]]:
    out, title, buf = [], "", []
    for line in md.splitlines():
        if line.startswith("#"):
            if buf:
                out.append((title, "\n".join(buf).strip()))
            title, buf = line.lstrip("#").strip(), []
        else:
            buf.append(line)
    if buf:
        out.append((title, "\n".join(buf).strip()))
    return out


def _t_help(a):
    from . import projectx
    q = str(a.get("query") or "").strip()
    if not q:
        raise InputError("请给出要在使用手册里查找的词，例如 ARL₀、因果、神经网络")
    r = projectx.manual_api({"lang": "zh"})
    words = [w for w in re.split(r"\s+", q) if w][:6]
    hits = []
    for title, body in _sections(r.get("text") or ""):
        score = sum((title + body).count(w) for w in words)
        if score:
            hits.append((score, title, body))
    hits.sort(key=lambda h: -h[0])
    return {"query": q, "sections": [{"title": t, "text": b[:1500]} for _, t, b in hits[:3]],
            "n_matches": len(hits)}


def _t_delete_request(a):
    from . import ai_delete
    return ai_delete.request_tool(a)


def _t_terms(a):
    from . import health_api
    r = health_api.terms({})
    q = str(a.get("query") or "").strip().lower()
    terms = [t for t in r.get("terms") or [] if not q or q in json.dumps(t, ensure_ascii=False).lower()]
    return {"terms": [{"zh": t.get("zh"), "en": t.get("en"), "explain": t.get("explain_zh")} for t in terms[:30]],
            "n": len(terms)}


# ====================================================================== 工具清单
_PROC = {"type": "object", "description": "过程模型，写法同 run_arl_study.process"}
_CHARTS_REF = {"type": "array", "items": {"type": "object"}, "description": "控制图列表，写法同 run_arl_study.charts（可含 nn_custom、custom_xxx）"}
_FAULT_D = {"type": "object", "description": "故障，写法同 run_arl_study.fault（type、deltas、tau…）"}
_SUB = {"subgroup_column": {"type": "string", "description": "子组标签列"},
        "subgroup_size": {"type": "integer", "description": "或固定子组大小"}}
_DATA_SRC = {"type": "object", "description": "数据：{source: sim, length, tau, shift_vars: [变量下标], delta, seed} 或 "
                                              "{source: dataset, dataset, columns, phase1}"}
_DEFN = {"method_id": {"type": "string", "description": "已保存的自定义统计量编号 custom_xxx"},
         "text": {"type": "string", "description": "或公式写法的定义（同 validate_formula_statistic）"},
         "dim": _INT, "corr": {"type": "number", "description": "模拟用的等相关系数"}, "kind": _FORMULA_KIND}
_ARCH = {"arch": {"type": "object", "description": "网络结构 {task: autoencoder|predictor, window, layers: [...], residuals}；"
                                                "不填用 template"},
         "template": {"type": "string", "description": "模板键（nn_templates 列出），arch 为空时用"}}

EXTRA_TOOLS: List[Tool] = [
    # ---- 数据中心
    ("profile_dataset", "每列概况：类型、个数、缺失率、均值、标准差、最小最大、不同取值数（不发原始数据）。",
     _schema({"dataset": _DS}, ["dataset"]), _t_profile),
    ("filter_dataset_rows", "按条件筛选 / 排序数据集的行，返回符合条件的行数；用户允许原始数据时再给前若干行。不改动数据。"
     "filters：[{column, op（= != > >= < <= contains missing present）, value}]，最多 6 个；sort：{column, desc}。",
     _schema({"dataset": _DS, "filters": {"type": "array", "items": _OBJ}, "sort": _OBJ, "limit": _INT}, ["dataset"]),
     _t_explore),
    ("data_health_check", "数据体检：缺失、离群、正态性、自相关、趋势、变点、多重共线、计数 / 过度离散、故障标签，并给出分析建议。",
     _schema({"dataset": _DS, "columns": _STRS, "time_col": _COL, "label_col": _COL, "max_lag": _INT}, ["dataset"]),
     _t_health),
    ("merge_by_time", "按时间合并 2–8 份数据集（不同记录仪时间不同步时先对齐），生成新数据集，原数据不变。"
     "inputs 每份：{dataset, time_column, columns（默认全部数值列）, tz（如 UTC、+08:00、Asia/Shanghai）, "
     "time_unit（auto 文字时间 | epoch_s | epoch_ms | elapsed_s | elapsed_min | elapsed_h，数字时间必填）, start（相对时间的起点）, "
     "fast_by + fast_unit（钟快了多少，慢了为负；s/min/h）, changes [{from_row 或 from_time, fast_by}], prefix, suffix}。"
     "mode：bin 固定区间（bin + bin_unit，agg：mean/median/last/first/min/max，min_count）；asof 对齐到第一份的时间"
     "（tolerance + tolerance_unit，direction：nearest/backward/forward）；exact 相同时刻。missing：keep/drop/ffill（ffill_limit）。"
     "range：all/overlap，from、to；tz_out 输出时区（默认 UTC）。报告含读不出的行数、时间倒退 / 重复、读数卡住、每列缺失率。",
     _schema({"inputs": {"type": "array", "items": _OBJ, "minItems": 2, "maxItems": 8},
              "mode": {"type": "string", "enum": ["bin", "asof", "exact"]}, "bin": _NUM,
              "bin_unit": {"type": "string", "enum": ["s", "min", "h", "d"]},
              "agg": {"type": "string", "enum": ["mean", "median", "last", "first", "min", "max"]}, "min_count": _INT,
              "tolerance": _NUM, "tolerance_unit": {"type": "string", "enum": ["s", "min", "h"]},
              "direction": {"type": "string", "enum": ["nearest", "backward", "forward"]},
              "missing": {"type": "string", "enum": ["keep", "drop", "ffill"]}, "ffill_limit": _INT,
              "range": {"type": "string", "enum": ["all", "overlap"]}, "from": _STR, "to": _STR, "tz_out": _STR,
              "stuck_run": _INT, "new_name": _STR}, ["inputs"]), _t_time_merge),
    ("run_data_code", "写几行 Python（numpy）代码处理数据集，结果存成新数据集（原数据不变）。现成功能做不到的整理用它："
     "清洗、换算、重排、派生列、按规则筛选、拼接、分组汇总等；控制图、校准、ARL 仍用现成功能。"
     "代码里 data[0] 或 data[\"名称\"] 是 datasets 里按顺序的输入表（{列名: numpy 数组或文字列表}，缺失为 nan），"
     "np 是 numpy，save_dataset(名称, {列名: 数组}) 存新数据集（最多 5 份），print 的文字会交回，result = {...} 交回几个数。"
     "只能 import numpy、math、statistics、datetime、re、json、random、itertools、collections、functools 等；"
     "不能联网、读写文件；每次最多 90 秒、2 GB 内存。用户能在页面上看到代码。",
     _schema({"code": _STR, "datasets": {"type": "array", "items": _STR, "description": "输入数据集编号，按顺序对应 data[0]、data[1]…"},
              "new_name": {"type": "string", "description": "新数据集名称的前缀（可不填）"}}, ["code"]), _t_data_code),
    ("structure_catalog", "文献常用的模拟数据结构（AR、VAR、廓线、计数、分层、因果 SEM 等）：参数范围和可用故障。",
     _schema({"key": {"type": "string", "description": "给出时返回这种结构的参数和可用故障"}}), _t_struct_catalog),
    ("structure_simulate", "按预设结构生成带故障的模拟数据集（新数据集，元信息可精确重现）。fault：{type, delta, tau, …}。",
     _schema({"structure": _STR, "params": _OBJ, "fault": _OBJ, "n": _INT, "seed": _INT, "name": _STR}, ["structure"]),
     _t_struct_sim),
    ("dataset_fault_view", "已生成的模拟 / 因果数据集的故障视图：故障窗口、受影响变量、故障前后相关。",
     _schema({"dataset": _DS}, ["dataset"]), _t_fault_view),
    # ---- 因果数据设计
    ("causal_templates", "因果数据模板（链式、分叉、汇合、反馈动态、化工 CSTR 等）的方程文本和默认故障，以及可用故障类型和函数。",
     _schema({}), _t_causal_templates),
    ("causal_check", "检查 / 编辑因果图。三种用法：text（每行“变量 = 表达式”，e1… 为噪声，x[t-1] 为滞后）；"
     "nodes + edges（edges：[{from, to, coef, lag}]）；text + edits（op：add_edge、remove_edge、set_coef、add_variable、"
     "remove_variable、set_noise）。返回方程、边、拓扑顺序、静态 / 动态、警告和改好的方程文本。",
     _schema({"text": _STR, "kind": {"type": "string", "enum": ["static", "dynamic"]},
              "nodes": {"type": "array", "items": _OBJ}, "edges": {"type": "array", "items": _OBJ},
              "edits": {"type": "array", "items": _OBJ}}), _t_causal_check),
    ("causal_preview", "按因果方程和故障试生成一小段（不存数据集）：每个变量的均值、标准差、相关矩阵、故障标签和受影响变量。",
     _schema({"text": _STR, "kind": {"type": "string", "enum": ["static", "dynamic"]}, "fault": _CAUSAL_FAULT, "n": _INT,
              "seed": _INT, "burn_in": _INT}, ["text"]),
     _t_causal_preview),
    ("causal_simulate", "按因果方程和故障生成数据集（新数据集；列含各变量、fault、root_cause、affected），可用于多图对比和根因定位。",
     _schema({"text": _STR, "kind": {"type": "string", "enum": ["static", "dynamic"]}, "fault": _CAUSAL_FAULT, "n": _INT,
              "seed": _INT, "burn_in": _INT, "name": _STR}, ["text"]),
     _t_causal_sim),
    # ---- 可调神经网络
    ("nn_templates", "神经网络结构模板（MLP / 残差 / 1D-CNN 自编码器、LSTM 预测、CNN-LSTM）。给 key 时返回完整结构和逐层说明。",
     _schema({"key": _STR, "p": {"type": "integer", "description": "变量个数，默认 1"}}), _t_nn_templates),
    ("nn_check", "检查网络结构：每层形状、参数个数、一句话说明、错误、警告、改进建议、预计训练时间。",
     _schema({**_ARCH, "p": _INT, "n_train": _INT, "epochs": _INT, "batch": _INT}), _t_nn_check),
    ("nn_train", "训练网络控制图并按目标 ARL₀ 校准控制限。source=simulate：用 process 抽第一阶段、蒙特卡洛校准、估计 fault 的失控 ARL；"
     "source=dataset：dataset、columns、phase1，自助法校准。budget 缺省 std；fast 是粗估，不要当正式数字引用。train：{epochs, lr, batch, n_train, smooth, seed}。"
     "返回 chart_spec，可放进 run_arl_study 比较。",
     _schema({**_ARCH, "source": {"type": "string", "enum": ["simulate", "dataset"]}, "process": _PROC,
              "fault": {"type": "object", "description": "{type, delta, tau}"}, "target_arl0": _NUM, "train": _OBJ,
              "length": _INT, "dataset": _DS, "columns": _STRS, "phase1": _INT,
              "train_frac": {"type": "number",
                             "description": "source=dataset：第一阶段里用来训练的比例，其余定控制限，默认 0.7（同神经网络页）"},
              "budget": {"type": "string", "enum": ["fast", "std"]}}), _t_nn_train),
    ("nn_export_code", "把网络结构导出成 PyTorch 或 numpy 代码文字（只生成文字，不运行）。",
     _schema({**_ARCH, "p": _INT, "format": {"type": "string", "enum": ["pytorch", "numpy"]}, "train": _OBJ, "h": _NUM}),
     _t_nn_export),
    # ---- 方法设计
    ("list_custom_methods", "列出用户保存的自定义统计量（编号、名称、维数、参数；不含定义原文）。", _schema({}), _t_methods_list),
    ("get_custom_method", "读一个自定义统计量的完整定义（含公式或代码原文）。", _schema({"id": _STR}, ["id"]), _t_method_get),
    ("validate_formula_statistic", "试运行公式写法的自定义统计量（白名单公式，不是代码）。每行“名字 = 表达式”，最后给 stat；"
     "名字_prev 为上一时刻；param lam = 0.1 声明参数；函数 abs sqrt exp log tanh sign square sum mean max min norm mahal white clip where。"
     "返回是否通过、错误、在控 / 失控摘要和 LaTeX。",
     _schema({"text": _STR, "params": {"type": ["array", "object"]}, "init": _OBJ,
              "direction": {"type": "string", "enum": ["upper", "two_sided"]}, "dim": _INT, "corr": _NUM, "kind": _FORMULA_KIND},
             ["text"]),
     _t_formula_validate),
    ("save_formula_statistic", "把通过检查的公式统计量新建保存并登记到控制图库（只能新建，同名会报错，不覆盖）。返回 chart_spec。",
     _schema({"text": _STR, "name": _STR, "description": _STR, "params": {"type": ["array", "object"]}, "init": _OBJ,
              "direction": {"type": "string", "enum": ["upper", "two_sided"]}, "dim": _INT, "corr": _NUM,
              "formula_tex": {"type": "string", "description": "公式的 LaTeX 写法（可不填，自动生成）"},
              "notes": {"type": "string", "description": "备注"}, "kind": _FORMULA_KIND}, ["text", "name"]),
     _t_formula_save),
    ("methods_section_text", "为自定义统计量（id，或公式 text）生成论文“方法”一节的中英文文字和公式；可附 calibration {h, arl0, arl0_se, target, n_runs}。",
     _schema({"id": _STR, "text": _STR, "params": {"type": ["array", "object"]}, "dim": _INT, "calibration": _OBJ,
              "init": _OBJ, "direction": {"type": "string", "enum": ["upper", "two_sided"]}, "name": _STR,
              "kind": _FORMULA_KIND}),
     _t_methods_text),
    ("plan_from_text", "从研究方案文字（规则抽取，不调用 AI）建议模拟设计：过程、故障、对比的控制图、偏移网格。",
     _schema({"text": _STR}, ["text"]), _t_plan_text),
    # ---- 可解释性
    ("interpret_check", "判断统计量能否按变量分解（精确可加 / 二次型 / 近似 / 一般）并推荐分解方法。",
     _schema({**_DEFN, "param_values": _OBJ}), _t_interp_check),
    ("interpret_decompose", "在一条路径上把统计量按变量分解：每个报警点各变量的贡献和带头变量。method 为分解方法（可不填用推荐的）。",
     _schema({**_DEFN, "param_values": _OBJ, "data": _DATA_SRC, "method": _STR, "arl0": _NUM, "h": _NUM, "n_perm": _INT}),
     _t_interp_decompose),
    ("interpret_model", "训练“设计上可解释”的网络（sparse_ae 稀疏自编码器 / attn_pred 注意力预测），返回权重、报警点的解释。",
     _schema({"model": {"type": "string", "enum": ["sparse_ae", "attn_pred"]}, "params": _OBJ, "dim": _INT, "corr": _NUM,
              "data": _DATA_SRC, "arl0": _NUM}, ["model"]), _t_interp_model),
    ("diagnosis_methods", "列出带故障诊断功能的统计量（来自本机插件；没有时为空）。", _schema({}), _t_diag_methods),
    ("fault_diagnosis", "用带诊断的统计量监控一条路径，报警时给出诊断；coldstart 为真时从空故障库开始学习。",
     _schema({"method": _STR, "params": _OBJ, "data": _DATA_SRC, "dim": _INT, "corr": _NUM, "arl0": _NUM, "h": _NUM,
              "coldstart": _BOOL, "m_confirm": _INT}, ["method"]), _t_diagnosis),
    # ---- 仿真实验
    ("arl_sweep", "ARL₀ 校准 + 偏移扫描：各图先校准到目标 ARL₀，再在偏移网格上用共同随机数估计 ARL、SE、SDRL；δ=0 行复核在控。"
     "grid：{start, stop, step} 或直接 deltas；method：mc_bisect | robbins_monro | markov_chain；precision：fast | std | fine。",
     _schema({"process": _PROC, "charts": _CHARTS_REF, "fault": _FAULT_D, "target_arl0": _NUM, "rel_tol": _NUM,
              "method": {"type": "string", "enum": ["mc_bisect", "robbins_monro", "markov_chain"]}, "grid": _OBJ,
              "deltas": _NUMS, "precision": {"type": "string", "enum": ["fast", "std", "fine"]}, "n_runs": _INT, "n_oc": _INT,
              "seed": _SEED_SIM, "steady": {"type": "string", "enum": ["conditional", "cyclic"]}}, ["charts", "fault"]), _t_sweep),
    ("arl_estimated", "估计参数下的 ARL：控制限用 m 个第一阶段样本估计时，ARL₀ / ARL₁ 的分布（均值、SDARL、分位数）。"
     "phase1：{m, n, sigma_est, limits, eps, p}。precision 缺省 std；fast 是粗估（结果里 rough = true 的图不要当正式数字引用）。计算量大时会先报错说明。",
     _schema({"process": _PROC, "charts": _CHARTS_REF, "fault": _FAULT_D, "target_arl0": _TARGET_SIM,
              "precision": {"type": "string", "enum": ["fast", "std", "fine"]}, "seed": _SEED_SIM, "phase1": _OBJ}, ["charts"]),
     _t_arl_est),
    ("phase1_size", "第一阶段样本量建议：要多少个第一阶段样本，SDARL（criterion=sdarl）或 ARL₀ 低于目标的概率（prob）才达到 level。",
     _schema({"process": _PROC, "chart": _OBJ, "target_arl0": _TARGET_SIM,
              "precision": {"type": "string", "enum": ["fast", "std", "fine"]}, "seed": _SEED_SIM, "phase1": _OBJ, "criterion": {"type": "string", "enum": ["sdarl", "prob"]}, "level": _NUM,
              "m_max": _INT}, ["chart"]), _t_phase1_size),
    ("vsi_study", "可变抽样区间 / 样本量（VSI / VSS）X̄ 或 EWMA 图：ATS、AATS、ANSS 与固定抽样的比较。",
     _schema({"chart": {"type": "string", "enum": ["xbar", "ewma"]}, "lam": _NUM, "w": _NUM, "n0": _INT, "n1": _INT,
              "n2": _INT, "d1": _NUM, "d2": _NUM, "match": _BOOL,
              "target_arl0": {"type": "number", "description": "定 h 用的目标 ARL₀；不填时 370.4（同 VSI 面板，X̄ 图 3σ 的 ARL₀）"},
              "deltas": _NUMS, "n_sim": {"type": "integer", "description": "蒙特卡洛核对的路径数，0（默认）= 不做"},
              "seed": _SEED_SIM}), _t_vsi),
    ("sim_figures", "论文图的数据：figures 取 arl（ARL 曲线）、heatmap、tuning、rldist（运行长度分布）、delay、calib、mv；"
     "各图先校准到同一 ARL₀。",
     _schema({"process": _PROC, "charts": _CHARTS_REF, "fault": _FAULT_D, "figures": _STRS, "target_arl0": _NUM,
              "precision": {"type": "string", "enum": ["fast", "std", "fine"]}, "seed": _SEED_SIM, "deltas": _NUMS,
              "heatmap": _OBJ, "tuning": _OBJ, "rl_delta": _NUM, "delay": _OBJ, "mv": _OBJ}, ["charts"]), _t_simfigs),
    # ---- 质量控制图
    ("rules_arl", "判异规则组合的在控 ARL₀（正态、参数已知、各点独立）。rules：1、we、nelson 或规则编号列表；rule_params 改参数。",
     _schema({"rules": {"type": ["string", "array"]}, "rule_params": _OBJ, "reps": _INT}), _t_rules_arl),
    ("ml_monitor", "实测数据上的机器学习监控（kNN、KDE、孤立森林、SVDD、自编码器、随机森林、核 PCA 等）：第一阶段训练、按 ARL₀ 定控制限、第二阶段报警和变量贡献。",
     _schema({"dataset": _DS, "columns": _STRS,
              "phase1": {"type": "integer", "description": "第一阶段行数；不填 = 前一半"},
              "holdout": {"type": "number", "description": "第一阶段里保留不训练、定控制限用的比例 0–0.6，默认 0.3"},
              "method": _STR, "params": _OBJ,
              "target_arl0": {"type": "number", "description": "目标 ARL₀；不填时单变量 370、多变量 200"},
              "n_paths": {"type": "integer", "description": "自助法校准的路径数 200–20000，默认 2000（同机器学习监控页）"},
              "seed": {"type": "integer", "description": "随机种子，默认 1（同机器学习监控页）"}},
             ["dataset", "columns", "method"]), _t_ml_monitor),
    # ---- 分析（过程能力扩展等）
    ("capability_nonnormal", "非正态过程能力：拟合多种分布（dist=auto 自动选），按分位数法算 Ppk 等和不合格 ppm。",
     _schema({"dataset": _DS, "column": _COL, "lsl": _NUM, "usl": _NUM, "dist": _STR, "dists": _STRS}, ["dataset", "column"]),
     _wrap(_qa("nonnormal"))),
    ("capability_sixpack", "过程能力六合图的数值：控制图判异、正态性、组内 / 整体能力。",
     _schema({"dataset": _DS, "column": _COL, "lsl": _NUM, "usl": _NUM, "target": _NUM, **_SUB,
              "within": {"type": "string", "enum": ["auto", "pooled", "rbar", "sbar", "mr", "median_mr"]}, "conf": _NUM},
             ["dataset", "column"]),
     _wrap(_qa("sixpack"), fix=_subgroup)),
    ("tolerance_interval", "统计容差区间：覆盖 p 比例、置信度 conf；sides two / lower / upper；method（双侧正态区间的 k 因子）exact / howe / guenther；结果里同时给正态和非参数两种区间。",
     _schema({"dataset": _DS, "column": _COL, "p": _NUM, "conf": _NUM, "sides": _STR, "method": _STR}, ["dataset", "column"]),
     _wrap(_qa("tolerance_interval"))),
    ("rational_subgroup", "合理子组检验：组内与组间变异的比较，判断子组划分是否合理。",
     _schema({"dataset": _DS, "column": _COL, **_SUB}, ["dataset", "column"]),
     _wrap(_qa("rational"), fix=_subgroup)),
    # ---- 多元与测量
    ("gauge_nested", "嵌套型量具 R&R（破坏性测量）：column 测量值、part 零件、operator 操作员。",
     _schema({"dataset": _DS, "column": _COL, "part": _COL, "operator": _COL, "tolerance": _NUM, "k": _NUM,
              "process_sd": _NUM}, ["dataset", "column", "part", "operator"]),
     _wrap(_qa("gage_nested"))),
    ("attribute_agreement", "属性一致性分析：column 评级、sample 样品、appraiser 检验员、standard 标准（可选）；Kappa 与一致率。",
     _schema({"dataset": _DS, "column": _COL, "sample": _COL, "appraiser": _COL, "standard": _COL, "ordinal": _BOOL,
              "conf": _NUM}, ["dataset", "column", "sample", "appraiser"]),
     _wrap(_qa("attribute"))),
    ("gauge_linearity", "量具线性与偏倚：column 测量值、reference 参考值列、part（可选）、process_var。",
     _schema({"dataset": _DS, "column": _COL, "reference": _COL, "part": _COL, "process_var": _NUM, "conf": _NUM},
             ["dataset", "column", "reference"]),
     _wrap(_qa("linearity"))),
    ("gauge_type1", "类型 1 量具研究：同一参考件重复测量的 Cg、Cgk 和偏倚检验。",
     _schema({"dataset": _DS, "column": _COL, "reference": _NUM, "tolerance": _NUM, "lsl": _NUM, "usl": _NUM,
              "k_pct": _NUM, "width": _NUM, "resolution": _NUM, "alpha": _NUM}, ["dataset", "column", "reference"]),
     _wrap(_qa("type1"))),
    # ---- 案例应用
    ("list_real_datasets", "真实数据集：内置（NIST / NAB 实测）、已下载到本机的公开数据、用户导入的和“我的数据集”库里的；含许可和建议分析。",
     _schema({}), _t_case_list),
    ("open_real_dataset", "把一份真实数据放进数据集列表（只读本机已有的，不联网下载）并给出分析计划。kind：builtin（key）、public（key）、"
     "library（id）、mine（id）。",
     _schema({"kind": {"type": "string", "enum": ["builtin", "public", "library", "mine"]}, "key": _STR, "id": _STR,
              "name": {"type": "string", "description": "kind=public 时也可用名称代替 key"}},
             ["kind"]), _t_case_open),
    ("run_case_analysis", "一键案例分析：自动选列、子组、控制图和第一阶段，画图并诊断（第一阶段失控点、第二阶段首次报警、与设计 ARL₀ 比较、"
     "自相关 / 过度离散提醒、有标签时的检出延迟）。chart 可指定 imr、xbar_r、xbar_s、c、ewma、cusum。",
     _schema({"dataset": _DS, "column": _COL, "by": _COL, "chart": _STR, "phase1": _INT, "label_col": _COL}, ["dataset"]),
     _t_case_run),
    ("public_data_catalog", "公开 SPC 数据集目录：用途、许可、规模，是否已在本机（仓库自带或已下载）。", _schema({}), _t_public_catalog),
    # ---- 知识库
    ("knowledge_search", "在本机文献知识库里查卡片：q 关键词，chart 控制图键，data_type、year、source 筛选。",
     _schema({"q": _STR, "chart": _STR, "data_type": _STR, "year": {"type": ["integer", "string"]}, "source": _STR}),
     _t_kn_search),
    ("knowledge_get", "读一张文献卡片的全文（Markdown）和相关卡片。", _schema({"id": _STR}, ["id"]), _t_kn_get),
    ("knowledge_ask", "用本机知识库回答问题（只在本机按卡片匹配，不另调 AI）：返回相关卡片和摘录。",
     _schema({"question": _STR}, ["question"]), _t_kn_ask),
    ("knowledge_patterns", "知识库各维度的统计（控制图、数据类型、年份等的篇数）和跨论文观察。", _schema({}), _t_kn_patterns),
    ("notebook_list", "研究笔记本的条目（研究方案、文献、笔记、实验记录、待办）和项目进度；kind 可筛选 plan / paper / note / log / task。",
     _schema({"kind": {"type": "string", "enum": ["plan", "paper", "note", "log", "task"]}}), _t_nb_list),
    ("notebook_get", "读笔记本里一条的全文（Markdown）。", _schema({"id": _STR}, ["id"]), _t_nb_get),
    ("notebook_plan_template", "按研究主题生成研究方案模板（问题、设计、理论草稿、假设、检查项；不保存）。",
     _schema({"topic": _STR, "plan_kind": {"type": "string", "enum": ["auto", "general", "causal"]}}, ["topic"]),
     _t_nb_template),
    # ---- 报告与论文
    ("report_draft", "按固定规则把若干结果写成报告的“方法 / 结果 / 讨论”草稿（不编数字）。items：[{title, interpretation, tool, input}]："
     "interpretation 把工具结果里的 interpretation 原样给（结论、主要发现、判断依据、注意事项、下一步建议都会写进草稿）；"
     "tool 为这项结果来自的工具名（如 compare_charts），input 为当时调用它的参数（用来写“方法”一句）。",
     _schema({"items": {"type": "array", "items": _OBJ}, "lang": {"type": "string", "enum": ["zh", "en"]}}, ["items"]),
     _t_report_draft),
    ("paper_list", "列出用户的论文初稿（编号、题目、更新时间）和章节。", _schema({}), _t_paper_list),
    ("paper_get", "读一篇论文初稿的章节和文字块（不含图片）。", _schema({"id": _STR}, ["id"]), _t_paper_get),
    ("paper_autofill", "按结果生成论文段落（不保存）。source：builtin（chart 控制图库键）、method（id 自定义统计量，可附 calibration）、"
     "health（dataset 重新体检）、analysis（results：[{title, interpretation, table}]）、sweep（result：arl_sweep 的结果）。",
     _schema({"source": {"type": "string", "enum": list(AUTOFILL_SOURCES)}, "chart": _STR, "id": _STR, "calibration": _OBJ,
              "dataset": _DS, "columns": _STRS, "results": {"type": "array", "items": _OBJ}, "result": _OBJ,
              "lang": {"type": "string", "enum": ["zh", "en"]}}, ["source"]), _t_paper_autofill),
    ("diagram_check", "检查流程图 / 技术路线图文字写法（“绘图”页语法：a[方框] -> b、分组…结束、方向 左右）：节点数、连线数和错误。",
     _schema({"text": _STR}, ["text"]), _t_diagram),
    # ---- 删除请求（只登记，删不删由用户在网页确认框里决定；确认接口不在工具里）
    ("request_delete_datasets", "用户要删除数据集时用：提出删除请求。只登记、不删除；网页会弹出确认框列出这些数据集"
     "（名称、行列数、是否已存进“我的数据集”），只有用户自己点“确认删除”才会删。你不能替用户确认。",
     _schema({"datasets": {"type": "array", "items": {"type": "string"}, "description": "要删除的数据集编号（list_datasets 里的 id）"},
              "reason": {"type": "string", "description": "给用户看的一句话理由"}}, ["datasets"]), _t_delete_request),
    # ---- 帮助
    ("help_search", "在使用手册里查找：返回最相关的 3 节。", _schema({"query": _STR}, ["query"]), _t_help),
    ("spc_terms", "SPC 术语表（中英对照与一句话解释），可按词筛选。", _schema({"query": _STR}), _t_terms),
]

# ====================================================================== 分组与按需加载
GROUPS: "OrderedDict[str, Dict[str, Any]]" = OrderedDict([
    ("core", {"title": "核心", "desc": "数据集列表与查看、控制图库、生成模拟数据、蒙特卡洛 ARL、提出删除请求（用户确认后才删）、用代码处理数据、工具组加载",
              "tools": ["list_datasets", "preview_dataset", "list_chart_methods", "simulate_dataset", "run_arl_study",
                        "request_delete_datasets", "run_data_code", "list_tool_groups", "load_tool_group", "describe_tools"]}),
    ("data", {"title": "数据中心", "desc": "每列概况、筛选行、整理数据、按时间合并几份数据、数据体检、预设结构模拟、故障视图",
              "tools": ["profile_dataset", "filter_dataset_rows", "transform_dataset", "merge_by_time", "data_health_check",
                        "structure_catalog", "structure_simulate", "dataset_fault_view"]}),
    ("causal", {"title": "因果数据设计", "desc": "因果模板、检查 / 编辑因果图、预览、按因果图生成带故障的数据",
                "tools": ["causal_templates", "causal_check", "causal_preview", "causal_simulate"]}),
    ("nn", {"title": "可调神经网络", "desc": "网络模板、结构检查与建议、训练校准、导出代码；结构可放进 ARL 比较",
            "tools": ["nn_templates", "nn_check", "nn_train", "nn_export_code"]}),
    ("method", {"title": "方法设计", "desc": "自定义统计量（公式写法）检查与新建、方法章节文字、方案抽取、控制图优化设计",
                "tools": ["list_custom_methods", "get_custom_method", "validate_formula_statistic", "save_formula_statistic",
                          "methods_section_text", "plan_from_text", "optimize_design"]}),
    ("explain", {"title": "可解释性", "desc": "可解释报警、统计量按变量分解、可解释网络、带诊断的统计量",
                 "tools": ["explain_alarm", "interpret_check", "interpret_decompose", "interpret_model",
                           "diagnosis_methods", "fault_diagnosis"]}),
    ("sim", {"title": "仿真实验", "desc": "经典场景、单条序列演示、多图对比、偏移扫描、估计参数 ARL、第一阶段样本量、VSI、论文图数据",
             "tools": ["list_presets", "run_path_demo", "compare_charts", "arl_sweep", "arl_estimated", "phase1_size",
                       "vsi_study", "sim_figures"]}),
    ("cc", {"title": "质量控制图", "desc": "各种控制图与判异、判异规则的 ARL₀、机器学习监控",
            "tools": ["control_chart", "rules_arl", "ml_monitor"]}),
    ("analysis", {"title": "统计分析", "desc": "正态性、过程能力（含非正态、六合图）、容差区间、合理子组、假设检验、预测、方差分析",
                  "tools": ["normality_test", "capability_analysis", "capability_nonnormal", "capability_sixpack",
                            "tolerance_interval", "rational_subgroup", "hypothesis_test", "forecast", "anova_glm"]}),
    ("msa", {"title": "多元与测量", "desc": "多元控制图、量具 R&R（交叉 / 嵌套）、属性一致性、线性与偏倚、类型 1",
             "tools": ["multivariate_chart", "gauge_rr", "gauge_nested", "attribute_agreement", "gauge_linearity",
                       "gauge_type1"]}),
    ("cases", {"title": "案例应用", "desc": "真实数据集与公开数据目录、载入本机已有的真实数据、一键案例分析",
               "tools": ["list_real_datasets", "public_data_catalog", "open_real_dataset", "run_case_analysis"]}),
    ("knowledge", {"title": "文献与笔记", "desc": "本机文献卡片检索、读卡片、本地问答、跨论文统计、研究笔记本（只读）与方案模板",
                   "tools": ["knowledge_search", "knowledge_get", "knowledge_ask", "knowledge_patterns", "notebook_list",
                             "notebook_get", "notebook_plan_template"]}),
    ("export", {"title": "报告与论文", "desc": "报告草稿、读论文初稿、按结果生成论文段落、检查路线图写法",
                "tools": ["report_draft", "paper_list", "paper_get", "paper_autofill", "diagram_check"]}),
    ("help", {"title": "帮助", "desc": "使用手册检索、SPC 术语表", "tools": ["help_search", "spc_terms"]}),
])
CORE = "core"
# 界面页面（网页 section 的 id 去掉 tab-）→ 默认一起带上的组
PAGE_GROUPS: Dict[str, List[str]] = {
    "home": ["help"], "now": ["data"], "help": ["help"], "guide": ["help"],
    "data": ["data"], "causal": ["causal"],
    "method": ["method"], "opt": ["method"], "nn": ["nn"], "explain": ["explain"], "knowledge": ["knowledge"],
    "cc": ["cc"], "sim": ["sim"], "sweep": ["sim"], "cmp": ["sim"],
    "cases": ["cases"], "analysis": ["analysis"], "forecast": ["analysis"], "msa": ["msa"], "alarm": ["explain"],
    "project": ["export"], "paper": ["export"], "report": ["export"], "diagram": ["export"],
    "flow": ["cases"], "notebook": ["knowledge"],
}
TOOL_GROUP: Dict[str, str] = {t: g for g, info in GROUPS.items() for t in info["tools"]}


def group_names() -> List[str]:
    return [g for g in GROUPS if g != CORE]


def _parse_groups(v: Any) -> List[str]:
    if v in (None, "", []):
        raise InputError("请给出要加载的组名 groups，例如 [\"nn\", \"causal\"]；可用的组见 list_tool_groups")
    items = v if isinstance(v, list) else [v]
    if len(items) > len(GROUPS):
        raise InputError("组名太多")
    out = []
    for g in items:
        if g == "all":
            return group_names()
        if not isinstance(g, str) or g not in GROUPS:
            raise InputError(f"没有这个工具组：{str(g)[:40]}（可用：{'、'.join(group_names())}）")
        if g != CORE and g not in out:
            out.append(g)
    return out


def _t_list_groups(a):
    return {"groups": [{"name": g, "title": i["title"], "desc": i["desc"], "tools": i["tools"]} for g, i in GROUPS.items()],
            "how": "需要哪组就调用 load_tool_group(groups=[组名…])，下一步即可调用组里的工具"}


def _t_load_groups(a):
    groups = _parse_groups(a.get("groups", a.get("group")))
    # 只回工具名：工具的说明和参数从下一步起随请求一起带上，这里不重复
    return {"loaded": groups, "tools": [n for g in groups for n in GROUPS[g]["tools"]],
            "note": "这些工具从下一步起可以调用"}


DESCRIBE_MAX = 3            # describe_tools 一次最多查几个功能
DESCRIBE_CHARS = 7200       # 一次查到的内容最多多少字（结果上限 8000 字，留出余量）


def _t_describe(a):
    """功能的完整说明和参数。对话开头的工具清单只有一句说明（assistant.compact_tools），参数在这里查；
    在页面上执行的功能再附上页面参数（页面上的叫法、默认值、建议范围）。"""
    from . import assistant, page_drive   # 延迟导入：assistant 导入本模块
    names = a.get("names", a.get("name"))
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise InputError("请给出要查看的功能名 names，例如 [\"control_chart\"]")
    out, unknown, later = [], [], []
    used = 0
    for n in names[:DESCRIBE_MAX]:
        t = assistant.TOOL_INDEX.get(n)
        if t is None:
            unknown.append(n)
            continue
        item: Dict[str, Any] = {"name": n, "description": t[1], "parameters": t[2]}
        spec = page_drive.PAGES.get(n)
        if spec:
            item["page"] = {"title": spec["title"], "params": page_drive.page_param_lines(n)}
        size = len(json.dumps(item, ensure_ascii=False))
        if out and used + size > DESCRIBE_CHARS:
            later.append(n)
            continue
        used += size
        out.append(item)
    res: Dict[str, Any] = {"tools": out}
    if unknown:
        res["unknown"] = unknown
        res["note"] = "没有这些功能；功能名见工具清单"
    rest = later + [n for n in names[DESCRIBE_MAX:] if isinstance(n, str)]
    if rest:
        res["not_included"] = rest
        res["how"] = f"一次最多查 {DESCRIBE_MAX} 个、约 {DESCRIBE_CHARS} 字；这些请再调用一次 describe_tools"
    return res


GROUP_TOOLS: List[Tool] = [
    ("list_tool_groups", "列出全部工具组和组里的工具名。当前没带的功能先看这里。", _schema({}), _t_list_groups),
    ("load_tool_group", "加载一个或几个工具组，之后就能调用组里的工具（组名见 list_tool_groups；all 为全部）。",
     _schema({"groups": {"type": "array", "items": {"type": "string", "enum": group_names() + ["all"]}}}, ["groups"]),
     _t_load_groups),
    ("describe_tools", "查看功能的完整说明和参数（一次最多 3 个）。不确定某个功能怎么填参数时先查，再调用。",
     _schema({"names": {"type": "array", "items": {"type": "string"}, "maxItems": 8}}, ["names"]), _t_describe),
]

TITLES = {
    "list_tool_groups": "查看工具组", "load_tool_group": "加载工具组", "describe_tools": "查看功能参数",
    "profile_dataset": "每列概况", "filter_dataset_rows": "筛选数据行", "data_health_check": "数据体检",
    "merge_by_time": "按时间合并",
    "run_data_code": "用代码处理数据",
    "structure_catalog": "预设结构目录", "structure_simulate": "预设结构模拟", "dataset_fault_view": "故障视图",
    "causal_templates": "因果模板", "causal_check": "检查因果图", "causal_preview": "因果预览", "causal_simulate": "因果模拟",
    "nn_templates": "网络模板", "nn_check": "检查网络结构", "nn_train": "训练网络控制图", "nn_export_code": "导出网络代码",
    "list_custom_methods": "自定义统计量列表", "get_custom_method": "读取自定义统计量",
    "validate_formula_statistic": "检查公式统计量", "save_formula_statistic": "新建公式统计量",
    "methods_section_text": "方法章节文字", "plan_from_text": "从方案抽取设计",
    "interpret_check": "可分解性检查", "interpret_decompose": "按变量分解", "interpret_model": "可解释网络",
    "diagnosis_methods": "带诊断的统计量", "fault_diagnosis": "故障诊断",
    "arl_sweep": "校准与偏移扫描", "arl_estimated": "估计参数 ARL", "phase1_size": "第一阶段样本量", "vsi_study": "VSI / VSS",
    "sim_figures": "论文图数据", "rules_arl": "判异规则 ARL₀", "ml_monitor": "机器学习监控",
    "capability_nonnormal": "非正态过程能力", "capability_sixpack": "能力六合图", "tolerance_interval": "容差区间",
    "rational_subgroup": "合理子组检验", "gauge_nested": "嵌套量具 R&R", "attribute_agreement": "属性一致性",
    "gauge_linearity": "量具线性与偏倚", "gauge_type1": "类型 1 量具研究",
    "list_real_datasets": "真实数据集目录", "open_real_dataset": "载入真实数据", "run_case_analysis": "一键案例分析",
    "knowledge_search": "检索知识库", "knowledge_get": "读文献卡片", "knowledge_ask": "知识库问答",
    "knowledge_patterns": "知识库统计", "report_draft": "报告草稿", "paper_list": "论文初稿列表", "paper_get": "读论文初稿",
    "paper_autofill": "生成论文段落", "public_data_catalog": "公开数据目录", "notebook_list": "笔记本条目",
    "notebook_get": "读笔记本条目", "notebook_plan_template": "研究方案模板", "diagram_check": "检查路线图写法", "help_search": "查使用手册", "spc_terms": "术语表",
    "request_delete_datasets": "提出删除请求",
}

# server.py 的每个接口 → 接成了哪个 AI 工具（测试据此核对：每个接口要么在这里，要么在 NOT_FOR_AI / UI_ONLY 里）
ROUTE_TOOLS: Dict[str, str] = {
    "/api/data/list": "list_datasets", "/api/data/preview": "preview_dataset", "/api/methods": "list_chart_methods",
    "/api/presets": "list_presets", "/api/data/simulate": "simulate_dataset", "/api/arl": "run_arl_study",
    "/api/path": "run_path_demo", "/api/stats/normality": "normality_test", "/api/stats/capability": "capability_analysis",
    "/api/stats/test": "hypothesis_test", "/api/data/transform": "transform_dataset", "/api/stats/chart": "control_chart",
    "/api/compare": "compare_charts", "/api/stats/forecast": "forecast", "/api/optimize": "optimize_design",
    "/api/stats/t2": "multivariate_chart", "/api/stats/gage": "gauge_rr", "/api/stats/glm": "anova_glm",
    "/api/stats/alarm": "explain_alarm",
    "/api/data/time_merge": "merge_by_time",
    "/api/data/code_run": "run_data_code",
    "/api/data/profile": "profile_dataset", "/api/data/explore": "filter_dataset_rows", "/api/health/check": "data_health_check",
    "/api/structures/catalog": "structure_catalog", "/api/structures/simulate": "structure_simulate",
    "/api/structures/dataset_view": "dataset_fault_view",
    "/api/causal/templates": "causal_templates", "/api/causal/parse": "causal_check", "/api/causal/from_graph": "causal_check",
    "/api/causal/preview": "causal_preview", "/api/causal/simulate": "causal_simulate",
    "/api/nn/templates": "nn_templates", "/api/nn/validate": "nn_check", "/api/nn/train": "nn_train",
    "/api/nn/export": "nn_export_code",
    "/api/method/list": "list_custom_methods", "/api/method/get": "get_custom_method",
    "/api/method/validate": "validate_formula_statistic", "/api/method/save": "save_formula_statistic",
    "/api/method/methods_text": "methods_section_text", "/api/method/plan_upload": "plan_from_text",
    "/api/interpret/check": "interpret_check", "/api/interpret/decompose": "interpret_decompose",
    "/api/interpret/model": "interpret_model", "/api/interpret/diagnosis_methods": "diagnosis_methods",
    "/api/interpret/diagnosis": "fault_diagnosis",
    "/api/sweep": "arl_sweep", "/api/arl_estimated": "arl_estimated", "/api/phase1_size": "phase1_size", "/api/vsi": "vsi_study",
    "/api/simfigs": "sim_figures", "/api/stats/rules_arl": "rules_arl", "/api/ml/monitor": "ml_monitor",
    "/api/stats/capability_nonnormal": "capability_nonnormal", "/api/stats/sixpack": "capability_sixpack",
    "/api/stats/tolerance": "tolerance_interval", "/api/stats/rational": "rational_subgroup",
    "/api/stats/gage_nested": "gauge_nested", "/api/stats/attribute": "attribute_agreement",
    "/api/stats/gage_linearity": "gauge_linearity", "/api/stats/gage_type1": "gauge_type1",
    "/api/case/datasets": "list_real_datasets", "/api/data/catalog": "public_data_catalog", "/api/case/open": "open_real_dataset",
    "/api/library/list": "list_real_datasets", "/api/library/load": "open_real_dataset", "/api/case/run": "run_case_analysis",
    "/api/knowledge/list": "knowledge_search", "/api/knowledge/get": "knowledge_get", "/api/knowledge/ask": "knowledge_ask",
    "/api/knowledge/patterns": "knowledge_patterns",
    "/api/notebook/list": "notebook_list", "/api/notebook/get": "notebook_get", "/api/notebook/markdown": "notebook_get",
    "/api/notebook/template": "notebook_plan_template",
    "/api/report/draft": "report_draft", "/api/paper/list": "paper_list", "/api/paper/get": "paper_get",
    "/api/paper/autofill": "paper_autofill", "/api/diagram": "diagram_check",
    "/api/guide/manual": "help_search", "/api/health/terms": "spc_terms",
}
# 只给网页界面用、对 AI 没有用处的接口（AI 自己的对话接口、画图坐标、界面状态等）
UI_ONLY: Dict[str, str] = {
    "/api/data/code_runs": "“用代码处理数据”的运行记录（网页上列出；AI 运行后结果里已有编号和结果）",
    "/api/data/code_export": "把一次代码运行导出成 .py 文件（网页按钮）",
    "/api/ai/chat": "AI 对话本身", "/api/ai/stop": "停止正在回答的一问（网页按钮）", "/api/ai/explain": "AI 单轮解读（网页按钮）", "/api/ai/report": "AI 润色报告（网页按钮）",
    "/api/ai/status": "界面状态", "/api/demo/status": "界面状态", "/api/desktop/status": "桌面版状态", "/api/startup": "启动时后台载入的进度（界面状态）", "/api/startup/timing": "网页把载入计时写进日志（界面状态）", "/api/privacy": "隐私说明页",
    "/api/structures/preview": "只是画图用的样本路径（数值摘要见 dataset_fault_view / causal_preview）",
    "/api/fault/preview": "只是画图用的样本路径（故障效果用 run_path_demo 看）",
    "/api/diagram/templates": "绘图页的示例文字", "/api/roadmap/generate": "路线图排版坐标（AI 用 diagram_check 写文字版）",
    "/api/roadmap/layout": "路线图排版坐标", "/api/paper/preview": "论文编号预览", "/api/project/extras": "写项目文件时网页用",
    "/api/library/unsaved": "界面提示", "/api/data/evicted": "界面提示", "/api/data/examples/status": "界面状态",
    "/api/data/samples": "“载入示例数据”“运行示例”按钮（界面用；AI 用 open_real_dataset 载入内置数据）", "/api/jobs/list": "网页后台任务（AI 走同步的同一函数）",
    "/api/jobs/status": "网页后台任务", "/api/repro/prompts_get": "论文复现的阅读提示（只用于 AI 读论文）",
    "/api/repro/plan": "论文复现：需要先从论文 PDF 抽取设定（读文件或调 AI），AI 可直接用 run_arl_study 复现",
    "/api/repro/run": "同上", "/api/repro/compare": "同上", "/api/repro/card": "同上", "/api/repro/export": "导出文件",
    "/api/notebook/runs": "导入运行记录文件", "/api/notebook/bibtex": "导出文件", "/api/notebook/export": "导出备份",
    "/api/notebook/project": "改项目进度", "/api/notebook/checklist": "往待办里加条目（改已有笔记本）",
    "/api/notebook/import_refs": "导入文件", "/api/profile/get": "我的偏好：写作偏好已自动附在系统提示里",
    "/api/profile/defaults": "“我的偏好”里的默认值（网页预填用）", "/api/profile/export": "导出文件",
    "/api/plugins/list": "插件由用户管理；插件里的统计量已出现在 list_chart_methods", "/api/library/export": "导出文件",
    "/api/desktop/unsaved": "桌面版关窗提示", "/api/faults": "故障类型清单（已写在 run_arl_study 等工具的参数说明里）",
}
# 接了、但只开放一部分的接口（对照表里写明）
RESTRICTED: Dict[str, str] = {
    "/api/method/validate": "只接受公式写法（kind=formula）；代码写法会运行代码，不给 AI",
    "/api/method/save": "只接受公式写法、只能新建（不收 id），同名报错，不覆盖",
    "/api/method/methods_text": "id 或公式写法",
    "/api/method/plan_upload": "只用规则抽取（use_ai 固定为否，不嵌套调用 AI）",
    "/api/interpret/check": "已保存的统计量编号或公式写法", "/api/interpret/decompose": "同上",
    "/api/data/explore": "没勾选“允许查看原始数据行”时只给匹配行数，不给行",
    "/api/case/open": "public 只读本机已有的（不联网下载）", "/api/library/load": "只放回内存，不改库",
    "/api/knowledge/ask": "只用本地模式（mode=local，不嵌套调用 AI）",
    "/api/nn/export": "只给 PyTorch / numpy 代码文字（不运行）；结构图文件请在网页导出",
    "/api/nn/train": "预算档只能 fast / std（与网页相同）",
    "/api/notebook/markdown": "只读单条（不打包 zip）", "/api/paper/autofill": "source 不含 repro；只生成段落不保存",
    "/api/data/catalog": "只读目录，下载要用户自己点",
}

# 有意不接给 AI 的接口（名字 → 原因），测试用它确认这些接口确实不在工具清单里；笔记里也照此列出
NOT_FOR_AI: Dict[str, str] = {
    "/api/data/code_settings": "开关“允许 AI 写代码处理数据”（改设置，只能用户在网页上点）",
    "/api/drive/next": "控制台窗口取“在页面上做”的动作（AI 的页面工具经 page_drive.py 走这里，不是给 AI 直接调的）",
    "/api/drive/done": "控制台窗口报告页面动作做完了", "/api/drive/beat": "控制台窗口报告页面动作还在做", "/api/agent/enable": "开关本机 AI 程序访问（改设置，只能用户在网页上点）",
    "/api/agent/status": "本机 AI 程序访问的状态（界面状态）",
    "/api/agent/tools": "给本机 AI 程序（Claude Code / Codex）列工具：只认访问令牌",
    "/api/agent/call": "本机 AI 程序调用工具：只认访问令牌，工具就是 AI 助手的同名工具",
    "/api/data/delete": "删除数据集（AI 只能用 request_delete_datasets 提出请求，用户在确认框里点确认才删）",
    "/api/ai/delete_confirm": "确认删除：只由网页确认框的“确认删除”按钮调用（一次性请求编号、限时、与本次对话绑定）；AI 拿不到也调不了",
    "/api/ai/delete_cancel": "取消删除请求：只由网页确认框的“取消”按钮调用", "/api/data/import": "读本机文件导入", "/api/data/export": "写文件",
    "/api/library/save": "写入 / 覆盖“我的数据集”", "/api/library/delete": "删除", "/api/library/rename": "改名（改已有东西）",
    "/api/library/prefs": "改设置", "/api/library/regenerate": "覆盖重生成",
    "/api/data/examples/hide": "改设置", "/api/data/examples/hide_all": "改设置", "/api/data/examples/restore": "改设置",
    "/api/data/load_public": "可联网下载", "/api/ai/config": "改 AI 设置 / 密钥", "/api/ai/configure": "改 AI 设置 / 密钥",
    "/api/ai/test": "用密钥联网", "/api/ai/models": "用密钥联网", "/api/ai/reset": "清对话", "/api/ai/cache": "清缓存",
    "/api/ai/history": "读写对话记录", "/api/ai/usage": "用量记录（改标记）",
    "/api/plugins/import": "插件须用户确认", "/api/plugins/reload": "插件须用户确认", "/api/plugins/inspect": "读插件代码",
    "/api/method/delete": "删除", "/api/method/ai_draft": "嵌套调用 AI",
    "/api/method/ai_generate": "嵌套调用 AI", "/api/method/from_file": "读文件 / 调 AI", "/api/method/read_file": "读文件",
    "/api/knowledge/save": "写卡片", "/api/knowledge/delete": "删除", "/api/knowledge/ingest": "入库 / 调 AI",
    "/api/knowledge/distill": "重写提炼文件", "/api/knowledge/exclude": "改标记", "/api/knowledge/export": "导出文件",
    "/api/knowledge/zotero": "密钥与联网", "/api/knowledge/obsidian": "读写本机文件夹", "/api/knowledge/refs": "导入 / 导出文件",
    "/api/paper/save": "保存 / 覆盖", "/api/paper/delete": "删除", "/api/paper/export": "导出文件",
    "/api/paper/litcheck": "联网", "/api/paper/intro": "读本机笔记文件夹、联网核对",
    "/api/notebook/save": "写笔记本", "/api/notebook/delete": "删除", "/api/notebook/import": "导入",
    "/api/notebook/zotero": "联网", "/api/notebook/obsidian": "写本机文件夹", "/api/notebook/freeze": "冻结规格（改已有）",
    "/api/profile/save": "改我的偏好", "/api/profile/clear": "清空我的偏好", "/api/profile/delete_item": "删除",
    "/api/profile/import": "导入", "/api/profile/record_visit": "改我的偏好",
    "/api/project/import": "导入项目（会覆盖）", "/api/project/restore_extras": "放回代码统计量须确认",
    "/api/project/export": "导出文件", "/api/project/zip": "导出文件", "/api/report/docx": "导出文件",
    "/api/report/figure_pdf": "导出文件", "/api/desktop/save": "写本机文件", "/api/desktop/open_html": "打开本机文件",
    "/api/update/check": "联网", "/api/update/settings": "改设置", "/api/roadmap/export": "导出文件",
    "/api/repro/extract": "调 AI", "/api/repro/extract_text": "读上传文件", "/api/repro/prompts_save": "改设置",
    "/api/health/confirm": "写案例库", "/api/health/cases": "可清空 / 删除案例库",
    "/api/jobs/start": "后台任务（AI 走同步的同一函数）", "/api/jobs/cancel": "取消用户的任务",
}


# ====================================================================== token 估算
def tool_specs(names: Optional[Iterable[str]] = None, fmt: str = "openai") -> List[Dict[str, Any]]:
    A = _A()
    tools = A.TOOLS if names is None else [A.TOOL_INDEX[n] for n in names if n in A.TOOL_INDEX]
    if fmt == "anthropic":
        return [{"name": n, "description": d, "input_schema": s} for n, d, s, _ in tools]
    return [{"type": "function", "function": {"name": n, "description": d, "parameters": s}} for n, d, s, _ in tools]


BEFORE_19 = ("list_datasets", "preview_dataset", "list_chart_methods", "list_presets", "simulate_dataset", "run_arl_study",
             "run_path_demo", "normality_test", "capability_analysis", "hypothesis_test", "transform_dataset",
             "control_chart", "compare_charts", "forecast", "optimize_design", "multivariate_chart", "gauge_rr",
             "anova_glm", "explain_alarm")


def token_report() -> Dict[str, Any]:
    """工具清单的 token 粗估：JSON（OpenAI 函数格式）文本按 experiments/multimodel/costs.estimate_tokens 的经验系数
    （中日韩字符每个 0.6–1.6 个 token，其他字符每 2.4–4 个字符 1 个 token；claude / other 两类分词器各给低–高）。
    三种情况：改动前的 19 个工具（用现在的定义；改动前实测另记在 AI-tools-notes.md）、改动后只带核心组、全部加载。"""
    from ..experiments.multimodel import costs
    A = _A()
    cases = OrderedDict([("before_19", list(BEFORE_19)), ("core", GROUPS[CORE]["tools"]),
                         ("all", [t[0] for t in A.TOOLS])])
    for g in group_names():
        cases["core+" + g] = GROUPS[CORE]["tools"] + GROUPS[g]["tools"]
    out = OrderedDict()
    for k, names in cases.items():
        text = json.dumps(tool_specs(names), ensure_ascii=False)
        out[k] = {"tools": len(names), "chars": len(text), "claude": costs.estimate_tokens(text, "claude"),
                  "other": costs.estimate_tokens(text, "other")}
    sp = A.SYSTEM_PROMPT + A.groups_prompt()
    out["system_prompt"] = {"chars": len(sp), "claude": costs.estimate_tokens(sp, "claude"),
                            "other": costs.estimate_tokens(sp, "other")}
    return out


if __name__ == "__main__":   # python -m spc_lab.studio.ai_tools
    for k, v in token_report().items():
        print(f"{k:16s} " + "  ".join(f"{kk}={vv}" for kk, vv in v.items()))
