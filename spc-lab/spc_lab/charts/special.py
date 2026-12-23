"""只依赖 numpy 和 math 的特殊函数（避免引入 scipy）。实现已移到 spc_lab.stats.special，这里保留旧的导入路径。"""
from __future__ import annotations

from ..stats.special import chi2_logsf, log_gammaincc

__all__ = ["chi2_logsf", "log_gammaincc"]
