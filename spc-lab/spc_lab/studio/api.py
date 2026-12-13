"""模拟工作台的计算接口（纯函数，便于测试）。网页通过 server.py 调用这些函数。

所有输入都按白名单解析并设上限：只接受内置过程、故障与控制图，不接受插件文件路径。
"""
from __future__ import annotations

import math

import numpy as np
from typing import Any, Dict, List

from ..charts import REGISTRY, list_methods
from ..engine.charts import ChartSpec
from ..engine.experiment import run_experiment
from ..engine.path import chart_on_path, simulate_path
from ..engine.process import FAULT_TYPES, NOISE_TYPES, FaultSpec, ProcessSpec
from ..engine.simulate import calibrate_h
from . import interpret
from .presets import PRESETS

LIMITS = {"dim": 20, "length": 5000, "charts": 8, "deltas": 12, "n_cal": 20000, "n_val": 20000, "n_oc": 20000,
          "target_arl0": 2000}


class InputError(ValueError):
    """用户输入不合法（返回给网页显示，不是程序错误）。"""


def _num(d: Dict[str, Any], key: str, default, lo=None, hi=None, kind=float):
    v = d.get(key, default)
    try:
        v = kind(v)
    except (TypeError, ValueError):
        raise InputError(f"{key} 须为数字")
    if kind is float and v != v:
        raise InputError(f"{key} 须为数字")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise InputError(f"{key} 须在 {lo}–{hi} 之间")
    return v


def parse_process(d: Dict[str, Any]) -> ProcessSpec:
    model = d.get("model", "iid")
    noise = d.get("noise", "normal")
    if model not in ("iid", "ar1"):
        raise InputError("过程模型须为 iid 或 ar1")
    if noise not in NOISE_TYPES:
        raise InputError(f"噪声分布须为 {', '.join(NOISE_TYPES)} 之一")
    try:
        dim = _num(d, "dim", 1, 1, LIMITS["dim"], int)
        corr_type, shift_dir = d.get("corr_type", "equi"), d.get("shift_dir", "first")
        if corr_type not in ("equi", "ar1") or shift_dir not in ("first", "all"):
            raise InputError("相关结构须为 equi 或 ar1，偏移方向须为 first 或 all")
        return ProcessSpec(model=model, phi=_num(d, "phi", 0.0, -0.99, 0.99) if model == "ar1" else 0.0,
                           noise=noise, df=_num(d, "df", 5.0, 2.1, 1000),
                           gamma_shape=_num(d, "gamma_shape", 2.0, 0.1, 1000),
                           lognorm_sigma=_num(d, "lognorm_sigma", 0.5, 0.05, 2.0),
                           dim=dim, corr=_num(d, "corr", 0.0, -0.99, 0.99) if dim > 1 else 0.0,
                           corr_type=corr_type if dim > 1 else "equi",
                           shift_dir=shift_dir if dim > 1 else "first")
    except ValueError as e:
        raise InputError(str(e))


def parse_fault(d: Dict[str, Any], delta=None) -> FaultSpec:
    ftype = d.get("type", "none")
    if ftype not in FAULT_TYPES:
        raise InputError(f"故障类型须为 {', '.join(FAULT_TYPES)} 之一")
    try:
        return FaultSpec(type=ftype, delta=float(delta) if delta is not None else _num(d, "delta", 0.0, -10, 10),
                         tau=_num(d, "tau", 1, 1, 100000, int),
                         drift_period=_num(d, "drift_period", 50.0, 1, 100000))
    except ValueError as e:
        raise InputError(str(e))


