"""AI 操作页面：除质量控制图、单条路径、生成模拟数据三页（在 page_drive.py 里）以外，其余页面的参数清单。

每组页面一个文件（g_sim.py、g_analysis.py …），文件里定义 SPECS = {工具名: 说明}。说明里的键：
- page：页面编号（index.html 里 data-tab 的值）；title：页面上的叫法（给用户看的一句话里用）
- api：页面算这一步时发的接口路径（后台任务写 "job:种类"），可以是几个
- params：参数清单，用 page_drive._p(...) 写，参数名和 AI 工具的参数名一致（见 assistant.TOOLS 的说明）
- 可选：drivable(params) -> None 或原因（这组参数页面填不了时，返回原因，改在后台算）
- 可选：resolve_extra(args, full, used, warns)：补默认值之后再整理（例如列表里每一项的默认值）
- 可选：summarize(request, result) -> (给 AI 的结果, 给用户看的一句话)；不写时用通用的写法
- 可选：check(params, request) -> [不一样的项]：页面实际发出的请求和要求的参数核对；不写时按同名参数核对
- 可选：no_check：通用核对时跳过的参数名；what：一句话里“做了什么”的叫法；catalog_note：给 AI 的补充说明
- 可选：agent：False 时不开放给本机 AI 程序（默认开放）
窗口那一边怎么填、怎么点，写在 static/pagedrive_<组>.js 里（AI_DRIVERS[工具名] = async (act) => {...}）。
"""
from __future__ import annotations

import importlib
import pkgutil
from collections import OrderedDict
from typing import Any, Dict


def load_specs() -> "OrderedDict[str, Dict[str, Any]]":
    out: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    for m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        if not m.name.startswith("g_"):
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        for tool, spec in getattr(mod, "SPECS", {}).items():
            if tool in out:
                raise ValueError(f"页面工具 {tool} 在两个文件里都有")
            out[tool] = spec
    return out
