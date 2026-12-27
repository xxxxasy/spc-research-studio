"""报告导出与项目保存（只用标准库和 numpy）。

- ``report_docx``：把网页上"加入报告"的结果（智能解读、表格、图片）写成 Word（.docx）文件。
  图片由浏览器先画成 PNG（按所选分辨率），这里只检查格式、读出尺寸并放进文档；文字全部按 XML 转义。
- ``figure_pdf``：把浏览器画好的一张 JPEG 图包成单页 PDF（页面大小按分辨率换算，便于直接插进论文）。
- ``project_export`` / ``project_import``：项目文件里保存全部数据集（模拟和导入的数据都在内），
  网页另外保存各页设置（含随机种子）和报告内容，打开项目即可复现。

返回的文件以 base64 放在 JSON 里，由网页存成下载文件；不写本机任何文件。
"""
from __future__ import annotations

import base64
import binascii
import datetime as _dt
import io
import math
import re
import struct
import zipfile
from collections import OrderedDict
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape

import numpy as np

from .api import InputError, bad_request
from .store import STORE, DataError

MAX_ITEMS = 100
MAX_FIGURES = 80
MAX_IMAGE = 12 * 1024 * 1024        # 单张图片解码后的字节上限
MAX_TABLE_ROWS = 500
MAX_TABLE_COLS = 30
MAX_TEXT = 20000
PROJECT_FORMAT = "spc-lab-project"
PROJECT_VERSION = 1

_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _txt(v: Any, limit: int = MAX_TEXT) -> str:
    s = "" if v is None else str(v)
    return _BAD_XML.sub("", s)[:limit]


def _x(v: Any, limit: int = MAX_TEXT) -> str:
    return escape(_txt(v, limit), {'"': "&quot;"})


def _b64(data: Any, what: str) -> bytes:
    if not isinstance(data, str):
        raise bad_request(f"{what}的编码不对")
    if data.startswith("data:"):
        data = data.split(",", 1)[-1]
    if len(data) > MAX_IMAGE * 4 // 3 + 16:
        raise InputError(f"{what}太大")
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise InputError(f"{what}不是合法的 base64")


def png_size(data: bytes) -> Tuple[int, int]:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise InputError("图片须为 PNG")
    w, h = struct.unpack(">II", data[16:24])
    if not (0 < w <= 20000 and 0 < h <= 20000):
        raise InputError("图片尺寸不合理")
    return w, h


def jpeg_info(data: bytes) -> Tuple[int, int, int]:
    """返回 (宽, 高, 颜色分量数)。"""
    if data[:2] != b"\xff\xd8":
        raise InputError("图片须为 JPEG")
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            i += 1 if marker == 0xFF else 2
            continue
        seg = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            comps = data[i + 9]
            if not (0 < w <= 20000 and 0 < h <= 20000) or comps not in (1, 3):
                raise InputError("JPEG 尺寸或颜色格式不支持")
            return w, h, comps
        i += 2 + seg
    raise InputError("JPEG 文件不完整")


# ---------------------------------------------------------------- 单张图 PDF
def figure_pdf(req: Dict[str, Any]) -> Dict[str, Any]:
    jpg = _b64(req.get("jpeg"), "图片")
    w, h, comps = jpeg_info(jpg)
    dpi = req.get("dpi", 300)
    if not isinstance(dpi, (int, float)) or not 72 <= dpi <= 1200:
        raise InputError("分辨率须在 72–1200 dpi 之间")
    pw, ph = w * 72.0 / dpi, h * 72.0 / dpi
    title = _txt(req.get("title") or "figure", 200)
    data = _pdf_with_image(jpg, w, h, comps, pw, ph, title)
    return {"filename": _fname(title) + ".pdf", "mime": "application/pdf",
            "base64": base64.b64encode(data).decode("ascii"), "width_pt": round(pw, 2), "height_pt": round(ph, 2)}


def _pdf_str(s: str) -> str:
    # PDF 文字串用 UTF-16BE 加 BOM 的十六进制形式，中文标题也不会乱码
    return "<FEFF" + s.encode("utf-16-be").hex().upper() + ">"


