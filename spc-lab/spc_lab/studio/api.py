"""模拟工作台的计算接口（纯函数，便于测试）。网页通过 server.py 调用这些函数。

所有输入都按白名单解析并设上限：只接受内置过程、故障与控制图，不接受插件文件路径。
"""
from __future__ import annotations

import math

import numpy as np
from typing import Any, Dict, List, Optional

from ..charts import REGISTRY, list_methods
from ..engine.charts import ChartSpec
from ..engine.experiment import run_experiment
from ..engine.path import chart_on_path, simulate_path
from ..engine.process import (FAULT_EXTRA_FIELDS, FAULT_TYPES, MEAN_FAULTS, MULTIVARIATE_ONLY, NOISE_TYPES,
                              VARS_FAULTS, FaultSpec, ProcessSpec)
from ..engine.simulate import PASS_REL_TOL, calibrate_h, pass_band, pass_rule_text
from . import interpret
from .presets import PRESETS

LIMITS = {"dim": 20, "length": 5000, "charts": 8, "deltas": 12, "n_cal": 20000, "n_val": 20000, "n_oc": 20000,
          "target_arl0": 2000}


class InputError(ValueError):
    """用户输入不合法（返回给网页显示，不是程序错误）。field：出错的请求字段名（网页据此把报错贴到对应的输入框旁）。"""

    def __init__(self, msg: str = "", field: Optional[str] = None):
        super().__init__(msg)
        self.field = field


def bad_request(what: str, field: Optional[str] = None) -> InputError:
    """接口收到界面不会发出的请求时的报错：用中文说明哪一项不对，不把内部代码（action、mode……）列给用户。"""
    return InputError(f"请求内容有误（{what}）：正常操作界面不会出现这个错误，请刷新页面后再试", field=field)


def num_text(v) -> str:
    """把界限写成普通人看得懂的数：整数不带“.0”，100000 以上的整万、整亿写成“10 万”“10 亿”，其余按 %g。"""
    x = float(v)
    if math.isfinite(x) and x == int(x):
        i = int(x)
        if abs(i) >= 100000000 and i % 100000000 == 0:
            return f"{i // 100000000} 亿"
        if abs(i) >= 100000 and i % 10000 == 0:
            return f"{i // 10000} 万"
        return str(i)
    return f"{x:g}"


def range_text(lo=None, hi=None) -> str:
    """“须在 1–5000 之间”“须大于 0、不超过 10 亿”这样的范围说明（不带主语）。很小的正下界（≤ 1e-6）当作“大于 0”，
    比 1 小一点点的上界（1 − 1e-9）当作“小于 1”：两者同时出现时写“须在 0 和 1 之间（不含端点）”。"""
    tiny = lo is not None and 0 < float(lo) <= 1e-6
    below_one = hi is not None and float(hi) < 1 and 1 - float(hi) <= 1e-6   # 例如比例 p₀ 的上界 1 − 1e-9
    if tiny and below_one:
        return "须在 0 和 1 之间（不含端点）"
    if tiny and hi is None:
        return "须大于 0"
    if tiny:
        return f"须大于 0、不超过 {num_text(hi)}"
    if lo is None and hi is None:
        return "须为数字"
    if lo is None:
        return f"须不超过 {num_text(hi)}"
    if hi is None:
        return f"须不小于 {num_text(lo)}"
    return f"须在 {num_text(lo)}–{num_text(hi)} 之间"


# 没写 label 的数字字段：报错时用这里的界面名字，不把内部字段名（sigma0、bw_scale、phase1……）露给用户。
# 单个数学符号（k、h、L、λ……）在界面上本来就这样写，不在表里。
FIELD_LABELS = {
    "seed": "随机种子", "target_arl0": "目标 ARL₀", "arl0": "目标 ARL₀", "phase1": "第一阶段的点数（子组数）", "delta": "偏移量 δ",
    "conf": "置信水平", "alpha": "显著性水平 α", "size": "样本量（子组大小）", "tau": "故障开始点 τ", "n_cal": "校准路径数",
    "length": "序列长度", "n_oc": "失控路径数", "limit": "上限", "dim": "变量个数", "corr": "相关系数 ρ", "window": "窗口长度",
    "ref_rows": "参考数据行数", "period": "周期", "p0": "假设比例 p₀", "n_val": "验证样本数", "n_train": "训练样本数",
    "m0": "假设中位数", "level": "判据阈值", "holdout": "保留不训练的比例", "epochs": "训练轮数", "diff0": "假设的均值差",
    "budget": "计算预算", "batch": "批大小", "width": "宽度", "weight_decay": "权重衰减", "verify": "验证路径数",
    "var_target": "目标方差", "train_frac": "训练集比例", "tolerance": "公差", "stop": "终点", "step": "步长", "states": "状态数",
    "start": "起点", "spike_prob": "尖峰概率", "span": "移动平均跨度", "smooth": "平滑系数", "skip": "跳过的行数",
    "sigma0": "假设标准差 σ₀", "shape_df": "形状参数（自由度）", "seq_gap": "序列间隔", "sd": "标准差", "rl_delta": "偏移量 δ",
    "reps": "模拟次数", "phi_new": "新的自相关系数 φ", "phi": "自相关系数 φ", "patience": "提前停止的耐心轮数",
    "other_after": "“其他”类的累计比例阈值", "offset": "偏移", "n_sim": "模拟次数", "n_runs": "运行次数", "n_perm": "置换次数",
    "n_paths": "自助法路径数", "n_max": "最大样本量", "n_loc": "定位样本数", "n_components": "主成分个数", "n2": "第 2 组样本量",
    "n1": "第 1 组样本量", "mu0": "假设均值 μ₀", "ml_reps": "模拟次数", "mix_prob": "混合概率", "mean": "均值",
    "max_runs": "最多运行次数", "max_order": "最大阶数", "max_lag": "最大滞后", "m_max": "第一阶段样本量上限", "m_confirm": "确认次数",
    "lr": "学习率", "lognorm_sigma": "对数正态 σ", "last": "只用最后几个点", "lambda": "λ", "lam": "平滑系数 λ", "k_pct": "百分比 k",
    "k2": "第 2 组事件数", "k1": "第 1 组事件数", "iterate": "迭代次数", "headstart": "快速启动值", "gamma_shape": "伽马形状 k",
    "fir": "快速初始响应 FIR", "drift_period": "漂移周期", "corr_new": "新的相关系数", "contrib_len": "贡献窗口长度",
    "burn_in": "预热期", "block": "块长度", "auto_exclude": "自动剔除轮数", "angles": "角度数", "alpha_int": "交互作用阈值",
    "alarm": "报警所在的行", "after": "之后的点数", "bw_scale": "核密度带宽倍数", "h_steps": "预测步数",
    "theta0": "目标中位数 θ₀", "mu": "均值 μ", "sigma": "标准差 σ", "lsl": "规格下限", "usl": "规格上限", "target": "目标值",
    "resolution": "分辨率", "event": "事件对应的值", "label": "标签列", "time": "时间列", "group": "分组列",
    "process_sd": "过程标准差", "process_var": "过程方差", "reference": "参考值", "delta_hi": "偏移上限",
    "min_arl0": "最小 ARL₀", "max_arl1": "最大 ARL₁", "dpi": "分辨率（dpi）",
}


def field_name(key: str) -> str:
    """报错里用的字段名：界面上的名字；没有登记的才用字段名本身。"""
    return FIELD_LABELS.get(key, key)


