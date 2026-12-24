"""读取用户导入的 CSV / Excel（.xlsx）文件，只用 Python 标准库与 numpy。

文件内容一律当作数据：不执行公式和宏，不解析外部实体；xlsx 解压前检查每个成员的大小，防止"压缩炸弹"。

CSV：用 csv 模块整段解析（引号里的换行也能读对）；自动判断分隔符（看各行字段数是否一致、能否读成数字）；
编码依次试 utf-8-sig、utf-8、gb18030，gb18030 读出很多生僻字时再比较 cp1252（西欧）和 shift_jis（日文），选最像的；
文件开头以 # 开头的注释行跳过（在提示里写明跳过了几行），数据中间以 # 开头的行照常当数据；
数字支持千分位（1,234）和分号/制表符分隔时的小数逗号（1,5）；N.A.、NA、n/a、- 等记为缺失；
某列因为少数单元格读不成数字而变成文字列时，提示列名和读不懂的值。
读取结果里的 warnings 是给用户看的提示（同时附在 note 末尾）。
"""
from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

try:   # 有 defusedxml 时用它解析 xlsx 里的 XML（没有也照样能用：下面自己检查 DOCTYPE/ENTITY）
    from defusedxml import ElementTree as _DEFUSED
except ImportError:
    _DEFUSED = None

import numpy as np

MAX_UPLOAD = 25 * 1024 * 1024
MAX_XML_MEMBER = 50 * 1024 * 1024   # 单个 xml 解压后上限
MAX_XML_TOTAL = 200 * 1024 * 1024   # 所有成员解压后合计上限
MAX_RAW_ROWS = 1_000_000
MISSING = {"", "na", "n/a", "n.a.", "n.a", "#n/a", "nan", "null", "none", "#null!", "#value!", "#num!", "#div/0!",
           "*", "-", "--", "—", "?", ".", "缺失", "无"}

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}


class ImportError_(ValueError):
    """文件无法读取（返回给网页显示）。"""


# ------------------------------------------------------------------ 文件类型
def detect_kind(data: bytes, filename: str = "") -> str:
    name = filename.lower()
    if data[:4] == b"PK\x03\x04":
        return "xlsx"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or name.endswith(".xls"):
        raise ImportError_("这是旧版 Excel（.xls）文件，请在 Excel 里另存为 .xlsx 或 .csv 再导入")
    return "csv"


def _plausible(text: str, enc: str) -> float:
    """解码结果“像不像正常文字”（0–1）：只看非 ASCII 字符。"""
    chars = [c for c in text if ord(c) > 127]
    if not chars:
        return 1.0
    good = 0.0
    for c in chars:
        o = ord(c)
        if enc == "gb18030":
            try:
                c.encode("gb2312")   # 常用汉字和符号都在 GB2312 里；乱码多落在扩展区的生僻字
                good += 1
            except UnicodeEncodeError:
                pass
        elif enc == "shift_jis":
            if 0x3040 <= o <= 0x30FF or 0x3000 <= o <= 0x303F or 0xFF01 <= o <= 0xFF60:
                good += 1            # 假名、日文标点、全角字符
            elif 0x4E00 <= o <= 0x9FFF:
                good += 0.5          # 汉字（西欧文字误读成 shift_jis 时也常出现汉字，只算一半）
        else:   # cp1252：西欧字母和常见符号
            if 0xC0 <= o <= 0x24F or c in "°±µ²³×÷€–—‘’“”…·•¼½¾§©®™":
                good += 1
    return good / len(chars)


