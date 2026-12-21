"""文献知识库的外部连接：Zotero、Obsidian、BibTeX / RIS / CSL JSON 文献文件（只用 Python 标准库）。

  /api/knowledge/refs      {action: "parse", text, fmt?}                 → 识别出的条目（标出与已有卡片重复的）
                           {action: "import", text, fmt?, picks?, include_dups?, use_ai?, attach_dir?}
                                                                         → 加入入库队列（之后照常“开始处理”）
                           {action: "export", fmt: bibtex|ris|csl, ids?, include_builtin?}
                                                                         → 卡片导出成文献文件（refsync.py）
  /api/knowledge/zotero    {action: "status" | "test" | "config" | "forget" | "groups" | "collections" | "items"
                                    | "keys" | "import", …}   test 只验证密钥、不保存；keys 列出整个文献集的条目键
  /api/knowledge/obsidian  {action: "status" | "list" | "import" | "export", vault, …}     本机知识库文件夹
                           {action: "zip_list" | "zip_import", zip_base64, filename, …}  上传的知识库 .zip（只在内存里读）
                           {action: "export_zip", folder?, ids?, include_builtin?}       卡片 → Obsidian 知识库 .zip

- 文献文件解析：BibTeX（@string 宏、# 连接、{…}/(…) 定界、LaTeX 重音与转义、{机构作者}、“姓, Jr., 名”）、
  RIS（多值标签逐行累加、续行、缺 ER）、CSL JSON（date-parts、富文本标签、姓名前缀后缀、Crossref 的列表字段）。
  文件内容只当数据：从不执行，界面上只当文字显示。

- Zotero 网页接口（https://api.zotero.org，Zotero-API-Version: 3）：你填自己的 API 密钥和文献库编号（个人或群组），
  只读；列文献集、搜索条目、导入题录、标签、笔记，密钥有文件权限时还下载附带的 PDF，交给已有的 PDF 流程。
  密钥和 AI 密钥一样：默认只留在内存里；勾选“记住”才写进这个账号自己的 knowledge/zotero.json
  （设置了密码时加密保存）；任何接口都不会把密钥返回给网页。
- 离线：导入 Zotero 导出的 BibTeX / RIS / CSL JSON 文件，可另给一个附件文件夹（本机版）。
  不读 Zotero 正在使用的 zotero.sqlite（运行时被锁住，而且格式随版本变）。
- Obsidian：只在你指定的知识库文件夹里读写；不跟随符号链接，拒绝 .. 和以点开头的路径；
  导出卡片时绝不覆盖你自己的笔记（同名时另起新名字；只有勾选“更新”时才覆盖本程序之前导出的同一张卡片）。
- 服务器多用户模式和在线演示里不能读写本机文件夹（Obsidian、附件文件夹）；Zotero 网页接口在服务器版可用，在线演示不可用。
- 去重：DOI 相同即重复；否则规范化题目相同且年份相同（或有一方没写年份）才算重复。与已有卡片（含内置卡片）
  和队列里还没处理的条目比对。
"""
from __future__ import annotations

import html
import json
import os
import re
import stat
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import demo, knowledge as K, netsafe, resources, securestore
from .api import InputError

MAX_REF_TEXT = 10 * 1024 * 1024      # 一个文献文件的上限
MAX_RECORDS = 500                    # 一次最多导入多少条
MAX_NOTES_CHARS = 20000              # 笔记写进卡片的上限
MAX_NOTE_BYTES = 512 * 1024          # 单篇 Obsidian 笔记上限
MAX_VAULT_FILES = 5000
MAX_VAULT_BYTES = 60 * 1024 * 1024
MAX_ATTACH_INDEX = 20000
ZOTERO_API = "https://api.zotero.org"
ZOTERO_TIMEOUT = 30
ZOTERO_MAX_JSON = 20 * 1024 * 1024
ZOTERO_PAGE = 25
ZOTERO_MAX_ALL = 2000               # “导入整个文献集”一次最多多少篇
ZOTERO_MAX_IMPORT = 25               # 每次导入请求最多几篇（网页分批调用，显示进度）
_KEY_RE = re.compile(r"^[A-Za-z0-9]{16,64}$")
_ZKEY_RE = re.compile(r"^[A-Z0-9]{8}$")
_LOCK = threading.RLock()

LOCAL_BLOCKED = ("服务器版和在线演示不能读写你电脑上的文件夹（那会是服务器上的文件夹）。"
                 "请在本机版里使用；或者直接上传 PDF / 文献文件。")
_urlopen = netsafe.urlopen    # 证书按 netsafe 的规则验证；测试里替换成假的，不联网


# ====================================================================== 通用：规范化与去重
def norm_doi(v: Any) -> str:
    s = str(v or "").strip().lower()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s)
    m = re.search(r"10\.\d{4,9}/\S+", s)
    return m.group(0).rstrip(".,;)") if m else ""


def norm_title(v: Any) -> str:
    s = unicodedata.normalize("NFKC", str(v or "")).lower()
    return re.sub(r"[\W_]+", "", s)


def _existing_index() -> Dict[str, Dict[str, Any]]:
    """已有卡片（含内置）和队列里还没处理的条目：DOI → 编号；规范化题目 → [(编号, 年份)]。"""
    index: Dict[str, Dict[str, Any]] = {"doi": {}, "title": {}}
    for cid, c in K.all_cards().items():
        _remember({"doi": c.get("doi"), "title": c.get("title"), "year": c.get("year")}, index, cid)
    for it in K._load_queue():
        if it.get("status") not in ("pending", "running"):
            continue
        meta = it.get("meta") or {}
        _remember({"doi": meta.get("doi"), "title": meta.get("title") or it.get("title"), "year": meta.get("year")},
                  index, "（队列中）")
    return index


def find_dup(rec: Dict[str, Any], index: Dict[str, Dict[str, Any]]) -> str:
    """去重：DOI 相同即重复；否则规范化题目相同、且年份相同（或有一方没写年份）才算重复
    （同名的会议版与期刊版、不同年份的勘误不会被误判）。"""
    d = norm_doi(rec.get("doi"))
    if d and d in index["doi"]:
        return index["doi"][d]
    t = norm_title(rec.get("title"))
    if len(t) >= 8:
        y = _year(rec.get("year"))
        for cid, y2 in index["title"].get(t, []):
            if not y or not y2 or y == y2:
                return cid
    return ""


def _remember(rec: Dict[str, Any], index: Dict[str, Dict[str, Any]], label: str) -> None:
    d = norm_doi(rec.get("doi"))
    if d:
        index["doi"].setdefault(d, label)
    t = norm_title(rec.get("title"))
    if len(t) >= 8:
        index["title"].setdefault(t, []).append((label, _year(rec.get("year"))))


def _clean(v: Any, n: int = 2000) -> str:
    s = str(v if v is not None else "")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s.replace("\r\n", "\n").replace("\r", "\n"))
    return s[:n].strip()


def _one_line(v: Any, n: int = 500) -> str:
    return " ".join(_clean(v, n * 2).split())[:n]


def _year(v: Any) -> Any:
    if isinstance(v, int) and not isinstance(v, bool):
        return v if 1000 <= v <= 2999 else ""
    m = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", str(v or ""))
    return int(m.group(0)) if m else ""


def _arxiv(*parts: Any) -> str:
    m = re.search(r"(?:arxiv[:./\s]*(?:abs/)?)(\d{4}\.\d{4,5})", " ".join(str(p or "") for p in parts), re.I)
    return m.group(1) if m else ""


def _tag_list(v: Any) -> List[str]:
    if isinstance(v, (list, tuple)):
        raw = [str(x) for x in v if isinstance(x, (str, int, float)) and not isinstance(x, bool)]
    else:
        raw = re.split(r"[;,，；、\n]+", str(v or ""))
    out: List[str] = []
    for t in raw:
        t = _one_line(t, 60).lstrip("#").strip()
        if t and t not in out:
            out.append(t)
    return out[:30]


def html_to_text(s: str) -> str:
    """Zotero 笔记是 HTML：去标签、保留段落换行（只当文字处理）。"""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", str(s or ""))
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h\d>|</li>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "- ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


# ====================================================================== 文献文件：BibTeX / RIS / CSL JSON
_ACCENT = {'"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303", "=": "\u0304", ".": "\u0307",
           "c": "\u0327", "v": "\u030c", "u": "\u0306", "H": "\u030b", "k": "\u0328", "r": "\u030a", "d": "\u0323",
           "b": "\u0331"}
