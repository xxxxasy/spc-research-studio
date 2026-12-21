"""控制台的数据集仓库（在内存里；存进“我的数据集”库的会写到本机，下次启动自动放回，见 library.py）。

模拟数据和导入的真实数据都存成同一种"数据集"，后面的控制图、过程能力、检验和 AI 助手都按数据集编号取数，
所以每个功能都能直接用模拟数据或真实数据。数值列存为 float 数组（缺失为 NaN），其他列存为字符串列表。
"""
from __future__ import annotations

import itertools
import math
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union

import numpy as np

from .resources import PerAccount

MAX_DATASETS = 30
MAX_CELLS = 5_000_000  # 所有数据集合计
MAX_ROWS = 1_000_000
MAX_COLS = 500

Column = Union[np.ndarray, List[str]]


class DataError(ValueError):
    """数据集不存在或内容不合法（返回给网页显示）。"""


@dataclass
class Dataset:
    id: str
    name: str
    source: str  # simulated / imported
    columns: "OrderedDict[str, Column]"
    meta: Dict[str, Any] = field(default_factory=dict)
    created: float = field(default_factory=time.time)

    @property
    def rows(self) -> int:
        return len(next(iter(self.columns.values()))) if self.columns else 0

    def is_numeric(self, name: str) -> bool:
        return isinstance(self.columns[name], np.ndarray)

    def numeric(self, name: str) -> np.ndarray:
        """数值列（缺失为 NaN）。"""
        if name not in self.columns:
            raise DataError(f"数据集「{self.name}」里没有列「{name}」")
        col = self.columns[name]
        if not isinstance(col, np.ndarray):
            raise DataError(f"列「{name}」不是数值列")
        return col

    def text(self, name: str) -> List[str]:
        """任意列按文字取出（用于分组、标签）；数值缺失为空字符串。"""
        if name not in self.columns:
            raise DataError(f"数据集「{self.name}」里没有列「{name}」")
        col = self.columns[name]
        if isinstance(col, np.ndarray):
            return ["" if not math.isfinite(v) else (str(int(v)) if float(v).is_integer() else repr(float(v)))
                    for v in col]
        return list(col)

    def label_columns(self) -> List[str]:
        """事件标签列（如因果模拟数据的 fault_type、root_cause、affected）：故障开始之前为空表示“不适用”，不是缺失值；
        体检和概况不把它们算作缺失，也不会自动删除或填补。"""
        names = {"fault_type", "root_cause", "affected"}
        return [c for c in self.columns if c in names and not isinstance(self.columns[c], np.ndarray)]

    def summary(self) -> List[Dict[str, Any]]:
        out = []
        labels = set(self.label_columns())
        for name, col in self.columns.items():
            if isinstance(col, np.ndarray):
                ok = col[np.isfinite(col)]
                s = {"name": name, "kind": "number", "n": int(ok.size), "missing": int(col.size - ok.size)}
                if ok.size:
                    s.update(mean=float(ok.mean()), sd=float(ok.std(ddof=1)) if ok.size > 1 else None,
                             min=float(ok.min()), max=float(ok.max()))
            else:
                filled = [v for v in col if v != ""]
                s = {"name": name, "kind": "text", "n": len(filled), "missing": len(col) - len(filled),
                     "levels": len(set(filled))}
                if name in labels:          # 标签列：空 = 故障前“不适用”
                    s.update(role="label", not_applicable=s["missing"], missing=0)
            out.append(s)
        return out

    def roles(self) -> Dict[str, str]:
        """各列的角色（测量 / 分组 / 编号 / 时间……），页面自动选列时用；列变了就重算。"""
        key = tuple((k, id(v), len(v)) for k, v in self.columns.items())
        cache = getattr(self, "_roles_cache", None)
        if not cache or cache[0] != key:
            from .colroles import roles
            cache = (key, roles(self.columns))
            self._roles_cache = cache
        return dict(cache[1])

    def info(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "source": self.source, "rows": self.rows,
                "cols": len(self.columns), "columns": list(self.columns), "meta": self.meta,
                "numeric": [c for c in self.columns if self.is_numeric(c)], "roles": self.roles()}


def _cells(ds: Dataset) -> int:
    return ds.rows * len(ds.columns)


class Store:
    def __init__(self):
        self._d: "OrderedDict[str, Dataset]" = OrderedDict()
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def add(self, name: str, columns: Dict[str, Column], source: str, meta: Optional[Dict[str, Any]] = None) -> Dataset:
        if not columns:
            raise DataError("数据集至少要有一列")
        if len(columns) > MAX_COLS:
            raise DataError(f"列数超过上限 {MAX_COLS}")
        lengths = {len(c) for c in columns.values()}
        if len(lengths) != 1:
            raise DataError("各列长度不一致")
        rows = lengths.pop()
        if not 1 <= rows <= MAX_ROWS:
            raise DataError(f"行数须在 1–{MAX_ROWS} 之间")
        cols: "OrderedDict[str, Column]" = OrderedDict()
        for k, v in columns.items():
            key = str(k).strip()[:80] or f"列{len(cols) + 1}"
            while key in cols:
                key += "_"
            cols[key] = np.asarray(v, dtype=float) if isinstance(v, np.ndarray) else [str(s) for s in v]
        with self._lock:
            ds = Dataset(f"d{next(self._ids)}", (str(name).strip() or "未命名数据")[:80], source, cols, meta or {})
            self._d[ds.id] = ds
            while len(self._d) > MAX_DATASETS or sum(_cells(x) for x in self._d.values()) > MAX_CELLS:
                if len(self._d) == 1:
                    del self._d[ds.id]
                    raise DataError("数据太大，超过控制台内存上限")
                self._d.popitem(last=False)  # 去掉最早的数据集
        return ds

    def get(self, ds_id: Any) -> Dataset:
        with self._lock:
            ds = self._d.get(str(ds_id))
        if ds is None:
            raise DataError("找不到这个数据集（控制台重启后，没存进“我的数据集”的数据会清空，请重新导入、生成或从“我的数据集”载入）")
        return ds

    def remove(self, ds_id: Any) -> None:
        with self._lock:
            if self._d.pop(str(ds_id), None) is None:
                raise DataError("找不到这个数据集")

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [d.info() for d in reversed(self._d.values())]

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


# 每个登录账号一份（单用户时就是这一份；见 resources.PerAccount）
STORE = PerAccount.of(Store)
