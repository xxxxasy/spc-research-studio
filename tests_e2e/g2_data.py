"""g2 用例的模拟数据（固定随机种子现场生成，只有模拟数据）。每份返回 CSV 路径和测试里要用的原始数组。"""
from __future__ import annotations

import csv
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


def f6(v: float) -> str:
    return f"{v:.6f}"


def var_data(d: Path, seed: int = 2024122401) -> Dict[str, object]:
    """100 行计量数据：序号（编号列，在第一列）、批次（20 组 × 5）、品种（A/B/C 轮流成段）、阶段（前 50 / 后 50）、
    直径（在控正态）、直径离群（第 3 点 +0.4，第 40 点 −0.35）、重量（另一测量列）。"""
    rng = np.random.default_rng(seed)
    n = 100
    x = np.round(rng.normal(10.0, 0.05, n), 6)
    xo = x.copy(); xo[2] += 0.4; xo[39] -= 0.35
    w = np.round(rng.normal(250.0, 3.0, n), 6)
    part_mu = {"A": 10.0, "B": 12.0, "C": 8.0}
    part_sd = {"A": 0.05, "B": 0.10, "C": 0.03}
    parts = [("A", "B", "C")[(i // 10) % 3] for i in range(n)]
    xp = np.round(np.array([rng.normal(part_mu[p], part_sd[p]) for p in parts]), 6)
    rows = [[i + 1, i // 5 + 1, parts[i], "前段" if i < 50 else "后段", f6(x[i]), f6(xo[i]), f6(w[i]), f6(xp[i])] for i in range(n)]
    p = _write(d / f"g2_var_{seed}.csv", ["序号", "批次", "品种", "阶段", "直径", "直径离群", "重量", "多品种尺寸"], rows)
    return {"path": p, "x": x, "xo": xo, "w": w, "parts": parts, "xp": xp, "batch": np.repeat(np.arange(1, 21), 5)}


def attr_data(d: Path, seed: int = 2024122402) -> Dict[str, object]:
    """25 批计数数据：wafer_id（像编号的数值列，在第一列）、样本量（80–120 不等）、不合格数、缺陷数、检验单位数（1–5）。"""
    rng = np.random.default_rng(seed)
    m = 25
    n = rng.integers(80, 121, m)
    dfc = rng.binomial(n, 0.08)
    units = rng.integers(1, 6, m)
    c = rng.poisson(4.0 * units)
    cc = rng.poisson(6.0, m)
    rows = [[101 + i, int(n[i]), int(dfc[i]), int(c[i]), int(units[i]), int(cc[i])] for i in range(m)]
    p = _write(d / f"g2_attr_{seed}.csv", ["wafer_id", "样本量", "不合格数", "缺陷数", "检验单位数", "板缺陷数"], rows)
    return {"path": p, "n": n, "d": dfc, "c": c, "units": units, "cc": cc}


def np_const_data(d: Path, seed: int = 2024122403) -> Dict[str, object]:
    rng = np.random.default_rng(seed)
    m, n = 30, 100
    dfc = rng.binomial(n, 0.1573, m)
    p = _write(d / f"g2_np_{seed}.csv", ["批号", "不合格品数"], [[i + 1, int(dfc[i])] for i in range(m)])
    return {"path": p, "d": dfc, "n": n}


def rare_data(d: Path, seed: int = 2024122404) -> Dict[str, object]:
    """稀有事件：间隔（几何分布，从 0 起的机会数）、间隔天数（Weibull 形状 1.5、尺度 30）、事件序号（间隔累加 +1 得到的机会序号）。"""
    rng = np.random.default_rng(seed)
    m = 40
    g = rng.geometric(0.02, m) - 1          # 两次事件之间没有事件的机会数（从 0 起）
    t = np.round(30.0 * rng.weibull(1.5, m), 4)
    stamps = np.cumsum(g + 1)               # 每次事件所在的机会序号
    rows = [[i + 1, int(g[i]), f"{t[i]:.4f}", int(stamps[i])] for i in range(m)]
    p = _write(d / f"g2_rare_{seed}.csv", ["事件号", "间隔", "间隔天数", "事件序号"], rows)
    return {"path": p, "g": g, "t": t, "stamps": stamps}


def mv_data(d: Path, seed: int = 2024122405) -> Dict[str, object]:
    """多元子组：20 组 × 5，三个相关变量 x1、x2、x3。"""
    rng = np.random.default_rng(seed)
    cov = np.array([[1.0, 0.6, 0.3], [0.6, 1.0, 0.4], [0.3, 0.4, 1.0]])
    X = rng.multivariate_normal([10, 20, 30], cov, 100)
    X = np.round(X, 6)
    rows = [[i // 5 + 1] + [f6(v) for v in X[i]] for i in range(100)]
    p = _write(d / f"g2_mv_{seed}.csv", ["子组", "x1", "x2", "x3"], rows)
    return {"path": p, "X": X}


def pareto_data(d: Path, seed: int = 7) -> Dict[str, object]:
    cats = (["划痕"] * 40 + ["气泡"] * 25 + ["缺角"] * 15 + ["色差"] * 8 + ["尺寸"] * 5 + ["其他杂项"] * 3 + [""] * 4)
    rng = np.random.default_rng(seed)
    rng.shuffle(cats)
    p = _write(d / f"g2_pareto{seed}.csv", ["编号", "缺陷类别"], [[i + 1, c] for i, c in enumerate(cats)])
    p3 = _write(d / f"g2_pareto3_{seed}.csv", ["缺陷", "次数"], [["划痕", 50 + seed % 3], ["气泡", 30], ["缺角", 20]])
    return {"path": p, "cats": cats, "path3": p3}


def odd_data(d: Path, seed: int = 2024122406) -> Dict[str, Path]:
    """异常输入用的小文件：含缺失值、只有 3 行、常数列、全是文字的列、两列同名、1 万行。"""
    rng = np.random.default_rng(seed)
    out = {}
    x = np.round(rng.normal(5, 0.2, 40), 6)
    miss = [f6(v) for v in x]
    for i in (5, 6, 20):
        miss[i] = ""
    out["missing"] = _write(d / f"g2_missing_{seed}.csv", ["序号", "测量"], [[i + 1, miss[i]] for i in range(40)])
    out["missing_x"] = x
    out["short"] = _write(d / f"g2_short_{seed}.csv", ["序号", "测量"], [[1, "5.01"], [2, "4.98"], [3, f"5.0{3 + seed % 5}"]])
    out["const"] = _write(d / f"g2_const_{seed}.csv", ["序号", "常数列", "测量"], [[i + 1, "5.0", f6(v)] for i, v in enumerate(x)])
    out["text"] = _write(d / f"g2_text_{seed}.csv", ["序号", "备注", "测量"], [[i + 1, f"批{i % 3}", f6(v)] for i, v in enumerate(x)])
    big = np.round(rng.normal(0, 1, 10000), 5)
    out["big"] = _write(d / f"g2_big_{seed}.csv", ["行", "信号"], [[i + 1, f"{v:.5f}"] for i, v in enumerate(big)])
    out["big_x"] = big
    return out
