"""多图对比与故障定位。

两种用法：
1. 蒙特卡洛：同一过程、同一故障下，各控制图先校准到同一目标 ARL₀，再用同一随机流（成对设计）评价
   ARL₁ / CED、检出率、误报率，和最优者做成对比较；多元过程另用若干条路径评价故障定位准确率。
2. 带标签的真实数据：用第一阶段（在控）数据估计均值和协方差、标准化后，把各控制图的控制限按
   目标 ARL₀ 校准（在控数据用正态模拟，或从第一阶段数据重抽样），按报警后重启时的运行长度二分，再在整段数据上统计误报、检出、检测延迟和定位。

只依赖 numpy 和本项目的引擎，与“单条路径与 ARL”页使用同一套过程、故障和控制图定义。
"""
from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..engine import jobctl
from ..engine.charts import ChartState, ChartSpec
from ..engine.metrics import RunLengths, summarize
from ..engine.path import chart_on_path, simulate_path
from ..engine.process import FaultSpec, ProcessSpec
from ..engine.simulate import PASS_K_SE, PASS_REL_TOL, PURPOSE, calibrate_h, judge_ic, make_rng, simulate_run_lengths
from . import interpret
from .api import LIMITS, InputError, _charts, _dataset, _num, parse_fault, parse_process, obj_field

LOC_PURPOSE = 11          # 定位评价用的随机流，与校准/验证/失控评价分开
MAX_LOC_PATHS = 1000
MAX_LOC_HORIZON = 2000
LOC_LAMBDA = 0.2          # 定位用的 EWMA 平滑系数
# 带标签数据的规模上限（测量见论文证据 01-TEP/放宽上限评估.md）：时间主要花在校准（与行数无关，随列数和图的种类增长）
# 和逐行监控（与行数成正比）上；内存由“行数 × 列数”决定，500 万格时峰值约 1 GB 以内。
MAX_ROWS = 100000         # 真实数据最多行数
MAX_COLS = 60             # 最多监控列数（不超过引擎的 process.MAX_DIM）
MAX_CELLS = 5_000_000     # 行数 × 列数的上限（与内存数据表 store.MAX_CELLS 相同）：保证一次计算不占用过多内存
BIG_ROWS, BIG_COLS = 20000, 20   # 超过这个规模时结果里给出“规模较大”的说明和实际用时（以前的上限）
MAX_STAT_POINTS = 2000    # 返回给网页画图的统计量序列最多这么多点（按等间隔抽稀），报警位置同样最多这么多个
MAX_BATCH_CELLS = 30_000_000   # 多个试验一起评价时，所选列合计最多这么多格（试验会一起读进内存）


def detmath_std1(X1: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """第一阶段的均值、标准差（固定顺序求和，与计算机无关）：机器学习图的标准化数据都按它算。"""
    from .. import detmath
    return detmath.mean_std0(X1)


def _r(v, nd=6):
    if v is None:
        return None
    v = float(v)
    if not math.isfinite(v):
        return None
    return float(f"{v:.{nd}g}")


# ====================================================================== 定位
# ---------------------------------------------------------------- 区间估计（带标签数据）
def wilson(k: int, n: int, z: float = 1.959964) -> Optional[List[float]]:
    """比例的 Wilson 得分区间（Wilson 1927），点数多时用。"""
    if n <= 0:
        return None
    ph = k / n
    den = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / den
    hw = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return [max(0.0, c - hw), min(1.0, c + hw)]


def _binom_cdf(k: int, n: int, p: float) -> float:
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0:
        return 1.0
    if p >= 1:
        return 0.0
    lp, lq = math.log(p), math.log1p(-p)
    tot = 0.0
    for i in range(k + 1):
        tot += math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq)
    return min(1.0, tot)


def clopper_pearson(k: int, n: int, alpha: float = 0.05) -> Optional[List[float]]:
    """比例的 Clopper–Pearson 精确区间（1934），故障段数少时用。用二项分布函数二分求端点。"""
    if n <= 0:
        return None

    def solve(f, lo=0.0, hi=1.0):
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if f(mid):
                hi = mid
            else:
                lo = mid
        return 0.5 * (lo + hi)
    lo = 0.0 if k == 0 else solve(lambda p: 1.0 - _binom_cdf(k - 1, n, p) >= alpha / 2)
    hi = 1.0 if k == n else solve(lambda p: _binom_cdf(k, n, p) <= alpha / 2)
    return [lo, hi]


