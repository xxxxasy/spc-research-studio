"""因果结构方程模型（SEM）模拟数据生成器。

用途：按研究者写下的结构方程生成"带因果结构"的模拟数据集，并在某个根因变量上注入故障，
故障沿因果图向下游传播，同时给出可用于故障定位 / 根因分析的真实标签。

模型写法（每行一个方程，# 后面是注释）::

    x1 = e1
    x2 = 0.8*x1 + e2
    x3 = 0.5*x2[t-1] + 0.3*x3[t-1] + sin(x1) + e3
    x2 ~ normal(0.5)          # 噪声分布与标准差：normal(sd) / t(sd, df=5) / uniform(sd)

- ``x[t-k]`` 表示 k 期滞后（k 为 0–20 的整数，``x[t]`` 与 ``x`` 相同）；含滞后项的是动态模型，否则是静态模型。
- 噪声项：方程里的 ``e``、``e_变量名``，或与变量名末尾数字相同的 ``e2`` 都表示"本变量自己的噪声"，
  各变量的噪声相互独立；不能引用别的变量的噪声。
- 只允许：数字、变量名、滞后下标、+ − * / **、一元负号、函数 sin cos tanh exp log sqrt abs max min clip、常数 pi。
  其他写法（属性访问、下标切片、lambda、比较、字符串、未知函数……）一律拒绝。解析用 ast 模块逐个节点检查，
  不对用户文字调用 eval / exec。

故障注入（两种方式，便于对比）：

- ``mode="propagate"``（默认，"过程故障"）：把故障项加进根因变量的结构方程，
  即 x_root = g(父变量) + e_root + f(t)，于是故障通过方程传到所有下游变量（含滞后传播）；
  方差类故障把根因变量的噪声 e_root 放大 √(1+δ) 倍。
- ``mode="sensor"``（"传感器故障"）：只改变根因变量的观测值，不进入方程，不向下游传播。

故障幅度 δ 以根因变量的噪声标准差为单位（与控制台其他页面"δ 个 σ"的习惯一致）。
时间 t 从 1 开始计数，τ 是故障开始的时刻（含）；动态模型先丢掉 burn_in 个预热点，τ 按丢掉之后的时刻算。

标签列：fault（0/1，t≥τ 记 1）、fault_type、root_cause、affected（该时刻分布已经改变的变量，
按因果图的后代计算，各变量开始受影响的时刻 = τ + 从根因出发的最短路径滞后之和）。
"""
from __future__ import annotations

import ast
import math
import re
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

LIMITS = {"variables": 30, "n": 100000, "lag": 20, "expr_len": 500, "text_len": 30000, "burn_in": 5000}
FUNCS_1 = ("sin", "cos", "tanh", "exp", "log", "sqrt", "abs")
FUNCS = FUNCS_1 + ("max", "min", "clip")
CONSTS = {"pi": math.pi}
NOISE_DISTS = ("normal", "t", "uniform")
FAULT_TYPES = ("mean_shift", "variance_scale", "drift", "cyclic", "spike")
FAULT_NAMES = {"mean_shift": "均值偏移", "variance_scale": "方差放大", "drift": "渐进漂移",
               "cyclic": "周期扰动", "spike": "随机尖峰"}
RESERVED = set(FUNCS) | set(CONSTS) | {"e", "t", "normal", "uniform"}
_NAME_RE = re.compile(r"^[^\W\d]\w{0,39}$")
_OP_NAMES = {ast.Add: "+", ast.Sub: "−", ast.Mult: "*", ast.Div: "/", ast.Pow: "**"}


class CausalError(ValueError):
    """模型写法或参数不合法（中文说明，直接显示给用户）。"""


# ====================================================================== 解析与安全检查
class _Ref:
    """方程里对变量（含滞后）或噪声的引用。"""
    __slots__ = ("kind", "var", "lag")

    def __init__(self, kind: str, var: str, lag: int = 0):
        self.kind, self.var, self.lag = kind, var, lag


def _check_name(name: str) -> str:
    name = str(name).strip()
    if not _NAME_RE.match(name):
        raise CausalError(f"变量名「{name}」不合法：须以字母或汉字开头，只含字母、数字、下划线、汉字，最长 40 个字符")
    if name in RESERVED or name.startswith("_") or re.fullmatch(r"e\d+|e_.*", name):
        raise CausalError(f"变量名「{name}」与保留字或噪声名冲突（不能用 {', '.join(sorted(RESERVED))}、e1、e_x 这类名字）")
    return name


def _noise_names(var: str, index: int) -> set:
    names = {"e", f"e_{var}"}
    m = re.search(r"(\d+)$", var)
    names.add(f"e{m.group(1)}" if m else f"e{index + 1}")
    return names


def _lag_of(sl: ast.AST, src: str) -> int:
    """解析下标 [t-k] / [t]，返回 k。"""
    if isinstance(sl, ast.Name) and sl.id == "t":
        return 0
    if (isinstance(sl, ast.BinOp) and isinstance(sl.op, ast.Sub) and isinstance(sl.left, ast.Name)
            and sl.left.id == "t" and isinstance(sl.right, ast.Constant) and type(sl.right.value) is int):
        k = sl.right.value
        if not 0 <= k <= LIMITS["lag"]:
            raise CausalError(f"滞后阶数须在 0–{LIMITS['lag']} 之间：{src}")
        return k
    raise CausalError(f"下标只能写成 [t-k]（k 为非负整数）或 [t]：{src}")


