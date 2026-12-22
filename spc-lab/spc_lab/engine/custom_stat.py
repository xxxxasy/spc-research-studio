"""用户自定义监控统计量（方法论模块）：公式与代码两种写法，编译成和控制图库同一个向量化接口。

统一接口（与 spc_lab.charts.base.Chart 的蒙特卡洛接口一致）
    state = start(n, p, params)                 # n 条路径的初始状态（dict）
    stat  = step(state, x_t, t, params, ctx)    # x_t：单变量 (n,)，多元 (n, p)；返回 (n,) 统计量
报警规则统一为 stat > h（双侧时引擎对统计量取绝对值后再比较）。蒙特卡洛中单变量观测已标准化
（在控均值 0、方差 1），多元观测已减去在控均值，在控协方差 Σ 通过 mahal(v) / white(v) 使用。

一、公式写法（安全编译：先用 ast 解析，按白名单检查每个节点，再编译成 numpy 闭包；绝不对原文 eval/exec）
    param lam = 0.1          # 平滑系数 λ      （可选：在公式里声明参数及默认值，# 后面是说明）
    init z = 0               # 递推变量的初值（缺省为 0）
    z = lam*x + (1-lam)*z_prev
    stat = abs(z)/sqrt(lam/(2-lam))
  - 每行（或用分号分隔）一个赋值 名字 = 表达式，最后必须给出 stat。
  - 名字_prev 表示该变量上一时刻的值（递推）。可用：x（当前观测）、t（时刻，从 1 起）、p（维数）、pi、参数。
  - 函数：abs sqrt exp log tanh sign square sum mean max min norm mahal white clip where。
    sum/mean/max/min 只给一个向量时对各变量求和/平均/最大/最小；给多个参数时 max/min 逐元素比较。
    norm(v) = ‖v‖₂；mahal(v) = vᵀΣ⁻¹v（单变量时为 v²）；white(v) = L⁻¹v（Σ = LLᵀ）。
    x[0]、z[1] 取向量的第几个分量（从 0 起）。比较 a > b 得 0/1，a if 条件 else b 为逐元素选择。

二、代码写法
    def init(n, p, params):          # 可选：返回初始状态 dict
        return {"z": np.zeros(n)}
    def statistic(x, state, params): # 必须：返回 (统计量, 新状态)
        lam = params["lam"]
        z = lam * x + (1 - lam) * state["z"]
        return np.abs(z) / np.sqrt(lam / (2 - lam)), {"z": z}
  - 只提供 np（白名单里的 numpy 函数）、mahal、white 和少量内置函数；state["t"] 是当前时刻，params["p"] 是维数。
  - 先用 ast 检查：不允许 import、while、lambda、类、with/try、推导式、global、以下划线开头的名字或属性、
    open/exec/eval/getattr 等函数；属性只允许 np.<白名单函数> 和数组的少数安全属性；for 只能遍历 range（有总次数上限），
    循环里有计时检查，单步太慢会中止并给出中文提示。
  - 运行时防护：乘方、列表/字符串重复、整数相乘、左移和数组广播都有大小上限；不能递归调用 statistic/init；
    不能建 dtype=object 的数组。
  - 代码写法的“验证（试运行）”放在单独的子进程里做（超时即结束；macOS / Linux 另限内存和 CPU 时间；
    安装包里由程序自己带 --codestat-child 启动，见 spc_lab/sandbox/codestat.py），病态代码在进入控制台进程之前就被拦下；
    子进程启动不了时判为不通过并说明原因，不在控制台进程里直接试运行。
  - 服务器多用户模式（SPC_LAB_MULTIUSER=1）和在线演示（SPC_LAB_DEMO=1）不允许代码写法。
  - 注意：这是一层“便利防护”，帮你在自己电脑上及早发现写错的代码（死循环、误读写文件等），
    不是能抵御恶意代码的安全沙箱。请只运行你自己写的或已经读过的代码。
"""
from __future__ import annotations

import ast
import copy
import math
import os
import re
import time
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

LIMITS = {"text_len": 20000, "params": 10, "statements": 60, "range": 100_000, "array_elems": 10_000_000,
          "call_seconds": 2.0, "seq_elems": 10_000_000, "int_bits": 10_000}
DIRECTIONS = ("upper", "two_sided")
FAMILIES = ("univariate", "multivariate")
KINDS = ("formula", "code")
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")


class CustomStatError(ValueError):
    """自定义统计量写法或运行出错（中文说明，直接显示给用户）。"""


CODE_BLOCKED = ("服务器版和在线演示不能运行“代码”写法的自定义统计量（代码会在服务器上执行）。"
                "请改用“公式”写法，或下载本机版使用代码写法。")


def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in ("1", "true", "yes", "on")


def code_blocked() -> Optional[str]:
    """服务器多用户模式或在线演示时返回不允许代码写法的原因；本机单用户返回 None。"""
    if _truthy(os.environ.get("SPC_LAB_MULTIUSER")) or _truthy(os.environ.get("SPC_LAB_DEMO")):
        return CODE_BLOCKED
    return None


# ====================================================================== 公共：向量/标量的广播
def _align(a, b):
    """单值 (n,) 与向量 (n,p) 运算时把单值扩成 (n,1)。"""
    if isinstance(a, np.ndarray) and isinstance(b, np.ndarray) and a.ndim != b.ndim:
        if a.ndim == 1 and b.ndim == 2:
            a = a[:, None]
        elif a.ndim == 2 and b.ndim == 1:
            b = b[:, None]
    return a, b


def _reduce_last(f, v):
    return f(v, axis=-1) if isinstance(v, np.ndarray) and v.ndim == 2 else v


def _pairwise(f, args):
    out = args[0]
    for a in args[1:]:
        out, a = _align(out, a)
        out = f(out, a)
    return out


class Ctx:
    """在控参数：Sinv = Σ⁻¹，W = L⁻¹（Σ = LLᵀ）。单变量时均为 None（观测已标准化）。"""
    __slots__ = ("Sinv", "W", "p")

    def __init__(self, p: int = 1, cov: Optional[np.ndarray] = None):
        self.p = int(p)
        self.Sinv = self.W = None
        if cov is not None and self.p > 1:
            cov = np.asarray(cov, dtype=float)
            chol = np.linalg.cholesky(cov)
            self.W = np.linalg.inv(chol)
            self.Sinv = self.W.T @ self.W

    def white(self, v):
        v = np.asarray(v, dtype=float)
        if self.W is None or v.ndim < 2:
            return v
        return v @ self.W.T

    def mahal(self, v):
        v = np.asarray(v, dtype=float)
        if self.W is None or v.ndim < 2:
            return v * v
        w = v @ self.W.T
        return np.sum(w * w, axis=1)


# ====================================================================== 公式：解析与检查
FORMULA_FUNCS = {
    "abs": (1, 1), "sqrt": (1, 1), "exp": (1, 1), "log": (1, 1), "tanh": (1, 1), "sign": (1, 1),
    "square": (1, 1), "sum": (1, 1), "mean": (1, 1), "max": (1, 8), "min": (1, 8), "norm": (1, 1),
    "mahal": (1, 1), "white": (1, 1), "clip": (3, 3), "where": (3, 3),
}
FORMULA_CONSTS = {"pi": math.pi}
FORMULA_BUILTIN_NAMES = {"x", "t", "p"} | set(FORMULA_CONSTS)
RESERVED = set(FORMULA_FUNCS) | FORMULA_BUILTIN_NAMES | {"stat", "np", "state", "params", "init", "param"}
_OPS = {ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply, ast.Div: np.divide, ast.Pow: np.power}
_PY_OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
           ast.Div: lambda a, b: a / b, ast.Pow: lambda a, b: a ** b}
_CMP = {ast.Gt: np.greater, ast.GtE: np.greater_equal, ast.Lt: np.less, ast.LtE: np.less_equal}


def _num_literal(s: str, what: str) -> float:
    try:
        v = float(s)
    except ValueError:
        raise CustomStatError(f"{what} 须为数字：{s}")
    if not math.isfinite(v):
        raise CustomStatError(f"{what} 须为有限数字")
    return v


