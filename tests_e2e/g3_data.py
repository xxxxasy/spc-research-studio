"""g3 组用例的模拟数据（固定随机种子现场生成，不含任何用户数据）。

每个函数写一个 CSV，返回 (路径, 原始数组/列)。期望值由用例自己用 numpy / scipy 按教科书公式算，不调用软件的函数。
"""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Dict, List

import numpy as np


def _write(path: Path, header: List[str], rows: List[List[object]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


def measure(d: Path, seed: int = 31) -> Dict[str, object]:
    """分析页用：序号、x、y（x 的配对测量）、组别（A/B，文字）、批次（P/Q/R，文字）、合格（0/1）。40 行。"""
    rng = np.random.default_rng(seed)
    n = 40
    x = np.round(rng.normal(10.0, 0.5, n), 4)
    y = np.round(x + rng.normal(0.3, 0.4, n), 4)
    grp = np.array(["A"] * 20 + ["B"] * 20)
    x[20:] = np.round(x[20:] + 0.45, 4)        # B 组均值高一点
    batch = np.array(["PQR"[i % 3] for i in range(n)])
    ok = (rng.random(n) < 0.3).astype(int)
    life = np.round(np.exp(rng.normal(1.0, 0.8, n)), 4)     # 右偏（对数正态）：非正态能力、容差区间、正态性被拒绝
    p = _write(d / "g3_分析数据.csv", ["序号", "x", "y", "组别", "批次", "合格", "寿命"],
               [[i + 1, f"{x[i]:.4f}", f"{y[i]:.4f}", grp[i], batch[i], int(ok[i]), f"{life[i]:.4f}"] for i in range(n)])
    return {"path": p, "x": x, "y": y, "grp": grp, "batch": batch, "ok": ok, "life": life}


def special(d: Path, seed: int = 41) -> Dict[str, object]:
    """异常数据：极小尺度（1e9 量级、波动 1e-4）、全部相同的两组、每组只有 2 个值。"""
    rng = np.random.default_rng(seed)
    big = 1e9 + rng.normal(0, 1e-4, 30)
    rows = []
    for i in range(30):
        same = 5.0
        g = "甲" if i < 15 else "乙"
        two = f"{[1.0, 2.0, 1.5, 3.5][i]:.1f}" if i < 4 else ""
        g2 = ("甲" if i < 2 else "乙") if i < 4 else ""
        rows.append([i + 1, f"{big[i]:.6f}", same, g, two, g2])
    p = _write(d / "g3_异常数据.csv", ["序号", "大数", "全同", "分组", "两两", "两两组"], rows)
    return {"path": p, "big": big}


def ar_series(d: Path, seed: int = 32, n: int = 200, phi: float = 0.6) -> Dict[str, object]:
    """第一列是时间索引 t、第二列是测量 x（AR(1)）：检查默认不选 t（H193 / H264）。"""
    rng = np.random.default_rng(seed)
    e = rng.normal(0, 1, n + 50)
    x = np.zeros(n + 50)
    for i in range(1, n + 50):
        x[i] = phi * x[i - 1] + e[i]
    x = np.round(50 + x[50:], 4)
    p = _write(d / "g3_自相关序列.csv", ["t", "x"], [[i + 1, f"{x[i]:.4f}"] for i in range(n)])
    return {"path": p, "x": x}


def gage(d: Path, seed: int = 33) -> Dict[str, object]:
    """交叉型量具 R&R：10 零件 × 3 操作员 × 3 次。列：零件、操作员（甲乙丙）、测量值。"""
    rng = np.random.default_rng(seed)
    parts = rng.normal(0, 1.0, 10)
    ops = np.array([0.0, 0.15, -0.1])
    rows, y = [], np.zeros((10, 3, 3))
    for i in range(10):
        for j in range(3):
            for k in range(3):
                v = round(20 + parts[i] + ops[j] + rng.normal(0, 0.25), 4)
                y[i, j, k] = v
                rows.append([i + 1, "甲乙丙"[j], f"{v:.4f}"])
    p = _write(d / "g3_量具交叉.csv", ["零件", "操作员", "测量值"], rows)
    return {"path": p, "y": y}


def mv(d: Path, seed: int = 34, n: int = 500, shift_at: int = 401, shift: float = 2.5) -> Dict[str, object]:
    """三变量相关过程（ρ = 0.5）：第 shift_at 行起 x2 偏移 shift 个标准差；状态列标“正常 / x2偏移”。
    第一列是序号（检查默认不选它）。"""
    rng = np.random.default_rng(seed)
    S = np.array([[1, 0.5, 0.5], [0.5, 1, 0.5], [0.5, 0.5, 1]])
    X = rng.multivariate_normal([0, 0, 0], S, n, method="cholesky")   # 默认的 SVD 做法在不同处理器上给出不同的数
    X[shift_at - 1:, 1] += shift
    X = np.round(X, 4)
    lab = ["正常" if i < shift_at - 1 else "x2偏移" for i in range(n)]
    # 历史上也出现过一段 x2 偏移（第 150–170 行），供“像哪类旧故障”比对
    for i in range(149, 170):
        X[i, 1] = round(X[i, 1] + shift, 4)
        lab[i] = "x2偏移"
    p = _write(d / "g3_三变量.csv", ["序号", "x1", "x2", "x3", "状态"],
               [[i + 1, *[f"{v:.4f}" for v in X[i]], lab[i]] for i in range(n)])
    return {"path": p, "X": X, "lab": lab, "shift_at": shift_at}


def labeled(d: Path, seed: int = 35) -> Dict[str, object]:
    """带故障标签的数据（多图对比用）：时间、x1、x2、fault（0 正常 / 1 故障）。
    前 400 行正常；401–450 x1 偏 +2；451–600 正常；601–650 x1 偏 +2；之后正常到 800。"""
    rng = np.random.default_rng(seed)
    n = 800
    X = rng.normal(0, 1, (n, 2))
    lab = np.zeros(n, dtype=int)
    for a, b in ((400, 450), (600, 650)):
        X[a:b, 0] += 2.0
        lab[a:b] = 1
    X = np.round(X, 4)
    p = _write(d / "g3_带标签.csv", ["时间", "x1", "x2", "fault"],
               [[i + 1, f"{X[i, 0]:.4f}", f"{X[i, 1]:.4f}", int(lab[i])] for i in range(n)])
    return {"path": p, "X": X, "lab": lab}


def forecast(d: Path, seed: int = 36, n: int = 48) -> Dict[str, object]:
    """月度序列：月（序号）、产量 = 100 + 0.5 t + 5 sin(2πt/12) + 噪声。"""
    rng = np.random.default_rng(seed)
    t = np.arange(1, n + 1)
    y = np.round(100 + 0.5 * t + 5 * np.sin(2 * math.pi * t / 12) + rng.normal(0, 1, n), 3)
    p = _write(d / "g3_月度产量.csv", ["月", "产量"], [[int(t[i]), f"{y[i]:.3f}"] for i in range(n)])
    return {"path": p, "y": y}


GM_Y = [2.874, 3.278, 3.337, 3.390, 3.679]   # 邓聚龙灰色系统教材里常用的 GM(1,1) 例题数据


def gm(d: Path) -> Dict[str, object]:
    p = _write(d / "g3_灰色小样本.csv", ["序号", "y"], [[i + 1, v] for i, v in enumerate(GM_Y)])
    return {"path": p, "y": np.array(GM_Y)}


def type1(d: Path, seed: int = 37) -> Dict[str, object]:
    """类型 1 量具研究：同一标准件（参考值 10.000）测 50 次。"""
    rng = np.random.default_rng(seed)
    y = np.round(rng.normal(10.0015, 0.002, 50), 5)
    p = _write(d / "g3_类型1.csv", ["次序", "测量值"], [[i + 1, f"{y[i]:.5f}"] for i in range(50)])
    return {"path": p, "y": y, "ref": 10.0, "tol": 0.1}


def linearity(d: Path, seed: int = 38) -> Dict[str, object]:
    """线性与偏倚：5 个零件（参考值 2、4、6、8、10），每个测 12 次；偏倚 = 0.1 − 0.02·参考值 + 噪声。"""
    rng = np.random.default_rng(seed)
    refs = [2.0, 4.0, 6.0, 8.0, 10.0]
    rows, ref_all, y_all = [], [], []
    for i, r in enumerate(refs):
        for _ in range(12):
            v = round(r + 0.1 - 0.02 * r + rng.normal(0, 0.03), 4)
            rows.append([i + 1, r, f"{v:.4f}"])
            ref_all.append(r)
            y_all.append(v)
    p = _write(d / "g3_线性偏倚.csv", ["零件", "参考值", "测量值"], rows)
    return {"path": p, "ref": np.array(ref_all), "y": np.array(y_all)}


def attribute(d: Path, seed: int = 39) -> Dict[str, object]:
    """属性一致性：12 个样品 × 3 名检验员 × 2 次，评级“合格 / 不合格”，另有标准列。"""
    rng = np.random.default_rng(seed)
    std = ["合格" if rng.random() < 0.6 else "不合格" for _ in range(12)]
    rows, R = [], {}
    for s in range(12):
        for a, who in enumerate(["张", "李", "王"]):
            for k in range(2):
                flip = rng.random() < (0.08 + 0.06 * a)
                v = std[s] if not flip else ("不合格" if std[s] == "合格" else "合格")
                rows.append([f"S{s + 1:02d}", who, v, std[s]])
                R[(s, a, k)] = v
    p = _write(d / "g3_属性一致性.csv", ["样品", "检验员", "评级", "标准"], rows)
    return {"path": p, "R": R, "std": std}


def glm(d: Path, seed: int = 40) -> Dict[str, object]:
    """平衡的两因子试验：温度（3 水平）× 催化剂（2 水平）× 4 次重复。"""
    rng = np.random.default_rng(seed)
    A = ["低", "中", "高"]
    B = ["甲", "乙"]
    rows, Y = [], np.zeros((3, 2, 4))
    for i in range(3):
        for j in range(2):
            for k in range(4):
                v = round(60 + 3 * i + 2 * j + (1.5 if (i == 2 and j == 1) else 0) + rng.normal(0, 1.2), 3)
                Y[i, j, k] = v
                rows.append([A[i], B[j], f"{v:.3f}"])
    p = _write(d / "g3_收率试验.csv", ["温度", "催化剂", "收率"], rows)
    return {"path": p, "Y": Y}


def tiny(d: Path) -> Path:
    """只有 3 行的数据（异常输入：很短的数据）。"""
    return _write(d / "g3_三行.csv", ["序号", "x", "y"], [[1, "1.0", "2.0"], [2, "1.5", "2.2"], [3, "0.8", "1.9"]])


def constant(d: Path) -> Path:
    """常数列 + 缺失值：x 全是 5，y 有空格和 NA。"""
    rows = [[i + 1, "5", ("" if i in (3, 7) else ("NA" if i == 11 else f"{1 + 0.1 * i:.2f}"))] for i in range(30)]
    return _write(d / "g3_常数与缺失.csv", ["序号", "x", "y"], rows)
