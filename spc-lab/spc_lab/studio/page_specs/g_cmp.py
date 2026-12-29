"""AI 操作页面：仿真实验的几页（多图对比与故障定位、校准与偏移扫描、生成论文图）和控制图优化设计页。

三个仿真页共用“单条路径与 ARL”页的过程、故障和控制图设置（sim.js 的 base()、faultBase()），所以这里的过程、
故障、控制图参数清单三页共用；默认值是页面刚打开时的值（预设场景第一项“独立正态 · 均值小偏移”：
Shewhart、EWMA λ=0.1、CUSUM k=0.5，均值偏移，τ=100，目标 ARL₀ 370，种子 20261212）。
各页自己的输入框（偏移扫描的故障起点、网格；对比页的偏移量、精度；论文图的图种、精度）各有各的默认值，
都核对过 index.html / sweep.js / cmp.js / cmpopts.js / simfigs.js / opt.js。

窗口一侧见 static/pagedrive_cmp.js。
"""
from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Tuple

from .. import page_drive as PD          # 载入本文件时 page_drive 还没载完：用到时再取 PageInputError 等
from ..page_drive import _p

SIM_SEED = 20261212
PRESET_CHARTS = [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}]
NOISE = {"normal": "正态", "t": "t 分布", "gamma": "伽马", "lognormal": "对数正态"}
CHART_TYPES = ("shewhart", "ewma", "cusum", "library")
CHART_KEYS = {"type", "lambda", "limits", "k", "residual", "method", "params"}
PROC_KEYS = {"model", "phi", "noise", "df", "gamma_shape", "lognorm_sigma", "dim", "corr", "corr_type", "shift_dir"}
DRIFTS = ("drift", "quad_drift", "exp_drift")
CMP_SIZES = {"fast": (2000, 2000, 1000), "std": (5000, 5000, 3000), "fine": (20000, 20000, 10000)}   # cmp.js / sim.js SIZES
CMP_DELTAS = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0]   # 对比页偏移量框的默认（打开时取“单条路径与 ARL”页预设的偏移量）
CAUSAL_FAULTS = {"mean_shift": "均值偏移", "variance_scale": "方差放大", "drift": "渐进漂移", "cyclic": "周期扰动",
                 "spike": "随机尖峰"}
SF_FIGS = {"arl": "ARL₁ 与 SDRL 曲线", "heatmap": "ARL 热图", "tuning": "调参曲线", "rldist": "运行长度分布",
           "delay": "不同变点下的检测延迟", "calib": "ARL₀ 校准收敛", "mv": "多元按方向的 ARL 与贡献图"}
SF_DEFAULT = ["arl", "rldist", "delay", "calib"]     # simfigs.js DEFAULT_ON（另有“结果表”，只是 ARL 曲线的另一种显示）
OPT_METHODS = {"ga": "遗传算法", "pso": "粒子群", "sa": "模拟退火", "grid": "网格搜索", "bo": "贝叶斯优化",
               "ga_gp": "GP 代理辅助遗传算法", "pso_gp": "GP 代理辅助粒子群"}
OPT_DEFAULT_METHODS = ["ga", "pso", "sa", "grid", "bo"]     # 优化页默认勾选的（index.html）
OPT_ECON_DEFAULT = {"theta": 0.05, "delta": 2, "E": 0.0833, "T0": 0.0833, "T1": 1, "T2": 1, "C0": 10, "C1": 100,
                    "Y": 50, "W": 25, "a": 0.5, "b": 0.1, "gamma1": 1, "gamma2": 1}      # opt.js OPT_ECON_DEFAULT


def _err(text: str) -> Exception:
    return PD.PageInputError(text)


def _fmt(v: Any) -> str:
    return PD._fmt(v)


def _num_ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


# ====================================================================== 共用：过程、故障、控制图
def _proc(a):
    return a.get("process") if isinstance(a.get("process"), dict) else {}


def _ftype(a):
    return str((a.get("fault") or {}).get("type") or "")


def proc_params(when=None) -> List[Dict[str, Any]]:
    """“单条路径与 ARL”页“过程”面板的参数（默认值同 index.html 与预设第一项）。when：这一页什么时候用得到过程。"""
    w = when or (lambda a: True)
    return [
        _p("process.model", "过程模型", "iid", kind="choice", choices={"iid": "独立同分布", "ar1": "AR(1) 自相关"}, when=w),
        _p("process.phi", "AR(1) 系数 φ", 0.5, hard=(-0.99, 0.99, True, True), warn=(-0.95, 0.95),
           when=lambda a: w(a) and _proc(a).get("model") == "ar1"),
        _p("process.noise", "噪声分布", "normal", kind="choice", choices=NOISE, when=w),
        _p("process.df", "t 分布自由度", 5.0, hard=(2.1, 1000, True, True), warn=(3, 100),
           when=lambda a: w(a) and _proc(a).get("noise") == "t"),
        _p("process.gamma_shape", "伽马分布形状 k", 2.0, hard=(0.1, 1000, True, True),
           when=lambda a: w(a) and _proc(a).get("noise") == "gamma"),
        _p("process.lognorm_sigma", "对数正态 σ", 0.5, hard=(0.05, 2.0, True, True),
           when=lambda a: w(a) and _proc(a).get("noise") == "lognormal"),
        _p("process.dim", "变量个数 p", 1, kind="int", hard=(1, 20, True, True), when=w),
        _p("process.corr", "相关系数 ρ", 0.5, hard=(-0.99, 0.99, True, True), when=lambda a: w(a) and int(_proc(a).get("dim") or 1) > 1),
        _p("process.corr_type", "相关结构", "equi", kind="choice", choices={"equi": "等相关", "ar1": "递减相关"},
           when=lambda a: w(a) and int(_proc(a).get("dim") or 1) > 1),
        _p("process.shift_dir", "均值偏移方向", "first", kind="choice", choices={"first": "只移动第 1 个变量", "all": "所有变量同向移动"},
           when=lambda a: w(a) and int(_proc(a).get("dim") or 1) > 1),
    ]


def fault_params(tau_default: int, when=None, delta: bool = False) -> List[Dict[str, Any]]:
    """“单条路径与 ARL”页“故障”面板的参数。故障类型的可选项在 resolve 时按故障目录核对（目录在 api.py 里）。"""
    w = when or (lambda a: True)
    out = [
        _p("fault.type", "故障类型", "mean_shift", kind="choice", when=w),
        _p("fault.tau", "故障从第几个点开始 τ", tau_default, kind="int", hard=(1, 100000, True, True), when=w),
        _p("fault.drift_period", "漂移周期", 50, hard=(0, 1e9, False, True), when=lambda a: w(a) and _ftype(a) in DRIFTS),
    ]
    if delta:   # 论文图页会把“单条演示用的 δ”一起发出去（计算用不到，只在用户给了时才填）
        out.append(_p("fault.delta", "偏移大小 δ（单条演示用）", hard=(-1e6, 1e6, True, True), when=lambda a: False))
    return out


def target_param(when=None) -> Dict[str, Any]:
    return _p("target_arl0", "目标在控 ARL₀", None, hard=(10, 2000, True, True), warn=(50, 1000), when=when)


def seed_param(default: int = SIM_SEED, when=None) -> Dict[str, Any]:
    return _p("seed", "随机种子", default, kind="int", hard=(0, 2 ** 31 - 1, True, True), when=when)


def _fault_catalog() -> Dict[str, Dict[str, Any]]:
    from .. import api
    return {c["type"]: c for c in api.fault_catalog()}


def _methods() -> Dict[str, Dict[str, Any]]:
    from .. import api
    try:
        return {m["key"]: m for m in api.methods()["methods"]}
    except Exception:   # noqa: BLE001 —— 控制图库读不到时不核对库方法的参数
        return {}


def _chart_title(c: Dict[str, Any], lib: Dict[str, Dict[str, Any]]) -> str:
    t = c.get("type")
    if t == "library":
        m = lib.get(str(c.get("method")))
        return str((m or {}).get("title") or c.get("method"))
    return {"shewhart": "Shewhart", "ewma": "EWMA", "cusum": "CUSUM"}.get(str(t), str(t))


