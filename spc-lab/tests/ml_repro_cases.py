"""机器学习控制图跨平台一致性用的固定数据和关键输出（tests/test_rc_iforest_repro.py 与 tests/ml_repro_report.py 共用）。

数据只用均匀随机数（PCG64 的位运算，各平台相同）和加减乘除、取整生成，不用正态随机数和数学库函数，
所以在每台计算机上逐位相同。其中两列只有几个档位（像压力、流量），用来检查取值相同的观测在计算中保持相同。

关键输出存成“黄金值”（tests/golden_ml_repro.json，在一台 Linux 计算机上生成）；各平台算出的结果与它比较。
重新生成：SPC_WRITE_GOLDEN=1 python -m unittest tests.test_rc_iforest_repro
"""
from __future__ import annotations

import json
import os
from collections import OrderedDict
from typing import Any, Dict, List

import numpy as np

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden_ml_repro.json")
N, PHASE1, F0, F1 = 600, 300, 450, 520
COLS = ["c0", "c1", "c2", "pressure", "flow"]

# 只训练、打分的图（参数取小一些，测试快）
FIT_SPECS: List[Dict[str, Any]] = [
    {"key": "isolation_forest", "params": {}},
    {"key": "rf_contrast", "params": {"n_trees": 30}},
    {"key": "autoencoder", "params": {"epochs": 400}},
    {"key": "sparse_ae", "params": {"epochs": 300}},
    {"key": "attn_pred", "params": {"epochs": 200}},
    {"key": "deep_autoencoder", "params": {"epochs": 40}},
    {"key": "nn_custom", "params": {"template": "mlp_ae", "epochs": 15}},
    {"key": "nn_custom", "params": {"template": "res_ae", "epochs": 10}},
    {"key": "nn_custom", "params": {"template": "cnn_ae", "epochs": 8}},
    {"key": "nn_custom", "params": {"template": "lstm_pred", "epochs": 4}},
    {"key": "nn_custom", "params": {"template": "cnn_lstm", "epochs": 4}},
    {"key": "knn", "params": {}},
    {"key": "kde", "params": {}},
    {"key": "svdd", "params": {}},
    {"key": "kernel_pca", "params": {}},
]
# 走一遍“多图对比 → 带标签的实际数据”（校准、监控、报警），对比控制限、报警位置、ARL 估计
LABELED_CHARTS = [
    {"type": "library", "method": "isolation_forest", "params": {}, "residual": False},
    {"type": "library", "method": "autoencoder", "params": {"epochs": 300}, "residual": False},
    {"type": "library", "method": "pca", "params": {}, "residual": False},
]


def spec_name(s: Dict[str, Any]) -> str:
    t = s["params"].get("template")
    return s["key"] + (f"[{t}]" if t else "")


def make_data() -> Dict[str, np.ndarray]:
    r = np.random.default_rng(20261224)
    U = r.random((N, 12, 4))
    g = U[:, 0]
    for k in range(1, 12):              # 12 个均匀数之和 − 6 ≈ 标准正态（逐项相加，顺序固定）
        g = g + U[:, k]
    g = g - 6.0
    c0 = g[:, 0]
    c1 = 0.6 * g[:, 0] + 0.8 * g[:, 1]
    c2 = 0.5 * g[:, 2] + 2.0
    pressure = np.clip(np.floor(g[:, 3] + 2.5), 0.0, 4.0) * 0.25          # 5 个档位
    flow = np.round(g[:, 1] * 3.0) / 3.0 + 120.0                          # 约 20 个档位
    lab = np.zeros(N)
    c0 = c0.copy()
    c1 = c1.copy()
    c0[F0:F1] += 2.0
    c1[F0:F1] += 1.0
    lab[F0:F1] = 1.0
    return OrderedDict([("c0", c0), ("c1", c1), ("c2", c2), ("pressure", pressure), ("flow", flow), ("anomaly", lab)])


def matrix(d=None) -> np.ndarray:
    d = d or make_data()
    return np.column_stack([d[c] for c in COLS])


def fit_outputs(spec: Dict[str, Any], X: np.ndarray) -> Dict[str, Any]:
    from spc_lab.charts import get_chart
    from spc_lab.charts.ml import _TRAINED
    _TRAINED.clear()
    c = get_chart(spec["key"], dict(spec["params"]))
    c.fit(X[:PHASE1])
    s = np.asarray(c.series_scores(X), float)
    return {"scores_sum": float(np.sum(s)), "scores_rows": [float(s[i]) for i in (0, 123, PHASE1 + 7, F0 + 3, N - 1)],
            "train_q99": float(np.quantile(np.asarray(c.train_scores, float), 0.99)), "z0": float(c.z0),
            "h_hi": float(c.h_hi), "scores": s}


