"""用例用到的小 CSV 文件：固定随机种子现场生成（全是模拟数据，不含任何用户数据）。

返回每份文件的路径和“真值”（行数、列数、数值列、每列的有效值、缺失、均值、标准差、最小、最大），
真值用 csv + numpy 自己算，不调用软件的函数。
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List

import numpy as np

MISSING = {"", "NA", "N/A", "#N/A", "*", "nan", "NaN", "null", "NULL", "-"}


def _write(path: Path, header: List[str], rows: List[List[object]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def truth(path: Path) -> Dict[str, object]:
    with open(path, encoding="utf-8") as f:
        rows = list(csv.reader(f))
    head, body = rows[0], rows[1:]
    cols = {}
    numeric = []
    for j, h in enumerate(head):
        raw = [r[j].strip() if j < len(r) else "" for r in body]
        miss = sum(1 for v in raw if v in MISSING)
        vals = []
        is_num = True
        for v in raw:
            if v in MISSING:
                continue
            try:
                vals.append(float(v))
            except ValueError:
                is_num = False
        info = {"n": len(raw) - miss, "missing": miss, "numeric": is_num}
        if is_num and vals:
            a = np.array(vals)
            info.update(mean=float(a.mean()), sd=float(a.std(ddof=1)) if len(a) > 1 else 0.0, min=float(a.min()), max=float(a.max()))
            numeric.append(h)
        cols[h] = info
    return {"rows": len(body), "cols": len(head), "numeric": numeric, "columns": head, "col": cols}


def make_files(d: Path, seed: int = 20261224) -> Dict[str, Path]:
    """seed 不同 → 内容不同（中英文两遍各用一份，免得“我的数据集”按内容去重）。"""
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    files = {}
    # 1. 正常文件：编号、两列测量值、一列班次
    p = d / "normal.csv"
    n = 60
    x = rng.normal(10.0, 0.05, n)
    y = rng.normal(250.0, 3.0, n)
    _write(p, ["id", "diameter", "weight", "shift"],
           [[i + 1, f"{x[i]:.4f}", f"{y[i]:.2f}", "AB"[i % 2]] for i in range(n)])
    files["normal"] = p
    # 2. 中文列名
    p = d / "中文列名.csv"
    t = rng.normal(80.0, 1.5, 40)
    pr = rng.normal(1.20, 0.02, 40)
    _write(p, ["序号", "温度（℃）", "压力 MPa", "班组"],
           [[i + 1, f"{t[i]:.2f}", f"{pr[i]:.3f}", ["甲班", "乙班"][i % 2]] for i in range(40)])
    files["cjk"] = p
    # 3. 缺失值：空格、NA、#N/A 都算缺失
    p = d / "missing.csv"
    v = rng.normal(5.0, 1.0, 30)
    w = rng.normal(0.0, 2.0, 30)
    rows = []
    for i in range(30):
        a = "" if i in (3, 17) else ("NA" if i == 9 else f"{v[i]:.3f}")
        b = "#N/A" if i == 25 else f"{w[i]:.3f}"
        rows.append([i + 1, a, b])
    _write(p, ["t", "a", "b"], rows)
    files["missing"] = p
    # 4. 常数列
    p = d / "constant.csv"
    z = rng.normal(0.0, 1.0, 25)
    _write(p, ["t", "const", "z"], [[i + 1, "5.0" if seed == 20261224 else "7.5", f"{z[i]:.4f}"] for i in range(25)])
    files["constant"] = p
    return files


def make_cc_file(d: Path) -> Path:
    """控制图用：100 个直径观测（每 5 个一个子组），固定种子。"""
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    x = rng.normal(10.0, 0.05, 100)
    p = d / "cc_diameter.csv"
    _write(p, ["零件号", "直径"], [[i + 1, f"{x[i]:.4f}"] for i in range(100)])
    return p


def read_column(path: Path, name: str) -> np.ndarray:
    with open(path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        return np.array([float(row[name]) for row in r])