def parse_formula_text(text: str) -> Tuple[List[Tuple[str, ast.AST, str]], List[Dict[str, Any]], Dict[str, Any]]:
    """把公式文本拆成 (赋值语句列表, 文中声明的参数, 文中声明的初值)。"""
    text = str(text or "")
    if not text.strip():
        raise CustomStatError("公式是空的：至少要写一行 stat = …")
    if len(text) > LIMITS["text_len"]:
        raise CustomStatError(f"公式太长（超过 {LIMITS['text_len']} 个字符）")
    stmts: List[Tuple[str, ast.AST, str]] = []
    params: List[Dict[str, Any]] = []
    init: Dict[str, Any] = {}
    for raw_line in text.replace("\r", "\n").split("\n"):
        line, _, comment = raw_line.partition("#")
        comment = comment.strip()
        line = line.strip().replace("−", "-").replace("×", "*").replace("·", "*")
        if not line:
            continue
        m = re.match(r"^(param|init)\s+([A-Za-z]\w*)\s*=\s*(.+)$", line)
        if m:
            kw, name, val = m.groups()
            _check_user_name(name, "参数" if kw == "param" else "初值变量")
            if kw == "param":
                params.append({"name": name, "default": _num_literal(val.strip(), f"参数 {name} 的默认值"),
                               "label": comment[:60] or name})
            else:
                v = val.strip()
                init[name] = v if _NAME_RE.match(v) else _num_literal(v, f"{name} 的初值")
            continue
        for part in line.split(";"):
            part = part.strip()
            if not part:
                continue
            if len(stmts) >= LIMITS["statements"]:
                raise CustomStatError(f"公式最多 {LIMITS['statements']} 行")
            stmts.append(_parse_assignment(part))
    if not stmts:
        raise CustomStatError("公式里没有赋值语句：至少要写一行 stat = …")
    return stmts, params, init


def _check_user_name(name: str, what: str) -> None:
    if not _NAME_RE.match(name or ""):
        raise CustomStatError(f"{what}名 {name!r} 不合法：只能用字母开头的字母、数字和下划线（最多 32 个）")
    if name in RESERVED:
        raise CustomStatError(f"{what}名 {name} 是保留字，请换一个名字")
    if name.endswith("_prev"):
        raise CustomStatError(f"{what}名不能以 _prev 结尾（_prev 专门表示上一时刻的值）")


def _parse_assignment(src: str) -> Tuple[str, ast.AST, str]:
    try:
        tree = ast.parse(src, mode="exec")
    except SyntaxError:
        hint = "（乘方请用 **，不要用 ^）" if "^" in src else ""
        raise CustomStatError(f"这一行有语法错误：{src}{hint}")
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Assign):
        raise CustomStatError(f"每一行须是“名字 = 表达式”的形式：{src}")
    node = tree.body[0]
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        raise CustomStatError(f"等号左边只能是一个名字：{src}")
    name = node.targets[0].id
    if name != "stat":
        _check_user_name(name, "变量")
    return name, node.value, src


def _formula_check(node: ast.AST, src: str, known: set, prev_ok: set, params: set, used: set, missing: set) -> None:
    """检查表达式只含白名单节点；记录用到的名字与未定义的名字。"""
    if isinstance(node, ast.Constant):
        if type(node.value) not in (int, float):
            raise CustomStatError(f"只能使用数字常数：{src}")
        return
    if isinstance(node, ast.Name):
        n = node.id
        if n.startswith("_"):
            raise CustomStatError(f"名字不能以下划线开头：{n}")
        used.add(n)
        if n in FORMULA_BUILTIN_NAMES or n in params or n in known:
            return
        if n.endswith("_prev"):
            if n[:-5] in prev_ok:
                return
            raise CustomStatError(f"{n} 表示 {n[:-5]} 的上一时刻值，但公式里没有给 {n[:-5]} 赋值")
        if n in FORMULA_FUNCS:
            raise CustomStatError(f"{n} 是函数，要写成 {n}(…)")
        missing.add(n)
        return
    if isinstance(node, ast.BinOp):
        if type(node.op) not in _OPS:
            hint = "（乘方请用 **）" if isinstance(node.op, ast.BitXor) else ""
            raise CustomStatError(f"不支持的运算 {ast.unparse(node)}{hint}")
        _formula_check(node.left, src, known, prev_ok, params, used, missing)
        _formula_check(node.right, src, known, prev_ok, params, used, missing)
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.USub, ast.UAdd)):
            raise CustomStatError(f"不支持的运算 {ast.unparse(node)}")
        _formula_check(node.operand, src, known, prev_ok, params, used, missing)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FORMULA_FUNCS:
            fn = node.func.id if isinstance(node.func, ast.Name) else ast.unparse(node.func)
            raise CustomStatError(f"不支持的函数 {fn}；可用：{'、'.join(FORMULA_FUNCS)}")
        if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
            raise CustomStatError(f"函数 {node.func.id} 只接受按位置给的参数")
        lo, hi = FORMULA_FUNCS[node.func.id]
        if not lo <= len(node.args) <= hi:
            want = str(lo) if lo == hi else f"{lo}–{hi}"
            raise CustomStatError(f"函数 {node.func.id} 需要 {want} 个参数：{ast.unparse(node)}")
        used.add(node.func.id)
        for a in node.args:
            _formula_check(a, src, known, prev_ok, params, used, missing)
        return
    if isinstance(node, ast.Subscript):
        sl = node.slice
        if not (isinstance(node.value, ast.Name) and isinstance(sl, ast.Constant) and type(sl.value) is int
                and 0 <= sl.value < 100):
            raise CustomStatError(f"下标只能写成 名字[整数]（从 0 起）：{ast.unparse(node)}")
        _formula_check(node.value, src, known, prev_ok, params, used, missing)
        return
    if isinstance(node, ast.Compare):
        if len(node.ops) != 1 or type(node.ops[0]) not in _CMP:
            raise CustomStatError(f"比较只支持一个 >、>=、<、<=：{ast.unparse(node)}")
        _formula_check(node.left, src, known, prev_ok, params, used, missing)
        _formula_check(node.comparators[0], src, known, prev_ok, params, used, missing)
        return
    if isinstance(node, ast.IfExp):
        for n in (node.test, node.body, node.orelse):
            _formula_check(n, src, known, prev_ok, params, used, missing)
        return
    kind = {ast.Attribute: "属性访问（如 a.b）", ast.Lambda: "lambda", ast.BoolOp: "and/or",
            ast.List: "列表", ast.Tuple: "元组", ast.Dict: "字典"}.get(type(node), type(node).__name__)
    raise CustomStatError(f"公式里不能使用{kind}：{src}")