# 带 BOM 的 Unicode 文件（Excel 的“Unicode 文本”是 UTF-16 LE 带 BOM）：先认 UTF-32，再认 UTF-16（UTF-32 LE 的 BOM 以 UTF-16 LE 的 BOM 开头）
_BOMS = ((b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"),
         (b"\xef\xbb\xbf", "utf-8-sig"))
UNICODE_BOM_ENCODINGS = ("utf-8", "utf-8-sig", "utf-16", "utf-32")


def _utf16_guess(data: bytes) -> Optional[str]:
    """没有 BOM 的 UTF-16：英文、数字为主的表格里，每两个字节就有一个 0。偶数位 / 奇数位的 0 明显偏多时按 UTF-16 试。"""
    head = data[:4000]
    if len(head) < 4:
        return None
    even, odd = head[0::2], head[1::2]
    z_even, z_odd = even.count(0) / len(even), odd.count(0) / max(1, len(odd))
    if z_odd > 0.3 and z_even < 0.05:
        return "utf-16-le"
    if z_even > 0.3 and z_odd < 0.05:
        return "utf-16-be"
    return None


def _decode(data: bytes) -> Tuple[str, str]:
    for bom, enc in _BOMS:
        if data.startswith(bom):
            try:
                return data.decode(enc), enc   # utf-16 / utf-32 / utf-8-sig 会自己去掉 BOM
            except UnicodeDecodeError:
                break
    guess = _utf16_guess(data)   # 先于 UTF-8：只有 ASCII 的 UTF-16 文件按 UTF-8 也“解得开”（夹着 NUL）
    if guess:
        try:
            return data.decode(guess), guess
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    cands: List[Tuple[float, int, str, str]] = []
    for rank, enc in enumerate(("gb18030", "shift_jis", "cp1252")):
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        score = _plausible(text, enc)
        if enc == "gb18030" and score >= 0.7:
            return text, enc   # 中文文件：最常见的情况，直接用
        cands.append((score, -rank, text, enc))
    if cands:
        score, _, text, enc = max(cands)
        return text, enc
    return data.decode("latin-1"), "latin-1"


_NAMES = {",": "逗号", "\t": "制表符", ";": "分号", "|": "竖线"}


def _sniff(lines: List[str]) -> str:
    """选分隔符：各行字段数一致、字段多能读成数字的那个；都差不多时按 逗号 → 制表符 → 分号 → 竖线。"""
    best: Optional[Tuple[float, float, int, int]] = None
    choice = ","
    for rank, d in enumerate((",", "\t", ";", "|")):
        if not any(d in ln for ln in lines):
            continue
        try:
            rows = list(csv.reader(lines, delimiter=d))
        except csv.Error:
            continue
        counts = [len(r) for r in rows if any(c.strip() for c in r)]
        if not counts:
            continue
        mode = max(set(counts), key=counts.count)
        if mode < 2:
            continue
        consistency = counts.count(mode) / len(counts)
        cells = [c.strip() for r in rows[1:] for c in r if c.strip()]
        numeric = (sum(_num(c, decimal_comma=d in (";", "\t")) is not None for c in cells) / len(cells)) if cells else 0.0
        key = (round(consistency, 3), round(numeric, 3), mode, -rank)
        if best is None or key > best:
            best, choice = key, d
    return choice


_DC_RE = re.compile(r"[+-]?(\d+|\d{1,3}(\.\d{3})+),\d+%?")      # 小数逗号：1,5  1.234,5
_TH_RE = re.compile(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?%?")          # 千分位：1,234  1,234.5
_DOT_RE = re.compile(r"[+-]?\d*\.\d+%?")                          # 普通小数点：2.5


def _decimal_commas(rows: List[List[str]], delim: str) -> List[str]:
    """分号或制表符分隔的文件里，把用小数逗号写的数字列改成小数点（原地修改），返回改过的列（列名或第几列）。

    一列里出现 1,5 这样的数，且没有普通的小数点写法（2.5）、也没有 1,234.5 这样的千分位写法时才改；
    制表符分隔、而且所有带逗号的数都正好是 1,234 这种三位一组时，按千分位处理（不改）。"""
    if delim not in (";", "\t") or not rows:
        return []
    width = max(len(r) for r in rows)
    done: List[str] = []
    for j in range(width):
        cells = [r[j].strip() for r in rows if j < len(r) and r[j].strip()]
        dc = [c for c in cells if _DC_RE.fullmatch(c)]
        if not dc:
            continue
        if any(_DOT_RE.fullmatch(c) for c in cells) or any("," in c and "." in c and _TH_RE.fullmatch(c) for c in cells):
            continue
        if delim == "\t" and all(_TH_RE.fullmatch(c) for c in dc):
            continue
        for r in rows:
            if j < len(r) and _DC_RE.fullmatch(r[j].strip()):
                r[j] = r[j].strip().replace(".", "").replace(",", ".")
        head = rows[0][j].strip() if j < len(rows[0]) else ""
        done.append(f"「{head}」" if head and not _DC_RE.fullmatch(head) else f"第 {j + 1} 列")
    return done


def _looks_binary(text: str) -> bool:
    """不可见的控制字符（NUL 等，制表符和换行除外）超过 1%：多半不是文本表格（图片、压缩包、程序文件……）。"""
    sample = text[:20000]
    if not sample:
        return False
    bad = sum(1 for c in sample if (ord(c) < 32 and c not in "\t\n\r") or 0x7F <= ord(c) < 0xA0)
    return bad > 0.01 * len(sample)


def read_csv(data: bytes) -> Dict[str, Any]:
    text, enc = _decode(data)
    if not text.strip():
        raise ImportError_("文件是空的")
    if _looks_binary(text):
        raise ImportError_("这不像文本表格文件（里面有大量不可见字符）。请确认选的是 CSV / TXT 文件；"
                           "Excel 表格请直接选 .xlsx 文件，或在 Excel 里另存为“CSV UTF-8”再导入")
    # 开头的注释行（# 开头）和空行跳过；之后的内容整段交给 csv 模块（引号里的换行也能读对）
    raw_lines = text.splitlines(keepends=True)
    start, comments = 0, 0
    while start < len(raw_lines) and (not raw_lines[start].strip() or raw_lines[start].lstrip().startswith("#")):
        comments += raw_lines[start].lstrip().startswith("#")
        start += 1
    body = "".join(raw_lines[start:])
    if not body.strip():
        raise ImportError_("文件是空的")
    sample = [ln for ln in body.splitlines()[:50] if ln.strip()]
    delim = _sniff(sample)
    try:
        rows = []
        for r in csv.reader(io.StringIO(body, newline=""), delimiter=delim):
            if not any(c.strip() for c in r):
                continue   # 空行
            rows.append(r)
            if len(rows) > MAX_RAW_ROWS + 1:       # 上限说的是数据行：第一行可能是列名，不算（g1-11）
                raise ImportError_(f"数据行数超过上限 {MAX_RAW_ROWS:,} 行（不算列名那一行）。请分成几份导入，或先删掉用不到的行")
    except csv.Error as e:
        why = "有一个格子的内容太长" if "field larger" in str(e) else "引号没有配对或有特殊字符"
        raise ImportError_(f"CSV 格式有问题（{why}），读不下去。请在 Excel 里打开后另存为“CSV UTF-8”再导入")
    if not rows:
        raise ImportError_("文件是空的")
    warnings: List[str] = []
    converted = _decimal_commas(rows, delim)
    if converted:
        warnings.append("按小数逗号读取的列（例如 1,5 = 1.5）：" + "、".join(converted))
    if comments:
        warnings.append(f"文件开头有 {comments} 行以 # 开头的注释，已跳过")
    later = sum(1 for r in rows if r and r[0].lstrip().startswith("#"))
    if later:
        warnings.append(f"数据中间有 {later} 行以 # 开头，按数据保留（如果是注释，请在“跳过行数”里跳过或删掉后重新导入）")
    if enc not in UNICODE_BOM_ENCODINGS:
        warnings.append(f"文件不是 UTF-8 编码，按 {enc} 读取；如果文字是乱码，请在 Excel 里另存为“CSV UTF-8”再导入")
    note = f"编码 {enc}，分隔符：{_NAMES[delim]}"
    if warnings:
        note += "。" + "；".join(warnings)
    return {"sheets": [{"name": "CSV", "rows": rows, "delimiter": delim}], "note": note, "warnings": warnings,
            "encoding": enc}


# ------------------------------------------------------------------ XLSX
def _read_member(z: zipfile.ZipFile, name: str) -> bytes:
    try:
        info = z.getinfo(name)
    except KeyError:
        raise ImportError_(f"xlsx 文件缺少 {name}")
    if info.file_size > MAX_XML_MEMBER:
        raise ImportError_("Excel 文件解压后过大")
    return z.read(name)


def _xml(z: zipfile.ZipFile, name: str) -> ET.Element:
    raw = _read_member(z, name)
    # 整个成员都查（UTF-16 编码的 XML 去掉 0 字节后再查一遍）：不允许 DOCTYPE / ENTITY（实体膨胀、外部实体）
    flat = raw.replace(b"\x00", b"") if b"\x00" in raw else raw
    if b"<!DOCTYPE" in flat or b"<!ENTITY" in flat:
        raise ImportError_("Excel 文件包含不允许的 XML 声明")
    try:
        if _DEFUSED is not None:
            return _DEFUSED.fromstring(raw, forbid_dtd=True)
        return ET.fromstring(raw)
    except ET.ParseError as e:
        raise ImportError_(f"Excel 文件内容损坏：{e}")
    except ValueError as e:   # defusedxml 的拒绝（DTDForbidden 等）
        raise ImportError_(f"Excel 文件包含不允许的 XML 内容：{type(e).__name__}")


def _col_index(ref: str) -> int:
    m = re.match(r"\s*([A-Za-z]{1,4})(\d*)\s*$", ref or "")
    if m is None:
        raise ImportError_(f"Excel 文件里的单元格位置“{str(ref)[:20]}”格式不对")
    n = 0
    for ch in m.group(1).upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def _int_attr(v: Any, what: str) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        raise ImportError_(f"Excel 文件里的{what}“{str(v)[:20]}”格式不对")


def _text(node: Optional[ET.Element]) -> str:
    if node is None:
        return ""
    return "".join(t.text or "" for t in node.iter(f"{{{NS['m']}}}t"))


# Excel 内置的日期 / 时间数字格式编号（ECMA-376 第 18.8.30 节；27–36、50–58 是中日韩地区的日期格式）
_DATE_FMT_IDS = set(range(14, 23)) | set(range(27, 37)) | {45, 46, 47} | set(range(50, 59))
_TIME_ONLY_IDS = {18, 19, 20, 21, 45, 46, 47}


def _is_date_code(code: str) -> bool:
    """自定义数字格式是不是日期 / 时间：去掉引号里的文字、[颜色] 之类的方括号和转义字符后看有没有 y m d h s。"""
    c = re.sub(r'"[^"]*"|\\.|_.|\*.', "", str(code or ""))
    c = re.sub(r"\[(?!h\]|hh\]|m\]|mm\]|s\]|ss\])[^\]]*\]", "", c, flags=re.I).lower()
    if "general" in c or not c.strip():
        return False
    return bool(re.search(r"[ydhs]|m", c)) and not re.fullmatch(r"[0#?.,%e+\-\s@;]*", c)


def _date_styles(z: zipfile.ZipFile) -> Dict[int, str]:
    """样式编号 → "date" / "time"：用日期或时间格式的单元格样式。"""
    if "xl/styles.xml" not in z.namelist():
        return {}
    st = _xml(z, "xl/styles.xml")
    custom = {}
    for nf in st.findall("m:numFmts/m:numFmt", NS):
        try:
            custom[int(nf.get("numFmtId"))] = nf.get("formatCode") or ""
        except (TypeError, ValueError):
            continue
    out: Dict[int, str] = {}
    xfs = st.find("m:cellXfs", NS)
    for i, xf in enumerate(xfs.findall("m:xf", NS) if xfs is not None else []):
        try:
            fid = int(xf.get("numFmtId") or 0)
        except ValueError:
            continue
        if fid in custom:
            code = custom[fid]
            if _is_date_code(code):
                low = re.sub(r'"[^"]*"', "", code).lower()
                out[i] = "date" if re.search(r"[yd]", low) else "time"
        elif fid in _DATE_FMT_IDS:
            out[i] = "time" if fid in _TIME_ONLY_IDS else "date"
    return out


def _serial_text(v: str, kind: str, date1904: bool) -> str:
    """Excel 的日期序列数 → 2026-01-03 / 2026-01-03 08:30:00 / 08:30:00。读不成数字就原样返回。"""
    import datetime as _dt
    try:
        x = float(v)
    except (TypeError, ValueError):
        return v
    if not math.isfinite(x) or x < 0 or x > 2958465:      # 9999-12-31 之后不是日期
        return v
    secs = int(round(x * 86400))
    days, rest = divmod(secs, 86400)
    if kind == "time":                     # 只有时间（或 [h]:mm 这样的时长）：写成 时:分:秒，超过一天的小时数照加
        h, r_ = divmod(secs, 3600)
        return f"{h:02d}:{r_ // 60:02d}:{r_ % 60:02d}"
    base = _dt.datetime(1904, 1, 1) if date1904 else _dt.datetime(1899, 12, 30)
    t = base + _dt.timedelta(days=days, seconds=rest)
    return t.strftime("%Y-%m-%d") if rest == 0 else t.strftime("%Y-%m-%d %H:%M:%S")


def read_xlsx(data: bytes) -> Dict[str, Any]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportError_("无法打开这个 Excel 文件（文件可能损坏或不是 .xlsx）")
    with z:
        if sum(i.file_size for i in z.infolist()) > MAX_XML_TOTAL:
            raise ImportError_("Excel 文件解压后过大")
        wb = _xml(z, "xl/workbook.xml")
        rels = _xml(z, "xl/_rels/workbook.xml.rels")
        target = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", NS)}
        pr = wb.find("m:workbookPr", NS)
        date1904 = pr is not None and str(pr.get("date1904", "")).lower() in ("1", "true")
        date_styles = _date_styles(z)
        n_dates = 0
        shared: List[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = [_text(si) for si in _xml(z, "xl/sharedStrings.xml").findall("m:si", NS)]
        sheets = []
        for sh in wb.findall("m:sheets/m:sheet", NS):
            rid = sh.get(f"{{{NS['r']}}}id")
            path = target.get(rid, "")
            path = path.lstrip("/")
            path = path if path.startswith("xl/") else "xl/" + path
            if not re.fullmatch(r"xl/worksheets/[A-Za-z0-9_]+\.xml", path):
                continue  # 图表页等
            ws = _xml(z, path)
            rows: List[List[str]] = []
            for r in ws.iter(f"{{{NS['m']}}}row"):
                idx = _int_attr(r.get("r", len(rows) + 1), "行号") - 1
                if idx < 0:
                    raise ImportError_("Excel 文件里的行号格式不对")
                if idx >= MAX_RAW_ROWS + 1:          # 第一行可能是列名，不算进上限（g1-11）
                    raise ImportError_(f"数据行数超过上限 {MAX_RAW_ROWS:,} 行（不算列名那一行）。请分成几份导入，或先删掉用不到的行")
                while len(rows) < idx:
                    rows.append([])
                cells: List[str] = []
                for c in r.findall("m:c", NS):
                    j = _col_index(c.get("r")) if c.get("r") else len(cells)
                    if j > 5000:
                        raise ImportError_("列数过多")
                    t = c.get("t")
                    v = c.find("m:v", NS)
                    if t == "s":
                        k = _int_attr(v.text, "共享字符串编号") if v is not None and v.text else -1
                        val = shared[k] if 0 <= k < len(shared) else ""
                    elif t == "inlineStr":
                        val = _text(c.find("m:is", NS))
                    elif t == "b":
                        val = "TRUE" if v is not None and v.text == "1" else "FALSE"
                    elif t == "e":
                        val = ""  # 公式错误值（#DIV/0! 等）按缺失处理
                    else:
                        val = v.text if v is not None and v.text is not None else ""
                        # 日期 / 时间格式的数字单元格：Excel 存的是序列数（46025 = 2026-01-03），按日期读（g1-13）
                        sk = c.get("s")
                        if val and t in (None, "n") and sk and sk.isdigit() and int(sk) in date_styles:
                            new_val = _serial_text(val, date_styles[int(sk)], date1904)
                            n_dates += new_val != val
                            val = new_val
                    while len(cells) < j:
                        cells.append("")
                    cells.append(val)
                rows.append(cells)
            sheets.append({"name": sh.get("name") or f"Sheet{len(sheets) + 1}", "rows": rows})
    if not sheets:
        raise ImportError_("Excel 文件里没有工作表")
    note = "读取的是单元格保存的值（公式取上次计算结果）"
    note += (f"；{n_dates} 个日期 / 时间格式的单元格按日期读入（例如 2026-01-03）" if n_dates
             else "；日期格式的单元格会按日期读入（例如 2026-01-03）")
    return {"sheets": sheets, "note": note, "warnings": []}


def read_file(data: bytes, filename: str = "") -> Dict[str, Any]:
    if not data:
        raise ImportError_("文件是空的")
    if len(data) > MAX_UPLOAD:
        raise ImportError_(f"文件超过 {MAX_UPLOAD // 1024 // 1024} MB")
    kind = detect_kind(data, filename)
    out = read_xlsx(data) if kind == "xlsx" else read_csv(data)
    out["kind"] = kind
    return out


# ------------------------------------------------------------------ 转成数据集的列
def _num(s: str, decimal_comma: bool = False) -> Optional[float]:
    s = s.strip().replace("−", "-")
    if s.lower() in MISSING:
        return math.nan
    if s.endswith("%"):
        v = _num(s[:-1], decimal_comma)
        return None if v is None else v / 100
    if "," in s:
        if decimal_comma and _DC_RE.fullmatch(s):
            s = s.replace(".", "").replace(",", ".")
        elif _TH_RE.fullmatch(s):
            s = s.replace(",", "")   # 千分位
        else:
            return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else math.nan


def _ragged_note(body: List[List[str]], expect: int, first_row: int) -> Optional[str]:
    """CSV 各行字段数和列数不一致时的说明（g1-12）：哪几行少了、哪几行多了，怎么处理的。first_row：body[0] 在表格里是第几行。"""
    short = [first_row + i for i, r in enumerate(body) if len(r) < expect]
    long_ = [first_row + i for i, r in enumerate(body) if len(r) > expect]
    if not short and not long_:
        return None
    ex = lambda xs: "、".join(f"第 {k} 行" for k in xs[:5]) + ("等" if len(xs) > 5 else "")
    parts = []
    if short:
        parts.append(f"{len(short)} 行的字段比列数（{expect}）少（{ex(short)}），缺的格子按空值处理")
    if long_:
        parts.append(f"{len(long_)} 行的字段比列数多（{ex(long_)}），多出的值放进了没有列名的新列（C{expect + 1} 起）")
    return ("各行字段数不一致：" + "；".join(parts)
            + "。常见原因是某个值里本身带逗号却没加引号，或少写了一个分隔符；请核对这几行，改好后重新导入")


def to_columns(rows: List[List[str]], header: bool = True, skip: int = 0, check_ragged: bool = False) -> Dict[str, Any]:
    """把原始行转成列：全部可读成数字（缺失记号除外）的列为数值列，其余为文字列。
    check_ragged：CSV 用；各行字段数不一致时在 warnings 里说明（Excel 行末的空格子本来就省略，不检查）。"""
    rows = rows[skip:]
    while rows and not any(str(c).strip() for c in rows[-1]):
        rows.pop()
    if not rows:
        raise ImportError_("选中的范围里没有数据")
    width = max(len(r) for r in rows)
    if header:
        head = [str(c).strip() for c in rows[0]] + [""] * (width - len(rows[0]))
        body = rows[1:]
    else:
        head, body = [""] * width, rows
    if not body:
        raise ImportError_("除了列名没有数据行")
    names, seen = [], set()
    for j, h in enumerate(head):
        n = h or f"C{j + 1}"
        while n in seen:
            n += "_"
        seen.add(n)
        names.append(n)
    cols: Dict[str, Any] = {}
    kinds: Dict[str, str] = {}
    warnings: List[str] = []
    if check_ragged:
        expect = len(rows[0]) if header else (max(set(len(r) for r in body), key=[len(r) for r in body].count))
        note = _ragged_note(body, expect, skip + (2 if header else 1))
        if note:
            warnings.append(note)
    for j, n in enumerate(names):
        raw = [str(r[j]).strip() if j < len(r) else "" for r in body]
        if not any(raw):
            continue  # 整列为空
        nums = [_num(v) for v in raw]
        if all(v is not None for v in nums):
            cols[n], kinds[n] = np.array(nums, dtype=float), "number"
        else:
            cols[n], kinds[n] = raw, "text"
            bad = [v for v, x in zip(raw, nums) if x is None]
            good = sum(1 for x in nums if x is not None and not math.isnan(x))
            if good >= 2 * len(bad) and len(bad) <= max(5, len(raw) // 5):   # 大部分是数字，只有少数读不懂
                shown = "、".join(f"“{v[:20]}”" for v in list(dict.fromkeys(bad))[:3])
                warnings.append(f"列「{n}」有 {len(bad)} 个单元格读不成数字（例如 {shown}），整列按文字处理；"
                                "改正或删掉这些单元格后重新导入，就能当数值列用")
    if not cols:
        raise ImportError_("所有列都是空的")
    return {"columns": cols, "kinds": kinds, "rows": len(body), "warnings": warnings}
