"""桌面版的保存与预览兜底（只在桌面安装包里启用）。

桌面窗口（pywebview）里，网页原本靠 window.pywebview.api 弹出“存储为”对话框、用默认浏览器打开打印页。
这座“桥”在某些情况下没有接上（窗口刚打开、桥初始化失败等），网页就会把 JSON/CSV 直接显示在窗口里，
或者报“浏览器拦截了新窗口”。这里提供不依赖那座桥的兜底，由本机服务器直接完成：

- /api/desktop/status：网页据此知道自己是不是在桌面版里、兜底保存会存到哪个文件夹；
- /api/desktop/save：把文件存进“下载”文件夹，同名文件不覆盖（自动加“ (1)”），返回实际路径；
- /api/desktop/open_html：把一份 HTML（报告、论文预览）写进 ~/.spc-lab/previews（只有自己能读，一天后删掉），
  页面里加上不运行脚本的安全策略，再用默认浏览器打开。
- 窗口里的“桥”（desktop/app.py）也用这里的 write_preview / open_external / open_local：
  外部链接只许 http(s) 并交给系统浏览器，本机文件只许打开本程序自己写的预览页。

安全：只有桌面程序启动服务器时才打开（环境变量 SPC_LAB_DESKTOP=1），在线演示模式下永远关闭；
请求同样要经过本机地址、来源和令牌检查（见 server.py / auth.py）；文件名只取最后一段、
扩展名限于常见的文档 / 数据 / 图片格式，不写可执行文件。
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import tempfile
import webbrowser
from pathlib import Path
from typing import Any, Dict

ENV = "SPC_LAB_DESKTOP"
MAX_FILE = 100 * 1024 * 1024        # 单个文件上限（解码后）
MAX_HTML = 30 * 1024 * 1024
BIG_BODY = {"/api/desktop/save": 140 * 1024 * 1024, "/api/desktop/open_html": 40 * 1024 * 1024}

# 允许保存的扩展名（小写，不带点）。双扩展名（如 .spcproj.json）按最后一段判断。
# 不收能直接运行的脚本（.py、.r 等）：控制台导出的代码都在压缩包里。
ALLOWED_EXT = {
    "json", "csv", "tsv", "txt", "md", "tex", "bib", "ris", "html", "htm", "svg", "png", "jpg", "jpeg",
    "pdf", "docx", "xlsx", "pptx", "zip", "ipynb", "log", "yaml", "yml", "xml", "rtf", "eps",
}
PREVIEW_EXT = (".html", ".htm")      # 用默认浏览器打开的本机文件只许是这两种
PREVIEW_KEEP_SECONDS = 24 * 3600     # 预览文件保留一天，之后启动或再次预览时删掉


class DesktopIOError(ValueError):
    pass


def enabled() -> bool:
    if os.environ.get("SPC_LAB_DEMO", "").strip() not in ("", "0"):
        return False
    return os.environ.get(ENV, "").strip() not in ("", "0")


def downloads_dir() -> Path:
    override = os.environ.get("SPC_LAB_DOWNLOADS")   # 测试用；也可以让用户改保存位置
    if override:
        return Path(override)
    d = Path.home() / "Downloads"
    return d if d.is_dir() else Path.home()


def status() -> Dict[str, Any]:
    on = enabled()
    return {"desktop": on, "downloads": str(downloads_dir()) if on else None}


# 控制字符、路径符号，以及能把文件名显示成另一种扩展名的方向控制符（如 “报告\u202Evsc.py” 看起来像 .csv）
_BAD = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]')


def safe_name(name: Any) -> str:
    """只取文件名最后一段，去掉控制字符和路径符号；空名、以点开头的名字都改成 download。"""
    raw = str(name or "").replace("\\", "/").split("/")[-1].strip()
    raw = _BAD.sub("_", raw)[:180].strip(" .")
    if not raw or raw.startswith("."):
        raw = "download"
    ext = raw.rsplit(".", 1)[-1].lower() if "." in raw else ""
    if ext not in ALLOWED_EXT:
        raise DesktopIOError(f"不能保存这种类型的文件（.{ext or '无扩展名'}）")
    return raw


def unique_path(folder: Path, name: str) -> Path:
    """同名文件已存在时加“ (1)”“ (2)”……，绝不覆盖已有文件。"""
    p = folder / name
    if not p.exists():
        return p
    # 双扩展名（.spcproj.json、.tar.gz）保持在一起
    m = re.match(r"^(.*?)((?:\.[A-Za-z0-9]{1,8}){1,2})$", name)
    stem, ext = (m.group(1), m.group(2)) if m and m.group(1) else (name, "")
    for i in range(1, 10000):
        q = folder / f"{stem} ({i}){ext}"
        if not q.exists():
            return q
    raise DesktopIOError("下载文件夹里同名文件太多，请换个文件名")


def save(req: Dict[str, Any]) -> Dict[str, Any]:
    if not enabled():
        raise DesktopIOError("只有桌面版能直接保存文件；在浏览器里请用浏览器的下载")
    name = safe_name(req.get("filename"))
    try:
        data = base64.b64decode(str(req.get("data_b64") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise DesktopIOError("文件内容损坏（不是有效的 base64）")
    if len(data) > MAX_FILE:
        raise DesktopIOError("文件超过 100 MB")
    folder = downloads_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = unique_path(folder, name)
    # 先写临时文件再改名：写到一半出错不会留下半个文件，也不会碰到同名的已有文件
    fd, tmp = tempfile.mkstemp(prefix=".spc-save-", dir=str(folder))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if target.exists():   # 极少见：刚好有别的程序同时写了同名文件
            target = unique_path(folder, name)
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return {"ok": True, "path": str(target), "bytes": len(data), "mode": "desktop-server"}


def preview_dir() -> Path:
    """预览用的 HTML 放在个人目录下的固定文件夹（只有自己能读），过期的自动删掉。"""
    from .resources import base_home
    d = base_home() / "previews"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def cleanup_previews(now: Any = None) -> int:
    """删掉一天前的预览（每次预览一个小文件夹），返回删了几份。"""
    import shutil
    import time
    now = time.time() if now is None else now
    n = 0
    try:
        for sub in preview_dir().iterdir():
            try:
                if sub.is_dir() and not sub.is_symlink() and sub.name.startswith("spc-print-") \
                        and now - sub.stat().st_mtime > PREVIEW_KEEP_SECONDS:
                    shutil.rmtree(sub, ignore_errors=True)
                    n += 1
            except OSError:
                pass
    except OSError:
        pass
    return n


def preview_name(filename: Any) -> str:
    name = str(filename or "preview.html")
    name = re.sub(r"[^\w.\-]+", "_", name.replace("\\", "/").split("/")[-1], flags=re.A)[:80].strip("._") or "preview"
    if not name.lower().endswith(PREVIEW_EXT):
        name += ".html"
    return name


def write_preview(html: Any, filename: Any = "preview.html") -> Path:
    """把一份 HTML（报告打印页、论文预览）写进预览文件夹，返回文件路径。
    页面最前面加上严格的安全策略（不运行脚本、不连网站，见 svgsafe.PREVIEW_CSP）：默认浏览器以 file:// 打开时没有控制台的策略头。"""
    from . import svgsafe
    if not isinstance(html, str) or not html.strip():
        raise DesktopIOError("预览内容是空的")
    if len(html.encode("utf-8")) > MAX_HTML:
        raise DesktopIOError("预览内容超过 30 MB")
    cleanup_previews()
    sub = Path(tempfile.mkdtemp(prefix="spc-print-", dir=str(preview_dir())))   # 0700：只有自己能进
    f = sub / preview_name(filename)
    fd = os.open(str(f), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(svgsafe.with_preview_csp(html))
    return f


def is_own_preview(path: Any) -> bool:
    """只认预览文件夹里（write_preview 建的小文件夹中）、扩展名是 .html/.htm 的普通文件。"""
    try:
        p = Path(path).resolve()
        d = preview_dir().resolve()
    except (OSError, ValueError, TypeError):
        return False
    return (p.parent.parent == d and p.parent.name.startswith("spc-print-") and p.suffix.lower() in PREVIEW_EXT
            and p.is_file())


def safe_external_url(url: Any) -> str:
    """要交给系统浏览器的外部链接：只许 http / https，带主机名，不带用户名密码和控制字符。不合格时抛 DesktopIOError。"""
    from urllib.parse import urlsplit
    s = str(url or "").strip()
    if not s or len(s) > 4000 or re.search(r"[\x00-\x20\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]", s):
        raise DesktopIOError("这个链接不能打开")
    try:
        u = urlsplit(s)
    except ValueError:
        raise DesktopIOError("这个链接不能打开")
    if u.scheme.lower() not in ("http", "https") or not u.hostname or u.username or u.password:
        raise DesktopIOError("只能用浏览器打开 http:// 或 https:// 开头的网址")
    return s


def open_external(url: Any) -> bool:
    """用系统默认浏览器打开一个外部网址（先按 safe_external_url 检查）。"""
    return bool(webbrowser.open(safe_external_url(url)))


def open_local(path: Any) -> bool:
    """用默认浏览器打开本程序自己生成的预览文件；别的本机文件一律不开。"""
    if not is_own_preview(path):
        raise DesktopIOError("只能打开控制台自己生成的预览页")
    return bool(webbrowser.open(Path(path).resolve().as_uri()))


def open_html(req: Dict[str, Any]) -> Dict[str, Any]:
    if not enabled():
        raise DesktopIOError("只有桌面版能这样打开预览；在浏览器里请允许本页打开新窗口")
    f = write_preview(req.get("html"), req.get("filename"))
    opened = False
    try:
        opened = open_local(f)
    except Exception:
        opened = False
    return {"ok": opened, "path": str(f), "mode": "desktop-server",
            **({} if opened else {"error": "没能打开默认浏览器"})}


# ---------------------------------------------------------------- 关窗口前的“还有没保存的内容”
# 网页里才知道的没保存的内容（论文初稿改了没存等）由网页报上来；数据集是否保存服务器自己就知道。
_UI_UNSAVED: Dict[str, Any] = {"items": []}


def ui_unsaved(req: Dict[str, Any]) -> Dict[str, Any]:
    """{items: ["论文初稿有改动还没保存", ...]}：网页报告它那边没保存的内容（桌面窗口关闭前提示用）。"""
    if not enabled():
        raise DesktopIOError("只在桌面版里可用")
    items = (req or {}).get("items")
    if not isinstance(items, list):
        raise DesktopIOError("items 须为列表")
    _UI_UNSAVED["items"] = [str(x)[:120] for x in items[:10] if isinstance(x, str) and x.strip()]
    return {"ok": True}


def close_check() -> list:
    """关窗口前要提醒的内容（每项一句中文）。没有就是空列表。"""
    out = []
    try:
        from .library import unsaved_datasets
        ds = unsaved_datasets()
    except Exception:          # 数据已加密且未登录等：不因为查不到就拦着不让关
        ds = []
    if ds:
        names = "、".join(f"「{d['name']}」" for d in ds[:5]) + (f" 等 {len(ds)} 份" if len(ds) > 5 else "")
        out.append(f"{len(ds)} 份数据集还没存进“我的数据集”：{names}")
    out.extend(_UI_UNSAVED["items"])
    return out


def close_message(items: list) -> str:
    lines = "\n".join(f"· {x}" for x in items)
    return (f"还有没保存的内容，关掉窗口会丢失：\n{lines}\n\n"
            "要保存的话请点“取消”回到窗口：数据集在数据中心点“保存到我的数据集”，论文初稿点“保存”。\n确定要关闭吗？")


ROUTES = {"/api/desktop/save": save, "/api/desktop/open_html": open_html, "/api/desktop/unsaved": ui_unsaved}
GET_ROUTES = {"/api/desktop/status": status}
