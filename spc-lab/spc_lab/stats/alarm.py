"""可解释报警（第 8 批）：控制图报警以后回答“从什么时候开始、是什么样的变化、哪个变量、像哪类旧故障”。

只用 numpy。参考数据（前 ref_rows 行，假定受控）给出在控均值 μ₀ 和协方差 Σ₀，之后的行是监控数据。

1. 找报警：单变量可用 Shewhart（|z| > L）、EWMA（λ = 0.2）或 CUSUM（k = 0.5，双侧）；多变量用第二阶段 Hotelling T²。
   各方法的控制限都校准到同一个在控 ARL0（默认 370，可调）：Shewhart L = Φ⁻¹(1 − 1/(2·ARL0))；EWMA 的 L 和
   CUSUM 的 h 用马尔可夫链（Brook & Evans 1972，optimize.calibrate_fine）求解；T² 取 α = 1/ARL0。
   这样不同方法的报警才在同一误报水平上比较（固定 h = 5 的 CUSUM 的 ARL0 约 465，比 Shewhart 的 370 更保守）。
   也可以直接指定报警所在的行。
2. 变点与变化类型：在报警之前的一段窗口里，把几种“变化模型”逐一用最大似然拟合（μ₀、Σ₀ 当作已知）：
   - 无变化；单点异常（只有报警这一点不同）；
   - 阶跃：从第 τ 点起均值偏移一个固定向量 δ（Samuel, Pignatiello & Calvin 1998 的变点估计，多元时同
     Nedumaran 等的已知参数情形）；
   - 漂移：从第 τ 点起均值随时间线性增加（Perry & Pignatiello 2006 的思路）；
   - 波动变大：从第 τ 点起协方差变成 c·Σ₀；
   - 阶跃 + 波动变大。
   用 AIC（变点 τ 算一个参数）比较，给出 Akaike 权重作为“证据份额”。变点的近似 95% 置信集取剖面
   对数似然比最大值低不到 χ²₁(0.95)/2 = 1.92 的所有 τ。
3. 哪个变量：用阶跃模型估计的变点之后各变量平均偏移（以参考标准差为单位）、z 值，以及 MYT 分解
   （Mason, Tracy & Young 1995）：无条件项 Tⱼ² 看变量单独偏了多少，条件项 T²ⱼ·其余 看在其余变量已知时
   它还“多出来”多少——条件项大而无条件项小，说明是变量之间的关系被破坏。
4. 像哪类旧故障：数据里有标签列时，把每段连续相同标签的旧故障算出平均偏移方向，与这次的偏移方向
   比余弦相似度（排除和这次报警重叠的段），给出最相似的几类。这只是提示，不是诊断。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ._util import StatsError, r
from .dist import chi2_ppf, norm_ppf, norm_sf

MAX_VARS = 30
MAX_ROWS = 20000
MAX_WINDOW = 1000
EPISODE_GAP = 20
NORMAL_LABELS = {"", "0", "0.0", "正常", "normal", "none", "ok", "无", "in control", "nan"}

MODEL_NAMES = {
    "none": ("无变化", "No change"),
    "outlier": ("单点异常", "Single outlier"),
    "step": ("均值阶跃", "Step shift in mean"),
    "drift": ("均值漂移（线性趋势）", "Linear drift in mean"),
    "variance": ("波动变大", "Increase in variability"),
    "step_variance": ("均值阶跃 + 波动变大", "Step shift plus more variability"),
}


# ---------------------------------------------------------------- 控制限校准
_CAL_CACHE: Dict[float, Dict[str, Any]] = {}


def calibration(arl0: float) -> Dict[str, Any]:
    """把 Shewhart、EWMA（λ = 0.2）、CUSUM（k = 0.5）的控制限校准到同一个在控 ARL0（零状态、双侧、已知参数）。
    返回各方法的参数与按显示精度（4 位小数，向上取）算出的 ARL0。"""
    from .optimize import arl_fine, calibrate_fine, snap
    key = round(float(arl0), 6)
    if key in _CAL_CACHE:
        return _CAL_CACHE[key]
    if not 10 <= arl0 <= 1e5:
        raise StatsError("目标 ARL0 须在 10 到 100000 之间")
    Ls = snap(float(norm_ppf(1 - 1 / (2 * arl0))), up=True)
    arl_s = 1 / (2 * float(norm_sf(Ls)))
    Le = snap(calibrate_fine("ewma", 0.2, arl0), up=True)
    he = arl_fine("ewma", 0.2, Le)
    hc = snap(calibrate_fine("cusum", 0.5, arl0), up=True)
    hcu = arl_fine("cusum", 0.5, hc)
    out = {"target": float(arl0),
           "shewhart": {"L": Ls, "arl0": arl_s, "method": "exact"},
           "ewma": {"lambda": 0.2, "L": Le, "arl0": he["arl"], "rel_err": he["rel_err"], "method": "markov"},
           "cusum": {"k": 0.5, "h": hc, "arl0": hcu["arl"], "rel_err": hcu["rel_err"], "method": "markov"},
           "t2": {"alpha": 1 / float(arl0), "arl0": float(arl0), "method": "exact"}}
    if len(_CAL_CACHE) > 64:
        _CAL_CACHE.clear()
    _CAL_CACHE[key] = out
    return out


# ---------------------------------------------------------------- 找报警
def detect(Z: np.ndarray, Sinv: np.ndarray, start: int, method: str, alpha: float, m: int,
           cal: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Z 是减去 μ₀ 后的数据（n×p）。从第 start 行（0 起）开始监控，返回统计量序列、控制限和第一次报警。
    cal 为 calibration() 的结果；不给时用 α 对应的 ARL0 = 1/α 校准。"""
    if cal is None and method in ("shewhart", "ewma", "cusum"):
        cal = calibration(1 / alpha)
    n, p = Z.shape
    stat = np.full(n, np.nan)
    if method == "t2":
        from .multivariate import _ucl_phase2
        stat[start:] = np.einsum("ij,jk,ik->i", Z[start:], Sinv, Z[start:])
        limit = _ucl_phase2(m, p, alpha) if m > p else float(chi2_ppf(1 - alpha, p))
        lo = None
    else:
        if p != 1:
            raise StatsError("Shewhart、EWMA、CUSUM 只用于单变量；多个变量请用 T²")
        z = Z[:, 0] * math.sqrt(Sinv[0, 0])
        if method == "shewhart":
            stat[start:] = z[start:]
            limit = cal["shewhart"]["L"]; lo = -limit
        elif method == "ewma":
            lam, L = cal["ewma"]["lambda"], cal["ewma"]["L"]
            e = 0.0
            for i in range(start, n):
                e = lam * z[i] + (1 - lam) * e
                stat[i] = e
            limit = L * math.sqrt(lam / (2 - lam)); lo = -limit
        elif method == "cusum":
            k, h = cal["cusum"]["k"], cal["cusum"]["h"]
            cp = cm = 0.0
            for i in range(start, n):
                cp = max(0.0, cp + z[i] - k); cm = max(0.0, cm - z[i] - k)
                stat[i] = cp if cp >= cm else -cm
            limit, lo = h, -h
        else:
            raise StatsError("报警方法须为 shewhart、ewma、cusum 或 t2")
    s = stat[start:]
    hit = np.nonzero((s > limit) | ((s < lo) if lo is not None else False))[0]
    first = int(start + hit[0]) if hit.size else None
    return {"method": method, "stat": stat, "limit": float(limit), "lower": lo, "first_alarm": first,
            "n_alarms": int(hit.size)}


