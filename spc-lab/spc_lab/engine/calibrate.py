"""控制限校准：把控制图的在控 ARL（ARL₀）调到目标值。三种方法：

mc_bisect      蒙特卡洛 + 二分（共同随机数，见 simulate.calibrate_h）；校准的 2 倍标准误超过容差时把重复次数加倍、
               重新校准，直到够精确或用完运行预算；停止后再用一条全新的随机流做独立验证（不参与停止判断）。
robbins_monro  随机逼近（Robbins–Monro）：在 log h 上迭代，每步用一批运行长度估计 ARL，
               步长按 k^(-0.6) 递减，最后取后半段迭代值的平均（Polyak–Ruppert 平均），再做独立验证。
markov_chain   Brook–Evans 马尔可夫链近似（单变量、独立同分布观测）：把统计量的继续区间离散成
               若干状态，ARL 由线性方程组 (I − Q)·ARL = 1 求出，再对 h 求根。没有蒙特卡洛误差，
               只有离散化误差（状态数 150–200 时一般在 0.5% 以内）。Shewhart 图用闭式解。

关于容差：蒙特卡洛估计的标准误 SE ≈ SDRL/√n ≈ ARL/√n（运行长度近似几何分布）。
ARL₀ = 370、容差 ±1 时，要让 95% 置信区间落在容差带内约需 (1.96·370/1)² ≈ 53 万次运行。
所以这里的“落在容差内”只按 |估计 − 目标| ≤ 容差 判断，同时如实报告 SE；预算用完时在 note 里说明。
网页上的“通过”用 |估计 − 目标| ≤ max(容差, 2·SE)（pass_band），容差小于验证本身能分辨的精度时不误判。

两侧 CUSUM 的马尔可夫链：分别求上侧 ARL⁺ 与下侧 ARL⁻，再按 Lucas & Crosier (1982) 的常用近似
    1/ARL = 1/ARL⁺ + 1/ARL⁻
合成（两个单侧统计量不能同时为正时此式精确；k = 0.5 时误差很小）。不支持起点（headstart）。
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np

from . import jobctl
from .charts import ChartSpec
from .metrics import summarize
from .process import IC, FaultSpec, ProcessSpec
from .simulate import PURPOSE, calibrate_h, make_rng, simulate_records, simulate_run_lengths

METHODS = ("mc_bisect", "robbins_monro", "markov_chain")
METHOD_NOTES = {
    "mc_bisect": "蒙特卡洛 + 二分（共同随机数），精度不够时加倍重复次数，停止后用全新随机流独立验证",
    "robbins_monro": "随机逼近：在 log h 上迭代，Polyak 平均，最后独立验证",
    "markov_chain": "Brook–Evans 马尔可夫链近似，解线性方程组求 ARL，无蒙特卡洛误差（仅单变量独立同分布）",
}
# 随机流用途编号：与 simulate.PURPOSE（1–3）、path（9）、compare（11）区分
CAL_PURPOSE = {"bisect": 21, "validate": 22, "rm_pilot": 23, "rm_step": 24, "final_check": 25}
DEFAULT_STATES = {"ewma": 201, "cusum": 200}


def default_target(process: ProcessSpec) -> float:
    """惯例：单变量过程 ARL₀ = 370（对应 3σ Shewhart），多元过程 200。"""
    return 370.0 if getattr(process, "dim", 1) == 1 else 200.0


def default_horizon(target: float) -> int:
    return int(max(20 * target, 2000))


# ====================================================================== 噪声分布的累积分布函数
_erf = np.frompyfunc(math.erf, 1, 1)
_SQRT2 = math.sqrt(2.0)


def _phi(x) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return 0.5 * (1.0 + _erf(x / _SQRT2).astype(float))


def _gammp(a: float, x: float) -> float:
    """正则化下不完全伽马函数 P(a, x)（级数 / 连分式，Numerical Recipes 6.2）。"""
    if x <= 0.0:
        return 0.0
    gln = math.lgamma(a)
    if x < a + 1.0:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(1000):
            ap += 1.0
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-15:
                break
        return min(1.0, s * math.exp(-x + a * math.log(x) - gln))
    b, c, d = x + 1.0 - a, 1e300, 1.0 / (x + 1.0 - a)
    hh = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        de = d * c
        hh *= de
        if abs(de - 1.0) < 1e-15:
            break
    return max(0.0, 1.0 - math.exp(-x + a * math.log(x) - gln) * hh)


def _betacf(a: float, b: float, x: float) -> float:
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1e-300 if abs(d) < 1e-300 else d
    d = 1.0 / d
    hh = d
    for m in range(1, 1000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1e-300 if abs(d) < 1e-300 else d
        c = 1.0 + aa / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        hh *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1e-300 if abs(d) < 1e-300 else d
        c = 1.0 + aa / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        de = d * c
        hh *= de
        if abs(de - 1.0) < 1e-15:
            break
    return hh


def _betai(a: float, b: float, x: float) -> float:
    """正则化不完全贝塔函数 I_x(a, b)（Numerical Recipes 6.4）。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _t_cdf(u: float, nu: float) -> float:
    tail = 0.5 * _betai(0.5 * nu, 0.5, nu / (nu + u * u))
    return 1.0 - tail if u >= 0 else tail