def _validate(node: ast.AST, var: str, own_noise: set, variables: set, refs: List[_Ref]) -> None:
    """逐节点白名单检查；收集引用到的变量与噪声。"""
    seg = lambda n: ast.unparse(n)  # noqa: E731
    if isinstance(node, ast.Constant):
        if type(node.value) not in (int, float):
            raise CausalError(f"只允许数字常数，不允许 {seg(node)}")
        return
    if isinstance(node, ast.Name):
        nm = node.id
        if nm in CONSTS:
            return
        if nm in own_noise:
            refs.append(_Ref("noise", var))
            return
        if nm in variables:
            refs.append(_Ref("var", nm, 0))
            return
        if nm in FUNCS:
            raise CausalError(f"函数 {nm} 后面要加括号，例如 {nm}(x1)")
        if nm == "t":
            raise CausalError("t 只能出现在滞后下标里，例如 x1[t-1]")
        if re.fullmatch(r"e\d*|e_.*", nm):
            raise CausalError(f"「{var}」的方程只能用自己的噪声（{'、'.join(sorted(own_noise))}），不能用 {nm}")
        raise CausalError(f"未知的名字「{nm}」：变量须先有自己的方程（例如 {nm} = e）")
    if isinstance(node, ast.Subscript):
        if not isinstance(node.value, ast.Name):
            raise CausalError(f"不允许的下标写法：{seg(node)}")
        nm = node.value.id
        lag = _lag_of(node.slice, seg(node))
        if nm in own_noise:
            raise CausalError(f"噪声项不能带滞后下标：{seg(node)}")
        if nm not in variables:
            raise CausalError(f"未知的变量「{nm}」：{seg(node)}")
        refs.append(_Ref("var", nm, lag))
        return
    if isinstance(node, ast.BinOp):
        if type(node.op) not in _OP_NAMES:
            hint = "（乘方请用 **）" if isinstance(node.op, ast.BitXor) else ""
            raise CausalError(f"不允许的运算符：{seg(node)}{hint}")
        _validate(node.left, var, own_noise, variables, refs)
        _validate(node.right, var, own_noise, variables, refs)
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.USub, ast.UAdd)):
            raise CausalError(f"不允许的写法：{seg(node)}")
        _validate(node.operand, var, own_noise, variables, refs)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCS:
            fn = node.func.id if isinstance(node.func, ast.Name) else seg(node.func)
            raise CausalError(f"未知函数「{fn}」：只允许 {', '.join(FUNCS)}")
        if node.keywords:
            raise CausalError(f"函数不接受关键字参数：{seg(node)}")
        fn, k = node.func.id, len(node.args)
        if (fn in FUNCS_1 and k != 1) or (fn in ("max", "min") and k < 2) or (fn == "clip" and k != 3):
            need = {"max": "至少 2 个", "min": "至少 2 个", "clip": "3 个（值, 下限, 上限）"}.get(fn, "1 个")
            raise CausalError(f"函数 {fn} 需要 {need}参数：{seg(node)}")
        for a in node.args:
            if isinstance(a, ast.Starred):
                raise CausalError(f"不允许的写法：{seg(node)}")
            _validate(a, var, own_noise, variables, refs)
        return
    kind = {ast.Attribute: "属性访问", ast.Lambda: "lambda", ast.Compare: "比较运算", ast.BoolOp: "逻辑运算",
            ast.IfExp: "条件表达式", ast.List: "列表", ast.Tuple: "元组", ast.Dict: "字典"}.get(type(node), type(node).__name__)
    raise CausalError(f"不允许的写法（{kind}）：{seg(node)}")


def _parse_expr(src: str, var: str) -> ast.AST:
    src = str(src).strip()
    if not src:
        raise CausalError(f"「{var}」的方程右边是空的")
    if len(src) > LIMITS["expr_len"]:
        raise CausalError(f"「{var}」的方程太长（超过 {LIMITS['expr_len']} 个字符）")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError:
        hint = "（乘方请用 **）" if "^" in src else ""
        raise CausalError(f"「{var}」的方程有语法错误：{src}{hint}")
    return tree.body


# ====================================================================== 编译成求值函数（不使用 eval）
_NP_FUNCS = {"sin": np.sin, "cos": np.cos, "tanh": np.tanh, "exp": np.exp, "log": np.log, "sqrt": np.sqrt,
             "abs": np.abs, "max": lambda *a: _reduce(np.maximum, a), "min": lambda *a: _reduce(np.minimum, a),
             "clip": lambda x, lo, hi: np.minimum(np.maximum(x, lo), hi)}
_PY_FUNCS = {"sin": math.sin, "cos": math.cos, "tanh": math.tanh, "exp": math.exp, "log": math.log,
             "sqrt": math.sqrt, "abs": abs, "max": max, "min": min, "clip": lambda x, lo, hi: min(max(x, lo), hi)}


def _reduce(f, args):
    out = args[0]
    for a in args[1:]:
        out = f(out, a)
    return out


class _Ctx:
    """求值环境。向量模式：cols[j] 为整列数组；标量模式：X[t][j] 为第 t 期取值。"""
    __slots__ = ("cols", "X", "t", "noise", "hist")

    def __init__(self):
        self.cols, self.X, self.t, self.noise, self.hist = None, None, 0, 0.0, None


def _compile(node: ast.AST, index: Dict[str, int], own_noise: set, scalar: bool):
    """把已检查过的表达式编译成以 _Ctx 为参数的闭包。"""
    if isinstance(node, ast.Constant):
        v = float(node.value)
        return lambda c: v
    if isinstance(node, ast.Name):
        if node.id in CONSTS:
            v = CONSTS[node.id]
            return lambda c: v
        if node.id in own_noise:
            return lambda c: c.noise
        j = index[node.id]
        if scalar:
            return lambda c: c.X[c.t][j]
        return lambda c: c.cols[j]
    if isinstance(node, ast.Subscript):
        j, lag = index[node.value.id], _lag_of(node.slice, "")
        if scalar:
            if lag == 0:
                return lambda c: c.X[c.t][j]

            def f(c):
                r = c.t - lag
                return c.X[r][j] if r >= 0 else 0.0
            return f
        if lag:
            # 向量模式里的滞后项只在“多条路径并行逐期推进”（SemBatch）时出现：hist(j, lag) 给出各条路径 lag 期前的值
            return lambda c: c.hist(j, lag)
        return lambda c: c.cols[j]
    if isinstance(node, ast.BinOp):
        a, b = _compile(node.left, index, own_noise, scalar), _compile(node.right, index, own_noise, scalar)
        op = type(node.op)
        if op is ast.Add:
            return lambda c: a(c) + b(c)
        if op is ast.Sub:
            return lambda c: a(c) - b(c)
        if op is ast.Mult:
            return lambda c: a(c) * b(c)
        if op is ast.Div:
            return lambda c: a(c) / b(c)
        if scalar:
            def pw(c):
                r = a(c) ** b(c)
                if isinstance(r, complex):
                    raise ValueError("负数的非整数次方")
                return r
            return pw
        return lambda c: np.power(a(c), b(c))
    if isinstance(node, ast.UnaryOp):
        a = _compile(node.operand, index, own_noise, scalar)
        return (lambda c: -a(c)) if isinstance(node.op, ast.USub) else a
    if isinstance(node, ast.Call):
        fn = (_PY_FUNCS if scalar else _NP_FUNCS)[node.func.id]
        args = [_compile(x, index, own_noise, scalar) for x in node.args]
        if len(args) == 1:
            a0 = args[0]
            return lambda c: fn(a0(c))
        return lambda c: fn(*[g(c) for g in args])
    raise CausalError("内部错误：未检查的表达式")


# ====================================================================== 线性分解（求边的系数）
def _has_refs(node: ast.AST, names: set) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and n.id in names:
            return True
    return False