def _cal_table(cal: Dict[str, Any], used: str) -> Dict[str, Any]:
    rows = [
        {"method": "shewhart", "name": "Shewhart（单值）", "name_en": "Shewhart (individuals)", "params": f"L = {cal['shewhart']['L']:.4f}",
         "arl0": r(cal["shewhart"]["arl0"], 6), "how": "精确：1/(2Φ(−L))", "how_en": "exact: 1/(2Φ(−L))"},
        {"method": "ewma", "name": "EWMA", "name_en": "EWMA", "params": f"λ = 0.2, L = {cal['ewma']['L']:.4f}",
         "arl0": r(cal["ewma"]["arl0"], 6), "rel_err": r(cal["ewma"]["rel_err"], 3),
         "how": "马尔可夫链（301 个状态）", "how_en": "Markov chain (301 states)"},
        {"method": "cusum", "name": "CUSUM（双侧）", "name_en": "CUSUM (two-sided)", "params": f"k = 0.5, h = {cal['cusum']['h']:.4f}",
         "arl0": r(cal["cusum"]["arl0"], 6), "rel_err": r(cal["cusum"]["rel_err"], 3),
         "how": "马尔可夫链（300 个状态）", "how_en": "Markov chain (300 states)"},
        {"method": "t2", "name": "Hotelling T²", "name_en": "Hotelling T²", "params": f"α = {cal['t2']['alpha']:.6g}",
         "arl0": r(cal["t2"]["arl0"], 6), "how": "α = 1/ARL0（第二阶段 F 分布控制限）", "how_en": "α = 1/ARL0 (phase II F-based limit)"},
    ]
    for rw in rows:
        rw["used"] = rw["method"] == used
    return {"target": cal["target"], "rows": rows,
            "note": {"zh": "各方法的控制限都校准到同一个在控 ARL0（零状态、参数已知），报警才在同一误报水平上可比；"
                           "参数按 4 位小数向上取整，表中 ARL0 是按显示的参数重算的。",
                     "en": "All methods are calibrated to the same in-control ARL0 (zero state, known parameters) so their "
                           "alarms are comparable at one false-alarm rate; parameters are rounded up to 4 decimals and the "
                           "ARL0 shown is recomputed from the displayed values."}}


