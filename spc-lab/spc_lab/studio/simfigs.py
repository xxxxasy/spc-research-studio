"""仿真实验的论文图数据（“生成论文图”面板，static/simfigs.js）。

POST /api/simfigs 请求体（过程、故障、控制图的写法与 /api/arl 相同）：
  process, charts, fault     与其他接口相同；fault.type 为 none 时按均值偏移处理
  target_arl0                缺省：单变量 370，多元 200
  seed                       随机种子（同一种子、同一请求完全复现）
  precision                  fast | std | fine：决定各图的重复次数（缺省 fast，几秒内完成）
  figures                    要算的图：arl, heatmap, tuning, rldist, delay, calib, mv（table 与 path 由网页用已有结果画）
  hs                         {控制图名: h}，可选：已经校准过的控制限（例如“偏移扫描”的结果），给了就不再校准
  deltas                     ARL 曲线的偏移量（缺省 0, 0.25, 0.5, 0.75, 1, 1.5, 2, 3）
  heatmap                    {mode: lambda_delta | k_delta | lambda_L, values: [...], cols: [...], delta}
  tuning                     {param: lambda | k, values: [...], deltas: [...]}
  rl_delta                   失控运行长度分布用的偏移（在控分布总会算；0 表示只算在控）
  delay                      {taus: [...], delta}
  mv                         {delta, angles, contrib_len}

返回 {figures: {名字: 数据}, errors: {名字: 原因}, charts: [{name, h, h_source}], sizes, seconds, ...}。
一次要多张图时，不适用的图（如单变量过程的多元图）只记在 errors 里，其他图照常返回。

统计做法：
  · 所有控制图先校准到同一 ARL₀（engine.simulate.calibrate_h，共同随机数 + 二分），失控评价各图用同一批路径（paired）；
  · 误差线为蒙特卡洛标准误：ARL 的 s/√n；SDRL 的标准误用矩方法 sqrt((m₄ − s⁴)/(4 n s²))；
  · τ > 1 时报告条件检测延迟 CED = E[T − τ + 1 | T ≥ τ]（只统计 τ 前未误报的运行）；
  · 单变量、独立同分布、均值或尺度故障、τ = 1 时，热图和调参曲线用 Brook & Evans (1972, Biometrika 59:539)
    的马尔可夫链（没有蒙特卡洛误差），ARL 曲线也附上马尔可夫链参考值用于核对；否则每个格点先校准再用蒙特卡洛评价。
    EWMA 调参的经典结论见 Lucas & Saccucci (1990, Technometrics 32:1)；
  · 多元贡献图用 T² 的单变量去除分解 d_j = T² − T²₍₋ⱼ₎（Mason, Tracy & Young 1995, J. Qual. Technol. 27:99）。

随机流用途编号 71–77（与校准 1–3、路径 9、对比 11、校准方法 21–25、扫描 31–33、稳态 61 分开），
同一图内用子编号区分（如方向角 100 + k、贡献的多次模拟 300）。
"""
from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ..engine.calibrate import arl_markov, calibrate_markov, default_horizon, default_target, markov_unsupported
from ..engine.charts import ChartSpec, make_chart_state
from ..engine.path import chart_on_path, simulate_path
from ..engine.process import IC, FaultSpec, ProcessSpec, ProcessState
from ..engine.simulate import calibrate_h, make_rng, simulate_records, simulate_run_lengths
from .api import LIMITS, InputError, _charts, _num, field_name, parse_fault, parse_process, range_text

FIGURES = ("arl", "heatmap", "tuning", "rldist", "delay", "calib", "mv")
P_ARL, P_GRID, P_RL, P_DELAY, P_CONV, P_MV, P_PATH = 71, 72, 73, 74, 75, 76, 77
SIZES = {"fast": {"n_cal": 1000, "n_oc": 500, "n_rl": 1000, "n_conv": 2000, "n_grid": 400},
         "std": {"n_cal": 2000, "n_oc": 1500, "n_rl": 2000, "n_conv": 5000, "n_grid": 1000},
         "fine": {"n_cal": 5000, "n_oc": 4000, "n_rl": 5000, "n_conv": 20000, "n_grid": 3000}}
DEFAULT_DELTAS = [0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0]
MARKOV_FAULTS = ("mean_shift", "sd_scale", "variance_scale")
MAX_LIST = {"deltas": 12, "grid_rows": 8, "grid_cols": 10, "taus": 6, "tune_deltas": 6, "mv_vars": 8}


def _r(v, nd=6):
    if v is None:
        return None
    v = float(v)
    return float(f"{v:.{nd}g}") if math.isfinite(v) else None


