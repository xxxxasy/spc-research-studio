"""统计线的“结构化贝叶斯混合 CUSUM”接进控制台控制图库（适配层）。

算法在 statline/charts/bayes_struct.py（用户原样代码），这里只做三件事：
1. 把控制台的多元控制图接口（set_incontrol → start → step → select）接到 BayesSR 的
   reset / update / keep 上：每条路径的 W、m 放在 state 里，step 时交给同一个 BayesSR 推进；
2. 输入按统计线的约定标准化：w = Σ̂^(-1/2)(x − μ̂)，用对称平方根（不是 Cholesky 因子），
   这样“第 j 个变量”的含义在白化前后一致；
3. 报警时给出 BayesSR.decide 的诊断：类型、变量集、后验前 3 名、90% 可信集、“不确定”。

控制限走控制台统一的 ARL₀ 校准（stat > h 报警）。冷启动在线故障库（library.py）暂未接入：
这里库始终为空，等于统计线 lib=0 的设置。
"""
from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

from .base import Param
from .multivariate import MultivariateChart

MEAN_SIZE_CHOICES = ("0.5,1,2", "1", "0.5,1", "0.5,1,2,3")
TYPE_ZH = {"mean": "均值偏移", "var": "方差变化", "corr": "相关变化", "unknown": "未知类型的故障",
           "lib": "故障库中的已知故障", "uncertain": "不确定"}


def _sym_inv_sqrt(cov: np.ndarray) -> np.ndarray:
    w, V = np.linalg.eigh(0.5 * (cov + cov.T))
    return (V / np.sqrt(w)) @ V.T


def _label_text(lab, names: List[str]) -> str:
    t = lab[0]
    if t == "lib":
        return f"故障库 #{lab[1]}"
    if t == "unknown":
        return TYPE_ZH["unknown"]
    vs = "、".join(names[j] for j in sorted(lab[1]))
    return f"{TYPE_ZH.get(t, t)}（{vs}）"


