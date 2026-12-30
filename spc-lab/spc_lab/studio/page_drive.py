"""AI 操作页面：AI 不再在后台算完把数字塞回对话，而是像人一样在控制台的页面上填参数、点运行。

流程（两种接入方式共用）：
1. AI 调用一个“页面工具”（control_chart、run_path_demo、simulate_dataset）。
2. 这里按页面的参数清单补默认值、检查取值：用户（AI 转述）给了的照用；没给的用页面默认值补上，并记下补了哪些；
   数学上没法算的值（例如 EWMA 的 λ 大于 1）直接拒绝、不运行；超出建议范围但能算的值照用，附一句提醒。
3. 把“操作页面”的动作放进队列，打开着的控制台窗口（static/pagedrive.js 一直在问 /api/drive/next）取走：
   切到那一页、把参数填进页面上的控件、点运行。页面用它自己的接口算，图留在页面上，用户随时能接手改参数再跑。
4. 页面那一次计算的结果由服务器在处理页面请求时顺手记下（请求头 X-SPC-AI-Drive 带着动作编号），
   窗口报告“做完了”以后，这里取出那份结果，做成和原来工具一样的精简结果交给 AI，再附一句给用户看的话
   （做了什么、第几个点报警、用了哪些默认值）。

没有打开的控制台窗口、或者这一页还不能自动填这组参数时，调用方照旧在后台算（结果里写明原因）。

第二种接入方式（Claude Code / Codex 等本机程序用自己的套餐）：mcp_server.py 通过 /api/agent/* 调用同一套页面工具。
控制台不读取、不保存这些程序的登录信息；本机程序只拿到一个每次启动都会换的访问令牌（用户在 AI 助手页打开开关后才有）。
"""
from __future__ import annotations

import contextvars
import hmac
import json
import math
import os
import secrets
import threading
import time
import uuid
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import resources

# ====================================================================== 页面参数清单
# 每个参数：name 工具参数名；label 页面上的叫法；default 页面刚打开、不改任何设置时的值；
# hard (下限, 上限, 是否含下限, 是否含上限)：超出就没法算，拒绝运行；warn (下限, 上限)：建议范围，超出照跑并提醒；
# when：只在某些设置下才用到（例如 lam 只对 EWMA 图有用），用来决定要不要在“用了哪些默认值”里提它。

CC_CHARTS = {"imr": "单值-移动极差图（I-MR）", "mr": "移动极差图（MR）", "xbar_r": "X̄-R 图", "xbar_s": "X̄-S 图",
             "ewma": "EWMA 图", "cusum": "CUSUM 图", "ma": "移动平均图（MA）"}
CC_SUBGROUPED = {"xbar_r", "xbar_s"}
# 控制图工具能画的全部图（页面能自动填的是 CC_CHARTS 里那几种，其余照旧在后台算）
CC_ALL_CHARTS = {**CC_CHARTS, **{k: k for k in ("zmr", "p", "np", "u", "c", "laney_p", "laney_u", "run", "pareto", "imr_r",
                                                 "imr_s", "t2", "gv", "g", "t", "np_sign", "np_wilcoxon")}}
RULE_NAMES = {"1": "只用规则 1（超出控制限）", "we": "西方电气 4 条", "nelson": "Nelson 全部 8 条"}
FAULT_NAMES = {"none": "无故障", "mean_shift": "均值阶跃偏移", "sd_scale": "标准差放大", "variance_scale": "方差放大",
               "drift": "线性漂移"}
DATA_FAULTS = ("none", "mean_shift", "sd_scale", "drift")   # 数据页“生成模拟数据”的故障下拉框里有的
PATH_CHART_TYPES = ("shewhart", "ewma", "cusum")


def _p(name: str, label: str, default: Any = None, *, kind: str = "number", hard: Optional[Tuple] = None,
       warn: Optional[Tuple] = None, choices: Optional[Dict[str, str]] = None, when: Optional[Callable] = None,
       unit: str = "") -> Dict[str, Any]:
    return {"name": name, "label": label, "default": default, "kind": kind, "hard": hard, "warn": warn,
            "choices": choices, "when": when, "unit": unit}


def _is_ewma(a):
    return a.get("chart") == "ewma"


def _is_cusum(a):
    return a.get("chart") == "cusum"


CC_PARAMS = [
    _p("dataset", "数据集", kind="dataset"),
    _p("chart", "控制图", "imr", kind="choice", choices=CC_ALL_CHARTS),
    _p("column", "数据列", kind="column"),
    _p("size", "子组大小（每几行一个子组）", None, kind="int", hard=(2, 1000, True, True), warn=(2, 25),
       when=lambda a: a.get("chart") in CC_SUBGROUPED and not a.get("by")),
    _p("by", "子组列", kind="column", when=lambda a: False),
    _p("lam", "EWMA 平滑系数 λ", 0.2, hard=(0, 1, False, True), warn=(0.05, 0.3), when=_is_ewma),
    _p("L", "EWMA 控制限宽度 L", 3.0, hard=(0, 20, False, True), warn=(2.0, 3.5), when=_is_ewma),
    _p("k", "CUSUM 参考值 k", 0.5, hard=(0, 10, True, True), warn=(0.2, 1.5), when=_is_cusum),
    _p("h", "CUSUM 决策区间 h", 4.0, hard=(0, 100, False, True), warn=(2.0, 8.0), when=_is_cusum),
    _p("fir", "CUSUM 快速初始响应（占 h 的比例）", 0.0, hard=(0, 1, True, False), warn=(0, 0.5), when=_is_cusum),
    _p("span", "移动平均跨度", 3, kind="int", hard=(2, 1000, True, True), warn=(2, 20),
       when=lambda a: a.get("chart") == "ma"),
    _p("rules", "判异规则", "we", kind="choice", choices=RULE_NAMES, when=lambda a: a.get("chart") not in ("run", "pareto")),
    _p("limits_from", "控制限从哪来", "estimate", kind="choice",
       choices={"estimate": "从数据估计（第一阶段）", "known": "历史或标准给定的参数", "auto": "自动"},
       when=lambda a: a.get("chart") not in ("run", "pareto")),
    _p("phase1", "估计控制限用前几个点", kind="int", hard=(2, 10 ** 7, True, True), when=lambda a: False),
    _p("mu", "已知均值 μ", when=lambda a: False),
    _p("sigma", "已知标准差 σ", hard=(0, 1e12, False, True), when=lambda a: False),
]

# ---- “单条路径与 ARL”页（仿真实验）共用的过程、故障设置（页面默认值 = 页面刚打开时套用的第一个预设场景
#      “独立正态 · 均值小偏移”，见 presets.py 与 sim.js applyPreset；故障附加参数的默认值 = /api/faults 目录里的默认值）
SIM_FAULT_NAMES = {"none": "无故障", "mean_shift": "均值阶跃偏移", "sd_scale": "标准差放大/减小",
                   "variance_scale": "方差放大/减小", "drift": "线性漂移", "cyclic": "周期波动", "spike": "间歇性离群点",
                   "mixture": "分层/混合", "sawtooth": "系统性交替（锯齿）", "quad_drift": "二次漂移（加速）",
                   "exp_drift": "指数漂移", "ar_change": "自相关改变", "shape_change": "分布形状改变（厚尾）",
                   "meas_error": "测量误差增大", "corr_change": "相关结构改变", "sparse_shift": "稀疏偏移（指定变量）",
                   "sequential": "依次传播偏移"}      # 与 engine/process.py 的 FAULT_TYPES、FAULT_ZH 一致（单元测试核对）