def _list(req: Dict[str, Any], key: str, default: Sequence[float], n_max: int, lo: float, hi: float,
          kind=float) -> List[float]:
    v = req.get(key, default)
    if v is None or v == []:
        v = default
    if not isinstance(v, (list, tuple)) or not 1 <= len(v) <= n_max:
        raise InputError(f"{field_name(key)}须为 1–{n_max} 个数字", field=key)
    out = []
    for a in v:
        if isinstance(a, bool) or not isinstance(a, (int, float)) or a != a:
            raise InputError(f"{field_name(key)}须为数字", field=key)
        a = kind(a)
        if not lo <= a <= hi:
            raise InputError(f"{field_name(key)}的取值{range_text(lo, hi)}", field=key)
        out.append(a)
    return out


def _quantiles(v: np.ndarray) -> Dict[str, Any]:
    """箱线图所需的统计量：五数、Tukey 须（1.5·IQR 以内最远的数据点）、均值与标准误、少量离群点。"""
    v = np.sort(np.asarray(v, dtype=float))
    if v.size == 0:
        return {"n": 0}
    q = np.quantile(v, [0.05, 0.25, 0.5, 0.75, 0.95])
    iqr = q[3] - q[1]
    lo_f, hi_f = q[1] - 1.5 * iqr, q[3] + 1.5 * iqr
    inside = v[(v >= lo_f) & (v <= hi_f)]
    out_pts = v[(v < lo_f) | (v > hi_f)]
    if out_pts.size > 40:   # 只留 40 个离群点（均匀抽取，含最大值）
        out_pts = out_pts[np.unique(np.linspace(0, out_pts.size - 1, 40).round().astype(int))]
    sd = float(v.std(ddof=1)) if v.size > 1 else None
    return {"n": int(v.size), "q05": _r(q[0]), "q1": _r(q[1]), "median": _r(q[2]), "q3": _r(q[3]), "q95": _r(q[4]),
            "wlo": _r(inside.min() if inside.size else q[1]), "whi": _r(inside.max() if inside.size else q[3]),
            "mean": _r(v.mean()), "sd": _r(sd), "se": _r(sd / math.sqrt(v.size)) if sd is not None else None,
            "min": _r(v[0]), "max": _r(v[-1]), "outliers": [_r(x) for x in out_pts]}


def _sdrl_se(rl: np.ndarray) -> Optional[float]:
    """样本标准差的标准误（矩方法）：se(s) ≈ sqrt((m4 − s⁴) / (4 n s²))。"""
    n = rl.size
    if n < 4:
        return None
    x = rl.astype(float)
    s2 = float(x.var(ddof=1))
    if s2 <= 0:
        return 0.0
    m4 = float(np.mean((x - x.mean()) ** 4))
    return math.sqrt(max(m4 - s2 * s2, 0.0) / (4.0 * n * s2))


def _fault_at(base: Dict[str, Any], process: ProcessSpec, delta: float, **over) -> FaultSpec:
    req = dict(base)
    req.update(over)
    req.pop("deltas", None)
    return parse_fault(req, delta, process=process)


class _Ctx:
    """一次请求共用的设置、已校准的控制限和格点缓存。"""

    def __init__(self, req: Dict[str, Any]):
        self.process = parse_process(req.get("process", {}))
        self.charts = _charts(req, self.process)
        f = dict(req.get("fault") or {})
        if f.get("type", "none") == "none":
            f["type"] = "mean_shift"
        self.fault_req = f
        self.ftype = f["type"]
        self.tau = int(_num(f, "tau", 1, 1, 100000, int))
        self.target = _num(req, "target_arl0", default_target(self.process), 10, LIMITS["target_arl0"])
        self.seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
        prec = req.get("precision", "fast")
        if prec not in SIZES:
            raise InputError("精度须为 fast、std 或 fine")
        self.precision = prec
        self.sizes = dict(SIZES[prec])
        self.horizon = default_horizon(self.target)
        hs = req.get("hs") or {}
        if not isinstance(hs, dict) or len(hs) > 20:
            raise InputError("hs 须为 {控制图名: 控制限} 的字典")
        self.given = {}
        for k, v in hs.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0:
                self.given[str(k)] = float(v)
        self._h: Dict[int, float] = {}
        self.h_source: Dict[int, str] = {}
        self.grid_cache: Dict[Any, Any] = {}
        self.notes: List[str] = []

    def h(self, ci: int) -> float:
        if ci not in self._h:
            c = self.charts[ci]
            if c.label() in self.given:
                self._h[ci], self.h_source[ci] = self.given[c.label()], "given"
            else:
                cal = calibrate_h(self.process, c, self.target, self.sizes["n_cal"], self.horizon, self.seed, ci)
                self._h[ci], self.h_source[ci] = float(cal["h"]), "calibrated"
        return self._h[ci]

    def markov_ok(self, chart: ChartSpec, ftype: str) -> bool:
        return (self.process.dim == 1 and ftype in MARKOV_FAULTS and self.tau == 1
                and markov_unsupported(self.process, chart) is None)


