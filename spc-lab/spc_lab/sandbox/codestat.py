"""在受限的子进程里试运行“代码”写法的自定义统计量（方法设计页的验证、AI 起草后的自动试运行、项目文件放回）。

为什么要子进程：代码写法在控制台进程里用 exec 运行，虽然有静态检查和运行时的大小、时间上限
（见 spc_lab/engine/custom_stat.py），但一次 numpy 调用就可能吃掉几十 GB 内存或算上几分钟。
先在子进程里试运行，病态的代码（包括 AI 写出来、用户还没细看的代码）在进入控制台进程之前就被拦下。

子进程的限制：
- 总时间超过上限就结束子进程（所有系统）；
- macOS / Linux 另限内存（RLIMIT_AS，默认 2 GB；macOS 不一定生效）、CPU 时间（RLIMIT_CPU）、不能写文件（RLIMIT_FSIZE=0）；
- 环境变量只保留少数基础变量（不含任何 API 密钥），工作目录是空的临时目录；输入输出走这个临时目录里的文件。
安装包（PyInstaller）里没有单独的 Python：子进程用程序自己（desktop/app.py --codestat-child）。
子进程启动不了时不退回到控制台进程里直接运行，而是判为不通过并用中文说明原因（见 UNAVAILABLE_MSG）；
只有调试开关 SPC_LAB_CODESTAT_INPROCESS=1 才在本进程里试运行。

    python codestat.py 工作目录      # 子进程入口：读 工作目录/task.json，把验证结果写到 工作目录/out.json
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[2]          # spc-lab（含 spc_lab 包的目录）
CHILD_ENV = "SPC_LAB_CODESTAT_CHILD"
INPROCESS_ENV = "SPC_LAB_CODESTAT_INPROCESS"   # 设为 1 时不用子进程（调试用）
READY = "SPC-CODESTAT-READY"
FROZEN_FLAG = "--codestat-child"               # 安装包里：程序自己带这个参数启动时只做试运行

# 子进程的上限（测试里可以临时改小）
ISOLATION = {"mem_bytes": 2 * 1024 ** 3, "cpu_seconds": 20, "wall_seconds": 30}

LIMIT_MSG = ("自定义统计量在试运行时占用的内存或时间超过上限（内存约 {mem}、时间约 {sec} 秒），已经中止。"
             "请减少数组大小或循环次数，改用向量运算。")
UNAVAILABLE_MSG = ("这台电脑上没能启动单独的进程来试运行“代码”写法的统计量。为了安全，控制台不会在自己的进程里"
                   "直接运行没有试运行过的代码（病态的代码可能让控制台长时间没有响应）。请关掉控制台重新打开后再试；"
                   "仍不行时可以改用“公式”写法，或把 desktop.log 发给开发者。")


def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in ("1", "true", "yes", "on")


def in_process_requested() -> bool:
    """调试开关打开，或本身就在试运行子进程里：在本进程里验证。"""
    return _truthy(os.environ.get(CHILD_ENV)) or _truthy(os.environ.get(INPROCESS_ENV))


def _command(workdir: str) -> Optional[List[str]]:
    exe = sys.executable
    if not exe:
        return None
    if getattr(sys, "frozen", False):          # 安装包：程序自己就是解释器
        return [exe, FROZEN_FLAG, workdir]
    if not SCRIPT.is_file():
        return None
    return [exe, "-E", str(SCRIPT), workdir]


def available() -> bool:
    """能不能（应该）用子进程试运行：有可执行的解释器（或安装包本身），且不在子进程里、没开调试开关。
    Windows 上没有 resource 模块：只有总时间上限。"""
    if in_process_requested():
        return False
    return _command(".") is not None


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


def unavailable_result() -> Dict[str, Any]:
    return {"ok": False, "warnings": [], "isolated": False, "isolation_unavailable": True, "errors": [UNAVAILABLE_MSG]}


def validate_isolated(defn: Dict[str, Any], **kwargs: Any) -> Optional[Dict[str, Any]]:
    """在子进程里调用 custom_stat 的验证，返回同样格式的结果。

    返回 None 表示子进程没能启动（或还没开始运行用户代码就失败了，例如这个 Python 里缺 numpy）：
    调用方据此给出“不能试运行”的说明，不退回本进程。
    用户代码已经开始运行之后才出的问题（超内存、超时、被系统结束）一律判为不通过。"""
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
        tdir = Path(tmp)
        (tdir / "task.json").write_text(payload, encoding="utf-8")
        cmd = _command(tmp)
        if cmd is None:
            return None
        kw: Dict[str, Any] = {}
        if os.name == "nt":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # 不弹黑色命令行窗口
        try:
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  timeout=float(limits["wall_seconds"]), env=_env(), cwd=tmp, **kw)
        except subprocess.TimeoutExpired:
            return _limit_result(limits)
        except OSError:
            return None
        started = (tdir / "ready").exists()
        out = tdir / "out.json"
        if proc.returncode == 0 and out.is_file():
            try:
                res = json.loads(out.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                res = None
            if isinstance(res, dict) and isinstance(res.get("errors"), list):
                res["isolated"] = True
                return res
    if not started:
        return None   # 子进程还没开始运行用户代码就失败了：多半是环境问题
    return _limit_result(limits)


# ---------------------------------------------------------------------------- 子进程
def _set_limits(limits: Dict[str, Any]) -> None:
    try:
        import resource
    except ImportError:      # Windows：没有 resource 模块，只靠父进程的总时间上限
        return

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
    lim("RLIMIT_FSIZE", 16 * 1024 ** 2)   # 只够写结果文件
    lim("RLIMIT_CORE", 0)


def child_main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    work = Path(argv[0] if argv else ".")
    task = json.loads((work / "task.json").read_text(encoding="utf-8"))
    os.environ[CHILD_ENV] = "1"
    if str(ROOT) not in sys.path and (ROOT / "spc_lab").is_dir():
        sys.path.insert(0, str(ROOT))
    from spc_lab.engine import custom_stat as cs     # 先导入（numpy 等），再收紧上限
    limits = task.get("limits") or {}
    _set_limits(limits)
    (work / "ready").write_text("1", encoding="utf-8")
    try:
        res = cs._validate(task["defn"], **(task.get("kwargs") or {}))
    except MemoryError:
        res = {"ok": False, "errors": ["代码占用内存太多"], "warnings": []}
    except cs.CustomStatError as e:
        res = {"ok": False, "errors": [str(e)], "warnings": []}
    (work / "out.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(child_main())
