"""AI 助手的对话记录：保存在本机个人数据目录（默认 ~/.spc-lab/ai_history.json），可以关闭、可以清空。

- 默认保存。保存的是：当前这段对话（看得到的问答 + 继续对话需要的原始消息，重启后能接着问），
  以及点“新对话”之前的旧对话（只留看得到的问答，最多 MAX_PAST 段）。
- 关闭保存时，已经保存的记录一起删除（文件里只留下“不保存”这一个设置）；清空则删掉全部记录、开始新对话。
- 文件经 securestore 读写：权限 600；设置了密码时和其他个人数据一样加密。
- 在线演示模式下什么都不写。保存出错（磁盘满、加密数据还没登录）不影响对话本身，只是这一轮没记下。
- 记录里可能有 AI 调用控制台功能算出的结果，以及你勾选“允许查看原始数据行”时发出的数据行，
  都只在这台电脑上，不会上传到任何地方。
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import demo, securestore
from .api import InputError

FILE_NAME = "ai_history.json"
VERSION = 1
MAX_PAST = 30                  # 最多留多少段旧对话
MAX_STEP_CHARS = 4000          # 每次功能调用的输入 / 结果最多存多少字
MAX_FILE_BYTES = 8 * 1024 * 1024   # 文件超过这个大小就先丢最旧的对话，再丢继续对话用的原始消息

_LOCK = threading.Lock()


def _home() -> Path:
    from .resources import user_home
    return user_home()


def history_file() -> Path:
    return _home() / FILE_NAME


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _empty(enabled: bool = True) -> Dict[str, Any]:
    return {"version": VERSION, "enabled": enabled, "current": None, "past": []}


def _read() -> Dict[str, Any]:
    f = history_file()
    if not f.exists():
        return _empty()
    try:
        d = securestore.read_json(f)
    except (OSError, ValueError):
        return _empty()
    if not isinstance(d, dict):
        return _empty()
    out = _empty(d.get("enabled") is not False)
    cur = d.get("current")
    if isinstance(cur, dict) and isinstance(cur.get("turns"), list):
        out["current"] = cur
    past = d.get("past")
    if isinstance(past, list):
        out["past"] = [p for p in past if isinstance(p, dict) and isinstance(p.get("turns"), list)][-MAX_PAST:]
    return out


def _write(d: Dict[str, Any]) -> bool:
    if demo.enabled():
        return False
    body = json.dumps(d, ensure_ascii=False, default=str)
    while len(body.encode("utf-8")) > MAX_FILE_BYTES:
        if d["past"]:
            d["past"].pop(0)
        elif d.get("current") and d["current"].get("messages"):
            d["current"]["messages"] = []        # 只留看得到的问答；重启后这段对话不能再接着问
            d["current"]["resumable"] = False
        elif d.get("current") and len(d["current"].get("turns") or []) > 1:
            d["current"]["turns"] = d["current"]["turns"][1:]
        else:
            break
        body = json.dumps(d, ensure_ascii=False, default=str)
    try:
        f = history_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        securestore.write_text(f, body)
        return True
    except OSError:
        return False


def enabled() -> bool:
    if demo.enabled():
        return False
    with _LOCK:
        return _read()["enabled"]


def _clip(v: Any) -> Any:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    if len(s) <= MAX_STEP_CHARS:
        return s
    try:   # 功能结果是 JSON：与交给模型时同一规则截短（先截长列表，规则解读、输入回显保留），不整体砍尾
        obj = json.loads(s)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        from .assistant import fit_result
        return fit_result(obj, MAX_STEP_CHARS)
    return s[:MAX_STEP_CHARS] + "…（已截断）"


def _turn(question: str, page: str, reply: str, note: Any, steps: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"at": _now(), "q": question, "page": page, "reply": reply, "note": note or None,
            "steps": [{"title": str(s.get("title") or s.get("tool") or ""), "ok": bool(s.get("ok")),
                       "input": _clip(s.get("input")), "result": _clip(s.get("result"))} for s in steps or []]}


def _title(turns: List[Dict[str, Any]]) -> str:
    q = " ".join(str(turns[0].get("q") or "").split()) if turns else ""
    return (q[:40] + "…") if len(q) > 40 else (q or "（空对话）")


# ====================================================================== 给 assistant.py 用的几个钩子
def restore(conv: Any) -> None:
    """控制台启动后第一次用到对话时，把上次没结束的那段对话接回来（每个账号只做一次）。"""
    if getattr(conv, "history_loaded", False):
        return
    conv.history_loaded = True
    if demo.enabled() or conv.messages:
        return
    with _LOCK:
        d = _read()
    cur = d.get("current")
    if not d["enabled"] or not cur:
        return
    msgs = cur.get("messages")
    if isinstance(msgs, list) and msgs and cur.get("provider"):
        conv.provider = str(cur["provider"])
        conv.messages = msgs
        conv.model = str(cur["model"]) if cur.get("model") else None
        fz = cur.get("frozen")   # Claude：这段对话固定的系统提示和工具名（assistant.frozen_toolset），原样接回
        if isinstance(fz, dict) and isinstance(fz.get("system"), str) and isinstance(fz.get("names"), list):
            conv.frozen = fz
    else:   # 原始消息太大没存下：接不上了，放进“以前的对话”
        with _LOCK:
            d = _read()
            _archive(d)
            _write(d)


def record_turn(conv: Any, question: str, page: str, reply: str, note: Any, steps: List[Dict[str, Any]]) -> bool:
    """一问一答结束后存一下。关闭了保存就什么都不做。"""
    with _LOCK:
        d = _read()
        if not d["enabled"] or demo.enabled():
            return False
        cur = d.get("current")
        if not cur or cur.get("provider") != conv.provider:
            if cur and cur.get("turns"):
                _archive(d)
            cur = {"id": secrets.token_hex(6), "started": _now(), "provider": conv.provider, "turns": []}
            d["current"] = cur
        cur["turns"].append(_turn(question, page, reply, note, steps))
        cur["messages"] = conv.messages
        cur["frozen"] = getattr(conv, "frozen", None)
        cur["model"] = getattr(conv, "model", None)
        cur["resumable"] = True
        cur["updated"] = _now()
        return _write(d)


def _archive(d: Dict[str, Any]) -> None:
    cur = d.get("current")
    if cur and cur.get("turns"):
        d["past"].append({"id": cur.get("id") or secrets.token_hex(6), "started": cur.get("started"),
                          "ended": cur.get("updated") or _now(), "title": _title(cur["turns"]),
                          "turns": cur["turns"]})
        d["past"] = d["past"][-MAX_PAST:]
    d["current"] = None


def archive_current() -> None:
    """点“新对话”或换了服务：当前这段对话放进“以前的对话”（只留问答，不再能接着问）。"""
    with _LOCK:
        d = _read()
        if not d["enabled"] or not d.get("current"):
            return
        _archive(d)
        _write(d)


# ====================================================================== 网页接口
def _summary(d: Dict[str, Any]) -> Dict[str, Any]:
    f = history_file()
    try:
        size = f.stat().st_size if f.exists() else 0
    except OSError:
        size = 0
    cur = d.get("current") or {}
    return {"enabled": bool(d["enabled"]) and not demo.enabled(), "demo": demo.enabled(),
            "file": str(f), "bytes": size, "current_turns": len(cur.get("turns") or []),
            "past": [{"id": p.get("id"), "title": p.get("title") or _title(p["turns"]), "started": p.get("started"),
                      "ended": p.get("ended"), "turns": len(p["turns"])} for p in reversed(d["past"])]}


def history_api(req: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from . import assistant   # 避免循环导入：清空时也要把内存里的对话一起重来
    req = req or {}
    action = req.get("action") or "status"
    with _LOCK:
        d = _read()
    if action == "status":
        return _summary(d)
    if action == "current":
        assistant.status()                 # 先把上次没结束的对话接回内存（只做一次）
        with _LOCK:
            d = _read()
        cur = d.get("current") or {}
        live = assistant.CONV.messages
        return {**_summary(d), "turns": (cur.get("turns") or []) if d["enabled"] else [],
                "resumable": bool(live) and d["enabled"]}
    if action == "get":
        pid = str(req.get("id") or "")
        for p in d["past"]:
            if p.get("id") == pid:
                return {"id": pid, "title": p.get("title"), "started": p.get("started"), "ended": p.get("ended"),
                        "turns": p["turns"]}
        raise InputError("找不到这段对话记录，可能已经删除了")
    if action == "delete":
        pid = str(req.get("id") or "")
        with _LOCK:
            d = _read()
            keep = [p for p in d["past"] if p.get("id") != pid]
            if len(keep) == len(d["past"]):
                raise InputError("找不到这段对话记录，可能已经删除了")
            d["past"] = keep
            _write(d)
        return _summary(d)
    if action == "clear":
        if req.get("confirm") is not True:
            raise InputError("清空对话记录需要先确认")
        assistant.reset_memory()          # 正在回答时不清空（会报“请稍等”），免得刚清空又被写回
        with _LOCK:
            d = _empty(_read()["enabled"])
            _write(d)
        return _summary(d)
    if action == "set":
        on = req.get("enabled")
        if not isinstance(on, bool):
            raise InputError("请选择保存还是不保存对话记录")
        if demo.enabled():
            raise InputError("在线演示不保存任何对话记录")
        with _LOCK:
            d = _read()
            if on:
                d["enabled"] = True               # 从下一问开始记
            else:
                if (d.get("current") or d["past"]) and req.get("confirm") is not True:
                    raise InputError("关闭保存会同时删除已经保存的对话记录，需要先确认")
                d = _empty(False)
            _write(d)
        return _summary(d)
    raise InputError("不认识的操作")


ROUTES = {"/api/ai/history": history_api}