# ====================================================================== (1) ARL₁ / SDARL 与偏移量
def fig_arl(ctx: _Ctx, req: Dict[str, Any]) -> Dict[str, Any]:
    deltas = _list(req, "deltas", DEFAULT_DELTAS, MAX_LIST["deltas"], -10, 10)
    n = ctx.sizes["n_oc"]
    use_ced = ctx.tau > 1
    out = []
    for ci, chart in enumerate(ctx.charts):
        h = ctx.h(ci)
        rows = []
        for fi, d in enumerate(deltas):
            fault = _fault_at(ctx.fault_req, ctx.process, d)
            horizon = ctx.horizon + (ctx.tau if use_ced else 0)
            rl = simulate_run_lengths(ctx.process, chart, h, n, horizon, make_rng(ctx.seed, P_ARL, fi), fault, paired=True)
            x = rl.run_length.astype(float)
            row = {"delta": d, "arl": _r(x.mean()), "se": _r(x.std(ddof=1) / math.sqrt(x.size)), "sdrl": _r(x.std(ddof=1)),
                   "sdrl_se": _r(_sdrl_se(rl.run_length)), "mrl": _r(np.median(x)), "censored": _r(np.mean(~rl.event)), "n": n}
            if not use_ced and ctx.markov_ok(chart, ctx.ftype):
                try:   # 马尔可夫链 / 闭式解的参考值：核对模拟值（差应在约 2 倍标准误内，另有 < 0.5% 的离散化误差）
                    row["arl_markov"] = _r(arl_markov(chart, ctx.process, h, d, ctx.ftype))
                except (ValueError, RuntimeError, np.linalg.LinAlgError):
                    pass
            if use_ced:
                surv = rl.run_length >= ctx.tau
                dl = (rl.run_length[surv] - ctx.tau + 1).astype(float)
                if dl.size > 1:
                    row.update({"ced": _r(dl.mean()), "ced_se": _r(dl.std(ddof=1) / math.sqrt(dl.size)),
                                "ced_sd": _r(dl.std(ddof=1)), "ced_sd_se": _r(_sdrl_se(dl)),
                                "ced_median": _r(np.median(dl))})     # 与 CED 同口径；mrl 是从第 1 点算的报警时刻中位数
                row["p_false_before_tau"] = _r(np.mean(rl.event & (rl.run_length < ctx.tau)))
            rows.append(row)
        out.append({"name": chart.label(), "h": _r(h, 8), "rows": rows})
    return {"deltas": deltas, "metric": "ced" if use_ced else "arl", "tau": ctx.tau, "target_arl0": ctx.target,
            "fault_type": ctx.ftype, "n": n, "charts": out}


# ====================================================================== (2)(6) 参数格点：热图与调参曲线
def _grid_spec(kind: str, value: float) -> ChartSpec:
    if kind == "lambda":
        return ChartSpec(type="ewma", lam=float(value))
    return ChartSpec(type="cusum", k=float(value))


