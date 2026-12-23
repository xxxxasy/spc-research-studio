"""多张控制图并行计算（偏移扫描、ARL 评价）。

各控制图的随机流都由 make_rng(seed, 控制图序号, 用途) 派生，互不依赖，所以放到不同进程里算，结果与逐个算完全相同
（测试 test_jobs.py 逐字节核对）。

- 进程池用 spawn 方式启动（macOS、Windows 的缺省方式，Linux 上也用它，避免在多线程的网页服务里 fork）；
  工作函数都是本模块的顶层函数，可以被子进程按名字找到。打包版（PyInstaller）的入口已调用 multiprocessing.freeze_support()。
- 只有控制图不止一张、估计的计算量够大时才开进程池（开进程本身要 0.5–2 秒）；否则在本线程里逐个算。
- 外部插件和“方法设计”里运行时登记的自定义统计量在子进程里不存在：只要有一张这样的图，整批逐个算。
- 进程池开不起来或中途崩溃（BrokenProcessPool 等）时自动改为逐个算，结果相同。
- 取消：后台任务被取消时，通知所有子进程（共享的取消标志，子进程每 64 步检查一次），还没开始的图直接撤销，
  正在算的图在下一次检查时停下；最多等 CANCEL_GRACE_S 秒，还没停下的子进程（例如还在启动、或卡在不检查取消的计算里）
  直接终止，然后抛出 JobCancelled。所以取消总能在几秒内生效。
- 进度：各子进程把本图进度写进共享数组（校准的每一轮、每条偏移的模拟都会推进），父进程每 0.3 秒汇总一次。
- 环境变量 SPC_LAB_WORKERS 限制进程数（缺省 min(4, CPU 核数)；设为 1 即不并行）；
  SPC_LAB_PARALLEL_MIN_OBS 为开进程池的最小计算量（模拟观测数，缺省 4e7，约几秒的计算）。
"""
from __future__ import annotations

import concurrent.futures as cf
import contextlib
import math
import multiprocessing as mp
import os
import pickle
import sys
import threading
from concurrent.futures.process import BrokenProcessPool
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np

from ..engine import calcache, jobctl
from ..engine.calibrate import arl_markov, calibrate
from ..engine.metrics import summarize
from ..engine.simulate import make_rng, simulate_run_lengths
from ..engine.steady import cyclic_delays

SWEEP_PURPOSE = 31          # 与 sweep.py 相同（失控扫描的随机流）
SWEEP_IC_PURPOSE = 32       # δ = 0 在控复核
SWEEP_STEADY_PURPOSE = 33   # 循环稳态
_FALLBACK_ERRORS = (BrokenProcessPool, OSError, pickle.PicklingError, ImportError, EOFError)
LAST_MODE: Dict[str, Any] = {"mode": "serial", "workers": 1, "note": ""}   # 最近一次的运行方式（测试和界面说明用）
CANCEL_GRACE_S = 1.0        # 取消后等子进程自己停下的时间（秒），过了就终止


def max_workers() -> int:
    try:
        env = int(os.environ.get("SPC_LAB_WORKERS", "0"))
    except ValueError:
        env = 0
    default = min(4, os.cpu_count() or 1)
    return max(1, env) if env > 0 else default


def min_parallel_obs() -> float:
    try:
        return float(os.environ.get("SPC_LAB_PARALLEL_MIN_OBS", "4e7"))
    except ValueError:
        return 4e7


def chart_cost(chart: Any) -> float:
    """每个观测的相对计算量（粗估）：Shewhart/EWMA/CUSUM 为 1，控制图库方法更慢，机器学习和神经网络最慢。"""
    if getattr(chart, "type", "") != "library":
        return 1.0
    try:
        fam = chart.library_chart().family
    except Exception:
        return 5.0
    return {"ml": 50.0, "nn": 50.0}.get(fam, 5.0)


