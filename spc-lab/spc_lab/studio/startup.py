"""启动时要放回内存的东西（“我的数据集”库里保存过的数据集、“方法设计”保存的自定义统计量、本机插件、示例数据），
改在后台线程里做：网页服务先开始应答、窗口先出来，网页里显示“正在载入你保存的数据集”，载完自动刷新数据集列表。

以前这些在服务开始应答之前做完，保存的数据多时（例如十几份、几百万个数），要逐个数字解析好几秒，
这段时间窗口不出来或者一直空白。现在：
- 每一项单独计时，写进桌面版日志（desktop.log 里“启动计时”开头的行）；
- 某一项出错只记下错误，不影响其他项，也不影响启动（网页上会说哪一项没载入）；
- GET /api/startup 报告进度：{loading, steps: [{name, seconds, ok, detail}], errors, seconds}。
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger("spc_lab.startup")

_LOCK = threading.Lock()
_DONE = threading.Event()
_STATE: Dict[str, Any] = {"state": "idle", "started": None, "finished": None, "current": "", "steps": [], "errors": []}


def _step(name: str, fn: Callable[[], Any], detail: Callable[[Any], str] = lambda r: "") -> None:
    with _LOCK:
        _STATE["current"] = name
    t = time.perf_counter()
    ok, info, errs = True, "", []
    try:
        r = fn()
        info = detail(r) or ""
        if isinstance(r, dict) and r.get("errors"):
            errs = [f"{name}：{e}" for e in r["errors"]][:20]
    except Exception as e:   # noqa: BLE001 —— 一项出错不影响其他项和启动
        ok = False
        errs = [f"{name}：{type(e).__name__}: {e}"]
        log.exception("启动时%s没有载入", name)
    dt = time.perf_counter() - t
    with _LOCK:
        _STATE["steps"].append({"name": name, "seconds": round(dt, 3), "ok": ok, "detail": info})
        _STATE["errors"] += errs
    log.info("启动计时 %s：%.2f 秒%s%s", name, dt, f"（{info}）" if info else "", "" if ok else "，出错")


def _count(key: str) -> Callable[[Any], str]:
    return lambda r: f"{len(r.get(key) or [])} 个" if isinstance(r, dict) else ""


def _work() -> None:
    t0 = time.perf_counter()
    from . import library, local_plugins, method_api, samples
    _step("我的数据集", library.autoload_once,
          lambda r: (f"放回 {len(r.get('loaded') or [])} 份" + (f"，{len(r['skipped'])} 份超出内存上限留在库里" if r.get("skipped") else ""))
          if isinstance(r, dict) else "")
    _step("自定义统计量", method_api.autoload_once, _count("loaded"))
    _step("本机插件", local_plugins.load_once, _count("plugins"))
    _step("示例数据", samples.load_samples, lambda r: f"{len(r)} 份" if isinstance(r, list) else "")
    dt = time.perf_counter() - t0
    with _LOCK:
        _STATE.update(state="done", finished=time.time(), current="")
    _DONE.set()
    log.info("启动计时 后台载入全部完成：%.2f 秒%s", dt, f"；{len(_STATE['errors'])} 项出错" if _STATE["errors"] else "")


def run(background: bool = True) -> None:
    """开始载入（每个进程只做一次）。background=False 时在当前线程做完再返回（测试、命令行用）。"""
    with _LOCK:
        if _STATE["state"] != "idle":
            return
        _STATE.update(state="loading", started=time.time())
    if background:
        threading.Thread(target=_work, name="spc-startup-load", daemon=True).start()
    else:
        _work()


def wait(timeout: Optional[float] = None) -> bool:
    return _DONE.wait(timeout)


def loading() -> bool:
    return _STATE["state"] == "loading"


def status_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """GET /api/startup"""
    with _LOCK:
        st = _STATE["state"]
        started, finished = _STATE["started"], _STATE["finished"]
        steps: List[Dict[str, Any]] = [dict(s) for s in _STATE["steps"]]
        errors = list(_STATE["errors"])
        current = _STATE["current"]
    end = finished or time.time()
    return {"loading": st == "loading", "state": st, "current": current, "steps": steps, "errors": errors,
            "seconds": round(end - started, 2) if started else 0.0}


def page_timing_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/startup/timing：网页把自己的载入计时报回来，写进日志（只记数字和请求路径，不记数据）。"""
    def num(k: str) -> Optional[float]:
        v = req.get(k)
        return round(float(v), 2) if isinstance(v, (int, float)) and 0 <= v < 1e7 else None
    parts = [f"{label} {num(k)} 秒" for k, label in (("first_byte", "首字节"), ("dom_ready", "页面结构好"),
                                                     ("scripts_done", "脚本全部运行"), ("datasets_done", "数据集显示"),
                                                     ("home_done", "首页图画好")) if num(k) is not None]
    n = req.get("n_resources")
    slow = req.get("slowest")
    tail = ""
    if isinstance(n, int):
        tail += f"；载入 {n} 个文件"
    if isinstance(slow, list):
        items = [f"{str(s.get('name', ''))[:60]} {num_of(s.get('ms'))} 毫秒" for s in slow[:5] if isinstance(s, dict)]
        if items:
            tail += "，最慢的：" + "、".join(items)
    log.info("启动计时 网页（%s）：%s%s", str(req.get("phase") or "")[:20], "，".join(parts) or "没有数字", tail)
    return {"ok": True}


def num_of(v: Any) -> Any:
    return round(float(v)) if isinstance(v, (int, float)) and 0 <= v < 1e8 else "?"


ROUTES = {"/api/startup/timing": page_timing_api}
GET_ROUTES = {"/api/startup": status_api}


def reset_for_tests() -> None:
    with _LOCK:
        _STATE.update(state="idle", started=None, finished=None, current="", steps=[], errors=[])
    _DONE.clear()
