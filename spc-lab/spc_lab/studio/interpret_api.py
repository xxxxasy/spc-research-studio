"""方法设计 → 可解释性 的接口。

    POST /api/interpret/check      {定义或 method_id, dim, corr}
        → 统计量能不能按变量分解（精确可加 / 二次型 / 近似可加 / 一般）、推荐的分解方法和诚实的说明
    POST /api/interpret/decompose  {定义或 method_id, dim, corr, data, method, order?, h?, arl0, n_perm?}
        → 一条路径上每个时刻每个变量的贡献、报警点上的贡献
    POST /api/interpret/model      {model: sparse_ae | attn_pred, params, dim, corr, data, arl0}
        → 训练“设计上就可解释”的网络，返回权重（组范数 / 注意力矩阵）、贡献随时间的变化和报警点的解释

data = {source: "sim", length, tau, shift_vars: [变量下标], delta, seed}
     或 {source: "dataset", dataset, columns, phase1}（第一阶段的均值、协方差作为在控参数）
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np

from ..charts import get_chart
from ..charts.ml_calib import calibrate_scores
from ..engine import interpretability as I
from .api import LIMITS as API_LIMITS, InputError, _dataset, _num

MAX_LEN = 1500
MAX_ROWS = 5000
MODELS = ("sparse_ae", "attn_pred")


def _r(v, nd=5):
    v = float(v)
    return round(v, nd) if math.isfinite(v) else None


def _rl(a, nd=5):
    return [_r(v, nd) for v in np.asarray(a, dtype=float).ravel()]


def _rm(A, nd=5):
    return [_rl(row, nd) for row in np.asarray(A, dtype=float)]


# ---------------------------------------------------------------- 定义
def _defn(req: Dict[str, Any]) -> Dict[str, Any]:
    from . import method_api
    if req.get("method_id"):
        m = method_api._get(req["method_id"])
        return {**m, "params": m.get("params") or []}
    return method_api._definition(req)


def _given(req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    g = req.get("param_values")
    if g is None:
        return None
    if not isinstance(g, dict) or len(g) > 20:
        raise InputError("参数值的格式不对：须为“参数名 → 数值”的对照（最多 20 个参数）")
    return g


# ---------------------------------------------------------------- 数据
def _data(req: Dict[str, Any], p_default: int, need_phase1: int = 0) -> Dict[str, Any]:
    d = req.get("data") or {"source": "sim"}
    if not isinstance(d, dict):
        raise InputError("数据设置的格式不对：请重新选择数据来源（模拟或数据集）")
    if d.get("source", "sim") == "dataset":
        ds = _dataset(d)
        cols = d.get("columns")
        if not isinstance(cols, list) or not 2 <= len(cols) <= I.MAX_P or len(set(cols)) != len(cols):
            raise InputError(f"请选择 2–{I.MAX_P} 个不重复的变量列")
        for c in cols:
            if not isinstance(c, str) or c not in ds.columns or not ds.is_numeric(c):
                raise InputError(f"列「{c}」不存在或不是数值列")
        X = np.column_stack([ds.numeric(c) for c in cols]).astype(float)
        ok = np.all(np.isfinite(X), axis=1)
        n_total, n_dropped = int(X.shape[0]), int((~ok).sum())       # 有缺失的行去掉，个数写进结果
        rows = np.nonzero(ok)[0] + 1
        X = X[ok]
        n, p = X.shape
        if n > MAX_ROWS:
            raise InputError(f"最多 {MAX_ROWS} 行")
        phase1 = _num(d, "phase1", max(40, n // 2), max(20, p + 5, need_phase1), n - 1, int)
        mu = X[:phase1].mean(axis=0)
        cov = np.cov(X[:phase1], rowvar=False)
        try:
            np.linalg.cholesky(cov)
        except np.linalg.LinAlgError:
            raise InputError("第一阶段数据的协方差矩阵不正定（有变量完全相关或没有波动），请换列或加大第一阶段")
        return {"X": X - mu, "raw": X, "mu": mu, "cov": cov, "names": [str(c) for c in cols], "p": p,
                "phase1": phase1, "t": [int(r) for r in rows], "source": "dataset",
                "monitor_from": phase1 + 1, "n_total": n_total, "dropped": n_dropped}
    p = _num(req, "dim", p_default, 2, I.MAX_P, int)
    corr = _num(req, "corr", 0.5, -0.9 / max(1, p - 1) + 1e-9, 0.95)
    T = _num(d, "length", 200, 20, MAX_LEN, int)
    tau = _num(d, "tau", T // 2 + 1, 1, T, int)
    delta = _num(d, "delta", 1.5, -10.0, 10.0)
    seed = _num(d, "seed", 1, 0, 2**31 - 1, int)
    sv = d.get("shift_vars", [0])
    if not isinstance(sv, list) or not all(isinstance(j, int) and 0 <= j < p for j in sv) or len(set(sv)) != len(sv):
        raise InputError(f"偏移变量须在第 1–{p} 个变量（x1–x{p}）里选，且不能重复")
    cov = I.cs_cov(p, corr)
    X = I.simulate(p, corr, T, tau, sv, delta, seed)[0]
    return {"X": X, "raw": X, "mu": np.zeros(p), "cov": cov, "names": [f"x{j + 1}" for j in range(p)], "p": p,
            "t": list(range(1, T + 1)), "source": "sim", "tau": tau, "shift_vars": sv, "delta": delta,
            "corr": corr, "seed": seed, "monitor_from": 1}


def _alarms(stat: np.ndarray, h: float, start: int, limit: int = 20) -> List[int]:
    idx = [i for i in range(max(0, start - 1), stat.size) if stat[i] > h]
    return idx[:limit]


def _at_alarm(C: np.ndarray, idx: List[int], t: List[int], names: List[str], extra=None) -> List[Dict[str, Any]]:
    out = []
    for i in idx:
        c = C[i]
        tot = float(np.sum(c))
        order = [int(j) for j in np.argsort(-c)]
        item = {"index": i, "t": t[i], "contrib": _rl(c), "total": _r(tot),
                "share": _rl(c / tot) if abs(tot) > 1e-12 else None,
                "top": [names[j] for j in order[:3] if c[j] > 0]}
        if extra is not None:
            item.update(extra(i))
        out.append(item)
    return out


# ---------------------------------------------------------------- 接口
def check_api(req: Dict[str, Any]) -> Dict[str, Any]:
    d = _defn(req)
    p = _num(req, "dim", max(2, int(d.get("dim") or 2)), 2, I.MAX_P, int)
    corr = _num(req, "corr", 0.5, -0.9 / max(1, p - 1) + 1e-9, 0.95)
    try:
        f = I.StatFn(d, p, I.cs_cov(p, corr), _given(req))
        res = I.check(f)
    except I.InterpretError as e:
        raise InputError(str(e))
    res["errors"] = {k: _r(v, 8) for k, v in res["errors"].items()}
    res["name"] = d.get("name")
    return res


def decompose_api(req: Dict[str, Any]) -> Dict[str, Any]:
    d = _defn(req)
    data = _data(req, max(2, int(d.get("dim") or 2)))
    p = data["p"]
    method = req.get("method") or "auto"
    try:
        f = I.StatFn(d, p, data["cov"], _given(req))
        chk = None
        if method == "auto":
            chk = I.check(f)
            method = chk["default_method"]
        T = data["X"].shape[0]
        if method == "shapley" and p > 8 and T > 600:
            raise InputError("变量较多时 Shapley 分解计算量大：请把序列缩短到 600 以内，或减少变量")
        n_perm = _num(req, "n_perm", 64, 8, 512, int)
        order = req.get("order")
        if order is not None and (not isinstance(order, list) or len(order) != p):
            raise InputError("变量顺序须列出全部变量")
        res = I.decompose(f, data["X"], method, order=order, n_perm=n_perm, seed=_num(req, "seed", 1, 0, 10**6, int))
        arl0 = _num(req, "arl0", 200.0, 2.0, 1e5)
        if req.get("h") not in (None, ""):
            h = _num(req, "h", 0.0, -1e12, 1e12)
            h_note = "用你填的控制限"
        else:
            h = I.approx_h(f, data["cov"], arl0)
            h_note = (f"近似控制限：在控时单点超过它的概率为 1/{arl0:g}。带记忆的统计量这不等于 ARL₀ = {arl0:g}，"
                      "正式结果请在“仿真实验”里校准后把 h 填进来")
    except I.InterpretError as e:
        raise InputError(str(e))
    stat = res["stat"]
    idx = _alarms(stat, h, data["monitor_from"])
    C = res["contrib"]
    out = {"names": data["names"], "t": data["t"], "stat": _rl(stat), "base": _rl(res["base"]),
           "contrib": _rm(C), "residual": _rl(res["residual"]), "method": method, "exact": bool(res["exact"]),
           "h": _r(h), "h_note": h_note, "alarms": [data["t"][i] for i in idx],
           "at_alarm": _at_alarm(C, idx[:8], data["t"], data["names"]),
           "max_residual": _r(float(np.max(np.abs(res["residual"])))),
           "data": {k: data[k] for k in ("source", "tau", "shift_vars", "delta", "phase1", "corr", "n_total", "dropped") if k in data},
           "label": next((m["label"] for m in I.recommended_methods(chk["class"], chk["memoryless"], p)
                          if m["key"] == method), None) if chk else None}
    if chk:
        out["check"] = {k: chk[k] for k in ("class", "memoryless", "verdict")}
    if "se" in res:
        out["se"] = _rm(res["se"])
        out["n_perm"] = res["n_perm"]
    if "order" in res:
        out["order"] = [data["names"][j] for j in res["order"]]
    return out


def model_api(req: Dict[str, Any]) -> Dict[str, Any]:
    model = req.get("model")
    if model not in MODELS:
        raise InputError("模型须为 sparse_ae（稀疏输入自编码器）或 attn_pred（变量注意力预测器）")
    params = req.get("params") or {}
    if not isinstance(params, dict) or len(params) > 20:
        raise InputError("模型参数格式不对")
    data = _data(req, 5, need_phase1=60)
    p, names = data["p"], data["names"]
    try:
        chart = get_chart(model, params)
    except (ValueError, TypeError) as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    holdout = _num(req, "holdout", 0.3, 0.1, 0.6)
    if data["source"] == "sim":
        rng_seed = data["seed"] + 7919
        n_train = int(chart.n_train)
        train = I.simulate(p, data["corr"], n_train, 1, [], 0.0, rng_seed)[0]
    else:
        train = data["raw"][:data["phase1"]]
    if data["source"] == "sim":   # 模拟时在控数据不花钱：整份用来训练，另抽 3000 个在控观测定控制限
        fit = train
        hold = I.simulate(p, data["corr"], 3000, 1, [], 0.0, rng_seed + 1)[0]
    else:
        n_fit = max(20, int(round(train.shape[0] * (1 - holdout))))
        fit, hold = train[:n_fit], train[n_fit:]
    try:
        chart.fit(fit)
        hs = chart.score_std((hold - chart.mu) / chart.sd) if hold.shape[0] >= 10 else chart.train_scores
        arl0 = _num(req, "arl0", 200.0, 2.0, 1e5)
        cal = calibrate_scores(hs, chart.smooth, chart.z0, arl0, n_paths=600, seed=int(chart.seed))
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    h = float(cal["h"])
    raw = data["raw"]
    C = chart.contributions(raw)
    stat = C.sum(axis=1)
    idx = _alarms(stat, h, data["monitor_from"])
    Ztr = (fit - chart.mu) / chart.sd
    w = chart.weights(names, Ztr) if model == "attn_pred" else chart.weights(names)
    extra = None
    if model == "attn_pred":
        A = chart.attention(raw)

        def extra(i):
            return {"attention": _rm(A[i], 4)}
    out = {"model": model, "title": chart.title, "names": names, "t": data["t"], "stat": _rl(stat),
           "contrib": _rm(C), "h": _r(h), "arl0": arl0, "alarms": [data["t"][i] for i in idx],
           "at_alarm": _at_alarm(C, idx[:8], data["t"], names, extra), "weights": _round_weights(w),
           "loss": _rl(chart.loss[:: max(1, len(chart.loss) // 200)]), "n_train": int(fit.shape[0]),
           "epochs": int(chart.params.get("epochs", len(chart.loss))), "epochs_run": int(len(chart.loss)),
           "n_holdout": int(hold.shape[0]), "data": {k: data[k] for k in ("source", "tau", "shift_vars", "delta",
                                                                            "phase1", "corr", "n_total", "dropped") if k in data},
           "h_note": (f"按目标 ARL₀ = {arl0:g}，用{'另外模拟的' if data['source'] == 'sim' else '第一阶段留出的'} {hold.shape[0]} 个在控观测的异常分校准（核密度上尾）"
                      if hold.shape[0] >= 10 else "留出样本太少，用训练集自己的异常分校准，偏乐观"),
           "notes": _model_notes(model)}
    return out


def _round_weights(w: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k, v in w.items():
        if isinstance(v, list) and v and isinstance(v[0], list):
            out[k] = _rm(v, 4)
        elif isinstance(v, list) and v and isinstance(v[0], float):
            out[k] = _rl(v, 4)
        else:
            out[k] = v
    return out


def _model_notes(model: str) -> List[str]:
    common = ("统计量是每个变量一项的和（标准化残差平方），所以报警时各变量的贡献精确、加起来正好等于统计量。"
              "一个变量偏移时，用它来预测或重构其他变量的那几项也会变大，读贡献图时要留意这种“拖累”。")
    if model == "sparse_ae":
        return [common, "输入权重范数为 0 的变量被组 Lasso 剪掉了，它的重构只靠其他变量；被剪掉的通常是和其他变量关系很弱的变量，"
                "这时网络对它基本就是“偏离在控均值多少”的单变量监控。"
                "范数大小说明编码器用哪些变量来概括过程，不说明变量本身是否重要，也不是因果。"]
    return [common, "注意力矩阵第 j 行是预测变量 j 时分给其他变量的权重（每行和为 1），会随观测变化；"
            "它说明预测依赖哪些变量，不是因果关系，也不是报警原因。相关很强的变量之间注意力可能互相替代。"]



# ---------------------------------------------------------------- 带诊断的统计量（本机插件）：报警诊断与冷启动故障库
_DIAG_H: Dict[tuple, float] = {}


def diagnosis_methods() -> List[Dict[str, Any]]:
    """控制图库里能给报警诊断的多元方法（类上有 diagnose_state；有 coldstart 时还能做冷启动故障库）。
    控制台自带的方法里没有这种图；它们来自本机插件，所以只在你自己的电脑上出现。"""
    from .local_plugins import load_once
    from ..charts import REGISTRY
    load_once()
    out = []
    for key, cls in REGISTRY.items():
        if callable(getattr(cls, "diagnose_state", None)) and getattr(cls, "family", "") == "multivariate":
            out.append({"key": key, "title": getattr(cls, "title", key), "origin": getattr(cls, "origin", "builtin"),
                        "coldstart": callable(getattr(cls, "coldstart", None))})
    return out


def _diag_h(method: str, p: int, params: Dict[str, Any], arl0: float) -> float:
    """参数已知（标准化后 N(0, I)）时把这张图校准到目标 ARL₀；同一设置只算一次（插件重新读取后重算）。"""
    from ..charts import REGISTRY
    from ..engine.charts import ChartSpec
    from ..engine.process import ProcessSpec
    from ..engine.simulate import calibrate_h
    key = (method, id(REGISTRY.get(method)), p, tuple(sorted(params.items())), float(arl0))
    if key not in _DIAG_H:
        spec = ChartSpec(type="library", method=method, params=dict(params))
        _DIAG_H[key] = float(calibrate_h(ProcessSpec(dim=p), spec, arl0, 800, int(max(10 * arl0, 2000)), 7, 0)["h"])
    return _DIAG_H[key]


def diagnosis_methods_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    """POST /api/interpret/diagnosis_methods"""
    from .local_plugins import plugins_dir
    return {"methods": diagnosis_methods(), "plugins_dir": str(plugins_dir())}


def diagnosis_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/interpret/diagnosis {method, data, params, arl0, h?, coldstart, m_confirm}
    用一张带诊断的统计量监控一条路径，报警时给出它自己的诊断；coldstart 时从空故障库开始学习。"""
    method = str(req.get("method") or "")
    avail = {m["key"]: m for m in diagnosis_methods()}
    if method not in avail:
        raise InputError("没有这个带诊断功能的统计量（它来自本机插件；请先把插件放进本机插件文件夹并重新读取）"
                         if avail else "这台电脑上还没有带诊断功能的统计量：把本机插件放进插件文件夹并重新读取后再用")
    params = req.get("params") or {}
    if not isinstance(params, dict) or len(params) > 20:
        raise InputError("参数格式不对")
    data = _data(req, 10, need_phase1=60)
    p = data["p"]
    try:
        chart = get_chart(method, params)
        chart.set_incontrol(np.zeros(p), data["cov"])
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    arl0 = _num(req, "arl0", 200.0, 10.0, 2000.0)
    if req.get("h") not in (None, ""):
        h = _num(req, "h", 10.0, 1e-6, 1e6)
        h_note = "控制限由你给定"
    else:
        h = _diag_h(method, p, chart.params, arl0)
        h_note = f"按目标 ARL₀ = {arl0:g} 在参数已知（标准化后 N(0, I)）的情形下模拟校准"
    start = data["monitor_from"] - 1
    X = data["X"][start:]
    t = data["t"][start:]
    coldstart = bool(req.get("coldstart"))
    if coldstart and not avail[method]["coldstart"]:
        raise InputError("这个统计量没有冷启动故障库功能")
    try:
        if coldstart:
            m_confirm = _num(req, "m_confirm", 30, 5, 500, int)
            r = chart.coldstart(X, h, m_confirm)
            events, stat, library = r["events"], r["stat"], r.get("library")
        else:
            r = chart.monitor(X, h, standardized=True)
            stat, events, library = r["stat"], r.get("diagnosis") or [], None
    except (ValueError, ArithmeticError) as e:
        raise InputError(f"计算出错：{e}")
    stat = np.asarray(stat, dtype=float)
    out_events = []
    for e in list(events)[:200]:
        e = dict(e)
        e["t"] = t[int(e["t"]) - 1]
        e.pop("inclusion", None)
        out_events.append(e)
    alarms = [t[i] for i in np.flatnonzero(np.nan_to_num(stat) > h)][:200]
    names = getattr(chart, "names", None) if data["source"] == "sim" else data["names"]
    return {"method": method, "title": avail[method]["title"], "names": names, "t": t,
            "stat": _rl(np.nan_to_num(stat)), "h": _r(h), "h_note": h_note, "alarms": alarms, "events": out_events,
            "library": library, "coldstart": coldstart,
            "data": {k: data[k] for k in ("source", "tau", "shift_vars", "delta", "phase1", "corr", "n_total", "dropped") if k in data},
            "notes": ["这个统计量来自本机插件：代码只在你的电脑上，控制台不会提交或上传它。",
                      "输入先减去第一阶段估计的均值；白化方式由统计量自己决定。"]}


ROUTES = {
    "/api/interpret/diagnosis": diagnosis_api,
    "/api/interpret/diagnosis_methods": diagnosis_methods_api,
    "/api/interpret/check": check_api,
    "/api/interpret/decompose": decompose_api,
    "/api/interpret/model": model_api,
}
BIG_BODY = {"/api/interpret/check": 256 * 1024, "/api/interpret/decompose": 256 * 1024}
