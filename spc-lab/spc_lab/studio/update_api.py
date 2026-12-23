"""软件内更新提醒：查 GitHub Releases 上有没有比当前更新的版本。

POST /api/update/check   {force?: bool}
  → {status: latest | update | no_release | error | off | ask, current, latest?, url?, published?, notes?, checked_at, message}
POST /api/update/settings {auto?: bool}
  → {auto, asked, last?}

- 只读 GitHub 的公开接口 https://api.github.com/repos/<仓库>/releases/latest，不发送任何个人信息，
  请求头只有通用的 User-Agent 和 Accept；超时 6 秒；网络不通时返回 error，不影响使用。
- 仓库还没有发布版本时 GitHub 返回 404：这时返回 no_release（“还没有发布版本”），不算出错。
- 自动检查默认关闭：用户在第一次打开时回答“要不要自动检查”之前，自动检查返回 ask、不联网；
  选了“自动检查”以后最多每 24 小时一次，结果和选择都存在 $SPC_LAB_HOME/update_check.json；
  在“帮助 → 检查更新”里点按钮会强制重新检查（用户自己点的，随时可以）。
- 只返回发布页链接（必须是本仓库在 github.com 上的地址），不自动下载、不自动安装。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .. import __version__
from ..log import get_logger
from . import netsafe

_log = get_logger(__name__)

REPO = "xxxxasy/spc-research-studio"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
TIMEOUT = 6.0
CACHE_SECONDS = 24 * 3600
_urlopen = netsafe.urlopen     # 证书按 netsafe 的规则验证；测试里替换成假的，不联网


def _state_file() -> Path:
    from .resources import base_home
    return base_home() / "update_check.json"


def _load() -> Dict[str, Any]:
    try:
        d = json.loads(_state_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: Dict[str, Any]) -> None:
    p = _state_file()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def parse_version(v: Any) -> Optional[Tuple[int, ...]]:
    """'v1.2.3'、'1.2'、'1.2.3-beta' → (1, 2, 3)；预发布后缀忽略。认不出时返回 None。"""
    m = re.match(r"^\s*[vV]?(\d+(?:\.\d+){0,3})", str(v or ""))
    if not m:
        return None
    parts = tuple(int(x) for x in m.group(1).split("."))
    return parts + (0,) * (4 - len(parts))


def _is_prerelease(v: Any) -> bool:
    """'1.2.3-beta'、'1.2.3rc1'、'1.2.3.dev0' 这类预发布版本；'1.2.3+build5' 这类构建号不算。"""
    m = re.match(r"^\s*[vV]?\d+(?:\.\d+){0,3}(.*)$", str(v or ""))
    rest = (m.group(1) if m else "").split("+", 1)[0].strip()
    return bool(rest)


def is_newer(latest: Any, current: Any) -> bool:
    """按语义版本比较（忽略开头的 v）；数字部分相同时，正式版比同号的预发布版新。"""
    a, b = parse_version(latest), parse_version(current)
    if not (a and b):
        return False
    if a != b:
        return a > b
    return _is_prerelease(current) and not _is_prerelease(latest)


def _safe_url(u: Any) -> str:
    u = str(u or "")
    return u if u.startswith(f"https://github.com/{REPO}/releases") and not re.search(r"[\s\"'<>]", u) else RELEASES_URL


def _fetch() -> Dict[str, Any]:
    req = urllib.request.Request(API_URL, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": "spc-research-studio-update-check"})
    try:
        with _urlopen(req, timeout=TIMEOUT) as r:
            rel = json.loads(r.read(512 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"status": "no_release"}
        _log.info("检查更新：GitHub 返回 %s", e.code)
        return {"status": "error", "message": f"GitHub 返回 {e.code}"}
    except (urllib.error.URLError, OSError, ValueError) as e:
        _log.info("检查更新：连不上 GitHub（%s: %s）", type(e).__name__, getattr(e, "reason", e))
        if netsafe.is_cert_error(e):
            return {"status": "error", "message": netsafe.friendly_error(e, "GitHub")}
        return {"status": "error", "message": f"连不上 GitHub（{type(e).__name__}）"}
    if not isinstance(rel, dict) or rel.get("draft"):
        return {"status": "no_release"}
    tag = str(rel.get("tag_name") or rel.get("name") or "")[:40]
    if not parse_version(tag):
        return {"status": "error", "message": "发布版本号认不出"}
    notes = re.sub(r"\s+", " ", str(rel.get("body") or "")).strip()[:500]
    return {"status": "update" if is_newer(tag, __version__) else "latest", "latest": tag,
            "url": _safe_url(rel.get("html_url")), "published": str(rel.get("published_at") or "")[:10], "notes": notes}


MESSAGES = {
    "latest": "已是最新版本",
    "update": "有新版本 {latest}",
    "no_release": "还没有发布版本，你用的就是最新的开发版",
    "error": "暂时查不到更新：{message}",
    "off": "自动检查更新已关闭",
    "ask": "还没有决定要不要自动检查更新",
}


def _auto(st: Dict[str, Any]) -> Tuple[bool, bool]:
    """(是否自动检查, 用户是否回答过)。没回答过时不自动检查。"""
    asked = isinstance(st.get("auto"), bool)
    return (st.get("auto") is True), asked


def check_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    req = req or {}
    force = bool(req.get("force"))
    st = _load()
    auto, asked = _auto(st)
    last = st.get("last") if isinstance(st.get("last"), dict) else None
    now = time.time()
    if not force and not asked:
        res: Dict[str, Any] = {"status": "ask"}      # 第一次：先问用户，不联网
    elif not force and not auto:
        res = {"status": "off"}
    elif not force and last and now - float(last.get("checked_at") or 0) < CACHE_SECONDS and last.get("current") == __version__:
        res = dict(last)
        res["cached"] = True
    else:
        res = _fetch()
        res["checked_at"] = now
        res["current"] = __version__
        if res["status"] != "error":
            st["last"] = res
            _save(st)
    res.setdefault("current", __version__)
    res["auto"] = auto
    res["asked"] = asked
    res["releases_url"] = RELEASES_URL
    msg = MESSAGES.get(res["status"], "")
    res["text"] = msg.format(latest=res.get("latest", ""), message=res.get("message", ""))
    return res


def settings_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    req = req or {}
    st = _load()
    if "auto" in req:
        st["auto"] = req.get("auto") is True
        st["asked_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        _save(st)
    auto, asked = _auto(st)
    return {"auto": auto, "asked": asked, "current": __version__, "last": st.get("last")}


ROUTES = {"/api/update/check": check_api, "/api/update/settings": settings_api}
