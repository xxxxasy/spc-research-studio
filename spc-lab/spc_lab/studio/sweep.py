"""一键“ARL₀ 校准 + 偏移扫描”。

流程：每个控制图先按所选方法把 ARL₀ 校准到目标（单变量默认 370、多元默认 200），
再在一组偏移量 δ 上用成对的共同随机数（各图看到完全相同的观测序列）估计 ARL、标准误、SDRL、中位运行长度。
δ = 0 一行是用独立随机数重新估计的在控 ARL₀，用来复核校准。
单变量独立同分布过程下另给马尔可夫链参考值（arl_markov），可与蒙特卡洛结果互相核对。

POST /api/sweep 请求体：
  process, charts       与其他接口相同
  fault                 {type, tau, drift_period, ...}（不能是 none）
  target_arl0           缺省：单变量 370，多元 200
  rel_tol               ARL₀ 相对容差（目标的比例），缺省 0.05（5%）；旧版的 tolerance（ARL 单位的绝对容差）仍可用
  method                mc_bisect | robbins_monro | markov_chain（缺省 mc_bisect）
  grid                  {start, stop, step}（缺省 0、3、0.25）或 {deltas: [...]}；也可直接给 deltas
  precision             fast | std | fine：决定 n_runs、max_runs、n_oc 的缺省值
  n_runs, max_runs      校准的初始重复次数与运行预算
  n_oc                  每个偏移的重复次数
  seed                  随机种子（同一种子完全复现）
  steady                conditional | cyclic：τ > 1 时的口径（条件 CED，或循环稳态：τ 前误报只重置控制图）
  format                csv | latex：返回 {text, filename}（可附 result 直接转换已有结果，不重算）

通过判据（与“单条路径与 ARL”页同一个，见 engine/simulate.py 的 pass_band）：
    |ARL₀ − 目标| ≤ max(相对容差 × 目标, 3·SE)，缺省相对容差 5%；SE 为最终独立验证与校准的合成标准误。
某个控制图校准失败（例如目标 ARL₀ 不可达）时不终止整批：它列在结果的 failed 里，其余图照常扫描。
"""
from __future__ import annotations

import csv
import io
import math
import re
import time
from typing import Any, Dict, List, Optional

import numpy as np

from ..engine.calibrate import METHODS, METHOD_NOTES, arl_markov, calibrate, calibration_lookup, calibration_store, \
    default_horizon, default_target, markov_unsupported
from . import parallel
# 随机流用途：31 失控扫描、32 δ = 0 在控复核、33 循环稳态（与校准、验证、对比页分开；定义在 parallel.py）
from .parallel import SWEEP_IC_PURPOSE, SWEEP_PURPOSE, SWEEP_STEADY_PURPOSE  # noqa: F401
from .api import LIMITS, InputError, _charts, _num, parse_fault, parse_process, obj_field, is_key
from .compare import _paired
from .interpret import _B, _f, english_names
from ..engine.simulate import PASS_K_SE, PASS_REL_TOL, pass_rule_text

SWEEP_LIMITS = {"deltas": 41, "n_oc": 20000, "n_runs": 50000, "max_runs": 1_000_000, "obs": 2.0e9,
                "states": 1000}
PRESETS = {"fast": {"n_runs": 1000, "max_runs": 4000, "n_oc": 500},
           "std": {"n_runs": 2000, "max_runs": 30000, "n_oc": 2000},
           "fine": {"n_runs": 5000, "max_runs": 160000, "n_oc": 10000}}
MARKOV_FAULTS = ("mean_shift", "sd_scale", "variance_scale")


def _r(v, nd=6):
    if v is None:
        return None
    v = float(v)
    return float(f"{v:.{nd}g}") if math.isfinite(v) else None


# ====================================================================== 解析
def _grid(req: Dict[str, Any]) -> List[float]:
    grid = req.get("grid") or {}
    if not isinstance(grid, dict):
        raise InputError("偏移量设置不对：请给出起点、终点和步长，或逐个列出偏移量")
    explicit = req.get("deltas", grid.get("deltas"))
    if explicit is not None:
        if not isinstance(explicit, list) or not explicit:
            raise InputError("偏移量 deltas 须为数字列表")
        try:
            ds = [float(d) for d in explicit]
        except (TypeError, ValueError):
            raise InputError("偏移量 deltas 须为数字列表")
    else:
        start = _num(grid, "start", 0.0, -10, 10)
        stop = _num(grid, "stop", 3.0, -10, 10)
        step = _num(grid, "step", 0.25, 1e-3, 20)
        if stop < start:
            raise InputError("偏移网格的终点须不小于起点")
        k = int(math.floor((stop - start) / step + 1e-9)) + 1
        if k > SWEEP_LIMITS["deltas"]:
            raise InputError(f"偏移网格最多 {SWEEP_LIMITS['deltas']} 个点，现在是 {k} 个：请加大步长或缩小范围")
        ds = [start + i * step for i in range(k)]
    if any(not math.isfinite(d) or abs(d) > 10 for d in ds):
        raise InputError("偏移量须在 −10 到 10 之间")
    ds = sorted({round(d, 10) for d in ds} | {0.0})
    if len(ds) > SWEEP_LIMITS["deltas"]:
        raise InputError(f"偏移量最多 {SWEEP_LIMITS['deltas']} 个（含 δ = 0）")
    return ds


def _estimate_obs(n_charts, dim, target, horizon, method, max_runs, n_oc, n_deltas) -> float:
    """粗估要模拟的观测数（用于设上限）。校准按预算 × ARL₀ × 2（二分记录要跑到初始上界）；
    成对模拟每步为全部路径生成观测，δ = 0 一行约 n_oc × min(horizon, ARL₀·(1+ln n_oc))。"""
    cal = 0.0 if method == "markov_chain" else max_runs * target * 2.0
    ic = n_oc * min(horizon, target * (1.0 + math.log(max(n_oc, 2))))
    return n_charts * dim * (cal + ic * (1.0 + 0.15 * (n_deltas - 1)))


