"""模拟页的三个研究接口：估计参数下的 ARL、 第一阶段样本量建议、可变抽样（VSI/VSS）。

    POST /api/arl_estimated   {process, charts, fault{type, deltas, ...}, target_arl0, seed, precision, phase1{m, n, sigma_est, limits, eps, p}}
    POST /api/phase1_size     {process, chart, target_arl0, seed, precision, phase1{...}, criterion: "sdarl"|"prob", level}
    POST /api/vsi             {chart: "xbar"|"ewma", lam, w, n0, n1, n2, d2, d1, match, target_arl0, deltas, n_sim, seed}

估计参数下的 ARL、样本量建议都可能算几十秒到几十分钟：网页通过后台任务（/api/jobs/start，kind 为
arl_estimated / phase1_size）调用它们，有进度、能取消。计算前先粗估计算量（estimate_work），超过上限
（MAX_WORK，约相当于 30 分钟）时直接说明原因和减小计算量的办法，不开始计算。
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Sequence

from ..charts import REGISTRY
from ..engine import estimated, vsi
from ..engine.process import FAULT_EXTRA_FIELDS
from .api import InputError, LIMITS, _charts, _num, parse_chart, parse_fault, parse_process, obj_field, is_key
from . import interpret

# 计算量的单位：一条第二阶段路径推进一步、每个变量算一次（≈ 每秒 1000 万个单位，因机器而异）
WORK_PER_SECOND = 1.0e7
MAX_WORK = 2.0e10           # 约 30 分钟；可用环境变量 SPC_LAB_EST_MAX_WORK 改


def max_work() -> float:
    try:
        return float(os.environ.get("SPC_LAB_EST_MAX_WORK", MAX_WORK))
    except ValueError:
        return MAX_WORK


def estimate_work(process, charts: Sequence[Any], deltas: Sequence[float], target: float, st: Dict[str, Any],
                  precision: str) -> Dict[str, Any]:
    """粗估估计参数模式的计算量（只用来设上限和提示，不追求准确）。
    模拟途径：（B 份估计 × K 条路径 × (在控 1 遍 + GICP 调整限 2 遍 + 每个失控偏移约半遍)
    + 求平均用的 N 条路径 × (校准、在控各 1 遍 + AARL 调整限 1.5 遍)）× 每条约 目标 ARL₀ 步 × 子组大小 n × 变量个数；
    机器学习图、本机插件逐份建图，再乘 10；PCA 图已向量化，按模拟途径计；
    精确途径每张图几秒，只有自助法调整限按 B × 自助次数 × m·n 计。"""
    pre = dict(estimated.PRECISION[precision])
    B, K, n, m = pre["reps"], pre["inner"], st["n"], st["m"]
    n_oc = sum(1 for d in deltas if d != 0)
    dim = max(1, process.dim)
    total, per = 0.0, []
    for c in charts:
        route, _ = estimated.route_for(process, c, n)
        step = n * target * dim
        if route == "stack" or (route == "loop" and c.method == "pca"):
            w = step * (B * K * (1.0 + (2.0 if st["limits"] == "gicp" else 0.0) + 0.5 * n_oc)
                        + pre["paths"] * (2.0 + (1.5 if st["limits"] == "aarl" else 0.0)))
        elif route == "loop":
            ml = c.type == "library" and c.library_chart().family == "ml"
            size = min(B, pre["ml_reps"]) * K if ml else pre["loop"][0] * pre["loop"][1]
            w = size * step * (1.0 + (1.5 if st["limits"] == "aarl" and not ml else 0.0) + 0.5 * n_oc) * 10.0
        elif route == "exact":
            w = B * pre["boot"] * m * n * 0.1 if st["limits"] == "bootstrap" else 3e7
        else:
            w = 0.0
        per.append(w)
        total += w
    return {"units": total, "seconds": total / WORK_PER_SECOND, "per_chart": per, "max_units": max_work()}


def _fmt_dur(sec: float) -> str:
    if sec < 90:
        return f"{max(1, round(sec))} 秒"
    if sec < 5400:
        return f"{round(sec / 60)} 分钟"
    return f"{sec / 3600:.1f} 小时"


def check_work(work: Dict[str, Any]) -> None:
    if work["units"] > work["max_units"]:
        raise InputError(
            f"计算量太大：粗估要算约 {_fmt_dur(work['seconds'])}，超过上限（约 {_fmt_dur(work['max_units'] / WORK_PER_SECOND)}）。"
            "可以把“精度”调低、减少控制图或偏移量、降低目标 ARL₀、减少变量个数或子组大小后再试。")


def _fmt_param(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def _param_item(k, v, en: bool):
    """图名里的一个参数：空值不写；网络结构这类长文字（JSON）只写短编号，免得整段结构 JSON 撑进表头和解读。"""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, str) and (k == "arch" or len(v) > 24):
        import hashlib
        tag = hashlib.sha1(v.encode("utf-8")).hexdigest()[:6]
        return f"structure #{tag}" if en else f"结构 #{tag}"
    return f"{k}={_fmt_param(v)}"


def _display(c, full: bool = False, en: bool = False) -> str:
    """登记表里的界面名 + 参数（内部名如 hotelling_t2 不直接给用户看）。
    full=False 时只列与缺省值不同的参数（表头简短）；full=True 列出全部参数（放进鼠标悬停提示）。
    en=True 给英文界面用的名字（图名取 charts/names_en.py 登记的英文，括号用半角）。"""
    from ..charts.names_en import en as _en
    wrap = (lambda t, ps: f"{t} ({ps})") if en else (lambda t, ps: f"{t}（{ps}）")
    sep = ", "
    if c.type == "library" and c.method in REGISTRY:
        lib = c.library_chart()
        title = getattr(lib, "title", None) or c.method
        if en:
            title = _en(title)
        defaults = {p.name: p.default for p in getattr(lib, "PARAMS", ())}
        items = [(k, v) for k, v in sorted((lib.params or {}).items()) if k != "seed"]
        if not full:
            items = [(k, v) for k, v in items if k not in defaults or v != defaults[k]]
        ps = sep.join(x for x in (_param_item(k, v, en) for k, v in items) if x)
        return wrap(title, ps) if ps else str(title)
    if getattr(c, "name", None):
        return str(c.name)                   # 用户自己起的名字
    if en:
        base = {"shewhart": "Shewhart individuals/means chart", "ewma": f"EWMA (λ={c.lam:g})", "cusum": f"CUSUM (k={c.k:g})"}.get(c.type)
    else:
        base = {"shewhart": "Shewhart 单值/均值图", "ewma": f"EWMA（λ={c.lam:g}）", "cusum": f"CUSUM（k={c.k:g}）"}.get(c.type)
    if base is None:
        return c.label()                     # 插件等：没有登记的中文名，用原名
    if c.type == "ewma" and getattr(c, "limits", "steady") == "time":
        base = f"EWMA (λ={c.lam:g}, time-varying limits)" if en else f"EWMA（λ={c.lam:g}，时变控制限）"
    if c.type == "cusum" and getattr(c, "headstart", 0):
        base = f"CUSUM (k={c.k:g}, head start {c.headstart:g})" if en else f"CUSUM（k={c.k:g}，起始值 {c.headstart:g}）"
    if getattr(c, "residual", False):
        return ("Residual " + base) if en else ("残差 " + base)
    return base


def display_names(c, full: bool = False) -> Dict[str, str]:
    """结果行里的图名字段：display（中文界面）和 display_en（英文界面）。"""
    out = {"display": _display(c), "display_en": _display(c, en=True)}
    if full:
        out["display_full"] = _display(c, True)
        out["display_full_en"] = _display(c, True, en=True)
    return out


def _settings(req: Dict[str, Any], dim: int) -> Dict[str, Any]:
    d = dict(obj_field(req, "phase1", "第一阶段设置") or {})
    # 先在接口层检查类型（引擎里直接 int() / float()，给了列表、文字、NaN 会变成英文报错或程序错误）
    for k, default, kind, label in (("m", 50, int, "第一阶段子组数（或个体观测数）m"), ("n", 1, int, "子组大小 n"),
                                    ("eps", 0.1, float, "容许偏低比例 ε"), ("p", 0.1, float, "风险概率 p")):
        if d.get(k) is None:
            d.pop(k, None)
        else:
            d[k] = _num(d, k, default, kind=kind, label=label)
    for k, label in (("sigma_est", "σ 估计方法"), ("limits", "控制限方法")):
        if d.get(k) is not None and not is_key(d[k]):
            raise InputError(f"{label}须从下拉框里选", field="phase1")
    try:
        return estimated.parse_settings(d, dim)
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None) or "phase1")  # 里面已带字段名的报错别丢了字段名


def arl_estimated(req: Dict[str, Any]) -> Dict[str, Any]:
    process = parse_process(req.get("process", {}))
    charts = _charts(req, process)
    fault_req = obj_field(req, "fault", "故障设置", {"type": "mean_shift"})
    ftype = fault_req.get("type", "mean_shift")
    if ftype == "none":
        raise InputError("ARL 评价需要选择一种故障类型")
    deltas = fault_req.get("deltas", [0.5, 1.0])
    if not isinstance(deltas, list) or not 1 <= len(deltas) <= LIMITS["deltas"]:
        raise InputError(f"偏移量须为 1–{LIMITS['deltas']} 个数字")
    faults = [parse_fault(dict(fault_req, tau=1), d, process=process) for d in deltas]
    extra = {k: v for k, v in faults[0].to_dict().items() if k in FAULT_EXTRA_FIELDS or k == "drift_period"}
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    precision = req.get("precision", "std")
    if not is_key(precision) or precision not in estimated.PRECISION:
        raise InputError("精度须为“快速”“标准”或“精细”", field="precision")
    st = _settings(req, process.dim)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    names = [_display(c) for c in charts]
    work = estimate_work(process, charts, [f.delta for f in faults], target, st, precision)
    check_work(work)
    # 故障起点 τ（第 τ 个观测起失控）：τ = 1 时是零态 ARL₁；τ > 1 时前 τ − 1 个观测在控，失控结果是条件检测延迟 CED
    tau_fault = _num(fault_req, "tau", 1, 1, 2000, int) if isinstance(fault_req, dict) else 1
    out = estimated.evaluate(process, charts, [f.delta for f in faults], target, st, seed, precision,
                             fault_type=ftype, fault_extra=extra, labels=names, tau=tau_fault - 1)
    out["tau_fault"] = tau_fault
    en_of = dict(zip(names, [_display(c, en=True) for c in charts]))
    for row in list(out.get("results") or []) + list(out.get("failed") or []):
        if isinstance(row, dict) and row.get("name") in en_of:
            row["display"], row["display_en"] = row["name"], en_of[row["name"]]
    if not out["results"]:
        raise InputError("没有一个控制图能在估计参数模式下评价：" + "；".join(f"{f['name']}：{f['error']}" for f in out["failed"]))
    out.update({"process": process.label(), "fault_type": ftype, "names": names,
                "explain": {"zh": "每次重复先抽一份第一阶段样本（所有控制图共用同一份），用它估计参数、定控制限，"
                                  "再算第二阶段的条件 ARL（CARL）。AARL 是 CARL 的平均，SDARL 是它在第一阶段样本之间的标准差；"
                                  "P(低于) 是 CARL₀ 低于 (1−ε)·目标 的比例，即“误报明显比设计的多”的风险。",
                            "en": "Each replication draws one Phase I sample (shared by all charts), estimates the parameters, sets "
                                  "the limits and computes the conditional ARL (CARL) in Phase II. AARL is the mean CARL, SDARL its SD "
                                  "across Phase I samples; P(below) is the share of CARL₀ below (1−ε)·target."}})
    out["work"] = {"estimated_seconds": round(work["seconds"], 1), "max_seconds": round(work["max_units"] / WORK_PER_SECOND)}
    out["interpretation"] = interpret.arl_estimated(out)
    return out


def phase1_size(req: Dict[str, Any]) -> Dict[str, Any]:
    process = parse_process(req.get("process", {}))
    chart = parse_chart(req.get("chart") or {}, process)
    _charts({"charts": [req.get("chart")]}, process)          # 族与维数检查
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    st = _settings(req, process.dim)
    crit = req.get("criterion", "sdarl")
    level = _num(req, "level", 0.1, 0.01, 1.0)
    precision = req.get("precision", "std")
    if not is_key(precision) or precision not in estimated.PRECISION:
        raise InputError("精度须为“快速”“标准”或“精细”", field="precision")
    try:
        out = estimated.phase1_size(process, chart, target, st, crit, level, _num(req, "seed", 1, 0, 2**31 - 1, int),
                                    precision, m_max=_num(req, "m_max", 5000, 10, 20000, int))
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    out["chart"], out["chart_en"] = _display(chart), _display(chart, en=True)
    out["refs"] = "Jensen et al. (2006, JQT 38:349)；Zhang, Megahed & Woodall (2014, QREI 30:13)；Saleh et al. (2015, JQT 47:22)"
    return out


_VSI_NUMS = (("lam", float, "平滑系数 λ"), ("h", float, "控制限 h"), ("w", float, "警戒限 w"),
             ("d1", float, "放宽档的抽样间隔 d1"), ("d2", float, "加紧档的抽样间隔 d2"),
             ("n0", int, "固定间隔图的样本量 n0"), ("n1", int, "放宽档的样本量 n1"), ("n2", int, "加紧档的样本量 n2"),
             ("states", int, "状态数"))


def vsi_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = dict(req)
    for k, kind, label in _VSI_NUMS:   # 先检查类型（引擎里直接 int() / float()）；null 当作没填，用默认值
        if req.get(k) is None:
            req.pop(k, None)
        else:
            req[k] = _num(req, k, None, kind=kind, label=label)
    for k, label in (("chart", "控制图"), ("start", "起始档位")):
        if req.get(k) is not None and not is_key(req[k]):
            raise InputError(f"{label}须从下拉框里选", field=k)
    try:
        s = vsi.parse(req)
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    deltas = req.get("deltas", [0.25, 0.5, 1.0])
    if not isinstance(deltas, list) or not 1 <= len(deltas) <= LIMITS["deltas"]:
        raise InputError(f"偏移量须为 1–{LIMITS['deltas']} 个数字")
    try:
        deltas = [float(d) for d in deltas]
    except (TypeError, ValueError):
        raise InputError("偏移量须为数字")
    target = req.get("target_arl0")
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"]) if target not in (None, "", 0) else None
    n_sim = _num(req, "n_sim", 0, 0, 20000, int)
    try:
        out = vsi.study(s, deltas, target=target, match=bool(req.get("match", True)), n_sim=n_sim,
                        seed=_num(req, "seed", 1, 0, 2**31 - 1, int))
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    out["explain"] = {
        "zh": "时间以固定间隔图的抽样间隔为单位。ANSS：报警前平均样本数；ANOS：报警前平均观测数；ATS：从开始到报警的平均时间（零状态）；"
              "AATS：过程长期在控后在随机时刻发生偏移，从偏移到报警的平均时间（稳态）。"
              "“固定”列是同一控制图每隔 1 个单位抽 n0 个的结果；匹配设计下两者在控 ATS 相同，比较 AATS 才公平。",
        "en": "Time is in units of the fixed-interval chart's sampling interval. ANSS: average number of samples to signal; "
              "ANOS: average number of observations; ATS: average time to signal (zero state); AATS: adjusted average time "
              "from a shift at a random time after a long in-control period (steady state). The 'fixed' columns are the same "
              "chart sampling n0 every unit; under the matched design both have the same in-control ATS."}
    out["refs"] = ("Reynolds, Amin, Arnold & Nachlas (1988)；Saccucci, Amin & Lucas (1992)；Prabhu, Runger & Keats (1993)；"
                   "Costa (1994)；Prabhu, Montgomery & Runger (1994)")
    return out


ROUTES = {"/api/arl_estimated": arl_estimated, "/api/phase1_size": phase1_size, "/api/vsi": vsi_api}
