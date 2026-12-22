"""本机统计量插件：研究者自己的统计量只放在自己电脑上，控制台运行时识别。

代码仓库（云端）只提供基础平台；你自己的统计量放在本机的插件文件夹里：

    <个人目录>/plugins        个人目录默认是 ~/.spc-lab（配置文件里的 data_dir 或 SPC_LAB_HOME 可以改）

它不在安装目录里，也不在代码仓库里。控制台不会把这个文件夹里的东西提交到 git、同步或上传到任何地方；
以后如果加“分享 / 上传”功能，也只会是你自己点的按钮，默认关着。

一个插件 = 插件文件夹里的一个子文件夹（也可以直接放 .zip，启动时自动解压成同名子文件夹）：

    plugins/
      my_stat/
        __init__.py     定义 CHARTS = [控制图类, ...]（spc_lab.charts.base.Chart 的子类）
        plugin.json     可选：{"name": "显示名称", "version": "0.1", "description": "一句话说明"}
        ...             插件自己的其他模块，用相对导入（from .xxx import yyy）

插件里的控制图登记到控制图库后，和内置方法一样出现在模拟、ARL 扫描、多图对比等页面，列表里标“本机”。
如果某个控制图类还提供 diagnose_state(state) 和 coldstart(X, h, m_confirm)，“可解释性设计”页的
报警诊断面板可以用它。

插件是你自己的 Python 代码，在本机运行，权限和你自己运行 Python 一样，所以只放你信任的代码。
多用户服务器模式（SPC_LAB_MULTIUSER=1）下默认不加载，除非另设 SPC_LAB_PLUGINS=1。
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
import threading
import types
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

PKG = "spc_lab_local_plugins"           # 插件模块的上级包名（只在内存里）
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,59}$")
_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,59}$")
MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_ZIP_FILES = 2000
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_LOCK = threading.RLock()
_STATE: Dict[str, Any] = {"loaded": False, "plugins": [], "errors": [], "keys": {}}


# ====================================================================== 文件夹
def plugins_dir() -> Path:
    """本机插件文件夹：SPC_LAB_PLUGINS_DIR，否则 <个人目录>/plugins。"""
    d = os.environ.get("SPC_LAB_PLUGINS_DIR")
    if d:
        return Path(d).expanduser()
    from .resources import base_home
    return base_home() / "plugins"


def enabled() -> bool:
    from .resources import multiuser, _truthy
    return (not multiuser()) or _truthy(os.environ.get("SPC_LAB_PLUGINS"))


def _ensure_dir() -> Path:
    d = plugins_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        readme = d / "说明-README.txt"
        if not readme.exists():
            readme.write_text(
                "这里放你自己的统计量插件（本机专用）。\n"
                "每个插件是一个子文件夹（或一个 .zip，控制台启动时自动解压），里面的 __init__.py 定义 CHARTS = [控制图类]。\n"
                "这个文件夹不在代码仓库里，控制台不会提交、同步或上传它。\n"
                "放好以后重启控制台，或在“方法设计”页点“重新读取插件”。\n\n"
                "Put your own statistic plugins here (this computer only). Each plugin is a sub-folder (or a .zip,\n"
                "unpacked on start) whose __init__.py defines CHARTS = [chart classes]. This folder is not in the code\n"
                "repository and the console never commits, syncs or uploads it.\n", encoding="utf-8")
    except OSError:
        pass
    return d


MAX_RATIO = 100            # 解压后 / 压缩后 超过这个倍数（且解压后超过 1 MB）就当成“压缩炸弹”拒绝


def check_zip(zf: zipfile.ZipFile) -> List[zipfile.ZipInfo]:
    """只看 zip 目录（不解压）：文件数、解压后总大小、压缩比。解压前先查，坏 zip 不用先解压一遍才知道。"""
    infos = [i for i in zf.infolist() if not i.filename.startswith("__MACOSX/")]
    if len(infos) > MAX_ZIP_FILES:
        raise ValueError(f"zip 里的文件太多（超过 {MAX_ZIP_FILES} 个）")
    total = sum(i.file_size for i in infos)
    if total > MAX_ZIP_BYTES:
        raise ValueError("zip 解压后太大（超过 50 MB）")
    packed = sum(i.compress_size for i in infos)
    if total > 1024 * 1024 and total > MAX_RATIO * max(packed, 1):
        raise ValueError("zip 的压缩比异常（解压后是压缩包的几百倍以上），不像插件")
    return infos


def safe_extract(zf: zipfile.ZipFile, dest: Path) -> List[str]:
    """把 zip 解压到 dest：拒绝绝对路径、..、链接，限制文件数、总大小和压缩比。返回顶层名字。
    解压时逐个文件核对 CRC（zipfile 读到文件末尾会自己校验），实际写出的字节也有上限（目录里写的大小可能是假的）。"""
    infos = check_zip(zf)
    dest = dest.resolve()
    written = 0
    tops = set()
    for i in infos:
        name = i.filename.replace("\\", "/")
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if not parts or name.startswith("/") or ".." in parts or ":" in parts[0]:
            raise ValueError(f"zip 里有不安全的路径：{i.filename}")
        if (i.external_attr >> 16) & 0o170000 == 0o120000:
            raise ValueError(f"zip 里有链接文件：{i.filename}")
        target = dest.joinpath(*parts).resolve()
        if dest not in target.parents and target != dest:
            raise ValueError(f"zip 里有不安全的路径：{i.filename}")
        tops.add(parts[0])
        if i.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(i) as src, open(target, "wb") as out:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_ZIP_BYTES:
                    raise ValueError("zip 解压后太大（超过 50 MB）")
                out.write(chunk)
    return sorted(tops)


def _plugin_root(tmp: Path, tops: List[str], stem: str) -> Path:
    """zip 可以是“一个顶层文件夹”或“直接放着 __init__.py”两种打法。"""
    if (tmp / "__init__.py").is_file():
        return tmp
    if len(tops) == 1 and (tmp / tops[0] / "__init__.py").is_file():
        return tmp / tops[0]
    raise ValueError(f"{stem}.zip 里没有找到插件的 __init__.py")


def install_zip(path: Path, replace: bool = False, info: Optional[Dict[str, Any]] = None) -> str:
    """把一个插件 zip 解压成插件文件夹里的子文件夹，返回插件名。原 zip 不动。
    已有同名插件且 replace 为假时不动它（info["exists"] 记为 True）。"""
    d = _ensure_dir()
    with zipfile.ZipFile(path) as zf:
        tmp = d / f".unpack-{os.getpid()}-{threading.get_ident()}"
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir()
        try:
            tops = safe_extract(zf, tmp)
            root = _plugin_root(tmp, tops, path.stem)
            name = root.name if root is not tmp else path.stem
            name = re.sub(r"[^A-Za-z0-9_]", "_", name)
            if not _NAME_RE.match(name):
                raise ValueError(f"插件名 {name} 不合适：须以字母开头，只含字母、数字、下划线")
            target = d / name
            if target.exists():
                if not replace:
                    if info is not None:
                        info["exists"] = True
                    return name
                shutil.rmtree(target)
            shutil.move(str(root), str(target))
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
    return name


# ====================================================================== 确认过的插件（文件夹指纹）
# 控制台自己启动、第一次列插件时（load_once）只运行“确认过”的插件：用户在网页上导入或点“重新读取插件”（都要确认）
# 时记下每个插件文件夹的指纹（全部文件的 SHA-256）。别的程序往插件文件夹里放进新插件、或改了插件文件，
# 下次启动不会自动运行，页面上列为“等你确认”，点“重新读取插件”确认后才运行。
# 第一次用这个版本时（还没有指纹文件），文件夹里已有的插件都是用户以前自己放的，直接记为确认过，行为不变。
TRUST_FILE = ".trusted.json"


def _fingerprint(folder: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    try:
        files = sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                       and not p.name.endswith((".pyc", ".pyo")) and p.name != ".DS_Store")
        for f in files:
            h.update(f.relative_to(folder).as_posix().encode("utf-8") + b"\0")
            with open(f, "rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    h.update(chunk)
            h.update(b"\0")
    except OSError:
        return ""
    return h.hexdigest()


def _read_trust(d: Path) -> Optional[Dict[str, str]]:
    try:
        t = json.loads((d / TRUST_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in t.items()} if isinstance(t, dict) else {}


def _write_trust(d: Path, trust: Dict[str, str]) -> None:
    try:
        tmp = d / (TRUST_FILE + ".tmp")
        tmp.write_text(json.dumps(trust, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, d / TRUST_FILE)
    except OSError:
        pass


# ====================================================================== 加载
def _drop_modules() -> None:
    """把插件模块从 sys.modules 里拿掉，下次加载时重新执行插件代码。已经登记的控制图类仍引用自己的模块，照常能用。"""
    for m in [m for m in sys.modules if m == PKG or m.startswith(PKG + ".")]:
        sys.modules.pop(m, None)


def _unload() -> None:
    from ..charts import REGISTRY
    for key, cls in list(_STATE["keys"].items()):
        if REGISTRY.get(key) is cls:
            REGISTRY.pop(key, None)
    _STATE["keys"] = {}
    _drop_modules()


def _swap(staged: Dict[str, Any]) -> None:
    """一次性把控制图库换成新读到的插件图：先放进新的，再拿掉这次没有了的旧图。
    这样正在跑的扫描、ARL 评价在重读期间随时查控制图库都查得到（要么是旧类，要么是新类），不会出现“查无此图”的空档。"""
    from ..charts import REGISTRY
    old = dict(_STATE["keys"])
    for key, cls in staged.items():       # dict 的单个赋值是原子的
        REGISTRY[key] = cls
    for key, cls in old.items():
        if key not in staged and REGISTRY.get(key) is cls:
            REGISTRY.pop(key, None)
    _STATE["keys"] = dict(staged)


def _meta(folder: Path) -> Dict[str, Any]:
    try:
        m = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def _load_one(folder: Path, staged: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """读一个插件文件夹。控制图先放进 staged（还没登记到控制图库），全部读完后由 _swap 一次性换进去。
    不传 staged 时（旧用法）读完直接换进去。"""
    from ..charts import REGISTRY
    direct = staged is None
    staged = {} if direct else staged
    mine: Dict[str, Any] = {}
    from ..charts.base import Chart
    from ..engine.calcache import builtin_methods
    name = folder.name
    meta = _meta(folder)
    info = {"name": name, "title": str(meta.get("name") or name)[:80], "version": str(meta.get("version") or "")[:20],
            "description": str(meta.get("description") or "")[:400], "path": str(folder), "charts": [], "ok": False}
    if PKG not in sys.modules:
        top = types.ModuleType(PKG)
        top.__path__ = []   # type: ignore[attr-defined]
        sys.modules[PKG] = top
    modname = f"{PKG}.{name}"
    spec = importlib.util.spec_from_file_location(modname, folder / "__init__.py",
                                                  submodule_search_locations=[str(folder)])
    if spec is None or spec.loader is None:
        raise ImportError("读不了 __init__.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(modname, None)
        raise
    charts = getattr(mod, "CHARTS", None)
    if not isinstance(charts, (list, tuple)) or not charts:
        raise ValueError("__init__.py 里没有 CHARTS = [控制图类, ...]")
    builtin = builtin_methods()
    for cls in charts:
        if not (isinstance(cls, type) and issubclass(cls, Chart)):
            raise ValueError(f"CHARTS 里的 {cls!r} 不是控制图类（spc_lab.charts.base.Chart 的子类）")
        key = getattr(cls, "key", "")
        if not isinstance(key, str) or not _KEY_RE.match(key) or key.startswith("custom_"):
            raise ValueError(f"控制图编号 {key!r} 不合适：须以字母开头，只含字母、数字、下划线，不以 custom_ 开头")
        old = REGISTRY.get(key)
        if key in builtin or (old is not None and getattr(old, "origin", "builtin") != "local_plugin"):
            raise ValueError(f"控制图编号 {key} 和控制图库里已有的方法重名，请在插件里换一个编号")
        if key in staged or key in mine:
            raise ValueError(f"控制图编号 {key} 已被另一个本机插件用了")
        cls.origin = "local_plugin"
        cls.plugin_name = name
        mine[key] = cls
        info["charts"].append({"key": key, "title": getattr(cls, "title", key),
                               "diagnosis": callable(getattr(cls, "diagnose_state", None)),
                               "coldstart": callable(getattr(cls, "coldstart", None))})
    staged.update(mine)                     # 这个插件全部图都没问题才放进去
    if direct:
        _swap({**_STATE["keys"], **staged})
    info["ok"] = True
    return info


def load_all(force: bool = False, only_trusted: bool = False) -> Dict[str, Any]:
    """读取插件文件夹，把插件里的控制图登记到控制图库。每个进程默认只读一次；force=True 时重新读。
    only_trusted=True（控制台自动加载时）：只运行指纹和确认时一致的插件，其余列进 pending 等用户确认；
    否则（用户确认过的导入 / 重新读取、实验脚本直接调用）运行文件夹里全部插件，并记下它们的指纹。"""
    with _LOCK:
        if _STATE["loaded"] and not force:
            return status()
        _drop_modules()                    # 只让插件代码重新执行；控制图库里的旧图先留着，读完再一次性替换
        plugins: List[Dict[str, Any]] = []
        errors: List[str] = []
        staged: Dict[str, Any] = {}
        if not enabled():
            _swap({})
            _STATE.update(loaded=True, plugins=[], pending=[],
                          errors=["多用户服务器模式下不加载本机插件（需要时设置 SPC_LAB_PLUGINS=1）"])
            return status()
        d = _ensure_dir()
        try:
            zips = sorted(p for p in d.glob("*.zip") if p.is_file())
        except OSError:
            zips = []
        for z in zips:
            try:
                install_zip(z)
            except (OSError, ValueError, zipfile.BadZipFile) as e:
                errors.append(f"{z.name}：解压失败（{e}）")
        extra = [Path(x) for x in os.environ.get("SPC_LAB_PLUGIN_EXTRA", "").split(os.pathsep) if x]
        try:
            folders = sorted(p for p in d.iterdir()
                             if p.is_dir() and not p.name.startswith((".", "_")) and (p / "__init__.py").is_file())
        except OSError:
            folders = []
        names = {f.name for f in extra}
        local = [f for f in folders if f.name not in names]
        folders = [f for f in extra if (f / "__init__.py").is_file()] + local
        trust = _read_trust(d)
        prints = {f.name: _fingerprint(f) for f in local}
        pending: List[Dict[str, Any]] = []
        if trust is None or not only_trusted:      # 第一次（没有指纹文件）或用户确认过：全部记为确认过
            trust = {n: fp for n, fp in prints.items() if fp}
            _write_trust(d, trust)
        for f in folders:
            if not _NAME_RE.match(f.name):
                errors.append(f"{f.name}：文件夹名须以字母开头，只含字母、数字、下划线")
                continue
            if f.name in prints and (not prints[f.name] or trust.get(f.name) != prints[f.name]):
                pending.append({"name": f.name, "title": str(_meta(f).get("name") or f.name)[:80], "path": str(f),
                                "reason": "changed" if f.name in trust else "new"})
                continue
            try:
                plugins.append(_load_one(f, staged))
            except BaseException as e:   # 插件出错不影响控制台本身
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
                errors.append(f"{f.name}：没加载上（{type(e).__name__}: {e}）")
                plugins.append({"name": f.name, "title": _meta(f).get("name") or f.name, "path": str(f),
                                          "charts": [], "ok": False, "error": f"{type(e).__name__}: {e}"})
        _swap(staged)
        _STATE.update(loaded=True, plugins=plugins, errors=errors, pending=pending)
        return status()


def _drop(key: str) -> None:
    from ..charts import REGISTRY
    cls = _STATE["keys"].pop(key, None)
    if cls is not None and REGISTRY.get(key) is cls:
        REGISTRY.pop(key, None)


def load_folder(folder: Any) -> Dict[str, Any]:
    """直接加载一个插件文件夹（不必在插件文件夹里），给插件自带的实验脚本和测试用。
    文件夹记进环境变量 SPC_LAB_PLUGIN_EXTRA，所以并行计算的子进程也会加载它。返回这个插件的信息。"""
    folder = Path(folder).resolve()
    extra = [x for x in os.environ.get("SPC_LAB_PLUGIN_EXTRA", "").split(os.pathsep) if x]
    if str(folder) not in extra:
        os.environ["SPC_LAB_PLUGIN_EXTRA"] = os.pathsep.join(extra + [str(folder)])
    st = load_all(force=True)
    for p in st["plugins"]:
        if p["name"] == folder.name and p.get("path") == str(folder):
            if not p.get("ok"):
                raise ImportError(f"插件 {folder.name} 没加载上：{p.get('error')}")
            return p
    raise ImportError(f"插件 {folder.name} 没加载上：{'；'.join(st['errors'])}")


def load_once() -> Dict[str, Any]:
    return load_all(force=False, only_trusted=True)


def status() -> Dict[str, Any]:
    pending = list(_STATE.get("pending") or [])
    return {"dir": str(plugins_dir()), "enabled": enabled(), "plugins": list(_STATE["plugins"]),
            "errors": list(_STATE["errors"]), "keys": sorted(_STATE["keys"]), "pending": pending,
            "pending_message": ("插件文件夹里有新放进来或改过的插件：" + "、".join(p["name"] for p in pending) +
                                "。它们会在你的电脑上运行代码，所以没有自动运行；确认是你自己放的、信任它们，"
                                "再点“重新读取插件”。") if pending else "",
            "note": "本机插件只在这台电脑上：不在代码仓库里，控制台不会提交、同步或上传它们。"}


def is_plugin_chart(chart: Any) -> bool:
    """ChartSpec 指向一个本机插件里的控制图（子进程启动时会重新读插件文件夹，所以能并行算）。"""
    from ..engine.charts import ChartSpec
    return (type(chart) is ChartSpec and chart.type == "library" and chart.method in _STATE["keys"])


def reset_for_tests() -> None:
    with _LOCK:
        _unload()
        _STATE.update(loaded=False, plugins=[], errors=[], pending=[])


# ====================================================================== 网页接口
def list_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """POST /api/plugins/list"""
    return load_once()


def reload_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """POST /api/plugins/reload  重新读取插件文件夹（改了插件代码以后用）。"""
    return load_all(force=True)


def import_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/plugins/import {filename, data(base64 的 zip), replace}  把插件 zip 放进本机插件文件夹并加载。
    文件只写到本机插件文件夹，不上传到任何地方。"""
    import base64
    from .api import InputError
    if not enabled():
        raise InputError("多用户服务器模式下不能导入本机插件")
    fn = str(req.get("filename") or "plugin.zip")
    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(fn).stem)[:60] or "plugin"
    if not stem[0].isalpha():
        stem = "p_" + stem
    try:
        raw = base64.b64decode(str(req.get("data") or ""), validate=True)
    except ValueError:
        raise InputError("插件文件读不了（不是 base64）")
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise InputError("插件 zip 为空或太大（上限 20 MB）")
    d = _ensure_dir()
    inbox = d / f".incoming-{os.getpid()}-{threading.get_ident()}"
    try:
        inbox.mkdir(exist_ok=True)
        zpath = inbox / f"{stem}.zip"
        zpath.write_bytes(raw)
        info: Dict[str, Any] = {}
        try:
            with zipfile.ZipFile(zpath) as zf:
                check_zip(zf)              # 先看目录查大小、压缩比；CRC 在解压时逐个核对，不再先整包解压一遍
            name = install_zip(zpath, replace=bool(req.get("replace", True)), info=info)
        except (zipfile.BadZipFile, ValueError) as e:
            raise InputError(f"插件 zip 不对：{e}")
    finally:
        shutil.rmtree(inbox, ignore_errors=True)
    if info.get("exists"):   # 同名插件已存在、没选覆盖：什么都没装，别说“已导入”
        out = load_all()
        out.update({"imported": None, "exists": name,
                    "message": f"本机已经有同名插件“{name}”，没有覆盖，也没有导入。要换成新的，请导入时选择覆盖。"})
        return out
    out = load_all(force=True)
    out["imported"] = name
    return out


ROUTES = {
    "/api/plugins/list": list_api,
    "/api/plugins/reload": reload_api,
    "/api/plugins/import": import_api,
}
BIG_BODY = {"/api/plugins/import": 28 * 1024 * 1024}
