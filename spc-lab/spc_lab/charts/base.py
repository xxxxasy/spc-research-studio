"""控制图库的统一接口。

每个控制图是一个类，参数全部可调（PARAMS 声明名称、默认值、范围和中文说明），并提供两种用法：

1. 真实数据（第一阶段估计 → 第二阶段监控）
       chart = get_chart("ewma", lam=0.1)
       chart.fit(phase1)              # 估计在控中心与尺度
       res = chart.monitor(phase2, h) # 统计量序列、报警时刻
2. 蒙特卡洛（向量化，一次推进 n 条路径）
       state = chart.start(n); stat = chart.step(state, y_t, t); state = chart.select(state, mask)
   这套接口由引擎的 ChartSpec(type="library", method=..., params=...) 调用，因此库里的每个图
   都能用同一个 calibrate_h 校准到相同的目标 ARL₀，再做公平比较。

约定
- step 接收已标准化的观测 y（在控时均值 0、方差 1），返回长度 n 的非负统计量，报警规则统一为 stat > h。
- fit 只估计中心与尺度；蒙特卡洛默认是"参数已知"情形（中心 0、尺度 1）。
- 状态是一个 dict，其中第一维为 n 的数组在 select 时按路径筛选，其余值原样保留。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Optional, Tuple

import numpy as np

D2_MR = 1.128379  # 移动极差（n=2）的 d2 常数 = 2/√π


@dataclass(frozen=True)
class Param:
    name: str
    default: Any
    label: str
    help: str = ""
    kind: str = "float"            # float | int | bool | choice
    lo: Optional[float] = None
    hi: Optional[float] = None
    lo_open: bool = False          # True 表示下界不可取
    choices: Tuple[str, ...] = field(default_factory=tuple)

    def disp(self) -> str:
        """报错里用的名字：界面上看得到的中文名，例如“训练轮数”；没有可读的中文名时才写“参数 epochs ”。"""
        lab = (self.label or "").strip()
        if lab and lab != self.name and "$" not in lab and "\\" not in lab:
            return lab if "\u4e00" <= lab[-1] <= "\u9fff" or lab[-1] in "）」”" else lab + " "
        return f"参数 {self.name} "

    def coerce(self, v: Any) -> Any:
        if self.kind == "bool":
            if isinstance(v, bool):
                return v
            if v in (0, 1, "0", "1", "true", "false", "True", "False"):
                return str(v).lower() in ("1", "true")
            raise ValueError(f"{self.disp()}须为真/假")
        if self.kind == "choice":
            if v not in self.choices:
                raise ValueError(f"{self.disp()}须为 {', '.join(self.choices)} 之一")
            return v
        try:
            x = int(v) if self.kind == "int" else float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{self.disp()}须为数字")
        if self.kind == "int" and float(v) != x:
            raise ValueError(f"{self.disp()}须为整数")
        if x != x or x in (float("inf"), float("-inf")):
            raise ValueError(f"{self.disp()}须为有限数字")
        if self.lo is not None and (x < self.lo or (self.lo_open and x == self.lo)):
            raise ValueError(f"{self.disp()}须{'大于' if self.lo_open else '不小于'} {self.lo:g}")
        if self.hi is not None and x > self.hi:
            raise ValueError(f"{self.disp()}须不大于 {self.hi:g}")
        return x

    def schema(self) -> Dict[str, Any]:
        d = asdict(self)
        d["choices"] = list(self.choices)
        return d


class Chart:
    key: str = ""
    title: str = ""
    family: str = "univariate"
    detects: str = ""          # 主要针对的失控类型
    reference: str = ""        # 文献出处
    note: str = ""             # 使用提示
    PARAMS: Tuple[Param, ...] = ()
    h_hi: float = 3.5          # 校准搜索的初始上界（不足时自动放大）

    def __init__(self, **params: Any):
        known = {p.name: p for p in self.PARAMS}
        unknown = set(params) - set(known)
        if unknown:
            raise ValueError(f"{self.key} 没有参数 {', '.join(sorted(unknown))}")
        self.params: Dict[str, Any] = {n: p.coerce(params.get(n, p.default)) for n, p in known.items()}
        self.check()
        self.center = 0.0
        self.scale = 1.0
        self.fitted = False

    # ---- 子类可覆盖 ----
    def check(self) -> None:
        """参数之间的联合约束。"""

    def start(self, n: int) -> Dict[str, Any]:
        raise NotImplementedError

    def step(self, state: Dict[str, Any], y: np.ndarray, t: int) -> np.ndarray:
        raise NotImplementedError

    # ---- 通用实现 ----
    def __getattr__(self, name: str) -> Any:
        params = self.__dict__.get("params")
        if params is not None and name in params:
            return params[name]
        raise AttributeError(name)

    def select(self, state: Dict[str, Any], mask: np.ndarray) -> Dict[str, Any]:
        n = mask.shape[0]
        return {k: (v[mask] if isinstance(v, np.ndarray) and v.ndim >= 1 and v.shape[0] == n else v)
                for k, v in state.items()}

    def label(self) -> str:
        shown = []
        for p in self.PARAMS:
            v = self.params[p.name]
            if v == p.default and p.kind in ("bool", "choice", "int"):
                continue
            shown.append(f"{p.name}={v:g}" if isinstance(v, float) else f"{p.name}={v}")
        return f"{self.key}({','.join(shown)})" if shown else self.key

    def describe(self) -> Dict[str, Any]:
        return {"key": self.key, "title": self.title, "family": self.family, "min_dim": getattr(self, "min_dim", 1),
                "detects": self.detects,
                "reference": self.reference, "note": self.note,
                "params": [p.schema() for p in self.PARAMS],
                # builtin：控制台自带；local_plugin：本机插件文件夹里的；local_custom：“方法设计”页定义的（都只在本机）
                "origin": getattr(self, "origin", "builtin"),
                "diagnosis": callable(getattr(self, "diagnose_state", None)),
                "coldstart": callable(getattr(self, "coldstart", None))}

    def fit(self, x, scale: str = "mr") -> "Chart":
        """第一阶段：由在控数据估计中心（均值）和尺度。

        scale="mr"：平均移动极差 / d2（对缓慢漂移和个别偏移较稳健，个体值图的常用做法）
        scale="sd"：样本标准差
        """
        x = np.asarray(x, dtype=float).ravel()
        if x.size < 2 or not np.all(np.isfinite(x)):
            raise ValueError("第一阶段数据至少需要 2 个有限数值")
        if scale == "mr":
            s = float(np.mean(np.abs(np.diff(x)))) / D2_MR
        elif scale == "sd":
            s = float(np.std(x, ddof=1))
        else:
            raise ValueError("尺度估计须为“平均移动极差”或“样本标准差”")
        if not s > 0:
            raise ValueError("第一阶段数据没有波动，无法估计尺度")
        self.center, self.scale, self.fitted = float(np.mean(x)), s, True
        return self

    def standardize(self, x) -> np.ndarray:
        return (np.asarray(x, dtype=float) - self.center) / self.scale

    def statistic(self, x, standardized: bool = False) -> np.ndarray:
        """在一条序列上计算统计量（不在报警后停止）。"""
        y = np.asarray(x, dtype=float).ravel() if standardized else self.standardize(x).ravel()
        if not np.all(np.isfinite(y)):
            raise ValueError("数据中有缺失或无穷值")
        st = self.start(1)
        out = np.empty(y.size)
        for t in range(1, y.size + 1):
            out[t - 1] = self.step(st, y[t - 1:t], t)[0]
        return out

    def monitor(self, x, h: float, standardized: bool = False) -> Dict[str, Any]:
        """第二阶段监控：返回统计量、控制限、全部超限时刻（1 起算）与首次报警。"""
        if not h > 0:
            raise ValueError("控制限 h 须为正")
        s = self.statistic(x, standardized)
        alarms = [int(i) + 1 for i in np.flatnonzero(s > h)]
        return {"stat": s, "h": float(h), "alarms": alarms, "first_alarm": alarms[0] if alarms else None}


def window_push(buf: np.ndarray, y: np.ndarray) -> None:
    """把新观测放到窗口末尾（buf 形状 n×m，最旧在最左）。"""
    buf[:, :-1] = buf[:, 1:]
    buf[:, -1] = y
