"""神经网络结构编辑器的计算部分：一个只用 numpy 的小型深度学习引擎，专门做 SPC 监控。

网络结构用一段 JSON 描述（网页上的结构编辑器生成，也可以手写）：

    {"task": "autoencoder" | "predictor",      # 自编码器（重构误差）或一步预测（预测残差）
     "window": 8,                               # 输入是最近 window 个时刻的观测，形状 (window, p)
     "layers": [{"id": "L1", "type": "dense", "units": 16}, {"id": "L2", "type": "activation", "fn": "tanh"}, ...],
     "residuals": [{"from": "L2", "to": "L4"}]} # 残差（跳跃）连接：把 from 的输出加到 to 的输出上

层的种类
  dense       全连接层（对序列输入按时刻分别作用、权重共享，和 Keras 的 Dense 一样作用在最后一维）
  activation  激活函数 relu / tanh / sigmoid / gelu（GELU 用 tanh 近似，Hendrycks & Gimpel 2016）
  dropout     随机失活（训练时按比例置零并放大，监控时不起作用；Srivastava et al. 2014）
  batchnorm   批归一化（训练时用小批量的均值方差，监控时用滑动平均；Ioffe & Szegedy 2015）
  conv1d      一维卷积（沿时间方向滑动的卷积核，padding = same / valid）
  lstm        长短期记忆网络（Hochreiter & Schmidhuber 1997；遗忘门偏置初始化为 1，Jozefowicz et al. 2015）
  flatten     把 (时刻, 通道) 摊平成一个向量
残差连接见 He, Zhang, Ren & Sun (2016, CVPR)。最后的输出层由程序自动加上（线性层），保证输出形状和任务一致。

监控统计量（Phase I 训练、Phase II 监控）
  autoencoder：窗口重构误差 r = x̂ − x，统计量 = mean_j r_j² / v_j（v_j 为训练集上第 j 个输出的平均平方误差），
               在控时约为 1；对应 Kramer (1991) 的非线性 PCA 与 SPE 思路。
  predictor：  用前 window 个时刻预测当前观测，统计量 = mean_j e_j² / v_j（预测残差的标准化平方和），
               即“残差图”的神经网络版本（Montgomery & Mastrangelo 1991 的残差控制图思想）。
可选再做 EWMA 平滑。控制限 h 和库里其他控制图一样按目标 ARL₀ 校准（charts/nn.py 把它登记为 nn_custom）。

训练：小批量 Adam（Kingma & Ba 2015），留 20% 验证并早停（取验证损失最低时的参数），L2 权重衰减；
同一个随机种子得到完全相同的网络（初始化、打乱顺序、dropout 掩码都由种子决定）。
"""
from __future__ import annotations

import json
import math
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .. import detmath as _dm

TASKS = ("autoencoder", "predictor")
LAYER_TYPES = ("dense", "activation", "dropout", "batchnorm", "conv1d", "lstm", "flatten")
ACTS = ("relu", "tanh", "sigmoid", "gelu")
LIMITS = {"layers": 24, "window": 64, "units": 256, "filters": 64, "kernel": 15, "hidden": 64, "lstm_layers": 3,
          "params": 60_000, "residuals": 16, "p": 20, "macs": 400_000}
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,15}$")
BN_EPS, BN_MOM = 1e-5, 0.9


class NNArchError(ValueError):
    """网络结构不合法（中文说明，直接显示给用户）。"""


# ====================================================================== 结构：读入、检查、推形状
def _range_text(lo, hi) -> str:
    from .api import range_text   # 延迟导入，避免循环引用
    return range_text(lo, hi)


def _int(v: Any, name: str, lo: int, hi: int, where: str) -> int:
    try:
        x = int(v)
        if float(v) != x:
            raise ValueError
    except (TypeError, ValueError):
        raise NNArchError(f"{where}：{name} 须为整数")
    if not lo <= x <= hi:
        raise NNArchError(f"{where}：{name} {_range_text(lo, hi)}")
    return x


