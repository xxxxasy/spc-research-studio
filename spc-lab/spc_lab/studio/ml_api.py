"""质量控制图页的"机器学习监控"：在真实数据上用控制图库里的机器学习控制图（kNN、KDE、孤立森林、SVDD/OCSVM、
自编码器、随机森林分类、核 PCA、深度自编码器）做第一阶段训练、定控制限、第二阶段监控，并给出简单的示意图数据。

    POST /api/ml/monitor   {dataset, columns[1–10], phase1, holdout, method, params, target_arl0, n_paths, seed}

流程（与 Sukchotrat, Kim & Tsung 2010 的做法一致）
  1. 第一阶段的前 (1 − holdout) 部分训练模型（标准化用训练部分的均值、标准差）；
  2. 第一阶段剩下的 holdout 部分（模型没见过）算异常分，用平滑自助法按目标 ARL₀ 定控制限 h
     （spc_lab/charts/ml_calib.py；λ = 1 时解核密度上尾方程，λ < 1 时蒙特卡洛）。holdout = 0 时改用训练集自己的
     异常分（kNN、KDE 是留一法，随机森林是袋外估计，其余方法是样本内分数，偏乐观，会提示）；
  3. 统计量从第 1 行开始连续计算，第一阶段之后超过 h 的点为报警。

示意图（explain）
  - 异常分地形：两个变量时直接用这两个变量；多于两个变量时用第一阶段训练数据的前两个主成分（其余主成分取 0），
    一个变量时画异常分曲线和训练数据直方图。等高线 "边界" 是单个观测本身就报警的异常分水平（不平滑时的控制限）。
  - 孤立森林 / 随机森林：第一棵树的前 3 层切分。
  - KDE 带宽、SVDD 与核 PCA 的核宽度、kNN 的 k：取 0.5 倍、1 倍、2 倍，画沿第一个坐标轴的相对异常分剖面。
  - 变量贡献：报警点上把某个变量换成在控均值后异常分下降多少（替换效应，不可加，可为负）；深度自编码器用按变量拆开的重构误差；
    统计量本身按变量可加的模型（sparse_ae、attn_pred）直接给出各变量的 rⱼ²/vⱼ，加起来等于异常分。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np

from ..charts import REGISTRY, get_chart
from ..charts.ml_calib import calibrate_scores, tail_h
from ..engine import jobctl
from .api import InputError, _dataset, _num

MAX_COLS = 10
MAX_ROWS = 20000
GRID = 45


def _r(v: float, nd: int = 6) -> Optional[float]:
    v = float(v)
    return float(f"{v:.{nd}g}") if math.isfinite(v) else None


def _rl(a, nd: int = 5) -> List[Optional[float]]:
    return [_r(v, nd) for v in np.asarray(a, float).ravel()]


def _raw_scores(chart, X: np.ndarray) -> np.ndarray:
    """不做时间平滑的逐点异常分（时间窗口模型按时间顺序带着窗口算）。"""
    old = chart.params["smooth"]
    chart.params["smooth"] = 1.0
    try:
        return chart.statistic(X)
    finally:
        chart.params["smooth"] = old


def _ml_methods() -> List[str]:
    return [k for k, c in REGISTRY.items() if c.family == "ml"]


def _rescore(chart, U: np.ndarray) -> np.ndarray:
    return chart.score_std(chart.encode(U))


# ------------------------------------------------------------------ 示意图
def _contour(chart, Ztr: np.ndarray, Zall: np.ndarray, names: List[str], h_raw: float, alarms: List[int]) -> Dict[str, Any]:
    p = Ztr.shape[1]
    rng = np.random.default_rng(0)
    pick = lambda n, k: np.sort(rng.choice(n, k, replace=False)) if n > k else np.arange(n)
    if p == 1:
        x = Ztr[:, 0]
        lo, hi = float(min(x.min(), Zall[:, 0].min())), float(max(x.max(), Zall[:, 0].max()))
        pad = 0.25 * (hi - lo) + 0.5
        g = np.linspace(lo - pad, hi + pad, 160)
        s = _rescore(chart, g[:, None])
        cnt, edges = np.histogram(x, bins=30)
        return {"kind": "curve", "x": _rl(chart.mu[0] + chart.sd[0] * g), "score": _rl(s),
                "hist": {"edges": _rl(chart.mu[0] + chart.sd[0] * edges), "counts": cnt.tolist()},
                "xlab": names[0], "boundary": _r(h_raw)}
    if p == 2:
        V = np.eye(2)
        labs = list(names)
        to_axes = lambda Z: Z * chart.sd + chart.mu
        share = None
    else:
        C = np.cov(Ztr, rowvar=False)
        w, vec = np.linalg.eigh(C)
        o = np.argsort(w)[::-1]
        w, vec = w[o], vec[:, o]
        vec = vec * np.where(vec[np.argmax(np.abs(vec), axis=0), np.arange(p)] < 0, -1, 1)   # 符号：最大载荷为正
        V = vec[:, :2]
        share = [float(v) for v in w[:2] / w.sum()]
        labs = [f"PC{i + 1}" for i in range(2)]
        to_axes = lambda Z: Z @ V
    T = to_axes(Ztr)
    A = to_axes(Zall)
    lo, hi = np.minimum(T.min(axis=0), A.min(axis=0)), np.maximum(T.max(axis=0), A.max(axis=0))
    pad = 0.12 * (hi - lo) + 1e-9
    gx = np.linspace(lo[0] - pad[0], hi[0] + pad[0], GRID)
    gy = np.linspace(lo[1] - pad[1], hi[1] + pad[1], GRID)
    GX, GY = np.meshgrid(gx, gy)
    G = np.c_[GX.ravel(), GY.ravel()]
    U = (G - chart.mu) / chart.sd if p == 2 else G @ V.T
    s = _rescore(chart, U).reshape(GRID, GRID)
    it = pick(T.shape[0], 400)
    out = {"kind": "contour", "x": _rl(gx), "y": _rl(gy), "z": [_rl(row) for row in s], "xlab": labs[0], "ylab": labs[1],
           "train": [_rl(T[it, 0], 4), _rl(T[it, 1], 4)], "boundary": _r(h_raw),
           "points": [_rl(A[:, 0], 4), _rl(A[:, 1], 4)], "alarms": [a - 1 for a in alarms[:200]]}
    if share is not None:
        out["pc_share"] = share
        out["loadings"] = [[_r(v, 4) for v in V[:, k]] for k in range(2)]
    return out


def _tree(chart, names: List[str], depth: int = 3) -> Optional[Dict[str, Any]]:
    """第一棵树的前几层：切分变量、阈值（原始单位）、样本量、（随机森林）对照类比例。"""
    if chart.key == "isolation_forest":
        feat, thr, left = chart.feat, chart.thr, chart.left
        root = int(chart.roots[0])
        value = None
    elif chart.key == "rf_contrast":
        f = chart.forest
        feat, thr, left, value = f.feat_a, f.thr_a, f.left_a, f.value_a
        root = int(f.roots_a[0])
    else:
        return None

    def node(i: int, d: int) -> Dict[str, Any]:
        leaf = int(left[i]) == i
        out: Dict[str, Any] = {}
        if value is not None:
            out["value"] = _r(value[i], 3)
        if chart.key == "isolation_forest":
            out["adj"] = _r(chart.leaf_adj[i], 3)
        if leaf or d >= depth:
            out["leaf"] = leaf
            return out
        j = int(feat[i])
        out.update(var=names[j], thr=_r(chart.mu[j] + chart.sd[j] * thr[i], 4),
                   left=node(int(left[i]), d + 1), right=node(int(left[i]) + 1, d + 1))
        return out

    return {"kind": chart.key, "root": node(root, 0), "depth": depth}


def _safe_tree(chart, names):
    try:
        return _tree(chart, names)
    except Exception:  # noqa: BLE001
        return None


def _sensitivity(chart, Ztr: np.ndarray, Zall: np.ndarray, axis_label: str, V1: np.ndarray) -> Optional[Dict[str, Any]]:
    """平滑参数的影响：0.5、1、2 倍时沿第一个坐标轴的相对异常分剖面（0 = 训练集中位数，1 = 单点报警边界）。"""
    key = chart.key
    base = dict(chart.params)
    if key == "kde":
        pname, vals, lab = "bw_scale", [0.5 * base["bw_scale"], base["bw_scale"], 2 * base["bw_scale"]], "带宽倍数"
    elif key in ("svdd", "kernel_pca"):
        s0 = math.sqrt(chart.s2 / 2.0)
        pname, vals, lab = "width", [0.5 * s0, s0, 2 * s0], "核宽度 s"
    elif key == "knn":
        k = base["k"]
        vals = sorted({max(1, k // 2), k, min(2 * k, Ztr.shape[0] - 1)})
        pname, lab = "k", "近邻数 k"
    else:
        return None
    t = Zall @ V1
    lo, hi = float(t.min()), float(t.max())
    pad = 0.3 * (hi - lo) + 0.5
    g = np.linspace(lo - pad, hi + pad, 140)
    U = g[:, None] * V1[None, :]
    curves = []
    for v in vals:
        try:
            c = get_chart(key, dict(base, **{pname: v, "smooth": 1.0}))
            c.fit(Ztr * chart.sd + chart.mu)
            s = c.score_std(c.encode(U))
            med = float(np.median(c.train_scores))
            hb = float(np.quantile(c.train_scores, 0.99))
            curves.append({"value": _r(v, 4), "rel": _rl((s - med) / max(hb - med, 1e-12), 4)})
        except (ValueError, np.linalg.LinAlgError):
            continue
    return {"param": pname, "label": lab, "x": _rl(g, 4), "xlab": axis_label, "curves": curves,
            "note": "纵轴为相对异常分：0 = 训练集异常分中位数，1 = 训练集异常分 99% 分位数"}


def _contrib(chart, Zall: np.ndarray, t: int, names: List[str]) -> Dict[str, Any]:
    """第 t 行（从 1 数）的变量贡献。"""
    if chart.key == "deep_autoencoder":
        w = chart.win
        rows = Zall[max(0, t - w):t]
        if rows.shape[0] < w:
            rows = np.vstack([np.zeros((w - rows.shape[0], Zall.shape[1])), rows])
        u = rows.reshape(1, -1)
        c = chart.reconstruction_contributions(u)[0]
        return {"t": t, "kind": "reconstruction", "values": _rl(c, 4), "names": names}
    u = Zall[t - 1:t]
    if hasattr(chart, "contributions_std"):
        # 统计量本身是按变量的标准化残差平方和 Σⱼ rⱼ²/vⱼ：贡献精确可加（与图的说明“精确可加”一致）
        c = chart.contributions_std(u)[0]
        return {"t": t, "kind": "additive", "score": _r(float(np.sum(c))), "values": _rl(c, 4), "names": names}
    s0 = float(_rescore(chart, u)[0])
    drops = []
    for j in range(u.shape[1]):
        v = u.copy()
        v[0, j] = 0.0
        drops.append(s0 - float(_rescore(chart, v)[0]))
    return {"t": t, "kind": "replace_by_mean", "score": _r(s0), "values": _rl(drops, 4), "names": names}


# ------------------------------------------------------------------ 接口
def ml_monitor(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    cols = req.get("columns")
    if not isinstance(cols, list) or not 1 <= len(cols) <= MAX_COLS or len(set(cols)) != len(cols):
        raise InputError(f"请选择 1–{MAX_COLS} 个不重复的变量列")
    for c in cols:
        if not isinstance(c, str) or c not in ds.columns or not ds.is_numeric(c):
            raise InputError(f"列「{c}」不存在或不是数值列")
    method = req.get("method")
    if method not in _ml_methods():
        raise InputError("请选择一种机器学习控制图")
    params = req.get("params") or {}
    if not isinstance(params, dict) or len(params) > 30:
        raise InputError("控制图参数格式不对")
    X = np.column_stack([ds.numeric(c) for c in cols]).astype(float)
    ok = np.all(np.isfinite(X), axis=1)
    rows = np.nonzero(ok)[0] + 1                       # 原始行号（从 1 数）
    X = X[ok]
    n = X.shape[0]
    if n > MAX_ROWS:
        raise InputError(f"最多 {MAX_ROWS} 行")
    p = X.shape[1]
    phase1 = _num(req, "phase1", max(40, n // 2), 30, n, int, label="第一阶段行数")
    holdout = _num(req, "holdout", 0.3, 0.0, 0.6)
    target = _num(req, "target_arl0", 370.0 if p == 1 else 200.0, 10, 5000)
    n_paths = _num(req, "n_paths", 2000, 200, 20000, int)
    seed = _num(req, "seed", 1, 0, 2 ** 31 - 1, int)
    n_tr = int(round(phase1 * (1 - holdout)))
    n_hold = phase1 - n_tr
    notes: List[str] = []
    if holdout > 0 and (n_tr < 20 or n_hold < 20):
        # 训练和保留两部分各至少 20 行；按比例分不够时自动调整（结果里写明），不让默认设置直接报错
        if phase1 >= 40:
            n_hold = max(20, min(n_hold, phase1 - 20))
            n_tr = phase1 - n_hold
            notes.append(f"第一阶段 {phase1} 行按保留比例 {holdout:g} 分，训练或保留部分不足 20 行；已自动调整为训练 {n_tr} 行、"
                         f"保留 {n_hold} 行（实际保留比例 {n_hold / phase1:.2f}）。想按原比例分，请把第一阶段增大到至少 "
                         f"{int(math.ceil(20 / min(holdout, 1 - holdout)))} 行")
        else:
            n_tr, n_hold = phase1, 0
            notes.append(f"第一阶段只有 {phase1} 行，不够分出各至少 20 行的训练和保留部分；已改为不保留（保留比例 0），"
                         "控制限用训练集自己的异常分（样本内，偏小），第二阶段误报可能偏多")
    if n_tr < 20:
        raise InputError("训练部分至少需要 20 行：请增大第一阶段或减小保留比例")
    try:
        chart = get_chart(method, params)
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    if p < getattr(chart, "min_dim", 1):
        raise InputError(f"{chart.title}需要至少 {chart.min_dim} 个变量")
    tr_idx = np.arange(n_tr)
    cap = next((pp.hi for pp in chart.PARAMS if pp.name == "n_train"), None)
    if cap and n_tr > cap:
        tr_idx = np.unique(np.round(np.linspace(0, n_tr - 1, int(cap))).astype(int))
        notes.append(f"训练部分有 {n_tr} 行，超过这种方法的上限 {int(cap)}，均匀抽取 {tr_idx.size} 行训练")
    jobctl.check()
    jobctl.report(0.05, "训练模型")
    try:
        chart.fit(X[tr_idx])
        raw = _raw_scores(chart, X)
    except (ValueError, np.linalg.LinAlgError) as e:
        raise InputError(f"训练失败：{e}")
    if n_hold:
        hold = raw[n_tr:phase1]
        source = "holdout"
    else:
        hold = chart.train_scores
        source = "train"
        if method not in ("knn", "kde", "rf_contrast"):
            notes.append("没有保留样本，控制限用训练集自己的异常分（样本内，偏小），第二阶段误报可能偏多")
    lam = float(chart.params["smooth"])
    win = int(getattr(chart, "win", 1) or 1)
    block = _num(req, "block", 0, 0, 200)
    if block == 0:                                   # 自动：时间窗口模型的相邻异常分相关，块长取 2w
        block = 2.0 * win if win > 1 else 1.0
    jobctl.check()
    jobctl.report(0.4, "用自助法定控制限")
    try:
        cal = calibrate_scores(hold, lam, chart.z0, target, n_paths=n_paths, seed=seed, block=block)
        h_raw = tail_h(hold, target)
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    if cal.get("extrapolated") or hold.size < target:
        notes.append(f"用来定控制限的在控异常分只有 {hold.size} 个，少于目标 ARL₀ = {target:g}："
                     + ("控制限靠核密度上尾外推，" if lam >= 1 else "自助路径只能在这些异常分里重抽，抽不到更远的右尾，")
                     + "不太可靠；可以增大第一阶段、降低目标 ARL₀" + ("，或用时间平滑 λ < 1" if lam >= 1 else ""))
    h = float(cal["h"])
    # 标称 ARL₀ 的不确定性：外层自助（重抽保留样本，同一个 h 下重算 ARL₀）
    spread = None
    jobctl.check()
    jobctl.report(0.65, "估计 ARL₀ 的不确定性")
    try:
        from ..charts.ml_calib import arl0_spread, score_sup_probe
        spread = arl0_spread(hold, lam, chart.z0, h, target, seed=seed + 7, block=block) or None
        sup = score_sup_probe(chart)
    except ValueError:
        sup = None
    if spread:
        cz = spread.get("censored_at")
        qt = lambda v: (f"≥ {cz:.0f}" if cz and v >= cz else f"{v:.0f}")   # noqa: E731 —— 截在 H 步的写成“≥ H”
        msg = (f"标称 ARL₀ = {target:g} 只在保留样本的异常分分布代表真实在控分布时成立。外层自助（重抽保留样本 {spread['n_boot']} 次）"
               f"给出同一个 h 下 ARL₀ 的 10%–90% 范围约 {qt(spread['q10'])} 到 {qt(spread['q90'])}（中位数 {qt(spread['q50'])}），"
               f"{100 * spread['frac_below_half']:.0f}% 的重抽低于目标的一半。重抽抽不到样本外更远的右尾，真实范围通常更宽；"
               f"保留样本建议至少约 10 倍目标 ARL₀（这里是 {hold.size} 个）。")
        notes.append(msg)
    elif hold.size < 10 * target:
        notes.append(f"保留样本 {hold.size} 个，少于目标 ARL₀ 的 10 倍：标称 ARL₀ = {target:g} 的实际值可能相差好几倍")
    if sup is not None and h >= sup:
        notes.append(f"控制限 h = {h:.4g} 不低于远离数据处的异常分（约 {sup:.4g}，这种方法的异常分有上界）："
                     "这张图对任何观测几乎都不会报警。请增大保留样本、降低目标 ARL₀ 或换一种方法")
    stat = chart.statistic(X)
    over = np.nonzero(stat > h)[0] + 1
    alarms = [int(t) for t in over if t > phase1]
    p1_exceed = [int(t) for t in over if t <= phase1]
    Zall = (X - chart.mu) / chart.sd
    Ztr = Zall[tr_idx]
    names = [str(c) for c in cols]
    jobctl.check()
    jobctl.report(0.85, "画示意图")
    # 示意图都是附带的：某种方法（例如别处登记的新模型）画不出来时只是不画，不影响监控结果
    try:
        explain = _contour(chart, Ztr, Zall, names, h_raw, alarms)
    except Exception:  # noqa: BLE001
        explain = None
    if p == 1:
        V1, ax1 = np.ones(1), names[0] + "（标准化）"
    elif p == 2:
        V1, ax1 = np.array([1.0, 0.0]), names[0] + "（标准化）"
    else:
        V1 = np.array(explain["loadings"][0], float) if explain and explain.get("loadings") else np.eye(p)[0]
        V1 = V1 / (np.linalg.norm(V1) or 1.0)
        ax1 = "PC1"
    try:
        sens = _sensitivity(chart, Ztr, Zall, ax1, V1)
    except Exception:  # noqa: BLE001
        sens = None
    try:
        contrib = [_contrib(chart, Zall, t, names) for t in alarms[:5]]
    except Exception:  # noqa: BLE001
        contrib = []
    first = alarms[0] if alarms else None
    p2 = n - phase1
    out = {"method": method, "title": chart.title, "label": chart.label(), "reference": chart.reference, "note": chart.note,
           "columns": names, "rows": rows.tolist() if (~ok).any() else None,
           "n": n, "dropped": int((~ok).sum()), "phase1": phase1, "n_train": int(tr_idx.size), "n_hold": int(n_hold),
           "stat": _rl(stat), "raw": _rl(raw), "h": _r(h), "h_raw": _r(h_raw), "z0": _r(chart.z0), "lam": lam,
           "alarms": alarms, "phase1_exceed": p1_exceed, "first_alarm": first,
           "alarm_rate_phase2": _r(len(alarms) / p2, 4) if p2 > 0 else None,
           "calibration": dict({k: (_r(v) if isinstance(v, float) else v) for k, v in cal.items()},
                               # 核密度上尾法按构造让 ARL₀ 等于目标（解方程定 h），没有估计它的不确定性；
                               # 自助法的 ± 只是蒙特卡洛误差，不含尾部模型和 h 选择本身的不确定性
                               arl0_by_construction=cal.get("method") == "kde_tail",
                               mcse_meaning="none" if cal.get("method") == "kde_tail" else "monte_carlo_only"),
           "calibration_source": source, "target_arl0": target, "seed": seed,
           "arl0_spread": {k: (_r(v) if isinstance(v, float) else v) for k, v in spread.items()} if spread else None,
           "score_sup": _r(sup) if sup is not None else None,
           "explain": explain, "tree": _safe_tree(chart, names), "sensitivity": sens, "contrib": contrib, "notes": notes,
           "train_info": {k: v for k, v in (getattr(chart, "train_info", None) or {}).items() if k in ("epochs_run", "n_val", "sizes")}
           or None}
    out["settings"] = _settings(chart)
    return out


def _settings(chart) -> Dict[str, Any]:
    """这次实际用的方法设置：每个参数的界面名字和取值；自定义神经网络另记模板名、结构来源和结构摘要。
    结果标题和报告据此写明真正跑的是什么（例如 KPCA 用的是 SPE 还是 T²），不只写方法的总称。"""
    items = []
    for pp in chart.PARAMS:
        v = chart.params.get(pp.name)
        items.append({"name": pp.name, "label": pp.label, "value": v if not isinstance(v, float) else _r(v),
                      "kind": pp.kind, "default": v == pp.default})
    st: Dict[str, Any] = {"params": items}
    if getattr(chart, "key", "") == "nn_custom":
        from . import nnarch
        arch = chart.params.get("arch") or ""
        tpl = chart.params.get("template")
        t = nnarch.TEMPLATES.get(tpl, {})
        layers = [str(layer.get("type")) for layer in (chart.spec.get("layers") or [])]
        st["nn"] = {"source": "json" if arch else "template", "template": tpl,
                    "template_title": t.get("title") or t.get("name") or tpl,
                    "task": chart.spec.get("task"), "window": chart.spec.get("window"),
                    "layers": layers, "n_layers": len(layers),
                    "arch_hash": __import__("hashlib").sha1(arch.encode("utf-8")).hexdigest()[:6] if arch else None}
    return st


ROUTES = {"/api/ml/monitor": ml_monitor}
