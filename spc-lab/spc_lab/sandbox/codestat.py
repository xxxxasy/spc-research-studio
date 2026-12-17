"""在受限的子进程里试运行“代码”写法的自定义统计量（方法设计页的验证、AI 起草后的自动试运行、项目文件放回）。

为什么要子进程：代码写法在控制台进程里用 exec 运行，虽然有静态检查和运行时的大小、时间上限
（见 spc_lab/engine/custom_stat.py），但一次 numpy 调用就可能吃掉几十 GB 内存或算上几分钟。
先在子进程里试运行，病态的代码（包括 AI 写出来、用户还没细看的代码）在进入控制台进程之前就被拦下。

子进程的限制（只在 macOS / Linux 等 POSIX 系统上；Windows 和安装包里退回到本进程里试运行）：
- 内存（RLIMIT_AS，默认 2 GB；macOS 不一定生效）、CPU 时间（RLIMIT_CPU）、不能写文件（RLIMIT_FSIZE=0）；
- 总时间超过上限就结束子进程；
- 环境变量只保留少数基础变量（不含任何 API 密钥），工作目录是空的临时目录。

    python codestat.py        # 子进程入口：从标准输入读 {defn, kwargs, limits}，把验证结果写到标准输出
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[2]          # spc-lab（含 spc_lab 包的目录）
CHILD_ENV = "SPC_LAB_CODESTAT_CHILD"
INPROCESS_ENV = "SPC_LAB_CODESTAT_INPROCESS"   # 设为 1 时不用子进程（调试用）
READY = "SPC-CODESTAT-READY"

# 子进程的上限（测试里可以临时改小）
ISOLATION = {"mem_bytes": 2 * 1024 ** 3, "cpu_seconds": 60, "wall_seconds": 90}

LIMIT_MSG = ("自定义统计量在试运行时占用的内存或时间超过上限（内存约 {mem}、时间约 {sec} 秒），已经中止。"
             "请减少数组大小或循环次数，改用向量运算。")


def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in ("1", "true", "yes", "on")


def available() -> bool:
    """这个平台能不能用子进程隔离：POSIX、有 resource 模块、不是打包的程序、不在子进程里。"""
    if os.name != "posix" or getattr(sys, "frozen", False):
        return False
    if _truthy(os.environ.get(CHILD_ENV)) or _truthy(os.environ.get(INPROCESS_ENV)):
        return False
    try:
        import resource  # noqa: F401
    except ImportError:
        return False
    return bool(sys.executable) and SCRIPT.is_file()


def _env() -> Dict[str, str]:
    from . import child_env
    env = child_env()
    env.update({CHILD_ENV: "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                "VECLIB_MAXIMUM_THREADS": "1", "NUMEXPR_NUM_THREADS": "1"})
    return env


def _fmt_mem(b: int) -> str:
    return f"{b / 1024 ** 3:g} GB" if b >= 1024 ** 3 else f"{b // 1024 ** 2} MB"


def _limit_result(limits: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": False, "warnings": [], "isolated": True,
            "errors": [LIMIT_MSG.format(mem=_fmt_mem(int(limits["mem_bytes"])), sec=int(limits["wall_seconds"]))]}


def validate_isolated(defn: Dict[str, Any], **kwargs: Any) -> Optional[Dict[str, Any]]:
    """在子进程里调用 custom_stat 的验证，返回同样格式的结果。

    返回 None 表示这个平台用不了子进程（或子进程自己没能启动，例如这个 Python 里缺 numpy），
    调用方退回到本进程里验证；用户代码已经开始运行之后才出的问题（超内存、超时、被系统结束）一律判为不通过。"""
    if not available():
        return None
    limits = dict(ISOLATION)
    task = {"defn": {k: defn[k] for k in ("kind", "text", "params", "init", "direction") if k in defn},
            "kwargs": kwargs, "limits": limits}
    try:
        payload = json.dumps(task, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return None
    with tempfile.TemporaryDirectory(prefix="spc-codestat-") as tmp:
        try:
            proc = subprocess.run([sys.executable, "-E", str(SCRIPT)], input=payload, capture_output=True,
                                  text=True, encoding="utf-8", timeout=float(limits["wall_seconds"]), env=_env(),
                                  cwd=tmp)
        except subprocess.TimeoutExpired:
            return _limit_result(limits)
        except OSError:
            return None
    started = READY in (proc.stderr or "")
    if proc.returncode == 0:
        try:
            res = json.loads(proc.stdout)
        except ValueError:
            res = None
        if isinstance(res, dict) and isinstance(res.get("errors"), list):
            res["isolated"] = True
            return res
    if not started:
        return None   # 子进程还没开始运行用户代码就失败了：多半是环境问题，退回本进程
    return _limit_result(limits)


# ---------------------------------------------------------------------------- 子进程
def _set_limits(limits: Dict[str, Any]) -> None:
    import resource

    def lim(what: str, soft: int, hard: Optional[int] = None) -> None:
        res = getattr(resource, what, None)
        if res is None:
            return
        try:
            _, old_hard = resource.getrlimit(res)
            hard = soft if hard is None else hard
            if old_hard != resource.RLIM_INFINITY:
                soft, hard = min(soft, old_hard), min(hard, old_hard)
            resource.setrlimit(res, (soft, hard))
        except (ValueError, OSError):
            pass   # 有的系统（例如 macOS 的 RLIMIT_AS）不支持：还有总时间上限

    cpu = max(1, int(limits.get("cpu_seconds", 60)))
    lim("RLIMIT_CPU", cpu, cpu + 2)
    lim("RLIMIT_AS", int(limits.get("mem_bytes", 2 * 1024 ** 3)))
    lim("RLIMIT_FSIZE", 0)
    lim("RLIMIT_CORE", 0)


def child_main() -> int:
    task = json.loads(sys.stdin.read())
    _set_limits(task.get("limits") or {})
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from spc_lab.engine import custom_stat as cs
    sys.stderr.write(READY + "\n")
    sys.stderr.flush()
    try:
        res = cs._validate(task["defn"], **(task.get("kwargs") or {}))
    except MemoryError:
        res = {"ok": False, "errors": ["代码占用内存太多"], "warnings": []}
    except cs.CustomStatError as e:
        res = {"ok": False, "errors": [str(e)], "warnings": []}
    sys.stdout.write(json.dumps(res, ensure_ascii=False, default=float))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(child_main())
