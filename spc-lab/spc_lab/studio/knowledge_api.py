"""文献知识库的网页接口（纯函数，便于测试）。

  /api/knowledge/list     {source?, chart?, data_type?, year?, q?}   → {cards, facets, n_builtin, n_user, distilled}
  /api/knowledge/get      {id}                                        → {card（含小节、结构化特征、相关卡片）, markdown}
  /api/knowledge/save     {card: {id, title, authors, year, …, sections: {小节: 文字}}} 或 {markdown}
                                                                      → 写到 $SPC_LAB_HOME/knowledge/cards/<id>.md
  /api/knowledge/delete   {id}                                        → 只删你的卡片（内置卡片只读）
  /api/knowledge/ingest   {action: "add" | "run" | "list" | "retry" | "remove" | "clear_done" | "clear_all" | "set_ai", …}
        add   一次一篇：{name, pdf_base64} / {name, text} / {bibtex}（可多条）/ {from_notebook: true}；use_ai 可选
              只在本机提取片段并估计 token，不调用 AI
        run   处理队列里的下一篇（或 {id}）；{rules_only: true} 只用规则。网页循环调用，每次一篇
  /api/knowledge/patterns {}                                          → 各维度的计数与卡片编号、跨论文观察
  /api/knowledge/distill  {rebuild?: true}                            → 规则（≥ 2 篇支持）、元学习器先验表，存 distilled.json
  /api/knowledge/ask      {question, mode: "local" | "estimate" | "ai"} → 本地答案（不花 token）/ 估计 token / 问 AI
  /api/knowledge/export   {}                                          → 你的卡片 + 生成的 index.md 打包成 zip（base64）
  /api/knowledge/exclude  {id, excluded: true|false, note?}           → 标为“测试 / 排除”（旁挂文件 excluded.json，不改卡片）：
                                                                        不进汇总、提炼的规则、元学习器先验和问答；列表里照常显示并带标记
"""
from __future__ import annotations

from typing import Any, Dict, List

from . import knowledge as K
from .api import InputError


def _cards_filtered(req: Dict[str, Any]) -> List[Dict[str, Any]]:
    cards = list(K.all_cards().values())
    src = req.get("source")
    chart = req.get("chart")
    dtype = req.get("data_type")
    year = req.get("year")
    q = str(req.get("q") or "").strip().lower()
    out = []
    for c in cards:
        f = c["features"]
        if src and c["source"] != src:
            continue
        if chart and chart not in f["charts"] and chart not in f["baselines"]:
            continue
        if dtype and f["data_type"] != dtype:
            continue
        if year not in (None, "") and str(c["year"]) != str(year):
            continue
        if q and q not in (c["title"] + " " + c["id"] + " " + c["authors"] + " " + " ".join(f["topics"])).lower():
            continue
        out.append(c)
    out.sort(key=lambda c: (-(c["year"] if isinstance(c["year"], int) else 0), c["id"]))
    return out


def list_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    allc = list(K.all_cards().values())
    cards = _cards_filtered(req)
    charts = sorted({k for c in allc for k in c["features"]["charts"]})
    return {"cards": [K._brief(c) for c in cards], "total": len(allc),
            "n_excluded": sum(1 for c in allc if c.get("excluded")),
            "n_builtin": sum(1 for c in allc if c["builtin"]), "n_user": sum(1 for c in allc if not c["builtin"]),
            "facets": {"charts": [{"key": k, "label": K.CHARTS[k][0] if k in K.CHARTS else k} for k in charts],
                       "data_types": [{"key": k, "label": v} for k, v in K.DATA_TYPES.items()
                                      if any(c["features"]["data_type"] == k for c in allc)],
                       "years": sorted({c["year"] for c in allc if isinstance(c["year"], int)}, reverse=True),
                       "sources": [s for s in K.SOURCES if any(c["source"] == s for c in allc)]},
            "sections": [t for _, t in K.SECTIONS], "builtin_dir_found": K.builtin_dir() is not None,
            "user_dir": str(K.cards_dir()), "distilled": K.distilled_status()}


def get_api(req: Dict[str, Any]) -> Dict[str, Any]:
    cid = str((req or {}).get("id") or "")
    cards = K.all_cards()
    c = cards.get(cid)
    if c is None:
        raise InputError("找不到这张卡片")
    from .refsync import related_map   # 相关卡片：Obsidian 双链、头信息 related
    related = [{"id": r, "title": cards[r]["title"]} for r in related_map(cards).get(cid, [])][:50]
    f = c["features"]
    card = {k: c[k] for k in ("id", "title", "authors", "year", "venue", "doi", "arxiv", "source", "source_detail",
                              "status", "confidence", "builtin")}
    card.update(overrides_builtin=bool(c.get("overrides_builtin")), sections=c["sections"], front=c["front"],
                excluded=bool(c.get("excluded")), excluded_note=c.get("excluded_note", ""),
                features={k: v for k, v in f.items()},
                chart_labels=[K.CHARTS[k][0] for k in f["charts"] if k in K.CHARTS], related=related)
    return {"card": card, "markdown": K.card_markdown(c), "editable": True,
            "note": "内置卡片只读；保存时会存成你自己的一份（同编号覆盖显示）。" if c["builtin"] else ""}


