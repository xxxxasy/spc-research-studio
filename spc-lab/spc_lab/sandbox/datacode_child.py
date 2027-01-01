"""“用代码处理数据”的子进程（由 datacode.py 启动；安装包里是程序自己带 --datacode-child 启动）。

这里只假定一件事：**运行的代码是不可信的**，Python 层面的名单迟早会被绕过（例如通过拼字符串再取属性拿到模块内部的对象），
所以真正挡住危险操作的是装上以后就卸不掉的审计钩子（sys.addaudithook）和操作系统的限制（rlimit、macOS 的 sandbox-exec），
并且审计钩子的判断**不依赖任何运行时能被改动的东西**：
- 钩子只用写死在函数体里的常量（元组、frozenset），不查任何全局变量或内建函数（改了 builtins 也影响不到它）；
- 不再放行任何 exec / compile：用户代码在装钩子之前编译好，装上之后以函数调用的方式运行，所以这两种事件一律拒绝；
- 替换函数的 __code__ 等会触发 object.__setattr__ 事件，钩子拒绝改这些属性（钩子自己也就改不了）；
- 没有写在放行名单里的事件一律拒绝（打开文件、列目录、网络、启动进程、ctypes、mmap、信号、再加审计钩子……）。
另外：
- 装钩子之前把 subprocess、_posixsubprocess、socket、ctypes 这类模块从 sys.modules 里去掉并清空（有的 C 函数没有审计事件），
  之后再导入会触发 import 事件，被钩子拒绝；
- 交给代码的几个帮手函数（save_dataset、print 等）在一个单独的小命名空间里定义，它们的 __globals__ 里只有 numpy 和结果列表；
- 结果文件在装钩子之前就打开好；写完用 os._exit 直接退出（不跑解释器收尾，收尾时会开文件）。
"""
from __future__ import annotations

import json
import os
import sys

# 先导入好的模块（第一次用到某些功能时才去读文件的，也在这里先用一次）
ALLOWED_MODULES = ("numpy", "math", "statistics", "datetime", "re", "json", "random", "itertools", "collections",
                   "functools", "bisect", "heapq", "decimal", "fractions", "cmath", "textwrap")
PRELOAD = ("numpy.random", "numpy.linalg", "numpy.fft", "numpy.polynomial", "numpy.ma", "numpy.char", "numpy.exceptions",
           "_strptime", "encodings.idna", "encodings.utf_8", "unicodedata", "warnings")
# 这些模块里有能直接启动进程、联网、调 C 函数的东西（有的没有审计事件）：装钩子之前去掉并清空
PURGE = ("subprocess", "_posixsubprocess", "socket", "_socket", "ssl", "_ssl", "ctypes", "_ctypes", "mmap", "pty", "fcntl",
         "termios", "multiprocessing", "_multiprocessing", "_winapi", "msvcrt", "winreg", "_overlapped", "asyncio",
         "selectors", "select", "http", "urllib", "ftplib", "smtplib", "webbrowser", "sqlite3", "_sqlite3", "shutil",
         "tempfile", "pathlib", "glob", "importlib.util", "zipimport", "resource", "signal", "_signal", "faulthandler",
         "pickle", "_pickle", "marshal", "code", "codeop", "pdb", "inspect", "gc")

# 这些模块的内容也清掉（其余的只从 sys.modules 里拿走）
CLEAR = frozenset(("subprocess", "_posixsubprocess", "socket", "_socket", "ssl", "_ssl", "ctypes", "_ctypes", "mmap",
                   "pty", "fcntl", "termios", "multiprocessing", "_multiprocessing", "_winapi", "msvcrt", "winreg",
                   "_overlapped", "asyncio", "selectors", "select", "http", "urllib", "ftplib", "smtplib", "webbrowser",
                   "sqlite3", "_sqlite3", "shutil", "tempfile", "glob", "pdb", "code", "codeop"))