# ---------------------------------------------------------------------- 公式：编译成闭包
def _formula_compile(node: ast.AST, pvals: Dict[str, float]):
    """返回 (是否常数, 值或函数 f(env) )；env 为 dict：变量名 → 当前值。参数在编译时代入为常数。"""
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, ast.Name):
        n = node.id
        if n in FORMULA_CONSTS:
            return True, FORMULA_CONSTS[n]
        if n in pvals:
            return True, pvals[n]
        return False, (lambda env, n=n: env[n])
    if isinstance(node, ast.BinOp):
        ca, a = _formula_compile(node.left, pvals)
        cb, b = _formula_compile(node.right, pvals)
        op, pyop = _OPS[type(node.op)], _PY_OPS[type(node.op)]
        if ca and cb:
            try:
                return True, pyop(a, b)
            except (ZeroDivisionError, OverflowError):
                return True, float("nan")

        def f(env, a=a, b=b, ca=ca, cb=cb, op=op):
            u, v = _align(a if ca else a(env), b if cb else b(env))
            return op(u, v)
        return False, f
    if isinstance(node, ast.UnaryOp):
        c, a = _formula_compile(node.operand, pvals)
        neg = isinstance(node.op, ast.USub)
        if c:
            return True, -a if neg else a
        return False, ((lambda env: -a(env)) if neg else a)
    if isinstance(node, ast.Call):
        name = node.func.id
        parts = [_formula_compile(a, pvals) for a in node.args]
        get = [(lambda env, v=v: v) if c else v for c, v in parts]
        fn = _FORMULA_IMPL[name]
        if name not in ("mahal", "white") and all(c for c, _ in parts):
            with np.errstate(all="ignore"):
                return True, fn(None, *[v for _, v in parts])
        return False, (lambda env, fn=fn, get=get: fn(env, *[g(env) for g in get]))
    if isinstance(node, ast.Subscript):
        c, a = _formula_compile(node.value, pvals)
        i = node.slice.value

        def sub(env, a=a, c=c, i=i):
            v = a if c else a(env)
            if not isinstance(v, np.ndarray) or v.ndim < 2:
                raise CustomStatError(f"只有向量才能取下标 [{i}]（单变量时 x 本身就是一个数）")
            if i >= v.shape[1]:
                raise CustomStatError(f"下标 [{i}] 超出范围：向量只有 {v.shape[1]} 个分量（从 0 起）")
            return v[:, i]
        return False, sub
    if isinstance(node, ast.Compare):
        ca, a = _formula_compile(node.left, pvals)
        cb, b = _formula_compile(node.comparators[0], pvals)
        op = _CMP[type(node.ops[0])]
        return False, (lambda env: np.asarray(op(*_align(a if ca else a(env), b if cb else b(env))), dtype=float))
    if isinstance(node, ast.IfExp):
        parts = [_formula_compile(n, pvals) for n in (node.test, node.body, node.orelse)]
        get = [(lambda env, v=v: v) if c else v for c, v in parts]

        def ife(env, get=get):
            c, u, v = (g(env) for g in get)
            c = np.asarray(c) != 0
            u, v = _align(u, v)
            c, u = _align(c, u)
            return np.where(c, u, v)
        return False, ife
    raise CustomStatError(f"不支持的表达式 {ast.unparse(node)}")


def _f_where(env, c, a, b):
    c = np.asarray(c) != 0
    a, b = _align(a, b)
    c, a = _align(c, a)
    return np.where(c, a, b)


_FORMULA_IMPL: Dict[str, Callable] = {
    "abs": lambda env, v: np.abs(v), "sqrt": lambda env, v: np.sqrt(v), "exp": lambda env, v: np.exp(v),
    "log": lambda env, v: np.log(v), "tanh": lambda env, v: np.tanh(v), "sign": lambda env, v: np.sign(v),
    "square": lambda env, v: np.square(v),
    "sum": lambda env, v: _reduce_last(np.sum, v), "mean": lambda env, v: _reduce_last(np.mean, v),
    "max": lambda env, *a: _reduce_last(np.max, a[0]) if len(a) == 1 else _pairwise(np.maximum, a),
    "min": lambda env, *a: _reduce_last(np.min, a[0]) if len(a) == 1 else _pairwise(np.minimum, a),
    "norm": lambda env, v: np.sqrt(_reduce_last(np.sum, np.square(v))) if isinstance(v, np.ndarray) and v.ndim == 2
    else np.abs(v),
    "mahal": lambda env, v: env["__ctx__"].mahal(v), "white": lambda env, v: env["__ctx__"].white(v),
    "clip": lambda env, v, lo, hi: np.minimum(np.maximum(v, lo), hi),
    "where": _f_where,
}


class FormulaStat:
    """编译好的公式统计量。参数值在 bind(params) 时代入，返回可反复使用的求值器。"""

    kind = "formula"

    def __init__(self, text: str, params: Optional[List[Dict[str, Any]]] = None, init: Optional[Dict[str, Any]] = None):
        stmts, text_params, text_init = parse_formula_text(text)
        self.text = text
        self.params = merge_params(text_params, params)
        pnames = {p["name"] for p in self.params}
        self.init = dict(text_init)
        self.init.update(init or {})
        assigned = [s[0] for s in stmts]
        if "stat" not in assigned:
            raise CustomStatError("公式里必须有一行 stat = …（监控统计量）")
        if assigned[-1] != "stat":
            raise CustomStatError("stat = … 须放在最后一行")
        for n in assigned:
            if n in pnames:
                raise CustomStatError(f"{n} 已是参数，不能再给它赋值")
        prev_ok = set(assigned)
        used: set = set()
        missing: set = set()
        known: set = set()
        for name, expr, src in stmts:
            _formula_check(expr, src, known, prev_ok, pnames, used, missing)
            known.add(name)
        self.missing = sorted(missing)
        if self.missing:
            raise CustomStatError(f"公式里有未定义的名字：{'、'.join(self.missing)}。"
                                  "如果它们是参数，请在参数表里添加（或在公式里写 param 名字 = 默认值）")
        self.state_vars = sorted({n[:-5] for n in used if n.endswith("_prev")})
        for k, v in self.init.items():
            if k not in self.state_vars:
                raise CustomStatError(f"给 {k} 设了初值，但公式里没有用到 {k}_prev")
            if isinstance(v, str) and v not in pnames:
                raise CustomStatError(f"{k} 的初值 {v} 不是数字也不是参数")
        self.stmts = stmts
        self.uses_incontrol = bool({"mahal", "white"} & used)
        self.uses_index = any(isinstance(n, ast.Subscript) for _, e, _ in stmts for n in ast.walk(e))
        self._bound: Dict[Tuple, Any] = {}

    def _program(self, pvals: Dict[str, float]):
        key = tuple(sorted(pvals.items()))
        if key not in self._bound:
            prog = [(name, _formula_compile(expr, pvals)) for name, expr, _ in self.stmts]
            self._bound = {key: prog}  # 只缓存最近一组参数（够用且不占内存）
        return self._bound[key]

    def start(self, n: int, p: int, pvals: Dict[str, float]) -> Dict[str, Any]:
        st: Dict[str, Any] = {}
        for v in self.state_vars:
            iv = self.init.get(v, 0.0)
            st[v] = float(pvals[iv]) if isinstance(iv, str) else float(iv)
        return st

    def step(self, st: Dict[str, Any], x: np.ndarray, t: int, pvals: Dict[str, float], ctx: Ctx) -> Any:
        env: Dict[str, Any] = {"x": x, "t": t, "p": ctx.p, "__ctx__": ctx}
        for v in self.state_vars:
            env[v + "_prev"] = st[v]
        for name, (const, f) in self._program(pvals):
            env[name] = f if const else f(env)
        for v in self.state_vars:
            st[v] = env[v]
        return env["stat"]


def merge_params(declared: List[Dict[str, Any]], given: Any) -> List[Dict[str, Any]]:
    """合并参数：given 可为 {名字: 默认值} 或 [{name, default, label}]；given 覆盖文中声明的默认值。"""
    out: Dict[str, Dict[str, Any]] = {p["name"]: dict(p) for p in declared}
    if given:
        if isinstance(given, dict):
            items = [{"name": k, "default": v} for k, v in given.items()]
        elif isinstance(given, list):
            items = given
        else:
            raise CustomStatError("参数须为 {名字: 默认值} 或参数表")
        for it in items:
            if not isinstance(it, dict):
                raise CustomStatError("参数表格式不对")
            name = str(it.get("name") or "").strip()
            if not name:
                continue
            _check_user_name(name, "参数")
            d = it.get("default", out.get(name, {}).get("default"))
            if d is None or d == "":
                raise CustomStatError(f"参数 {name} 还没有填默认值")
            try:
                d = float(d)
            except (TypeError, ValueError):
                raise CustomStatError(f"参数 {name} 的默认值须为数字")
            if not math.isfinite(d):
                raise CustomStatError(f"参数 {name} 的默认值须为有限数字")
            prev = out.get(name, {})
            label = str(it.get("label") or prev.get("label") or name).strip()[:60]
            out[name] = {"name": name, "default": d, "label": label}
    if len(out) > LIMITS["params"]:
        raise CustomStatError(f"参数最多 {LIMITS['params']} 个")
    return list(out.values())