SIM_MV_ONLY = ("corr_change", "sparse_shift", "sequential")
SIM_NO_DELTA = ("none", "ar_change", "shape_change", "corr_change")      # 不用 δ 的故障
SIM_DRIFT = ("drift", "quad_drift", "exp_drift")                         # 用“漂移周期”的故障
# 页面上“指定变量”“各变量相对大小”两个框出现在哪些故障下（/api/faults 目录里列了这两个参数的故障）
SIM_VARS_FAULTS = ("mean_shift", "sd_scale", "variance_scale", "drift", "quad_drift", "exp_drift", "cyclic", "spike",
                   "mixture", "sawtooth", "meas_error", "sparse_shift", "sequential")
SIM_VD_FAULTS = ("mean_shift", "drift", "quad_drift", "exp_drift", "cyclic", "spike", "mixture", "sawtooth",
                 "sparse_shift", "sequential")


def _proc(a):
    return a.get("process") if isinstance(a.get("process"), dict) else {}


def _sim_dim(a) -> int:
    try:
        return int(_proc(a).get("dim") or 1)
    except (TypeError, ValueError):
        return 1


def _ft(a):
    f = a.get("fault") if isinstance(a.get("fault"), dict) else {}
    return f.get("type")


def _ft_is(*types):
    return lambda a: _ft(a) in types


SIM_PROCESS_PARAMS = [
    _p("process.model", "过程模型", "iid", kind="choice", choices={"iid": "独立同分布", "ar1": "AR(1) 自相关"}),
    _p("process.phi", "AR(1) 系数 φ", 0.5, hard=(-0.99, 0.99, True, True), warn=(-0.95, 0.95),
       when=lambda a: _proc(a).get("model") == "ar1"),
    _p("process.noise", "噪声分布", "normal", kind="choice",
       choices={"normal": "正态", "t": "t 分布", "gamma": "伽马", "lognormal": "对数正态"}),
    _p("process.df", "t 分布自由度", 5.0, hard=(2.1, 1000, True, True), when=lambda a: _proc(a).get("noise") == "t"),
    _p("process.gamma_shape", "伽马分布形状 k", 2.0, hard=(0.1, 1000, True, True),
       when=lambda a: _proc(a).get("noise") == "gamma"),
    _p("process.lognorm_sigma", "对数正态 σ", 0.5, hard=(0.05, 2, True, True),
       when=lambda a: _proc(a).get("noise") == "lognormal"),
    _p("process.dim", "变量个数 p", 1, kind="int", hard=(1, 20, True, True)),
    _p("process.corr", "相关系数 ρ", 0.5, hard=(-0.99, 0.99, True, True), when=lambda a: _sim_dim(a) > 1),
    _p("process.corr_type", "相关结构", "equi", kind="choice",
       choices={"equi": "等相关", "ar1": "递减相关（ρ 的 |i−j| 次方）"}, when=lambda a: _sim_dim(a) > 1),
    _p("process.shift_dir", "均值偏移方向", "first", kind="choice",
       choices={"first": "只移动第 1 个变量", "all": "所有变量同向移动"}, when=lambda a: _sim_dim(a) > 1),
]
SIM_FAULT_EXTRA = [
    _p("fault.drift_period", "漂移周期", 50, hard=(1, 1e5, True, True), when=_ft_is(*SIM_DRIFT)),
    _p("fault.period", "周期", 20, hard=(2, 1e5, True, True), when=_ft_is("cyclic")),
    _p("fault.spike_prob", "离群点每步出现概率", 0.05, hard=(0, 1, True, True), when=_ft_is("spike")),
    _p("fault.mix_prob", "来自偏移总体的概率", 0.5, hard=(0, 1, True, True), when=_ft_is("mixture")),
    _p("fault.phi_new", "新的 AR 系数", 0.5, hard=(-0.99, 0.99, True, True), when=_ft_is("ar_change")),
    _p("fault.shape_df", "t 分布自由度（故障后）", 3, hard=(2.1, 1000, True, True), when=_ft_is("shape_change")),
    _p("fault.corr_new", "新的相关系数", 0.0, hard=(-0.99, 0.99, True, True), when=_ft_is("corr_change")),
    _p("fault.seq_gap", "相邻变量间隔（步）", 20, kind="int", hard=(1, 1e5, True, True), when=_ft_is("sequential")),
    _p("fault.vars", "指定变量（0 起的下标）", kind="list", when=lambda a: False),
    _p("fault.var_deltas", "各变量相对大小", kind="list", when=lambda a: False),
]
SIM_TARGET = _p("target_arl0", "目标在控 ARL₀", 370, hard=(10, 2000, True, True), warn=(50, 2000))
SIM_SEED = _p("seed", "随机种子", 20261212, kind="int", hard=(0, 2 ** 31 - 1, True, True))

PATH_PARAMS = SIM_PROCESS_PARAMS + [
    _p("fault.type", "故障", "mean_shift", kind="choice", choices=SIM_FAULT_NAMES),
    _p("fault.delta", "偏移大小 δ（单位 σ）", 0.5, hard=(-10, 10, True, True), warn=(-5, 5),
       when=lambda a: _ft(a) not in SIM_NO_DELTA),
    _p("fault.tau", "故障从第几个点开始 τ", 100, kind="int", hard=(1, 10 ** 5, True, True),
       when=lambda a: _ft(a) != "none"),
] + SIM_FAULT_EXTRA + [
    _p("length", "序列长度", 300, kind="int", hard=(10, 5000, True, True)),
    SIM_TARGET, SIM_SEED,
]
# 页面刚打开时“4. 控制图”里的三张图（第一个预设场景）
SIM_DEFAULT_CHARTS = [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}]
# CUSUM 的快速初始响应 headstart（σ 单位）：基本 CUSUM 一栏没有这个框，只检查取值（见 drivable）
PATH_HEADSTART = _p("headstart", "CUSUM 快速初始响应", 0.0, hard=(0, 50, True, True))
PATH_CHART_PARAMS = {
    "ewma": [_p("lambda", "EWMA 平滑系数 λ", 0.1, hard=(0.01, 1, True, True), warn=(0.05, 0.3)),
             _p("limits", "EWMA 控制限", "steady", kind="choice", choices={"steady": "稳态限", "time": "时变限"})],
    "cusum": [_p("k", "CUSUM 参考值 k", 0.5, hard=(0, 5, True, True), warn=(0.2, 1.5))],
    "shewhart": [],
}