def _chart_text(c: Dict[str, Any], lib: Dict[str, Dict[str, Any]]) -> str:
    t = c.get("type")
    if t == "ewma":
        return f"EWMA（λ={_fmt(c.get('lambda'))}）"
    if t == "cusum":
        return f"CUSUM（k={_fmt(c.get('k'))}）"
    return _chart_title(c, lib)


def resolve_charts(a: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], warns: List[str]) -> None:
    """控制图列表：没给时用页面默认的三张图；每张图没给的参数补默认值（EWMA λ=0.1、稳态限，CUSUM k=0.5，
    控制图库方法的参数按库里的默认值），给了的检查取值。"""
    lib = _methods()
    charts = a.get("charts")
    whole = charts in (None, [])
    if whole:
        charts = copy.deepcopy(PRESET_CHARTS)
        used.append({"name": "charts", "label": "控制图", "value": charts,
                     "text": "、".join(_chart_text(c, lib) for c in charts) + "（页面预设的三张图）"})
    if not isinstance(charts, list):
        raise _err("控制图须为列表（每张图一组设置）")
    if len(charts) > 8:
        raise _err(f"一次最多比较 8 张控制图，这次有 {len(charts)} 张，没有运行")
    model = _get(full, "process.model") or "iid"
    out = []
    used_all = used
    used = [] if whole else used_all      # 整组用默认的三张图时，上面一条已写明，不再逐项列
    for i, c in enumerate(charts):
        if not isinstance(c, dict):
            raise _err(f"第 {i + 1} 张控制图的设置格式不对")
        c = copy.deepcopy(c)
        t = c.get("type")
        if t not in CHART_TYPES:
            raise _err(f"第 {i + 1} 张控制图的类型“{t}”不对（可选 shewhart、ewma、cusum，或控制图库方法 library）")
        where = f"第 {i + 1} 张图（{_chart_title(c, lib)}）的" if len(charts) > 1 else ""
        if t == "ewma":
            _one(c, "lambda", _p("lambda", "EWMA 平滑系数 λ", 0.1, hard=(0.01, 1, True, True), warn=(0.05, 0.3)), where, i, used, warns)
            _one(c, "limits", _p("limits", "EWMA 控制限", "steady", kind="choice", choices={"steady": "稳态限", "time": "时变限"}),
                 where, i, used, warns)
        if t == "cusum":
            _one(c, "k", _p("k", "CUSUM 参考值 k", 0.5, hard=(0, 5, True, True), warn=(0.2, 1.5)), where, i, used, warns)
        if c.get("residual") and model != "ar1":
            raise _err(f"第 {i + 1} 张图：残差图只用于 AR(1) 过程（过程模型是独立同分布），没有运行")
        if t == "library":
            m = lib.get(str(c.get("method")))
            if lib and m is None:
                raise _err(f"控制图库里没有“{c.get('method')}”这个方法，没有运行")
            params = c.get("params") or {}
            if not isinstance(params, dict):
                raise _err(f"第 {i + 1} 张图的参数须为一组“名字: 值”")
            if m is not None:
                spec = {q["name"]: q for q in m.get("params") or []}
                bad = [k for k in params if k not in spec]
                if bad:
                    raise _err(f"{where or '控制图'}方法“{m.get('title')}”没有参数 {'、'.join(bad)}"
                               f"（有：{'、'.join(spec) or '没有可调参数'}），没有运行")
                miss = []
                for name, q in spec.items():
                    if params.get(name) is None:
                        params[name] = q.get("default")
                        miss.append(f"{q.get('label') or name} {_fmt(q.get('default'))}")
                        continue
                    v = params[name]
                    if q.get("kind") in ("int", "float"):
                        if not _num_ok(v):
                            raise _err(f"{where}参数 {q.get('label') or name} 须为数字，收到的是“{v}”")
                        lo, hi = q.get("lo"), q.get("hi")
                        if (lo is not None and v < lo) or (hi is not None and v > hi):
                            raise _err(f"{where}参数 {q.get('label') or name} = {_fmt(v)} 没法计算：取值须在 [{_fmt(lo)}, {_fmt(hi)}] 内，"
                                       "这一步没有运行")
                        if q.get("kind") == "int" and float(v) != int(v):
                            raise _err(f"{where}参数 {q.get('label') or name} 须为整数，收到的是 {_fmt(v)}")
                if miss:
                    used.append({"name": f"charts[{i}].params", "label": f"{where or '控制图的'}其余参数", "value": None,
                                 "text": "、".join(miss)})
            c["params"] = params
        out.append(c)
    full["charts"] = out
    del used_all


def _one(c, key, p, where, i, used, warns):
    if c.get(key) is None:
        c[key] = p["default"]
        used.append({"name": f"charts[{i}].{key}", "label": where + p["label"], "value": p["default"],
                     "text": PD._choice_text(p, p["default"])})
    else:
        v, w = PD._check_value(p, c[key], where)
        c[key] = v
        if w:
            warns.append(w)


def _get(a, name):
    cur = a
    for part in name.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def resolve_fault(a: Dict[str, Any], full: Dict[str, Any], used: List[Dict[str, Any]], *, allow_none: bool) -> None:
    """故障类型按故障目录核对；目录里这种故障的附加参数（如周期扰动的周期）没给时补页面默认（目录里的缺省值）。"""
    f = full.get("fault")
    if not isinstance(f, dict):
        return
    cat = _fault_catalog()
    t = str(f.get("type") or "mean_shift")
    if t not in cat or (t == "none" and not allow_none):
        opts = "、".join(k for k in cat if allow_none or k != "none")
        if t == "none":
            raise _err("这一页需要一种故障类型（例如 mean_shift 均值偏移），“无故障”没法扫描或对比，没有运行")
        raise _err(f"故障类型没有“{t}”这个选项（可选：{opts}），没有运行")
    given = (a.get("fault") or {}) if isinstance(a.get("fault"), dict) else {}
    for u in used:
        if u["name"] == "fault.type":
            u["text"] = cat[t].get("name_zh") or t
    for q in cat[t]["params"]:
        k = q["key"]
        if k in ("delta", "tau", "drift_period") or q.get("default") is None:
            continue
        if given.get(k) is None:
            f[k] = q["default"]
            used.append({"name": f"fault.{k}", "label": q.get("label_zh") or k, "value": q["default"], "text": _fmt(q["default"])})


def resolve_target(full: Dict[str, Any], used: List[Dict[str, Any]], n_vars: int, label: str = "目标在控 ARL₀") -> None:
    if full.get("target_arl0") is None:
        v = 200 if n_vars > 1 else 370
        full["target_arl0"] = v
        used.append({"name": "target_arl0", "label": label, "value": v,
                     "text": f"{v}（{'多元' if n_vars > 1 else '单变量'}默认）"})


def sim_unsupported(params: Dict[str, Any], *, faults: bool = True) -> Optional[str]:
    """过程、故障、控制图里有页面上没有输入框的设置时，返回原因。"""
    pr = params.get("process") or {}
    extra = sorted(set(pr) - PROC_KEYS) if isinstance(pr, dict) else []
    if extra:
        return "“单条路径与 ARL”页的过程设置里没有这些项：" + "、".join(extra)
    for i, c in enumerate(params.get("charts") or []):
        bad = sorted(set(c) - CHART_KEYS)
        if bad:
            return f"“单条路径与 ARL”页的控制图一栏填不了第 {i + 1} 张图的 " + "、".join(bad) + "（例如快速初始响应 headstart、自定义名称）"
        if c.get("type") == "ewma" and c.get("limits") not in (None, "steady", "time"):
            return f"第 {i + 1} 张 EWMA 图的控制限只能选稳态限或时变限"
    if faults:
        f = params.get("fault") or {}
        cat = _fault_catalog()
        allowed = {"type", "tau", "delta", "deltas", "drift_period"} | {q["key"] for q in (cat.get(str(f.get("type"))) or {}).get("params", [])}
        bad = sorted(set(f) - allowed)
        if bad:
            return f"“单条路径与 ARL”页的“{f.get('type')}”故障没有这些输入框：" + "、".join(bad)
    return None


def _same_check(params: Dict[str, Any], req: Dict[str, Any], skip=()) -> List[str]:
    """页面请求和要求的参数按同名路径核对（同 page_drive.verify 的通用写法，可跳过几项另外核对）。"""
    fr = PD._flat(req if isinstance(req, dict) else {})
    bad = []
    for k, v in PD._flat(params).items():
        if v is None or k not in fr or any(k == s or k.startswith(s + ".") for s in skip):
            continue
        if not PD._same(v, fr[k]):
            bad.append(f"{k} 要 {v if isinstance(v, list) else _fmt(v)}，页面上是 {fr[k] if isinstance(fr[k], list) else _fmt(fr[k])}")
    return bad


