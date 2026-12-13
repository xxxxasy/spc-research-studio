"""从控制台打开原来的“SPC 研习台”科研工作台（仓库 workbench/ 目录，用户原有程序，未改动）。

在后台用同一个 Python 启动 workbench/companion/server.py（只监听 127.0.0.1），返回它的地址，由网页在新标签页打开。
"""
from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .api import InputError

ROOT = Path(__file__).resolve().parents[3]
SERVER = ROOT / "workbench" / "companion" / "server.py"
PORT = 5173
_proc: Optional[subprocess.Popen] = None
_lock = threading.Lock()


def _listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def open_workbench(req: Dict[str, Any] = None) -> Dict[str, Any]:
    global _proc
    url = f"http://127.0.0.1:{PORT}/"
    with _lock:
        if _listening(PORT):
            return {"url": url, "started": False}
        if not SERVER.is_file():
            raise InputError("没找到科研工作台（workbench/companion/server.py）；它只在完整的仓库里")
        if _proc is not None and _proc.poll() is None:
            _proc.terminate()
        _proc = subprocess.Popen([sys.executable, str(SERVER), "--port", str(PORT), "--no-browser"],
                                 cwd=str(SERVER.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            if _listening(PORT):
                return {"url": url, "started": True}
            if _proc.poll() is not None:
                break
            time.sleep(0.15)
    raise RuntimeError("科研工作台没能启动；可以双击“启动科研工作台.command”单独打开")


def stop_workbench() -> None:
    if _proc is not None and _proc.poll() is None:
        _proc.terminate()
