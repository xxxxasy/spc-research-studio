"""多元控制图（第 2 批）。输入为 p 维观测，在控均值 μ、协方差 Σ 由第一阶段估计（fit），
或在蒙特卡洛中直接取过程的真实值（set_incontrol，参数已知情形）。只依赖 numpy。

hotelling_t2、mewma、mcusum（Crosier）、mc1（Pignatiello & Runger）、pca（T² / SPE / 合并）
"""
from __future__ import annotations

from typing import Any, Dict

import numpy as np

from .base import Chart, Param
from .special import chi2_logsf


class MultivariateChart(Chart):
    family = "multivariate"
    h_hi = 15.0  # 未知维数时的初始上界；set_incontrol 之后按维数给出更贴切的值（见 h_hi_for）

    def h_hi_for(self) -> float:
        """在控参数确定后的校准初始上界：略高于 ARL₀ 几百时的典型控制限，避免校准空跑。"""
        return self.p + 5.0 * np.sqrt(2.0 * self.p)

    def __init__(self, **params: Any):
        super().__init__(**params)
        self.mean = None
        self.cov = None

    # ---- 在控参数 ----
    def set_incontrol(self, mean, cov) -> "MultivariateChart":
        mean = np.asarray(mean, dtype=float).ravel()
        cov = np.asarray(cov, dtype=float)
        p = mean.size
        if p < 2 or cov.shape != (p, p):
            raise ValueError("多元控制图需要 p ≥ 2 维均值和 p×p 协方差")
        if not np.allclose(cov, cov.T, atol=1e-10):
            raise ValueError("协方差矩阵须对称")
        try:
            chol = np.linalg.cholesky(cov)
        except np.linalg.LinAlgError:
            raise ValueError("协方差矩阵不正定（变量之间可能完全共线，或第一阶段样本太少）")
        self.mean, self.cov, self.p = mean, cov, p
        self.whiten = np.linalg.inv(chol)  # w = L⁻¹(x − μ)，在控时 Cov(w) = I
        self.prepare()
        self.h_hi = float(self.h_hi_for())
        return self

    def prepare(self) -> None:
        """在控参数确定后的预计算（子类可覆盖）。"""

    def fit(self, x, cov: str = "sample") -> "MultivariateChart":
        """第一阶段：x 为 m×p 在控数据。

        cov="sample"：样本协方差
        cov="mssd"：逐次差分估计 VᵀV / (2(m−1))（Holmes & Mergen 1993），对第一阶段中的偏移和漂移较稳健
        """
        x = np.asarray(x, dtype=float)
        if x.ndim != 2 or x.shape[1] < 2:
            raise ValueError("多元第一阶段数据须为 m×p 矩阵（p ≥ 2）")
        m, p = x.shape
        if m <= p or not np.all(np.isfinite(x)):
            raise ValueError("第一阶段样本数须大于变量数，且不能有缺失值")
        if cov == "sample":
            s = np.cov(x, rowvar=False, ddof=1)
        elif cov == "mssd":
            v = np.diff(x, axis=0)
            s = v.T @ v / (2 * (m - 1))
        else:
            raise ValueError("协方差估计方法须为“样本协方差”或“逐差（MSSD）估计”")
        self.set_incontrol(x.mean(axis=0), s)
        self.fitted = True
        return self

    def _ready(self):
        if self.mean is None:
            raise ValueError("请先用 fit() 估计在控均值和协方差")

    def standardize(self, x) -> np.ndarray:
        self._ready()
        return np.asarray(x, dtype=float) - self.mean

    def statistic(self, x, standardized: bool = False) -> np.ndarray:
        """x 为 T×p；standardized=True 表示已减去在控均值（协方差仍按 Σ）。"""
        self._ready()
        y = np.asarray(x, dtype=float)
        if y.ndim != 2 or y.shape[1] != self.p:
            raise ValueError(f"数据须为 T×{self.p} 矩阵")
        if not standardized:
            y = y - self.mean
        if not np.all(np.isfinite(y)):
            raise ValueError("数据中有缺失或无穷值")
        st = self.start(1)
        out = np.empty(y.shape[0])
        for t in range(1, y.shape[0] + 1):
            out[t - 1] = self.step(st, y[t - 1:t], t)[0]
        return out

    def _w(self, y: np.ndarray) -> np.ndarray:
        return y @ self.whiten.T