@lru_cache(maxsize=16)
def _table(noise: str, param: float) -> Tuple[np.ndarray, np.ndarray]:
    """t 与 gamma 噪声：在 sinh 型非均匀网格上算精确 CDF，之后线性插值（网格覆盖 ±400σ，
    0 附近间距约 0.002，插值误差约 1e-7）。"""
    u = np.linspace(-math.asinh(400 / 3.0), math.asinh(400 / 3.0), 16001)
    x = 3.0 * np.sinh(u)
    if noise == "t":
        c = math.sqrt((param - 2.0) / param)
        f = np.array([_t_cdf(v / c, param) for v in x])
    else:  # gamma：e = (G − k)/√k
        k = param
        f = np.array([_gammp(k, k + math.sqrt(k) * v) for v in x])
    return x, np.maximum.accumulate(np.clip(f, 0.0, 1.0))


def noise_cdf(process: ProcessSpec) -> Callable[[np.ndarray], np.ndarray]:
    """标准化噪声（均值 0、方差 1）的 CDF，与 process.ProcessState 的约定一致。"""
    if process.noise == "normal":
        return _phi
    if process.noise == "lognormal":
        s = process.lognorm_sigma
        m, sd = math.exp(s * s / 2.0), math.sqrt((math.exp(s * s) - 1.0) * math.exp(s * s))

        def cdf(x):
            arg = m + sd * np.asarray(x, dtype=float)
            out = np.zeros_like(arg)
            pos = arg > 0
            out[pos] = _phi(np.log(arg[pos]) / s)
            return out
        return cdf
    if process.noise in ("t", "gamma"):
        xs, fs = _table(process.noise, float(process.df if process.noise == "t" else process.gamma_shape))
        return lambda x: np.interp(np.asarray(x, dtype=float), xs, fs, left=0.0, right=1.0)
    raise ValueError(f"马尔可夫链方法不支持噪声分布 {process.noise}")


def obs_cdf(process: ProcessSpec, fault_type: str = "none", delta: float = 0.0):
    """故障下单个观测 y 的 CDF G(x) = P(y ≤ x)。只支持持续的均值偏移与尺度故障（从第 1 个观测起）。"""
    F = noise_cdf(process)
    if fault_type == "none" or delta == 0.0:
        return F
    if fault_type == "mean_shift":
        return lambda x: F(np.asarray(x, dtype=float) - delta)
    if fault_type in ("sd_scale", "variance_scale"):
        s = (1.0 + delta) if fault_type == "sd_scale" else math.sqrt(1.0 + delta)
        if not s > 0:
            raise ValueError("尺度故障要求 δ > −1")
        return lambda x: F(np.asarray(x, dtype=float) / s)
    raise ValueError(f"马尔可夫链方法只支持均值偏移和尺度故障，不支持 {fault_type}")


# ====================================================================== 马尔可夫链
def markov_unsupported(process: ProcessSpec, chart: ChartSpec) -> Optional[str]:
    """不能用马尔可夫链（或闭式解）时返回中文原因，可以时返回 None。"""
    if getattr(process, "dim", 1) > 1:
        return "马尔可夫链方法只适用于单变量过程；多元过程请用蒙特卡洛二分或随机逼近"
    if process.model != "iid":
        return "马尔可夫链方法要求观测独立同分布；AR(1) 自相关过程请用蒙特卡洛方法"
    if chart.type not in ("shewhart", "ewma", "cusum"):
        return f"马尔可夫链方法只支持 Shewhart、EWMA、CUSUM，不支持 {chart.label()}"
    if chart.residual:
        return "马尔可夫链方法不支持残差图"
    if chart.type == "ewma" and chart.limits != "steady":
        return "马尔可夫链方法只支持稳态控制限的 EWMA；时变限请用蒙特卡洛方法"
    if chart.type == "cusum" and chart.headstart > 0:
        return "马尔可夫链方法不支持带起点（headstart）的 CUSUM：两侧合成公式要求从 0 出发"
    if process.noise not in ("normal", "t", "gamma", "lognormal"):
        return f"马尔可夫链方法不支持噪声分布 {process.noise}"
    return None


