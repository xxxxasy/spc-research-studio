"""从上传的 PDF 里取出文字（论文复现用），只用标准库。

做法：装了 pypdf 时先用它（可选，不装也行）；否则用这里的标准库解析器：
  1. 扫描全部 “n g obj … endobj” 对象（含压缩对象流 /ObjStm），读出字典与数据流；
  2. 解码数据流：FlateDecode（zlib）、ASCIIHex、ASCII85、LZW、RunLength（含 PNG 预测器）；
  3. 从目录 /Root → /Pages 按页面树顺序找到每一页（找不到时按文件顺序）；
  4. 解释内容流里的文字运算符 Tj / TJ / ' / "，按 Td / TD / Tm / T* 的位置变化断行、补空格；
     字体有 /ToUnicode CMap 时按 CMap 把字形编码转成 Unicode，否则按 WinAnsi 近似（含 /Differences 常见字形名）；
     表单 XObject（Do）里的文字也会读出（最多嵌套 3 层）。

安全：PDF 只当数据解析，不执行其中的任何东西（不运行 JavaScript、不打开链接或嵌入文件、不加载字体程序）；
文件大小、页数、单个数据流解压后的大小都有上限。加密的 PDF、扫描件（只有图片没有文字）会给出中文提示，
建议把论文文字直接复制粘贴进来。
"""
from __future__ import annotations

import base64
import io
import re
import zlib
from typing import Any, Dict, List, Optional, Tuple

MAX_BYTES = 30 * 1024 * 1024        # 上传文件上限
MAX_PAGES = 200                     # 最多读取的页数
MAX_STREAM = 40 * 1024 * 1024       # 单个数据流解压后的上限
MAX_TOTAL_DECODED = 300 * 1024 * 1024
MAX_TEXT_CHARS = 2_000_000          # 取出的文字上限
MAX_OBJECTS = 400_000

PASTE_HINT = "可以在 PDF 阅读器里全选、复制论文文字，粘贴到“粘贴文字”框里继续。"


class PdfTextError(ValueError):
    """PDF 读不出文字（中文说明，直接显示给用户）。"""


# ====================================================================== 基本对象
class Ref:
    __slots__ = ("num", "gen")

    def __init__(self, num: int, gen: int):
        self.num, self.gen = num, gen

    def __repr__(self):
        return f"Ref({self.num},{self.gen})"


class Name(str):
    """PDF 名字对象（/Font 之类），与普通字符串区分。"""


class Stream:
    __slots__ = ("dict", "raw")

    def __init__(self, d: Dict[str, Any], raw: bytes):
        self.dict, self.raw = d, raw


_WS = b" \t\r\n\f\x00"
_DELIM = b"()<>[]{}/%"
_NUM_RE = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)")
_TOKEN_END = re.compile(rb"[ \t\r\n\f\x00()<>\[\]{}/%]")


class _Lexer:
    """PDF 对象语法的词法分析（用于对象字典与内容流）。"""

    def __init__(self, data: bytes, pos: int = 0):
        self.d, self.p, self.n = data, pos, len(data)

    def skip_ws(self) -> None:
        d, n = self.d, self.n
        while self.p < n:
            c = d[self.p]
            if c in _WS:
                self.p += 1
            elif c == 0x25:  # % 注释
                e = d.find(b"\n", self.p)
                e2 = d.find(b"\r", self.p)
                ends = [x for x in (e, e2) if x >= 0]
                self.p = min(ends) + 1 if ends else n
            else:
                break

    def token(self) -> Tuple[str, Any]:
        """返回 (种类, 值)；种类：num str hex name kw [ ] << >> eof。"""
        self.skip_ws()
        d, p = self.d, self.p
        if p >= self.n:
            return "eof", None
        c = d[p]
        if c == 0x28:  # (
            return "str", self._literal()
        if c == 0x3C:  # <
            if d[p + 1:p + 2] == b"<":
                self.p += 2
                return "<<", None
            e = d.find(b">", p)
            if e < 0:
                e = self.n
            hx = re.sub(rb"[^0-9A-Fa-f]", b"", d[p + 1:e])
            if len(hx) % 2:
                hx += b"0"
            self.p = e + 1
            return "hex", bytes.fromhex(hx.decode("ascii"))
        if c == 0x3E:  # >
            if d[p + 1:p + 2] == b">":
                self.p += 2
                return ">>", None
            self.p += 1
            return "kw", ">"
        if c == 0x5B:
            self.p += 1
            return "[", None
        if c == 0x5D:
            self.p += 1
            return "]", None
        if c in (0x7B, 0x7D):
            self.p += 1
            return "kw", chr(c)
        if c == 0x2F:  # /
            m = _TOKEN_END.search(d, p + 1)
            e = m.start() if m else self.n
            raw = d[p + 1:e]
            self.p = e
            raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda mm: bytes([int(mm.group(1), 16)]), raw)
            return "name", Name(raw.decode("latin-1"))
        m = _TOKEN_END.search(d, p)
        e = m.start() if m else self.n
        if e == p:
            self.p += 1
            return "kw", chr(c)
        word = d[p:e]
        self.p = e
        if _NUM_RE.fullmatch(word):
            try:
                return "num", (float(word) if (b"." in word) else int(word))
            except ValueError:
                return "num", 0
        return "kw", word.decode("latin-1")

    def _literal(self) -> bytes:
        d, n = self.d, self.n
        p = self.p + 1
        depth, out = 1, bytearray()
        while p < n:
            c = d[p]
            if c == 0x5C:  # 反斜杠
                p += 1
                if p >= n:
                    break
                c = d[p]
                esc = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12, 0x28: 0x28, 0x29: 0x29, 0x5C: 0x5C}
                if c in esc:
                    out.append(esc[c])
                    p += 1
                elif 0x30 <= c <= 0x37:
                    j = p
                    while j < n and j < p + 3 and 0x30 <= d[j] <= 0x37:
                        j += 1
                    out.append(int(d[p:j], 8) & 0xFF)
                    p = j
                elif c == 0x0D:
                    p += 2 if d[p + 1:p + 2] == b"\n" else 1
                elif c == 0x0A:
                    p += 1
                else:
                    out.append(c)
                    p += 1
                continue
            if c == 0x28:
                depth += 1
            elif c == 0x29:
                depth -= 1
                if depth == 0:
                    p += 1
                    break
            out.append(c)
            p += 1
        self.p = p
        return bytes(out)