class HotellingT2(MultivariateChart):
    key = "hotelling_t2"
    title = "Hotelling T² 图"
    detects = "多元大幅偏移"
    reference = "Hotelling (1947)；Montgomery《统计质量控制导论》第 11 章"
    note = "T² = (x−μ)ᵀΣ⁻¹(x−μ)。参数已知时在控 T² ~ χ²_p，控制限取 χ²_p 上 1/ARL₀ 分位数即得精确 ARL₀。"
    h_hi = 20.0

    def start(self, n):
        return {}

    def step(self, st, y, t):
        w = self._w(y)
        return np.sum(w * w, axis=1)


class MEWMA(MultivariateChart):
    key = "mewma"
    title = "MEWMA 多元指数加权移动平均图"
    detects = "多元小到中等偏移"
    reference = "Lowry, Woodall, Champ & Rigdon (1992, Technometrics 34:46)；Prabhu & Runger (1997)"
    note = "z_t = λ(x_t−μ) + (1−λ)z_{t−1}，stat = z_tᵀΣ_z⁻¹z_t，Σ_z = λ/(2−λ)·Σ（稳态）或乘以 1−(1−λ)^{2t}（时变）。"
    PARAMS = (
        Param("lam", 0.1, "平滑系数 λ", "常用 0.05–0.2", lo=0.0, hi=1.0, lo_open=True),
        Param("limits", "steady", "控制限", "steady = 稳态；time = 时变（Lowry 等原文）",
              kind="choice", choices=("steady", "time")),
    )
    h_hi = 15.0

    def start(self, n):
        return {"z": np.zeros((n, self.p))}

    def step(self, st, y, t):
        lam = self.lam
        st["z"] = lam * self._w(y) + (1 - lam) * st["z"]
        v = lam / (2 - lam)
        if self.limits == "time":
            v *= 1 - (1 - lam) ** (2 * t)
        return np.sum(st["z"] ** 2, axis=1) / v


class MCUSUM(MultivariateChart):
    key = "mcusum"
    title = "MCUSUM 多元累积和图（Crosier）"
    detects = "多元小到中等偏移"
    reference = "Crosier (1988, Technometrics 30:291)"
    note = ("C_t = ‖S_{t−1} + x_t − μ‖_Σ；C_t ≤ k 时 S_t = 0，否则 S_t = (S_{t−1} + x_t − μ)(1 − k/C_t)；"
            "stat = ‖S_t‖_Σ。k 约取要检测偏移（马氏距离）的一半。")
    PARAMS = (Param("k", 0.5, "参考值 k", "约为要检测偏移的一半", lo=0.0, hi=10.0),)
    h_hi = 10.0

    def h_hi_for(self):
        return 4.0 + np.sqrt(self.p)

    def start(self, n):
        return {"s": np.zeros((n, self.p))}

    def step(self, st, y, t):
        a = st["s"] + self._w(y)
        c = np.sqrt(np.sum(a * a, axis=1))
        shrink = np.where(c > self.k, 1.0 - self.k / np.where(c > 0, c, 1.0), 0.0)
        st["s"] = a * shrink[:, None]
        return np.sqrt(np.sum(st["s"] ** 2, axis=1))


class MC1(MultivariateChart):
    key = "mc1"
    title = "MC1 多元累积和图（Pignatiello–Runger）"
    detects = "多元小到中等偏移"
    reference = "Pignatiello & Runger (1990, Journal of Quality Technology 22:173)"
    note = ("自上次归零以来累计 n_t 个观测之和 C_t，stat = max(0, ‖C_t‖_Σ − k·n_t)；"
            "stat 为 0 时下一步重新开始累计。")
    PARAMS = (Param("k", 0.5, "参考值 k", "约为要检测偏移的一半", lo=0.0, hi=10.0),)
    h_hi = 10.0

    def h_hi_for(self):
        return 4.0 + np.sqrt(self.p)

    def start(self, n):
        return {"c": np.zeros((n, self.p)), "cnt": np.zeros(n), "prev": np.zeros(n)}

    def step(self, st, y, t):
        restart = st["prev"] <= 0
        st["c"] = np.where(restart[:, None], 0.0, st["c"]) + self._w(y)
        st["cnt"] = np.where(restart, 0.0, st["cnt"]) + 1.0
        stat = np.maximum(0.0, np.sqrt(np.sum(st["c"] ** 2, axis=1)) - self.k * st["cnt"])
        st["prev"] = stat
        return stat


