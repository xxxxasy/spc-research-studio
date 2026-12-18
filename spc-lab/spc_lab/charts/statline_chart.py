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