def save_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    if isinstance(req.get("markdown"), str) and req["markdown"].strip():
        text = req["markdown"]
        if len(text.encode("utf-8")) > K.MAX_CARD_BYTES:
            raise InputError("卡片太长（上限 256 KB）")
        parsed = K.parse_card(text, str(req.get("id") or ""))
        card = {"id": parsed["id"], "title": parsed["title"], "authors": parsed["authors"], "year": parsed["year"],
                "venue": parsed["venue"], "doi": parsed["doi"], "arxiv": parsed["arxiv"], "status": parsed["status"],
                "front": {k: v for k, v in parsed["front"].items()
                          if k not in ("id", "title", "authors", "year", "venue", "doi", "arxiv", "status")},
                "sections": parsed["sections"], "source": parsed["front"].get("source")}
    elif isinstance(req.get("card"), dict):
        card = dict(req["card"])
        if not isinstance(card.get("sections"), dict):
            card["sections"] = {}
        # 编辑已有卡片时保留它原来的结构化头信息
        old = K.all_cards().get(K.safe_id(card.get("id") or ""))
        front = dict(old["front"]) if old else {}
        front.update(card.get("front") or {})
        if old and old["builtin"]:
            front["based_on"] = "builtin"
            front.pop("source", None)
            card.setdefault("source", "manual")
        card["front"] = front
        card.setdefault("source", front.get("source") or "manual")
    else:
        raise InputError("请给出卡片内容（card 或 markdown）")
    c = K.save_card(card, card.get("source") or "manual")
    return {"card": K._brief(c), "saved": c["id"], "distilled": K.distilled_status()}


def delete_api(req: Dict[str, Any]) -> Dict[str, Any]:
    cid = str((req or {}).get("id") or "")
    if not K.SAFE_ID.match(cid):
        raise InputError("卡片编号不对")
    if not K.delete_card(cid):
        if cid in K.all_cards():
            raise InputError("内置卡片是只读的，不能删除")
        raise InputError("找不到这张卡片")
    return {"deleted": cid, "distilled": K.distilled_status()}


def ingest_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    action = req.get("action", "add")
    if action == "add":
        items = K.queue_add(req)
        out = K.queue_list()
        out["added"] = [K._public_item(i) for i in items]
        if req.get("run"):
            out["run"] = K.queue_run({"id": items[0]["id"], "rules_only": req.get("rules_only")}) if items else None
        return out
    if action == "run":
        return K.queue_run(req)
    if action == "list":
        return K.queue_list()
    if action in ("retry", "remove", "clear_done", "clear_all", "set_ai", "reset_running"):
        item_id = req.get("id")
        if item_id is not None and not (isinstance(item_id, str) and item_id.isalnum()):
            raise InputError("条目编号不对")
        return K.queue_edit(action, item_id, req.get("use_ai"))
    raise InputError("action 须为 add、run、list、retry、remove、clear_done、clear_all 或 set_ai")


def patterns_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return K.patterns()


def distill_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    d = None if req.get("rebuild") else K.load_distilled()
    if d is None or K.distilled_status()["stale"]:
        d = K.distill()
    return {**d, "status": K.distilled_status(), "path": str(K.distilled_file())}


def ask_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    mode = req.get("mode", "local")
    if mode not in ("local", "estimate", "ai"):
        raise InputError("mode 须为 local、estimate 或 ai")
    return K.ask(str(req.get("question") or ""), use_ai=(mode == "ai"), estimate_only=(mode == "estimate"))


def export_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return K.export_zip()


def exclude_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    cid = str(req.get("id") or "")
    if cid not in K.all_cards():
        raise InputError("找不到这张卡片")
    flag = req.get("excluded", True)
    if not isinstance(flag, bool):
        raise InputError("excluded 须为 true 或 false")
    ex = K.set_excluded(cid, flag, str(req.get("note") or ""))
    return {"id": cid, "excluded": cid in ex, "n_excluded": len(ex), "distilled": K.distilled_status()}


ROUTES: Dict[str, Any] = {
    "/api/knowledge/list": list_api,
    "/api/knowledge/get": get_api,
    "/api/knowledge/save": save_api,
    "/api/knowledge/delete": delete_api,
    "/api/knowledge/ingest": ingest_api,
    "/api/knowledge/patterns": patterns_api,
    "/api/knowledge/distill": distill_api,
    "/api/knowledge/ask": ask_api,
    "/api/knowledge/export": export_api,
    "/api/knowledge/exclude": exclude_api,
}

# 上传的 PDF 以 base64 放在 JSON 里（每篇 ≤ 40 MB，base64 后约 54 MB）；server.py 并入 BIG_BODY
BIG_BODY = {"/api/knowledge/ingest": 56 * 1024 * 1024, "/api/knowledge/save": 512 * 1024}