def _const_value(node: ast.AST) -> float:
    f = _compile(node, {}, set(), True)
    try:
        v = float(f(_Ctx()))
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        raise CausalError(f"常数表达式无法计算：{ast.unparse(node)}")
    if not math.isfinite(v):
        raise CausalError(f"常数表达式无法计算：{ast.unparse(node)}")
    return v


def _linear(node: ast.AST, ref_names: set, own_noise: set):
    """若表达式关于变量与噪声是线性的，返回 (系数 {(var, lag): c}, 噪声系数, 常数)；否则返回 None。"""
    if not _has_refs(node, ref_names | own_noise):
        return {}, 0.0, _const_value(node)
    if isinstance(node, ast.Name):
        if node.id in own_noise:
            return {}, 1.0, 0.0
        return {(node.id, 0): 1.0}, 0.0, 0.0
    if isinstance(node, ast.Subscript):
        return {(node.value.id, _lag_of(node.slice, "")): 1.0}, 0.0, 0.0
    if isinstance(node, ast.UnaryOp):
        r = _linear(node.operand, ref_names, own_noise)
        if r is None or isinstance(node.op, ast.UAdd):
            return r
        return {k: -v for k, v in r[0].items()}, -r[1], -r[2]
    if isinstance(node, ast.BinOp):
        op = type(node.op)
        if op in (ast.Add, ast.Sub):
            a, b = _linear(node.left, ref_names, own_noise), _linear(node.right, ref_names, own_noise)
            if a is None or b is None:
                return None
            s = 1.0 if op is ast.Add else -1.0
            co = dict(a[0])
            for k, v in b[0].items():
                co[k] = co.get(k, 0.0) + s * v
            return co, a[1] + s * b[1], a[2] + s * b[2]
        if op is ast.Mult:
            for x, y in ((node.left, node.right), (node.right, node.left)):
                if not _has_refs(x, ref_names | own_noise):
                    k = _const_value(x)
                    r = _linear(y, ref_names, own_noise)
                    if r is None:
                        return None
                    return {kk: k * v for kk, v in r[0].items()}, k * r[1], k * r[2]
            return None
        if op is ast.Div and not _has_refs(node.right, ref_names | own_noise):
            k = _const_value(node.right)
            if k == 0:
                raise CausalError(f"除数为 0：{ast.unparse(node)}")
            r = _linear(node.left, ref_names, own_noise)
            if r is None:
                return None
            return {kk: v / k for kk, v in r[0].items()}, r[1] / k, r[2] / k
    return None


def _terms(node: ast.AST, sign: float = 1.0) -> List[Tuple[float, ast.AST]]:
    """把顶层加减拆成带符号的项。"""
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        return _terms(node.left, sign) + _terms(node.right, sign if isinstance(node.op, ast.Add) else -sign)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return _terms(node.operand, -sign)
    return [(sign, node)]


def _refs_in(node: ast.AST, variables: set) -> List[Tuple[str, int]]:
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in variables:
            out.append((n.value.id, _lag_of(n.slice, "")))
    lagged_names = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Subscript)}
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and n.id in variables and id(n) not in lagged_names:
            out.append((n.id, 0))
    return out


def _fmt(v: float) -> str:
    """写回方程文本的数字：最短的、读回来与原值完全相同的写法（以前只留 6 位有效数字，图→方程会改掉系数）；
    不用科学记数法。"""
    v = float(v)
    s = repr(v)
    if "e" not in s and "E" not in s:
        return s[:-2] if s.endswith(".0") else s
    for d in range(1, 40):
        t = format(v, f".{d}f").rstrip("0").rstrip(".")
        if float(t) == v:
            return t
    return format(v, ".40f").rstrip("0").rstrip(".")


def _clean(v: float) -> float:
    """同一变量的几个线性项相加后的末位误差（0.1 + 0.2 = 0.30000000000000004）收成 15 位有效数字（只用于几项相加时）。"""
    return float(format(float(v), ".15g"))


