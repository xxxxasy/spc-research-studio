"""资源文件和个人目录的统一查找（源码目录、PyInstaller 安装包、浏览器里的在线演示三种情况都适用）。

资源（只读，随程序一起发布）
  - datasets/data/…              仓库自带的公开示例数据（NIST 等）
  - datasets/download.py         公开数据集目录（只读它的列表）
  - docs/knowledge/papers/*.md   内置文献知识卡
查找顺序：环境变量 SPC_LAB_RESOURCES（在线演示和测试用）→ 打包后的 sys._MEIPASS → 源码仓库根目录。

个人目录（可写）：环境变量 SPC_LAB_HOME，默认 ~/.spc-lab（Mac、Windows 都一样，Windows 上是
C:\\Users\\你的用户名\\.spc-lab）。研究笔记本、数据集库、AI 设置、日志都在这里。

配置文件：~/.spc-lab/config.json（可用环境变量 SPC_LAB_CONFIG 指定别的位置），桌面版启动时读取，
没有时自动写一份默认的。字段和默认值见 DEFAULT_CONFIG，说明见 desktop/BUILD.md。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

_PKG_ROOT = Path(__file__).resolve().parents[1]          # …/spc_lab


def frozen() -> bool:
    """是否在 PyInstaller 打包的程序里运行。"""
    return bool(getattr(sys, "frozen", False)) and hasattr(sys, "_MEIPASS")


def resource_root() -> Optional[Path]:
    """放资源文件的根目录（里面有 datasets/、docs/）；都找不到时返回 None（例如只单独安装了 spc_lab）。"""
    env = os.environ.get("SPC_LAB_RESOURCES")
    if env:
        return Path(env)
    if frozen():
        return Path(getattr(sys, "_MEIPASS"))
    repo = _PKG_ROOT.parents[1]                             # …/仓库（spc-lab 的上一级）
    if (repo / "datasets").is_dir() or (repo / "docs").is_dir():
        return repo
    return None


def _under_root(*parts: str) -> Path:
    root = resource_root()
    # 找不到根目录时给一个不存在的路径，调用方照常用 is_dir()/is_file() 判断即可
    return (root if root is not None else _PKG_ROOT / "_missing_resources").joinpath(*parts)


def datasets_dir() -> Path:
    """仓库的 datasets 文件夹（含 data/ 和 download.py）。"""
    return _under_root("datasets")


def sample_data_dir() -> Path:
    """仓库自带的公开示例数据 datasets/data。"""
    return datasets_dir() / "data"


def knowledge_papers_dir() -> Path:
    """内置文献知识卡 docs/knowledge/papers。"""
    return _under_root("docs", "knowledge", "papers")


def static_dir() -> Path:
    """网页界面文件（与源码放在一起，打包时也放在 spc_lab/studio/static）。"""
    return Path(__file__).resolve().parent / "static"


# ====================================================================== 个人目录与配置文件
def user_home() -> Path:
    return Path(os.environ.get("SPC_LAB_HOME") or (Path.home() / ".spc-lab"))


def config_file() -> Path:
    env = os.environ.get("SPC_LAB_CONFIG")
    if env:
        return Path(env)
    return Path.home() / ".spc-lab" / "config.json"


DEFAULT_CONFIG: Dict[str, Any] = {
    "port": 8765,            # 本机端口；0 表示每次随机找一个空闲端口
    "open_browser": True,    # 启动后自动用默认浏览器打开页面
    "data_dir": "",          # 个人数据放在哪里；空 = ~/.spc-lab
    "language": "zh",        # 启动小窗口和提示用的语言：zh / en（页面里的语言在页面右上角切换）
    "ai": {"provider": "", "model": "", "base_url": ""},   # AI 服务的默认设置；密钥不写在这里
}

CONFIG_NOTE = ("SPC 科研控制台的配置文件。改完保存，下次打开程序生效。port：本机端口（0 = 随机）；"
               "open_browser：启动后是否自动打开浏览器；data_dir：个人数据文件夹（空 = ~/.spc-lab）；"
               "language：zh 或 en；ai：AI 服务的默认 provider（anthropic 或 openai）、model、base_url。"
               "API 密钥不要写在这里，请在控制台的“AI 助手”页填写。")


def _clean(raw: Any) -> Dict[str, Any]:
    """按 DEFAULT_CONFIG 校验每个字段，不认识或格式不对的值用默认值代替。"""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if not isinstance(raw, dict):
        return cfg
    port = raw.get("port")
    if isinstance(port, int) and not isinstance(port, bool) and 0 <= port < 65536:
        cfg["port"] = port
    if isinstance(raw.get("open_browser"), bool):
        cfg["open_browser"] = raw["open_browser"]
    if isinstance(raw.get("data_dir"), str) and len(raw["data_dir"]) <= 500:
        cfg["data_dir"] = raw["data_dir"].strip()
    if raw.get("language") in ("zh", "en"):
        cfg["language"] = raw["language"]
    ai = raw.get("ai")
    if isinstance(ai, dict):
        for k in ("provider", "model", "base_url"):
            v = ai.get(k)
            if isinstance(v, str) and len(v) <= 300:
                cfg["ai"][k] = v.strip()
    return cfg


def load_config(path: Optional[Path] = None, create: bool = False) -> Dict[str, Any]:
    """读配置文件，返回校验后的完整配置（缺的字段用默认值）。create=True 时文件不存在就写一份默认的。

    文件读不了或不是合法 JSON 时用默认值，并在结果里带上 "_problem" 说明原因（启动器写进日志）。
    """
    f = Path(path) if path is not None else config_file()
    try:
        raw = json.loads(f.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        cfg = _clean(None)
        if create:
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps({"_说明": CONFIG_NOTE, **cfg}, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
            except OSError:
                pass
        return cfg
    except (OSError, ValueError) as e:
        cfg = _clean(None)
        cfg["_problem"] = f"配置文件 {f} 读不了，先用默认设置（{type(e).__name__}: {e}）"
        return cfg
    return _clean(raw)


def apply_config(cfg: Dict[str, Any]) -> None:
    """把配置里影响整个程序的部分放进环境变量（要在导入控制台模块之前调用）。"""
    d = (cfg.get("data_dir") or "").strip()
    if d and not os.environ.get("SPC_LAB_HOME"):
        os.environ["SPC_LAB_HOME"] = str(Path(d).expanduser())


def apply_ai_defaults(cfg: Dict[str, Any]) -> bool:
    """还没有保存过 AI 设置时，用配置文件里的服务和模型作为默认值（只在内存里，不写文件、不含密钥）。"""
    ai = cfg.get("ai") or {}
    if not any(ai.get(k) for k in ("provider", "model", "base_url")):
        return False
    from . import assistant
    if Path(assistant._settings_file()).exists():
        return False   # 你在页面里保存过的设置优先
    req = {k: ai[k] for k in ("provider", "model", "base_url") if ai.get(k)}
    try:
        assistant.SETTINGS.update(req)
    except Exception:
        return False
    return True