# ====================================================================== 主流程
def sweep(req: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.time()
    process = parse_process(req.get("process", {}))
    charts = _charts(req, process)
    fault_req = dict(obj_field(req, "fault", "故障设置") or {"type": "mean_shift"})
    fault_req.pop("deltas", None)
    ftype = fault_req.get("type", "mean_shift")
    fault_req["type"] = ftype
    if ftype == "none":
        raise InputError("偏移扫描需要选择一种故障类型（例如均值偏移）")
    deltas = _grid(req)
    faults = [parse_fault(fault_req, d, process=process) for d in deltas]
    tau = int(getattr(faults[0], "tau", 1) or 1)
    steady = str(req.get("steady") or "conditional")
    if steady not in ("conditional", "cyclic"):
        raise InputError("稳态口径须为 conditional（条件）或 cyclic（循环）")
    if steady == "cyclic" and tau <= 1:
        raise InputError("循环稳态需要故障起点 τ > 1（建议 τ ≥ 50）")
    method = req.get("method", "mc_bisect")
    if not is_key(method) or method not in METHODS:
        raise InputError("校准方法须为 mc_bisect（蒙特卡洛二分）、robbins_monro（随机逼近）或 markov_chain（马尔可夫链）")
    precision = req.get("precision", "std")
    if not is_key(precision) or precision not in PRESETS:
        raise InputError("精度须为 fast、std 或 fine")
    pre = PRESETS[precision]
    target = _num(req, "target_arl0", default_target(process), 10, LIMITS["target_arl0"])
    # 统一判据：相对容差（缺省 5%）。旧请求只给 tolerance（ARL 单位）时按绝对容差换算。
    # 校准本身的停止精度和判据分开：校准仍按“精度”档的运行预算算到底（停止容差 STOP_TOL，与以前相同），
    # 算完再用统一判据 max(相对容差 × 目标, 3·SE) 判断通过与否（_judge）。
    if req.get("rel_tol") in (None, "") and req.get("tolerance") not in (None, ""):
        tolerance = _num(req, "tolerance", 1.0, 0.01, 1000)
        rel_tol = tolerance / target
    else:
        rel_tol = _num(req, "rel_tol", PASS_REL_TOL, 0.001, 0.5, label="相对容差")
        tolerance = rel_tol * target
    stop_tol = min(STOP_TOL, tolerance)
    n_runs = _num(req, "n_runs", pre["n_runs"], 200, SWEEP_LIMITS["n_runs"], int)
    max_runs = _num(req, "max_runs", pre["max_runs"], 400, SWEEP_LIMITS["max_runs"], int)
    n_oc = _num(req, "n_oc", pre["n_oc"], 100, SWEEP_LIMITS["n_oc"], int)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    states = req.get("states")
    states = None if states in (None, "") else _num(req, "states", 200, 20, SWEEP_LIMITS["states"], int)
    horizon = default_horizon(target)

    if method == "markov_chain":
        for c in charts:
            why = markov_unsupported(process, c)
            if why:
                raise InputError(f"{c.label()}：{why}。")
    est = _estimate_obs(len(charts), process.dim, target, horizon, method, max_runs, n_oc, len(deltas))
    if est > SWEEP_LIMITS["obs"]:
        raise InputError(f"这组设置大约要模拟 {est:.2g} 个观测，超过上限 {SWEEP_LIMITS['obs']:.0e}："
                         "请把精度调低、减少控制图或偏移点，或调小 n_oc / max_runs")

    markov_ok = [process.dim == 1 and ftype in MARKOV_FAULTS and tau == 1 and markov_unsupported(process, c) is None
                 for c in charts]
    # 各图独立（随机流按图序号派生）：计算量大时放进进程池并行，结果与逐个算相同（见 parallel.py）
    tasks = []
    for ci, chart in enumerate(charts):
        cached = calibration_lookup(process, chart, target, stop_tol, method, seed, ci, n_runs, max_runs, horizon, states)
        tasks.append({"process": process, "chart": chart, "ci": ci, "faults": faults, "target": target,
                      "tolerance": stop_tol, "method": method, "seed": seed, "n_runs": n_runs, "max_runs": max_runs,
                      "horizon": horizon, "states": states, "n_oc": n_oc, "tau": tau, "steady": steady, "ftype": ftype,
                      "markov_ok": markov_ok[ci], "cal": cached})
    todo = [c for c, t in zip(charts, tasks) if t["cal"] is None]
    par = parallel.worth_parallel(todo, est * len(todo) / max(1, len(charts)))
    from .phase1_api import _display, display_names
    nf = len(faults)

    def describe(i: int, f: float) -> str:     # 由每张图的进度算出它在哪一步、模拟到第几条路径
        if f >= 1.0:
            return "完成"
        if f < 0.5:
            return "已用缓存的控制限" if tasks[i]["cal"] is not None else f"校准控制限（约 {round(f / 0.5 * 100)}%）"
        stage = (f - 0.5) * 2 * nf
        fi = min(nf - 1, int(stage))
        k = min(n_oc, int(round((stage - fi) * n_oc)))
        return f"偏移 δ = {faults[fi].delta:g}（{fi + 1}/{nf}）：{k:,}/{n_oc:,} 条路径"
    done = parallel.run_charts(parallel.sweep_chart, tasks, par, labels=[_display(c) for c in charts], describe=describe)
    out_charts, raws, failed = [], [], []
    for ci, (chart, task, d) in enumerate(zip(charts, tasks, done)):
        if not d["ok"]:
            failed.append({"name": chart.label(), **display_names(chart, full=True), "error": d["error"], "info": d["info"]})
            continue
        cal = d["cal"]
        if task["cal"] is None and par:      # 子进程算的校准：放进本进程的缓存
            calibration_store(process, chart, target, stop_tol, method, seed, ci, n_runs, max_runs, horizon, states, cal)
        cal = _judge(cal, target, rel_tol)
        h = cal["h"]
        rows = d["rows"]
        raws.append(d["raws"])
        calib = {k: (_r(v) if isinstance(v, float) else v) for k, v in cal.items() if k != "history"}
        if "history" in cal:
            calib["history"] = [{k: (_r(v) if isinstance(v, float) else v) for k, v in hst.items()} for hst in cal["history"]]
        out_charts.append({"name": chart.label(), **display_names(chart, full=True), "type": chart.type, "h": _r(h, 8),
                           "calibration": calib, "rows": rows})
    if not out_charts:
        raise InputError("所有控制图都没有完成：" + "；".join(f["error"] for f in failed))

    metric = ("steady_ced" if steady == "cyclic" else "ced") if tau > 1 else "arl"
    best = _best(out_charts, raws, deltas, metric, target)
    res = {"target_arl0": target, "tolerance": tolerance, "method": method, "method_note": METHOD_NOTES[method],
           "precision": precision, "process": process.label(), "dim": process.dim, "fault_type": ftype, "tau": tau,
           "metric": metric, "deltas": deltas, "charts": out_charts, "best": best, "failed": failed, "steady": steady,
           "arl_kind": _arl_kind(tau, steady), "rel_tol": rel_tol, "k_se": PASS_K_SE,
           "pass_rule": pass_rule_text(target, rel_tol, PASS_K_SE),
           "sizes": {"n_runs": n_runs, "max_runs": max_runs, "n_oc": n_oc, "horizon": horizon},
           "config": {"process": dict(req.get("process") or {}), "process_spec": process.to_dict(),
                      "charts": [dict(c) for c in req.get("charts", [])], "chart_specs": [c.to_dict() for c in charts],
                      "fault": fault_req, "grid": {"deltas": deltas}, "target_arl0": target, "tolerance": tolerance, "rel_tol": rel_tol,
                      "method": method, "precision": precision, "n_runs": n_runs, "max_runs": max_runs,
                      "n_oc": n_oc, "seed": seed, "states": states, "horizon": horizon},
           "seconds": round(time.time() - t0, 2)}
    res["interpretation"] = interpret_sweep(res)
    res["exports"] = {"csv": sweep_csv(res), "latex": sweep_latex(res)}
    return res


def _best(charts, raws, deltas, metric, target) -> List[Dict[str, Any]]:
    out = []
    for fi, d in enumerate(deltas):
        if d == 0:
            vals = [(abs(c["rows"][fi]["arl"] - target), c["name"]) for c in charts if c["rows"][fi]["arl"] is not None]
            out.append({"delta": d, "in_control": True, "best": None, "significant": None, "ties": [],
                        "closest_to_target": min(vals)[1] if vals else None})
            continue
        # 校准明显偏离目标 ARL₀ 的图（判据见 _cal_status）误报水平不同，不参与“最快”的排名
        vals = [(c["rows"][fi].get(metric), ci) for ci, c in enumerate(charts) if _cal_status(c.get("calibration") or {}) is not False]
        ok = [(v, ci) for v, ci in vals if v is not None]
        if not ok:
            out.append({"delta": d, "in_control": False, "best": None, "significant": None, "ties": []})
            continue
        bv, b = min(ok)
        ties, comps = [], []
        ranked = [ci for _, ci in vals]
        for ci in ranked:
            if ci == b:
                continue
            if metric == "steady_ced":   # 循环稳态没有成对的原始运行长度：按两者标准误判断
                a, z = charts[ci]["rows"][fi], charts[b]["rows"][fi]
                sa, sz = a.get("steady_ced_se") or 0.0, z.get("steady_ced_se") or 0.0
                diff = (a.get(metric) or 0.0) - bv
                se_d = math.hypot(sa, sz)
                cmp_ = {"diff": diff, "se": se_d, "significant": bool(se_d > 0 and diff > 2 * se_d)}
            else:
                cmp_ = _paired(raws[ci][fi], raws[b][fi])
            comps.append(cmp_)
            if cmp_ is None or not cmp_["significant"]:
                ties.append(charts[ci]["name"])
        out.append({"delta": d, "in_control": False, "best": charts[b]["name"], "value": bv,
                    "significant": (not ties) if len(ranked) > 1 else None, "ties": ties,
                    "vs_others": [{"name": charts[ci]["name"], **(c or {})}
                                  for ci, c in zip([i for i in ranked if i != b], comps)],
                    "unranked": [charts[ci]["name"] for ci in range(len(charts)) if ci not in ranked]})
    return out


# ====================================================================== 智能解读
def _arl_kind(tau: int, steady: str) -> Dict[str, str]:
    from .api import _arl_kind as k
    return k(tau, steady)


STOP_TOL = 1.0   # 校准的停止容差（ARL 单位）：二分法一直加倍到用完“精度”档的预算，和以前的缺省一样


def _judge(cal: Dict[str, Any], target: float, rel_tol: float) -> Dict[str, Any]:
    """用统一判据重新判断一张图的校准结果（不改原字典，缓存里的校准结果保持原样）。"""
    out = dict(cal)
    tol = rel_tol * target
    dev = abs(float(cal["arl0"]) - target)
    if cal.get("method") == "markov_chain":          # 数值解，没有抽样误差
        se = 0.0
    else:
        se = cal.get("arl0_se_combined")
        se = float(se if se is not None else (cal.get("arl0_se") or 0.0))
    band = max(tol, PASS_K_SE * se)
    out.update(tolerance=tol, rel_tol=rel_tol, pass_band=band, passed=dev <= band, within_tolerance=dev <= tol,
               consistent=dev <= tol + PASS_K_SE * se)
    # 校准内部按停止容差写的两句判断（“相差（不）超过容差 ±1”“要让 95% 置信区间也落在 ±1 内……”）换成统一判据的说法
    note = re.sub(r"独立验证 ARL₀ 与目标相差(不)?超过容差 ±[^。]*。", "", str(cal.get("note") or ""))
    note = re.sub(r"要让 95% 置信区间也落在 ±[^。]*。", "", note)
    out["note"] = note + (f"统一判据：|ARL₀ − 目标| = {dev:.3g}，通过带 ±{band:.3g} = max({rel_tol * 100:g}% × 目标, "
                          f"{PASS_K_SE:g}·SE)，{'通过' if dev <= band else '未通过'}。")
    return out


def _cal_status(cal: Dict[str, Any]) -> Optional[bool]:
    """True：通过（|ARL₀ − 目标| ≤ max(相对容差 × 目标, 3·SE)）；None：未通过但在合成误差内；False：偏离目标。"""
    if cal.get("passed", cal.get("within_tolerance")):
        return True
    return None if cal.get("consistent") else False


def interpret_sweep(r: Dict[str, Any]) -> Dict[str, Any]:
    """智能解读里用界面上的图名（EWMA（λ=0.1）），不露出内部写法 EWMA(lambda=0.1,steady)。
    只换解读用的那份副本；结果里的 name 不动（网页按 name 对表格加粗）。两张图界面名相同时保留内部名以免分不清。"""
    charts = r.get("charts") or []
    disp = {c["name"]: c.get("display") or c["name"] for c in charts if c.get("name")}
    if len(set(disp.values())) < len(disp):
        return english_names(_interpret_sweep(r), r)
    m = lambda n: disp.get(n, n) if isinstance(n, str) else n
    best = [dict(x, best=m(x.get("best")), ties=[m(t) for t in x.get("ties") or []],
                 closest_to_target=m(x.get("closest_to_target")),
                 vs_others=[dict(v, name=m(v.get("name"))) for v in x.get("vs_others") or []])
            for x in r.get("best") or []]
    return english_names(_interpret_sweep(dict(r, charts=[dict(c, name=m(c.get("name"))) for c in charts], best=best)), r)


def _interpret_sweep(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    charts, deltas, target, tol = r["charts"], r["deltas"], r["target_arl0"], r["tolerance"]
    rel = r.get("rel_tol", tol / target if target else PASS_REL_TOL)
    ced = r.get("metric") in ("ced", "steady_ced")
    mz, me = ("条件检测延迟 CED", "conditional expected delay (CED)") if ced else ("ARL₁", "ARL₁")
    if r.get("metric") == "steady_ced":
        mz, me = "循环稳态检测延迟", "cyclic steady-state delay"
    mean_fault = r.get("fault_type") in ("mean_shift", "drift")
    unit_zh, unit_en = ("σ", "σ") if mean_fault else ("", "")
    i0 = deltas.index(0.0)

    # ---- 判断依据：校准与在控复核
    bad, loose = [], []
    for c in charts:
        cal = c["calibration"]
        st = _cal_status(cal)
        se = cal.get("arl0_se") or 0.0
        band = cal.get("pass_band")
        kk = r.get("k_se", PASS_K_SE)
        bz = f"（通过带 ±{_f(band, 2)} = max({_f(100 * rel, 3)}% × 目标, {_f(kk, 2)}·SE)）" if band is not None else ""
        be = f" (band ±{_f(band, 2)} = max({_f(100 * rel, 3)}% × target, {_f(kk, 2)}·SE))" if band is not None else ""
        tail_zh = {True: "，通过" + bz, None: "，未通过但在合成蒙特卡洛误差内" + bz, False: "，偏离目标" + bz}[st]
        tail_en = {True: ", passed" + be, None: ", not passed but within combined Monte Carlo error" + be, False: ", off target" + be}[st]
        if cal.get("method") == "markov_chain":
            v_zh, v_en = f"{_f(cal.get('arl0'), 2)}（数值解，无抽样误差）", f"{_f(cal.get('arl0'), 2)} (numerical, no sampling error)"
        else:
            v_zh = v_en = f"{_f(cal.get('arl0'), 1)} ± {_f(se, 1)}"
        b.check(st, f"{c['name']}：h = {_f(c['h'], 4)}，校准 ARL₀ = {v_zh}（目标 {_f(target, 0)}）{tail_zh}",
                f"{c['name']}: h = {_f(c['h'], 4)}, calibrated ARL₀ = {v_en} (target {_f(target, 0)}){tail_en}")
        if st is False:
            bad.append(c["name"])
        elif st is None:
            loose.append(c["name"])
        row0 = c["rows"][i0]
        a0, s0 = row0.get("arl"), row0.get("se") or 0.0
        if a0 is not None:
            band0 = max(tol, PASS_K_SE * math.hypot(s0, se))
            ok0 = abs(a0 - target) <= band0
            b.check(ok0, f"{c['name']}：独立随机数复核在控 ARL₀ = {_f(a0, 1)} ± {_f(s0, 1)}（{row0['n']} 次运行）"
                    + (f"，在通过带 ±{_f(band0, 2)} 内" if ok0 else f"，超出通过带 ±{_f(band0, 2)}"),
                    f"{c['name']}: independent in-control re-check ARL₀ = {_f(a0, 1)} ± {_f(s0, 1)} ({row0['n']} runs)"
                    + (f", within the band ±{_f(band0, 2)}" if ok0 else f", outside the band ±{_f(band0, 2)}"))

    for f in r.get("failed") or []:
        b.level = "warn"
        b.add("cautions", f"{f.get('display') or f['name']} 没有结果：{f['error']}",
              f"{f.get('display') or f['name']} has no result: {(f.get('info') or {}).get('message_en') or f['error']}")
    # ---- 主要发现
    rechk_bad = []
    for c in charts:
        row0 = c["rows"][i0]
        a0, s0 = row0.get("arl"), row0.get("se") or 0.0
        if a0 is not None and abs(a0 - target) > max(tol, PASS_K_SE * math.hypot(s0, c["calibration"].get("arl0_se") or 0.0)):
            rechk_bad.append(c["name"])
    unfair = sorted(set(bad) | set(loose) | set(rechk_bad), key=[c["name"] for c in charts].index)
    if not unfair:
        b.add("findings", f"{mz} 越小，检测延迟越短、检出越快。各图的 ARL₀ 都通过了校准判据（目标 {_f(target, 0)}，每点误报率约 1/{_f(target, 0)}），"
                          f"并经独立随机数复核，误报水平相同，比较 {mz} 才公平。",
              f"A smaller {me} means a shorter detection delay, i.e. faster detection. Every chart passed the ARL₀ calibration rule (target {_f(target, 0)}, "
              f"per-point false-alarm rate ≈ 1/{_f(target, 0)}) and the independent re-check, so the false-alarm level is the same and comparing {me} is fair.")
    else:
        b.add("findings", f"{mz} 越小，检测延迟越短、检出越快。但 {'、'.join(unfair)} 的 ARL₀ 没有通过校准判据或独立复核，误报水平和其他图不完全相同，"
                          f"它们的 {mz} 与其他图的比较不完全公平（ARL₀ 偏高的图检出会显得偏慢，偏低的显得偏快）。",
              f"A smaller {me} means a shorter detection delay, i.e. faster detection. However, {', '.join(unfair)} did not pass the ARL₀ calibration rule or the re-check, "
              f"so their false-alarm level differs from the others and comparing their {me} is not fully fair (a higher ARL₀ makes a chart look slower, a lower one faster).")
    best = [x for x in r["best"] if not x.get("in_control") and x.get("best")]
    if bad:     # 以前存下的结果（best 里还含没校准到目标的图）：解读时也把它们拿出排名
        metric = r.get("metric", "arl")
        fixed = []
        for x in best:
            ties = [t for t in x.get("ties") or [] if t not in bad]
            if x["best"] in bad:
                fi = deltas.index(x["delta"]) if x["delta"] in deltas else None
                cand = sorted((c["rows"][fi].get(metric), c["name"]) for c in charts
                              if fi is not None and c["name"] not in bad and c["rows"][fi].get(metric) is not None)
                if not cand:
                    continue
                x = dict(x, best=cand[0][1], significant=False if ties else None, ties=[t for t in ties if t != cand[0][1]])
            else:
                x = dict(x, ties=ties)
            fixed.append(x)
        best = fixed
    if len(charts) > 1 and best:
        rng = lambda a, z: _f(a, 2) if a == z else f"{_f(a, 2)}–{_f(z, 2)}"
        # 每个偏移：显著领先者，或在误差内并列的一组
        order = [c["name"] for c in charts]
        segs: List[List[Any]] = []
        for x in best:
            grp = tuple(sorted({x["best"], *(x.get("ties") or [])}, key=lambda n: order.index(n) if n in order else len(order)))
            key = (x.get("significant") is not False, grp)
            if segs and segs[-1][0] == key:
                segs[-1][2] = x["delta"]
            else:
                segs.append([key, x["delta"], x["delta"]])

        def say(key):
            sig_, grp = key
            if len(grp) == 1:
                return f"{grp[0]} 最快", f"{grp[0]} is fastest"
            if sig_:
                return f"{grp[0]} 最快", f"{grp[0]} is fastest"
            jz = " 与 ".join(grp) if len(grp) == 2 else "、".join(grp)
            je = " and ".join(grp) if len(grp) == 2 else ", ".join(grp)
            return f"{jz} 相当（差别在误差内）", f"{je} are level (differences within Monte Carlo error)"
        parts = [(f"δ = {rng(a, z)}{unit_zh}：{say(k)[0]}", f"δ = {rng(a, z)}{unit_en}: {say(k)[1]}") for k, a, z in segs]
        lvl = "warn" if unfair else "good"
        rest = [n for n in unfair if n not in bad]
        note_z = "；".join(([f"{'、'.join(bad)} 没有校准到目标 ARL₀，不参与排名"] if bad else [])
                          + ([f"{'、'.join(rest)} 的 ARL₀ 没有通过判据，比较需谨慎"] if rest else []))
        note_e = "; ".join(([f"{', '.join(bad)} not calibrated to the target ARL₀, left out of the ranking"] if bad else [])
                          + ([f"ARL₀ of {', '.join(rest)} did not pass the rule, so read with care"] if rest else []))
        pre_z = f"按 {mz} 比较（{note_z}）：" if unfair else f"按 {mz} 比较："
        pre_e = f"Comparing {me} ({note_e}): " if unfair else f"Comparing {me}: "
        if len(charts) - len(bad) == 1:
            only = next(c["name"] for c in charts if c["name"] not in bad)
            b.headline(f"只有 {only} 校准到了目标 ARL₀ {_f(target, 0)}；{'、'.join(bad)} 没有校准到目标，误报水平不同，不参与排名，"
                       f"所以这次扫描不能判断谁更快。",
                       f"Only {only} was calibrated to the target ARL₀ {_f(target, 0)}; {', '.join(bad)} {'was' if len(bad) == 1 else 'were'} not, "
                       "so their false-alarm levels differ and they are left out of the ranking: this sweep cannot tell which chart is faster.", "warn")
        elif len(segs) == 1:
            (sig_, grp), a, z = segs[0]
            if len(grp) == 1:
                hz = f"在扫描的所有偏移下 {grp[0]} 都显著最快。"
                he = f"{grp[0]} is significantly fastest at every shift scanned."
            else:
                hz = f"在扫描的所有偏移下，{say(segs[0][0])[0]}。"
                he = f"At every shift scanned, {say(segs[0][0])[1]}."
            b.headline(pre_z + hz, pre_e + he, lvl)
        else:
            shown = parts[:4]
            more_z = "；其余见下文" if len(parts) > 4 else ""
            more_e = "; see below for the rest" if len(parts) > 4 else ""
            b.headline(pre_z + "；".join(p_[0] for p_ in shown) + more_z + "。",
                       pre_e + "; ".join(p_[1] for p_ in shown) + more_e + ".", lvl)
            if len(parts) > 4:
                b.add("findings", "各偏移区间：" + "；".join(p_[0] for p_ in parts) + "。",
                      "By shift range: " + "; ".join(p_[1] for p_ in parts) + ".")
        b.add("findings", "“最快”指成对比较中显著领先（与其余每张图之差都超过 2 倍标准误）；差别在 2 倍标准误以内的图写作“相当”，只看数值大小不能判定谁更好。",
              "'Fastest' means significantly ahead in the paired comparison (more than 2 SE ahead of every other chart); charts within 2 SE are called level, and the raw numbers alone cannot rank them.")
        # 只有结果和经典结论一致时才提理论
        types = {c["name"]: c.get("type") for c in charts}
        (_, g_lo), d_lo, _z = segs[0]
        (sig_hi, g_hi), _a, d_hi = segs[-1]
        if (len(segs) > 1 and abs(d_lo) <= 1.0 + 1e-9 and abs(d_hi) >= 2.0 - 1e-9
                and all(types.get(n) in ("ewma", "cusum") for n in g_lo)
                and len(g_hi) == 1 and types.get(g_hi[0]) == "shewhart"):
            mem_z, mem_e = "、".join(g_lo), ", ".join(g_lo)
            b.add("findings", f"这与经典结论一致：{mem_z} 累积历史信息，对小而持续的偏移敏感；Shewhart 只看当前点，对大偏移反应最快。",
                  f"This agrees with the classical result: {mem_e} accumulate past information and are sensitive to small persistent shifts, while Shewhart looks only at the current point and reacts fastest to large shifts.")
        # 量化：最接近 1 的偏移
        cand = [x for x in best if x["delta"] != 0]
        ref = min(cand, key=lambda x: abs(abs(x["delta"]) - 1.0)) if cand else None
        if ref:
            fi = deltas.index(ref["delta"])
            vals = sorted((c["rows"][fi].get(r.get("metric", "arl")), c["name"]) for c in charts
                          if c["rows"][fi].get(r.get("metric", "arl")) is not None)
            if len(vals) > 1 and vals[-1][0]:
                (bv, bn), (wv, wn) = vals[0], vals[-1]
                pct = 100.0 * (1 - bv / wv)
                b.add("findings", f"δ = {_f(ref['delta'], 2)}{unit_zh} 时 {bn} 平均 {_f(bv, 2)} 个样本报警，{wn} 要 {_f(wv, 2)} 个，检测延迟缩短约 {pct:.0f}%。",
                      f"At δ = {_f(ref['delta'], 2)}{unit_en}, {bn} signals after {_f(bv, 2)} samples on average versus {_f(wv, 2)} for {wn}, about {pct:.0f}% shorter delay.")
        noisy = [x for x in best if x.get("significant") is False]
        if noisy:
            ds = "、".join(_f(x["delta"], 2) for x in noisy[:8])
            b.add("findings", f"δ = {ds} 时最优图与其他图的差异在蒙特卡洛误差内（成对比较 |差| ≤ 2 倍标准误），不能据此判定谁更好。",
                  f"At δ = {ds.replace('、', ', ')} the best chart's advantage is within Monte Carlo error (paired |difference| ≤ 2 SE), so no winner can be declared.")
        sig = [x for x in best if x.get("significant")]
        if sig:
            b.add("findings", f"其余 {len(sig)} 个偏移点上最优图在成对比较中显著领先（共同随机数使比较更灵敏）。",
                  f"At the other {len(sig)} shifts the best chart is significantly ahead in the paired comparison (common random numbers sharpen the comparison).")
    elif len(charts) > 1 and bad and len(bad) == len(charts):
        b.headline(f"没有一张图校准到目标 ARL₀ {_f(target, 0)}（{'、'.join(bad)}），误报水平各不相同，不能排名比较；请把精度调高或换校准方法再扫描。",
                   f"No chart was calibrated to the target ARL₀ {_f(target, 0)} ({', '.join(bad)}), so their false-alarm levels differ and "
                   "they cannot be ranked; raise the precision or change the calibration method and sweep again.", "warn")
    elif best:
        b.headline(f"{charts[0]['name']} 的 ARL 曲线：ARL₀ 校准到 {_f(target, 0)}，随偏移增大 {mz}迅速下降。",
                   f"ARL curve of {charts[0]['name']}: ARL₀ calibrated to {_f(target, 0)}, and {me} drops quickly as the shift grows.", "good")
    # SDRL：在控稳健性与失控波动
    sd0 = [(c["rows"][i0].get("sdrl"), c["rows"][i0].get("n") or 1, c["name"]) for c in charts if c["rows"][i0].get("sdrl")]
    if len(sd0) > 1:
        s_min, s_max = min(sd0), max(sd0)
        # 近似几何分布时样本 SD 的标准误约为 SD·√(2/n)
        noise = 2.0 * math.hypot(s_min[0] * math.sqrt(2.0 / s_min[1]), s_max[0] * math.sqrt(2.0 / s_max[1]))
        if s_max[0] - s_min[0] <= noise:
            b.add("findings", f"各图在控 SDRL 相近（{_f(s_min[0], 1)}–{_f(s_max[0], 1)}），差异在抽样误差内；SDRL/ARL₀ ≈ 1 是正常的（运行长度近似几何分布），"
                              "ARL₀ 达标且 SDRL 不偏大，说明在控时表现稳健。",
                  f"In-control SDRLs are similar ({_f(s_min[0], 1)}–{_f(s_max[0], 1)}) and within sampling error; SDRL/ARL₀ ≈ 1 is normal (run lengths are roughly geometric). "
                  "With ARL₀ on target and no inflated SDRL, in-control behaviour is robust.")
            sd0 = []
    if sd0:
        s_min = min(sd0)
        b.add("findings", f"在控时 SDRL/ARL₀ ≈ 1 是正常的（运行长度近似几何分布）；{s_min[2]} 的在控 SDRL 最小（{_f(s_min[0], 1)}），"
                          "在 ARL₀ 达标的前提下 SDRL 较小说明很早误报和极长不报警都更少，在控时更稳健。",
              f"In control, SDRL/ARL₀ ≈ 1 is normal (run lengths are roughly geometric); {s_min[2]} has the smallest in-control SDRL ({_f(s_min[0], 1)}). "
              "With ARL₀ on target, a smaller SDRL means fewer very early false alarms and fewer very long runs, i.e. more robust in-control behaviour.")
    # 马尔可夫链参考值核对
    gaps = []
    for c in charts:
        for row in c["rows"]:
            if row.get("arl_markov") and row.get("arl") and row.get("se"):
                gaps.append(abs(row["arl"] - row["arl_markov"]) / row["se"])
    if gaps:
        within = sum(g <= 2.5 for g in gaps) / len(gaps)
        b.add("findings", f"蒙特卡洛 ARL 与马尔可夫链参考值对照：{100 * within:.0f}% 的格子相差在 2.5 倍标准误以内，模拟结果可信。",
              f"Monte Carlo ARLs versus Markov-chain reference values: {100 * within:.0f}% of cells agree within 2.5 SE, supporting the simulation.")

    # ---- 注意事项
    if bad:
        b.level = "warn"
        b.add("cautions", "这些图的校准 ARL₀ 明显偏离目标，它们的 ARL₁ 不能和其他图公平比较：" + "、".join(bad),
              "These charts are clearly off the ARL₀ target, so their ARL₁ is not a fair comparison: " + ", ".join(bad))
    if loose:
        b.add("cautions", f"这些图的校准 ARL₀ 超出通过带，但差距仍在相对容差加 {_f(PASS_K_SE, 2)} 倍合成标准误以内：" + "、".join(loose)
                          + "。把“精度”调到“精细”再跑一次（单变量独立同分布时也可以改用马尔可夫链）。",
              f"These charts are outside the pass band but within the relative tolerance plus {_f(PASS_K_SE, 2)} combined SE: " + ", ".join(loose)
              + ". Rerun with the fine precision (or use the Markov-chain method for a univariate iid process).")
    if r["method"] == "markov_chain" and any(c.get("type") == "cusum" for c in charts):
        b.add("cautions", "两侧 CUSUM 的马尔可夫链 ARL 按 1/ARL = 1/ARL⁺ + 1/ARL⁻ 合成（Lucas & Crosier 近似），k = 0.5 时误差很小。",
              "For the two-sided CUSUM the Markov-chain ARL combines the one-sided ARLs via 1/ARL = 1/ARL⁺ + 1/ARL⁻ (Lucas & Crosier approximation); the error is small for k = 0.5.")
    cens = [c["name"] for c in charts if any((row.get("censored") or 0) > 0 for row in c["rows"])]
    if cens:
        b.add("cautions", f"有运行到最大长度 {r['sizes']['horizon']} 仍未报警（截断），表中是受限均值，真实 ARL 会略大：" + "、".join(cens),
              f"Some runs reached the maximum length {r['sizes']['horizon']} without an alarm (censored); the table shows restricted means and the true ARL is slightly larger: " + ", ".join(cens))
    if r.get("metric") == "steady_ced":
        b.add("cautions", f"故障从第 τ = {r['tau']} 个点开始，比较用循环稳态检测延迟：τ 之前的误报只把控制图重置为初值并继续，所有运行都计入；"
                          "显著性按两图各自的标准误判断（|差| > 2·合成 SE）。",
              f"The fault starts at τ = {r['tau']}; the comparison uses the cyclic steady-state delay (false alarms before τ reset the chart and every run counts); "
              "significance uses the two charts' SEs (|difference| > 2 combined SE).")
    elif ced:
        b.add("cautions", f"故障从第 τ = {r['tau']} 个点开始，比较用条件检测延迟 CED（只统计故障前没有误报的运行）；表中 ARL 是从第 1 个点算起的运行长度。",
              f"The fault starts at τ = {r['tau']}; the comparison uses the conditional expected delay (runs without a false alarm before τ); the ARL column counts from the first point.")
    n_oc = r["sizes"]["n_oc"]
    b.add("cautions", f"每个偏移 {n_oc} 次运行，ARL 的蒙特卡洛标准误约为 SDRL/√{n_oc}；两图之差小于约 2 倍标准误时属于随机误差。",
          f"Each shift uses {n_oc} runs, so the Monte Carlo SE of an ARL is about SDRL/√{n_oc}; differences below about 2 SE are noise.")

    from .interpret._common import known_params_caution
    known_params_caution(b)

    # ---- 下一步
    if r.get("precision") != "fine":
        b.add("next", "正式写入论文前把精度调到“精细”（每个偏移 10000 次运行）再跑一次，标准误会小约一半以上。",
              "Before reporting in a paper, rerun with the fine precision (10,000 runs per shift); standard errors shrink by half or more.")
    b.add("next", f"同一种子（{r['config']['seed']}）可完全复现这张表；用“下载 LaTeX”直接得到 booktabs 三线表。",
          f"The same seed ({r['config']['seed']}) reproduces this table exactly; use “Download LaTeX” for a booktabs table.")
    if b.level == "info":
        b.level = "good" if not bad else "warn"
    return b.out()


# ====================================================================== 导出
def _validate_result(res: Any) -> Dict[str, Any]:
    if not isinstance(res, dict) or not isinstance(res.get("charts"), list) or not isinstance(res.get("deltas"), list):
        raise InputError("导出用的结果格式不对，请重新运行扫描")
    for c in res["charts"]:
        if not isinstance(c, dict) or not isinstance(c.get("rows"), list) or len(c["rows"]) != len(res["deltas"]):
            raise InputError("导出用的结果格式不对，请重新运行扫描")
    return res


def _num_or_blank(v):
    if v is None:
        return ""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(v):
        return ""
    return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)


def sweep_csv(res: Dict[str, Any]) -> str:
    """长表：每行一个（控制图, δ）。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    tau_gt1 = any("ced" in row for c in res["charts"] for row in c["rows"])
    has_mk = any("arl_markov" in row for c in res["charts"] for row in c["rows"])
    head = ["chart", "h", "calibration_method", "calibration_arl0", "calibration_se", "target_arl0", "delta",
            "arl", "se", "sdrl", "mrl", "n", "censored"]
    has_ss = any("steady_ced" in row for c in res["charts"] for row in c["rows"])
    head += ["ced", "ced_se", "ced_median"] if tau_gt1 else []     # mrl 从第 1 个观测算起；ced_median 从故障起点算、只计 τ 之后报警的运行
    head += ["steady_ced", "steady_ced_se"] if has_ss else []
    head += ["arl_markov"] if has_mk else []
    # 复现所需的设置每行都写（g3-09）：故障类型、故障起点 τ、每个偏移的运行次数、随机种子
    cfg = res.get("config") or {}
    tail = [str(res.get("fault_type", "")), _num_or_blank(res.get("tau", 1)), _num_or_blank((res.get("sizes") or {}).get("n_oc")),
            _num_or_blank(cfg.get("seed"))]
    head += ["fault_type", "tau", "runs_per_shift", "seed"]
    w.writerow(head)
    for c in res["charts"]:
        cal = c.get("calibration") or {}
        for row in c["rows"]:
            line = [str(c.get("name", "")), _num_or_blank(c.get("h")), cal.get("method", res.get("method", "")),
                    _num_or_blank(cal.get("arl0")), _num_or_blank(cal.get("arl0_se")), _num_or_blank(res.get("target_arl0")),
                    _num_or_blank(row.get("delta")), _num_or_blank(row.get("arl")), _num_or_blank(row.get("se")),
                    _num_or_blank(row.get("sdrl")), _num_or_blank(row.get("mrl")), _num_or_blank(row.get("n")),
                    _num_or_blank(row.get("censored"))]
            if tau_gt1:
                line += [_num_or_blank(row.get("ced")), _num_or_blank(row.get("ced_se")), _num_or_blank(row.get("ced_median"))]
            if has_ss:
                line += [_num_or_blank(row.get("steady_ced")), _num_or_blank(row.get("steady_ced_se"))]
            if has_mk:
                line.append(_num_or_blank(row.get("arl_markov")))
            w.writerow(line + tail)
    return buf.getvalue()


_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
        "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def _tex(s: Any) -> str:
    s = "".join(_TEX.get(ch, ch) for ch in str(s))
    return s.replace("lambda=", r"$\lambda$=").replace("λ", r"$\lambda$").replace("δ", r"$\delta$")


def _fmt_arl(v) -> str:
    if v is None:
        return "--"
    v = float(v)
    return f"{v:.1f}" if v >= 100 else f"{v:.2f}"


def _fmt_se(v) -> str:
    if v is None:
        return "--"
    v = float(v)
    return f"{v:.1f}" if v >= 10 else f"{v:.2f}"


def _caption_setup(res: Dict[str, Any]) -> str:
    """表题里写 ARL 口径、故障起点 τ、每个偏移的运行次数和随机种子（g3-09），读者照着能复现。"""
    tau = int(res.get("tau") or 1)
    if tau <= 1:
        kind = r"Zero-state ARL (fault present from the first observation, $\tau = 1$)"
    elif res.get("steady") == "cyclic":
        kind = rf"Cyclic steady-state delay (fault starts at observation $\tau = {tau}$)"
    else:
        kind = rf"Conditional expected delay (fault starts at observation $\tau = {tau}$; runs with a false alarm before $\tau$ excluded)"
    n_oc = (res.get("sizes") or {}).get("n_oc")
    seed = (res.get("config") or {}).get("seed")
    parts = [kind]
    if n_oc:
        parts.append(f"{int(n_oc):,} runs per shift".replace(",", "{,}"))
    if seed is not None:
        parts.append(f"random seed {_tex(seed)}")
    return "; ".join(parts) + "."


def sweep_latex(res: Dict[str, Any]) -> str:
    """booktabs 三线表：行 = 偏移 δ，列 = 控制图，单元格为 “ARL (SE)”；每行（δ ≠ 0）最小值和与它在误差内并列的图一起加粗。"""
    charts, deltas = res["charts"], res["deltas"]
    ced = res.get("metric") in ("ced", "steady_ced")
    key, sek = ("ced", "ced_se") if ced else ("arl", "se")
    if res.get("metric") == "steady_ced":
        key, sek = "steady_ced", "steady_ced_se"
    target = res.get("target_arl0")
    method = {"mc_bisect": "Monte Carlo bisection", "robbins_monro": "Robbins--Monro stochastic approximation",
              "markov_chain": "Markov-chain approximation"}.get(res.get("method"), str(res.get("method", "")))
    lines = ["% 需要在导言区加入 \\usepackage{booktabs}",
             r"\begin{table}[htbp]", r"\centering",
             r"\caption{" + (("Cyclic steady-state delay" if key == "steady_ced" else "Conditional expected delay") if ced else "ARL") + f" profile under {_tex(res.get('fault_type', 'mean_shift'))}"
             + f" after calibrating every chart to ARL$_0$ = {_f(target, 1) if target else '--'} ({method}). "
             + "Monte Carlo standard errors in parentheses; at each shift, bold marks the smallest value together with every chart "
             + "whose paired difference from it is within 2 standard errors (ties within Monte Carlo error; no multiple-comparison adjustment)"
             + ("; the $\\delta = 0$ row is the independently verified in-control ARL$_0$ (run length from the first observation)"
                if ced and 0 in [float(d) for d in deltas] else "") + ". " + _caption_setup(res) + "}",
             r"\label{tab:arl-sweep}",
             r"\begin{tabular}{l" + "c" * len(charts) + "}", r"\toprule",
             r"$\delta$ & " + " & ".join(_tex(c.get("name", "")) for c in charts) + r" \\",
             r"\midrule",
             r"$h$ & " + " & ".join(f"{float(c['h']):.4f}" if c.get("h") is not None else "--" for c in charts) + r" \\",
             r"\midrule"]
    bests = res.get("best") or []
    for fi, d in enumerate(deltas):
        # δ = 0 一行固定给复核的在控 ARL₀（从第 1 个观测算起）：CED / 循环稳态口径在 δ = 0 时不是 ARL₀
        k, sk = ("arl", "se") if d == 0 else (key, sek)
        vals = [c["rows"][fi].get(k) for c in charts]
        finite = [v for v in vals if v is not None]
        bmin = min(finite) if (finite and d != 0 and len(charts) > 1) else None
        bx = bests[fi] if fi < len(bests) and isinstance(bests[fi], dict) else {}
        bold = ({bx["best"], *(bx.get("ties") or [])} if bmin is not None and bx.get("best") else set())
        cells = []
        for c, v in zip(charts, vals):
            txt = f"{_fmt_arl(v)} ({_fmt_se(c['rows'][fi].get(sk))})"
            on = (c.get("name") in bold) if bold else (bmin is not None and v == bmin)
            cells.append(r"\textbf{" + txt + "}" if on and v is not None else txt)
        lines.append(f"{float(d):.2f} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    return "\n".join(lines)


def _fname(res: Dict[str, Any], ext: str) -> str:
    t = res.get("target_arl0")
    return f"arl_sweep_{res.get('fault_type', 'shift')}_arl0_{int(t) if t else 'x'}.{ext}"


# ====================================================================== 接口
def sweep_api(req: Dict[str, Any]) -> Dict[str, Any]:
    fmt = req.get("format")
    if fmt not in (None, "", "json", "csv", "latex"):
        raise InputError("导出格式须为 CSV 或 LaTeX")
    if fmt in ("csv", "latex"):
        res = _validate_result(req["result"]) if req.get("result") is not None else sweep(req)
        try:
            text = sweep_csv(res) if fmt == "csv" else sweep_latex(res)
        except (KeyError, TypeError, ValueError, IndexError):
            raise InputError("导出用的结果格式不对，请重新运行扫描")
        return {"text": text, "filename": _fname(res, "csv" if fmt == "csv" else "tex")}
    return sweep(req)