def _pdf_with_image(jpg: bytes, w: int, h: int, comps: int, pw: float, ph: float, title: str) -> bytes:
    content = f"q {pw:.3f} 0 0 {ph:.3f} 0 0 cm /Im0 Do Q".encode("ascii")
    cs = "/DeviceRGB" if comps == 3 else "/DeviceGray"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.3f} {ph:.3f}] "
         f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>").encode("ascii"),
        (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace {cs} "
         f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpg)} >>\nstream\n").encode("ascii") + jpg + b"\nendstream",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream",
        f"<< /Title {_pdf_str(title)} /Producer (SPC Lab) >>".encode("ascii"),
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode("ascii") + o + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return out.getvalue()


def _fname(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("._")
    return (s or "report")[:80]


# ---------------------------------------------------------------- Word 报告
_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
       'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"')   # 智能解读里的行内公式（OMML）
EMU_PER_CM = 360000
PAGE_TEXT_WIDTH_CM = 16.0

LABELS = {
    "zh": {"figure": "图", "table": "表", "page": "页面", "time": "时间", "settings": "计算设置",
           "appendix": "附录：计算设置（用于复现）", "author": "作者", "date": "日期", "contents": "内容",
           "generated": "本报告由 SPC 科研控制台生成；智能解读按计算结果套用固定规则得出，供参考。",
           "default_title": "SPC 分析报告"},
    "en": {"figure": "Figure", "table": "Table", "page": "Page", "time": "Time", "settings": "Settings",
           "appendix": "Appendix: settings (for reproduction)", "author": "Author", "date": "Date", "contents": "Contents",
           "generated": "Generated by SPC Lab console. Automatic interpretations follow fixed rules applied to the results.",
           "default_title": "SPC analysis report"},
}


def _run(text: str, bold=False, italic=False, size=None, color=None) -> str:
    rpr = ""
    if bold:
        rpr += "<w:b/>"
    if italic:
        rpr += "<w:i/>"
    if color:
        rpr += f'<w:color w:val="{color}"/>'
    if size:
        rpr += f'<w:sz w:val="{int(size * 2)}"/><w:szCs w:val="{int(size * 2)}"/>'
    rpr = f"<w:rPr>{rpr}</w:rPr>" if rpr else ""
    parts = _txt(text).split("\n")
    body = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(p)}</w:t>' for p in parts)
    return f"<w:r>{rpr}{body}</w:r>"


def _math_runs(tex: Any, plain: Any, **kw) -> str:
    """智能解读里带 $...$ 的句子：公式写成 Word 原生公式（OMML），其余照常；转不了时退回纯文本（Unicode）。"""
    tex = _txt(tex)
    if "$" not in tex:
        return _run(plain, **kw)
    from . import omml
    from .paper import split_math
    out = []
    for is_math, seg in split_math(tex):
        if is_math:
            om = omml.to_omml(seg, display=False)
            if not om:
                return _run(plain, **kw)
            out.append(om)
        else:
            out.append(_run(seg.replace("\\$", "$"), **kw))
    return "".join(out)


def _p(runs: str, style: str = None, align: str = None, keep_next=False, space_after=None, indent_cm=None) -> str:
    ppr = ""
    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'
    if keep_next:
        ppr += "<w:keepNext/>"
    if space_after is not None:
        ppr += f'<w:spacing w:after="{int(space_after)}"/>'
    if indent_cm:
        ppr += f'<w:ind w:left="{int(indent_cm * 567)}"/>'
    if align:
        ppr += f'<w:jc w:val="{align}"/>'
    return f"<w:p>{'<w:pPr>' + ppr + '</w:pPr>' if ppr else ''}{runs}</w:p>"


def _table(headers: List[str], rows: List[List[str]]) -> str:
    ncol = max([len(headers)] + [len(r) for r in rows]) if (headers or rows) else 0
    if ncol == 0:
        return ""
    width = int(PAGE_TEXT_WIDTH_CM * 567)
    colw = width // ncol
    # 三线表：上下粗线、表头下细线，行间只留浅线，没有竖线
    border = "".join(f'<w:{b} w:val="{v}" w:sz="{sz}" w:space="0" w:color="{c}"/>'
                     for b, v, sz, c in (("top", "single", 12, "000000"), ("left", "nil", 0, "auto"), ("bottom", "single", 12, "000000"),
                                         ("right", "nil", 0, "auto"), ("insideH", "single", 2, "DDDDDD"), ("insideV", "nil", 0, "auto")))
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="{width}" w:type="dxa"/><w:tblBorders>{border}</w:tblBorders>'
           f'<w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr>'
           + "<w:tblGrid>" + ('<w:gridCol w:w="%d"/>' % colw) * ncol + "</w:tblGrid>"]

    def row(cells, head=False):
        tr = ['<w:tr>' + ('<w:trPr><w:tblHeader/></w:trPr>' if head else '')]
        for i in range(ncol):
            v = cells[i] if i < len(cells) else ""
            shade = '<w:tcBorders><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>' if head else ""
            jc = "left" if i == 0 else "center"
            tr.append(f'<w:tc><w:tcPr><w:tcW w:w="{colw}" w:type="dxa"/>{shade}</w:tcPr>'
                      f'{_p(_run(v, bold=head, size=9), align=jc, space_after=0)}</w:tc>')
        tr.append("</w:tr>")
        return "".join(tr)

    if headers:
        out.append(row(headers, True))
    out.extend(row(r) for r in rows)
    out.append("</w:tbl>")
    return "".join(out)