def _param_grid(ctx: _Ctx, kind: str, values: List[float], deltas: List[float]) -> Dict[str, Any]:
    """每个参数值先校准到目标 ARL₀，再在各偏移量下求 ARL₁。马尔可夫链可用时精确计算。"""
    if ctx.process.dim != 1:
        raise InputError("参数热图和调参曲线只用于单变量过程（EWMA 的 λ、CUSUM 的 k）")
    key = (kind, tuple(values), tuple(deltas))
    if key in ctx.grid_cache:
        return ctx.grid_cache[key]
    cells, hs, method, notes = [], [], None, []
    n = ctx.sizes["n_grid"]
    nm = "λ" if kind == "lambda" else "k"
    for vi, v in enumerate(values):
        spec = _grid_spec(kind, v)
        mk = ctx.markov_ok(spec, ctx.ftype)
        method = "markov" if mk else "monte_carlo"
        try:
            if mk:
                h = calibrate_markov(ctx.process, spec, ctx.target)["h"]
            else:
                h = calibrate_h(ctx.process, spec, ctx.target, ctx.sizes["n_cal"], ctx.horizon, ctx.seed, 40 + vi)["h"]
        except (ValueError, RuntimeError, np.linalg.LinAlgError) as e:
            # 某个参数值校准不了（例如有界噪声下两侧都不可达）：这一行留空并说明，其余格子照常给出
            notes.append(f"{nm} = {v:g}：校准失败（{e}）")
            hs.append(None)
            cells.append([{"arl": None, "se": None, "unreachable": True} for _ in deltas])
            continue
        hs.append(_r(h, 8))
        row = []
        for di, d in enumerate(deltas):
            if mk:
                try:
                    a = arl_markov(spec, ctx.process, h, d, ctx.ftype)
                except (ValueError, np.linalg.LinAlgError):
                    notes.append(f"{nm} = {v:g}、δ = {d:g}：两侧都不可达控制限，ARL 为无穷大")
                    row.append({"arl": None, "se": None, "unreachable": True})
                    continue
                row.append({"arl": _r(a), "se": 0.0})
            else:
                fault = _fault_at(ctx.fault_req, ctx.process, d)
                rl = simulate_run_lengths(ctx.process, spec, h, n, ctx.horizon + ctx.tau, make_rng(ctx.seed, P_GRID, di),
                                          fault, paired=True)
                x = rl.run_length.astype(float)
                if ctx.tau > 1:
                    x = (rl.run_length[rl.run_length >= ctx.tau] - ctx.tau + 1).astype(float)
                row.append({"arl": _r(x.mean()) if x.size else None,
                            "se": _r(x.std(ddof=1) / math.sqrt(x.size)) if x.size > 1 else None})
        cells.append(row)
    res = {"param": kind, "values": values, "deltas": deltas, "h": hs, "cells": cells, "method": method,
           "metric": "ced" if (ctx.tau > 1 and method != "markov") else "arl", "target_arl0": ctx.target, "notes": notes}
    ctx.grid_cache[key] = res
    return res


def _lambda_L(ctx: _Ctx, lams: List[float], Ls: List[float], delta: float) -> Dict[str, Any]:
    """EWMA：λ × L（不校准，L 即控制限倍数）下的 ARL（delta = 0 为 ARL₀）。"""
    if ctx.process.dim != 1:
        raise InputError("λ × L 热图只用于单变量过程")
    cells, method = [], None
    n = ctx.sizes["n_grid"]
    horizon = int(min(max(50 * ctx.target, 20000), 200000))
    for vi, lam in enumerate(lams):
        spec = ChartSpec(type="ewma", lam=float(lam))
        mk = ctx.markov_ok(spec, ctx.ftype)
        method = "markov" if mk else "monte_carlo"
        row = []
        for li, L in enumerate(Ls):
            if mk:
                try:
                    row.append({"arl": _r(arl_markov(spec, ctx.process, L, delta, ctx.ftype)), "se": 0.0})
                except (ValueError, np.linalg.LinAlgError):
                    row.append({"arl": None, "se": None, "unreachable": True})
            else:
                fault = _fault_at(ctx.fault_req, ctx.process, delta, tau=1)
                rl = simulate_run_lengths(ctx.process, spec, L, n, horizon, make_rng(ctx.seed, P_GRID, 50 + vi, li), fault)
                x = rl.run_length.astype(float)
                row.append({"arl": _r(x.mean()), "se": _r(x.std(ddof=1) / math.sqrt(x.size)),
                            "censored": _r(np.mean(~rl.event))})
        cells.append(row)
    return {"param": "lambda", "col_param": "L", "values": lams, "cols": Ls, "delta": delta, "cells": cells,
            "method": method, "metric": "arl", "target_arl0": ctx.target}


def fig_heatmap(ctx: _Ctx, req: Dict[str, Any]) -> Dict[str, Any]:
    hm = req.get("heatmap") or {}
    if not isinstance(hm, dict):
        raise InputError("heatmap 设置格式不对")
    mode = hm.get("mode", "lambda_delta")
    if mode == "lambda_L":
        lams = _list(hm, "values", [0.05, 0.1, 0.2, 0.3, 0.5, 1.0], MAX_LIST["grid_rows"], 0.01, 1.0)
        Ls = _list(hm, "cols", [2.4, 2.6, 2.8, 3.0, 3.2], MAX_LIST["grid_cols"], 0.5, 6.0)
        delta = _num(hm, "delta", 0.0, -10, 10)
        out = _lambda_L(ctx, lams, Ls, delta)
    elif mode in ("lambda_delta", "k_delta"):
        kind = "lambda" if mode == "lambda_delta" else "k"
        dflt = [0.05, 0.1, 0.2, 0.3, 0.5, 1.0] if kind == "lambda" else [0.0, 0.25, 0.5, 0.75, 1.0, 1.5]
        vals = _list(hm, "values", dflt, MAX_LIST["grid_rows"], 0.01 if kind == "lambda" else 0.0, 1.0 if kind == "lambda" else 5.0)
        ds = _list(hm, "cols", [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0], MAX_LIST["grid_cols"], -10, 10)
        out = dict(_param_grid(ctx, kind, vals, ds))
        out["cols"] = ds
        out["col_param"] = "delta"
    else:
        raise InputError("热图方式须为 lambda_delta、k_delta 或 lambda_L")
    out["mode"] = mode
    return out