def _num_list(v: Any, label: str, n_max: int, lo: float = -10, hi: float = 10) -> List[float]:
    if not isinstance(v, list) or not v:
        raise _err(f"{label}须为数字列表")
    if len(v) > n_max:
        raise _err(f"{label}最多 {n_max} 个，这次有 {len(v)} 个，没有运行")
    out = []
    for x in v:
        if not _num_ok(x):
            raise _err(f"{label}须为数字，收到的是“{x}”")
        if not lo <= float(x) <= hi:
            raise _err(f"{label} {_fmt(x)} 没法计算：须在 {_fmt(lo)} 到 {_fmt(hi)} 之间，这一步没有运行")
        out.append(float(x) if not float(x).is_integer() else (int(x) if isinstance(x, int) else float(x)))
    return out


def _name(x: Dict[str, Any]) -> str:
    return str(x.get("display") or x.get("name") or "")


def _near1(deltas: List[float]) -> int:
    return min(range(len(deltas)), key=lambda j: abs(float(deltas[j]) - 1.0)) if deltas else 0


def _v(v: Any, d: int = 3) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{d}g}" if abs(v) < 10 ** d else f"{v:.0f}"
    return str(v)


# ====================================================================== 校准与偏移扫描（arl_sweep）
SWEEP_METHODS = {"mc_bisect": "蒙特卡洛二分", "robbins_monro": "随机逼近（Robbins–Monro）", "markov_chain": "马尔可夫链（Brook–Evans）"}
SWEEP_PREC = {"fast": "快速", "std": "标准", "fine": "精细"}
SWEEP_PARAMS = (proc_params() + fault_params(1) + [
    target_param(),
    _p("rel_tol", "校准相对容差（比例，0.05 = 5%）", 0.05, hard=(0.001, 0.5, True, True), warn=(0.01, 0.1)),
    _p("method", "校准方法", "mc_bisect", kind="choice", choices=SWEEP_METHODS),
    _p("precision", "精度", "std", kind="choice", choices=SWEEP_PREC),
    _p("grid.start", "δ 起点", 0.0, hard=(-10, 10, True, True), when=lambda a: a.get("deltas") is None),
    _p("grid.stop", "δ 终点", 3.0, hard=(-10, 10, True, True), when=lambda a: a.get("deltas") is None),
    _p("grid.step", "δ 步长", 0.25, hard=(0.001, 20, True, True), when=lambda a: a.get("deltas") is None),
    _p("deltas", "偏移量列表", kind="list", when=lambda a: False),
    _p("steady", "τ > 1 时的口径", "conditional", kind="choice",
       choices={"conditional": "条件 CED（τ 前没有误报的运行）", "cyclic": "循环稳态（τ 前误报后重置继续）"},
       when=lambda a: int((a.get("fault") or {}).get("tau") or 1) > 1),
    seed_param(),
])


def _sweep_extra(a, full, used, warns):
    resolve_fault(a, full, used, allow_none=False)
    resolve_charts(a, full, used, warns)
    resolve_target(full, used, int(_get(full, "process.dim") or 1))
    if full.get("deltas") is not None:
        full["deltas"] = _num_list(full["deltas"], "偏移量", 40)
    g = full.get("grid") or {}
    if a.get("deltas") is None and g.get("stop") is not None and g.get("start") is not None and g["stop"] < g["start"]:
        raise _err("偏移网格的终点须不小于起点，没有运行")
    if a.get("deltas") is None and g:
        k = int(math.floor((g["stop"] - g["start"]) / g["step"] + 1e-9)) + 1
        if k > 40:
            raise _err(f"偏移网格最多 40 个点，现在是 {k} 个：请加大步长或缩小范围，没有运行")
    if full.get("steady") == "cyclic" and int(_get(full, "fault.tau") or 1) <= 1:
        raise _err("循环稳态需要故障起点 τ > 1（建议 τ ≥ 50），没有运行")


def sweep_grid(deltas: List[float]) -> Optional[Dict[str, float]]:
    """偏移量列表能不能写成页面上的“起点、终点、步长”（等间隔）；能就返回网格。δ = 0 的在控行两种写法都会自动加入。"""
    ds = sorted({round(float(d), 10) for d in deltas})
    if len(ds) == 1:
        return {"start": ds[0], "stop": ds[0], "step": 1.0}
    for cand in (ds, [d for d in ds if d != 0]):
        if len(cand) < 2:
            continue
        step = cand[1] - cand[0]
        if step > 0 and all(abs((cand[i + 1] - cand[i]) - step) < 1e-9 for i in range(len(cand) - 1)):
            return {"start": cand[0], "stop": cand[-1], "step": round(step, 10)}
    return None


def _sweep_drivable(p):
    why = sim_unsupported(p)
    if why:
        return why
    extra = [k for k in ("n_runs", "n_oc", "max_runs", "states", "tolerance") if p.get(k) is not None]
    if extra:
        return "“校准与偏移扫描”页没有 " + "、".join(extra) + " 的输入框（运行次数由“精度”三档决定）"
    if p.get("deltas") is not None and sweep_grid(p["deltas"]) is None:
        return "“校准与偏移扫描”页的偏移量只能填起点、终点和步长（等间隔），这组偏移量不是等间隔的"
    return None


def _sweep_deltas(req: Dict[str, Any]) -> List[float]:
    from .. import sweep
    try:
        return sweep._grid(req)
    except Exception:   # noqa: BLE001
        return []


def _sweep_check(p, req):
    bad = _same_check(p, req, skip=("deltas", "grid"))
    want, got = _sweep_deltas(p), _sweep_deltas(req)
    if len(want) != len(got) or any(abs(x - y) > 1e-9 for x, y in zip(want, got)):
        bad.append(f"偏移量要 {want}，页面上是 {got}")
    return bad


def _sweep_summary(req, r):
    charts = r.get("charts") or []
    key = {"ced": "ced", "steady_ced": "steady_ced"}.get(r.get("metric"), "arl")
    ds = r.get("deltas") or []
    out = {"target_arl0": r.get("target_arl0"), "method": r.get("method"), "precision": r.get("precision"),
           "metric": r.get("metric"), "tau": r.get("tau"), "fault_type": r.get("fault_type"), "deltas": ds,
           "charts": [{"name": _name(c), "h": c.get("h"), "validated_arl0": (c.get("calibration") or {}).get("arl0"),
                       "validated_arl0_se": (c.get("calibration") or {}).get("arl0_se"),
                       "passed": (c.get("calibration") or {}).get("passed", (c.get("calibration") or {}).get("within_tolerance")),
                       "rows": [{"delta": x.get("delta"), key: x.get(key), "se": x.get({"arl": "se", "ced": "ced_se",
                                                                                        "steady_ced": "steady_ced_se"}[key])}
                                for x in c.get("rows") or []]} for c in charts],
           "best": r.get("best"), "failed": r.get("failed"), "seconds": r.get("seconds"),
           "used_settings": {k: req.get(k) for k in ("process", "charts", "fault", "target_arl0", "rel_tol", "method", "precision",
                                                     "steady", "grid", "deltas", "seed")}}
    by_name = {c.get("name"): _name(c) for c in charts}
    cal = []
    for c in charts:
        cb = c.get("calibration") or {}
        ok = cb.get("passed", cb.get("within_tolerance"))
        cal.append(f"{_name(c)} h={_v(c.get('h'), 4)}、验证 ARL₀ {_v(cb.get('arl0'), 4)}{'（通过）' if ok else '（未通过）'}")
    j = _near1([d for d in ds])
    nz = [i for i, d in enumerate(ds) if d != 0]
    if nz:
        j = min(nz, key=lambda i: abs(ds[i] - 1.0))
    best = (r.get("best") or [{}] * len(ds))[j] if ds else {}
    word = {"arl": "ARL", "ced": "CED", "steady_ced": "稳态延迟"}[key]
    fast = ""
    if ds and best.get("best"):
        val = next((x.get(key) for c in charts if c.get("name") == best["best"] for x in c.get("rows") or []
                    if x.get("delta") == ds[j]), None)
        ties = [by_name.get(t, t) for t in best.get("ties") or []]
        fast = f"；δ={_fmt(ds[j])} 时 {word} 最小的是 {by_name.get(best['best'], best['best'])}（{_v(val)}）" + \
               (f"，与 {'、'.join(ties)} 差别在误差内" if ties else "")
    line = (f"在“校准与偏移扫描”页把 {len(charts)} 张图校准到 ARL₀ {_fmt(r.get('target_arl0'))}"
            f"（{SWEEP_METHODS.get(r.get('method'), r.get('method'))}，{SWEEP_PREC.get(r.get('precision'), r.get('precision'))}精度）："
            + "；".join(cal) + f"；扫描了 {len([d for d in ds if d != 0])} 个偏移"
            + (f"（故障从第 {r.get('tau')} 个点开始，指标 {word}）" if (r.get("tau") or 1) > 1 else "") + fast)
    if r.get("failed"):
        line += f"；{len(r['failed'])} 张图没有完成"
    return out, line