def worth_parallel(charts: Sequence[Any], est_obs: float) -> bool:
    """控制图不止一张、都是内置方法、计算量够大时才值得开进程池。"""
    if len(charts) < 2 or max_workers() < 2:
        return False
    from .local_plugins import is_plugin_chart   # 本机插件的图：子进程启动时会重新读插件文件夹
    if not all(calcache.builtin_chart(c) or is_plugin_chart(c) for c in charts):
        return False
    return est_obs * max(chart_cost(c) for c in charts) >= min_parallel_obs()


# ====================================================================== 子进程
_CHILD: Dict[str, Any] = {}


def _init_child(ev, arr) -> None:
    _CHILD["ev"], _CHILD["arr"] = ev, arr
    try:
        from .local_plugins import load_once
        load_once()   # 本机插件里的控制图在子进程里也要登记（spawn 启动的子进程是全新的）
    except Exception:
        pass


class _ChildToken:
    """子进程里的“当前任务”：取消标志与父进程共享，进度写进共享数组里本图的那一格。"""

    def __init__(self, slot: int) -> None:
        self.slot = slot

    @property
    def cancelled(self) -> bool:
        return _CHILD["ev"].is_set()

    def set_progress(self, frac: float, msg: Optional[str] = None) -> None:
        arr = _CHILD["arr"]
        with arr.get_lock():
            if frac > arr[self.slot]:
                arr[self.slot] = min(1.0, float(frac))


def _child_call(fn: Callable[[Any], Any], slot: int, task: Any) -> Any:
    with jobctl.use(_ChildToken(slot)):
        return fn(task)


# ====================================================================== 调度
def _detail(labels, fracs, describe) -> Dict[str, Any]:
    return {"charts": [{"name": labels[i], "frac": round(float(f), 4), "text": describe(i, float(f)) if describe else ""}
                       for i, f in enumerate(fracs)]}


class _SerialToken:
    """逐个计算时第 i 张图的“当前任务”：记下本图进度，并按 (i + frac)/n 换算后报告给外层任务。"""

    def __init__(self, outer, a, b, i, n, fracs, labels, describe):
        self.outer, self.a, self.b, self.i, self.n = outer, a, b, i, n
        self.fracs, self.labels, self.describe = fracs, labels, describe

    @property
    def cancelled(self) -> bool:
        return bool(self.outer.cancelled)

    def set_progress(self, frac: float, msg: Optional[str] = None) -> None:
        f = min(1.0, max(0.0, float(frac)))
        if f > self.fracs[self.i]:
            self.fracs[self.i] = f
        self.outer.set_progress(self.a + (self.b - self.a) * (self.i + f) / self.n, msg)
        if hasattr(self.outer, "detail") and self.labels:
            self.outer.detail = _detail(self.labels, self.fracs, self.describe)


def run_charts(fn: Callable[[Any], Any], tasks: List[Any], parallel: bool, labels: Optional[List[str]] = None,
               describe: Optional[Callable[[int, float], str]] = None) -> List[Any]:
    """对每个任务调用 fn（顶层函数），按任务顺序返回结果。parallel=False 或不能并行时逐个算。
    进度按图平均分配（每张图占 1/n），报告到调用处的当前进度区间。"""
    n = len(tasks)
    workers = min(max_workers(), n)
    if parallel and workers >= 2 and not jobctl.cancelled():
        try:
            out = _run_pool(fn, tasks, workers, labels, describe)
            LAST_MODE.update(mode="parallel", workers=workers, note="")
            return out
        except _FALLBACK_ERRORS as e:   # 进程池开不起来或崩溃：改为逐个算（结果相同）
            LAST_MODE.update(note=f"并行计算不可用（{type(e).__name__}），已改为逐个计算")
            print(f"[spc-lab] 并行计算不可用（{type(e).__name__}: {e}），改为逐个计算", file=sys.stderr)
    else:
        LAST_MODE.update(note="")
    LAST_MODE.update(mode="serial", workers=1)
    out = []
    cur = jobctl._CUR.get()
    fracs = [0.0] * n
    for i, t in enumerate(tasks):
        jobctl.check()
        if cur is None:
            out.append(fn(t))
            continue
        tok, a, b = cur
        with jobctl.use(_SerialToken(tok, a, b, i, n, fracs, labels, describe)):
            out.append(fn(t))
        fracs[i] = 1.0
    return out