def fig_tuning(ctx: _Ctx, req: Dict[str, Any]) -> Dict[str, Any]:
    tu = req.get("tuning") or {}
    if not isinstance(tu, dict):
        raise InputError("tuning 设置格式不对")
    kind = tu.get("param", "lambda")
    if kind not in ("lambda", "k"):
        raise InputError("调参曲线的参数须为 lambda（EWMA）或 k（CUSUM）")
    dflt = [0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.6, 0.8, 1.0] if kind == "lambda" else [0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5]
    vals = _list(tu, "values", dflt, 12, 0.01 if kind == "lambda" else 0.0, 1.0 if kind == "lambda" else 5.0)
    ds = _list(tu, "deltas", [0.5, 1.0, 2.0], MAX_LIST["tune_deltas"], -10, 10)
    g = _param_grid(ctx, kind, vals, ds)
    best = []
    for di, d in enumerate(ds):
        col = [(r[di]["arl"], vals[vi]) for vi, r in enumerate(g["cells"]) if r[di]["arl"] is not None]
        best.append({"delta": d, "value": min(col)[1] if col else None, "arl": min(col)[0] if col else None})
    return {**g, "best": best}


# ====================================================================== (3) 运行长度分布
def fig_rldist(ctx: _Ctx, req: Dict[str, Any]) -> Dict[str, Any]:
    """在控（δ = 0）与失控（rl_delta）两种状态下的运行长度样本与箱线统计量。

    各控制图在同一状态下用同一批随机路径（paired，共同随机数），便于成对比较分布形状；
    在控运行长度近似几何分布（Shewhart 图精确为几何分布），SDRL ≈ √(ARL₀(ARL₀ − 1))。
    参考：Chakraborti (2007, J. Qual. Technol. 39:153) 主张同时报告运行长度分布的百分位数，而不只报告 ARL。"""
    delta = _num(req, "rl_delta", 1.0, -10, 10)
    n = ctx.sizes["n_rl"]
    states = [0.0] if delta == 0 else [0.0, float(delta)]
    out_states = []
    for si, d in enumerate(states):
        fault = IC if d == 0 else _fault_at(ctx.fault_req, ctx.process, d, tau=1)
        charts = []
        for ci, chart in enumerate(ctx.charts):
            h = ctx.h(ci)
            rl = simulate_run_lengths(ctx.process, chart, h, n, ctx.horizon, make_rng(ctx.seed, P_RL, si), fault,
                                      paired=True)
            charts.append({"name": chart.label(), "h": _r(h, 8), "samples": [int(v) for v in rl.run_length],
                           "censored": _r(np.mean(~rl.event)), "stats": _quantiles(rl.run_length)})
        out_states.append({"delta": d, "in_control": d == 0, "charts": charts})
    return {"delta": delta, "n": n, "horizon": ctx.horizon, "fault_type": ctx.ftype, "states": out_states}


# ====================================================================== (4) 不同变点 τ 下的检测延迟
def fig_delay(ctx: _Ctx, req: Dict[str, Any]) -> Dict[str, Any]:
    dl = req.get("delay") or {}
    if not isinstance(dl, dict):
        raise InputError("delay 设置格式不对")
    taus = _list(dl, "taus", [1, 25, 50, 100, 200], MAX_LIST["taus"], 1, 5000, int)
    delta = _num(dl, "delta", 1.0, -10, 10)
    n = ctx.sizes["n_oc"]
    out = []
    for ci, chart in enumerate(ctx.charts):
        h = ctx.h(ci)
        per = []
        for ti, tau in enumerate(taus):
            fault = _fault_at(ctx.fault_req, ctx.process, delta, tau=int(tau))
            rl = simulate_run_lengths(ctx.process, chart, h, n, int(tau) + ctx.horizon, make_rng(ctx.seed, P_DELAY, ti),
                                      fault, paired=True)
            surv = rl.run_length >= tau
            d = (rl.run_length[surv] - tau + 1).astype(float)
            q = _quantiles(d)
            q.update({"tau": int(tau), "p_false_before_tau": _r(np.mean(rl.event & (rl.run_length < tau))),
                      "censored": _r(np.mean(~rl.event[surv])) if surv.any() else None})
            per.append(q)
        out.append({"name": chart.label(), "h": _r(h, 8), "by_tau": per})
    return {"taus": taus, "delta": delta, "n": n, "fault_type": ctx.ftype, "charts": out}


