"""蒙特卡洛运行长度模拟与 ARL0 校准。

校准采用"运行最大值记录"方法：对同一批在控路径，记录每条路径上统计量创新高的时刻和数值。
首次超过 h 的时刻必然是一次创新高，因此任意 h 下的运行长度都能由记录精确求出。
这样校准过程中所有候选 h 共用同一批随机路径（共同随机数），ARL(h) 对 h 单调，二分搜索稳定。
最终控制限再用独立种子的新路径做验证。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

import numpy as np

from . import jobctl
from .charts import ChartSpec, make_chart_state
from .metrics import RunLengths, summarize
from .process import IC, FaultSpec, ProcessSpec, ProcessState

PURPOSE = {"calibration": 1, "validation": 2, "oc": 3}
CHECK_EVERY = 64   # 每推进这么多步检查一次取消标志、报告一次进度（开销可以忽略）


class NaNStatisticError(ValueError):
    """控制图统计量出现 NaN。NaN 与控制限比较永远为假，以前会被当成“没报警”而静默记为截尾。"""


def check_stat(s: np.ndarray, chart: Any, t: int) -> None:
    """统计量里有 NaN 就报错（与自编统计量、插件的检查一致）；+∞ 视为超出控制限，照常报警。"""
    if np.isnan(s).any():
        k = int(np.isnan(s).sum())
        name = chart.label() if hasattr(chart, "label") else str(chart)
        raise NaNStatisticError(f"{name}：第 {t} 步有 {k} 条路径的统计量为 NaN（常见原因：除以 0、对负数开方或取对数、"
                                "协方差矩阵奇异、数值溢出），无法判断是否报警；请检查方法的参数或实现")


def make_rng(seed: int, *path: int) -> np.random.Generator:
    """由根种子和用途路径派生独立随机流，保证可复现且各用途互不重叠。"""
    return np.random.default_rng(np.random.SeedSequence([int(seed), *map(int, path)]))


def simulate_run_lengths(process: ProcessSpec, chart: ChartSpec, h: float, n: int, horizon: int,
                         rng: np.random.Generator, fault: FaultSpec = IC, paired: bool = False, *,
                         progress: Optional[Callable[[float], None]] = None, cancel: Any = None) -> RunLengths:
    """paired=True 时每一步都为全部 n 条路径生成观测（已报警的路径也继续推进），
    使不同方法在同一种子下看到完全相同的观测序列，可做逐路径成对比较。

    progress(frac)：可选，按已报警路径的比例报告进度；cancel：可选的取消标志（见 jobctl.check_token）。
    两者都缺省时仍会检查后台任务的当前取消标志（jobctl），被取消时抛出 jobctl.JobCancelled。"""
    if n < 1 or horizon < 1:
        raise ValueError("模拟路径数和最大运行长度都须大于 0")
    ps, cs = ProcessState(process, n, rng, fault), make_chart_state(chart, n, process)
    idx = np.arange(n)
    rl = np.full(n, horizon, dtype=np.int64)
    ev = np.zeros(n, dtype=bool)
    for t in range(1, horizon + 1):
        if t % CHECK_EVERY == 0:
            jobctl.check_token(cancel)
            if progress is not None:
                progress(1.0 - idx.size / n)
        x = fault.apply(ps.step(t), t, ps.direction, ps.rng)
        s = cs.update(x[idx] if paired else x, t)
        check_stat(s, chart, t)
        alarm = s > h
        if alarm.any():
            hit = idx[alarm]
            rl[hit] = t
            ev[hit] = True
            keep = ~alarm
            idx = idx[keep]
            if not paired:
                ps.keep(keep)
            cs.keep(keep)
            if idx.size == 0:
                break
    return RunLengths(rl, ev, horizon, tau=None if fault.type == "none" else fault.tau)


@dataclass
class Records:
    rep: np.ndarray
    time: np.ndarray
    value: np.ndarray
    n: int
    horizon: int
    h_stop: float

    def run_lengths(self, h: float) -> RunLengths:
        if h > self.h_stop:
            raise ValueError("h 超过记录覆盖范围 h_stop")
        m = self.value > h
        reps, first = np.unique(self.rep[m], return_index=True)  # 记录按时间追加，首次出现即最早
        rl = np.full(self.n, self.horizon, dtype=np.int64)
        ev = np.zeros(self.n, dtype=bool)
        rl[reps] = self.time[m][first]
        ev[reps] = True
        return RunLengths(rl, ev, self.horizon)

    def arl(self, h: float) -> float:
        return float(self.run_lengths(h).run_length.mean())


def simulate_records(process: ProcessSpec, chart: ChartSpec, n: int, horizon: int,
                     rng: np.random.Generator, h_stop: float, *,
                     progress: Optional[Callable[[float], None]] = None, cancel: Any = None) -> Records:
    """progress / cancel 的含义同 simulate_run_lengths。"""
    ps, cs = ProcessState(process, n, rng), make_chart_state(chart, n, process)
    idx = np.arange(n)
    runmax = np.full(n, -np.inf)
    reps, times, vals = [], [], []
    for t in range(1, horizon + 1):
        if t % CHECK_EVERY == 0:
            jobctl.check_token(cancel)
            if progress is not None:
                progress(1.0 - idx.size / n)
        s = cs.update(ps.step(), t)
        check_stat(s, chart, t)
        better = s > runmax
        if better.any():
            reps.append(idx[better])
            times.append(np.full(int(better.sum()), t, dtype=np.int64))
            vals.append(s[better])
            runmax[better] = s[better]
        done = runmax > h_stop
        if done.any():
            keep = ~done
            idx, runmax = idx[keep], runmax[keep]
            ps.keep(keep)
            cs.keep(keep)
            if idx.size == 0:
                break
    cat = (lambda xs, dt: np.concatenate(xs) if xs else np.zeros(0, dtype=dt))
    return Records(cat(reps, np.int64), cat(times, np.int64), cat(vals, float), n, horizon, h_stop)


def calibrate_h(process: ProcessSpec, chart: ChartSpec, target: float, n: int, horizon: int,
                rng_seed: int, chart_index: int = 0, max_expand: int = 12) -> Dict[str, Any]:
    """搜索使在控受限 ARL 达到 target 的控制限 h（共同随机数 + 二分）。

    目标不可达时抛出 reach.UnreachableTargetError（RuntimeError 的子类），说明是哪个控制图、为什么：
    已知有上限的规则（如"连续 r 点同侧"）在模拟前就判断；其他情形在放大 h 时检测 ARL 的平台。

    同一组设置的结果是确定的，算过一次后从内存缓存（calcache）取，结果里多一个 cached: True。"""
    from . import calcache
    key = calibrate_h_key(process, chart, target, n, horizon, rng_seed, chart_index, max_expand)
    hit = calcache.get(key)
    if hit is not None:
        return hit
    res = _calibrate_h(process, chart, target, n, horizon, rng_seed, chart_index, max_expand)
    calcache.put(key, res)
    return res


def calibrate_h_key(process: ProcessSpec, chart: ChartSpec, target: float, n: int, horizon: int,
                    rng_seed: int, chart_index: int = 0, max_expand: int = 12) -> Optional[str]:
    """calibrate_h 的缓存键（不可缓存时为 None）。"""
    from . import calcache
    return calcache.make_key("calibrate_h", process, chart, target=float(target), n=int(n), horizon=int(horizon),
                             seed=int(rng_seed), chart_index=int(chart_index), max_expand=int(max_expand))


def _calibrate_h(process: ProcessSpec, chart: ChartSpec, target: float, n: int, horizon: int,
                 rng_seed: int, chart_index: int = 0, max_expand: int = 12) -> Dict[str, Any]:
    from .reach import UnreachableTargetError, check_reachable, unreachable_info
    from .calibrate import exact_known_h
    h_exact = exact_known_h(process, chart, target)
    if h_exact is not None:      # T²、参数已知、多元正态独立：精确 χ² 分位数，没有模拟误差
        from .calibrate import t2_limit_basis
        return {"h": h_exact, "calibration_arl0": float(target), "calibration_mcse": 0.0, "calibration_censored": 0.0,
                "n_cal": int(n), "horizon": horizon, "exact": True,
                "limit_basis": t2_limit_basis(process.dim, target, h_exact)}
    check_reachable(process, chart, target)
    h_hi = chart.initial_h_hi(process)
    prev, flat = None, 0
    for _ in range(max_expand):
        rec = simulate_records(process, chart, n, horizon,
                               make_rng(rng_seed, chart_index, PURPOSE["calibration"]), h_hi,
                               progress=lambda f: jobctl.report(0.95 * f))   # 后台任务里按已停的路径比例推进进度
        a = rec.arl(h_hi)
        if a >= target:
            break
        # h 放大 30% 而 ARL 几乎不变（< 1%）：ARL 有上限，继续放大没有意义
        flat = flat + 1 if prev is not None and a < prev * 1.01 else 0
        if flat >= 2 and a < 0.98 * target and float(np.mean(~rec.run_lengths(h_hi).event)) < 0.05:
            info = unreachable_info(process, chart, target, a,
                                    f"把控制限放大到 h = {h_hi:.3g} 时在控 ARL 仍停在约 {a:.0f}，不再随 h 增长",
                                    f"enlarging the limit to h = {h_hi:.3g} leaves the in-control ARL at about {a:.0f}; it no longer grows with h",
                                    False)
            raise UnreachableTargetError(info["message"], info)
        prev = a
        h_hi *= 1.3
    else:
        raise RuntimeError(f"{chart.label()}：在搜索范围内达不到目标 ARL₀ = {target:g}"
                           f"（h 放大到 {h_hi / 1.3:.3g} 时 ARL 约 {prev:.0f}）：请增大 horizon 或检查参数")
    lo, hi = 0.0, h_hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if rec.arl(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-7:
            break
    h = hi
    cal = summarize(rec.run_lengths(h))
    return {"h": h, "calibration_arl0": cal["restricted_mean"], "calibration_mcse": cal["mcse"],
            "calibration_censored": cal["censored"], "n_cal": n, "horizon": horizon}


# 在控 ARL₀ 的统一通过判据（“单条路径与 ARL”页的 ARL 评价、偏移扫描、多图对比共用）：
#     |ARL₀̂ − 目标| ≤ max(PASS_REL_TOL × 目标, PASS_K_SE × SE)
# ARL₀̂ 是独立验证的估计，SE 是验证与校准的合成蒙特卡洛标准误。相对容差 5% 是研究者想要的精度；
# 3·SE 是这次模拟本身能分辨的精度（偏差小于 3 倍标准误时，单凭点估计判“偏离”只是在看随机误差）。
PASS_REL_TOL = 0.05
PASS_K_SE = 3.0


def pass_band(target: float, se: Optional[float], rel_tol: float = PASS_REL_TOL, k: float = PASS_K_SE) -> float:
    """统一判据的通过带（ARL 单位）：max(rel_tol·目标, k·SE)。"""
    return max(float(rel_tol) * float(target), float(k) * float(se or 0.0))


def pass_rule_text(target: float, rel_tol: float = PASS_REL_TOL, k: float = PASS_K_SE) -> Dict[str, str]:
    t = float(target)
    return {"zh": f"通过判据：|ARL₀ − 目标| ≤ max({rel_tol * 100:g}% × 目标, {k:g} × SE)；目标 {t:g} 时至少 ±{rel_tol * t:.3g}，"
                  f"SE 大时放宽到 ±{k:g}·SE。ARL₀ 来自独立验证，SE 为验证与校准的合成标准误。“单条路径与 ARL”页和偏移扫描用同一判据。",
            "en": f"Pass rule: |ARL₀ − target| ≤ max({rel_tol * 100:g}% × target, {k:g} × SE); for target {t:g} that is at least "
                  f"±{rel_tol * t:.3g}, widened to ±{k:g}·SE when the SE is larger. ARL₀ comes from independent validation and SE "
                  f"combines validation and calibration error. The Single path & ARL page and the shift sweep use the same rule."}


def judge_ic(arl0: float, mcse: Optional[float], target: float, tolerance: float,
             precision: float, mcse_cal: Optional[float] = None) -> str:
    """独立验证的在控判定。

    验证值与目标之差同时含有校准抽样误差和验证抽样误差，故用合成标准误
    se = sqrt(mcse_val² + mcse_cal²)。
    - off_target：偏差超出统一判据的通过带 max(tolerance·目标, 3·se)（tolerance 为相对容差，界面用 5%），
      即统计上显著且实际上不可忽略
    - imprecise：验证的相对 MCSE 超过 precision
    - ok：其余情况
    """
    if mcse is None:
        return "imprecise"
    se = (mcse ** 2 + (mcse_cal or 0.0) ** 2) ** 0.5
    dev = abs(arl0 - target)
    if dev > pass_band(target, se, tolerance):
        return "off_target"
    if mcse / target > precision:
        return "imprecise"
    return "ok"