HELPERS = r'''
class _Data(dict):
    def __getitem__(self, k):
        if isinstance(k, int) and not isinstance(k, bool):
            if not -len(_order) <= k < len(_order):
                raise KeyError(f"只有 {len(_order)} 份输入数据（data[0] … data[{len(_order) - 1}]）")
            k = _order[k]
        if k not in self.keys():
            raise KeyError(f"没有名为「{k}」的输入数据；有：{'、'.join(_order)}")
        return dict.__getitem__(self, k)


def _col(v):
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
    if a.dtype.kind == "M":
        return "text", [("" if str(x) == "NaT" else str(x)) for x in a]
    return "text", ["" if x is None else str(x) for x in a.tolist()]


def save_dataset(name, columns):
    if len(_saved) >= _MAX_OUTPUTS:
        raise ValueError(f"一次最多存 {_MAX_OUTPUTS} 份新数据集")
    if not isinstance(columns, dict) or not columns:
        raise ValueError("save_dataset 的第二个参数须是 {列名: 数组或列表}，至少一列")
    cols = []
    n = None
    for k, v in columns.items():
        kind, vals = _col(v)
        if n is None:
            n = len(vals)
        if len(vals) != n:
            raise ValueError(f"save_dataset：列「{k}」有 {len(vals)} 行，和前面的列（{n} 行）不一样长")
        cols.append({"name": str(k), "kind": kind, "values": vals})
    if not n:
        raise ValueError("save_dataset：结果没有行")
    _saved.append({"name": str(name), "columns": cols})


def print(*a, sep=" ", end="\n", **_):
    s = sep.join(str(x) for x in a) + end
    if _cap[0] >= _MAX_PRINT:
        _cap[2] = True
        return
    s = s[: _MAX_PRINT - _cap[0]]
    _cap[1].append(s)
    _cap[0] += len(s)


def _import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name.split(".")[0] not in _ALLOWED:
        if not (name in _PRELOAD):
            raise ImportError(f"不允许 import {name}")
    return _real_import(name, globals, locals, fromlist, level)
'''

SAFE_BUILTINS = ("abs", "all", "any", "ascii", "bin", "bool", "bytes", "callable", "chr", "complex", "dict", "divmod",
                 "enumerate", "filter", "float", "format", "frozenset", "hasattr", "hash", "hex", "int", "isinstance",
                 "issubclass", "iter", "len", "list", "map", "max", "min", "next", "oct", "ord", "pow", "range",
                 "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum", "tuple", "zip",
                 "ArithmeticError", "AssertionError", "AttributeError", "Exception", "IndexError", "KeyError",
                 "LookupError", "OverflowError", "RuntimeError", "StopIteration", "TypeError", "ValueError",
                 "ZeroDivisionError", "NameError", "NotImplementedError", "ImportError", "True", "False", "None")


def _audit(event, args):
    """审计钩子。只用常量和参数本身（不查全局变量、不调内建函数），运行的代码改不了它的判断。"""
    if event in ("object.__getattr__", "builtins.id", "sys._getframemodulename", "array.__new__"):
        return
    if event == "object.__setattr__" or event == "object.__delattr__":
        if args[1] in ("__code__", "__globals__", "__closure__", "__defaults__", "__kwdefaults__", "__builtins__",
                       "__dict__", "__class__", "__bases__", "__mro__", "__getattribute__", "__setattr__"):
            raise RuntimeError("代码不能改函数或类的内部属性：" + args[1])
        return
    if event == "import":
        m = args[0]
        top = m.partition(".")[0]
        if top in ("numpy", "math", "statistics", "datetime", "re", "json", "random", "itertools", "collections",
                   "functools", "bisect", "heapq", "decimal", "fractions", "cmath", "textwrap", "_strptime",
                   "encodings", "unicodedata", "_decimal", "_pydecimal", "_datetime", "_pydatetime", "_statistics",
                   "_random", "_bisect", "_heapq", "_json", "_collections", "_functools", "_sre", "re._compiler",
                   "_operator", "operator", "keyword", "reprlib", "numbers", "copyreg"):
            return
        raise RuntimeError("代码不能做这件事（导入 " + m + "）：只能处理传进来的数据")
    raise RuntimeError("代码不能做这件事（" + event + "）：只能处理传进来的数据")