# ====================================================================== 多图对比与故障定位（compare_charts）
def _mode(a):
    return a.get("mode") or "simulation"


def _is_sim(a):
    return _mode(a) == "simulation" and not a.get("causal")


def _is_causal(a):
    return _mode(a) == "simulation" and bool(a.get("causal"))


def _is_lab(a):
    return _mode(a) == "labeled"


def _is_mc(a):
    return _mode(a) == "simulation"


def _cfault(a):
    return str((a.get("fault") or {}).get("type") or "mean_shift")


CMP_PARAMS = ([_p("mode", "对比方式", "simulation", kind="choice",
                  choices={"simulation": "蒙特卡洛模拟", "labeled": "带故障标签的数据集"})]
              + proc_params(_is_sim) + fault_params(100, _is_sim) + [
    # 因果模型当作过程（对比页“模拟用的过程”选“因果数据设计的因果模型”）
    _p("causal.text", "因果模型（结构方程）", kind="text", when=lambda a: False),
    _p("causal.columns", "监控的变量", kind="list", when=lambda a: False),
    _p("fault.root", "故障加在哪个变量上（根因）", kind="text", when=lambda a: False),
    _p("fault.mode", "故障方式", "propagate", kind="choice",
       choices={"propagate": "过程故障（沿方程传到下游）", "sensor": "传感器故障（只改这个变量的观测值）"}, when=_is_causal),
    _p("fault.tau", "故障从第几个点开始 τ", 1, kind="int", hard=(1, 100000, True, True), when=_is_causal),
    _p("fault.period", "漂移 / 周期的长度（点）", 50, hard=(0, 1e9, False, True),
       when=lambda a: _is_causal(a) and _cfault(a) in ("drift", "cyclic")),
    _p("fault.deltas", "偏移量", kind="list", when=_is_mc),
    _p("window", "检出窗口（故障后几个点内算检出）", 10, kind="int", hard=(1, 10000, True, True), when=_is_mc),
    _p("n_cal", "校准重复次数", 2000, kind="int", hard=(200, 20000, True, True), when=_is_mc),
    _p("n_val", "验证重复次数", 2000, kind="int", hard=(200, 20000, True, True), when=_is_mc),
    _p("n_oc", "每个偏移的重复次数", 1000, kind="int", hard=(100, 20000, True, True), when=_is_mc),
    _p("n_loc", "故障定位用的路径数", 100, kind="int", hard=(0, 1000, True, True),
       when=lambda a: _is_causal(a) or (_is_sim(a) and int(_proc(a).get("dim") or 1) > 1)),
    _p("loc_method", "定位方法", "conditional", kind="choice",
       choices={"conditional": "条件标准化", "marginal": "只看各变量自己", "network": "网络变量贡献"},
       when=lambda a: _is_causal(a) or (_is_sim(a) and int(_proc(a).get("dim") or 1) > 1)),
    # 带故障标签的数据集
    _p("dataset", "数据集", kind="dataset"),
    _p("columns", "监控的数值列", kind="column", when=lambda a: False),
    _p("label", "故障标签列", kind="column", when=lambda a: False),
    _p("normal", "代表“正常”的取值", kind="text", when=lambda a: False),
    _p("phase1", "第一阶段行数", kind="int", hard=(2, 10 ** 7, True, True), when=lambda a: False),
    _p("cause_column", "故障变量列", kind="column", when=lambda a: False),
    _p("calibration", "控制限校准", "simulated", kind="choice",
       choices={"simulated": "按目标 ARL₀ 蒙特卡洛校准", "empirical": "从第一阶段数据重抽样（自助法）",
                "reference": "用样本外参考数据重抽样"}, when=_is_lab),
    _p("block", "重抽样平均块长", 1, hard=(1, 1e7, True, True), when=lambda a: _is_lab(a) and a.get("calibration") not in (None, "simulated")),
    _p("restart_phase2", "监控从第一阶段之后重新开始", False, kind="bool", when=_is_lab),
    target_param(), seed_param(),
])


def _cmp_extra(a, full, used, warns):
    mode = _mode(full)
    if mode == "labeled":
        cols = full.get("columns")
        if not isinstance(cols, list) or not cols or not all(isinstance(c, str) for c in cols):
            raise _err("带标签对比要给监控的数值列 columns（列名列表），没有运行")
        if not full.get("label"):
            raise _err("带标签对比要给故障标签列 label，没有运行")
        if full["label"] in cols:
            raise _err("故障标签列也在监控列里：同一列不能既当标签又当监控变量，没有运行")
        if full.get("cause_column") and full["cause_column"] in cols:
            raise _err("故障变量列也在监控列里，没有运行")
        ref = full.get("reference")
        if isinstance(ref, dict):      # 页面上参考数据的两项设置有默认值（cmpRefStd、cmpRefNormal）
            for k, v, lab, txt in (("standardize", "own", "参考数据怎么标准化", "各份用自己的均值和协方差"),
                                   ("normal_only", True, "参考数据只用标为正常的行", "是")):
                if ref.get(k) is None:
                    ref[k] = v
                    used.append({"name": f"reference.{k}", "label": lab, "value": v, "text": txt})
        dr = full.get("drift")
        if isinstance(dr, dict):       # 慢漂移补偿三项的默认值（cmpDriftT、cmpDriftG、cmpDriftC）
            if not dr.get("columns"):
                raise _err("慢漂移补偿要给要补偿的列 drift.columns，没有运行")
            if any(c not in cols for c in dr["columns"]):
                raise _err("要补偿的列须也在监控列里，没有运行")
            for k, v, lab in (("time_constant", 300, "慢基线时间常数"), ("guard", 60, "保护期"), ("clip", 3, "截断（第一阶段标准差的倍数）")):
                if dr.get(k) is None:
                    dr[k] = v
                    used.append({"name": f"drift.{k}", "label": lab, "value": v, "text": _fmt(v)})
        resolve_charts(a, full, used, warns)
        resolve_target(full, used, len(cols))
        return
    if full.get("causal"):
        c = full["causal"]
        if not isinstance(c, dict) or not str(c.get("text") or "").strip():
            raise _err("因果模型过程要给结构方程 causal.text，没有运行")
        n = None
        if c.get("columns") is not None:
            if not isinstance(c["columns"], list) or not c["columns"]:
                raise _err("因果模型的监控变量 causal.columns 须为变量名列表")
            n = len(c["columns"])
        else:
            try:
                from ...engine import causal
                n = len(causal.parse_text(str(c["text"])).names)
            except Exception:   # noqa: BLE001 —— 结构方程有错时交给页面报（和用户自己点一样）
                n = 1
        f = full.setdefault("fault", {})
        t = str(f.get("type") or "mean_shift")
        if t not in CAUSAL_FAULTS:
            raise _err(f"因果模型过程的故障类型没有“{t}”（可选：{'、'.join(CAUSAL_FAULTS)}），没有运行")
        if (a.get("fault") or {}).get("type") is None:
            f["type"] = "mean_shift"
            used.append({"name": "fault.type", "label": "故障类型", "value": "mean_shift", "text": "均值偏移"})
        roots = f.get("root")
        if roots is not None and not (isinstance(roots, str) or (isinstance(roots, list) and roots and
                                                                 all(isinstance(x, str) for x in roots))):
            raise _err("根因变量 fault.root 须为变量名或变量名列表")
        _deltas_default(a, full, used)
        resolve_charts(a, full, used, warns)
        resolve_target(full, used, n)
        return
    resolve_fault(a, full, used, allow_none=False)
    _deltas_default(a, full, used)
    resolve_charts(a, full, used, warns)
    resolve_target(full, used, int(_get(full, "process.dim") or 1))