# ---------------------------------------------------------------- 变化模型
def _profiles(W: np.ndarray, Sinv: np.ndarray, min_seg: int) -> Dict[str, Any]:
    """W：窗口内减去 μ₀ 的数据（n×p，最后一行是报警点）。对每个候选 τ 计算各模型相对“无变化”的对数似然增益。"""
    n, p = W.shape
    q = np.einsum("ij,jk,ik->i", W, Sinv, W)          # 每点的 (x−μ₀)ᵀΣ₀⁻¹(x−μ₀)
    cs_q = np.concatenate([[0.0], np.cumsum(q)])
    taus = np.arange(0, n - min_seg + 1)
    gains = {k: np.full(taus.size, -np.inf) for k in ("step", "drift", "variance", "step_variance")}
    deltas = np.zeros((taus.size, p))
    for idx, t in enumerate(taus):
        seg = W[t:]
        mlen = seg.shape[0]
        d = seg.mean(axis=0)
        deltas[idx] = d
        g_step = 0.5 * mlen * float(d @ Sinv @ d)
        gains["step"][idx] = g_step
        u = np.arange(1, mlen + 1, dtype=float)
        sv = u @ seg
        gains["drift"][idx] = 0.5 * float(sv @ Sinv @ sv) / float(u @ u)
        sq = cs_q[n] - cs_q[t]
        if mlen >= 3:
            c = max(sq / (mlen * p), 1e-12)
            gains["variance"][idx] = -0.5 * mlen * p * math.log(c) - 0.5 * mlen * p + 0.5 * sq
            resid = seg - d
            sq2 = float(np.einsum("ij,jk,ik->", resid, Sinv, resid))
            c2 = max(sq2 / (mlen * p), 1e-12)
            gains["step_variance"][idx] = -0.5 * mlen * p * math.log(c2) - 0.5 * mlen * p + 0.5 * sq
    return {"taus": taus, "gains": gains, "deltas": deltas, "q": q}


def _fit_models(W: np.ndarray, Sinv: np.ndarray) -> Dict[str, Any]:
    n, p = W.shape
    pr = _profiles(W, Sinv, min_seg=2)
    q = pr["q"]
    k_extra = {"none": 0, "outlier": p, "step": p + 1, "drift": p + 1, "variance": 2, "step_variance": p + 2}
    models: List[Dict[str, Any]] = []
    base = -0.5 * float(q.sum())                      # 无变化时的对数似然（略去常数）
    models.append({"model": "none", "gain": 0.0, "tau": None})
    models.append({"model": "outlier", "gain": 0.5 * float(q[-1]), "tau": n - 1})
    for key in ("step", "drift", "variance", "step_variance"):
        g = pr["gains"][key]
        if not np.isfinite(g).any():
            continue
        j = int(np.nanargmax(np.where(np.isfinite(g), g, -np.inf)))
        thr = chi2_ppf(0.95, 1) / 2
        ok = np.nonzero(g >= g[j] - thr)[0]
        models.append({"model": key, "gain": float(g[j]), "tau": int(pr["taus"][j]),
                       "tau_lo": int(pr["taus"][ok.min()]), "tau_hi": int(pr["taus"][ok.max()]),
                       "profile": g})
    for mdl in models:
        k = k_extra[mdl["model"]]
        mdl["k"] = k
        mdl["loglik"] = base + mdl["gain"]
        mdl["aic"] = 2 * k - 2 * mdl["loglik"]
    a = np.array([m_["aic"] for m_ in models])
    w = np.exp(-0.5 * (a - a.min()))
    w /= w.sum()
    for m_, wi in zip(models, w):
        m_["weight"] = float(wi)
    models.sort(key=lambda m_: m_["aic"])
    return {"models": models, "profiles": pr}