def parse_chart(d: Dict[str, Any], process: ProcessSpec) -> ChartSpec:
    ctype = d.get("type")
    if ctype not in ("shewhart", "ewma", "cusum", "library"):
        raise InputError("控制图须为 shewhart、ewma、cusum 或控制图库中的方法")
    residual = bool(d.get("residual", False))
    if residual and process.model != "ar1":
        raise InputError("残差图只用于 AR(1) 过程")
    if ctype == "library":
        method, params = d.get("method"), d.get("params") or {}
        if method not in REGISTRY:
            raise InputError("控制图库中没有这个方法")
        if not isinstance(params, dict) or len(params) > 10:
            raise InputError("控制图参数格式不对")
        try:
            return ChartSpec(type="library", method=method, params=dict(params), residual=residual,
                             phi_model=process.phi if residual else None)
        except ValueError as e:
            raise InputError(str(e))
    try:
        return ChartSpec(type=ctype, name=(str(d["name"])[:40] if d.get("name") else None),
                         lam=_num(d, "lambda", 0.1, 0.01, 1.0),
                         limits=d.get("limits", "steady"), k=_num(d, "k", 0.5, 0, 5),
                         headstart=_num(d, "headstart", 0.0, 0, 50), residual=residual,
                         phi_model=process.phi if residual else None)
    except ValueError as e:
        raise InputError(str(e))


def _charts(req: Dict[str, Any], process: ProcessSpec) -> List[ChartSpec]:
    charts = [parse_chart(c, process) for c in req.get("charts", [])]
    if not charts:
        raise InputError("请至少选择一个控制图")
    if len(charts) > LIMITS["charts"]:
        raise InputError(f"一次最多比较 {LIMITS['charts']} 个控制图")
    for c in charts:
        fam = REGISTRY[c.method].family if c.type == "library" else "univariate"
        if fam == "ml":
            if c.residual:
                raise InputError("机器学习控制图暂不支持残差选项")
            if process.dim < REGISTRY[c.method].min_dim:
                raise InputError(f"{c.label()} 需要至少 {REGISTRY[c.method].min_dim} 个变量")
            continue
        mv = fam == "multivariate"
        if process.dim > 1 and not mv:
            raise InputError(f"{c.label()} 是单变量控制图；{process.dim} 维过程请选多元控制图")
        if process.dim == 1 and mv:
            raise InputError(f"{c.label()} 是多元控制图；请把变量个数设为 2 以上")
        if mv and c.residual:
            raise InputError("多元控制图暂不支持残差选项")
    labels = [c.label() for c in charts]
    if len(set(labels)) != len(labels):
        raise InputError("控制图设置有重复")
    return charts


def presets() -> Dict[str, Any]:
    return {"presets": PRESETS, "limits": LIMITS}


def methods() -> Dict[str, Any]:
    """控制图库中的方法及其可调参数（网页据此生成参数输入框）。"""
    return {"methods": list_methods()}


def _stat_list(stat, h: float) -> List[float]:
    """转成可写入 JSON 的数字；"立即报警"类规则产生的无穷大画在控制限上方。"""
    cap = 2.0 * h
    return [round(float(v), 5) if math.isfinite(v) else cap for v in stat]


def path_demo(req: Dict[str, Any]) -> Dict[str, Any]:
    """生成一条序列，按目标 ARL₀ 校准每个控制图的控制限，返回统计量与报警点。"""
    process = parse_process(req.get("process", {}))
    fault = parse_fault(req.get("fault", {}))
    charts = _charts(req, process)
    length = _num(req, "length", 300, 10, LIMITS["length"], int)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    n_cal = _num(req, "n_cal", 2000, 200, LIMITS["n_cal"], int)
    x = simulate_path(process, length, seed, fault)
    out = []
    for ci, chart in enumerate(charts):
        cal = calibrate_h(process, chart, target, n_cal, int(max(20 * target, 2000)), seed, ci)
        r = chart_on_path(chart, x, cal["h"], process)
        out.append({"name": chart.label(), "h": r["h"], "stat": _stat_list(r["stat"], r["h"]),
                    "alarms": r["alarms"], "first_alarm": r["first_alarm"],
                    "calibration_arl0": cal["calibration_arl0"], "n_cal": n_cal})
    res = {"process": process.label(), "fault": fault.label(), "tau": fault.tau if fault.type != "none" else None,
            "x": [round(float(v), 5) for v in x] if x.ndim == 1 else [[round(float(v), 5) for v in row] for row in x],
            "dim": process.dim, "charts": out, "target_arl0": target,
            "note": "控制限按目标 ARL₀ 用蒙特卡洛校准（同一过程、无故障）；这只是一条路径，报警早晚有偶然性，比较方法请看蒙特卡洛 ARL。"}
    res["interpretation"] = interpret.path_demo(res)
    return res