class BayesStructChart(MultivariateChart):
    key = "bayes_struct"
    title = "结构化贝叶斯混合 CUSUM（统计线）"
    detects = "少数变量上的均值、方差或相关变化，报警时同时给出故障类型和变量"
    reference = "用户的研究方法（统计线），代码原样移植；诊断用中位概率模型（Barbieri & Berger 2004）"
    note = ("对“变量子集 × 变化类型 × 方向/大小”的每个备择假设各算一条 CUSUM W_h,t = max(0, W_h,t−1 + llr_h(x_t))，"
            "统计量 = log Σ_h π_h exp(W_h,t)，再加两个“未知故障”项。输入按 Σ̂^(-1/2)(x − μ̂) 标准化。"
            "报警时按后验给出类型、变量、前 3 名和 90% 可信集。故障库（冷启动）暂未接入。")
    PARAMS = (
        Param("max_size", 2, "最多同时出问题的变量数", "备择假设里变量子集的最大大小", kind="int", lo=1, hi=3),
        Param("sparsity", 1.0, "稀疏先验 sparsity", "每多一个变量，先验乘以这个数", lo=0.0, hi=1.0, lo_open=True),
        Param("w_unknown", 0.05, "“未知故障”的先验权重", lo=0.0, hi=0.5),
        Param("recursion", "cusum", "递推方式", "cusum：每条从 0 重新累积；sr：Shiryaev–Roberts", kind="choice",
              choices=("cusum", "sr")),
        Param("size_prior", "per_size", "子集先验", "per_size：同样大小的子集平分权重；per_subset：每个子集同样权重",
              kind="choice", choices=("per_size", "per_subset")),
        Param("mean_sizes", "0.5,1,2", "均值偏移大小网格（σ）", kind="choice", choices=MEAN_SIZE_CHOICES),
        Param("p_min", 0.5, "判定类型的最小后验", "类型后验低于它时诊断为“不确定”", lo=0.0, hi=1.0),
        Param("cred_level", 0.9, "可信集水平", lo=0.5, hi=0.999),
    )
    h_hi = 20.0

    def h_hi_for(self) -> float:
        return 12.0 + 0.5 * self.p

    def prepare(self) -> None:
        from .statline.charts.bayes_struct import BayesSR
        sizes = tuple(float(s) for s in self.mean_sizes.split(","))
        self.core = BayesSR(self.p, max_size=min(int(self.max_size), self.p), sparsity=float(self.sparsity),
                            w_unknown=float(self.w_unknown), recursion=self.recursion, size_prior=self.size_prior,
                            mean_sizes=sizes, p_min=float(self.p_min), cred_level=float(self.cred_level))
        self.whiten = _sym_inv_sqrt(self.cov)       # 统计线约定：对称平方根
        self.names = [f"x{j + 1}" for j in range(self.p)]

    def start(self, n: int) -> Dict[str, Any]:
        self._ready()
        c = self.core
        c.reset(n)
        return {"logR": c.logR, "logRu": c.logRu, "logRl": c.logRl, "m": c.m}

    def _load(self, st: Dict[str, Any]) -> None:
        c = self.core
        c.logR, c.logRu, c.logRl, c.m = st["logR"], st["logRu"], st["logRl"], st["m"]

    def step(self, st: Dict[str, Any], y: np.ndarray, t: int) -> np.ndarray:
        self._load(st)
        stat = self.core.update(self._w(np.atleast_2d(y)))
        c = self.core
        st["logR"], st["logRu"], st["logRl"], st["m"] = c.logR, c.logRu, c.logRl, c.m
        return np.maximum(stat, 0.0)

    # ---- 报警诊断 ----
    def diagnose_state(self, st: Dict[str, Any], i: int = 0) -> Dict[str, Any]:
        self._load(st)
        d = self.core.decide(self.core.posterior(i))
        names = getattr(self, "names", [f"x{j + 1}" for j in range(self.p)])
        top = [{"label": _label_text(lab, names), "type": lab[0], "prob": float(pr)} for lab, pr in d.extra["top"]]
        cred = [_label_text(lab, names) for lab in d.credset]
        vars_ = [names[j] for j in sorted(d.vars)]
        if d.ftype == "uncertain":
            text = "不确定：没有一种解释的后验足够高，请看前 3 名和可信集"
        elif d.ftype in ("mean", "var", "corr"):
            text = f"{TYPE_ZH[d.ftype]}，变量 {'、'.join(vars_)}（后验 {d.prob:.2f}）"
        else:
            text = f"{TYPE_ZH.get(d.ftype, d.ftype)}（后验 {d.prob:.2f}）"
        out = {"type": d.ftype, "type_zh": TYPE_ZH.get(d.ftype, d.ftype), "vars": vars_, "prob": float(d.prob),
               "top3": top, "credible_set": cred, "credible_level": float(self.cred_level), "text": text}
        if "inclusion" in d.extra:
            out["inclusion"] = {names[j]: float(v) for j, v in enumerate(d.extra["inclusion"])}
        return out

    def monitor(self, x, h: float, standardized: bool = False) -> Dict[str, Any]:
        """在一条序列上监控；每个报警点（最多前 20 个）附上诊断。"""
        if not h > 0:
            raise ValueError("控制限 h 须为正")
        self._ready()
        y = np.asarray(x, dtype=float)
        if y.ndim != 2 or y.shape[1] != self.p:
            raise ValueError(f"数据须为 T×{self.p} 矩阵")
        if not standardized:
            y = y - self.mean
        st = self.start(1)
        stat = np.empty(y.shape[0])
        diag = []
        for t in range(1, y.shape[0] + 1):
            stat[t - 1] = self.step(st, y[t - 1:t], t)[0]
            if stat[t - 1] > h and len(diag) < 20:
                diag.append({"t": t, **self.diagnose_state(st)})
        alarms = [int(i) + 1 for i in np.flatnonzero(stat > h)]
        return {"stat": stat, "h": float(h), "alarms": alarms, "first_alarm": alarms[0] if alarms else None,
                "diagnosis": diag}


STATLINE = (BayesStructChart,)


