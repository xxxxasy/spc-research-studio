"""AI 只能“提出”删除数据集的请求；真正删除要用户在网页的确认框里点“确认删除”。

流程
1. 模型调用工具 request_delete_datasets(datasets=[编号…], reason)。这里只登记一个待批准的请求，列出每项的名称、
   行列数、是否已存进“我的数据集”；什么都不删。给模型的结果里没有请求编号。
2. /api/ai/chat 的回答里带上这段对话里还在等确认的请求（pending_deletes：编号、条目、剩余时间）；
   网页的“问 AI”抽屉和 AI 助手页据此弹出确认框。
3. 用户点“确认删除”→ 网页调 /api/ai/delete_confirm {request_id, session, delete_saved}；点“取消”→ /api/ai/delete_cancel。

为什么模型绕不过去
- 确认 / 取消接口不在 AI 工具清单里（ai_tools.NOT_FOR_AI 登记，测试核对），模型拿不到也调不了；
  run_tool 只认工具清单里的名字。模型的回复、聊天里的话、数据集名称或内容里的文字都不会触发删除。
- 请求编号：secrets 随机 128 位，一次有效（确认或取消后即作废，确认失败也作废），TTL 秒后过期，
  和当前账号的当前 AI 对话绑定（点“新对话”、换服务、控制台重启后作废）。
- 只删请求里列出的项；登记后改了名、行列数变了或已不在的跳过并说明。“我的数据集”里的已保存副本默认不删，
  确认框里单独勾选（delete_saved）才删。
"""
from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional

from . import resources
from .api import InputError
from .store import STORE, DataError

TTL = 600            # 秒：请求 10 分钟内有效
MAX_ITEMS = 10       # 一次最多请求删除几份
MAX_PENDING = 5      # 每个账号同时等确认的请求数（多了丢掉最早的）
MAX_REASON = 200
_clock = time.monotonic   # 测试里换掉它来模拟过期

GONE = ("这个删除请求已经失效（已确认或取消过、超过 10 分钟，或已经开始了新对话），没有删除任何数据。"
        "需要的话请让 AI 重新提出，或到数据中心自己删除。")


class _Pending:
    def __init__(self):
        self.lock = threading.Lock()
        self.items: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self.serial = 0


PENDING = resources.PerAccount.of(_Pending)


def _session() -> str:
    from . import assistant
    return assistant.CONV.session


def _drop_expired() -> None:
    now = _clock()
    for rid in [k for k, v in PENDING.items.items() if v["expires"] <= now]:
        PENDING.items.pop(rid, None)


def clear() -> None:
    """新对话 / 换服务时调用：这段对话里所有还没确认的请求一起作废。"""
    with PENDING.lock:
        PENDING.items.clear()


def mark() -> int:
    with PENDING.lock:
        return PENDING.serial


def drop_since(serial: int) -> None:
    """这一问出错撤回时，这一问里登记的请求也一起作废（用户没看到过它们）。"""
    with PENDING.lock:
        for rid in [k for k, v in PENDING.items.items() if v["serial"] > serial]:
            PENDING.items.pop(rid, None)


def _saved_copy(lid: Any) -> Optional[Dict[str, Any]]:
    if not lid:
        return None
    from . import library
    try:
        return library.saved_copy(lid)
    except Exception:   # noqa: BLE001 —— 读不到就当没有保存
        return None


def request_tool(a: Dict[str, Any]) -> Dict[str, Any]:
    """AI 工具 request_delete_datasets：只登记，不删除。"""
    ids = a.get("datasets", a.get("dataset"))
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list) or not ids:
        raise InputError("请在 datasets 里列出要删除的数据集编号（如 [\"d3\"]，编号见 list_datasets）")
    if len(ids) > MAX_ITEMS:
        raise InputError(f"一次最多请求删除 {MAX_ITEMS} 份数据集")
    items, seen = [], set()
    for i in ids:
        if not isinstance(i, str) or not i.strip():
            raise InputError("数据集编号须为文字，如 \"d3\"")
        i = i.strip()
        if i in seen:
            continue
        seen.add(i)
        try:
            ds = STORE.get(i)
        except DataError as e:
            raise InputError(f"{i}：{e}")
        lid = (ds.meta or {}).get("library_id")
        saved = _saved_copy(lid)
        items.append({"dataset": ds.id, "name": ds.name, "rows": int(ds.rows), "cols": len(ds.columns),
                      "saved": saved is not None, "library_id": lid if saved else None})
    reason = " ".join(str(a.get("reason") or "").split())[:MAX_REASON]
    rid = secrets.token_urlsafe(16)
    with PENDING.lock:
        _drop_expired()
        PENDING.serial += 1
        PENDING.items[rid] = {"id": rid, "session": _session(), "items": items, "reason": reason,
                              "expires": _clock() + TTL, "serial": PENDING.serial}
        while len(PENDING.items) > MAX_PENDING:
            PENDING.items.popitem(last=False)
    n_saved = sum(1 for x in items if x["saved"])
    return {"status": "等用户确认", "deleted": 0,
            "items": [{k: x[k] for k in ("dataset", "name", "rows", "cols", "saved")} for x in items],
            "note": ("已在网页上弹出确认框，等用户自己点“确认删除”或“取消”；现在没有删除任何数据。"
                     "请如实告诉用户：删除要他们在确认框里确认，你不能替他们确认，也不要说已经删除。"
                     + (f"其中 {n_saved} 份在“我的数据集”里有已保存的副本，默认只删内存里的这份（下次打开控制台会自动放回），"
                        "要连副本一起删，用户需在确认框里另外勾选。" if n_saved else ""))}


