"""在受限的子进程里运行“用代码处理数据”的 Python 代码（数据中心的代码框、AI 助手的 run_data_code）。

用途：现成功能做不到的数据整理（例如按复杂规则清洗、重排、派生新列、拼接、分组汇总），用几行 numpy 代码做完，
结果存成新的数据集，再交给控制台核对过的控制图、校准和 ARL 功能。这里的代码**只处理数据**，不替代那些算法。

代码里能用的东西
- data：{数据集名称: 表}；表是 {列名: numpy 数组（数值列，缺失为 nan）或字符串列表（文字列）}。也可以用 data[0]、data[1] 按顺序取。
- np（numpy）、math、statistics、datetime、re、json、random、itertools、collections、functools、bisect、heapq、
  decimal、fractions、string、operator 这些模块（也可以 import 它们）。
- save_dataset(名称, {列名: 数组或列表})：把结果存成新数据集（最多 MAX_OUTPUTS 份；各列一样长）。
- print(...)：打印的文字会显示在页面上（最多 MAX_PRINT 字）。
- result = {...}：想另外交回几个数（例如行数、均值），放进名为 result 的字典（只收数字、文字、布尔和它们的列表）。

为什么安全（几层，任何一层挡住都不运行 / 中止）
1. 静态检查（check_code）：只能 import 上面这些模块；不能用 open、exec、eval、compile、__import__、getattr、
   globals 等；不能访问双下划线属性和 f_back、gi_frame、tb_frame 这类能摸到解释器内部的属性；不能用 numpy 的读写文件函数。
2. 运行时：代码在单独的子进程里跑（程序自己再启动一份，见 desktop/app.py 的 --datacode-child），
   - 环境变量只留几项基础变量（没有任何 API 密钥），工作目录是空的临时目录；
   - 输入数据先读进内存，之后装上审计钩子（sys.addaudithook，装上就不能卸）：打开文件、列目录、网络、
     启动进程、ctypes、再编译 / 执行别的代码、导入名单外的模块，一律当场报错；
   - 内建函数换成去掉 open、__import__ 等的一份；
   - POSIX 上另限 CPU 时间、内存（RLIMIT_AS；macOS 上不一定生效，父进程另外按实际内存轮询）、
     写文件大小、不能再开进程（RLIMIT_NPROC=0）、不写 core 文件；
   - macOS 上能用系统的 sandbox-exec 时再套一层：不能联网、不能写临时目录以外的文件、不能读用户主目录里别的文件；
   - 父进程限总时间，超时或内存超限就结束子进程。
3. 结果只用 JSON 交回（不用 pickle），父进程再检查列数、行数、类型和大小。
原数据集不会被改：子进程拿到的是副本，结果一律存成新的数据集。

    python -E datacode.py 工作目录      # 子进程入口：读 工作目录/task.json 和 in/*.npy，把结果写到 工作目录/out.json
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

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[2]
FROZEN_FLAG = "--datacode-child"
CHILD_ENV = "SPC_LAB_DATACODE_CHILD"

ALLOWED_MODULES = ("numpy", "math", "statistics", "datetime", "re", "json", "random", "itertools", "collections",
                   "functools", "bisect", "heapq", "decimal", "fractions", "string", "operator", "cmath", "textwrap")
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
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("__") \
                and node.value.endswith("__"):
            errors.append(f"第 {line} 行：不允许用双下划线的名字做字符串")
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
    return "\n".join(rules)


def _mac_sandbox() -> Optional[str]:
    if sys.platform != "darwin" or os.environ.get("SPC_LAB_DATACODE_NO_OS_SANDBOX") == "1":
        return None
    p = "/usr/bin/sandbox-exec"
    return p if os.path.exists(p) else None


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
        sb = _mac_sandbox()
        tries = [True, False] if sb else [False]
        last: Dict[str, Any] = _unavailable()
        for use_sb in tries:
            full = (["/usr/bin/sandbox-exec", "-p", _mac_profile(tmp)] if use_sb else []) + cmd
            res = _spawn(full, tdir, lim)
            if res.get("not_started") and use_sb:
                last = res
                continue            # 系统沙箱启动不了（少见）：只用程序内的限制再试一次，结果里写明
            res["isolation"] = {"process": True, "os_sandbox": bool(use_sb),
                                "posix_limits": os.name != "nt", "audit_hook": True}
            res.pop("not_started", None)
            return res
        return last


def _unavailable() -> Dict[str, Any]:
    return {"ok": False, "stage": "start", "outputs": [], "printed": "", "result": None,
            "errors": ["这台电脑上没能启动单独的进程来运行代码。为了安全，控制台不会在自己的进程里直接运行代码。"
                       "请关掉控制台重新打开后再试；仍不行时请把 desktop.log 发给开发者。"]}


def _spawn(cmd: List[str], tdir: Path, lim: Dict[str, Any]) -> Dict[str, Any]:
    kw: Dict[str, Any] = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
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
    err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")[-3000:]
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
        return {"ok": False, "stage": "run", "outputs": [], "printed": "", "result": None, "seconds": secs, "errors": [msg]}
    if len(raw) > 200 * 1024 * 1024:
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


# ---------------------------------------------------------------------------- 子进程
# 先导入好（numpy 的子模块第一次用到时才导入，要读文件）
PRELOAD = ("numpy.random", "numpy.linalg", "numpy.fft", "numpy.polynomial", "numpy.ma", "numpy.char", "numpy.exceptions",
           "_strptime", "encodings.idna", "encodings.utf_8", "unicodedata")

_SAFE_BUILTINS = ("abs", "all", "any", "ascii", "bin", "bool", "bytes", "callable", "chr", "complex", "dict", "divmod",
                  "enumerate", "filter", "float", "format", "frozenset", "hasattr", "hash", "hex", "int", "isinstance",
                  "issubclass", "iter", "len", "list", "map", "max", "min", "next", "oct", "ord", "pow", "range",
                  "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum", "tuple", "zip",
                  "ArithmeticError", "AssertionError", "AttributeError", "Exception", "IndexError", "KeyError",
                  "LookupError", "OverflowError", "RuntimeError", "StopIteration", "TypeError", "ValueError",
                  "ZeroDivisionError", "NameError", "NotImplementedError", "True", "False", "None")

_BLOCK_PREFIX = ("open", "os.", "subprocess.", "socket.", "ctypes.", "shutil.", "glob.", "marshal.", "pickle.",
                 "urllib.", "http.", "ftplib.", "smtplib.", "poplib.", "imaplib.", "nntplib.", "telnetlib.", "webbrowser.",
                 "sqlite3.", "winreg.", "msvcrt.", "_winapi.", "signal.", "resource.", "syslog.", "fcntl.", "mmap.",
                 "code.__new__", "function.__new__", "sys.settrace", "sys.setprofile", "sys.addaudithook",
                 "sys.remote_exec", "cpython.", "builtins.input", "gc.get_", "tempfile.", "pty.", "select.",
                 "threading.settrace", "zipimport.", "import.", "_posixsubprocess.", "posix.", "nt.", "ensurepip.",
                 "setopencodehook")


def _limits(lim: Dict[str, Any]) -> None:
    try:
        import resource
    except ImportError:          # Windows：靠父进程的总时间和内存轮询
        return

    def one(what: str, soft: int, hard: Optional[int] = None) -> None:
        r = getattr(resource, what, None)
        if r is None:
            return
        try:
            _, old = resource.getrlimit(r)
            hard2 = soft if hard is None else hard
            if old != resource.RLIM_INFINITY:
                soft, hard2 = min(soft, old), min(hard2, old)
            resource.setrlimit(r, (soft, hard2))
        except (ValueError, OSError):
            pass

    cpu = max(1, int(lim.get("cpu_seconds", 60)))
    one("RLIMIT_CPU", cpu, cpu + 2)
    one("RLIMIT_AS", int(lim.get("mem_bytes", 2 * 1024 ** 3)))
    one("RLIMIT_FSIZE", 256 * 1024 ** 2)
    one("RLIMIT_CORE", 0)
    one("RLIMIT_NPROC", 0)


class _Cap:
    def __init__(self):
        self.parts: List[str] = []
        self.n = 0
        self.cut = False

    def write(self, s: str) -> None:
        if self.n >= MAX_PRINT:
            self.cut = True
            return
        s = str(s)[: MAX_PRINT - self.n]
        self.parts.append(s)
        self.n += len(s)

    def text(self) -> str:
        t = "".join(self.parts)
        return t + ("\n……（打印的文字太长，后面的没有显示）" if self.cut else "")


def _to_col(v: Any, np) -> Tuple[str, List[Any]]:
    if isinstance(v, np.ndarray):
        a = v
    else:
        a = np.asarray(list(v) if not isinstance(v, (str, bytes)) else [v], dtype=object)
        try:
            a = a.astype(float)
        except (TypeError, ValueError):
            pass
    if a.ndim != 1:
        a = a.reshape(-1)
    if a.dtype.kind in "biuf":
        f = a.astype(float)
        return "num", [None if not np.isfinite(x) else float(x) for x in f]
    if a.dtype.kind == "M":          # numpy 日期时间：写成 ISO 文字
        return "text", [("" if str(x) == "NaT" else str(x)) for x in a]
    return "text", ["" if x is None else str(x) for x in a.tolist()]


def child_main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    work = Path(argv[0] if argv else ".").resolve()
    task = json.loads((work / "task.json").read_text(encoding="utf-8"))
    os.environ[CHILD_ENV] = "1"
    if str(ROOT) not in sys.path and (ROOT / "spc_lab").is_dir():
        sys.path.insert(0, str(ROOT))
    import importlib
    import traceback
    import warnings
    import numpy as np
    mods = {}
    for m in ALLOWED_MODULES + PRELOAD:
        try:
            mi = importlib.import_module(m)
            if m in ALLOWED_MODULES:
                mods[m] = mi
        except ImportError:
            pass
    # 有的模块第一次用到某个功能时才去读文件（例如 strptime、numpy 的子模块）：先用一次，装上审计钩子以后就不用再读
    try:
        import datetime as _dt
        _dt.datetime.strptime("2026-01-02 03:04:05", "%Y-%m-%d %H:%M:%S")
        _dt.datetime.fromisoformat("2026-01-02T03:04:05+08:00")
        np.datetime64("2026-01-02T03:04") - np.datetime64("2026-01-01")
        np.random.default_rng(0).normal(size=3)
        np.linalg.inv(np.eye(2)); np.fft.rfft(np.ones(4)); np.polynomial.polynomial.polyfit([0, 1, 2], [0, 1, 2], 1)
        np.percentile([1.0, 2.0], 50); np.nanmean([1.0]); np.unique(np.array(["a"])); np.char.upper(np.array(["a"]))
        import re as _re
        _re.compile(r"\d+(?P<x>[a-z])\s*$", _re.I).findall("1a")
        import statistics as _st
        _st.median([1, 2]); _st.stdev([1.0, 2.0, 3.0])
        import decimal as _dec
        _dec.Decimal("1.1") + 1
        "{:.3f}".format(1.5); f"{1.5:,.2f}"; json.dumps({"a": [1.5]}); json.loads("[1]")
    except Exception:
        pass
    warnings_: List[str] = []

    def _showwarning(message, category, filename, lineno, file=None, line=None):
        if len(warnings_) < 20:
            warnings_.append(f"{getattr(category, '__name__', '警告')}: {message}"[:300])

    warnings.showwarning = _showwarning
    warnings.simplefilter("default")
    # 先把输入读进内存、把结果文件打开好：装上审计钩子以后就不能再开文件了
    tables: "Dict[str, Dict[str, Any]]" = {}
    order: List[str] = []
    for t in task["inputs"]:
        cols = {}
        for c in t["columns"]:
            arr = np.load(work / "in" / c["file"], allow_pickle=False)
            cols[c["name"]] = arr.astype(float) if c["kind"] == "num" else [str(x) for x in arr.tolist()]
        name = t["name"]
        while name in tables:
            name += "_"
        tables[name] = cols
        order.append(name)
    out_f = open(work / "out.json", "w", encoding="utf-8")
    (work / "ready").write_text("1", encoding="utf-8")
    cap = _Cap()
    saved: List[Dict[str, Any]] = []

    class Data(dict):
        """data["名称"] 或 data[0]。"""

        def __getitem__(self, k):
            if isinstance(k, int) and not isinstance(k, bool):
                if not -len(order) <= k < len(order):
                    raise KeyError(f"只有 {len(order)} 份输入数据（data[0] … data[{len(order) - 1}]）")
                k = order[k]
            if k not in self.keys():
                raise KeyError(f"没有名为「{k}」的输入数据；有：{'、'.join(order)}")
            return dict.__getitem__(self, k)

    def save_dataset(name, columns):
        if len(saved) >= MAX_OUTPUTS:
            raise ValueError(f"一次最多存 {MAX_OUTPUTS} 份新数据集")
        if not isinstance(columns, dict) or not columns:
            raise ValueError("save_dataset 的第二个参数须是 {列名: 数组或列表}，至少一列")
        cols = []
        n = None
        for k, v in columns.items():
            kind, vals = _to_col(v, np)
            if n is None:
                n = len(vals)
            if len(vals) != n:
                raise ValueError(f"save_dataset：列「{k}」有 {len(vals)} 行，和前面的列（{n} 行）不一样长")
            cols.append({"name": str(k), "kind": kind, "values": vals})
        if not n:
            raise ValueError("save_dataset：结果没有行")
        saved.append({"name": str(name), "columns": cols})

    def _print(*a, sep=" ", end="\n", **_):
        cap.write(sep.join(str(x) for x in a) + end)

    real_import = __import__

    def _import(name, globals=None, locals=None, fromlist=(), level=0):
        if not level and name in PRELOAD and name in sys.modules:
            return real_import(name, globals, locals, fromlist, level)   # 允许的模块自己在函数里导入的（例如 strptime）
        if level or name.split(".")[0] not in ALLOWED_MODULES:
            raise ImportError(f"不允许 import {name}")
        return real_import(name, globals, locals, fromlist, level)

    import builtins as B
    safe = {k: getattr(B, k) for k in _SAFE_BUILTINS if hasattr(B, k)}
    safe.update({"print": _print, "__import__": _import, "__build_class__": B.__build_class__})
    env = {"__builtins__": safe, "__name__": "代码", "data": Data((k, tables[k]) for k in order), "np": np,
           "save_dataset": save_dataset, "result": None}
    env.update({k: v for k, v in mods.items() if k != "numpy"})
    compiled = compile(task["code"], "<代码>", "exec")
    _limits(task.get("limits") or {})

    state = {"exec": 0}

    def hook(event, args):
        if event == "exec":
            state["exec"] += 1
            if state["exec"] > 1:
                raise RuntimeError("不允许再执行别的代码")
            return
        if event == "compile" and state["exec"] >= 1:
            raise RuntimeError("不允许编译别的代码")
        if event == "import":
            m = str(args[0] if args else "")
            if m.split(".")[0] not in ALLOWED_MODULES and m not in sys.modules:
                raise RuntimeError(f"不允许 import {m}")
            return
        for p in _BLOCK_PREFIX:
            if event == p or event.startswith(p):
                raise RuntimeError(f"代码不能做这件事（{event}）：只能处理传进来的数据")

    sys.addaudithook(hook)
    res: Dict[str, Any]
    try:
        exec(compiled, env)
        r = env.get("result")
        res = {"ok": True, "outputs": saved, "printed": cap.text(), "result": r, "warnings": warnings_}
        try:
            json.dumps(r, allow_nan=False)
        except (TypeError, ValueError):
            res["result"] = None
            res["warnings"].append("result 里有不能交回的值（只收数字、文字、布尔和它们的列表 / 字典），没有交回")
    except MemoryError:
        res = {"ok": False, "errors": ["代码占用内存太多"], "printed": cap.text()}
    except BaseException as e:   # noqa: BLE001 —— 代码里的任何错误都交回说明
        # 不用 traceback.format_*：它们会去读源文件（审计钩子会拦）；行号从回溯里取，那一行的文字从代码原文里取
        src = task["code"].splitlines()
        frames = traceback.StackSummary.extract(traceback.walk_tb(e.__traceback__), lookup_lines=False)
        lines = [f.lineno for f in frames if f.filename == "<代码>" and f.lineno]
        line = lines[-1] if lines else None
        where = f"第 {line} 行：" if line else ""
        tb_txt = "\n".join(f"第 {n} 行：{src[n - 1].strip() if 0 < n <= len(src) else ''}" for n in lines[-8:])
        try:
            msg = str(e)
        except Exception:   # noqa: BLE001
            msg = ""
        res = {"ok": False, "errors": [f"{where}{type(e).__name__}: {msg}"[:1500]], "printed": cap.text(),
               "traceback": tb_txt[-2000:], "warnings": warnings_}
    try:
        text = json.dumps(res, ensure_ascii=False, allow_nan=False, default=str)
    except (TypeError, ValueError):
        text = json.dumps({"ok": False, "errors": ["结果里有不能交回的值"], "printed": cap.text()}, ensure_ascii=False)
    out_f.write(text)
    out_f.flush()
    out_f.close()
    os._exit(0)      # 不再跑解释器的收尾（收尾时会开文件，审计钩子会拦）


if __name__ == "__main__":
    sys.exit(child_main())
