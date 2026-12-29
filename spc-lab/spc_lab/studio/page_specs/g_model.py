"""AI 操作页面：因果数据集页（causal_check、causal_preview、causal_simulate）和神经网络结构页（nn_check、nn_train、
nn_export_code）的参数清单。窗口一侧怎么填、怎么点在 static/pagedrive_model.js。

默认值都按页面刚打开、不改设置时输入框里的值（static/causal.js、static/nnarch.js 里建页面的那几行），
不是后台接口自己的缺省值：例如因果预览的样本量页面默认 1000（后台缺省 300），故障 δ 页面默认 2、τ 默认 150，
网络训练的过程模型页面默认 AR(1)。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .. import page_drive as PD
from ..page_drive import _p

# ====================================================================== 因果数据集页
CAUSAL_FAULT_TYPES = {"mean_shift": "均值偏移", "variance_scale": "方差放大", "drift": "渐进漂移", "cyclic": "周期扰动",
                      "spike": "随机尖峰"}
CAUSAL_MODES = {"propagate": "过程故障（沿方程向下游传播）", "sensor": "传感器故障（只改观测值）"}
# 页面上故障一栏的默认值（causal.js build()：δ 2、τ 150、周期 50、尖峰概率 0.05、过程故障；类型是下拉框第一项）
FAULT_DEFAULTS = {"type": "mean_shift", "delta": 2.0, "tau": 150, "period": 50.0, "prob": 0.05, "mode": "propagate"}
FAULT_FIELDS = {
    "type": _p("type", "故障类型", kind="choice", choices=CAUSAL_FAULT_TYPES),
    "delta": _p("delta", "δ（噪声标准差的倍数）", hard=(-100, 100, True, True), warn=(-5, 5)),
    "tau": _p("tau", "τ（第几个点开始）", kind="int", hard=(1, 100000, True, True)),
    "period": _p("period", "漂移 / 周期的长度", hard=(1, 1e6, True, True)),
    "prob": _p("prob", "尖峰概率", hard=(0, 1, False, True)),
    "mode": _p("mode", "故障方式", kind="choice", choices=CAUSAL_MODES),
}
MAX_FAULTS = 10
PREVIEW_MAX = 2000
PREVIEW_TAU_MAX = 1900      # 页面预览不注入 τ 超过 1900 的故障（causal.js runPreview）


def _text_ok(a):
    return isinstance(a.get("text"), str) and a.get("text").strip() != ""


def _parse(text: str):
    """解析方程（只用来核对根因、编辑；解析不了时返回 None，交给页面报和用户自己点一样的错）。"""
    from .. import causal_api
    try:
        return causal_api.causal_parse({"text": text})
    except Exception:   # noqa: BLE001
        return None


def _faults(args: Dict[str, Any], full: Dict[str, Any], used, warns, *, n_max: int, tau_max: Optional[int]) -> None:
    """把 fault 整理成页面上的一栏一栏：单个字典、根因写成列表、几个故障的列表都拆成“一个故障一个根因”（和后台
    parse_faults 的拆法一样），每栏没说的项用页面默认值补上。结果写回 full["fault"]：没有故障为 None。"""
    f = args.get("fault")
    if f in (None, {}, []):
        full["fault"] = None
        return
    items = f if isinstance(f, list) else [f]
    out: List[Dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            raise PD.PageInputError("故障设置格式不对：每个故障写成 {root, type, delta, tau, …}，这一步没有运行")
        if it.get("type") in ("none",):
            continue
        roots = it.get("root")
        roots = roots if isinstance(roots, list) else [roots]
        roots = [r for r in roots if r not in (None, "")]
        if not roots:
            raise PD.PageInputError("故障没有指定根因变量（root）：请说明故障加在哪个变量上，这一步没有运行")
        for r in roots:
            out.append({"root": str(r), **{k: it.get(k) for k in FAULT_FIELDS if it.get(k) is not None},
                        "_given": [k for k in FAULT_FIELDS if it.get(k) is not None]})
    if not out:
        full["fault"] = None
        return
    if len(out) > MAX_FAULTS:
        raise PD.PageInputError(f"一次最多注入 {MAX_FAULTS} 个故障（页面上最多 {MAX_FAULTS} 栏），这次有 {len(out)} 个，这一步没有运行")
    names = None
    if _text_ok(full):
        m = _parse(full["text"])
        names = m["variables"] if m else None
    many = len(out) > 1
    first_tau = None
    for i, x in enumerate(out):
        where = f"故障 {i + 1} 的" if many else "故障的"
        given = x.pop("_given")
        if names is not None and x["root"] not in names:
            raise PD.PageInputError(f"故障根因“{x['root']}”不是模型里的变量（有：{'、'.join(names)}），这一步没有运行")
        for k, p in FAULT_FIELDS.items():
            if k in given:
                v, w = PD._check_value(p, x[k], where)
                x[k] = v
                if w and (k != "period" or x.get("type") in ("drift", "cyclic")) and (k != "prob" or x.get("type") == "spike"):
                    warns.append(w)
        for k, d in FAULT_DEFAULTS.items():
            if k in given:
                continue
            # 页面上“再加一个故障”时 τ 照抄第 1 个故障的 τ（causal.js addFault）
            v = first_tau if (k == "tau" and i > 0 and first_tau is not None) else d
            x[k] = v
            t = x.get("type")
            relevant = k in ("type", "delta", "tau", "mode") or (k == "period" and t in ("drift", "cyclic")) or \
                (k == "prob" and t == "spike")
            if relevant:
                text = CAUSAL_FAULT_TYPES.get(v, v) if k == "type" else CAUSAL_MODES.get(v, v) if k == "mode" else PD._fmt(v)
                used.append({"name": f"fault[{i}].{k}", "label": where + FAULT_FIELDS[k]["label"], "value": v, "text": text})
        if x["type"] == "variance_scale" and x["delta"] <= -1:
            raise PD.PageInputError(f"{where}δ = {PD._fmt(x['delta'])} 没法计算：方差放大要求 δ > −1（方差变为 1+δ 倍），这一步没有运行")
        hi = tau_max if tau_max is not None else n_max
        if x["tau"] > hi:
            raise PD.PageInputError(f"{where}τ = {x['tau']} 没法计算：故障要从第 1–{hi} 个点之间开始"
                                    + ("（预览最多 2000 点）" if tau_max is not None else f"（样本量 n = {n_max}）")
                                    + "，这一步没有运行")
        if i == 0:
            first_tau = x["tau"]
    full["fault"] = out[0] if len(out) == 1 else out


def _fault_list(f: Any) -> List[Dict[str, Any]]:
    if not f:
        return []
    items = f if isinstance(f, list) else [f]
    out = []
    for x in items:
        if not isinstance(x, dict) or x.get("type") in (None, "", "none") or x.get("root") in (None, "", []):
            continue
        roots = x["root"] if isinstance(x["root"], list) else [x["root"]]
        for r in roots:
            out.append({**x, "root": r})
    return out


def _fault_diff(want: Any, got: Any) -> List[str]:
    a, b = _fault_list(want), _fault_list(got)
    if len(a) != len(b):
        return [f"故障个数要 {len(a)} 个，页面上是 {len(b)} 个"]
    bad = []
    for i, (x, y) in enumerate(zip(a, b)):
        keys = ["root", "type", "delta", "tau", "mode"]
        if x.get("type") in ("drift", "cyclic"):
            keys.append("period")
        if x.get("type") == "spike":
            keys.append("prob")
        for k in keys:
            xv, yv = x.get(k), y.get(k)
            if k == "mode":
                xv, yv = xv or "propagate", yv or "propagate"
            if not PD._same(xv, yv):
                bad.append(f"故障 {i + 1} 的 {k} 要 {PD._fmt(xv)}，页面上是 {PD._fmt(yv)}")
    return bad


def _norm_text(s: Any) -> str:
    return str(s or "").replace("\r\n", "\n").replace("\r", "\n")


def _preview_n(params: Dict[str, Any]) -> int:
    """页面预览实际用的长度（causal.js runPreview）：故障起点离末尾不到 10 点时加长到 τ + 100（最多 2000）。"""
    n = int(params.get("n") or 1000)
    taus = [int(f.get("tau") or 0) for f in _fault_list(params.get("fault"))]
    tmax = max([0] + taus)
    if tmax > n - 10:
        n = min(PREVIEW_MAX, tmax + 100)
    return n


def _kind_reason(params: Dict[str, Any]) -> Optional[str]:
    k = params.get("kind")
    if k in (None, ""):
        return None
    text = params.get("text")
    if not isinstance(text, str):
        return None
    m = _parse(text)
    if m and m.get("kind") != k:
        return (f"“因果数据集”页没有“模型类型”选项，按方程自动判断为{'动态' if m.get('kind') == 'dynamic' else '静态'}模型，"
                f"不能按你要的{'动态' if k == 'dynamic' else '静态'}模型算")
    return None


def _need_text(args, full, used, warns):
    if not _text_ok(args):
        raise PD.PageInputError("请给出结构方程 text（每行写成“变量 = 表达式”），这一步没有运行")


CAUSAL_KIND = _p("kind", "模型类型（页面上按方程自动判断）", kind="choice",
                 choices={"static": "静态", "dynamic": "动态"}, when=lambda a: False)


def _causal_common(n_default: int, n_hard):
    return [
        _p("text", "结构方程", kind="text"),
        CAUSAL_KIND,
        _p("n", "样本量 n", n_default, kind="int", hard=n_hard),
        _p("seed", "随机种子", 1, kind="int", hard=(0, 2 ** 31 - 1, True, True)),
        _p("burn_in", "预热期", 200, kind="int", hard=(0, 5000, True, True)),
    ]


PREVIEW_PARAMS = _causal_common(1000, (10, PREVIEW_MAX, True, True))
SIM_PARAMS = _causal_common(1000, (10, 100000, True, True)) + [_p("name", "数据集名称", kind="text", when=lambda a: False)]


def _preview_extra(args, full, used, warns):
    _need_text(args, full, used, warns)
    _faults(args, full, used, warns, n_max=PREVIEW_MAX, tau_max=PREVIEW_MAX)
    n_page = _preview_n(full)
    if n_page != full["n"]:
        warns.append(f"故障从第 {max(int(f['tau']) for f in _fault_list(full['fault']))} 个点开始，离预览末尾不到 10 点："
                     f"页面把这次预览加长到 {n_page} 点（样本量一栏仍是 {full['n']}）")


def _sim_extra(args, full, used, warns):
    _need_text(args, full, used, warns)
    _faults(args, full, used, warns, n_max=int(full.get("n") or 1000), tau_max=None)


def _preview_drivable(params):
    if any(int(f.get("tau") or 0) > PREVIEW_TAU_MAX for f in _fault_list(params.get("fault"))):
        return f"“因果数据集”页的预览不注入 τ 大于 {PREVIEW_TAU_MAX} 的故障"
    return _kind_reason(params)


def _labels_text(lab: Dict[str, Any]) -> str:
    lab = lab or {}
    roots = lab.get("roots") or []
    if not roots:
        return "无故障"
    faults = lab.get("faults") or []
    if len(faults) > 1:
        head = f"{len(faults)} 个故障，根因 " + "、".join(f"{f.get('root')}（τ={f.get('tau')}）" for f in faults)
    else:
        f = faults[0] if faults else {}
        head = f"根因 {'、'.join(roots)}（{CAUSAL_FAULT_TYPES.get(f.get('type'), f.get('type'))}" + \
               (f"，传感器故障" if f.get("mode") == "sensor" else "") + f"，τ={lab.get('tau')}）"
    onset = lab.get("onset") or {}
    parts = "、".join(f"{v}（t={t}）" for v, t in onset.items()) or "无"
    return head + f"，受影响变量及开始时刻：{parts}"


def _preview_check(params, req):
    bad = []
    if _norm_text(params.get("text")) != _norm_text(req.get("text")):
        bad.append("结构方程和要求的不一样")
    for k in ("seed", "burn_in"):
        if not PD._same(params.get(k), req.get(k)):
            bad.append(f"{k} 要 {PD._fmt(params.get(k))}，页面上是 {PD._fmt(req.get(k))}")
    n = _preview_n(params)
    if not PD._same(n, req.get("n")):
        bad.append(f"预览长度要 {n}，页面上是 {PD._fmt(req.get('n'))}")
    return bad + _fault_diff(params.get("fault"), req.get("fault"))


def _sim_check(params, req):
    bad = []
    if _norm_text(params.get("text")) != _norm_text(req.get("text")):
        bad.append("结构方程和要求的不一样")
    for k in ("n", "seed", "burn_in"):
        if not PD._same(params.get(k), req.get(k)):
            bad.append(f"{k} 要 {PD._fmt(params.get(k))}，页面上是 {PD._fmt(req.get(k))}")
    if params.get("name") and str(params.get("name")) != str(req.get("name") or ""):
        bad.append(f"数据集名称要“{params.get('name')}”，页面上是“{req.get('name')}”")
    return bad + _fault_diff(params.get("fault"), req.get("fault"))


def _preview_summary(req, result):
    out = {k: result[k] for k in ("n", "seed", "labels", "corr", "stats", "warnings", "kind") if k in result}
    out["used_settings"] = {k: req.get(k) for k in ("text", "n", "seed", "burn_in", "fault")}
    m = result.get("model") or {}
    nv = len((result.get("corr") or {}).get("names") or m.get("variables") or [])
    kind = "动态" if result.get("kind") == "dynamic" else "静态"
    line = (f"在“因果数据集”页预览了 {result.get('n')} 点（种子 {result.get('seed')}，{nv} 个变量，{kind}模型）："
            + _labels_text(result.get("labels")))
    return out, line


def _sim_summary(req, result):
    from .. import assistant as A
    ds = result.get("dataset") or {}
    out = {"dataset": A._ds_brief(ds), "labels": result.get("labels"), "warnings": result.get("warnings"),
           "used_settings": {k: req.get(k) for k in ("text", "n", "seed", "burn_in", "fault", "name")}}
    if isinstance(out["dataset"].get("meta"), dict):
        out["dataset"]["meta"] = {k: v for k, v in out["dataset"]["meta"].items() if k not in ("model_text",)}
    line = (f"在“因果数据集”页生成了数据集“{ds.get('name')}”（{ds.get('rows')} 行 × {ds.get('cols')} 列，"
            f"含 fault、root_cause、affected 标签列）：" + _labels_text(result.get("labels")))
    return out, line


# ---------------------------------------------------------------- 检查 / 编辑因果图
CHECK_PARAMS = [
    _p("text", "结构方程", kind="text"),
    CAUSAL_KIND,
    _p("nodes", "因果图的变量", kind="text", when=lambda a: False),
    _p("edges", "因果图的边", kind="text", when=lambda a: False),
    _p("edits", "对因果图的改动", kind="text", when=lambda a: False),
]


def _expected_graph(params) -> Optional[Dict[str, Any]]:
    """要求的因果图：nodes + edges 原样；text + edits 时按 AI 工具同一套规则（ai_tools._apply_edits）改好的图。"""
    from .. import ai_tools
    if params.get("nodes") is not None:
        return {"nodes": params.get("nodes") or [], "edges": params.get("edges") or []}
    if params.get("edits") is not None:
        m = _parse(params.get("text") or "")
        if m is None:
            return None
        return ai_tools._apply_edits(m, params["edits"])
    return None


def _check_extra(args, full, used, warns):
    if args.get("nodes") is not None:
        if not isinstance(args.get("nodes"), list) or not args["nodes"]:
            raise PD.PageInputError("nodes 须为变量列表，例如 [{name: x1}, {name: x2}]，这一步没有运行")
        if args.get("edges") is not None and not isinstance(args.get("edges"), list):
            raise PD.PageInputError("edges 须为边的列表，例如 [{from: x1, to: x2, coef: 0.8, lag: 0}]，这一步没有运行")
        bad = [i + 1 for i, n in enumerate(args["nodes"]) if not isinstance(n, dict) or not n.get("name")]
        if bad:
            raise PD.PageInputError(f"第 {bad[0]} 个变量没有名字 name，这一步没有运行")
        return
    if not _text_ok(args):
        raise PD.PageInputError("请给出结构方程 text，或因果图的 nodes 和 edges，这一步没有运行")
    if args.get("edits") is not None:
        from ..api import InputError
        m = _parse(args["text"])
        if m is None:
            return          # 方程本身解析不了：交给页面报错（和用户点“解析并画图”一样）
        try:
            _expected_graph(full)
        except InputError as e:
            raise PD.PageInputError(f"{e}，这一步没有运行")


def _check_drivable(params):
    if params.get("kind") not in (None, ""):
        if params.get("nodes") is not None:
            return "“因果数据集”页没有“模型类型”选项（按方程自动判断）"
        return _kind_reason(params)
    return None


def _edge_key(e: Dict[str, Any]):
    c = e.get("coef")
    return (str(e.get("from")), str(e.get("to")), int(e.get("lag") or 0), None if c is None else round(float(c), 9))


def _graph_diff(want: Dict[str, Any], got: Dict[str, Any]) -> List[str]:
    bad = []
    wn = [str(n.get("name")) for n in want.get("nodes") or []]
    gn = [str(n.get("name")) for n in got.get("nodes") or []]
    if sorted(wn) != sorted(gn):
        bad.append(f"变量要 {'、'.join(wn)}，页面上是 {'、'.join(gn)}")
    gnode = {str(n.get("name")): n for n in got.get("nodes") or []}
    for n in want.get("nodes") or []:
        g = gnode.get(str(n.get("name")))
        if not g:
            continue
        for k in ("noise_sd", "noise", "df"):
            if k in n and n[k] is not None and not PD._same(n[k], g.get(k)):
                bad.append(f"{n.get('name')} 的 {k} 要 {PD._fmt(n[k])}，页面上是 {PD._fmt(g.get(k))}")
    we = sorted(map(_edge_key, want.get("edges") or []), key=str)
    ge = sorted(map(_edge_key, got.get("edges") or []), key=str)
    if we != ge:
        bad.append("因果边和要求的不一样：要 " + "、".join(f"{a}→{b}（{c}，滞后 {k}）" for a, b, k, c in we)
                   + "；页面上 " + "、".join(f"{a}→{b}（{c}，滞后 {k}）" for a, b, k, c in ge))
    return bad


def _causal_check_check(params, req):
    want = _expected_graph(params)
    if want is None:      # 只有方程：页面发的是 /api/causal/parse {text}
        if _norm_text(params.get("text")) != _norm_text(req.get("text")):
            return ["结构方程和要求的不一样"]
        return []
    if "nodes" not in req:
        return ["页面上没有按图更新方程"]
    return _graph_diff(want, req)


def _causal_check_summary(req, result):
    from .. import ai_tools
    out = ai_tools._causal_summary(result)
    out["used_settings"] = {k: req.get(k) for k in ("text", "nodes", "edges") if k in req}
    kind = f"动态 SEM（最大滞后 {result.get('max_lag')} 期）" if result.get("kind") == "dynamic" else "静态 SEM"
    lin = "全部线性" if result.get("linear") else "含非线性项"
    nv, ne = len(result.get("variables") or []), len(result.get("edges") or [])
    what = "按改动更新了因果图" if "nodes" in req else "解析了结构方程"
    line = (f"在“因果数据集”页{what}：{nv} 个变量、{ne} 条因果边，{kind}，{lin}；生成顺序 "
            + " → ".join(result.get("order") or []))
    w = result.get("warnings") or []
    if w:
        line += f"；{len(w)} 条提醒：{w[0]}"
    return out, line


# ====================================================================== 神经网络结构页
def _templates():
    from .. import nnarch
    return {k: v.get("name", k) for k, v in nnarch.TEMPLATES.items()}


NN_TEMPLATE = _p("template", "网络结构（模板）", "mlp_ae", kind="choice", choices=_templates(),
                 when=lambda a: a.get("arch") in (None, "", {}))
NN_ARCH = _p("arch", "网络结构", kind="text", when=lambda a: False)

NNCHECK_PARAMS = [
    NN_ARCH, NN_TEMPLATE,
    _p("p", "变量个数", 1, kind="int", hard=(1, 20, True, True)),
    _p("n_train", "训练样本 N", 600, kind="int", hard=(20, 100000, True, True), warn=(50, 5000)),
    _p("epochs", "最多训练轮数", 60, kind="int", hard=(1, 5000, True, True)),
    _p("batch", "小批量大小", 64, kind="int", hard=(2, 4096, True, True)),
]


def _sim(a):
    return a.get("source", "simulate") != "dataset"


def _ds(a):
    return a.get("source") == "dataset"


NN_PROCESS_MODELS = ("iid", "ar1")
NN_FAULTS = ("mean_shift", "variance_scale", "drift", "none")
NN_FAULT_NAMES = {"mean_shift": "均值偏移", "variance_scale": "方差放大", "drift": "渐进漂移", "none": "无故障"}

NNTRAIN_PARAMS = [
    NN_ARCH, NN_TEMPLATE,
    _p("source", "训练数据", "simulate", kind="choice", choices={"simulate": "模拟过程", "dataset": "数据集"}),
    _p("process.model", "过程模型", "ar1", kind="choice", when=_sim),
    _p("process.phi", "自相关 φ", 0.5, hard=(-1, 1, False, False), warn=(-0.95, 0.95),
       when=lambda a: _sim(a) and (a.get("process") or {}).get("model", "ar1") == "ar1"),
    _p("process.dim", "变量个数 p", 1, kind="int", hard=(1, 20, True, True), when=_sim),
    _p("process.corr", "变量间相关 ρ", 0.5, hard=(-1, 1, False, False), warn=(-0.95, 0.95),
       when=lambda a: _sim(a) and int((a.get("process") or {}).get("dim") or 1) > 1),
    _p("fault.type", "故障类型", "mean_shift", kind="choice", when=_sim),
    _p("fault.delta", "偏移大小 δ", 2.0, hard=(-1e6, 1e6, True, True), warn=(-5, 5),
       when=lambda a: _sim(a) and (a.get("fault") or {}).get("type", "mean_shift") != "none"),
    _p("fault.tau", "故障开始 τ", 101, kind="int", hard=(1, 10 ** 7, True, True),
       when=lambda a: _sim(a) and (a.get("fault") or {}).get("type", "mean_shift") != "none"),
    _p("length", "演示路径长度", 300, kind="int", hard=(50, 5000, True, True), when=_sim),
    _p("target_arl0", "目标 ARL₀", None, hard=(10, 2000, True, True), warn=(50, 2000)),
    _p("train.epochs", "最多训练轮数", 60, kind="int", hard=(1, 1000, True, True)),
    _p("train.lr", "学习率", 0.003, hard=(1e-6, 1.0, True, True), warn=(1e-4, 0.05)),
    _p("train.batch", "小批量大小", 64, kind="int", hard=(4, 1024, True, True)),
    _p("train.patience", "早停耐心", 10, kind="int", hard=(1, 500, True, True)),
    _p("train.weight_decay", "权重衰减", 0.0001, hard=(0, 1, True, True)),
    _p("train.n_train", "训练样本 N", 600, kind="int", hard=(50, 5000, True, True)),
    _p("train.smooth", "EWMA 平滑 λ", 1.0, hard=(0.01, 1, True, True)),
    _p("train.seed", "随机种子", 1, kind="int", hard=(0, 10 ** 6, True, True)),
    _p("budget", "精度档", "std", kind="choice", choices={"std": "标准（3000 次运行）", "fast": "快速估计（粗估，400 次运行）"}),
    _p("dataset", "数据集", kind="dataset"),
    _p("columns", "监控的列", kind="text", when=lambda a: False),
    _p("phase1", "第一阶段行数", kind="int", hard=(20, 10 ** 7, True, True), when=lambda a: False),
    _p("train_frac", "第一阶段里用于训练的比例", 0.7, hard=(0.3, 0.9, True, True), when=_ds),
]


def _arch_extra(args, full, used, warns):
    a = full.get("arch")
    if isinstance(a, str) and a.strip():
        try:
            a = json.loads(a)
        except ValueError:
            raise PD.PageInputError("网络结构 arch 须为 JSON 对象（{task, window, layers: [...]}），这一步没有运行")
        full["arch"] = a
    if a in (None, "", {}):
        full.pop("arch", None)
    elif not isinstance(a, dict):
        raise PD.PageInputError("网络结构 arch 须为 JSON 对象（{task, window, layers: [...]}），这一步没有运行")


def _nncheck_extra(args, full, used, warns):
    _arch_extra(args, full, used, warns)


def _nntrain_extra(args, full, used, warns):
    _arch_extra(args, full, used, warns)
    epochs = int((full.get("train") or {}).get("epochs") or 60)
    if full.get("budget") == "fast" and epochs > 200:
        raise PD.PageInputError(f"最多训练轮数 = {epochs} 没法计算：快速估计档最多 200 轮，这一步没有运行")
    if _ds(full):
        for k in ("process", "fault", "length"):
            full.pop(k, None)      # 用数据集训练时页面不发这些
        cols = full.get("columns")
        if isinstance(cols, str):
            cols = [cols]
        if cols is not None:
            if not isinstance(cols, list) or not all(isinstance(c, str) for c in cols):
                raise PD.PageInputError("columns 须为列名的列表，这一步没有运行")
            from ..store import STORE
            try:
                ds = STORE.get(full.get("dataset")) if full.get("dataset") else None
            except Exception:   # noqa: BLE001 —— 没有这个数据集：交给页面说明
                ds = None
            if ds is not None and all(c in ds.columns for c in cols):
                ordered = [c for c in ds.columns if c in cols]
                if ordered != cols:
                    warns.append("监控的列按数据集里的顺序填（页面上的多选框按列的顺序排列）：" + "、".join(ordered))
                cols = ordered
            full["columns"] = cols
        if full.get("phase1") is None:
            used.append({"name": "phase1", "label": "第一阶段行数", "value": None, "text": "数据的一半"})
        p = len(full.get("columns") or []) or 1
    else:
        p = int((full.get("process") or {}).get("dim") or 1)
        if (full.get("fault") or {}).get("type") == "none":
            full["fault"] = {"type": "none"}
    for u in used:      # 过程模型、故障类型的默认值写成页面上的叫法
        if u["name"] == "process.model":
            u["text"] = {"ar1": "AR(1) 自相关", "iid": "独立（iid）"}.get(u["value"], u["text"])
        if u["name"] == "fault.type":
            u["text"] = NN_FAULT_NAMES.get(u["value"], u["text"])
    if args.get("target_arl0") is None:
        used.append({"name": "target_arl0", "label": "目标 ARL₀", "value": None,
                     "text": "370（单变量默认）" if p == 1 else "200（多变量默认）"})


def _nntrain_drivable(params):
    if _ds(params):
        return None
    pr = params.get("process") or {}
    if pr.get("model") not in NN_PROCESS_MODELS:
        return f"“神经网络结构”页的训练数据只有独立（iid）和 AR(1) 两种过程，没有 {pr.get('model')}"
    extra = set(pr) - {"model", "phi", "dim", "corr", "noise", "corr_type", "shift_dir"}
    if extra:
        return "“神经网络结构”页的过程设置里没有这些输入框：" + "、".join(sorted(extra))
    for k, v in (("noise", "normal"), ("corr_type", "equi"), ("shift_dir", "first")):
        if pr.get(k) not in (None, v):
            return f"“神经网络结构”页只能用正态噪声、等相关、只移动第 1 个变量的过程（{k} 没法设成 {pr.get(k)}）"
    f = params.get("fault") or {}
    if f.get("type") not in NN_FAULTS:
        return f"“神经网络结构”页的故障类型里没有 {f.get('type')}"
    extra = set(f) - {"type", "delta", "tau"}
    if extra:
        return "“神经网络结构”页的故障设置里没有这些输入框：" + "、".join(sorted(extra))
    return None


def _want_arch(params):
    from .. import nnarch
    a = params.get("arch")
    if a in (None, "", {}):
        return nnarch.template_arch(params.get("template") or "mlp_ae")
    return a


def _canon(a):
    from .. import nnarch
    try:
        return nnarch.canonical(a)
    except Exception:   # noqa: BLE001
        return json.dumps(a, sort_keys=True, ensure_ascii=False)


def _nncheck_check(params, req):
    bad = []
    if _canon(_want_arch(params)) != _canon(req.get("arch")):
        bad.append("网络结构和要求的不一样")
    for k in ("p", "n_train", "epochs", "batch"):
        if not PD._same(params.get(k), req.get(k)):
            bad.append(f"{k} 要 {PD._fmt(params.get(k))}，页面上是 {PD._fmt(req.get(k))}")
    return bad


def _nntrain_check(params, req):
    bad = []
    if _canon(_want_arch(params)) != _canon(req.get("arch")):
        bad.append("网络结构和要求的不一样")
    for k in ("source", "budget"):
        if str(params.get(k)) != str(req.get(k)):
            bad.append(f"{k} 要 {params.get(k)}，页面上是 {req.get(k)}")
    t, rt = params.get("train") or {}, req.get("train") or {}
    for k, v in t.items():
        if not PD._same(v, rt.get(k)):
            bad.append(f"train.{k} 要 {PD._fmt(v)}，页面上是 {PD._fmt(rt.get(k))}")
    if params.get("target_arl0") is None:
        if req.get("target_arl0") is not None:
            bad.append(f"目标 ARL₀ 应留空（按变量个数取默认），页面上填了 {PD._fmt(req.get('target_arl0'))}")
    elif not PD._same(params.get("target_arl0"), req.get("target_arl0")):
        bad.append(f"target_arl0 要 {PD._fmt(params.get('target_arl0'))}，页面上是 {PD._fmt(req.get('target_arl0'))}")
    if _ds(params):
        if str(params.get("dataset")) != str(req.get("dataset")):
            bad.append(f"数据集要 {params.get('dataset')}，页面上是 {req.get('dataset')}")
        if list(params.get("columns") or []) != list(req.get("columns") or []):
            bad.append(f"监控的列要 {params.get('columns')}，页面上是 {req.get('columns')}")
        if params.get("phase1") is not None and not PD._same(params.get("phase1"), req.get("phase1")):
            bad.append(f"第一阶段行数要 {params.get('phase1')}，页面上是 {req.get('phase1')}")
        if params.get("phase1") is None and req.get("phase1") is not None:
            bad.append(f"第一阶段行数应留空（取一半），页面上填了 {req.get('phase1')}")
        if not PD._same(params.get("train_frac"), req.get("train_frac")):
            bad.append(f"train_frac 要 {PD._fmt(params.get('train_frac'))}，页面上是 {PD._fmt(req.get('train_frac'))}")
        return bad
    pr, rp = params.get("process") or {}, req.get("process") or {}
    keys = ["model", "dim"] + (["phi"] if pr.get("model") == "ar1" else []) + (["corr"] if int(pr.get("dim") or 1) > 1 else [])
    for k in keys:
        if not PD._same(pr.get(k), rp.get(k)):
            bad.append(f"process.{k} 要 {PD._fmt(pr.get(k))}，页面上是 {PD._fmt(rp.get(k))}")
    f, rf = params.get("fault") or {}, req.get("fault") or {}
    for k in (["type"] + (["delta", "tau"] if f.get("type") != "none" else [])):
        if not PD._same(f.get(k), rf.get(k)):
            bad.append(f"fault.{k} 要 {PD._fmt(f.get(k))}，页面上是 {PD._fmt(rf.get(k))}")
    if not PD._same(params.get("length"), req.get("length")):
        bad.append(f"length 要 {PD._fmt(params.get('length'))}，页面上是 {PD._fmt(req.get('length'))}")
    return bad


def _arch_text(a: Dict[str, Any]) -> str:
    a = a or {}
    task = "一步预测" if a.get("task") == "predictor" else "自编码器"
    return f"{task}，窗口 {a.get('window')}，{len(a.get('layers') or [])} 层"


def _nncheck_summary(req, result):
    r = dict(result)
    r.pop("layout", None)
    r["layers"] = [{k: v for k, v in L.items() if k in ("id", "type", "out_shape", "params", "explain", "out", "shape",
                                                           "n_params", "summary")} or L for L in r.get("layers") or []]
    r["used_settings"] = {k: req.get(k) for k in ("p", "n_train", "epochs", "batch")}
    shape = lambda s: "(" + ", ".join(str(x) for x in s) + ")" if isinstance(s, list) else "?"
    head = f"在“神经网络结构”页检查了网络结构（{_arch_text(result.get('arch'))}，{req.get('p')} 个变量）："
    errs = result.get("errors") or []
    if errs:
        line = head + f"有 {len(errs)} 个错误，不能训练：{errs[0]}"
    else:
        est = result.get("est_seconds")
        line = (head + f"结构可用；输入 {shape(result.get('input_shape'))}，输出 {shape(result.get('output_shape'))}，"
                f"参数 {result.get('total_params')} 个"
                + ("" if est is None else ("，预计训练不到 1 秒" if est < 1 else f"，预计训练约 {est:.1f} 秒")))
    w = result.get("warnings") or []
    if w:
        line += f"；{len(w)} 条警告：{w[0]}"
    return r, line


def _nntrain_summary(req, result):
    from .. import ai_tools
    r = json.loads(json.dumps(result))
    r["train"] = {k: v for k, v in (r.get("train") or {}).items() if k not in ("loss", "val_loss")}
    path = r.get("path") or {}
    r["path"] = {k: v for k, v in path.items() if k not in ("stat", "alarms")}
    r["path"]["n_alarms"] = len(path.get("alarms") or [])
    r["path"]["alarms_first_20"] = (path.get("alarms") or [])[:20]
    r["use_in_arl"] = "把 chart_spec 原样放进 run_arl_study / compare_charts / arl_sweep 的 charts，就能和其他控制图在同一 ARL₀ 下比较"
    r["used_settings"] = {k: req.get(k) for k in ("source", "process", "fault", "length", "dataset", "columns", "phase1",
                                                  "train_frac", "target_arl0", "train", "budget") if k in req}
    r = ai_tools._slim(r)
    c, p, oc = result.get("calibration") or {}, result.get("path") or {}, result.get("oc")
    rough = "（快速估计，粗估）" if c.get("rough") else ""
    if result.get("source") == "dataset":
        src = f"用数据集的 {'、'.join(result.get('columns') or [])} 列（第一阶段 {p.get('phase1')} 行，自助法校准）"
    else:
        pr = result.get("process") or {}
        src = "用模拟的 " + ("AR(1) 过程" if (pr.get("model") or "") == "ar1" else "独立过程") + f"（{pr.get('dim', 1)} 个变量）"
    line = (f"在“神经网络结构”页{src}训练并校准了网络控制图（{_arch_text(req.get('arch'))}）：控制限 h = {_f(c.get('h'), 4)}，"
            f"验证 ARL₀ = {_f(c.get('arl0'), 1)}（目标 {_f(c.get('target'), 0)}）{rough}")
    if oc and oc.get("arl1") is not None:
        f = (oc.get("fault") or {})
        line += f"，{NN_FAULT_NAMES.get(f.get('type'), f.get('type'))} {PD._fmt(f.get('delta'))} 的失控 ARL₁ = {_f(oc.get('arl1'), 2)}"
    fa = p.get("first_alarm")
    if fa:
        line += f"；第 {fa} 个点第一次报警" + (f"（检测延迟 {p.get('delay')}）" if p.get("delay") is not None else "")
    elif result.get("source") == "dataset":
        line += "；第二阶段没有报警"
    else:
        line += "；演示路径上故障开始后没有报警"
    fb = p.get("false_alarms_before_tau")
    if fb:
        line += f"（故障开始前有 {fb} 个点误报）"
    return r, line


def _f(v, d):
    """和页面 fmt(v, d) 一样的写法：整数原样，其余保留 d 位小数。"""
    if v is None:
        return "—"
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and d == 0):
        return str(int(v))
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return f"{float(v):.{d}f}"


# ---------------------------------------------------------------- 导出网络代码：不在页面上做
def _export_drivable(params):
    return ("“神经网络结构”页的导出按钮是把代码存成文件（下载），不能把代码文字交回对话；"
            "这一步在后台生成同样的代码文字，要文件请在页面上点“PyTorch 代码”或“numpy 代码”")


SPECS = {
    "causal_check": {"page": "causal", "title": "因果数据集", "api": ("/api/causal/parse", "/api/causal/from_graph"),
                     "params": CHECK_PARAMS, "resolve_extra": _check_extra, "drivable": _check_drivable,
                     "check": _causal_check_check, "summarize": _causal_check_summary, "what": "检查因果图",
                     "catalog_note": "给 text 时在页面上解析并画图；text + edits 时先解析，再在图上按改动更新（和在图上编辑一样）；"
                                     "nodes + edges 时直接按图生成方程。页面没有“模型类型”选项，按方程自动判断静态 / 动态。"},
    "causal_preview": {"page": "causal", "title": "因果数据集", "api": "/api/causal/preview", "params": PREVIEW_PARAMS,
                       "resolve_extra": _preview_extra, "drivable": _preview_drivable, "check": _preview_check,
                       "summarize": _preview_summary, "what": "因果预览",
                       "catalog_note": "fault 每个故障：root 根因（必填，可为列表）、type 默认 mean_shift、delta 默认 2、tau 默认 150、"
                                       "period 默认 50（drift / cyclic）、prob 默认 0.05（spike）、mode 默认 propagate；最多 10 个。"
                                       "预览最多 2000 点。"},
    "causal_simulate": {"page": "causal", "title": "因果数据集", "api": "/api/causal/simulate", "params": SIM_PARAMS,
                        "resolve_extra": _sim_extra, "drivable": lambda p: _kind_reason(p), "check": _sim_check,
                        "summarize": _sim_summary, "what": "生成因果数据集",
                        "catalog_note": "fault 的写法和默认值同 causal_preview；τ 不能超过 n。"},
    "nn_check": {"page": "nn", "title": "神经网络结构", "api": "/api/nn/validate", "params": NNCHECK_PARAMS,
                 "resolve_extra": _nncheck_extra, "check": _nncheck_check, "summarize": _nncheck_summary,
                 "what": "检查网络结构",
                 "catalog_note": "没给 arch 时用模板 template（默认 mlp_ae，页面第一个模板）。"},
    "nn_train": {"page": "nn", "title": "神经网络结构", "api": "job:nn_train", "params": NNTRAIN_PARAMS,
                 "resolve_extra": _nntrain_extra, "drivable": _nntrain_drivable, "check": _nntrain_check,
                 "summarize": _nntrain_summary, "what": "训练网络控制图",
                 "catalog_note": "页面上过程模型只有 iid、ar1，故障类型只有 mean_shift、variance_scale、drift、none（其余在后台算）。目标 ARL₀ 不给时页面留空，按变量个数取默认（单变量 370、多变量 200）；source=dataset 时给 dataset、"
                                 "columns，phase1 不给时取数据的一半。标准档训练加校准可能要一两分钟。"},
    "nn_export_code": {"page": "nn", "title": "神经网络结构", "api": "/api/nn/export",
                       "params": [NN_ARCH, NN_TEMPLATE,
                                  _p("format", "代码格式", "pytorch", kind="choice",
                                     choices={"pytorch": "PyTorch", "numpy": "numpy"}),
                                  _p("p", "变量个数", 1, kind="int", hard=(1, 20, True, True))],
                       "resolve_extra": _arch_extra, "drivable": _export_drivable, "agent": False,
                       "what": "导出网络代码",
                       "catalog_note": "页面上的导出是下载文件，这一步总在后台生成代码文字。"},
}
