"""在受限的子进程里运行“用代码处理数据”的 Python 代码（数据中心的代码框、AI 助手的 run_data_code）。

用途：现成功能做不到的数据整理（例如按复杂规则清洗、重排、派生新列、拼接、分组汇总），用几行 numpy 代码做完，
结果存成新的数据集，再交给控制台核对过的控制图、校准和 ARL 功能。这里的代码**只处理数据**，不替代那些算法。

代码里能用的东西
- data：{数据集名称: 表}；表是 {列名: numpy 数组（数值列，缺失为 nan）或字符串列表（文字列）}。也可以用 data[0]、data[1] 按顺序取。
- np（numpy）、math、statistics、datetime、re、json、random、itertools、collections、functools、bisect、heapq、
  decimal、fractions、cmath、textwrap 这些模块（也可以 import 它们）。
- save_dataset(名称, {列名: 数组或列表})：把结果存成新数据集（最多 MAX_OUTPUTS 份；各列一样长）。
- print(...)：打印的文字会显示在页面上（最多 MAX_PRINT 字）。
- result = {...}：想另外交回几个数（例如行数、均值），放进名为 result 的字典（只收数字、文字、布尔和它们的列表）。

安全：代码按不可信处理（AI 写的代码可能受导入数据里的文字摆布）。Python 层面的名单挡得住常见写法，但迟早会被绕过，
所以真正挡住危险操作的是子进程里装上就卸不掉、判断不依赖任何可改动状态的审计钩子，以及操作系统的限制（见 datacode_child.py）：
1. 静态检查（check_code）：只能 import 上面这些模块；不能用 open、exec、eval、getattr 等；不能访问下划线开头的属性、
   以标准库模块名为名的属性（numpy 里常有 os、sys 这类属性）；字符串里不能有 __（防止拼出双下划线属性名再取）。
2. 子进程（程序自己再启动一份，安装包里是 --datacode-child）：环境变量只留几项基础变量（没有 API 密钥）、空的临时工作目录；
   危险的模块先去掉；审计钩子拒绝打开文件、列目录、网络、启动进程、ctypes、再执行代码等一切不在放行名单里的事件；
   POSIX 上另限 CPU 时间、内存、写文件大小、不能再开进程；父进程限总时间、按实际内存轮询。
3. macOS：能用 sandbox-exec 时**必须**套上（不联网、只能写临时目录、读不到主目录里别的文件）。能不能用在第一次运行前
   用一次不含用户代码的启动检查判断；之后用户代码的运行失败不会让控制台去掉沙箱重跑。
4. 结果只用 JSON 交回（不用 pickle），父进程再检查列数、行数、类型和大小。
原数据集不会被改：子进程拿到的是副本，结果一律存成新的数据集。
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT = Path(__file__).resolve().parent / "datacode_child.py"    # 子进程运行的文件（不导入 subprocess 等）
ROOT = SCRIPT.parents[2]
FROZEN_FLAG = "--datacode-child"
CHILD_ENV = "SPC_LAB_DATACODE_CHILD"

# 和 datacode_child.ALLOWED_MODULES 相同。没有 operator、string：attrgetter、Formatter.get_field 等于 getattr
ALLOWED_MODULES = ("numpy", "math", "statistics", "datetime", "re", "json", "random", "itertools", "collections",
                   "functools", "bisect", "heapq", "decimal", "fractions", "cmath", "textwrap")
FORBIDDEN_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "vars", "getattr", "setattr",
    "delattr", "breakpoint", "help", "memoryview", "exit", "quit", "__builtins__", "__loader__", "__spec__",
    "type", "object", "super", "classmethod", "staticmethod", "property", "dir",
}
# 能摸到解释器内部（帧、代码对象、生成器的帧、回溯）或读写文件的属性
FORBIDDEN_ATTRS = {
    "load", "loads", "save", "savez", "savez_compressed", "savetxt", "loadtxt", "genfromtxt", "fromfile", "tofile",
    "memmap", "DataSource", "system", "popen", "ctypeslib", "ctypes", "lib", "f2py", "testing", "distutils",
    "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "gi_frame", "gi_code", "cr_frame", "cr_code",
    "ag_frame", "ag_code", "tb_frame", "tb_next", "co_code", "func_globals", "mro", "format_map",
    "dump", "dumps_to", "tofile", "byteswap_to", "__dict__", "_getframe", "modules",
}
# 以标准库模块名为名的属性（numpy 等模块里常有 os、sys、builtins 这类属性，能顺着摸到危险的模块）
_KEEP_ATTR = {"time", "copy", "array", "select", "random", "math", "datetime", "json", "re", "statistics", "itertools",
              "collections", "functools", "bisect", "heapq", "decimal", "fractions", "cmath", "textwrap", "numbers",
              "enum", "keyword", "token", "string"}
FORBIDDEN_ATTRS |= {m for m in getattr(sys, "stdlib_module_names", ()) if not m.startswith("_") and m not in _KEEP_ATTR}
FORBIDDEN_ATTRS |= {"builtins", "sys", "os", "operator", "attrgetter", "methodcaller", "itemgetter", "get_field",
                    "Formatter", "vformat"}
MAX_CODE_CHARS = 20000
MAX_OUTPUTS = 5
MAX_PRINT = 20000
MAX_OUT_CELLS = 2_000_000
MAX_IN_CELLS = 3_000_000
# 子进程的上限（测试里可以临时改小）
LIMITS = {"mem_bytes": 2 * 1024 ** 3, "cpu_seconds": 60, "wall_seconds": 90}

HELP_LINE = ("代码里：data[\"名称\"] 或 data[0] 取输入表（{列名: 数组或文字列表}）；np 是 numpy；"
             "save_dataset(名称, {列名: 数组}) 存成新数据集；print 的文字会显示出来；result = {...} 交回几个数。")


class DataCodeError(ValueError):
    """代码没通过检查，或运行出错（中文说明，给页面和 AI 看）。"""


# ---------------------------------------------------------------------------- 静态检查
def check_code(src: str) -> List[str]:
    """只许用名单里的模块和写法。返回错误列表（空表示通过）。这是第一道防线，不是全部。"""
    errors: List[str] = []
    if not isinstance(src, str) or not src.strip():
        return ["代码是空的"]
    if len(src) > MAX_CODE_CHARS:
        return [f"代码太长（上限 {MAX_CODE_CHARS} 个字符）"]
    if "\x00" in src:
        return ["代码里有不可见的控制字符"]
    try:
        tree = ast.parse(src, "<代码>", "exec")
    except SyntaxError as e:
        return [f"语法错误：第 {e.lineno} 行 {e.msg}"]
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, ast.Import):
            for a in node.names:
                parts = a.name.split(".")
                if parts[0] not in ALLOWED_MODULES:
                    errors.append(f"第 {line} 行：不允许 import {a.name}（可用：{'、'.join(ALLOWED_MODULES)}）")
                elif any(x in FORBIDDEN_ATTRS or x.startswith("_") for x in parts[1:]):
                    errors.append(f"第 {line} 行：不允许 import {a.name}")
        elif isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".")
            if node.level or parts[0] not in ALLOWED_MODULES:
                errors.append(f"第 {line} 行：不允许 from {node.module} import")
            elif any(x in FORBIDDEN_ATTRS or x.startswith("_") for x in parts[1:]):
                errors.append(f"第 {line} 行：不允许 from {node.module} import")
            for a in node.names:
                if a.name == "*":
                    errors.append(f"第 {line} 行：不允许 import *")
                elif a.name in FORBIDDEN_ATTRS or a.name.startswith("_"):
                    errors.append(f"第 {line} 行：不允许导入 {a.name}")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES or node.id.startswith("__"):
                errors.append(f"第 {line} 行：不允许使用 {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                errors.append(f"第 {line} 行：不允许访问以下划线开头的属性 .{node.attr}")
            elif node.attr in FORBIDDEN_ATTRS:
                errors.append(f"第 {line} 行：不允许使用 .{node.attr}")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            errors.append(f"第 {line} 行：不允许 global / nonlocal")
        elif isinstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith)):
            errors.append(f"第 {line} 行：不允许异步写法")
        elif isinstance(node, ast.ClassDef):
            if node.bases or node.keywords or node.decorator_list:
                errors.append(f"第 {line} 行：类不能继承、不能带装饰器")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value:
            errors.append(f"第 {line} 行：字符串里不能有两个连着的下划线（__）")
    seen = set()
    return [e for e in errors if not (e in seen or seen.add(e))][:30]


# ---------------------------------------------------------------------------- 父进程：启动子进程
def _command(workdir: str) -> Optional[List[str]]:
    exe = sys.executable
    if not exe:
        return None
    if getattr(sys, "frozen", False):            # 安装包：程序自己就是解释器
        return [exe, FROZEN_FLAG, workdir]
    if not SCRIPT.is_file():
        return None
    return [exe, "-E"] + (["-s"] if _user_site_unused() else []) + [str(SCRIPT), workdir]


def _user_site_unused() -> bool:
    """numpy 不在用户目录（pip --user）里时加 -s，不读用户目录的包。"""
    try:
        import numpy
        import site
        us = site.getusersitepackages()
        return not str(Path(numpy.__file__).resolve()).startswith(str(Path(us).resolve()))
    except Exception:
        return False


def _env() -> Dict[str, str]:
    from . import child_env
    env = child_env()
    env.pop("HOME", None)      # 不告诉代码用户主目录在哪
    env.update({CHILD_ENV: "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "VECLIB_MAXIMUM_THREADS": "1",
                "NUMEXPR_NUM_THREADS": "1", "PYTHONNOUSERSITE": "1" if _user_site_unused() else ""})
    if not env["PYTHONNOUSERSITE"]:
        env.pop("PYTHONNOUSERSITE")
    return env


def _sb_quote(p: str) -> str:
    return '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _app_dirs() -> List[str]:
    """安装包自己的文件在哪里（.app 整个包；PyInstaller 解出来的目录）。"""
    out = []
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        for p in exe.parents:
            if p.suffix == ".app":
                out.append(str(p))
                break
        else:
            out.append(str(exe.parent))
        mei = getattr(sys, "_MEIPASS", None)
        if mei:
            out.append(str(mei))
    return out


def _mac_profile(workdir: str, extra_reads: Optional[List[str]] = None) -> str:
    """macOS sandbox-exec 的规则：不联网、只能写临时目录、不能读用户主目录（程序和 Python 自己的文件除外）。"""
    home = os.path.expanduser("~")
    reads = {str(Path(p).resolve()) for p in [sys.prefix, sys.base_prefix, os.path.dirname(sys.executable), str(ROOT),
                                              workdir] + _app_dirs() + list(extra_reads or [])
             + [x for x in sys.path if x and os.path.isdir(x)]}
    reads = sorted(p for p in reads if p.startswith(str(Path(home).resolve())) or p.startswith(home))
    wd = str(Path(workdir).resolve())
    rules = ["(version 1)", "(allow default)", "(deny network*)", "(deny process-fork)",
             "(deny file-write*)", f"(allow file-write* (subpath {_sb_quote(wd)}))",
             '(allow file-write-data (literal "/dev/null"))',
             f"(deny file-read* (subpath {_sb_quote(str(Path(home).resolve()))}))"]
    rules += [f"(allow file-read* (subpath {_sb_quote(p)}))" for p in reads]
    rules.append(f"(allow file-read* (subpath {_sb_quote(wd)}))")
    # 允许读的目录的各级上层目录：只许看它们本身的属性（解析路径要用），不许列出里面有什么
    ups = set()
    for p in reads + [wd]:
        q = Path(p)
        while q.parent != q:
            q = q.parent
            ups.add(str(q))
    rules += [f"(allow file-read-metadata (literal {_sb_quote(u)}))" for u in sorted(ups)]
    return "\n".join(rules)


def _mac_sandbox() -> Optional[str]:
    if sys.platform != "darwin" or os.environ.get("SPC_LAB_DATACODE_NO_OS_SANDBOX") == "1":
        return None
    p = "/usr/bin/sandbox-exec"
    return p if os.path.exists(p) else None


_SB_STATE: Dict[str, Any] = {}


def _os_sandbox_works() -> bool:
    """macOS 上 sandbox-exec 能不能用：第一次运行前用一个不含任何用户代码的启动检查（--datacode-child 的 probe）判断，
    结果记住。能用就每次都套上；运行用户代码时出什么问题都不会去掉沙箱重跑（否则代码可以故意失败来甩掉沙箱）。"""
    sb = _mac_sandbox()
    if not sb:
        return False
    if "ok" in _SB_STATE:
        return _SB_STATE["ok"]
    ok = False
    with tempfile.TemporaryDirectory(prefix="spc-datacode-probe-") as tmp:
        (Path(tmp) / "task.json").write_text(json.dumps({"probe": True}), encoding="utf-8")
        cmd = _command(tmp)
        if cmd:
            try:
                r = subprocess.run(["/usr/bin/sandbox-exec", "-p", _mac_profile(tmp)] + cmd, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=_env(), cwd=tmp, timeout=60)
                out = Path(tmp) / "out.json"
                ok = r.returncode == 0 and out.is_file() and json.loads(out.read_text(encoding="utf-8")).get("probe") is True
                if not ok:
                    _SB_STATE["why"] = (r.stderr or b"").decode("utf-8", "replace")[-500:]
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                _SB_STATE["why"] = str(e)[:300]
    _SB_STATE["ok"] = ok
    return ok


def _rss_bytes(pid: int) -> Optional[int]:
    """子进程现在占用的内存（取不到时 None）。"""
    try:
        if sys.platform.startswith("linux"):
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
            return None
        if sys.platform == "darwin":
            r = subprocess.run(["/bin/ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
            v = r.stdout.strip()
            return int(v) * 1024 if v.isdigit() else None
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            h = ctypes.windll.kernel32.OpenProcess(0x1000 | 0x0010, False, pid)
            if not h:
                return None
            try:
                c = PMC()
                c.cb = ctypes.sizeof(PMC)
                if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
                    return int(c.PagefileUsage or c.WorkingSetSize)
            finally:
                ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return None
    return None


def _fmt_mem(b: int) -> str:
    return f"{b / 1024 ** 3:g} GB" if b >= 1024 ** 3 else f"{b // 1024 ** 2} MB"


def _write_inputs(tdir: Path, inputs: List[Tuple[str, Dict[str, Any]]]) -> List[Dict[str, Any]]:
    import numpy as np
    (tdir / "in").mkdir()
    meta = []
    for i, (name, cols) in enumerate(inputs):
        cm = []
        for j, (cname, col) in enumerate(cols.items()):
            fn = f"{i}_{j}.npy"
            if isinstance(col, np.ndarray):
                np.save(tdir / "in" / fn, np.asarray(col, dtype=float), allow_pickle=False)
                cm.append({"name": str(cname), "kind": "num", "file": fn})
            else:
                arr = np.array([str(s) for s in col], dtype=np.str_)
                np.save(tdir / "in" / fn, arr, allow_pickle=False)
                cm.append({"name": str(cname), "kind": "text", "file": fn})
        meta.append({"name": str(name), "columns": cm})
    return meta


def run(code: str, inputs: List[Tuple[str, Dict[str, Any]]], limits: Optional[Dict[str, Any]] = None,
        _skip_check: bool = False) -> Dict[str, Any]:
    """运行一段代码。inputs：[(数据集名称, {列名: 数组或列表})]。返回
    {ok, outputs: [{name, columns}], printed, result, errors, seconds, isolation: {...}}。出错时 ok 为 False、errors 写原因。
    _skip_check 只给测试用：跳过静态检查，看子进程里的第二道防线挡不挡得住。"""
    errs = [] if _skip_check else check_code(code)
    if errs:
        return {"ok": False, "errors": errs, "stage": "check", "outputs": [], "printed": "", "result": None}
    cells = sum(len(c) for _, cols in inputs for c in cols.values())
    if cells > MAX_IN_CELLS:
        return {"ok": False, "errors": [f"输入数据太大（约 {cells / 1e6:.1f} 百万格，上限 {MAX_IN_CELLS / 1e6:.0f} 百万格）；请只选需要的数据集"],
                "stage": "check", "outputs": [], "printed": "", "result": None}
    lim = dict(LIMITS)
    lim.update(limits or {})
    with tempfile.TemporaryDirectory(prefix="spc-datacode-") as tmp:
        tdir = Path(tmp)
        meta = _write_inputs(tdir, inputs)
        task = {"code": code, "inputs": meta, "limits": lim}
        (tdir / "task.json").write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
        cmd = _command(tmp)
        if cmd is None:
            return _unavailable()
        use_sb = _os_sandbox_works()
        full = (["/usr/bin/sandbox-exec", "-p", _mac_profile(tmp)] if use_sb else []) + cmd
        res = _spawn(full, tdir, lim)
        res.pop("not_started", None)
        res["isolation"] = {"process": True, "os_sandbox": bool(use_sb), "posix_limits": os.name != "nt", "audit_hook": True}
        return res


def _unavailable() -> Dict[str, Any]:
    return {"ok": False, "stage": "start", "outputs": [], "printed": "", "result": None,
            "errors": ["这台电脑上没能启动单独的进程来运行代码。为了安全，控制台不会在自己的进程里直接运行代码。"
                       "请关掉控制台重新打开后再试；仍不行时请把 desktop.log 发给开发者。"]}


def _spawn(cmd: List[str], tdir: Path, lim: Dict[str, Any]) -> Dict[str, Any]:
    kw: Dict[str, Any] = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    t0 = time.monotonic()
    # 子进程的标准错误写进临时文件（不用管道：管道写满会把子进程卡住，看起来像超时；文件大小受 RLIMIT_FSIZE 限制）
    err_path = tdir / "stderr.txt"
    try:
        with open(err_path, "wb") as err_f:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err_f,
                                    env=_env(), cwd=str(tdir), **kw)
    except OSError:
        return {**_unavailable(), "not_started": True}
    killed = None
    mem = int(lim["mem_bytes"])
    while True:
        try:
            proc.wait(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            pass
        if time.monotonic() - t0 > float(lim["wall_seconds"]):
            killed = "time"
        else:
            rss = _rss_bytes(proc.pid)
            if rss is not None and rss > mem:
                killed = "mem"
        if killed:
            proc.kill()
            proc.wait()
            break
    try:
        with open(err_path, "rb") as f:
            f.seek(max(0, err_path.stat().st_size - 3000))
            err = f.read().decode("utf-8", "replace")
    except OSError:
        err = ""
    secs = round(time.monotonic() - t0, 2)
    started = (tdir / "ready").exists()
    if killed == "time":
        return {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None, "seconds": secs,
                "errors": [f"代码运行超过 {int(lim['wall_seconds'])} 秒，已经中止。请减少循环，改用 numpy 的向量运算。"]}
    if killed == "mem":
        return {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None, "seconds": secs,
                "errors": [f"代码占用的内存超过 {_fmt_mem(mem)}，已经中止。请减小数组，或分块处理。"]}
    if not started:
        res = {**_unavailable(), "not_started": True, "seconds": secs}
        if err.strip():
            res["detail"] = err.strip()[-600:]
        return res
    out = tdir / "out.json"
    try:
        if out.is_file() and out.stat().st_size > 60 * 1024 * 1024:
            return {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None, "seconds": secs,
                    "errors": ["代码交回的结果太大"]}
        raw = out.read_bytes() if out.is_file() else b""
    except OSError:
        raw = b""
    if not raw:
        import signal
        rc = proc.returncode
        if rc in (-getattr(signal, "SIGXCPU", 24), -getattr(signal, "SIGKILL", 9)) and os.name != "nt":
            msg = (f"代码用掉的 CPU 时间超过 {int(lim['cpu_seconds'])} 秒，已经中止。请减少循环，改用 numpy 的向量运算。")
        else:
            msg = "代码运行时进程意外结束（可能占用内存或 CPU 时间太多）。"
        bad = {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None, "seconds": secs, "errors": [msg]}
        # 技术细节（退出码和子进程最后输出的几行），便于查原因；页面上折叠显示
        bad["detail"] = (f"退出码 {rc}" + (f"\n{err.strip()[-1500:]}" if err.strip() else ""))
        return bad
    if len(raw) > 60 * 1024 * 1024:
        return {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None, "seconds": secs,
                "errors": ["代码交回的结果太大"]}
    try:
        res = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None, "seconds": secs,
                "errors": ["代码交回的结果读不出来"]}
    res = _validate_out(res)
    res["seconds"] = secs
    return res


def _validate_out(res: Any) -> Dict[str, Any]:
    """子进程交回的东西不可信：逐项检查类型、长度和大小，不合格的说明原因。"""
    import numpy as np
    bad = {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None}
    if not isinstance(res, dict):
        return {**bad, "errors": ["代码交回的结果格式不对"]}
    printed = res.get("printed") if isinstance(res.get("printed"), str) else ""
    printed = printed[:MAX_PRINT]
    errors = [str(e)[:2000] for e in res.get("errors") or [] if isinstance(e, (str, int, float))][:20]
    if not res.get("ok"):
        return {**bad, "printed": printed, "errors": errors or ["代码运行出错"], "traceback": str(res.get("traceback") or "")[-3000:]}
    outs = []
    total = 0
    for o in (res.get("outputs") or [])[:MAX_OUTPUTS]:
        if not isinstance(o, dict) or not isinstance(o.get("columns"), list):
            return {**bad, "printed": printed, "errors": ["save_dataset 交回的结果格式不对"]}
        name = str(o.get("name") or "代码结果")[:80]
        cols: Dict[str, Any] = {}
        n = None
        for c in o["columns"][:500]:
            if not isinstance(c, dict) or not isinstance(c.get("values"), list):
                return {**bad, "printed": printed, "errors": ["save_dataset 交回的列格式不对"]}
            vals = c["values"]
            if n is None:
                n = len(vals)
            if len(vals) != n:
                return {**bad, "printed": printed, "errors": [f"「{name}」各列长度不一致"]}
            total += len(vals)
            if total > MAX_OUT_CELLS:
                return {**bad, "printed": printed, "errors": [f"结果太大（上限 {MAX_OUT_CELLS / 1e6:.0f} 百万格）"]}
            cname = str(c.get("name") or f"列{len(cols) + 1}")[:80]
            if c.get("kind") == "num":
                try:
                    arr = np.array([np.nan if v is None else float(v) for v in vals], dtype=float)
                except (TypeError, ValueError):
                    return {**bad, "printed": printed, "errors": [f"「{name}」的列「{cname}」不是数字"]}
                cols[cname] = arr
            else:
                cols[cname] = [str(v)[:500] for v in vals]
        if not cols or not n:
            return {**bad, "printed": printed, "errors": [f"「{name}」没有列或没有行"]}
        outs.append({"name": name, "columns": cols})
    result = res.get("result")
    try:
        result = json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False)) if result is not None else None
        if result is not None and len(json.dumps(result, ensure_ascii=False)) > 20000:
            result = {"提示": "result 太大，没有交回"}
    except (TypeError, ValueError):
        result = {"提示": "result 里有不能交回的值（只收数字、文字、布尔和它们的列表 / 字典）"}
    return {"ok": True, "outputs": outs, "printed": printed, "result": result,
            "warnings": [str(w)[:500] for w in res.get("warnings") or []][:20], "errors": []}


def child_main(argv: Optional[List[str]] = None) -> int:
    """子进程入口（兼容旧的调用方式）：真正的实现在 datacode_child.py。"""
    from . import datacode_child
    return datacode_child.main(argv)
