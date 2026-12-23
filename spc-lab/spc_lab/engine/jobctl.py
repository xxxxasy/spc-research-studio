"""后台任务的进度与取消（引擎层，不依赖网页服务）。

网页服务的后台任务（studio/jobs.py）在运行计算前用 use(token) 把“当前任务”放进上下文变量，
深处的模拟循环只要调用 check() 就能在用户点“取消”后尽快停下（抛出 JobCancelled），
各阶段用 scope(lo, hi) 划分进度区间、用 report(frac) 报告本区间内的进度，不必把参数一层层传下去。

没有当前任务时（命令行、测试、同步接口）这些函数什么都不做，行为与以前完全相同。
"""
from __future__ import annotations

import contextlib
import contextvars
import threading
from typing import Any, Iterator, Optional, Tuple


class JobCancelled(Exception):
    """用户取消了正在运行的任务。故意不继承 RuntimeError / ValueError：
    那两类错误在扫描里表示“这张图校准失败、其余照常”，取消则要让整批停下。"""

    def __init__(self, msg: str = "任务已取消"):
        super().__init__(msg)


class Token:
    """一个任务的取消标志与进度（线程安全；进度只增不减，界面上的进度条不会倒退）。"""

    def __init__(self) -> None:
        self._ev = threading.Event()
        self._lock = threading.Lock()
        self.progress = 0.0
        self.message = ""
        self.detail: Optional[Any] = None   # 结构化进度（例如每张图的进度），网页用来画分图进度条

    def cancel(self) -> None:
        self._ev.set()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()

    def set_progress(self, frac: float, msg: Optional[str] = None) -> None:
        with self._lock:
            f = min(1.0, max(0.0, float(frac)))
            if f > self.progress:
                self.progress = f
            if msg:
                self.message = str(msg)


_CUR: "contextvars.ContextVar[Optional[Tuple[Any, float, float]]]" = contextvars.ContextVar(
    "spc_lab_job", default=None)


def current() -> Optional[Any]:
    cur = _CUR.get()
    return cur[0] if cur else None


@contextlib.contextmanager
def use(token: Any) -> Iterator[Any]:
    """在这段代码里把 token 当作当前任务（进度区间为整个 0–1）。token 只需有 cancelled 属性和 set_progress 方法。"""
    tk = _CUR.set((token, 0.0, 1.0) if token is not None else None)
    try:
        yield token
    finally:
        _CUR.reset(tk)


@contextlib.contextmanager
def scope(lo: float, hi: float) -> Iterator[None]:
    """把接下来的 report(0–1) 映射到当前进度区间的 [lo, hi] 段（可嵌套）。没有当前任务时什么都不做。"""
    cur = _CUR.get()
    if cur is None:
        yield
        return
    tok, a, b = cur
    tk = _CUR.set((tok, a + (b - a) * float(lo), a + (b - a) * float(hi)))
    try:
        yield
    finally:
        _CUR.reset(tk)


def report(frac: float, msg: Optional[str] = None) -> None:
    """报告当前区间内的进度 frac（0–1）。"""
    cur = _CUR.get()
    if cur is None:
        return
    tok, a, b = cur
    f = min(1.0, max(0.0, float(frac)))
    tok.set_progress(a + (b - a) * f, msg)


def set_detail(detail: Any) -> None:
    """给当前任务挂上结构化进度（没有当前任务、或任务不支持时什么都不做）。"""
    tok = current()
    if tok is not None and hasattr(tok, "detail"):
        tok.detail = detail


def cancelled() -> bool:
    tok = current()
    return bool(tok is not None and tok.cancelled)


def check() -> None:
    """当前任务已被取消时抛出 JobCancelled（没有当前任务时什么都不做）。"""
    tok = current()
    if tok is not None and tok.cancelled:
        raise JobCancelled()


def check_token(cancel: Any) -> None:
    """检查显式传入的取消标志（有 cancelled 属性的对象、threading.Event 或返回布尔值的函数），再检查当前任务。"""
    if cancel is not None:
        if callable(cancel) and not hasattr(cancel, "is_set") and not hasattr(cancel, "cancelled"):
            flag = cancel()
        elif hasattr(cancel, "cancelled"):
            flag = cancel.cancelled
        else:
            flag = cancel.is_set()
        if flag:
            raise JobCancelled()
    check()
