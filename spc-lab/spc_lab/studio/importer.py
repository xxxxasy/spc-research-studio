"""读取用户导入的 CSV / Excel（.xlsx）文件，只用 Python 标准库与 numpy。

文件内容一律当作数据：不执行公式和宏，不解析外部实体；xlsx 解压前检查每个成员的大小，防止"压缩炸弹"。
"""
from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

import numpy as np

MAX_UPLOAD = 25 * 1024 * 1024
MAX_XML_MEMBER = 200 * 1024 * 1024  # 单个 xml 解压后上限
MAX_RAW_ROWS = 1_000_000
MISSING = {"", "na", "n/a", "nan", "null", "none", "#n/a", "*", "-", "--", "?", ".", "缺失"}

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


def _decode(data: bytes) -> Tuple[str, str]:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


# ------------------------------------------------------------------ CSV
def read_csv(data: bytes) -> Dict[str, Any]:
    text, enc = _decode(data)
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise ImportError_("文件是空的")
    sample = "\n".join(lines[:50])
    counts = {d: sample.count(d) for d in (",", "\t", ";", "|")}
    delim = max(counts, key=counts.get) if max(counts.values()) > 0 else ","
    rows = list(csv.reader(lines, delimiter=delim))
    if len(rows) > MAX_RAW_ROWS:
        raise ImportError_(f"行数超过上限 {MAX_RAW_ROWS}")
    names = {",": "逗号", "\t": "制表符", ";": "分号", "|": "竖线"}
    return {"sheets": [{"name": "CSV", "rows": rows}],
            "note": f"编码 {enc}，分隔符：{names[delim]}；以 # 开头的行视为注释已跳过"}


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
    if b"<!DOCTYPE" in raw[:2048] or b"<!ENTITY" in raw[:4096]:
        raise ImportError_("Excel 文件包含不允许的 XML 声明")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as e:
        raise ImportError_(f"Excel 文件内容损坏：{e}")


def _col_index(ref: str) -> int:
    m = re.match(r"([A-Z]+)", ref)
    n = 0
    for ch in m.group(1):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _text(node: Optional[ET.Element]) -> str:
    if node is None:
        return ""
    return "".join(t.text or "" for t in node.iter(f"{{{NS['m']}}}t"))


def read_xlsx(data: bytes) -> Dict[str, Any]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportError_("无法打开这个 Excel 文件（文件可能损坏或不是 .xlsx）")
    with z:
        if sum(i.file_size for i in z.infolist()) > 4 * MAX_XML_MEMBER:
            raise ImportError_("Excel 文件解压后过大")
        wb = _xml(z, "xl/workbook.xml")
        rels = _xml(z, "xl/_rels/workbook.xml.rels")
        target = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", NS)}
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
                idx = int(r.get("r", len(rows) + 1)) - 1
                if idx >= MAX_RAW_ROWS:
                    raise ImportError_(f"行数超过上限 {MAX_RAW_ROWS}")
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
                        val = shared[int(v.text)] if v is not None and v.text and int(v.text) < len(shared) else ""
                    elif t == "inlineStr":
                        val = _text(c.find("m:is", NS))
                    elif t == "b":
                        val = "TRUE" if v is not None and v.text == "1" else "FALSE"
                    elif t == "e":
                        val = ""  # 公式错误值（#DIV/0! 等）按缺失处理
                    else:
                        val = v.text if v is not None and v.text is not None else ""
                    while len(cells) < j:
                        cells.append("")
                    cells.append(val)
                rows.append(cells)
            sheets.append({"name": sh.get("name") or f"Sheet{len(sheets) + 1}", "rows": rows})
    if not sheets:
        raise ImportError_("Excel 文件里没有工作表")
    return {"sheets": sheets, "note": "读取的是单元格保存的值（公式取上次计算结果）；日期显示为 Excel 序列数"}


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
def _num(s: str) -> Optional[float]:
    s = s.strip().replace("−", "-")
    if s.lower() in MISSING:
        return math.nan
    if s.endswith("%"):
        v = _num(s[:-1])
        return None if v is None else v / 100
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else math.nan


def to_columns(rows: List[List[str]], header: bool = True, skip: int = 0) -> Dict[str, Any]:
    """把原始行转成列：全部可读成数字（缺失记号除外）的列为数值列，其余为文字列。"""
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
    for j, n in enumerate(names):
        raw = [str(r[j]).strip() if j < len(r) else "" for r in body]
        if not any(raw):
            continue  # 整列为空
        nums = [_num(v) for v in raw]
        if all(v is not None for v in nums):
            cols[n], kinds[n] = np.array(nums, dtype=float), "number"
        else:
            cols[n], kinds[n] = raw, "text"
    if not cols:
        raise ImportError_("所有列都是空的")
    return {"columns": cols, "kinds": kinds, "rows": len(body)}