def _drawing(rid: str, pid: int, name: str, w_px: int, h_px: int, width_cm: float) -> str:
    cx = int(width_cm * EMU_PER_CM)
    cy = int(cx * h_px / w_px)
    max_cy = int(20 * EMU_PER_CM)
    if cy > max_cy:
        cx, cy = int(cx * max_cy / cy), max_cy
    nm = _x(name, 200)
    return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{pid}" name="{nm}"/>'
            f'<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{pid}" name="{nm}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            f'</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')


LEVEL_COLOR = {"good": "2F7D4F", "warn": "A86A12", "bad": "B23B3B", "info": "3C6E8F"}


def _blocks_xml(blocks: List[Dict[str, Any]], L: Dict[str, str], state: Dict[str, Any]) -> List[str]:
    out = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t == "heading":
            out.append(_p(_run(b.get("text", "")), style="Heading3", keep_next=True))
        elif t == "paragraph":
            out.append(_p(_run(b.get("text", ""), size=10.5)))
        elif t == "insight":
            col = LEVEL_COLOR.get(b.get("level"), LEVEL_COLOR["info"])
            label = _txt(b.get("label") or "", 40)
            head = _run((label + "  ") if label else "", bold=True, color=col) + _math_runs(b.get("headline_tex"), b.get("headline", ""), bold=True)
            out.append(_p(head, style="Insight", keep_next=True))
            for sec in (b.get("sections") or [])[:8]:
                if not isinstance(sec, dict):
                    continue
                out.append(_p(_run(sec.get("title", ""), bold=True, size=10, color="333333"), style="Insight",
                              keep_next=True, space_after=20))
                for it in (sec.get("items") or [])[:40]:
                    tex = None
                    if isinstance(it, dict):
                        ok, text, tex = it.get("ok"), it.get("text", ""), it.get("tex")
                    else:
                        ok, text = None, it
                    mark = "✓ " if ok is True else ("✗ " if ok is False else "• ")
                    mcol = "2F7D4F" if ok is True else ("B23B3B" if ok is False else "333333")
                    out.append(_p(_run(mark, color=mcol, size=10) + _math_runs(tex, text, size=10), style="Insight",
                                  space_after=20, indent_cm=0.4))
        elif t == "table":
            headers = [_txt(h, 200) for h in (b.get("headers") or [])[:MAX_TABLE_COLS]]
            rows = [[_txt(c, 400) for c in (r or [])[:MAX_TABLE_COLS]]
                    for r in (b.get("rows") or [])[:MAX_TABLE_ROWS] if isinstance(r, list)]
            state["tables"] += 1
            cap = f"{L['table']} {state['tables']}" + (f"  {_txt(b.get('title'), 200)}" if b.get("title") else "")
            out.append(_p(_run(cap, bold=True, size=9.5), style="Caption", keep_next=True))
            out.append(_table(headers, rows))
            more = len(b.get("rows") or []) - len(rows)
            note = _txt(b.get("note") or "", 500)
            if more > 0:
                note = (note + " " if note else "") + (f"（另有 {more} 行未列出）" if state["lang"] == "zh" else f"({more} more rows not shown)")
            out.append(_p(_run(note, italic=True, size=9, color="555555") if note else "", space_after=160))
        elif t == "figure":
            if state["figures"] >= MAX_FIGURES:
                raise InputError(f"图片最多 {MAX_FIGURES} 张")
            png = _b64(b.get("png"), "图片")
            w, h = png_size(png)
            state["figures"] += 1
            n = state["figures"]
            rid = f"rIdImg{n}"
            state["media"].append((f"media/image{n}.png", png, rid))
            width = b.get("width_cm", PAGE_TEXT_WIDTH_CM)
            width = float(width) if isinstance(width, (int, float)) and 3 <= width <= PAGE_TEXT_WIDTH_CM else PAGE_TEXT_WIDTH_CM
            out.append(_p(_drawing(rid, n, f"figure{n}", w, h, width), align="center", keep_next=True, space_after=40))
            cap = f"{L['figure']} {n}" + (f"  {_txt(b.get('title'), 200)}" if b.get("title") else "")
            out.append(_p(_run(cap, size=9.5), style="Caption", align="center", space_after=200))
    return out