def _parse_value(lx: _Lexer, depth: int = 0) -> Any:
    """解析一个 PDF 值（字典、数组、名字、数字、字符串、引用）。"""
    if depth > 60:
        raise ValueError("嵌套太深")
    kind, v = lx.token()
    if kind == "num":
        if isinstance(v, int) and v >= 0:
            save = lx.p
            k2, v2 = lx.token()
            if k2 == "num" and isinstance(v2, int):
                k3, v3 = lx.token()
                if k3 == "kw" and v3 == "R":
                    return Ref(v, v2)
            lx.p = save
        return v
    if kind in ("str", "hex", "name"):
        return v
    if kind == "<<":
        out: Dict[str, Any] = {}
        while True:
            save = lx.p
            k, key = lx.token()
            if k in (">>", "eof"):
                break
            if k != "name":
                lx.p = save
                _parse_value(lx, depth + 1)  # 跳过不合规的项
                continue
            save = lx.p
            k2, _ = lx.token()
            if k2 == ">>":
                out[str(key)] = None
                break
            lx.p = save
            out[str(key)] = _parse_value(lx, depth + 1)
        return out
    if kind == "[":
        arr: List[Any] = []
        while True:
            save = lx.p
            k, _ = lx.token()
            if k in ("]", "eof"):
                break
            lx.p = save
            arr.append(_parse_value(lx, depth + 1))
            if len(arr) > 1_000_000:
                break
        return arr
    if kind == "kw":
        return {"true": True, "false": False, "null": None}.get(v, Name("@" + str(v)))
    return None


