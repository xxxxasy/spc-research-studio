"""卡片的读取、列出、保存与删除。"""
from __future__ import annotations

import re
import time

from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Optional

from .. import securestore
from ..api import InputError
from ._base import (
    MAX_CARD_BYTES, SAFE_ID, SOURCES, _LOCK, _atomic_write, _h1, _scalar, builtin_dir, cards_dir, dump_front_matter,
    excluded_file, parse_front_matter, parse_sections, safe_id)
from .features import CHARTS, DATA_TYPES, features


# ====================================================================== 卡片读取
def _year(v: Any) -> Any:
    if isinstance(v, int):
        return v
    m = re.search(r"(19|20)\d{2}", str(v or ""))
    return int(m.group(0)) if m else ""


def parse_card(text: str, fallback_id: str = "", builtin: bool = False) -> Dict[str, Any]:
    """解析一张卡片（头信息可缺；缺头信息时从“# 标题”和“**字段**：值”行里找）。"""
    front, body = parse_front_matter(text)
    if not front:
        for m in re.finditer(r"^\s*[-*]?\s*\**(id|title|authors|year|venue|doi|arxiv|source)\**\s*[:：]\s*(.+)$",
                             body, re.M | re.I):
            front.setdefault(m.group(1).lower(), _scalar(m.group(2).strip()))
    sections = parse_sections(body)
    cid = str(front.get("id") or fallback_id or "").strip()
    if not cid:
        cid = safe_id(_h1(body))[:60] or "card"
    title = str(front.get("title") or _h1(body) or cid).strip()
    arxiv = str(front.get("arxiv") or "").strip()
    if not arxiv:
        m = re.search(r"(\d{4}\.\d{4,5})", str(front.get("arxiv_url") or ""))
        arxiv = m.group(1) if m else (cid if re.fullmatch(r"\d{4}\.\d{4,5}", cid) else "")
    src = str(front.get("source") or "").strip()
    if builtin:
        source, source_detail = "builtin", src
    else:
        source = src if src in SOURCES and src != "builtin" else "manual"
        source_detail = "" if src in SOURCES else src
    card = {"id": cid, "title": title, "authors": str(front.get("authors") or "").strip(),
            "year": _year(front.get("year")), "venue": str(front.get("venue") or "").strip(),
            "doi": str(front.get("doi") or "").strip(), "arxiv": arxiv, "source": source,
            "source_detail": source_detail, "status": str(front.get("status") or "").strip(),
            "confidence": str(front.get("card_confidence") or "").strip(), "builtin": builtin,
            "front": front, "sections": dict(sections), "body": body}
    card["features"] = features(card)
    card["charts"] = card["features"]["charts"]
    card["data_type"] = card["features"]["data_type"]
    return card


def _read_dir(d: Optional[Path], builtin: bool) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if d is None or not d.is_dir():
        return out
    for f in sorted(d.glob("*.md")):
        if f.name.lower() in ("readme.md", "index.md", "card_template.md"):
            continue
        try:
            if f.stat().st_size > MAX_CARD_BYTES * 4:
                continue
            text = securestore.read_text(f)
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        try:
            c = parse_card(text, f.stem, builtin)
        except Exception:  # 一张坏卡片不影响其他卡片
            continue
        c["file"] = f.name
        c["mtime"] = f.stat().st_mtime
        out[c["id"]] = c
    return out


def load_excluded() -> Dict[str, str]:
    """标为“测试 / 排除”的卡片：{编号: 备注}。存在旁挂文件 excluded.json 里，不改卡片本身。"""
    import json
    try:
        d = json.loads(securestore.read_text(excluded_file()))
    except (OSError, ValueError):
        return {}
    items = d.get("excluded") if isinstance(d, dict) else None
    if not isinstance(items, dict):
        return {}
    return {str(k): str(v or "")[:200] for k, v in items.items() if SAFE_ID.match(str(k))}


def set_excluded(cid: str, excluded: bool, note: str = "") -> Dict[str, str]:
    """把一张卡片标为“测试 / 排除”（或取消）。被排除的卡片不进汇总、提炼的规则、元学习器先验和问答，卡片列表里照常显示并带标记。"""
    import json
    cid = str(cid or "")
    if not SAFE_ID.match(cid):
        raise InputError("卡片编号不对")
    with _LOCK:
        cur = load_excluded()
        if excluded:
            cur[cid] = _clean_text(note, 200) or "测试"
        else:
            cur.pop(cid, None)
        _atomic_write(excluded_file(), json.dumps({"format": "spc-knowledge-excluded", "excluded": cur},
                                                  ensure_ascii=False, indent=1))
    return cur