# ====================================================================== 代码写法
NP_ALLOWED = {
    "abs", "sqrt", "exp", "log", "log1p", "expm1", "tanh", "sin", "cos", "sign", "square", "maximum", "minimum",
    "where", "clip", "sum", "mean", "max", "min", "std", "var", "median", "cumsum", "dot", "matmul", "outer",
    "einsum", "zeros", "ones", "full", "zeros_like", "ones_like", "full_like", "asarray", "array", "arange",
    "concatenate", "stack", "isfinite", "isnan", "any", "all", "argmax", "argmin", "sort", "floor", "ceil",
    "round", "pi", "inf", "e", "newaxis", "quantile", "percentile", "linalg", "hypot", "power", "fabs", "logical_and",
    "logical_or", "logical_not", "abs", "nan_to_num", "diag", "eye", "atleast_1d", "atleast_2d",
}
LINALG_ALLOWED = {"norm", "solve", "inv", "cholesky", "det", "eigh"}
SAFE_ATTRS = {"shape", "ndim", "size", "T", "get", "copy", "sum", "mean", "max", "min", "std", "var", "any", "all",
              "reshape", "ravel", "dot", "clip", "cumsum", "argmax", "argmin", "keys", "items", "values"}
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "getattr", "setattr", "delattr", "hasattr", "globals", "locals",
                   "vars", "dir", "type", "object", "super", "input", "breakpoint", "help", "memoryview", "classmethod",
                   "staticmethod", "property", "exit", "quit", "importlib", "os", "sys", "subprocess", "builtins",
                   "__import__", "id", "callable", "iter", "next", "map", "filter", "bytes", "bytearray", "print",
                   "frozenset", "set", "issubclass", "isinstance", "format", "chr", "ord", "repr", "ascii"}
_ALLOWED_NODES = (
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign, ast.AugAssign, ast.Expr, ast.Name,
    ast.Load, ast.Store, ast.Constant, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.If, ast.For,
    ast.Break, ast.Continue, ast.Pass, ast.Call, ast.Attribute, ast.Subscript, ast.Slice, ast.Tuple, ast.List,
    ast.Dict, ast.keyword, ast.operator, ast.unaryop, ast.cmpop, ast.boolop,
)
_BANNED_HINT = {
    ast.Import: "import（np 已经提供，不需要导入）", ast.ImportFrom: "import（np 已经提供，不需要导入）",
    ast.While: "while 循环（请用 for i in range(…)，有上限）", ast.Lambda: "lambda", ast.ClassDef: "类定义",
    ast.With: "with", ast.Try: "try", ast.Raise: "raise", ast.Global: "global", ast.Nonlocal: "nonlocal",
    ast.Delete: "del", ast.Yield: "yield", ast.YieldFrom: "yield", ast.Await: "await",
    ast.AsyncFunctionDef: "async", ast.ListComp: "列表推导式（请用 for 循环或 numpy 向量运算）",
    ast.DictComp: "字典推导式", ast.SetComp: "集合推导式", ast.GeneratorExp: "生成器表达式",
    ast.Starred: "星号展开", ast.NamedExpr: "海象运算符 :=", ast.JoinedStr: "f 字符串", ast.Set: "集合",
    ast.Assert: "assert", ast.AnnAssign: "类型注解赋值",
}


def check_code(text: str) -> ast.Module:
    """静态检查用户代码；不合规时抛出中文 CustomStatError。返回（已加入计时与乘方防护的）语法树。"""
    text = str(text or "")
    if not text.strip():
        raise CustomStatError("代码是空的：请写一个 def statistic(x, state, params): … return stat, state")
    if len(text) > LIMITS["text_len"]:
        raise CustomStatError(f"代码太长（超过 {LIMITS['text_len']} 个字符）")
    try:
        tree = ast.parse(text, mode="exec")
    except SyntaxError as e:
        raise CustomStatError(f"代码第 {e.lineno} 行有语法错误：{e.msg}")
    for node in ast.walk(tree):
        if type(node) in _BANNED_HINT:
            raise CustomStatError(f"第 {getattr(node, 'lineno', '?')} 行：不允许使用{_BANNED_HINT[type(node)]}")
    funcs = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            if node.name not in ("statistic", "init"):
                raise CustomStatError(f"顶层只能定义 statistic 和（可选的）init 两个函数，发现 {node.name}")
            if node.decorator_list:
                raise CustomStatError("函数不能加装饰器")
            funcs[node.name] = node
        elif isinstance(node, ast.Assign):
            if not (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
                raise CustomStatError(f"第 {node.lineno} 行：顶层只能给常数起名字（例如 C = 2.0）")
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            pass  # 文档字符串
        else:
            raise CustomStatError(f"第 {getattr(node, 'lineno', '?')} 行：顶层只能有函数定义和常数")
    if "statistic" not in funcs:
        raise CustomStatError("没有找到 def statistic(x, state, params)")
    want = {"statistic": ["x", "state", "params"], "init": ["n", "p", "params"]}
    for name, fn in funcs.items():
        a = fn.args
        args = [x.arg for x in a.args]
        if len(args) != 3 or a.vararg or a.kwarg or a.kwonlyargs or a.defaults or a.posonlyargs:
            raise CustomStatError(f"{name} 须恰好有 3 个参数：{name}({', '.join(want[name])})")
    for node in ast.walk(tree):
        if type(node) in _BANNED_HINT:
            raise CustomStatError(f"第 {getattr(node, 'lineno', '?')} 行：不允许使用{_BANNED_HINT[type(node)]}")
        if not isinstance(node, _ALLOWED_NODES):
            raise CustomStatError(f"第 {getattr(node, 'lineno', '?')} 行：不支持的语法 {type(node).__name__}")
        if isinstance(node, ast.FunctionDef) and node not in funcs.values():
            raise CustomStatError(f"第 {node.lineno} 行：不能在函数里再定义函数")
        if isinstance(node, ast.Name):
            if node.id.startswith("_"):
                raise CustomStatError(f"第 {node.lineno} 行：名字不能以下划线开头（{node.id}）")
            if node.id in ("statistic", "init"):
                raise CustomStatError(f"第 {node.lineno} 行：不能在代码里引用或递归调用 {node.id}（递归请改成 for 循环）")
            if node.id in FORBIDDEN_NAMES:
                raise CustomStatError(f"第 {node.lineno} 行：不允许使用 {node.id}")
            if isinstance(node.ctx, ast.Store) and node.id in ("np", "mahal", "white", "range"):
                raise CustomStatError(f"第 {node.lineno} 行：不能给 {node.id} 重新赋值")
        if isinstance(node, ast.arg) and (node.arg.startswith("_") or node.arg in FORBIDDEN_NAMES):
            raise CustomStatError(f"第 {node.lineno} 行：参数名 {node.arg} 不允许")
        if isinstance(node, ast.Attribute):
            _check_attr(node)
        if isinstance(node, ast.Constant) and isinstance(node.value, (bytes, complex)):
            raise CustomStatError(f"第 {node.lineno} 行：不支持这种常数")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _OBJECT_DTYPE_RE.match(node.value.strip()):
            raise CustomStatError(f"第 {node.lineno} 行：不支持 object 类型的数组（dtype={node.value!r}）")
        if isinstance(node, ast.keyword) and node.arg == "dtype":
            _check_dtype(node.value)
        if isinstance(node, ast.For):
            it = node.iter
            if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range"):
                raise CustomStatError(f"第 {node.lineno} 行：for 只能遍历 range(…)")
            if node.orelse:
                raise CustomStatError(f"第 {node.lineno} 行：不支持 for … else")
        if isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Pow):
            raise CustomStatError(f"第 {node.lineno} 行：请把 a **= b 写成 a = a ** b")
    return ast.fix_missing_locations(_Guard().visit(tree))


_OBJECT_DTYPE_RE = re.compile(r"^([|<>=]?O\d*|object_?)$")
_DTYPE_NAMES = {"float", "int", "bool"}
_DTYPE_STRS = {"float", "float64", "float32", "f8", "f4", "int", "int64", "int32", "i8", "i4", "bool"}


def _check_dtype(v: ast.AST) -> None:
    """dtype= 只允许常见的数值类型（float、int、bool 等），不允许 object 等可以装任意 Python 对象的类型。"""
    if isinstance(v, ast.Name) and v.id in _DTYPE_NAMES:
        return
    if isinstance(v, ast.Constant) and isinstance(v.value, str) and v.value.strip() in _DTYPE_STRS:
        return
    raise CustomStatError(f"第 {getattr(v, 'lineno', '?')} 行：dtype 只能是 float、int、bool 或 \"float64\" 等数值类型")