def obj_field(d: Dict[str, Any], key: str, label: str, default: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """读一个应为对象（{…}）的字段：没给或 null 时用 default（默认空对象）；给了别的类型时报“…的格式不对”，指出是哪一项。"""
    v = d.get(key) if isinstance(d, dict) else None
    if v is None:
        return dict(default) if default is not None else {}
    if not isinstance(v, dict):
        raise InputError(f"{label}的格式不对（应为一组设置，收到的是{type_text(v)}），请刷新页面后再试", field=key)
    return v


def list_field(d: Dict[str, Any], key: str, label: str, default: Optional[list] = None,
               max_len: Optional[int] = None) -> list:
    """读一个应为列表的字段：没给或 null 时用 default；给了别的类型或太长时报错，指出是哪一项。"""
    v = d.get(key) if isinstance(d, dict) else None
    if v is None:
        return list(default) if default is not None else []
    if not isinstance(v, (list, tuple)):
        raise InputError(f"{label}的格式不对（应为列表，收到的是{type_text(v)}），请刷新页面后再试", field=key)
    if max_len is not None and len(v) > max_len:
        raise InputError(f"{label}最多 {max_len} 项（收到 {len(v)} 项）", field=key)
    return list(v)


def str_field(d: Dict[str, Any], key: str, label: str, default: Optional[str] = None,
              choices: Optional[Any] = None) -> Optional[str]:
    """读一个应为文字的字段（例如下拉框选项）：没给时用 default；给了数字、列表等时报错；choices 给出时还检查是不是其中之一。"""
    v = d.get(key, default) if isinstance(d, dict) else default
    if v is None:
        v = default
    if v is None:
        return None
    if not isinstance(v, str):
        raise InputError(f"{label}的格式不对（应为文字，收到的是{type_text(v)}），请刷新页面后再试", field=key)
    if choices is not None and v not in choices:
        raise InputError(f"{label}不是可选的值，请在下拉框里重新选一项", field=key)
    return v


def bool_field(d: Dict[str, Any], key: str, label: str, default: bool = False) -> bool:
    """读一个开关字段：true / false（也认 0 / 1）；给了文字、列表等时报错。"""
    v = d.get(key, default) if isinstance(d, dict) else default
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    raise InputError(f"{label}须为“是”或“否”（收到的是{type_text(v)}），请刷新页面后再试", field=key)


def is_key(v: Any) -> bool:
    """能当选项名 / 字典键用的值（文字）：列表、对象、数字都不算，查表前先用它挡掉。"""
    return isinstance(v, str)


def type_text(v: Any) -> str:
    """报错里说“收到的是……”：用普通话说类型，不露 Python 的类型名。"""
    if v is None:
        return "空值"
    if isinstance(v, bool):
        return "是 / 否"
    if isinstance(v, (int, float)):
        return "数字"
    if isinstance(v, str):
        return "文字"
    if isinstance(v, (list, tuple)):
        return "列表"
    if isinstance(v, dict):
        return "一组设置"
    return "别的内容"


def _num(d: Dict[str, Any], key: str, default, lo=None, hi=None, kind=float, label: Optional[str] = None):
    """读一个数字字段并检查范围。label 是界面上的名字（例如“标准差”），报错时用它代替内部字段名；
    没写 label 时查 FIELD_LABELS，都没有才用字段名。"""
    label = label or FIELD_LABELS.get(key)
    name = label or f"{key} "
    if label and not ("\u4e00" <= label[-1] <= "\u9fff" or label[-1] in "）」”"):
        name = label + " "      # “训练样本 N 须在……”：以字母、符号结尾的名字后面空一格
    v = d.get(key, default)
    try:
        if kind is int:
            # 整数字段：2.7 不再被 int() 悄悄截成 2，而是报“须为整数”；"3"、3.0 这样本来就是整数的照收
            if isinstance(v, bool):
                raise ValueError
            f = float(v)
            if not math.isfinite(f) or not f.is_integer():
                raise ValueError
            v = int(f)
        else:
            v = kind(v)
    except (TypeError, ValueError, OverflowError):
        raise InputError(f"{name}须为{'整数' if kind is int else '数字'}", field=key)
    if kind is float and (v != v or v in (float("inf"), float("-inf"))):
        raise InputError(f"{name}须为数字", field=key)
    if lo is not None and hi is not None and hi < lo:
        # 上限由数据决定（例如“参考数据行数不能超过数据行数”）而数据太少时，不说“须在 30–1 之间”这种自相矛盾的话
        raise InputError(f"数据太少：{name.strip()}至少要 {num_text(lo)}，按现有数据最多只能取 {num_text(hi)}。请换一份更长的数据", field=key)
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise InputError(f"{name}{range_text(lo, hi)}", field=key)
    return v


NOISE_ZH = {"normal": "正态", "t": "t 分布", "gamma": "伽马分布", "lognormal": "对数正态"}


def fault_name(ftype: str) -> str:
    """故障类型的界面名（报错里用，不露出 mean_shift 这样的内部代码）。"""
    return next((zh for t, zh, *_ in _FAULT_INFO if t == ftype), str(ftype))


def parse_process(d: Dict[str, Any]) -> ProcessSpec:
    if d is None:
        d = {}
    if not isinstance(d, dict):
        raise InputError(f"过程设置的格式不对（应为一组设置，收到的是{type_text(d)}），请刷新页面后再试", field="process")
    model = d.get("model", "iid")
    noise = d.get("noise", "normal")
    if not is_key(model) or not is_key(noise):
        raise InputError("过程模型和噪声分布须从下拉框里选", field="process")
    if model not in ("iid", "ar1"):
        raise InputError("过程模型须为“独立同分布”或“AR(1) 自相关”")
    if noise not in NOISE_TYPES:
        raise InputError("噪声分布须为 " + "、".join(NOISE_ZH[t] for t in NOISE_TYPES) + " 之一")
    try:
        dim = _num(d, "dim", 1, 1, LIMITS["dim"], int)
        corr_type, shift_dir = d.get("corr_type", "equi"), d.get("shift_dir", "first")
        if corr_type not in ("equi", "ar1") or shift_dir not in ("first", "all"):
            raise InputError("相关结构须为“等相关”或“AR(1) 型”，偏移方向须为“只偏移第 1 个变量”或“所有变量”")
        return ProcessSpec(model=model, phi=_num(d, "phi", 0.0, -0.99, 0.99) if model == "ar1" else 0.0,
                           noise=noise, df=_num(d, "df", 5.0, 2.1, 1000),
                           gamma_shape=_num(d, "gamma_shape", 2.0, 0.1, 1000),
                           lognorm_sigma=_num(d, "lognorm_sigma", 0.5, 0.05, 2.0),
                           dim=dim, corr=_num(d, "corr", 0.0, -0.99, 0.99) if dim > 1 else 0.0,
                           corr_type=corr_type if dim > 1 else "equi",
                           shift_dir=shift_dir if dim > 1 else "first")
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名


def _int_list(d: Dict[str, Any], key: str, label: str) -> Optional[List[int]]:
    v = d.get(key)
    if v is None or v == []:
        return None
    if not isinstance(v, (list, tuple)) or len(v) > LIMITS["dim"]:
        raise InputError(f"{label}须为变量编号列表（最多 {LIMITS['dim']} 个）")
    out = []
    for a in v:
        if isinstance(a, bool) or not isinstance(a, (int, float)) or a != a or int(a) != a:
            raise InputError(f"{label}须为整数编号（第 1 个变量编号为 1）")
        out.append(int(a))
    return out


def parse_fault(d: Dict[str, Any], delta=None, dim: Optional[int] = None,
                process: Optional[ProcessSpec] = None) -> FaultSpec:
    """dim / process（可选）：给出时检查 vars 下标范围、多元专用故障与新相关矩阵是否正定。"""
    if d is None:
        d = {}
    if not isinstance(d, dict):
        raise InputError(f"故障设置的格式不对（应为一组设置，收到的是{type_text(d)}），请刷新页面后再试", field="fault")
    ftype = d.get("type", "none")
    if not is_key(ftype) or not ftype:
        raise InputError(f"请在故障下拉框里选一种故障类型（共 {len(FAULT_TYPES)} 种）", field="fault")
    if ftype not in FAULT_TYPES:
        raise InputError(f"不认识的故障类型「{ftype[:40]}」：请在故障下拉框里选一种（共 {len(FAULT_TYPES)} 种）", field="fault")
    if process is not None:
        dim = process.dim
    vars_ = _int_list(d, "vars", "指定变量")
    if vars_ is not None:
        if ftype not in VARS_FAULTS:
            raise InputError(f"“{fault_name(ftype)}”故障不能只作用在指定变量上，请清空“指定变量”")
        if dim is not None and not all(0 <= i < dim for i in vars_):
            raise InputError(f"指定变量须在第 1–{dim} 个变量之间")
        if len(set(vars_)) != len(vars_):
            raise InputError("指定变量不能重复")
    var_deltas = d.get("var_deltas")
    if var_deltas is not None and var_deltas != []:
        if vars_ is None:
            raise InputError("给出各变量的偏移大小时，须同时指定是哪几个变量")
        if not isinstance(var_deltas, (list, tuple)) or len(var_deltas) != len(vars_):
            raise InputError(f"各变量偏移大小的个数（{len(var_deltas) if isinstance(var_deltas, (list, tuple)) else 0} 个）须与指定变量的个数（{len(vars_)} 个）相同")
        var_deltas = [_num({"var_deltas": a}, "var_deltas", 1.0, -10, 10, label="各变量的偏移大小") for a in var_deltas]
    else:
        var_deltas = None
    if ftype in ("sparse_shift", "sequential") and vars_ is None:
        raise InputError(f"“{fault_name(ftype)}”故障需要指定至少一个变量")
    if dim is not None and dim == 1 and ftype in MULTIVARIATE_ONLY:
        raise InputError(f"“{fault_name(ftype)}”故障只用于多元过程（变量个数 ≥ 2）")
    try:
        f = FaultSpec(type=ftype, delta=float(delta) if delta is not None else _num(d, "delta", 0.0, -10, 10),
                      tau=_num(d, "tau", 1, 1, 100000, int),
                      drift_period=_num(d, "drift_period", 50.0, 1, 100000),
                      period=_num(d, "period", 20.0, 2, 100000),
                      spike_prob=_num(d, "spike_prob", 0.05, 0, 1),
                      mix_prob=_num(d, "mix_prob", 0.5, 0, 1),
                      phi_new=_num(d, "phi_new", 0.5, -0.99, 0.99),
                      shape_df=_num(d, "shape_df", 3.0, 2.1, 1000),
                      corr_new=_num(d, "corr_new", 0.0, -0.99, 0.99),
                      vars=tuple(vars_) if vars_ is not None else None,
                      var_deltas=tuple(var_deltas) if var_deltas is not None else None,
                      seq_gap=_num(d, "seq_gap", 20, 1, 100000, int))
        if process is not None:
            f.check_process(process)
        return f
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名


def _p(key, zh, en, default):
    return {"key": key, "label_zh": zh, "label_en": en, "default": default}


_TAU = _p("tau", "失控起点 τ", "Change point τ", 1)
_VARS = _p("vars", "指定变量（可留空）", "Variables (optional)", None)   # 界面从 1 开始编号；接口 vars 为 0 起算下标
_VD = _p("var_deltas", "各变量相对大小（与指定变量等长）", "Relative sizes per variable", None)
_DP = _p("drift_period", "漂移周期", "Drift period", 50.0)
_FAULT_INFO = [
    ("none", "无故障", "No fault", [], "在控过程，不施加任何故障。", "In-control process, no fault."),
    ("mean_shift", "均值阶跃偏移", "Mean shift", [_p("delta", "偏移 δ", "Shift δ", 1.0), _TAU, _VARS, _VD],
     "t≥τ 起均值偏移 δ（多元时沿方向 d，δ 为马氏距离；指定变量时只移动这些变量）。",
     "Step shift of size δ from τ (Mahalanobis size in multivariate; only chosen variables if given)."),
    ("sd_scale", "标准差放大/减小", "SD scale", [_p("delta", "δ（标准差乘 1+δ）", "δ (SD × (1+δ))", 0.5), _TAU, _VARS],
     "标准差乘以 1+δ；−1<δ<0 表示方差减小。指定变量时只缩放这些变量。",
     "SD multiplied by 1+δ; −1<δ<0 means variance decrease. Only chosen variables if given."),
    ("variance_scale", "方差放大/减小", "Variance scale",
     [_p("delta", "δ（方差乘 1+δ）", "δ (variance × (1+δ))", 1.0), _TAU, _VARS],
     "方差乘以 1+δ；−1<δ<0 表示方差减小。指定变量时只缩放这些变量。",
     "Variance multiplied by 1+δ; −1<δ<0 means variance decrease. Only chosen variables if given."),
    ("drift", "线性漂移", "Linear drift", [_p("delta", "δ（每个漂移周期的增量）", "δ per drift period", 1.0), _TAU, _DP,
                                          _VARS, _VD],
     "均值按 δ·(t−τ+1)/漂移周期 线性增长。", "Mean grows linearly as δ·(t−τ+1)/period."),
    ("quad_drift", "二次漂移（加速）", "Quadratic drift", [_p("delta", "δ", "δ", 1.0), _TAU, _DP, _VARS, _VD],
     "均值按 δ·((t−τ+1)/漂移周期)² 加速增长。", "Mean grows as δ·((t−τ+1)/period)²."),
    ("exp_drift", "指数漂移", "Exponential drift", [_p("delta", "δ", "δ", 0.5), _TAU, _DP, _VARS, _VD],
     "均值按 δ·(exp((t−τ+1)/漂移周期)−1) 指数增长（指数截断在 50）。",
     "Mean grows as δ·(exp((t−τ+1)/period)−1), exponent capped at 50."),
    ("cyclic", "周期波动", "Cyclic pattern", [_p("delta", "振幅 δ", "Amplitude δ", 1.0), _TAU,
                                             _p("period", "周期（> 2）", "Period (> 2)", 20.0), _VARS, _VD],
     "均值叠加正弦波 δ·sin(2π(t−τ+1)/周期)，模拟温度、班次等周期因素。",
     "Adds a sine wave δ·sin(2π(t−τ+1)/period), e.g. temperature or shift effects."),
    ("spike", "间歇性离群点", "Intermittent spikes", [_p("delta", "离群幅度 δ", "Spike size δ", 3.0), _TAU,
                                                    _p("spike_prob", "每步出现概率", "Probability per step", 0.05),
                                                    _VARS, _VD],
     "t≥τ 起每个时刻以一定概率出现 ±δ 的离群点（符号随机）。",
     "From τ, each observation is an outlier ±δ (random sign) with the given probability."),
    ("mixture", "分层/混合", "Stratification (mixture)", [_p("delta", "两总体均值差 δ", "Mean gap δ", 2.0), _TAU,
                                                       _p("mix_prob", "来自偏移总体的概率", "Probability of shifted population", 0.5),
                                                       _VARS, _VD],
     "t≥τ 起观测以一定概率来自均值偏移 δ 的第二个总体（如两台设备、两批原料混用）。",
     "From τ, observations come from a second population shifted by δ with the given probability."),
    ("sawtooth", "系统性交替（锯齿）", "Systematic alternation", [_p("delta", "幅度 δ", "Size δ", 1.0), _TAU, _VARS, _VD],
     "均值按 +δ, −δ, +δ… 交替（如两个工位轮流加工）。",
     "Mean alternates +δ, −δ, +δ, … (e.g. two alternating stations)."),
    ("ar_change", "自相关改变", "Autocorrelation change", [_TAU, _p("phi_new", "新的 AR 系数", "New AR coefficient", 0.5)],
     "t≥τ 起 AR(1) 系数变为新值，边际方差保持 1（iid 过程视为原系数 0）；不使用 δ。",
     "From τ the AR(1) coefficient changes, marginal variance kept at 1 (iid treated as φ=0); δ unused."),
    ("shape_change", "分布形状改变（厚尾）", "Distribution shape change", [_TAU, _p("shape_df", "t 分布自由度（> 2）", "t degrees of freedom (> 2)", 3.0)],
     "t≥τ 起噪声换为标准化 t 分布（均值 0、方差 1），均值方差不变但尾部变厚；不使用 δ。",
     "From τ noise switches to a standardized t distribution (same mean and variance, heavier tails); δ unused."),
    ("meas_error", "测量误差增大", "Added measurement error", [_p("delta", "测量误差标准差 δ（≥ 0）", "Measurement error SD δ (≥ 0)", 0.5),
                                                          _TAU, _VARS],
     "t≥τ 起叠加独立的测量误差 δ·ε（如量具磨损）；指定变量时只影响这些变量。",
     "From τ adds independent measurement noise δ·ε (e.g. gauge wear); only chosen variables if given."),
    ("corr_change", "相关结构改变", "Correlation change", [_TAU, _p("corr_new", "新的相关系数", "New correlation", 0.0)],
     "t≥τ 起变量间相关系数变为新值（相关结构类型不变，须正定）；不使用 δ。只用于多元过程。",
     "From τ the correlation ρ changes (same structure type, must stay positive definite); δ unused. Multivariate only."),
    ("sparse_shift", "稀疏偏移（指定变量）", "Sparse shift", [_p("delta", "偏移 δ（马氏距离）", "Shift δ (Mahalanobis)", 1.0), _TAU,
                                                       {**_VARS, "label_zh": "指定变量（必填）", "label_en": "Variables (required)"}, _VD],
     "只在指定的几个变量上发生均值偏移，方向按 dᵀΣ⁻¹d = 1 标准化，δ 为马氏距离。只用于多元过程。",
     "Mean shift on chosen variables only, direction normalised so dᵀΣ⁻¹d = 1. Multivariate only."),
    ("sequential", "依次传播偏移", "Sequential shift", [_p("delta", "偏移 δ（全部加入后的马氏距离）", "Shift δ (final Mahalanobis)", 1.0), _TAU,
                                                    {**_VARS, "label_zh": "按顺序的变量（必填）", "label_en": "Variables in order (required)"},
                                                    _VD, _p("seq_gap", "相邻变量间隔（步）", "Gap between variables", 20)],
     "故障沿指定变量依次出现：第 i 个变量从 τ + i·间隔 起偏移，全部加入后与稀疏偏移相同。只用于多元过程。",
     "Shift appears in the chosen variables one after another, the i-th starting at τ + i·gap. Multivariate only."),
]


def fault_catalog() -> List[Dict[str, Any]]:
    """全部故障类型及其参数（网页据此生成故障选项与输入框）。"""
    return [{"type": t, "name_zh": zh, "name_en": en, "params": [dict(p) for p in params],
             "multivariate_only": t in MULTIVARIATE_ONLY, "desc_zh": dz, "desc_en": de}
            for t, zh, en, params, dz, de in _FAULT_INFO]


def _custom_visible(key: Any) -> bool:
    """多用户时：自定义统计量只对保存它的账号可见（控制图库是整个进程共用的）。"""
    from .resources import multiuser
    if not str(key).startswith("custom_") or not multiuser():
        return True
    try:
        from .method_api import methods_dir
        return (methods_dir() / f"{key}.json").is_file()
    except Exception:
        return False


def _custom_autoload() -> None:
    """第一次用到时把“方法论”页保存的自定义统计量登记到控制图库（每个进程一次；出错不影响其他功能）。"""
    try:
        from .method_api import autoload_once
        autoload_once()
    except Exception:
        pass


def _plugins_autoload() -> None:
    """第一次用到时读取本机插件文件夹（每个进程一次；出错不影响其他功能）。"""
    try:
        from .local_plugins import load_once
        load_once()
    except Exception:
        pass


def parse_chart(d: Dict[str, Any], process: ProcessSpec) -> ChartSpec:
    if not isinstance(d, dict):
        raise InputError(f"控制图设置的格式不对（每张图应为一组设置，收到的是{type_text(d)}），请刷新页面后再试", field="charts")
    ctype = d.get("type")
    if not is_key(ctype) or ctype not in ("shewhart", "ewma", "cusum", "library"):
        raise InputError("控制图须为 shewhart、ewma、cusum 或控制图库中的方法")
    residual = bool(d.get("residual", False))
    if residual and process.model != "ar1":
        raise InputError("残差图只用于 AR(1) 过程")
    if ctype == "library":
        method, params = d.get("method"), d.get("params") or {}
        if not is_key(method):
            raise InputError("控制图库中没有这个方法", field="charts")
        if method not in REGISTRY and str(method).startswith("custom_"):
            _custom_autoload()
        elif method not in REGISTRY:
            _plugins_autoload()
        if method not in REGISTRY or not _custom_visible(method):
            raise InputError("控制图库中没有这个方法")
        if not isinstance(params, dict) or len(params) > max(10, len(REGISTRY[method].PARAMS)):
            raise InputError("控制图参数格式不对")
        try:
            return ChartSpec(type="library", method=method, params=dict(params), residual=residual,
                             phi_model=process.phi if residual else None)
        except ValueError as e:
            raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名
    try:
        return ChartSpec(type=ctype, name=(str(d["name"])[:40] if d.get("name") else None),
                         lam=_num(d, "lambda", 0.1, 0.01, 1.0),
                         limits=d.get("limits", "steady"), k=_num(d, "k", 0.5, 0, 5),
                         headstart=_num(d, "headstart", 0.0, 0, 50), residual=residual,
                         phi_model=process.phi if residual else None)
    except ValueError as e:
        raise InputError(str(e), field=getattr(e, "field", None))  # 里面已带字段名的报错别丢了字段名


def _charts(req: Dict[str, Any], process: ProcessSpec) -> List[ChartSpec]:
    raw = list_field(req, "charts", "控制图列表")
    if len(raw) > LIMITS["charts"]:
        raise InputError(f"一次最多比较 {LIMITS['charts']} 个控制图", field="charts")
    charts = [parse_chart(c, process) for c in raw]
    if not charts:
        raise InputError("请至少选择一个控制图")
    if len(charts) > LIMITS["charts"]:
        raise InputError(f"一次最多比较 {LIMITS['charts']} 个控制图")
    for c in charts:
        fam = REGISTRY[c.method].family if c.type == "library" else "univariate"
        if fam == "ml":
            if c.residual:
                raise InputError("机器学习控制图暂不支持残差选项")
            if process.dim < REGISTRY[c.method].min_dim:
                raise InputError(f"{c.label()} 需要至少 {REGISTRY[c.method].min_dim} 个变量")
            continue
        mv = fam == "multivariate"
        if process.dim > 1 and not mv:
            raise InputError(f"{c.label()} 是单变量控制图；{process.dim} 维过程请选多元控制图")
        if process.dim == 1 and mv:
            raise InputError(f"{c.label()} 是多元控制图；请把变量个数设为 2 以上")
        if mv and c.residual:
            raise InputError("多元控制图暂不支持残差选项")
    labels = [c.label() for c in charts]
    if len(set(labels)) != len(labels):
        raise InputError("控制图设置有重复")
    return charts


def presets() -> Dict[str, Any]:
    return {"presets": PRESETS, "limits": LIMITS}


def methods() -> Dict[str, Any]:
    """控制图库中的方法及其可调参数（网页据此生成参数输入框）。含“方法论”页保存的自定义统计量。"""
    _custom_autoload()
    _plugins_autoload()
    return {"methods": [m for m in list_methods() if _custom_visible(m.get("key", m.get("id", "")))]}


def _stat_list(stat, h: float) -> List[float]:
    """转成可写入 JSON 的数字；"立即报警"类规则产生的无穷大画在控制限上方。"""
    cap = 2.0 * h
    return [round(float(v), 5) if math.isfinite(v) else cap for v in stat]


def path_demo(req: Dict[str, Any]) -> Dict[str, Any]:
    """生成一条序列，按目标 ARL₀ 校准每个控制图的控制限，返回统计量与报警点。"""
    process = parse_process(req.get("process", {}))
    fault = parse_fault(req.get("fault", {}), process=process)
    charts = _charts(req, process)
    length = _num(req, "length", 300, 10, LIMITS["length"], int)
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int)
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    n_cal = _num(req, "n_cal", 2000, 200, LIMITS["n_cal"], int)
    x = simulate_path(process, length, seed, fault)
    out = []
    from ..engine import jobctl
    for ci, chart in enumerate(charts):
        jobctl.check()
        jobctl.report(ci / max(len(charts), 1), f"第 {ci + 1}/{len(charts)} 张图：校准控制限")
        cal = calibrate_h(process, chart, target, n_cal, int(max(20 * target, 2000)), seed, ci)
        r = chart_on_path(chart, x, cal["h"], process)
        out.append({"name": chart.label(), **_chart_display(chart.to_dict()), "h": r["h"], "stat": _stat_list(r["stat"], r["h"]),
                    "alarms": r["alarms"], "first_alarm": r["first_alarm"],
                    "calibration_arl0": cal["calibration_arl0"], "n_cal": n_cal})
    res = {"process": process.label(), "fault": fault.label(), "tau": fault.tau if fault.type != "none" else None,
            "x": [round(float(v), 5) for v in x] if x.ndim == 1 else [[round(float(v), 5) for v in row] for row in x],
            "dim": process.dim, "charts": out, "target_arl0": target, "seed": seed, "length": length,
            "note": "控制限按目标 ARL₀ 用蒙特卡洛校准（同一过程、无故障）；这只是一条路径，报警早晚有偶然性，比较方法请看蒙特卡洛 ARL。"}
    res["interpretation"] = interpret.path_demo(res)
    return res