_GREEK = {n: chr(c) for n, c in (("alpha", 945), ("beta", 946), ("gamma", 947), ("delta", 948), ("epsilon", 949),
                                    ("varepsilon", 949), ("zeta", 950), ("eta", 951), ("theta", 952), ("kappa", 954),
                                    ("lambda", 955), ("mu", 956), ("nu", 957), ("xi", 958), ("pi", 960), ("rho", 961),
                                    ("sigma", 963), ("tau", 964), ("phi", 966), ("varphi", 966), ("chi", 967),
                                    ("psi", 968), ("omega", 969), ("Gamma", 915), ("Delta", 916), ("Theta", 920),
                                    ("Lambda", 923), ("Sigma", 931), ("Phi", 934), ("Psi", 936), ("Omega", 937))}
_GREEK.update({"times": "×", "leq": "≤", "geq": "≥", "le": "≤", "ge": "≥", "pm": "±", "infty": "∞"})
_LETTERS = {"ss": "ß", "o": "ø", "O": "Ø", "aa": "å", "AA": "Å", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ",
            "l": "ł", "L": "Ł", "i": "ı", "j": "ȷ"}


def latex_to_text(s: str) -> str:
    """BibTeX 字段里的 LaTeX → 纯文字：重音（{\\"u}、\\'{e}、\\c{c}、\\v s…）、特殊字母（\\ss、\\o…）、
    转义（\\& \\% \\_ …）、连字号（-- –、--- —）、去掉保护大小写的花括号和其余命令名（保留参数）。只当文字处理。"""
    s = str(s or "")
    s = re.sub(r"\\([ij])\b\s*", r"\1", s)                        # \'{\i} → \'{i}（带重音的 i 用普通 i）
    s = re.sub(r"\\([\"'`^~=.])\s*\{?\s*([A-Za-z])\s*\}?", lambda m: m.group(2) + _ACCENT[m.group(1)], s)
    s = re.sub(r"\\([cvuHkrdb])(?:\s*\{\s*([A-Za-z])\s*\}|\s+([A-Za-z])\b)",
               lambda m: (m.group(2) or m.group(3)) + _ACCENT[m.group(1)], s)
    s = re.sub(r"\\(ss|oe|OE|aa|AA|ae|AE|o|O|l|L)(?![A-Za-z])\s*", lambda m: _LETTERS[m.group(1)], s)
    s = re.sub(r"\\textendash(?![A-Za-z])\s*", "–", s)
    s = re.sub(r"\\textemdash(?![A-Za-z])\s*", "—", s)
    s = s.replace("---", "—").replace("--", "–")
    s = re.sub(r"\\([&%_$#{}~^])", lambda m: {"{": "\x01", "}": "\x02", "~": "\x03", "$": "\x04"}.get(m.group(1), m.group(1)), s)
    s = re.sub(r"\\\\", " ", s)
    s = re.sub(r"\\([A-Za-z]+)(?![A-Za-z])", lambda m: _GREEK.get(m.group(1), "\\" + m.group(1)), s)
    s = re.sub(r"\\[A-Za-z]+\*?\s*", "", s)                        # \emph{x} → {x}；\LaTeX → ""
    s = s.replace("{", "").replace("}", "").replace("~", " ").replace("$", "")
    s = s.replace("\x01", "{").replace("\x02", "}").replace("\x03", "~").replace("\x04", "$")
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", s)).strip()


def _unescape_url(v: Any) -> str:
    """DOI / 网址里的 LaTeX 转义（10.1000/a\\_b → 10.1000/a_b）。"""
    return re.sub(r"\\([_&%#$~])", r"\1", str(v or "")).replace("{", "").replace("}", "").strip()


def _person(name: str) -> str:
    """“Smith, John” → “John Smith”；“Smith, Jr., John” → “John Smith Jr.”；其他写法原样。"""
    name = " ".join(name.split())
    parts = [x.strip() for x in name.split(",")]
    if len(parts) == 2:
        return f"{parts[1]} {parts[0]}".strip()
    if len(parts) == 3:
        return f"{parts[2]} {parts[0]} {parts[1]}".strip()
    return name


def _split_top(s: str, sep_re: str) -> List[str]:
    """按分隔符切开，但不切花括号里面的（{Barnes and Noble} 是一个作者）。"""
    out, depth, cur, i = [], 0, [], 0
    rx = re.compile(sep_re)
    while i < len(s):
        ch = s[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        if depth == 0:
            m = rx.match(s, i)
            if m and m.end() > i:
                out.append("".join(cur))
                cur, i = [], m.end()
                continue
        cur.append(ch)
        i += 1
    out.append("".join(cur))
    return [x for x in (y.strip() for y in out) if x]


def bib_authors(raw: str) -> str:
    names = []
    for a in _split_top(raw or "", r"\s+and\s+"):
        if a.lower() == "others":
            names.append("et al.")
            continue
        whole = a.startswith("{") and a.endswith("}") and _bib_braced(a, 0)[1] == len(a)   # {World Health Organization}
        names.append(latex_to_text(a) if whole else _person(latex_to_text(a)))
    return "; ".join(n for n in names if n)


def _files_from_field(v: str) -> List[str]:
    """BibTeX 的 file 字段：Zotero 写成“描述:路径:类型”，多个用 ; 隔开；Better BibTeX 直接写路径。"""
    out = []
    v = v.replace("\\:", "\x00").replace("\\;", "\x01").replace("\\\\", "\\")
    for part in v.split(";"):
        part = part.strip()
        if not part:
            continue
        segs = part.split(":")
        if len(segs) >= 3 and "/" in segs[-1] and "." not in segs[-1]:
            path = ":".join(segs[1:-1])
        else:
            path = part
        path = path.replace("\x00", ":").replace("\x01", ";").strip()
        if path:
            out.append(path)
    return out


_MONTHS = {m: str(i) for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                            "nov", "dec"), 1)}


def _bib_braced(text: str, j: int, close: str = "}") -> Tuple[str, int]:
    """text[j] 是开括号：返回 (括号里的内容, 收括号之后的位置)；括号要配平（与 BibTeX 相同，转义的括号也计数）。"""
    k, depth = j + 1, 1
    n = len(text)
    while k < n:
        ch = text[k]
        if ch == "{":
            depth += 1
        elif ch == "}" or (close == ")" and ch == ")" and depth == 1):
            depth -= 1
            if depth == 0:
                return text[j + 1:k], k + 1
        k += 1
    return text[j + 1:], n


def _bib_value(body: str, j: int, strings: Dict[str, str]) -> Tuple[str, int]:
    """一个字段值：{…}、"…"（引号里的花括号要配平）、数字、@string 宏，用 # 连接。返回 (值, 结束位置)。"""
    parts: List[str] = []
    n = len(body)
    while True:
        while j < n and body[j].isspace():
            j += 1
        if j >= n:
            break
        ch = body[j]
        if ch == "{":
            v, j = _bib_braced(body, j)
            parts.append(v)
        elif ch == '"':
            k, depth = j + 1, 0
            while k < n and not (body[k] == '"' and depth == 0 and body[k - 1] != "\\"):
                depth += {"{": 1, "}": -1}.get(body[k], 0)
                k += 1
            parts.append(body[j + 1:k])
            j = k + 1
        else:
            m = re.compile(r"[^\s,#}{)\"]+").match(body, j)
            if not m:
                break
            tok = m.group(0)
            j = m.end()
            low = tok.lower()
            parts.append(tok if tok.isdigit() else strings[low] if low in strings else _MONTHS.get(low, tok))
        while j < n and body[j].isspace():
            j += 1
        if j < n and body[j] == "#":
            j += 1
            continue
        break
    return "".join(parts), j


def _bib_fields(body: str, strings: Dict[str, str]) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    pos, n = 0, len(body)
    name_re = re.compile(r"[\s,]*([A-Za-z][\w:.+-]*)\s*=\s*")
    while pos < n:
        f = name_re.match(body, pos)
        if not f:
            # 跳过看不懂的一段，到下一个逗号再试（不让一个坏字段毁掉整条）
            k = body.find(",", pos + 1)
            if k < 0:
                break
            pos = k
            continue
        val, pos = _bib_value(body, f.end(), strings)
        fields.setdefault(f.group(1).lower(), val)
    return fields