def all_cards() -> Dict[str, Dict[str, Any]]:
    """内置卡片 + 你的卡片（同编号时你的卡片覆盖内置卡片）。标为“测试 / 排除”的卡片也在内，带 excluded 标记。"""
    cards = _read_dir(builtin_dir(), True)
    for cid, c in _read_dir(cards_dir(), False).items():
        if cid in cards:
            c["overrides_builtin"] = True
        cards[cid] = c
    ex = load_excluded()
    for cid, c in cards.items():
        c["excluded"] = cid in ex
        if cid in ex:
            c["excluded_note"] = ex[cid]
    return cards


def active_cards() -> Dict[str, Dict[str, Any]]:
    """参与汇总、提炼、先验和问答的卡片：去掉标为“测试 / 排除”的。"""
    return {cid: c for cid, c in all_cards().items() if not c.get("excluded")}


def _brief(c: Dict[str, Any]) -> Dict[str, Any]:
    f = c["features"]
    return {"id": c["id"], "title": c["title"], "authors": c["authors"], "year": c["year"], "venue": c["venue"],
            "source": c["source"], "status": c["status"], "builtin": c["builtin"],
            "overrides_builtin": bool(c.get("overrides_builtin")), "charts": f["charts"],
            "chart_labels": [CHARTS[k][0] for k in f["charts"] if k in CHARTS], "data_type": f["data_type"],
            "data_type_label": DATA_TYPES.get(f["data_type"], f["data_type"]), "autocorrelation": f["autocorrelation"],
            "arl0": f["arl0"], "datasets": f["datasets"], "topics": f["topics"][:8], "confidence": c["confidence"],
            "excluded": bool(c.get("excluded")), "excluded_note": c.get("excluded_note", "")}


def card_markdown(card: Dict[str, Any]) -> str:
    front = dict(card.get("front") or {})
    for k in ("id", "title", "authors", "year", "venue", "doi", "arxiv", "source", "status"):
        if card.get(k) not in (None, ""):
            front[k] = card[k]
    body = [f"# {card.get('title') or card.get('id')}", ""]
    for heading, text in (card.get("sections") or {}).items():
        body += [f"## {heading}", (text or "").strip(), ""]
    return dump_front_matter(front) + "\n" + "\n".join(body).rstrip() + "\n"


# ====================================================================== 保存 / 删除你的卡片
def _clean_text(v: Any, limit: int) -> str:
    s = str(v if v is not None else "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return s[:limit]


def _card_path(cid: str) -> Path:
    if not SAFE_ID.match(cid):
        raise InputError("卡片编号只能含字母、数字和 . _ -（例如 2403.01234 或 smith2021-ewma）")
    return cards_dir() / f"{cid}.md"


def save_card(card: Dict[str, Any], source: str = "manual") -> Dict[str, Any]:
    """写一张你的卡片；card 至少有 id、title；sections 为 {小节标题: 文字}。返回解析后的卡片。"""
    cid = safe_id(card.get("id") or "")
    if not cid:
        raise InputError("请填写卡片编号")
    path = _card_path(cid)
    title = " ".join(_clean_text(card.get("title"), 500).split())
    if not title:
        raise InputError("请填写论文题目")
    front = {}
    for k, v in (card.get("front") or {}).items():
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,40}", str(k)) and k not in ("id", "title"):
            if isinstance(v, list):
                front[k] = [_clean_text(x, 300) if isinstance(x, str) else x for x in v[:50]
                            if isinstance(x, (str, int, float)) and not isinstance(x, bool)]
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                front[k] = v
            elif isinstance(v, (str, bool)):
                front[k] = _clean_text(v, 2000)
    src = card.get("source") or source
    front["source"] = src if src in SOURCES and src != "builtin" else "manual"
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    old = path.exists()
    if old:
        try:
            of, _ = parse_front_matter(securestore.read_text(path))
            front.setdefault("created", of.get("created") or now)
        except (OSError, UnicodeDecodeError):
            pass
    front.setdefault("created", now)
    front["updated"] = now
    sections = OrderedDict()
    for h, t in (card.get("sections") or {}).items():
        h = " ".join(_clean_text(h, 60).split()).lstrip("#").strip()
        if h:
            sections[h] = _clean_text(t, 40000)
    out = {"id": cid, "title": title, "front": front, "sections": sections}
    for k in ("authors", "venue", "doi", "arxiv", "status"):
        if card.get(k) not in (None, ""):
            out[k] = " ".join(_clean_text(card[k], 2000).split())
    y = _year(card.get("year"))
    if y:
        out["year"] = y
    text = card_markdown(out)
    if len(text.encode("utf-8")) > MAX_CARD_BYTES:
        raise InputError("卡片太长（上限 256 KB）")
    with _LOCK:
        _atomic_write(path, text)
    c = parse_card(text, cid)
    c["file"] = path.name
    return c


def delete_card(cid: str) -> bool:
    cid = str(cid or "")
    path = _card_path(cid)
    with _LOCK:
        if not path.exists():
            return False
        path.unlink()
    return True