def arl_study(req: Dict[str, Any]) -> Dict[str, Any]:
    """校准 → 独立在控验证 → 各偏移下的失控 ARL（调用论文级实验引擎）。"""
    process = parse_process(req.get("process", {}))
    charts = _charts(req, process)
    fault_req = obj_field(req, "fault", "故障设置", {"type": "mean_shift"})
    ftype = fault_req.get("type", "mean_shift")
    if ftype == "none":
        raise InputError("ARL 评价需要选择一种故障类型")
    deltas = fault_req.get("deltas", [0.5, 1.0])
    if not isinstance(deltas, list) or not 1 <= len(deltas) <= LIMITS["deltas"]:
        raise InputError(f"偏移量须为 1–{LIMITS['deltas']} 个数字")
    faults = [parse_fault(fault_req, d, process=process) for d in deltas]  # 逐个校验
    target = _num(req, "target_arl0", 370, 10, LIMITS["target_arl0"])
    cfg = {
        "schema": "spc-lab-experiment/1", "seed": _num(req, "seed", 1, 0, 2**31 - 1, int),
        "process": process.to_dict(), "charts": [c.to_dict() for c in charts],
        "calibration": {"mode": "calibrated", "target_arl0": target,
                        "n_cal": _num(req, "n_cal", 5000, 500, LIMITS["n_cal"], int),
                        "n_val": _num(req, "n_val", 5000, 500, LIMITS["n_val"], int),
                        "tolerance": PASS_REL_TOL, "precision": 0.03},
        "faults": [{"type": ftype, "deltas": [f.delta for f in faults], "tau": faults[0].tau,
                    "drift_period": faults[0].drift_period,
                    # 扩展故障参数只在用到时写入，旧故障类型的配置与协议哈希不变
                    **{k: v for k, v in faults[0].to_dict().items() if k in FAULT_EXTRA_FIELDS}}],
        "n_oc": _num(req, "n_oc", 3000, 200, LIMITS["n_oc"], int),
    }
    steady_mode = str(req.get("steady", "conditional"))
    if steady_mode not in ("conditional", "cyclic"):
        raise InputError("稳态口径须为 conditional（条件）或 cyclic（循环）")
    if steady_mode == "cyclic" and faults[0].tau <= 1:
        raise InputError("循环稳态需要故障起点 τ > 1（建议 τ ≥ 50，让控制图先进入稳态）")
    ml_reps = _num(req, "ml_reps", 1, 1, 20, int)
    res = _run_arl_experiment(cfg, process, charts, len(faults))
    rows = []
    for r in res["results"]:
        ic = r["ic_validation"]
        se_comb = math.hypot(ic["mcse"] or 0.0, (r.get("calibration") or {}).get("calibration_mcse") or 0.0)
        rows.append({"name": r["name"], **_chart_display(r["chart"]), "h": r["h"],
                     "arl0": ic["restricted_mean"], "arl0_mcse": ic["mcse"],
                     "status": ic["status"], "chart": r["chart"],
                     **({"limit_basis": (r.get("calibration") or {})["limit_basis"]}
                        if (r.get("calibration") or {}).get("limit_basis") else {}),
                     "pass_band": pass_band(target, se_comb, cfg["calibration"]["tolerance"]),
                     "oc": [{"delta": o["fault"]["delta"], "arl": o["restricted_mean"], "mcse": o["mcse"],
                             "censored": o["censored"], "ced": o.get("restricted_ced"),
                             "ced_mcse": o.get("ced_mcse"), "p_alarm_before_tau": o.get("p_alarm_before_tau")}
                            for o in r["oc"]]})
    _ml_training(rows, cfg, ml_reps)
    # 引擎的提示用内部名（nn_custom(arch=…)、EWMA(lambda=0.1,steady)）：给用户看的换成界面名
    warns = list(res["warnings"])
    for row in sorted(rows, key=lambda x: len(x["name"]), reverse=True):
        if row.get("display") and row["display"] != row["name"]:
            warns = [w.replace(row["name"], row["display"]) if isinstance(w, str) else w for w in warns]
    res["warnings"] = warns
    from .phase1_api import display_names
    dn = {c.label(): display_names(c) for c in charts}
    res["failed"] = [dict(f, **dn.get(f.get("name"), {})) for f in res.get("failed") or []]
    for f in res["failed"]:
        if f.get("display") and f["display"] != f["name"]:
            warns = [w.replace(f["name"], f["display"]) if isinstance(w, str) else w for w in warns]
    res["warnings"] = warns
    if steady_mode == "cyclic":
        _cyclic(rows, process, faults, res["config"])
    out = {"process": process.label(), "fault_type": ftype, "tau": faults[0].tau, "target_arl0": target,
           "results": rows, "warnings": res["warnings"], "protocol_hash": res["protocol_hash"],
           "seconds": res["seconds"], "config": cfg, "failed": res.get("failed", []), "steady": steady_mode,
           "arl_kind": _arl_kind(faults[0].tau, steady_mode),
           "pass_rule": pass_rule_text(target, cfg["calibration"]["tolerance"])}
    out["interpretation"] = interpret.arl_study(out)
    return out