def parse_bibtex(text: str) -> List[Dict[str, Any]]:
    """BibTeX / BibLaTeX → 条目列表。按顺序逐条读（条目里的 @ 不会被当成新条目），支持 {…} 和 (…) 两种定界、
    @string 宏与 # 连接、月份宏；@comment / @preamble 跳过。字段里的文字只当数据处理。"""
    out: List[Dict[str, Any]] = []
    strings: Dict[str, str] = {}
    pos, n = 0, len(text)
    head = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")
    while len(out) < MAX_RECORDS * 4:
        m = head.search(text, pos)
        if not m:
            break
        typ, opener = m.group(1).lower(), m.group(2)
        body, pos = _bib_braced(text, m.end() - 1, "}" if opener == "{" else ")")
        if typ in ("comment", "preamble"):
            continue
        if typ == "string":
            for k, v in _bib_fields(body, strings).items():
                strings[k] = v
            continue
        km = re.match(r"\s*([^,\s]*)\s*,", body)
        key = km.group(1) if km else ""
        fields = _bib_fields(body[km.end():] if km else body, strings)
        title = latex_to_text(fields.get("title", ""))
        if not title:
            continue
        notes = latex_to_text(fields.get("note", "") or fields.get("annote", "") or fields.get("annotation", ""))
        eprint = _unescape_url(fields.get("eprint"))
        is_arxiv = "arxiv" in (fields.get("archiveprefix", "") + fields.get("eprinttype", "")).lower()
        doi_raw = _unescape_url(fields.get("doi"))
        url = _unescape_url(fields.get("url"))
        out.append({"title": title, "authors": bib_authors(fields.get("author", "") or fields.get("editor", "")),
                    "year": _year(fields.get("year") or fields.get("date")),
                    "venue": latex_to_text(fields.get("journal") or fields.get("journaltitle") or fields.get("booktitle")
                                           or fields.get("publisher") or fields.get("school") or ""),
                    "doi": norm_doi(doi_raw) or _clean(doi_raw, 200) or norm_doi(url),
                    "abstract": latex_to_text(fields.get("abstract", "")),
                    "tags": _tag_list(latex_to_text(fields.get("keywords", ""))), "notes": notes,
                    "url": _clean(url, 500),
                    "arxiv": (eprint if is_arxiv and re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", eprint) else "")
                    or _arxiv(fields.get("url"), fields.get("doi"), fields.get("journal"), fields.get("howpublished"))
                    or (eprint if re.fullmatch(r"\d{4}\.\d{4,5}", eprint) else ""),
                    "files": _files_from_field(fields.get("file", "")), "key": _one_line(key, 80)})
    return out


_RIS_TAG = re.compile(r"^\ufeff?([A-Z][A-Z0-9])\s{1,2}-(?: (.*)|)$")


def parse_ris(text: str) -> List[Dict[str, Any]]:
    """RIS → 条目列表。多值标签（AU/A1、KW、N1、L1…）逐行累加；没有标签的行接到上一行（长摘要换行）；
    文件末尾缺 ER 也收下最后一条。"""
    out: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, List[str]]] = None
    last = None

    def flush(f: Dict[str, List[str]]) -> None:
        g = lambda *tags: next((v for t in tags for v in f.get(t, []) if v.strip()), "")
        main = g("TI", "T1", "CT")
        title = _one_line(main or g("BT", "ST"), 500)
        if not title:
            return
        kws: List[str] = []
        for v in f.get("KW", []):
            kws += [x for x in re.split(r"[;\n]+", v) if x.strip()]
        files = []
        for v in f.get("L1", []) + f.get("L4", []):
            v = v.strip()
            if v.lower().startswith("file://"):
                v = urllib.parse.unquote(v[7:])
            if v:
                files.append(v)
        doi_raw = g("DO") if norm_doi(g("DO")) else (g("M3") if norm_doi(g("M3")) else g("DO"))
        url = g("UR")
        out.append({"title": title, "authors": "; ".join(_person(a) for a in f.get("AU", []) + f.get("A1", []) if a.strip()),
                    "year": _year(g("PY", "Y1", "DA")),
                    "venue": _one_line(g("JF", "T2", "JO", "JA", "J2", "J1") or (g("BT") if main else "")
                                       or g("PB"), 300),
                    "doi": norm_doi(doi_raw) or norm_doi(url),
                    "abstract": _clean(g("AB", "N2"), 8000), "tags": _tag_list(kws),
                    "notes": _clean("\n\n".join(html_to_text(x) for x in f.get("N1", []) if x.strip()), MAX_NOTES_CHARS),
                    "url": _clean(url, 500), "arxiv": _arxiv(url, doi_raw), "files": files, "key": _one_line(g("ID"), 80)})

    for line in text.splitlines():
        m = _RIS_TAG.match(line.rstrip())
        if not m:
            if cur is not None and last in cur and cur[last] and line.strip():
                cur[last][-1] = (cur[last][-1] + "\n" + line.strip()).strip()
            continue
        tag, val = m.group(1), (m.group(2) or "").strip()
        if tag == "TY":
            if cur is not None:
                flush(cur)
            cur, last = {}, None
            continue
        if cur is None:
            continue
        if tag == "ER":
            flush(cur)
            cur, last = None, None
            if len(out) >= MAX_RECORDS * 4:
                break
            continue
        cur.setdefault(tag, []).append(val)
        last = tag
    if cur is not None:
        flush(cur)
    return out


def _csl_text(v: Any, n: int = 500) -> str:
    """CSL 的文字字段：可能是列表（Crossref 的 title、container-title），可能带 <i> 等富文本标签。"""
    if isinstance(v, list):
        v = next((x for x in v if isinstance(x, str) and x.strip()), "")
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        return ""
    return _one_line(html.unescape(re.sub(r"<[^>]{0,200}>", "", str(v))), n)


def _csl_authors(lst: Any) -> str:
    out = []
    for a in lst if isinstance(lst, list) else []:
        if isinstance(a, dict):
            if a.get("literal"):
                name = _csl_text(a.get("literal"), 200)
            else:
                name = " ".join(_csl_text(a.get(k), 100) for k in ("given", "dropping-particle", "non-dropping-particle",
                                                                   "family", "suffix") if a.get(k))
            if name.strip():
                out.append(" ".join(name.split()))
    return "; ".join(out)