# ---------------------------------------------------------------- 主函数
def explain(X: Any, names: Sequence[str], ref_rows: int, alarm: Optional[int] = None, method: str = "auto",
            alpha: float = 0.0027, window: int = 200, labels: Optional[Sequence[Any]] = None,
            row_labels: Optional[Sequence[Any]] = None, after: Optional[int] = None,
            arl0: Optional[float] = None) -> Dict[str, Any]:
    """X：n×p 数据；前 ref_rows 行是受控参考数据。alarm：报警所在行（0 起），不给就自动找第 after 行
    （默认参考数据之后）以后的第一次报警。arl0：各方法共同的在控 ARL0 目标（给出时 α = 1/ARL0；不给时 ARL0 = 1/α）。"""
    if arl0 is None:
        arl0 = 1 / alpha
    else:
        alpha = 1 / float(arl0)
    A = np.asarray(X, dtype=float)
    if A.ndim == 1:
        A = A[:, None]
    n, p = A.shape
    if p != len(names) or not 1 <= p <= MAX_VARS:
        raise StatsError(f"变量须在 1 到 {MAX_VARS} 个之间")
    if n > MAX_ROWS:
        raise StatsError(f"最多 {MAX_ROWS} 行")
    if not np.isfinite(A).all():
        raise StatsError("数据里有缺失值或非数字，请先在“数据”页处理")
    if not (max(10, p + 2) <= ref_rows < n):
        raise StatsError(f"参考数据行数须在 {max(10, p + 2)} 到 {n - 1} 之间（之后要留有监控数据）")
    ref = A[:ref_rows]
    mu0 = ref.mean(axis=0)
    S0 = np.atleast_2d(np.cov(ref, rowvar=False, ddof=1))
    sd0 = np.sqrt(np.diag(S0))
    if np.any(sd0 <= 0):
        bad = [nm for nm, v in zip(names, sd0) if v <= 0]
        raise StatsError(f"变量「{'、'.join(bad)}」在参考数据里没有波动")
    if p > 1:
        from .multivariate import _inv
        Sinv = _inv(S0, names)
    else:
        Sinv = np.array([[1 / S0[0, 0]]])
    Z = A - mu0
    if method == "auto":
        method = "shewhart" if p == 1 else "t2"
    cal = calibration(float(arl0))
    det = detect(Z, Sinv, ref_rows, method, alpha, ref_rows, cal)
    if alarm is None:
        a0 = max(ref_rows, int(after or 0))
        st = det["stat"]
        hit = np.nonzero((st[a0:] > det["limit"]) | ((st[a0:] < det["lower"]) if det["lower"] is not None else False))[0]
        if not hit.size:
            raise StatsError("指定范围内没有报警；如果想看某一行，请直接填报警所在的行号")
        alarm = int(a0 + hit[0])
        auto = True
    else:
        alarm = int(alarm)
        if not ref_rows <= alarm < n:   # alarm 从 0 起；报错里换成从 1 数的行号
            raise StatsError(f"报警行须在 {ref_rows + 1}–{n} 之间（从 1 数：前 {ref_rows} 行是参考数据，数据共 {n} 行）")
        auto = False
    window = int(min(max(window, 5), MAX_WINDOW))
    s = max(ref_rows, alarm - window + 1)
    # 窗口不跨过上一段报警：把相隔不超过 EPISODE_GAP 个点的报警看成同一段，从上一段结束之后开始
    st = det["stat"]
    flags = np.nonzero((st > det["limit"]) | ((st < det["lower"]) if det["lower"] is not None else False))[0]
    prev = flags[flags < alarm]
    cut = None
    k = alarm
    for q in prev[::-1]:
        if k - q <= EPISODE_GAP:
            k = int(q)
            continue
        cut = int(q)
        break
    if cut is not None and cut + 1 > s:
        s = cut + 1
    Wd = Z[s:alarm + 1]
    if Wd.shape[0] < 3:
        raise StatsError("报警离参考数据太近（窗口少于 3 个点），无法估计变点")
    fit = _fit_models(Wd, Sinv)
    models = fit["models"]
    best = models[0]
    step = next(m_ for m_ in models if m_["model"] == "step")
    tau = step["tau"]
    seg = Wd[tau:]
    mlen = seg.shape[0]
    d = seg.mean(axis=0)
    dz = d / sd0
    zstat = dz * math.sqrt(mlen)
    out: Dict[str, Any] = {
        "names": list(names), "p": p, "n": n, "ref_rows": ref_rows, "method": method, "alpha": alpha,
        "arl0": r(float(arl0), 6), "calibration": _cal_table(cal, method),
        "mu0": [r(v, 6) for v in mu0], "sd0": [r(v, 6) for v in sd0],
        "stat": [None if not np.isfinite(v) else r(float(v), 5) for v in det["stat"]],
        "limit": r(det["limit"], 5), "lower": None if det["lower"] is None else r(det["lower"], 5),
        "n_alarms": det["n_alarms"], "first_alarm": det["first_alarm"],
        "alarm": alarm, "alarm_auto": auto, "window_start": s, "window": int(Wd.shape[0]),
        "window_cut_by_alarm": cut is not None and s == cut + 1,
        "models": [], "best": best["model"],
    }
    lab = (lambda i: str(row_labels[i]) if row_labels is not None else str(i + 1))
    out["alarm_label"] = lab(alarm)
    for m_ in models:
        e = {"model": m_["model"], "name": MODEL_NAMES[m_["model"]][0], "name_en": MODEL_NAMES[m_["model"]][1],
             "k": m_["k"], "loglik_gain": r(m_["gain"], 4), "aic": r(m_["aic"], 3), "weight": r(m_["weight"], 4)}
        if m_["tau"] is not None:
            e["change_row"] = s + m_["tau"]
            e["change_label"] = lab(s + m_["tau"])
        if "tau_lo" in m_:
            e["ci_rows"] = [s + m_["tau_lo"], s + m_["tau_hi"]]
            e["ci_labels"] = [lab(s + m_["tau_lo"]), lab(s + m_["tau_hi"])]
        out["models"].append(e)
    # 最可能的变化：参数与拟合路径
    bm = best["model"]
    btau = best["tau"]
    info: Dict[str, Any] = {"model": bm}
    if bm in ("step", "drift", "variance", "step_variance"):
        bseg = Wd[btau:]
        info["change_row"] = s + btau
        info["change_label"] = lab(s + btau)
        info["delay"] = alarm - (s + btau)
        info["ci_rows"] = [s + best["tau_lo"], s + best["tau_hi"]]
        if bm in ("step", "step_variance"):
            info["shift_sd"] = [r(v, 4) for v in bseg.mean(axis=0) / sd0]
        if bm == "drift":
            u = np.arange(1, bseg.shape[0] + 1, dtype=float)
            b = (u @ bseg) / float(u @ u)
            info["slope_sd"] = [r(v, 5) for v in b / sd0]
            info["total_drift_sd"] = [r(v, 4) for v in b * bseg.shape[0] / sd0]
        if bm in ("variance", "step_variance"):
            q = np.einsum("ij,jk,ik->i", bseg - (bseg.mean(axis=0) if bm == "step_variance" else 0), Sinv,
                          bseg - (bseg.mean(axis=0) if bm == "step_variance" else 0))
            info["sd_ratio"] = r(math.sqrt(max(q.mean() / p, 0.0)), 4)
    elif bm == "outlier":
        info["change_row"] = alarm
        info["change_label"] = lab(alarm)
        info["delay"] = 0
        info["shift_sd"] = [r(v, 4) for v in Wd[-1] / sd0]
    out["best_info"] = info
    # 拟合路径（每个变量、以参考标准差为单位）供画图
    path = np.zeros_like(Wd)
    if bm in ("step", "step_variance"):
        path[btau:] = Wd[btau:].mean(axis=0)
    elif bm == "drift":
        u = np.arange(1, Wd.shape[0] - btau + 1, dtype=float)
        b = (u @ Wd[btau:]) / float(u @ u)
        path[btau:] = np.outer(u, b)
    elif bm == "outlier":
        path[-1] = Wd[-1]
    out["window_z"] = [[r(float(v), 4) for v in col] for col in (Wd / sd0).T]
    out["window_fit"] = [[r(float(v), 4) for v in col] for col in (path / sd0).T]
    sp = step.get("profile")
    out["step_profile"] = [r(float(v), 4) for v in sp] if sp is not None else []
    bp = best.get("profile")
    out["best_profile"] = [None if not np.isfinite(v) else r(float(v), 4) for v in bp] if bp is not None else []
    # 哪个变量：阶跃模型变点之后的平均偏移与 MYT 分解
    out["shift"] = {"change_row": s + tau, "change_label": lab(s + tau), "n_after": int(mlen),
                    "ci_rows": [s + step["tau_lo"], s + step["tau_hi"]],
                    "mean_after": [r(v, 6) for v in (mu0 + d)],
                    "delta_sd": [r(v, 4) for v in dz], "z": [r(v, 3) for v in zstat],
                    "t2_total": r(float(mlen * d @ Sinv @ d), 4)}
    crit = float(chi2_ppf(0.99, 1))
    myt = []
    total = mlen * float(d @ Sinv @ d)
    for j in range(p):
        uncond = float(zstat[j] ** 2)
        if p > 1:
            rest = [i for i in range(p) if i != j]
            Sr = S0[np.ix_(rest, rest)]
            dr = d[rest]
            cond = total - mlen * float(dr @ np.linalg.solve(Sr, dr))
        else:
            cond = uncond
        myt.append({"var": names[j], "uncond": r(uncond, 4), "cond": r(max(cond, 0.0), 4),
                    "uncond_sig": uncond > crit, "cond_sig": cond > crit})
    out["myt"] = myt
    out["myt_crit"] = r(crit, 4)
    # 哪个变量带头：条件项（再参考无条件项）最大者
    order = sorted(range(p), key=lambda j: (-myt[j]["cond"], -myt[j]["uncond"]))
    out["lead"] = [names[j] for j in order if myt[j]["cond_sig"] or myt[j]["uncond_sig"]][:3]
    out["relation_broken"] = [names[j] for j in range(p) if myt[j]["cond_sig"] and not myt[j]["uncond_sig"]]
    # 像哪类旧故障
    if labels is not None:
        out["similar"], out["label_at_alarm"], out["n_cases"] = _similar(Z, sd0, labels, dz, s + tau, alarm, p)
    return out