def _chart_display(chart: Dict[str, Any]) -> Dict[str, str]:
    """结果里给用户看的图名（display 中文界面、display_en 英文界面）：和“估计参数”“多图对比”页同一种写法（EWMA（λ=0.1）），
    不露出 EWMA(lambda=0.1,steady)。"""
    from .phase1_api import display_names
    try:
        return display_names(ChartSpec.from_dict(chart))
    except Exception:            # 图名只是展示用，拿不到就退回内部名
        nm = str(chart.get("name") or chart.get("type") or "")
        return {"display": nm, "display_en": nm}


def _run_arl_experiment(cfg: Dict[str, Any], process, charts, n_faults: int) -> Dict[str, Any]:
    """运行 ARL 实验。计算量大且控制图不止一张时，各图放进进程池并行（parallel.py），
    结果与 run_experiment 逐个算完全相同；否则直接调用 run_experiment。两种方式都向后台任务报告进度。"""
    import time as _time
    from ..engine import calcache, experiment as ex, jobctl
    from ..engine.simulate import calibrate_h_key
    from . import parallel
    full = ex._defaults(cfg)
    cal = full["calibration"]
    target, seed = float(cal["target_arl0"]), int(full["seed"])
    keys = [calibrate_h_key(process, c, target, int(cal["n_cal"]), int(cal["horizon"]), seed, ci)
            for ci, c in enumerate(charts)]
    todo = [c for c, k in zip(charts, keys) if calcache.get(k) is None]
    est = len(todo) * process.dim * target * (2.0 * cal["n_cal"] + cal["n_val"] + 0.3 * full["n_oc"] * n_faults)
    if not parallel.worth_parallel(todo, est):
        total, count = max(1, len(charts) * (2 + n_faults)), [0]

        def prog(msg: str) -> None:
            jobctl.check()
            jobctl.report(count[0] / total, msg)
            count[0] += 1
        return run_experiment(cfg, skip_failed=True, progress=prog)
    t_start = _time.time()
    proc = ProcessSpec.from_dict(full["process"])     # 与 run_experiment 一样从规范化配置重建
    tasks = [{"cfg": full, "process": proc, "chart": ChartSpec.from_dict(c), "ci": ci} for ci, c in enumerate(full["charts"])]
    done = parallel.run_charts(parallel.arl_chart, tasks, True)
    results, failed, first_err = [], [], None
    for k, d in zip(keys, done):
        if d["ok"]:
            results.append(d["result"])
            if not d["result"]["calibration"].get("cached"):
                calcache.put(k, d["result"]["calibration"])   # 子进程算的校准放进本进程的缓存
        else:
            first_err = first_err or d.get("exc") or RuntimeError(d["error"])
            failed.append({"name": d["name"], "error": d["error"], "info": d["info"]})
    if failed and not results:
        raise first_err
    out: Dict[str, Any] = {"schema": ex.RESULT_SCHEMA, "protocol_hash": ex.protocol_hash(full), "config": full,
                           "environment": ex.environment(), "process": proc.to_dict(), "results": results,
                           "seconds": round(_time.time() - t_start, 2), "warnings": ex._warnings(full, results)}
    if failed:
        out["failed"] = failed
        out["warnings"] += [f"{f['name']}: 未完成 —— {f['error']}" for f in failed]
    return out