def _csl_year(issued: Any) -> Any:
    if isinstance(issued, dict):
        parts = issued.get("date-parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], (list, tuple)) and parts[0]:
            y = _year(parts[0][0])
            if y:
                return y
        return _year(issued.get("raw") or issued.get("literal") or issued.get("season") or "")
    if isinstance(issued, list) and issued and isinstance(issued[0], dict):   # 少数软件写成列表
        return _year(issued[0].get("year") or "")
    return _year(issued)


def parse_csl(text: str) -> List[Dict[str, Any]]:
    try:
        data = json.loads(text)
    except ValueError:
        raise InputError("CSL JSON 解析失败：请在 Zotero 里用“导出文献 → CSL JSON”") from None
    if isinstance(data, dict):
        data = data.get("items") or (data.get("message") if isinstance(data.get("message"), (list, dict)) else None) \
            or [data]
        if isinstance(data, dict):
            data = data.get("items", [data])
    if not isinstance(data, list):
        raise InputError("CSL JSON 应为条目列表")
    out = []
    for it in data[:MAX_RECORDS * 4]:
        if not isinstance(it, dict):
            continue
        title = _csl_text(it.get("title"), 500)
        if not title:
            continue
        kw = it.get("keyword")
        if kw is None and isinstance(it.get("subject"), list):
            kw = it["subject"]
        url = _csl_text(it.get("URL"), 500)
        out.append({"title": title, "authors": _csl_authors(it.get("author") or it.get("editor")),
                    "year": _csl_year(it.get("issued")) or _csl_year(it.get("original-date")),
                    "venue": _csl_text(it.get("container-title") or it.get("publisher"), 300),
                    "doi": norm_doi(_csl_text(it.get("DOI"), 300)) or norm_doi(url),
                    "abstract": _clean(html_to_text(_csl_text(it.get("abstract"), 20000)), 8000),
                    "tags": _tag_list(kw if isinstance(kw, list) else _csl_text(kw, 2000)),
                    "notes": _clean(it.get("note") if isinstance(it.get("note"), str) else "", MAX_NOTES_CHARS),
                    "url": url, "arxiv": _arxiv(url, it.get("DOI"), it.get("number"), it.get("archive_location")),
                    "files": [], "key": _one_line(it.get("citation-key") or it.get("id"), 80)})
    return out


def detect_format(text: str) -> str:
    s = text.lstrip("\ufeff").lstrip()
    if s[:1] in "[{":
        return "csl"
    if re.match(r"TY\s{1,2}-", s):
        return "ris"
    if re.search(r"@\w+\s*\{", s[:20000]):
        return "bibtex"
    return ""


def parse_refs(text: Any, fmt: Any = "auto") -> Tuple[str, List[Dict[str, Any]]]:
    if not isinstance(text, str) or not text.strip():
        raise InputError("文献文件是空的")
    if len(text) > MAX_REF_TEXT:
        raise InputError("文献文件太大（上限 10 MB）")
    fmt = str(fmt or "auto")
    if fmt not in ("auto", "bibtex", "ris", "csl"):
        raise InputError("格式须为 BibTeX、RIS 或 CSL JSON")
    s = text.lstrip("\ufeff")
    if fmt == "auto":
        fmt = detect_format(s)
        if not fmt:
            raise InputError("认不出文献格式：请用 Zotero 等软件导出 BibTeX（.bib）、RIS（.ris）或 CSL JSON（.json）")
    recs = {"bibtex": parse_bibtex, "ris": parse_ris, "csl": parse_csl}[fmt](s)
    if not recs:
        raise InputError("文件里没有找到带题目的文献条目")
    return fmt, recs


# ====================================================================== 加入入库队列
def _record_text(rec: Dict[str, Any]) -> str:
    return " ".join(str(x) for x in (rec.get("title"), rec.get("abstract"), " ".join(rec.get("tags") or []),
                                     (rec.get("notes") or "")[:4000]) if x)


def make_item(rec: Dict[str, Any], source: str, use_ai: bool, pdf: Optional[bytes] = None,
              extra_front: Optional[Dict[str, Any]] = None, note_label: str = "我的笔记",
              body_text: str = "") -> Tuple[Dict[str, Any], str]:
    """一条题录（可带 PDF 或一段正文）→ 入库队列的条目。返回 (条目, 说明)。"""
    meta = {"title": _one_line(rec.get("title"), 400), "authors": _one_line(rec.get("authors"), 600),
            "year": _year(rec.get("year")), "venue": _one_line(rec.get("venue"), 300),
            "doi": norm_doi(rec.get("doi")) or _one_line(rec.get("doi"), 200), "arxiv": _one_line(rec.get("arxiv"), 40),
            "abstract": _clean(rec.get("abstract"), 8000)}
    note = ""
    item = None
    if pdf is not None:
        try:
            text = K._pdf_text(pdf)
            item = K._make_item(meta["title"][:120] or "paper.pdf", "pdf", text, meta, use_ai, source)
        except InputError as e:
            note = f"PDF 读不出文字（{e}），已只用题录"
    if item is None and body_text.strip():
        item = K._make_item(meta["title"][:120] or "笔记", "text", body_text, meta, use_ai, source)
    if item is None:
        item = K._make_item(meta["title"][:120], "meta", _record_text(rec), meta, use_ai and bool(meta["abstract"]), source)
    front: Dict[str, Any] = {}
    tags = _tag_list(rec.get("tags"))
    if tags:
        front["tags"] = tags
    if rec.get("url"):
        front["url"] = _one_line(rec["url"], 500)
    if rec.get("key"):
        front["cite_key"] = _one_line(rec["key"], 80)
    front.update(extra_front or {})
    sections: Dict[str, str] = {}
    if meta["abstract"]:
        sections["摘要"] = meta["abstract"]
    notes = _clean(rec.get("notes"), MAX_NOTES_CHARS)
    if notes:
        sections[note_label] = notes
    item["extra_front"] = front
    item["extra_sections"] = sections
    if note:
        item["note"] = note
    return item, note


def enqueue(items: List[Dict[str, Any]]) -> None:
    if not items:
        return
    with K._LOCK:
        q = K._load_queue()
        q.extend(items)
        K._save_queue(q)


def _use_ai(req: Dict[str, Any]) -> bool:
    v = req.get("use_ai")
    return K._ai_ready() if v is None else bool(v)


def _local_guard() -> None:
    if demo.enabled() or resources.multiuser():
        raise InputError(LOCAL_BLOCKED)


def _local_ok() -> bool:
    return not (demo.enabled() or resources.multiuser())


# ---------------------------------------------------------------------- 附件文件夹（本机版）
def _attach_root(path: Any) -> Optional[Path]:
    if path in (None, ""):
        return None
    _local_guard()
    if not isinstance(path, str) or len(path) > 1000:
        raise InputError("附件文件夹路径不对")
    root = Path(path.strip()).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise InputError("附件文件夹须为已存在的文件夹的完整路径（例如 Zotero 导出时勾选“导出文件”得到的文件夹）")
    return root.resolve()


def _attach_index(root: Path) -> Dict[str, Path]:
    """附件文件夹里的 PDF：文件名（小写）→ 路径。不跟随符号链接、跳过隐藏文件夹。"""
    idx: Dict[str, Path] = {}
    n = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and not os.path.islink(os.path.join(dirpath, d))]
        for fn in filenames:
            n += 1
            if n > MAX_ATTACH_INDEX:
                return idx
            if fn.lower().endswith(".pdf") and not fn.startswith("."):
                idx.setdefault(fn.lower(), Path(dirpath) / fn)
    return idx


def _safe_file(root: Path, p: Path) -> Optional[Path]:
    try:
        st = os.lstat(p)
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None
    real = p.resolve()
    if root != real and root not in real.parents:
        return None
    if st.st_size > K.MAX_PDF_BYTES:
        return None
    return real


def _find_attachment(root: Path, files: List[str], index: Dict[str, Path]) -> Optional[Path]:
    for f in files:
        if not f.lower().endswith(".pdf") or "\x00" in f:
            continue
        p = Path(f)
        cands = []
        if not p.is_absolute() and ".." not in p.parts:
            cands.append(root / p)
        elif p.is_absolute():
            cands.append(p)
        hit = index.get(p.name.lower())
        if hit:
            cands.append(hit)
        for c in cands:
            ok = _safe_file(root, c)
            if ok:
                return ok
    return None


# ---------------------------------------------------------------------- /api/knowledge/refs
def _brief(rec: Dict[str, Any], dup: str) -> Dict[str, Any]:
    return {"title": rec.get("title"), "authors": _one_line(rec.get("authors"), 200), "year": rec.get("year"),
            "venue": rec.get("venue"), "doi": rec.get("doi"), "tags": (rec.get("tags") or [])[:8],
            "has_abstract": bool(rec.get("abstract")), "has_notes": bool(rec.get("notes")),
            "files": len(rec.get("files") or []), "dup": dup}


def refs_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    action = req.get("action", "parse")
    if action == "export":
        from . import refsync
        return refsync.export_refs(req)
    if action not in ("parse", "import"):
        raise InputError("action 须为 parse、import 或 export")
    fmt, recs = parse_refs(req.get("text"), req.get("fmt") or "auto")
    if len(recs) > MAX_RECORDS:
        raise InputError(f"一次最多导入 {MAX_RECORDS} 条；请把文件拆小一些")
    index = _existing_index()
    seen: Dict[str, Dict[str, Any]] = {"doi": {}, "title": {}}
    dups = []
    for i, r in enumerate(recs):
        d = find_dup(r, index) or ("（同一文件里重复）" if find_dup(r, seen) else "")
        _remember(r, seen, str(i))
        dups.append(d)
    if action == "parse":
        return {"format": fmt, "found": len(recs), "duplicates": sum(1 for d in dups if d),
                "items": [_brief(r, d) for r, d in zip(recs, dups)], "local_files": _local_ok()}
    picks = req.get("picks")
    if picks is not None:
        if not isinstance(picks, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in picks):
            raise InputError("picks 须为条目序号列表")
        chosen = sorted({x for x in picks if 0 <= x < len(recs)})
    else:
        chosen = list(range(len(recs)))
    include_dups = bool(req.get("include_dups"))
    root = _attach_root(req.get("attach_dir"))
    aidx = _attach_index(root) if root else {}
    use_ai = _use_ai(req)
    items, skipped, with_pdf, notes = [], 0, 0, []
    for i in chosen:
        r = recs[i]
        if dups[i] and not include_dups:
            skipped += 1
            continue
        pdf = None
        if root and r.get("files"):
            f = _find_attachment(root, r["files"], aidx)
            if f is not None:
                try:
                    pdf = f.read_bytes()
                    with_pdf += 1
                except OSError:
                    pdf = None
        it, note = make_item(r, "refs", use_ai, pdf,
                             {"imported_from": {"bibtex": "BibTeX", "ris": "RIS", "csl": "CSL JSON"}[fmt]})
        if note:
            notes.append(f"{r['title'][:60]}：{note}")
        items.append(it)
    enqueue(items)
    out = K.queue_list()
    out.update(format=fmt, found=len(recs), added=[K._public_item(i) for i in items], skipped_dups=skipped,
               with_pdf=with_pdf, notes=notes[:20])
    return out


# ====================================================================== Zotero 网页接口
def _zotero_file() -> Path:
    return K.kb_dir() / "zotero.json"