DATA_PARAMS = [
    _p("fault.type", "故障", "none", kind="choice", choices={k: FAULT_NAMES[k] for k in DATA_FAULTS}),
    _p("fault.delta", "偏移大小 δ（单位 σ）", 1.0, hard=(-1e6, 1e6, True, True), warn=(-5, 5),
       when=lambda a: (a.get("fault") or {}).get("type", "none") != "none"),
    _p("fault.tau", "故障从第几行开始 τ", 101, kind="int", hard=(1, 10 ** 7, True, True),
       when=lambda a: (a.get("fault") or {}).get("type", "none") != "none"),
    _p("length", "行数", 200, kind="int", hard=(10, 100000, True, True)),
    _p("mean", "均值", 0.0),
    _p("sd", "标准差", 1.0, hard=(0, 1e12, False, True)),
    _p("seed", "随机种子", 1, kind="int", hard=(0, 2 ** 31 - 1, True, True)),
    _p("name", "数据集名称", kind="text", when=lambda a: False),
]

PAGES: "OrderedDict[str, Dict[str, Any]]" = OrderedDict([
    ("control_chart", {"page": "cc", "title": "质量控制图", "api": "/api/stats/chart", "params": CC_PARAMS}),
    ("run_path_demo", {"page": "sim", "title": "单条路径与 ARL", "api": "job:path", "params": PATH_PARAMS}),
    ("simulate_dataset", {"page": "data", "title": "数据 · 生成模拟数据", "api": "/api/data/simulate",
                          "params": DATA_PARAMS}),
])
# 其余页面的参数清单在 page_specs/ 里（每组页面一个文件），格式见 page_specs/__init__.py
from .page_specs import load_specs  # noqa: E402

PAGES.update(load_specs())


def spec_apis(spec: Dict[str, Any]) -> Tuple[str, ...]:
    api = spec.get("api")
    return tuple(api) if isinstance(api, (list, tuple)) else (api,)


# 页面请求里能记下结果的接口（其余接口带了动作编号也不记）
CAPTURE_APIS = {a for sp in PAGES.values() for a in spec_apis(sp)}


class PageInputError(ValueError):
    """参数数学上没法算：不运行，原因交给 AI 转告用户。"""