def _settings_text(cfg: Any) -> str:
    import json
    try:
        s = json.dumps(cfg, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        s = str(cfg)
    return s[:4000]


BODY_HEADS = {"方法", "结果", "讨论与注意事项", "Methods", "Results", "Discussion and cautions"}


def build_docx(rep: Dict[str, Any]) -> bytes:
    if not isinstance(rep, dict):
        raise InputError("报告内容须为对象")
    lang = "en" if rep.get("lang") == "en" else "zh"
    L = LABELS[lang]
    items = rep.get("items") or []
    if not isinstance(items, list) or not items:
        raise InputError("报告里还没有内容：先在结果上方点“加入报告”")
    if len(items) > MAX_ITEMS:
        raise InputError(f"报告最多 {MAX_ITEMS} 项")
    title = _txt(rep.get("title") or L["default_title"], 200)
    author = _txt(rep.get("author") or "", 200)
    date = _txt(rep.get("date") or _dt.date.today().isoformat(), 40)
    state = {"figures": 0, "tables": 0, "media": [], "lang": lang}
    body = [_p(_run(title), style="Title", align="center")]
    meta = "    ".join(x for x in ((f"{L['author']}：{author}" if lang == "zh" else f"{L['author']}: {author}") if author else "",
                                    (f"{L['date']}：{date}" if lang == "zh" else f"{L['date']}: {date}")) if x)
    body.append(_p(_run(meta, size=10, color="555555"), align="center", space_after=120))
    summary = _txt(rep.get("summary") or "", MAX_TEXT)
    if summary:
        body.append(_p(_run(summary, size=10.5), space_after=200))
    main = _txt(rep.get("body") or "", 4 * MAX_TEXT)
    if main:
        for line in (x.strip() for x in main.splitlines()):
            if not line:
                continue
            if line in BODY_HEADS:
                body.append(_p(_run(line), style="Heading2", keep_next=True))
            else:
                body.append(_p(_run(line, size=10.5)))
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        body.append(_p(_run(f"{i}. {_txt(it.get('title') or it.get('page') or '', 200)}"), style="Heading1", keep_next=True))
        sub = "    ".join(x for x in (_txt(it.get("page") or "", 80), _txt(it.get("time") or "", 40)) if x)
        if sub:
            body.append(_p(_run(sub, size=9, color="555555"), space_after=80))
        note = _txt(it.get("note") or "", MAX_TEXT)
        if note:
            body.append(_p(_run(note, size=10.5)))
        body.extend(_blocks_xml(it.get("blocks") or [], L, state))
    if rep.get("appendix", True):
        cfgs = [(i, it) for i, it in enumerate(items, 1) if isinstance(it, dict) and it.get("config")]
        if cfgs:
            body.append(_p(_run(L["appendix"]), style="Heading1", keep_next=True))
            for i, it in cfgs:
                body.append(_p(_run(f"{i}. {_txt(it.get('title') or '', 200)}", bold=True, size=9.5), keep_next=True, space_after=20))
                body.append(_p(_run(_settings_text(it["config"]), size=8, color="333333"), style="Code"))
    body.append(_p(_run(L["generated"], italic=True, size=8.5, color="777777"), space_after=0))
    sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1418" w:right="1134" w:bottom="1418" '
            'w:left="1134" w:header="709" w:footer="709" w:gutter="0"/></w:sectPr>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {_NS}><w:body>'
                + "".join(body) + sect + "</w:body></w:document>")
    rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>']
    for path, _, rid in state["media"]:
        rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{path}"/>')
    rels.append("</Relationships>")
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/_rels/document.xml.rels", "".join(rels))
        for path, data, _ in state["media"]:
            z.writestr("word/" + path, data)
        z.writestr("docProps/core.xml", CORE.format(title=_x(title, 200), author=_x(author or "SPC Lab", 200), now=now))
        z.writestr("docProps/app.xml", APP)
    return buf.getvalue()