class PCAChart(MultivariateChart):
    key = "pca"
    title = "PCA 主成分监控（T² / SPE）"
    detects = "高维相关数据中的偏移；SPE 对破坏相关结构的异常敏感"
    reference = "Jackson (1991)《A User's Guide to Principal Components》；Kourti & MacGregor (1996)"
    note = ("由在控协方差做主成分分解，保留前 a 个主成分：T²_PCA = Σ t_i²/λ_i，SPE = ‖x−μ−PPᵀ(x−μ)‖²。"
            "stat=max 把两部分都换算成在控尾概率再取较极端者：−ln P(χ²_a > T²) 与 −ln P(gχ²_ν > SPE)，"
            "SPE 用 Box (1954) 近似 g = θ₂/θ₁、ν = θ₁²/θ₂（θ_j 为舍弃特征值的 j 次方和），然后整体校准。"
            "a 设为 0 时按累计方差比例 var_explained 自动选择。第 a 与第 a+1 个特征值相等（重特征值）时，"
            "整块一起保留（若会用满全部方向则整块舍弃），使结果与数值库无关。")
    PARAMS = (
        Param("n_components", 0, "保留主成分数 a（0 = 按方差比例自动选）", kind="int", lo=0, hi=50),
        Param("var_explained", 0.9, "自动选择时的累计方差比例", lo=0.1, hi=0.999),
        Param("stat", "max", "统计量", "t2 = 主成分空间；spe = 残差空间（Q 统计量）；max = 两者按尾概率合并",
              kind="choice", choices=("t2", "spe", "max")),
        Param("use_corr", True, "先把各变量标准化（用相关阵做 PCA）", kind="bool"),
    )
    h_hi = 10.0

    TIE_RTOL = 1e-8  # 相邻特征值之差小于 TIE_RTOL·最大特征值时视为相等（重特征值）

    def prepare(self):
        cov = self.cov
        if self.use_corr:
            sd = np.sqrt(np.diag(cov))
            self.unit = 1.0 / sd
            cov = cov / np.outer(sd, sd)
        else:
            self.unit = np.ones(self.p)
        vals, vecs = np.linalg.eigh(cov)
        order = np.argsort(vals)[::-1]
        vals, vecs = np.maximum(vals[order], 1e-12), vecs[:, order]
        blocks = _tie_blocks(vals, self.TIE_RTOL)
        vecs = _canonical_basis(vecs, blocks)
        self.notes = []
        a = self.n_components
        if a == 0:
            a = int(np.searchsorted(np.cumsum(vals) / vals.sum(), self.var_explained) + 1)
        a = min(a, self.p)
        if self.stat != "t2" and a >= self.p:
            a = self.p - 1  # 留出残差空间
        if a < 1:
            raise ValueError("至少保留 1 个主成分")
        a = self._respect_ties(a, blocks)
        self.a, self.eig, self.P = a, vals, vecs[:, :a]
        self.theta1 = float(vals[a:].sum())
        self.theta2 = float((vals[a:] ** 2).sum())
        if self.theta1 > 0:
            self.box_g, self.box_df = self.theta2 / self.theta1, self.theta1 ** 2 / self.theta2

    def _respect_ties(self, a: int, blocks) -> int:
        """第 a 个与第 a+1 个特征值相等时，重特征值对应的是一个子空间，其中任取的基向量依赖数值库的实现
        （不同 CPU / BLAS 会给出不同的拆分），T² 与 SPE 也随之改变。此时把整块一起保留（累计方差比例不低于
        原选择）；若整块保留后已用满全部 p 个方向（不再是降维），则整块舍弃。全部特征值都相等时无法避开，
        保留原 a 并给出提示。"""
        for s, e in blocks:
            if s < a < e:
                if e < self.p:
                    self.notes.append(f"第 {s + 1}–{e} 个特征值相等（重特征值），为使结果唯一，保留主成分数由 {a} 调整为 {e}")
                    return e
                if s >= 1:
                    self.notes.append(f"第 {s + 1}–{e} 个特征值相等（重特征值），整块保留后就用满了全部方向，"
                                      f"保留主成分数由 {a} 调整为 {s}")
                    return s
                self.notes.append("所有特征值都相等（各变量不相关且方差相同），主成分方向不唯一，"
                                  "T² 与 SPE 的拆分取决于所选的基；建议改用 Hotelling T² 图")
        return a

    def h_hi_for(self):
        if self.stat == "t2":
            return self.a + 5.0 * np.sqrt(2.0 * self.a)
        if self.stat == "spe":
            return self.theta1 + 5.0 * np.sqrt(2.0 * self.theta2)
        return 8.0  # −ln 尾概率；ARL₀=370 时约为 ln(2·370) ≈ 6.6

    def label(self) -> str:
        sel = f"a={self.n_components}" if self.n_components else f"var={self.var_explained:g}"
        return f"pca({sel},{self.stat}{'' if self.use_corr else ',cov'})"

    def start(self, n):
        return {}

    def components(self) -> Dict[str, Any]:
        """保留的主成分数、特征值与载荷（便于解释报警来自哪些变量）。"""
        self._ready()
        return {"a": self.a, "eigenvalues": self.eig.tolist(), "loadings": self.P.tolist(),
                "explained": float(self.eig[:self.a].sum() / self.eig.sum()), "notes": list(self.notes)}

    def step(self, st, y, t):
        u = y * self.unit
        scores = u @ self.P
        t2 = np.sum(scores ** 2 / self.eig[:self.a], axis=1)
        if self.stat == "t2":
            return t2
        resid = u - scores @ self.P.T
        spe = np.sum(resid ** 2, axis=1)
        if self.stat == "spe":
            return spe
        return np.maximum(-chi2_logsf(t2, self.a), -chi2_logsf(spe / self.box_g, self.box_df))


