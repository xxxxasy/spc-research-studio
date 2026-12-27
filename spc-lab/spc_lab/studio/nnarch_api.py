"""“神经网络结构”页的接口。

  POST /api/nn/templates {lang}                         → 五个常用结构模板（MLP 自编码器、残差自编码器、1D-CNN、LSTM 预测、CNN-LSTM）
  POST /api/nn/validate  {arch, p, n_train, lang, theme} → 每层的形状、参数个数、一句话说明、规则建议和排好的结构图坐标
  POST /api/nn/train     {arch, source, ...}            → 训练（损失曲线）、按目标 ARL₀ 校准控制限、监控图和检出结果、解读
  POST /api/nn/export    {arch, p, format, ...}         → draw.io / PPTX / 排版 JSON / PyTorch 代码 / numpy 代码

训练数据两种：
  simulate：从“单条路径与 ARL”页同一套过程设置（iid / AR(1)、噪声分布、维数）抽第一阶段，控制限用引擎的蒙特卡洛二分校准
            （与“单条路径与 ARL”页完全相同，即 nn_custom 控制图）；再在一条带故障的路径上演示，并估计失控 ARL。
  dataset： 用数据页的数据集：第一阶段前 70% 训练，后 30% 留作校准；控制限用留出部分的平稳自助法
            （stationary bootstrap，Politis & Romano 1994，平均块长取 max(2×输入长度, n^(1/3))）生成在控序列，
            用运行最大值记录二分到目标 ARL₀，再用另一批自助序列独立验证。块内保留了短程相关，但块的接缝处
            会打断窗口内的依赖，控制限略偏保守；第一阶段较短时请如实报告这一点。
"""
from __future__ import annotations

import base64
import dataclasses
import math
from typing import Any, Dict, List, Optional

import numpy as np

from ..engine import jobctl
from ..engine.calibrate import calibrate, default_target
from ..engine.charts import ChartSpec
from ..engine.metrics import summarize
from ..engine.path import simulate_path
from ..engine.process import FaultSpec
from ..engine.simulate import PURPOSE, Records, make_rng, simulate_run_lengths
from . import nnarch, nnarch_export
from .api import InputError, _dataset, _num, parse_fault, parse_process, obj_field

# n_cal：校准控制限用的在控运行次数（独立验证再用同样多或两倍）。以前快速档实际只用 200 次、标准档 666 次，
# 控制限自身的误差约 7% 和 4%（目标 370，换种子常得 340–410）；现在约 5%（粗估）和 1.8%。
BUDGET = {"fast": {"n_cal": 400, "n_val": 800, "n_oc": 300, "seconds": 25.0, "epochs": 200},
          "std": {"n_cal": 3000, "n_val": 6000, "n_oc": 1000, "seconds": 90.0, "epochs": 1000}}
MAX_ROWS = 20000
BOOT_PURPOSE = {"cal": 41, "val": 42}


def _lang(req):
    return "en" if req.get("lang") == "en" else "zh"


def _style(req: Dict[str, Any]) -> str:
    """结构图画法：blocks3d（立体块，默认）/ nodes（神经元）/ flat（扁平块）。"""
    st = req.get("style")
    return st if st in nnarch_export.STYLES else "blocks3d"


