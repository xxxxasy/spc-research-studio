"""示例数据：控制台启动时放进几份数据，页面打开就有东西可以试。

- 几份模拟数据（固定随机种子，每次相同）
- 三份美国 NIST 公开数据（仓库 datasets/data 目录里已有，属美国政府作品，公共领域）
用户可以随时删掉；仓库目录不在时（例如单独安装了 spc-lab）只放模拟数据。
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import List

import numpy as np

from . import importer
from .api import InputError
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


def _labeled_mv() -> None:
    """三个相关变量的模拟过程数据，带故障标签和故障变量列，供“多图对比”页的真实数据用法试用。"""
    rng = np.random.default_rng(20261214)
    n = 1200
    cov = np.array([[1.0, 0.5, 0.3], [0.5, 1.0, 0.5], [0.3, 0.5, 1.0]])
    z = rng.multivariate_normal(np.zeros(3), cov, n)
    fault = np.zeros(n)
    cause = [""] * n
    names = ["temperature", "pressure", "flow"]
    for start, length, j, size in ((601, 50, 0, 1.5), (801, 50, 1, 1.2), (1001, 60, 2, 1.0)):
        z[start - 1:start - 1 + length, j] += size
        fault[start - 1:start - 1 + length] = 1
        for i in range(start - 1, start - 1 + length):
            cause[i] = names[j]
    cols = OrderedDict([("t", np.arange(1, n + 1, dtype=float)),
                        ("temperature", np.round(80 + 0.5 * z[:, 0], 3)),
                        ("pressure", np.round(2.0 + 0.05 * z[:, 1], 4)),
                        ("flow", np.round(15 + 0.8 * z[:, 2], 3)),
                        ("fault", fault), ("cause", cause)])
    STORE.add("示例（模拟）：三变量过程，带故障标签", cols, "simulated",
              {"sample": True, "seed": 20261214,
               "note": "前 600 行正常；第 601–650 行温度、801–850 行压力、1001–1060 行流量均值偏移；fault 为 1 表示故障，cause 写明是哪个变量"})


def _monthly() -> None:
    """月度产量：线性趋势 + 12 个月季节 + 噪声，第 85 个月起一次异常下跌，供“预测”页试用。"""
    rng = np.random.default_rng(20261215)
    n = 96
    t = np.arange(1, n + 1, dtype=float)
    season = 8 * np.sin(2 * np.pi * (t - 1) / 12) + 4 * np.cos(4 * np.pi * (t - 1) / 12)
    y = 200 + 0.8 * t + season + rng.normal(0, 3, n)
    y[84:87] -= 15                                # 第 85–87 个月异常下跌，残差控制图应能发现
    STORE.add("示例（模拟）：月度产量（趋势+季节）", OrderedDict([("month", t), ("output", np.round(y, 2))]), "simulated",
              {"sample": True, "seed": 20261215,
               "note": "8 年月度数据，每月平均增长 0.8，周期 12；第 85–87 个月异常下跌 15"})


def _gauge() -> None:
    """量具 R&R 研究：10 个零件 × 3 名操作员 × 每人测 3 次，供“多元与测量系统”页试用。"""
    rng = np.random.default_rng(20261216)
    parts = 10.0 + rng.normal(0, 0.03, 10)            # 零件真实尺寸，覆盖过程范围
    bias = {"A": 0.0, "B": 0.006, "C": -0.003}        # B 读数偏大
    part, op, y = [], [], []
    for t in range(3):
        for o in "ABC":
            for i in range(10):
                part.append(float(i + 1))
                op.append(o)
                y.append(round(parts[i] + bias[o] + rng.normal(0, 0.005), 4))
    STORE.add("示例（模拟）：量具 R&R，10 零件 × 3 人 × 3 次", OrderedDict([("part", np.array(part)), ("operator", op),
                                                                     ("measurement", np.array(y))]), "simulated",
              {"sample": True, "seed": 20261216, "note": "公差 0.30 mm（规格 10.00 ± 0.15）；操作员 B 读数平均偏大约 0.006"})


def _yield_doe() -> None:
    """两因子试验：温度 3 个水平 × 催化剂 2 种 × 4 次重复，有交互作用，供方差分析试用。"""
    rng = np.random.default_rng(20261217)
    temp, cat, y = [], [], []
    mean = {(150, "甲"): 72, (150, "乙"): 74, (170, "甲"): 78, (170, "乙"): 85, (190, "甲"): 75, (190, "乙"): 80}
    for (tv, cv), mu in mean.items():
        for _ in range(4):
            temp.append(float(tv))
            cat.append(cv)
            y.append(round(mu + rng.normal(0, 2.0), 2))
    STORE.add("示例（模拟）：收率试验，温度 × 催化剂", OrderedDict([("temperature", np.array(temp)), ("catalyst", cat),
                                                            ("yield", np.array(y))]), "simulated",
              {"sample": True, "seed": 20261217, "note": "温度 150/170/190 ℃，催化剂甲、乙，各 4 次重复；170 ℃ 配催化剂乙收率最高（有交互作用）"})


def _fault_history() -> None:
    """四变量过程，带历史故障记录：三类故障各出现两次并有标签，最后一次故障没有标签，供“可解释报警”页试用。"""
    rng = np.random.default_rng(20261218)
    n = 1500
    C = np.array([[1.0, 0.6, 0.3, 0.2], [0.6, 1.0, 0.4, 0.3], [0.3, 0.4, 1.0, 0.6], [0.2, 0.3, 0.6, 1.0]])
    z = rng.multivariate_normal(np.zeros(4), C, n)
    rec = [""] * n
    events = [(401, "冷却水不足", "cool"), (551, "进料泵磨损", "pump"), (701, "纯度传感器漂移", "sensor"),
              (851, "冷却水不足", "cool"), (1001, "进料泵磨损", "pump"), (1151, "纯度传感器漂移", "sensor"),
              (1351, "", "cool")]
    for start, label, kind in events:
        i0, L = start - 1, 50
        if kind == "cool":                       # 温度、压力一起升高
            z[i0:i0 + L, 0] += 1.6; z[i0:i0 + L, 1] += 0.9
        elif kind == "pump":                     # 流量逐渐下降
            z[i0:i0 + L, 2] -= np.linspace(0.05, 2.5, L)
        else:                                    # 纯度读数单独下移，和流量的关系被破坏
            z[i0:i0 + L, 3] -= 1.4
        for i in range(i0, i0 + L):
            rec[i] = label
    cols = OrderedDict([("t", np.arange(1, n + 1, dtype=float)),
                        ("temperature", np.round(150 + 1.2 * z[:, 0], 3)),
                        ("pressure", np.round(5.0 + 0.08 * z[:, 1], 4)),
                        ("flow", np.round(42 + 1.5 * z[:, 2], 3)),
                        ("purity", np.round(98.5 + 0.2 * z[:, 3], 3)),
                        ("fault_log", rec)])
    STORE.add("示例（模拟）：带历史故障记录的过程", cols, "simulated",
              {"sample": True, "seed": 20261218,
               "note": "前 300 行正常；第 401、551、701、851、1001、1151 行起各有一次 50 行的故障并记了名字（冷却水不足、进料泵磨损、纯度传感器漂移各两次）；第 1351 行起又出了一次故障但没有记录，可用“可解释报警”页判断它像哪一类"})


def _shift_path() -> None:
    from .api import data_simulate
    data_simulate({"process": {"model": "iid", "dim": 1}, "fault": {"type": "mean_shift", "delta": 1.0, "tau": 101},
                   "length": 200, "seed": 7, "name": "示例（模拟）：均值偏移 1σ，从第 101 点开始"})


def load_samples() -> List[str]:
    """放入示例数据，返回已放入的数据集名称。已有同名数据集时不重复放。
    列表按“最新在前”显示，所以最常用的轴径数据最后放，打开页面时默认选中它。
    控制台启动后第一次调用时，先把“我的数据集”库里保存过的数据集放回来（每个进程只做一次）。"""
    try:
        from . import library
        library.autoload_once()
    except Exception:   # 数据集库出错不影响示例数据和控制台启动
        pass
    try:
        from . import method_api
        method_api.autoload_once()   # “方法论”页保存的自定义统计量重新登记到控制图库
    except Exception:
        pass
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
    for fn in (_fault_history, _yield_doe, _gauge, _monthly, _labeled_mv, _shift_path, _shaft):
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


# ---------------------------------------------------------------- 公开数据集目录
REPO_DATASETS = Path(__file__).resolve().parents[3] / "datasets"
_PUBLIC_PREFIX = "公开数据集："
_MAX_PUBLIC_FILE = 20 * 1024 * 1024   # 单个文件 20 MB 以内才载入（更大的请先自己挑列再导入）
_MAX_PUBLIC_FILES = 6


def _catalog():
    """读 datasets/download.py 里的数据集目录（只读它的列表，不下载、不执行下载）。"""
    import importlib.util
    import sys
    name = "_spc_dataset_catalog"
    if name in sys.modules:
        return list(sys.modules[name].CATALOG)
    f = REPO_DATASETS / "download.py"
    if not f.is_file():
        return []
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod               # dataclass 需要模块已登记
    try:
        spec.loader.exec_module(mod)      # 仓库自带的脚本；导入时只定义目录，不会联网
    except Exception:
        sys.modules.pop(name, None)
        return []
    return list(mod.CATALOG)


def _local_files(name: str) -> List[Path]:
    """仓库里已有的、或用户用 download.py 下载到本地的 CSV 文件。"""
    out: List[Path] = []
    for base in (REPO_DATASETS / "data" / name, REPO_DATASETS / "downloads" / name):
        if base.is_dir():
            out += sorted(p for p in base.rglob("*.csv") if p.is_file() and p.stat().st_size <= _MAX_PUBLIC_FILE)
    return out[:_MAX_PUBLIC_FILES]


def catalog_api(req=None):
    have = {d["name"] for d in STORE.list()}
    items = []
    for d in _catalog():
        files = _local_files(d.name)
        items.append({
            "name": d.name, "title": d.title, "kind": d.kind, "license": d.license,
            "size": d.approx_size, "in_repo": bool(d.in_repo), "available": bool(files),
            "files": [p.name for p in files], "manual": bool(d.manual_note),
            "loaded": any(n.startswith(f"{_PUBLIC_PREFIX}{d.name}") for n in have),
            "command": f"python3 datasets/download.py {d.name}",
        })
    return {"datasets": items}


def load_public_api(req):
    name = str((req or {}).get("name", ""))
    if name not in {d.name for d in _catalog()}:
        raise InputError("目录里没有这个数据集")
    files = _local_files(name)
    if not files:
        raise InputError("本机还没有这份数据：请先按提示下载（下载时会显示许可）")
    have = {d["name"] for d in STORE.list()}
    added: List[str] = []
    for f in files:
        label = f"{_PUBLIC_PREFIX}{name}" + ("" if len(files) == 1 else f" / {f.stem}")
        if label in have:
            continue
        parsed = importer.read_file(f.read_bytes(), f.name)
        cols = importer.to_columns(parsed["sheets"][0]["rows"], header=True)
        STORE.add(label, cols["columns"], "imported", {"file": f.name, "public": name})
        added.append(label)
    return {"added": added, "datasets": STORE.list()}