# ====================================================================== 模型
class Model:
    """解析后的结构方程模型。"""

    def __init__(self, variables: List[Dict[str, Any]], equations: Dict[str, str], kind: Optional[str] = None):
        if not variables:
            raise CausalError("模型里还没有变量：至少写一个方程，例如 x1 = e1")
        if len(variables) > LIMITS["variables"]:
            raise CausalError(f"变量个数超过上限 {LIMITS['variables']}")
        self.names: List[str] = []
        self.noise: Dict[str, Dict[str, float]] = {}
        for v in variables:
            nm = _check_name(v["name"])
            if nm in self.noise:
                raise CausalError(f"变量「{nm}」重复定义")
            self.names.append(nm)
            self.noise[nm] = _noise_spec(v)
        self.index = {nm: i for i, nm in enumerate(self.names)}
        vs = set(self.names)
        self.src: Dict[str, str] = {}
        self.ast: Dict[str, ast.AST] = {}
        self.own: Dict[str, set] = {}
        self.refs: Dict[str, List[_Ref]] = {}
        for nm in self.names:
            src = equations.get(nm)
            if src is None or not str(src).strip():
                src = "e"
            self.own[nm] = _noise_names(nm, self.index[nm])
            node = _parse_expr(src, nm)
            refs: List[_Ref] = []
            _validate(node, nm, self.own[nm], vs, refs)
            self.src[nm], self.ast[nm], self.refs[nm] = str(src).strip(), node, refs
        extra_eq = set(equations) - vs
        if extra_eq:
            raise CausalError(f"这些方程没有对应的变量：{', '.join(sorted(map(str, extra_eq)))}")
        self.max_lag = max([r.lag for rs in self.refs.values() for r in rs if r.kind == "var"] + [0])
        inferred = "dynamic" if self.max_lag > 0 else "static"
        if kind not in (None, "", "static", "dynamic"):
            raise CausalError("模型类型须为 static（静态）或 dynamic（动态）")
        if kind == "static" and self.max_lag > 0:
            raise CausalError("静态模型不能含滞后项 x[t-k]；含滞后项请选动态模型")
        self.kind = kind or inferred
        self.warnings: List[str] = []
        self._decompose()
        self.order = self._topo()
        self._stability()

    # ------------------------------------------------------------------ 结构
    def _decompose(self) -> None:
        vs = set(self.names)
        self.edges: List[Dict[str, Any]] = []
        self.nodes: List[Dict[str, Any]] = []
        self.linear_all = True
        self.lin: Dict[str, Optional[Tuple[Dict, float, float]]] = {}
        for nm in self.names:
            node, own = self.ast[nm], self.own[nm]
            coef: "OrderedDict[Tuple[str, int], float]" = OrderedDict()
            nonlin: "OrderedDict[Tuple[str, int], bool]" = OrderedDict()
            noise_coef, const, extra = 0.0, 0.0, []
            hits: Dict[Any, int] = {}          # 每个系数由几项相加而来：只有一项时原样保留，几项相加才收末位误差
            for sign, term in _terms(node):
                r = _linear(term, vs, own)
                if r is None:
                    extra.append((sign, term))
                    for key in _refs_in(term, vs):
                        nonlin[key] = True
                    if _has_refs(term, own):
                        self.warnings.append(f"「{nm}」的噪声出现在非线性项里，噪声不再是简单相加")
                    continue
                for k, v in r[0].items():
                    coef[k] = coef.get(k, 0.0) + sign * v
                    hits[k] = hits.get(k, 0) + 1
                if r[1]:
                    hits["noise"] = hits.get("noise", 0) + 1
                if r[2]:
                    hits["const"] = hits.get("const", 0) + 1
                noise_coef += sign * r[1]
                const += sign * r[2]
            full = _linear(node, vs, own)
            self.lin[nm] = full
            if full is None:
                self.linear_all = False
            if not any(r.kind == "noise" for r in self.refs[nm]):
                self.warnings.append(f"「{nm}」的方程没有噪声项，是确定性的")
            keys = list(OrderedDict.fromkeys(list(coef) + list(nonlin)))
            for (p, lag) in keys:
                c = (_clean(coef[(p, lag)]) if hits.get((p, lag), 0) > 1 else coef[(p, lag)]) if (p, lag) in coef else 0.0
                if (p, lag) in nonlin:
                    # 同一父变量既有线性项又有非线性项（如 0.8*x + 0.3*x**2）：边标为非线性，线性部分的系数留在 coef 里
                    # （没有线性项时 coef 为 None），非线性部分在节点的 extra 里；图→方程时两部分都写回
                    self.edges.append({"from": p, "to": nm, "lag": lag, "coef": c if c != 0 else None, "nonlinear": True})
                elif c != 0:
                    self.edges.append({"from": p, "to": nm, "lag": lag, "coef": c, "nonlinear": False})
            extra_src = ""
            for i, (sign, term) in enumerate(extra):
                s = ast.unparse(term)
                if isinstance(term, ast.BinOp) and isinstance(term.op, (ast.Add, ast.Sub)):
                    s = f"({s})"
                extra_src += (("-" if sign < 0 else "") + s) if i == 0 else ((" - " if sign < 0 else " + ") + s)
            self.nodes.append({"name": nm, **self.noise[nm],
                               "noise_coef": _clean(noise_coef) if hits.get("noise", 0) > 1 else noise_coef,
                               "const": _clean(const) if hits.get("const", 0) > 1 else const, "extra": extra_src})
        if len(self.edges) > 400:
            raise CausalError("因果边太多（超过 400 条）")

    def _topo(self) -> List[str]:
        """同期（滞后 0）部分须无环；返回拓扑顺序，有环时指出环路。"""
        parents = {nm: [] for nm in self.names}
        for e in self.edges:
            if e["lag"] == 0:
                if e["from"] == e["to"]:
                    raise CausalError(f"「{e['to']}」的方程里同期引用了自己；自反馈请写成滞后项 {e['to']}[t-1]")
                parents[e["to"]].append(e["from"])
        state, order, stack = {}, [], []

        def visit(v):
            state[v] = 1
            stack.append(v)
            for p in parents[v]:
                if state.get(p) == 1:
                    cyc = stack[stack.index(p):] + [p]
                    raise CausalError("同期因果关系有环：" + " ← ".join(cyc) +
                                      "。静态部分必须无环；反馈关系请用滞后项（例如 x[t-1]）表示")
                if p not in state:
                    visit(p)
            stack.pop()
            state[v] = 2
            order.append(v)

        for v in self.names:
            if v not in state:
                visit(v)
        return order

    def _stability(self) -> None:
        if self.max_lag == 0:
            return
        p, L = len(self.names), self.max_lag
        B = np.zeros((L + 1, p, p))
        nonlin_lag = False
        for e in self.edges:
            if e["nonlinear"]:
                nonlin_lag |= e["lag"] > 0
            if e["coef"] is None:
                continue
            B[e["lag"], self.index[e["to"]], self.index[e["from"]]] += e["coef"]
        A = np.linalg.inv(np.eye(p) - B[0])
        comp = np.zeros((p * L, p * L))
        for k in range(1, L + 1):
            comp[:p, (k - 1) * p:k * p] = A @ B[k]
        if L > 1:
            comp[p:, :-p] = np.eye(p * (L - 1))
        rho = float(np.max(np.abs(np.linalg.eigvals(comp)))) if comp.size else 0.0
        self.spectral_radius = rho
        if rho >= 1:
            self.warnings.append(f"动态线性部分不平稳：伴随矩阵谱半径 {rho:.3f} ≥ 1，序列会发散或呈单位根行为，"
                                 "请减小滞后系数")
        elif rho > 0.98:
            self.warnings.append(f"动态线性部分接近不平稳（谱半径 {rho:.3f}），需要较长的预热期")
        if nonlin_lag:
            self.warnings.append("滞后项中有非线性部分，稳定性检查只考虑了线性部分")

    # ------------------------------------------------------------------ 输出
    def text(self) -> str:
        lines = [f"{nm} = {self.src[nm]}" for nm in self.names]
        lines += _noise_lines(self.nodes)
        return "\n".join(lines)

    def descendants(self, root: str) -> Dict[str, int]:
        """从 root 出发沿因果边可达的变量及最短累计滞后（root 本身为 0）。"""
        best = {root: 0}
        children: Dict[str, List[Tuple[str, int]]] = {}
        for e in self.edges:
            children.setdefault(e["from"], []).append((e["to"], e["lag"]))
        changed = True
        while changed:   # Bellman-Ford 式松弛（图很小）
            changed = False
            for u in list(best):
                for v, lag in children.get(u, []):
                    d = best[u] + lag
                    if d < best.get(v, 10**9):
                        best[v] = d
                        changed = True
        return best

    def layout(self) -> Dict[str, Dict[str, float]]:
        """按同期拓扑层次自左向右分层排放节点。"""
        level = {}
        parents = {nm: [e["from"] for e in self.edges if e["to"] == nm and e["lag"] == 0] for nm in self.names}
        for v in self.order:
            level[v] = 1 + max([level[p] for p in parents[v]] + [-1])
        cols: Dict[int, List[str]] = {}
        for v in self.names:
            cols.setdefault(level[v], []).append(v)
        tallest = max(len(c) for c in cols.values())
        pos = {}
        for lv, vs in cols.items():
            off = (tallest - len(vs)) * 45
            for i, v in enumerate(vs):
                pos[v] = {"x": 90 + lv * 170, "y": 70 + off + i * 90}
        return pos

    def summary(self) -> Dict[str, Any]:
        return {"variables": self.names, "equations": dict(self.src), "nodes": self.nodes, "edges": self.edges,
                "order": self.order, "kind": self.kind, "max_lag": self.max_lag, "linear": self.linear_all,
                "warnings": list(dict.fromkeys(self.warnings)), "layout": self.layout(), "text": self.text(),
                "spectral_radius": getattr(self, "spectral_radius", None)}