def labeled_outputs(n_cal: int = 200) -> Dict[str, Any]:
    from spc_lab.charts.ml import _TRAINED
    from spc_lab.studio import compare
    from spc_lab.studio.store import STORE
    _TRAINED.clear()
    ds = STORE.add("跨平台一致性", make_data(), "imported").id
    r = compare.labeled({"mode": "labeled", "dataset": ds, "columns": COLS, "label": "anomaly",
                         "calibration": "simulated", "target_arl0": 50, "seed": 7, "phase1": PHASE1,
                         "n_cal": n_cal, "charts": LABELED_CHARTS})
    out = {}
    for row, st in zip(r["results"], r["stats"]):
        out[row["name"]] = {"h": row["h"], "calibration_arl0": row["calibration_arl0"],
                            "false_alarms": row["false_alarms"], "segments_detected": row["segments_detected"],
                            "median_delay": row["median_delay"], "alarms": st["alarms"]}
    return out


# 新功能（差分、慢漂移补偿、第一阶段重抽样校准、样本外参考数据校准）走一遍带标签的多图对比，孤立森林和自编码器
FEAT_CHARTS = LABELED_CHARTS[:2]
FEAT_CASES = ["empirical", "drift", "reference_current", "reference_own", "diff"]


def make_reference() -> Dict[str, np.ndarray]:
    """样本外参考数据：同样的生成方式、另一个种子、整体偏一点（工况不同），全是正常行。"""
    r = np.random.default_rng(20261225)
    U = r.random((N, 12, 4))
    g = U[:, 0]
    for k in range(1, 12):
        g = g + U[:, k]
    g = g - 6.0
    return OrderedDict([("c0", g[:, 0] + 0.5), ("c1", 0.6 * g[:, 0] + 0.8 * g[:, 1]), ("c2", 0.5 * g[:, 2] + 2.25),
                        ("pressure", np.clip(np.floor(g[:, 3] + 2.5), 0.0, 4.0) * 0.25),
                        ("flow", np.round(g[:, 1] * 3.0) / 3.0 + 121.0), ("anomaly", np.zeros(N))])


def feat_outputs(case: str, n_cal: int = 200) -> Dict[str, Any]:
    from spc_lab.charts.ml import _TRAINED
    from spc_lab.studio import api, compare
    from spc_lab.studio.store import STORE
    _TRAINED.clear()
    ds = STORE.add("跨平台一致性-新功能", make_data(), "imported").id
    req = {"mode": "labeled", "dataset": ds, "columns": COLS, "label": "anomaly", "calibration": "simulated",
           "target_arl0": 50, "seed": 7, "phase1": PHASE1, "n_cal": n_cal, "charts": FEAT_CHARTS}
    if case == "empirical":
        req.update(calibration="empirical", block=5)
    elif case == "drift":
        req["drift"] = {"columns": ["c2", "flow"], "time_constant": 50, "guard": 10, "clip": 3}
    elif case.startswith("reference"):
        ref = STORE.add("跨平台一致性-参考", make_reference(), "imported").id
        req.update(calibration="reference", block=5,
                   reference={"datasets": [ref], "standardize": "current" if case == "reference_current" else "own"})
    elif case == "diff":
        d2 = api.data_transform({"dataset": ds, "op": "diff", "columns": ["c2", "flow"]})["dataset"]["id"]
        req.update(dataset=d2, phase1=PHASE1 - 1)
    made = [ds] + ([req["reference"]["datasets"][0]] if "reference" in req else []) + ([req["dataset"]] if case == "diff" else [])
    try:
        r = compare.labeled(req)
    finally:
        for i in made:   # 用完就从内存里移走：测试会调用很多次，内存里未保存的数据集最多 30 份
            try:
                STORE.remove(i)
            except Exception:
                pass
    out = {}
    for row, st in zip(r["results"], r["stats"]):
        out[row["name"]] = {"h": row["h"], "calibration_arl0": row["calibration_arl0"],
                            "false_alarms": row["false_alarms"], "segments_detected": row["segments_detected"],
                            "median_delay": row["median_delay"], "alarms": st["alarms"]}
    return out


def compute_all() -> Dict[str, Any]:
    X = matrix()
    fits = {}
    for s in FIT_SPECS:
        o = fit_outputs(s, X)
        o.pop("scores")
        fits[spec_name(s)] = o
    return {"fits": fits, "labeled": labeled_outputs(), "feat": {c: feat_outputs(c) for c in FEAT_CASES}}


def load_golden() -> Dict[str, Any]:
    with open(GOLDEN, encoding="utf-8") as f:
        return json.load(f)


def rel(a: float, b: float) -> float:
    if a is None or b is None:
        return 0.0 if a == b else float("inf")
    return abs(float(a) - float(b)) / max(abs(float(b)), 1e-12)
