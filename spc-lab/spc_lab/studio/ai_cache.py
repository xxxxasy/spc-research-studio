"""AI 回复缓存的保留期限和一键清除。

论文复现（repro/cache）和文献知识库（knowledge/cache）会把 AI 的回复存在本机，同样的内容不重复花钱。
以前这些文件永久保存；现在：
- 超过保留天数（默认 30 天，环境变量 SPC_LAB_AI_CACHE_DAYS 可改，1–3650）的缓存文件在启动控制台时、
  以及之后每小时最多一次被删掉；读缓存时过期的也当作没有；
- POST /api/ai/cache {action: "status"} → 各缓存的文件数、大小、保留天数；
  {action: "clear", confirm: true} → 删除全部 AI 缓存（只删这两个缓存文件夹里的 .json，不碰别的数据）。
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .api import InputError

DEFAULT_DAYS = 30
PRUNE_EVERY = 3600.0
_LOCK = threading.Lock()
_LAST_PRUNE = {"t": 0.0}


def max_age_days() -> int:
    try:
        d = int(os.environ.get("SPC_LAB_AI_CACHE_DAYS", DEFAULT_DAYS))
    except ValueError:
        d = DEFAULT_DAYS
    return min(max(d, 1), 3650)


def cache_dirs() -> List[Tuple[str, Path]]:
    from . import repro
    from .knowledge import cache_dir as kb_cache
    return [("repro", repro.cache_dir()), ("knowledge", kb_cache())]


def _files(d: Path) -> List[Path]:
    try:
        return [f for f in d.iterdir() if f.is_file() and f.suffix == ".json" and not f.is_symlink()]
    except OSError:
        return []


def is_fresh(path: Path, now: Optional[float] = None) -> bool:
    """缓存文件是否还在保留期内（按修改时间）。"""
    try:
        age = (now or time.time()) - path.stat().st_mtime
    except OSError:
        return False
    return age <= max_age_days() * 86400


def prune(now: Optional[float] = None) -> int:
    """删掉过期的缓存文件，返回删了几个。出错不影响控制台。"""
    now = now or time.time()
    n = 0
    with _LOCK:
        _LAST_PRUNE["t"] = now
        for _, d in cache_dirs():
            for f in _files(d):
                if not is_fresh(f, now):
                    try:
                        f.unlink()
                        n += 1
                    except OSError:
                        pass
    return n


def maybe_prune() -> None:
    """每小时最多清一次过期缓存（读写缓存、调用 AI 时顺手调用）。"""
    if time.time() - _LAST_PRUNE["t"] >= PRUNE_EVERY:
        try:
            prune()
        except Exception:
            pass


def status() -> Dict[str, Any]:
    out = []
    for name, d in cache_dirs():
        fs = _files(d)
        size = 0
        for f in fs:
            try:
                size += f.stat().st_size
            except OSError:
                pass
        out.append({"name": name, "files": len(fs), "bytes": size})
    return {"caches": out, "files": sum(c["files"] for c in out), "bytes": sum(c["bytes"] for c in out),
            "max_age_days": max_age_days()}


def clear() -> int:
    n = 0
    with _LOCK:
        for _, d in cache_dirs():
            for f in _files(d):
                try:
                    f.unlink()
                    n += 1
                except OSError:
                    pass
    return n


def cache_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    req = req or {}
    action = req.get("action") or "status"
    if action == "status":
        maybe_prune()
        return status()
    if action == "clear":
        if req.get("confirm") is not True:
            raise InputError("清除 AI 缓存需要先确认")
        removed = clear()
        return {**status(), "removed": removed}
    raise InputError("不认识的操作")


ROUTES = {"/api/ai/cache": cache_api}
