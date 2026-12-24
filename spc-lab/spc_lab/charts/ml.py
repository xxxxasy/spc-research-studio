"""机器学习控制图（第 3 批）。只依赖 numpy。

思路：用在控（第一阶段）数据训练一个"一类"模型，给每个新观测打异常分（越大越异常），
再可选地对异常分做 EWMA 时间平滑，统计量超过 h 报警。h 和其他控制图一样按目标 ARL₀ 校准。

- knn：到 k 个最近训练点的平均距离（Sukchotrat, Kim & Tsung 2010）
- kde：高斯核密度估计的负对数密度
- isolation_forest：孤立森林异常分（Liu, Ting & Zhou 2008）
- svdd：支持向量数据描述的核距离，即 K 图（Tax & Duin 2004；Sun & Tsung 2003）
- autoencoder：单隐层自编码器（非线性主成分）的重构误差

蒙特卡洛中，训练集是从同一在控过程抽取的 n_train 个独立观测（由 seed 固定）；之后所有重复都使用同一个
训练好的模型，因此 ARL 是"给定这份第一阶段数据"的条件 ARL，这也是文献中的通常做法。
所有变量先按训练集的均值、标准差标准化。单变量和多元过程都可以用（自编码器需要 p ≥ 2）。
"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from typing import Any, Dict, Optional

import numpy as np

from .. import detmath as dm
from .base import Chart, Param

EULER = 0.5772156649015329


def _common(n_train=500, n_train_hi=5000):
    return (
        Param("n_train", n_train, "训练样本量（第一阶段）", "模拟时从在控过程抽取；真实数据时为 fit 用的样本数",
              kind="int", lo=30, hi=n_train_hi),
        Param("smooth", 1.0, "时间平滑 λ（1 = 不平滑）", "对异常分做 EWMA；小于 1 时对持续的小偏移更敏感",
              lo=0.0, hi=1.0, lo_open=True),
        Param("seed", 1, "训练随机种子", "固定后结果可复现", kind="int", lo=0, hi=10**6),
    )


def _sqdist(a: np.ndarray, b: np.ndarray, b2: np.ndarray = None) -> np.ndarray:
    a2 = np.sum(a * a, axis=1)[:, None]
    b2 = np.sum(b * b, axis=1)[None, :] if b2 is None else b2[None, :]
    return np.maximum(a2 + b2 - 2.0 * a @ b.T, 0.0)


def _logsumexp(a: np.ndarray, axis: int) -> np.ndarray:
    m = np.max(a, axis=axis, keepdims=True)
    m = np.where(np.isfinite(m), m, 0.0)
    return np.squeeze(m, axis) + np.log(np.sum(np.exp(a - m), axis=axis))


TRAIN_PURPOSE = 7  # 与校准(1)/验证(2)/失控评价(3)/单路径(9)的随机流区分开
# 同一过程、同一参数只训练一次：线程安全的 LRU（最多 _TRAINED_MAX 个模型，满了删最久没用的，不再整个清空）
_TRAINED: "OrderedDict[Any, Dict[str, Any]]" = OrderedDict()
_TRAINED_LOCK = threading.Lock()
_TRAINED_MAX = 64


def _trained_get(key: Any) -> Optional[Dict[str, Any]]:
    with _TRAINED_LOCK:
        v = _TRAINED.get(key)
        if v is not None:
            _TRAINED.move_to_end(key)
        return v


def _trained_put(key: Any, state: Dict[str, Any]) -> None:
    with _TRAINED_LOCK:
        _TRAINED[key] = state
        _TRAINED.move_to_end(key)
        while len(_TRAINED) > _TRAINED_MAX:
            _TRAINED.popitem(last=False)


class MLChart(Chart):
    family = "ml"
    min_dim = 1
    chunk = 4000  # 打分时按块计算，控制内存
    # 训练前把标准化数据四舍五入到 1e-9（见 detmath.round_inputs）。按切分点分组的树模型和用 Adam 训练的网络
    # 对输入末位的差别很敏感（前者会把本来相同的取值分开，后者会一轮轮放大），所以这两类打开；其余模型不受影响，不改。
    round_inputs = False

    def __init__(self, **params: Any):
        super().__init__(**params)
        self.mu = None

    # ---- 子类实现 ----
    def _train(self, Z: np.ndarray, rng: np.random.Generator) -> None:
        raise NotImplementedError

    def _score(self, U: np.ndarray) -> np.ndarray:
        raise NotImplementedError

    def _train_scores(self, Z: np.ndarray) -> np.ndarray:
        """训练集上的异常分（近邻类方法用留一法，避免点与自身的距离为 0）。"""
        return self.score_std(Z)

    # ---- 通用 ----
    def label(self) -> str:
        """只显示改过的参数（机器学习图参数多，全列出来名字太长）。"""
        shown = [f"{p.name}={self.params[p.name]:g}" if isinstance(self.params[p.name], float)
                 else f"{p.name}={self.params[p.name]}"
                 for p in self.PARAMS if self.params[p.name] != p.default]
        return f"{self.key}({','.join(shown)})" if shown else self.key

    def input_groups(self):
        """第 j 个原始变量对应打分输入的哪几列（时间窗口模型会覆盖）。"""
        return [[j] for j in range(self.p)]

    def encode(self, Z: np.ndarray) -> np.ndarray:
        """标准化观测 → 打分输入（多数模型就是它本身）。"""
        return Z

    def score_std(self, U: np.ndarray) -> np.ndarray:
        out = np.empty(U.shape[0])
        for i in range(0, U.shape[0], self.chunk):
            out[i:i + self.chunk] = self._score(U[i:i + self.chunk])
        return out

    def series_scores(self, x) -> np.ndarray:
        """一条连续序列（原始尺度，长度 m 或 m×p）→ 每个时刻的异常分（不做时间平滑），与 step 逐点打分一致。
        逐点打分的模型就是把每行标准化后打分；带时间窗口的模型（deep_autoencoder、nn_custom）会覆盖它，
        用前面的行作窗口历史（开头不足一个窗口时和 step 一样用 0 补齐）。"""
        self._ready()
        X = np.asarray(x, dtype=float)
        X = X[:, None] if X.ndim == 1 else X
        return self.score_std((X - self.mu) / self.sd)

    @property
    def score_memory(self) -> int:
        """一个异常分用到的观测个数（时间窗口长度；逐点打分为 1）。"""
        return 1

    def fit(self, x, **_: Any) -> "MLChart":
        """用在控数据训练。x 为长度 m 的序列（单变量）或 m×p 矩阵。"""
        X = np.asarray(x, dtype=float)
        X = X[:, None] if X.ndim == 1 else X
        if X.ndim != 2 or X.shape[0] < 20 or not np.all(np.isfinite(X)):
            raise ValueError("训练数据至少需要 20 个完整观测")
        mu, sd = dm.mean_std0(X)       # 固定求和顺序：各计算机、各 numpy 版本上逐位相同
        if np.any(sd <= 0):
            raise ValueError("训练数据中有变量没有波动")
        self.mu, self.sd, self.p = mu, sd, X.shape[1]
        Z = (X - self.mu) / self.sd
        if self.round_inputs:
            Z = dm.round_inputs(Z)
        self._train(Z, np.random.default_rng(self.seed))
        s = self._train_scores(Z)
        self.z0 = float(np.mean(s))
        spread = float(np.max(s) - self.z0)
        lam = self.smooth
        # 校准搜索的初始上界：在训练集异常分上快速自助，取 ARL₀ ≈ 500 的 h（见 ml_calib.py）。
        # 上界太高时蒙特卡洛要把每条路径一直推到很晚才停，太低时会自动放大，所以取常用目标附近即可。
        from .ml_calib import quick_h_hi
        guess = quick_h_hi(s, lam, self.z0, 500.0, self.seed)
        self.h_hi = max(guess if guess is not None and guess > self.z0
                        else self.z0 + spread * math.sqrt(lam / (2 - lam)), 1e-6)
        self.train_scores = s
        self.fitted = True
        return self

    def train_on_process(self, process) -> "MLChart":
        """蒙特卡洛用：从在控过程抽一条长 n_train 的序列（AR(1) 已预热）作为第一阶段数据并训练。

        同一过程设置与同一组参数得到同一个模型，因此校准、验证与失控评价用的是同一个训练好的控制图。
        """
        from ..engine.process import ProcessState
        from ..engine.simulate import make_rng

        dim = getattr(process, "dim", 1)
        if dim < self.min_dim:
            raise ValueError(f"{self.title}需要至少 {self.min_dim} 个变量")
        key = (self.key, tuple(sorted(self.params.items())),
               tuple(sorted((k, repr(v)) for k, v in process.to_dict().items())), dim)
        hit = _trained_get(key)
        if hit is None:
            ps = ProcessState(process, 1, make_rng(self.seed, TRAIN_PURPOSE))
            X = np.stack([ps.step()[0] for _ in range(self.n_train)])
            self.fit(X)
            _trained_put(key, dict(self.__dict__))
        else:
            self.__dict__.update(hit)
        return self

    def _ready(self):
        if self.mu is None:
            raise ValueError("请先用 fit() 训练模型")

    def standardize(self, x) -> np.ndarray:
        return np.asarray(x, dtype=float)  # 标准化在 step 里用训练集的均值、标准差完成

    def statistic(self, x, standardized: bool = False) -> np.ndarray:
        self._ready()
        X = np.asarray(x, dtype=float)
        X = X[:, None] if X.ndim == 1 else X
        if X.shape[1] != self.p or not np.all(np.isfinite(X)):
            raise ValueError(f"数据须为 {self.p} 列且不能有缺失值")
        st = self.start(1)
        out = np.empty(X.shape[0])
        for t in range(1, X.shape[0] + 1):
            out[t - 1] = self.step(st, X[t - 1:t], t)[0]
        return out

    def start(self, n):
        self._ready()
        return {"z": np.full(n, self.z0)}

    def step(self, st, y, t):
        Y = y[:, None] if y.ndim == 1 else y
        s = self.score_std((Y - self.mu) / self.sd)
        if self.smooth >= 1.0:
            return s
        st["z"] = self.smooth * s + (1 - self.smooth) * st["z"]
        return st["z"]


class KNNChart(MLChart):
    key = "knn"
    title = "k 近邻距离图（kNN）"
    detects = "任意形状在控区域外的偏离"
    reference = "Sukchotrat, Kim & Tsung (2010, IIE Transactions 42:107)"
    note = "异常分为新观测到 k 个最近训练点的平均欧氏距离（标准化后）。"
    PARAMS = (Param("k", 10, "近邻数 k", kind="int", lo=1, hi=100),) + _common(200, 3000)

    def _train(self, Z, rng):
        if self.k >= Z.shape[0]:
            raise ValueError("k 须小于训练样本量")
        self.T, self.T2 = Z, np.sum(Z * Z, axis=1)

    def _knn_mean(self, d2):
        k = self.k
        part = np.partition(d2, k - 1, axis=1)[:, :k]
        return np.mean(np.sqrt(part), axis=1)

    def _score(self, U):
        return self._knn_mean(_sqdist(U, self.T, self.T2))

    def _train_scores(self, Z):
        d2 = _sqdist(Z, self.T, self.T2)
        np.fill_diagonal(d2, np.inf)
        return self._knn_mean(d2)


class KDEChart(MLChart):
    key = "kde"
    title = "核密度估计图（KDE）"
    detects = "落在低密度区域的观测"
    reference = "Parzen (1962)；Scott (1992)《Multivariate Density Estimation》"
    note = "异常分 = −ln 平均核值 = −ln[(1/m)Σ exp(−‖x−x_i‖²/(2b²))]，带宽 b = 倍数 × m^(−1/(p+4))（Scott 规则）。"
    PARAMS = (Param("bw_scale", 1.0, "核密度带宽倍数", "越小越贴合训练数据，越大越平滑", lo=0.05, hi=10.0),) + _common(200, 3000)

    def _train(self, Z, rng):
        m, p = Z.shape
        self.T, self.T2 = Z, np.sum(Z * Z, axis=1)
        self.bw = self.bw_scale * m ** (-1.0 / (p + 4))

    def _nll(self, d2, m):
        return -_logsumexp(-d2 / (2 * self.bw ** 2), axis=1) + math.log(m)

    def _score(self, U):
        return self._nll(_sqdist(U, self.T, self.T2), self.T.shape[0])

    def _train_scores(self, Z):
        d2 = _sqdist(Z, self.T, self.T2)
        np.fill_diagonal(d2, np.inf)
        return self._nll(d2, Z.shape[0] - 1)


def _c(n):
    """二叉搜索树不成功查找的平均路径长度 c(n)。"""
    n = np.asarray(n, dtype=float)
    out = np.where(n > 2, 2 * (np.log(np.maximum(n - 1, 1)) + EULER) - 2 * (n - 1) / np.maximum(n, 1), 0.0)
    return np.where(n == 2, 1.0, out)


class IsolationForestChart(MLChart):
    key = "isolation_forest"
    title = "孤立森林图（iForest）"
    detects = "容易被随机切分孤立的异常观测"
    reference = "Liu, Ting & Zhou (2008, ICDM)"
    note = "每棵树在随机子样本上随机选变量、随机选切分点；异常分 s = 2^(−E[路径长度]/c(ψ))，在 (0, 1) 之间。"
    PARAMS = (
        Param("n_trees", 100, "树的数量", kind="int", lo=10, hi=500),
        Param("subsample", 256, "每棵树的子样本量 ψ", kind="int", lo=8, hi=2048),
    ) + _common(500, 5000)
    round_inputs = True

    def _train(self, Z, rng):
        m, p = Z.shape
        psi = min(self.subsample, m)
        limit = int(math.ceil(math.log2(max(psi, 2))))
        feat, thr, left, right, size, leaf = [], [], [], [], [], []
        roots = []
        for _ in range(self.n_trees):
            idx = rng.choice(m, psi, replace=False)
            roots.append(len(feat))
            stack = [(len(feat), idx, 0)]
            for arr in (feat, thr, left, right, size, leaf):
                arr.append(0)
            while stack:
                node, rows, depth = stack.pop()
                size[node] = rows.size
                X = Z[rows]
                if depth >= limit or rows.size <= 1:
                    leaf[node] = 1
                    continue
                q = int(rng.integers(p))
                lo, hi = X[:, q].min(), X[:, q].max()
                if hi <= lo:
                    leaf[node] = 1
                    continue
                split = rng.uniform(lo, hi)
                feat[node], thr[node] = q, split
                for side, mask in ((left, X[:, q] < split), (right, X[:, q] >= split)):
                    child = len(feat)
                    for arr in (feat, thr, left, right, size, leaf):
                        arr.append(0)
                    side[node] = child
                    stack.append((child, rows[mask], depth + 1))
        feat, thr, left, leaf = np.array(feat), np.array(thr, dtype=float), np.array(left), np.array(leaf, dtype=bool)
        assert np.all(np.array(right)[~leaf] == left[~leaf] + 1)  # 右子节点紧跟左子节点
        # 叶节点指向自己且阈值为 +∞，这样遍历时无需分支：下一节点 = left + (x ≥ 阈值)
        idx = np.arange(feat.size)
        left[leaf], thr[leaf], feat[leaf] = idx[leaf], np.inf, 0
        self.feat, self.thr, self.left = feat, thr, left
        self.leaf_adj = _c(np.array(size))
        self.roots, self.limit, self.cpsi = np.array(roots), limit, float(_c(psi))

    def path_lengths(self, U: np.ndarray) -> np.ndarray:
        """每个观测在每棵树上的路径长度（含叶节点修正 c(size)），形状 n×树数。"""
        n, p = U.shape
        flat = np.ascontiguousarray(dm.round_inputs(U)).ravel()   # 与训练时一样四舍五入到 1e-9，相同的取值落到同一侧
        base = (np.arange(n) * p)[:, None]
        node = np.broadcast_to(self.roots, (n, self.roots.size)).copy()
        depth = np.zeros(node.shape)
        for _ in range(self.limit):
            nxt = self.left[node] + (flat[base + self.feat[node]] >= self.thr[node])
            moved = nxt != node
            if not moved.any():
                break
            depth += moved
            node = nxt
        return depth + self.leaf_adj[node]

    def _score(self, U):
        return 2.0 ** (-self.path_lengths(U).mean(axis=1) / self.cpsi)


class SVDDChart(MLChart):
    """SVDD（Tax & Duin 2004）控制图，同时也就是 ν-一类支持向量机（ν-OCSVM，Schölkopf et al. 2001, Neural
    Computation 13:1443）控制图，所以库里不再单列 OCSVM。

    理由：SVDD 的对偶是 max Σα_i K_ii − αᵀKα，约束 Σα_i = 1、0 ≤ α_i ≤ C；ν-OCSVM 的对偶是 min ½αᵀKα，
    约束 Σα_i = 1、0 ≤ α_i ≤ 1/(νm)（按 Σα = 1 归一化后）。高斯核的 K_ii ≡ 1 是常数，取 C = 1/(νm) 时两者是同一个
    二次规划，解 α 完全相同（Tax & Duin 2004 与 Schölkopf et al. 2001 都指出了这一点）。OCSVM 的判别值
    f(x) = Σα_i k(x, x_i) − ρ 与 SVDD 的核距离 1 − 2Σα_i k(x, x_i) + αᵀKα 只差一个单调（仿射）变换，
    校准到同一 ARL₀ 后报警完全一样。只有核对角线不是常数时（如多项式核）两者才不同，这里只用高斯核。
    """
    key = "svdd"
    title = "支持向量数据描述图（SVDD / ν-OCSVM / K 图）"
    detects = "落在在控数据最小包围超球之外的观测"
    reference = "Tax & Duin (2004, Machine Learning 54:45)；Sun & Tsung (2003, IJPR 41:2975)"
    note = ("高斯核下求包住大部分训练点的最小超球；高斯核时与 ν-一类支持向量机（OCSVM）是同一个优化问题，报警完全相同。异常分为到球心的核距离平方 "
            "1 − 2Σα_iK(x,x_i) + αᵀKα。ν 约为允许落在球外的训练点比例；核宽度为 0 时按中位数距离自动选。")
    PARAMS = (
        Param("nu", 0.05, "ν（球外训练点比例上限）", lo=0.0, hi=1.0, lo_open=True),
        Param("width", 0.0, "高斯核宽度 s（0 = 自动）", lo=0.0, hi=100.0),
        Param("max_iter", 20000, "求解最多迭代次数", kind="int", lo=100, hi=10**6),
    ) + _common(300, 2000)

    def _train(self, Z, rng):
        m = Z.shape[0]
        d2 = _sqdist(Z, Z)
        if self.width > 0:
            s = self.width
        else:
            med = float(np.median(np.sqrt(d2[np.triu_indices(m, 1)])))
            s = med / math.sqrt(2) if med > 0 else 1.0
        self.s2 = 2 * s * s
        K = np.exp(-d2 / self.s2)
        C = 1.0 / (self.nu * m)
        if C < 1.0 / m:
            raise ValueError("ν 过大")
        self.alpha, self.iters = smo_svdd(K, min(C, 1.0), self.max_iter)
        sv = self.alpha > 1e-10
        self.SV, self.a_sv = Z[sv], self.alpha[sv]
        self.const = float(self.alpha @ K @ self.alpha)
        self.SV2 = np.sum(self.SV ** 2, axis=1)

    def _score(self, U):
        k = np.exp(-_sqdist(U, self.SV, self.SV2) / self.s2)
        return np.maximum(1.0 - 2.0 * k @ self.a_sv + self.const, 0.0)


def smo_svdd(K: np.ndarray, C: float, max_iter: int):
    """求解 min αᵀKα，约束 Σα = 1、0 ≤ α ≤ C（SVDD 对偶，核对角线为常数时）。

    每次选违反 KKT 条件最严重的一对 (i, j)，把权重从 j 移到 i，步长解析求出后截断到可行域。
    """
    m = K.shape[0]
    alpha = np.zeros(m)
    full = int(math.floor(1.0 / C + 1e-12))
    alpha[:full] = C
    if full < m:
        alpha[full] = 1.0 - full * C
    g = 2.0 * K @ alpha
    diag = np.diag(K)
    it = 0
    for it in range(1, max_iter + 1):
        up = alpha < C - 1e-12
        down = alpha > 1e-12
        i = int(np.argmin(np.where(up, g, np.inf)))
        j = int(np.argmax(np.where(down, g, -np.inf)))
        gap = g[j] - g[i]
        if gap < 1e-8:
            break
        curv = diag[i] + diag[j] - 2.0 * K[i, j]
        t = gap / (2.0 * curv) if curv > 1e-12 else np.inf
        t = min(t, C - alpha[i], alpha[j])
        alpha[i] += t
        alpha[j] -= t
        g += 2.0 * t * (K[:, i] - K[:, j])
    return alpha, it


class AutoencoderChart(MLChart):
    key = "autoencoder"
    min_dim = 2
    title = "自编码器重构误差图"
    detects = "破坏变量间（非线性）关系的偏离"
    reference = "Kramer (1991, AIChE Journal 37:233)；Zhang, Ma & Zhang (2020) 综述"
    note = ("单隐层瓶颈网络 x → tanh(W₁x+b₁) → W₂h+b₂，用 Adam 全批训练最小化重构误差；"
            "异常分为标准化空间中的重构误差平方和。需要至少 2 个变量。")
    PARAMS = (
        Param("bottleneck", 0, "瓶颈宽度（0 = 自动取 p 的一半）", kind="int", lo=0, hi=50),
        Param("epochs", 1500, "训练轮数", kind="int", lo=50, hi=20000),
        Param("lr", 0.01, "学习率", lo=0.0, hi=1.0, lo_open=True),
        Param("weight_decay", 1e-4, "权重衰减（L2）", lo=0.0, hi=1.0),
    ) + _common(500, 5000)
    round_inputs = True

    def _forward(self, U, exact: bool = False):
        """exact = True（训练时）用与计算机无关的矩阵乘和 tanh（spc_lab/detmath.py），打分时用快速的矩阵乘。"""
        if exact:
            H = dm.tanh(dm.mm(U, self.W1) + self.b1)
            return H, dm.mm(H, self.W2) + self.b2
        H = np.tanh(U @ self.W1 + self.b1)
        return H, H @ self.W2 + self.b2

    def _train(self, Z, rng):
        m, p = Z.shape
        if p < 2:
            raise ValueError("自编码器需要至少 2 个变量")
        q = self.bottleneck or max(1, p // 2)
        if q >= p:
            raise ValueError("瓶颈宽度须小于变量个数，否则会直接复制输入")
        # 初始权重四舍五入到 1e-12：正态随机数的极少数尾部取值要用数学库的对数，各计算机末位可能不同
        params = [dm.round_inputs(rng.normal(0, 1 / math.sqrt(p), (p, q)), 12), np.zeros(q),
                  dm.round_inputs(rng.normal(0, 1 / math.sqrt(q), (q, p)), 12), np.zeros(p)]
        self.W1, self.b1, self.W2, self.b2 = params
        mom = [np.zeros_like(w) for w in params]
        vel = [np.zeros_like(w) for w in params]
        b1, b2, eps = 0.9, 0.999, 1e-8
        b1t, b2t = 1.0, 1.0      # β^轮数 用连乘（与计算机无关），不用幂函数
        self.loss = []
        for ep in range(1, self.epochs + 1):
            loss, grads = self.loss_and_grads(Z, exact=True)
            self.loss.append(loss)
            b1t, b2t = b1t * b1, b2t * b2
            for k, (w, gr) in enumerate(zip(params, grads)):
                mom[k] = b1 * mom[k] + (1 - b1) * gr
                vel[k] = b2 * vel[k] + (1 - b2) * gr * gr
                w -= self.lr * (mom[k] / (1 - b1t)) / (np.sqrt(vel[k] / (1 - b2t)) + eps)

    def loss_and_grads(self, Z: np.ndarray, exact: bool = False):
        """目标函数 L = mean‖x̂ − x‖² + (wd/2)(‖W₁‖² + ‖W₂‖²) 及其对 (W₁, b₁, W₂, b₂) 的梯度。
        exact = True（训练时）：矩阵乘、tanh 用与计算机无关的实现。"""
        m = Z.shape[0]
        H, out = self._forward(Z, exact)
        R = out - Z
        wd = self.weight_decay
        loss = float(np.mean(np.sum(R * R, axis=1)) + 0.5 * wd * (np.sum(self.W1 ** 2) + np.sum(self.W2 ** 2)))
        dOut = 2 * R / m
        if exact:
            gW2, gb2 = dm.mm_tn(H, dOut), dOut.sum(axis=0)
            dH = dm.mm(dOut, self.W2.T) * (1 - H * H)
            gW1, gb1 = dm.mm_tn(Z, dH), dH.sum(axis=0)
            return loss, [gW1 + wd * self.W1, gb1, gW2 + wd * self.W2, gb2]
        gW2, gb2 = H.T @ dOut, dOut.sum(axis=0)
        dH = dOut @ self.W2.T * (1 - H * H)
        gW1, gb1 = Z.T @ dH, dH.sum(axis=0)
        return loss, [gW1 + wd * self.W1, gb1, gW2 + wd * self.W2, gb2]

    def _score(self, U):
        _, out = self._forward(U)
        return np.sum((out - U) ** 2, axis=1)


ML = (KNNChart, KDEChart, IsolationForestChart, SVDDChart, AutoencoderChart)
