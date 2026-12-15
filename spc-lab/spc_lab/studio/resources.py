"""资源文件和个人目录的统一查找（源码目录、PyInstaller 安装包、浏览器里的在线演示三种情况都适用）。

资源（只读，随程序一起发布）
  - datasets/data/…              仓库自带的公开示例数据（NIST 等）
  - datasets/download.py         公开数据集目录（只读它的列表）
  - docs/knowledge/papers/*.md   内置文献知识卡
查找顺序：环境变量 SPC_LAB_RESOURCES（在线演示和测试用）→ 打包后的 sys._MEIPASS → 源码仓库根目录。

个人目录（可写）：环境变量 SPC_LAB_HOME，默认 ~/.spc-lab（Mac、Windows 都一样，Windows 上是
C:\\Users\\你的用户名\\.spc-lab）。研究笔记本、数据集库、AI 设置、日志都在这里。
所有模块都用 user_home() 找自己的文件：单用户时就是这个目录；服务器多用户模式（SPC_LAB_MULTIUSER=1）下
是当前登录账号自己的目录 <个人目录>/accounts/<账号编号>/home（见 auth.py）。

配置文件：~/.spc-lab/config.json（可用环境变量 SPC_LAB_CONFIG 指定别的位置），桌面版启动时读取，
没有时自动写一份默认的。字段和默认值见 DEFAULT_CONFIG，说明见 desktop/BUILD.md。
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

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
def base_home() -> Path:
    """程序的个人目录（SPC_LAB_HOME，默认 ~/.spc-lab）。单用户时它就是你的数据目录。"""
    return Path(os.environ.get("SPC_LAB_HOME") or (Path.home() / ".spc-lab"))


def user_home() -> Path:
    """当前账号的数据目录：所有模块都通过这里找自己的文件。

    - 单用户（默认，本机桌面版）：就是 base_home()，原来的数据不搬家；
    - 多用户（SPC_LAB_MULTIUSER=1）：网页服务按登录的账号在每个请求里设置，
      指向 <base_home>/accounts/<账号编号>/home。
    """
    acc = _CURRENT.get()
    return acc.home if acc is not None else base_home()


# ====================================================================== 账号上下文（见 auth.py）
def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in ("1", "true", "yes", "on")


def multiuser() -> bool:
    """服务器（多用户）模式：环境变量 SPC_LAB_MULTIUSER=1。每个人登录后只看到自己的数据。"""
    return _truthy(os.environ.get("SPC_LAB_MULTIUSER"))


def accounts_root() -> Path:
    return base_home() / "accounts"


@dataclass(frozen=True)
class Account:
    """一个请求所属的账号。key 为空表示默认的单用户；dek 是登录后解开的数据密钥（只在内存里）。"""
    key: str
    home: Path
    username: str = ""
    dek: Optional[bytes] = field(default=None, repr=False, compare=False)


_CURRENT: "contextvars.ContextVar[Optional[Account]]" = contextvars.ContextVar("spc_lab_account", default=None)


def current_account() -> Optional[Account]:
    return _CURRENT.get()


def account_key() -> str:
    acc = _CURRENT.get()
    return acc.key if acc is not None else ""


@contextlib.contextmanager
def use_account(acc: Optional[Account]) -> Iterator[None]:
    """在这段代码里把 acc 当作当前账号（网页服务每个请求用一次；测试也可以直接用）。"""
    token = _CURRENT.set(acc)
    try:
        yield
    finally:
        _CURRENT.reset(token)


class PerAccount:
    """按账号分开的内存对象（数据集仓库、AI 设置、对话等）。

    用法和原来的模块级对象一样（属性、方法、下标都转给当前账号自己的那一份）；默认单用户用的是
    导入时建好的那一份，所以单用户时行为和以前完全相同。多用户时每个账号第一次用到时才新建。
    """

    def __init__(self, *args: Any, **kw: Any) -> None:
        # 只有 of() 能建代理；之后再调用 __init__（测试里“重启”某个对象）转给当前账号的那一份
        object.__getattribute__(self, "_pa_obj")().__init__(*args, **kw)

    @classmethod
    def of(cls, factory: Callable[[], Any]) -> "PerAccount":
        self = object.__new__(cls)
        object.__setattr__(self, "_pa_factory", factory)
        object.__setattr__(self, "_pa_items", {"": factory()})
        object.__setattr__(self, "_pa_lock", threading.Lock())
        _PER_ACCOUNT.append(self)
        return self

    def _pa_obj(self) -> Any:
        key = account_key()
        items = object.__getattribute__(self, "_pa_items")
        obj = items.get(key)
        if obj is None:
            with object.__getattribute__(self, "_pa_lock"):
                obj = items.get(key)
                if obj is None:
                    obj = object.__getattribute__(self, "_pa_factory")()
                    items[key] = obj
        return obj

    def _pa_drop(self, key: str) -> None:
        if key:
            with object.__getattribute__(self, "_pa_lock"):
                object.__getattribute__(self, "_pa_items").pop(key, None)

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_pa_obj")(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_pa_obj")(), name, value)

    def __getitem__(self, k: Any) -> Any:
        return object.__getattribute__(self, "_pa_obj")()[k]

    def __setitem__(self, k: Any, v: Any) -> None:
        object.__getattribute__(self, "_pa_obj")()[k] = v

    def __delitem__(self, k: Any) -> None:
        del object.__getattribute__(self, "_pa_obj")()[k]

    def __contains__(self, k: Any) -> bool:
        return k in object.__getattribute__(self, "_pa_obj")()

    def __len__(self) -> int:
        return len(object.__getattribute__(self, "_pa_obj")())

    def __iter__(self):
        return iter(object.__getattribute__(self, "_pa_obj")())

    def __bool__(self) -> bool:
        return True

    def __repr__(self) -> str:
        return f"<PerAccount {object.__getattribute__(self, '_pa_obj')()!r}>"


_PER_ACCOUNT: List[PerAccount] = []


def drop_account_state(key: str) -> None:
    """账号最后一个登录会话结束时，丢掉它在内存里的所有对象（数据集、AI 密钥、对话……）。"""
    for p in list(_PER_ACCOUNT):
        p._pa_drop(key)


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
