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
    evicted: List[Dict[str, Any]] = field(default_factory=list, repr=False, compare=False)   # 放入这份时为腾内存移走的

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


def reloadable(meta: Optional[Dict[str, Any]]) -> Optional[str]:
    """数据集从内存里拿掉以后还能原样找回来吗？能的话返回在哪里找（给用户看的说明），不能返回 None。

    存进了“我的数据集”（library_id）的，本机硬盘上有一份；示例、内置数据集、公开数据集每次都能重新放入。
    导入后没保存、生成的、整理出来的、项目文件里带来的（没有关联到本机库的）都只在内存里，拿掉就没了。"""
    m = meta or {}
    if m.get("library_id"):
        return "它仍在“我的数据集”里，点“载入”即可放回"
    if m.get("sample"):
        return "它是示例数据，在数据中心点“放入示例数据”即可重新放入"
    if m.get("builtin"):
        return "它是内置数据集，在数据中心的内置数据集列表里可以重新放入"
    if m.get("public"):
        return "它是公开数据集，在“公开数据集目录”里可以重新载入"
    return None


def _evict_rank(ds: Dataset) -> int:
    """先移走示例、内置和公开数据集（随时能重新放入），再移走已存进“我的数据集”的内存副本。"""
    return 1 if (ds.meta or {}).get("library_id") else 0


def _full_message(n_keep: int, cells_keep: int, new_rows: int, new_cols: int) -> str:
    over_n = n_keep + 1 > MAX_DATASETS
    what = (f"内存里已有 {n_keep} 份还没存进“我的数据集”的数据（最多 {MAX_DATASETS} 份）" if over_n else
            f"内存里还没存进“我的数据集”的数据合计约 {cells_keep / 1e6:.1f} 百万格，加上这份（{new_rows} 行 × {new_cols} 列）"
            f"会超过 {MAX_CELLS / 1e6:.0f} 百万格的上限")
    return (f"放不下新的数据集：{what}。为了不丢数据，控制台不会自动删掉没保存的数据。"
            "请到数据中心把不用的数据集删掉，或者把要留的数据集“保存到我的数据集”（保存后需要腾地方时可以先从内存里移走，之后随时载入），"
            "然后再试一次。")


class Store:
    def __init__(self):
        self._d: "OrderedDict[str, Dataset]" = OrderedDict()
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        # 为腾内存移走的数据集：编号 → {name, where}（给网页提示“移走了什么、去哪里找回”，也让“找不到这个数据集”说清原因）
        self._evicted: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()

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
        new_cells = rows * len(cols)
        if new_cells > MAX_CELLS:
            raise DataError(f"数据太大：{rows} 行 × {len(cols)} 列（约 {new_cells / 1e6:.1f} 百万格），超过控制台内存上限 "
                            f"{MAX_CELLS / 1e6:.0f} 百万格；请只导入需要的列或行（例如拆成几个文件）")
        with self._lock:
            ds = Dataset(f"d{next(self._ids)}", (str(name).strip() or "未命名数据")[:80], source, cols, meta or {})
            # 超出上限时只移走能找回来的数据集（见 reloadable），没保存的数据一份也不动；移走了还不够就拒绝这份新数据
            others = list(self._d.values())
            n, cells = len(others) + 1, sum(_cells(x) for x in others) + new_cells
            victims: List[Dataset] = []
            if n > MAX_DATASETS or cells > MAX_CELLS:
                cand = sorted((x for x in others if reloadable(x.meta)), key=_evict_rank)   # 稳定排序：同类里先移最早的
                for x in cand:
                    if n <= MAX_DATASETS and cells <= MAX_CELLS:
                        break
                    victims.append(x)
                    n -= 1
                    cells -= _cells(x)
                if n > MAX_DATASETS or cells > MAX_CELLS:
                    keep = [x for x in others if not reloadable(x.meta)]
                    raise DataError(_full_message(len(keep), sum(_cells(x) for x in keep), rows, len(cols)))
            for x in victims:
                del self._d[x.id]
                self._evicted[x.id] = {"id": x.id, "name": x.name, "where": reloadable(x.meta), "time": time.time()}
                while len(self._evicted) > 500:
                    self._evicted.popitem(last=False)
            self._d[ds.id] = ds
            ds.evicted = [dict(self._evicted[x.id]) for x in victims]
        return ds

    def capacity(self) -> Dict[str, Any]:
        """用了多少：份数、格数，其中多少是没保存（移不走）的。网页在快满时提前提示。"""
        with self._lock:
            ds = list(self._d.values())
        keep = [x for x in ds if not reloadable(x.meta)]
        return {"count": len(ds), "max": MAX_DATASETS, "cells": sum(_cells(x) for x in ds), "max_cells": MAX_CELLS,
                "unsaved": len(keep), "unsaved_cells": sum(_cells(x) for x in keep)}

    def check_room(self, sizes: List[tuple]) -> None:
        """一次放入多份数据集（如打开项目）之前先估算放不放得下：sizes = [(行数, 列数), ...]。
        按“没保存的数据不动、能找回的可以移走”估算；放不下抛 DataError（一份都还没放）。"""
        cap = self.capacity()
        n = cap["unsaved"] + len(sizes)
        cells = cap["unsaved_cells"] + sum(int(r) * int(c) for r, c in sizes)
        if n > MAX_DATASETS or cells > MAX_CELLS:
            raise DataError(f"放不下：要放入 {len(sizes)} 份数据集，而内存里已有 {cap['unsaved']} 份还没存进“我的数据集”的数据"
                            f"（合计最多 {MAX_DATASETS} 份、{MAX_CELLS / 1e6:.0f} 百万格）。为了不丢数据，控制台不会自动删掉没保存的数据。"
                            "请先到数据中心删掉不用的数据集，或把要留的“保存到我的数据集”，再打开。")

    def evictions(self, ids: Any) -> List[Dict[str, Any]]:
        """这些编号里哪些是为腾内存移走的（网页据此提示用户，不把用户自己删掉的算进来）。"""
        if not isinstance(ids, list):
            return []
        with self._lock:
            return [dict(self._evicted[str(i)]) for i in ids[:500] if str(i) in self._evicted]

    def get(self, ds_id: Any) -> Dataset:
        with self._lock:
            ds = self._d.get(str(ds_id))
            ev = self._evicted.get(str(ds_id))
        if ds is None:
            if ev:
                raise DataError(f"数据集「{ev['name']}」为腾出内存已从列表里移走（数据集太多时，控制台先移走能找回来的）：{ev['where']}，"
                                "放回后请在这里重新选一下数据集")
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
            self._evicted.clear()


# 每个登录账号一份（单用户时就是这一份；见 resources.PerAccount）
STORE = PerAccount.of(Store)