# ====================================================================== (5) ARL₀ 校准收敛
def _checkpoints(n: int, k: int = 40) -> List[int]:
    pts = np.unique(np.geomspace(20, n, k).round().astype(int))
    return [int(p) for p in pts if 2 <= p <= n]


def _bisect_trace(rec, target: float, h_hi: float, max_iter: int = 30) -> List[Dict[str, Any]]:
    """在同一批在控路径（共同随机数）上重放二分法：每一步的 h、ARL₀ 估计和 95% 置信区间。

    与 engine.simulate.calibrate_h 的做法相同（Records 方法下 ARL₀(h) 对 h 单调，二分必收敛）；
    置信区间按受限均值的正态近似 ARL ± 1.96·s/√n。"""
    lo, hi = 0.0, h_hi
    out = []
    for it in range(1, max_iter + 1):
        mid = 0.5 * (lo + hi)
        x = rec.run_lengths(mid).run_length.astype(float)
        a, se = float(x.mean()), float(x.std(ddof=1) / math.sqrt(x.size))
        out.append({"iter": it, "h": _r(mid, 8), "arl": _r(a), "lo": _r(a - 1.96 * se), "hi": _r(a + 1.96 * se)})
        if a < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-4 * h_hi:
            break
    return out


def fig_calib(ctx: _Ctx, req: Dict[str, Any]) -> Dict[str, Any]:
    """ARL₀ 校准收敛的三个角度：
    (a) 在 h* 上用独立随机流的累计均值与 95% 置信带（MCSE 按 1/√n 下降）；
    (b) 同一批在控路径上二分法每一步的 h 与 ARL₀ 估计（校准的迭代轨迹）；
    (c) 同一批路径上 ARL₀ 随 h 的曲线（控制限附近的灵敏度）。"""
    n = ctx.sizes["n_conv"]
    out = []
    for ci, chart in enumerate(ctx.charts):
        h = ctx.h(ci)
        rl = simulate_run_lengths(ctx.process, chart, h, n, ctx.horizon, make_rng(ctx.seed, P_CONV, ci))
        x = rl.run_length.astype(float)
        cs, cs2 = np.cumsum(x), np.cumsum(x * x)
        trace = []
        for m in _checkpoints(n):
            mean = cs[m - 1] / m
            var = max((cs2[m - 1] - m * mean * mean) / (m - 1), 0.0)
            se = math.sqrt(var / m)
            trace.append({"n": m, "arl": _r(mean), "lo": _r(mean - 1.96 * se), "hi": _r(mean + 1.96 * se)})
        curve, bisect = [], []
        try:
            n_rec = min(ctx.sizes["n_cal"], 2000)
            h_stop = h * 1.25
            rec = simulate_records(ctx.process, chart, n_rec, ctx.horizon, make_rng(ctx.seed, P_CONV, 50 + ci), h_stop)
            for hh in np.linspace(h * 0.8, h * 1.2, 25):
                curve.append([_r(hh), _r(rec.arl(float(hh)))])
            if rec.arl(h_stop) >= ctx.target:
                bisect = _bisect_trace(rec, ctx.target, h_stop)
        except (ValueError, RuntimeError):
            curve, bisect = [], []
        out.append({"name": chart.label(), "h": _r(h, 8), "h_source": ctx.h_source.get(ci), "trace": trace,
                    "h_curve": curve, "bisect": bisect, "final": trace[-1] if trace else None,
                    "censored": _r(np.mean(~rl.event))})
    return {"target_arl0": ctx.target, "n": n, "n_rec": min(ctx.sizes["n_cal"], 2000), "charts": out}


# ====================================================================== (7) 多元：按偏移方向的 ARL 与报警时刻的贡献图
def _contrib_rows(z: np.ndarray, sig_inv: np.ndarray) -> np.ndarray:
    """T² 的单变量去除分解（Mason, Tracy & Young 1995 中的无条件项之差）：
    d_j = T²(z) − T²(去掉第 j 个变量) = (Σ⁻¹z)_j² / (Σ⁻¹)_jj。z 可为 (p,) 或 (m, p)。"""
    r = (np.atleast_2d(z) @ sig_inv) / np.sqrt(np.diag(sig_inv))
    return r * r


def _contrib(z: np.ndarray, sig_inv: np.ndarray) -> List[float]:
    return [_r(v) for v in _contrib_rows(z, sig_inv)[0]]


def _true_vars(fault: FaultSpec, process: ProcessSpec) -> List[int]:
    if fault.vars is not None:
        return [v + 1 for v in fault.vars]
    return list(range(1, process.dim + 1)) if process.shift_dir == "all" else [1]