def report_docx(req: Dict[str, Any]) -> Dict[str, Any]:
    data = build_docx(req.get("report") or req)
    rep = req.get("report") or req
    lang = "en" if rep.get("lang") == "en" else "zh"
    title = _txt(rep.get("title") or LABELS[lang]["default_title"], 200)
    return {"filename": _fname(title) + ".docx",
            "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "base64": base64.b64encode(data).decode("ascii"), "bytes": len(data)}


CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>'
                 '<Default Extension="png" ContentType="image/png"/>'
                 '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                 '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                 '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                 '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
                 '</Types>')
ROOT_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
             '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
             '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
             '</Relationships>')
CORE = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        '<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>'
        '<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        '<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')
APP = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
       '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
       '<Application>SPC Lab</Application></Properties>')
_FONTS = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体" w:cs="Times New Roman"/>'
_HFONTS = '<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:eastAsia="黑体" w:cs="Arial"/>'
STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          f'<w:styles {_W}>'
          f'<w:docDefaults><w:rPrDefault><w:rPr>{_FONTS}<w:sz w:val="21"/><w:szCs w:val="21"/>'
          '<w:lang w:val="en-US" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          f'<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
          f'<w:pPr><w:spacing w:after="80"/></w:pPr><w:rPr>{_HFONTS}<w:b/><w:sz w:val="36"/><w:color w:val="111111"/></w:rPr></w:style>'
          f'<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
          f'<w:pPr><w:keepNext/><w:spacing w:before="320" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>'
          f'<w:rPr>{_HFONTS}<w:b/><w:sz w:val="28"/><w:color w:val="111111"/></w:rPr></w:style>'
          f'<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
          f'<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr>'
          f'<w:rPr>{_HFONTS}<w:b/><w:sz w:val="24"/><w:color w:val="111111"/></w:rPr></w:style>'
          f'<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/>'
          f'<w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/><w:outlineLvl w:val="2"/></w:pPr>'
          f'<w:rPr>{_HFONTS}<w:b/><w:sz w:val="22"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/><w:basedOn w:val="Normal"/>'
          '<w:rPr><w:sz w:val="19"/><w:color w:val="333333"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Insight"><w:name w:val="Insight"/><w:basedOn w:val="Normal"/>'
          '<w:pPr><w:shd w:val="clear" w:color="auto" w:fill="F5F5F5"/><w:spacing w:after="40"/></w:pPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Code"><w:name w:val="Code"/><w:basedOn w:val="Normal"/>'
          '<w:pPr><w:spacing w:after="120" w:line="240" w:lineRule="auto"/></w:pPr>'
          '<w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:eastAsia="宋体"/><w:sz w:val="16"/></w:rPr></w:style>'
          '</w:styles>')


# ---------------------------------------------------------------- 项目保存
def _col_out(col) -> Dict[str, Any]:
    if isinstance(col, np.ndarray):
        return {"kind": "number", "values": [float(v) if math.isfinite(v) else None for v in col.tolist()]}
    return {"kind": "text", "values": list(col)}


def project_export(req: Dict[str, Any]) -> Dict[str, Any]:
    """全部（或指定）数据集的完整内容，供网页写进项目文件。"""
    ids = req.get("datasets")
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
        raise InputError("要导出的数据集须为数据集编号列表，请刷新页面后再试", field="datasets")
    # examples = "ref"：内置示例只写名称、列名和内容指纹，不写数据（打开时用本机那份；g4-05）。项目 ZIP、AI 调用不带这个参数，照旧写全
    ref_examples = req.get("examples") == "ref"
    from .samples import is_example
    out = []
    for info in STORE.list():
        if ids is not None and info["id"] not in ids:
            continue
        ds = STORE.get(info["id"])
        cols = [{"name": k, **_col_out(v)} for k, v in ds.columns.items()]
        if ref_examples and is_example(info):
            out.append({"id": ds.id, "name": ds.name, "source": ds.source, "meta": ds.meta, "example_ref": True,
                        "content_sha": _cols_hash(cols), "rows": ds.rows,
                        "columns": [{"name": c["name"], "kind": c["kind"]} for c in cols]})
            continue
        out.append({"id": ds.id, "name": ds.name, "source": ds.source, "meta": ds.meta, "columns": cols})
    return {"format": PROJECT_FORMAT, "version": PROJECT_VERSION, "datasets": out}


