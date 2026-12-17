"""控制限校准结果的内存缓存（LRU，线程安全）。

偏移扫描、ARL 评价、单路径演示每次请求都要先把控制限校准到目标 ARL₀，而同一组设置（过程、控制图、目标、
重复次数、截断长度、种子、控制图序号、方法、容差）的校准结果是确定的（共同随机数，种子派生）。
这里按这些设置的规范化 JSON 的 SHA-256（与 experiment.protocol_hash 同一做法）缓存结果，
再算同一组设置时直接取用，结果里加 cached: true，其余字段与重新计算完全相同。

不缓存：外部插件方法（文件内容可能改了）、“方法设计”里运行时登记的自定义统计量
（同一编号的代码或公式可能改了）以及其他不在内置控制图库里的方法。
环境变量 SPC_LAB_CALCACHE=0 可关闭缓存；SPC_LAB_CALCACHE_SIZE 设条目上限（缺省 256）。
"""
from __future__ import annotations

import copy
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, Optional

_LOCK = threading.Lock()
_DATA: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_STATS = {"hits": 0, "misses": 0}
_BUILTIN: Optional[Dict[str, Any]] = None


def _maxsize() -> int:
    try:
        return max(1, int(os.environ.get("SPC_LAB_CALCACHE_SIZE", "256")))
    except ValueError:
        return 256


def enabled() -> bool:
    return os.environ.get("SPC_LAB_CALCACHE", "1").strip().lower() not in ("0", "false", "no", "off")


def builtin_methods() -> Dict[str, Any]:
    """内置控制图库的方法（导入时就有的类）。运行时登记或替换的方法不在其中。"""
    global _BUILTIN
    if _BUILTIN is None:
        from ..charts.ml import ML
        from ..charts.ml_extra import ML_EXTRA
        from ..charts.multivariate import MULTIVARIATE
        from ..charts.nn import NN
        from ..charts.univariate import UNIVARIATE
        _BUILTIN = {c.key: c for c in UNIVARIATE + MULTIVARIATE + ML + ML_EXTRA + NN}
    return _BUILTIN


def builtin_chart(chart: Any) -> bool:
    """控制图是否完全由内置代码定义（结果可缓存，也能放到子进程里算）。"""
    from .charts import ChartSpec
    if type(chart) is not ChartSpec or chart.type == "plugin":
        return False
    if chart.type != "library":
        return True
    from ..charts import REGISTRY
    b = builtin_methods()
    return chart.method in b and REGISTRY.get(chart.method) is b[chart.method]


def cacheable(process: Any, chart: Any) -> bool:
    from .process import ProcessSpec
    return enabled() and type(process) is ProcessSpec and builtin_chart(chart)


def make_key(kind: str, process: Any, chart: Any, **settings: Any) -> Optional[str]:
    """规范化键；不可缓存时返回 None。"""
    if not cacheable(process, chart):
        return None
    from .experiment import protocol_hash
    try:
        return protocol_hash({"kind": kind, "process": process.to_dict(), "chart": chart.to_dict(),
                              "settings": {k: (float(v) if isinstance(v, float) else v) for k, v in settings.items()}})
    except (TypeError, ValueError):   # 参数里有不能写成 JSON 的东西：不缓存
        return None


def get(key: Optional[str]) -> Optional[Dict[str, Any]]:
    if key is None:
        return None
    with _LOCK:
        v = _DATA.get(key)
        if v is None:
            _STATS["misses"] += 1
            return None
        _DATA.move_to_end(key)
        _STATS["hits"] += 1
    out = copy.deepcopy(v)
    out["cached"] = True
    return out


def put(key: Optional[str], value: Dict[str, Any]) -> None:
    if key is None:
        return
    v = copy.deepcopy({k: x for k, x in value.items() if k != "cached"})
    with _LOCK:
        _DATA[key] = v
        _DATA.move_to_end(key)
        lim = _maxsize()
        while len(_DATA) > lim:
            _DATA.popitem(last=False)


def clear() -> None:
    with _LOCK:
        _DATA.clear()
        _STATS["hits"] = _STATS["misses"] = 0


def stats() -> Dict[str, int]:
    with _LOCK:
        return {"size": len(_DATA), "hits": _STATS["hits"], "misses": _STATS["misses"], "max": _maxsize()}