def _contrib_mc(ctx: _Ctx, chart: ChartSpec, h: float, fault: FaultSpec, n: int, tau: int, horizon: int,
                rng: np.random.Generator, sig_inv: np.ndarray, lam: float = 0.2) -> Optional[Dict[str, Any]]:
    """n 条路径上，τ 之后第一次报警时的贡献（报警时的观测和报警前的 EWMA 两种）。
    τ 之前误报的路径不计（条件诊断）。返回各变量平均贡献份额 d_j / Σd 和“贡献最大的变量正是真实偏移变量”的比例。"""
    p = ctx.process.dim
    ps, cs = ProcessState(ctx.process, n, rng, fault), make_chart_state(chart, n, ctx.process)
    idx = np.arange(n)
    z = np.zeros((n, p))
    obs_rows, ew_rows = [], []
    n_false = 0
    for t in range(1, tau + horizon + 1):
        x = fault.apply(ps.step(t), t, ps.direction, ps.rng)
        z = lam * x + (1.0 - lam) * z
        st = cs.update(x[idx], t)
        alarm = st > h
        if alarm.any():
            hit = idx[alarm]
            if t >= tau:
                obs_rows.append(x[hit])
                ew_rows.append(z[hit])
            else:
                n_false += int(hit.size)
            keep = ~alarm
            idx = idx[keep]
            cs.keep(keep)
            if idx.size == 0:
                break
    if not obs_rows:
        return None
    truth = np.array(_true_vars(fault, ctx.process)) - 1
    res = {"n_signals": int(sum(r.shape[0] for r in obs_rows)), "n_paths": n, "false_before_tau": n_false, "lam": lam}
    for key, rows in (("obs", obs_rows), ("ewma", ew_rows)):
        d = _contrib_rows(np.concatenate(rows), sig_inv)
        share = d / np.maximum(d.sum(axis=1, keepdims=True), 1e-300)
        top = np.argmax(d, axis=1)
        hit = np.isin(top, truth)
        m = hit.size
        res[key] = {"share": [_r(v) for v in share.mean(axis=0)],
                    "share_se": [_r(v) for v in share.std(axis=0, ddof=1) / math.sqrt(m)] if m > 1 else None,
                    "top_correct": _r(hit.mean()),
                    "top_correct_se": _r(math.sqrt(hit.mean() * (1 - hit.mean()) / m)),
                    "top_freq": [_r(np.mean(top == j)) for j in range(p)]}
    return res


