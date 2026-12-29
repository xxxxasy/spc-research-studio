"""后台任务：把耗时的计算（偏移扫描、ARL 评价等）放到后台线程里算，网页轮询进度，可以取消。

    POST /api/jobs/start   {"kind": "sweep" | "arl" | "arl_estimated" | "phase1_size" | "path" | "optimize" | "compare" | "nonnormal" | "ml_monitor",
                            "payload": {...原接口的请求体...}}
                           → {"job_id": "...", "state": "queued"}；当前环境不能开后台线程（浏览器里的在线演示）时
                             返回 {"sync": true}，网页改用原来的同步接口
    POST /api/jobs/status  {"job_id"} → {state, progress (0–1), message, seconds, result（完成时）, error, code（出错时）}
                           state：queued 排队 / running 运行中 / done 完成 / error 出错 / cancelled 已取消
    POST /api/jobs/cancel  {"job_id"} → 同 status；排队中的任务直接撤销，运行中的任务在下一次检查时停下
    POST /api/jobs/list    {} → 当前账号的任务（不含结果）

原来的同步接口（/api/sweep、/api/arl 等）不变。
- 任务属于启动它的账号（多用户模式下按登录账号区分，别的账号查不到、取消不了），在启动时的账号上下文里运行
  （数据目录、数据密钥都与同步接口一样）。
- 后台线程数有上限（SPC_LAB_JOB_THREADS，缺省 2），多出来的排队；每个账号同时排队或运行的任务最多 MAX_ACTIVE 个。
- 结束的任务保留 30 分钟（最多 50 个），过期或超出时先删最早的。
- 运行中的任务超过 SPC_LAB_JOB_ABANDON_S 秒（缺省 1800，即 30 分钟）没人查询进度就自动取消，免得网页关掉后白白占着 CPU。
  网页藏到后台时浏览器会把计时器放慢到每分钟一次左右，所以时限放得很宽；时间用单调时钟（time.monotonic）算，
  电脑睡眠的那段时间不计入，醒来后接着查进度，任务照常继续。用户点“取消”或关掉页面时立刻取消，不受这个时限影响。
- 出错时的 code 与同步接口的状态码一致：400 输入有误、401 需要登录、422 目标不可达等、500 程序错误。
"""
from __future__ import annotations

import contextvars
import json
import os
import secrets
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from ..engine import jobctl
from . import resources

KEEP_SECONDS = 30 * 60
KEEP_MAX = 50
MAX_ACTIVE = 4
ABANDON_S = 30 * 60      # 多久没人查询进度算“网页已经不在了”（可用 SPC_LAB_JOB_ABANDON_S 改）


def abandon_seconds() -> float:
    return max(5.0, _env_num("SPC_LAB_JOB_ABANDON_S", ABANDON_S))


