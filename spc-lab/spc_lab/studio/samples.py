"""示例数据：控制台启动时放进几份数据，页面打开就有东西可以试。

- 两份模拟数据（固定随机种子，每次相同）
- 三份美国 NIST 公开数据（仓库 datasets/data 目录里已有，属美国政府作品，公共领域）
用户可以随时删掉；仓库目录不在时（例如单独安装了 spc-lab）只放模拟数据。
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import List

import numpy as np

from . import importer
from .store import STORE

DATA_DIR = Path(__file__).resolve().parents[3] / "datasets" / "data"

NIST_SAMPLES = [
    ("nist_lithography/lithography.csv", "示例（NIST 实测）：光刻线宽", "Sample (NIST): lithography line width"),
    ("nist_wafer_defects/wafer_defects.csv", "示例（NIST 实测）：晶圆缺陷数", "Sample (NIST): wafer defect counts"),
    ("nist_standard_resistor/standard_resistor.csv", "示例（NIST 实测）：标准电阻漂移", "Sample (NIST): standard resistor drift"),
]


def _shaft() -> None:
    rng = np.random.default_rng(20261213)
    k, n = 25, 5
    sub = np.repeat(np.arange(1, k + 1), n).astype(float)
    shift = np.where(sub > 18, 0.012, 0.0)          # 第 19 组起均值上移，供控制图和能力分析发现
    x = np.round(10.0 + shift + rng.normal(0, 0.012, k * n), 4)
    STORE.add("示例（模拟）：轴径，25 组 × 5 件", OrderedDict([("diameter", x), ("subgroup", sub)]), "simulated",
              {"sample": True, "note": "规格 10.00 ± 0.05 mm；第 19 组起均值上移 0.012 mm", "seed": 20261213})


def _shift_path() -> None:
    from .api import data_simulate
    data_simulate({"process": {"model": "iid", "dim": 1}, "fault": {"type": "mean_shift", "delta": 1.0, "tau": 101},
                   "length": 200, "seed": 7, "name": "示例（模拟）：均值偏移 1σ，从第 101 点开始"})


def load_samples() -> List[str]:
    """放入示例数据，返回已放入的数据集名称。已有同名数据集时不重复放。
    列表按“最新在前”显示，所以最常用的轴径数据最后放，打开页面时默认选中它。"""
    have = {d["name"] for d in STORE.list()}
    added: List[str] = []
    for rel, name, _en in NIST_SAMPLES:
        f = DATA_DIR / rel
        if name in have or not f.is_file():
            continue
        try:
            parsed = importer.read_file(f.read_bytes(), f.name)
            cols = importer.to_columns(parsed["sheets"][0]["rows"], header=True)
            STORE.add(name, cols["columns"], "imported",
                      {"file": rel, "sample": True, "source": "NIST/SEMATECH e-Handbook（公共领域）"})
            added.append(name)
        except Exception:   # 示例数据失败不影响控制台启动
            continue
    for fn in (_shift_path, _shaft):
        ids = {d["id"] for d in STORE.list()}
        try:
            fn()
        except Exception:
            continue
        for d in STORE.list():
            if d["id"] in ids:
                continue
            if d["name"] in have:
                STORE.remove(d["id"])
            else:
                added.append(d["name"])
    return added


def samples_api(req=None):
    added = load_samples()
    return {"added": added, "datasets": STORE.list()}