# ---------------------------------------------------------------- 读写 "fault.delta" 这类带点的参数名
def _get(a: Dict[str, Any], name: str) -> Any:
    cur: Any = a
    for part in name.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _set(a: Dict[str, Any], name: str, value: Any) -> None:
    parts = name.split(".")
    cur = a
    for part in parts[:-1]:
        if not isinstance(cur.get(part), dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _check_value(p: Dict[str, Any], v: Any, where: str = "") -> Tuple[Any, Optional[str]]:
    """检查一个参数：返回 (规整后的值, 提醒)；没法算时抛 PageInputError。"""
    label = (where + p["label"]) if where else p["label"]
    kind = p["kind"]
    if kind in ("number", "int"):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            try:
                v = float(str(v).strip())
            except (TypeError, ValueError):
                raise PageInputError(f"{label}须为数字，收到的是“{v}”")
        if not math.isfinite(float(v)):
            raise PageInputError(f"{label}须为有限的数字")
        if kind == "int":
            if float(v) != int(float(v)):
                raise PageInputError(f"{label}须为整数，收到的是 {_fmt(v)}")
            v = int(float(v))
        hard = p.get("hard")
        if hard:
            lo, hi, lo_in, hi_in = hard
            bad_lo = lo is not None and (v < lo or (v == lo and not lo_in))
            bad_hi = hi is not None and (v > hi or (v == hi and not hi_in))
            if bad_lo or bad_hi:
                rng = ("[" if lo_in else "(") + _fmt(lo) + ", " + _fmt(hi) + ("]" if hi_in else ")")
                raise PageInputError(f"{label} = {_fmt(v)} 没法计算：取值须在 {rng} 内，这一步没有运行")
        warn = p.get("warn")
        if warn and (v < warn[0] or v > warn[1]):
            return v, f"{label} = {_fmt(v)} 超出常用范围 {_fmt(warn[0])}–{_fmt(warn[1])}，已照你的值运行"
        return v, None
    if kind == "choice":
        ch = p.get("choices") or {}
        if p["name"] == "rules" and isinstance(v, list):
            return v, None      # 规则编号列表：交给页面去勾（不在预设里时页面会说明）
        sv = str(v)
        if ch and sv not in ch:
            raise PageInputError(f"{label}没有“{sv}”这个选项（可选：{'、'.join(ch)}）")
        return sv, None
    return v, None


def resolve(tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """按页面参数清单补默认值并检查。返回 {params 完整参数, defaults_used [{name,label,value}], warnings [str]}。
    没法算时抛 PageInputError。args 是 AI 给的参数（视为用户说过的值）。"""
    spec = PAGES[tool]
    a = json.loads(json.dumps(args if isinstance(args, dict) else {}))   # 深拷贝，不改调用方的
    full: Dict[str, Any] = json.loads(json.dumps(a))
    used: List[Dict[str, Any]] = []
    warns: List[str] = []
    for p in spec["params"]:                       # 第一遍：不依赖别的设置的参数补默认值
        if _get(a, p["name"]) is None and p["default"] is not None and p["when"] is None:
            _set(full, p["name"], p["default"])
    for p in spec["params"]:                       # 只在某些设置下才用到的参数：用得到时才补
        if _get(a, p["name"]) is None and p["default"] is not None and p["when"] is not None and p["when"](full):
            _set(full, p["name"], p["default"])
    for p in spec["params"]:                       # 第二遍：when 依赖补好默认值以后的完整参数
        v = _get(a, p["name"])
        applies = p["when"] is None or p["when"](full)
        if v is None:
            if p["default"] is not None and applies:
                used.append({"name": p["name"], "label": p["label"], "value": _get(full, p["name"]),
                             "text": _choice_text(p, _get(full, p["name"]))})
            continue
        fixed, w = _check_value(p, v)
        _set(full, p["name"], fixed)
        if w and applies:
            warns.append(w)
    if tool == "run_path_demo":
        resolve_sim_extra(a, full, used, warns)
        full["charts"] = resolve_sim_charts(a.get("charts"), full, used, warns, default=SIM_DEFAULT_CHARTS)
    if tool == "control_chart" and full.get("chart") in CC_SUBGROUPED and not full.get("by") and full.get("size") is None:
        full["size"] = 5     # X̄ 图页面默认每 5 行一个子组
        used.append({"name": "size", "label": "子组大小（每几行一个子组）", "value": 5, "text": "5"})
    if tool == "simulate_dataset" and _get(full, "fault.type") == "none":
        full["fault"] = {"type": "none"}
    extra = spec.get("resolve_extra")
    if extra:
        extra(a, full, used, warns)
    return {"params": full, "defaults_used": used, "warnings": warns}


# ---------------------------------------------------------------- “单条路径与 ARL”页（仿真实验）：过程、故障、控制图
# run_path_demo 和 page_specs/g_sim.py 里的蒙特卡洛 ARL、估计参数 ARL、第一阶段样本量共用（页面上是同一组输入框）
def _lib_methods() -> Dict[str, Dict[str, Any]]:
    from . import api
    return {m["key"]: m for m in api.methods()["methods"]}


def _chart_text(c: Dict[str, Any]) -> str:
    t = c.get("type")
    if t == "ewma":
        return f"EWMA（λ={_fmt(c.get('lambda', 0.1))}）"
    if t == "cusum":
        return f"CUSUM（k={_fmt(c.get('k', 0.5))}）"
    if t == "shewhart":
        return "Shewhart"
    return str(c.get("method") or t)


def _lib_value(mp: Dict[str, Any], v: Any, label: str) -> Any:
    kind = mp.get("kind")
    if kind in ("float", "int"):
        q = _p(mp["name"], label, kind="int" if kind == "int" else "number",
               hard=(mp.get("lo") if mp.get("lo") is not None else -1e300,
                     mp.get("hi") if mp.get("hi") is not None else 1e300, not mp.get("lo_open"), not mp.get("hi_open")))
        return _check_value(q, v)[0]
    if kind == "bool":
        if not isinstance(v, bool):
            raise PageInputError(f"{label}须为是或否（true / false），收到的是“{v}”")
        return v
    if kind == "choice":
        ch = [str(x) for x in mp.get("choices") or []]
        if ch and str(v) not in ch:
            raise PageInputError(f"{label}没有“{v}”这个选项（可选：{'、'.join(ch)}）")
        return str(v)
    return str(v)


def resolve_sim_charts(raw: Any, full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str], *,
                       name: str = "charts", default: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """“4. 控制图”一栏的每张图：补页面默认值（λ、k、控制图库方法的参数）、检查取值。没法算时抛 PageInputError。"""
    dim, model = _sim_dim(full), _proc(full).get("model", "iid")
    quiet = False
    if raw is None or raw == []:
        if default is None:
            raise PageInputError("请给出要用的控制图")
        if dim > 1:
            raise PageInputError(f"{dim} 维过程要指定多元或机器学习控制图（页面默认的三张图都是单变量图）")
        raw, quiet = json.loads(json.dumps(default)), True
        used.append({"name": name, "label": "控制图", "value": raw, "text": "、".join(_chart_text(c) for c in raw)})
    if not isinstance(raw, list):
        raise PageInputError("控制图的设置须为一个列表")
    if len(raw) > 8:
        raise PageInputError(f"一次最多 8 张控制图，收到 {len(raw)} 张")
    out = []
    lib = None
    for i, c in enumerate(raw):
        if not isinstance(c, dict):
            raise PageInputError(f"第 {i + 1} 张控制图的设置格式不对")
        c = dict(c)
        ctype = str(c.get("type") or "")
        if ctype not in ("shewhart", "ewma", "cusum", "library"):
            raise PageInputError(f"第 {i + 1} 张控制图的类型须为 shewhart、ewma、cusum 或 library（控制图库里的方法），收到“{ctype}”")
        word = _chart_text(c) if ctype != "library" else str(c.get("method"))
        where = f"第 {i + 1} 张图（{word}）的" if len(raw) > 1 else ""
        if ctype == "library":
            from . import ai_tools
            c = ai_tools.fix_charts({"charts": [c]})["charts"][0]     # nn_custom 的 arch 给成 JSON 时换成规范文本
            lib = lib if lib is not None else _lib_methods()
            m = lib.get(str(c.get("method")))
            if m is None:
                raise PageInputError(f"控制图库里没有“{c.get('method')}”这个方法（可以先用 list_chart_methods 查看）")
            fam = m.get("family")
            prm = c.get("params") if c.get("params") is not None else {}
            if not isinstance(prm, dict):
                raise PageInputError(f"{where}方法参数须为一组 名字: 值")
            names = [mp["name"] for mp in m.get("params") or []]
            unknown = [k for k in prm if k not in names]
            if unknown:
                raise PageInputError(f"控制图库的 {c.get('method')} 没有参数 {'、'.join(unknown)}"
                                     + (f"（有：{'、'.join(names)}）" if names else "（这个方法没有可调参数）"))
            newp = {}
            for mp in m.get("params") or []:
                label = f"{where}{m.get('title') or c.get('method')}的{mp.get('label') or mp['name']}"
                v = prm.get(mp["name"])
                if v is None:
                    newp[mp["name"]] = mp.get("default")
                    if not quiet and mp.get("default") not in (None, ""):
                        used.append({"name": f"{name}[{i}].params.{mp['name']}", "label": label, "value": mp.get("default"),
                                     "text": _fmt(mp.get("default"))})
                else:
                    newp[mp["name"]] = _lib_value(mp, v, label)
            c["params"] = newp
            title = m.get("title") or c.get("method")
            if fam == "ml" and dim < int(m.get("min_dim") or 1):
                raise PageInputError(f"{title} 需要至少 {m.get('min_dim')} 个变量，现在 p = {dim}")
            if fam == "multivariate" and dim == 1:
                raise PageInputError(f"{title} 是多元控制图，变量个数 p 要设为 2 以上")
            if fam == "univariate" and dim > 1:
                raise PageInputError(f"{title} 是单变量控制图；{dim} 维过程请选多元或机器学习控制图")
        else:
            fam = "univariate"
            if c.get("limits") == "exact":
                c["limits"] = "time"          # 精确（时变）控制限：页面上叫“时变限”
            for p in PATH_CHART_PARAMS.get(ctype, []):
                if c.get(p["name"]) is None:
                    c[p["name"]] = p["default"]
                    if not quiet:
                        used.append({"name": f"{name}[{i}].{p['name']}", "label": where + p["label"], "value": p["default"],
                                     "text": _choice_text(p, p["default"])})
                else:
                    fixed, w = _check_value(p, c[p["name"]], where)
                    c[p["name"]] = fixed
                    if w:
                        warns.append(w)
            if c.get("headstart") is not None:
                if ctype != "cusum":
                    raise PageInputError("快速初始响应（headstart）只用于 CUSUM 图")
                c["headstart"] = _check_value(PATH_HEADSTART, c["headstart"], where)[0]
            if dim > 1:
                raise PageInputError(f"{_chart_text(c)} 是单变量控制图；{dim} 维过程请选多元或机器学习控制图")
        res = c.get("residual")
        if res is not None and not isinstance(res, bool):
            raise PageInputError(f"{where}残差图须为是或否（true / false）")
        if res:
            if model != "ar1":
                raise PageInputError("残差图只用于 AR(1) 过程（先把过程模型设为 AR(1)）")
            if fam != "univariate":
                raise PageInputError("残差图只用于单变量控制图")
        c["residual"] = bool(res)
        out.append(c)
    return out


def resolve_sim_extra(a: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    """过程与故障里互相牵连的检查和默认值（参数清单一项一项检查不了的）。"""
    dim = _sim_dim(full)
    if a.get("target_arl0") is None and "target_arl0" in full and dim > 1:
        full["target_arl0"] = 200          # 页面：多元过程默认目标 ARL₀ 200（sim.js syncTargetDefault）
        for u in used:
            if u["name"] == "target_arl0":
                u["value"], u["text"] = 200, "200（多元过程）"
    f = full.get("fault") if isinstance(full.get("fault"), dict) else {}
    ft = f.get("type")
    if ft in SIM_MV_ONLY and dim == 1:
        raise PageInputError(f"“{SIM_FAULT_NAMES[ft]}”故障只用于多元过程（变量个数 p ≥ 2）")
    vs = f.get("vars")
    if vs is not None:
        if ft not in SIM_VARS_FAULTS + ("corr_change",):
            raise PageInputError(f"“{SIM_FAULT_NAMES.get(ft, ft)}”故障不能只作用在指定变量上")
        if not isinstance(vs, list) or not vs or any(isinstance(x, bool) or not isinstance(x, (int, float)) or int(x) != x for x in vs):
            raise PageInputError("指定变量须为变量下标的列表（第 1 个变量的下标是 0）")
        vs = [int(x) for x in vs]
        if any(not 0 <= x < dim for x in vs):
            raise PageInputError(f"指定变量的下标须在 0–{dim - 1} 之间（共 {dim} 个变量，第 1 个变量的下标是 0）")
        if len(set(vs)) != len(vs):
            raise PageInputError("指定变量不能重复")
        f["vars"] = vs
    elif ft in ("sparse_shift", "sequential"):
        raise PageInputError(f"“{SIM_FAULT_NAMES[ft]}”故障需要指定至少一个变量（fault.vars）")
    vd = f.get("var_deltas")
    if vd is not None:
        if vs is None:
            raise PageInputError("给出各变量的偏移大小时，须同时指定是哪几个变量（fault.vars）")
        if not isinstance(vd, list) or len(vd) != len(vs):
            raise PageInputError(f"各变量偏移大小的个数须与指定变量的个数（{len(vs)} 个）相同")
        q = _p("var_deltas", "各变量的偏移大小", hard=(-10, 10, True, True))
        f["var_deltas"] = [_check_value(q, x)[0] for x in vd]


def sim_drivable(params: Dict[str, Any], page: str = "“单条路径与 ARL”页") -> Optional[str]:
    """过程、故障、控制图这几块页面填不了的情形（返回原因）。"""
    f = params.get("fault") if isinstance(params.get("fault"), dict) else {}
    if f.get("vars") is not None and f.get("type") not in SIM_VARS_FAULTS:
        return f"{page}在“{SIM_FAULT_NAMES.get(f.get('type'), f.get('type'))}”故障下没有“指定变量”这个输入框"
    if f.get("var_deltas") is not None and f.get("type") not in SIM_VD_FAULTS:
        return f"{page}在“{SIM_FAULT_NAMES.get(f.get('type'), f.get('type'))}”故障下没有“各变量相对大小”这个输入框"
    charts = params.get("charts") if isinstance(params.get("charts"), list) else \
        ([params["chart"]] if isinstance(params.get("chart"), dict) else [])
    for c in charts:
        if c.get("type") == "cusum" and c.get("headstart"):
            return (f"{page}的基本 CUSUM 一栏没有“快速初始响应”输入框（控制图库里的 CUSUM 有 headstart 参数，"
                    "要在页面上做请用 type=library、method=cusum）")
        if c.get("name"):
            return f"{page}没有给控制图起名字的输入框"
    return None



def _choice_text(p: Dict[str, Any], v: Any) -> str:
    ch = p.get("choices") or {}
    if p["kind"] == "choice" and str(v) in ch:
        return f"{ch[str(v)]}"
    return _fmt(v)


def drivable(tool: str, params: Dict[str, Any]) -> Optional[str]:
    """这组参数页面能不能自动填：能填返回 None，不能时返回原因（调用方改在后台算）。"""
    spec = PAGES.get(tool) or {}
    if spec.get("drivable"):
        return spec["drivable"](params)
    if tool not in ("control_chart", "run_path_demo", "simulate_dataset"):
        return None if tool in PAGES else "这个功能还没有接到页面上"
    if tool == "control_chart":
        if params.get("chart") not in CC_CHARTS:
            return f"“质量控制图”页还不能自动画 {params.get('chart')} 图"
        extra = set(params) - {"dataset", "chart", "column", "size", "by", "lam", "L", "k", "h", "fir", "span", "rules",
                               "limits_from", "phase1", "mu", "sigma", "exclude"}
        if extra:
            return "“质量控制图”页还不能自动填这些设置：" + "、".join(sorted(extra))
        if isinstance(params.get("rules"), list) or params.get("rule_params"):
            return "“质量控制图”页还不能自动勾自选规则"
        if not params.get("dataset") or not params.get("column"):
            return None   # 缺数据集 / 数据列：交给页面报“请选择”，和用户自己点一样
        return None
    if tool == "run_path_demo":
        why = sim_drivable(params)
        if why:
            return why
        if params.get("n_cal") is not None:
            return "“单条路径与 ARL”页没有“校准重复次数”这个输入框（页面上每张图按 2000 次校准）"
        return None
    if tool == "simulate_dataset":
        pr = params.get("process") or {}
        if any(pr.get(k) not in (None, v) for k, v in (("model", "iid"), ("noise", "normal"), ("dim", 1))):
            return "数据页的生成器只能自动填独立正态、单变量的过程"
        ft = _get(params, "fault.type") or "none"
        if ft not in DATA_FAULTS:
            return f"数据页的生成器没有“{FAULT_NAMES.get(ft, ft)}”这种故障"
        return None
    return "这个功能还没有接到页面上"


def catalog_text() -> str:
    """给 AI 的页面参数清单（系统提示里固定的一段：每次相同，服务端前缀缓存容易命中）。"""
    lines = ["\n\n页面操作（重要）：下面列出的功能会在控制台的页面上执行："
             "控制台切到对应页面、把参数填进页面上的输入框、点运行，图和结果留在那一页上，用户可以接着改参数再跑。规则：",
             "1. 用户说了的参数，原样传给工具（不要改成你觉得更好的值）；用户没说的参数不要传，控制台会用页面默认值补上，"
             "工具结果的 defaults_used 里列出补了哪些。",
             "2. 回答要短：一两句说做了什么、结果的关键数字（例如第几个点第一次报警），再用一句话说明用了哪些默认值"
             "（例如“你没指定 L，这次按 3 跑的”）；warnings 里有提醒时也转告一句。不要再列一遍工具已经显示在页面上的表格。",
             "3. 工具返回“没法计算、没有运行”时，直接告诉用户原因，请他换一个值；不要自己改值重试。",
             "4. 结果里 on_page 为 false 时，说明这一步是在后台算的（原因见 not_on_page），页面上没有这张图。",
             "各页面的参数（名字：页面上的叫法，默认值，建议范围）："]
    for tool, spec in PAGES.items():
        lines.append(f"- {tool}（“{spec['title']}”页）：" + "；".join(_param_line(p) for p in spec["params"]
                                                                if p["kind"] not in ("dataset", "column", "text")))
        if spec.get("catalog_note"):
            lines.append("  " + spec["catalog_note"])
        if tool == "run_path_demo":
            lines.append("  charts 里每张图：ewma 的 lambda 默认 0.1（建议 0.05–0.3）、limits 默认 steady（time 为时变限）；cusum 的 k 默认 0.5；"
                         "shewhart 无参数；type=library 用控制图库的方法（method、params，没给的参数用方法默认值）；residual=true 为残差图"
                         "（只用于 AR(1)）。没给 charts 时用页面默认的三张：Shewhart、EWMA（λ=0.1）、CUSUM（k=0.5）。"
                         "多元过程（process.dim ≥ 2）默认目标 ARL₀ 200，要用多元或机器学习控制图。h 由控制台按目标 ARL₀ 校准，不用给。"
                         "fault.vars 为变量下标（第 1 个变量是 0）。")
    return "\n".join(lines)


def _param_line(p: Dict[str, Any]) -> str:
    s = f"{p['name']}：{p['label']}"
    if p["default"] is not None:
        s += f"，默认 {_choice_text(p, p['default']) if p['kind'] == 'choice' else _fmt(p['default'])}"
    if p["kind"] == "choice" and p.get("choices") and p["name"] not in ("process.noise",):
        s += "（可选 " + "、".join(p["choices"]) + "）"
    if p.get("warn"):
        s += f"，建议 {_fmt(p['warn'][0])}–{_fmt(p['warn'][1])}"
    if p.get("hard"):
        lo, hi, lo_in, hi_in = p["hard"]
        s += f"，必须在 {'[' if lo_in else '('}{_fmt(lo)}, {_fmt(hi)}{']' if hi_in else ')'} 内"
    return s


# ====================================================================== 页面那一次计算的结果（按动作编号记下）
DRIVE_HEADER = "X-SPC-AI-Drive"
TAG: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("spc_ai_drive", default=None)
REQ_SESSION: "contextvars.ContextVar[Any]" = contextvars.ContextVar("spc_req_session", default=None)
_ID_OK = set("0123456789abcdef-")


def clean_tag(v: Any) -> Optional[str]:
    if not isinstance(v, str) or not (8 <= len(v) <= 64) or not set(v.lower()) <= _ID_OK:
        return None
    return v.lower()


class DriveState:
    def __init__(self):
        self.cond = threading.Condition()
        self.queue: "deque[Dict[str, Any]]" = deque()
        self.inflight: Dict[str, Dict[str, Any]] = {}
        self.done: Dict[str, Dict[str, Any]] = {}
        self.captured: "OrderedDict[str, List[Dict[str, Any]]]" = OrderedDict()
        self.pollers = 0
        self.last_poll = 0.0
        self.busy = threading.Lock()       # 同一时间只操作一个页面（两个 AI 同时点同一页会互相打乱）


STATE = resources.PerAccount.of(DriveState)
MAX_CAPTURED = 40


def capture(api: str, req: Dict[str, Any], result: Any) -> None:
    """页面请求处理完时调用（server.py / jobs.py）：带着动作编号的就记下这次的请求和结果。"""
    tag = TAG.get()
    if not tag or api not in CAPTURE_APIS or not isinstance(result, dict) or req.get("dry_run"):
        return
    st = STATE
    with st.cond:
        st.captured.setdefault(tag, []).append({"api": api, "request": req, "result": result, "time": time.time()})
        while len(st.captured) > MAX_CAPTURED:
            st.captured.popitem(last=False)
        st.cond.notify_all()


def window_open() -> bool:
    """有没有打开着的控制台窗口在等动作（正在等，或 30 秒内问过）。"""
    st = STATE
    return st.pollers > 0 or (time.time() - st.last_poll) < 30


# ---------------------------------------------------------------- 窗口这边：取动作、报告做完
POLL_MAX = 25.0


def next_action(req: Dict[str, Any]) -> Dict[str, Any]:
    try:
        wait = float(req.get("wait", 0))
    except (TypeError, ValueError):
        wait = 0.0
    wait = max(0.0, min(POLL_MAX, wait))
    sess = REQ_SESSION.get()
    if AGENT.token and AGENT.session is None and sess is not None:
        AGENT.session = sess      # 设了密码时：解锁后的窗口第一次来取动作，本机 AI 程序就用这个窗口的账号
    st = STATE
    deadline = time.time() + wait
    with st.cond:
        st.pollers += 1
        try:
            while True:
                st.last_poll = time.time()
                while st.queue:
                    act = st.queue.popleft()
                    if act.get("cancelled"):
                        continue
                    act["taken"] = time.time()
                    st.inflight[act["id"]] = act
                    return {"action": public_action(act)}
                left = deadline - time.time()
                if left <= 0:
                    return {"action": None}
                st.cond.wait(timeout=min(left, 5.0))
        finally:
            st.pollers -= 1
            st.last_poll = time.time()


def public_action(act: Dict[str, Any]) -> Dict[str, Any]:
    return {k: act[k] for k in ("id", "tool", "page", "title", "params", "args", "defaults_used", "warnings", "source")
            if k in act}


def action_done(req: Dict[str, Any]) -> Dict[str, Any]:
    aid = clean_tag(req.get("id"))
    if not aid:
        raise ValueError("缺少动作编号")
    st = STATE
    with st.cond:
        act = st.inflight.pop(aid, None)
        if act is None:
            return {"ok": False, "known": False}
        st.done[aid] = {"ok": req.get("ok") is True, "error": str(req.get("error") or "")[:500],
                        "unsupported": req.get("unsupported") is True, "filled": req.get("filled")}
        st.cond.notify_all()
    return {"ok": True, "known": True}


# ---------------------------------------------------------------- 调用方（AI 对话 / 本机程序）这边
class NotOnPage(Exception):
    """这一步不能在页面上做：调用方改在后台算，原因写进结果。"""


ACTION_TIMEOUT = 15 * 60       # 一个页面动作最多等多久（ARL 校准可能几分钟）
TAKE_TIMEOUT = 8.0             # 窗口多久没取走就当作窗口不在


def run_on_page(tool: str, args: Dict[str, Any], *, source: str = "chat",
                cancelled: Callable[[], bool] = lambda: False, prepared: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """在页面上执行一个页面工具，返回 {tool_result（交给 AI 的精简结果）, line（给用户看的一句话）, ...}。
    参数没法算时抛 PageInputError；页面做不了时抛 NotOnPage（调用方在后台算）。"""
    prep = prepared or resolve(tool, args)
    why = drivable(tool, prep["params"])
    if why:
        raise NotOnPage(why)
    if not window_open():
        raise NotOnPage("控制台窗口没有打开")
    spec = PAGES[tool]
    st = STATE
    if not st.busy.acquire(timeout=ACTION_TIMEOUT):
        raise NotOnPage("页面正被另一个操作占用")
    try:
        aid = str(uuid.uuid4())
        act = {"id": aid, "tool": tool, "page": spec["page"], "title": spec["title"], "params": prep["params"],
               "args": args, "defaults_used": prep["defaults_used"], "warnings": prep["warnings"], "source": source,
               "queued": time.time()}
        with st.cond:
            st.queue.append(act)
            st.cond.notify_all()
            t0 = time.time()
            while aid not in st.done:
                if cancelled():
                    act["cancelled"] = True
                    st.inflight.pop(aid, None)
                    raise _Cancelled()
                if "taken" not in act and time.time() - t0 > TAKE_TIMEOUT:
                    act["cancelled"] = True
                    raise NotOnPage("控制台窗口没有响应")
                if time.time() - t0 > ACTION_TIMEOUT:
                    act["cancelled"] = True
                    st.inflight.pop(aid, None)
                    raise NotOnPage("页面上等了太久还没算完")
                st.cond.wait(timeout=0.5)
            done = st.done.pop(aid)
            caps = st.captured.pop(aid, [])
        if done.get("unsupported"):
            raise NotOnPage(done.get("error") or "这一页没法自动填这组参数")
        if not done.get("ok"):
            # 页面上算的时候报错（和用户自己点一样的报错）：照原文交给 AI，不在后台重算
            msg = done.get("error") or "页面上没有算出结果"
            return {"tool_result": {"error": msg, "on_page": True, "page": spec["title"],
                                    "defaults_used": prep["defaults_used"], "warnings": prep["warnings"]},
                    "ok": False, "line": f"在“{spec['title']}”页没有算出结果（出错）：{msg}", "page": spec["page"],
                    "page_title": spec["title"], "defaults_used": prep["defaults_used"], "warnings": prep["warnings"]}
        apis = spec_apis(spec)
        cap = next((c for c in reversed(caps) if c["api"] in apis), None)
        if cap is None:
            raise NotOnPage("页面没有交回这一次的计算结果")
        bad = verify(tool, prep["params"], cap["request"])
        if bad:
            msg = "页面上实际用的设置和要求的不一样（" + "；".join(bad[:6]) + "），请看一下页面上的输入框"
            return {"tool_result": {"error": msg, "on_page": True, "page": spec["title"], "page_request": cap["request"],
                                    "defaults_used": prep["defaults_used"], "warnings": prep["warnings"]},
                    "ok": False, "line": f"在“{spec['title']}”页算了，但{msg}", "page": spec["page"],
                    "page_title": spec["title"], "defaults_used": prep["defaults_used"], "warnings": prep["warnings"]}
        res, line = summarize(tool, cap["request"], cap["result"])
        res.update({"on_page": True, "page": spec["title"], "defaults_used": prep["defaults_used"],
                    "warnings": prep["warnings"]})
        return {"tool_result": res, "ok": True, "line": line, "page": spec["page"], "page_title": spec["title"],
                "defaults_used": prep["defaults_used"], "warnings": prep["warnings"], "request": cap["request"]}
    finally:
        st.busy.release()


class _Cancelled(Exception):
    pass


Cancelled = _Cancelled


# ---------------------------------------------------------------- 结果 → 交给 AI 的精简结果 + 一句话
def _first_flag(r: Dict[str, Any]) -> Optional[Tuple[Any, str]]:
    best = None
    for p in r.get("panels") or []:
        fl = p.get("flagged") or []
        if fl:
            i = fl[0].get("i")
            if isinstance(i, int) and (best is None or i < best[0]):
                xs = p.get("x") or []
                best = (i, xs[i] if i < len(xs) else i + 1, p.get("zh") or p.get("key") or "")
    if best is None:
        return None
    return best[1], best[2]


def _flat(v: Any, pre: str = "") -> Dict[str, Any]:
    if isinstance(v, dict):
        out: Dict[str, Any] = {}
        for k, x in v.items():
            out.update(_flat(x, f"{pre}.{k}" if pre else str(k)))
        return out
    return {pre: v}


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b) if isinstance(a, bool) and isinstance(b, bool) else str(a) == str(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)), abs(float(b)))
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        try:
            return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)), abs(float(b)))
        except (TypeError, ValueError):
            return False
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) if not isinstance(x, dict) else _flat(x) == _flat(y) or
                                        all(_same(_flat(x)[k], _flat(y).get(k)) for k in _flat(x) if k in _flat(y))
                                        for x, y in zip(a, b))
    return str(a) == str(b)


