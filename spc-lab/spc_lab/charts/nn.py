"""自定义神经网络控制图 nn_custom：网络结构由“神经网络结构”页的编辑器给出（或选一个模板）。

网络和训练在 spc_lab.studio.nnarch（纯 numpy）；这里把它包装成控制图库的 MLChart，于是和其他机器学习图一样：
第一阶段在控数据训练 → 监控统计量（重构误差或一步预测残差的标准化平方和，可再 EWMA 平滑）→ 按目标 ARL₀
校准控制限，在“模拟与 ARL”“ARL 校准与扫描”“多图对比”里使用。

参数 arch 是网络结构的 JSON 文本（留空时用 template 指定的模板）。蒙特卡洛时训练集是从在控过程抽取的
n_train 个观测（由 seed 固定），所有重复共用同一个训练好的网络，ARL 是“给定这份第一阶段数据”的条件 ARL。
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict

import numpy as np

from ..studio import nnarch
from .base import Param
from .ml import MLChart, _common

ARCH_PARAM = {"name": "arch", "default": "", "label": "网络结构（JSON；留空用模板）",
              "help": "在“神经网络结构”页编辑后点“送到模拟页比较”会自动填好", "kind": "text",
              "lo": None, "hi": None, "lo_open": False, "choices": []}


class NNCustomChart(MLChart):
    key = "nn_custom"
    min_dim = 1
    title = "自定义神经网络控制图（结构编辑器）"
    detects = "随网络结构而定：自编码器针对变量间 / 前后时刻关系的破坏，一步预测针对动态（自相关）结构的变化"
    reference = ("Kingma & Ba (2015, ICLR) Adam；He et al. (2016, CVPR) 残差连接；Ioffe & Szegedy (2015) 批归一化；"
                 "Hochreiter & Schmidhuber (1997) LSTM；Kramer (1991) 自编码器监控")
    note = ("网络结构在“神经网络结构”页编辑（全连接、激活、Dropout、批归一化、一维卷积、LSTM、摊平、残差连接）。"
            "自编码器的统计量 = 窗口重构误差的标准化平方和的平均；一步预测 = 预测残差的标准化平方和的平均；在控时约为 1。")
    PARAMS = (
        Param("template", "mlp_ae", "网络模板（arch 留空时用）", kind="choice", choices=tuple(nnarch.TEMPLATES)),
        Param("epochs", 60, "最多训练轮数", kind="int", lo=1, hi=2000),
        Param("lr", 0.003, "学习率", lo=0.0, hi=1.0, lo_open=True),
        Param("batch", 64, "小批量大小", kind="int", lo=4, hi=1024),
        Param("patience", 10, "早停耐心（轮）", kind="int", lo=1, hi=500),
        Param("weight_decay", 1e-4, "权重衰减（L2）", lo=0.0, hi=1.0),
    ) + _common(600, 5000)

    round_inputs = True     # 训练前把标准化数据四舍五入到 1e-9（见 spc_lab/detmath.py），各计算机上训练出同样的网络

    def __init__(self, **params: Any):
        raw = params.pop("arch", "") or ""
        super().__init__(**params)
        try:
            arch = nnarch.canonical(raw) if str(raw).strip() else ""
        except nnarch.NNArchError as e:
            raise ValueError(str(e))
        self.params["arch"] = arch
        self.spec = nnarch.normalize(arch) if arch else nnarch.template_arch(self.template)

    def describe(self) -> Dict[str, Any]:
        d = super().describe()
        d["params"].append(dict(ARCH_PARAM))
        return d

    def label(self) -> str:
        shown = []
        for p in self.PARAMS:
            v = self.params[p.name]
            if v == p.default or (p.name == "template" and self.params["arch"]):
                continue
            shown.append(f"{p.name}={v:g}" if isinstance(v, float) else f"{p.name}={v}")
        if self.params["arch"]:
            shown.insert(0, "arch=" + hashlib.sha1(self.params["arch"].encode("utf-8")).hexdigest()[:6])
        return f"{self.key}({','.join(shown)})" if shown else self.key

    def _train(self, Z, rng):
        p = Z.shape[1]
        info = nnarch.infer(self.spec, p)
        if info["errors"]:
            raise ValueError("网络结构有问题：" + "；".join(info["errors"]))
        self.nnmon = nnarch.NNMonitor(self.spec, p, self.seed)
        self.nnmon.fit(Z, epochs=self.epochs, lr=self.lr, batch=self.batch, weight_decay=self.weight_decay,
                       patience=self.patience)
        self.train_info = self.nnmon.train_info
        self.buf_len = self.nnmon.buf_len

    def _train_scores(self, Z):
        return self.nnmon.train_scores

    def _score(self, U):
        return self.nnmon.score_buffers(U)

    def start(self, n):
        st = super().start(n)
        st["buf"] = np.zeros((n, self.buf_len, self.p))   # 开头不足一个窗口时用在控均值（标准化后为 0）补齐
        return st

    def step(self, st, y, t):
        Y = y[:, None] if y.ndim == 1 else y
        U = (Y - self.mu) / self.sd
        buf = st["buf"]
        if self.buf_len > 1:
            buf[:, :-1] = buf[:, 1:]
        buf[:, -1] = U
        s = self.score_std(buf)
        if self.smooth >= 1.0:
            return s
        st["z"] = self.smooth * s + (1 - self.smooth) * st["z"]
        return st["z"]

    @property
    def score_memory(self) -> int:
        return int(self.buf_len)

    def series_scores(self, x) -> np.ndarray:
        self._ready()
        return self.score_std(self.buffers(x))

    def buffers(self, x) -> np.ndarray:
        """整条序列（原始尺度，m×p 或长度 m）→ 每个时刻的输入缓冲区（与 step 一致，开头用 0 补齐），形状 (m, buf_len, p)。"""
        X = np.asarray(x, dtype=float)
        X = X[:, None] if X.ndim == 1 else X
        U = (X - self.mu) / self.sd
        pad = np.vstack([np.zeros((self.buf_len - 1, self.p)), U])
        idx = np.arange(self.buf_len)[None, :] + np.arange(U.shape[0])[:, None]
        return pad[idx]


NN = (NNCustomChart,)