_BLAS_VARS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")
_ENV_LOCK = threading.Lock()


@contextlib.contextmanager
def _child_blas_threads(n: int):
    """子进程启动时继承环境变量：限制每个子进程的线性代数线程数，免得几个进程各开满 CPU 核数的线程互相争抢
    （用户自己设置过的不动）。只在启动子进程的这一小段时间里改，结束后恢复。"""
    with _ENV_LOCK:
        saved = {k: os.environ.get(k) for k in _BLAS_VARS}
        from ..blas_env import DEFAULTED   # 控制台启动时设的缺省值（不是用户设的）：子进程按进程数另算
        for k in _BLAS_VARS:
            if saved[k] is None or k in DEFAULTED:
                os.environ[k] = str(n)
        try:
            yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def _run_pool(fn, tasks, workers, labels=None, describe=None) -> List[Any]:
    ctx = mp.get_context("spawn")
    n = len(tasks)
    ev = ctx.Event()
    arr = ctx.Array("d", n)
    ex = cf.ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_init_child, initargs=(ev, arr))
    futs: List[cf.Future] = []
    try:
        with _child_blas_threads(max(1, (os.cpu_count() or 1) // workers)):
            futs = [ex.submit(_child_call, fn, i, t) for i, t in enumerate(tasks)]   # 子进程在这里启动
        jobctl.report(0.0, f"正在启动 {workers} 个计算进程……")
        while True:
            done, pending = cf.wait(futs, timeout=0.3)
            with arr.get_lock():
                fr = [min(1.0, arr[i]) if not futs[i].done() else 1.0 for i in range(n)]
            prog = sum(fr) / n
            jobctl.report(prog, f"并行计算 {n} 张控制图（{workers} 个进程）：已完成 {len(done)} 张，总进度 {prog * 100:.0f}%")
            if labels:
                jobctl.set_detail(_detail(labels, fr, describe))
            if jobctl.cancelled():
                ev.set()                    # 正在算的图在下一次检查时停下
                for f in pending:
                    f.cancel()              # 还没开始的图直接撤销
                raise jobctl.JobCancelled()
            if not pending:
                break
        return [f.result() for f in futs]
    finally:
        if any(not f.done() for f in futs):
            ev.set()
            _stop_pool(ex, futs, CANCEL_GRACE_S)
        else:
            ex.shutdown(wait=True, cancel_futures=True)


def _stop_pool(ex: cf.ProcessPoolExecutor, futs: List[cf.Future], grace: float) -> None:
    """取消或出错时关掉进程池：先撤销没开始的图，给正在算的图 grace 秒自己停下，还在跑的子进程直接终止。
    不等子进程把手上的图算完（以前 shutdown(wait=True) 会一直等，取消后几十秒还在算）。"""
    procs = list((getattr(ex, "_processes", None) or {}).values())
    ex.shutdown(wait=False, cancel_futures=True)
    cf.wait([f for f in futs if not f.done()], timeout=max(0.0, grace))
    for p in procs:
        with contextlib.suppress(Exception):
            if p.is_alive():
                p.terminate()
    for p in procs:
        with contextlib.suppress(Exception):
            p.join(timeout=2.0)
            if p.is_alive():
                p.kill()
                p.join(timeout=1.0)


# ====================================================================== 偏移扫描：一张图
def _r(v, nd=6):
    if v is None:
        return None
    v = float(v)
    return float(f"{v:.{nd}g}") if math.isfinite(v) else None


def sweep_chart(task: Dict[str, Any]) -> Dict[str, Any]:
    """一张控制图的“校准 + 各偏移的成对模拟”。校准失败时返回 {ok: False, error, info}（不终止整批）。
    task["cal"] 为父进程缓存里取到的校准结果时不再重新校准。"""
    process, chart, ci = task["process"], task["chart"], task["ci"]
    faults, seed, n_oc, horizon = task["faults"], task["seed"], task["n_oc"], task["horizon"]
    tau, steady, ftype, states = task["tau"], task["steady"], task["ftype"], task["states"]
    jobctl.report(0.0, f"校准 {chart.label()}")
    cal = task.get("cal")
    if cal is None:
        try:
            with jobctl.scope(0.0, 0.5):
                cal = calibrate(process, chart, task["target"], task["tolerance"], task["method"], seed, ci,
                                task["n_runs"], task["max_runs"], horizon, states)
        except (ValueError, RuntimeError) as e:
            return {"ok": False, "error": f"{chart.label()} 校准失败：{e}", "info": getattr(e, "info", None)}
    h = cal["h"]
    rows, rr = [], []
    nf = len(faults)
    for fi, fault in enumerate(faults):
        jobctl.report(0.5 + 0.5 * fi / nf, f"{chart.label()}：偏移 δ = {fault.delta:g}")
        rng = make_rng(seed, SWEEP_IC_PURPOSE) if fault.delta == 0 else make_rng(seed, SWEEP_PURPOSE, fi)
        r = simulate_run_lengths(process, chart, h, n_oc, horizon, rng, fault, paired=True,
                                 progress=lambda f, fi=fi: jobctl.report(0.5 + 0.5 * (fi + f) / nf))
        rr.append(r)
        s = summarize(r)
        row = {"delta": fault.delta, "arl": _r(s["restricted_mean"]), "se": _r(s["mcse"]), "sdrl": _r(s["sd"]),
               "mrl": _r(s["median"]), "n": n_oc, "censored": _r(s["censored"])}
        if tau > 1:
            row.update({"ced": _r(s.get("restricted_ced")), "ced_se": _r(s.get("ced_mcse")),
                        "ced_median": _r(s.get("ced_median")),     # 与 CED 同口径的延迟中位数（mrl 从第 1 点算）
                        "p_false_before_tau": _r(s.get("p_alarm_before_tau"))})
            if steady == "cyclic" and fault.delta != 0:
                try:
                    cy = cyclic_delays(process, chart, h, n_oc, horizon, make_rng(seed, SWEEP_STEADY_PURPOSE, fi), fault)
                    row.update({"steady_ced": _r(cy["steady_ced"]), "steady_ced_se": _r(cy["steady_ced_se"]),
                                "false_alarms_before_tau": _r(cy["false_alarms_before_tau"])})
                except ValueError as e:
                    row["steady_error"] = str(e)
        if task["markov_ok"]:
            try:
                row["arl_markov"] = _r(arl_markov(chart, process, h, fault.delta, ftype, states))
            except (ValueError, RuntimeError, np.linalg.LinAlgError):
                row["arl_markov"] = None
        rows.append(row)
    jobctl.report(1.0)
    return {"ok": True, "cal": cal, "rows": rows, "raws": rr}


# ====================================================================== ARL 评价：一张图
def arl_chart(task: Dict[str, Any]) -> Dict[str, Any]:
    """实验引擎里一张控制图的“校准 → 独立在控验证 → 各故障失控评价”（experiment._one_chart，序号 ci 不变）。"""
    from ..engine import experiment as ex
    cfg, process, chart, ci = task["cfg"], task["process"], task["chart"], task["ci"]
    cal = cfg["calibration"]
    faults = ex.expand_faults(cfg)
    seed = int(cfg["seed"])
    target = float(cal.get("target_arl0") or 0)
    try:
        res = ex._one_chart(cfg, process, chart, ci, faults, cal, seed, target, False, [], lambda msg: None)
    except (RuntimeError, ValueError, FloatingPointError, np.linalg.LinAlgError) as e:
        return {"ok": False, "name": chart.label(), "error": str(e), "info": getattr(e, "info", None), "exc": e}
    return {"ok": True, "result": res}