def verify(tool: str, params: Dict[str, Any], req: Dict[str, Any]) -> List[str]:
    """页面实际发出的请求和要求的参数核对：同名（同一路径）的参数值要一样。返回不一样的项（空表示一致）。
    页面请求里没有的参数不核对（页面可能换了写法，各页的 check 函数自己核对）。"""
    spec = PAGES.get(tool) or {}
    if spec.get("check"):
        return list(spec["check"](params, req) or [])
    if tool in ("control_chart", "run_path_demo", "simulate_dataset"):
        return []      # 这三页在窗口里核对过
    skip = set(spec.get("no_check") or ())
    fr = _flat(req if isinstance(req, dict) else {})
    bad = []
    for k, v in _flat(params).items():
        if k in skip or v is None or k not in fr:
            continue
        if not _same(v, fr[k]):
            bad.append(f"{k} 要 {_fmt(v) if not isinstance(v, list) else v}，页面上是 {_fmt(fr[k]) if not isinstance(fr[k], list) else fr[k]}")
    return bad


def generic_summary(tool: str, req: Dict[str, Any], result: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """没有专门写法的页面：结果原样（交给 AI 前会去掉逐点数值、截短），一句话说在哪页做了什么、规则解读的结论。"""
    from . import assistant as A
    spec = PAGES[tool]
    res = dict(result) if isinstance(result, dict) else {"result": result}
    res["used_settings"] = req
    what = spec.get("what") or A.TOOL_TITLES.get(tool, tool)
    it = res.get("interpretation")
    head = ""
    if isinstance(it, dict):
        z = it.get("zh") if isinstance(it.get("zh"), dict) else it
        head = str((z or {}).get("headline") or (z or {}).get("summary") or "")
    line = f"在“{spec['title']}”页做了{what}" + (f"：{head}" if head else "")
    return res, line


def summarize(tool: str, req: Dict[str, Any], result: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    from . import assistant as A
    spec = PAGES.get(tool) or {}
    if spec.get("summarize"):
        return spec["summarize"](req, result)
    if tool not in ("control_chart", "run_path_demo", "simulate_dataset"):
        return generic_summary(tool, req, result)
    if tool == "control_chart":
        res = A.slim_chart(result)
        res["used_settings"] = {k: v for k, v in req.items() if k not in ("annotations",)}
        name = result.get("chart_name") or CC_CHARTS.get(str(req.get("chart")), str(req.get("chart")))
        if isinstance(name, dict):
            name = name.get("zh") or name.get("en") or str(req.get("chart"))
        bits = []
        if req.get("chart") == "ewma":
            bits = [f"λ={_fmt(req.get('lam'))}", f"L={_fmt(req.get('L'))}"]
        elif req.get("chart") == "cusum":
            bits = [f"k={_fmt(req.get('k'))}", f"h={_fmt(req.get('h'))}"]
        elif req.get("chart") == "ma":
            bits = [f"跨度 {_fmt(req.get('span'))}"]
        if req.get("size"):
            bits.append(f"子组 {req.get('size')}")
        ff = _first_flag(result)
        n = sum(int(p.get("n_flagged") or 0) for p in result.get("panels") or [])
        alarm = f"第 {ff[0]} 个点第一次报警，共 {n} 个报警点" if ff else "没有报警点"
        line = f"在“质量控制图”页画了 {name}" + (f"（{'，'.join(bits)}）" if bits else "") + f"：{alarm}"
        res["first_alarm_point"] = ff[0] if ff else None
        return res, line
    if tool == "run_path_demo":
        out = {"process": result.get("process"), "fault": result.get("fault"), "tau": result.get("tau"),
               "target_arl0": result.get("target_arl0"),
               "charts": [{"name": c.get("name"), "display": c.get("display"), "h": c.get("h"),
                           "first_alarm": c.get("first_alarm"), "n_alarms": len(c.get("alarms") or []), "alarms_first_20": (c.get("alarms") or [])[:20],
                           "calibration_arl0": c.get("calibration_arl0")} for c in result.get("charts") or []],
               "note": result.get("note"),
               "used_settings": {k: req.get(k) for k in ("process", "fault", "charts", "length", "seed", "target_arl0")}}
        parts = []
        tau = result.get("tau")
        for c in result.get("charts") or []:
            fa = c.get("first_alarm")
            nm = c.get("display") or c.get("name")      # 页面汇总表里的图名
            if not fa:
                parts.append(f"{nm} 没有报警")
            elif tau and fa < tau:
                parts.append(f"{nm} 第 {fa} 个点第一次报警（在故障开始之前，是误报）")
            else:
                parts.append(f"{nm} 第 {fa} 个点第一次报警" + (f"（故障开始后第 {fa - tau + 1} 个点）" if tau else ""))
        dim = result.get("dim") or 1
        line = (f"在“单条路径与 ARL”页按目标 ARL₀ {_fmt(result.get('target_arl0'))} 校准后跑了一条 {req.get('length')} 点的"
                + (f" {dim} 维" if dim > 1 else "") + "序列"
                + (f"（故障从第 {tau} 个点开始）" if tau else "") + "：" + "；".join(parts))
        return out, line
    if tool == "simulate_dataset":
        ds = result.get("dataset") or {}
        out = {"dataset": A._ds_brief(ds), "used_settings": {k: req.get(k) for k in ("fault", "length", "mean", "sd", "seed")}}
        f = req.get("fault") or {}
        ftxt = "无故障" if f.get("type", "none") == "none" else \
            f"{FAULT_NAMES.get(f.get('type'), f.get('type'))} {_fmt(f.get('delta'))}σ，从第 {f.get('tau')} 行开始"
        line = f"在“数据”页生成了数据集“{ds.get('name')}”（{ds.get('rows')} 行，{ftxt}）"
        return out, line
    raise KeyError(tool)


def defaults_text(used: List[Dict[str, Any]]) -> str:
    if not used:
        return ""
    return "没指定的参数按页面默认值：" + "，".join(f"{u['label']} {u['text']}" for u in used)


# ====================================================================== 第二种接入：本机程序（Claude Code / Codex）
AGENT_HEADER = "Authorization"
AGENT_FILE_NAME = "agent-access.json"
# 本机 AI 程序能用的：只读的查看功能 + 全部页面工具（page_specs 里 agent 为 False 的除外）。
# 删除数据、改设置、导入插件、填密钥不开放。
AGENT_READ_TOOLS = ("list_datasets", "preview_dataset", "list_chart_methods", "list_presets", "list_real_datasets",
                    "structure_catalog", "causal_templates", "nn_templates", "diagnosis_methods", "help_search", "spc_terms")
AGENT_TOOLS = AGENT_READ_TOOLS + tuple(t for t, sp in PAGES.items() if sp.get("agent", True))


class AgentAccess:
    def __init__(self):
        self.token: Optional[str] = None
        self.session: Any = None
        self.port: Optional[int] = None
        self.lock = threading.Lock()


AGENT = AgentAccess()       # 整个进程一份：令牌只认一个桌面窗口（单用户本机版）


def agent_file() -> Path:
    home = os.environ.get("SPC_LAB_HOME") or str(Path.home() / ".spc-lab")
    return Path(home) / AGENT_FILE_NAME


def _settings_file() -> Path:
    home = os.environ.get("SPC_LAB_HOME") or str(Path.home() / ".spc-lab")
    return Path(home) / "agent-settings.json"


def agent_enabled_setting() -> bool:
    try:
        return bool(json.loads(_settings_file().read_text("utf-8")).get("enabled"))
    except Exception:   # noqa: BLE001
        return False


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def agent_status() -> Dict[str, Any]:
    return {"enabled": AGENT.token is not None, "remember": agent_enabled_setting(), "file": str(agent_file()),
            "window_open": window_open(), "command": mcp_command()}


def mcp_command() -> List[str]:
    """本机程序启动工具接口用的命令（桌面版：程序自己加 --mcp；源码运行：python -m spc_lab.studio.mcp_server）。"""
    import sys
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mcp"]
    return [sys.executable, "-m", "spc_lab.studio.mcp_server"]


def agent_enable(port: Optional[int], session: Any, on: bool, remember: Optional[bool] = None) -> Dict[str, Any]:
    with AGENT.lock:
        if on:
            AGENT.token = secrets.token_urlsafe(32)
            AGENT.session = session
            AGENT.port = port
            _write_private(agent_file(), json.dumps({"port": port, "token": AGENT.token, "pid": os.getpid(),
                                                      "note": "SPC 科研控制台：本机 AI 程序访问令牌，控制台每次启动都会换"},
                                                     ensure_ascii=False))
        else:
            AGENT.token = AGENT.session = None
            try:
                agent_file().unlink()
            except OSError:
                pass
        if remember is not None:
            _write_private(_settings_file(), json.dumps({"enabled": bool(remember and on)}))
    return agent_status()


def agent_check(handler: Any) -> Tuple[bool, Any]:
    """本机程序的请求：Authorization: Bearer 令牌。返回 (是否通过, 绑定的会话)。"""
    tok = AGENT.token
    got = (handler.headers.get(AGENT_HEADER) or "").strip()
    if not tok or not got.lower().startswith("bearer "):
        return False, None
    if not hmac.compare_digest(got[7:].strip().encode(), tok.encode()):
        return False, None
    return True, AGENT.session


def agent_tools() -> List[Dict[str, Any]]:
    from . import assistant as A
    out = []
    for name, desc, schema, _fn in A.TOOLS:
        if name in AGENT_TOOLS:
            d = desc
            if name in PAGES:
                d += f"（在控制台的“{PAGES[name]['title']}”页上执行：填参数、点运行，图留在页面上）"
            out.append({"name": name, "description": d, "inputSchema": schema})
    return out


def agent_call(req: Dict[str, Any]) -> Dict[str, Any]:
    """本机程序调用一个工具：页面工具在页面上做，其余（列数据集等只读功能）照常执行。"""
    from . import assistant as A
    from . import auth
    if auth.login_required() and AGENT.session is None:
        return {"ok": False, "text": "控制台设了密码锁：请先在控制台窗口里输入密码解锁，再让我操作。"}
    name = str(req.get("tool") or "")
    args = req.get("args") or {}
    if name not in AGENT_TOOLS:
        return {"ok": False, "text": f"控制台没有开放“{name}”这个功能给本机 AI 程序"}
    if not isinstance(args, dict):
        return {"ok": False, "text": "参数须为 JSON 对象"}
    if name in PAGES:
        try:
            out = run_on_page(name, args, source="agent")
        except PageInputError as e:
            return {"ok": False, "text": str(e)}
        except NotOnPage as e:
            return {"ok": False, "text": f"没有在页面上运行：{e}。请先打开 SPC 科研控制台的窗口再试。"}
        res = out["tool_result"]
        lines = [out["line"]]
        dt = defaults_text(out["defaults_used"])
        if dt:
            lines.append(dt)
        lines.extend(out["warnings"])
        return {"ok": out["ok"], "text": "\n".join(lines) + "\n\n结果（JSON）：\n" + A.page_result_text(res)}
    ok, text = A.run_tool(name, args, raw_rows=False)
    return {"ok": ok, "text": text}