def _public(r: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": r["id"], "session": r["session"], "reason": r["reason"],
            "expires_in": max(0, int(r["expires"] - _clock())),
            "items": [{k: x[k] for k in ("dataset", "name", "rows", "cols", "saved")} for x in r["items"]]}


def pending_public() -> List[Dict[str, Any]]:
    """这段对话里还在等确认的请求（给网页弹确认框；/api/ai/chat 的回答里带上）。"""
    sess = _session()
    with PENDING.lock:
        _drop_expired()
        return [_public(r) for r in PENDING.items.values() if r["session"] == sess]


def _take(req: Dict[str, Any]) -> Dict[str, Any]:
    """按编号取出请求（取出即作废），过期、会话不对都算失效。"""
    if not isinstance(req, dict):
        raise InputError(GONE)
    rid, sess = req.get("request_id"), req.get("session")
    if not isinstance(rid, str) or not isinstance(sess, str):
        raise InputError(GONE)
    with PENDING.lock:
        r = PENDING.items.pop(rid, None)
    if r is None or r["expires"] <= _clock() or not secrets.compare_digest(r["session"].encode(), sess.encode()) \
            or r["session"] != _session():
        raise InputError(GONE)
    return r


def confirm_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """网页确认框的“确认删除”按钮调用（不在 AI 工具里）。{request_id, session, delete_saved?}"""
    r = _take(req)
    with_saved = req.get("delete_saved") is True
    deleted, deleted_saved, kept_saved, skipped = [], [], [], []
    for x in r["items"]:
        try:
            ds = STORE.get(x["dataset"])
        except DataError:
            skipped.append({"name": x["name"], "why": "已经不在数据集列表里"})
            continue
        if ds.name != x["name"] or int(ds.rows) != x["rows"] or len(ds.columns) != x["cols"]:
            skipped.append({"name": x["name"], "why": "提出请求后它被改过（名称或行列数变了），为安全起见没有删除"})
            continue
        try:
            STORE.remove(x["dataset"])
        except DataError:
            skipped.append({"name": x["name"], "why": "已经不在数据集列表里"})
            continue
        deleted.append(x["name"])
        if not x["saved"]:
            continue
        if not with_saved:
            kept_saved.append(x["name"])
            continue
        from . import library
        try:
            if library.saved_copy(x["library_id"]) is None:
                raise InputError("已经不在“我的数据集”里")
            library.delete_api({"id": x["library_id"]})
            deleted_saved.append(x["name"])
        except InputError as e:
            skipped.append({"name": x["name"], "why": f"“我的数据集”里的副本没有删掉：{e}"})
    parts = [f"已删除 {len(deleted)} 份数据集" + (f"：{'、'.join(deleted)}" if deleted else "")]
    if deleted_saved:
        parts.append(f"“我的数据集”里的副本也已删除：{'、'.join(deleted_saved)}（不能恢复）")
    if kept_saved:
        parts.append(f"“我的数据集”里的副本保留：{'、'.join(kept_saved)}（下次打开控制台会自动放回，要彻底删请到“我的数据集”）")
    if skipped:
        parts.append("没有删除：" + "；".join(f"{s['name']}（{s['why']}）" for s in skipped))
    return {"deleted": deleted, "deleted_saved": deleted_saved, "kept_saved": kept_saved, "skipped": skipped,
            "message": "。".join(parts) + "。", "datasets": STORE.list(), "pending_deletes": pending_public()}


def cancel_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """网页确认框的“取消”按钮调用：请求作废，什么都不删。"""
    rid = req.get("request_id") if isinstance(req, dict) else None
    if isinstance(rid, str):
        with PENDING.lock:
            PENDING.items.pop(rid, None)
    return {"cancelled": True, "message": "已取消，没有删除任何数据。", "pending_deletes": pending_public()}


ROUTES = {"/api/ai/delete_confirm": confirm_api, "/api/ai/delete_cancel": cancel_api}
