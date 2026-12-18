"""最小替身：原版 spcsim 的 base.py 还没拿到，这里只实现 bayes_struct.py 用到的部分。

- ControlChart(p, **params)：记下维数 p 和参数 params（describe() 里会读 self.params）。
- Diagnosis：报警诊断（类型、变量集、概率、库编号、附加信息、排序、可信集）。
- register(name)：登记控制图类，返回原类。

拿到原版 base.py 后应核对：如果原版 ControlChart 在 __init__ 里做了别的事（例如预计算），
这里要补上。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Optional, Tuple

REGISTRY: Dict[str, type] = {}


def register(name: str):
    def deco(cls):
        cls.name = name
        REGISTRY[name] = cls
        return cls
    return deco


class ControlChart:
    diagnoses = False

    def __init__(self, p: int, **params: Any):
        self.p = int(p)
        self.params = dict(params)


@dataclass
class Diagnosis:
    ftype: str
    vars: FrozenSet[int] = frozenset()
    prob: float = 0.0
    lib_id: Optional[int] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    ranked: Tuple = ()
    credset: Tuple = ()
