"""智能体代码的检查与隔离执行。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

from .check import check_plugin_source

RUNNER = Path(__file__).resolve().parent / "run.py"
SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "TMPDIR", "HOME")
# Windows 上 Python 启动离不开 SYSTEMROOT（取随机数种子等），临时目录也要用 TEMP/TMP；这些都不是密钥。
WINDOWS_ENV_KEYS = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "PATHEXT", "COMSPEC")


def child_env() -> Dict[str, str]:
    """子进程环境：只保留少数基础变量，任何密钥类变量都不会传入。"""
    keys = SAFE_ENV_KEYS + (WINDOWS_ENV_KEYS if os.name == "nt" else ())
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env["OMP_NUM_THREADS"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_task(task: Dict[str, Any], workdir: Path, name: str, timeout_s: int = 1800) -> Dict[str, Any]:
    """在独立 Python 进程中执行引擎任务。子进程环境只保留少数基础变量，不含任何 API 密钥。"""
    workdir.mkdir(parents=True, exist_ok=True)
    tpath, opath = workdir / f"{name}.task.json", workdir / f"{name}.out.json"
    tpath.write_text(json.dumps(task, ensure_ascii=False, indent=1), encoding="utf-8")
    env = child_env()
    try:
        proc = subprocess.run([sys.executable, "-I", str(RUNNER), str(tpath), str(opath)],
                              cwd=str(workdir), env=env, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"超时（{timeout_s}s）"}
    if not opath.exists():
        return {"ok": False, "error": f"子进程异常退出（{proc.returncode}）：{proc.stderr[-2000:]}"}
    return json.loads(opath.read_text(encoding="utf-8"))


__all__ = ["check_plugin_source", "run_task", "child_env"]