def _env_num(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _kind_fn(kind: str) -> Optional[Callable[[Dict[str, Any]], Dict[str, Any]]]:
    """可以放到后台的接口（与同步接口是同一个函数）。"""
    if kind == "sweep":
        from .sweep import sweep_api
        return sweep_api
    if kind == "arl":
        from .api import arl_study
        return arl_study
    if kind == "path":
        from .api import path_demo
        return path_demo
    if kind == "arl_estimated":
        from .phase1_api import arl_estimated
        return arl_estimated
    if kind == "phase1_size":
        from .phase1_api import phase1_size
        return phase1_size
    if kind == "optimize":
        from .analysis import optimize
        return optimize
    if kind == "compare":
        from .compare import compare_api
        return compare_api
    if kind == "nonnormal":
        from .quality_api import nonnormal
        return nonnormal
    if kind == "ml_monitor":
        from .ml_api import ml_monitor
        return ml_monitor
    if kind == "nn_train":
        from .nnarch_api import train_api
        return train_api
    return EXTRA_KINDS.get(kind)


EXTRA_KINDS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {}   # 其他模块可以登记更多种类


class _Token(jobctl.Token):
    """任务的取消标志：除了用户点“取消”，运行中太久没人查询进度也算取消（网页关了）。"""

    def __init__(self) -> None:
        super().__init__()
        self.last_seen = time.monotonic()   # 单调时钟：电脑睡眠时不走，醒来不会被当成“很久没人查”
        self.abandoned = False

    def seen(self) -> None:
        self.last_seen = time.monotonic()

    @property
    def cancelled(self) -> bool:
        if self._ev.is_set():
            return True
        if time.monotonic() - self.last_seen > abandon_seconds():
            self.abandoned = True
            self._ev.set()
            return True
        return False


class Job:
    def __init__(self, kind: str, payload: Dict[str, Any], owner: str) -> None:
        self.id = secrets.token_urlsafe(12)
        self.kind, self.payload, self.owner = kind, payload, owner
        self.token = _Token()
        self.state = "queued"
        self.result: Optional[Dict[str, Any]] = None
        self.error: Optional[str] = None
        self.code: Optional[int] = None
        self.field: Optional[str] = None      # 出错的输入字段名（与同步接口的 400 一样，网页据此把报错贴到对应的框旁）
        self.created = time.time()
        self.started: Optional[float] = None
        self.finished: Optional[float] = None
        self.future: Optional[Future] = None

    def view(self, with_result: bool = True) -> Dict[str, Any]:
        now = time.time()
        out: Dict[str, Any] = {"job_id": self.id, "kind": self.kind, "state": self.state,
                               "progress": round(1.0 if self.state == "done" else self.token.progress, 4),
                               "message": self.token.message,
                               "detail": None if self.state == "done" else getattr(self.token, "detail", None),
                               "seconds": round(((self.finished or now) - self.started) if self.started else 0.0, 2)}
        if self.state == "running" and self.token._ev.is_set():
            out["cancelling"] = True
            out["message"] = "正在取消……"
        if self.state == "error":
            out.update({"error": self.error, "code": self.code})
            if self.field:
                out["field"] = self.field
        if self.state == "cancelled":
            out["message"] = (f"已取消：网页超过 {round(abandon_seconds() / 60)} 分钟没有查询进度，服务器认为页面已经关掉"
                              if self.token.abandoned else "已取消")
        if with_result and self.state == "done":
            out["result"] = self.result
        return out


_JOBS: Dict[str, Job] = {}
_LOCK = threading.Lock()
_POOL: Optional[ThreadPoolExecutor] = None


def _pool() -> ThreadPoolExecutor:
    global _POOL
    with _LOCK:
        if _POOL is None:
            n = int(max(1, _env_num("SPC_LAB_JOB_THREADS", 2)))
            _POOL = ThreadPoolExecutor(max_workers=n, thread_name_prefix="spc-job")
        return _POOL


def _evict() -> None:
    now = time.time()
    with _LOCK:
        ended = sorted((j for j in _JOBS.values() if j.finished is not None), key=lambda j: j.finished)
        for j in ended:
            if now - j.finished > KEEP_SECONDS:
                _JOBS.pop(j.id, None)
        ended = [j for j in ended if j.id in _JOBS]
        for j in ended[:max(0, len(ended) - KEEP_MAX)]:
            _JOBS.pop(j.id, None)


def _error_code(e: BaseException) -> int:
    """与网页服务（server.py）的同步接口同一套状态码（见 errmap.classify）。须在 except 块里调用。"""
    from . import errmap
    return errmap.classify(e, "后台任务")[0]


def _run(job: Job, fn: Callable[[Dict[str, Any]], Dict[str, Any]]) -> None:
    with _LOCK:
        if job.state != "queued":
            return
        job.state, job.started = "running", time.time()
        job.token.seen()
    try:
        with jobctl.use(job.token):
            jobctl.check()
            res = fn(job.payload)
        try:   # AI 在页面上点的运行：记下这次结果交给 AI（见 page_drive.py；没带动作编号时什么都不做）
            from . import page_drive
            page_drive.capture("job:" + str(job.kind), job.payload, res)
        except Exception:   # noqa: BLE001 —— 记不下来不影响任务本身
            pass
        with _LOCK:
            job.result, job.state = res, "done"
    except jobctl.JobCancelled:
        with _LOCK:
            job.state = "cancelled"
    except Exception as e:  # 与同步接口一样把错误告诉网页：输入错误给中文说明（带出错字段），程序错误只给编号，原文和调用栈只进日志
        from . import errmap
        code, obj = errmap.classify(e, f"后台任务 {job.kind}")
        f = obj.get("field") if code == 400 else None
        with _LOCK:
            job.state, job.error, job.code = "error", obj.get("error") or errmap.INTERNAL_ERROR.format(eid="—"), code
            job.field = f if isinstance(f, str) and f else None
    finally:
        job.finished = time.time()
        job.payload = {}


def _input_error(msg: str):
    from .api import InputError
    return InputError(msg)


def _get(req: Dict[str, Any]) -> Job:
    jid = req.get("job_id")
    if not isinstance(jid, str) or not jid:
        raise _input_error("缺少任务编号，请刷新页面后再试")
    with _LOCK:
        job = _JOBS.get(jid)
    if job is None or job.owner != resources.account_key():
        raise _input_error("没有这个任务（可能已经过期，请重新运行）")
    return job


# ====================================================================== 接口
def start(req: Dict[str, Any]) -> Dict[str, Any]:
    kind = req.get("kind")
    fn = _kind_fn(kind) if isinstance(kind, str) else None
    if fn is None:
        raise _input_error("任务种类须为 sweep（偏移扫描）、arl（ARL 评价）、arl_estimated（估计参数下的 ARL）、"
                           "phase1_size（第一阶段样本量建议）、path（单路径演示）、optimize（优化设计）、"
                           "compare（多图对比）、nonnormal（非正态能力）、ml_monitor（机器学习监控）或 nn_train（神经网络训练与校准）")
    payload = req.get("payload")
    if not isinstance(payload, dict):
        raise _input_error("任务的计算设置格式不对，请刷新页面后再试")
    if sys.platform == "emscripten":   # 浏览器里的在线演示（Pyodide）没有线程：网页改用同步接口
        return {"sync": True}
    _evict()
    owner = resources.account_key()
    with _LOCK:
        active = sum(1 for j in _JOBS.values() if j.owner == owner and j.state in ("queued", "running"))
    if active >= MAX_ACTIVE:
        raise _input_error(f"同时排队或运行的任务最多 {MAX_ACTIVE} 个，请等前面的任务结束或取消后再试")
    job = Job(kind, payload, owner)
    ctx = contextvars.copy_context()        # 带上当前账号（数据目录、数据密钥）
    with _LOCK:
        _JOBS[job.id] = job
    try:
        job.future = _pool().submit(ctx.run, _run, job, fn)
    except RuntimeError:                    # 开不了线程（解释器正在退出等）：网页改用同步接口
        with _LOCK:
            _JOBS.pop(job.id, None)
        return {"sync": True}
    return {"job_id": job.id, "state": job.state}


def status(req: Dict[str, Any]) -> Dict[str, Any]:
    job = _get(req)
    job.token.seen()
    _evict()
    return job.view()


def cancel(req: Dict[str, Any]) -> Dict[str, Any]:
    job = _get(req)
    job.token.cancel()
    with _LOCK:
        if job.state == "queued" and job.future is not None and job.future.cancel():
            job.state, job.finished = "cancelled", time.time()
    return job.view(with_result=False)


def list_jobs(req: Dict[str, Any]) -> Dict[str, Any]:
    _evict()
    owner = resources.account_key()
    with _LOCK:
        mine = sorted((j for j in _JOBS.values() if j.owner == owner), key=lambda j: j.created, reverse=True)
    return {"jobs": [j.view(with_result=False) for j in mine]}


def wait(job_id: str, timeout: float = 600.0) -> Dict[str, Any]:
    """测试和脚本用：等任务结束（同时当作在查询进度），返回 status。"""
    t0 = time.time()
    while True:
        st = status({"job_id": job_id})
        if st["state"] in ("done", "error", "cancelled") or time.time() - t0 > timeout:
            return st
        time.sleep(0.05)


ROUTES = {"/api/jobs/start": start, "/api/jobs/status": status, "/api/jobs/cancel": cancel,
          "/api/jobs/list": list_jobs}