def _deltas_default(a, full, used):
    f = full.setdefault("fault", {})
    if (a.get("fault") or {}).get("deltas") is None:
        f["deltas"] = list(CMP_DELTAS)
        used.append({"name": "fault.deltas", "label": "偏移量", "value": f["deltas"], "text": ", ".join(_fmt(d) for d in CMP_DELTAS)})
    else:
        f["deltas"] = _num_list(f["deltas"], "偏移量", 12, -1e6, 1e6)


def _cmp_drivable(p):
    mode = _mode(p)
    if mode == "labeled":
        if p.get("n_cal") is not None:
            return "带标签对比页没有“校准重复次数”的输入框（页面按 2000 次校准）"
        why = sim_unsupported(p, faults=False)
        if why:
            return why
        ref = p.get("reference")
        if ref is not None:
            if not isinstance(ref, dict) or set(ref) - {"datasets", "rows", "standardize", "normal_only", "others"}:
                return "对比页的样本外参考数据只能填数据集、行范围、标准化方式、只用正常行和“取自其余各试验”"
            if ref.get("others") not in (None, False, "p1", "oos"):
                return "“参考数据取自其余各试验”只能取第一阶段（p1）或第一阶段之后、故障之前的正常数据（oos）"
            if p.get("calibration") != "reference":
                return "给了样本外参考数据，但控制限校准不是“用样本外参考数据重抽样”：页面上参考数据只在这一项下才用"
        dr = p.get("drift")
        if dr is not None and (not isinstance(dr, dict) or set(dr) - {"columns", "time_constant", "guard", "clip"}):
            return "对比页的慢漂移补偿只能填列、时间常数、保护期和截断"
        b = p.get("batch")
        if b is not None and (not isinstance(b, dict) or set(b) - {"datasets"}):
            return "对比页的“一起评价的其他试验”只能选数据集"
        return None
    sizes = (p.get("n_cal"), p.get("n_val"), p.get("n_oc"))
    if sizes not in CMP_SIZES.values():
        return ("对比页的重复次数只有三档（快速 2000/2000/1000、标准 5000/5000/3000、精细 20000/20000/10000），"
                f"这次要的是 {sizes[0]}/{sizes[1]}/{sizes[2]}")
    if p.get("control_variate"):
        return "对比页没有“控制变量法调整”的选项"
    if p.get("causal"):
        c = p["causal"]
        extra = sorted(set(c) - {"text", "columns"})
        if extra:
            return "对比页的因果模型设置里没有 " + "、".join(extra) + " 的输入框"
        f = p.get("fault") or {}
        extra = sorted(set(f) - {"type", "root", "mode", "tau", "deltas", "period"})
        if extra:
            return "对比页的因果模型故障设置里没有 " + "、".join(extra) + " 的输入框（例如随机尖峰的出现概率）"
        return sim_unsupported(p, faults=False)
    return sim_unsupported(p)


def _norm_text(t: Any) -> str:
    return "\n".join(x.strip() for x in str(t or "").replace("\r", "").split("\n") if x.strip())


def _set_eq(a: Any, b: Any) -> bool:
    return sorted(map(str, a or [])) == sorted(map(str, b or []))


def _cmp_check(p, req):
    """列的先后由页面上的选项顺序决定（和用户在多选框里选的一样），按集合核对；因果模型的文字不计空白。"""
    if _mode(p) == "labeled":
        bad = _same_check(p, req, skip=("columns", "reference", "batch", "drift"))
        if not _set_eq(p.get("columns"), req.get("columns")):
            bad.append(f"监控列要 {p.get('columns')}，页面上是 {req.get('columns')}")
        for k in ("reference", "batch", "drift"):
            want, got = p.get(k), req.get(k)
            if not want:
                if got:
                    bad.append(f"{k} 没要，页面上有 {got}")
                continue
            got = got or {}
            bad += _same_check({k: {x: v for x, v in want.items() if x not in ("datasets", "columns")}}, {k: got})
            for lk in ("datasets", "columns"):
                if want.get(lk) is not None and not _set_eq(want[lk], got.get(lk)):
                    bad.append(f"{k}.{lk} 要 {want[lk]}，页面上是 {got.get(lk)}")
        return bad
    bad = _same_check(p, req, skip=("fault.root", "causal"))
    if p.get("causal"):
        c, rc = p["causal"], req.get("causal") or {}
        if _norm_text(c.get("text")) != _norm_text(rc.get("text")):
            bad.append("因果模型的结构方程和页面上载入的不一样")
        if c.get("columns") is not None and not _set_eq(c["columns"], rc.get("columns")):
            bad.append(f"监控变量要 {c['columns']}，页面上是 {rc.get('columns')}")
        if (p.get("fault") or {}).get("root") is not None:
            want = p["fault"]["root"] if isinstance(p["fault"]["root"], list) else [p["fault"]["root"]]
            got = (req.get("fault") or {}).get("root")
            got = got if isinstance(got, list) else [got]
            if not _set_eq(want, got):
                bad.append(f"根因变量要 {'、'.join(want)}，页面上是 {'、'.join(map(str, got))}")
    return bad


STATUS = {"ok": "达标", "imprecise": "精度不足", "off_target": "偏离目标"}


def _cmp_summary(req, r):
    mode = r.get("mode")
    if mode == "simulation":
        return _cmp_sim_summary(req, r)
    return _cmp_lab_summary(req, r)


def _cmp_sim_summary(req, r):
    res = r.get("results") or []
    key = r.get("metric") or "arl"
    word = "CED" if key == "ced" else "ARL₁"
    deltas = [o.get("delta") for o in (res[0].get("oc") if res else [])]
    names = {x.get("name"): _name(x) for x in res}
    out = {"mode": "simulation", "target_arl0": r.get("target_arl0"), "tau": r.get("tau"), "metric": key, "window": r.get("window"),
           "fault_type": r.get("fault_type"), "sizes": r.get("sizes"),
           "results": [{"name": _name(x), "h": x.get("h"), "arl0": x.get("arl0"), "arl0_mcse": x.get("arl0_mcse"),
                        "status": x.get("status"),
                        "oc": [{"delta": o.get("delta"), key: o.get(key), "mcse": o.get("ced_mcse" if key == "ced" else "mcse"),
                                "detect_rate": o.get("detect_rate")} for o in x.get("oc") or []]} for x in res],
           "best": [{"delta": b.get("delta"), "best": names.get(b.get("best"), b.get("best")),
                     "ties": [names.get(t, t) for t in b.get("ties") or []]} for b in r.get("best") or []],
           "failed": r.get("failed"),
           "used_settings": {k: req.get(k) for k in ("process", "causal", "charts", "fault", "target_arl0", "seed", "n_cal",
                                                     "n_val", "n_oc", "window", "n_loc", "loc_method")}}
    if r.get("localization"):
        loc = r["localization"]
        out["localization"] = {"true_vars": loc.get("true_vars"), "true_names": loc.get("true_names"),
                               "by_delta": [{"delta": d.get("delta"), "accuracy": [c.get("accuracy") for c in d.get("charts") or []]}
                                            for d in loc.get("by_delta") or []]}
    if req.get("causal"):
        rt = (req.get("fault") or {}).get("root")
        proc = f"因果模型（监控 {'、'.join((req.get('causal') or {}).get('columns') or [])}，故障加在 {'、'.join(rt) if isinstance(rt, list) else rt} 上）"
    else:
        proc = ""
    ic = "、".join(f"{_name(x)} {_v(x.get('arl0'), 4)}" + ("" if x.get("status") == "ok" else f"（{STATUS.get(x.get('status'), x.get('status'))}）")
                   for x in res)
    j = _near1(deltas)
    fast = []
    for i, b in enumerate(r.get("best") or []):
        if len(deltas) > 4 and i != j:
            continue
        if not b.get("best"):
            fast.append(f"δ={_fmt(b.get('delta'))} 没有可比的图")
            continue
        val = next((o.get(key) for x in res if x.get("name") == b["best"] for o in x.get("oc") or [] if o.get("delta") == b.get("delta")), None)
        ties = [names.get(t, t) for t in b.get("ties") or []]
        fast.append(f"δ={_fmt(b.get('delta'))} 时最快的是 {names.get(b['best'], b['best'])}（{word} {_v(val)}）"
                    + (f"，与 {'、'.join(ties)} 差别不显著" if ties else ""))
    line = (f"在“多图对比与故障定位”页用蒙特卡洛对比了 {len(res)} 张图" + (f"，过程是{proc}" if proc else "")
            + f"（目标 ARL₀ {_fmt(r.get('target_arl0'))}" + (f"，故障从第 {r.get('tau')} 个点开始，指标 CED" if (r.get("tau") or 1) > 1 else "")
            + f"）：验证 ARL₀ {ic}；" + "；".join(fast))
    if r.get("failed"):
        line += f"；{len(r['failed'])} 张图没有完成"
    return out, line