def _warm(np) -> None:
    """装钩子之前把常用功能都用一次：有的模块第一次用到时才去读文件（这之后再读就会被钩子拒绝）。"""
    import datetime as _dt
    import decimal as _dec
    import fractions as _fr
    import re as _re
    import statistics as _st
    import collections as _co
    import functools as _ft
    import itertools as _it
    import random as _rd
    import textwrap as _tw
    import heapq as _hq
    import bisect as _bs
    import cmath as _cm
    import math as _m
    import warnings as _w
    with _w.catch_warnings():
        _w.simplefilter("ignore")
        x = np.random.default_rng(1).normal(size=200)
        y = np.convolve(x, np.ones(5) / 5, "same")
        z = np.linalg.inv(np.cov(np.vstack([x, y])))
        np.linalg.eigh(z); np.linalg.svd(np.ones((5, 3))); np.linalg.lstsq(np.ones((4, 2)), np.ones(4), rcond=None)
        np.percentile(x, [5, 50]); np.quantile(x, 0.3); np.median(x); np.nanmean(np.array([np.nan])); np.nanstd(x)
        np.histogram(x, bins=20); np.polyfit(np.arange(10), np.arange(10.0) ** 2, 2); np.interp(1.5, [1, 2], [3, 4])
        np.polynomial.polynomial.polyfit([0, 1, 2], [0, 1, 2], 1); np.fft.rfft(x); np.fft.fft(x)
        a = np.array(["2026-01-01T00:00", "2026-01-01T01:00"], dtype="datetime64[m]")
        (a[1] - a[0]).astype("timedelta64[s]").astype(int); np.datetime64("2026-01-02") - np.datetime64("2026-01-01")
        np.char.strip(np.array([" a "])); np.char.upper(np.array(["a"])); np.unique(np.array(["b", "a"]), return_counts=True)
        np.ma.masked_invalid(np.array([1, np.nan])).mean(); np.corrcoef(x, y); np.einsum("i,i", x, y); np.isin([1, 2], [2])
        np.lexsort((x, y)); np.searchsorted(np.sort(x), 0.1); np.round(x, 2).tolist(); np.array([1, None], dtype=object)
        np.loadtxt  # noqa: B018 —— 只是确认 numpy 完整，不调用
        _st.median([1, 2, 3]); _st.stdev([1.0, 2.0, 3.0]); _st.mean([1, 2]); _st.quantiles([1, 2, 3, 4], n=4)
        _st.correlation([1, 2, 3], [1, 2, 4]); _st.linear_regression([1, 2, 3], [1, 2, 4]); _st.NormalDist(0, 1).cdf(1.0)
        d = _dt.datetime(2026, 1, 1) + _dt.timedelta(hours=3)
        d.isoformat(); d.strftime("%Y-%m-%d %H:%M"); _dt.datetime.fromisoformat("2026-01-02T03:04:05+08:00")
        _dt.datetime.strptime("2026/03/04 05:06", "%Y/%m/%d %H:%M"); _dt.timezone(_dt.timedelta(hours=8))
        _dt.date(2026, 1, 1).weekday(); _dt.datetime.strptime("Mar 4 2026", "%b %d %Y")
        _re.findall(r"\d+", "a1b22"); _re.sub(r"(\w)+", lambda m: m.group(0).upper(), "ab cd")
        _re.compile(r"[A-Z]{2,}\s*(?P<n>\d+)", _re.I | _re.M).search("AB 12"); _re.split(r"[,;]\s*", "a, b;c")
        _dec.Decimal("1.10").quantize(_dec.Decimal("0.1")); _fr.Fraction(3, 4) + 1
        _co.Counter("aab").most_common(1); _co.defaultdict(list)["a"].append(1); _co.OrderedDict(a=1); _co.deque([1], maxlen=3)
        list(_it.groupby(sorted("aabbc"))); list(_it.combinations([1, 2, 3], 2)); _ft.reduce(lambda p, q: p + q, [1, 2])
        _ft.lru_cache()(lambda v: v)(1); _ft.partial(max, 1)(2); _hq.nlargest(2, [1, 5, 3]); _bs.bisect([1, 3], 2)
        _tw.fill("a b c", 3); json.dumps({"a": [1.5, None]}, ensure_ascii=False); json.loads('[1, {"a": 2}]')
        _rd.Random(1).gauss(0, 1); _rd.Random(2).shuffle([1, 2, 3]); _m.fsum([0.1] * 10); _cm.sqrt(-1)
        "{:.3f}".format(1.5); f"{1.5:,.2f}"; "%5.2f" % 1.2; "a,b".split(","); "中文".encode("utf-8").decode("utf-8")
        try:
            np.linalg.inv(np.zeros((2, 2)))
        except Exception as e:   # noqa: BLE001
            repr(e)
        _w.warn("warm")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    work = os.path.abspath(argv[0] if argv else ".")
    with open(os.path.join(work, "task.json"), encoding="utf-8") as f:
        task = json.load(f)
    import importlib
    import traceback
    import types
    import warnings
    import builtins as B
    import numpy as np
    mods = {}
    for m in ALLOWED_MODULES + PRELOAD:
        try:
            mi = importlib.import_module(m)
            if m in ALLOWED_MODULES:
                mods[m] = mi
        except ImportError:
            pass
    try:
        _warm(np)
    except Exception:   # noqa: BLE001 —— 预热失败不影响运行（之后用到时报“不能做这件事”）
        pass
    if task.get("probe"):
        # 启动检查（不运行任何用户代码，和真正运行时一样导入、预热）：父进程用它判断这台电脑上系统沙箱能不能用
        with open(os.path.join(work, "out.json"), "w", encoding="utf-8") as f:
            f.write('{"ok": true, "probe": true}')
        os._exit(0)
    # 输入数据读进内存；结果文件先打开好
    tables = {}
    order = []
    for t in task["inputs"]:
        cols = {}
        for c in t["columns"]:
            arr = np.load(os.path.join(work, "in", c["file"]), allow_pickle=False)
            cols[c["name"]] = arr.astype(float) if c["kind"] == "num" else [str(x) for x in arr.tolist()]
        name = t["name"]
        while name in tables:
            name += "_"
        tables[name] = cols
        order.append(name)
    out_f = open(os.path.join(work, "out.json"), "w", encoding="utf-8")
    with open(os.path.join(work, "ready"), "w") as f:
        f.write("1")
    try:   # 准备运行环境时出任何错都不运行代码，并把原因交回（安装包里出错时没有别的地方能看到）
        lim = task.get("limits") or {}
        src = task["code"]
        # 帮手函数：单独的小命名空间（它们的 __globals__ 里只有这些）
        safe = {k: getattr(B, k) for k in SAFE_BUILTINS if hasattr(B, k)}
        safe["__build_class__"] = B.__build_class__
        hb = dict(safe)
        hb["object"] = object
        hns = {"__builtins__": hb, "__name__": "帮手", "np": np, "_saved": [], "_cap": [0, [], False], "_order": list(order),
               "_MAX_OUTPUTS": int(task.get("max_outputs") or 5), "_MAX_PRINT": int(task.get("max_print") or 20000),
               "_ALLOWED": frozenset(ALLOWED_MODULES), "_PRELOAD": frozenset(PRELOAD), "_real_import": B.__import__}
        exec(compile(HELPERS, "<帮手>", "exec"), hns)
        safe.update({"print": hns["print"], "__import__": hns["_import"], "__build_class__": B.__build_class__})
        env = {"__builtins__": safe, "__name__": "代码", "data": hns["_Data"]((k, tables[k]) for k in order), "np": np,
               "save_dataset": hns["save_dataset"], "result": None}
        env.update({k: v for k, v in mods.items() if k != "numpy"})
        warns = []

        def _showwarning(message, category, filename, lineno, file=None, line=None):
            if len(warns) < 20:
                warns.append(f"{getattr(category, '__name__', '警告')}: {message}"[:300])

        warnings.showwarning = _showwarning
        warnings.simplefilter("default")
        try:
            code = compile(src, "<代码>", "exec")
            fn = types.FunctionType(code, env, "代码")     # 以函数调用的方式运行：不会再有 exec 事件
        except SyntaxError as e:
            out_f.write(json.dumps({"ok": False, "errors": [f"语法错误：第 {e.lineno} 行 {e.msg}"]}, ensure_ascii=False))
            out_f.close()
            os._exit(0)
        # 先设资源上限（要导入 resource），再去掉危险的模块，最后装钩子
        _limits(lim)
        for name in PURGE:
            m = sys.modules.pop(name, None)
            # 联网、开进程、调用 C 函数的模块连内容一起清掉；其余只从 sys.modules 拿走（安装包的导入机制可能还在用它们，
            # 它们能做的事另由钩子挡住）
            if m is not None and name in CLEAR:
                try:
                    m.__dict__.clear()
                except Exception:   # noqa: BLE001
                    pass
        sys.addaudithook(_audit)
    except BaseException as e:   # noqa: BLE001
        try:
            msg = f"{type(e).__name__}: {e}"
        except BaseException:   # noqa: BLE001
            msg = type(e).__name__
        out_f.write(json.dumps({"ok": False, "errors": [f"运行代码的环境没有准备好，代码没有运行（{msg[:300]}）"]},
                               ensure_ascii=False))
        out_f.flush()
        os._exit(0)
    try:
        fn()
        r = env.get("result")
        try:
            json.dumps(r, allow_nan=False)
        except (TypeError, ValueError):
            r = None
            warns.append("result 里有不能交回的值（只收数字、文字、布尔和它们的列表 / 字典），没有交回")
        res = {"ok": True, "outputs": hns["_saved"], "printed": _cap_text(hns["_cap"]), "result": r, "warnings": warns}
    except MemoryError:
        res = {"ok": False, "errors": ["代码占用内存太多"], "printed": _cap_text(hns["_cap"])}
    except BaseException as e:   # noqa: BLE001 —— 代码里的任何错误都交回说明
        lines_src = src.splitlines()
        try:
            frames = traceback.StackSummary.extract(traceback.walk_tb(e.__traceback__), lookup_lines=False)
            lines = [f.lineno for f in frames if f.filename == "<代码>" and f.lineno]
        except BaseException:   # noqa: BLE001
            lines = []
        line = lines[-1] if lines else None
        where = f"第 {line} 行：" if line else ""
        tb_txt = "\n".join(f"第 {n} 行：{lines_src[n - 1].strip() if 0 < n <= len(lines_src) else ''}" for n in lines[-8:])
        try:
            msg = str(e)
        except BaseException:   # noqa: BLE001
            msg = ""
        res = {"ok": False, "errors": [f"{where}{type(e).__name__}: {msg}"[:1500]], "printed": _cap_text(hns["_cap"]),
               "traceback": tb_txt[-2000:], "warnings": warns}
    try:
        text = json.dumps(res, ensure_ascii=False, allow_nan=False, default=str)
    except BaseException:   # noqa: BLE001
        text = json.dumps({"ok": False, "errors": ["结果里有不能交回的值"]}, ensure_ascii=False)
    try:
        out_f.write(text)
        out_f.flush()
    finally:
        os._exit(0)


def _cap_text(cap) -> str:
    return "".join(cap[1]) + ("\n……（打印的文字太长，后面的没有显示）" if cap[2] else "")


def _limits(lim) -> None:
    try:
        import resource
    except ImportError:          # Windows：靠父进程的总时间和内存轮询
        return

    def one(what, soft, hard=None):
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
    one("RLIMIT_FSIZE", 64 * 1024 ** 2)
    one("RLIMIT_CORE", 0)
    one("RLIMIT_NPROC", 0)


if __name__ == "__main__":
    sys.exit(main())
