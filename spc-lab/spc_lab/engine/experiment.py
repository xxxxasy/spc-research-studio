"""实验编排：读取 spc-lab-experiment/1 配置 → 校准 → 独立验证 → 失控评价 → 结果与逐次记录。"""
from __future__ import annotations

import hashlib
import json
import platform
import sys
import time
from typing import Any, Dict, List, Optional

import numpy as np

from .. import __version__
from .charts import ChartSpec
from .metrics import summarize, to_spc_runs_rows
from .process import FAULT_EXTRA_FIELDS, IC, FaultSpec, ProcessSpec
from .simulate import PURPOSE, calibrate_h, judge_ic, make_rng, simulate_run_lengths

SCHEMA = "spc-lab-experiment/1"
RESULT_SCHEMA = "spc-lab-result/1"


def protocol_hash(cfg: Dict[str, Any]) -> str:
    """规范化 JSON 的 SHA-256。键顺序不影响结果；任何参数改动都会改变哈希。"""
    canon = json.dumps(cfg, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def environment() -> Dict[str, str]:
    return {"engine": f"spc-lab {__version__}", "python": sys.version.split()[0],
            "numpy": np.__version__, "platform": platform.platform()}


def _defaults(cfg: Dict[str, Any]) -> Dict[str, Any]:
    if cfg.get("schema") != SCHEMA:
        raise ValueError(f"实验配置 schema 应为 {SCHEMA}")
    cal = dict(cfg.get("calibration", {}))
    cal.setdefault("mode", "calibrated")
    if cal["mode"] not in ("calibrated", "fixed"):
        raise ValueError("calibration.mode 须为 calibrated 或 fixed")
    if cal["mode"] == "calibrated" and not cal.get("target_arl0"):
        raise ValueError("校准模式需要 target_arl0")
    target = float(cal.get("target_arl0") or 0)
    cal.setdefault("n_cal", 10000)
    cal.setdefault("n_val", 10000)
    cal.setdefault("tolerance", 0.05)      # 相对容差：与界面的统一判据 max(5% × 目标, 3·SE) 一致
    cal.setdefault("precision", 0.01)
    cal.setdefault("horizon", int(max(20 * target, 2000)) if target else 20000)
    out = dict(cfg)
    out["calibration"] = cal
    out.setdefault("n_oc", 10000)
    out.setdefault("horizon_oc", cal["horizon"])
    if "seed" not in cfg:
        raise ValueError("必须显式提供 seed，保证可复现")
    return out


def expand_faults(cfg: Dict[str, Any]) -> List[FaultSpec]:
    faults: List[FaultSpec] = []
    for f in cfg.get("faults", []):
        for d in f.get("deltas", [f.get("delta", 0.0)]):
            extra = {k: f[k] for k in FAULT_EXTRA_FIELDS if f.get(k) is not None}  # 扩展故障参数（可选）
            faults.append(FaultSpec(type=f["type"], delta=float(d), tau=int(f.get("tau", 1)),
                                    drift_period=float(f.get("drift_period", 50.0)), **extra))
    return faults


def run_experiment(cfg_in: Dict[str, Any], export_runs: bool = False,
                   progress=lambda msg: None, skip_failed: bool = False) -> Dict[str, Any]:
    """skip_failed=True：某个控制图校准或模拟失败（如目标 ARL₀ 不可达）时不终止整批，
    把它记入结果的 failed 列表（name、error、info），其余控制图照常给出；全部失败时仍抛出第一个错误。"""
    cfg = _defaults(cfg_in)
    phash = protocol_hash(cfg)
    process = ProcessSpec.from_dict(cfg.get("process", {}))
    charts = [ChartSpec.from_dict(c) for c in cfg["charts"]]
    faults = expand_faults(cfg)
    cal = cfg["calibration"]
    seed = int(cfg["seed"])
    target = float(cal.get("target_arl0") or 0)
    rows: List[Dict[str, Any]] = []
    results = []
    t_start = time.time()

    failed: List[Dict[str, Any]] = []
    first_err: Optional[BaseException] = None
    for ci, chart in enumerate(charts):
        name = chart.label()
        try:
            results.append(_one_chart(cfg, process, chart, ci, faults, cal, seed, target, export_runs, rows, progress))
        except (RuntimeError, ValueError, FloatingPointError, np.linalg.LinAlgError) as e:
            if not skip_failed:
                raise
            first_err = first_err or e
            failed.append({"name": name, "error": str(e), "info": getattr(e, "info", None)})
    if failed and not results:
        raise first_err

    out: Dict[str, Any] = {
        "schema": RESULT_SCHEMA, "protocol_hash": phash, "config": cfg, "environment": environment(),
        "process": process.to_dict(), "results": results,
        "seconds": round(time.time() - t_start, 2),
        "warnings": _warnings(cfg, results),
    }
    if failed:
        out["failed"] = failed
        out["warnings"] += [f"{f['name']}: 未完成 —— {f['error']}" for f in failed]
    if export_runs:
        out["runs"] = rows
    return out


def _one_chart(cfg, process, chart, ci, faults, cal, seed, target, export_runs, rows, progress) -> Dict[str, Any]:
        name = chart.label()
        t0 = time.time()
        if cal["mode"] == "calibrated":
            progress(f"校准 {name}")
            calib = calibrate_h(process, chart, target, int(cal["n_cal"]), int(cal["horizon"]), seed, ci)
            h = calib["h"]
        else:
            if chart.h is None:
                raise ValueError(f"固定模式下 {name} 必须给出 h")
            h, calib = float(chart.h), {"h": float(chart.h), "note": "固定控制限，未校准"}

        progress(f"独立验证 {name} 的在控性能")
        ic = simulate_run_lengths(process, chart, h, int(cal["n_val"]), int(cal["horizon"]),
                                  make_rng(seed, ci, PURPOSE["validation"]))
        ic_sum = summarize(ic)
        status = (judge_ic(ic_sum["restricted_mean"], ic_sum["mcse"], target, cal["tolerance"],
                           cal["precision"], calib.get("calibration_mcse"))
                  if cal["mode"] == "calibrated" else "uncalibrated")
        if export_runs:
            rows += to_spc_runs_rows(ic, name, f"{process.label()}|IC", "IC")

        oc_list = []
        for fi, fault in enumerate(faults):
            progress(f"失控评价 {name} · {fault.label()}")
            # 失控评价对所有方法使用同一随机流（成对设计），方法间差异不含路径抽样噪声
            oc = simulate_run_lengths(process, chart, h, int(cfg["n_oc"]), int(cfg["horizon_oc"]),
                                      make_rng(seed, PURPOSE["oc"], fi), fault, paired=True)
            s = summarize(oc)
            s.update({"fault": fault.to_dict(), "scenario": f"{process.label()}|{fault.label()}"})
            oc_list.append(s)
            if export_runs:
                rows += to_spc_runs_rows(oc, name, s["scenario"], "OC")

        return {"chart": chart.to_dict(), "name": name, "h": h, "calibration": calib,
                "ic_validation": {**ic_sum, "status": status}, "oc": oc_list,
                "seconds": round(time.time() - t0, 2)}


def _warnings(cfg: Dict[str, Any], results: List[Dict[str, Any]]) -> List[str]:
    w = []
    for r in results:
        st = r["ic_validation"]["status"]
        if st == "off_target":
            w.append(f"{r['name']}: 独立验证 ARL0 显著偏离目标（超出通过带 max(相对容差 × 目标, 3 倍合成标准误)），"
                     "请增大 n_cal 与 n_val 重跑；若仍偏离，检查控制图实现或校准设置")
        elif st == "imprecise":
            w.append(f"{r['name']}: ARL₀ 的相对 MCSE 超过精度要求，需增大 n_val")
        elif st == "uncalibrated":
            w.append(f"{r['name']}: 固定控制限，目标 ARL0 不是实测值")
        if r["ic_validation"]["censored"] > 0:
            w.append(f"{r['name']}: 在控记录存在截断，报告的是受限均值")
        for o in r["oc"]:
            if o["censored"] > 0:
                w.append(f"{r['name']} · {o['scenario']}: 失控记录存在截断（{o['censored']:.2%}）")
    return w


def to_runs_import(result: Dict[str, Any], plan_id: str, plan_version: int,
                   code_version: Optional[str] = None) -> Dict[str, Any]:
    """生成 spc-runs/1 逐次运行记录文件，可在控制台“研究笔记本 → 研究方案 → 导入逐次运行记录”里审计。"""
    if "runs" not in result:
        raise ValueError("结果中没有逐次记录，请以 export_runs=True 运行")
    if len(result["runs"]) > 50000:
        raise ValueError("研究笔记本单次最多导入 50000 条记录，请减少重复次数或拆分场景")
    env = result["environment"]
    return {
        "schema": "spc-runs/1", "planId": plan_id, "planVersion": plan_version,
        "codeVersion": code_version or f"{env['engine']} protocol {result['protocol_hash'][:12]}",
        "environment": f"Python {env['python']}, numpy {env['numpy']}, {env['platform']}",
        "runs": result["runs"],
    }


# 旧名（原工作台时期的叫法），保留以免外部脚本失效
to_workbench_import = to_runs_import