def _arch(req: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return nnarch.normalize(req.get("arch"))
    except nnarch.NNArchError as e:
        raise InputError(str(e))


def _info(arch, p: int, lang: str) -> Dict[str, Any]:
    try:
        return nnarch.infer(arch, p, lang)
    except nnarch.NNArchError as e:
        raise InputError(str(e))


def _r(v, nd=5):
    if v is None:
        return None
    v = float(v)
    return float(f"{v:.{nd}g}") if math.isfinite(v) else None


# ====================================================================== 模板与检查
def templates_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return {"templates": nnarch.templates_list(_lang(req)), "layer_types": list(nnarch.LAYER_TYPES),
            "activations": list(nnarch.ACTS), "limits": nnarch.LIMITS}


def validate_api(req: Dict[str, Any]) -> Dict[str, Any]:
    lang = _lang(req)
    arch = _arch(req)
    p = _num(req, "p", 1, 1, nnarch.LIMITS["p"], int)
    n_train = _num(req, "n_train", 600, 20, 100000, int)
    info = _info(arch, p, lang)
    epochs = _num(req, "epochs", 60, 1, 5000, int)
    batch = _num(req, "batch", 64, 2, 4096, int)
    n_win = max(1, n_train - arch["window"] + (1 if arch["task"] == "autoencoder" else 0))
    est = nnarch.estimate_seconds(info, n_win, epochs, batch) if not info["errors"] else None
    lay = nnarch_export.layout(info, lang, req.get("theme"), style=_style(req))
    return {"ok": not info["errors"], "arch": info["arch"], "canonical": nnarch.canonical(info["arch"]),
            "layers": [{k: v for k, v in r.items() if k != "spec"} for r in info["layers"]], "head": info["head"],
            "input_shape": info["input_shape"], "output_shape": info["output_shape"], "input_explain": info["input_explain"],
            "total_params": info["total_params"], "macs": info["macs"], "errors": info["errors"], "warnings": info["warnings"],
            "tips": nnarch.suggestions(info, n_train, lang), "est_seconds": _r(est, 3), "n_windows": n_win, "layout": lay}


# ====================================================================== 训练设置
def _train_params(req: Dict[str, Any], arch: Dict[str, Any], budget: Dict[str, Any]) -> Dict[str, Any]:
    t = req.get("train") if isinstance(req.get("train"), dict) else {}
    return {"arch": nnarch.canonical(arch),
            # label 用界面上的名字，报错写成“训练样本 N 须在 50–5000 之间”而不是内部字段名
            "epochs": _num(t, "epochs", 60, 1, budget["epochs"], int, label="最多训练轮数"),
            "lr": _num(t, "lr", 0.003, 1e-6, 1.0, label="学习率"),
            "batch": _num(t, "batch", 64, 4, 1024, int, label="小批量大小"),
            "patience": _num(t, "patience", 10, 1, 500, int, label="早停耐心"),
            "weight_decay": _num(t, "weight_decay", 1e-4, 0.0, 1.0, label="权重衰减"),
            "n_train": _num(t, "n_train", 600, 50, 5000, int, label="训练样本 N"),
            "smooth": _num(t, "smooth", 1.0, 0.01, 1.0, label="EWMA 平滑 λ"),
            "seed": _num(t, "seed", 1, 0, 10**6, int, label="随机种子")}


def _check_time(info, params, n_win, budget):
    if info["errors"]:
        raise InputError("网络结构有问题：" + "；".join(info["errors"]))
    est = nnarch.estimate_seconds(info, n_win, params["epochs"], params["batch"])
    if est > budget["seconds"]:
        raise InputError(f"预计训练要 {est:.0f} 秒，超过这一档的上限 {budget['seconds']:.0f} 秒："
                         "请减少训练轮数、训练样本、网络宽度或时间窗口，或改用“标准”档。")
    return est


def _stat_path(lib, X: np.ndarray) -> np.ndarray:
    """整条序列上的统计量（一次算完所有窗口；与逐点 step 的结果相同，含 EWMA 平滑）。"""
    s = lib.score_std(lib.buffers(X))
    if lib.smooth >= 1.0:
        return s
    z, out = lib.z0, np.empty_like(s)
    for t, v in enumerate(s):
        z = lib.smooth * v + (1 - lib.smooth) * z
        out[t] = z
    return out


def _train_summary(lib) -> Dict[str, Any]:
    ti = lib.train_info
    return {"loss": [_r(v) for v in ti["loss"]], "val_loss": [_r(v) for v in ti["val_loss"]], "epochs_run": ti["epochs_run"],
            "best_epoch": ti["best_epoch"], "n_windows": ti["n_windows"], "n_train": ti["n_train"], "n_val": ti["n_val"],
            "stopped": ti["stopped"], "seconds": ti["seconds"], "n_params": lib.nnmon.net.n_params(),
            "train_stat_mean": _r(float(np.mean(lib.train_scores)))}


def _contrib(lib, X: np.ndarray, t: Optional[int], names: List[str]) -> Optional[List[Dict[str, Any]]]:
    """第 t 个点（1 起算）的统计量按变量拆开的份额（多变量时）。"""
    if t is None or lib.p < 2:
        return None
    B = lib.buffers(X[:t])[-1:]
    c = lib.nnmon.contributions(B)[0]
    tot = float(c.sum()) or 1.0
    return sorted(({"var": names[j], "share": _r(c[j] / tot, 4)} for j in range(lib.p)), key=lambda d: -(d["share"] or 0))


# ====================================================================== 自助法校准（数据集）
def boot_records(lib, Xh: np.ndarray, n: int, horizon: int, rng: np.random.Generator, h_stop: float, block: float) -> Records:
    """平稳自助法（Politis & Romano 1994）：每一步以 1/block 的概率跳到随机位置，否则顺延（循环）。
    对 n 条自助序列逐点运行控制图，记录运行最大值创新高的时刻（与引擎的 simulate_records 相同的记录法）。"""
    m = Xh.shape[0]
    idx = rng.integers(m, size=n)
    st = lib.start(n)
    alive = np.arange(n)
    runmax = np.full(n, -np.inf)
    reps, times, vals = [], [], []
    for t in range(1, horizon + 1):
        if not t & 63:
            jobctl.check()
            jobctl.report(0.95 * (1.0 - alive.size / n))      # 按已经停下的序列比例报进度
        if t > 1:
            jump = rng.random(alive.size) < 1.0 / block
            idx = np.where(jump, rng.integers(m, size=alive.size), (idx + 1) % m)
        s = lib.step(st, Xh[idx], t)
        better = s > runmax
        if better.any():
            reps.append(alive[better])
            times.append(np.full(int(better.sum()), t, dtype=np.int64))
            vals.append(s[better])
            runmax[better] = s[better]
        done = runmax > h_stop
        if done.any():
            keep = ~done
            alive, runmax, idx = alive[keep], runmax[keep], idx[keep]
            st = lib.select(st, keep)
            if alive.size == 0:
                break
    cat = (lambda xs, dt: np.concatenate(xs) if xs else np.zeros(0, dtype=dt))
    return Records(cat(reps, np.int64), cat(times, np.int64), cat(vals, float), n, horizon, h_stop)


def boot_calibrate(lib, Xh: np.ndarray, target: float, n: int, seed: int, n_val: Optional[int] = None) -> Dict[str, Any]:
    horizon = int(min(max(20 * target, 2000), 40000))
    block = max(2.0 * lib.buf_len, Xh.shape[0] ** (1 / 3))
    h_hi = max(float(lib.h_hi), 1e-6)
    for _ in range(14):
        with jobctl.scope(0.2, 0.6):
            rec = boot_records(lib, Xh, n, horizon, make_rng(seed, BOOT_PURPOSE["cal"]), h_hi, block)
        if rec.arl(h_hi) >= target:
            break
        h_hi *= 1.4
    else:
        raise RuntimeError("自助法校准：控制限放大到很大时在控 ARL 仍达不到目标，请检查数据或降低目标 ARL₀")
    lo, hi = 0.0, h_hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if rec.arl(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-9 * max(1.0, hi):
            break
    h = hi
    cal = summarize(rec.run_lengths(h))
    with jobctl.scope(0.6, 1.0):
        val_rec = boot_records(lib, Xh, n_val or n, horizon, make_rng(seed, BOOT_PURPOSE["val"]), h * 1.000001, block)
    val = summarize(val_rec.run_lengths(h))
    return {"method": "stationary_bootstrap", "h": h, "arl0": val["restricted_mean"], "arl0_se": val["mcse"],
            "censored": val["censored"], "calibration_arl0": cal["restricted_mean"], "n_runs": n, "n_val": n_val or n, "horizon": horizon,
            "block": round(block, 2), "target": target}


# ====================================================================== 训练接口
def train_api(req: Dict[str, Any]) -> Dict[str, Any]:
    lang = _lang(req)
    en = lang == "en"
    arch = _arch(req)
    budget = BUDGET.get(req.get("budget"), BUDGET["fast"])
    source = req.get("source", "simulate")
    if source not in ("simulate", "dataset"):
        raise InputError("训练数据须为 simulate（模拟）或 dataset（数据集）")
    params = _train_params(req, arch, budget)
    seed = params["seed"]
    if source == "simulate":
        out = _train_simulated(req, arch, params, budget, lang)
    else:
        out = _train_dataset(req, arch, params, budget, lang)
    out["chart_spec"] = {"type": "library", "method": "nn_custom", "params": params}
    out["train_params"] = params
    out["interpretation"] = _interpret(out, en)
    if arch["task"] == "predictor":   # 预测恢复：残差图对持续偏移的已知弱点（Wardell, Moskowitz & Plante 1994）
        out["interpretation"]["cautions"].append(
            "A one-step predictor gradually adapts to a sustained shift (forecast recovery, as for residual charts of "
            "autocorrelated data), so alarms concentrate in the first points after the shift; for sustained shifts consider "
            "EWMA smoothing (λ < 1) or an autoencoder." if en else
            "一步预测网络会逐渐“跟上”持续的偏移（预测恢复，和自相关数据的残差图一样），报警主要集中在偏移刚开始的几个点；"
            "针对持续偏移可把 EWMA 平滑 λ 设得小于 1，或改用自编码器。")
    if budget is BUDGET["fast"]:
        out["calibration"]["rough"] = True
        out["interpretation"]["cautions"].insert(0, (
            f"Quick estimate: the limit was calibrated on only {budget['n_cal']} runs, so its in-control ARL may be off by about 5–10%. "
            "Use Standard before comparing or reporting." if en else
            f"这是快速估计（粗估）：控制限只用 {budget['n_cal']} 次运行校准，实际在控 ARL 可能差 5%–10%；要比较或写进论文，请改用“标准”。"))
    out["seed"] = seed
    return out


def _train_simulated(req, arch, params, budget, lang):
    process = parse_process(req.get("process") or {})
    p = process.dim
    info = _info(arch, p, lang)
    n_win = params["n_train"] - arch["window"] + (1 if arch["task"] == "autoencoder" else 0)
    est = _check_time(info, params, n_win, budget)
    target = _num(req, "target_arl0", default_target(process), 10, 2000)
    try:
        spec = ChartSpec(type="library", method="nn_custom", params=dict(params))
        lib = spec.library_chart().train_on_process(process)
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    tol = max(1.0, 0.05 * target)
    jobctl.report(0.15, "网络训练好了，正在校准控制限")
    with jobctl.scope(0.15, 0.9):
        cal = calibrate(process, spec, target, tolerance=tol, method="mc_bisect", seed=params["seed"],
                        n_runs=budget["n_cal"], max_runs=3 * budget["n_cal"])
    h = float(cal["h"])
    fdict = dict(obj_field(req, "fault", "故障设置") or {"type": "mean_shift", "delta": 2.0, "tau": 101})
    fault = parse_fault(fdict, process=process)
    length = _num(req, "length", 300, 50, 5000, int)
    x = simulate_path(process, length, params["seed"] + 1000, fault)
    X = x[:, None] if x.ndim == 1 else x
    stat = _stat_path(lib, X)
    alarms = [int(i) + 1 for i in np.flatnonzero(stat > h)]
    tau = fault.tau if fault.type != "none" else None
    after = [a for a in alarms if tau is None or a >= tau]
    first = after[0] if after else None
    oc = None
    if fault.type != "none":
        f1 = dataclasses.replace(fault, tau=1)
        rl = simulate_run_lengths(process, spec, h, budget["n_oc"], int(max(20 * target, 2000)),
                                  make_rng(params["seed"], 0, PURPOSE["oc"]), f1)
        s = summarize(rl)
        oc = {"arl1": _r(s["restricted_mean"]), "se": _r(s["mcse"]), "n": s["n"], "censored": _r(s["censored"], 3),
              "fault": fdict}
    names = [f"x{j + 1}" for j in range(p)]
    return {"source": "simulate", "p": p, "process": process.to_dict(), "est_seconds": _r(est, 3), "train": _train_summary(lib),
            "calibration": {"method": "mc_bisect", "h": _r(h, 6), "target": target, "arl0": _r(cal["arl0"]),
                            "arl0_se": _r(cal["arl0_se"]), "n_runs": cal["n_runs"], "passed": bool(cal.get("passed")),
                            "note": cal.get("note")},
            "path": {"stat": [_r(v) for v in stat], "h": _r(h, 6), "tau": tau, "alarms": alarms[:500], "first_alarm": first,
                     "delay": (first - tau + 1) if (first and tau) else None, "false_alarms_before_tau":
                         len([a for a in alarms if tau is not None and a < tau]), "length": length,
                     "contributions": _contrib(lib, X, first, names)},
            "oc": oc}


def _train_dataset(req, arch, params, budget, lang):
    ds = _dataset(req)
    cols = req.get("columns") or []
    if isinstance(cols, str):
        cols = [cols]
    if not cols or len(cols) > nnarch.LIMITS["p"]:
        raise InputError(f"请选择 1–{nnarch.LIMITS['p']} 个数值列")
    for c in cols:
        if c not in ds.columns or not ds.is_numeric(c):
            raise InputError(f"“{c}”不是数值列")
    X = np.column_stack([np.asarray(ds.numeric(c), dtype=float) for c in cols])
    X = X[~np.isnan(X).any(axis=1)]
    n, p = X.shape
    if n > MAX_ROWS:
        raise InputError(f"数据最多 {MAX_ROWS} 行")
    frac = _num(req, "train_frac", 0.7, 0.3, 0.9)
    phase1 = _num(req, "phase1", n // 2, None, None, int)
    # 第一阶段填满全部数据时没有数据可监控：以前照样算完，“首次报警”永远是空的，看不出原因
    w0 = arch["window"] + (0 if arch["task"] == "autoencoder" else 1)
    keep, need = max(10, w0), max(30, 3 * w0)
    split = lambda k: (int(round(frac * k)), k - int(round(frac * k)))   # 第一阶段 k 行：训练、校准各多少行
    lo = max(20, math.floor(need / min(frac, 1 - frac)))
    while min(split(lo)) < need:
        lo += 1
    hi = n - keep
    if hi < lo:
        raise InputError(f"数据只有 {n} 行，不够用：第一阶段至少要 {lo} 行（训练和校准各至少 {need} 行），"
                         f"还要至少留 {keep} 行给第二阶段监控，一共至少 {lo + keep} 行", field="phase1")
    if not lo <= phase1 <= hi:
        raise InputError(f"第一阶段行数须在 {lo}–{hi} 之间：数据共 {n} 行，至少要留 {keep} 行给第二阶段监控，"
                         f"第一阶段里训练和校准各至少要 {need} 行；现在填的是 {phase1}", field="phase1")
    m1, hold = split(phase1)
    info = _info(arch, p, lang)
    n_win = m1 - arch["window"] + (1 if arch["task"] == "autoencoder" else 0)
    est = _check_time(info, dict(params), n_win, budget)
    target = _num(req, "target_arl0", 370 if p == 1 else 200, 10, 2000)
    from ..charts import get_chart
    try:
        lib = get_chart("nn_custom", dict(params)).fit(X[:m1])
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    cal = boot_calibrate(lib, X[m1:phase1], target, budget["n_cal"], params["seed"], budget["n_val"])
    h = float(cal["h"])
    stat = _stat_path(lib, X)
    alarms = [int(i) + 1 for i in np.flatnonzero(stat > h)]
    ph2 = [a for a in alarms if a > phase1]
    hold_alarms = [a for a in alarms if m1 < a <= phase1]
    first = ph2[0] if ph2 else None
    return {"source": "dataset", "p": p, "columns": cols, "rows": n, "est_seconds": _r(est, 3), "train": _train_summary(lib),
            "calibration": {**{k: (_r(v, 6) if isinstance(v, float) else v) for k, v in cal.items()},
                            "train_rows": m1, "holdout_rows": hold,
                            "note": (f"第一阶段 {phase1} 行：前 {m1} 行训练网络，后 {hold} 行用平稳自助法（平均块长 {cal['block']}）生成 "
                                     f"{cal['n_runs']} 条在控序列校准控制限，另一批自助序列（{cal['n_val']} 条）独立验证。")},
            "path": {"stat": [_r(v) for v in stat], "h": _r(h, 6), "tau": phase1 + 1 if phase1 < n else None,
                     "phase1": phase1, "train_rows": m1, "alarms": alarms[:500], "first_alarm": first,
                     "delay": (first - phase1) if first else None, "holdout_alarm_rate": _r(len(hold_alarms) / max(hold, 1), 4),
                     "phase2_alarm_rate": _r(len(ph2) / max(n - phase1, 1), 4) if n > phase1 else None, "length": n,
                     "contributions": _contrib(lib, X, first, cols)},
            "oc": None}


def _interpret(out: Dict[str, Any], en: bool) -> Dict[str, Any]:
    tr, cal, path = out["train"], out["calibration"], out["path"]
    find, cautions = [], []
    vl = [v for v in tr["val_loss"] if v is not None]
    tl = [v for v in tr["loss"] if v is not None]
    stop = {"early_stopping": ("早停", "early stopping"), "max_epochs": ("到达最大轮数", "reached the maximum epochs"),
            "time_limit": ("到达时间上限", "hit the time limit")}[tr["stopped"]]
    if en:
        find.append(f"Trained {tr['n_params']:,} parameters on {tr['n_windows']:,} windows for {tr['epochs_run']} epochs "
                    f"({stop[1]}, best epoch {tr['best_epoch']}, {tr['seconds']:.1f} s).")
    else:
        find.append(f"网络有 {tr['n_params']:,} 个参数，在 {tr['n_windows']:,} 个窗口上训练了 {tr['epochs_run']} 轮"
                    f"（{stop[0]}，最好在第 {tr['best_epoch']} 轮，用时 {tr['seconds']:.1f} 秒）。")
    if vl and tl:
        gap = min(vl) / max(tl[-1], 1e-12)
        if gap > 1.3:
            cautions.append(f"Validation loss ({min(vl):.3f}) is well above training loss ({tl[-1]:.3f}): signs of overfitting; "
                            "shrink the network or add dropout / weight decay." if en else
                            f"验证损失（{min(vl):.3f}）明显高于训练损失（{tl[-1]:.3f}），有过拟合迹象：可缩小网络或加 Dropout / 权重衰减。")
        if min(vl) > 0.9:
            cautions.append("Validation loss is close to 1 (the variance of standardised data): the network captures little "
                            "in-control structure. That is expected for independent data (nothing to predict or compress); for "
                            "autocorrelated or cross-correlated data, try a wider window or more training." if en else
                            "验证损失接近 1（标准化数据的方差），网络几乎没学到在控结构。数据本来就独立时这是正常的（没有可预测、"
                            "可压缩的结构）；数据有自相关或变量间相关时，可加大时间窗口或多训练几轮。")
    h, tgt = cal.get("h"), cal.get("target")
    if cal.get("arl0") is not None:
        se = cal.get("arl0_se")
        find.append((f"Control limit h = {h:.4g} for target ARL₀ = {tgt:g}; independent check ARL₀ ≈ {cal['arl0']:.1f}"
                     + (f" ± {se:.1f} (SE)" if se else "") + ".") if en else
                    (f"按目标 ARL₀ = {tgt:g} 校准得控制限 h = {h:.4g}；独立验证 ARL₀ ≈ {cal['arl0']:.1f}" + (f"（SE {se:.1f}）" if se else "") + "。"))
    if out["source"] == "simulate":
        tau = path.get("tau")
        if tau:
            if path.get("first_alarm"):
                find.append((f"On the demo path the fault starts at t = {tau}; first alarm at t = {path['first_alarm']} "
                             f"(delay {path['delay']})." if en else
                             f"演示路径上故障从第 {tau} 个点开始，第 {path['first_alarm']} 个点首次报警（检测延迟 {path['delay']}）。"))
            else:
                find.append(f"No alarm after the fault at t = {tau} on the demo path." if en else f"演示路径上故障（第 {tau} 个点起）之后没有报警。")
        if out.get("oc") and out["oc"].get("arl1") is not None:
            o = out["oc"]
            find.append((f"Out-of-control ARL₁ ≈ {o['arl1']:.2f} (SE {o['se']:.2f}, {o['n']} runs, fault from the first point)." if en else
                         f"失控 ARL₁ ≈ {o['arl1']:.2f}（SE {o['se']:.2f}，{o['n']} 次运行，故障从第 1 个点开始）。"))
        cautions.append("ARLs are conditional on this Phase I training sample (fixed seed); retrain with other seeds to see the "
                        "training-sample variability (the Single path & ARL page can repeat training samples)." if en else
                        "ARL 是“给定这份第一阶段训练样本”的条件 ARL（训练种子固定）；换几个种子重训可看训练样本带来的变异"
                        "（“单条路径与 ARL”页可设置训练样本重复次数）。")
    else:
        rate = path.get("holdout_alarm_rate")
        find.append((f"Alarm rate on the held-out Phase I rows: {rate:.2%} (nominal about {1 / tgt:.2%})." if en else
                     f"第一阶段留出部分的报警率 {rate:.2%}（名义值约 {1 / tgt:.2%}）。") if rate is not None and tgt else "")
        if path.get("first_alarm"):
            find.append((f"First Phase II alarm at row {path['first_alarm']} ({path['delay']} rows after Phase I)." if en else
                         f"第二阶段第 {path['first_alarm']} 行首次报警（第一阶段结束后第 {path['delay']} 行）。"))
        elif path.get("tau"):
            find.append("No alarm in Phase II." if en else "第二阶段没有报警。")
        cautions.append("The limit comes from a stationary bootstrap of the held-out Phase I rows; with a short Phase I the "
                        "achieved in-control ARL is uncertain." if en else
                        "控制限来自第一阶段留出部分的平稳自助法；第一阶段较短时，实际在控 ARL 的不确定性较大。")
    if path.get("contributions"):
        top = path["contributions"][0]
        find.append((f"At the first alarm, {top['var']} contributes {top['share']:.0%} of the statistic." if en else
                     f"首次报警时，{top['var']} 贡献了统计量的 {top['share']:.0%}。"))
    return {"headline": find[0] if find else "", "findings": [f for f in find if f], "cautions": cautions}


# ====================================================================== 导出
def export_api(req: Dict[str, Any]) -> Dict[str, Any]:
    lang = _lang(req)
    arch = _arch(req)
    p = _num(req, "p", 1, 1, nnarch.LIMITS["p"], int)
    info = _info(arch, p, lang)
    fmt = req.get("format")
    title = req.get("title")
    title = str(title)[:120] if isinstance(title, str) else None
    stem = "nn_" + arch["task"]
    if fmt in ("drawio", "pptx", "layout"):
        lay = nnarch_export.layout(info, lang, req.get("theme"), title, style=_style(req))
        if fmt == "layout":
            return {"layout": lay}
        if fmt == "drawio":
            data, mime = nnarch_export.to_drawio(lay).encode("utf-8"), "application/vnd.jgraph.mxfile"
        else:
            data, mime = nnarch_export.to_pptx(lay), "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        return {"filename": f"{stem}.{fmt}", "mime": mime, "base64": base64.b64encode(data).decode("ascii"), "bytes": len(data)}
    if info["errors"]:
        raise InputError("网络结构有问题，先改好再导出代码：" + "；".join(info["errors"]))
    train = req.get("train") if isinstance(req.get("train"), dict) else {}
    if fmt == "pytorch":
        text = nnarch_export.pytorch_code(info, train)
        return {"filename": f"{stem}_pytorch.py", "mime": "text/x-python", "text": text}
    if fmt == "numpy":
        h = req.get("h")
        h = float(h) if isinstance(h, (int, float)) and h > 0 else None
        text = nnarch_export.numpy_code(info, train, h)
        return {"filename": f"{stem}_numpy.py", "mime": "text/x-python", "text": text}
    raise InputError("导出格式须为 drawio、pptx、layout、pytorch 或 numpy")


ROUTES = {
    "/api/nn/templates": templates_api,
    "/api/nn/validate": validate_api,
    "/api/nn/train": train_api,
    "/api/nn/export": export_api,
}
