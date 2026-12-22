"""导入 / 重新读取本机插件之前的确认（插件是 Python 代码，读进来就会在这台电脑上运行）。

接口
  POST /api/plugins/inspect {filename, data}  → 只看不装：zip 里的插件名、文件清单、大小、是否已有同名插件。
                                                 不解压、不运行任何代码，网页据此弹出确认框。
  POST /api/plugins/import  {filename, data, confirm: true, replace}  → 用户在确认框里点了“导入”才执行；
                                                 没有 confirm:true 一律拒绝。默认不覆盖同名插件（replace 须明确为 true）。
  POST /api/plugins/reload  {confirm: true}     → 重新读取插件文件夹（同样会运行里面的代码），也要确认。

真正的解压、加载仍由 local_plugins.py 完成；这里只在它前面加一道“用户已确认”的检查。
"""
from __future__ import annotations

import base64
import binascii
import io
import re
import zipfile
from pathlib import Path
from typing import Any, Dict

from . import local_plugins
from .api import InputError

WARNING = "插件会在你的电脑上运行代码，只导入你信任的来源。"
WARNING_EN = "A plugin runs code on your computer. Only import plugins from sources you trust."
MAX_LIST = 200
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,59}$")


def _need_confirm(req: Any, what: str) -> Dict[str, Any]:
    if not isinstance(req, dict) or req.get("confirm") is not True:
        raise InputError(f"{what}需要先在页面上确认：{WARNING}")
    return req


def _decode(req: Dict[str, Any]) -> bytes:
    try:
        raw = base64.b64decode(str(req.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise InputError("插件文件读不了（不是 base64）")
    if not raw or len(raw) > local_plugins.MAX_UPLOAD_BYTES:
        raise InputError("插件 zip 为空或太大（上限 20 MB）")
    return raw


def inspect_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """只读 zip 的目录：插件名、文件、大小；不解压、不运行。"""
    if not local_plugins.enabled():
        raise InputError("多用户服务器模式下不能导入本机插件")
    raw = _decode(req if isinstance(req, dict) else {})
    fn = str((req or {}).get("filename") or "plugin.zip")
    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(fn).stem)[:60] or "plugin"
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            local_plugins.check_zip(zf)     # 文件数、解压后大小、压缩比（只看目录，不解压）
            infos = [i for i in zf.infolist() if not i.filename.startswith("__MACOSX/") and not i.is_dir()]
    except (zipfile.BadZipFile, ValueError) as e:
        raise InputError(f"插件 zip 不对：{e}")
    names = [i.filename.replace("\\", "/") for i in infos]
    tops = sorted({n.split("/", 1)[0] for n in names if n})
    if "__init__.py" in names:
        name = stem
    elif len(tops) == 1 and f"{tops[0]}/__init__.py" in names:
        name = tops[0]
    else:
        name = ""
    name = re.sub(r"[^A-Za-z0-9_]", "_", name)
    exists = bool(name) and (local_plugins.plugins_dir() / name).exists()
    py = [n for n in names if n.endswith(".py")]
    return {"name": name, "valid_name": bool(_NAME_RE.match(name)), "has_init": bool(name),
            "files": names[:MAX_LIST], "n_files": len(names), "n_python": len(py),
            "bytes": sum(i.file_size for i in infos), "exists": exists,
            "folder": str(local_plugins.plugins_dir()), "warning": WARNING, "warning_en": WARNING_EN}


def import_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = _need_confirm(req, "导入插件")
    return local_plugins.import_api({**req, "replace": req.get("replace") is True})


def reload_api(req: Dict[str, Any]) -> Dict[str, Any]:
    _need_confirm(req, "重新读取插件")
    return local_plugins.reload_api({})


ROUTES = {
    "/api/plugins/inspect": inspect_api,
    "/api/plugins/import": import_api,
    "/api/plugins/reload": reload_api,
}
BIG_BODY = {"/api/plugins/inspect": local_plugins.BIG_BODY["/api/plugins/import"]}
