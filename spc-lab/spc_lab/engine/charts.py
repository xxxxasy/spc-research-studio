"""控制图统计量（向量化）。统计量均按在控边际方差 1 标准化，报警规则统一为 stat > h。

- shewhart: |y_t|
- ewma:     z_t = λy_t + (1-λ)z_{t-1}，z_0 = 0；stat = |z_t| / sqrt(λ/(2-λ) · c_t)，
            limits="steady" 时 c_t = 1（与 R spc 的 limits="fix" 一致），"time" 时 c_t = 1-(1-λ)^{2t}
- cusum:    C⁺_t = max(0, C⁺_{t-1} + y_t - k)，C⁻_t = max(0, C⁻_{t-1} - y_t - k)，stat = max(C⁺, C⁻)；
            headstart 为绝对 σ 单位的起点（不是 h 的比例）
- library:  控制图库 spc_lab.charts 中的方法（method 为名称，params 为参数），统计量由库定义
- plugin:   外部方法文件（由智能体编写，经沙箱检查），类 Method(n, params) 提供 update(x, t) 与 keep(mask)

输入 y_t：residual=False 时 y_t = x_t；residual=True 时为 AR(1) 标准化残差
    y_1 = x_1（边际方差为 1），y_t = (x_t − φ x_{t−1}) / sqrt(1−φ²)，t ≥ 2，φ 取 phi_model（已知参数情形）。
自相关数据下这些标准化只是尺度约定，控制限必须通过校准确定。
"""
from __future__ import annotations

import importlib.util
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

CHART_TYPES = ("shewhart", "ewma", "cusum", "library", "plugin")


@dataclass(frozen=True)
class ChartSpec:
    type: str
    name: Optional[str] = None
    lam: float = 0.1
    limits: str = "steady"     # EWMA: steady | time
    k: float = 0.5
    headstart: float = 0.0
    residual: bool = False
    phi_model: Optional[float] = None
    method: Optional[str] = None  # library: 控制图库中的方法名
    plugin_path: Optional[str] = None
    params: Optional[Dict[str, Any]] = None
    h: Optional[float] = None  # 固定控制限；校准模式下忽略
    h_hi: Optional[float] = None  # 校准搜索初始上界（插件可指定）

    def __post_init__(self):
        if self.type not in CHART_TYPES:
            raise ValueError(f"不支持的控制图 {self.type}")
        if self.type == "ewma":
            if not 0 < self.lam <= 1:
                raise ValueError("EWMA 需要 0 < λ ≤ 1")
            if self.limits not in ("steady", "time"):
                raise ValueError("EWMA limits 须为 steady 或 time")
        if self.type == "cusum":
            if self.k < 0:
                raise ValueError("CUSUM 需要 k ≥ 0")
            if self.headstart < 0:
                raise ValueError("CUSUM 起点不能为负")
        if self.residual:
            if self.type == "plugin":
                raise ValueError("插件方法自行处理输入，不使用 residual 选项")
            if self.phi_model is None or not abs(self.phi_model) < 1:
                raise ValueError("残差图需要 |phi_model| < 1")
        if self.type == "library":
            self.library_chart()  # 名称与参数不合法时在此报错
        if self.type == "plugin" and not self.plugin_path:
            raise ValueError("插件方法需要 plugin_path")
        if self.h is not None and not self.h > 0:
            raise ValueError("控制限 h 须为正")

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ChartSpec":
        d = dict(d)
        if "lambda" in d:
            d["lam"] = d.pop("lambda")
        return cls(**d)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def library_chart(self):
        from ..charts import get_chart
        if not self.method:
            raise ValueError("library 类型需要 method")
        return get_chart(self.method, self.params)

    def label(self) -> str:
        if self.name:
            return self.name
        pre = f"Res-" if self.residual else ""
        if self.type == "library":
            return pre + self.library_chart().label()
        if self.type == "ewma":
            return f"{pre}EWMA(lambda={self.lam:g},{self.limits})"
        if self.type == "cusum":
            hs = f",hs={self.headstart:g}" if self.headstart else ""
            return f"{pre}CUSUM(k={self.k:g}{hs})"
        if self.type == "plugin":
            return f"Plugin({Path(self.plugin_path).stem})"
        return f"{pre}Shewhart"

    def initial_h_hi(self, process=None) -> float:
        """校准搜索的初始上界（不足时自动放大）。多元控制图按过程维数给出。"""
        if self.h_hi:
            return float(self.h_hi)
        if self.type == "library":
            ch = self.library_chart()
            if ch.family == "ml" and process is not None:
                ch.train_on_process(process)
            elif ch.family == "multivariate" and getattr(process, "dim", 1) > 1:
                ch.set_incontrol(np.zeros(process.dim), process.covariance())
            return float(ch.h_hi)
        return {"shewhart": 3.5, "ewma": 3.5, "cusum": 6.0, "plugin": 3.5}[self.type]


