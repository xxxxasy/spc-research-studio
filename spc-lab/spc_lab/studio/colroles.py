"""列的角色：测量 / 计数 / 分组 / 编号 / 时间 / 样本量 / 标签 / 文字。

各页自动选列时用它避免明显的错选（用户 2026-12-21 实测）：把编号列 wafer_id 当测量值画 I-MR 图、把测量列 diameter
当子组列或分组列、把编号列当 U 图的样本量列、在连续列上默认“事件 = 1”做比例检验……
规则先看列名（id、编号、index、t、time、subgroup、组、batch……），再看取值的样子（整数且逐行递增 = 编号；
整数、不减且成块重复 = 子组；只有两个取值 = 事件标签；非负整数 = 计数；其余数值 = 测量）。
这只是“默认怎么选”的建议，用户自己选的列照样能用。"""
from __future__ import annotations

import re
from typing import Any, Dict, List

import numpy as np

ROLES = ("measure", "count", "group", "id", "time", "size", "label", "text")

_TIME = re.compile(r"^(t|time|times|date|datetime|timestamp|时间|时刻|日期|时间戳|日期时间)$|(^|_)(time|date|timestamp)$|时间|日期", re.I)
_ID = re.compile(r"^(id|no|idx|index|sn|serial|row|行号|序号|编号)$|(^|[_\s\-])(id|no|idx|index|sn|serial)$|^id[_\s\-]|编号|序号|索引", re.I)
_SIZE = re.compile(r"^(n|size|sizes|sample_?size|n_?inspected|inspected|units|n_?units|trials|n_?trials|lot_?size|batch_?size)$"
                   r"|样本量|样本数|检验数|检验单位|受检|试验数|批量", re.I)
_GROUP = re.compile(r"subgroup|sub_group|子组|分组|组别|^group|group$|^grp|batch|批次|^lot$|^lot_|shift|班次|班组|operator|操作员|"
                    r"machine|机台|设备|^part$|part_?id|零件|品种|product|产品|line$|产线|stage|阶段|cavity|模穴|工位|station", re.I)
_LABEL = re.compile(r"fault|label|event|事件|类型|^type$|_type$|class|类别|root_?cause|cause|原因|affected|status|状态|result|结果|"
                    r"^ok$|pass|fail|defective$|是否|合格", re.I)


def classify(name: str, col: Any) -> str:
    """一列的角色（见 ROLES）。"""
    nm = str(name).strip()
    numeric = isinstance(col, np.ndarray)
    if numeric:
        x = col[np.isfinite(col)]
        n = int(x.size)
        integer = bool(n) and bool(np.all(np.abs(x - np.round(x)) < 1e-9))
        distinct = int(np.unique(x).size) if n else 0
        diffs = np.diff(x) if n > 1 else np.array([])
        increasing = n >= 5 and integer and bool(np.all(diffs > 0))
        blocks = n >= 4 and integer and bool(np.all(diffs >= 0)) and 1 < distinct <= n / 2
    else:
        filled = [v for v in col if v != ""]
        n, distinct = len(filled), len(set(filled))
        integer = increasing = blocks = False
    # 名字优先
    if _TIME.search(nm) and not _GROUP.search(nm):
        return "time"
    if _ID.search(nm):
        return "id"
    if _SIZE.search(nm):
        return "size" if numeric else "text"
    if _GROUP.search(nm):
        return "group"
    if _LABEL.search(nm):
        return "label"
    # 再看取值
    if not numeric:
        if n and distinct == n and n >= 5:
            return "id"
        return "group" if n and distinct <= max(2, min(50, n // 2)) else "text"
    if not n:
        return "measure"
    if increasing:
        return "id"
    if blocks:
        return "group"
    if integer and distinct <= 2 and set(np.unique(x).tolist()) <= {0.0, 1.0}:
        return "label"
    if integer and float(x.min()) >= 0:
        return "count"
    return "measure"


def roles(columns: Dict[str, Any]) -> Dict[str, str]:
    return {k: classify(k, v) for k, v in columns.items()}


def distinct_count(col: Any) -> int:
    if isinstance(col, np.ndarray):
        x = col[np.isfinite(col)]
        return int(np.unique(x).size)
    return len({v for v in col if v != ""})


def is_binary01(col: Any) -> bool:
    if not isinstance(col, np.ndarray):
        return False
    x = col[np.isfinite(col)]
    return bool(x.size) and set(np.unique(x).tolist()) <= {0.0, 1.0}


__all__: List[str] = ["ROLES", "classify", "roles", "distinct_count", "is_binary01"]