class ZoteroSettings:
    def __init__(self) -> None:
        self.key = ""            # 本次运行输入的密钥（不记住时只在内存里）
        self.library_type = "user"
        self.library_id = ""
        self.user_id = ""
        self.username = ""
        self.can_files = None    # 密钥是否有下载文件的权限（验证后才知道）
        self.remember = False
        self.loaded = False

    def load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        try:
            data = json.loads(securestore.read_text(_zotero_file()))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if isinstance(data.get("api_key"), str) and _KEY_RE.match(data["api_key"]):
            self.key = data["api_key"]
            self.remember = True
        if data.get("library_type") in ("user", "group"):
            self.library_type = data["library_type"]
        for k in ("library_id", "user_id"):
            if isinstance(data.get(k), str) and re.fullmatch(r"\d{1,12}", data[k]):
                setattr(self, k, data[k])
        if isinstance(data.get("username"), str):
            self.username = data["username"][:100]
        if isinstance(data.get("can_files"), bool):
            self.can_files = data["can_files"]

    def save(self) -> None:
        payload = {"library_type": self.library_type, "library_id": self.library_id, "user_id": self.user_id,
                   "username": self.username, "can_files": self.can_files}
        if self.remember and self.key:
            payload["api_key"] = self.key
        securestore.write_json(_zotero_file(), payload, indent=1)

    def forget(self) -> None:
        self.__init__()
        self.loaded = True
        try:
            _zotero_file().unlink()
        except FileNotFoundError:
            pass

    def prefix(self) -> str:
        if not self.library_id:
            raise InputError("请先填写 Zotero 文献库编号")
        return f"/{'users' if self.library_type == 'user' else 'groups'}/{self.library_id}"

    def status(self) -> Dict[str, Any]:
        self.load()
        return {"has_key": bool(self.key), "remember": self.remember and bool(self.key),
                "library_type": self.library_type, "library_id": self.library_id, "user_id": self.user_id,
                "username": self.username, "can_files": self.can_files,
                "configured": bool(self.key and self.library_id), "settings_file": str(_zotero_file()),
                "demo": demo.enabled(), "multiuser": resources.multiuser(), "local_files": _local_ok()}


ZOTERO = resources.PerAccount.of(ZoteroSettings)


def _zotero_guard() -> None:
    if demo.enabled():
        raise InputError("在线演示不能联网连接 Zotero。请上传 Zotero 导出的 BibTeX / RIS / CSL JSON 文件，或在本机版里使用。")