# ====================================================================== 冷启动在线故障库
def _chi2_ppf(q, df):
    """χ² 分位数（只给 library.py 在没有 scipy 时用）：对 chi2_logsf 二分。"""
    from .special import chi2_logsf
    out = []
    for qq in np.atleast_1d(q):
        lo, hi = 0.0, max(10.0, df + 20.0 * np.sqrt(2.0 * df))
        target = np.log1p(-qq)
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if float(chi2_logsf(mid, df)) > target:
                lo = mid
            else:
                hi = mid
        out.append(0.5 * (lo + hi))
    return np.array(out)


def load_library_module():
    """导入用户原样的 library.py。它写的是 from scipy import stats，只用到 stats.chi2.ppf；
    装了 scipy 就用 scipy，没装（安装包里不带 scipy）就只在导入这一刻借一个最小替身，导入后立刻撤掉，
    不影响控制台其他地方判断 scipy 是否存在。"""
    import importlib
    import sys
    import types
    try:
        import scipy.stats  # noqa: F401
        return importlib.import_module("spc_lab.charts.statline.library")
    except ImportError:
        pass
    name = "spc_lab.charts.statline.library"
    if name in sys.modules:
        return sys.modules[name]
    fake_scipy, fake_stats = types.ModuleType("scipy"), types.ModuleType("scipy.stats")
    fake_stats.chi2 = types.SimpleNamespace(ppf=_chi2_ppf)
    fake_scipy.stats = fake_stats
    saved = {k: sys.modules.get(k) for k in ("scipy", "scipy.stats")}
    sys.modules["scipy"], sys.modules["scipy.stats"] = fake_scipy, fake_stats
    try:
        return importlib.import_module(name)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def coldstart_monitor(chart: BayesStructChart, X: np.ndarray, h: float, m_confirm: int = 30,
                      max_alarms: int = 30) -> Dict[str, Any]:
    """从空故障库开始监控一条序列 X（T×p，已减去在控均值）。

    每次报警：记下当时的诊断；再取报警后的 m_confirm 个观测（统计线 config 的 COLDSTART.m_confirm），
    用 library.window_diagnosis 判断是否为库中已有故障的复发；是复发就把该条目的次数 n 加 1，
    否则用 library.estimate_entry 估计新条目 (μ, S) 加入库；确认窗口结束后图从 0 重新开始。

    注意：判断复发、更新条目的这几步是按 library.py 的函数推测的流程，用户原来的实验脚本还没拿到，
    拿到后要核对（例如复发时是否也重新估计 μ、S）。"""
    lib_mod = load_library_module()
    core = chart.core
    library: List[Dict[str, Any]] = []
    core.set_library(library)
    T = X.shape[0]
    stat = np.full(T, np.nan)
    events: List[Dict[str, Any]] = []
    t = 0
    while t < T and len(events) < max_alarms:
        st = chart.start(1)
        a = None
        while t < T:
            s = chart.step(st, X[t:t + 1], t + 1)[0]
            stat[t] = s
            t += 1
            if s > h:
                a = t
                break
        if a is None:
            break
        ev = {"t": a, "library_size": len(library), **chart.diagnose_state(st)}
        win = X[a:a + m_confirm]
        if win.shape[0] < m_confirm:
            ev["library_action"] = "报警后数据不足 m_confirm 个，没有更新故障库"
            events.append(ev)
            break
        W = chart._w(win)
        d = lib_mod.window_diagnosis(core, W)
        if d.ftype == "lib" and d.lib_id is not None:
            for e in library:
                if e["id"] == d.lib_id:
                    e["n"] += 1
            ev["library_action"] = f"判为故障库 #{d.lib_id} 的复发（次数 +1）"
        else:
            mu, S = lib_mod.estimate_entry(W)
            kind, vs = lib_mod.describe_entry(mu, S)
            new_id = len(library)
            library.append({"id": new_id, "mu": mu, "S": S, "n": 1, "kind": kind, "vars": vs})
            ev["library_action"] = f"新故障，存为故障库 #{new_id}（{kind}，变量 {', '.join(chart.names[j] for j in vs) or '无'}）"
        core.set_library(library)
        events.append(ev)
        t = a + m_confirm
    lib_out = [{"id": e["id"], "n": e["n"], "kind": e.get("kind"), "vars": [chart.names[j] for j in e.get("vars", [])]}
               for e in library]
    return {"stat": stat, "h": float(h), "events": events, "library": lib_out}
