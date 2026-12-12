"""智能体所写方法文件的静态检查。

这是第一道防线，用来拦住常见的越界写法，不是安全沙箱：
- 只允许 import numpy、math；
- 禁止文件、网络、进程、反射与动态执行相关的名称；
- 禁止访问双下划线属性（__init__ 方法定义除外）；
- 必须定义 class Method，含 __init__(self, n, params)、update(self, x, t)、keep(self, mask)。
第二道防线在 run.py：独立子进程、清空环境变量（不含任何 API 密钥）、超时、工作目录隔离。
"""
from __future__ import annotations

import ast
from typing import List

ALLOWED_IMPORTS = {"numpy", "math"}
FORBIDDEN_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "vars",
    "getattr", "setattr", "delattr", "breakpoint", "help", "memoryview", "exit", "quit",
}
FORBIDDEN_ATTRS = {
    "load", "loads", "save", "savez", "savez_compressed", "savetxt", "loadtxt", "genfromtxt",
    "fromfile", "tofile", "memmap", "DataSource", "system", "popen", "ctypeslib", "lib",
}
MAX_LINES = 400


def check_plugin_source(src: str) -> List[str]:
    errors: List[str] = []
    if src.count("\n") + 1 > MAX_LINES:
        errors.append(f"文件超过 {MAX_LINES} 行")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [f"语法错误：第 {e.lineno} 行 {e.msg}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                    errors.append(f"第 {node.lineno} 行：不允许 import {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS or node.level:
                errors.append(f"第 {node.lineno} 行：不允许 from {node.module} import")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            errors.append(f"第 {node.lineno} 行：不允许使用 {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                errors.append(f"第 {node.lineno} 行：不允许访问双下划线属性 {node.attr}")
            elif node.attr in FORBIDDEN_ATTRS:
                errors.append(f"第 {node.lineno} 行：不允许调用 .{node.attr}")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            errors.append(f"第 {node.lineno} 行：不允许 global/nonlocal")

    methods = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Method":
            methods = {f.name: f for f in node.body if isinstance(f, ast.FunctionDef)}
    if methods is None:
        errors.append("缺少 class Method")
    else:
        need = {"__init__": ["self", "n", "params"], "update": ["self", "x", "t"], "keep": ["self", "mask"]}
        for name, args in need.items():
            f = methods.get(name)
            if f is None:
                errors.append(f"Method 缺少方法 {name}")
            elif [a.arg for a in f.args.args] != args:
                errors.append(f"Method.{name} 的参数应为 ({', '.join(args)})")
    return errors