def _check_attr(node: ast.Attribute) -> None:
    line = getattr(node, "lineno", "?")
    if node.attr.startswith("_"):
        raise CustomStatError(f"第 {line} 行：不允许访问以下划线开头的属性（{node.attr}）")
    v = node.value
    if isinstance(v, ast.Name) and v.id == "np":
        if node.attr not in NP_ALLOWED:
            raise CustomStatError(f"第 {line} 行：np.{node.attr} 不在允许的 numpy 函数里")
        return
    if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) and v.value.id == "np" and v.attr == "linalg":
        if node.attr not in LINALG_ALLOWED:
            raise CustomStatError(f"第 {line} 行：np.linalg.{node.attr} 不在允许的函数里")
        return
    if node.attr not in SAFE_ATTRS:
        raise CustomStatError(f"第 {line} 行：不允许访问属性 .{node.attr}（只允许 np.函数 和 .shape、.T、.get 等少数属性）")


class _Guard(ast.NodeTransformer):
    """在每个 for 循环体开头插入计时检查；把乘方、乘法、加法、左移改成带大小上限的函数
    （防止巨大整数、超长列表/字符串和超大广播数组把内存或时间耗尽）。"""

    _WRAP = {ast.Pow: "_spc_pow", ast.Mult: "_spc_mul", ast.Add: "_spc_add", ast.Sub: "_spc_sub",
             ast.Div: "_spc_div", ast.LShift: "_spc_lshift"}
    _IWRAP = {ast.Mult: "_spc_imul", ast.Add: "_spc_iadd", ast.Sub: "_spc_isub", ast.LShift: "_spc_lshift"}

    def visit_For(self, node):
        self.generic_visit(node)
        tick = ast.Expr(ast.Call(ast.Name("_spc_tick", ast.Load()), [], []))
        node.body.insert(0, tick)
        return ast.fix_missing_locations(node)

    def visit_BinOp(self, node):
        self.generic_visit(node)
        fn = self._WRAP.get(type(node.op))
        if fn:
            return ast.copy_location(ast.Call(ast.Name(fn, ast.Load()), [node.left, node.right], []), node)
        return node

    def visit_AugAssign(self, node):
        """a *= b 改成 a = _spc_imul(a, b)：先检查大小，再原地运算（numpy 数组、列表仍是原地修改，含义不变）。"""
        self.generic_visit(node)
        fn = self._IWRAP.get(type(node.op))
        if not fn:
            return node
        load = copy.deepcopy(node.target)
        load.ctx = ast.Load()
        call = ast.Call(ast.Name(fn, ast.Load()), [load, node.value], [])
        return ast.fix_missing_locations(ast.copy_location(ast.Assign([node.target], call), node))


def _guard_size(shape) -> None:
    try:
        size = int(np.prod(np.atleast_1d(np.asarray(shape, dtype=np.int64))))
    except (TypeError, ValueError, OverflowError):
        raise CustomStatError("数组大小须为整数")
    if size > LIMITS["array_elems"]:
        raise CustomStatError(f"数组太大（{size} 个元素，上限 {LIMITS['array_elems']:,}）")


def _sized(fn):
    def f(shape, *a, **k):
        _guard_size(shape)
        return _no_object(fn(shape, *a, **k))
    return f


def _no_object(out):
    dt = getattr(out, "dtype", None)
    if dt is not None and getattr(dt, "hasobject", False):
        raise CustomStatError("不支持 object 类型的数组：数组里只能放数字")
    return out


def _objsafe(fn):
    def f(*a, **k):
        return _no_object(fn(*a, **k))
    return f


def _safe_arange(*a, **k):
    out_len = len(range(*[int(v) for v in a])) if a and all(float(v) == int(v) for v in a) else None
    if out_len is not None and out_len > LIMITS["array_elems"]:
        raise CustomStatError("arange 生成的数组太大")
    return np.arange(*a, **k)


def _safe_eye(N, M=None, *a, **k):
    _guard_size((N, N if M is None else M))
    return _no_object(np.eye(N, M, *a, **k))


def _safe_diag(v, *a, **k):
    shp = getattr(v, "shape", None)
    if shp is None:
        try:
            shp = (len(v),)
        except TypeError:
            shp = ()
    if len(shp) == 1:
        _guard_size((shp[0], shp[0]))
    return np.diag(v, *a, **k)


def _safe_outer(a, b, *x, **k):
    _guard_size((np.size(a), np.size(b)))
    return np.outer(a, b, *x, **k)


