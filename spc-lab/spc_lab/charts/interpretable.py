"""“设计上就可解释”的机器学习控制图（方法设计 → 可解释性）。只依赖 numpy。

两种模型的监控统计量都是“每个变量一项”的和：S = Σⱼ cⱼ，cⱼ = rⱼ² / vⱼ（rⱼ 是变量 j 的重构或预测残差，
vⱼ 是训练集上 rⱼ² 的平均，使各项在控时都约为 1）。所以报警时每个变量的贡献是**精确**的、加起来正好等于统计量，
不需要事后再做 Shapley 之类的近似分解。

- sparse_ae  组 Lasso 稀疏输入自编码器：编码器第一层按输入变量分组加组 Lasso 惩罚（Yuan & Lin 2006），
  解码器加同样强度的 L2（否则网络会缩小 W₁、放大 W₂ 来躲开惩罚）。和其他变量没有可利用关系的变量，
  留着它的代价比重构它的收益大，会整组被压到 0：网络对它就只剩“偏离在控均值多少”的单变量监控。
  画出每个变量的输入权重范数，就能看出编码器用哪些变量来概括过程。
- attn_pred  变量注意力预测器：用其他变量预测每个变量，x̂ⱼ = Σₖ≠ⱼ aⱼₖ(x)·βⱼₖ·xₖ + cⱼ，
  注意力 aⱼₖ(x) = softmax over k (uⱼₖ + vⱼₖ·xₖ) 随观测变化（Bahdanau et al. 2015 的加性注意力的简化形式）。
  注意力矩阵说明“预测变量 j 时依赖了哪些变量”；它不是因果关系，也不是报警原因（报警原因看贡献）。

训练、标准化、ARL₀ 校准和其他机器学习控制图（ml.py）完全一样。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List

import numpy as np

from .. import detmath as dm
from .base import Param
from .ml import AutoencoderChart, MLChart, _common


def _adam(params, grads, mom, vel, lr, ep, b1=0.9, b2=0.999, eps=1e-8):
    c1, c2 = 1 - dm.powi(b1, ep), 1 - dm.powi(b2, ep)    # β^轮数 不经过数学库的幂函数（各计算机末位可能不同）
    for k, (w, gr) in enumerate(zip(params, grads)):
        mom[k] = b1 * mom[k] + (1 - b1) * gr
        vel[k] = b2 * vel[k] + (1 - b2) * gr * gr
        w -= lr * (mom[k] / c1) / (np.sqrt(vel[k] / c2) + eps)


class _AdditiveScore:
    """统计量 = 按变量拆开的标准化残差平方和。子类给出 _residual(U) → (n, p)。"""

    def _residual(self, U: np.ndarray) -> np.ndarray:
        raise NotImplementedError

    def _set_scale(self, Z: np.ndarray) -> None:
        R = self._residual(Z)
        self.res_var = np.maximum(np.mean(R * R, axis=0), 1e-8)

    def contributions_std(self, U: np.ndarray) -> np.ndarray:
        """标准化观测 U (n, p) → 每个变量的贡献 (n, p)，按行加起来等于异常分（未平滑）。"""
        R = self._residual(U)
        return R * R / self.res_var

    def contributions(self, x) -> np.ndarray:
        """原始单位的观测 → 每个变量的贡献；做了时间平滑（smooth < 1）时对每个变量分别做同样的 EWMA，
        因此平滑后的贡献加起来仍等于平滑后的统计量。"""
        self._ready()
        X = np.asarray(x, dtype=float)
        X = X[:, None] if X.ndim == 1 else X
        C = self.contributions_std((X - self.mu) / self.sd)
        lam = self.smooth
        if lam >= 1.0:
            return C
        out = np.empty_like(C)
        z = np.full(C.shape[1], self.z0 / C.shape[1])
        for t in range(C.shape[0]):
            z = lam * C[t] + (1 - lam) * z
            out[t] = z
        return out

    def _score(self, U):
        return np.sum(self.contributions_std(U), axis=1)


class SparseAEChart(_AdditiveScore, AutoencoderChart):
    key = "sparse_ae"
    min_dim = 2
    title = "组 Lasso 稀疏输入自编码器（可解释）"
    detects = "破坏变量间关系的偏离；同时给出网络实际用到的变量"
    reference = ("Yuan & Lin (2006, JRSS-B) 组 Lasso；Kramer (1991) 自编码器监控；"
                 "Lemhadri et al. (2021, JMLR) LassoNet 的稀疏输入思想")
    note = ("单隐层自编码器，编码器第一层每个输入变量的一组权重加组 Lasso 惩罚，不重要的变量整组为 0。"
            "统计量 = Σⱼ rⱼ²/vⱼ（rⱼ 为变量 j 的重构误差，vⱼ 为训练集上的平均），所以每个变量的贡献精确可加。")
    PARAMS = (
        Param("bottleneck", 0, "瓶颈宽度（0 = 自动取 p 的一半）", kind="int", lo=0, hi=50),
        Param("group_lasso", 0.3, "组 Lasso 强度 γ",
              "越大，被整组压到 0 的输入变量越多；γ 约为 1 时，和其他变量几乎无关的变量会被剪掉", lo=0.0, hi=10.0),
        Param("epochs", 1500, "训练轮数", kind="int", lo=50, hi=20000),
        Param("lr", 0.01, "学习率", lo=0.0, hi=1.0, lo_open=True),
        Param("weight_decay", 1e-4, "权重衰减（L2）", lo=0.0, hi=1.0),
    ) + _common(500, 5000)

    def _train(self, Z, rng):
        m, p = Z.shape
        if p < 2:
            raise ValueError("自编码器需要至少 2 个变量")
        q = self.bottleneck or max(1, p // 2)
        if q >= p:
            raise ValueError("瓶颈宽度须小于变量个数，否则会直接复制输入")
        params = [dm.round_inputs(rng.normal(0, 1 / math.sqrt(p), (p, q)), 12), np.zeros(q),
                  dm.round_inputs(rng.normal(0, 1 / math.sqrt(q), (q, p)), 12), np.zeros(p)]
        self.W1, self.b1, self.W2, self.b2 = params
        mom = [np.zeros_like(w) for w in params]
        vel = [np.zeros_like(w) for w in params]
        g = self.group_lasso
        self.loss = []
        # 组 Lasso 只罚编码器第一层时，网络可以把 W₁ 缩小、W₂ 放大来躲开惩罚，所以解码器另加同样强度的 L2。
        # 惩罚项的次梯度并入 Adam；范数很小的组在后半程直接置 0（近端步），被剪掉的变量从此不再被使用。
        dead = np.zeros(p, dtype=bool)
        for ep in range(1, self.epochs + 1):
            loss, grads = self.loss_and_grads(Z, exact=True)
            norms = np.sqrt(np.sum(self.W1 ** 2, axis=1))
            self.loss.append(loss + g * float(np.sum(norms)) + 0.5 * g * float(np.sum(self.W2 ** 2)))
            if g > 0:
                grads[0] = grads[0] + g * self.W1 / np.maximum(norms, 1e-12)[:, None]
                grads[2] = grads[2] + g * self.W2
            _adam(params, grads, mom, vel, self.lr, ep)
            if g > 0 and ep > self.epochs // 2:
                norms = np.sqrt(np.sum(self.W1 ** 2, axis=1))
                dead |= norms < 2 * self.lr
            self.W1[dead] = 0.0
        self._set_scale(Z)

    def _residual(self, U):
        _, out = self._forward(U)
        return out - U

    def weights(self, names: List[str]) -> Dict[str, Any]:
        norms = np.sqrt(np.sum(self.W1 ** 2, axis=1))
        tot = float(np.sum(norms)) or 1.0
        return {"kind": "group_norms", "names": list(names),
                "input_norm": [float(v) for v in norms],
                "share": [float(v / tot) for v in norms],
                "pruned": [names[j] for j in range(len(names)) if norms[j] < 1e-6],
                "encoder": [[float(v) for v in row] for row in self.W1],
                "res_var": [float(v) for v in self.res_var]}


class AttentionPredChart(_AdditiveScore, MLChart):
    key = "attn_pred"
    min_dim = 2
    title = "变量注意力预测器（可解释）"
    detects = "破坏变量间关系的偏离；注意力矩阵给出预测每个变量时依赖的其他变量"
    reference = ("Bahdanau, Cho & Bengio (2015, ICLR) 加性注意力；Veličković et al. (2018, ICLR) 图注意力；"
                 "Kingma & Ba (2015) Adam")
    note = ("用其他变量预测每个变量：x̂ⱼ = Σₖ≠ⱼ aⱼₖ(x)βⱼₖxₖ + cⱼ，aⱼₖ(x) = softmaxₖ(uⱼₖ + vⱼₖxₖ)。"
            "统计量 = Σⱼ rⱼ²/vⱼ，每个变量的贡献精确可加。注意力只说明预测依赖哪些变量，不是因果。")
    PARAMS = (
        Param("epochs", 800, "训练轮数", kind="int", lo=50, hi=20000),
        Param("lr", 0.02, "学习率", lo=0.0, hi=1.0, lo_open=True),
        Param("weight_decay", 1e-4, "权重衰减（L2）", lo=0.0, hi=1.0),
    ) + _common(500, 5000)
    round_inputs = True

    def _forward(self, U, exact: bool = False):
        """返回注意力 A (n,p,p)、加权项 M、预测 Ŷ。对角线（自己预测自己）被屏蔽。
        exact = True（训练时）：exp 用与计算机无关的实现（spc_lab/detmath.py）。"""
        p = U.shape[1]
        S = self.Ua[None] + self.Va[None] * U[:, None, :]
        S = np.where(self.mask[None], S, -np.inf)
        S = S - np.max(S, axis=2, keepdims=True)
        E = dm.exp(S) if exact else np.exp(S)
        A = E / np.sum(E, axis=2, keepdims=True)
        M = self.Ba[None] * U[:, None, :]
        Y = np.sum(A * M, axis=2) + self.c[None]
        return A, M, Y

    def _train(self, Z, rng):
        m, p = Z.shape
        if p < 2:
            raise ValueError("注意力预测器需要至少 2 个变量")
        self.mask = ~np.eye(p, dtype=bool)
        self.Ua = dm.round_inputs(rng.normal(0, 0.01, (p, p)), 12)
        self.Va = dm.round_inputs(rng.normal(0, 0.01, (p, p)), 12)
        self.Ba = dm.round_inputs(rng.normal(0, 0.1, (p, p)), 12)
        self.c = np.zeros(p)
        params = [self.Ua, self.Va, self.Ba, self.c]
        mom = [np.zeros_like(w) for w in params]
        vel = [np.zeros_like(w) for w in params]
        self.loss = []
        for ep in range(1, self.epochs + 1):
            loss, grads = self.loss_and_grads(Z, exact=True)
            self.loss.append(loss)
            _adam(params, grads, mom, vel, self.lr, ep)
        self._set_scale(Z)

    def loss_and_grads(self, Z, exact: bool = False):
        n = Z.shape[0]
        A, M, Y = self._forward(Z, exact)
        R = Y - Z
        wd = self.weight_decay
        loss = float(np.mean(np.sum(R * R, axis=1)) + 0.5 * wd * (np.sum(self.Ba ** 2) + np.sum(self.Va ** 2)))
        G = 2 * R / n                                          # (n, p)
        GA = G[:, :, None] * A                                 # (n, p, p)
        gB = np.sum(GA * Z[:, None, :], axis=0) + wd * self.Ba
        gc = np.sum(G, axis=0)
        dS = GA * (M - (Y - self.c[None])[:, :, None])
        dS = np.where(self.mask[None], dS, 0.0)
        gU = np.sum(dS, axis=0)
        gV = np.sum(dS * Z[:, None, :], axis=0) + wd * self.Va
        gB = np.where(self.mask, gB, 0.0)
        return loss, [gU, gV, gB, gc]

    def _residual(self, U):
        return self._forward(U)[2] - U

    def attention(self, x) -> np.ndarray:
        """原始单位观测 (n, p) → 注意力 (n, p, p)，第 j 行是预测变量 j 时分给其他变量的权重（和为 1）。"""
        self._ready()
        X = np.asarray(x, dtype=float)
        X = X[:, None] if X.ndim == 1 else X
        return self._forward((X - self.mu) / self.sd)[0]

    def weights(self, names: List[str], Z: np.ndarray = None) -> Dict[str, Any]:
        Zs = Z if Z is not None else np.zeros((1, len(names)))
        A, _, _ = self._forward(Zs)
        Abar = A.mean(axis=0)
        eff = np.abs(A * self.Ba[None]).mean(axis=0)
        return {"kind": "attention", "names": list(names),
                "attention": [[float(v) for v in row] for row in Abar],
                "effective": [[float(v) for v in row] for row in eff],
                "beta": [[float(v) for v in row] for row in self.Ba],
                "res_var": [float(v) for v in self.res_var]}


INTERPRETABLE = (SparseAEChart, AttentionPredChart)