# ====================================================================== 数据流解码
def _png_predict(data: bytes, cols: int, colors: int, bpc: int) -> bytes:
    bpp = max(1, colors * bpc // 8)
    row_len = (cols * colors * bpc + 7) // 8
    out, prev = bytearray(), bytearray(row_len)
    i = 0
    while i + row_len < len(data) + 1 and i < len(data):
        ft = data[i]
        row = bytearray(data[i + 1:i + 1 + row_len])
        if len(row) < row_len:
            row.extend(b"\x00" * (row_len - len(row)))
        for j in range(row_len):
            a = row[j - bpp] if j >= bpp else 0
            b = prev[j]
            c = prev[j - bpp] if j >= bpp else 0
            if ft == 1:
                row[j] = (row[j] + a) & 0xFF
            elif ft == 2:
                row[j] = (row[j] + b) & 0xFF
            elif ft == 3:
                row[j] = (row[j] + ((a + b) >> 1)) & 0xFF
            elif ft == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[j] = (row[j] + pr) & 0xFF
        out.extend(row)
        prev = row
        i += 1 + row_len
    return bytes(out)


def _flate(data: bytes) -> bytes:
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        d = zlib.decompressobj(wbits)
        try:
            out = d.decompress(data, MAX_STREAM)
            return out
        except zlib.error:
            continue
    # 数据损坏时尽量保留能解出来的前半部分
    d = zlib.decompressobj()
    out = bytearray()
    for i in range(0, len(data), 1024):
        try:
            out.extend(d.decompress(data[i:i + 1024], MAX_STREAM - len(out)))
        except zlib.error:
            break
        if len(out) >= MAX_STREAM:
            break
    return bytes(out)


def _lzw(data: bytes, early: int = 1) -> bytes:
    out = bytearray()
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    bits, buf, nbits, prev = 9, 0, 0, None
    for byte in data:
        buf = (buf << 8) | byte
        nbits += 8
        while nbits >= bits:
            nbits -= bits
            code = (buf >> nbits) & ((1 << bits) - 1)
            if code == 256:
                table = table[:258]
                bits, prev = 9, None
                continue
            if code == 257:
                return bytes(out)
            if prev is None:
                entry = table[code] if code < len(table) else b""
            elif code < len(table):
                entry = table[code]
                table.append(prev + entry[:1])
            else:
                entry = prev + prev[:1]
                table.append(entry)
            out.extend(entry)
            if len(out) > MAX_STREAM:
                return bytes(out)
            prev = entry
            if len(table) + early >= (1 << bits) and bits < 12:
                bits += 1
    return bytes(out)


def _runlength(data: bytes) -> bytes:
    out, i = bytearray(), 0
    while i < len(data):
        n = data[i]
        if n == 128:
            break
        if n < 128:
            out.extend(data[i + 1:i + 2 + n])
            i += n + 2
        else:
            out.extend(data[i + 1:i + 2] * (257 - n))
            i += 2
    return bytes(out)


def _a85(data: bytes) -> bytes:
    s = re.sub(rb"\s", b"", data)
    if s.startswith(b"<~"):
        s = s[2:]
    e = s.find(b"~>")
    if e >= 0:
        s = s[:e]
    return base64.a85decode(s)


IMAGE_FILTERS = {"DCTDecode", "JPXDecode", "CCITTFaxDecode", "JBIG2Decode", "DCT", "CCF"}


def decode_stream(st: Stream, doc: Optional["Document"] = None) -> Optional[bytes]:
    """按 /Filter 依次解码；图像压缩格式返回 None（不需要）。"""
    d = st.dict
    filt = _resolve(doc, d.get("Filter"))
    parms = _resolve(doc, d.get("DecodeParms") or d.get("DP"))
    filters = filt if isinstance(filt, list) else ([filt] if filt else [])
    plist = parms if isinstance(parms, list) else [parms] * len(filters)
    data = st.raw
    for i, f in enumerate(filters):
        f = str(_resolve(doc, f) or "")
        p = _resolve(doc, plist[i]) if i < len(plist) else None
        p = p if isinstance(p, dict) else {}
        try:
            if f in ("FlateDecode", "Fl"):
                data = _flate(data)
            elif f in ("ASCIIHexDecode", "AHx"):
                hx = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
                data = bytes.fromhex((hx + (b"0" if len(hx) % 2 else b"")).decode("ascii"))
            elif f in ("ASCII85Decode", "A85"):
                data = _a85(data)
            elif f in ("LZWDecode", "LZW"):
                data = _lzw(data, int(p.get("EarlyChange", 1) or 0))
            elif f in ("RunLengthDecode", "RL"):
                data = _runlength(data)
            elif f in IMAGE_FILTERS:
                return None
            elif f == "Crypt":
                return None
            else:
                return None
        except (ValueError, TypeError, zlib.error):
            return None
        pred = p.get("Predictor")
        if isinstance(pred, int) and pred >= 10 and f in ("FlateDecode", "Fl", "LZWDecode", "LZW"):
            try:
                data = _png_predict(data, int(p.get("Columns", 1) or 1), int(p.get("Colors", 1) or 1),
                                    int(p.get("BitsPerComponent", 8) or 8))
            except (ValueError, TypeError):
                return None
        if len(data) > MAX_STREAM:
            data = data[:MAX_STREAM]
    return data


def _resolve(doc: Optional["Document"], v: Any, depth: int = 0) -> Any:
    while isinstance(v, Ref) and doc is not None and depth < 30:
        v = doc.objects.get(v.num)
        depth += 1
    return None if isinstance(v, Ref) else v


# ====================================================================== 文件结构
_OBJ_RE = re.compile(rb"(?<![0-9])(\d{1,10})\s+(\d{1,5})\s+obj\b")


class Document:
    def __init__(self, data: bytes):
        self.data = data
        self.objects: Dict[int, Any] = {}
        self.trailers: List[Dict[str, Any]] = []
        self.decoded_total = 0
        self.warnings: List[str] = []
        self._scan()

    def _scan(self) -> None:
        d = self.data
        skip_until = 0
        count = 0
        objstms: List[Stream] = []
        for m in _OBJ_RE.finditer(d):
            if m.start() < skip_until:
                continue
            count += 1
            if count > MAX_OBJECTS:
                self.warnings.append("对象太多，只读了前一部分")
                break
            num = int(m.group(1))
            lx = _Lexer(d, m.end())
            try:
                val = _parse_value(lx)
            except (ValueError, RecursionError, IndexError):
                continue
            save = lx.p
            k, w = lx.token()
            if k == "kw" and w == "stream" and isinstance(val, dict):
                p = lx.p
                if d[p:p + 2] == b"\r\n":
                    p += 2
                elif d[p:p + 1] in (b"\n", b"\r"):
                    p += 1
                length = val.get("Length")
                end = -1
                if isinstance(length, int) and 0 <= length <= len(d) - p:
                    tail = d[p + length:p + length + 32]
                    if b"endstream" in tail:
                        end = p + length
                if end < 0:
                    e = d.find(b"endstream", p)
                    end = e if e >= 0 else len(d)
                    while end > p and d[end - 1:end] in (b"\n", b"\r"):
                        end -= 1
                st = Stream(val, d[p:end])
                self.objects[num] = st
                skip_until = end
                if val.get("Type") == "ObjStm":
                    objstms.append(st)
                if val.get("Type") == "XRef":
                    self.trailers.append(val)
            else:
                lx.p = save
                self.objects[num] = val
        for st in objstms:
            self._load_objstm(st)
        # 经典 trailer 字典
        for m in re.finditer(rb"trailer\s*<<", d):
            lx = _Lexer(d, m.end() - 2)
            try:
                t = _parse_value(lx)
            except (ValueError, RecursionError, IndexError):
                continue
            if isinstance(t, dict):
                self.trailers.append(t)

    def _load_objstm(self, st: Stream) -> None:
        data = self.decode(st)
        if not data:
            return
        n = _resolve(self, st.dict.get("N"))
        first = _resolve(self, st.dict.get("First"))
        if not isinstance(n, int) or not isinstance(first, int):
            return
        lx = _Lexer(data, 0)
        pairs = []
        for _ in range(min(n, 100000)):
            k1, a = lx.token()
            k2, b = lx.token()
            if k1 != "num" or k2 != "num":
                break
            pairs.append((int(a), int(b)))
        for num, off in pairs:
            if num in self.objects:
                continue      # 文件里直接写出的同号对象（多为增量更新）优先
            try:
                self.objects[num] = _parse_value(_Lexer(data, first + off))
            except (ValueError, RecursionError, IndexError):
                continue

    def get(self, v: Any) -> Any:
        return _resolve(self, v)

    def decode(self, st: Stream) -> Optional[bytes]:
        if self.decoded_total > MAX_TOTAL_DECODED:
            return None
        out = decode_stream(st, self)
        if out:
            self.decoded_total += len(out)
        return out

    def trailer_value(self, key: str) -> Any:
        for t in reversed(self.trailers):
            if key in t:
                return t[key]
        return None

    def pages(self) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
        """[(页面字典, 继承后的资源字典)]，按页面树顺序；页面树坏了时按文件顺序。"""
        out: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        root = self.get(self.trailer_value("Root"))
        if not isinstance(root, dict):
            root = next((o for o in self.objects.values() if isinstance(o, dict) and o.get("Type") == "Catalog"), None)
        seen = set()

        def walk(node_ref: Any, res: Any, depth: int) -> None:
            if len(out) >= MAX_PAGES or depth > 40:
                return
            key = node_ref.num if isinstance(node_ref, Ref) else id(node_ref)
            if key in seen:
                return
            seen.add(key)
            node = self.get(node_ref)
            if not isinstance(node, dict):
                return
            r = node.get("Resources", res)
            kids = self.get(node.get("Kids"))
            if node.get("Type") == "Pages" or (isinstance(kids, list) and node.get("Type") != "Page"):
                for k in kids if isinstance(kids, list) else []:
                    walk(k, r, depth + 1)
            else:
                out.append((node, self.get(r) if r is not None else {}))
        if isinstance(root, dict) and root.get("Pages") is not None:
            walk(root.get("Pages"), None, 0)
        if not out:
            for o in self.objects.values():
                if isinstance(o, dict) and o.get("Type") == "Page":
                    out.append((o, self.get(o.get("Resources")) or {}))
                    if len(out) >= MAX_PAGES:
                        break
        return out


# ====================================================================== 字体与编码
_GLYPHS = {
    "space": " ", "fi": "fi", "fl": "fl", "ff": "ff", "ffi": "ffi", "ffl": "ffl", "quoteright": "’",
    "quoteleft": "‘", "quotedblleft": "“", "quotedblright": "”", "endash": "–", "emdash": "—", "bullet": "•",
    "minus": "−", "hyphen": "-", "periodcentered": "·", "multiply": "×", "divide": "÷", "plusminus": "±",
    "lessequal": "≤", "greaterequal": "≥", "notequal": "≠", "infinity": "∞", "summation": "∑", "radical": "√",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ",
    "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ",
    "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "dotlessi": "ı", "circumflex": "^", "tilde": "~", "dieresis": "¨", "acute": "´", "grave": "`",
    "ellipsis": "…", "dagger": "†", "daggerdbl": "‡", "section": "§", "paragraph": "¶", "degree": "°",
}
_SYMBOL_FONT = {0x61: "α", 0x62: "β", 0x63: "χ", 0x64: "δ", 0x65: "ε", 0x66: "φ", 0x67: "γ", 0x68: "η", 0x69: "ι",
                0x6B: "κ", 0x6C: "λ", 0x6D: "μ", 0x6E: "ν", 0x70: "π", 0x71: "θ", 0x72: "ρ", 0x73: "σ", 0x74: "τ",
                0x75: "υ", 0x77: "ω", 0x78: "ξ", 0x79: "ψ", 0x7A: "ζ", 0x44: "Δ", 0x53: "Σ", 0x57: "Ω", 0x4C: "Λ",
                0x2D: "−", 0xB1: "±", 0xA3: "≤", 0xB3: "≥", 0xB4: "×", 0xA5: "∞"}


def _glyph_char(name: str) -> Optional[str]:
    if name in _GLYPHS:
        return _GLYPHS[name]
    m = re.fullmatch(r"uni([0-9A-Fa-f]{4,6})", name) or re.fullmatch(r"u([0-9A-Fa-f]{4,6})", name)
    if m:
        try:
            return chr(int(m.group(1), 16))
        except ValueError:
            return None
    if len(name) == 1:
        return name
    named = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
             "eight": "8", "nine": "9", "period": ".", "comma": ",", "colon": ":", "semicolon": ";", "equal": "=",
             "plus": "+", "parenleft": "(", "parenright": ")", "bracketleft": "[", "bracketright": "]",
             "slash": "/", "percent": "%", "less": "<", "greater": ">", "asterisk": "*", "underscore": "_",
             "exclam": "!", "question": "?", "quotesingle": "'", "quotedbl": '"', "ampersand": "&", "at": "@",
             "numbersign": "#", "dollar": "$", "bar": "|", "backslash": "\\", "braceleft": "{", "braceright": "}"}
    return named.get(name)


def _utf16(b: bytes) -> str:
    try:
        return b.decode("utf-16-be", errors="ignore")
    except Exception:
        return ""


def parse_cmap(data: bytes) -> Tuple[Dict[int, str], List[int]]:
    """ToUnicode CMap → ({编码: 文字}, 编码字节宽度列表)。"""
    text = data.decode("latin-1", errors="ignore")
    mapping: Dict[int, str] = {}
    widths = sorted({len(re.sub(r"\s", "", a)) // 2 for blk in re.findall(r"begincodespacerange(.*?)endcodespacerange", text, re.S)
                     for a, _ in re.findall(r"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>", blk)} - {0})

    def hx(s: str) -> bytes:
        s = re.sub(r"\s", "", s)
        return bytes.fromhex(s + ("0" if len(s) % 2 else ""))
    for blk in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(r"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]*)>", blk):
            sb = hx(src)
            mapping[int.from_bytes(sb, "big")] = _utf16(hx(dst))
            if not widths:
                widths = [len(sb)]
    for blk in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        for lo, hi, rest in re.findall(r"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f\s]*>)", blk):
            a, b = int.from_bytes(hx(lo), "big"), int.from_bytes(hx(hi), "big")
            if b < a or b - a > 65536:
                continue
            if rest.startswith("["):
                dsts = re.findall(r"<([0-9A-Fa-f\s]*)>", rest)
                for i, dst in enumerate(dsts[:b - a + 1]):
                    mapping[a + i] = _utf16(hx(dst))
            else:
                base = hx(rest[1:-1])
                if not base:
                    continue
                start = int.from_bytes(base, "big")
                nb = len(base)
                for i in range(b - a + 1):
                    v = start + i
                    try:
                        mapping[a + i] = _utf16(v.to_bytes(nb, "big"))
                    except OverflowError:
                        break
            if not widths:
                widths = [len(hx(lo))]
    return mapping, widths or [1]


class Font:
    def __init__(self, doc: Document, fdict: Any):
        fdict = doc.get(fdict) if not isinstance(fdict, dict) else fdict
        fdict = fdict if isinstance(fdict, dict) else {}
        self.type0 = fdict.get("Subtype") == "Type0"
        base = str(doc.get(fdict.get("BaseFont")) or "")
        self.symbol = "Symbol" in base
        self.cmap: Dict[int, str] = {}
        self.widths = [2] if self.type0 else [1]
        self.diff: Dict[int, str] = {}
        tu = doc.get(fdict.get("ToUnicode"))
        if isinstance(tu, Stream):
            data = doc.decode(tu)
            if data:
                try:
                    self.cmap, w = parse_cmap(data)
                    self.widths = w
                except (ValueError, OverflowError):
                    self.cmap = {}
        enc = doc.get(fdict.get("Encoding"))
        if isinstance(enc, dict):
            diffs = doc.get(enc.get("Differences"))
            code = 0
            for item in diffs if isinstance(diffs, list) else []:
                item = doc.get(item)
                if isinstance(item, int):
                    code = item
                elif isinstance(item, str):
                    ch = _glyph_char(str(item))
                    if ch is not None:
                        self.diff[code] = ch
                    code += 1
        self.mac = enc == "MacRomanEncoding"
        if self.type0 and not self.cmap:
            self.unmapped = True
        else:
            self.unmapped = False

    def decode(self, b: bytes) -> str:
        if self.cmap:
            out: List[str] = []
            i, n = 0, len(b)
            ws = sorted(self.widths)
            while i < n:
                for w in ws:
                    if i + w <= n:
                        code = int.from_bytes(b[i:i + w], "big")
                        if code in self.cmap:
                            out.append(self.cmap[code])
                            i += w
                            break
                else:
                    w = ws[0]
                    code = int.from_bytes(b[i:i + w], "big")
                    if not self.type0 and code in self.diff:
                        out.append(self.diff[code])
                    elif not self.type0 and 32 <= code < 127:
                        out.append(chr(code))
                    i += w
            return "".join(out)
        if self.type0:
            return ""   # 没有 ToUnicode 的 CID 字体无法可靠还原文字
        out = []
        for c in b:
            if c in self.diff:
                out.append(self.diff[c])
            elif self.symbol and c in _SYMBOL_FONT:
                out.append(_SYMBOL_FONT[c])
            else:
                try:
                    out.append(bytes([c]).decode("mac_roman" if self.mac else "cp1252"))
                except UnicodeDecodeError:
                    out.append(chr(c) if c >= 32 else "")
        return "".join(out)


# ====================================================================== 内容流 → 文字
def _mul(m1: List[float], m2: List[float]) -> List[float]:
    a, b, c, d, e, f = m1
    A, B, C, D, E, F = m2
    return [a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F]


class _TextState:
    def __init__(self):
        self.parts: List[str] = []
        self.tm = [1.0, 0, 0, 1.0, 0, 0]
        self.tlm = [1.0, 0, 0, 1.0, 0, 0]
        self.size = 10.0
        self.leading = 0.0
        self.font: Optional[Font] = None
        self.last_xy: Optional[Tuple[float, float]] = None
        self.run_chars = 0

    def eff(self) -> float:
        return max(1e-3, abs(self.size * (self.tm[3] or self.tm[0] or 1.0)))

    def moved(self) -> None:
        """文字位置改变：按纵向跳变断行，按横向距离补空格。"""
        x, y = self.tm[4], self.tm[5]
        if self.last_xy is not None:
            lx, ly = self.last_xy
            e = self.eff()
            if abs(y - ly) > 0.55 * e:
                self.newline()
            elif x - lx > (self.run_chars * 0.45 + 0.2) * e:
                self.space()
        self.last_xy = (x, y)
        self.run_chars = 0

    def newline(self) -> None:
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")

    def space(self) -> None:
        if self.parts and not self.parts[-1].endswith((" ", "\n")):
            self.parts.append(" ")

    def show(self, b: bytes) -> None:
        if self.font is None:
            s = b.decode("cp1252", errors="ignore")
        else:
            s = self.font.decode(b)
        s = s.replace("\x00", "")
        if s:
            self.parts.append(s)
            self.run_chars += len(s)
        if self.last_xy is None:
            self.last_xy = (self.tm[4], self.tm[5])


def _run_content(doc: Document, data: bytes, resources: Any, ts: _TextState, fonts_cache: Dict[int, Font],
                 depth: int = 0) -> None:
    res = doc.get(resources)
    res = res if isinstance(res, dict) else {}
    fontdict = doc.get(res.get("Font"))
    fontdict = fontdict if isinstance(fontdict, dict) else {}
    xobjs = doc.get(res.get("XObject"))
    xobjs = xobjs if isinstance(xobjs, dict) else {}
    lx = _Lexer(data)
    stack: List[Any] = []
    n = len(data)
    while lx.p < n:
        kind, v = lx.token()
        if kind == "eof":
            break
        if kind in ("num", "str", "hex", "name"):
            stack.append(v)
            if len(stack) > 5000:
                stack = stack[-100:]
            continue
        if kind == "[":
            arr = []
            while True:
                k2, v2 = lx.token()
                if k2 in ("]", "eof"):
                    break
                if k2 in ("num", "str", "hex", "name"):
                    arr.append(v2)
            stack.append(arr)
            continue
        if kind == "<<":
            lx.p -= 2
            try:
                stack.append(_parse_value(lx))
            except (ValueError, RecursionError, IndexError):
                pass
            continue
        if kind != "kw":
            stack.clear()
            continue
        op = v
        try:
            if op == "BT":
                ts.tm = [1.0, 0, 0, 1.0, 0, 0]
                ts.tlm = list(ts.tm)
                ts.moved()
            elif op == "ET":
                pass
            elif op == "Tf" and len(stack) >= 2:
                fname, size = stack[-2], stack[-1]
                ts.size = float(size) if isinstance(size, (int, float)) else ts.size
                fr = fontdict.get(str(fname))
                key = fr.num if isinstance(fr, Ref) else id(fr)
                if key not in fonts_cache:
                    fonts_cache[key] = Font(doc, fr)
                ts.font = fonts_cache[key]
            elif op == "TL" and stack:
                ts.leading = float(stack[-1])
            elif op in ("Td", "TD") and len(stack) >= 2:
                tx, ty = float(stack[-2]), float(stack[-1])
                if op == "TD":
                    ts.leading = -ty
                ts.tlm = _mul([1, 0, 0, 1, tx, ty], ts.tlm)
                ts.tm = list(ts.tlm)
                ts.moved()
            elif op == "Tm" and len(stack) >= 6:
                ts.tlm = [float(x) for x in stack[-6:]]
                ts.tm = list(ts.tlm)
                ts.moved()
            elif op == "T*":
                ts.tlm = _mul([1, 0, 0, 1, 0, -ts.leading], ts.tlm)
                ts.tm = list(ts.tlm)
                ts.newline()
                ts.last_xy = (ts.tm[4], ts.tm[5])
                ts.run_chars = 0
            elif op == "Tj" and stack:
                if isinstance(stack[-1], bytes):
                    ts.show(stack[-1])
            elif op in ("'", '"') and stack:
                ts.tlm = _mul([1, 0, 0, 1, 0, -ts.leading], ts.tlm)
                ts.tm = list(ts.tlm)
                ts.newline()
                ts.last_xy = (ts.tm[4], ts.tm[5])
                ts.run_chars = 0
                if isinstance(stack[-1], bytes):
                    ts.show(stack[-1])
            elif op == "TJ" and stack and isinstance(stack[-1], list):
                for item in stack[-1]:
                    if isinstance(item, bytes):
                        ts.show(item)
                    elif isinstance(item, (int, float)) and item < -180:
                        ts.space()
            elif op == "Do" and stack and depth < 3:
                xo = doc.get(xobjs.get(str(stack[-1])))
                if isinstance(xo, Stream) and xo.dict.get("Subtype") == "Form":
                    sub = doc.decode(xo)
                    if sub:
                        _run_content(doc, sub, xo.dict.get("Resources", res), ts, fonts_cache, depth + 1)
            elif op == "BI":
                e = re.compile(rb"\sEI(?=[\s]|$)").search(data, lx.p)
                lx.p = e.end() if e else n
        except (ValueError, TypeError, IndexError, ZeroDivisionError):
            pass
        stack.clear()


def _contents(doc: Document, page: Dict[str, Any]) -> bytes:
    c = doc.get(page.get("Contents"))
    items = c if isinstance(c, list) else [page.get("Contents")]
    out = []
    for it in items:
        st = doc.get(it)
        if isinstance(st, Stream):
            data = doc.decode(st)
            if data:
                out.append(data)
    return b"\n".join(out)


def _clean_text(s: str) -> str:
    s = s.replace("\r", "\n").replace("­", "")
    s = re.sub(r"[ \t ]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def extract_stdlib(data: bytes) -> Dict[str, Any]:
    doc = Document(data)
    if doc.trailer_value("Encrypt") is not None:
        raise PdfTextError("这个 PDF 加了密（或设置了权限保护），控制台不能读取其中的文字。" + PASTE_HINT)
    pages = doc.pages()
    if not pages:
        raise PdfTextError("没有在这个 PDF 里找到页面，文件可能损坏或格式特殊。" + PASTE_HINT)
    texts: List[str] = []
    fonts: Dict[int, Font] = {}
    total = 0
    unmapped = False
    for page, res in pages:
        ts = _TextState()
        data_c = _contents(doc, page)
        if data_c:
            _run_content(doc, data_c, page.get("Resources", res) or res, ts, fonts)
        t = _clean_text("".join(ts.parts))
        texts.append(t)
        total += len(t)
        if total > MAX_TEXT_CHARS:
            doc.warnings.append(f"文字太多，只取了前 {len(texts)} 页")
            break
    if any(f.unmapped for f in fonts.values()):
        unmapped = True
    warnings = list(doc.warnings)
    if unmapped:
        warnings.append("部分字体没有 Unicode 对照表，其中的文字可能缺失或成乱码")
    if len(pages) >= MAX_PAGES:
        warnings.append(f"只读取了前 {MAX_PAGES} 页")
    return {"pages": texts, "engine": "stdlib", "warnings": warnings}


def extract_pypdf(data: bytes) -> Optional[Dict[str, Any]]:
    try:
        import pypdf  # 可选依赖；没有安装时用标准库解析器
    except Exception:
        return None
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if getattr(reader, "is_encrypted", False):
            raise PdfTextError("这个 PDF 加了密（或设置了权限保护），控制台不能读取其中的文字。" + PASTE_HINT)
        texts = []
        for i, pg in enumerate(reader.pages):
            if i >= MAX_PAGES:
                break
            texts.append(_clean_text(pg.extract_text() or ""))
        return {"pages": texts, "engine": "pypdf", "warnings": []}
    except PdfTextError:
        raise
    except Exception:
        return None


def extract_pdf_text(data: bytes, engine: str = "auto") -> Dict[str, Any]:
    """返回 {pages: [每页文字], text, n_pages, chars, engine, warnings}；读不出时抛 PdfTextError（中文）。"""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise PdfTextError("文件是空的。" + PASTE_HINT)
    if len(data) > MAX_BYTES:
        raise PdfTextError(f"PDF 太大（{len(data) / 1048576:.1f} MB，上限 {MAX_BYTES // 1048576} MB）。" + PASTE_HINT)
    head = bytes(data[:1024])
    if b"%PDF-" not in head:
        raise PdfTextError("这不是 PDF 文件（文件开头没有 %PDF- 标记）。" + PASTE_HINT)
    data = bytes(data)
    res = None
    if engine in ("auto", "pypdf"):
        res = extract_pypdf(data)
        if res is not None and sum(len(t) for t in res["pages"]) < 50:
            res = None
    if res is None:
        try:
            res = extract_stdlib(data)
        except PdfTextError:
            raise
        except (RecursionError, MemoryError, ValueError, IndexError, KeyError, TypeError, OverflowError) as e:
            raise PdfTextError(f"解析 PDF 时出错（{type(e).__name__}），这个文件的格式控制台读不了。" + PASTE_HINT)
    pages = res["pages"]
    chars = sum(len(t) for t in pages)
    if chars < 50:
        raise PdfTextError("没有从这个 PDF 里读出文字：它可能是扫描件（只有图片），或者用了控制台读不了的字体编码。" + PASTE_HINT)
    text = "\n\n".join(f"[[第 {i + 1} 页]]\n{t}" for i, t in enumerate(pages))
    return {"pages": pages, "text": text, "n_pages": len(pages), "chars": chars, "engine": res["engine"],
            "warnings": res.get("warnings", [])}


def text_from_paste(text: str, max_chars: int = MAX_TEXT_CHARS) -> Dict[str, Any]:
    """粘贴的文字：按换页符或 “[[第 N 页]]” 标记分页（没有就当作一页）。"""
    if not isinstance(text, str) or not text.strip():
        raise PdfTextError("粘贴的文字是空的。")
    if len(text) > max_chars:
        raise PdfTextError(f"文字太长（超过 {max_chars:,} 个字符），请只粘贴正文、方法、模拟和表格部分。")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    parts = re.split(r"\f|\n?\[\[第 \d+ 页\]\]\n?", text)
    pages = [_clean_text(p) for p in parts]
    pages = [p for p in pages if p] or [_clean_text(text)]
    return {"pages": pages, "text": "\n\n".join(f"[[第 {i + 1} 页]]\n{t}" for i, t in enumerate(pages)),
            "n_pages": len(pages), "chars": sum(len(p) for p in pages), "engine": "paste", "warnings": []}