def _float(v: Any, name: str, lo: float, hi: float, where: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise NNArchError(f"{where}：{name} 须为数字")
    if not (math.isfinite(x) and lo <= x <= hi):
        raise NNArchError(f"{where}：{name} {_range_text(lo, hi)}")
    return x


def normalize(arch: Any) -> Dict[str, Any]:
    """检查并整理结构 JSON（接受 dict 或 JSON 字符串），返回只含已知字段、取值合法的结构。"""
    if isinstance(arch, str):
        s = arch.strip()
        if not s:
            raise NNArchError("网络结构是空的")
        if len(s) > 20000:
            raise NNArchError("网络结构太长")
        try:
            arch = json.loads(s)
        except json.JSONDecodeError as e:
            raise NNArchError(f"网络结构不是合法的 JSON（第 {e.lineno} 行第 {e.colno} 个字符附近有格式错误）")
    if not isinstance(arch, dict):
        raise NNArchError("网络结构须为 JSON 对象")
    task = arch.get("task", "autoencoder")
    if task not in TASKS:
        raise NNArchError("任务须为 autoencoder（自编码器）或 predictor（一步预测）")
    window = _int(arch.get("window", 8), "时间窗口 window", 1, LIMITS["window"], "网络")
    layers_in = arch.get("layers")
    if not isinstance(layers_in, list):
        raise NNArchError("layers 须为列表")
    if len(layers_in) > LIMITS["layers"]:
        raise NNArchError(f"层数太多（上限 {LIMITS['layers']} 层）")
    layers, ids = [], set()
    for k, L in enumerate(layers_in):
        where = f"第 {k + 1} 层"
        if not isinstance(L, dict):
            raise NNArchError(f"{where}格式不对")
        t = L.get("type")
        if t not in LAYER_TYPES:
            raise NNArchError(f"{where}：不认识的层类型 {t!r}（可用：{', '.join(LAYER_TYPES)}）")
        lid = str(L.get("id") or f"L{k + 1}")
        if not ID_RE.match(lid) or lid == "input":
            raise NNArchError(f"{where}：编号 {lid!r} 不合法（字母开头，字母数字下划线，最多 16 个字符）")
        if lid in ids:
            raise NNArchError(f"{where}：编号 {lid} 重复")
        ids.add(lid)
        d: Dict[str, Any] = {"id": lid, "type": t}
        if t == "dense":
            d["units"] = _int(L.get("units", 16), "神经元个数 units", 1, LIMITS["units"], where)
        elif t == "activation":
            fn = L.get("fn", "relu")
            if fn not in ACTS:
                raise NNArchError(f"{where}：激活函数须为 {', '.join(ACTS)} 之一")
            d["fn"] = fn
        elif t == "dropout":
            d["rate"] = _float(L.get("rate", 0.1), "失活比例 rate", 0.0, 0.9, where)
        elif t == "conv1d":
            d["filters"] = _int(L.get("filters", 8), "卷积核个数 filters", 1, LIMITS["filters"], where)
            d["kernel"] = _int(L.get("kernel", 3), "卷积核宽度 kernel", 1, LIMITS["kernel"], where)
            pad = L.get("padding", "same")
            if pad not in ("same", "valid"):
                raise NNArchError(f"{where}：padding 须为 same 或 valid")
            d["padding"] = pad
        elif t == "lstm":
            d["units"] = _int(L.get("units", 16), "隐状态维数 units", 1, LIMITS["hidden"], where)
            d["return_sequences"] = bool(L.get("return_sequences", False))
        layers.append(d)
    res_in = arch.get("residuals") or []
    if not isinstance(res_in, list):
        raise NNArchError("residuals 须为列表")
    if len(res_in) > LIMITS["residuals"]:
        raise NNArchError(f"残差连接太多（上限 {LIMITS['residuals']} 条）")
    order = {"input": 0, **{L["id"]: k + 1 for k, L in enumerate(layers)}}
    res, seen = [], set()
    for k, r in enumerate(res_in):
        if not isinstance(r, dict) or r.get("from") not in order or r.get("to") not in order:
            raise NNArchError(f"第 {k + 1} 条残差连接的起点或终点不存在")
        a, b = str(r["from"]), str(r["to"])
        if b == "input" or order[a] >= order[b]:
            raise NNArchError(f"残差连接 {a} → {b} 须从前面的层连到后面的层")
        if (a, b) in seen:
            raise NNArchError(f"残差连接 {a} → {b} 重复")
        seen.add((a, b))
        res.append({"from": a, "to": b})
    return {"version": 1, "task": task, "window": window, "layers": layers, "residuals": res}


def canonical(arch: Any) -> str:
    """结构的规范 JSON 文本（键排序、无空格），用作控制图参数和缓存键。"""
    return json.dumps(normalize(arch), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _shape_txt(s: Optional[Tuple[int, ...]]) -> str:
    if s is None:
        return "?"
    return "(" + ", ".join(str(v) for v in s) + ")"


def _head_spec(task: str, shape: Tuple[int, ...], window: int, p: int) -> Dict[str, Any]:
    """自动加的输出层：自编码器还原成 (window, p)，一步预测输出 p 个数。"""
    if task == "autoencoder":
        if len(shape) == 2 and shape[0] == window:
            return {"flatten": False, "in": shape[1], "out": p, "out_shape": (window, p), "reshape": False}
        flat = int(np.prod(shape))
        return {"flatten": len(shape) == 2, "in": flat, "out": window * p, "out_shape": (window, p), "reshape": True}
    flat = int(np.prod(shape))
    return {"flatten": len(shape) == 2, "in": flat, "out": p, "out_shape": (p,), "reshape": False}


EXPLAIN = {
    "dense": ("全连接层：每个输出是全部输入的加权和加偏置，学习变量之间的线性组合。",
              "Fully connected layer: each output is a weighted sum of all inputs plus a bias, learning linear combinations."),
    "dense_seq": ("全连接层（逐时刻）：在窗口的每个时刻上做同一个线性变换，权重在时刻之间共享。",
                  "Fully connected layer (per time step): the same linear map is applied at every time step, weights shared across time."),
    "relu": ("ReLU 激活：负数变 0、正数不变，让网络能表示非线性关系；深层网络里梯度不容易消失。",
             "ReLU activation: negatives become 0, positives pass, so the network can model non-linear relations; gradients vanish less in deep nets."),
    "tanh": ("tanh 激活：把数压到 (−1, 1)，平滑、以 0 为中心，适合小网络和自编码器。",
             "tanh activation: squashes values into (−1, 1); smooth and zero-centred, good for small nets and autoencoders."),
    "sigmoid": ("sigmoid 激活：把数压到 (0, 1)，像一个“开关”；层数多时梯度容易变小。",
                "sigmoid activation: squashes into (0, 1) like a soft switch; gradients shrink in deep stacks."),
    "gelu": ("GELU 激活：平滑版的 ReLU（按正态分布概率给输入加权），Transformer 常用。",
             "GELU activation: a smooth ReLU that weights inputs by a Gaussian probability; common in Transformers."),
    "dropout": ("Dropout：训练时随机让一部分神经元输出为 0，防止过拟合；监控时不起作用。",
                "Dropout: randomly zeroes some units during training to prevent overfitting; inactive during monitoring."),
    "batchnorm": ("批归一化：把每个特征减均值、除标准差再缩放平移，训练更稳定；监控时用训练期间的滑动平均。",
                  "Batch normalisation: centres and scales each feature, then rescales; stabilises training; uses running averages when monitoring."),
    "conv1d": ("一维卷积：一个宽为 k 的小窗口沿时间滑动，提取局部的形状特征（上升、跳变、周期）。",
               "1-D convolution: a width-k kernel slides along time and extracts local patterns (ramps, jumps, cycles)."),
    "lstm": ("LSTM：按时间顺序读窗口，用门控记忆保存过去的信息，适合自相关和动态过程。",
             "LSTM: reads the window in time order and keeps a gated memory of the past; suits autocorrelated, dynamic processes."),
    "lstm_seq": ("LSTM（输出整段序列）：每个时刻都输出隐状态，可以再接卷积、LSTM 或逐时刻全连接。",
                 "LSTM (returns the whole sequence): outputs a hidden state at every step, so conv, LSTM or per-step dense can follow."),
    "flatten": ("摊平：把 (时刻 × 通道) 的表格排成一个长向量，后面接全连接层。",
                "Flatten: lays the (time × channel) table out as one long vector for the dense layers that follow."),
    "input": ("输入：最近 {w} 个时刻、{p} 个变量的观测（用第一阶段的均值、标准差标准化）。",
              "Input: the last {w} time steps of {p} variable(s), standardised with the Phase I mean and SD."),
    "input_pred": ("输入：当前时刻之前的 {w} 个时刻、{p} 个变量的观测（标准化）。",
                   "Input: the {w} time steps before the current one, {p} variable(s), standardised."),
    "head_ae": ("输出层（自动）：线性层，把特征还原成输入的形状 ({w}, {p})；重构误差就是监控统计量。",
                "Output layer (automatic): a linear layer that maps back to the input shape ({w}, {p}); the reconstruction error is the monitoring statistic."),
    "head_pred": ("输出层（自动）：线性层，输出对当前 {p} 个变量的预测；预测残差就是监控统计量。",
                  "Output layer (automatic): a linear layer predicting the current {p} variable(s); the prediction residual is the monitoring statistic."),
}


def _explain(key: str, lang: str, **kw: Any) -> str:
    zh, en = EXPLAIN[key]
    return (en if lang == "en" else zh).format(**kw)


def infer(arch: Any, p: int = 1, lang: str = "zh") -> Dict[str, Any]:
    """推出每一层的输入输出形状、参数个数和计算量，并检查残差连接两端形状是否一致。

    返回 {arch, layers:[{id,type,in_shape,out_shape,params,macs,explain,label}], head, input_shape, output_shape,
    total_params, macs, errors, warnings}。结构本身读不懂时抛 NNArchError；形状不对时放进 errors（仍返回能推出的部分）。"""
    a = normalize(arch)
    p = int(p)
    if not 1 <= p <= LIMITS["p"]:
        raise NNArchError(f"变量个数须在 1–{LIMITS['p']} 之间")
    T, task = a["window"], a["task"]
    shape: Optional[Tuple[int, ...]] = (T, p)
    out_shapes: Dict[str, Optional[Tuple[int, ...]]] = {"input": shape}
    into: Dict[str, List[str]] = {}
    for r in a["residuals"]:
        into.setdefault(r["to"], []).append(r["from"])
    rows, errors, warnings = [], [], []
    total, macs, n_lstm = 0, 0, 0
    for k, L in enumerate(a["layers"]):
        t, where = L["type"], f"第 {k + 1} 层（{L['id']}）"
        ins = shape
        n_par = n_mac = 0
        out: Optional[Tuple[int, ...]] = None
        key = t
        if ins is not None:
            seq = len(ins) == 2
            C = ins[-1]
            if t == "dense":
                n_par = C * L["units"] + L["units"]
                n_mac = (ins[0] if seq else 1) * C * L["units"]
                out = ins[:-1] + (L["units"],)
                key = "dense_seq" if seq else "dense"
            elif t in ("activation", "dropout"):
                out = ins
                key = L["fn"] if t == "activation" else "dropout"
            elif t == "batchnorm":
                n_par = 2 * C
                out = ins
            elif t == "flatten":
                out = (int(np.prod(ins)),)
                if not seq:
                    warnings.append(f"{where}：输入已经是向量，摊平不起作用")
            elif t == "conv1d":
                if not seq:
                    errors.append(f"{where}：一维卷积需要 (时刻, 通道) 形状的输入，前面不能先摊平或接只输出最后时刻的 LSTM")
                elif L["padding"] == "valid" and L["kernel"] > ins[0]:
                    errors.append(f"{where}：卷积核宽度 {L['kernel']} 大于当前时刻数 {ins[0]}（改小卷积核或用 same 填充）")
                else:
                    Tn = ins[0] if L["padding"] == "same" else ins[0] - L["kernel"] + 1
                    n_par = L["kernel"] * C * L["filters"] + L["filters"]
                    n_mac = Tn * L["kernel"] * C * L["filters"]
                    out = (Tn, L["filters"])
            elif t == "lstm":
                n_lstm += 1
                if not seq:
                    errors.append(f"{where}：LSTM 需要 (时刻, 通道) 形状的输入，前面不能先摊平")
                else:
                    H = L["units"]
                    n_par = 4 * H * (C + H) + 4 * H
                    n_mac = ins[0] * 4 * H * (C + H)
                    out = (ins[0], H) if L["return_sequences"] else (H,)
                    key = "lstm_seq" if L["return_sequences"] else "lstm"
        for src in into.get(L["id"], []):
            s_src = out_shapes.get(src)
            if out is not None and s_src is not None and s_src != out:
                errors.append(f"残差连接 {src} → {L['id']}：两端形状不同 {_shape_txt(s_src)} 和 {_shape_txt(out)}，不能相加"
                              "（残差两端的时刻数和通道数必须一样）")
        total += n_par
        macs += n_mac
        out_shapes[L["id"]] = out
        rows.append({"index": k + 1, "id": L["id"], "type": t, "spec": L, "in_shape": list(ins) if ins else None,
                     "out_shape": list(out) if out else None, "params": n_par, "macs": n_mac,
                     "residual_from": into.get(L["id"], []), "explain": _explain(key, lang)})
        shape = out
    if n_lstm > LIMITS["lstm_layers"]:
        errors.append(f"LSTM 层太多（上限 {LIMITS['lstm_layers']} 层；纯 numpy 训练按时刻循环，层多了很慢）")
    head = None
    if shape is not None:
        hs = _head_spec(task, shape, T, p)
        n_par = hs["in"] * hs["out"] + hs["out"]
        n_mac = (T if (task == "autoencoder" and not hs["reshape"]) else 1) * hs["in"] * hs["out"]
        total += n_par
        macs += n_mac
        head = {"id": "head", "type": "head", "in_shape": list(shape), "out_shape": list(hs["out_shape"]), "params": n_par,
                "macs": n_mac, "flatten": hs["flatten"], "reshape": hs["reshape"],
                "explain": _explain("head_ae" if task == "autoencoder" else "head_pred", lang, w=T, p=p)}
    if total > LIMITS["params"]:
        errors.append(f"参数太多：{total:,} 个（上限 {LIMITS['params']:,}；纯 numpy 训练，参数多了训练会很慢，也容易过拟合）")
    if macs > LIMITS["macs"]:
        errors.append(f"每个样本的计算量太大：约 {macs:,} 次乘加（上限 {LIMITS['macs']:,}）；请减小宽度、卷积核数或时间窗口")
    if task == "predictor" and T < 1:
        errors.append("一步预测至少要用 1 个过去时刻")
    return {"arch": a, "p": p, "input_shape": [T, p], "output_shape": head["out_shape"] if head else None,
            "layers": rows, "head": head, "total_params": total, "macs": macs, "errors": errors, "warnings": warnings,
            "input_explain": _explain("input" if task == "autoencoder" else "input_pred", lang, w=T, p=p)}


# ====================================================================== 规则建议（不用 AI）
def suggestions(info: Dict[str, Any], n_train: Optional[int] = None, lang: str = "zh") -> List[Dict[str, str]]:
    """按经验规则给出改进建议。每条 {level: warn | info, text}。依据写在文字里，便于写进论文的方法一节。"""
    en = lang == "en"
    a, p = info["arch"], info["p"]
    T = a["window"]
    L = a["layers"]
    types = [x["type"] for x in L]
    out: List[Dict[str, str]] = []

    def add(level, zh, en_):
        out.append({"level": level, "text": en_ if en else zh})
    weights = [x for x in L if x["type"] in ("dense", "conv1d", "lstm")]
    acts = [x for x in L if x["type"] == "activation"]
    n_res = len(a["residuals"])
    if not acts and not any(t == "lstm" for t in types):
        add("warn", "整个网络没有激活函数，是线性的：自编码器相当于 PCA，预测器相当于线性 AR 模型。加 ReLU 或 tanh 才能学非线性关系。",
            "The network has no activation and is linear: the autoencoder is PCA and the predictor a linear AR model. Add ReLU or tanh for non-linear structure.")
    for i in range(len(L) - 1):
        if L[i]["type"] == "dense" and L[i + 1]["type"] == "dense":
            add("info", f"{L[i]['id']} 和 {L[i + 1]['id']} 两个全连接层之间没有激活函数，合起来等价于一个线性层。",
                f"{L[i]['id']} and {L[i + 1]['id']} are consecutive dense layers without an activation; together they are one linear map.")
            break
    if len(weights) >= 5 and "batchnorm" not in types and n_res == 0:
        add("warn", f"网络较深（{len(weights)} 个带权重的层），但没有批归一化或残差连接，训练可能不稳定、梯度变小。"
                    "建议在中间加批归一化，或把相同形状的层用残差连接起来（He et al. 2016）。",
            f"The network is deep ({len(weights)} weight layers) without batch norm or residual connections; training may be unstable. "
            "Add batch normalisation or residual connections between equal-shape layers (He et al. 2016).")
    sig = sum(1 for x in acts if x["fn"] in ("sigmoid", "tanh"))
    if sig >= 4:
        add("info", "连续很多层 sigmoid / tanh 容易梯度消失，深层部分可以换成 ReLU 或 GELU。",
            "Many sigmoid / tanh layers in a row tend to make gradients vanish; consider ReLU or GELU in the deep part.")
    if info["errors"]:
        return out
    if n_train:
        n_win = max(1, int(n_train) - T + (1 if a["task"] == "autoencoder" else 0))
        d_out = (T * p) if a["task"] == "autoencoder" else p
        n_tgt = n_win * d_out          # 训练目标里的数值个数（窗口数 × 每个窗口的输出个数）
        if info["total_params"] > 2 * n_tgt:
            add("warn", f"参数个数（{info['total_params']:,}）是训练目标数值个数（约 {n_tgt:,} = {n_win:,} 个窗口 × {d_out}）的两倍以上，"
                        "很容易过拟合：在控数据也会被“背下来”，监控时误报偏多。可减小宽度、加 Dropout / 权重衰减，或增加第一阶段样本。",
                f"The parameter count ({info['total_params']:,}) is more than twice the number of training targets (about {n_tgt:,} = "
                f"{n_win:,} windows × {d_out}); the net may memorise Phase I and false-alarm in Phase II. Shrink it, add dropout / "
                "weight decay, or use more Phase I data.")
        elif info["total_params"] > n_tgt:
            add("info", f"参数（{info['total_params']:,}）多于训练目标数值个数（约 {n_tgt:,}），请保留早停和权重衰减，"
                        "并看验证损失是否明显高于训练损失。",
                f"Parameters ({info['total_params']:,}) exceed the training targets (about {n_tgt:,}); keep early stopping and "
                "weight decay and check that validation loss stays close to training loss.")
    if a["task"] == "autoencoder":
        d_in = T * p
        widths = []
        for r in info["layers"]:
            if r["type"] in ("dense", "conv1d", "lstm") and r["out_shape"]:
                widths.append(int(np.prod(r["out_shape"])))
        if d_in < 2:
            add("warn", "自编码器的输入只有 1 个数（1 个变量、窗口 1），没有可压缩的结构：把时间窗口设为 4 以上，或改用一步预测。",
                "The autoencoder input is a single number (1 variable, window 1) with nothing to compress: use a window of 4+ or the predictor task.")
        elif not widths or min(widths) >= d_in:
            add("warn", f"没有瓶颈：最窄处（{min(widths) if widths else d_in}）不小于输入维数 {d_in}，自编码器可能学成“原样复制”，"
                        "对偏移不敏感。中间放一个比输入窄的层。",
                f"No bottleneck: the narrowest layer ({min(widths) if widths else d_in}) is not smaller than the input size {d_in}; "
                "the autoencoder may learn the identity and miss shifts. Put a narrower layer in the middle.")
        if n_res and any(r["from"] == "input" for r in a["residuals"]):
            add("warn", "自编码器里从输入直接连到后面的残差连接会让输出“抄”输入，重构误差变小、对偏移不敏感。",
                "A residual from the input in an autoencoder lets the output copy the input, shrinking the error and hiding shifts.")
    else:
        if T < 3 and "lstm" in types:
            add("info", "LSTM 的时间窗口只有 1–2 个时刻，记忆作用发挥不出来；窗口 8–20 更合适。",
                "An LSTM with a window of 1–2 steps has little to remember; 8–20 is more typical.")
    for x in L:
        if x["type"] == "batchnorm":
            add("info", "批归一化依赖小批量的统计量：小批量大小建议不少于 32；训练集很小时可改用更少的层。",
                "Batch norm relies on mini-batch statistics: use a batch size of 32 or more; with little data prefer fewer layers.")
            break
    if L and L[-1]["type"] == "dropout":
        add("info", "最后一层是 Dropout，直接接输出层；通常把 Dropout 放在中间的隐层后面效果更好。",
            "The last layer is dropout feeding the output; dropout usually works better after hidden layers.")
    for x in L:
        if x["type"] == "conv1d" and x["kernel"] >= T and T > 1:
            add("info", f"{x['id']} 的卷积核宽度（{x['kernel']}）不小于时间窗口（{T}），等于看整个窗口，局部特征的意义不大。",
                f"{x['id']} has a kernel ({x['kernel']}) as wide as the window ({T}); it sees the whole window, so local features add little.")
            break
    if "lstm" in types and T > 32:
        add("info", "LSTM 的时间窗口较长，纯 numpy 训练按时刻循环，会比较慢。",
            "The LSTM window is long; the numpy implementation loops over time steps and will be slow.")
    if not out:
        add("info", "结构合理，没有发现明显问题。训练后看验证损失是否和训练损失接近（差太多说明过拟合）。",
            "The structure looks reasonable. After training, check that validation loss tracks training loss (a large gap means overfitting).")
    return out


# ====================================================================== 模板
def _L(i, t, **kw):
    return {"id": f"L{i}", "type": t, **kw}


TEMPLATES: Dict[str, Dict[str, Any]] = {
    "mlp_ae": {
        "name": "全连接自编码器（MLP-AE）", "name_en": "MLP autoencoder",
        "desc": "最常用的深度学习监控方法：把窗口压缩到瓶颈再还原，重构误差大说明数据结构变了。",
        "desc_en": "The most common deep-learning monitor: compress the window into a bottleneck and reconstruct it; large errors mean the structure changed.",
        "ref": "Kramer (1991, AIChE J. 37:233)；Hinton & Salakhutdinov (2006, Science 313:504)",
        "arch": {"task": "autoencoder", "window": 8, "layers": [
            _L(1, "flatten"), _L(2, "dense", units=16), _L(3, "activation", fn="tanh"), _L(4, "dense", units=4),
            _L(5, "activation", fn="tanh"), _L(6, "dense", units=16), _L(7, "activation", fn="tanh")], "residuals": []}},
    "res_ae": {
        "name": "深度残差自编码器（ResNet 块 + BN）", "name_en": "Deep residual autoencoder (ResNet blocks + BN)",
        "desc": "编码器和解码器各有一个残差块（两层全连接 + 跳跃连接），加批归一化，较深也能稳定训练。",
        "desc_en": "Encoder and decoder each contain a residual block (two dense layers + skip) with batch norm, so the deeper net still trains stably.",
        "ref": "He, Zhang, Ren & Sun (2016, CVPR)；Ioffe & Szegedy (2015, ICML)",
        "arch": {"task": "autoencoder", "window": 8, "layers": [
            _L(1, "flatten"), _L(2, "dense", units=24), _L(3, "batchnorm"), _L(4, "activation", fn="relu"),
            _L(5, "dense", units=24), _L(6, "activation", fn="relu"), _L(7, "dense", units=24),
            _L(8, "dense", units=4), _L(9, "activation", fn="tanh"),
            _L(10, "dense", units=24), _L(11, "activation", fn="relu"), _L(12, "dense", units=24),
            _L(13, "activation", fn="relu")],
            "residuals": [{"from": "L4", "to": "L7"}, {"from": "L11", "to": "L12"}]}},
    "cnn_ae": {
        "name": "一维卷积自编码器（1D-CNN-AE）", "name_en": "1-D CNN autoencoder",
        "desc": "卷积层沿时间提取局部形状（跳变、趋势、周期），再经瓶颈还原；对形状和方差类故障较敏感。",
        "desc_en": "Convolutions extract local shapes along time (jumps, trends, cycles) before a bottleneck; sensitive to shape and variance faults.",
        "ref": "LeCun et al. (1998)；Zhang, Yan & Tsung 等 1D-CNN 过程监控综述",
        "arch": {"task": "autoencoder", "window": 12, "layers": [
            _L(1, "conv1d", filters=8, kernel=3, padding="same"), _L(2, "activation", fn="relu"),
            _L(3, "conv1d", filters=8, kernel=3, padding="same"), _L(4, "activation", fn="relu"),
            _L(5, "flatten"), _L(6, "dense", units=6), _L(7, "activation", fn="tanh"),
            _L(8, "dense", units=24), _L(9, "activation", fn="relu")],
            "residuals": [{"from": "L2", "to": "L3"}]}},
    "lstm_pred": {
        "name": "LSTM 一步预测（残差图）", "name_en": "LSTM one-step predictor (residual chart)",
        "desc": "LSTM 读过去的窗口预测当前值，预测残差作为统计量：适合自相关、动态过程（残差图的非线性版本）。",
        "desc_en": "An LSTM reads the past window and predicts the current value; the residual is monitored (a non-linear residual chart for autocorrelated data).",
        "ref": "Hochreiter & Schmidhuber (1997)；Montgomery & Mastrangelo (1991, JQT) 残差图",
        "arch": {"task": "predictor", "window": 10, "layers": [
            _L(1, "lstm", units=16, return_sequences=False), _L(2, "dense", units=16), _L(3, "activation", fn="tanh")],
            "residuals": []}},
    "cnn_lstm": {
        "name": "CNN-LSTM 一步预测", "name_en": "CNN-LSTM one-step predictor",
        "desc": "先用卷积提取局部特征，再用 LSTM 建模时间依赖，最后预测当前值；常见于复杂动态过程的监控。",
        "desc_en": "Convolutions extract local features, an LSTM models the time dependence, then the current value is predicted; common for complex dynamic processes.",
        "ref": "Donahue et al. (2015, CVPR) CNN-LSTM；Kingma & Ba (2015) Adam",
        "arch": {"task": "predictor", "window": 12, "layers": [
            _L(1, "conv1d", filters=8, kernel=3, padding="same"), _L(2, "activation", fn="relu"),
            _L(3, "lstm", units=12, return_sequences=False), _L(4, "dense", units=8), _L(5, "activation", fn="relu")],
            "residuals": []}},
}


def template_arch(name: str) -> Dict[str, Any]:
    if name not in TEMPLATES:
        raise NNArchError(f"没有模板 {name}（可用：{', '.join(TEMPLATES)}）")
    return normalize(TEMPLATES[name]["arch"])


def templates_list(lang: str = "zh") -> List[Dict[str, Any]]:
    en = lang == "en"
    return [{"key": k, "name": v["name_en"] if en else v["name"], "desc": v["desc_en"] if en else v["desc"],
             "ref": v["ref"], "arch": normalize(v["arch"])} for k, v in TEMPLATES.items()]


# ====================================================================== 层的前向与反向
# 训练时（train = True 的前向和全部反向）用与计算机无关的矩阵乘和 tanh（spc_lab/detmath.py）：Adam 训练很多轮会把
# 线性代数库、数学库在末位上的差别一轮轮放大，换一台计算机控制限和报警就可能不同。打分仍用快速的矩阵乘。
def _sig(x, exact: bool = False):
    if exact:
        return _dm.sigmoid(x)
    return 0.5 * (1.0 + np.tanh(0.5 * x))   # 数值稳定的 sigmoid


def _mm(a, b, exact: bool):
    return _dm.mm(a, b) if exact else a @ b


def _tanh(x, exact: bool):
    return _dm.tanh(x) if exact else np.tanh(x)


_GELU_A = math.sqrt(2.0 / math.pi)


class Layer:
    """参数放在 self.P（名称 → 数组），梯度放在 self.G；decay 列出做权重衰减的参数名。"""
    decay: Tuple[str, ...] = ()

    def __init__(self):
        self.P: Dict[str, np.ndarray] = {}
        self.G: Dict[str, np.ndarray] = {}
        self.buffers: Dict[str, np.ndarray] = {}

    def forward(self, x, train, rng):
        raise NotImplementedError

    def backward(self, d):
        raise NotImplementedError


class Dense(Layer):
    decay = ("W",)

    def __init__(self, c_in, units, rng, gain=1.0):
        super().__init__()
        self.P = {"W": rng.normal(0.0, gain / math.sqrt(c_in), (c_in, units)), "b": np.zeros(units)}

    def forward(self, x, train, rng):
        self.x = x
        return _mm(x, self.P["W"], train) + self.P["b"]

    def backward(self, d):
        C, U = self.P["W"].shape
        self.G = {"W": _dm.mm_tn(self.x.reshape(-1, C), d.reshape(-1, U)), "b": d.reshape(-1, U).sum(axis=0)}
        return _dm.mm(d, self.P["W"].T)


class Activation(Layer):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def forward(self, x, train, rng):
        self.x = x
        if self.fn == "relu":
            self.y = np.maximum(x, 0.0)
        elif self.fn == "tanh":
            self.y = _tanh(x, train)
        elif self.fn == "sigmoid":
            self.y = _sig(x, train)
        else:
            self.t = _tanh(_GELU_A * (x + 0.044715 * (x * x * x)), train)
            self.y = 0.5 * x * (1.0 + self.t)
        return self.y

    def backward(self, d):
        x, y = self.x, self.y
        if self.fn == "relu":
            return d * (x > 0)
        if self.fn == "tanh":
            return d * (1.0 - y * y)
        if self.fn == "sigmoid":
            return d * y * (1.0 - y)
        t = self.t
        return d * (0.5 * (1.0 + t) + 0.5 * x * (1.0 - t * t) * _GELU_A * (1.0 + 3 * 0.044715 * x * x))


class Dropout(Layer):
    def __init__(self, rate):
        super().__init__()
        self.rate = rate

    def forward(self, x, train, rng):
        if not train or self.rate <= 0 or rng is None:
            self.mask = None
            return x
        self.mask = (rng.random(x.shape) >= self.rate) / (1.0 - self.rate)
        return x * self.mask

    def backward(self, d):
        return d if self.mask is None else d * self.mask


class BatchNorm(Layer):
    def __init__(self, c):
        super().__init__()
        self.P = {"gamma": np.ones(c), "beta": np.zeros(c)}
        self.buffers = {"mean": np.zeros(c), "var": np.ones(c)}

    def forward(self, x, train, rng):
        C = x.shape[-1]
        x2 = x.reshape(-1, C)
        if train and x2.shape[0] > 1:
            mu, var = x2.mean(axis=0), x2.var(axis=0)
            m = x2.shape[0]
            self.buffers["mean"] = BN_MOM * self.buffers["mean"] + (1 - BN_MOM) * mu
            self.buffers["var"] = BN_MOM * self.buffers["var"] + (1 - BN_MOM) * var * m / (m - 1)
            self.train_mode = True
        else:
            mu, var = self.buffers["mean"], self.buffers["var"]
            self.train_mode = False
        self.inv = 1.0 / np.sqrt(var + BN_EPS)
        self.xhat = (x2 - mu) * self.inv
        return (self.xhat * self.P["gamma"] + self.P["beta"]).reshape(x.shape)

    def backward(self, d):
        C = d.shape[-1]
        d2 = d.reshape(-1, C)
        self.G = {"gamma": (d2 * self.xhat).sum(axis=0), "beta": d2.sum(axis=0)}
        dxh = d2 * self.P["gamma"]
        if not self.train_mode:
            return (dxh * self.inv).reshape(d.shape)
        m = d2.shape[0]
        dx = self.inv / m * (m * dxh - dxh.sum(axis=0) - self.xhat * (dxh * self.xhat).sum(axis=0))
        return dx.reshape(d.shape)


class Conv1D(Layer):
    decay = ("W",)

    def __init__(self, c_in, filters, kernel, padding, rng):
        super().__init__()
        self.k, self.c, self.padding = kernel, c_in, padding
        # W 的行按 (偏移 j, 输入通道 c) 排列：行号 j·C + c；导出 PyTorch 时 weight[f, c, j] = W[j·C + c, f]
        self.P = {"W": rng.normal(0.0, 1.0 / math.sqrt(kernel * c_in), (kernel * c_in, filters)), "b": np.zeros(filters)}
        self.pl = (kernel - 1) // 2 if padding == "same" else 0
        self.pr = kernel - 1 - self.pl if padding == "same" else 0

    def forward(self, x, train, rng):
        N, T, C = x.shape
        xp = np.pad(x, ((0, 0), (self.pl, self.pr), (0, 0))) if (self.pl or self.pr) else x
        Tn = xp.shape[1] - self.k + 1
        self.T, self.Tn = T, Tn
        self.patches = np.concatenate([xp[:, j:j + Tn, :] for j in range(self.k)], axis=2)
        return _mm(self.patches, self.P["W"], train) + self.P["b"]

    def backward(self, d):
        F = d.shape[-1]
        self.G = {"W": _dm.mm_tn(self.patches.reshape(-1, self.k * self.c), d.reshape(-1, F)),
                  "b": d.reshape(-1, F).sum(axis=0)}
        dp = _dm.mm(d, self.P["W"].T)
        N = d.shape[0]
        dxp = np.zeros((N, self.T + self.pl + self.pr, self.c))
        for j in range(self.k):
            dxp[:, j:j + self.Tn, :] += dp[:, :, j * self.c:(j + 1) * self.c]
        return dxp[:, self.pl:self.pl + self.T, :]


class LSTM(Layer):
    decay = ("Wx", "Wh")

    def __init__(self, c_in, units, return_sequences, rng):
        super().__init__()
        H = units
        b = np.zeros(4 * H)
        b[H:2 * H] = 1.0     # 遗忘门偏置 1（Jozefowicz, Zaremba & Sutskever 2015）
        self.P = {"Wx": rng.normal(0.0, 1.0 / math.sqrt(c_in), (c_in, 4 * H)),
                  "Wh": rng.normal(0.0, 1.0 / math.sqrt(H), (H, 4 * H)), "b": b}
        self.H, self.seq = H, return_sequences

    def forward(self, x, train, rng):
        N, T, C = x.shape
        H = self.H
        Wx, Wh, b = self.P["Wx"], self.P["Wh"], self.P["b"]
        h, c = np.zeros((N, H)), np.zeros((N, H))
        xz = _mm(x, Wx, train) + b            # 输入部分一次算完
        self.cache = []
        hs = np.empty((N, T, H))
        for t in range(T):
            z = xz[:, t] + _mm(h, Wh, train)
            i, f, o = _sig(z[:, :H], train), _sig(z[:, H:2 * H], train), _sig(z[:, 2 * H:3 * H], train)
            g = _tanh(z[:, 3 * H:], train)
            c_prev, h_prev = c, h
            c = f * c_prev + i * g
            tc = _tanh(c, train)
            h = o * tc
            self.cache.append((i, f, o, g, c_prev, h_prev, tc))
            hs[:, t] = h
        self.x = x
        return hs if self.seq else h

    def backward(self, d):
        N, T, C = self.x.shape
        H = self.H
        Wx, Wh = self.P["Wx"], self.P["Wh"]
        dWh = np.zeros_like(Wh)
        dz_all = np.empty((N, T, 4 * H))
        dh_next, dc_next = np.zeros((N, H)), np.zeros((N, H))
        for t in range(T - 1, -1, -1):
            i, f, o, g, c_prev, h_prev, tc = self.cache[t]
            dh = dh_next + (d[:, t] if self.seq else (d if t == T - 1 else 0.0))
            do = dh * tc
            dc = dc_next + dh * o * (1.0 - tc * tc)
            dz = np.concatenate([dc * g * i * (1 - i), dc * c_prev * f * (1 - f), do * o * (1 - o), dc * i * (1 - g * g)], axis=1)
            dz_all[:, t] = dz
            dWh += _dm.mm_tn(h_prev, dz)
            dh_next = _dm.mm(dz, Wh.T)
            dc_next = dc * f
        self.G = {"Wx": _dm.mm_tn(self.x.reshape(-1, C), dz_all.reshape(-1, 4 * H)), "Wh": dWh,
                  "b": dz_all.reshape(-1, 4 * H).sum(axis=0)}
        return _dm.mm(dz_all, Wx.T)


class Flatten(Layer):
    def forward(self, x, train, rng):
        self.shape = x.shape
        return x.reshape(x.shape[0], -1)

    def backward(self, d):
        return d.reshape(self.shape)


class Head(Layer):
    """自动输出层：必要时摊平、线性层、必要时还原成 (window, p)。"""
    decay = ("W",)

    def __init__(self, spec, rng):
        super().__init__()
        self.spec = spec
        self.P = {"W": rng.normal(0.0, 0.5 / math.sqrt(spec["in"]), (spec["in"], spec["out"])), "b": np.zeros(spec["out"])}

    def forward(self, x, train, rng):
        self.shape = x.shape
        if self.spec["flatten"]:
            x = x.reshape(x.shape[0], -1)
        self.x = x
        y = _mm(x, self.P["W"], train) + self.P["b"]
        if self.spec["reshape"]:
            y = y.reshape((x.shape[0],) + tuple(self.spec["out_shape"]))
        return y

    def backward(self, d):
        U = self.P["W"].shape[1]
        d2 = d.reshape(d.shape[0], -1) if self.spec["reshape"] else d
        C = self.P["W"].shape[0]
        self.G = {"W": _dm.mm_tn(self.x.reshape(-1, C), d2.reshape(-1, U)), "b": d2.reshape(-1, U).sum(axis=0)}
        dx = _dm.mm(d2, self.P["W"].T)
        return dx.reshape(self.shape)


# ====================================================================== 网络
class Net:
    """按结构 JSON 搭出的网络。forward(X) 的 X 形状为 (N, window, p)。"""

    def __init__(self, arch: Any, p: int, seed: int = 1):
        info = infer(arch, p)
        if info["errors"]:
            raise NNArchError("；".join(info["errors"]))
        self.arch, self.p, self.info = info["arch"], p, info
        self.task, self.window = self.arch["task"], self.arch["window"]
        rng = np.random.default_rng(int(seed))
        self.layers: List[Layer] = []
        for r in info["layers"]:
            L = r["spec"]
            t = L["type"]
            C = r["in_shape"][-1]
            if t == "dense":
                self.layers.append(Dense(C, L["units"], rng))
            elif t == "activation":
                self.layers.append(Activation(L["fn"]))
            elif t == "dropout":
                self.layers.append(Dropout(L["rate"]))
            elif t == "batchnorm":
                self.layers.append(BatchNorm(C))
            elif t == "conv1d":
                self.layers.append(Conv1D(C, L["filters"], L["kernel"], L["padding"], rng))
            elif t == "lstm":
                self.layers.append(LSTM(C, L["units"], L["return_sequences"], rng))
            else:
                self.layers.append(Flatten())
        self.head = Head(_head_spec(self.task, tuple(info["head"]["in_shape"]), self.window, p), rng)
        pos = {"input": 0, **{r["id"]: k + 1 for k, r in enumerate(info["layers"])}}
        self.res_into: Dict[int, List[int]] = {}
        for r in self.arch["residuals"]:
            self.res_into.setdefault(pos[r["to"]], []).append(pos[r["from"]])
        self.all_layers = self.layers + [self.head]
        # 初始权重四舍五入到 1e-12：正态随机数的极少数尾部取值要用数学库的对数，各计算机末位可能不同
        for L in self.all_layers:
            for k in L.P:
                L.P[k] = _dm.round_inputs(L.P[k], 12)

    # ---- 参数
    def param_refs(self) -> List[Tuple[Layer, str]]:
        return [(L, k) for L in self.all_layers for k in L.P]

    def n_params(self) -> int:
        return int(sum(L.P[k].size for L, k in self.param_refs()))

    def state(self) -> Dict[str, Any]:
        """全部参数和 BN 滑动统计量的拷贝（早停时取最好的一份）。"""
        return {"P": [{k: v.copy() for k, v in L.P.items()} for L in self.all_layers],
                "B": [{k: v.copy() for k, v in L.buffers.items()} for L in self.all_layers]}

    def load_state(self, s: Dict[str, Any]) -> None:
        for L, P, B in zip(self.all_layers, s["P"], s["B"]):
            for k in P:
                L.P[k][...] = P[k]
            for k in B:
                L.buffers[k] = B[k].copy()

    # ---- 前向 / 反向
    def forward(self, X: np.ndarray, train: bool = False, rng: Optional[np.random.Generator] = None) -> np.ndarray:
        outs = [X]
        h = X
        for k, L in enumerate(self.layers, start=1):
            h = L.forward(h, train, rng)
            for j in self.res_into.get(k, []):
                h = h + outs[j]
            outs.append(h)
        return self.head.forward(h, train, rng)

    def backward(self, dY: np.ndarray) -> None:
        n = len(self.layers)
        grads: List[Any] = [0.0] * (n + 1)
        grads[n] = self.head.backward(dY)
        for k in range(n, 0, -1):
            g = grads[k]
            for j in self.res_into.get(k, []):
                grads[j] = grads[j] + g
            grads[k - 1] = grads[k - 1] + self.layers[k - 1].backward(g)

    def loss_and_grads(self, X, Y, wd: float = 0.0, train: bool = True, rng=None) -> float:
        """L = 平均平方误差（对样本和输出元素平均）+ (wd/2)·Σ‖W‖²；梯度写进各层的 G。"""
        out = self.forward(X, train, rng)
        R = out - Y
        D = R.size
        loss = float(np.sum(R * R) / D)
        self.backward(2.0 * R / D)
        if wd > 0:
            for L in self.all_layers:
                for k in L.decay:
                    loss += 0.5 * wd * float(np.sum(L.P[k] ** 2))
                    L.G[k] = L.G[k] + wd * L.P[k]
        return loss

    def predict(self, X: np.ndarray, chunk: int = 4096) -> np.ndarray:
        if X.shape[0] <= chunk:
            return self.forward(X, False)
        return np.concatenate([self.forward(X[i:i + chunk], False) for i in range(0, X.shape[0], chunk)])


# ====================================================================== 数据与训练
def make_xy(Z: np.ndarray, task: str, window: int) -> Tuple[np.ndarray, np.ndarray]:
    """m×p 的标准化序列 → 训练样本。自编码器：X = Y = 每个长 window 的窗口；一步预测：X = 前 window 个时刻，Y = 当前时刻。"""
    Z = np.asarray(Z, dtype=float)
    if Z.ndim == 1:
        Z = Z[:, None]
    m = Z.shape[0]
    if task == "autoencoder":
        if m < window:
            raise NNArchError(f"训练数据（{m} 个）比时间窗口（{window}）还短")
        idx = np.arange(window)[None, :] + np.arange(m - window + 1)[:, None]
        X = Z[idx]
        return X, X
    if m <= window:
        raise NNArchError(f"一步预测需要多于 {window} 个训练观测")
    idx = np.arange(window)[None, :] + np.arange(m - window)[:, None]
    return Z[idx], Z[window:]


def adam_train(net: Net, X: np.ndarray, Y: np.ndarray, *, epochs: int = 60, lr: float = 3e-3, batch: int = 64,
               weight_decay: float = 1e-4, patience: int = 10, val_frac: float = 0.2, seed: int = 1,
               time_limit: float = 120.0) -> Dict[str, Any]:
    """小批量 Adam（β₁ = 0.9，β₂ = 0.999；Kingma & Ba 2015），随机留出 val_frac 的样本做验证，
    验证损失 patience 轮不降就停，取验证最好时的参数和 BN 统计量。返回逐轮训练 / 验证损失。"""
    rng = np.random.default_rng(np.random.SeedSequence([int(seed), 17]))
    M = X.shape[0]
    perm = rng.permutation(M)
    nv = int(round(val_frac * M)) if val_frac > 0 and M >= 50 else 0
    va, tr_ = perm[:nv], perm[nv:]
    refs = net.param_refs()
    mom = [np.zeros_like(L.P[k]) for L, k in refs]
    vel = [np.zeros_like(L.P[k]) for L, k in refs]
    b1, b2, eps, step = 0.9, 0.999, 1e-8, 0
    b1t, b2t = 1.0, 1.0      # β^步数 用连乘（与计算机无关），不用幂函数
    hist, vhist = [], []
    best, best_state, best_ep, wait = math.inf, net.state(), 0, 0
    t0 = time.time()
    stopped = "max_epochs"
    for ep in range(int(epochs)):
        order = tr_[rng.permutation(tr_.size)]
        tot = 0.0
        for s in range(0, order.size, batch):
            idx = order[s:s + batch]
            if idx.size < 2 and order.size >= 2:
                continue
            loss = net.loss_and_grads(X[idx], Y[idx], weight_decay, True, rng)
            tot += loss * idx.size
            step += 1
            b1t, b2t = b1t * b1, b2t * b2
            for q, (L, k) in enumerate(refs):
                g = L.G[k]
                mom[q] = b1 * mom[q] + (1 - b1) * g
                vel[q] = b2 * vel[q] + (1 - b2) * g * g
                L.P[k] -= lr * (mom[q] / (1 - b1t)) / (np.sqrt(vel[q] / (1 - b2t)) + eps)
        hist.append(tot / max(order.size, 1))
        if not math.isfinite(hist[-1]):
            raise NNArchError("训练发散（损失变成无穷大）：请把学习率调小")
        if nv:
            R = net.predict(X[va]) - Y[va]
            v = float(np.mean(R * R))
            vhist.append(v)
            if v < best - 1e-9:
                best, best_state, best_ep, wait = v, net.state(), ep + 1, 0
            else:
                wait += 1
                if wait >= patience:
                    stopped = "early_stopping"
                    break
        if time.time() - t0 > time_limit:
            stopped = "time_limit"
            break
    if nv:
        net.load_state(best_state)
    return {"loss": [float(v) for v in hist], "val_loss": [float(v) for v in vhist], "epochs_run": len(hist),
            "best_epoch": best_ep if nv else len(hist), "n_train": int(tr_.size), "n_val": int(nv), "stopped": stopped,
            "seconds": round(time.time() - t0, 3), "steps": step}


class NNMonitor:
    """训练好的网络 + 监控统计量。fit(Z) 的 Z 是已标准化的第一阶段序列（m×p）。"""

    def __init__(self, arch: Any, p: int, seed: int = 1):
        self.net = Net(arch, p, seed)
        self.p, self.seed = p, int(seed)
        self.task, self.window = self.net.task, self.net.window
        self.buf_len = self.window if self.task == "autoencoder" else self.window + 1

    def fit(self, Z: np.ndarray, **train_kw: Any) -> "NNMonitor":
        X, Y = make_xy(Z, self.task, self.window)
        self.train_info = adam_train(self.net, X, Y, seed=self.seed, **train_kw)
        R = self.net.predict(X) - Y
        self.v = np.maximum(np.mean(R * R, axis=0), 1e-8)   # 每个输出元素的在控平均平方误差
        self.train_scores = self._stat(R)
        self.train_info["n_windows"] = int(X.shape[0])
        return self

    def _stat(self, R: np.ndarray) -> np.ndarray:
        return np.mean((R * R / self.v).reshape(R.shape[0], -1), axis=1)

    def score_buffers(self, B: np.ndarray) -> np.ndarray:
        """B 形状 (n, buf_len, p)：自编码器是含当前时刻的最近 window 个观测；一步预测是前 window 个加当前 1 个。"""
        if self.task == "autoencoder":
            return self._stat(self.net.predict(B) - B)
        return self._stat(self.net.predict(B[:, :-1]) - B[:, -1])

    def contributions(self, B: np.ndarray) -> np.ndarray:
        """按变量拆开的统计量（各变量之和 = 统计量），用于解释报警。"""
        if self.task == "autoencoder":
            R = self.net.predict(B) - B
            q = R * R / self.v
            return q.sum(axis=1) / (self.window * self.p)
        R = self.net.predict(B[:, :-1]) - B[:, -1]
        return R * R / self.v / self.p


# ====================================================================== 梯度检查（测试和自检用）
def grad_check(net: Net, X: np.ndarray, Y: np.ndarray, n_probe: int = 6, eps: float = 1e-6, seed: int = 0) -> float:
    """有限差分检查：返回抽查的各参数元素上 |解析 − 数值| / max(1e-5, |解析| + |数值|) 的最大值。
    训练模式（BN 用小批量统计量），不用 dropout。"""
    rng = np.random.default_rng(seed)
    saved = [{k: v.copy() for k, v in L.buffers.items()} for L in net.all_layers]

    def f():
        for L, b in zip(net.all_layers, saved):
            L.buffers = {k: v.copy() for k, v in b.items()}
        out = net.forward(X, True, None)
        R = out - Y
        return float(np.sum(R * R) / R.size)
    f()
    out = net.forward(X, True, None)
    R = out - Y
    net.backward(2.0 * R / R.size)
    worst = 0.0
    for L, k in net.param_refs():
        A = L.P[k]
        G = L.G[k].copy()
        for _ in range(n_probe):
            i = tuple(int(rng.integers(s)) for s in A.shape)
            old = A[i]
            A[i] = old + eps
            fp = f()
            A[i] = old - eps
            fm = f()
            A[i] = old
            num = (fp - fm) / (2 * eps)
            worst = max(worst, abs(num - G[i]) / max(1e-5, abs(num) + abs(G[i])))
    for L, b in zip(net.all_layers, saved):
        L.buffers = b
    return worst


def estimate_seconds(info: Dict[str, Any], n_windows: int, epochs: int, batch: int) -> float:
    """粗略估计训练耗时（秒）：乘加次数 × 3（前向 + 反向）按每秒约 2×10⁹ 次，加上按层、按时刻循环的 Python 开销。"""
    flops = 3.0 * info["macs"] * n_windows * epochs
    loops = sum(r["in_shape"][0] for r in info["layers"] if r["type"] == "lstm" and r["in_shape"])
    n_batches = max(1, math.ceil(n_windows / max(batch, 1))) * epochs
    return flops / 2e9 + n_batches * (len(info["layers"]) * 1.5e-5 + loops * 3e-5)