def fig_mv(ctx: _Ctx, req: Dict[str, Any]) -> Dict[str, Any]:
    """多元过程的三类图：
    (a) 偏移只在某一个变量或全部变量同向时的 ARL₁（偏移大小统一为马氏距离 δ，见 FaultSpec.direction_for）；
    (b) 在 (x1, x2) 平面内偏移方向角 θ 从 0 转到 360° 时的 ARL₁（方向灵敏度，可画极坐标图）；
        Hotelling T² 与 MEWMA 的 ARL 只依赖马氏距离（Lowry et al. 1992），曲线应是平的；
    (c) 报警时的 T² 分解贡献：一条路径上的示例，以及多条路径上的平均贡献份额和诊断正确率。"""
    p = ctx.process.dim
    if p < 2:
        raise InputError("多元图（按偏移方向的 ARL、贡献图）需要变量个数 ≥ 2")
    mv = req.get("mv") or {}
    if not isinstance(mv, dict):
        raise InputError("mv 设置格式不对")
    delta = _num(mv, "delta", 1.0, -10, 10)
    n_ang = int(_num(mv, "angles", 12, 4, 24, int))
    n = ctx.sizes["n_oc"]
    q = min(p, MAX_LIST["mv_vars"])
    groups = [(f"x{j + 1}", (j,)) for j in range(q)] + [("all", tuple(range(p)))]
    by_dir = []
    for gi, (lab, vars_) in enumerate(groups):
        fault = FaultSpec(type="mean_shift", delta=float(delta), tau=1, vars=vars_)
        vals = []
        for ci, chart in enumerate(ctx.charts):
            rl = simulate_run_lengths(ctx.process, chart, ctx.h(ci), n, ctx.horizon, make_rng(ctx.seed, P_MV, gi), fault,
                                      paired=True)
            x = rl.run_length.astype(float)
            vals.append({"arl": _r(x.mean()), "se": _r(x.std(ddof=1) / math.sqrt(x.size))})
        by_dir.append({"label": lab, "vars": [v + 1 for v in vars_], "charts": vals})
    # (b) 方向角：d ∝ (cos θ, sin θ, 0, …)，再标准化为 dᵀΣ⁻¹d = 1（direction_for 完成）
    n_pol = max(200, n // 2)
    angles = [360.0 * k / n_ang for k in range(n_ang)]
    polar = []
    for ci, chart in enumerate(ctx.charts):
        pts = []
        for ai, ang in enumerate(angles):
            th = math.radians(ang)
            w = (math.cos(th), math.sin(th))
            if abs(w[0]) < 1e-12:
                w = (0.0, w[1])
            if abs(w[1]) < 1e-12:
                w = (w[0], 0.0)
            fault = FaultSpec(type="mean_shift", delta=float(delta), tau=1, vars=(0, 1), var_deltas=w)
            rl = simulate_run_lengths(ctx.process, chart, ctx.h(ci), n_pol, ctx.horizon,
                                      make_rng(ctx.seed, P_MV, 100 + ai), fault, paired=True)
            x = rl.run_length.astype(float)
            pts.append({"angle": ang, "arl": _r(x.mean()), "se": _r(x.std(ddof=1) / math.sqrt(x.size))})
        polar.append({"name": chart.label(), "points": pts})
    # (c) 贡献图：用户故障是均值类时沿用，否则只让 x1 偏移
    tau = max(ctx.tau, 20)
    try:
        fault = _fault_at(ctx.fault_req, ctx.process, delta, tau=tau)
        if fault.type not in ("mean_shift", "sparse_shift", "sequential", "drift"):
            raise InputError("")
    except InputError:
        fault = FaultSpec(type="sparse_shift", delta=float(delta), tau=tau, vars=(0,))
    length = int(_num(mv, "contrib_len", tau + 300, tau + 10, 5000, int))
    path_seed = int(make_rng(ctx.seed, P_PATH).integers(2**31 - 1))
    x = simulate_path(ctx.process, length, path_seed, fault)
    sig_inv = np.linalg.inv(ctx.process.covariance())
    contrib, mc = None, None
    for ci, chart in enumerate(ctx.charts):
        try:
            r = chart_on_path(chart, x, ctx.h(ci), ctx.process)
        except ValueError:
            continue
        alarms = [a for a in r["alarms"] if a >= tau]
        if not alarms:
            continue
        t = alarms[0]
        z = np.zeros(p)
        for k in range(t):           # x[k] 是第 k + 1 个观测；报警观测为 x[t − 1]
            z = 0.2 * x[k] + 0.8 * z
        contrib = {"chart": chart.label(), "t_alarm": int(t), "tau": tau, "obs": _contrib(x[t - 1], sig_inv),
                   "ewma": _contrib(z, sig_inv), "x_at_alarm": [_r(v) for v in x[t - 1]],
                   "true_vars": _true_vars(fault, ctx.process), "fault": fault.label(),
                   "false_alarms_before_tau": len([a for a in r["alarms"] if a < tau])}
        mc = _contrib_mc(ctx, chart, ctx.h(ci), fault, max(200, n // 2), tau, max(ctx.horizon // 4, 500),
                         make_rng(ctx.seed, P_MV, 300), sig_inv)
        if mc is not None:
            mc["chart"] = chart.label()
            mc["true_vars"] = contrib["true_vars"]
        break
    return {"delta": delta, "dim": p, "names": [c.label() for c in ctx.charts], "by_direction": by_dir,
            "polar": {"angles": angles, "n": n_pol, "charts": polar, "plane": [1, 2]},
            "contribution": contrib, "contribution_mc": mc, "n": n}


FIG_FUNCS = {"arl": fig_arl, "heatmap": fig_heatmap, "tuning": fig_tuning, "rldist": fig_rldist, "delay": fig_delay,
             "calib": fig_calib, "mv": fig_mv}


def simfigs_api(req: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.time()
    figs = req.get("figures") or ["arl"]
    if not isinstance(figs, list) or not all(f in FIGURES for f in figs):
        raise InputError("figures 须为 " + "、".join(FIGURES) + " 中的若干项")
    ctx = _Ctx(req)
    out: Dict[str, Any] = {}
    errors: Dict[str, str] = {}
    for f in dict.fromkeys(figs):
        try:
            out[f] = FIG_FUNCS[f](ctx, req)
        except InputError as e:
            if len(figs) == 1:
                raise
            errors[f] = str(e)
        except (RuntimeError, ValueError, np.linalg.LinAlgError) as e:
            if len(figs) == 1:
                raise InputError(str(e))
            errors[f] = str(e)
    return {"figures": out, "errors": errors, "process": ctx.process.label(), "target_arl0": ctx.target,
            "seed": ctx.seed, "precision": ctx.precision, "sizes": ctx.sizes,
            "charts": [{"name": c.label(), "h": _r(ctx._h[i], 8) if i in ctx._h else None,
                        "h_source": ctx.h_source.get(i)} for i, c in enumerate(ctx.charts)],
            "seconds": round(time.time() - t0, 2)}


ROUTES = {"/api/simfigs": simfigs_api}
