"""多图对比：把“因果数据设计”里的结构方程模型当作模拟过程。

请求（/api/compare，mode = simulation，带 causal 字段）::

    {"mode": "simulation",
     "causal": {"text": "x1 = e1\\nx2 = 0.8*x1 + e2 …", "columns": ["x1", "x2", "x3"], "burn_in": 200},
     "fault": {"type": "mean_shift", "root": "x2", "mode": "propagate", "tau": 1, "deltas": [0.5, 1, 2],
               "period": 50, "prob": 0.05},
     "charts": [...], "target_arl0": 200, "seed": 1, "n_cal": 2000, "n_val": 2000, "n_oc": 1000,
     "window": 10, "n_loc": 100, "loc_method": "conditional"}

做法与“模拟”页的过程相同，只是在控数据和失控数据都由结构方程逐期生成：
1. 用 2 万个在控模拟点估计所选变量的均值 μ 和协方差 Σ（当作已知参数），白化后交给控制图
   （T²、MEWMA、MCUSUM 等对白化仿射不变；PCA、机器学习图在标准化空间里用，与带标签对比同一约定）；
2. 每张图的控制限按目标 ARL₀ 用在控的结构方程路径校准（与带标签对比的 _calibrate_draws 同一做法），
   再用新的随机数独立验证 ARL₀；
3. 故障加在指定的根因变量上（沿方程传播到下游，或只改这个变量的观测值），对每个 δ 用同一批随机路径评价
   ARL₁ / CED、检出率，和最优者做成对比较；多元时另评价报警后定位到根因变量的准确率。
δ 以根因变量自己的噪声标准差为单位（与因果数据设计页一致）。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np

from ..engine import jobctl
from ..engine import causal
from ..engine.causal import CausalError
from ..engine.causal_batch import SemBatch, in_control_moments
from ..engine.metrics import RunLengths, summarize
from ..engine.process import ProcessSpec
from ..engine.simulate import PURPOSE, judge_ic, make_rng
from . import interpret
from .api import LIMITS, InputError, _charts, _num, obj_field
from .compare import (LOC_PURPOSE, MAX_LOC_HORIZON, MAX_LOC_PATHS, _calibrate_draws, _chart_kind, _paired, _r,
                      _rl_metrics, _state_factory, localize)

MAX_VARS = 20
FAULT_EN = {"mean_shift": "mean shift", "variance_scale": "variance inflation", "drift": "gradual drift",
            "cyclic": "cyclic disturbance", "spike": "random spikes"}


class _WhiteDraw:
    """结构方程路径 → 白化后的观测（n 条并行），接口与 compare._Draw 相同（start / __call__ / keep）。"""

    def __init__(self, sb: SemBatch, mu: np.ndarray, L: np.ndarray):
        self.sb, self.mu, self.L = sb, mu, L

    def start(self, n: int) -> None:
        self.sb.start(n)

    def __call__(self, n: int) -> np.ndarray:
        x = self.sb()
        return np.linalg.solve(self.L, (x - self.mu).T).T

    def keep(self, mask: np.ndarray) -> None:
        self.sb.keep(mask)


def _run_lengths(factory, draw, M, h: float, n: int, horizon: int, univariate: bool,
                 tau: Optional[int] = None) -> RunLengths:
    """n 条并行路径上控制图第一次超过 h 的时刻（1 起算）；到 horizon 还没报警的记为删失。"""
    cs = factory(n)
    draw.start(n)
    idx = np.arange(n)
    rl = np.full(n, horizon, dtype=np.int64)
    ev = np.zeros(n, dtype=bool)
    for t in range(1, horizon + 1):
        if t % 200 == 0:
            jobctl.check()
        z = draw(idx.size)
        x = z if M is None else z @ M.T
        st = np.asarray(cs.update(x[:, 0] if univariate else x, t), dtype=float)
        hit = ~(st <= h)          # NaN 也算越限
        if hit.any():
            rl[idx[hit]] = t
            ev[idx[hit]] = True
            keep = ~hit
            idx = idx[keep]
            cs.keep(keep)
            draw.keep(keep)
            if idx.size == 0:
                break
    return RunLengths(rl, ev, horizon, tau)


def _first_alarms(factory, draw, M, h: float, n: int, length: int, univariate: bool, tau: int):
    """定位用：n 条路径各跑 length 期，记下标准化后的整段观测和 τ 之后的第一次报警（没有为 None）。"""
    cs = factory(n)
    draw.start(n)
    first = np.zeros(n, dtype=np.int64)
    Z = np.empty((length, n, draw.L.shape[0]))
    for t in range(1, length + 1):
        z = draw(n)
        Z[t - 1] = z
        x = z if M is None else z @ M.T
        st = np.asarray(cs.update(x[:, 0] if univariate else x, t), dtype=float)
        new = (first == 0) & ~(st <= h) & (t >= tau)
        first[new] = t
    return Z, first


def _model_from(c: Dict[str, Any]) -> causal.Model:
    try:
        if c.get("model") is not None:
            return causal.from_spec(c["model"])
        txt = c.get("text")
        if not isinstance(txt, str) or not txt.strip():
            raise InputError("请填写因果模型的结构方程（可以到“因果数据设计”页编辑，再回来选“因果数据设计页的模型”）",
                             field="causal")
        return causal.parse_text(txt, c.get("kind") or None)
    except CausalError as e:
        raise InputError(f"因果模型：{e}", field="causal")


def causal_simulation(req: Dict[str, Any]) -> Dict[str, Any]:
    c = obj_field(req, "causal", "因果模型过程设置", {})
    m = _model_from(c)
    cols = c.get("columns") or list(m.names)
    if isinstance(cols, str):
        cols = [cols]
    if not isinstance(cols, list) or not cols or not all(isinstance(v, str) for v in cols):
        raise InputError("请从因果模型的变量里选要监控的变量", field="causal")
    bad = [v for v in cols if v not in m.index]
    if bad:
        raise InputError(f"这些变量不在因果模型里：{'、'.join(bad)}", field="causal")
    cols = [v for v in m.names if v in cols]
    if len(cols) > MAX_VARS:
        raise InputError(f"一次最多监控 {MAX_VARS} 个变量", field="causal")
    p = len(cols)
    burn = _num(c, "burn_in", 200, 0, causal.LIMITS["burn_in"], int, label="预热期")

    fault_req = obj_field(req, "fault", "故障设置", {})
    ftype = fault_req.get("type") or "mean_shift"
    if ftype not in causal.FAULT_TYPES:
        raise InputError("因果模型过程的故障类型须为：均值偏移、方差放大、渐进漂移、周期扰动、随机尖峰之一", field="fault")
    root = fault_req.get("root")
    if not isinstance(root, str) or root not in m.index:
        raise InputError("请选择故障加在哪个变量上（根因变量）", field="fault")
    deltas = fault_req.get("deltas", [0.5, 1.0])
    if not isinstance(deltas, list) or not 1 <= len(deltas) <= LIMITS["deltas"]:
        raise InputError(f"偏移量须为 1–{LIMITS['deltas']} 个数字")
    target = _num(req, "target_arl0", 370 if p == 1 else 200, 10, LIMITS["target_arl0"])
    horizon = int(max(20 * target, 2000))
    tau = _num(fault_req, "tau", 1, 1, horizon // 2, int, label="τ（故障从第几个点开始）")
    faults = []
    for d in deltas:
        try:
            fl = causal.parse_faults({**{k: fault_req[k] for k in ("mode", "period", "prob") if k in fault_req},
                                      "type": ftype, "root": root, "delta": d, "tau": tau}, m, horizon)
        except CausalError as e:
            raise InputError(f"故障设置：{e}", field="fault")
        faults.append(fl[0])
    fmode = faults[0]["mode"]
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    n_cal = _num(req, "n_cal", 2000, 200, LIMITS["n_cal"], int)
    n_val = _num(req, "n_val", 2000, 200, LIMITS["n_val"], int)
    n_oc = _num(req, "n_oc", 1000, 100, LIMITS["n_oc"], int)
    window = _num(req, "window", 10, 1, 10000, int)
    n_loc = _num(req, "n_loc", 100, 0, MAX_LOC_PATHS, int) if p > 1 else 0
    loc_method = req.get("loc_method", "conditional")
    if loc_method not in ("conditional", "marginal"):
        raise InputError("定位方法须为 conditional 或 marginal")

    jobctl.report(0.0, "估计因果模型在控时的均值和协方差")
    try:
        mom = in_control_moments(m, cols, seed, burn_in=burn)
    except CausalError as e:
        raise InputError(f"因果模型：{e}", field="causal")
    mu, cov = mom["mean"], mom["cov"]
    sd = np.sqrt(np.diag(cov))
    if not np.all(sd > 0):
        raise InputError("有的监控变量在控时没有波动（方程里没有噪声项）：请去掉这个变量", field="causal")
    try:
        L = np.linalg.cholesky(cov)
    except np.linalg.LinAlgError:
        raise InputError("监控变量在控时的协方差矩阵不可逆（有的变量是别的变量的确定函数）：请去掉多余的变量", field="causal")
    M = L / sd[:, None] if p > 1 else None
    R1 = None if M is None else 0.5 * ((M @ M.T) + (M @ M.T).T)
    train = (mom["train"] - mu) / sd if p > 1 else ((mom["train"] - mu) / sd)

    process = ProcessSpec(dim=p) if p > 1 else ProcessSpec()
    charts = _charts(req, process)

    from .phase1_api import _display, display_names
    rows, oc_raw, failed, ok_idx = [], [], [], []
    hs = []
    for ci, chart in enumerate(charts):
        jobctl.check()
        jobctl.report((ci + 0.05) / max(len(charts), 1), f"第 {ci + 1}/{len(charts)} 张图：{_display(chart)}")
        kind = _chart_kind(chart)
        use_std = kind != "plain" and p > 1
        Mi = M if use_std else None
        try:
            factory = _state_factory(chart, process, kind, R1, train if kind == "ml" else None)
            draw = _WhiteDraw(SemBatch(m, cols, make_rng(seed, ci, PURPOSE["calibration"]), (), burn), mu, L)
            cal = _calibrate_draws(factory, draw, Mi, target, n_cal, horizon, p == 1)
        except (RuntimeError, ValueError, InputError) as e:
            failed.append({"name": chart.label(), **display_names(chart), "error": str(e)})
            continue
        h = cal["h"]
        vdraw = _WhiteDraw(SemBatch(m, cols, make_rng(seed, ci, PURPOSE["validation"]), (), burn), mu, L)
        ic = _run_lengths(factory, vdraw, Mi, h, n_val, horizon, p == 1)
        ics = summarize(ic)
        status = judge_ic(ics["restricted_mean"], ics["mcse"], target, 0.05, 0.03, cal.get("calibration_mcse"))
        p_fa_window = float(np.mean(ic.event & (ic.run_length <= window)))
        raws, oc = [], []
        for fi, f in enumerate(faults):
            jobctl.check()
            # 成对设计：同一 δ 下所有图用同一批随机路径（随机流与图无关）
            odraw = _WhiteDraw(SemBatch(m, cols, make_rng(seed, PURPOSE["oc"], fi), [f], burn), mu, L)
            r = _run_lengths(factory, odraw, Mi, h, n_oc, horizon, p == 1, tau)
            raws.append(r)
            oc.append({"delta": f["delta"], **_rl_metrics(r, window)})
        oc_raw.append(raws)
        hs.append(h)
        ok_idx.append(ci)
        rows.append({"name": chart.label(), **display_names(chart), "h": _r(h), "arl0": _r(ics["restricted_mean"]),
                     "arl0_mcse": _r(ics["mcse"]), "arl0_ratio": _r(ics["restricted_mean"] / target), "status": status,
                     "calibration_arl0": _r(cal.get("calibration_arl0")),
                     "false_alarm_rate": _r(1.0 / ics["restricted_mean"]) if ics["restricted_mean"] else None,
                     "p_false_in_window": _r(p_fa_window), "ic_censored": _r(ics["censored"]), "oc": oc})
    if not rows:
        raise InputError("所有控制图都没有完成：" + "；".join(f["error"] for f in failed))
    charts = [charts[i] for i in ok_idx]
    key = "ced" if tau > 1 else "arl"
    best = []
    for fi, f in enumerate(faults):
        vals = [rows[ci]["oc"][fi].get(key) for ci in range(len(rows))]
        ok = [i for i, v in enumerate(vals) if v is not None and rows[i]["status"] != "off_target"]
        b = min(ok, key=lambda i: vals[i]) if ok else None
        ties = []
        for ci in range(len(rows)):
            ranked = rows[ci]["status"] != "off_target"
            cmp_ = None if b is None or ci == b or not ranked else _paired(oc_raw[ci][fi], oc_raw[b][fi])
            rows[ci]["oc"][fi]["vs_best"] = cmp_
            if not ranked:
                rows[ci]["oc"][fi]["unranked"] = True
            if ci != b and cmp_ is not None and not cmp_["significant"]:
                ties.append(rows[ci]["name"])
        best.append({"delta": f["delta"], "best": rows[b]["name"] if b is not None else None, "ties": ties})

    loc = None
    if n_loc and p > 1:
        loc = _localization(m, cols, charts, hs, faults, mu, L, M, R1, train, process, seed, n_loc, loc_method,
                            horizon, burn, tau, root)

    kind_zh = "动态" if m.kind == "dynamic" else "静态"
    label = f"因果模型（{len(m.names)} 个变量，{kind_zh}）：监控 {'、'.join(cols)}"
    out = {"mode": "simulation", "process": label, "dim": p, "fault_type": ftype, "tau": tau,
           "target_arl0": target, "window": window, "metric": key, "results": rows, "best": best,
           "localization": loc, "failed": failed,
           "sizes": {"n_cal": n_cal, "n_val": n_val, "n_oc": n_oc, "n_loc": n_loc}, "seed": seed, "shift_dir": None,
           "causal": {"variables": m.names, "columns": cols, "root": root, "fault_mode": fmode, "kind": m.kind,
                      "root_monitored": root in cols, "descendants": sorted(m.descendants(root), key=m.names.index),
                      "in_control": {"n_points": mom["n_points"], "mean": [_r(v) for v in mu], "sd": [_r(v) for v in sd]},
                      "warnings": list(dict.fromkeys(m.warnings)), "text": m.text(), "burn_in": burn},
           "config": {"causal": {"text": m.text(), "columns": cols, "burn_in": burn},
                      "charts": [ch.to_dict() for ch in charts],
                      "fault": {"type": ftype, "root": root, "mode": fmode, "deltas": [f["delta"] for f in faults],
                                "tau": tau, "period": faults[0]["period"], "prob": faults[0]["prob"]},
                      "target_arl0": target, "seed": seed, "window": window}}
    out["interpretation"] = interpret.compare(out)
    _causal_notes(out)
    return out


def _localization(m, cols, charts, hs, faults, mu, L, M, R1, train, process, seed, n_loc, method, horizon, burn,
                  tau, root):
    """n_loc 条路径上各图在故障后的第一次报警，用报警前各变量的 EWMA 判断是哪个变量出了问题；
    判到根因变量算对（传播到下游的变量不算对）。根因变量没有被监控时没有“对”的答案，只给判为各变量的次数。"""
    p = len(cols)
    corr_inv = np.linalg.inv(R1)
    sd = np.sqrt(np.diag(L @ L.T))
    length = tau - 1 + min(MAX_LOC_HORIZON, horizon)
    true = cols.index(root) if root in cols else None
    res = []
    for fi, f in enumerate(faults):
        hits = np.zeros(len(charts), dtype=int)
        alarmed = np.zeros(len(charts), dtype=int)
        counts = np.zeros((len(charts), p), dtype=int)
        for ci, chart in enumerate(charts):
            jobctl.check()
            kind = _chart_kind(chart)
            use_std = kind != "plain"
            factory = _state_factory(chart, process, kind, R1, train if kind == "ml" else None)
            draw = _WhiteDraw(SemBatch(m, cols, make_rng(seed, LOC_PURPOSE, fi), [f], burn), mu, L)
            Z, first = _first_alarms(factory, draw, M if use_std else None, hs[ci], n_loc, length, False, tau)
            Xs = Z @ M.T                       # 标准化空间（各变量除以在控标准差）
            for k in np.flatnonzero(first):
                j = localize(Xs[:, k, :], int(first[k]), corr_inv, method)
                alarmed[ci] += 1
                counts[ci, j] += 1
                hits[ci] += true is not None and j == true
        res.append({"delta": f["delta"], "charts": [
            {"alarmed": int(alarmed[ci]),
             "accuracy": _r(hits[ci] / alarmed[ci]) if alarmed[ci] and true is not None else None,
             "accuracy_se": _r(math.sqrt((hits[ci] / alarmed[ci]) * (1 - hits[ci] / alarmed[ci]) / alarmed[ci]))
             if alarmed[ci] and true is not None else None,
             "picked": [int(v) for v in counts[ci]]} for ci in range(len(charts))]})
    return {"method": method, "true_vars": [true + 1] if true is not None else [], "true_names": [root] if true is not None else [],
            "variables": cols, "n_paths": n_loc, "trivial": False, "by_delta": res,
            "note": "每条路径取故障后的第一次报警，用报警前各变量的 EWMA（λ=0.2）判断；判到根因变量算对"}


def _causal_notes(out: Dict[str, Any]) -> None:
    """因果模型过程的说明加进解读的“检查”和“注意”（中英文）。"""
    it, cz = out["interpretation"], out["causal"]
    f = out["config"]["fault"]
    mode_z = "沿方程传播到下游变量" if f["mode"] == "propagate" else "只改这个变量的观测值（传感器故障，不传播）"
    mode_e = "propagating through the equations to downstream variables" if f["mode"] == "propagate" else \
        "changing only this variable's observations (sensor fault, no propagation)"
    fz = causal.FAULT_NAMES.get(f["type"], f["type"])
    chk_z = (f"过程是因果数据设计的结构方程模型（{'动态' if cz['kind'] == 'dynamic' else '静态'}，变量 {'、'.join(cz['variables'])}），"
             f"监控 {'、'.join(cz['columns'])}；故障「{fz}」加在 {f['root']} 上，{mode_z}，δ 以 {f['root']} 的噪声标准差为单位；"
             f"在控均值和协方差由 {cz['in_control']['n_points']} 个在控模拟点估计")
    chk_e = (f"The process is the causal-design structural equation model ({cz['kind']}, variables {', '.join(cz['variables'])}), "
             f"monitoring {', '.join(cz['columns'])}; the fault “{FAULT_EN.get(f['type'], f['type'])}” is applied to {f['root']}, "
             f"{mode_e}, with δ in units of {f['root']}'s noise SD; the in-control mean and covariance are estimated from "
             f"{cz['in_control']['n_points']} simulated in-control points")
    it["zh"]["checks"].insert(0, [None, chk_z])
    it["en"]["checks"].insert(0, [None, chk_e])
    if not cz["root_monitored"]:
        it["zh"]["cautions"].append(f"根因变量 {f['root']} 没有被监控：控制图只能从下游变量看到故障，定位准确率没有“判对”的答案。")
        it["en"]["cautions"].append(f"The root-cause variable {f['root']} is not monitored: charts only see the fault through downstream "
                                    "variables, and localization has no correct answer.")
    loc = out.get("localization")
    if loc and loc.get("true_names"):
        it["zh"]["checks"].append([None, f"定位判到根因变量 {f['root']} 才算对；故障传播到的下游变量（{'、'.join(v for v in cz['descendants'] if v != f['root']) or '无'}）不算对"])
        it["en"]["checks"].append([None, f"Localization counts as correct only when it picks the root cause {f['root']}; downstream variables the fault reaches ({', '.join(v for v in cz['descendants'] if v != f['root']) or 'none'}) do not count"])
    for w in cz["warnings"]:
        it["zh"]["cautions"].append("因果模型：" + w)
        it["en"]["cautions"].append("Causal model: " + w)