def _noise_spec(v: Dict[str, Any]) -> Dict[str, float]:
    dist = v.get("noise", "normal") or "normal"
    if dist not in NOISE_DISTS:
        raise CausalError(f"噪声分布须为 {', '.join(NOISE_DISTS)} 之一")
    try:
        sd = float(v.get("noise_sd", 1.0) if v.get("noise_sd") is not None else 1.0)
        df = float(v.get("df", 5.0) if v.get("df") is not None else 5.0)
    except (TypeError, ValueError):
        raise CausalError("噪声标准差和自由度须为数字")
    if not (0 <= sd <= 1e6) or sd != sd:
        raise CausalError(f"「{v.get('name')}」的噪声标准差须在 0–1e6 之间")
    if dist == "t" and not 2.1 <= df <= 1000:
        raise CausalError("t 分布自由度须在 2.1–1000 之间")
    return {"noise_sd": sd, "noise": dist, "df": df}


def _noise_lines(nodes: List[Dict[str, Any]]) -> List[str]:
    out = []
    for n in nodes:
        sd = 1.0 if n.get("noise_sd") is None else float(n["noise_sd"])
        dist = n.get("noise") or "normal"
        if sd == 1.0 and dist == "normal":
            continue
        if dist == "t":
            out.append(f"{n['name']} ~ t({_fmt(sd)}, df={_fmt(n.get('df') or 5.0)})")
        else:
            out.append(f"{n['name']} ~ {dist}({_fmt(sd)})")
    return out


# ====================================================================== 文本 ↔ 模型
def _parse_noise_line(lhs: str, rhs: str, lineno: int) -> Dict[str, Any]:
    try:
        node = ast.parse(rhs.strip(), mode="eval").body
    except SyntaxError:
        node = None
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in NOISE_DISTS):
        raise CausalError(f"第 {lineno} 行：噪声写法应为 {lhs} ~ normal(sd)、t(sd, df=5) 或 uniform(sd)")
    vals = []
    for a in node.args:
        if not isinstance(a, ast.Constant) or type(a.value) not in (int, float):
            raise CausalError(f"第 {lineno} 行：噪声参数须为数字")
        vals.append(float(a.value))
    kw = {}
    for k in node.keywords:
        if k.arg != "df" or not isinstance(k.value, ast.Constant) or type(k.value.value) not in (int, float):
            raise CausalError(f"第 {lineno} 行：只接受参数 df=数字")
        kw["df"] = float(k.value.value)
    if len(vals) > 1:
        raise CausalError(f"第 {lineno} 行：括号里只写标准差，例如 normal(0.5)")
    spec = {"noise": node.func.id, "noise_sd": vals[0] if vals else 1.0}
    if "df" in kw:
        spec["df"] = kw["df"]
    return spec


def parse_text(text: str, kind: Optional[str] = None) -> Model:
    """把多行方程文本解析成 Model。"""
    text = str(text or "")
    if len(text) > LIMITS["text_len"]:
        raise CausalError(f"方程文本太长（超过 {LIMITS['text_len']} 个字符）")
    eqs: "OrderedDict[str, str]" = OrderedDict()
    noise: Dict[str, Dict[str, Any]] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if re.match(r"^[^=~]+~", line):
            lhs, rhs = line.split("~", 1)
            nm = _check_name(lhs.strip())
            noise[nm] = _parse_noise_line(nm, rhs, lineno)
            continue
        if "=" not in line or line.count("=") > 1:
            raise CausalError(f"第 {lineno} 行应写成「变量 = 表达式」：{line}")
        lhs, rhs = (s.strip() for s in line.split("=", 1))
        m = re.fullmatch(r"(.+?)\s*\[\s*t\s*\]", lhs)
        if m:
            lhs = m.group(1)
        nm = _check_name(lhs)
        if nm in eqs:
            raise CausalError(f"变量「{nm}」有两个方程（第 {lineno} 行）")
        eqs[nm] = rhs
    if len(eqs) > LIMITS["variables"]:
        raise CausalError(f"变量个数超过上限 {LIMITS['variables']}")
    missing = set(noise) - set(eqs)
    if missing:
        raise CausalError(f"这些变量只写了噪声、没有方程：{', '.join(sorted(missing))}")
    variables = [{"name": nm, **noise.get(nm, {})} for nm in eqs]
    return Model(variables, eqs, kind)


def from_spec(spec: Any) -> Model:
    """接受方程文本，或 {variables, equations, kind}，或 {text, kind}。"""
    if isinstance(spec, str):
        return parse_text(spec)
    if not isinstance(spec, dict):
        raise CausalError("模型须为方程文本或 {variables, equations} 对象")
    kind = spec.get("kind") or None
    if spec.get("text") is not None and not spec.get("equations"):
        return parse_text(spec["text"], kind)
    variables = spec.get("variables") or []
    equations = spec.get("equations") or {}
    if not isinstance(variables, list) or not isinstance(equations, dict):
        raise CausalError("variables 须为列表，equations 须为对象")
    variables = [v if isinstance(v, dict) else {"name": v} for v in variables]
    known = {str(v.get("name", "")).strip() for v in variables}
    variables += [{"name": k} for k in equations if k not in known]
    return Model(variables, {str(k): v for k, v in equations.items()}, kind)