def arl_study(req: Dict[str, Any]) -> Dict[str, Any]:
    """校准 → 独立在控验证 → 各偏移下的失控 ARL（调用论文级实验引擎）。"""
    process = parse_process(req.get("process", {}))
    charts = _charts(req, process)
    fault_req = req.get("fault", {"type": "mean_shift"})
    ftype = fault_req.get("type", "mean_shift")
    if ftype == "none":
        raise InputError("ARL 评价需要选择一种故障类型")
    deltas = fault_req.get("deltas", [0.5, 1.0])
    if not isinstance(deltas, list) or not 1 <= len(deltas) <= LIMITS["deltas"]:
        raise InputError(f"偏移量须为 1–{LIMITS['deltas']} 个数字")
    faults = [parse_fault(fault_req, d) for d in deltas]  # 逐个校验
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    cfg = {
        "schema": "spc-lab-experiment/1", "seed": _num(req, "seed", 1, 0, 2**31 - 1, int),
        "process": process.to_dict(), "charts": [c.to_dict() for c in charts],
        "calibration": {"mode": "calibrated", "target_arl0": target,
                        "n_cal": _num(req, "n_cal", 5000, 500, LIMITS["n_cal"], int),
                        "n_val": _num(req, "n_val", 5000, 500, LIMITS["n_val"], int),
                        "tolerance": 0.05, "precision": 0.03},
        "faults": [{"type": ftype, "deltas": [f.delta for f in faults], "tau": faults[0].tau,
                    "drift_period": faults[0].drift_period}],
        "n_oc": _num(req, "n_oc", 3000, 200, LIMITS["n_oc"], int),
    }
    res = run_experiment(cfg)
    rows = []
    for r in res["results"]:
        ic = r["ic_validation"]
        rows.append({"name": r["name"], "h": r["h"], "arl0": ic["restricted_mean"], "arl0_mcse": ic["mcse"],
                     "status": ic["status"],
                     "oc": [{"delta": o["fault"]["delta"], "arl": o["restricted_mean"], "mcse": o["mcse"],
                             "censored": o["censored"], "ced": o.get("restricted_ced"),
                             "ced_mcse": o.get("ced_mcse"), "p_alarm_before_tau": o.get("p_alarm_before_tau")}
                            for o in r["oc"]]})
    out = {"process": process.label(), "fault_type": ftype, "tau": faults[0].tau, "target_arl0": target,
           "results": rows, "warnings": res["warnings"], "protocol_hash": res["protocol_hash"],
           "seconds": res["seconds"], "config": cfg}
    out["interpretation"] = interpret.arl_study(out)
    return out


# ====================================================================== 数据集
from .store import STORE, DataError  # noqa: E402


def _dataset(req: Dict[str, Any]):
    try:
        return STORE.get(req.get("dataset"))
    except DataError as e:
        raise InputError(str(e))