def _arl_kind(tau: int, steady: str) -> Dict[str, str]:
    """结果所用 ARL 口径的说明（界面直接显示）。"""
    if tau <= 1:
        return {"zh": "零状态 ARL：控制图从初值开始，故障从第 1 个点就存在。",
                "en": "Zero-state ARL: the chart starts from its initial value and the fault is present from the first point."}
    if steady == "cyclic":
        return {"zh": f"循环稳态检测延迟：故障从第 τ = {tau} 个点开始；τ 之前的误报只把控制图重置为初值并继续，所有运行都计入。",
                "en": f"Cyclic steady-state delay: the fault starts at τ = {tau}; false alarms before τ reset the chart and the run continues, so every run counts."}
    return {"zh": f"条件检测延迟 CED：故障从第 τ = {tau} 个点开始，只统计 τ 之前没有误报的运行（条件稳态）。",
            "en": f"Conditional expected delay (CED): the fault starts at τ = {tau}; only runs without a false alarm before τ count (conditional steady state)."}


def _is_ml(chart: Dict[str, Any]) -> bool:
    m = chart.get("method")
    return chart.get("type") == "library" and m in REGISTRY and REGISTRY[m].family == "ml"


def _ml_training(rows: List[Dict[str, Any]], cfg: Dict[str, Any], reps: int) -> None:
    """机器学习控制图：标注训练样本量 N；reps > 1 时换训练种子重抽训练样本、各自重新校准，
    报告失控 ARL 在训练样本之间的标准差（训练样本带来的变异，不含在已知参数的 ARL 标准误里）。"""
    ml_rows = [r for r in rows if _is_ml(r["chart"])]
    if not ml_rows:
        return
    for r in ml_rows:
        spec = ChartSpec.from_dict(r["chart"])
        lib = spec.library_chart()
        r["ml"] = {"n_train": int(lib.n_train), "train_seed": int(lib.seed), "reps": 1,
                   "note": f"在 N = {int(lib.n_train)} 个在控观测上训练（训练种子 {int(lib.seed)}）；ARL 的标准误只含运行长度的抽样误差，"
                           "不含换一组训练样本带来的变异" + ("" if reps > 1 else "，可设置“训练样本重复次数”估计这部分变异"),
                   "note_en": f"Trained on N = {int(lib.n_train)} in-control observations (training seed {int(lib.seed)}); the SE covers run-length "
                              "sampling only, not the variation from a different training sample"
                              + ("" if reps > 1 else "; set the training-sample repetitions to estimate it")}
    if reps <= 1:
        return
    per = {r["name"]: [r] for r in ml_rows}
    for k in range(1, reps):
        charts = []
        for r in ml_rows:
            c = dict(r["chart"])
            c["params"] = dict(c.get("params") or {}, seed=int(r["ml"]["train_seed"]) + 1000 * k)
            charts.append(c)
        sub = run_experiment(dict(cfg, charts=charts), skip_failed=True)
        for r, rr in zip(ml_rows, sub["results"]):
            ic = rr["ic_validation"]
            per[r["name"]].append({"arl0": ic["restricted_mean"], "oc": [{"arl": o["restricted_mean"]} for o in rr["oc"]]})
    for r in ml_rows:
        reps_r = per[r["name"]]
        R = len(reps_r)
        a0 = np.array([x["arl0"] for x in reps_r], float)
        oc = np.array([[o["arl"] for o in x["oc"]] for x in reps_r], float)
        sd = oc.std(axis=0, ddof=1)
        r["ml"].update({"reps": R, "arl0_reps": [float(v) for v in a0],
                        "oc_mean": [float(v) for v in oc.mean(axis=0)], "oc_sd_between": [float(v) for v in sd],
                        "oc_se_total": [float(v) for v in sd / math.sqrt(R)],
                        "note": f"在 N = {r['ml']['n_train']} 个在控观测上训练，换 {R} 组训练样本各自重新校准到目标 ARL₀；"
                                "“训练间 SD”是失控 ARL 在训练样本之间的标准差，“总 SE”= 训练间 SD/√R（已含训练样本的变异）",
                        "note_en": f"Trained on N = {r['ml']['n_train']} in-control observations; {R} training samples, each recalibrated "
                                   "to the target ARL₀. 'Between-training SD' is the SD of ARL₁ across training samples; "
                                   "'total SE' = SD/√R (includes training-sample variation)"})
        for j, o in enumerate(r["oc"]):
            o["arl_train_mean"] = float(oc[:, j].mean())
            o["arl_train_sd"] = float(sd[j])
            o["arl_train_se"] = float(sd[j] / math.sqrt(R))