def zotero_request(path: str, params: Optional[Dict[str, Any]] = None, key: str = "", raw: bool = False,
                   max_bytes: int = ZOTERO_MAX_JSON) -> Tuple[Any, Dict[str, str]]:
    """GET https://api.zotero.org…；返回 (JSON 或字节, 响应头)。密钥放在不随跳转转发的请求头里。"""
    _zotero_guard()
    url = ZOTERO_API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Zotero-API-Version": "3", "User-Agent": "spc-research-console"})
    if key:
        req.add_unredirected_header("Zotero-API-Key", key)   # 下载文件会跳到存储服务器：不把密钥带过去
    try:
        with _urlopen(req, timeout=ZOTERO_TIMEOUT) as res:
            body = res.read(max_bytes + 1)
            headers = {k.lower(): v for k, v in (res.headers.items() if hasattr(res.headers, "items") else [])}
    except urllib.error.HTTPError as e:
        wait = ""
        try:
            wait = e.headers.get("Retry-After") or e.headers.get("Backoff") or ""
        except Exception:
            pass
        if e.code == 403:
            raise InputError("Zotero 拒绝访问：密钥不对、已被删除，或这个密钥没有读这个文献库（或下载文件）的权限") from None
        if e.code == 404:
            raise InputError("Zotero 找不到这个文献库或条目：请检查文献库编号（个人库是数字用户 ID，群组库是群组编号）") from None
        if e.code in (429, 503):
            raise InputError(f"Zotero 让我们稍等（请求太频繁或服务繁忙）{f'，请约 {wait} 秒后再试' if wait else '，请稍后再试'}") from None
        raise InputError(f"Zotero 接口返回 HTTP {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise InputError("连不上 api.zotero.org：请检查网络（或代理设置）后再试") from None
    if len(body) > max_bytes:
        raise InputError("Zotero 返回的内容太大" + ("（附件超过 40 MB）" if raw else "，请换一个小一点的文献集"))
    if raw:
        return body, headers
    try:
        return json.loads(body.decode("utf-8")), headers
    except (ValueError, UnicodeDecodeError):
        raise InputError("Zotero 返回的内容看不懂") from None


def _total(headers: Dict[str, str], fallback: int) -> int:
    try:
        return int(headers.get("total-results", fallback))
    except (TypeError, ValueError):
        return fallback


def _need_key() -> ZoteroSettings:
    s = ZOTERO._pa_obj()
    s.load()
    if not s.key:
        raise InputError("请先填写 Zotero API 密钥（在 zotero.org → 设置 → Security → Create new private key 里生成）")
    return s


def zotero_record(it: Dict[str, Any]) -> Dict[str, Any]:
    d = it.get("data") if isinstance(it.get("data"), dict) else it
    authors = []
    for c in d.get("creators") or []:
        if isinstance(c, dict) and c.get("creatorType", "author") in ("author", "editor", "inventor", "presenter",
                                                                       "programmer", "contributor"):
            nm = c.get("name") or " ".join(str(x) for x in (c.get("firstName"), c.get("lastName")) if x)
            if nm:
                authors.append(str(nm))
    extra = str(d.get("extra") or "")
    doi = d.get("DOI") or ""
    if not doi:
        m = re.search(r"(?im)^DOI:\s*(\S+)", extra)
        doi = m.group(1) if m else ""
    return {"title": _one_line(d.get("title"), 500), "authors": "; ".join(authors), "year": _year(d.get("date")),
            "venue": _one_line(d.get("publicationTitle") or d.get("proceedingsTitle") or d.get("conferenceName")
                               or d.get("bookTitle") or d.get("university") or d.get("repository"), 300),
            "doi": norm_doi(doi), "abstract": _clean(d.get("abstractNote"), 8000),
            "tags": _tag_list([t.get("tag") for t in d.get("tags") or [] if isinstance(t, dict) and t.get("tag")]),
            "notes": "", "url": _clean(d.get("url"), 500),
            "arxiv": _arxiv(d.get("url"), extra, d.get("archiveID"), doi), "files": [],
            "key": str(it.get("key") or d.get("key") or ""), "item_type": d.get("itemType", "")}


def _zotero_link(s: ZoteroSettings, key: str) -> str:
    if s.library_type == "group":
        return f"zotero://select/groups/{s.library_id}/items/{key}"
    return f"zotero://select/library/items/{key}"


def _verify_key(key: str, lt: str, lid: str) -> Dict[str, Any]:
    """GET /keys/current：密钥属于谁、能不能读这个文献库、能不能下载文件。不保存任何东西。"""
    info, _ = zotero_request("/keys/current", key=key)
    if not isinstance(info, dict):
        raise InputError("Zotero 返回的内容看不懂")
    uid = str(info.get("userID") or "")
    uid = uid if re.fullmatch(r"\d{1,12}", uid) else ""
    access = info.get("access") if isinstance(info.get("access"), dict) else {}
    if lt == "user":
        lib = access.get("user") if isinstance(access.get("user"), dict) else {}
        lid = uid or lid    # 个人密钥只能读密钥主人自己的文献库
        if not lid:
            raise InputError("Zotero 没有告诉我们用户编号：请手动填写文献库编号")
        if not lib.get("library"):
            raise InputError("这个密钥没有读个人文献库的权限：在 zotero.org 编辑密钥，勾选 Allow library access")
        can_files = bool(lib.get("files"))
    else:
        if not lid:
            raise InputError("请填写群组编号（或先点“列出我的群组”）")
        grp = access.get("groups") if isinstance(access.get("groups"), dict) else {}
        g = grp.get(lid) or grp.get("all") or {}
        if not (isinstance(g, dict) and g.get("library")):
            raise InputError("这个密钥没有读这个群组文献库的权限")
        can_files = True   # 群组文件权限跟随群组设置；下载时再看
    return {"user_id": uid, "username": _one_line(info.get("username"), 100), "can_files": can_files,
            "library_id": lid}


def zotero_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    action = req.get("action", "status")
    s = ZOTERO._pa_obj()
    s.load()
    if action == "status":
        return s.status()
    if action == "forget":
        with _LOCK:
            s.forget()
        return {**s.status(), "message": "已忘记 Zotero 密钥（内存和文件里都删掉了）"}
    if action in ("config", "test"):
        key = str(req.get("api_key") or "").strip()
        if key and not _KEY_RE.match(key):
            raise InputError("Zotero API 密钥格式不对（应为一串字母和数字）")
        lt = req.get("library_type", s.library_type)
        if lt not in ("user", "group"):
            raise InputError("文献库类型须为个人（user）或群组（group）")
        lid = str(req.get("library_id") if req.get("library_id") is not None else s.library_id).strip()
        if lid and not re.fullmatch(r"\d{1,12}", lid):
            raise InputError("文献库编号应为数字（个人库是你的用户 ID，群组库是群组网址里的数字）")
        use_key = key or s.key
        if not use_key:
            raise InputError("请填写 Zotero API 密钥")
        v = _verify_key(use_key, lt, lid)
        files_msg = ("这个密钥可以下载附件 PDF" if v["can_files"] else "这个密钥不能下载附件，只导入题录和笔记")
        if action == "test":   # 只测试：什么都不保存
            pre = f"/{'users' if lt == 'user' else 'groups'}/{v['library_id']}"
            _, hd = zotero_request(pre + "/items/top", {"limit": 1, "format": "keys"}, key=use_key, raw=True,
                                   max_bytes=4096)
            n = _total(hd, -1)
            return {"ok": True, "username": v["username"], "user_id": v["user_id"], "library_type": lt,
                    "library_id": v["library_id"], "can_files": v["can_files"], "items": n if n >= 0 else None,
                    "message": f"连接正常：用户 {v['username'] or v['user_id']}，"
                               f"{'个人' if lt == 'user' else '群组'}文献库 {v['library_id']}"
                               + (f"（{n} 篇顶层条目）" if n >= 0 else "") + f"；{files_msg}。（只是测试，没有保存密钥）"}
        with _LOCK:
            s.key, s.library_type, s.library_id = use_key, lt, v["library_id"]
            s.user_id, s.username, s.can_files = v["user_id"], v["username"], v["can_files"]
            if "remember" in req:
                s.remember = bool(req.get("remember"))
            if s.remember:
                s.save()
            else:
                try:   # 不记住：文件里不留密钥（其他设置也一并删掉）
                    _zotero_file().unlink()
                except FileNotFoundError:
                    pass
        msg = f"已连上 Zotero（用户 {s.username or s.user_id}）；{files_msg}"
        return {**s.status(), "message": msg + ("；密钥已加密保存在这个账号里" if s.remember and securestore.home_encrypted()
                                                else "；密钥已保存在这台电脑上（只有你能读）" if s.remember
                                                else "；密钥只留在本次运行的内存里")}
    s = _need_key()
    if action == "groups":
        if not s.user_id:
            raise InputError("请先点“连接”验证密钥")
        rows, _ = zotero_request(f"/users/{s.user_id}/groups", {"limit": 100}, key=s.key)
        groups = [{"id": str(r.get("id")), "name": _one_line((r.get("data") or {}).get("name") or r.get("id"), 200)}
                  for r in rows if isinstance(r, dict) and r.get("id") is not None] if isinstance(rows, list) else []
        return {"groups": groups}
    if action == "collections":
        cols, start = [], 0
        while start < 2000:
            rows, hd = zotero_request(s.prefix() + "/collections", {"limit": 100, "start": start}, key=s.key)
            if not isinstance(rows, list) or not rows:
                break
            for r in rows:
                d = r.get("data") if isinstance(r, dict) else None
                if isinstance(d, dict) and r.get("key"):
                    cols.append({"key": r["key"], "name": _one_line(d.get("name"), 200) or r["key"],
                                 "parent": d.get("parentCollection") or "",
                                 "items": (r.get("meta") or {}).get("numItems")})
            start += len(rows)
            if start >= _total(hd, start) or len(rows) < 100:
                break
        names = {c["key"]: c for c in cols}

        def path(c: Dict[str, Any], depth: int = 0) -> str:
            p = names.get(c["parent"]) if c["parent"] else None
            return (path(p, depth + 1) + " / " if p and depth < 10 else "") + c["name"]
        for c in cols:
            c["path"] = path(c)
        cols.sort(key=lambda c: c["path"].lower())
        return {"collections": cols}
    if action == "items":
        col = str(req.get("collection") or "")
        if col and not _ZKEY_RE.match(col):
            raise InputError("文献集键格式不对")
        try:
            start = max(0, int(req.get("start") or 0))
        except (TypeError, ValueError):
            start = 0
        params: Dict[str, Any] = {"limit": ZOTERO_PAGE, "start": start, "sort": "dateModified", "direction": "desc",
                                  "itemType": "-attachment"}
        q = _one_line(req.get("q"), 200)
        if q:
            params.update(q=q, qmode="titleCreatorYear")
        route = s.prefix() + (f"/collections/{col}/items/top" if col else "/items/top")
        rows, hd = zotero_request(route, params, key=s.key)
        index = _existing_index()
        items = []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            rec = zotero_record(r)
            if rec["item_type"] in ("note", "attachment", "annotation") or not rec["title"] or not rec["key"]:
                continue
            items.append({"key": rec["key"], "title": rec["title"], "authors": _one_line(rec["authors"], 200),
                          "year": rec["year"], "venue": rec["venue"], "doi": rec["doi"], "type": rec["item_type"],
                          "children": (r.get("meta") or {}).get("numChildren", 0), "dup": find_dup(rec, index)})
        return {"items": items, "start": start, "total": _total(hd, start + len(items)),
                "next": start + len(rows) if isinstance(rows, list) and len(rows) == ZOTERO_PAGE else None}
    if action == "keys":   # 整个文献集 / 整个文献库：先拿到全部条目键，网页再分批导入
        col = str(req.get("collection") or "")
        if col and not _ZKEY_RE.match(col):
            raise InputError("文献集键格式不对")
        route = s.prefix() + (f"/collections/{col}/items/top" if col else "/items/top")
        body, _ = zotero_request(route, {"format": "keys", "itemType": "-attachment"}, key=s.key, raw=True,
                                 max_bytes=2 * 1024 * 1024)
        keys = [k for k in body.decode("utf-8", "replace").split() if _ZKEY_RE.match(k)]
        seen = list(dict.fromkeys(keys))
        return {"keys": seen[:ZOTERO_MAX_ALL], "total": len(seen), "truncated": len(seen) > ZOTERO_MAX_ALL}
    if action == "import":
        keys = req.get("keys")
        if not isinstance(keys, list) or not keys:
            raise InputError("请先勾选要导入的条目")
        if len(keys) > ZOTERO_MAX_IMPORT:
            raise InputError(f"每次最多导入 {ZOTERO_MAX_IMPORT} 条（网页会自动分批）")
        if not all(isinstance(k, str) and _ZKEY_RE.match(k) for k in keys):
            raise InputError("条目键格式不对")
        with_pdf = req.get("with_pdf", True) is not False
        with_notes = req.get("with_notes", True) is not False
        include_dups = bool(req.get("include_dups"))
        use_ai = _use_ai(req)
        rows, _ = zotero_request(s.prefix() + "/items", {"itemKey": ",".join(keys), "limit": 50}, key=s.key)
        index = _existing_index()
        items, skipped, pdfs, notes = [], 0, 0, []
        file_denied = False
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            rec = zotero_record(r)
            if not rec["title"] or rec["item_type"] in ("note", "attachment", "annotation"):
                continue
            dup = find_dup(rec, index)
            if dup and not include_dups:
                skipped += 1
                continue
            pdf = None
            if with_pdf or with_notes:
                kids, _ = zotero_request(f"{s.prefix()}/items/{rec['key']}/children", {"limit": 100}, key=s.key)
                texts = []
                for k in kids if isinstance(kids, list) else []:
                    d = (k or {}).get("data") or {}
                    if d.get("itemType") == "note" and with_notes and d.get("note"):
                        texts.append(html_to_text(d["note"]))
                    elif (with_pdf and pdf is None and not file_denied and d.get("itemType") == "attachment"
                          and d.get("contentType") == "application/pdf"
                          and d.get("linkMode") in ("imported_file", "imported_url") and k.get("key")):
                        try:
                            pdf, _ = zotero_request(f"{s.prefix()}/items/{k['key']}/file", key=s.key, raw=True,
                                                    max_bytes=K.MAX_PDF_BYTES)
                            pdfs += 1
                        except InputError as e:
                            pdf = None
                            if "拒绝访问" in str(e):
                                file_denied = True
                            notes.append(f"{rec['title'][:60]}：附件没下载下来（{e}）")
                if texts:
                    rec["notes"] = "\n\n---\n\n".join(texts)
            it, note = make_item(rec, "zotero", use_ai, pdf,
                                 {"imported_from": "Zotero", "zotero_key": rec["key"],
                                  "zotero_library": f"{s.library_type}:{s.library_id}",
                                  "zotero_url": _zotero_link(s, rec["key"])},
                                 note_label="我的笔记（来自 Zotero）")
            if note:
                notes.append(f"{rec['title'][:60]}：{note}")
            items.append(it)
            _remember(rec, index, "（队列中）")
        enqueue(items)
        out = K.queue_list()
        out.update(added=[K._public_item(i) for i in items], skipped_dups=skipped, with_pdf=pdfs, notes=notes[:20],
                   file_denied=file_denied)
        return out
    raise InputError("action 须为 status、test、config、forget、groups、collections、items、keys 或 import")


# ====================================================================== Obsidian
def vault_root(vault: Any) -> Path:
    _local_guard()
    if not isinstance(vault, str) or not vault.strip() or len(vault) > 1000 or "\x00" in vault:
        raise InputError("请填写 Obsidian 知识库文件夹的完整路径（例如 /Users/你/Documents/我的知识库）")
    root = Path(vault.strip()).expanduser()
    if not root.is_absolute():
        raise InputError("请填写完整路径（以 / 开头；Windows 上以盘符开头）")
    if not root.is_dir():
        raise InputError("找不到这个文件夹：请确认路径（在 Obsidian 里：设置 → 关于 → 知识库位置，或在访达里右键文件夹按住 Option 选“拷贝为路径名称”）")
    return root.resolve()


def _rel_parts(rel: Any) -> List[str]:
    if not isinstance(rel, str) or "\x00" in rel or len(rel) > 1000:
        raise InputError("路径不对")
    rel = rel.replace("\\", "/").strip()
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or rel.startswith("~"):
        raise InputError("请填写知识库里的相对路径")
    rel = rel.strip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    for p in parts:
        if p == ".." or p.startswith("."):
            raise InputError("路径不能包含 .. 或以点开头的文件夹（如 .obsidian）")
    return parts


def inside(root: Path, rel: Any, must_exist: bool = True) -> Path:
    """知识库里的相对路径 → 真实路径：任何一级是符号链接都拒绝，结果必须仍在知识库里。"""
    p = root
    for part in _rel_parts(rel):
        p = p / part
        if os.path.lexists(p):
            if os.path.islink(p):
                raise InputError("路径里有符号链接（可能指向知识库外面），为安全起见不处理")
        elif must_exist:
            raise InputError("知识库里没有这个文件或文件夹")
    real = p.resolve() if os.path.lexists(p) else p
    if real != root and root not in real.parents:
        raise InputError("路径不能指向知识库外面")
    return p


_TAG_RE = re.compile(r"(?<![\w&/#])#([^\s#!\"$%&'()*+,.:;<=>?@\[\]^`{|}~，。；：、！？（）【】]{1,80})")
_LINK_RE = re.compile(r"(?<!!)\[\[([^\]\|#\n]{1,200})(?:#[^\]\|\n]*)?(?:\|[^\]\n]*)?\]\]")


def parse_note(text: str, stem: str) -> Dict[str, Any]:
    """一篇 Obsidian 笔记：YAML 头信息、#标签（不含代码块里的）、[[双链]]、题目。"""
    front, body = K.parse_front_matter(text)
    no_code = re.sub(r"(?s)```.*?```|`[^`\n]*`", " ", body)
    inline = [t.rstrip("/") for t in _TAG_RE.findall(no_code) if not re.fullmatch(r"\d+", t)]
    tags = _tag_list(front.get("tags") or front.get("tag") or "") + [t for t in inline]
    tags = _tag_list(tags)
    links = []
    for m in _LINK_RE.finditer(no_code):
        x = m.group(1).strip()
        if x and x not in links:
            links.append(x)
    h1 = re.search(r"(?m)^#\s+(.+)$", no_code)
    authors = front.get("authors") or front.get("author") or ""
    if isinstance(authors, list):
        authors = "; ".join(str(a) for a in authors)
    title = str(front.get("title") or (h1.group(1).strip() if h1 else "") or stem).strip()
    return {"front": front, "body": body, "title": _one_line(title, 400), "authors": _one_line(authors, 600),
            "year": _year(front.get("year") or front.get("date")),
            "venue": _one_line(front.get("venue") or front.get("journal") or front.get("publication"), 300),
            "doi": norm_doi(front.get("doi")) or norm_doi(body[:5000]),
            "abstract": _clean(front.get("abstract"), 8000), "tags": tags, "links": links[:100],
            "url": _one_line(front.get("url"), 500), "spc_card_id": str(front.get("spc_card_id") or "")}


def _walk_notes(root: Path, start: Path):
    """知识库里的 .md 文件（跳过隐藏文件夹、符号链接）；产出 (相对路径, 路径, 大小)。"""
    for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
        d = Path(dirpath)
        dirnames[:] = sorted(x for x in dirnames if not x.startswith(".") and not os.path.islink(d / x))
        for fn in sorted(filenames):
            if not fn.lower().endswith(".md") or fn.startswith("."):
                continue
            f = d / fn
            try:
                st = os.lstat(f)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                continue
            yield f.relative_to(root).as_posix(), f, st.st_size


def obsidian_url(root: Path, rel: str) -> str:
    q = urllib.parse.urlencode({"vault": root.name, "file": rel[:-3] if rel.lower().endswith(".md") else rel},
                               quote_via=urllib.parse.quote)
    return "obsidian://open?" + q


def _tag_match(tags: List[str], want: str) -> bool:
    w = want.lower().lstrip("#")
    return any(t.lower() == w or t.lower().startswith(w + "/") for t in tags)


def obsidian_list(req: Dict[str, Any]) -> Dict[str, Any]:
    root = vault_root(req.get("vault"))
    folder = str(req.get("folder") or "")
    start = inside(root, folder) if folder.strip() else root
    if not start.is_dir():
        raise InputError("知识库里没有这个文件夹")
    want_tag = _one_line(req.get("tag"), 80)
    q = _one_line(req.get("q"), 100).lower()
    index = _existing_index()
    notes, tags_count, folders = [], {}, set()
    total, skipped = 0, 0
    for rel, f, size in _walk_notes(root, start):
        if len(notes) >= MAX_VAULT_FILES:
            skipped += 1
            continue
        if size > MAX_NOTE_BYTES or total + size > MAX_VAULT_BYTES:
            skipped += 1
            continue
        try:
            text = f.read_text("utf-8", errors="replace")
        except OSError:
            skipped += 1
            continue
        total += size
        n = parse_note(text, f.stem)
        for t in n["tags"]:
            tags_count[t] = tags_count.get(t, 0) + 1
        if "/" in rel:
            folders.add(rel.rsplit("/", 1)[0])
        if want_tag and not _tag_match(n["tags"], want_tag):
            continue
        if q and q not in (rel + " " + n["title"]).lower():
            continue
        notes.append({"path": rel, "title": n["title"], "tags": n["tags"][:12], "links": len(n["links"]),
                      "authors": n["authors"][:120], "year": n["year"], "doi": n["doi"], "size": size,
                      "exported_by_console": bool(n["spc_card_id"]),
                      "dup": n["spc_card_id"] if n["spc_card_id"] else find_dup(n, index)})
    return {"vault": str(root), "vault_name": root.name, "is_obsidian": (root / ".obsidian").is_dir(),
            "notes": notes, "skipped": skipped, "folders": sorted(folders)[:500],
            "tags": sorted(({"tag": k, "n": v} for k, v in tags_count.items()), key=lambda x: (-x["n"], x["tag"]))[:300]}


def import_notes(vault_name: str, paths: List[Any], reader, req: Dict[str, Any],
                 url_root: Optional[Path] = None) -> Dict[str, Any]:
    """把选中的笔记加入入库队列。reader(相对路径) → (文字, 规范化的相对路径)，出错抛 InputError / OSError。
    本机文件夹和上传的 .zip 共用这一段。"""
    if not isinstance(paths, list) or not paths:
        raise InputError("请先勾选要导入的笔记")
    if len(paths) > MAX_RECORDS:
        raise InputError(f"一次最多导入 {MAX_RECORDS} 篇笔记")
    include_dups = bool(req.get("include_dups"))
    use_ai = _use_ai(req)
    index = _existing_index()
    items, skipped, errors = [], 0, []
    for rel in paths:
        try:
            if not isinstance(rel, str) or not rel.lower().endswith(".md"):
                raise InputError("只能导入 .md 笔记")
            text, relp = reader(rel)
        except (InputError, OSError) as e:
            errors.append(f"{str(rel)[:80]}：{e}")
            continue
        stem = re.sub(r"\.md$", "", relp.rsplit("/", 1)[-1], flags=re.I)
        n = parse_note(text, stem)
        if n["spc_card_id"] and not include_dups:
            skipped += 1   # 这是本程序之前导出的卡片，不再导回来
            continue
        dup = find_dup(n, index)
        if dup and not include_dups:
            skipped += 1
            continue
        rec = {k: n[k] for k in ("title", "authors", "year", "venue", "doi", "abstract", "tags", "url")}
        rec["arxiv"] = _arxiv(n["url"], n["front"].get("arxiv"))
        body = n["body"].strip()
        rec["notes"] = body
        front = {"imported_from": "Obsidian", "obsidian_vault": _one_line(vault_name, 120), "obsidian_file": relp,
                 "links": n["links"][:50]}
        front["obsidian_url"] = obsidian_url(Path(vault_name) if url_root is None else url_root, relp)
        it, _ = make_item(rec, "obsidian", use_ai, None, front,
                          note_label="我的笔记（来自 Obsidian）", body_text=body if len(body) >= 200 else "")
        items.append(it)
        _remember(n, index, "（队列中）")
    enqueue(items)
    out = K.queue_list()
    out.update(added=[K._public_item(i) for i in items], skipped_dups=skipped, errors=errors[:20])
    return out


def obsidian_import(req: Dict[str, Any]) -> Dict[str, Any]:
    root = vault_root(req.get("vault"))

    def reader(rel: str) -> Tuple[str, str]:
        p = inside(root, rel)
        if not p.is_file():
            raise InputError("只能导入 .md 笔记")
        if p.stat().st_size > MAX_NOTE_BYTES:
            raise InputError("笔记超过 512 KB")
        return p.read_text("utf-8", errors="replace"), "/".join(_rel_parts(rel))
    return import_notes(root.name, req.get("paths"), reader, req, url_root=root)


def _safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+', " ", str(s or ""))
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s or "未命名")[:90]