class ChartState:
    def __init__(self, spec: ChartSpec, n: int, process=None):
        """process：所监控过程的 ProcessSpec。多元控制图据此取在控协方差（参数已知情形）。"""
        self.spec = spec
        dim = getattr(process, "dim", 1)
        family = spec.library_chart().family if spec.type == "library" else "univariate"
        multivariate = family == "multivariate"
        if family == "ml":
            if spec.residual:
                raise ValueError("机器学习控制图暂不支持残差选项（模型直接在原始数据上训练）")
            if process is None:
                raise ValueError("机器学习控制图需要知道过程设置，以便抽取第一阶段训练数据")
        elif dim > 1 and not multivariate:
            raise ValueError(f"{spec.label()} 是单变量控制图，不能用于 {dim} 维过程")
        if multivariate and process is not None and dim == 1:
            raise ValueError(f"{spec.label()} 是多元控制图，过程须至少 2 维")
        if multivariate and spec.residual:
            raise ValueError("多元控制图暂不支持残差选项")
        if spec.residual:
            self.prev = np.zeros(n)
            self.res_sd = np.sqrt(1.0 - spec.phi_model ** 2)
        if spec.type == "ewma":
            self.z = np.zeros(n)
            self.var_ss = spec.lam / (2.0 - spec.lam)
        elif spec.type == "cusum":
            self.cp = np.full(n, float(spec.headstart))
            self.cm = np.full(n, float(spec.headstart))
        elif spec.type == "library":
            self.lib = spec.library_chart()
            if family == "ml":
                self.lib.train_on_process(process)
            elif multivariate:
                if process is None:
                    raise ValueError("多元控制图需要知道过程的协方差")
                self.lib.set_incontrol(np.zeros(dim), process.covariance())
            self.lst = self.lib.start(n)

    def _input(self, x: np.ndarray, t: int) -> np.ndarray:
        if not self.spec.residual:
            return x
        y = x if t == 1 else (x - self.spec.phi_model * self.prev) / self.res_sd
        self.prev = x
        return y

    def update(self, x: np.ndarray, t: int) -> np.ndarray:
        s = self.spec
        y = self._input(x, t)
        if s.type == "shewhart":
            return np.abs(y)
        if s.type == "library":
            return self.lib.step(self.lst, y, t)
        if s.type == "ewma":
            self.z = s.lam * y + (1.0 - s.lam) * self.z
            v = self.var_ss
            if s.limits == "time":
                v = v * (1.0 - (1.0 - s.lam) ** (2 * t))
            return np.abs(self.z) / np.sqrt(v)
        self.cp = np.maximum(0.0, self.cp + y - s.k)
        self.cm = np.maximum(0.0, self.cm - y - s.k)
        return np.maximum(self.cp, self.cm)

    def keep(self, mask: np.ndarray) -> None:
        if self.spec.residual:
            self.prev = self.prev[mask]
        if self.spec.type == "ewma":
            self.z = self.z[mask]
        elif self.spec.type == "cusum":
            self.cp = self.cp[mask]
            self.cm = self.cm[mask]
        elif self.spec.type == "library":
            self.lst = self.lib.select(self.lst, mask)


class PluginState:
    """包装插件方法，检查其输出形状与数值。插件文件必须先通过沙箱静态检查。"""

    _cache: Dict[str, Any] = {}

    def __init__(self, spec: ChartSpec, n: int):
        cls = self._load(spec.plugin_path)
        self.m = cls(n, dict(spec.params or {}))
        self.n = n

    @classmethod
    def _load(cls, path: str):
        if path not in cls._cache:
            sp = importlib.util.spec_from_file_location(f"spc_plugin_{abs(hash(path))}", path)
            mod = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(mod)
            if not hasattr(mod, "Method"):
                raise ValueError("插件文件必须定义类 Method")
            cls._cache[path] = mod.Method
        return cls._cache[path]

    def update(self, x: np.ndarray, t: int) -> np.ndarray:
        s = np.asarray(self.m.update(x, t), dtype=float)
        if s.shape != x.shape:
            raise ValueError(f"插件 update 返回形状 {s.shape}，应为 {x.shape}")
        if not np.all(np.isfinite(s)):
            raise ValueError("插件统计量出现 NaN 或无穷")
        return s

    def keep(self, mask: np.ndarray) -> None:
        self.m.keep(mask)


def make_chart_state(spec: ChartSpec, n: int, process=None):
    if spec.type == "plugin":
        if getattr(process, "dim", 1) > 1:
            raise ValueError("插件方法暂只支持单变量过程")
        return PluginState(spec, n)
    return ChartState(spec, n, process)