def _cmp_lab_summary(req, r):
    res = r.get("results") or []
    batch = r.get("mode") == "labeled_batch"
    out = {"mode": r.get("mode"), "dataset": r.get("dataset"), "columns": r.get("columns"), "label": r.get("label"),
           "phase1": r.get("phase1"), "n_segments": r.get("n_segments"), "target_arl0": r.get("target_arl0"),
           "results": [{k: x.get(k) for k in ("h", "calibration_arl0", "calibration_status", "segments_detected", "n_segments",
                                               "mean_delay", "median_delay", "false_alarms", "false_alarm_rate", "empirical_arl0",
                                               "trials", "mean_rank", "off_target") if k in x} | {"name": _name(x)}
                       for x in res],
           "used_settings": {k: req.get(k) for k in ("dataset", "columns", "label", "normal", "phase1", "cause_column",
                                                     "calibration", "block", "reference", "drift", "restart_phase2", "batch",
                                                     "charts", "target_arl0", "seed")}}
    if batch:
        out["n_trials"], out["n_done"] = r.get("n_trials"), r.get("n_done")
    parts = []
    for x in res:
        s = f"{_name(x)} 检出 {x.get('segments_detected')}/{x.get('n_segments')} 段"
        if x.get("mean_delay") is not None:
            s += f"、平均延迟 {_v(x.get('mean_delay'))}"
        if batch:
            s += f"、平均排名 {_v(x.get('mean_rank'))}" if x.get("mean_rank") is not None else ""
        else:
            s += f"、误报 {x.get('false_alarms')} 次"
            if x.get("calibration_status") not in (None, "ok"):
                s += "（没校准到目标 ARL₀，不参与排名）"
        parts.append(s)
    where = (f"{r.get('n_done')}/{r.get('n_trials')} 个试验" if batch else
             f"数据集“{r.get('dataset')}”（第一阶段 {r.get('phase1')} 行，{r.get('n_segments')} 段故障）")
    extra = f"，故障变量列 {req.get('cause_column')}" if req.get("cause_column") else ""
    line = (f"在“多图对比与故障定位”页用带故障标签的{where}对比了 {len(res)} 张图（目标 ARL₀ {_fmt(req.get('target_arl0'))}{extra}）："
            + "；".join(parts))
    return out, line


# ====================================================================== 生成论文图（sim_figures）
def _figs(a):
    f = a.get("figures")
    return f if isinstance(f, list) and f else SF_DEFAULT


SF_PARAMS = (proc_params() + fault_params(100, delta=True) + [
    _p("figures", "要做的图", kind="list", when=lambda a: False),
    target_param(), seed_param(),
    _p("precision", "作图精度", "fast", kind="choice", choices={"fast": "快速", "std": "标准", "fine": "精细"}),
    _p("deltas", "偏移量（空着用默认）", kind="list", when=lambda a: False),
    _p("heatmap.mode", "热图的两个参数", "lambda_delta", kind="choice",
       choices={"lambda_delta": "EWMA：λ × 偏移量 δ", "k_delta": "CUSUM：k × 偏移量 δ", "lambda_L": "EWMA：λ × 控制限 L"},
       when=lambda a: "heatmap" in _figs(a)),
    _p("tuning.param", "调参曲线的参数", "lambda", kind="choice", choices={"lambda": "EWMA 的 λ", "k": "CUSUM 的 k"},
       when=lambda a: "tuning" in _figs(a)),
    _p("rl_delta", "失控运行长度分布用的 δ", 1.0, hard=(-10, 10, True, True), when=lambda a: "rldist" in _figs(a)),
    _p("delay.taus", "检测延迟的变点 τ", kind="list", when=lambda a: False),
    _p("delay.delta", "检测延迟用的 δ", 1.0, hard=(-10, 10, True, True), when=lambda a: "delay" in _figs(a)),
    _p("mv.delta", "多元图用的 δ", 1.0, hard=(-10, 10, True, True), when=lambda a: "mv" in _figs(a)),
])


def _sf_extra(a, full, used, warns):
    figs = a.get("figures")
    if figs in (None, []):
        full["figures"] = list(SF_DEFAULT)
        used.append({"name": "figures", "label": "要做的图", "value": full["figures"],
                     "text": "、".join(SF_FIGS[f] for f in SF_DEFAULT) + "（页面默认勾选的）"})
    else:
        if not isinstance(figs, list) or any(f not in SF_FIGS for f in figs):
            raise _err("要做的图 figures 只能取：" + "、".join(SF_FIGS) + "，没有运行")
        full["figures"] = list(dict.fromkeys(figs))
    resolve_fault(a, full, used, allow_none=True)
    resolve_charts(a, full, used, warns)
    resolve_target(full, used, int(_get(full, "process.dim") or 1))
    if full.get("deltas") is not None:
        full["deltas"] = _num_list(full["deltas"], "偏移量", 40)
    if "delay" in full["figures"]:
        d = full.setdefault("delay", {})
        if (a.get("delay") or {}).get("taus") is None:
            d["taus"] = [1, 25, 50, 100, 200]
            used.append({"name": "delay.taus", "label": "检测延迟的变点 τ", "value": d["taus"], "text": "1, 25, 50, 100, 200"})
        else:
            d["taus"] = _num_list(d["taus"], "检测延迟的变点 τ", 12, 1, 5000)
            if any(float(t) != int(t) for t in d["taus"]):
                raise _err("检测延迟的变点 τ 须为整数，没有运行")
    if "mv" in full["figures"] and int(_get(full, "process.dim") or 1) < 2:
        warns.append("多元图需要变量个数 ≥ 2：这次是单变量过程，页面上这一张图会说明画不了")
    a_mv, a_dl = (a.get("mv") or {}).get("delta"), (a.get("delay") or {}).get("delta")
    if "mv" in full["figures"] and "delay" in full["figures"] and a_mv is None and a_dl is not None:
        full["mv"]["delta"] = a_dl      # 页面上两张图共用一个“检测延迟、多元图用的 δ”框
        used[:] = [u for u in used if u["name"] != "mv.delta"]
    if "mv" in full["figures"] and "delay" in full["figures"] and a_dl is None and a_mv is not None:
        full["delay"]["delta"] = a_mv
        used[:] = [u for u in used if u["name"] != "delay.delta"]


def _sf_drivable(p):
    why = sim_unsupported(p)
    if why:
        return why
    if p.get("hs"):
        return "论文图页没有“给定控制限”的输入框（页面只会复用自己算过的结果）"
    for k, keep in (("heatmap", {"mode"}), ("tuning", {"param"}), ("delay", {"taus", "delta"}), ("mv", {"delta"})):
        v = p.get(k)
        if v is not None and (not isinstance(v, dict) or set(v) - keep):
            return f"论文图页的{ {'heatmap': '热图', 'tuning': '调参曲线', 'delay': '检测延迟图', 'mv': '多元图'}[k] }只能选" + \
                   "、".join(sorted(keep)) + "，没有其他输入框（例如自定义网格）"
    figs = p.get("figures") or []
    d1, d2 = (p.get("delay") or {}).get("delta"), (p.get("mv") or {}).get("delta")
    if "delay" in figs and "mv" in figs and d1 is not None and d2 is not None and abs(float(d1) - float(d2)) > 1e-12:
        return "论文图页的检测延迟图和多元图共用一个 δ 输入框，两张图要的 δ 不一样"
    return None