def graph_to_equations(graph: Dict[str, Any]) -> str:
    """由图（节点 + 线性边）生成方程文本。

    graph = {nodes: [{name, noise_sd, noise, df, extra, const, noise_coef}], edges: [{from, to, coef, lag}]}；
    coef 为数字的边写成线性项；nonlinear 为 true 的边的非线性部分保存在节点的 extra 里原样输出，它同时有线性部分时
    （同一父变量既有线性项又有非线性项）coef 是线性部分的系数，照样写回；coef 为 null 的边只有非线性部分。
    """
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise CausalError("图的格式不对：变量和连线须为列表，请刷新页面后再试")
    if not nodes:
        raise CausalError("图里还没有变量")
    if len(nodes) > LIMITS["variables"]:
        raise CausalError(f"变量个数超过上限 {LIMITS['variables']}")
    if len(edges) > 400:
        raise CausalError("因果边太多（超过 400 条）")
    names, seen = [], set()
    for n in nodes:
        nm = _check_name(n.get("name", "") if isinstance(n, dict) else n)
        if nm in seen:
            raise CausalError(f"变量「{nm}」重复")
        seen.add(nm)
        names.append(nm)
    incoming: Dict[str, Dict[Tuple[str, int], float]] = {nm: OrderedDict() for nm in names}
    for e in edges:
        if not isinstance(e, dict) or e.get("coef") is None:
            continue
        if not isinstance(e.get("from"), str) or not isinstance(e.get("to"), str):
            raise CausalError("有一条连线的起点或终点没有选变量")
        a, b = e["from"].strip(), e["to"].strip()
        if a not in seen or b not in seen:
            raise CausalError(f"边 {a} → {b} 连到了不存在的变量")
        try:
            coef, lag = float(e["coef"]), int(e.get("lag", 0) or 0)
        except (TypeError, ValueError):
            raise CausalError(f"边 {a} → {b} 的系数或滞后不是数字")
        if not math.isfinite(coef):
            raise CausalError(f"边 {a} → {b} 的系数不是有限数字")
        if not 0 <= lag <= LIMITS["lag"]:
            raise CausalError(f"滞后须在 0–{LIMITS['lag']} 之间（边 {a} → {b}）")
        if a == b and lag == 0:
            raise CausalError(f"「{a}」不能同期指向自己；自反馈请把滞后设为 1 以上")
        incoming[b][(a, lag)] = incoming[b].get((a, lag), 0.0) + coef
    lines = []
    for i, n in enumerate(nodes):
        n = n if isinstance(n, dict) else {"name": n}
        nm = names[i]
        parts: List[Tuple[float, str]] = []
        try:
            const = float(n.get("const", 0) or 0)
            ncoef = float(n.get("noise_coef", 1) if n.get("noise_coef") is not None else 1)
        except (TypeError, ValueError):
            raise CausalError(f"「{nm}」的常数项或噪声系数不是数字")
        if const:
            parts.append((const, ""))
        order = sorted(incoming[nm].items(), key=lambda kv: (kv[0][1], names.index(kv[0][0])))
        for (p, lag), c in order:
            if c == 0:
                continue
            parts.append((c, p if lag == 0 else f"{p}[t-{lag}]"))
        rhs = ""
        for c, term in parts:
            mag = abs(c)
            body = _fmt(mag) if term == "" else (term if mag == 1 else f"{_fmt(mag)}*{term}")
            rhs += (("-" if c < 0 else "") + body) if not rhs else ((" - " if c < 0 else " + ") + body)
        extra = str(n.get("extra") or "").strip()
        if extra:
            if len(extra) > LIMITS["expr_len"]:
                raise CausalError(f"「{nm}」的非线性部分太长")
            if not rhs:
                rhs = extra
            elif extra.startswith("-"):
                rhs += " - " + extra[1:].lstrip()
            else:
                rhs += " + " + extra
        if ncoef:
            m = re.search(r"(\d+)$", nm)
            ename = f"e{m.group(1)}" if m else f"e_{nm}"
            body = ename if abs(ncoef) == 1 else f"{_fmt(abs(ncoef))}*{ename}"
            rhs += (("-" if ncoef < 0 else "") + body) if not rhs else ((" - " if ncoef < 0 else " + ") + body)
        lines.append(f"{nm} = {rhs or '0'}")
    lines += _noise_lines([{**(n if isinstance(n, dict) else {}), "name": names[i]} for i, n in enumerate(nodes)])
    return "\n".join(lines)


