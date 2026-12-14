"""多图对比与故障定位。

两种用法：
1. 蒙特卡洛：同一过程、同一故障下，各控制图先校准到同一目标 ARL₀，再用同一随机流（成对设计）评价
   ARL₁ / CED、检出率、误报率，和最优者做成对比较；多元过程另用若干条路径评价故障定位准确率。
2. 带标签的真实数据：用第一阶段（在控）数据估计均值和协方差、标准化后，把各控制图的控制限按
   目标 ARL₀ 校准（蒙特卡洛或第一阶段经验分位数），再在整段数据上统计误报、检出、检测延迟和定位。

只依赖 numpy 和本项目的引擎，与“模拟”页使用同一套过程、故障和控制图定义。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ..engine.charts import ChartState, ChartSpec
from ..engine.metrics import RunLengths, summarize
from ..engine.path import chart_on_path, simulate_path
from ..engine.process import FaultSpec, ProcessSpec
from ..engine.simulate import PURPOSE, calibrate_h, judge_ic, make_rng, simulate_run_lengths
from . import interpret
from .api import LIMITS, InputError, _charts, _dataset, _num, parse_fault, parse_process

LOC_PURPOSE = 11          # 定位评价用的随机流，与校准/验证/失控评价分开
MAX_LOC_PATHS = 1000
MAX_LOC_HORIZON = 2000
LOC_LAMBDA = 0.2          # 定位用的 EWMA 平滑系数
MAX_ROWS = 20000          # 真实数据最多行数
MAX_COLS = 20


def _r(v, nd=6):
    if v is None:
        return None
    v = float(v)
    if not math.isfinite(v):
        return None
    return float(f"{v:.{nd}g}")


# ====================================================================== 定位
def localize(x: np.ndarray, t_alarm: int, sigma_inv: np.ndarray, method: str = "conditional",
             lam: float = LOC_LAMBDA) -> int:
    """在报警时刻 t_alarm（1 起算）判断是哪个变量出了问题，返回变量下标（0 起算）。

    x 为已中心化（在控均值为 0）的 (n, p) 数据。先对每个变量做 EWMA 平滑（λ=0.2），再
    - conditional：r_j = (Σ⁻¹z)_j / √(Σ⁻¹)_jj，即“只有第 j 个变量偏移”的最优检验统计量，考虑了变量间相关；
    - marginal：r_j = z_j / √Σ_jj，只看各变量自己。
    取 |r_j| 最大者。
    """
    z = np.zeros(x.shape[1])
    for t in range(t_alarm):
        z = lam * x[t] + (1 - lam) * z
    if method == "marginal":
        sig = np.linalg.inv(sigma_inv)
        r = z / np.sqrt(np.diag(sig))
    else:
        r = (sigma_inv @ z) / np.sqrt(np.diag(sigma_inv))
    return int(np.argmax(np.abs(r)))


# ====================================================================== 蒙特卡洛
def _rl_metrics(rl: RunLengths, window: int) -> Dict[str, Any]:
    s = summarize(rl)
    tau = rl.tau or 1
    surv = rl.run_length >= tau
    delay = (rl.run_length - tau + 1)
    det = rl.event & surv & (delay <= window)
    n_surv = int(surv.sum())
    rate = float(det.sum() / n_surv) if n_surv else None
    out = {"arl": s["restricted_mean"], "mcse": s["mcse"], "sdrl": s["sd"], "median": s["median"], "q90": s["q90"],
           "censored": s["censored"], "detect_rate": rate,
           "detect_rate_se": math.sqrt(rate * (1 - rate) / n_surv) if n_surv and rate is not None else None}
    if tau > 1:
        out.update({"ced": s.get("restricted_ced"), "ced_mcse": s.get("ced_mcse"), "ced_sd": s.get("ced_sd"),
                    "p_false_before_tau": s.get("p_alarm_before_tau")})
    return {k: _r(v) if isinstance(v, (float, np.floating)) else v for k, v in out.items()}


def _paired(a: RunLengths, b: RunLengths) -> Optional[Dict[str, Any]]:
    """两种控制图在同一批路径上的检测延迟之差（a − b）及其标准误。"""
    tau = a.tau or 1
    both = (a.run_length >= tau) & (b.run_length >= tau)
    if both.sum() < 10:
        return None
    d = (a.run_length[both] - b.run_length[both]).astype(float)
    sd = float(d.std(ddof=1))
    se = sd / math.sqrt(d.size)
    return {"diff": _r(d.mean()), "se": _r(se), "n": int(d.size),
            "significant": bool(se > 0 and abs(d.mean()) > 2 * se) or (se == 0 and d.mean() != 0)}


def simulation(req: Dict[str, Any]) -> Dict[str, Any]:
    process = parse_process(req.get("process", {}))
    charts = _charts(req, process)
    fault_req = req.get("fault", {"type": "mean_shift"})
    ftype = fault_req.get("type", "mean_shift")
    if ftype == "none":
        raise InputError("对比需要选择一种故障类型")
    deltas = fault_req.get("deltas", [0.5, 1.0])
    if not isinstance(deltas, list) or not 1 <= len(deltas) <= LIMITS["deltas"]:
        raise InputError(f"偏移量须为 1–{LIMITS['deltas']} 个数字")
    faults = [parse_fault(fault_req, d, process=process) for d in deltas]
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    n_cal = _num(req, "n_cal", 2000, 200, LIMITS["n_cal"], int)
    n_val = _num(req, "n_val", 2000, 200, LIMITS["n_val"], int)
    n_oc = _num(req, "n_oc", 1000, 100, LIMITS["n_oc"], int)
    window = _num(req, "window", 10, 1, 10000, int)
    n_loc = _num(req, "n_loc", 100, 0, MAX_LOC_PATHS, int) if process.dim > 1 else 0
    loc_method = req.get("loc_method", "conditional")
    if loc_method not in ("conditional", "marginal"):
        raise InputError("定位方法须为 conditional 或 marginal")
    horizon = int(max(20 * target, 2000))

    rows, oc_raw = [], []
    for ci, chart in enumerate(charts):
        cal = calibrate_h(process, chart, target, n_cal, horizon, seed, ci)
        h = cal["h"]
        ic = simulate_run_lengths(process, chart, h, n_val, horizon, make_rng(seed, ci, PURPOSE["validation"]))
        ics = summarize(ic)
        status = judge_ic(ics["restricted_mean"], ics["mcse"], target, 0.05, 0.03, cal.get("calibration_mcse"))
        p_fa_window = float(np.mean(ic.event & (ic.run_length <= window)))
        raws, oc = [], []
        for fi, fault in enumerate(faults):
            r = simulate_run_lengths(process, chart, h, n_oc, horizon, make_rng(seed, PURPOSE["oc"], fi), fault,
                                     paired=True)
            raws.append(r)
            oc.append({"delta": fault.delta, **_rl_metrics(r, window)})
        oc_raw.append(raws)
        rows.append({"name": chart.label(), "h": _r(h), "arl0": _r(ics["restricted_mean"]), "arl0_mcse": _r(ics["mcse"]),
                     "arl0_ratio": _r(ics["restricted_mean"] / target), "status": status,
                     "false_alarm_rate": _r(1.0 / ics["restricted_mean"]) if ics["restricted_mean"] else None,
                     "p_false_in_window": _r(p_fa_window), "ic_censored": _r(ics["censored"]), "oc": oc})

    tau = faults[0].tau
    key = "ced" if tau > 1 else "arl"
    best = []
    for fi, fault in enumerate(faults):
        vals = [rows[ci]["oc"][fi].get(key) for ci in range(len(charts))]
        ok = [i for i, v in enumerate(vals) if v is not None]
        b = min(ok, key=lambda i: vals[i]) if ok else None
        ties = []
        for ci in range(len(charts)):
            cmp_ = None if b is None or ci == b else _paired(oc_raw[ci][fi], oc_raw[b][fi])
            rows[ci]["oc"][fi]["vs_best"] = cmp_
            if ci != b and cmp_ is not None and not cmp_["significant"]:
                ties.append(rows[ci]["name"])
        best.append({"delta": fault.delta, "best": rows[b]["name"] if b is not None else None, "ties": ties})

    loc = None
    if n_loc and process.dim > 1:
        loc = _sim_localization(process, charts, [r["h"] for r in rows], faults, seed, n_loc, loc_method, horizon)

    out = {"mode": "simulation", "process": process.label(), "dim": process.dim, "fault_type": ftype, "tau": tau,
           "target_arl0": target, "window": window, "metric": key, "results": rows, "best": best,
           "localization": loc, "sizes": {"n_cal": n_cal, "n_val": n_val, "n_oc": n_oc, "n_loc": n_loc},
           "seed": seed, "shift_dir": process.shift_dir if process.dim > 1 else None,
           "config": {"process": process.to_dict(), "charts": [c.to_dict() for c in charts],
                      "fault": {"type": ftype, "deltas": [f.delta for f in faults], "tau": tau,
                                "drift_period": faults[0].drift_period},
                      "target_arl0": target, "seed": seed, "window": window}}
    out["interpretation"] = interpret.compare(out)
    return out


def _sim_localization(process: ProcessSpec, charts: Sequence[ChartSpec], hs: Sequence[float],
                      faults: Sequence[FaultSpec], seed: int, n_loc: int, method: str, horizon: int):
    """在 n_loc 条模拟路径上，取各控制图在故障后的第一次报警，判断偏移的变量，统计判对的比例。"""
    sigma_inv = np.linalg.inv(process.covariance())
    true_set = {0} if process.shift_dir == "first" else set(range(process.dim))
    length_cap = min(MAX_LOC_HORIZON, horizon)
    res = []
    for fi, fault in enumerate(faults):
        length = fault.tau - 1 + length_cap
        hits = np.zeros(len(charts), dtype=int)
        alarmed = np.zeros(len(charts), dtype=int)
        counts = np.zeros((len(charts), process.dim), dtype=int)
        for k in range(n_loc):
            x = simulate_path(process, length, int(make_rng(seed, LOC_PURPOSE, fi, k).integers(2**31 - 1)), fault)
            for ci, chart in enumerate(charts):
                st = chart_on_path(chart, x, hs[ci], process)
                first = next((a for a in st["alarms"] if a >= fault.tau), None)
                if first is None:
                    continue
                j = localize(x, first, sigma_inv, method)
                alarmed[ci] += 1
                counts[ci, j] += 1
                hits[ci] += j in true_set
        res.append({"delta": fault.delta, "charts": [
            {"alarmed": int(alarmed[ci]), "accuracy": _r(hits[ci] / alarmed[ci]) if alarmed[ci] else None,
             "accuracy_se": _r(math.sqrt((hits[ci] / alarmed[ci]) * (1 - hits[ci] / alarmed[ci]) / alarmed[ci]))
             if alarmed[ci] else None,
             "picked": [int(c) for c in counts[ci]]} for ci in range(len(charts))]})
    return {"method": method, "true_vars": sorted(int(v) + 1 for v in true_set), "n_paths": n_loc,
            "trivial": process.shift_dir == "all", "by_delta": res,
            "note": "每条路径取故障后的第一次报警，用报警前各变量的 EWMA（λ=0.2）判断是哪个变量偏移"}


# ====================================================================== 带标签的真实数据
def run_with_restarts(chart: ChartSpec, x: np.ndarray, h: float, process: ProcessSpec,
                      restart_after: Sequence[int] = ()) -> Dict[str, Any]:
    """在一条序列上运行控制图，每次报警后、以及 restart_after 中的位置（0 起算，含）之后都重新开始，
    相当于“报警后排查、处理完重新启动监控”。这样正常段的每点误报率才近似 1/ARL₀。"""
    import copy
    fresh = ChartState(chart, 1, process)
    template = copy.deepcopy(fresh)
    cs, t = fresh, 0
    stops = set(int(i) for i in restart_after)
    stat = np.empty(x.shape[0])
    alarm = np.zeros(x.shape[0], dtype=bool)
    for i in range(x.shape[0]):
        t += 1
        stat[i] = cs.update(x[i:i + 1], t)[0]
        if stat[i] > h:
            alarm[i] = True
        if alarm[i] or i in stops:
            cs, t = copy.deepcopy(template), 0
    return {"stat": stat, "alarm": alarm}


def _label_vector(values: List[Any], normal: Optional[str]) -> np.ndarray:
    """把标签列转成 0（正常）/ 1（故障）。数值列：0 为正常；文字列：等于 normal 的为正常。"""
    out = np.zeros(len(values), dtype=int)
    for i, v in enumerate(values):
        if v is None or (isinstance(v, float) and math.isnan(v)):
            out[i] = -1
        elif normal is not None:
            out[i] = 0 if str(v).strip() == str(normal).strip() else 1
        else:
            try:
                out[i] = 0 if float(v) == 0 else 1
            except (TypeError, ValueError):
                raise InputError("标签列不是 0/1 数字时，请指定代表“正常”的取值")
    return out


def _segments(lab: np.ndarray) -> List[List[int]]:
    seg, start = [], None
    for i, v in enumerate(lab):
        if v == 1 and start is None:
            start = i
        elif v != 1 and start is not None:
            seg.append([start, i - 1]); start = None
    if start is not None:
        seg.append([start, len(lab) - 1])
    return seg


def labeled(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    cols = req.get("columns") or []
    if isinstance(cols, str):
        cols = [cols]
    if not cols or len(cols) > MAX_COLS:
        raise InputError(f"请选择 1–{MAX_COLS} 个数值列")
    for c in cols:
        if c not in ds.columns or not ds.is_numeric(c):
            raise InputError(f"“{c}”不是数值列")
    lab_col = req.get("label")
    if not lab_col or lab_col not in ds.columns:
        raise InputError("请选择标签列（哪些行是故障）")
    X = np.column_stack([np.asarray(ds.numeric(c), dtype=float) for c in cols])
    n = X.shape[0]
    if n > MAX_ROWS:
        raise InputError(f"数据最多 {MAX_ROWS} 行")
    normal = req.get("normal")
    normal = None if normal in (None, "") else str(normal)
    if ds.is_numeric(lab_col) and normal is None:
        raw_lab = [None if not math.isfinite(v) else float(v) for v in ds.numeric(lab_col)]
    else:
        raw_lab = [None if v in (None, "") else v for v in ds.text(lab_col)]
    lab = _label_vector(raw_lab, normal)
    keep = ~np.isnan(X).any(axis=1) & (lab >= 0)
    dropped = int((~keep).sum())
    X, lab = X[keep], lab[keep]
    idx_orig = np.flatnonzero(keep) + 1
    n = X.shape[0]
    p = X.shape[1]

    first_fault = int(np.argmax(lab == 1)) if (lab == 1).any() else n
    phase1 = req.get("phase1")
    phase1 = first_fault if phase1 in (None, "", 0) else _num(req, "phase1", first_fault, 2, n, int)
    if phase1 < max(10, 2 * p + 2):
        raise InputError(f"第一阶段（估计参数用）至少要 {max(10, 2 * p + 2)} 行正常数据，现在只有 {phase1} 行")
    if (lab[:phase1] == 1).any():
        raise InputError("第一阶段里有标为故障的行；请把第一阶段设为第一个故障之前的行数")
    if not (lab[phase1:] == 1).any():
        raise InputError("第一阶段之后没有标为故障的行，无法评价检出")

    mu = X[:phase1].mean(axis=0)
    if p == 1:
        sd = X[:phase1].std(ddof=1)
        if not sd > 0:
            raise InputError("第一阶段数据没有波动，无法标准化")
        Z = (X - mu) / sd
        cov = np.array([[sd * sd]])
    else:
        cov = np.cov(X[:phase1], rowvar=False)
        try:
            L = np.linalg.cholesky(cov)
        except np.linalg.LinAlgError:
            raise InputError("第一阶段数据的协方差矩阵不可逆（变量之间完全相关或某列不变），请去掉多余的列")
        Z = np.linalg.solve(L, (X - mu).T).T     # 白化：在控时近似独立标准正态
    process = ProcessSpec(dim=p) if p > 1 else ProcessSpec()
    charts = _charts(req, process)
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    calib = req.get("calibration", "simulated")
    if calib not in ("simulated", "empirical"):
        raise InputError("校准方式须为 simulated 或 empirical")
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    n_cal = _num(req, "n_cal", 2000, 200, LIMITS["n_cal"], int)
    loc_method = req.get("loc_method", "conditional")
    cause_col = req.get("cause_column") or None
    causes = None
    if cause_col:
        if cause_col not in ds.columns:
            raise InputError("找不到故障变量列")
        allc = ds.text(cause_col)
        causes = [str(allc[i]).strip() or None for i in np.flatnonzero(keep)]

    zx = Z if p > 1 else Z[:, 0]
    segs = _segments(lab)
    segs = [s for s in segs if s[0] >= phase1]
    ic_idx = np.flatnonzero((lab == 0) & (np.arange(n) >= phase1))
    oc_idx = np.flatnonzero((lab == 1) & (np.arange(n) >= phase1))
    sigma_inv = np.linalg.inv(np.corrcoef(X[:phase1], rowvar=False)) if p > 1 else None
    xc = (X - mu) / np.sqrt(np.diag(cov)) if p > 1 else None

    rows, stats_out = [], []
    for ci, chart in enumerate(charts):
        if calib == "simulated":
            h = calibrate_h(process, chart, target, n_cal, int(max(20 * target, 2000)), seed, ci)["h"]
        else:
            s1 = run_with_restarts(chart, zx[:phase1], math.inf, process)["stat"]
            s1 = s1[np.isfinite(s1)]
            h = float(np.quantile(s1, 1 - 1 / target)) if s1.size else 1.0
            h = h if h > 0 else 1e-9
        st = run_with_restarts(chart, zx, h, process, restart_after=[b for _, b in segs])
        alarm = st["alarm"]
        fa = int(alarm[ic_idx].sum())
        seg_rows = []
        for a, b in segs:
            hit = np.flatnonzero(alarm[a:b + 1])
            seg_rows.append({"start": int(idx_orig[a]), "end": int(idx_orig[b]), "length": b - a + 1,
                             "detected": bool(hit.size), "delay": int(hit[0] + 1) if hit.size else None})
        det = [s for s in seg_rows if s["detected"]]
        loc = None
        if p > 1 and det:
            right, total, picked = 0, 0, [0] * p
            for (a, b), s in zip(segs, seg_rows):
                if not s["detected"]:
                    continue
                t_alarm = a + s["delay"]
                j = localize(xc, t_alarm, sigma_inv, loc_method)
                picked[j] += 1
                if causes is not None:
                    truth = causes[t_alarm - 1]
                    if truth:
                        total += 1
                        right += truth == cols[j]
            loc = {"picked": picked, "checked": total, "accuracy": _r(right / total) if total else None}
        rows.append({"name": chart.label(), "h": _r(h),
                     "false_alarms": fa, "n_ic": int(ic_idx.size),
                     "false_alarm_rate": _r(fa / ic_idx.size) if ic_idx.size else None,
                     "empirical_arl0": _r(ic_idx.size / fa) if fa else None,
                     "detect_rate_points": _r(alarm[oc_idx].mean()) if oc_idx.size else None,
                     "segments_detected": len(det), "n_segments": len(seg_rows),
                     "mean_delay": _r(np.mean([s["delay"] for s in det])) if det else None,
                     "median_delay": _r(np.median([s["delay"] for s in det])) if det else None,
                     "segments": seg_rows[:200], "localization": loc})
        stride = max(1, n // 2000)
        stats_out.append({"name": chart.label(), "h": _r(h), "stride": stride,
                          "stat": [_r(min(v, 1e9), 5) for v in st["stat"][::stride]],
                          "alarms": [int(i) for i in np.flatnonzero(alarm)][:2000]})

    lag1 = None
    if phase1 > 10:
        z1 = Z[:phase1, 0]
        lag1 = _r(np.corrcoef(z1[:-1], z1[1:])[0, 1])
    out = {"mode": "labeled", "dataset": ds.name, "columns": cols, "label": lab_col, "n_rows": int(n),
           "dropped": dropped, "phase1": int(phase1), "target_arl0": target, "calibration": calib,
           "n_ic": int(ic_idx.size), "n_oc": int(oc_idx.size), "n_segments": len(segs), "lag1": lag1,
           "has_ml": any(c.type == "library" and c.library_chart().family == "ml" for c in charts),
           "segments": [[int(idx_orig[a]), int(idx_orig[b])] for a, b in segs][:200],
           "labels_stride": [int(v) for v in lab[::max(1, n // 2000)]],
           "results": rows, "stats": stats_out, "cause_column": cause_col,
           "config": {"dataset": ds.name, "columns": cols, "label": lab_col, "normal": req.get("normal"),
                      "phase1": int(phase1), "charts": [c.to_dict() for c in charts], "target_arl0": target,
                      "calibration": calib, "seed": seed}}
    out["interpretation"] = interpret.compare(out)
    return out


def compare_api(req: Dict[str, Any]) -> Dict[str, Any]:
    mode = req.get("mode", "simulation")
    if mode == "simulation":
        return simulation(req)
    if mode == "labeled":
        return labeled(req)
    raise InputError("mode 须为 simulation 或 labeled")