def _similar(Z: np.ndarray, sd0: np.ndarray, labels: Sequence[Any], dz: np.ndarray, c0: int, alarm: int,
             p: int):
    lab = ["" if v is None else str(v).strip() for v in labels]
    at = lab[alarm] if lab[alarm].lower() not in NORMAL_LABELS else ""
    segs: List[Dict[str, Any]] = []
    i, n = 0, len(lab)
    while i < n:
        if lab[i].lower() in NORMAL_LABELS:
            i += 1
            continue
        j = i
        while j + 1 < n and lab[j + 1] == lab[i]:
            j += 1
        if j - i + 1 >= 3 and not (i <= alarm and j >= c0):     # 与这次报警重叠的段不参与比对
            v = Z[i:j + 1].mean(axis=0) / sd0
            segs.append({"label": lab[i], "rows": [i, j], "v": v})
        i = j + 1
    nd = float(np.linalg.norm(dz))
    res = []
    for sg in segs:
        nv = float(np.linalg.norm(sg["v"]))
        if nd == 0 or nv == 0:
            continue
        if p > 1:
            sim = float(dz @ sg["v"]) / (nd * nv)
        else:
            sim = (1.0 if dz[0] * sg["v"][0] > 0 else -1.0) * min(nd, nv) / max(nd, nv)
        res.append({"label": sg["label"], "rows": sg["rows"], "similarity": r(sim, 4),
                    "shift_sd": [r(float(x), 3) for x in sg["v"]]})
    # 同一标签只留最相似的一段
    best: Dict[str, Dict[str, Any]] = {}
    for e in res:
        if e["label"] not in best or e["similarity"] > best[e["label"]]["similarity"]:
            best[e["label"]] = e
    top = sorted(best.values(), key=lambda e: -e["similarity"])[:5]
    return top, at, len(segs)