# ====================================================================== 故障
def parse_faults(fault: Any, model: Model, n: int) -> List[Dict[str, Any]]:
    """把故障设置整理成列表；fault 可为 None、单个字典（root 可为列表）或字典列表。"""
    if not fault:
        return []
    items = fault if isinstance(fault, list) else [fault]
    if len(items) > 10:
        raise CausalError("一次最多注入 10 个故障")
    out = []
    for f in items:
        if not isinstance(f, dict):
            raise CausalError("故障设置格式不对")
        ftype = f.get("type", "mean_shift")
        if ftype in (None, "", "none"):
            continue
        if ftype not in FAULT_TYPES:
            raise CausalError(f"故障类型须为 {', '.join(FAULT_TYPES)} 之一")
        roots = f.get("root")
        roots = roots if isinstance(roots, list) else [roots]
        mode = f.get("mode", "propagate") or "propagate"
        if mode not in ("propagate", "sensor"):
            raise CausalError("故障方式须为 propagate（沿方程传播）或 sensor（传感器故障，只改观测值）")
        try:
            delta = float(f.get("delta", 1.0))
            tau = int(f.get("tau", max(1, n // 2)))
            period = float(f.get("period", f.get("drift_period", 50.0)))
            prob = float(f.get("prob", 0.05))
        except (TypeError, ValueError):
            raise CausalError("故障参数须为数字")
        if not -100 <= delta <= 100 or delta != delta:
            raise CausalError("δ 须在 −100–100 之间")
        if ftype == "variance_scale" and delta <= -1:
            raise CausalError("方差放大故障要求 δ > −1")
        if not 1 <= tau <= n:
            raise CausalError(f"τ 须在 1–{n} 之间")
        if not 1 <= period <= 1e6:
            raise CausalError("周期须在 1–1e6 之间")
        if not 0 < prob <= 1:
            raise CausalError("尖峰概率须在 (0, 1] 之间")
        for r in roots:
            r = r.strip() if isinstance(r, str) else ""
            if r not in model.index:
                raise CausalError(f"故障根因「{r}」不是模型里的变量" if r else "请选择故障根因变量")
            out.append({"root": r, "type": ftype, "delta": delta, "tau": tau, "period": period, "prob": prob,
                        "mode": mode})
    return out


def _fault_terms(f: Dict[str, Any], T: int, offset: int, sd: float, rng: np.random.Generator):
    """返回 (加性项, 噪声倍数)，长度 T（含预热段，故障只在 t ≥ τ 生效）。"""
    add = np.zeros(T)
    scale = np.ones(T)
    start = offset + f["tau"] - 1
    k = np.arange(T - start, dtype=float)       # 故障开始后的第几期（0 起）
    d = f["delta"] * sd
    if f["type"] == "mean_shift":
        add[start:] = d
    elif f["type"] == "drift":
        add[start:] = d * (k + 1) / f["period"]
    elif f["type"] == "cyclic":
        add[start:] = d * np.sin(2 * np.pi * k / f["period"])
    elif f["type"] == "spike":
        hit = rng.random(T - start) < f["prob"]
        add[start:] = np.where(hit, d, 0.0)
    elif f["type"] == "variance_scale":
        scale[start:] = math.sqrt(1 + f["delta"])
    return add, scale


# ====================================================================== 模拟
def _draw_noise(model: Model, T: int, rng: np.random.Generator) -> np.ndarray:
    p = len(model.names)
    E = np.empty((T, p))
    for j, nm in enumerate(model.names):
        s = model.noise[nm]
        if s["noise"] == "normal":
            z = rng.standard_normal(T)
        elif s["noise"] == "t":
            df = s["df"]
            z = rng.standard_t(df, T) / math.sqrt(df / (df - 2))
        else:
            z = rng.uniform(-math.sqrt(3), math.sqrt(3), T)
        E[:, j] = s["noise_sd"] * z
    return E


def simulate(model: Any, n: int, seed: int = 1, burn_in: int = 200, fault: Any = None) -> Dict[str, Any]:
    """按结构方程生成 n 期数据。

    返回 {columns: OrderedDict(t, 各变量, fault, fault_type, root_cause, affected), onset: {变量: 开始受影响的时刻},
    faults: 整理后的故障列表, warnings, kind, text}。动态模型先预热 burn_in 期再保留 n 期；静态模型不需要预热。
    """
    m = model if isinstance(model, Model) else from_spec(model)
    def _whole(x):
        if isinstance(x, bool):
            raise ValueError
        f = float(x)
        if not math.isfinite(f) or not f.is_integer():   # 2.7 不截成 2
            raise ValueError
        return int(f)
    try:
        n, seed, burn_in = _whole(n), _whole(seed), _whole(burn_in)
    except (TypeError, ValueError, OverflowError):
        raise CausalError("n、seed、burn_in 须为整数")
    if not 1 <= n <= LIMITS["n"]:
        raise CausalError(f"样本量 n 须在 1–{LIMITS['n']} 之间")
    if not 0 <= burn_in <= LIMITS["burn_in"]:
        raise CausalError(f"预热期须在 0–{LIMITS['burn_in']} 之间")
    if not 0 <= seed < 2**32:
        raise CausalError("随机种子须为非负整数")
    faults = parse_faults(fault, m, n)
    offset = burn_in if m.max_lag > 0 else 0
    T = offset + n
    rng = np.random.default_rng(seed)
    E = _draw_noise(m, T, rng)
    p = len(m.names)
    add = np.zeros((T, p))
    frng = np.random.default_rng([seed, 7919])
    sensor: List[Tuple[int, np.ndarray, np.ndarray]] = []
    warnings = list(dict.fromkeys(m.warnings))
    for f in faults:
        j = m.index[f["root"]]
        sd = m.noise[f["root"]]["noise_sd"]
        if sd == 0:
            sd = 1.0
            warnings.append(f"「{f['root']}」的噪声标准差为 0，故障幅度按 1 个单位计")
        a, s = _fault_terms(f, T, offset, sd, frng)
        if f["mode"] == "sensor":
            sensor.append((j, a, s))
            continue
        add[:, j] += a
        E[:, j] *= s
        if f["type"] == "variance_scale" and not any(r.kind == "noise" for r in m.refs[f["root"]]):
            warnings.append(f"「{f['root']}」的方程没有噪声项，方差放大故障不起作用")
    X = _run(m, E, add)
    X = X[offset:]
    if not np.all(np.isfinite(X)):
        raise CausalError("模拟结果出现无穷大或 NaN：请检查 log、sqrt 的参数，或滞后系数是否使过程发散")
    for j, a, s in sensor:   # 传感器故障：只改观测值，不进入方程
        a, s = a[offset:], s[offset:]
        extra_sd = m.noise[m.names[j]]["noise_sd"] or 1.0
        X[:, j] = X[:, j] + a + np.sqrt(np.maximum(s ** 2 - 1, 0)) * extra_sd * frng.standard_normal(n)
    cols: "OrderedDict[str, Any]" = OrderedDict()
    cols["t"] = np.arange(1, n + 1, dtype=float)
    for j, nm in enumerate(m.names):
        cols[nm] = X[:, j].copy()
    labels, onset = _labels(m, faults, n)
    cols.update(labels)
    return {"columns": cols, "onset": onset, "faults": faults, "warnings": warnings, "kind": m.kind,
            "text": m.text(), "burn_in": offset, "model": m}


def _labels(m: Model, faults: List[Dict[str, Any]], n: int):
    onset: Dict[str, int] = {}
    per_t_types = [set() for _ in range(n)]
    per_t_roots = [set() for _ in range(n)]
    fault_col = np.zeros(n)
    events: List[Tuple[str, int]] = []
    for f in faults:
        tau = f["tau"]
        fault_col[tau - 1:] = 1.0
        for i in range(tau - 1, n):
            per_t_types[i].add(f["type"])
            per_t_roots[i].add(f["root"])
        reach = {f["root"]: 0} if f["mode"] == "sensor" else m.descendants(f["root"])
        for v, lag in reach.items():
            t0 = tau + lag
            if t0 <= n:
                events.append((v, t0))
                onset[v] = min(onset.get(v, t0), t0)
    order = {nm: i for i, nm in enumerate(m.names)}
    affected = [""] * n
    if onset:
        start = min(onset.values())
        cur: List[str] = []
        by_t: Dict[int, List[str]] = {}
        for v, t0 in onset.items():
            by_t.setdefault(t0, []).append(v)
        for i in range(start - 1, n):
            if (i + 1) in by_t:
                cur = sorted(set(cur) | set(by_t[i + 1]), key=order.get)
            affected[i] = ",".join(cur)
    roots_order = lambda s: ",".join(sorted(s, key=order.get))  # noqa: E731
    types_order = lambda s: ",".join(sorted(s, key=FAULT_TYPES.index))  # noqa: E731
    labels = OrderedDict()
    labels["fault"] = fault_col
    labels["fault_type"] = [types_order(s) for s in per_t_types]
    labels["root_cause"] = [roots_order(s) for s in per_t_roots]
    labels["affected"] = affected
    return labels, dict(sorted(onset.items(), key=lambda kv: (kv[1], order[kv[0]])))


def _run(m: Model, E: np.ndarray, add: np.ndarray) -> np.ndarray:
    T, p = E.shape
    if m.max_lag == 0:
        return _run_static(m, E, add)
    if m.linear_all:
        return _run_linear(m, E, add)
    return _run_scalar(m, E, add)


def _run_static(m: Model, E: np.ndarray, add: np.ndarray) -> np.ndarray:
    T, p = E.shape
    X = np.zeros((T, p))
    ctx = _Ctx()
    ctx.cols = [X[:, j] for j in range(p)]
    with np.errstate(all="ignore"):
        for nm in m.order:
            j = m.index[nm]
            f = _compile(m.ast[nm], m.index, m.own[nm], False)
            ctx.noise = E[:, j]
            X[:, j] = np.broadcast_to(f(ctx), (T,)) + add[:, j]
    return X


def _run_linear(m: Model, E: np.ndarray, add: np.ndarray) -> np.ndarray:
    """全线性动态模型：x_t = (I−B0)⁻¹ (Σ_k B_k x_{t−k} + c + D e_t + f_t)。"""
    T, p = E.shape
    L = m.max_lag
    B = np.zeros((L + 1, p, p))
    c = np.zeros(p)
    D = np.zeros(p)
    for nm in m.names:
        j = m.index[nm]
        co, nc, const = m.lin[nm]
        for (par, lag), v in co.items():
            B[lag, j, m.index[par]] += v
        D[j], c[j] = nc, const
    A = np.linalg.inv(np.eye(p) - B[0])
    U = (E * D + add + c) @ A.T                  # 同期部分一次算好
    AB = [A @ B[k] for k in range(1, L + 1)]
    used = [k for k in range(L) if np.any(AB[k])]
    X = np.zeros((T, p))
    with np.errstate(all="ignore"):
        for t in range(T):
            v = U[t].copy()
            for k in used:
                r = t - k - 1
                if r >= 0:
                    v += AB[k] @ X[r]
            X[t] = v
    return X


def _run_scalar(m: Model, E: np.ndarray, add: np.ndarray) -> np.ndarray:
    """一般（含非线性）动态模型：逐期、按拓扑顺序逐变量求值。"""
    T, p = E.shape
    X = [[0.0] * p for _ in range(T)]
    El, Al = E.tolist(), add.tolist()
    funcs = [(m.index[nm], _compile(m.ast[nm], m.index, m.own[nm], True)) for nm in m.order]
    ctx = _Ctx()
    ctx.X = X
    try:
        for t in range(T):
            ctx.t = t
            row, er, ar = X[t], El[t], Al[t]
            for j, f in funcs:
                ctx.noise = er[j]
                row[j] = f(ctx) + ar[j]
    except (ValueError, OverflowError, ZeroDivisionError) as e:
        name = m.names[j]
        raise CausalError(f"第 {t + 1} 期计算「{name}」时出错（{_math_msg(e)}）：请检查方程或系数是否使过程发散")
    return np.asarray(X, dtype=float)


def _math_msg(e: Exception) -> str:
    if isinstance(e, ZeroDivisionError):
        return "除以 0"
    if isinstance(e, OverflowError):
        return "数值溢出"
    return "超出函数定义域，例如 log 或 sqrt 的参数为负"


# ====================================================================== 模板
TEMPLATES: List[Dict[str, Any]] = [
    {"key": "chain", "name": "链式", "name_en": "Chain",
     "description": "x1 → x2 → x3 → x4，故障从上游沿链条逐级传递；适合检验根因定位能否找回源头。",
     "description_en": "x1 → x2 → x3 → x4; a fault travels down the chain step by step.",
     "text": "x1 = e1\nx2 = 0.8*x1 + e2\nx3 = 0.8*x2 + e3\nx4 = 0.8*x3 + e4",
     "fault": {"root": "x2", "type": "mean_shift", "delta": 2, "tau": 150}},
    {"key": "fork", "name": "分叉（共同原因）", "name_en": "Fork (common cause)",
     "description": "x1 同时影响 x2、x3、x4，三个下游变量因共同原因而相关；x1 出故障时多个变量一起报警。",
     "description_en": "x1 drives x2, x3, x4; the children are correlated through a common cause.",
     "text": "x1 = e1\nx2 = 0.7*x1 + e2\nx3 = -0.6*x1 + e3\nx4 = 0.5*x1 + e4",
     "fault": {"root": "x1", "type": "mean_shift", "delta": 1.5, "tau": 150}},
    {"key": "collider", "name": "汇合（对撞）", "name_en": "Collider",
     "description": "x1、x2 相互独立，共同影响 x3，再传到 x4；x1 出故障时 x2 不受影响。",
     "description_en": "Independent x1 and x2 both cause x3, which causes x4; a fault in x1 leaves x2 untouched.",
     "text": "x1 = e1\nx2 = e2\nx3 = 0.6*x1 + 0.6*x2 + e3\nx4 = 0.8*x3 + e4",
     "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 150}},
    {"key": "feedback", "name": "带反馈的动态过程", "name_en": "Dynamic process with feedback",
     "description": "x1 → x2（同期）→ x3（滞后 1 期），x3 再滞后反馈到 x1；故障在下游出现有时间延迟，并经反馈回到上游。",
     "description_en": "x1 → x2 (same time) → x3 (one-step lag) with lagged feedback x3 → x1.",
     "text": "x1 = 0.5*x1[t-1] - 0.3*x3[t-1] + e1\nx2 = 0.6*x1 + 0.3*x2[t-1] + e2\n"
             "x3 = 0.5*x2[t-1] + 0.4*x3[t-1] + e3",
     "fault": {"root": "x2", "type": "mean_shift", "delta": 2, "tau": 150}},
    {"key": "chemical", "name": "化工过程简化例（CSTR）", "name_en": "Simplified chemical process (CSTR)",
     "description": "连续搅拌釜反应器的简化示意：进料流量 F、进料温度 Tin、冷却水温度 Tc 影响反应温度 T，"
                    "T 与 F 决定出口浓度 C，最后影响产品质量 Q；含滞后与非线性项（系数为示意值，不对应真实装置）。",
     "description_en": "Simplified CSTR: feed F, inlet temperature Tin and coolant Tc drive reactor temperature T; "
                       "T and F set concentration C, which drives quality Q. Illustrative coefficients.",
     "text": "F = 0.7*F[t-1] + e_F\nTin = 0.8*Tin[t-1] + e_Tin\nTc = 0.6*Tc[t-1] + e_Tc\n"
             "T = 0.5*T[t-1] + 0.4*Tin - 0.5*Tc + 0.2*F + e_T\n"
             "C = 0.4*C[t-1] + 0.5*F - 0.6*tanh(T) + e_C\n"
             "Q = 0.6*C + 0.3*T[t-1] + 0.2*sin(F) + e_Q\n"
             "Tin ~ normal(0.5)\nTc ~ normal(0.5)\nQ ~ normal(0.3)",
     "fault": {"root": "Tc", "type": "drift", "delta": 3, "tau": 150, "period": 100}},
]


def templates() -> List[Dict[str, Any]]:
    out = []
    for t in TEMPLATES:
        m = parse_text(t["text"])
        out.append({**t, "kind": m.kind, "variables": m.names})
    return out