def _yaml(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_yaml(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def card_note(c: Dict[str, Any]) -> str:
    """一张知识卡片 → Obsidian 笔记（头信息：title、authors、year、doi、tags；正文：各小节）。"""
    authors = [a.strip() for a in re.split(r";|\band\b", str(c.get("authors") or "")) if a.strip()]
    if len(authors) == 1 and authors[0].count(",") >= 2:
        authors = [a.strip() for a in authors[0].split(",") if a.strip()]
    front_old = c.get("front") or {}
    tags = ["spc-知识卡片"] + [re.sub(r"\s+", "-", t) for t in _tag_list(front_old.get("tags"))]
    tags += [re.sub(r"\s+", "-", x) for x in (c.get("chart_labels") or [])][:6]
    tags = [t for i, t in enumerate(tags) if t and t not in tags[:i] and not t.isdigit()]
    front = {"title": c.get("title") or c.get("id"), "authors": authors, "year": c.get("year") or "",
             "doi": c.get("doi") or "", "venue": c.get("venue") or "", "tags": tags, "spc_card_id": c.get("id"),
             "exported": time.strftime("%Y-%m-%d %H:%M")}
    if c.get("arxiv"):
        front["arxiv"] = c["arxiv"]
    for k in ("zotero_url", "obsidian_url"):
        if front_old.get(k):
            front[k] = front_old[k]
    lines = ["---"] + [f"{k}: {_yaml(v)}" for k, v in front.items() if v not in ("", None, [])] + ["---", ""]
    lines += [f"# {c.get('title') or c.get('id')}", "",
              f"> 由 SPC 科研控制台的文献知识库导出（卡片编号 {c.get('id')}）。在控制台里修改后可再次导出更新这篇笔记。", ""]
    for h, t in (c.get("sections") or {}).items():
        lines += [f"## {h}", "", (t or "").strip(), ""]
    return "\n".join(lines).rstrip() + "\n"


def _write_new(path: Path, text: str) -> bool:
    """新建文件：已存在（或是符号链接）时不写，返回 False。"""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "wb") as fh:
        fh.write(text.encode("utf-8"))
    return True


def _replace(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    if not _write_new(tmp, text):
        raise OSError("临时文件已存在")
    os.replace(tmp, path)


def obsidian_export(req: Dict[str, Any]) -> Dict[str, Any]:
    root = vault_root(req.get("vault"))
    sub = str(req.get("subfolder") if req.get("subfolder") is not None else "SPC 知识卡片")
    if not sub.strip():
        raise InputError("请填写导出到知识库里的哪个子文件夹（例如 SPC 知识卡片）")
    target = inside(root, sub, must_exist=False)
    update_own = bool(req.get("update"))
    cards = K.all_cards()
    ids = req.get("ids")
    if ids is None:
        chosen = [c for c in cards.values() if not c["builtin"]]
    else:
        if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
            raise InputError("ids 须为卡片编号列表")
        chosen = [cards[i] for i in ids if i in cards]
    if not chosen:
        raise InputError("没有可导出的卡片（默认只导出你自己的卡片；内置卡片请勾选后导出）")
    if len(chosen) > 2000:
        raise InputError("一次最多导出 2000 张卡片")
    # 逐级建文件夹，每一级都不能是符号链接
    p = root
    for part in _rel_parts(sub):
        p = p / part
        if os.path.islink(p):
            raise InputError("导出文件夹的路径里有符号链接，为安全起见不写")
        if not p.exists():
            p.mkdir()
        elif not p.is_dir():
            raise InputError("导出路径里有同名文件（不是文件夹）")
    real = target.resolve()
    if root not in real.parents:
        raise InputError("导出文件夹必须在知识库里面（不能是知识库根目录本身以外的地方）")
    results = []
    with _LOCK:
        for c in sorted(chosen, key=lambda x: x["id"]):
            c = dict(c)
            c["chart_labels"] = [K.CHARTS[k][0] for k in c["features"]["charts"] if k in K.CHARTS]
            text = card_note(c)
            base = _safe_name(c.get("title") or c["id"])
            status, name = "", ""
            for i in range(1, 200):
                name = f"{base}.md" if i == 1 else f"{base} ({i}).md"
                f = real / name
                if os.path.islink(f):
                    continue
                if not os.path.lexists(f):
                    if _write_new(f, text):
                        status = "written" if i == 1 else "renamed"
                        break
                    continue
                try:
                    old = f.read_text("utf-8", errors="replace") if f.stat().st_size <= MAX_NOTE_BYTES else ""
                except OSError:
                    continue
                of, _ = K.parse_front_matter(old)
                if str(of.get("spc_card_id") or "") == c["id"]:
                    if update_own:
                        _replace(f, text)
                        status = "updated"
                    else:
                        status = "exists"
                    break
                # 别人的笔记（你自己写的）：绝不覆盖，换个名字
            if not status:
                status = "failed"
            rel = (real / name).relative_to(root).as_posix()
            results.append({"id": c["id"], "title": c["title"], "file": rel, "status": status,
                            "url": obsidian_url(root, rel)})
    counts = {k: sum(1 for r in results if r["status"] == k) for k in ("written", "renamed", "updated", "exists", "failed")}
    return {"vault": str(root), "folder": real.relative_to(root).as_posix(), "results": results, "counts": counts}


def obsidian_api(req: Dict[str, Any]) -> Dict[str, Any]:
    req = req if isinstance(req, dict) else {}
    action = req.get("action", "list")
    if action == "status":
        return {"local_files": _local_ok(), "message": "" if _local_ok() else LOCAL_BLOCKED}
    if action == "list":
        return obsidian_list(req)
    if action == "import":
        return obsidian_import(req)
    if action == "export":
        return obsidian_export(req)
    from . import refsync
    if action == "zip_list":       # 上传的知识库 .zip：只在内存里读
        return refsync.zip_list(req)
    if action == "zip_import":
        return refsync.zip_import(req)
    if action == "export_zip":     # 卡片 → Obsidian 知识库 .zip（下载）
        return refsync.vault_zip(req)
    raise InputError("action 须为 status、list、import、export、zip_list、zip_import 或 export_zip")


ROUTES: Dict[str, Any] = {
    "/api/knowledge/refs": refs_api,
    "/api/knowledge/zotero": zotero_api,
    "/api/knowledge/obsidian": obsidian_api,
}
BIG_BODY = {"/api/knowledge/refs": 11 * 1024 * 1024, "/api/knowledge/obsidian": 70 * 1024 * 1024}   # .zip 上限 50 MB（base64 后约 67 MB）
