"""控制图库：参数可调、接口统一、都能校准到同一目标 ARL₀ 做公平比较。

    from spc_lab.charts import get_chart, list_methods
    ch = get_chart("adaptive_ewma", lam=0.1, k=3).fit(phase1)
    ch.monitor(phase2, h=0.8)

蒙特卡洛与校准通过引擎调用：ChartSpec(type="library", method="adaptive_ewma", params={...})。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from .base import Chart, Param
from .interpretable import INTERPRETABLE
from .ml import ML
from .ml_extra import ML_EXTRA
from .multivariate import MULTIVARIATE
from .nn import NN
from .univariate import UNIVARIATE

REGISTRY: Dict[str, Type[Chart]] = {c.key: c for c in UNIVARIATE + MULTIVARIATE + ML + ML_EXTRA + NN + INTERPRETABLE}


def get_chart(method: str, params: Optional[Dict[str, Any]] = None, **kw: Any) -> Chart:
    if method not in REGISTRY:
        raise ValueError(f"控制图库中没有 {method}（如果它是你本机插件里的统计量，请确认插件在本机插件文件夹里、并已重新读取）；"
                         f"可用：{', '.join(REGISTRY)}")
    p = dict(params or {})
    p.update(kw)
    return REGISTRY[method](**p)


def list_methods(family: Optional[str] = None) -> List[Dict[str, Any]]:
    # 英文界面要的 title_en、detects_en、note_en、参数 label_en / help_en（charts/names_en.py；没登记的沿用原文）
    from .names_en import add_en
    return [add_en(cls().describe()) for cls in REGISTRY.values() if family is None or cls.family == family]


__all__ = ["Chart", "Param", "REGISTRY", "get_chart", "list_methods"]