def _sf_check(p, req):
    figs = set(p.get("figures") or [])
    if int(_get(p, "process.dim") or 1) < 2:
        figs.discard("mv")          # 单变量时页面不请求多元图（直接在页面上说明画不了）
    skip = ["figures", "hs"] + [k for k, f in (("heatmap", "heatmap"), ("tuning", "tuning"), ("rl_delta", "rldist"))
                                 if f not in figs]
    if "delay" not in figs:
        skip.append("delay")
    if "mv" not in figs:
        skip.append("mv")
    bad = _same_check(p, req, skip=skip)
    got = set(req.get("figures") or [])
    if got != figs:
        bad.append(f"要做的图要 {sorted(figs)}，页面上是 {sorted(got)}")
    return bad


def _sf_summary(req, r):
    figs = r.get("figures") or {}
    names = [SF_FIGS.get(k, k) for k in figs]
    lib = _methods()
    rc = req.get("charts") or []
    nice = lambda i, n: _chart_text(rc[i], lib) if i < len(rc) and isinstance(rc[i], dict) else n   # noqa: E731
    out = {"figures": list(figs), "errors": r.get("errors"), "target_arl0": r.get("target_arl0"), "seed": r.get("seed"),
           "precision": r.get("precision"), "charts": r.get("charts"), "seconds": r.get("seconds"),
           "used_settings": {k: req.get(k) for k in ("process", "charts", "fault", "figures", "target_arl0", "seed",
                                                     "precision", "deltas", "heatmap", "tuning", "rl_delta", "delay", "mv")}}
    bits = []
    hs = "、".join(f"{nice(i, c.get('name'))} h={_v(c.get('h'), 4)}" for i, c in enumerate(r.get("charts") or []) if c.get("h") is not None)
    if hs:
        bits.append(f"各图校准到 ARL₀ {_fmt(r.get('target_arl0'))} 后 {hs}")
    arl = figs.get("arl")
    if isinstance(arl, dict) and arl.get("charts"):
        cs = arl["charts"]
        key = "ced" if arl.get("metric") == "ced" else "arl"
        word = "CED" if key == "ced" else "ARL₁"
        ds = [x.get("delta") for x in (cs[0].get("rows") or [])]
        nz = [i for i, d in enumerate(ds) if d]
        if nz:
            j = min(nz, key=lambda i: abs(ds[i] - 1.0))
            vals = [(x["rows"][j].get(key), i) for i, x in enumerate(cs) if len(x.get("rows") or []) > j
                    and x["rows"][j].get(key) is not None]
            if vals:
                v, i = min(vals)
                bits.append(f"δ={_fmt(ds[j])} 时 {word} 最小的是 {nice(i, cs[i].get('name'))}（{_v(v)}"
                            + (f"，故障从第 {arl.get('tau')} 个点开始" if key == "ced" else "") + "）")
        out["arl"] = {"metric": arl.get("metric"), "tau": arl.get("tau"),
                      "charts": [{"name": nice(i, x.get("name")), "h": x.get("h"),
                                  "rows": [{"delta": o.get("delta"), key: o.get(key), "se": o.get("ced_se" if key == "ced" else "se"),
                                            "sdrl": o.get("sdrl")} for o in x.get("rows") or []]} for i, x in enumerate(cs)]}
    tun = figs.get("tuning")
    if isinstance(tun, dict) and tun.get("best"):
        out["tuning_best"] = tun["best"]
        pn = {"lambda": "λ", "k": "k"}.get(tun.get("param"), tun.get("param"))
        bits.append("调参曲线上 ARL₁ 最小：" + "、".join(f"δ={_fmt(b.get('delta'))} 时 {pn}={_fmt(b.get('value'))}"
                                                      for b in tun["best"] if b.get("value") is not None))
    errs = r.get("errors") or {}
    line = (f"在“单条路径与 ARL”页的“生成论文图”面板做了 {len(names)} 种图（{'、'.join(names)}）" + ("：" + "；".join(bits) if bits else "")
            + (f"；{len(errs)} 种图没有画出（{'、'.join(SF_FIGS.get(k, k) + '：' + str(v) for k, v in errs.items())}）" if errs else ""))
    return out, line


# ====================================================================== 控制图优化设计（optimize_design）
def _stat(a):
    return (a.get("problem") or "statistical") == "statistical"


def _econ(a):
    return a.get("problem") == "economic"


def _echart(a):
    return a.get("econ_chart") or "xbar"


OPT_PARAMS = [
    _p("problem", "要优化的问题", "statistical", kind="choice", choices={"statistical": "统计设计", "economic": "经济设计"}),
    _p("chart", "控制图", "ewma", kind="choice", choices={"ewma": "EWMA（λ、L）", "cusum": "CUSUM（k、h）"}, when=_stat),
    _p("delta", "要尽快发现的偏移 δ（σ）", 1.0, hard=(0.05, 5, True, True), warn=(0.25, 3), when=_stat),
    _p("delta_hi", "偏移上限（区间设计）", hard=(0.05, 5, True, True), when=lambda a: False),
    _p("arl0", "受控 ARL₀ 不低于", 370.0, hard=(20, 20000, True, True), warn=(100, 2000), when=_stat),
    _p("bounds1", "第一个参数的搜索范围", kind="list", when=lambda a: False),
    _p("bounds2", "第二个参数的搜索范围", kind="list", when=lambda a: False),
    _p("verify", "蒙特卡洛核对次数", kind="int", hard=(0, 20000, True, True), when=lambda a: False),
    _p("econ_chart", "经济设计的控制图", "xbar", kind="choice", choices={"xbar": "X̄ 图", "ewma": "EWMA 图", "cusum": "CUSUM 图"},
       when=_econ),
    _p("n_max", "样本量 n 最大到", 30, kind="int", hard=(2, 100, True, True), when=_econ),
    _p("min_arl0", "要求 ARL₀ 至少", hard=(0, 1e9, False, True), when=lambda a: False),
    _p("max_arl1", "要求 ARL₁ 至多", hard=(0, 1e9, False, True), when=lambda a: False),
    _p("h_range", "抽样间隔 h 的范围", kind="list", when=lambda a: False),
    _p("L_range", "L 的范围", kind="list", when=lambda a: False),
    _p("p1_range", "λ 或 k 的范围", kind="list", when=lambda a: False),
    _p("p2_range", "L 或 H 的范围", kind="list", when=lambda a: False),
    _p("methods", "优化方法", kind="list", when=lambda a: False),
    _p("budget", "每种方法最多评价几次", 400, kind="int", hard=(20, 5000, True, True)),
    _p("seed", "随机种子", 1, kind="int", hard=(0, 2 ** 31 - 1, True, True)),
]


def _pair(v: Any, label: str) -> List[float]:
    if not isinstance(v, list) or len(v) != 2 or not all(_num_ok(x) for x in v):
        raise _err(f"{label}须为 [下限, 上限] 两个数字，没有运行")
    if float(v[0]) >= float(v[1]):
        raise _err(f"{label} [{_fmt(v[0])}, {_fmt(v[1])}] 没法搜索：下限须小于上限，没有运行")
    return [v[0], v[1]]


