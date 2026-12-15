"""可变抽样间隔 / 可变样本量（VSI / VSS / VSSI）的 Shewhart X̄ 图与 EWMA 图。

规则（两档）
    统计量落在中心区 |stat| ≤ w   → 下一个样本用"宽松"档：间隔 d1（长）、样本量 n1（小）
    落在警戒区 w < |stat| ≤ h      → 下一个样本用"加紧"档：间隔 d2（短）、样本量 n2（大）
    |stat| > h                      → 报警
    X̄ 图：stat = (x̄ − μ₀)·√n_k/σ，第 k 档样本 stat ~ N(δ√n_k, 1)（δ 以单个观测的 σ 为单位）。
    EWMA：y_t 为各自样本量下标准化的均值，z_t = λy_t + (1−λ)z_{t−1}，stat = |z_t|/√(λ/(2−λ))。
    在控时各档的标准化统计量分布相同，所以 ANSS₀ 只由 h 决定，与 d、n 无关。

指标（时间以固定间隔图的抽样间隔为单位）
    ANSS  报警前平均样本数（零状态）        ANOS  报警前平均观测数 = Σ 各样本的样本量
    ATS   从开始到报警的平均时间（零状态）  AATS  调整后的平均报警时间：过程长期在控后在随机时刻发生偏移，
                                              从偏移发生到报警的平均时间（稳态，见下）
计算
    马尔可夫链：X̄ 图的状态是"下一个样本用哪一档"（2 个状态），转移概率为正态区间概率，精确；
    EWMA 用 Brook–Evans 离散化（状态为 z 的格子，档位由格子中心所在区域决定），与固定间隔的 EWMA 链相同口径。
        N = (I − Q)⁻¹，ANSS = N·1，ANOS = N·n，τ_i = Σ_j Q_ij·d(j)，ATS = t₀ + N·τ（t₀ 为第一个样本前的间隔）。
    AATS：在控链的拟平稳分布 q（Q₀ 最大特征值的左特征向量，即"长期没有误报"条件下的分布）；
        偏移落在"通往第 j 档样本"的间隔里的概率 ∝ q_j·d_j（长度偏倚），平均剩余时间 d_j/2，之后按失控链计时：
        AATS = Σ_j w_j (d_j/2 + (N₁τ₁)_j)，w_j = q_j d_j / Σ q d。固定间隔 d = 1 时 AATS = ARL₁ − 0.5。
    蒙特卡洛：逐条路径模拟（用于核对），AATS 在随机时刻 T* ~ U(热身, 热身 + 10) 加入偏移，
        T* 前误报的路径不计（与拟平稳分布的条件一致）。

匹配设计：取 d1 使在控 ATS 等于固定间隔图的 ARL₀（ATS 对 (d1, d2) 线性，直接解出），这样两种方案误报的
"时间频率"相同，比较 AATS 才公平。

文献：Reynolds, Amin, Arnold & Nachlas (1988, Technometrics 30:181) X̄ VSI；Saccucci, Amin & Lucas (1992,
Comm. Statist. Simul. 21:627) EWMA VSI；Prabhu, Runger & Keats (1993, IJPR 31:2895) 与 Costa (1994, JQT 26:155)
VSS / 可变样本量；Prabhu, Montgomery & Runger (1994, JQT 26:164) VSSI。公式与代码为本项目自行实现。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

_ERFC = np.frompyfunc(math.erfc, 1, 1)


def _norm_cdf(x) -> np.ndarray:
    """标准正态分布函数（逐元素用 math.erfc，双精度准确；VSI 的链很小，不需要近似式）。"""
    return 0.5 * _ERFC(-np.asarray(x, dtype=float) / math.sqrt(2.0)).astype(float)

VSI_PURPOSE = 51


def parse(d: Dict[str, Any]) -> Dict[str, Any]:
    chart = d.get("chart", "xbar")
    if chart not in ("xbar", "ewma"):
        raise ValueError("可变抽样只支持 X̄ 图（xbar）和 EWMA 图（ewma）")
    lam = float(d.get("lam", 0.1))
    h = float(d.get("h", 3.0))
    w = float(d.get("w", 0.67))
    n1, n2 = int(d.get("n1", 5)), int(d.get("n2", d.get("n1", 5)))
    d1, d2 = float(d.get("d1", 1.9)), float(d.get("d2", 0.1))
    n0 = int(d.get("n0", n1))
    if not 0 < lam <= 1:
        raise ValueError("λ 须在 (0, 1] 之间")
    if not 0 < w < h:
        raise ValueError("警戒限 w 须在 0 与控制限 h 之间")
    if not (1 <= n1 <= n2 <= 100 and 1 <= n0 <= 100):
        raise ValueError("样本量须满足 1 ≤ n1 ≤ n2 ≤ 100")
    if not (0 < d2 <= d1 <= 100):
        raise ValueError("抽样间隔须满足 0 < d2 ≤ d1")
    start = d.get("start", "stationary")
    if start not in ("stationary", "relaxed", "tight"):
        raise ValueError("起始档位须为 stationary、relaxed 或 tight")
    states = int(d.get("states", 201))
    if not 21 <= states <= 401:
        raise ValueError("状态数须在 21–401 之间")
    return {"chart": chart, "lam": lam, "h": h, "w": w, "n1": n1, "n2": n2, "d1": d1, "d2": d2, "n0": n0,
            "start": start, "states": states}


# ====================================================================== 转移矩阵
def _chain(s: Dict[str, Any], delta: float, cdf=None):
    """返回 (Q, f, start)：Q 为暂态转移矩阵；f[i] ∈ [0, 1] 为"从状态 i 取下一个样本时用加紧档"的比例
    （X̄ 图状态即档位，f = 0/1；EWMA 为格子落在警戒区内的长度比例，比按格子中心判档收敛更平稳）；
    start 为零状态起点分布。"""
    if cdf is None and s["chart"] == "ewma":         # EWMA 的离散化误差远大于近似式误差（约 1e-7），用快的向量化近似
        from .estimated import norm_cdf as cdf
    norm_cdf = cdf or _norm_cdf
    n = np.array([s["n1"], s["n2"]], dtype=float)
    mu = delta * np.sqrt(n)                                   # 两档样本的标准化均值
    w, h = s["w"], s["h"]
    if s["chart"] == "xbar":
        pc = norm_cdf(w - mu) - norm_cdf(-w - mu)
        pw = (norm_cdf(h - mu) - norm_cdf(-h - mu)) - pc
        Q = np.array([[pc[0], pw[0]], [pc[1], pw[1]]])        # 状态 = 下一个样本的档位
        f = np.array([0.0, 1.0])
        start = np.array([1.0, 0.0]) if s["start"] == "relaxed" else np.array([0.0, 1.0])
        return Q, f, start
    lam = s["lam"]
    k = s["states"] if s["states"] % 2 == 1 else s["states"] + 1
    sz = math.sqrt(lam / (2.0 - lam))
    ucl = h * sz
    width = 2.0 * ucl / k
    edges = -ucl + width * np.arange(k + 1)
    c = edges[:-1] + width / 2.0
    lo, hi = edges[:-1], edges[1:]
    wz = w * sz
    inner = np.clip(np.minimum(hi, wz) - np.maximum(lo, -wz), 0.0, None)
    f = 1.0 - inner / width                                   # 格子在警戒区内的比例
    Qs = []
    for m in mu:
        arg = (edges[None, :] - (1.0 - lam) * c[:, None]) / lam - m
        Qs.append(np.diff(norm_cdf(arg), axis=1))
    Q = (1.0 - f)[:, None] * Qs[0] + f[:, None] * Qs[1]
    start = np.zeros(k)
    start[k // 2] = 1.0
    return Q, f, start


def _quasi_stationary(Q: np.ndarray) -> np.ndarray:
    vals, vecs = np.linalg.eig(Q.T)
    i = int(np.argmax(vals.real))
    v = np.abs(vecs[:, i].real)
    return v / v.sum()


def markov(s: Dict[str, Any], delta: float, cdf=None) -> Dict[str, Any]:
    """一个偏移下的 ANSS、ANOS、ATS、AATS（马尔可夫链，X̄ 精确，EWMA 为离散化近似）。"""
    d = np.array([s["d1"], s["d2"]])
    nn = np.array([s["n1"], s["n2"]], dtype=float)
    Q, f, start = _chain(s, delta, cdf)
    Q0, _, _ = _chain(s, 0.0, cdf)
    I = np.eye(Q.shape[0])
    N1 = np.linalg.solve(I - Q, np.eye(Q.shape[0]))
    dnext = d[0] * (1.0 - f) + d[1] * f                        # 到达状态 j 后下一次抽样前的（期望）间隔
    nnext = nn[0] * (1.0 - f) + nn[1] * f
    tau = Q @ dnext
    anss_v = N1 @ np.ones(Q.shape[0])
    anos_v = N1 @ nnext
    tail_v = N1 @ tau                                          # 第一个样本之后到报警的时间
    if s["chart"] == "xbar" and s["start"] == "stationary":
        start = _quasi_stationary(Q0)
    # EWMA 零状态从 z = 0（中心区）出发，第一个样本按宽松档；start 参数对 EWMA 不起作用（见 notes）
    t0 = float(start @ dnext) if s["chart"] == "xbar" else float(d[0])
    out = {"delta": float(delta), "anss": float(start @ anss_v), "anos": float(start @ anos_v),
           "ats": t0 + float(start @ tail_v)}
    q = _quasi_stationary(Q0)
    wts = q * dnext
    wts = wts / wts.sum()
    out["aats"] = float(wts @ (dnext / 2.0 + tail_v))
    out["aanss"] = float(wts @ anss_v)
    out["ic_mean_interval"] = float(q @ dnext)
    out["ic_mean_n"] = float(q @ nnext)
    return out


def fsi(s: Dict[str, Any], delta: float, cdf=None) -> Dict[str, Any]:
    """同一张图的固定间隔、固定样本量（d = 1、n = n0）版本，用作比较基准。"""
    f = dict(s, n1=s["n0"], n2=s["n0"], d1=1.0, d2=1.0, start="relaxed")
    r = markov(f, delta, cdf)
    r["ats"] = r["anss"]                                     # d = 1 时 ATS = ANSS
    return r


def match_d1(s: Dict[str, Any]) -> float:
    """给定 d2，求 d1 使在控 ATS = 固定间隔图的 ARL₀（ATS 对 (d1, d2) 线性）。"""
    target = fsi(s, 0.0)["anss"]
    a = markov(dict(s, d1=1.0, d2=0.0), 0.0)["ats"]
    b = markov(dict(s, d1=0.0, d2=1.0), 0.0)["ats"]
    if a <= 0:
        raise ValueError("无法匹配：宽松档从不被使用")
    d1 = (target - b * s["d2"]) / a
    if not d1 >= s["d2"]:
        raise ValueError("给定的 d2 与警戒限下无法让在控 ATS 与固定间隔图相同（解出的 d1 < d2）：请减小 d2 或改变 w")
    return float(d1)


def h_for_arl0(s: Dict[str, Any], target: float) -> float:
    """在控 ANSS = target 的控制限 h（在控时各档分布相同，与 d、n 无关）。"""
    from .estimated import norm_cdf as fast_cdf     # 有理近似（相对误差约 1e-7），只用于求 h
    lo, hi = 0.5, 10.0
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        ww = min(s["w"], mid * 0.999)
        if fsi(dict(s, h=mid, w=ww), 0.0, fast_cdf)["anss"] < target:
            lo = mid
        else:
            hi = mid
    return hi


# ====================================================================== 蒙特卡洛核对
def simulate(s: Dict[str, Any], delta: float, n_paths: int, rng: np.random.Generator,
             max_samples: int = 200_000, steady: bool = False, warm: float = 200.0) -> Dict[str, Any]:
    """逐条路径模拟。steady=False：零状态 ANSS、ANOS、ATS；steady=True：在随机时刻 T* 加入偏移的 AATS、AANSS。"""
    d = np.array([s["d1"], s["d2"]])
    nn = np.array([s["n1"], s["n2"]], dtype=float)
    lam, w, h = s["lam"], s["w"], s["h"]
    sz = math.sqrt(lam / (2.0 - lam))
    P = n_paths
    z = np.zeros(P)
    if s["start"] == "tight":
        mode = np.ones(P, dtype=int)
    elif s["start"] == "relaxed" or s["chart"] == "ewma":
        mode = np.zeros(P, dtype=int)
    else:
        q = _quasi_stationary(_chain(s, 0.0)[0])
        mode = (rng.random(P) < q[1]).astype(int)
    tnext = d[mode].copy()                                    # 下一次抽样的时刻
    tshift = warm + 10.0 * rng.random(P) if steady else np.zeros(P)
    nsamp = np.zeros(P)
    nobs = np.zeros(P)
    alive = np.ones(P, dtype=bool)
    valid = np.ones(P, dtype=bool)
    t_sig = np.full(P, np.nan)
    n_after = np.zeros(P)
    for _ in range(max_samples):
        idx = np.flatnonzero(alive)
        if idx.size == 0:
            break
        md = mode[idx]
        shifted = tnext[idx] >= tshift[idx]
        mean = np.where(shifted, delta * np.sqrt(nn[md]), 0.0)
        y = mean + rng.standard_normal(idx.size)
        if s["chart"] == "xbar":
            stat = np.abs(y)
        else:
            z[idx] = lam * y + (1.0 - lam) * z[idx]
            stat = np.abs(z[idx]) / sz
        nsamp[idx] += 1
        nobs[idx] += nn[md]
        n_after[idx] += shifted
        sig = stat > h
        if steady:
            bad = sig & ~shifted                              # 偏移前误报：不计入（条件稳态）
            valid[idx[bad]] = False
        done = sig
        t_sig[idx[done]] = tnext[idx[done]]
        alive[idx[done]] = False
        cont = ~done
        new_mode = (stat[cont] > w).astype(int)
        mode[idx[cont]] = new_mode
        tnext[idx[cont]] += d[new_mode]
    ok = valid & ~alive
    if steady:
        x = (t_sig - tshift)[ok]
        k = n_after[ok]
        return {"delta": float(delta), "aats": float(x.mean()), "aats_se": float(x.std(ddof=1) / math.sqrt(x.size)),
                "aanss": float(k.mean()), "aanss_se": float(k.std(ddof=1) / math.sqrt(k.size)), "n": int(x.size),
                "discarded": int((~valid).sum())}
    x = t_sig[ok]
    return {"delta": float(delta), "ats": float(x.mean()), "ats_se": float(x.std(ddof=1) / math.sqrt(x.size)),
            "anss": float(nsamp[ok].mean()), "anss_se": float(nsamp[ok].std(ddof=1) / math.sqrt(x.size)),
            "anos": float(nobs[ok].mean()), "n": int(x.size), "censored": int(alive.sum())}


# ====================================================================== 研究入口
def study(s: Dict[str, Any], deltas: Sequence[float], target: Optional[float] = None, match: bool = True,
          n_sim: int = 0, seed: int = 1) -> Dict[str, Any]:
    from .simulate import make_rng
    s = dict(s)
    notes: List[str] = []
    if target:
        s["h"] = h_for_arl0(s, float(target))
        if s["w"] >= s["h"]:
            raise ValueError("警戒限 w 须小于按目标 ARL₀ 求出的控制限 h")
        notes.append(f"控制限 h = {s['h']:.4f} 使在控 ANSS = {target:g}（各档在控分布相同，h 与 d、n 无关）")
    if match:
        s["d1"] = match_d1(s)
        notes.append(f"d1 = {s['d1']:.4f}：使在控 ATS 与固定间隔图（d = 1）的 ARL₀ 相同，比较 AATS 才公平")
    rows = []
    for i, dl in enumerate(sorted(set([0.0] + [float(x) for x in deltas]))):
        v, f = markov(s, dl), fsi(s, dl)
        row = {"delta": dl, "anss": v["anss"], "anos": v["anos"], "ats": v["ats"], "aats": v["aats"],
               "aanss": v["aanss"], "fsi_anss": f["anss"], "fsi_ats": f["ats"], "fsi_aats": f["aats"],
               "fsi_anos": f["anos"]}
        if n_sim:
            z = simulate(s, dl, n_sim, make_rng(seed, VSI_PURPOSE, i, 0))
            row.update({"sim_ats": z["ats"], "sim_ats_se": z["ats_se"], "sim_anss": z["anss"], "sim_anss_se": z["anss_se"],
                        "sim_anos": z["anos"]})
            if dl != 0:
                zs = simulate(s, dl, n_sim, make_rng(seed, VSI_PURPOSE, i, 1), steady=True)
                row.update({"sim_aats": zs["aats"], "sim_aats_se": zs["aats_se"]})
        rows.append(row)
    ic = markov(s, 0.0)
    return {"settings": s, "rows": rows, "notes": notes, "ic_mean_interval": ic["ic_mean_interval"],
            "ic_mean_n": ic["ic_mean_n"]}
