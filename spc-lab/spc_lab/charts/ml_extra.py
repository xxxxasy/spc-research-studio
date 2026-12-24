"""机器学习 / 深度学习控制图（第 4 批）。只依赖 numpy，接口与 ml.py 的 MLChart 相同。

- rf_contrast：随机森林分类图（人工对照）。把在控数据记为一类、人工生成的"对照"数据记为另一类，训练随机森林，
  新观测被判为"对照类"的概率就是异常分（Hwang, Runger & Tuv 2007）。对照数据有两种：在训练数据范围外扩的
  均匀分布（uniform），或把各变量独立打乱（marginal，保留边际分布、破坏相关结构）。
- kernel_pca：核主成分分析的 T² 与 SPE（Schölkopf, Smola & Müller 1998；Lee et al. 2004）。
- deep_autoencoder：多层自编码器（小批量 Adam、验证集早停），可选时间窗口输入，单变量也能用；
  异常分为重构误差，按变量拆开就是贡献图（Hinton & Salakhutdinov 2006；Kingma & Ba 2015）。

每个图都有 input_groups()（第几个原始变量对应打分输入的哪几列）和 encode()（标准化观测 → 打分输入），
质量控制图页的"机器学习监控"据此算变量贡献：把某个变量换成在控均值后异常分下降多少（spc_lab/studio/ml_api.py）；
自编码器另有按变量拆开的重构误差。

单变量过程：rf_contrast（uniform 对照）、kernel_pca、deep_autoencoder（时间窗口 ≥ 2）都能用。
速度：蒙特卡洛校准时每一步要给所有路径打分，默认参数下"快速"精度（2000 条路径）一般在几秒到十几秒内完成。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List

import numpy as np

from .. import detmath as dm
from .base import Param
from .ml import MLChart, _common, _sqdist


def _gini_split(xs: np.ndarray, ys: np.ndarray, min_leaf: int):
    """一个变量上的最优切分：返回 (加权 Gini 不纯度, 阈值)；没有可行切分时返回 (inf, None)。"""
    order = np.argsort(xs, kind="mergesort")
    xs, ys = xs[order], ys[order]
    n = xs.size
    cum = np.cumsum(ys)[:-1]
    nl = np.arange(1, n, dtype=float)
    nr = n - nl
    tot = float(ys.sum())
    r1 = tot - cum
    imp = cum * (nl - cum) / nl + r1 * (nr - r1) / nr      # Σ n_k·p_k(1−p_k)，正比于加权 Gini
    ok = (xs[1:] > xs[:-1]) & (nl >= min_leaf) & (nr >= min_leaf)
    if not ok.any():
        return math.inf, None
    imp = np.where(ok, imp, np.inf)
    i = int(np.argmin(imp))
    return float(imp[i]), 0.5 * (xs[i] + xs[i + 1])


class _Forest:
    """扁平存储的一组二叉树：右子节点 = 左子节点 + 1；叶节点指向自己、阈值 +∞，遍历时无需分支。"""

    def __init__(self):
        self.feat: List[int] = []
        self.thr: List[float] = []
        self.left: List[int] = []
        self.value: List[float] = []
        self.leaf: List[bool] = []
        self.roots: List[int] = []
        self.depth = 0

    def _new(self) -> int:
        self.feat.append(0)
        self.thr.append(math.inf)
        self.left.append(0)
        self.value.append(0.0)
        self.leaf.append(True)
        return len(self.feat) - 1

    def grow(self, X, y, rng, max_depth, min_leaf, mtry):
        p = X.shape[1]
        root = self._new()
        self.roots.append(root)
        stack = [(root, np.arange(X.shape[0]), 0)]
        while stack:
            node, rows, depth = stack.pop()
            yy = y[rows]
            self.value[node] = float(yy.mean())
            self.left[node] = node
            if depth >= max_depth or rows.size < 2 * min_leaf or self.value[node] in (0.0, 1.0):
                continue
            best, bf, bt = math.inf, None, None
            for f in rng.choice(p, size=min(mtry, p), replace=False):
                imp, t = _gini_split(X[rows, f], yy, min_leaf)
                if imp < best:
                    best, bf, bt = imp, int(f), t
            if bf is None:
                continue
            go_right = X[rows, bf] >= bt
            lc = self._new()
            rc = self._new()
            assert rc == lc + 1
            self.feat[node], self.thr[node], self.left[node], self.leaf[node] = bf, bt, lc, False
            self.depth = max(self.depth, depth + 1)
            stack.append((lc, rows[~go_right], depth + 1))
            stack.append((rc, rows[go_right], depth + 1))

    def freeze(self):
        self.feat_a = np.array(self.feat, dtype=np.int64)
        self.thr_a = np.array(self.thr, dtype=float)
        self.left_a = np.array(self.left, dtype=np.int64)
        self.value_a = np.array(self.value, dtype=float)
        self.roots_a = np.array(self.roots, dtype=np.int64)

    def leaf_values(self, U: np.ndarray, trees=None) -> np.ndarray:
        """每个观测在每棵树上落到的叶节点的"对照类"比例，形状 n×树数。"""
        n, p = U.shape
        roots = self.roots_a if trees is None else self.roots_a[trees]
        flat = np.ascontiguousarray(U).ravel()
        base = (np.arange(n) * p)[:, None]
        node = np.broadcast_to(roots, (n, roots.size)).copy()
        for _ in range(self.depth):
            node = self.left_a[node] + (flat[base + self.feat_a[node]] >= self.thr_a[node])
        return self.value_a[node]


class RandomForestContrastChart(MLChart):
    key = "rf_contrast"
    title = "随机森林分类图（人工对照）"
    detects = "任意方向的偏离；marginal 对照对变量间相关结构被打破尤其敏感"
    reference = ("Hwang, Runger & Tuv (2007, IIE Transactions 39(6))；Breiman (2001, Machine Learning 45:5)；"
                 "实时对照 RTC 见 Deng, Runger & Tuv (2012, Journal of Quality Technology 44(1))")
    note = ("把在控数据记为 0 类、人工对照数据记为 1 类，用 Bootstrap 抽样 + 随机选变量的 CART 树（Gini 切分）组成随机森林；"
            "异常分 = 各树叶节点中对照类比例的平均，即新观测\"不像在控数据\"的概率。训练集自己的分数用袋外（OOB）估计。"
            "对照 uniform：各变量在训练范围两侧各外扩 margin×极差 的均匀分布；marginal：把各变量独立打乱。")
    PARAMS = (
        Param("n_trees", 60, "树的数量", kind="int", lo=5, hi=500),
        Param("max_depth", 8, "最大深度", kind="int", lo=1, hi=20),
        Param("min_leaf", 5, "叶节点最少样本数", kind="int", lo=1, hi=200),
        Param("mtry", 0, "每次切分考虑的变量数（0 = √p 取整）", kind="int", lo=0, hi=100),
        Param("contrast", "uniform", "人工对照数据", "uniform = 外扩的均匀分布；marginal = 各变量独立打乱",
              kind="choice", choices=("uniform", "marginal")),
        Param("margin", 0.25, "均匀对照的外扩比例", lo=0.0, hi=3.0),
        Param("ratio", 1.0, "对照样本数 / 在控样本数", lo=0.2, hi=5.0),
    ) + _common(500, 3000)
    round_inputs = True

    def _contrast(self, Z, rng):
        m, p = Z.shape
        k = max(10, int(round(self.ratio * m)))
        if self.contrast == "marginal":
            idx = rng.integers(m, size=(k, p))
            return Z[idx, np.arange(p)]
        lo, hi = Z.min(axis=0), Z.max(axis=0)
        span = hi - lo
        return rng.uniform(lo - self.margin * span, hi + self.margin * span, size=(k, p))

    def _train(self, Z, rng):
        m, p = Z.shape
        if self.contrast == "marginal" and p < 2:
            raise ValueError("marginal 对照需要至少 2 个变量（单变量请用 uniform）")
        C = self._contrast(Z, rng)
        X = np.vstack([Z, C])
        y = np.r_[np.zeros(m), np.ones(C.shape[0])]
        mtry = self.mtry or max(1, int(round(math.sqrt(p))))
        forest = _Forest()
        oob_sum, oob_cnt = np.zeros(m), np.zeros(m)
        inbag = []
        for _ in range(self.n_trees):
            boot = rng.integers(X.shape[0], size=X.shape[0])
            forest.grow(X[boot], y[boot], rng, self.max_depth, self.min_leaf, mtry)
            used = np.zeros(m, bool)
            used[boot[boot < m]] = True
            inbag.append(used)
        forest.freeze()
        self.forest = forest
        vals = forest.leaf_values(Z)
        out = ~np.array(inbag).T                       # m×树数：该点不在这棵树的 Bootstrap 样本里
        oob_sum = np.sum(vals * out, axis=1)
        oob_cnt = out.sum(axis=1)
        self._oob = np.where(oob_cnt > 0, oob_sum / np.maximum(oob_cnt, 1), vals.mean(axis=1))
        self.n_contrast = int(C.shape[0])

    def _train_scores(self, Z):
        return self._oob.copy()

    def _score(self, U):
        # 与训练时一样四舍五入到 1e-9：切分点在两个训练取值的正中，末位差别不会让相同的取值落到不同一侧
        return self.forest.leaf_values(dm.round_inputs(U)).mean(axis=1)


class KernelPCAChart(MLChart):
    key = "kernel_pca"
    title = "核主成分分析图（KPCA T² / SPE）"
    detects = "非线性相关结构中的偏移；SPE 对破坏（非线性）相关关系的异常敏感"
    reference = ("Schölkopf, Smola & Müller (1998, Neural Computation 10:1299)；"
                 "Lee, Yoo, Choi, Vanrolleghem & Lee (2004, Chemical Engineering Science 59:223)")
    note = ("高斯核 k(x,y)=exp(−‖x−y‖²/(2s²)) 把数据映射到特征空间后做 PCA（对中心化的核矩阵做特征分解）。"
            "T² = Σ t_i²/方差_i（前 a 个核主成分），SPE = ‖φ̃(x)‖² − Σ t_i²（特征空间里的重构误差）。"
            "stat=max 时两者各除以训练集上的均值后取较大者。核宽度为 0 时按中位数距离自动选。")
    PARAMS = (
        Param("n_components", 0, "保留核主成分数 a（0 = 按方差比例自动选）", kind="int", lo=0, hi=200),
        Param("var_explained", 0.9, "自动选择时的累计方差比例", lo=0.1, hi=0.999),
        Param("width", 0.0, "高斯核宽度 s（0 = 自动）", lo=0.0, hi=100.0),
        Param("stat", "max", "统计量", "t2 = 主成分空间；spe = 特征空间残差；max = 两者归一化后取较大者",
              kind="choice", choices=("t2", "spe", "max")),
    ) + _common(400, 1500)

    def _kern(self, U):
        return np.exp(-_sqdist(U, self.T, self.T2) / self.s2)

    def _train(self, Z, rng):
        m = Z.shape[0]
        self.T, self.T2 = Z, np.sum(Z * Z, axis=1)
        d2 = _sqdist(Z, Z, self.T2)
        if self.width > 0:
            s = self.width
        else:
            med = float(np.median(np.sqrt(d2[np.triu_indices(m, 1)])))
            s = med / math.sqrt(2) if med > 0 else 1.0
        self.s2 = 2 * s * s
        K = np.exp(-d2 / self.s2)
        self.kcol = K.mean(axis=0)
        self.kall = float(K.mean())
        Kc = K - self.kcol[None, :] - self.kcol[:, None] + self.kall
        vals, vecs = np.linalg.eigh(Kc)
        order = np.argsort(vals)[::-1]
        vals, vecs = vals[order], vecs[:, order]
        pos = vals > 1e-10 * max(vals[0], 1e-300)
        vals, vecs = vals[pos], vecs[:, pos]
        a = self.n_components
        if a == 0:
            a = int(np.searchsorted(np.cumsum(vals) / vals.sum(), self.var_explained) + 1)
        a = max(1, min(a, vals.size - (1 if self.stat != "t2" else 0)))
        self.a = a
        self.A = vecs[:, :a] / np.sqrt(vals[:a])       # 单位长度的特征空间主轴的系数
        self.var = vals[:a] / m                         # 训练集上各主成分得分的方差
        self.eig_share = float(vals[:a].sum() / vals.sum())
        t2, spe = self._parts(Z)
        self.t2_ref, self.spe_ref = max(float(t2.mean()), 1e-12), max(float(spe.mean()), 1e-12)

    def _parts(self, U):
        k = self._kern(U)
        kc = k - k.mean(axis=1, keepdims=True) - self.kcol[None, :] + self.kall
        t = kc @ self.A
        t2 = np.sum(t * t / self.var, axis=1)
        norm2 = 1.0 - 2.0 * k.mean(axis=1) + self.kall     # k(x,x)=1
        spe = np.maximum(norm2 - np.sum(t * t, axis=1), 0.0)
        return t2, spe

    def _score(self, U):
        t2, spe = self._parts(U)
        if self.stat == "t2":
            return t2
        if self.stat == "spe":
            return spe
        return np.maximum(t2 / self.t2_ref, spe / self.spe_ref)


_ACT = {
    "tanh": (np.tanh, lambda h: 1.0 - h * h),
    "relu": (lambda a: np.maximum(a, 0.0), lambda h: (h > 0).astype(float)),
}
_ACT_EXACT = {"tanh": dm.tanh, "relu": _ACT["relu"][0]}   # 训练时用的、与计算机无关的激活函数


class MLP:
    """全连接网络：隐层激活 tanh 或 ReLU，输出层线性。参数按 [W1, b1, W2, b2, …] 排列。"""

    def __init__(self, sizes, act: str, rng: np.random.Generator):
        self.sizes, self.act = list(sizes), act
        self.params: List[np.ndarray] = []
        for a, b in zip(sizes[:-1], sizes[1:]):
            gain = math.sqrt(2.0 / a) if act == "relu" else 1.0 / math.sqrt(a)
            # 初始权重四舍五入到 1e-12（正态随机数的极少数尾部取值要用数学库的对数，各计算机末位可能不同）
            self.params += [dm.round_inputs(rng.normal(0, gain, (a, b)), 12), np.zeros(b)]

    def forward(self, X, exact: bool = False):
        """exact = True（训练时）用与计算机无关的矩阵乘和激活函数（spc_lab/detmath.py），打分时用快速的矩阵乘。"""
        f = _ACT_EXACT[self.act] if exact else _ACT[self.act][0]
        mul = dm.mm if exact else np.matmul
        hs = [X]
        L = len(self.params) // 2
        for i in range(L):
            a = mul(hs[-1], self.params[2 * i]) + self.params[2 * i + 1]
            hs.append(a if i == L - 1 else f(a))
        return hs

    def loss_and_grads(self, X, Y, wd: float, exact: bool = False):
        """L = mean_i ‖f(x_i) − y_i‖² + (wd/2)Σ‖W‖²，返回损失和对各参数的梯度。"""
        _, df = _ACT[self.act]
        hs = self.forward(X, exact)
        m = X.shape[0]
        R = hs[-1] - Y
        Ws = self.params[0::2]
        loss = float(np.mean(np.sum(R * R, axis=1)) + 0.5 * wd * sum(float(np.sum(W * W)) for W in Ws))
        grads = [None] * len(self.params)
        d = 2.0 * R / m
        L = len(Ws)
        for i in range(L - 1, -1, -1):
            grads[2 * i] = (dm.mm_tn(hs[i], d) if exact else hs[i].T @ d) + wd * Ws[i]
            grads[2 * i + 1] = d.sum(axis=0)
            if i:
                d = (dm.mm(d, Ws[i].T) if exact else d @ Ws[i].T) * df(hs[i])
        return loss, grads

    def predict(self, X):
        return self.forward(X)[-1]


def adam_fit(net: MLP, X, Y, rng, epochs: int, lr: float, wd: float, batch: int, val_frac: float = 0.2,
             patience: int = 30) -> Dict[str, Any]:
    """小批量 Adam（Kingma & Ba 2015），留出 val_frac 做验证，验证损失 patience 轮不降就停，取验证最好时的参数。"""
    m = X.shape[0]
    perm = rng.permutation(m)
    nv = int(round(val_frac * m)) if val_frac > 0 and m >= 50 else 0
    va, tr_ = perm[:nv], perm[nv:]
    mom = [np.zeros_like(w) for w in net.params]
    vel = [np.zeros_like(w) for w in net.params]
    b1, b2, eps, step = 0.9, 0.999, 1e-8, 0
    b1t, b2t = 1.0, 1.0      # β^步数 用连乘（与计算机无关），不用幂函数
    hist, vhist = [], []
    best, best_params, wait = math.inf, [w.copy() for w in net.params], 0
    for ep in range(epochs):
        order = tr_[rng.permutation(tr_.size)]
        tot = 0.0
        for s in range(0, order.size, batch):
            idx = order[s:s + batch]
            loss, grads = net.loss_and_grads(X[idx], Y[idx], wd, exact=True)
            tot += loss * idx.size
            step += 1
            b1t, b2t = b1t * b1, b2t * b2
            for k, (w, g) in enumerate(zip(net.params, grads)):
                mom[k] = b1 * mom[k] + (1 - b1) * g
                vel[k] = b2 * vel[k] + (1 - b2) * g * g
                w -= lr * (mom[k] / (1 - b1t)) / (np.sqrt(vel[k] / (1 - b2t)) + eps)
        hist.append(tot / max(order.size, 1))
        if nv:
            R = net.predict(X[va]) - Y[va]
            v = float(np.mean(np.sum(R * R, axis=1)))
            vhist.append(v)
            if v < best - 1e-9:
                best, best_params, wait = v, [w.copy() for w in net.params], 0
            else:
                wait += 1
                if wait >= patience:
                    break
    if nv:
        net.params = best_params
    return {"loss": hist, "val_loss": vhist, "epochs_run": len(hist), "n_val": nv}


class DeepAutoencoderChart(MLChart):
    key = "deep_autoencoder"
    title = "深度自编码器重构误差图（多层 / 时间窗口）"
    detects = "破坏变量间或前后时刻间（非线性）关系的偏离；时间窗口版对自相关、方差和形状变化也敏感"
    reference = ("Hinton & Salakhutdinov (2006, Science 313:504)；Kingma & Ba (2015, ICLR) Adam；"
                 "Kramer (1991, AIChE Journal 37:233)")
    note = ("对称的多层网络 输入 → 隐层 … → 瓶颈 → … → 输出，小批量 Adam 训练、留 20% 做验证并早停。"
            "输入是最近 w 个时刻的观测拼成的向量（w = 时间窗口；0 = 自动：p ≥ 4 时取 1，否则取 ⌈4/p⌉），因此单变量也能用。"
            "异常分 = 标准化空间里的重构误差平方和；按变量拆开就是贡献图。")
    PARAMS = (
        Param("window", 0, "时间窗口 w（0 = 自动，1 = 只用当前观测）", kind="int", lo=0, hi=50),
        Param("hidden", 0, "第一隐层宽度（0 = 自动取输入维数的 2 倍，至少 8）", kind="int", lo=0, hi=256),
        Param("depth", 2, "编码器隐层数（不含瓶颈）", kind="int", lo=0, hi=4),
        Param("bottleneck", 0, "瓶颈宽度（0 = 自动取输入维数的一半）", kind="int", lo=0, hi=64),
        Param("activation", "tanh", "激活函数", kind="choice", choices=("tanh", "relu")),
        Param("epochs", 200, "最多训练轮数", kind="int", lo=5, hi=5000),
        Param("batch", 64, "小批量大小", kind="int", lo=8, hi=1024),
        Param("lr", 0.003, "学习率", lo=0.0, hi=1.0, lo_open=True),
        Param("weight_decay", 1e-4, "权重衰减（L2）", lo=0.0, hi=1.0),
        Param("patience", 25, "早停耐心（轮）", kind="int", lo=1, hi=1000),
    ) + _common(1000, 5000)
    round_inputs = True

    def _w(self, p: int) -> int:
        return self.window or (1 if p >= 4 else int(math.ceil(4 / p)))

    @staticmethod
    def windows(Z: np.ndarray, w: int) -> np.ndarray:
        """把 m×p 序列变成 (m−w+1)×(w·p) 的滑动窗口，每行按时间先后排列（最新的在最后 p 列）。"""
        m, p = Z.shape
        if m < w:
            raise ValueError("训练数据比时间窗口还短")
        idx = np.arange(w)[None, :] + np.arange(m - w + 1)[:, None]
        return Z[idx].reshape(m - w + 1, w * p)

    def _train(self, Z, rng):
        m, p = Z.shape
        w = self.win = self._w(p)
        d = w * p
        if d < 2:
            raise ValueError("自编码器的输入维数须 ≥ 2：用多个变量，或把时间窗口设为 2 以上")
        q = self.bottleneck or max(1, d // 2)
        if q >= d:
            raise ValueError("瓶颈宽度须小于输入维数（变量数 × 时间窗口），否则会直接复制输入")
        h0 = self.hidden or max(8, 2 * d)
        widths = [max(q + 1, int(round(h0 / (2 ** i)))) for i in range(self.depth)]
        sizes = [d] + widths + [q] + widths[::-1] + [d]
        X = self.windows(Z, w)
        self.net = MLP(sizes, self.activation, rng)
        self.train_info = adam_fit(self.net, X, X, rng, self.epochs, self.lr, self.weight_decay,
                                   self.batch, 0.2, self.patience)
        self.train_info["sizes"] = sizes
        self._Xw = X

    def _train_scores(self, Z):
        return self.score_std(self._Xw)

    def _score(self, U):
        R = self.net.predict(U) - U
        return np.sum(R * R, axis=1)

    def input_groups(self) -> List[List[int]]:
        p = self.p
        return [[j + k * p for k in range(self.win)] for j in range(p)]

    def reconstruction_contributions(self, U: np.ndarray) -> np.ndarray:
        """按原始变量拆开的重构误差平方（窗口内各时刻相加），形状 n×p；各行之和等于异常分。"""
        R = self.net.predict(U) - U
        R2 = R * R
        return np.stack([R2[:, g].sum(axis=1) for g in self.input_groups()], axis=1)

    @property
    def score_memory(self) -> int:
        return int(self.win)

    def series_scores(self, x) -> np.ndarray:
        self._ready()
        X = np.asarray(x, dtype=float)
        U = ((X[:, None] if X.ndim == 1 else X) - self.mu) / self.sd
        pad = np.vstack([np.zeros((self.win - 1, self.p)), U])     # 与 step 一样：开头用在控均值 0 补齐
        return self.score_std(self.windows(pad, self.win))

    def encode(self, Z: np.ndarray) -> np.ndarray:
        """把每个标准化观测当作"一直停在这个值"的窗口（画异常分等高线用）。"""
        return np.tile(Z, (1, self.win))

    def start(self, n):
        st = super().start(n)
        # 窗口开头还没有足够的历史时用在控均值（标准化后为 0）补齐
        st["buf"] = np.zeros((n, self.win, self.p))
        return st

    def step(self, st, y, t):
        Y = y[:, None] if y.ndim == 1 else y
        U = (Y - self.mu) / self.sd
        buf = st["buf"]
        if self.win > 1:
            buf[:, :-1] = buf[:, 1:]
        buf[:, -1] = U
        s = self.score_std(buf.reshape(buf.shape[0], -1))
        if self.smooth >= 1.0:
            return s
        st["z"] = self.smooth * s + (1 - self.smooth) * st["z"]
        return st["z"]


ML_EXTRA = (RandomForestContrastChart, KernelPCAChart, DeepAutoencoderChart)