def _opt_extra(a, full, used, warns):
    m = a.get("methods")
    if m in (None, []):
        full["methods"] = list(OPT_DEFAULT_METHODS)
        used.append({"name": "methods", "label": "优化方法", "value": full["methods"],
                     "text": "、".join(OPT_METHODS[x] for x in OPT_DEFAULT_METHODS) + "（页面默认勾选的）"})
    else:
        if not isinstance(m, list) or any(x not in OPT_METHODS for x in m):
            raise _err("优化方法 methods 只能取：" + "、".join(OPT_METHODS) + "，没有运行")
        full["methods"] = [x for x in OPT_METHODS if x in m]
    if _stat(full) and full.get("budget", 0) > 1500:
        raise _err(f"统计设计每种方法最多评价 1500 次，这次是 {full['budget']} 次，没有运行")
    for k, lab in (("bounds1", "第一个参数的搜索范围"), ("bounds2", "第二个参数的搜索范围"), ("h_range", "抽样间隔 h 的范围"),
                   ("L_range", "L 的范围"), ("p1_range", "λ 或 k 的范围"), ("p2_range", "L 或 H 的范围")):
        if full.get(k) is not None:
            full[k] = _pair(full[k], lab)
    if _stat(full) and full.get("delta_hi") is not None and full["delta_hi"] <= full.get("delta", 1.0):
        raise _err(f"偏移上限 {_fmt(full['delta_hi'])} 须大于偏移 δ = {_fmt(full.get('delta'))}，没有运行")
    if _econ(full):
        given = a.get("params") or {}
        if not isinstance(given, dict):
            raise _err("经济设计的费用参数 params 须为一组“名字: 值”")
        bad = [k for k in given if k not in OPT_ECON_DEFAULT]
        if bad:
            raise _err("经济设计没有这些费用参数：" + "、".join(bad) + "（有：" + "、".join(OPT_ECON_DEFAULT) + "），没有运行")
        pr = {}
        miss = []
        for k, d in OPT_ECON_DEFAULT.items():
            v = given.get(k)
            if v is None:
                pr[k] = d
                miss.append(f"{k}={_fmt(d)}")
                continue
            if not _num_ok(v) or v < 0:
                raise _err(f"费用参数 {k} 须为不小于 0 的数字，收到的是“{v}”，没有运行")
            if k in ("gamma1", "gamma2") and v not in (0, 1):
                raise _err(f"{k} 只能是 1（继续生产）或 0（停产），没有运行")
            pr[k] = v
        full["params"] = pr
        if miss:
            used.append({"name": "params", "label": "费用与过程参数", "value": None,
                         "text": "、".join(miss) + ("（全部用页面默认的教科书示例数）" if len(miss) == len(OPT_ECON_DEFAULT) else "")})


def _opt_drivable(p):
    if p.get("polish") is not None:
        return "优化页没有“精修”的选项"
    if p.get("verify") not in (None, 0, 2000):
        return f"优化页的蒙特卡洛核对固定是 2000 次（勾选框），这次要 {p.get('verify')} 次"
    if _stat(p):
        extra = [k for k in ("params", "n_max", "min_arl0", "max_arl1", "h_range", "L_range", "p1_range", "p2_range", "econ_chart")
                 if p.get(k) is not None]
        if extra:
            return "统计设计用不到 " + "、".join(extra) + "（这些是经济设计的设置）"
    else:
        extra = [k for k in ("bounds1", "bounds2", "delta_hi", "verify") if p.get(k)]
        if _echart(p) == "xbar":
            extra += [k for k in ("p1_range", "p2_range") if p.get(k) is not None]
        else:
            extra += [k for k in ("L_range",) if p.get(k) is not None]
        if extra:
            return f"经济设计（{_echart(p)} 图）页面上没有 " + "、".join(extra) + " 的输入框"
    return None


def _opt_check(p, req):
    skip = ["delta", "arl0", "chart"] if _econ(p) else []
    return _same_check(p, req, skip=skip)


def _opt_summary(req, r):
    best = r.get("best") or {}
    x = best.get("x") or {}
    runs = r.get("runs") or []
    nm = lambda n: (n or {}).get("zh") if isinstance(n, dict) else str(n or "")   # noqa: E731
    xs = "、".join(f"{k} = {_v(v, 5)}" for k, v in x.items())
    out = {"problem": r.get("problem"), "chart": r.get("chart"), "best": {"method": best.get("method"), "x": x,
                                                                          "objective": best.get("objective"),
                                                                          "arl0": best.get("arl0"), "arl1": best.get("arl1")},
           "runs": [{"method": w.get("method"), "x": w.get("x"), "objective": w.get("objective"), "arl0": w.get("arl0"),
                     "arl1": w.get("arl1"), "feasible": w.get("feasible"), "evals": w.get("evals")} for w in runs],
           "reference": r.get("reference"), "equivalence": r.get("equivalence"), "budget": r.get("budget"), "seed": r.get("seed"),
           "used_settings": req}
    if r.get("problem") == "economic":
        line = (f"在“控制图优化设计”页做了 {r.get('chart_name') if isinstance(r.get('chart_name'), str) else nm(r.get('chart_name')) or r.get('chart')} 经济设计：最优 {xs}，"
                f"每小时期望费用 {_v(best.get('objective'), 6)}，ARL₀ {_v(best.get('arl0'), 5)}、ARL₁ {_v(best.get('arl1'), 4)}"
                f"（{nm(best.get('name'))}找到）")
    else:
        ref = r.get("reference") or {}
        rx = "、".join(f"{k}={_v(v, 5)}" for k, v in (ref.get("x") or {}).items())
        dtxt = f"δ={_fmt(r.get('delta'))}" + (f"–{_fmt(r.get('delta_hi'))}" if r.get("delta_hi") else "")
        line = (f"在“控制图优化设计”页做了 {str(r.get('chart')).upper()} 统计设计（{dtxt}，ARL₀ ≥ {_fmt(r.get('arl0_target'))}）："
                f"最优 {xs}，ARL₁ = {_v(best.get('arl1'), 5)}、ARL₀ = {_v(best.get('arl0'), 5)}（{nm(best.get('name'))}找到）"
                + (f"；常用设计 {rx} 的 ARL₁ = {_v(ref.get('arl1'), 5)}" if ref else ""))
    return out, line


# ====================================================================== 汇总
_CHART_NOTE = ("charts 每张图 {type: shewhart / ewma（lambda 默认 0.1，limits 默认 steady）/ cusum（k 默认 0.5）/ library（method、params）}；"
               "没给 charts 时用页面预设的三张：Shewhart、EWMA λ=0.1、CUSUM k=0.5。过程、故障、控制图、目标 ARL₀ 和种子三个仿真页共用。")

SPECS = {
    "compare_charts": {
        "page": "cmp", "title": "多图对比与故障定位", "api": ("job:compare", "/api/compare"), "params": CMP_PARAMS,
        "resolve_extra": _cmp_extra, "drivable": _cmp_drivable, "check": _cmp_check, "summarize": _cmp_summary,
        "what": "多图对比",
        "catalog_note": ("mode=simulation：过程、故障（τ 默认 100）同“单条路径与 ARL”页，fault.deltas 默认 0.25, 0.5, 0.75, 1, 1.5, 2, 3，"
                         "重复次数只能取三档（2000/2000/1000 默认、5000/5000/3000、20000/20000/10000）；给 causal {text, columns} 时用因果模型，"
                         "fault {type, root, mode, tau 默认 1, period, deltas}，text 要和模板、“因果数据集”页的模型或某个数据集的模型一致。"
                         "mode=labeled：dataset、columns、label 必给，目标 ARL₀ 一列 370、多列 200。" + _CHART_NOTE)},
    "arl_sweep": {
        "page": "sweep", "title": "校准与偏移扫描", "api": ("job:sweep", "/api/sweep"), "params": SWEEP_PARAMS,
        "resolve_extra": _sweep_extra, "drivable": _sweep_drivable, "check": _sweep_check, "summarize": _sweep_summary,
        "what": "校准与偏移扫描",
        "catalog_note": ("偏移量填 grid {start, stop, step}（默认 0、3、0.25）；deltas 只在等间隔时能填到页面上。fault.tau 默认 1（零状态 ARL）。"
                         + _CHART_NOTE)},
    "sim_figures": {
        "page": "sim", "title": "单条路径与 ARL · 生成论文图", "api": "/api/simfigs", "params": SF_PARAMS,
        "resolve_extra": _sf_extra, "drivable": _sf_drivable, "check": _sf_check, "summarize": _sf_summary,
        "what": "论文图",
        "catalog_note": ("figures 默认 arl、rldist、delay、calib（页面默认勾选的）；delay.taus 默认 1, 25, 50, 100, 200；"
                         "页面上检测延迟图和多元图共用一个 δ。AI 操作时不复用页面上已有的结果，图都重新算。" + _CHART_NOTE)},
    "optimize_design": {
        "page": "opt", "title": "控制图优化设计", "api": ("job:optimize", "/api/optimize"), "params": OPT_PARAMS,
        "resolve_extra": _opt_extra, "drivable": _opt_drivable, "check": _opt_check, "summarize": _opt_summary,
        "what": "控制图优化设计",
        "catalog_note": ("methods 默认 ga、pso、sa、grid、bo（页面默认勾选的）；verify 只能是 0 或 2000（页面上的勾选框）；"
                         "经济设计的 params 没给的费用参数用页面上的教科书示例数。")},
}