def boot_mean_ci(v: Sequence[float], seed: int, B: int = 2000, alpha: float = 0.05) -> Optional[List[float]]:
    """按故障段重抽样（段内的延迟作为一个单位）的平均延迟百分位自助区间（Efron & Tibshirani 1993）。"""
    v = np.asarray(v, dtype=float)
    if v.size < 2:
        return None
    rng = make_rng(seed, 71)
    m = v[rng.integers(0, v.size, size=(B, v.size))].mean(axis=1)
    return [float(np.quantile(m, alpha / 2)), float(np.quantile(m, 1 - alpha / 2))]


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
    # median：从第 1 个观测算起的运行长度中位数（报警时刻）；delay_median：从故障起点算起的检测延迟中位数，
    # τ > 1 时与 CED、SDRL 同一口径（只计 τ 之后才报警的运行）。τ = 1 时两者相同。
    out = {"arl": s["restricted_mean"], "mcse": s["mcse"], "sdrl": s["sd"], "median": s["median"], "q90": s["q90"],
           "delay_median": s.get("ced_median") if tau > 1 else s["median"],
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
    fault_req = obj_field(req, "fault", "故障设置", {"type": "mean_shift"})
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
    loc_method = _loc_method(req, len(charts))
    horizon = int(max(20 * target, 2000))

    from .phase1_api import _display, display_names
    rows, oc_raw, failed, ok_charts, ok_orig = [], [], [], [], []
    hs_raw = []
    for ci, chart in enumerate(charts):
        jobctl.check()
        jobctl.report(ci / max(len(charts), 1), f"第 {ci + 1}/{len(charts)} 张图：{_display(chart)}")
        try:
            cal = calibrate_h(process, chart, target, n_cal, horizon, seed, ci)
        except (RuntimeError, ValueError) as e:     # 一张图失败（如目标不可达）不影响其他图
            failed.append({"name": chart.label(), **display_names(chart), "error": str(e),
                           "info": getattr(e, "info", None)})
            continue
        ok_charts.append(chart)
        ok_orig.append(ci)
        h = cal["h"]
        hs_raw.append(h)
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
        rows.append({"name": chart.label(), **display_names(chart), "h": _r(h), "arl0": _r(ics["restricted_mean"]), "arl0_mcse": _r(ics["mcse"]),
                     "arl0_ratio": _r(ics["restricted_mean"] / target), "status": status,
                     **({"limit_basis": cal["limit_basis"]} if cal.get("limit_basis") else {}),
                     "false_alarm_rate": _r(1.0 / ics["restricted_mean"]) if ics["restricted_mean"] else None,
                     "p_false_in_window": _r(p_fa_window), "ic_censored": _r(ics["censored"]), "oc": oc})

    if not rows:
        raise InputError("所有控制图都没有完成：" + "；".join(f["error"] for f in failed))
    charts = ok_charts
    tau = faults[0].tau
    key = "ced" if tau > 1 else "arl"
    best = []
    for fi, fault in enumerate(faults):
        vals = [rows[ci]["oc"][fi].get(key) for ci in range(len(charts))]
        # ARL₀ 没校准到目标的图（off_target）误报水平和其他图不同，检出快慢不能公平比较：不参与排名
        ok = [i for i, v in enumerate(vals) if v is not None and rows[i]["status"] != "off_target"]
        b = min(ok, key=lambda i: vals[i]) if ok else None
        ties = []
        for ci in range(len(charts)):
            ranked = rows[ci]["status"] != "off_target"
            cmp_ = None if b is None or ci == b or not ranked else _paired(oc_raw[ci][fi], oc_raw[b][fi])
            rows[ci]["oc"][fi]["vs_best"] = cmp_
            if not ranked:
                rows[ci]["oc"][fi]["unranked"] = True
            if ci != b and cmp_ is not None and not cmp_["significant"]:
                ties.append(rows[ci]["name"])
        best.append({"delta": fault.delta, "best": rows[b]["name"] if b is not None else None, "ties": ties})

    cv = None
    if req.get("control_variate"):   # 可选：控制变量法调整（engine/variance_reduction.py），不改变原有字段
        from ..engine.variance_reduction import control_variate_table
        cv = control_variate_table(process, charts, hs_raw, faults, oc_raw,
                                   [r["name"] for r in rows])
        for ci, row in enumerate(rows):
            for fi, cell in enumerate(cv["cells"][ci] if cv["cells"] else []):
                row["oc"][fi]["control_variate"] = {k: _r(v) if isinstance(v, float) else v for k, v in cell.items()}

    loc = None
    if n_loc and process.dim > 1:
        loc = _sim_localization(process, charts, [r["h"] for r in rows], faults, seed, n_loc,
                                _loc_after_failed(loc_method, ok_orig), horizon, rows)

    out = {"mode": "simulation", "process": process.label(), "dim": process.dim, "fault_type": ftype, "tau": tau,
           "target_arl0": target, "window": window, "metric": key, "results": rows, "best": best,
           "localization": loc, "failed": failed,
           **({"control_variate": {k: v for k, v in cv.items() if k != "cells"}} if cv else {}),
           "sizes": {"n_cal": n_cal, "n_val": n_val, "n_oc": n_oc, "n_loc": n_loc},
           "seed": seed, "shift_dir": process.shift_dir if process.dim > 1 else None,
           "config": {"process": process.to_dict(), "charts": [c.to_dict() for c in charts],
                      "fault": {"type": ftype, "deltas": [f.delta for f in faults], "tau": tau,
                                "drift_period": faults[0].drift_period},
                      "target_arl0": target, "seed": seed, "window": window}}
    out["interpretation"] = interpret.compare(out)
    return out


def _loc_method(req: Dict[str, Any], n_charts: int) -> str:
    from . import locrank
    try:
        return locrank.parse_method(req.get("loc_method", "conditional"), n_charts)
    except ValueError as e:
        raise InputError(str(e), field="loc_method")


def _loc_resolve(method: str, meta: Sequence[Dict[str, Any]]) -> str:
    from . import locrank
    try:
        return locrank.resolve_method(method, [m["key"] for m in meta])
    except ValueError as e:
        raise InputError(str(e), field="loc_method")


def _loc_after_failed(method: str, ok_orig: Sequence[int]) -> str:
    """network:N 指的是请求里的第 N 张图；有图没有完成时换成完成的图里的位置。"""
    if not method.startswith("net:"):
        return method
    i = int(method[4:])
    if i not in ok_orig:
        raise InputError("用来做“网络变量贡献”定位的那张图没有完成，不能用它定位", field="loc_method")
    return f"net:{list(ok_orig).index(i)}"


def loc_cell(tallies: Dict[str, Any], main: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """一张报警图的定位结果：主方法（loc_method）的首位 / 前三位正确率和各变量排第一、进前三的次数，
    以及所有定位方法在同一批报警上的首位 / 前三位正确率（by_method）。"""
    tl = {m: t.out() for m, t in tallies.items()}
    mt = tl[main]
    return {"alarmed": mt["n"], "accuracy": mt["top1"], "accuracy_se": mt["top1_se"], "top3": mt["top3"],
            "top3_se": mt["top3_se"], "picked": mt["picked"], "picked_top3": mt["picked_top3"], **(extra or {}),
            "by_method": {m: {k: v[k] for k in ("n", "checked", "top1", "top1_se", "top3", "top3_se")} for m, v in tl.items()}}


def _sim_localization(process: ProcessSpec, charts: Sequence[ChartSpec], hs: Sequence[float],
                      faults: Sequence[FaultSpec], seed: int, n_loc: int, method: str, horizon: int,
                      rows: Sequence[Dict[str, Any]]):
    """在 n_loc 条模拟路径上，取各控制图在故障后的第一次报警（故障前已误报的路径不计，与 CED 同一口径），
    所有定位方法在同一报警时刻、同一段数据上给变量排序，统计首位和前三位判对的比例。"""
    from . import locrank
    sigma_inv = np.linalg.inv(process.covariance())
    true_set = [0] if process.shift_dir == "first" else list(range(process.dim))
    length_cap = min(MAX_LOC_HORIZON, horizon)
    libs = {}
    for ci, chart in enumerate(charts):           # 能按变量拆分的神经网络图：用和对比时同一个训练好的网络
        if _chart_kind(chart) == "ml":
            lib = ChartState(chart, 1, process).lib
            if locrank.net_supported(lib):
                libs[ci] = lib
    meta = locrank.method_list(rows, libs)
    main = _loc_resolve(method, meta)
    res = []
    for fi, fault in enumerate(faults):
        length = fault.tau - 1 + length_cap
        paths, events, early = [], [], np.zeros(len(charts), dtype=int)
        for k in range(n_loc):
            jobctl.check()
            x = simulate_path(process, length, int(make_rng(seed, LOC_PURPOSE, fi, k).integers(2**31 - 1)), fault)
            t_need = 0
            for ci, chart in enumerate(charts):
                al = chart_on_path(chart, x, hs[ci], process)["alarms"]
                if not al:
                    continue
                if al[0] < fault.tau:
                    early[ci] += 1
                    continue
                events.append((ci, k, al[0], true_set))
                t_need = max(t_need, al[0])
            paths.append(x[:t_need])
        X = np.zeros((max([len(x) for x in paths] + [1]), n_loc, process.dim))
        for k, x in enumerate(paths):
            X[:len(x), k] = x
        nets = {f"net:{ci}": locrank.NetContrib(lib) for ci, lib in libs.items()}
        rk = locrank.rank_paths(X, events, sigma_inv, nets, len(charts), check=jobctl.check)
        res.append({"delta": fault.delta, "charts": [loc_cell(rk["tallies"][ci], main, {"false_alarm_before_tau": int(early[ci])})
                                                     for ci in range(len(charts))]})
    return {"method": main, "methods": meta, "true_vars": [v + 1 for v in true_set], "n_paths": n_loc,
            "trivial": process.shift_dir == "all", "by_delta": res, "top_k": locrank.TOPK,
            "note": "每条路径取故障后的第一次报警（故障前已误报的路径不计），所有定位方法在同一时刻、同一段数据上排序："
                    "条件排序、边际排序用报警前各变量的 EWMA（λ=0.2），网络变量贡献对网络按变量拆开的统计量做同样的 EWMA"}


# ====================================================================== 带标签的真实数据
def run_with_restarts(chart: ChartSpec, x: np.ndarray, h: float, process: ProcessSpec,
                      restart_after: Sequence[int] = (), factory: Optional[Any] = None) -> Dict[str, Any]:
    """在一条序列上运行控制图，每次报警后、以及 restart_after 中的位置（0 起算，含）之后都重新开始，
    相当于“报警后排查、处理完重新启动监控”。这样正常段的每点误报率才近似 1/ARL₀。"""
    import copy
    # factory(n)：n 条并行的控制图状态（PCA 用第一阶段相关阵、机器学习图用第一阶段数据训练时传入）
    fresh = factory(1) if factory is not None else ChartState(chart, 1, process)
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


def _chart_kind(chart: ChartSpec) -> str:
    """plain：对白化数据仿射不变（T²、MEWMA、MCUSUM 等）或单变量图；pca：需要原来的相关结构；ml：需要用第一阶段训练。"""
    if chart.type != "library":
        return "plain"
    from ..charts.multivariate import PCAChart
    lc = chart.library_chart()
    if lc.family == "ml":
        return "ml"
    return "pca" if isinstance(lc, PCAChart) else "plain"


def _state_factory(chart: ChartSpec, process: ProcessSpec, kind: str, R: Optional[np.ndarray],
                   train: Optional[np.ndarray]):
    """返回 factory(n)：n 条并行状态。pca 用第一阶段的相关阵做在控参数；ml 用第一阶段（标准化后）的数据训练一次。"""
    import copy
    from ..engine.charts import make_chart_state
    if kind == "plain":
        return lambda n: make_chart_state(chart, n, process)
    base = make_chart_state(chart, 1, process)
    if kind == "pca":
        base.lib.set_incontrol(np.zeros(R.shape[0]), R)
    else:
        base.lib.fit(train)

    def make(n: int):
        cs = copy.deepcopy(base)
        cs.lst = cs.lib.start(n)
        return cs
    return make


class _Draw:
    """校准用的在控数据从哪里来：simulated = 白化空间的独立标准正态（正态、参数已知的假定）；
    empirical = 从白化后的第一阶段行里重抽样（平稳自助法，平均块长 block；block = 1 即逐行独立重抽样）。"""

    def __init__(self, Zp: Optional[np.ndarray], p: int, block: float, rng: np.random.Generator,
                 seg_lo: Optional[np.ndarray] = None, seg_hi: Optional[np.ndarray] = None):
        self.Zp, self.p, self.block, self.rng, self.pos = Zp, p, float(block), rng, None
        # 参考库由几段拼成时（seg_lo / seg_hi：每行所在段的起止下标，止不含）：块在段内接着取、到段尾回到段首，不跨段
        self.seg_lo, self.seg_hi = seg_lo, seg_hi

    def start(self, n: int) -> None:
        if self.Zp is not None:
            self.pos = self.rng.integers(0, self.Zp.shape[0], n)

    def __call__(self, n: int) -> np.ndarray:
        if self.Zp is None:
            return self.rng.standard_normal((n, self.p))
        m = self.Zp.shape[0]
        jump = self.rng.random(n) < 1.0 / self.block
        if self.seg_lo is None:
            nxt = (self.pos + 1) % m
        else:
            nxt = self.pos + 1
            nxt = np.where(nxt >= self.seg_hi[self.pos], self.seg_lo[self.pos], nxt)
        self.pos = np.where(jump, self.rng.integers(0, m, n), nxt)
        return self.Zp[self.pos]

    def keep(self, mask: np.ndarray) -> None:
        if self.pos is not None:
            self.pos = self.pos[mask]


class _DriftDraw:
    """可选的慢漂移补偿（engine.drift.SlowBaseline）放进校准：白化空间的在控观测 → 原单位 → 过慢基线 → 再白化。
    每条校准路径一条基线，从第一阶段均值出发，与监控时完全相同。"""

    def __init__(self, inner: _Draw, base: Any, mu: np.ndarray, Lc: np.ndarray):
        self.inner, self.base, self.mu, self.Lc, self.st = inner, base, mu, Lc, None

    def start(self, n: int) -> None:
        self.inner.start(n)
        self.st = self.base.start(n)

    def __call__(self, n: int) -> np.ndarray:
        z = self.inner(n)
        x = self.mu + z @ self.Lc.T
        xc = self.base.step(self.st, x)
        return np.linalg.solve(self.Lc, (xc - self.mu).T).T

    def keep(self, mask: np.ndarray) -> None:
        self.inner.keep(mask)
        self.st = self.base.select(self.st, mask)


def _drift_option(req: Dict[str, Any], cols: List[str]) -> Optional[Dict[str, Any]]:
    """“慢漂移补偿”（可选，默认不用）：{"columns": [要补偿的列], "time_constant": T, "guard": G, "clip": c}。"""
    d = req.get("drift")
    if d in (None, "", False, {}):
        return None
    if not isinstance(d, dict):
        raise InputError("慢漂移补偿的设置须是一个对象：要补偿的列、时间常数、保护期、截断", field="drift")
    dc = d.get("columns") or []
    if isinstance(dc, str):
        dc = [dc]
    if not isinstance(dc, list) or not dc or not all(isinstance(c, str) and c in cols for c in dc):
        raise InputError("慢漂移补偿：请从已选的数值列里选要补偿的列", field="drift")
    T = _num(d, "time_constant", 300.0, 2.0, 1e6, float, label="慢基线时间常数（采样点）")
    G = _num(d, "guard", 60, 0, 100000, int, label="保护期（采样点）")
    c = _num(d, "clip", 3.0, 0.5, 100.0, float, label="截断（第一阶段标准差的倍数）")
    return {"columns": [c_ for c_ in cols if c_ in dc], "time_constant": T, "guard": G, "clip": c}


MAX_REF_DATASETS = 60
MAX_REF_ROWS = 200000


def _parse_ranges(v: Any, n: int, what: str) -> List[List[int]]:
    """行范围：“1-399, 600-900”或 [[1, 399], …]（从 1 数，含两端）；空着 = 全部行。"""
    if v in (None, "", []):
        return [[1, n]]
    items: List[Any] = []
    if isinstance(v, str):
        for part in v.replace("，", ",").replace("–", "-").replace("—", "-").replace("~", "-").split(","):
            part = part.strip()
            if not part:
                continue
            a, _, b = part.partition("-")
            items.append([a.strip(), (b or a).strip()])
    elif isinstance(v, list):
        items = [x if isinstance(x, (list, tuple)) else [x, x] for x in v]
    else:
        raise InputError(f"{what}的行范围请写成“1-399, 600-900”这样", field="reference")
    out = []
    for it in items:
        try:
            a, b = int(float(it[0])), int(float(it[1]))
        except (TypeError, ValueError, IndexError):
            raise InputError(f"{what}的行范围请写成“1-399, 600-900”这样（从 1 数，含两端）", field="reference")
        if not 1 <= a <= b <= n:
            raise InputError(f"{what}的行范围 {a}–{b} 超出了 1–{n}", field="reference")
        out.append([a, b])
    if len(out) > 200:
        raise InputError("行范围太多（最多 200 段）", field="reference")
    return out


def _reference_library(req: Dict[str, Any], ds: Any, cols: List[str], lab_col: str, normal: Optional[str],
                       mu: np.ndarray, cov: np.ndarray, phase1: int, eval_rows: np.ndarray,
                       std_cur: Optional[Tuple[np.ndarray, np.ndarray]] = None) -> Dict[str, Any]:
    """样本外在控参考库（calibration = "reference"）：另几份数据（例如别的试验的无故障记录）或本数据的其他段。
    每个“数据集 × 行范围”单元只取正常行（单元里有同名标签列时），按本单元自己的均值和协方差白化（standardize = own，
    适合各试验工况不同）或按本数据第一阶段的均值和协方差白化（current）；再按缺失 / 故障行切成连续段，
    重抽样时块只在段内接着取，保住段内的自相关。

    standardize = current 时另给机器学习图一份逐元素标准化的段（pieces_std）：用本数据第一阶段的均值、标准差（std_cur），
    和第一阶段数据的标准化完全相同，不经过“白化再还原”的矩阵乘（末位随计算机变）。own 时各段按自己的协方差白化后再映射到
    本数据的相关结构（W·Mᵀ），这一步数学上不能逐元素代替；机器学习图训练、打分前都四舍五入到 1e-9，末位差别不影响结果
    （tests/test_rc_iforest_repro.py 模拟另一台计算机检查过）。"""
    from .api import STORE, DataError
    ref = req.get("reference")
    if not isinstance(ref, dict):
        raise InputError("选了“用样本外参考数据校准”，请选参考数据集（可以是别的试验，也可以是本数据的其他行）",
                         field="reference")
    ids = ref.get("datasets") or ([ref["dataset"]] if ref.get("dataset") else [])
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list) or not ids:
        raise InputError("请至少选一份参考数据集", field="reference")
    if len(ids) > MAX_REF_DATASETS:
        raise InputError(f"参考数据集最多 {MAX_REF_DATASETS} 份", field="reference")
    std = ref.get("standardize", "own") or "own"
    if std not in ("own", "current", "own_phase1"):
        raise InputError("参考数据的标准化须为 own（各段用自己的均值和协方差）、current（用本数据第一阶段的）"
                         "或 own_phase1（每份参考数据用它自己第一阶段的）", field="reference")
    std_by = ref.get("std_rows_by") if isinstance(ref.get("std_rows_by"), dict) else {}
    if std == "own_phase1" and not std_by and ref.get("std_rows") in (None, "", []):
        raise InputError("参考数据按各自第一阶段标准化：请给出每份参考数据的第一阶段行范围（std_rows_by）", field="reference")
    normal_only = ref.get("normal_only", True) is not False
    p = len(cols)
    need = max(10, 2 * p + 2)
    L_cur = np.linalg.cholesky(cov) if p > 1 else None
    sd_cur = float(np.sqrt(cov[0, 0]))
    pieces: List[np.ndarray] = []
    pieces_std: List[np.ndarray] = []
    units: List[Dict[str, Any]] = []
    overlap = 0
    dmap = _batch_map(req)
    for did in ids:
        try:
            d = dmap.get(did) or STORE.get(did)
        except DataError as e:
            raise InputError(f"参考数据：{e}", field="reference")
        for c in cols:
            if c not in d.columns or not d.is_numeric(c):
                raise InputError(f"参考数据「{d.name}」里没有数值列「{c}」：参考数据要有和监控列同名的列", field="reference")
        Xd = np.column_stack([np.asarray(d.numeric(c), dtype=float) for c in cols])
        ok = ~np.isnan(Xd).any(axis=1)
        has_lab = normal_only and lab_col in d.columns
        if has_lab:
            if d.is_numeric(lab_col) and normal is None:
                raw = [None if not math.isfinite(v) else float(v) for v in d.numeric(lab_col)]
            else:
                raw = [None if v in (None, "") else v for v in d.text(lab_col)]
            lv = _label_vector(raw, normal)
            ok &= lv == 0
        same = d.id == ds.id
        rng_txt = ref.get("rows")
        if isinstance(ref.get("rows_by"), dict) and did in ref["rows_by"]:
            rng_txt = ref["rows_by"][did]
        if same and rng_txt in (None, "", []):
            raise InputError("参考数据里选了正在评价的这份数据：请填参考用的行范围（例如另一段无故障的记录），"
                             "不能拿评价用的行自己校准自己", field="reference")
        phase_std = None
        if std == "own_phase1":
            ps = std_by.get(did, ref.get("std_rows"))
            if ps in (None, "", []):
                raise InputError(f"参考数据「{d.name}」：请给出它的第一阶段行范围（用来标准化）", field="reference")
            psel = np.zeros(d.rows, dtype=bool)
            for a, b in _parse_ranges(ps, d.rows, f"参考数据「{d.name}」的第一阶段"):
                psel[a - 1:b] = True
            psel &= ok
            P1 = Xd[psel]
            if P1.shape[0] >= need:
                m_ = P1.mean(axis=0)
                if p == 1:
                    s_ = P1[:, 0].std(ddof=1)
                    if not s_ > 0:
                        raise InputError(f"参考数据「{d.name}」第一阶段的「{cols[0]}」没有波动", field="reference")
                    phase_std = (Xd - m_) / s_
                else:
                    try:
                        L_ = np.linalg.cholesky(np.cov(P1, rowvar=False))
                    except np.linalg.LinAlgError:
                        raise InputError(f"参考数据「{d.name}」第一阶段的协方差矩阵不可逆（有的列不变或完全相关）",
                                         field="reference")
                    phase_std = np.linalg.solve(L_, (Xd - m_).T).T
        for a, b in _parse_ranges(rng_txt, d.rows, f"参考数据「{d.name}」"):
            sel = np.zeros(d.rows, dtype=bool)
            sel[a - 1:b] = True
            sel &= ok
            if same:
                overlap += int(np.isin(np.flatnonzero(sel), eval_rows).sum())
            rows = Xd[sel]
            if rows.shape[0] < need:
                units.append({"dataset": d.name, "rows": [a, b], "used": 0, "skipped": True})
                continue
            S = None
            if p > 1 and std == "current" and std_cur is not None:
                S = (Xd - std_cur[0]) / std_cur[1]   # 与本数据第一阶段的标准化完全一样，逐元素算
            if std == "own_phase1":
                # 样本外：参考行（例如另一试验第一阶段之后、故障之前的正常数据）按那份数据自己的第一阶段的均值和协方差
                # 标准化（与那个试验监控时用的估计相同），所以参考数据里保留了“第一阶段估计 → 之后的数据”之间的偏差
                if phase_std is None:
                    raise InputError(f"参考数据「{d.name}」的第一阶段正常行太少（至少 {need} 行）", field="reference")
                W = phase_std
            elif std == "own":
                m_ = rows.mean(axis=0)
                if p == 1:
                    s_ = rows[:, 0].std(ddof=1)
                    if not s_ > 0:
                        raise InputError(f"参考数据「{d.name}」第 {a}–{b} 行的「{cols[0]}」没有波动", field="reference")
                    W = (Xd - m_) / s_
                else:
                    try:
                        L_ = np.linalg.cholesky(np.cov(rows, rowvar=False))
                    except np.linalg.LinAlgError:
                        raise InputError(f"参考数据「{d.name}」第 {a}–{b} 行的协方差矩阵不可逆（有的列不变或完全相关）",
                                         field="reference")
                    W = np.linalg.solve(L_, (Xd - m_).T).T
            else:
                W = (Xd - mu) / sd_cur if p == 1 else np.linalg.solve(L_cur, (Xd - mu).T).T
            # 按 sel 切成连续段
            idx = np.flatnonzero(sel)
            cut = np.flatnonzero(np.diff(idx) > 1) + 1
            used = 0
            for part in np.split(idx, cut):
                if part.size >= 2:
                    pieces.append(W[part])
                    if S is not None:
                        pieces_std.append(S[part])
                    used += part.size
            units.append({"dataset": d.name, "rows": [a, b], "used": used, "skipped": False})
    if not pieces:
        raise InputError(f"参考数据里没有可用的正常行（每个数据集 × 行范围至少要 {need} 行正常、无缺失的数据）",
                         field="reference")
    lens = np.array([q.shape[0] for q in pieces])
    if int(lens.sum()) > MAX_REF_ROWS:
        raise InputError(f"参考数据太多（{int(lens.sum())} 行，最多 {MAX_REF_ROWS} 行）", field="reference")
    off = np.r_[0, np.cumsum(lens)[:-1]]
    lo = np.repeat(off, lens)
    hi = np.repeat(off + lens, lens)
    return {"W": np.vstack(pieces), "pieces": pieces, "pieces_std": pieces_std or None, "seg_lo": lo, "seg_hi": hi, "rows": int(lens.sum()),
            "n_pieces": len(pieces), "min_piece": int(lens.min()), "standardize": std, "normal_only": normal_only,
            "units": units[:100], "n_units": len(units), "overlap": overlap,
            "datasets": list(dict.fromkeys(u["dataset"] for u in units))}


class _ScoreState:
    """机器学习图在“异常分”这一层的状态：异常分按图的平滑系数做 EWMA（平滑 = 1 时就是异常分本身）。
    按第一阶段数据校准机器学习图时，用留出的第一阶段行的异常分（模型没见过的数据）重抽样喂给它。"""

    def __init__(self, lam: float, z0: float, n: int):
        self.lam, self.z0, self.z = float(lam), float(z0), np.full(n, float(z0))

    def update(self, s: np.ndarray, t: int) -> np.ndarray:
        if self.lam >= 1.0:
            return s
        self.z = self.lam * s + (1 - self.lam) * self.z
        return self.z

    def keep(self, mask: np.ndarray) -> None:
        self.z = self.z[mask]


def _calibrate_draws(factory, draw: _Draw, M: Optional[np.ndarray], target: float, n: int, horizon: int,
                     univariate: bool) -> Dict[str, Any]:
    """n 条并行在控序列（draw 给出白化空间的观测，M 把它映射到控制图的输入空间），记下每条路径的“创纪录”值，
    再二分出使受限 ARL₀ = target 的 h。与 engine.simulate.calibrate_h 同一做法，只是在控数据的来源不同。"""
    from ..engine.simulate import Records

    def rec(n_runs: int, h_stop: float) -> Records:
        cs = factory(n_runs)
        draw.start(n_runs)
        idx = np.arange(n_runs)
        runmax = np.full(n_runs, -np.inf)
        reps, times, vals = [], [], []
        for t in range(1, horizon + 1):
            if t % 200 == 0:
                jobctl.check()
            z = draw(idx.size)
            x = z if M is None else z @ M.T
            st = np.asarray(cs.update(x[:, 0] if univariate else x, t), dtype=float)
            st = np.where(np.isfinite(st), st, np.inf)
            better = st > runmax
            if better.any():
                reps.append(idx[better]); times.append(np.full(int(better.sum()), t, dtype=np.int64))
                vals.append(st[better]); runmax[better] = st[better]
            done = runmax > h_stop
            if done.any():
                keep = ~done
                idx, runmax = idx[keep], runmax[keep]
                cs.keep(keep); draw.keep(keep)
                if idx.size == 0:
                    break
        cat = (lambda xs, dt: np.concatenate(xs) if xs else np.zeros(0, dtype=dt))
        return Records(cat(reps, np.int64), cat(times, np.int64), cat(vals, float), n_runs, horizon, h_stop)

    # 先用 100 条不提前停的路径找到统计量的取值范围，作为上界的起点
    pilot = rec(min(n, 100), math.inf)
    fin = pilot.value[np.isfinite(pilot.value)]
    lo = float(np.min(fin)) if fin.size else 0.0
    h_stop = float(np.quantile(fin, 0.99)) if fin.size else 1.0
    for _ in range(12):
        R = rec(n, h_stop)
        if R.arl(h_stop) >= target:
            break
        h_stop = h_stop + max(abs(h_stop - lo), 1e-6)
    else:
        raise InputError("校准时达不到目标 ARL₀（统计量的取值可能有上限）；请降低目标 ARL₀ 或换校准方式")
    a, b = lo - 1e-12, h_stop
    for _ in range(80):
        mid = 0.5 * (a + b)
        if R.arl(mid) < target:
            a = mid
        else:
            b = mid
    rl = R.run_lengths(b)
    return {"h": b, "calibration_arl0": float(rl.run_length.mean()),
            "calibration_mcse": float(rl.run_length.std(ddof=1) / math.sqrt(n)),
            "calibration_censored": float(1 - rl.event.mean())}


def _ref_summary(refl: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if refl is None:
        return None
    return {k: refl[k] for k in ("rows", "n_pieces", "min_piece", "standardize", "normal_only", "units", "n_units",
                                 "overlap", "datasets")}


def _calib_note(calib: str, phase1: int, target: float, block: float, rows: List[Dict[str, Any]],
                refl: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    if calib == "reference":
        ds_z = "、".join(f"「{d}」" for d in refl["datasets"][:6]) + (f" 等 {len(refl['datasets'])} 份" if len(refl["datasets"]) > 6 else "")
        ds_e = ", ".join(refl["datasets"][:6]) + (f" and {len(refl['datasets']) - 6} more" if len(refl["datasets"]) > 6 else "")
        stdm = refl["standardize"]
        std_z = {"own": "每份参考数据按它自己的均值和协方差标准化，",
                 "own_phase1": "每份参考数据按它自己第一阶段的均值和协方差标准化（和那份数据监控时用的估计相同，"
                               "所以保留了第一阶段估计和之后数据之间的偏差），",
                 "current": "参考数据按本数据第一阶段的均值和协方差标准化，"}[stdm]
        std_e = {"own": "each standardized by its own mean and covariance, ",
                 "own_phase1": "each standardized by the mean and covariance of its own phase I (the estimates that run is "
                               "monitored with, so the gap between phase I estimates and later data is kept), ",
                 "current": "standardized by this dataset's phase I mean and covariance, "}[stdm]
        zh = (f"控制限按样本外参考数据重抽样校准：参考数据来自{ds_z}，共 {refl['rows']} 行正常数据（{refl['n_pieces']} 段连续记录），"
              + std_z
              + f"再按平均块长 {block:g} 做平稳自助法（块只在一段记录内接着取，保住段内的自相关）；"
              "机器学习图用本数据第一阶段训练，按参考数据上的异常分校准。")
        en = (f"Limits are calibrated by resampling out-of-sample reference data: {refl['rows']} normal rows "
              f"({refl['n_pieces']} continuous records) from {ds_e}, "
              + std_e
              + f"then a stationary bootstrap with mean block length {block:g} (blocks stay inside one record, keeping its autocorrelation); "
              "machine-learning charts are trained on this dataset's phase I and calibrated on their scores on the reference data.")
        if refl.get("overlap"):
            zh += f"注意：参考数据里有 {refl['overlap']} 行也是本次评价用的行，这部分校准不是样本外的。"
            en += f" Note: {refl['overlap']} reference rows are also evaluation rows here, so that part is not out-of-sample."
        skipped = [u for u in refl["units"] if u.get("skipped")]
        if skipped:
            zh += f"有 {len(skipped)} 个参考数据段正常行太少，没有用。"
            en += f" {len(skipped)} reference ranges had too few normal rows and were not used."
        coarse = [r for r in rows if r.get("calibration_status") in ("off_target", "capped")]
        if coarse:
            zh += "没有校准到目标 ARL₀ 的图：" + "、".join(r["display"] for r in coarse) + "（不参与排名）。"
            en += " Not calibrated to the target ARL₀: " + ", ".join(r.get("display_en") or r["display"] for r in coarse) + " (not ranked)."
        return {"zh": zh, "en": en}
    if calib == "simulated":
        return {"zh": "控制限按正态、参数已知（用第一阶段的均值和协方差）模拟校准；第一阶段样本少时，"
                      "参数估计误差会让实际 ARL₀ 偏离目标。",
                "en": "Limits are calibrated by simulation under normality with the phase I mean and covariance taken as "
                      "known; with a small phase I, estimation error moves the actual ARL₀ away from the target."}
    zh = (f"控制限按第一阶段数据重抽样校准（平稳自助法，平均块长 {block:g}；机器学习图用留出的第一阶段行的异常分）。")
    en = (f"Limits are calibrated by resampling the phase I data (stationary bootstrap, mean block length {block:g}; "
          f"machine-learning charts use the anomaly scores of held-out phase I rows).")
    win = [f"{r['display']} 块长 {r['ml_score_block']:g}" for r in rows if r.get("ml_score_block")]
    if win:
        zh += ("带时间窗口的网络相邻异常分前后相关，重抽样平均块长取窗口长度的 2 倍：" + "、".join(win) + "。")
        en += (" Windowed networks give serially correlated scores, so their mean block length is twice the window: "
               + "; ".join(w.replace(" 块长 ", " block ") for w in win) + ".")
    if phase1 < 5 * target:
        zh += (f"第一阶段只有 {phase1} 行，不到目标 ARL₀ 的 5 倍：重抽样只能用这些行里的值，"
               "控制限很粗、实际 ARL₀ 可能和目标差很多，建议多留第一阶段数据或改用正态模拟校准。")
        en += (f" Phase I has only {phase1} rows, less than 5 times the target ARL₀: resampling can only reuse these "
               "values, so the limits are coarse and the actual ARL₀ may differ a lot from the target; use more phase I "
               "data or simulation-based calibration.")
    coarse = [r for r in rows if r.get("calibration_status") in ("off_target", "capped")]
    if coarse:
        lz = "、".join(f"{r['display']}（校准 ARL₀ ≈ {r['calibration_arl0']:.0f}）" for r in coarse)
        le = ", ".join(f"{r.get('display_en') or r['display']} (calibrated ARL₀ ≈ {r['calibration_arl0']:.0f})" for r in coarse)
        zh += ("这些图按重抽样没有校准到目标 ARL₀（可用的值太少，ARL₀ 只能跳着变）：" + lz +
               "；表中的 h 取不低于目标的那一档，实际误报会更少，检出也会显得更慢，所以它们不参与排名。")
        en += (" These charts were not calibrated to the target ARL₀ by resampling (too few distinct values, so ARL₀ moves "
               "in jumps): " + le + "; h is the first step at or above the target, so false alarms will be rarer and "
               "detection looks slower, and they are left out of the ranking.")
        if any(r["calibration_status"] == "capped" for r in coarse):
            zh += "其中标着“到达模拟上限”的图在校准路径的最大长度内几乎从不报警，它的 ARL₀ 只是模拟长度的上限，不是真实值。"
            en += (" Charts marked as hitting the simulation limit almost never alarm within the longest calibration path, "
                   "so their ARL₀ is only the path-length cap, not a real value.")
    return {"zh": zh, "en": en}


def calibration_status(cal: Dict[str, Any], target: float, horizon: int) -> str:
    """带标签对比里一张图的控制限有没有校准到目标 ARL₀（与引擎、偏移扫描同一判据：
    |校准 ARL₀ − 目标| ≤ max(5% × 目标, 3 × 标准误)）。
    ok：校准到了；off_target：没校准到（例如重抽样时统计量只有很少几个取值，ARL₀ 跳着变）；
    capped：校准路径大多到最大长度 horizon 都不报警，ARL₀ 停在模拟上限（目标根本达不到时二分会一直推到这里）。"""
    a0 = cal.get("calibration_arl0")
    if a0 is None:
        return "ok"
    se = float(cal.get("calibration_mcse") or 0.0)
    if abs(float(a0) - target) <= max(PASS_REL_TOL * target, PASS_K_SE * se):
        return "ok"
    if float(cal.get("calibration_censored") or 0.0) >= 0.5 or float(a0) >= 0.9 * horizon:
        return "capped"
    return "off_target"


def _drift_note(note: Dict[str, str], drift: Optional[Dict[str, Any]], rows: List[Dict[str, Any]],
                calib: str = "empirical") -> Dict[str, str]:
    if drift is None:
        return note
    cs = "、".join(drift["columns"])
    zh = (f"已对「{cs}」做慢漂移补偿：每个变量一条只用过去数据的慢基线（时间常数 {drift['time_constant']:g} 个点、"
          f"保护期 {drift['guard']} 个点、一次更新最多按 {drift['clip']:g} 个第一阶段标准差算），控制图看的是扣掉基线变化后的偏差；"
          "校准路径经过同样的基线。时间常数要远大于故障形成的时间、远小于漂移的时间尺度，否则缓慢发展的故障会被当成漂移吸收。")
    en = (f"Slow-drift compensation is on for {', '.join(drift['columns'])}: each variable has a causal slow baseline "
          f"(time constant {drift['time_constant']:g} points, guard {drift['guard']} points, updates clipped at "
          f"{drift['clip']:g} phase I SDs) and the charts monitor deviations from it; calibration paths go through the same "
          "baseline. Choose a time constant much longer than faults take to develop and much shorter than the drift, or "
          "slowly developing faults are absorbed as drift.")
    if any(r.get("ml_holdout_rows") for r in rows) and calib == "reference":
        zh += ("机器学习图的控制限按参考数据上的异常分校准，参考数据没有经过慢基线：参考数据里有慢漂移时，"
               "机器学习图的控制限会比经过基线的偏高、误报偏少。")
        en += (" Machine-learning charts are calibrated on anomaly scores of the reference data without the baseline: if the "
               "reference data drift slowly, their limits come out higher (fewer false alarms) than with the baseline.")
    elif any(r.get("ml_holdout_rows") for r in rows):
        zh += "机器学习图的控制限按留出第一阶段行的异常分校准，没有经过慢基线（第一阶段里基线不动，影响很小）。"
        en += (" Machine-learning charts are calibrated on anomaly scores of held-out phase I rows without the baseline "
               "(the baseline does not move within phase I, so the effect is small).")
    return {"zh": note["zh"] + zh, "en": note["en"] + " " + en}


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


def _batch_map(req: Dict[str, Any]) -> Dict[str, Any]:
    """labeled_batch 交给 labeled 的“编号 → 数据集”（含没放进内存、直接从“我的数据集”读出来的试验）。
    只认 Python 里传进来的 Dataset 对象，网页发来的 JSON 里不可能有。"""
    from .store import Dataset
    m = req.get("_dsmap")
    return {k: v for k, v in m.items() if isinstance(v, Dataset)} if isinstance(m, dict) else {}


def labeled(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _batch_map(req).get(req.get("dataset")) or _dataset(req)
    cols = req.get("columns") or []
    if isinstance(cols, str):
        cols = [cols]
    if not isinstance(cols, list) or not all(isinstance(c, str) for c in cols):
        raise InputError("请从列表里选择数值列", field="columns")
    if not cols:
        raise InputError(f"请选择 1–{MAX_COLS} 个数值列", field="columns")
    if len(cols) > MAX_COLS:
        raise InputError(f"最多监控 {MAX_COLS} 列，现在选了 {len(cols)} 列：请去掉一些列（例如恒定不变或重复的列）",
                         field="columns")
    for c in cols:
        if c not in ds.columns or not ds.is_numeric(c):
            raise InputError(f"“{c}”不是数值列")
    lab_col = req.get("label")
    if not lab_col or lab_col not in ds.columns:
        raise InputError("请选择标签列（哪些行是故障）")
    n = ds.rows
    if n > MAX_ROWS:
        raise InputError(f"数据最多 {MAX_ROWS:,} 行，这份有 {n:,} 行：请只取需要的行（例如在数据中心筛选后另存），"
                         "或把各次试验分成几份数据，用“多个试验一起评价”", field="dataset")
    if n * len(cols) > MAX_CELLS:
        raise InputError(f"行数 × 列数最多 {MAX_CELLS:,} 格，现在是 {n:,} 行 × {len(cols)} 列 = {n * len(cols):,} 格"
                         "（太大会占用过多内存）：请少选几列或只取需要的行", field="columns")
    t_start = time.perf_counter()
    X = np.column_stack([np.asarray(ds.numeric(c), dtype=float) for c in cols])
    n = X.shape[0]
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
    # 只有空着才“到第一个故障为止”；填 0 不再被悄悄换掉，而是报范围错误
    phase1 = first_fault if phase1 in (None, "") else _num(req, "phase1", first_fault, 2, n, int)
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
    drift = _drift_option(req, cols)
    base = None
    if drift is not None:
        from ..engine.drift import SlowBaseline
        sd1 = np.sqrt(np.diag(cov))
        if not np.all(sd1 > 0):
            raise InputError("慢漂移补偿：所选的列在第一阶段里没有波动")
        base = SlowBaseline(mu, sd1, [c in drift["columns"] for c in cols], time_constant=drift["time_constant"],
                            guard=drift["guard"], clip=drift["clip"])
        Lc = np.linalg.cholesky(cov)
        X = X.copy()
        X[phase1:] = base.apply(X[phase1:])["corrected"]      # 只用过去的数据，基线不随报警重启
        Z = np.linalg.solve(Lc, (X - mu).T).T
    process = ProcessSpec(dim=p) if p > 1 else ProcessSpec()
    charts = _charts(req, process)
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    calib = req.get("calibration", "simulated")
    if calib not in ("simulated", "empirical", "reference"):
        raise InputError("校准方式须为 simulated（正态模拟）、empirical（第一阶段重抽样）或 reference（样本外参考数据）")
    refl = None
    if calib == "reference":
        refl = _reference_library(req, ds, cols, lab_col, normal, mu, cov, phase1, np.flatnonzero(keep)[phase1:],
                                  detmath_std1(X[:phase1]) if p > 1 else None)
        block = _num(req, "block", 1, 1, max(1, refl["rows"] // 2), float, label="重抽样平均块长")
    else:
        block = _num(req, "block", 1, 1, max(1, phase1 // 2), float, label="重抽样平均块长")
    monitor_restart = bool(req.get("restart_phase2"))
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    n_cal = _num(req, "n_cal", 2000, 200, LIMITS["n_cal"], int)
    loc_method = _loc_method(req, len(charts))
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
    # 误报分开算：第一段故障之前的正常点（故障还没出现，最接近“在控”）和第一段故障之后的正常点（故障间隙、故障结束后，
    # 过程可能还没完全回到原状，误报往往多）
    ic_pre, ic_post = ic_idx[ic_idx < first_fault], ic_idx[ic_idx > first_fault]
    oc_idx = np.flatnonzero((lab == 1) & (np.arange(n) >= phase1))
    sigma_inv = np.linalg.inv(np.corrcoef(X[:phase1], rowvar=False)) if p > 1 else None
    xc = (X - mu) / np.sqrt(np.diag(cov)) if p > 1 else None
    # 给 PCA、机器学习图的标准化数据：均值、标准差用固定顺序的求和（np.cov 用矩阵乘，末位随计算机变）
    if p > 1:
        from .. import detmath
        mu1, sd1_ = detmath.mean_std0(X[:phase1])
        x_std = (X - mu1) / sd1_
    else:
        x_std = None
    # 白化空间 → 标准化空间：xc = Z·Mᵀ，M = D⁻¹L（L 为第一阶段协方差的 Cholesky 因子），M·Mᵀ = 第一阶段相关阵
    if p > 1:
        M = np.linalg.cholesky(cov) / np.sqrt(np.diag(cov))[:, None]
        R1 = M @ M.T
        R1 = 0.5 * (R1 + R1.T)
    else:
        M, R1 = None, None

    from .phase1_api import _display, display_names
    rows, stats_out, loc_libs, loc_segs = [], [], {}, []
    for ci, chart in enumerate(charts):
        jobctl.check()
        jobctl.report(ci / max(len(charts), 1), f"第 {ci + 1}/{len(charts)} 张图：{_display(chart)}")
        kind = _chart_kind(chart)
        # PCA 要看到原来的相关结构、机器学习图要用真实的第一阶段数据训练：都在标准化空间里做；
        # 其余多元图（T²、MEWMA、MCUSUM 等）对白化仿射不变，单变量图本来就是标准化后的
        use_std = kind != "plain" and p > 1
        # 标准化数据直接逐元素算（x_std），不经过“白化再还原”（Z·Mᵀ）：两者数学上相同，但后者要做矩阵乘，末位误差随
        # 计算机的线性代数库而变，还会把取值相同的观测（压力、流量这类只有几个档位的变量）弄成相差 1e-13 的不同值，
        # 孤立森林等按切分点分组的模型会因此在不同计算机上得到不同结果
        x_in = x_std if use_std else zx
        x2 = x_in if x_in.ndim == 2 else x_in[:, None]
        train, n_tr = None, phase1
        if kind == "ml":
            # 按第一阶段数据校准时，模型只用前 2/3 训练，后 1/3 留出来算异常分（在训练过的行上异常分偏小，
            # 用它们校准会让控制限偏低、误报偏多）；正态模拟校准时用全部第一阶段训练
            if calib == "empirical" and phase1 - int(phase1 * 2 / 3) >= 20 and int(phase1 * 2 / 3) >= 20:
                n_tr = int(phase1 * 2 / 3)
            train = x2[:n_tr]
        factory = _state_factory(chart, process, kind, R1, train)
        horizon = int(max(20 * target, 2000))
        if calib == "simulated" and kind == "plain" and base is None:
            cal = calibrate_h(process, chart, target, n_cal, horizon, seed, ci)
        elif calib in ("empirical", "reference") and kind == "ml":
            lib = factory(1).lib
            mem = int(lib.score_memory)
            sblock = max(block, 2.0 * mem) if mem > 1 else block
            if calib == "reference":
                # 样本外参考库：每一段映射到本数据的标准化空间后连续打分（窗口网络用段内前面的行作窗口），块不跨段
                sp = []
                std_pieces = refl["pieces_std"] if use_std else None
                for k_, piece in enumerate(refl["pieces"]):
                    xs = (std_pieces[k_] if std_pieces else piece @ M.T) if use_std else piece
                    sp.append(np.asarray(lib.series_scores(xs if xs.ndim == 2 else xs[:, None]), dtype=float))
                sc = np.concatenate(sp)[:, None]
                draw = _Draw(sc, 1, sblock, make_rng(seed, ci, PURPOSE["calibration"]), refl["seg_lo"], refl["seg_hi"])
            else:
                # 按整段第一阶段连续打分再取留出的行：带时间窗口的网络（nn_custom、deep_autoencoder）要用前面的行作窗口，
                # 不能把留出的行一行行单独送进网络（以前这样做会因输入形状不对而报错）
                s1 = lib.series_scores(x2[:phase1])
                sc = (s1[n_tr:] if n_tr < phase1 else s1)[:, None]
                # 相邻窗口重叠，异常分前后相关：重抽样的块长至少取窗口长度的 2 倍，保住这种相关（与神经网络页的校准一致）
                draw = _Draw(sc, 1, sblock, make_rng(seed, ci, PURPOSE["calibration"]))
            cal = _calibrate_draws(lambda n_: _ScoreState(lib.smooth, lib.z0, n_), draw, None, target, n_cal,
                                   horizon, True)
            cal["ml_train_rows"], cal["ml_holdout_rows"] = int(n_tr), int(sc.shape[0])
            if mem > 1:
                cal["ml_score_block"] = _r(sblock)
        elif calib == "reference":
            draw = _Draw(refl["W"], p, block, make_rng(seed, ci, PURPOSE["calibration"]), refl["seg_lo"], refl["seg_hi"])
            if base is not None:
                draw = _DriftDraw(draw, base, mu, Lc)
            cal = _calibrate_draws(factory, draw, M if use_std else None, target, n_cal, horizon, p == 1)
        else:
            draw = _Draw(None if calib == "simulated" else (Z[:phase1] if Z.ndim == 2 else Z[:phase1, None]), p, block,
                         make_rng(seed, ci, PURPOSE["calibration"]))
            if base is not None:
                draw = _DriftDraw(draw, base, mu, Lc)
            cal = _calibrate_draws(factory, draw, M if use_std else None, target, n_cal, horizon, p == 1)
        h = cal["h"]
        st = run_with_restarts(chart, x_in, h, process,
                               restart_after=[b for _, b in segs] + ([phase1 - 1] if monitor_restart else []),
                               factory=factory if kind != "plain" else None)
        alarm = st["alarm"]
        fa = int(alarm[ic_idx].sum())
        fa_pre, fa_post = int(alarm[ic_pre].sum()), int(alarm[ic_post].sum())
        seg_rows = []
        for a, b in segs:
            hit = np.flatnonzero(alarm[a:b + 1])
            seg_rows.append({"start": int(idx_orig[a]), "end": int(idx_orig[b]), "length": b - a + 1,
                             "detected": bool(hit.size), "delay": int(hit[0] + 1) if hit.size else None})
        det = [s for s in seg_rows if s["detected"]]
        loc = None                       # 定位在所有图都跑完之后统一做（网络变量贡献要用到所有神经网络图）
        loc_segs.append(seg_rows)
        if kind == "ml":
            loc_libs[ci] = factory(1).lib
        n_det, n_hit = len(det), int(alarm[oc_idx].sum()) if oc_idx.size else 0
        delays = [s["delay"] for s in det]
        rnd = lambda ci_: [_r(ci_[0]), _r(ci_[1])] if ci_ else None
        cst = calibration_status(cal, target, horizon)
        rows.append({"name": chart.label(), **display_names(chart), "h": _r(h),
                     "calibration_arl0": _r(cal.get("calibration_arl0")),
                     "calibration_mcse": _r(cal.get("calibration_mcse")),
                     "calibration_censored": _r(cal.get("calibration_censored")),
                     "calibration_status": cst, "calibration_horizon": horizon,
                     **({"limit_basis": cal["limit_basis"]} if cal.get("limit_basis") else {}),
                     "ml_train_rows": cal.get("ml_train_rows"), "ml_holdout_rows": cal.get("ml_holdout_rows"),
                     **({"ml_score_block": cal["ml_score_block"]} if "ml_score_block" in cal else {}),
                     "false_alarm_ci": rnd(wilson(fa, int(ic_idx.size))),
                     "detect_rate_points_ci": rnd(wilson(n_hit, int(oc_idx.size))),
                     "segment_rate": _r(n_det / len(seg_rows)) if seg_rows else None,
                     "segment_rate_ci": rnd(clopper_pearson(n_det, len(seg_rows))),
                     "mean_delay_ci": rnd(boot_mean_ci(delays, seed + ci)),
                     "false_alarms": fa, "n_ic": int(ic_idx.size),
                     "false_alarms_pre": fa_pre, "n_ic_pre": int(ic_pre.size),
                     "false_alarm_rate_pre": _r(fa_pre / ic_pre.size) if ic_pre.size else None,
                     "false_alarm_ci_pre": rnd(wilson(fa_pre, int(ic_pre.size))),
                     "false_alarms_post": fa_post, "n_ic_post": int(ic_post.size),
                     "false_alarm_rate_post": _r(fa_post / ic_post.size) if ic_post.size else None,
                     "false_alarm_ci_post": rnd(wilson(fa_post, int(ic_post.size))),
                     "false_alarm_rate": _r(fa / ic_idx.size) if ic_idx.size else None,
                     "empirical_arl0": _r(ic_idx.size / fa) if fa else None,
                     "detect_rate_points": _r(alarm[oc_idx].mean()) if oc_idx.size else None,
                     "segments_detected": len(det), "n_segments": len(seg_rows),
                     "mean_delay": _r(np.mean([s["delay"] for s in det])) if det else None,
                     "median_delay": _r(np.median([s["delay"] for s in det])) if det else None,
                     "segments": seg_rows[:200], "localization": loc})
        stride = _stat_stride(n)
        al_all = np.flatnonzero(alarm)
        al_show = _thin_alarms(al_all, stride)
        stats_out.append({"name": chart.label(), **display_names(chart), "h": _r(h), "stride": stride,
                          "stat": [_r(min(v, 1e9), 5) for v in st["stat"][::stride]],
                          "alarms": [int(i) for i in al_show], "n_alarms": int(al_all.size),
                          **({"alarms_thinned": True} if al_show.size < al_all.size else {})})

    loc_meta = _labeled_localization(rows, loc_segs, segs, loc_libs, xc, x_std, sigma_inv, causes, cols, loc_method) \
        if p > 1 else None
    lag1 = None
    if phase1 > 10:
        z1 = Z[:phase1, 0]
        lag1 = _r(np.corrcoef(z1[:-1], z1[1:])[0, 1])
    out = {"mode": "labeled", "dataset": ds.name, "columns": cols, "label": lab_col, "n_rows": int(n),
           "dropped": dropped, "phase1": int(phase1), "target_arl0": target, "calibration": calib,
           "block": block if calib in ("empirical", "reference") else None,
           "calibration_note": _drift_note(_calib_note(calib, phase1, target, block, rows, refl), drift, rows, calib),
           "reference": _ref_summary(refl), "restart_phase2": monitor_restart,
           "first_fault_row": int(idx_orig[first_fault]) if first_fault < n else None,
           "n_ic_pre": int(ic_pre.size), "n_ic_post": int(ic_post.size),
           "n_ic": int(ic_idx.size), "n_oc": int(oc_idx.size), "n_segments": len(segs), "lag1": lag1,
           "has_ml": any(c.type == "library" and c.library_chart().family == "ml" for c in charts),
           "segments": [[int(idx_orig[a]), int(idx_orig[b])] for a, b in segs][:200],
           "labels_stride": [int(v) for v in lab[::_stat_stride(n)]],
           "results": rows, "stats": stats_out, "cause_column": cause_col, "drift": drift, "loc_methods": loc_meta,
           "ci_note": {"zh": "95% 区间：误报率与故障点检出率用 Wilson 区间，故障段检出率用 Clopper–Pearson 精确区间，"
                             "平均延迟按故障段自助重抽样（2000 次）。相邻点的报警并不独立，点级区间偏窄，只作参考。",
                       "en": "95% intervals: Wilson for false-alarm and fault-point rates, Clopper–Pearson for the segment "
                             "detection rate, and a segment bootstrap (2,000 resamples) for the mean delay. Alarms on "
                             "neighbouring points are not independent, so point-level intervals are too narrow."},
           "config": {"dataset": ds.name, "columns": cols, "label": lab_col, "normal": req.get("normal"),
                      "phase1": int(phase1), "charts": [c.to_dict() for c in charts], "target_arl0": target,
                      "calibration": calib, "block": block, "seed": seed, "drift": drift,
                      **({"reference": {k: v for k, v in req["reference"].items()
                                        if k in ("datasets", "dataset", "rows", "rows_by", "standardize", "normal_only",
                                                 "std_rows", "std_rows_by")}}
                         if refl is not None else {}),
                      **({"restart_phase2": True} if monitor_restart else {})}}
    big = n > BIG_ROWS or p > BIG_COLS
    if big:
        sec = time.perf_counter() - t_start
        out["scale"] = {"rows": int(n), "cols": int(p), "seconds": round(sec, 1), "stride": _stat_stride(n),
                        "note": {"zh": f"数据较大（{n:,} 行 × {p} 列），这次计算用了 {_dur_zh(sec)}。网页上的统计量曲线每 "
                                       f"{_stat_stride(n)} 行取 1 点画出，报警位置也按同样间隔抽稀；"
                                       "表里的检出、延迟、误报都按全部行计算。",
                                 "en": f"Large data ({n:,} rows × {p} columns); this run took {_dur_en(sec)}. The statistic "
                                       f"curves show one point every {_stat_stride(n)} rows and alarm "
                                       "marks are thinned the same way; detections, delays and false alarms in the table use all rows."}}
    out["interpretation"] = interpret.compare(out)
    return out


def _stat_stride(n: int) -> int:
    """画图用的抽稀间隔：每 stride 行取 1 点，统计量序列不超过 2 × MAX_STAT_POINTS 点（再多网页画不动，也看不出差别）。"""
    return max(1, int(n) // MAX_STAT_POINTS)


def _thin_alarms(idx: np.ndarray, stride: int) -> np.ndarray:
    """报警位置（0 起算的行号）抽稀给网页画点：每个画图间隔里只留第一个报警，再多时等间隔取 MAX_STAT_POINTS 个，
    覆盖整段数据（以前只留前 2000 个，报警多时后面的报警点画不出来）。"""
    idx = np.asarray(idx, dtype=np.int64)
    if idx.size <= MAX_STAT_POINTS:
        return idx
    b = idx // max(1, int(stride))
    idx = idx[np.r_[True, b[1:] != b[:-1]]]
    if idx.size > MAX_STAT_POINTS:
        idx = idx[np.linspace(0, idx.size - 1, MAX_STAT_POINTS).round().astype(np.int64)]
    return idx


def _dur_zh(sec: float) -> str:
    return f"{sec:.0f} 秒" if sec < 90 else f"{sec / 60:.1f} 分钟"


def _dur_en(sec: float) -> str:
    return f"{sec:.0f} s" if sec < 90 else f"{sec / 60:.1f} min"


def cause_set(text: Any, cols: Sequence[str]) -> Optional[List[int]]:
    """故障变量列的一格 → 根因在监控列里的下标（可写几个，用逗号、顿号、分号或空格分开，例如因果数据设计生成的“F,T”）；
    空格子返回 None（这段没有可核对的真值）；写了但都不是监控列时返回 []（判到哪个变量都不算对）。"""
    import re
    names = [v for v in re.split(r"[,，、;；\s]+", str(text or "").strip()) if v]
    if not names:
        return None
    return sorted({cols.index(v) for v in names if v in cols})


def _labeled_localization(rows, seg_rows, segs, libs, xc, x_std, sigma_inv, causes, cols, method):
    """带标签数据：每张图在每段故障里的第一次报警处，所有定位方法在同一时刻、同一段数据上排序
    （条件 / 边际排序的 EWMA 从第 1 行开始，与 localize 相同）；有故障变量列时统计首位、前三位判对的比例。"""
    from . import locrank
    libs = {ci: lib for ci, lib in libs.items() if locrank.net_supported(lib)}
    meta = locrank.method_list(rows, libs)
    main = _loc_resolve(method, meta)
    events, where = [], []
    for ci, row in enumerate(rows):
        for si, ((a, _b), sg) in enumerate(zip(segs, seg_rows[ci])):
            if sg["detected"]:
                t_alarm = a + sg["delay"]
                truth = cause_set(causes[t_alarm - 1], cols) if causes is not None else None
                if causes is not None:
                    sg["loc_truth"] = causes[t_alarm - 1] or ""
                events.append((ci, 0, t_alarm, truth))
                where.append((ci, si))
    nets = {f"net:{ci}": locrank.NetContrib(lib) for ci, lib in libs.items()}
    rk = locrank.rank_paths(xc[:, None, :], events, sigma_inv, nets, len(rows), X_net=x_std[:, None, :], check=jobctl.check)
    for (ci, si), top in zip(where, rk["tops"]):
        sg = seg_rows[ci][si]
        sg["loc_top3"] = [cols[j] for j in top[main]]
        sg["loc_by_method"] = {m: [cols[j] for j in v] for m, v in top.items()}
    for ci, row in enumerate(rows):
        if any(sg["detected"] for sg in seg_rows[ci]):
            c = loc_cell(rk["tallies"][ci], main)
            row["localization"] = {"picked": c["picked"], "picked_top3": c["picked_top3"], "checked": c["by_method"][main]["checked"],
                                   "accuracy": c["accuracy"], "top3": c["top3"], "method": main, "by_method": c["by_method"]}
    return {"method": main, "methods": meta, "top_k": locrank.TOPK}


MAX_BATCH = 60
MISSED_DELAY = 1e7          # 漏检在排名和配对检验里当作的延迟：比任何可能的延迟都大（数据最多 MAX_ROWS 行）
EXACT_MAX_N = 60            # 配对检验的非零差值不超过这么多个时用精确分布，再多用正态近似


def _first_fault_row(d: Any, lab_col: str, normal: Optional[str]) -> Optional[int]:
    """一份数据里第一个故障行之前有几行（= 默认的第一阶段行数）；没有标签列或没有故障时返回 None。"""
    if lab_col not in d.columns:
        return None
    if d.is_numeric(lab_col) and normal is None:
        raw = [None if not math.isfinite(v) else float(v) for v in d.numeric(lab_col)]
    else:
        raw = [None if v in (None, "") else v for v in d.text(lab_col)]
    lv = _label_vector(raw, normal)
    hit = np.flatnonzero(lv == 1)
    return int(hit[0]) if hit.size else None


def _trial_rows(d: Any, cols: List[str], lab_col: str, normal: Optional[str], phase1: Optional[int]) -> Optional[Tuple[int, int]]:
    """一个试验在原始行号（从 1 数）里的第一阶段终点和第一个故障之前的行数，与 labeled() 的取法相同：
    先去掉监控列有缺失、标签为空的行，第一阶段 = 前 phase1 个剩下的行（空着 = 到第一个故障为止）。
    返回 (第一阶段最后一行, 第一个故障之前的行数)；这份数据缺列、没有故障或第一阶段到了故障里面时返回 None。"""
    if lab_col not in d.columns or any(c not in d.columns or not d.is_numeric(c) for c in cols):
        return None
    X = np.column_stack([np.asarray(d.numeric(c), dtype=float) for c in cols])
    if d.is_numeric(lab_col) and normal is None:
        raw = [None if not math.isfinite(v) else float(v) for v in d.numeric(lab_col)]
    else:
        raw = [None if v in (None, "") else v for v in d.text(lab_col)]
    try:
        lv = _label_vector(raw, normal)
    except InputError:
        return None
    kept = np.flatnonzero(~np.isnan(X).any(axis=1) & (lv >= 0))
    lk = lv[kept]
    if not (lk == 1).any():
        return None
    f = int(np.argmax(lk == 1))
    m = f if phase1 is None else int(phase1)
    if m < 1 or m > f:
        return None
    return int(kept[m - 1]) + 1, int(kept[f])


def _midranks(v: np.ndarray) -> np.ndarray:
    """从 1 数的名次，同值取平均名次。"""
    v = np.asarray(v, dtype=float)
    o = np.argsort(v, kind="mergesort")
    r = np.empty(v.size)
    s = v[o]
    i = 0
    while i < v.size:
        j = i
        while j + 1 < v.size and s[j + 1] == s[i]:
            j += 1
        r[o[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return r


def wilcoxon_signed_rank(diff: Sequence[float]) -> Dict[str, Any]:
    """配对差值的 Wilcoxon 符号秩检验（双侧）。差为 0 的对去掉（Wilcoxon 的做法），|差| 同值取平均名次。
    非零差值不超过 EXACT_MAX_N 个时 p 值按精确的条件分布算：在“差的符号随机”的原假设下，把每个名次的正负号逐一翻转，
    枚举 2ⁿ 种组合的正秩和分布（按名次的 2 倍做整数动态规划）；没有同值时就是经典的精确分布。
    更多时用正态近似（同值校正，不加连续性校正）。另给正态近似的 p 供对照。"""
    d = np.asarray([x for x in diff if x != 0], dtype=float)
    n = int(d.size)
    out: Dict[str, Any] = {"n": n, "w_plus": None, "w_minus": None, "p": 1.0, "p_normal": 1.0, "method": "none", "ties": False}
    if n == 0:
        return out
    r = _midranks(np.abs(d))
    wp, wm = float(r[d > 0].sum()), float(r[d < 0].sum())
    _, cnt = np.unique(np.abs(d), return_counts=True)
    ties = bool((cnt > 1).any())
    var = n * (n + 1) * (2 * n + 1) / 24.0 - float((cnt ** 3 - cnt).sum()) / 48.0
    t = min(wp, wm)
    p_norm = 1.0 if var <= 0 else min(1.0, math.erfc(abs(t - n * (n + 1) / 4.0) / math.sqrt(var) / math.sqrt(2.0)))
    out.update({"w_plus": _r(wp), "w_minus": _r(wm), "p_normal": _r(p_norm, 8), "ties": ties})
    if n <= EXACT_MAX_N:
        r2 = np.rint(2 * r).astype(np.int64)
        tot = int(r2.sum())
        f = np.zeros(tot + 1)
        f[0] = 1.0
        for k in r2:                    # 每个名次的符号各一半概率为正
            g = 0.5 * f
            g[k:] += 0.5 * f[:tot + 1 - k]
            f = g
        k_obs = int(np.rint(2 * t))
        p = min(1.0, 2.0 * float(f[:k_obs + 1].sum()))
        out.update({"p": _r(p, 8), "method": "exact"})
    else:
        out.update({"p": _r(p_norm, 8), "method": "normal"})
    return out


def _holm(ps: List[float]) -> List[float]:
    """Holm 逐步校正（控制族错误率）：按 p 从小到大，第 i 个乘以 (m − i + 1)，再取前面的最大值，不超过 1。"""
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    adj, run = [0.0] * m, 0.0
    for j, i in enumerate(order):
        run = max(run, min(1.0, (m - j) * ps[i]))
        adj[i] = run
    return adj


def _batch_ranks_pairs(trials: List[Dict[str, Any]], n_charts: int) -> Tuple[List[Optional[float]], List[Dict[str, Any]], int]:
    """平均排名和两两配对检验（与 SKAB 案例脚本 05_summarize.py、10_drift_diag_summary.py 的做法相同）。
    排名：每段故障里按检出延迟给各图排名（漏检排在最后、同名次取平均），同一试验的几段先平均，再对试验取平均。
    配对：每两张图按故障段逐段配对比较延迟，漏检当作很大的延迟，做 Wilcoxon 符号秩检验，再做 Holm 校正。
    只用所有图都有结果的试验。返回（各图平均排名、配对表、参与的试验数）。"""
    ok = [t for t in trials if "error" not in t and len(t["results"]) == n_charts]
    if not ok or n_charts < 2:
        return [None] * n_charts, [], len(ok)
    rank_sum = np.zeros(n_charts)
    seg_d: List[List[Optional[int]]] = [[] for _ in range(n_charts)]
    used = 0
    for t in ok:
        ns = min(len(x["seg_delays"]) for x in t["results"])
        if ns == 0:
            for x in t["results"]:
                x["rank"] = None
            continue
        tr = np.zeros(n_charts)
        for j in range(ns):
            v = [t["results"][c]["seg_delays"][j] for c in range(n_charts)]
            tr += _midranks(np.array([MISSED_DELAY if dv is None else dv for dv in v], dtype=float))
            for c in range(n_charts):
                seg_d[c].append(v[c])
        tr /= ns
        for c in range(n_charts):
            t["results"][c]["rank"] = _r(tr[c])
        rank_sum += tr
        used += 1
    ranks = [_r(v / used) if used else None for v in rank_sum]
    pairs = []
    for a in range(n_charts):
        for b in range(a + 1, n_charts):
            da = np.array([MISSED_DELAY if v is None else v for v in seg_d[a]], dtype=float)
            db = np.array([MISSED_DELAY if v is None else v for v in seg_d[b]], dtype=float)
            both = np.array([x is not None and y is not None for x, y in zip(seg_d[a], seg_d[b])], dtype=bool)
            diff = db - da                         # > 0：A 更快
            w = wilcoxon_signed_rank(diff)
            pairs.append({"a": a, "b": b, "n_segments": int(diff.size), "a_faster": int((diff > 0).sum()),
                          "b_faster": int((diff < 0).sum()), "same": int((diff == 0).sum()),
                          "only_a": int(sum(1 for x, y in zip(seg_d[a], seg_d[b]) if x is not None and y is None)),
                          "only_b": int(sum(1 for x, y in zip(seg_d[a], seg_d[b]) if x is None and y is not None)),
                          "median_diff_both": _r(float(np.median(diff[both]))) if both.any() else None,
                          "n_nonzero": w["n"], "w_plus": w["w_plus"], "w_minus": w["w_minus"], "p": w["p"],
                          "p_normal": w["p_normal"], "method": w["method"], "ties": w["ties"]})
    for pr, ph in zip(pairs, _holm([pr["p"] for pr in pairs])):
        pr["p_holm"] = _r(ph, 8)
    return ranks, pairs, used


def labeled_batch(req: Dict[str, Any]) -> Dict[str, Any]:
    """多个试验一起做（G6）：同样的列、标签、控制图和校准设置，逐个试验评价，再按控制图合计。
    reference.others：每个试验的在控参考数据取自其余各试验（留一法：自己的数据不进自己的校准）。
      "p1"（或 True，旧的写法）= 其余各试验的第一阶段（样本内：这些行在那些试验里已经用来估计参数）；
      "oos" = 其余各试验第一阶段之后、第一个故障之前的正常数据，按各自第一阶段的均值和协方差标准化（样本外，
      SKAB 案例脚本的主方案：common.py 的 W2，02_evaluate.py 的 LIBS = ("oos", "p1")）。
    合计里另给平均排名和两两配对检验（_batch_ranks_pairs）。"""
    from .api import STORE, DataError
    ids = [req.get("dataset")] + [i for i in (req.get("batch") or {}).get("datasets", []) if i != req.get("dataset")]
    ids = list(dict.fromkeys(i for i in ids if i))
    if len(ids) < 2:
        raise InputError("一起评价至少要两份数据（当前数据 + 至少一个其他试验）", field="batch")
    if len(ids) > MAX_BATCH:
        raise InputError(f"一次最多一起评价 {MAX_BATCH} 份数据", field="batch")
    dss = []
    from . import library
    ncol = len(req.get("columns") or []) if isinstance(req.get("columns"), list) else 1
    cells = 0
    for i in ids:
        try:
            # “我的数据集”里的编号（lib_…）：直接从库里读，不放进内存仓库（内存里最多同时放 30 份，试验可以更多）
            dss.append(library.read_entry(i) if isinstance(i, str) and i.startswith("lib_") else STORE.get(i))
        except DataError as e:
            raise InputError(f"一起评价的数据：{e}", field="batch")
        # 试验会一起读进内存：所选列合计超过上限就停（读到这一份为止，不再往下读）
        cells += dss[-1].rows * max(1, ncol)
        if cells > MAX_BATCH_CELLS:
            raise InputError(f"一起评价的数据太多：前 {len(dss)} 份的所选列合计已超过 {MAX_BATCH_CELLS:,} 格"
                             f"（行数 × 列数），会占用过多内存。请少选几个试验或几列，分几次评价", field="batch")
    # 同一份数据既按内存编号又按库编号选了两次时只算一次
    seen_ids, uniq = set(), []
    for d in dss:
        if d.id not in seen_ids:
            seen_ids.add(d.id); uniq.append(d)
    dss = uniq
    if len(dss) < 2:
        raise InputError("一起评价至少要两份数据（当前数据 + 至少一个其他试验）", field="batch")
    dsmap = {d.id: d for d in dss}
    ref = req.get("reference") if isinstance(req.get("reference"), dict) else None
    others_raw = ref.get("others") if ref else None
    others = {True: "p1", "p1": "p1", "oos": "oos"}.get(others_raw) if others_raw not in (None, False, "") else None
    if others_raw not in (None, False, "") and others is None:
        raise InputError("“参考数据取自其余各试验”须为 p1（其余试验的第一阶段）或 oos（其余试验第一阶段之后、故障之前的正常数据）",
                         field="reference")
    if others and req.get("calibration") != "reference":
        raise InputError("“参考数据取自其余各试验”要和“用样本外参考数据重抽样”校准一起用", field="reference")
    normal = req.get("normal")
    normal = None if normal in (None, "") else str(normal)
    p1_fixed = req.get("phase1") not in (None, "")
    if others == "oos" and not p1_fixed:
        raise InputError("参考数据取“其余各试验第一阶段之后、故障之前的正常数据”时，请填第一阶段行数（要比各试验的第一个故障早），"
                         "空着的话第一阶段一直到故障为止，故障之前就没有留出的正常数据了", field="phase1")
    p1n = _num(req, "phase1", 0, 2, MAX_ROWS, int) if p1_fixed else None
    cols = req.get("columns") or []
    cols = [cols] if isinstance(cols, str) else cols
    bounds = {}
    if others:
        bounds = {o.id: _trial_rows(o, cols if isinstance(cols, list) else [], req.get("label"), normal, p1n) for o in dss}
    trials, agg = [], {}
    for k, d in enumerate(dss):
        jobctl.check()
        jobctl.report(k / len(dss), f"第 {k + 1}/{len(dss)} 个试验：{d.name}")
        one = {kk: v for kk, v in req.items() if kk not in ("batch", "_dsmap")}
        one["dataset"] = d.id
        one["_dsmap"] = dsmap
        if others:
            rows_by, std_by = {}, {}
            for o in dss:
                if o.id == d.id or bounds.get(o.id) is None:
                    continue
                e1, ff = bounds[o.id]
                if others == "p1":
                    rows_by[o.id] = f"1-{e1}"
                elif ff > e1:
                    rows_by[o.id], std_by[o.id] = f"{e1 + 1}-{ff}", f"1-{e1}"
            if not rows_by:
                trials.append({"dataset": d.name, "error": "其余试验里找不到可用的参考数据（标签列里没有故障，或第一阶段之后马上就是故障）"})
                continue
            rr = {kk: v for kk, v in ref.items() if kk not in ("others", "datasets", "rows", "rows_by", "std_rows", "std_rows_by")}
            if others == "oos":
                rr["standardize"] = "own_phase1"
                rr["std_rows_by"] = std_by
            elif rr.get("standardize") == "own_phase1":
                rr["standardize"] = "own"
            one["reference"] = {**rr, "datasets": list(rows_by), "rows_by": rows_by}
        try:
            with jobctl.scope(k / len(dss), (k + 1) / len(dss)):
                r = labeled(one)
        except InputError as e:
            trials.append({"dataset": d.name, "error": str(e)})
            continue
        trials.append({"dataset": d.name, "phase1": r["phase1"], "n_segments": r["n_segments"], "first_fault_row": r["first_fault_row"],
                       **({"reference_rows": r["reference"]["rows"]} if r.get("reference") else {}),
                       "results": [{k2: x.get(k2) for k2 in ("name", "display", "display_en", "h", "calibration_arl0",
                                                               "calibration_status", "segments_detected", "n_segments",
                                                               "mean_delay", "false_alarms_pre", "n_ic_pre", "false_alarms_post",
                                                               "n_ic_post")}
                                   | {"delays": [sg["delay"] for sg in x["segments"] if sg["detected"]],
                                      "seg_delays": [sg["delay"] if sg["detected"] else None for sg in x["segments"]]}
                                   for x in r["results"]]})
        for ci, x in enumerate(r["results"]):
            a = agg.setdefault(ci, {"name": x["name"], "display": x.get("display"), "display_en": x.get("display_en"),
                                    "trials": 0, "segments_detected": 0, "n_segments": 0, "delays": [],
                                    "false_alarms_pre": 0, "n_ic_pre": 0, "false_alarms_post": 0, "n_ic_post": 0,
                                    "off_target": 0, "hs": []})
            a["trials"] += 1
            for k2 in ("segments_detected", "n_segments", "false_alarms_pre", "n_ic_pre", "false_alarms_post", "n_ic_post"):
                a[k2] += int(x.get(k2) or 0)
            a["delays"] += [sg["delay"] for sg in x["segments"] if sg["detected"]]
            a["off_target"] += x.get("calibration_status") in ("off_target", "capped")
            a["hs"].append(x["h"])
    ok = [t for t in trials if "error" not in t]
    if not ok:
        raise InputError("所有试验都没有完成：" + "；".join(f"{t['dataset']}：{t['error']}" for t in trials))
    rows = []
    for ci in sorted(agg):
        a = agg[ci]
        dl = np.asarray(a.pop("delays"), dtype=float)
        hs = a.pop("hs")
        a.update({"mean_delay": _r(dl.mean()) if dl.size else None, "median_delay": _r(np.median(dl)) if dl.size else None,
                  "segment_rate": _r(a["segments_detected"] / a["n_segments"]) if a["n_segments"] else None,
                  "segment_rate_ci": [_r(v) for v in clopper_pearson(a["segments_detected"], a["n_segments"])] if a["n_segments"] else None,
                  "false_alarm_rate_pre": _r(a["false_alarms_pre"] / a["n_ic_pre"]) if a["n_ic_pre"] else None,
                  "false_alarm_rate_post": _r(a["false_alarms_post"] / a["n_ic_post"]) if a["n_ic_post"] else None,
                  "h_median": _r(np.median(hs))})
        rows.append(a)
    ranks, pairs, n_ranked = _batch_ranks_pairs(trials, len(rows))
    for a, rk in zip(rows, ranks):
        a["mean_rank"] = rk
    for pr in pairs:
        pr["name_a"], pr["name_b"] = rows[pr["a"]]["name"], rows[pr["b"]]["name"]
    out = {"mode": "labeled_batch", "datasets": [d.name for d in dss], "n_trials": len(dss), "n_done": len(ok),
           "columns": req.get("columns"), "label": req.get("label"), "calibration": req.get("calibration", "simulated"),
           "reference_others": others, "target_arl0": req.get("target_arl0") or 370, "results": rows, "trials": trials,
           "pairs": pairs, "n_ranked": n_ranked, "missed_delay": MISSED_DELAY,
           "drift": _drift_option(req, cols) if isinstance(cols, list) and cols and req.get("drift") else None,
           "restart_phase2": bool(req.get("restart_phase2")), "block": req.get("block"),
           "config": {k: v for k, v in req.items() if k not in ("batch", "_dsmap")} | {"datasets": [d.id for d in dss]}}
    out["interpretation"] = interpret.compare_batch(out)
    return out


def compare_api(req: Dict[str, Any]) -> Dict[str, Any]:
    mode = req.get("mode", "simulation")
    if mode == "simulation" and req.get("causal"):
        from .causal_sim import causal_simulation      # 因果数据设计的结构方程模型当作过程
        return causal_simulation(req)
    if mode == "simulation":
        return simulation(req)
    if mode == "labeled" and (req.get("batch") or {}).get("datasets"):
        return labeled_batch(req)          # 多个试验一起做
    if mode == "labeled":
        return labeled(req)
    raise InputError("对比方式须为“模拟数据”或“带标签的实际数据”")
