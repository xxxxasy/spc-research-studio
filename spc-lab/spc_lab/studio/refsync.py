"""文献知识库的导出与 Obsidian 压缩包（只用 Python 标准库；refimport.py 的接口调用这里）。

  导出文献：把知识卡片写成 BibTeX（.bib）、RIS（.ris）或 CSL JSON（.json），可直接导入 Zotero、EndNote、
            JabRef 或交给 Pandoc / LaTeX 引用。字段：题目、作者、年份、期刊、DOI、arXiv、网址、摘要、标签、卡片编号。
  Obsidian 压缩包：
    导入  上传整个知识库（vault）的 .zip：只在内存里读，从不解压到硬盘（不存在“zip 路径穿越”写文件的问题）；
          仍然拒绝绝对路径、..、隐藏文件夹（.obsidian、__MACOSX）、符号链接条目和加密条目，
          限制条目数、单篇大小、解压后的总大小和压缩比（防“压缩炸弹”）。笔记里的文字只当数据。
    导出  每张卡片一篇 .md（YAML 头信息 + 小节 + “相关卡片”里的 [[双链]]），外加一篇索引笔记，打包成 .zip；
          解压到 Obsidian 知识库里即可用。
  相关卡片：卡片头信息里的 related（卡片编号）、从 Obsidian 导入时保留的 [[双链]]（links）——
            按卡片编号、题目、导出的笔记名或原笔记文件名对上其他卡片。

格式依据：BibTeX（Patashnik 1988, BibTeXing）；RIS（Research Information Systems 格式说明）；
CSL JSON（Citation Style Language 1.0.2 数据模式，citationstyles.org）；Obsidian 的 YAML 头信息与 [[双链]] 写法（help.obsidian.md）。
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import re
import stat
import time
import unicodedata
import zipfile
import zlib
from typing import Any, Dict, List, Optional, Tuple

from . import knowledge as K
from .api import InputError, bad_request

MAX_ZIP_BYTES = 50 * 1024 * 1024        # 上传的压缩包上限
MAX_ZIP_ENTRIES = 20000
MAX_ZIP_RATIO = 200                     # 单个条目解压后 / 压缩后 的上限（防压缩炸弹）
EXPORT_FORMATS = {"bibtex": ("bib", "application/x-bibtex"), "ris": ("ris", "application/x-research-info-systems"),
                  "csl": ("json", "application/json")}


# ====================================================================== 卡片 → 文献字段
def _authors_list(raw: Any) -> List[str]:
    """卡片里的作者字符串 → 每人一项。卡片里用“;”或“ and ”分隔；只有逗号时，逗号多于一个才按逗号切。"""
    s = " ".join(str(raw or "").split())
    if not s:
        return []
    if ";" in s or re.search(r"\s+and\s+", s):
        parts = re.split(r"\s*;\s*|\s+and\s+", s)
    elif s.count(",") >= 2:
        parts = s.split(",")
    else:
        parts = [s]
    return [p.strip() for p in parts if p.strip() and p.strip().lower() not in ("et al.", "et al", "others")]


def _split_name(name: str) -> Tuple[str, str]:
    """“John Smith” → (Smith, John)；“Smith, John” → (Smith, John)；单名 → (单名, "")。
    带小写前缀的姓（van der Waals、de la Cruz）整体作为姓。"""
    name = name.strip()
    if "," in name:
        last, first = name.split(",", 1)
        return last.strip(), first.strip()
    toks = name.split()
    if len(toks) == 1:
        return toks[0], ""
    i = len(toks) - 1
    while i > 1 and toks[i - 1][:1].islower():
        i -= 1
    return " ".join(toks[i:]), " ".join(toks[:i])


def _abstract(c: Dict[str, Any]) -> str:
    sec = c.get("sections") or {}
    for k in ("摘要", "Abstract", "abstract"):
        if (sec.get(k) or "").strip():
            return sec[k].strip()
    return str((c.get("front") or {}).get("abstract") or "").strip()


def _tags(c: Dict[str, Any]) -> List[str]:
    t = (c.get("front") or {}).get("tags")
    raw = t if isinstance(t, list) else re.split(r"[;,，；]+", str(t or ""))
    out = []
    for x in raw:
        x = " ".join(str(x).split()).lstrip("#")
        if x and x not in out:
            out.append(x)
    return out[:30]


def card_record(c: Dict[str, Any]) -> Dict[str, Any]:
    front = c.get("front") or {}
    doi = str(c.get("doi") or "").strip()
    return {"id": c["id"], "title": str(c.get("title") or c["id"]), "authors": _authors_list(c.get("authors")),
            "year": c.get("year") if isinstance(c.get("year"), int) else "", "venue": str(c.get("venue") or ""),
            "doi": doi, "arxiv": str(c.get("arxiv") or ""), "url": str(front.get("url") or ""),
            "abstract": _abstract(c), "tags": _tags(c), "key": str(front.get("cite_key") or "")}


# ---------------------------------------------------------------------- BibTeX
_BIB_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
            "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def bib_escape(s: str) -> str:
    """文字 → BibTeX 字段值（UTF-8 原样保留，biber / 现代 BibTeX 都能读；LaTeX 特殊字符转义，括号自然配平）。"""
    return "".join(_BIB_ESC.get(ch, ch) for ch in " ".join(str(s).split()))


def _ascii_word(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return re.sub(r"[^A-Za-z0-9]", "", s.encode("ascii", "ignore").decode("ascii"))


def cite_key(r: Dict[str, Any], used: set) -> str:
    key = re.sub(r"[^A-Za-z0-9_:.-]", "", r.get("key") or "")
    if not key:
        last = _ascii_word(_split_name(r["authors"][0])[0]).lower() if r["authors"] else ""
        word = next((_ascii_word(w).lower() for w in str(r["title"]).split()
                     if len(_ascii_word(w)) > 3 and w.lower() not in ("with", "from", "under", "using", "based")), "")
        key = f"{last or 'card'}{r['year'] or ''}{word}" or re.sub(r"[^A-Za-z0-9_.-]", "", r["id"]) or "card"
    base, i = key, 1
    while key.lower() in used:
        i += 1
        key = f"{base}{chr(ord('a') + i - 2) if i <= 27 else i}"
    used.add(key.lower())
    return key


def to_bibtex(recs: List[Dict[str, Any]]) -> str:
    used: set = set()
    out = [f"% 由 SPC 科研控制台的文献知识库导出（{time.strftime('%Y-%m-%d')}），共 {len(recs)} 条。", ""]
    for r in recs:
        typ = "article" if r["venue"] and not r["arxiv"] else "misc"
        fields: List[Tuple[str, str]] = [("title", "{" + bib_escape(r["title"]) + "}")]
        if r["authors"]:
            names = []
            for a in r["authors"]:
                last, first = _split_name(a)
                if first:
                    names.append(f"{bib_escape(last)}, {bib_escape(first)}")
                else:   # 机构作者或单名：整体放在花括号里，免得 BibTeX 按空格拆成名和姓
                    names.append("{" + bib_escape(last) + "}" if " " in last else bib_escape(last))
            fields.append(("author", " and ".join(names)))
        if r["year"]:
            fields.append(("year", str(r["year"])))
        if r["venue"]:
            fields.append(("journal" if typ == "article" else "howpublished", bib_escape(r["venue"])))
        if r["doi"]:
            fields.append(("doi", bib_escape(r["doi"])))
        if r["arxiv"]:
            fields += [("eprint", r["arxiv"]), ("archiveprefix", "arXiv")]
        if r["url"]:
            fields.append(("url", r["url"].replace("{", "%7B").replace("}", "%7D").replace(" ", "%20")))
        if r["abstract"]:
            fields.append(("abstract", bib_escape(r["abstract"][:6000])))
        if r["tags"]:
            fields.append(("keywords", bib_escape(", ".join(r["tags"]))))
        fields.append(("note", bib_escape(f"SPC knowledge card {r['id']}")))
        out.append(f"@{typ}{{{cite_key(r, used)},")
        out += [f"  {k} = {{{v}}}," for k, v in fields]
        out[-1] = out[-1].rstrip(",")
        out += ["}", ""]
    return "\n".join(out)


# ---------------------------------------------------------------------- RIS
def to_ris(recs: List[Dict[str, Any]]) -> str:
    lines: List[str] = []

    def tag(t: str, v: Any) -> None:
        v = " ".join(str(v).split())
        if v:
            lines.append(f"{t}  - {v}")
    for r in recs:
        lines.append(f"TY  - {'JOUR' if r['venue'] and not r['arxiv'] else 'GEN'}")
        tag("TI", r["title"])
        for a in r["authors"]:
            last, first = _split_name(a)
            tag("AU", f"{last}, {first}" if first else last)
        tag("PY", r["year"])
        tag("T2", r["venue"])
        tag("DO", r["doi"])
        tag("UR", r["url"] or (f"https://arxiv.org/abs/{r['arxiv']}" if r["arxiv"] else ""))
        tag("AB", r["abstract"][:6000])
        for t in r["tags"]:
            tag("KW", t)
        tag("N1", f"SPC knowledge card {r['id']}")
        tag("ID", r["key"] or r["id"])
        lines += ["ER  - ", ""]
    return "\r\n".join(lines)


# ---------------------------------------------------------------------- CSL JSON
def to_csl(recs: List[Dict[str, Any]]) -> str:
    items = []
    for r in recs:
        it: Dict[str, Any] = {"id": r["key"] or r["id"], "type": "article-journal" if r["venue"] and not r["arxiv"]
                              else "article", "title": r["title"]}
        if r["authors"]:
            it["author"] = []
            for a in r["authors"]:
                last, first = _split_name(a)
                it["author"].append({"family": last, "given": first} if first else {"literal": last})
        if r["year"]:
            it["issued"] = {"date-parts": [[r["year"]]]}
        if r["venue"]:
            it["container-title"] = r["venue"]
        if r["doi"]:
            it["DOI"] = r["doi"]
        if r["url"] or r["arxiv"]:
            it["URL"] = r["url"] or f"https://arxiv.org/abs/{r['arxiv']}"
        if r["arxiv"]:
            it["number"] = f"arXiv:{r['arxiv']}"
        if r["abstract"]:
            it["abstract"] = r["abstract"][:6000]
        if r["tags"]:
            it["keyword"] = ", ".join(r["tags"])
        it["note"] = f"SPC knowledge card {r['id']}"
        items.append(it)
    return json.dumps(items, ensure_ascii=False, indent=2)


def _choose_cards(req: Dict[str, Any]) -> List[Dict[str, Any]]:
    cards = K.all_cards()
    ids = req.get("ids")
    if ids is None:
        chosen = [c for c in cards.values() if not c["builtin"] or req.get("include_builtin")]
    else:
        if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
            raise bad_request("卡片编号列表")
        chosen = [cards[i] for i in ids if i in cards]
    if not chosen:
        raise InputError("没有可导出的卡片（默认只导出你自己的卡片；要连内置卡片一起导出，请勾选“包含内置卡片”）")
    if len(chosen) > 5000:
        raise InputError("一次最多导出 5000 张卡片")
    return sorted(chosen, key=lambda c: (str(c.get("year") or ""), c["id"]))


def export_refs(req: Dict[str, Any]) -> Dict[str, Any]:
    """{fmt: bibtex | ris | csl, ids?, include_builtin?} → {name, text, mime, count}"""
    fmt = str(req.get("fmt") or "bibtex")
    if fmt not in EXPORT_FORMATS:
        raise InputError("导出格式须为 BibTeX、RIS 或 CSL JSON")
    recs = [card_record(c) for c in _choose_cards(req)]
    text = {"bibtex": to_bibtex, "ris": to_ris, "csl": to_csl}[fmt](recs)
    ext, mime = EXPORT_FORMATS[fmt]
    return {"name": f"文献知识库_{time.strftime('%Y%m%d')}.{ext}", "text": text, "mime": mime, "count": len(recs),
            "format": fmt}


# ====================================================================== 相关卡片
def _norm(s: Any) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(s or "")).lower())


def related_map(cards: Dict[str, Dict[str, Any]]) -> Dict[str, List[str]]:
    """每张卡片 → 相关卡片编号（双向）。来源：头信息 related（编号）、links（Obsidian 双链目标）。"""
    from .refimport import _safe_name
    names: Dict[str, str] = {}
    for cid, c in cards.items():
        front = c.get("front") or {}
        keys = [cid, c.get("title"), _safe_name(c.get("title") or cid)]
        f = str(front.get("obsidian_file") or "")
        if f:
            keys.append(re.sub(r"\.md$", "", f.rsplit("/", 1)[-1], flags=re.I))
        for k in keys:
            n = _norm(k)
            if len(n) >= 2:
                names.setdefault(n, cid)
    rel: Dict[str, List[str]] = {cid: [] for cid in cards}

    def add(a: str, b: str) -> None:
        if a != b and b in rel and a in rel:
            if b not in rel[a]:
                rel[a].append(b)
            if a not in rel[b]:
                rel[b].append(a)
    for cid, c in cards.items():
        front = c.get("front") or {}
        for key in ("related", "links"):
            v = front.get(key)
            for t in (v if isinstance(v, list) else [v] if isinstance(v, str) and v else []):
                t = str(t).split("|")[0].split("#")[0].strip().strip("[]")
                tgt = t if t in cards else names.get(_norm(t.rsplit("/", 1)[-1]))
                if tgt:
                    add(cid, tgt)
    return rel


def related_for(cid: str) -> List[Dict[str, Any]]:
    cards = K.all_cards()
    if cid not in cards:
        return []
    return [{"id": r, "title": cards[r]["title"]} for r in related_map(cards).get(cid, [])][:50]


# ====================================================================== Obsidian：导出为 .zip
def _note_names(cards: List[Dict[str, Any]]) -> Dict[str, str]:
    from .refimport import _safe_name
    used: set = set()
    out = {}
    for c in cards:
        base = _safe_name(c.get("title") or c["id"])
        name, i = base, 1
        while name.lower() in used:
            i += 1
            name = f"{base} ({i})"
        used.add(name.lower())
        out[c["id"]] = name
    return out


def vault_zip(req: Dict[str, Any]) -> Dict[str, Any]:
    """知识卡片 → Obsidian 知识库压缩包：<文件夹>/<题目>.md（每张一篇）+ <文件夹>/00 知识卡片索引.md。"""
    from .refimport import _rel_parts, _safe_name, card_note
    chosen = _choose_cards(req)
    sub = str(req.get("folder") or "SPC 知识卡片").strip() or "SPC 知识卡片"
    folder = "/".join(_safe_name(p) for p in _rel_parts(sub)) or "SPC 知识卡片"
    allc = K.all_cards()
    rel = related_map(allc)
    names = _note_names(chosen)
    buf = io.BytesIO()
    by_year: Dict[str, List[str]] = {}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for c in chosen:
            c = dict(c)
            c["chart_labels"] = [K.CHARTS[k][0] for k in c["features"]["charts"] if k in K.CHARTS]
            text = card_note(c).rstrip("\n")
            links = [names[r] for r in rel.get(c["id"], []) if r in names]
            if links:
                text += "\n\n## 相关卡片\n\n" + "\n".join(f"- [[{n}]]" for n in links)
            text += f"\n\n← [[00 知识卡片索引]]\n"
            z.writestr(f"{folder}/{names[c['id']]}.md", text)
            by_year.setdefault(str(c.get("year") or "年份不详"), []).append(c["id"])
        idx = ["---", 'title: "SPC 知识卡片索引"', "tags: [spc-知识卡片]", "---", "", "# SPC 知识卡片索引", "",
               f"共 {len(chosen)} 张卡片，由 SPC 科研控制台的文献知识库导出（{time.strftime('%Y-%m-%d')}）。"
               "每张卡片一篇笔记；“相关卡片”一节里的双链来自卡片之间的关联（Obsidian 双链、相关卡片编号）。", ""]
        cmap = {c["id"]: c for c in chosen}
        for y in sorted(by_year, reverse=True):
            idx += [f"## {y}", ""]
            for cid in sorted(by_year[y], key=lambda i: str(cmap[i].get("title") or i).lower()):
                c = cmap[cid]
                who = _authors_list(c.get("authors"))
                who_s = (who[0] + (" 等" if len(who) > 1 else "")) if who else ""
                idx.append(f"- [[{names[cid]}]]" + (f" — {who_s}" if who_s else "") +
                           (f"，*{c['venue']}*" if c.get("venue") else ""))
            idx.append("")
        z.writestr(f"{folder}/00 知识卡片索引.md", "\n".join(idx))
    data = buf.getvalue()
    return {"name": f"Obsidian_知识卡片_{time.strftime('%Y%m%d')}.zip", "base64": base64.b64encode(data).decode("ascii"),
            "count": len(chosen), "bytes": len(data), "folder": folder,
            "links": sum(len([r for r in rel.get(c["id"], []) if r in names]) for c in chosen) // 2}


# ====================================================================== Obsidian：读上传的 .zip
def _zip_bytes(b64: Any) -> bytes:
    if not isinstance(b64, str) or not b64.strip():
        raise InputError("请先选择 Obsidian 知识库的 .zip 文件")
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[-1]
    if len(b64) > MAX_ZIP_BYTES * 4 // 3 + 16:
        raise InputError("压缩包太大（上限 50 MB）：可以只压缩放文献笔记的那个文件夹")
    try:
        return base64.b64decode(b64, validate=False)
    except (binascii.Error, ValueError):
        raise InputError("压缩包内容不对（base64 解码失败）") from None


def _zip_name_ok(name: str) -> Optional[List[str]]:
    """压缩包里的条目名 → 安全的相对路径各级；不安全或不需要（隐藏、系统文件夹）时返回 None。"""
    if "\x00" in name or len(name) > 1000:
        return None
    n = name.replace("\\", "/")
    if n.startswith("/") or re.match(r"^[A-Za-z]:", n):
        return None
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if any(p.startswith(".") or p == "__MACOSX" for p in parts):
        return None
    return parts


def read_vault_zip(b64: Any, filename: str = "") -> Dict[str, Any]:
    """返回 {vault_name, is_obsidian, notes: {相对路径: 文字}, skipped, rejected}。只在内存里读。"""
    from .refimport import MAX_NOTE_BYTES, MAX_VAULT_BYTES, MAX_VAULT_FILES
    data = _zip_bytes(b64)
    if len(data) > MAX_ZIP_BYTES:
        raise InputError("压缩包太大（上限 50 MB）")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError, EOFError):
        raise InputError("不是有效的 .zip 文件（请在访达里右键知识库文件夹 → 压缩）") from None
    if len(infos) > MAX_ZIP_ENTRIES:
        raise InputError(f"压缩包里文件太多（上限 {MAX_ZIP_ENTRIES} 个）")
    is_obsidian = any(".obsidian" in i.filename.replace("\\", "/").split("/") for i in infos)
    picked: List[Tuple[List[str], zipfile.ZipInfo]] = []
    skipped = rejected = 0
    for info in infos:
        if info.is_dir():
            continue
        parts = _zip_name_ok(info.filename)
        mode = (info.external_attr >> 16) & 0o170000
        if parts is None:
            n = info.filename.replace("\\", "/")
            if ".." in n.split("/") or n.startswith("/") or re.match(r"^[A-Za-z]:", n):
                rejected += 1
            continue
        if not parts[-1].lower().endswith(".md"):
            continue
        if mode == stat.S_IFLNK or info.flag_bits & 0x1:      # 符号链接条目、加密条目：不读
            rejected += 1
            continue
        if info.file_size > MAX_NOTE_BYTES or (info.compress_size and info.file_size / max(1, info.compress_size)
                                               > MAX_ZIP_RATIO and info.file_size > 1024 * 1024):
            skipped += 1
            continue
        picked.append((parts, info))
    # 整个知识库压缩成一个文件夹时，去掉这一层（它就是知识库的名字）
    tops = {p[0] for p, _ in picked}
    vault_name = re.sub(r"\.zip$", "", str(filename or "").rsplit("/", 1)[-1], flags=re.I).strip() or "Obsidian 知识库"
    strip = len(tops) == 1 and all(len(p) > 1 for p, _ in picked)
    if strip:
        vault_name = next(iter(tops))
    notes: Dict[str, str] = {}
    total = 0
    for parts, info in picked:
        if len(notes) >= MAX_VAULT_FILES or total + info.file_size > MAX_VAULT_BYTES:
            skipped += 1
            continue
        try:
            with z.open(info) as fh:
                raw = fh.read(MAX_NOTE_BYTES + 1)            # 不信条目头里写的大小
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, zlib.error, ValueError):
            skipped += 1
            continue
        if len(raw) > MAX_NOTE_BYTES:
            skipped += 1
            continue
        total += len(raw)
        rel = "/".join(parts[1:] if strip else parts)
        notes[rel] = raw.decode("utf-8", errors="replace")
    return {"vault_name": vault_name[:120], "is_obsidian": is_obsidian, "notes": notes, "skipped": skipped,
            "rejected": rejected}


def zip_list(req: Dict[str, Any]) -> Dict[str, Any]:
    from .refimport import _existing_index, _tag_match, _one_line, find_dup, parse_note
    v = read_vault_zip(req.get("zip_base64"), str(req.get("filename") or ""))
    folder = "/".join(p for p in str(req.get("folder") or "").replace("\\", "/").split("/") if p not in ("", "."))
    want_tag = _one_line(req.get("tag"), 80)
    q = _one_line(req.get("q"), 100).lower()
    index = _existing_index()
    notes, tags_count, folders = [], {}, set()
    for rel in sorted(v["notes"]):
        if folder and not (rel + "/").startswith(folder + "/"):
            continue
        stem = re.sub(r"\.md$", "", rel.rsplit("/", 1)[-1], flags=re.I)
        n = parse_note(v["notes"][rel], stem)
        for t in n["tags"]:
            tags_count[t] = tags_count.get(t, 0) + 1
        if "/" in rel:
            folders.add(rel.rsplit("/", 1)[0])
        if want_tag and not _tag_match(n["tags"], want_tag):
            continue
        if q and q not in (rel + " " + n["title"]).lower():
            continue
        notes.append({"path": rel, "title": n["title"], "tags": n["tags"][:12], "links": len(n["links"]),
                      "authors": n["authors"][:120], "year": n["year"], "doi": n["doi"],
                      "size": len(v["notes"][rel].encode("utf-8")), "exported_by_console": bool(n["spc_card_id"]),
                      "dup": n["spc_card_id"] if n["spc_card_id"] else find_dup(n, index)})
    return {"vault": "", "vault_name": v["vault_name"], "is_obsidian": v["is_obsidian"], "notes": notes,
            "skipped": v["skipped"] + v["rejected"], "rejected": v["rejected"], "folders": sorted(folders)[:500],
            "tags": sorted(({"tag": k, "n": c} for k, c in tags_count.items()), key=lambda x: (-x["n"], x["tag"]))[:300],
            "source": "zip"}


def zip_import(req: Dict[str, Any]) -> Dict[str, Any]:
    from .refimport import import_notes
    v = read_vault_zip(req.get("zip_base64"), str(req.get("filename") or ""))
    paths = req.get("paths")
    if not isinstance(paths, list) or not paths:
        raise InputError("请先勾选要导入的笔记")

    def reader(rel: Any) -> Tuple[str, str]:
        if not isinstance(rel, str) or rel not in v["notes"]:
            raise InputError("压缩包里没有这篇笔记")
        return v["notes"][rel], rel
    return import_notes(v["vault_name"], paths, reader, req)
