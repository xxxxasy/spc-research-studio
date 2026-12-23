"""统一的日志入口：spc_lab 下各模块用 get_logger(__name__) 取 “spc_lab.xxx” 记录器。

- 库本身不决定日志写到哪里（顶层只挂 NullHandler，不会往终端乱打印）；
  桌面程序（desktop/app.py）把 “spc_lab” 记录器接到 ~/.spc-lab/desktop.log（按大小轮换）。
- 命令行工具给用户看的结果仍然用 print 输出，日志只记诊断信息（比如联网失败的原因）。
- 不要把 API 密钥、密码、用户数据内容写进日志。
"""
from __future__ import annotations

import logging
from typing import Optional

ROOT = "spc_lab"
logging.getLogger(ROOT).addHandler(logging.NullHandler())


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """get_logger(__name__) → spc_lab.studio.update_api 这样的子记录器；不在 spc_lab 下的名字会挂到 spc_lab 下面。"""
    if not name or name == ROOT:
        return logging.getLogger(ROOT)
    if not name.startswith(ROOT + "."):
        name = f"{ROOT}.{name}"
    return logging.getLogger(name)