def data_list(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return {"datasets": STORE.list()}


def data_simulate(req: Dict[str, Any]) -> Dict[str, Any]:
    """按"模拟"页的过程与故障设置生成一个数据集，供控制图、能力分析、检验使用。"""
    process = parse_process(req.get("process", {}))
    fault = parse_fault(req.get("fault", {}))
    length = _num(req, "length", 300, 10, LIMITS["length"] * 20, int)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    shift, scale = _num(req, "mean", 0.0, -1e9, 1e9), _num(req, "sd", 1.0, 1e-12, 1e9)
    x = simulate_path(process, length, seed, fault) * scale + shift
    cols: Dict[str, Any] = {"t": np.arange(1, length + 1, dtype=float)}
    if x.ndim == 1:
        cols["x"] = x
    else:
        for j in range(x.shape[1]):
            cols[f"x{j + 1}"] = x[:, j]
    name = str(req.get("name") or f"模拟：{process.label()}，{fault.label()}")
    meta = {"process": process.label(), "fault": fault.label(), "seed": seed, "length": length,
            "tau": fault.tau if fault.type != "none" else None, "mean": shift, "sd": scale}
    try:
        ds = STORE.add(name, cols, "simulated", meta)
    except DataError as e:
        raise InputError(str(e))
    return {"dataset": ds.info(), "datasets": STORE.list()}


def _cell(v):
    if isinstance(v, (float, np.floating)):
        return round(float(v), 10) if math.isfinite(v) else None
    return v


def data_preview(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    offset = _num(req, "offset", 0, 0, max(ds.rows - 1, 0), int)
    limit = _num(req, "limit", 100, 1, 500, int)
    names = list(ds.columns)
    rows = [[_cell(ds.columns[c][i]) for c in names] for i in range(offset, min(offset + limit, ds.rows))]
    return {"dataset": ds.info(), "summary": ds.summary(), "offset": offset, "rows": rows}


def data_export(req: Dict[str, Any]) -> Dict[str, Any]:
    """把数据集转成 CSV 文本（网页端加上 BOM 后下载，Excel 能正确显示中文）。缺失值写成空白。"""
    import csv
    import io
    ds = _dataset(req)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(list(ds.columns))
    cols = [ds.columns[c] for c in ds.columns]
    num = [ds.is_numeric(c) for c in ds.columns]
    def cell(v, numeric):
        if not numeric:
            return v
        v = float(v)
        if not np.isfinite(v):
            return ""
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    for i in range(ds.rows):
        w.writerow([cell(col[i], n) for col, n in zip(cols, num)])
    safe = "".join(ch for ch in ds.name if ch not in '\\/:*?"<>|')[:80] or "数据集"
    return {"filename": f"{safe}.csv", "csv": buf.getvalue()}


def data_delete(req: Dict[str, Any]) -> Dict[str, Any]:
    try:
        STORE.remove(req.get("dataset"))
    except DataError as e:
        raise InputError(str(e))
    return {"datasets": STORE.list()}


# ---------------------------------------------------------------------- 导入文件
import secrets  # noqa: E402
import threading  # noqa: E402
from collections import OrderedDict  # noqa: E402

from . import importer  # noqa: E402

_UPLOADS: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()  # 已上传、待确认的文件（只留最近 5 个）
_UP_LOCK = threading.Lock()


def data_upload(data: bytes, filename: str = "") -> Dict[str, Any]:
    """第一步：读取文件，返回工作表列表和前 20 行原始内容，供用户选工作表、确认列名行。"""
    try:
        parsed = importer.read_file(data, filename)
    except importer.ImportError_ as e:
        raise InputError(str(e))
    token = secrets.token_hex(8)
    with _UP_LOCK:
        _UPLOADS[token] = {"filename": filename, **parsed}
        while len(_UPLOADS) > 5:
            _UPLOADS.popitem(last=False)
    return {"token": token, "kind": parsed["kind"], "note": parsed["note"], "filename": filename,
            "sheets": [{"name": s["name"], "rows": len(s["rows"]), "preview": [r[:30] for r in s["rows"][:20]]}
                       for s in parsed["sheets"]]}


def data_import(req: Dict[str, Any]) -> Dict[str, Any]:
    """第二步：按选定的工作表、列名行和跳过行数生成数据集。"""
    with _UP_LOCK:
        up = _UPLOADS.get(str(req.get("token")))
    if up is None:
        raise InputError("上传的文件已过期，请重新选择文件")
    names = [s["name"] for s in up["sheets"]]
    sheet = req.get("sheet", names[0])
    if sheet not in names:
        raise InputError("没有这个工作表")
    rows = up["sheets"][names.index(sheet)]["rows"]
    try:
        cols = importer.to_columns(rows, header=bool(req.get("header", True)),
                                   skip=_num(req, "skip", 0, 0, max(len(rows) - 1, 0), int))
    except importer.ImportError_ as e:
        raise InputError(str(e))
    base_name = (up["filename"] or "导入数据").rsplit(".", 1)[0]
    name = str(req.get("name") or (base_name if len(names) == 1 else f"{base_name} · {sheet}"))
    meta = {"file": up["filename"], "sheet": sheet if up["kind"] == "xlsx" else None, "note": up["note"]}
    try:
        ds = STORE.add(name, cols["columns"], "imported", meta)
    except DataError as e:
        raise InputError(str(e))
    return {"dataset": ds.info(), "datasets": STORE.list()}


# ---------------------------------------------------------------------- 数据整理（生成新数据集，原数据不变）
def _cols_arg(req: Dict[str, Any], ds, key: str = "columns", numeric: bool = False, min_n: int = 1) -> List[str]:
    cols = req.get(key) or []
    if not isinstance(cols, list) or not min_n <= len(cols) <= 500:
        raise InputError(f"请至少选择 {min_n} 列")
    for c in cols:
        if c not in ds.columns:
            raise InputError(f"没有列「{c}」")
        if numeric and not ds.is_numeric(c):
            raise InputError(f"列「{c}」不是数值列")
    return cols


def data_transform(req: Dict[str, Any]) -> Dict[str, Any]:
    """op = select（只保留这些列）/ dropna（删去所选列有缺失的行）/ subgroup（按固定大小加子组列）
    / stack（多列合成一列：宽表转长表，行号作为子组）。"""
    ds = _dataset(req)
    op = req.get("op")
    cols: Dict[str, Any] = OrderedDict()
    note = None
    if op == "select":
        for c in _cols_arg(req, ds):
            cols[c] = ds.columns[c]
        desc = "选列"
    elif op == "dropna":
        use = _cols_arg(req, ds)
        keep = np.ones(ds.rows, dtype=bool)
        for c in use:
            col = ds.columns[c]
            keep &= np.isfinite(col) if ds.is_numeric(c) else np.array([v != "" for v in col])
        if not keep.any():
            raise InputError("删去缺失值后没有剩下的行")
        for c, col in ds.columns.items():
            cols[c] = col[keep] if isinstance(col, np.ndarray) else [v for v, k in zip(col, keep) if k]
        desc = f"删去 {int((~keep).sum())} 行缺失"
    elif op == "subgroup":
        n = _num(req, "size", 5, 1, 10000, int)
        cols.update(ds.columns)
        name = str(req.get("name") or "子组")
        cols[name] = (np.arange(ds.rows) // n + 1).astype(float)
        desc = f"每 {n} 行一组"
        note = f"每 {n} 行一个子组" + (f"，最后一组只有 {ds.rows % n} 行" if ds.rows % n else "")
    elif op == "stack":
        use = _cols_arg(req, ds, numeric=True, min_n=2)
        vals = np.column_stack([ds.columns[c] for c in use])
        cols["子组"] = np.repeat(np.arange(1, ds.rows + 1, dtype=float), len(use))
        cols["来源列"] = [c for _ in range(ds.rows) for c in use]
        cols[str(req.get("name") or "值")] = vals.ravel()
        desc = f"{len(use)} 列合成一列"
    else:
        raise InputError("不支持的整理操作")
    try:
        new = STORE.add(str(req.get("new_name") or f"{ds.name}（{desc}）"), cols, ds.source,
                        {**{k: v for k, v in ds.meta.items() if not isinstance(v, dict)}, "from": ds.name, "op": desc})
    except DataError as e:
        raise InputError(str(e))
    return {"dataset": new.info(), "datasets": STORE.list(), "note": note or desc}
