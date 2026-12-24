"""因果结构方程模型（engine/causal.py）的“多条路径并行逐期推进”版本。

多图对比把因果模型当作模拟过程时用：校准、验证和失控评价都要几千条路径同时往前走一步，
所以每一期对所有路径一起按拓扑顺序求值（numpy 向量），滞后项从每条路径自己的历史里取。
方程的解析、安全检查、噪声分布、故障项的定义都与 causal.simulate 相同（同一个 Model、同一套故障参数），
只是随机数的抽取顺序不同，所以和“生成数据集”得到的单条序列不逐点相同，分布相同。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from . import causal
from .causal import CausalError, Model


class SemBatch:
    """n 条路径并行的结构方程过程，输出 columns 里那些变量的观测值（原单位）。

    faults：causal.parse_faults 整理过的故障列表（root、type、delta、tau、period、prob、mode）；
    t 从 1 数，t ≥ τ 起施加故障（k = t − τ 为故障开始后的第几期，与 causal._fault_terms 一致）。
    动态模型先预热 burn_in 期（不施加故障、不输出），静态模型不需要预热。"""

    def __init__(self, model: Model, columns: Sequence[str], rng: np.random.Generator,
                 faults: Sequence[Dict[str, Any]] = (), burn_in: int = 200):
        self.m = model
        self.J = [model.index[c] for c in columns]
        self.P = len(model.names)
        self.L = model.max_lag
        self.rng = rng
        self.faults = list(faults)
        self.burn = int(burn_in) if self.L > 0 else 0
        self.funcs = [(model.index[nm], causal._compile(model.ast[nm], model.index, model.own[nm], False))
                      for nm in model.order]
        self.sd = []
        for f in self.faults:
            s = model.noise[f["root"]]["noise_sd"]
            self.sd.append(s if s else 1.0)
        self.n, self.t, self.H = 0, 0, None

    # ------------------------------------------------------------------ 状态
    def start(self, n: int) -> None:
        self.n, self.t = int(n), 0
        self.H = np.zeros((max(self.L, 1), self.n, self.P))
        on = self.faults
        self.faults = []
        try:
            for _ in range(self.burn):
                self._step()
        finally:
            self.faults = on
        self.t = 0

    def keep(self, mask: np.ndarray) -> None:
        self.H = self.H[:, mask]
        self.n = int(self.H.shape[1])

    # ------------------------------------------------------------------ 一期
    def _noise(self) -> np.ndarray:
        E = np.empty((self.n, self.P))
        for j, nm in enumerate(self.m.names):
            s = self.m.noise[nm]
            if s["noise"] == "normal":
                z = self.rng.standard_normal(self.n)
            elif s["noise"] == "t":
                df = s["df"]
                z = self.rng.standard_t(df, self.n) / math.sqrt(df / (df - 2))
            else:
                z = self.rng.uniform(-math.sqrt(3), math.sqrt(3), self.n)
            E[:, j] = s["noise_sd"] * z
        return E

    def _term(self, f: Dict[str, Any], sd: float, k: int) -> Any:
        d = f["delta"] * sd
        if f["type"] == "mean_shift":
            return d
        if f["type"] == "drift":
            return d * (k + 1) / f["period"]
        if f["type"] == "cyclic":
            return d * math.sin(2 * math.pi * k / f["period"])
        if f["type"] == "spike":
            return np.where(self.rng.random(self.n) < f["prob"], d, 0.0)
        return 0.0

    def _step(self) -> np.ndarray:
        t = self.t + 1
        n, P = self.n, self.P
        E = self._noise()
        add = np.zeros((n, P))
        obs_add = np.zeros((n, len(self.J)))
        sensor_noise = []
        for f, sd in zip(self.faults, self.sd):
            if t < f["tau"]:
                continue
            j = self.m.index[f["root"]]
            k = t - f["tau"]
            a = self._term(f, sd, k)
            scale = math.sqrt(1 + f["delta"]) if f["type"] == "variance_scale" else 1.0
            if f["mode"] == "sensor":
                if j in self.J:
                    q = self.J.index(j)
                    obs_add[:, q] += a
                    if scale != 1.0:
                        sensor_noise.append((q, math.sqrt(max(scale ** 2 - 1, 0.0)) * sd))
                continue
            add[:, j] += a
            E[:, j] *= scale
        X = np.zeros((n, P))
        H = self.H
        ctx = causal._Ctx()
        ctx.cols = [X[:, j] for j in range(P)]
        ctx.hist = lambda j, lag: H[lag - 1][:, j] if lag <= H.shape[0] else np.zeros(n)
        with np.errstate(all="ignore"):
            for j, fn in self.funcs:
                ctx.noise = E[:, j]
                X[:, j] = np.broadcast_to(fn(ctx), (n,)) + add[:, j]
        if not np.all(np.isfinite(X)):
            raise CausalError("模拟中出现无穷大或 NaN：请检查 log、sqrt 的参数，或滞后系数是否使过程发散")
        if self.L > 0:
            if self.L > 1:
                H[1:] = H[:-1].copy()
            H[0] = X
        self.t = t
        out = X[:, self.J] + obs_add
        for q, s in sensor_noise:
            out[:, q] += s * self.rng.standard_normal(n)
        return out

    def __call__(self, n: Optional[int] = None) -> np.ndarray:
        return self._step()


def in_control_moments(model: Model, columns: Sequence[str], seed: int, chains: int = 10, length: int = 2000,
                       burn_in: int = 200) -> Dict[str, Any]:
    """在控时所选变量的均值和协方差：chains 条独立路径各 length 期（共 chains × length 个点）的样本矩。
    同时返回第 1 条路径（训练机器学习图用的一段连续在控数据）。"""
    sb = SemBatch(model, columns, np.random.default_rng([int(seed), 4241]), (), burn_in)
    sb.start(chains)
    X = np.empty((length, chains, len(columns)))
    for t in range(length):
        X[t] = sb()
    flat = X.reshape(-1, len(columns))
    return {"mean": flat.mean(axis=0), "cov": np.atleast_2d(np.cov(flat, rowvar=False)), "n_points": int(flat.shape[0]),
            "train": X[:, 0, :].copy()}
