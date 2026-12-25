"""多图对比里的故障定位：几种定位方法在同一报警时刻、同一段数据上给变量排序，统计首位和前三位正确率。

定位方法（都先用报警前的数据做 EWMA，λ = 0.2）：
- conditional（条件排序）：z = 中心化观测的 EWMA，r_j = |(Σ⁻¹z)_j| / √(Σ⁻¹)_jj，“只有第 j 个变量偏移”的最优检验统计量；
- marginal（边际排序）：r_j = |z_j| / √Σ_jj，只看各变量自己；
- net:<i>（网络变量贡献）：对比的第 i 张图是神经网络时，网络在每个时刻按变量拆开的统计量（各变量之和 = 网络的统计量，
  见 nnarch.NNMonitor.contributions 等），对每个变量做同样的 EWMA，初值取在控时的平均份额（网络训练集上的平均统计量 / p），
  再按大小排序。和论文因果数据示例的脚本（论文证据/因果数据示例/scripts/run_example.py 的 Ranker）同一定义。

名次：真根因的名次 = 1 + 得分严格大于它的变量个数（与论文脚本相同）。有几个根因时取名次最靠前的那个：
首位正确 = 排第一的是某个根因；前三位正确 = 前三名里至少有一个根因。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

LOC_LAMBDA = 0.2
TOPK = 3
BASE = ("conditional", "marginal")
NAMES = {"conditional": ("条件排序（考虑变量相关）", "Conditional ranking (accounts for correlation)"),
         "marginal": ("边际排序（只看各变量自己）", "Marginal ranking (each variable on its own)")}
NET_KEYS = ("nn_custom", "sparse_ae", "attn_pred", "deep_autoencoder", "autoencoder")


def base_scores(z: np.ndarray, sigma_inv: np.ndarray, sig_diag: Optional[np.ndarray] = None) -> Dict[str, np.ndarray]:
    """z：(n, p) 或 (p,) 的 EWMA。返回两种基础排序的得分（越大越可疑）。"""
    if sig_diag is None:
        sig_diag = np.diag(np.linalg.inv(sigma_inv))
    return {"conditional": np.abs(z @ sigma_inv) / np.sqrt(np.diag(sigma_inv)),   # Σ⁻¹ 对称：z Σ⁻¹ = (Σ⁻¹ z)ᵀ
            "marginal": np.abs(z) / np.sqrt(sig_diag)}


def top_k(score: np.ndarray, k: int = TOPK) -> List[int]:
    """得分从大到小的前 k 个变量下标（得分相同时下标小的在前，与 np.argmax 一致）。"""
    return [int(j) for j in np.argsort(-np.asarray(score, float), kind="stable")[:k]]


def best_rank(score: np.ndarray, truth: Sequence[int]) -> int:
    """几个根因里名次最靠前的那个的名次（1 起算）。"""
    s = np.asarray(score, float)
    return 1 + int(np.sum(s > max(s[j] for j in truth)))


# ====================================================================== 网络变量贡献
def net_supported(lib: Any) -> bool:
    return getattr(lib, "key", None) in NET_KEYS and getattr(lib, "p", 1) >= 2 and getattr(lib, "mu", None) is not None


class NetContrib:
    """一张已训练的神经网络图在 n 条并行路径上逐期给出的变量贡献（未平滑，形状 (n, p)）。
    输入是这张图自己的输入空间里的观测（与喂给控制图的相同），网络内部再用训练集的均值、标准差标准化。"""

    def __init__(self, lib: Any):
        if not net_supported(lib):
            raise ValueError("这张图不能按变量拆分")
        self.lib, self.p = lib, int(lib.p)
        self.kind = lib.key
        # 在控时的平均份额：训练集上的平均统计量 z0 平均分到 p 个变量（自建网络为 1/p，可加型网络为 1）
        self.c0 = np.full(self.p, float(lib.z0) / self.p)
        if self.kind == "nn_custom":
            self.blen = int(lib.buf_len)
        elif self.kind == "deep_autoencoder":
            self.blen = int(lib.win)
        else:
            self.blen = 1

    def start(self, n: int) -> None:
        self.buf = np.zeros((n, self.blen, self.p))       # 开头不足一个窗口时用在控均值（标准化后为 0）补齐，与 step 一致

    def step(self, x: np.ndarray) -> np.ndarray:
        lib = self.lib
        U = (np.asarray(x, float) - lib.mu) / lib.sd
        if self.blen > 1:
            self.buf[:, :-1] = self.buf[:, 1:]
        self.buf[:, -1] = U
        out = np.empty((U.shape[0], self.p))
        for i in range(0, U.shape[0], 4000):
            b = self.buf[i:i + 4000]
            if self.kind == "nn_custom":
                out[i:i + 4000] = lib.nnmon.contributions(b)
            elif self.kind == "deep_autoencoder":
                out[i:i + 4000] = lib.reconstruction_contributions(b.reshape(b.shape[0], -1))
            elif self.kind == "autoencoder":
                u = b[:, -1]
                _, rec = lib._forward(u)
                out[i:i + 4000] = (rec - u) ** 2                   # 重构误差平方按变量拆开，各变量之和 = 异常分
            else:                                                 # sparse_ae、attn_pred：Σⱼ rⱼ²/vⱼ，精确可加
                out[i:i + 4000] = lib.contributions_std(b[:, -1])
        return out


def method_list(charts_info: Sequence[Dict[str, Any]], libs: Dict[int, Any]) -> List[Dict[str, Any]]:
    """可用的定位方法：两种基础排序 + 每张能按变量拆分的神经网络图一种。charts_info[i] 含 name / display / display_en。"""
    out = [{"key": k, "label": NAMES[k][0], "label_en": NAMES[k][1]} for k in BASE]
    for i in sorted(libs):
        c = charts_info[i]
        nm = c.get("display") or c.get("name")
        out.append({"key": f"net:{i}", "chart": i, "label": f"网络变量贡献：{nm}",
                    "label_en": f"Network variable contributions: {c.get('display_en') or nm}"})
    return out


def parse_method(method: Any, n_charts: int) -> str:
    """请求里的 loc_method：conditional、marginal、network（第一张能拆分的网络图）或 network:<第几张图，1 起算>。"""
    if method in (None, ""):
        return "conditional"
    if method in BASE or method == "network":
        return method
    if isinstance(method, str) and method.startswith("network:"):
        try:
            k = int(method.split(":", 1)[1])
        except ValueError:
            k = 0
        if 1 <= k <= n_charts:
            return f"net:{k - 1}"
    raise ValueError("定位方法须为 conditional（条件排序）、marginal（边际排序）、network（网络变量贡献）或 network:第几张图")


def resolve_method(method: str, keys: Sequence[str]) -> str:
    """把 network 换成第一张能拆分的网络图；指定的网络图不能拆分时报错。"""
    if method == "network":
        nets = [k for k in keys if k.startswith("net:")]
        if not nets:
            raise ValueError("选了“网络变量贡献”定位，但参与对比的图里没有能按变量拆分的神经网络图"
                             "（自建网络、自编码器、深度自编码器、稀疏自编码器、注意力预测器）")
        return nets[0]
    if method not in keys:
        raise ValueError("指定的那张图不是能按变量拆分的神经网络图，不能用“网络变量贡献”定位")
    return method


# ====================================================================== 在一批路径上排序
class Tally:
    """一张报警图 × 一种定位方法的统计：次数、首位 / 前三位判对的次数、各变量排第一 / 进前三的次数。"""

    def __init__(self, p: int):
        self.p, self.n, self.checked, self.h1, self.h3 = p, 0, 0, 0, 0
        self.first = np.zeros(p, dtype=int)
        self.in3 = np.zeros(p, dtype=int)

    def add(self, score: np.ndarray, truth: Optional[Sequence[int]]) -> List[int]:
        tk = top_k(score)
        self.n += 1
        self.first[tk[0]] += 1
        self.in3[tk] += 1
        if truth is not None:          # None = 没有可核对的真值；空列表 = 真根因不在监控的变量里（只能算错）
            self.checked += 1
            if len(truth):
                r = best_rank(score, truth)
                self.h1 += r == 1
                self.h3 += r <= TOPK
        return tk

    def out(self) -> Dict[str, Any]:
        def rate(k, n):
            return (_r(k / n), _r(math.sqrt((k / n) * (1 - k / n) / n))) if n else (None, None)
        t1, s1 = rate(self.h1, self.checked)
        t3, s3 = rate(self.h3, self.checked)
        return {"n": self.n, "checked": self.checked, "top1": t1, "top1_se": s1, "top3": t3, "top3_se": s3,
                "picked": [int(v) for v in self.first], "picked_top3": [int(v) for v in self.in3]}


def rank_paths(X: np.ndarray, events: Sequence[tuple], sigma_inv: np.ndarray, nets: Dict[str, NetContrib],
               n_charts: int, X_net: Optional[np.ndarray] = None, lam: float = LOC_LAMBDA, check=None) -> Dict[str, Any]:
    """X：(T, n, p) 中心化观测（在控均值为 0，与 sigma_inv 同一尺度）；events：要定位的报警
    (第几张图, 第几条路径, 报警时刻 t（1 起算）, 真根因的下标列表或 None)；nets：方法名 → NetContrib；
    X_net：网络的输入（默认就是 X）。所有方法在完全相同的时刻、相同的数据上排序（EWMA 从第 1 个观测开始）。
    返回 {"tallies": [{方法: Tally}]（每张图一份）, "tops": [{方法: 前三名下标}]（每个报警一份）, "methods"}。"""
    T, n, p = X.shape
    Xn = X if X_net is None else X_net
    sig_diag = np.diag(np.linalg.inv(sigma_inv))
    methods = list(BASE) + list(nets)
    tallies = [{m: Tally(p) for m in methods} for _ in range(n_charts)]
    tops: List[Optional[Dict[str, List[int]]]] = [None] * len(events)
    by_t: Dict[int, List[int]] = {}
    for q, ev in enumerate(events):
        if not 1 <= int(ev[2]) <= T:
            raise ValueError("报警时刻超出数据长度")
        by_t.setdefault(int(ev[2]), []).append(q)
    if not by_t:
        return {"tallies": tallies, "tops": tops, "methods": methods}
    z = np.zeros((n, p))
    g = {m: np.tile(nc.c0, (n, 1)) for m, nc in nets.items()}
    for nc in nets.values():
        nc.start(n)
    for t in range(1, max(by_t) + 1):
        if check is not None and t % 200 == 0:
            check()
        z = lam * X[t - 1] + (1 - lam) * z
        for m, nc in nets.items():
            g[m] = lam * nc.step(Xn[t - 1]) + (1 - lam) * g[m]
        if t not in by_t:
            continue
        qs = by_t[t]
        k = np.array([int(events[q][1]) for q in qs])
        sc = base_scores(z[k], sigma_inv, sig_diag)
        for m in nets:
            sc[m] = g[m][k]
        for i, q in enumerate(qs):
            c, truth = int(events[q][0]), events[q][3]
            tops[q] = {m: tallies[c][m].add(sc[m][i], truth) for m in methods}
    return {"tallies": tallies, "tops": tops, "methods": methods}


def _r(v, nd=6):
    if v is None:
        return None
    v = float(v)
    return float(f"{v:.{nd}g}") if math.isfinite(v) else None