def _tie_blocks(vals: np.ndarray, rtol: float):
    """按降序排列的特征值分组：相邻差值不超过 rtol·最大特征值的归为一块。返回 [(起, 止)]（左闭右开）。"""
    tol = rtol * float(vals[0])
    blocks, s = [], 0
    for i in range(1, len(vals) + 1):
        if i == len(vals) or vals[i - 1] - vals[i] > tol:
            blocks.append((s, i))
            s = i
    return blocks


def _canonical_basis(vecs: np.ndarray, blocks) -> np.ndarray:
    """让特征向量与数值库无关：
    - 重特征值块：先求块的投影阵 VVᵀ（与所取的基无关），再按变量顺序对其列做 Gram–Schmidt 得到一组固定的基；
    - 符号：每个向量绝对值最大的分量取正（并列时取靠前的变量）。"""
    vecs = vecs.copy()
    for s, e in blocks:
        if e - s > 1:
            V = vecs[:, s:e]
            proj = V @ V.T
            basis = []
            for j in range(proj.shape[0]):
                v = proj[:, j].copy()
                for _ in range(2):  # 重复一次正交化，减小舍入误差
                    for b in basis:
                        v -= (b @ v) * b
                n = np.linalg.norm(v)
                if n > 1e-6:
                    basis.append(v / n)
                if len(basis) == e - s:
                    break
            if len(basis) == e - s:
                vecs[:, s:e] = np.column_stack(basis)
    for j in range(vecs.shape[1]):
        col = vecs[:, j]
        k = int(np.argmax(np.round(np.abs(col), 12)))
        if col[k] < 0:
            vecs[:, j] = -col
    return vecs


MULTIVARIATE = (HotellingT2, MEWMA, MCUSUM, MC1, PCAChart)