def _is_pyint(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _int_like(v) -> bool:
    return isinstance(v, (int, np.integer)) and not isinstance(v, (bool, np.bool_))


_SEQ = (list, tuple, str, bytes, bytearray)


def _seq_check(n: int) -> None:
    if n > LIMITS["seq_elems"]:
        raise CustomStatError(f"列表或字符串太长（{n:,} 个元素，上限 {LIMITS['seq_elems']:,}）："
                              "请用 numpy 数组代替列表重复")


def _int_check(bits: int) -> None:
    if bits > LIMITS["int_bits"]:
        raise CustomStatError("整数太大（超过上限）：请改用浮点数（例如 2.0 而不是 2）")


def _bcast(a, b) -> None:
    sa, sb = getattr(a, "shape", None), getattr(b, "shape", None)
    if sa is None or sb is None or sa == sb or not isinstance(sa, tuple) or not isinstance(sb, tuple):
        return
    try:
        shp = np.broadcast_shapes(sa, sb)
    except ValueError:
        return   # 形状对不上：交给 numpy 报它自己的错
    if math.prod(shp) > LIMITS["array_elems"]:
        raise CustomStatError(f"数组运算的结果太大（形状 {shp}，上限 {LIMITS['array_elems']:,} 个元素）")


def _check_mul(a, b) -> None:
    if isinstance(a, _SEQ) and _int_like(b):
        _seq_check(len(a) * max(int(b), 0))
    elif isinstance(b, _SEQ) and _is_pyint(a):
        _seq_check(len(b) * max(a, 0))
    elif _is_pyint(a) and _is_pyint(b):
        _int_check(a.bit_length() + b.bit_length())
    else:
        _bcast(a, b)


def _check_add(a, b) -> None:
    if isinstance(a, _SEQ) and isinstance(b, _SEQ):
        _seq_check(len(a) + len(b))
    else:
        _bcast(a, b)


def _spc_mul(a, b):
    _check_mul(a, b)
    return a * b


def _spc_add(a, b):
    _check_add(a, b)
    return a + b


def _spc_sub(a, b):
    _bcast(a, b)
    return a - b


def _spc_div(a, b):
    _bcast(a, b)
    return a / b


def _spc_imul(a, b):
    _check_mul(a, b)
    a *= b
    return a


def _spc_iadd(a, b):
    _check_add(a, b)
    a += b
    return a


def _spc_isub(a, b):
    _bcast(a, b)
    a -= b
    return a


def _spc_lshift(a, b):
    if _is_pyint(a) and _int_like(b):
        _int_check(a.bit_length() + max(int(b), 0))
    return a << b


def _spc_pow(a, b):
    if isinstance(a, int) and isinstance(b, int) and not isinstance(a, bool) and abs(b) > 64 and abs(a) > 1:
        raise CustomStatError("整数乘方的指数太大")
    if _is_pyint(a) and _is_pyint(b) and b > 0:
        _int_check(a.bit_length() * b)
    _bcast(a, b)
    return a ** b


_GUARD_FUNCS = {"_spc_pow": _spc_pow, "_spc_mul": _spc_mul, "_spc_add": _spc_add, "_spc_sub": _spc_sub,
                "_spc_div": _spc_div, "_spc_imul": _spc_imul, "_spc_iadd": _spc_iadd, "_spc_isub": _spc_isub,
                "_spc_lshift": _spc_lshift}


def _np_namespace() -> SimpleNamespace:
    d = {k: getattr(np, k) for k in NP_ALLOWED if k != "linalg" and hasattr(np, k)}
    d.update(zeros=_sized(np.zeros), ones=_sized(np.ones), full=_sized(np.full), arange=_safe_arange,
             eye=_safe_eye, diag=_safe_diag, outer=_safe_outer, array=_objsafe(np.array), asarray=_objsafe(np.asarray),
             full_like=_objsafe(np.full_like))
    d["linalg"] = SimpleNamespace(**{k: getattr(np.linalg, k) for k in LINALG_ALLOWED})
    return SimpleNamespace(**d)


_NP = _np_namespace()


def _capped_range(*a):
    r = range(*a)
    if len(r) > LIMITS["range"]:
        raise CustomStatError(f"range 的长度 {len(r)} 超过上限 {LIMITS['range']:,}")
    return r


_SAFE_BUILTINS = {"abs": abs, "min": min, "max": max, "len": len, "float": float, "int": int, "bool": bool,
                  "dict": dict, "list": list, "tuple": tuple, "zip": zip, "enumerate": enumerate, "sum": sum,
                  "round": round, "pow": _spc_pow, "range": _capped_range, "True": True, "False": False,
                  "None": None}


class _Clock:
    __slots__ = ("deadline", "limit")

    def __init__(self, limit: float):
        self.limit = float(limit)
        self.deadline = math.inf

    def tick(self):
        if time.perf_counter() > self.deadline:
            raise CustomStatError(f"自定义统计量运行太慢：单步计算超过 {self.limit:g} 秒，已中止。"
                                  "请减少循环次数，或改用 numpy 向量运算（一次处理所有路径）")


class CodeStat:
    """编译好的代码统计量。每个实例有自己的全局环境（含 mahal/white 所用的在控参数）。"""

    kind = "code"

    def __init__(self, text: str, params: Optional[List[Dict[str, Any]]] = None, time_limit: Optional[float] = None):
        tree = check_code(text)
        self.text = text
        self.params = merge_params([], params)
        self.clock = _Clock(time_limit or LIMITS["call_seconds"])
        self.ctx = Ctx()
        g: Dict[str, Any] = {"__builtins__": dict(_SAFE_BUILTINS), "np": _NP, "_spc_tick": self.clock.tick,
                             **_GUARD_FUNCS,
                             "mahal": lambda v: self.ctx.mahal(v), "white": lambda v: self.ctx.white(v)}
        try:
            exec(compile(tree, "<自定义统计量>", "exec"), g)  # noqa: S102  已经过白名单检查（见模块说明）
        except CustomStatError:
            raise
        except Exception as e:
            raise CustomStatError(f"代码顶层执行出错：{type(e).__name__}: {e}")
        self._stat = g["statistic"]
        self._init = g.get("init")
        src = text
        self.uses_incontrol = bool(re.search(r"\b(mahal|white)\s*\(|Sinv", src))
        self.state_vars: List[str] = []

    def _call(self, fn, *args):
        self.clock.deadline = time.perf_counter() + self.clock.limit
        try:
            with np.errstate(all="ignore"):
                out = fn(*args)
        except CustomStatError:
            raise
        except RecursionError:
            raise CustomStatError("代码出现无限递归")
        except MemoryError:
            raise CustomStatError("代码占用内存太多")
        except Exception as e:
            raise CustomStatError(f"代码运行出错：{type(e).__name__}: {e}")
        finally:
            self.clock.deadline = math.inf
        return out

    def _params(self, pvals: Dict[str, float], p: int) -> Dict[str, Any]:
        d = dict(pvals)
        d["p"] = p
        if self.ctx.Sinv is not None:
            d["Sinv"] = self.ctx.Sinv
        return d

    def start(self, n: int, p: int, pvals: Dict[str, float]) -> Dict[str, Any]:
        if self._init is None:
            return {}
        t0 = time.perf_counter()
        st = self._call(self._init, n, p, self._params(pvals, p))
        self._check_time(t0)
        if not isinstance(st, dict):
            raise CustomStatError("init 须返回一个 dict（状态）")
        return st

    def _check_time(self, t0: float) -> None:
        if time.perf_counter() - t0 > self.clock.limit:
            raise CustomStatError(f"自定义统计量运行太慢：单步计算超过 {self.clock.limit:g} 秒，已中止。"
                                  "请减少循环次数，或改用 numpy 向量运算（一次处理所有路径）")

    def step(self, st: Dict[str, Any], x: np.ndarray, t: int, pvals: Dict[str, float], ctx: Ctx) -> Any:
        self.ctx = ctx
        st["t"] = t
        t0 = time.perf_counter()
        out = self._call(self._stat, x, st, self._params(pvals, ctx.p))
        self._check_time(t0)
        if not (isinstance(out, tuple) and len(out) == 2 and isinstance(out[1], dict)):
            raise CustomStatError("statistic 须返回 (统计量, 状态dict) 两个值")
        stat, new = out
        if new is not st:
            st.clear()
            st.update(new)
        return stat


# ====================================================================== 定义 → 可运行对象
def compile_definition(defn: Dict[str, Any], time_limit: Optional[float] = None):
    kind = defn.get("kind")
    if kind == "formula":
        return FormulaStat(defn.get("text", ""), defn.get("params"), defn.get("init"))
    if kind == "code":
        why = code_blocked()
        if why:
            raise CustomStatError(why)
        return CodeStat(defn.get("text", ""), defn.get("params"), time_limit)
    raise CustomStatError("写法须为 formula（公式）或 code（代码）")


def finish_stat(stat: Any, n: int, t: int, direction: str) -> np.ndarray:
    """把用户返回的统计量整理成 (n,) 浮点数组并检查数值。"""
    try:
        s = np.asarray(stat, dtype=float)
    except (TypeError, ValueError):
        raise CustomStatError("统计量须为数值")
    if s.ndim == 0:
        s = np.full(n, float(s))
    elif s.shape != (n,):
        if s.ndim == 2 and s.shape[0] == n:
            raise CustomStatError(f"统计量须为每条路径一个数（形状 ({n},)），现在是 {s.shape}：多元时请用 sum/mean/max/norm/mahal 汇总成一个数")
        raise CustomStatError(f"统计量形状 {s.shape} 不对，应为 ({n},)")
    if not np.all(np.isfinite(s)):
        raise CustomStatError(f"第 {t} 步的统计量出现 NaN 或无穷（检查除以 0、log/sqrt 负数或数值溢出）")
    if direction == "two_sided":
        s = np.abs(s)
    return s


def run_on_array(comp, X: np.ndarray, pvals: Dict[str, float], ctx: Ctx, direction: str = "upper") -> np.ndarray:
    """在 n 条路径（X 形状 (n,T) 或 (n,T,p)）上计算统计量，返回 (n,T)。用于验证与预览。"""
    n, T = X.shape[0], X.shape[1]
    st = comp.start(n, ctx.p, pvals)
    out = np.empty((n, T))
    for t in range(1, T + 1):
        with np.errstate(all="ignore"):
            raw = comp.step(st, X[:, t - 1], t, pvals, ctx)
        out[:, t - 1] = finish_stat(raw, n, t, direction)
    return out


def param_values(comp, given: Optional[Dict[str, Any]] = None) -> Dict[str, float]:
    vals = {p["name"]: float(p["default"]) for p in comp.params}
    for k, v in (given or {}).items():
        if k not in vals:
            raise CustomStatError(f"没有参数 {k}")
        vals[k] = float(v)
    return vals


# ====================================================================== 验证（冒烟测试）
def _summ(a: np.ndarray) -> Dict[str, float]:
    q = np.quantile(a, [0.05, 0.5, 0.95, 0.99, 0.999])
    return {"mean": float(a.mean()), "sd": float(a.std()), "min": float(a.min()), "q05": float(q[0]),
            "median": float(q[1]), "q95": float(q[2]), "q99": float(q[3]), "q999": float(q[4]), "max": float(a.max())}


def _mv_cov(p: int, corr: float) -> np.ndarray:
    return np.full((p, p), corr) + (1 - corr) * np.eye(p)


def validate(defn: Dict[str, Any], dim: int = 1, corr: float = 0.5, n: int = 400, T: int = 200, seed: int = 20261214,
             shift: float = 1.0, time_limit: Optional[float] = None, preview_len: int = 150) -> Dict[str, Any]:
    """编译并在模拟的在控 / 偏移数据上试运行。返回 {ok, errors, warnings, ic_summary, oc_summary, preview, ...}。

    代码写法先放到受限的子进程里试运行（见 spc_lab/sandbox/codestat.py）：总时间（POSIX 上另有内存、CPU 时间）
    有上限，超限就判为不通过，不会拖垮控制台进程；子进程启动不了时也判为不通过，不在本进程里运行。"""
    if defn.get("kind") == "code" and not code_blocked():
        try:
            check_code(defn.get("text", ""))
        except CustomStatError:
            pass   # 静态检查不通过：下面照常编译并返回同样的错误（不会执行任何代码）
        else:
            from ..sandbox import codestat
            if not codestat.in_process_requested():
                res = codestat.validate_isolated(defn, dim=dim, corr=corr, n=n, T=T, seed=seed, shift=shift,
                                                 time_limit=time_limit, preview_len=preview_len)
                # 子进程启动不了：不退回到控制台进程里直接运行没试过的代码，说明原因
                return res if res is not None else codestat.unavailable_result()
    return _validate(defn, dim=dim, corr=corr, n=n, T=T, seed=seed, shift=shift, time_limit=time_limit,
                     preview_len=preview_len)


def _validate(defn: Dict[str, Any], dim: int = 1, corr: float = 0.5, n: int = 400, T: int = 200,
              seed: int = 20261214, shift: float = 1.0, time_limit: Optional[float] = None,
              preview_len: int = 150) -> Dict[str, Any]:
    """validate 的实际计算（本进程里；隔离子进程里也调用这个）。"""
    errors: List[str] = []
    warnings: List[str] = []
    out: Dict[str, Any] = {"ok": False, "errors": errors, "warnings": warnings}
    direction = defn.get("direction", "upper")
    if direction not in DIRECTIONS:
        errors.append("方向须为 upper（单侧上限）或 two_sided（双侧，取绝对值）")
        return out
    try:
        comp = compile_definition(defn, time_limit)
    except CustomStatError as e:
        errors.append(str(e))
        m = re.search(r"未定义的名字：(.+?)。", str(e))
        if m:
            out["missing_params"] = m.group(1).split("、")
        return out
    dim = int(dim)
    family = "multivariate" if dim > 1 else "univariate"
    out.update({"params": comp.params, "family": family, "dim": dim, "needs_incontrol": bool(comp.uses_incontrol),
                "state_vars": list(comp.state_vars)})
    if defn.get("kind") == "formula":
        try:
            out["latex"] = formula_latex(defn, multivariate=int(dim) > 1)
        except Exception:  # 排版失败不影响验证
            out["latex"] = None
    rng = np.random.default_rng(seed)
    cov = _mv_cov(dim, corr) if dim > 1 else None
    ctx = Ctx(dim, cov)
    pv = param_values(comp)

    def draw(m, length):
        if dim == 1:
            return rng.standard_normal((m, length))
        z = rng.standard_normal((m, length, dim))
        return z @ np.linalg.cholesky(cov).T

    t0 = time.perf_counter()
    try:
        X = draw(n, T)
        S = run_on_array(comp, X, pv, ctx, direction)
        tau = T // 2 + 1
        Y = draw(n, T)
        if dim == 1:
            Y[:, tau - 1:] += shift
        else:
            Y[:, tau - 1:, 0] += shift
        S_oc = run_on_array(comp, Y, pv, ctx, direction)
        L = int(preview_len)
        pv_tau = L // 2 + 1
        P_ic, P_oc = draw(1, L), draw(1, L)
        if dim == 1:
            P_oc[:, pv_tau - 1:] += 1.5 * shift
        else:
            P_oc[:, pv_tau - 1:, 0] += 1.5 * shift
        prev_ic = run_on_array(comp, P_ic, pv, ctx, direction)[0]
        prev_oc = run_on_array(comp, P_oc, pv, ctx, direction)[0]
    except CustomStatError as e:
        errors.append(str(e))
        return out
    except (ValueError, TypeError, IndexError, ArithmeticError, np.linalg.LinAlgError) as e:
        errors.append(f"试运行出错：{type(e).__name__}: {e}")
        return out
    elapsed = time.perf_counter() - t0
    half = S[:, T // 2:]
    ic = _summ(half.ravel())
    ic_last = _summ(S[:, -1])
    oc = _summ(S_oc[:, tau - 1:].ravel())
    ic_same = _summ(S_oc[:, T // 2 - 20:tau - 1].ravel()) if tau > 21 else ic
    out.update({"ic_summary": {**ic, "at_T": ic_last, "T": T, "n": n},
                "oc_summary": {**oc, "shift": shift, "tau": tau},
                "seconds": round(elapsed, 3),
                "preview": {"ic": [float(v) for v in prev_ic], "oc": [float(v) for v in prev_oc], "tau": pv_tau,
                            "shift": 1.5 * shift, "ref_q99": ic["q99"]},
                "h_hi": float(max(ic["q999"] * 1.5, abs(ic["max"]) * 1.1, 1e-3))})
    if ic["sd"] < 1e-12 * max(1.0, abs(ic["mean"])):
        warnings.append("在控时统计量几乎是常数：它对数据没有反应，无法校准控制限")
    early = float(np.mean(S[:, T // 4:T // 2]))
    late = float(np.mean(S[:, 3 * T // 4:]))
    if late - early > 0.5 * abs(early) and late - early > 2 * ic["sd"]:
        warnings.append("在控时统计量随时间持续增大，可能不收敛（例如累加没有衰减或下界）：控制限可能无法校准")
    if direction == "upper" and ic["q05"] < 0 and ic["median"] < 0:
        warnings.append("统计量在控时多为负值但方向是“单侧上限”：如果要检测两个方向的变化，请选“双侧”或在公式里取绝对值")
    if oc["mean"] <= ic_same["mean"] + 1e-12:
        warnings.append(f"均值偏移 {shift:g}σ 后统计量的平均值没有变大：这个统计量可能对均值偏移不敏感（检测其他变化时可以忽略这条提示）")
    if elapsed > 10:
        warnings.append(f"试运行用了 {elapsed:.1f} 秒：ARL 校准要计算几十万到上百万步，可能很慢，建议改成向量运算")
    out["ok"] = not errors
    return out


# ====================================================================== 公式 → LaTeX（用于显示和写进“方法”章节）
_GREEK = {"lam": r"\lambda", "lambda_": r"\lambda", "alpha": r"\alpha", "beta": r"\beta", "gamma": r"\gamma",
          "delta": r"\delta", "eps": r"\varepsilon", "theta": r"\theta", "mu": r"\mu", "sigma": r"\sigma",
          "phi": r"\phi", "rho": r"\rho", "kappa": r"\kappa", "omega": r"\omega", "nu": r"\nu", "eta": r"\eta",
          "tau": r"\tau", "xi": r"\xi", "zeta": r"\zeta", "psi": r"\psi"}
_PREC = {ast.Add: 1, ast.Sub: 1, ast.Mult: 2, ast.Div: 2, ast.Pow: 4}


def _tex_name(n: str, state: set) -> str:
    if n == "x":
        return r"\mathbf{x}_t" if state is None else "x_t"
    if n == "t":
        return "t"
    if n == "pi":
        return r"\pi"
    if n == "stat":
        return "S_t"
    if n.endswith("_prev"):
        return _tex_base(n[:-5]) + "_{t-1}"
    if n in state:
        return _tex_base(n) + "_t"
    return _tex_base(n)


def _tex_base(n: str) -> str:
    if n in _GREEK:
        return _GREEK[n]
    m = re.match(r"^([A-Za-z]+)(\d+)$", n)
    if m:
        b = _GREEK.get(m.group(1), m.group(1))
        return f"{b}_{{{m.group(2)}}}"
    if len(n) == 1:
        return n
    if "_" in n:
        a, b = n.split("_", 1)
        return f"{_GREEK.get(a, a)}_{{\\mathrm{{{b}}}}}"
    return rf"\mathrm{{{n}}}"


def _tex(node: ast.AST, state: set, mv: bool) -> Tuple[str, int]:
    if isinstance(node, ast.Constant):
        v = node.value
        return (f"{v:g}" if isinstance(v, float) else str(v)), 9
    if isinstance(node, ast.Name):
        if node.id == "x":
            return (r"\mathbf{x}_t" if mv else "x_t"), 9
        return _tex_name(node.id, state), 9
    if isinstance(node, ast.BinOp):
        p = _PREC[type(node.op)]
        a, pa = _tex(node.left, state, mv)
        b, pb = _tex(node.right, state, mv)
        if isinstance(node.op, ast.Div):
            return rf"\frac{{{a}}}{{{b}}}", 9
        if isinstance(node.op, ast.Pow):
            a = a if pa >= 9 else rf"\left({a}\right)"
            return f"{a}^{{{b}}}", 4
        if pa < p:
            a = rf"\left({a}\right)"
        if pb < p or (pb == p and isinstance(node.op, ast.Sub)):
            b = rf"\left({b}\right)"
        op = {ast.Add: " + ", ast.Sub: " - ", ast.Mult: r" \, "}[type(node.op)]
        return a + op + b, p
    if isinstance(node, ast.UnaryOp):
        a, pa = _tex(node.operand, state, mv)
        if isinstance(node.op, ast.USub):
            return "-" + (a if pa >= 2 else rf"\left({a}\right)"), 3
        return a, pa
    if isinstance(node, ast.Call):
        f = node.func.id
        args = [_tex(a, state, mv)[0] for a in node.args]
        if f == "abs":
            return rf"\left|{args[0]}\right|", 9
        if f == "sqrt":
            return rf"\sqrt{{{args[0]}}}", 9
        if f == "square":
            return rf"\left({args[0]}\right)^{{2}}", 9
        if f == "norm":
            return rf"\left\lVert {args[0]} \right\rVert", 9
        if f == "mahal":
            return rf"{_wrap(args[0])}^{{\top}} \boldsymbol{{\Sigma}}_0^{{-1}} {_wrap(args[0])}", 8
        if f == "white":
            return rf"\mathbf{{L}}_0^{{-1}} {_wrap(args[0])}", 8
        if f in ("sum", "mean") and len(args) == 1:
            return (rf"\sum_{{j=1}}^{{p}} {_wrap(args[0])}_{{j}}" if f == "sum"
                    else rf"\frac{{1}}{{p}}\sum_{{j=1}}^{{p}} {_wrap(args[0])}_{{j}}"), 8
        if f in ("max", "min") and len(args) == 1:
            return rf"\{f}_{{1 \le j \le p}} {_wrap(args[0])}_{{j}}", 8
        if f in ("max", "min"):
            return rf"\{f}\left({', '.join(args)}\right)", 9
        if f in ("exp", "log", "tanh"):
            return rf"\{f}\left({args[0]}\right)", 9
        return rf"\operatorname{{{f}}}\left({', '.join(args)}\right)", 9
    if isinstance(node, ast.Subscript):
        a, _ = _tex(node.value, state, mv)
        return f"{_wrap(a)}_{{[{node.slice.value + 1}]}}", 9
    if isinstance(node, ast.Compare):
        a, _ = _tex(node.left, state, mv)
        b, _ = _tex(node.comparators[0], state, mv)
        op = {ast.Gt: ">", ast.GtE: r"\ge", ast.Lt: "<", ast.LtE: r"\le"}[type(node.ops[0])]
        return rf"\mathbb{{1}}\{{{a} {op} {b}\}}", 9
    if isinstance(node, ast.IfExp):
        c, _ = _tex(node.test, state, mv)
        a, _ = _tex(node.body, state, mv)
        b, _ = _tex(node.orelse, state, mv)
        return rf"\begin{{cases}} {a}, & {c} \\ {b}, & \text{{otherwise}} \end{{cases}}", 9
    return ast.unparse(node), 9


def _wrap(s: str) -> str:
    return s if re.fullmatch(r"\\?[A-Za-z{}\\_^0-9\-]+", s) else rf"\left({s}\right)"


def formula_latex(defn: Dict[str, Any], multivariate: Optional[bool] = None) -> List[str]:
    """把公式写法转成 LaTeX 等式列表（每个赋值一行）。"""
    stmts, _, _ = parse_formula_text(defn.get("text", ""))
    mv = (defn.get("family") == "multivariate") if multivariate is None else multivariate
    assigned = {s[0] for s in stmts}
    out = []
    for name, expr, _ in stmts:
        lhs = "S_t" if name == "stat" else _tex_name(name, assigned)
        out.append(f"{lhs} = {_tex(expr, assigned, mv)[0]}")
    return out


# ====================================================================== 接入控制图库
CUSTOM_PREFIX = "custom_"


def chart_class(defn: Dict[str, Any]):
    """由保存的定义生成一个控制图库类（与库里的 EWMA、MEWMA 等同一接口）。"""
    from ..charts.base import Chart, Param
    from ..charts.multivariate import MultivariateChart

    key = str(defn["id"])
    if not key.startswith(CUSTOM_PREFIX):
        raise CustomStatError("自定义统计量的编号须以 custom_ 开头")
    family = defn.get("family", "univariate")
    if family not in FAMILIES:
        raise CustomStatError("family 须为 univariate 或 multivariate")
    direction = defn.get("direction", "upper")
    if direction not in DIRECTIONS:
        raise CustomStatError("方向须为 upper 或 two_sided")
    comp = compile_definition(defn)
    title = str(defn.get("name") or key)[:60]
    short = re.sub(r"[\s,()=]+", "_", title).strip("_")[:30] or key
    h_hi = float(defn.get("h_hi") or (15.0 if family == "multivariate" else 3.5))
    params = tuple(Param(p["name"], float(p["default"]), p.get("label") or p["name"], "自定义参数")
                   for p in comp.params)
    base = MultivariateChart if family == "multivariate" else Chart

    class CustomChart(base):
        def __init__(self, **kw):
            super().__init__(**kw)
            self._ctx = Ctx(1)

        def start(self, n):
            p = getattr(self, "p", 1) if family == "multivariate" else 1
            if family == "multivariate" and self.mean is None:
                raise ValueError("多元自定义统计量需要先设定在控均值和协方差")
            return comp.start(n, p, self.params)

        def step(self, st, y, t):
            raw = comp.step(st, y, t, self.params, self._ctx)
            return finish_stat(raw, y.shape[0], t, direction)

        def prepare(self):
            self._ctx = Ctx(self.p, self.cov)

        def h_hi_for(self):
            return h_hi

        def label(self):
            shown = [f"{p.name}={self.params[p.name]:g}" for p in self.PARAMS if self.params[p.name] != p.default]
            return f"{short}({','.join(shown)})" if shown else short

        def describe(self):
            d = super().describe()
            d.update({"custom": True, "kind": defn.get("kind"), "direction": direction,
                      "description": defn.get("description", "")})
            return d

    CustomChart.__name__ = CustomChart.__qualname__ = f"Custom_{key[len(CUSTOM_PREFIX):]}"
    CustomChart.key = key
    CustomChart.title = title
    CustomChart.family = family
    CustomChart.detects = (str(defn.get("detects") or defn.get("description") or "自定义统计量")[:120])
    CustomChart.reference = "自定义统计量（方法论模块）"
    CustomChart.note = ("公式：" + " ; ".join(s.strip() for s in str(defn.get("text", "")).splitlines() if s.strip())[:300]
                        if defn.get("kind") == "formula" else "代码定义的统计量（Python 函数，numpy 子集）")
    CustomChart.PARAMS = params
    CustomChart.h_hi = h_hi
    CustomChart.custom = True
    CustomChart.origin = "local_custom"
    if family == "multivariate":
        CustomChart.min_dim = 2
    return CustomChart


def register(defn: Dict[str, Any]):
    """登记到控制图库（spc_lab.charts.REGISTRY）；同编号重复登记时替换。返回登记的类。"""
    from ..charts import REGISTRY
    cls = chart_class(defn)
    REGISTRY[cls.key] = cls
    return cls


def unregister(key: str) -> bool:
    from ..charts import REGISTRY
    if not str(key).startswith(CUSTOM_PREFIX):
        return False
    return REGISTRY.pop(key, None) is not None


def registered_keys() -> List[str]:
    from ..charts import REGISTRY
    return [k for k in REGISTRY if k.startswith(CUSTOM_PREFIX)]