def _num_key(v: Any) -> Any:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return None if not math.isfinite(f) else float(f"{f:.10g}")
    return None


def _cols_hash(cols: List[Dict[str, Any]]) -> str:
    """数据内容的指纹（列名、类型、每个值）：判断项目里的一份和本机已有的一份是不是同一份数据。"""
    import hashlib
    import json as _json
    norm = []
    for c in cols:
        if not isinstance(c, dict):
            return ""
        vals = c.get("values")
        if not isinstance(vals, list):
            return ""
        kind = c.get("kind")
        norm.append([str(c.get("name")), kind,
                     [_num_key(v) for v in vals] if kind == "number" else ["" if v is None else str(v) for v in vals]])
    return hashlib.sha256(_json.dumps(norm, ensure_ascii=False).encode("utf-8")).hexdigest()


def _store_hash(ds_id: str) -> str:
    try:
        ds = STORE.get(ds_id)
    except DataError:
        return ""
    return _cols_hash([{"name": k, **_col_out(v)} for k, v in ds.columns.items()])


def _example_for(d: Dict[str, Any]):
    """项目里只写了引用的内置示例：找本机那份（列表里没有就按名称放回来），返回 (数据集, 内容是否和保存时相同)。"""
    from . import samples
    name = d.get("name")
    meta = d.get("meta") if isinstance(d.get("meta"), dict) else {}

    def find():
        for info in STORE.list():
            if info["name"] == name and samples.is_example(info):
                return info["id"]
        return None
    hit = find()
    if hit is None:
        try:
            if meta.get("builtin"):
                samples.load_builtin(str(meta["builtin"]))
            else:
                samples.load_examples(include_hidden=True, only=[name])
        except Exception:   # noqa: BLE001  放不回来就按缺失处理
            pass
        hit = find()
    if hit is None:
        return None, False
    return STORE.get(hit), _store_hash(hit) == d.get("content_sha")


def _project_name(name: str) -> str:
    """和本机已有数据集同名、内容不同：放回时改名（加“（项目文件）”，还重名就加编号）。"""
    taken = {i["name"] for i in STORE.list()}
    base = f"{name}（项目文件）"
    if base not in taken:
        return base
    k = 2
    while f"{name}（项目文件 {k}）" in taken:
        k += 1
    return f"{name}（项目文件 {k}）"