def _check(process: ProcessSpec, chart: ChartSpec) -> None:
    why = markov_unsupported(process, chart)
    if why:
        raise ValueError(why)


def _ewma_arl(G, lam: float, h: float, n: int) -> float:
    n = n if n % 2 == 1 else n + 1          # 奇数个状态，0 落在中间状态的中心（z₀ = 0）
    ucl = h * math.sqrt(lam / (2.0 - lam))
    w = 2.0 * ucl / n
    edges = -ucl + w * np.arange(n + 1)
    c = edges[:-1] + w / 2.0
    gb = G((edges[None, :] - (1.0 - lam) * c[:, None]) / lam)
    q = np.diff(gb, axis=1)
    arl = np.linalg.solve(np.eye(n) - q, np.ones(n))
    return float(arl[n // 2])


def _cusum_one_sided(G, k: float, h: float, n: int) -> float:
    """上侧 CUSUM C_t = max(0, C_{t−1} + y_t − k)，继续区间 [0, h]。状态 0 为 [0, w/2]，
    状态 j 为 ((j−½)w, (j+½)w]，w = 2h/(2n−1)。转移概率只依赖 j − i（Toeplitz），只需 2n 次 CDF。"""
    w = 2.0 * h / (2 * n - 1)
    m = np.arange(-n, n)                    # m = j − i
    v = G((m + 0.5) * w + k)                # v[m + n] = P(y ≤ (m+½)w + k)
    i = np.arange(n)[:, None]
    j = np.arange(n)[None, :]
    up = v[j - i + n]
    lo = np.where(j == 0, 0.0, v[np.maximum(j - i - 1 + n, 0)])
    q = up - lo
    arl = np.linalg.solve(np.eye(n) - q, np.ones(n))
    return float(arl[0])


def arl_markov(chart: ChartSpec, process: ProcessSpec, h: float, delta: float = 0.0,
               fault_type: str = "mean_shift", states: Optional[int] = None) -> float:
    """零状态 ARL：delta = 0 为在控 ARL₀，否则为从第 1 个观测起持续故障下的 ARL₁。

    Shewhart 为闭式解 1/P(|y| > h)；EWMA（稳态限）与两侧 CUSUM 用 Brook–Evans 马尔可夫链，
    states 为状态数（默认 EWMA 201、CUSUM 200）。"""
    _check(process, chart)
    if not h > 0:
        raise ValueError("控制限 h 须为正")
    G = obs_cdf(process, fault_type if delta else "none", float(delta))
    if chart.type == "shewhart":
        p = float(1.0 - G(np.array([h]))[0] + G(np.array([-h]))[0])
        return math.inf if p <= 0 else 1.0 / p
    n = int(states or DEFAULT_STATES[chart.type])
    if not 20 <= n <= 2000:
        raise ValueError("状态数须在 20–2000 之间")
    if chart.type == "ewma":
        return _ewma_arl(G, chart.lam, h, n)
    up = _cusum_one_sided(G, chart.k, h, n)
    dn = _cusum_one_sided(lambda x: 1.0 - G(-np.asarray(x, dtype=float)), chart.k, h, n)  # −y 的分布
    return 1.0 / (1.0 / up + 1.0 / dn)


def _solve_h(f: Callable[[float], float], target: float, h0: float, tol: float = 1e-9) -> Tuple[float, int]:
    """单调递增函数 f(h) = ARL 的求根：先扩大括号区间，再在 log ARL 上用 Illinois 割线法。"""
    g = lambda h: math.log(f(h)) - math.log(target)
    lo, hi = 1e-6, max(h0, 1e-3)
    glo, ghi = g(lo), g(hi)
    it = 2
    while ghi < 0:
        lo, glo = hi, ghi
        hi *= 1.5
        ghi = g(hi)
        it += 1
        if hi > 1e4:
            raise RuntimeError("找不到使 ARL₀ 达到目标的控制限")
    if glo > 0:
        return lo, it
    side = 0
    for _ in range(200):
        x = hi - ghi * (hi - lo) / (ghi - glo)
        if not lo < x < hi:
            x = 0.5 * (lo + hi)
        gx = g(x)
        it += 1
        if abs(gx) < tol or hi - lo < 1e-12:
            return x, it
        if gx > 0:
            hi, ghi = x, gx
            if side == 1:
                glo /= 2.0
            side = 1
        else:
            lo, glo = x, gx
            if side == -1:
                ghi /= 2.0
            side = -1
    return 0.5 * (lo + hi), it


def calibrate_markov(process: ProcessSpec, chart: ChartSpec, target: float, tolerance: float = 1.0,
                     states: Optional[int] = None) -> Dict[str, Any]:
    _check(process, chart)
    h, it = _solve_h(lambda hh: arl_markov(chart, process, hh, 0.0, states=states), target,
                     chart.initial_h_hi(process))
    arl0 = arl_markov(chart, process, h, 0.0, states=states)
    if chart.type == "shewhart":
        note = "Shewhart 图用闭式解 ARL₀ = 1/P(|y| > h)，没有抽样误差。"
        n_states = None
    else:
        n_states = int(states or DEFAULT_STATES[chart.type])
        note = (f"Brook–Evans 马尔可夫链近似（{n_states} 个状态），没有蒙特卡洛误差，只有离散化误差（通常 < 0.5%）。"
                + ("两侧 CUSUM 按 1/ARL = 1/ARL⁺ + 1/ARL⁻ 合成（Lucas & Crosier 近似）。" if chart.type == "cusum" else ""))
    return {"method": "markov_chain", "h": h, "arl0": arl0, "arl0_se": 0.0, "n_runs": 0,
            "within_tolerance": abs(arl0 - target) <= tolerance, "consistent": abs(arl0 - target) <= tolerance,
            "passed": abs(arl0 - target) <= tolerance, "pass_band": tolerance,
            "iterations": it, "target": target, "tolerance": tolerance, "states": n_states,
            "budget_reached": False, "note": note}


# ====================================================================== 蒙特卡洛
def _derive(seed: int, *path: int) -> int:
    return int(make_rng(seed, *path).integers(2**31 - 1))


def _validate(process, chart, h, n, horizon, seed, ci, rnd) -> Dict[str, Any]:
    rl = simulate_run_lengths(process, chart, h, n, horizon, make_rng(seed, ci, CAL_PURPOSE["validate"], rnd))
    s = summarize(rl)
    return {"arl0": s["restricted_mean"], "se": s["mcse"], "sdrl": s["sd"], "censored": s["censored"], "n": n}


def _combined(se_val: Optional[float], se_cal: Optional[float]) -> Optional[float]:
    if se_val is None:
        return None
    return math.hypot(se_val, se_cal or 0.0)


def _consistent(est: float, target: float, tolerance: float, se_val: Optional[float],
                se_cal: Optional[float]) -> bool:
    """与目标在统计上一致：|估计 − 目标| ≤ 容差 + 2·合成标准误（验证误差与校准误差都算进去）。"""
    se = _combined(se_val, se_cal)
    return se is not None and abs(est - target) <= tolerance + 2.0 * se


def _tolerance_note(target, tolerance, se, sdrl, used, max_runs, within, budget_reached=False) -> str:
    need = int(math.ceil((1.96 * (sdrl or target) / tolerance) ** 2)) if tolerance > 0 else None
    parts = []
    if within:
        parts.append(f"独立验证 ARL₀ 与目标相差不超过容差 ±{tolerance:g}。")
    else:
        parts.append(f"独立验证 ARL₀ 与目标相差超过容差 ±{tolerance:g}。")
    if se is not None:
        parts.append(f"验证的蒙特卡洛标准误 SE = {se:.2f}，95% 置信区间约 ±{1.96 * se:.1f}。")
    if need and se is not None and 1.96 * se > tolerance:
        parts.append(f"要让 95% 置信区间也落在 ±{tolerance:g} 内，约需 {need:,} 次运行"
                     f"（SE ≈ SDRL/√n），所以“落在容差内”主要反映点估计，请结合 SE 判断。")
    if budget_reached:
        parts.append(f"已用完运行预算（{used:,}/{max_runs:,} 次），停止加倍。")
    return "".join(parts)


def pass_band(target: float, tolerance: float, se: Optional[float]) -> float:
    """在控核对的通过带：|ARL₀ − 目标| ≤ max(容差, 2·SE)。

    容差是研究者想要的精度，2·SE 是这次蒙特卡洛验证本身能分辨的精度；容差小于 2·SE 时，
    单凭点估计判"超出容差"只是在看随机误差，所以通过带取两者中较大者（SE 为验证与校准的合成标准误）。"""
    return max(float(tolerance), 2.0 * float(se or 0.0))


def _final_check(process, chart, h, n, horizon, seed, ci) -> Dict[str, Any]:
    """最终独立验证：用专门的随机流（与二分校准的各轮、以及停止判断都不重叠），不参与任何停止决定。"""
    rl = simulate_run_lengths(process, chart, h, n, horizon, make_rng(seed, ci, CAL_PURPOSE["final_check"]))
    s = summarize(rl)
    return {"arl0": s["restricted_mean"], "se": s["mcse"], "sdrl": s["sd"], "censored": s["censored"], "n": n,
            "stream": f"seed={seed}, chart={ci}, purpose={CAL_PURPOSE['final_check']}（最终独立验证专用）"}


def calibrate_mc_bisect(process: ProcessSpec, chart: ChartSpec, target: float, tolerance: float = 1.0,
                        n_runs: int = 2000, max_runs: int = 40000, seed: int = 1, chart_index: int = 0,
                        horizon: Optional[int] = None) -> Dict[str, Any]:
    """蒙特卡洛二分校准 + 最终独立验证。

    停止规则只看校准本身的精度：校准 ARL₀ 的 2 倍标准误不超过容差就停，否则重复次数加倍，直到用完预算。
    旧做法用"验证值是否碰巧落在容差内"决定是否停止，再把同一个验证值当作独立验证报告，存在选择偏倚
    （停在"运气好"的那一轮）。现在停止之后另用一条全新随机流做验证（_final_check），它不参与停止判断，
    报告的 arl0 / arl0_se 都来自这次验证。预算 max_runs 包括各轮校准与最终验证。"""
    horizon = horizon or default_horizon(target)
    n0 = max(100, min(int(n_runs), int(max_runs) // 2))
    n_val = n0
    n, used, rnd, history = n0, 0, 0, []
    while True:
        rnd += 1
        cal = calibrate_h(process, chart, target, n, horizon, _derive(seed, chart_index, CAL_PURPOSE["bisect"], rnd),
                          chart_index)
        used += n
        jobctl.report(min(0.9, used / float(max_runs)), f"校准第 {rnd} 轮（{n:,} 次运行）")
        history.append({"round": rnd, "n": n, "h": cal["h"], "calibration_arl0": cal["calibration_arl0"],
                        "calibration_se": cal.get("calibration_mcse")})
        precise = 2.0 * (cal.get("calibration_mcse") or math.inf) <= tolerance
        n_next = 2 * n
        if precise or used + n_next + n_val > int(max_runs):
            break
        n = n_next
    val = _final_check(process, chart, cal["h"], n_val, horizon, seed, chart_index)
    used += n_val
    se = val["se"]
    se_comb = _combined(se, cal.get("calibration_mcse"))
    within = abs(val["arl0"] - target) <= tolerance
    band = pass_band(target, tolerance, se_comb)
    passed = abs(val["arl0"] - target) <= band
    return {"method": "mc_bisect", "h": cal["h"], "arl0": val["arl0"], "arl0_se": se, "sdrl": val["sdrl"],
            "n_runs": used, "within_tolerance": within, "passed": passed, "pass_band": band,
            "consistent": _consistent(val["arl0"], target, tolerance, se, cal.get("calibration_mcse")),
            "arl0_se_combined": se_comb,
            "iterations": rnd, "target": target, "tolerance": tolerance, "censored": val["censored"],
            "calibration_arl0": cal["calibration_arl0"], "calibration_se": cal.get("calibration_mcse"),
            "n_last": n, "budget_reached": not precise,
            "verification": {"arl0": val["arl0"], "se": se, "n": n_val, "independent": True, "stream": val["stream"],
                             "label": "最终独立验证（全新随机流，不参与停止判断）"},
            "history": history, "horizon": horizon,
            "note": f"蒙特卡洛二分（共同随机数）共 {rnd} 轮，最后一轮校准 {n:,} 次运行；停止后另用全新随机流做 {n_val:,} 次独立验证"
                    f"（不参与停止判断，避免“停在碰巧达标的一轮”造成的偏倚）。"
                    + _tolerance_note(target, tolerance, se, val["sdrl"], used, max_runs, within, not precise)}


def _records_pilot(process, chart, target, n, horizon, rng_seed, chart_index) -> Tuple[float, float]:
    """先导：用运行最大值记录做一次二分，返回初值 h₀ 与斜率 d log ARL / d log h（同一批路径）。"""
    h_hi = chart.initial_h_hi(process)
    for _ in range(12):
        rec = simulate_records(process, chart, n, horizon, make_rng(rng_seed, chart_index, PURPOSE["calibration"]),
                               h_hi * 1.1)
        if rec.arl(h_hi) >= target:
            break
        h_hi *= 1.3
    else:
        raise RuntimeError("在搜索范围内达不到目标 ARL0：请增大 horizon 或检查参数")
    lo, hi = 0.0, h_hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if rec.arl(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-7:
            break
    h0 = hi
    a, b = h0 * math.exp(-0.05), min(h0 * math.exp(0.05), rec.h_stop)
    la, lb = rec.arl(a), rec.arl(b)
    slope = (math.log(lb) - math.log(la)) / (math.log(b) - math.log(a)) if la > 0 and lb > la and b > a else 5.0
    return h0, float(min(max(slope, 0.5), 50.0))


def calibrate_robbins_monro(process: ProcessSpec, chart: ChartSpec, target: float, tolerance: float = 1.0,
                            n_runs: int = 2000, max_runs: int = 40000, seed: int = 1, chart_index: int = 0,
                            horizon: Optional[int] = None) -> Dict[str, Any]:
    """Robbins–Monro：θ = log h，θ_{k+1} = θ_k + (target − ARL̂_k)/target / (G·k^0.6)，
    G 为先导估计的 d log ARL / d log h（使步长近似牛顿步）；单步 |Δθ| ≤ 0.05。
    取后半段 θ 的平均（Polyak–Ruppert），最后用 n_runs 次独立运行验证。"""
    horizon = horizon or default_horizon(target)
    n_runs = max(100, int(n_runs))
    n_pilot = max(100, n_runs // 2)
    n_val = n_runs
    m = max(50, n_runs // 5)
    k_steps = int(min(200, max(8, (int(max_runs) - n_pilot - n_val) // m)))
    h0, slope = _records_pilot(process, chart, target, n_pilot, horizon,
                               _derive(seed, chart_index, CAL_PURPOSE["rm_pilot"]), chart_index)
    theta = math.log(h0)
    thetas = []
    for k in range(1, k_steps + 1):
        jobctl.report(0.1 + 0.8 * k / k_steps, f"随机逼近第 {k}/{k_steps} 步")
        rl = simulate_run_lengths(process, chart, math.exp(theta), m, horizon,
                                  make_rng(seed, chart_index, CAL_PURPOSE["rm_step"], k))
        arl_hat = float(rl.run_length.mean())
        step = (target - arl_hat) / target / (slope * k ** 0.6)
        theta += max(-0.05, min(0.05, step))
        thetas.append(theta)
    h = math.exp(float(np.mean(thetas[len(thetas) // 2:])))
    val = _validate(process, chart, h, n_val, horizon, seed, chart_index, 0)
    used = n_pilot + k_steps * m + n_val
    within = abs(val["arl0"] - target) <= tolerance
    se = val["se"]
    # 校准本身的抽样误差：Polyak 平均相当于后半段约 k·m/2 次运行的信息
    se_cal = (val["sdrl"] or target) / math.sqrt(max(1, k_steps * m // 2))
    note = (f"随机逼近 {k_steps} 步（每步 {m} 次运行，先导斜率 d log ARL/d log h ≈ {slope:.2f}），"
            f"取后半段迭代的 Polyak 平均。" + _tolerance_note(target, tolerance, se, val["sdrl"], used, max(used, int(max_runs)), within))
    band = pass_band(target, tolerance, _combined(se, se_cal))
    return {"method": "robbins_monro", "h": h, "arl0": val["arl0"], "arl0_se": se, "sdrl": val["sdrl"],
            "n_runs": used, "within_tolerance": within, "passed": abs(val["arl0"] - target) <= band, "pass_band": band,
            "verification": {"arl0": val["arl0"], "se": se, "n": n_val, "independent": True,
                             "stream": f"seed={seed}, chart={chart_index}, purpose={CAL_PURPOSE['validate']}",
                             "label": "最终独立验证（全新随机流，迭代结束后才运行）"},
            "consistent": _consistent(val["arl0"], target, tolerance, se, se_cal),
            "arl0_se_combined": _combined(se, se_cal),
            "iterations": k_steps, "target": target, "tolerance": tolerance, "censored": val["censored"],
            "h_pilot": h0, "slope": slope, "batch": m, "budget_reached": False, "horizon": horizon, "note": note}


def calibrate(process: ProcessSpec, chart: ChartSpec, target: Optional[float] = None, tolerance: float = 1.0,
              method: str = "mc_bisect", seed: int = 1, chart_index: int = 0, n_runs: int = 2000,
              max_runs: int = 40000, horizon: Optional[int] = None, states: Optional[int] = None) -> Dict[str, Any]:
    """统一入口。返回 {method, h, arl0, arl0_se, n_runs, within_tolerance, iterations, note, ...}。
    target 缺省时单变量 370、多元 200。

    同一组设置（过程、控制图、目标、容差、方法、种子、序号、重复次数、预算、截断长度、状态数）的结果是确定的，
    算过一次后从内存缓存（calcache）取，结果里多一个 cached: True，其余字段不变。"""
    target = float(target if target is not None else default_target(process))
    if not target > 1:
        raise ValueError("目标 ARL₀ 须大于 1")
    if not tolerance > 0:
        raise ValueError("容差须为正")
    from . import calcache
    key = _cal_key(process, chart, target, tolerance, method, seed, chart_index, n_runs, max_runs, horizon, states)
    hit = calcache.get(key)
    if hit is not None:
        return hit
    res = _calibrate(process, chart, target, tolerance, method, seed, chart_index, n_runs, max_runs, horizon, states)
    calcache.put(key, res)
    return res


def _cal_key(process, chart, target, tolerance, method, seed, chart_index, n_runs, max_runs, horizon, states):
    from . import calcache
    return calcache.make_key("calibrate", process, chart, target=float(target), tolerance=float(tolerance),
                             method=str(method), seed=int(seed), chart_index=int(chart_index), n_runs=int(n_runs),
                             max_runs=int(max_runs), horizon=None if horizon is None else int(horizon),
                             states=None if states is None else int(states))


def calibration_lookup(process: ProcessSpec, chart: ChartSpec, target: float, tolerance: float = 1.0,
                       method: str = "mc_bisect", seed: int = 1, chart_index: int = 0, n_runs: int = 2000,
                       max_runs: int = 40000, horizon: Optional[int] = None,
                       states: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """缓存里有这组设置（参数与 calibrate 相同，target 须已给定）的校准结果时返回它（带 cached: True），否则 None。"""
    from . import calcache
    return calcache.get(_cal_key(process, chart, float(target), tolerance, method, seed, chart_index, n_runs,
                                 max_runs, horizon, states))


def calibration_store(process: ProcessSpec, chart: ChartSpec, target: float, tolerance: float, method: str,
                      seed: int, chart_index: int, n_runs: int, max_runs: int, horizon: Optional[int],
                      states: Optional[int], result: Dict[str, Any]) -> None:
    """把别处（例如子进程）算好的校准结果放进本进程的缓存。"""
    from . import calcache
    calcache.put(_cal_key(process, chart, float(target), tolerance, method, seed, chart_index, n_runs, max_runs,
                          horizon, states), result)


def _calibrate(process, chart, target, tolerance, method, seed, chart_index, n_runs, max_runs, horizon,
               states) -> Dict[str, Any]:
    if method == "markov_chain":
        return calibrate_markov(process, chart, target, tolerance, states)
    from .reach import check_reachable
    check_reachable(process, chart, target)   # 有已知上限的规则：目标超过上限时立即说明原因
    if method == "mc_bisect":
        return calibrate_mc_bisect(process, chart, target, tolerance, n_runs, max_runs, seed, chart_index, horizon)
    if method == "robbins_monro":
        return calibrate_robbins_monro(process, chart, target, tolerance, n_runs, max_runs, seed, chart_index, horizon)
    raise ValueError(f"校准方法须为 {'、'.join(METHODS)} 之一")