def _cyclic(rows: List[Dict[str, Any]], process: ProcessSpec, faults, cfg: Dict[str, Any]) -> None:
    from ..engine.simulate import make_rng
    from ..engine.steady import cyclic_delays
    n, horizon = int(cfg["n_oc"]), int(cfg["horizon_oc"])
    for ci, r in enumerate(rows):
        spec = ChartSpec.from_dict(r["chart"])
        for fi, (o, f) in enumerate(zip(r["oc"], faults)):
            try:
                c = cyclic_delays(process, spec, float(r["h"]), n, horizon, make_rng(int(cfg["seed"]), 61, fi), f)
            except ValueError as e:
                o["steady_error"] = str(e)
                continue
            o["steady_ced"], o["steady_ced_se"] = c["steady_ced"], c["steady_ced_se"]
            o["false_alarms_before_tau"] = c["false_alarms_before_tau"]


# ====================================================================== 数据集
from .store import STORE, DataError  # noqa: E402


def _dataset(req: Dict[str, Any]):
    try:
        return STORE.get(req.get("dataset"))
    except DataError as e:
        raise InputError(str(e))


def data_list(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return {"datasets": STORE.list(), "capacity": STORE.capacity()}


_NOISE_ZH = {"normal": "正态", "t": "t 分布", "gamma": "伽马（右偏）", "lognormal": "对数正态（右偏）"}
_NOISE_EN = {"normal": "normal", "t": "t", "gamma": "gamma (right-skewed)", "lognormal": "lognormal (right-skewed)"}


def describe_generation(process, fault, length: int, seed: int, mean: float, sd: float) -> Dict[str, Any]:
    """数据生成器用到的完整参数，写成人能读的中英文（生成前显示在页面上，生成后存进数据集的元信息）。"""
    nz = {"normal": "", "t": f"（自由度 {process.df:g}）", "gamma": f"（形状 {process.gamma_shape:g}）",
          "lognormal": f"（σ = {process.lognorm_sigma:g}）"}[process.noise]
    nz_en = {"normal": "", "t": f" (df {process.df:g})", "gamma": f" (shape {process.gamma_shape:g})",
             "lognormal": f" (σ = {process.lognorm_sigma:g})"}[process.noise]
    model = "独立同分布" if process.model == "iid" else f"AR(1) 自相关，φ = {process.phi:g}"
    model_en = "i.i.d." if process.model == "iid" else f"AR(1), φ = {process.phi:g}"
    if process.dim > 1:
        dims = f"{process.dim} 个变量，{'等相关' if process.corr_type == 'equi' else '递减相关'} ρ = {process.corr:g}"
        dims_en = f"{process.dim} variables, {'equicorrelated' if process.corr_type == 'equi' else 'decaying'} ρ = {process.corr:g}"
    else:
        dims, dims_en = "单变量", "univariate"
    proc_zh = f"{model}，{_NOISE_ZH[process.noise]}噪声{nz}，{dims}"
    proc_en = f"{model_en}, {_NOISE_EN[process.noise]} noise{nz_en}, {dims_en}"
    info = next((x for x in _FAULT_INFO if x[0] == fault.type), None)
    fz, fe = (info[1], info[2]) if info else (fault.type, fault.type)
    if fault.type == "none":
        f_zh, f_en = "无故障（全程在控）", "No fault (in control throughout)"
    else:
        uses_delta = info is None or any(q["key"] == "delta" for q in info[3])
        dz = f"，δ = {fault.delta:g}" if uses_delta else ""
        # 数字落到数据上是多少：标准差放大写倍数，漂移写每行多少 σ、第几行到 δσ
        dz_en = f", δ = {fault.delta:g}" if uses_delta else ""
        if fault.type in ("sd_scale", "variance_scale"):
            k = 1 + fault.delta if fault.type == "sd_scale" else math.sqrt(max(0.0, 1 + fault.delta))
            dz += f"（标准差变成原来的 {k:.4g} 倍）"
            dz_en += f" (SD becomes {k:.4g} times the original)"
        elif fault.type == "drift" and process.dim == 1:
            per = float(fault.drift_period)
            dz += f"（每行增加 {fault.delta / per:.4g}σ，{per:g} 行后偏移到 {fault.delta:g}σ，之后继续增加）"
            dz_en += f" (adds {fault.delta / per:.4g}σ per row, reaches {fault.delta:g}σ after {per:g} rows and keeps growing)"
        f_zh = f"{fz}{dz}，从第 {fault.tau} 行开始（共 {length} 行，前 {min(fault.tau - 1, length)} 行在控）"
        f_en = f"{fe}{dz_en}, starting at row {fault.tau} (of {length}; the first {min(fault.tau - 1, length)} rows are in control)"
        if fault.tau > length:
            f_zh += "；起点超过行数，数据里其实没有故障"
            f_en += "; the start is beyond the last row, so the data contain no fault"
    return {"process_zh": proc_zh, "process_en": proc_en, "fault_zh": f_zh, "fault_en": f_en,
            "fault_free": fault.type == "none" or fault.tau > length,
            "other_zh": f"{length} 行，随机种子 {seed}，换算到均值 {mean:g}、标准差 {sd:g}",
            "other_en": f"{length} rows, seed {seed}, rescaled to mean {mean:g} and SD {sd:g}"}


def data_simulate(req: Dict[str, Any]) -> Dict[str, Any]:
    """数据页的通用生成器：按请求里明确给出的过程与故障生成一个数据集（不再悄悄沿用“单条路径与 ARL”页的设置；
    没给故障时就是无故障）。dry_run = true 时只返回将要使用的完整参数，供页面在生成前显示。"""
    process = parse_process(req.get("process", {}))
    fault = parse_fault(req.get("fault") or {"type": "none"}, process=process)
    length = _num(req, "length", 300, 10, LIMITS["length"] * 20, int, label="行数")
    seed = _num(req, "seed", 1, 0, 2**31 - 1, int, label="随机种子")
    shift = _num(req, "mean", 0.0, -1e9, 1e9, label="均值")
    sd = req.get("sd", 1.0)
    if isinstance(sd, (int, float)) and not isinstance(sd, bool) and sd == 0:
        raise InputError("标准差须大于 0（标准差为 0 时数据全相同，没法做控制图和能力分析）", field="sd")
    scale = _num(req, "sd", 1.0, 1e-12, 1e9, label="标准差")
    desc = describe_generation(process, fault, length, seed, shift, scale)
    if req.get("dry_run"):
        return {"settings": desc}
    x = simulate_path(process, length, seed, fault) * scale + shift
    cols: Dict[str, Any] = {"t": np.arange(1, length + 1, dtype=float)}
    if x.ndim == 1:
        cols["x"] = x
    else:
        for j in range(x.shape[1]):
            cols[f"x{j + 1}"] = x[:, j]
    name = str(req.get("name") or f"模拟：{process.label()}，{fault.label()}")
    meta = {"process": process.label(), "fault": fault.label(), "seed": seed, "length": length,
            "tau": fault.tau if fault.type != "none" else None, "mean": shift, "sd": scale,
            "generator_settings": desc}
    # 保存完整请求参数，存入“我的数据集”后可以原样重新生成
    meta["request"] = {k: req[k] for k in ("process", "fault", "length", "seed", "mean", "sd") if k in req}
    try:
        ds = STORE.add(name, cols, "simulated", meta)
    except DataError as e:
        raise InputError(str(e))
    return {"dataset": ds.info(), "datasets": STORE.list(), "settings": desc}


def _cell(v):
    if isinstance(v, (float, np.floating)):
        return round(float(v), 10) if math.isfinite(v) else None
    return v


def data_preview(req: Dict[str, Any]) -> Dict[str, Any]:
    ds = _dataset(req)
    offset = _num(req, "offset", 0, 0, max(ds.rows - 1, 0), int)
    limit = _num(req, "limit", 100, 1, 500, int)
    names = list(ds.columns)
    rows = [[_cell(ds.columns[c][i]) for c in names] for i in range(offset, min(offset + limit, ds.rows))]
    return {"dataset": ds.info(), "summary": ds.summary(), "offset": offset, "rows": rows}


def data_export(req: Dict[str, Any]) -> Dict[str, Any]:
    """把数据集转成 CSV 文本（网页端加上 BOM 后下载，Excel 能正确显示中文）。缺失值写成空白。"""
    import csv
    import io
    ds = _dataset(req)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(list(ds.columns))
    cols = [ds.columns[c] for c in ds.columns]
    num = [ds.is_numeric(c) for c in ds.columns]
    def cell(v, numeric):
        if not numeric:
            return v
        v = float(v)
        if not np.isfinite(v):
            return ""
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    for i in range(ds.rows):
        w.writerow([cell(col[i], n) for col, n in zip(cols, num)])
    safe = "".join(ch for ch in ds.name if ch not in '\\/:*?"<>|')[:80] or "数据集"
    return {"filename": f"{safe}.csv", "csv": buf.getvalue()}


def data_delete(req: Dict[str, Any]) -> Dict[str, Any]:
    try:
        STORE.remove(req.get("dataset"))
    except DataError as e:
        raise InputError(str(e))
    return {"datasets": STORE.list()}


# ---------------------------------------------------------------------- 导入文件
import secrets  # noqa: E402
import threading  # noqa: E402
from collections import OrderedDict  # noqa: E402

from . import importer  # noqa: E402

from .resources import PerAccount  # noqa: E402

# 已上传、待确认的文件（只留最近 5 个；多用户时每个账号各一份）
_UPLOADS: "OrderedDict[str, Dict[str, Any]]" = PerAccount.of(OrderedDict)
_UP_LOCK = threading.Lock()


def data_upload(data: bytes, filename: str = "") -> Dict[str, Any]:
    """第一步：读取文件，返回工作表列表和前 20 行原始内容，供用户选工作表、确认列名行。"""
    try:
        parsed = importer.read_file(data, filename)
    except importer.ImportError_ as e:
        raise InputError(str(e))
    token = secrets.token_hex(8)
    with _UP_LOCK:
        _UPLOADS[token] = {"filename": filename, **parsed}
        while len(_UPLOADS) > 5:
            _UPLOADS.popitem(last=False)
    return {"token": token, "kind": parsed["kind"], "note": parsed["note"], "filename": filename,
            "sheets": [{"name": s["name"], "rows": len(s["rows"]), "preview": [r[:30] for r in s["rows"][:20]]}
                       for s in parsed["sheets"]]}


def data_import(req: Dict[str, Any]) -> Dict[str, Any]:
    """第二步：按选定的工作表、列名行和跳过行数生成数据集。"""
    with _UP_LOCK:
        up = _UPLOADS.get(str(req.get("token")))
    if up is None:
        raise InputError("上传的文件已过期，请重新选择文件")
    names = [s["name"] for s in up["sheets"]]
    sheet = req.get("sheet", names[0])
    if sheet not in names:
        raise InputError("没有这个工作表")
    rows = up["sheets"][names.index(sheet)]["rows"]
    try:
        cols = importer.to_columns(rows, header=bool(req.get("header", True)),
                                   skip=_num(req, "skip", 0, 0, max(len(rows) - 1, 0), int),
                                   check_ragged=up.get("kind") != "xlsx")
    except importer.ImportError_ as e:
        raise InputError(str(e))
    base_name = (up["filename"] or "导入数据").rsplit(".", 1)[0]
    name = str(req.get("name") or (base_name if len(names) == 1 else f"{base_name} · {sheet}"))
    meta = {"file": up["filename"], "sheet": sheet if up["kind"] == "xlsx" else None, "note": up["note"]}
    try:
        ds = STORE.add(name, cols["columns"], "imported", meta)
    except DataError as e:
        raise InputError(str(e))
    # 导入的数据只在内存里：按设置自动存进“我的数据集”（只新建，不覆盖）；没存时网页会明确提示“关掉会丢失”
    from .library import auto_save_import
    # 网页把导入框里勾选框当时的状态一起发来：以它为准（设置的保存请求可能还没落地）
    want = req.get("auto_save")
    lib = auto_save_import(ds, want if isinstance(want, bool) else None)
    # 读列时的提醒（各行字段数不一致、某列有读不成数字的格子……）也带回去，网页在“已导入”后面写出来
    return {"dataset": ds.info(), "datasets": STORE.list(), "library": lib, "warnings": cols.get("warnings") or []}


# ---------------------------------------------------------------------- 数据整理（生成新数据集，原数据不变）
def _cols_arg(req: Dict[str, Any], ds, key: str = "columns", numeric: bool = False, min_n: int = 1) -> List[str]:
    cols = req.get(key) or []
    if not isinstance(cols, list) or not min_n <= len(cols) <= 500:
        raise InputError(f"请至少选择 {min_n} 列")
    for c in cols:
        if c not in ds.columns:
            raise InputError(f"没有列「{c}」")
        if numeric and not ds.is_numeric(c):
            raise InputError(f"列「{c}」不是数值列")
    return cols


def _diff_columns(req: Dict[str, Any], ds):
    """一阶差分：所选数值列 y_t − y_{t−1}。给出分组列 group 时在每组内按原来的行序做（组可以不连续），
    每组的第一行没有前一行，删去（不分组时只删整份数据的第一行）。keep = True 时保留原列，差分放进新列「列名_diff」。
    前一行或本行缺失时差分记为缺失（行保留）。其余列（标签、时间等）照搬留下的行。"""
    use = _cols_arg(req, ds, numeric=True)
    group = req.get("group") or None
    if group is not None:
        if not isinstance(group, str) or group not in ds.columns:
            raise InputError("分组列不在这份数据里", field="group")
        if group in use:
            raise InputError("分组列也在要差分的列里：请在列里取消它", field="group")
    keep_orig = bool(req.get("keep"))
    n = ds.rows
    if group is None:
        gid = np.zeros(n, dtype=int)
        n_groups = 1
    else:
        gv = ds.numeric(group).tolist() if ds.is_numeric(group) else ds.text(group)
        keys: Dict[Any, int] = {}
        gid = np.array([keys.setdefault("" if (isinstance(v, float) and math.isnan(v)) else v, len(keys)) for v in gv])
        n_groups = len(keys)
    prev = np.full(n, -1)                 # 同组的前一行（-1：本组第一行）
    last: Dict[int, int] = {}
    for i in range(n):
        g = int(gid[i])
        prev[i] = last.get(g, -1)
        last[g] = i
    keep = prev >= 0
    if not keep.any():
        raise InputError("每组都只有一行，差分后没有剩下的行" if group else "数据只有一行，差分后没有剩下的行")
    out: Dict[str, Any] = OrderedDict()
    pv = np.where(keep, prev, 0)
    for c, col in ds.columns.items():
        part = col[keep] if isinstance(col, np.ndarray) else [v for v, k in zip(col, keep) if k]
        if c in use and not keep_orig:
            x = np.asarray(col, dtype=float)
            out[c] = (x - x[pv])[keep]
        else:
            out[c] = part
    if keep_orig:
        for c in use:
            name = f"{c}_diff"
            while name in out:
                name += "_"
            x = np.asarray(ds.columns[c], dtype=float)
            out[name] = (x - x[pv])[keep]
    dropped = int((~keep).sum())
    cz = "、".join(use)
    if group is None:
        note = f"对 {cz} 做一阶差分（本行减上一行），删去了第 1 行（没有上一行），剩 {int(keep.sum())} 行"
    else:
        note = (f"在「{group}」的每组内对 {cz} 做一阶差分，{n_groups} 组各删去本组的第一行，共删去 {dropped} 行，"
                f"剩 {int(keep.sum())} 行")
    note += "；差分后的值不能再按原量纲读（例如温度差分是每个采样间隔的变化量）"
    ce = ", ".join(use)
    if group is None:
        en = (f"First difference of {ce} (each row minus the previous one); row 1 was dropped (no previous row), "
              f"{int(keep.sum())} rows left")
    else:
        en = (f"First difference of {ce} within each group of “{group}”; the first row of each of the {n_groups} groups "
              f"was dropped, {dropped} rows in all, {int(keep.sum())} rows left")
    en += "; differenced values are changes per sampling interval, not values in the original units"
    return out, "一阶差分" + (f"（按{group}分组）" if group else ""), (note, en)


def data_transform(req: Dict[str, Any]) -> Dict[str, Any]:
    """op = select（只保留这些列）/ dropna（删去所选列有缺失的行）/ subgroup（按固定大小加子组列）
    / stack（多列合成一列：宽表转长表，行号作为子组）/ diff（所选数值列一阶差分，可按组，每组删第一行）。"""
    ds = _dataset(req)
    op = req.get("op")
    cols: Dict[str, Any] = OrderedDict()
    note = note_en = None
    if op == "select":
        for c in _cols_arg(req, ds):
            cols[c] = ds.columns[c]
        desc = "选列"
    elif op == "dropna":
        use = _cols_arg(req, ds)
        keep = np.ones(ds.rows, dtype=bool)
        for c in use:
            col = ds.columns[c]
            keep &= np.isfinite(col) if ds.is_numeric(c) else np.array([v != "" for v in col])
        if not keep.any():
            raise InputError("删去缺失值后没有剩下的行")
        for c, col in ds.columns.items():
            cols[c] = col[keep] if isinstance(col, np.ndarray) else [v for v, k in zip(col, keep) if k]
        desc = f"删去 {int((~keep).sum())} 行缺失"
    elif op == "subgroup":
        n = _num(req, "size", 5, 1, 10000, int)
        cols.update(ds.columns)
        given = str(req.get("name") or "").strip()
        # 不悄悄覆盖已有的列（g1-15）：自己填的列名已存在就报错；默认名“子组”已存在就换一个不重名的
        if given and given in ds.columns:
            raise InputError(f"已经有一列叫「{given}」：新加的子组列请换一个列名（原来那列不会被覆盖）", field="name")
        name = given or "子组"
        renamed = None
        if name in ds.columns:
            cand = f"子组（每{n}行）"
            k = 2
            while cand in ds.columns:
                cand = f"子组（每{n}行）{k}"
                k += 1
            renamed, name = name, cand
        cols[name] = (np.arange(ds.rows) // n + 1).astype(float)
        desc = f"每 {n} 行一组"
        note = f"每 {n} 行一个子组" + (f"，最后一组只有 {ds.rows % n} 行" if ds.rows % n else "")
        if renamed:
            note += f"；原数据已有「{renamed}」列（保留不动），新加的子组列叫「{name}」"
    elif op == "stack":
        use = _cols_arg(req, ds, numeric=True, min_n=2)
        vals = np.column_stack([ds.columns[c] for c in use])
        cols["子组"] = np.repeat(np.arange(1, ds.rows + 1, dtype=float), len(use))
        cols["来源列"] = [c for _ in range(ds.rows) for c in use]
        vname = str(req.get("name") or "值")
        if vname in cols:       # 不能和“子组”“来源列”同名，否则会把它们覆盖
            raise InputError(f"合成后的值列不能叫「{vname}」（这个名字已用作子组编号或来源列），请换一个列名", field="name")
        cols[vname] = vals.ravel()
        desc = f"{len(use)} 列合成一列"
    elif op == "diff":
        cols, desc, (note, note_en) = _diff_columns(req, ds)
    else:
        raise InputError("不支持的整理操作")
    try:
        new = STORE.add(str(req.get("new_name") or f"{ds.name}（{desc}）"), cols, ds.source,
                        {**{k: v for k, v in ds.meta.items() if not isinstance(v, dict)}, "from": ds.name, "op": desc,
                         **({"op_note": note} if op == "diff" else {})})
    except DataError as e:
        raise InputError(str(e))
    return {"dataset": new.info(), "datasets": STORE.list(), "note": note or desc, **({"note_en": note_en} if note_en else {})}