def project_import(req: Dict[str, Any]) -> Dict[str, Any]:
    """把项目文件里的数据集放回控制台，返回旧编号到新编号的对照（网页据此改写设置里的数据集选择）。"""
    if req.get("format") != PROJECT_FORMAT:
        raise InputError("这不是 SPC 控制台的项目文件")
    if not isinstance(req.get("version"), int) or req["version"] > PROJECT_VERSION:
        raise InputError("项目文件版本较新，请先更新控制台")
    dss = req.get("datasets") or []
    if not isinstance(dss, list) or len(dss) > 30:
        raise InputError("项目里的数据集数量不合理")
    mapping, added, errors = {}, [], []
    reused: List[str] = []
    # 先估算放不放得下（没保存的数据不会为了打开项目被挤掉）；放不下就一份都不放，并说清怎么腾地方
    sizes = []
    for d in dss:
        if isinstance(d, dict) and isinstance(d.get("columns"), list) and d["columns"] and not d.get("example_ref"):
            vals = d["columns"][0].get("values") if isinstance(d["columns"][0], dict) else None
            if not _same_example(d) and not _same_dataset(d):
                sizes.append((len(vals) if isinstance(vals, list) else 0, len(d["columns"])))
    try:
        STORE.check_room(sizes)
    except DataError as e:
        raise InputError(str(e))
    same_data: List[str] = []
    renamed: List[Dict[str, str]] = []
    warnings: List[str] = []
    for d in dss:
        if not isinstance(d, dict):
            continue
        if d.get("example_ref"):         # 只写了引用的内置示例：用本机那份
            ex, same_content = _example_for(d)
            if ex is None:
                errors.append(f"{d.get('name')}: 这台电脑上没有这份内置示例，用到它的设置需要重新选数据")
                continue
            mapping[str(d.get("id"))] = ex.id
            reused.append(ex.name)
            if not same_content:
                warnings.append(f"内置示例“{ex.name}”和保存项目时的内容不同（可能是控制台版本不同），用的是本机这份，结果可能和当时不完全一样")
            continue
        same = _same_example(d)
        if same is not None:             # 内置示例：本机已有同一份，就用本机那份，不再放一份同名副本
            mapping[str(d.get("id"))] = same.id
            reused.append(same.name)
            continue
        same = _same_dataset(d)
        if same is not None:             # 本机已有同名、内容完全相同的一份（例如在同一个控制台的新窗口里打开）：直接用它（g4-05）
            mapping[str(d.get("id"))] = same.id
            same_data.append(same.name)
            continue
        try:
            cols = OrderedDict()
            for c in d.get("columns") or []:
                vals = c.get("values")
                if not isinstance(vals, list):
                    raise InputError("列内容须为列表")
                if c.get("kind") == "number":
                    arr = np.array([float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else np.nan
                                    for v in vals], dtype=float)
                    cols[str(c.get("name"))] = arr
                else:
                    cols[str(c.get("name"))] = ["" if v is None else str(v) for v in vals]
            meta = d.get("meta") if isinstance(d.get("meta"), dict) else {}
            if meta.get("library_id"):    # 只在本机数据集库里确有这份、且还没放回时才保留“已保存”的关联
                from . import library
                if not library.linkable(meta["library_id"]):
                    meta = {k: v for k, v in meta.items() if k != "library_id"}
            source = d.get("source") if d.get("source") in ("simulated", "imported") else "imported"
            name = str(d.get("name") or "项目数据")
            if name in {i["name"] for i in STORE.list()}:      # 同名但内容不同：改名放回，并告诉用户
                new_name = _project_name(name)
                renamed.append({"from": name, "to": new_name})
                name = new_name
            ds = STORE.add(name, cols, source, dict(meta, from_project=True))
            mapping[str(d.get("id"))] = ds.id
            added.append(ds.info())
        except (InputError, DataError, ValueError, TypeError) as e:
            errors.append(f"{d.get('name')}: {e}")
    evicted = [e for ds in added for e in (STORE.get(ds["id"]).evicted if _in_store(ds["id"]) else [])]
    return {"mapping": mapping, "added": added, "errors": errors, "reused": reused, "same_data": same_data,
            "renamed": renamed, "warnings": warnings,
            "evicted": [{k: e[k] for k in ("id", "name", "where")} for e in evicted]}


def _same_dataset(d: Dict[str, Any]):
    """本机列表里有同名、列和每个值都相同的数据集（不是内置示例的情形）：返回它。"""
    name = d.get("name")
    cands = [i for i in STORE.list() if i["name"] == name]
    if not cands:
        return None
    h = _cols_hash(d.get("columns") or [])
    if not h:
        return None
    for info in cands:
        if _store_hash(info["id"]) == h:
            return STORE.get(info["id"])
    return None


def _in_store(ds_id: str) -> bool:
    try:
        STORE.get(ds_id)
        return True
    except DataError:
        return False


def _same_example(d: Dict[str, Any]):
    """项目里的这份是内置示例（sample / builtin），而且本机列表里有内容完全相同的同名示例：返回本机那份。"""
    meta = d.get("meta") if isinstance(d.get("meta"), dict) else {}
    if not (meta.get("sample") or meta.get("builtin")) or meta.get("library_id"):
        return None
    for info in STORE.list():
        m = info.get("meta") or {}
        if info["name"] != d.get("name") or not (m.get("sample") or m.get("builtin")) or m.get("library_id"):
            continue
        if bool(m.get("sample")) != bool(meta.get("sample")) or m.get("builtin") != meta.get("builtin"):
            continue
        try:
            ds = STORE.get(info["id"])
        except DataError:
            continue
        cols = d.get("columns") or []
        if [c.get("name") for c in cols if isinstance(c, dict)] != list(ds.columns):
            continue
        ok = True
        for c in cols:
            vals, mine = c.get("values"), ds.columns[c.get("name")]
            if not isinstance(vals, list) or len(vals) != len(mine):
                ok = False
                break
            if isinstance(mine, np.ndarray):
                arr = np.array([float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else np.nan for v in vals])
                if not np.array_equal(np.round(arr, 10), np.round(mine, 10), equal_nan=True):
                    ok = False
                    break
            elif ["" if v is None else str(v) for v in vals] != list(mine):
                ok = False
                break
        if ok:
            return ds
    return None
