"""论文初稿 → Word（.docx）。只用标准库，按 Office Open XML（ECMA-376）直接写包。

模板（styles.xml）里有：Title、Author、Heading 1–3（自动编号 1 / 1.1 / 1.1.1，摘要和参考文献不编号）、
Normal / Body Text（两端对齐；中文首行缩进 2 字）、Abstract、Caption、Equation、Table Text、Table Note、
Bibliography（悬挂缩进）、Footer，表格样式 Table Grid 和 Three-line Table（三线表，论文默认用它）。
页面 A4，页边距 2.54 cm，页脚居中页码（PAGE 域）。

公式写成 Word 原生公式（OMML，见 omml.py），在 Word 里可以直接编辑；独立公式放在无边框的三栏表里，
中间是公式、右边是编号（SEQ 域）。图、表题注也用 SEQ 域，Word 里“更新域”会重新编号。
settings.xml 设了兼容模式 15（Word 2013 及以后）：低版本兼容模式下 Word 会把公式变成图片，不能编辑。

图需要网页先把 SVG 画成 PNG（pngs：图键 → PNG 字节）；没有 PNG 的图留占位说明。
"""
from __future__ import annotations

import io
import re
import time
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from . import omml

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
      'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"')
W_ONLY = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

# A4：21.0 × 29.7 cm = 11906 × 16838 twip；页边距 2.54 cm = 1440 twip；正文宽 9026 twip ≈ 15.92 cm
PAGE_W, PAGE_H, MARGIN = 11906, 16838, 1440
TEXT_W = PAGE_W - 2 * MARGIN
TEXT_W_CM = TEXT_W / 567.0
EMU_PER_CM = 360000
FIG_WIDTH_CM = 14.0
FIG_MAX_H_CM = 18.0

_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _x(s: Any) -> str:
    return escape(_BAD_XML.sub("", str(s if s is not None else "")))


# ====================================================================== 段落与文字
def run(text: str, bold: bool = False, italic: bool = False, style: str = "") -> str:
    if text == "" or text is None:
        return ""
    rpr = (f'<w:rStyle w:val="{style}"/>' if style else "") + ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
    rpr = f"<w:rPr>{rpr}</w:rPr>" if rpr else ""
    parts = str(text).split("\n")
    body = "<w:br/>".join(f'<w:t xml:space="preserve">{_x(p)}</w:t>' for p in parts)
    return f"<w:r>{rpr}{body}</w:r>"


def para(content: str, style: str = "", keep_next: bool = False, align: str = "") -> str:
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:keepNext/>" if keep_next else "") + \
          (f'<w:jc w:val="{align}"/>' if align else "")
    return f"<w:p>{'<w:pPr>' + ppr + '</w:pPr>' if ppr else ''}{content}</w:p>"


def field(instr: str, shown: str) -> str:
    """简单域（SEQ、PAGE）：Word 打开后可“更新域”；shown 是现在显示的结果。"""
    return f'<w:fldSimple w:instr=" {_x(instr)} ">{run(shown)}</w:fldSimple>'


_BOLD = re.compile(r"\*\*(.+?)\*\*")


def rich(text: str, warn: Optional[List[str]] = None, bold: bool = False) -> str:
    """一段已经换好交叉引用和文献编号的文字 → 若干 run：$…$ 写成 Word 公式，**粗体** 写成粗体。"""
    from .paper import split_math
    out: List[str] = []
    for is_math, seg in split_math(text or ""):
        if is_math:
            om = omml.to_omml(seg, display=False)
            if om:
                out.append(om)
            else:
                out.append(run(omml.text_fallback(seg), italic=True))
                if warn is not None:
                    warn.append(f"行内公式 {omml.text_fallback(seg)[:60]} 没能转成 Word 公式，按文字写入")
            continue
        seg = seg.replace("\\$", "$")
        pos = 0
        for m in _BOLD.finditer(seg):
            out.append(run(seg[pos:m.start()], bold=bold))
            out.append(run(m.group(1), bold=True))
            pos = m.end()
        out.append(run(seg[pos:], bold=bold))
    return "".join(out)


def drawing(rid: str, pid: int, name: str, w_px: int, h_px: int, width_cm: float = FIG_WIDTH_CM) -> str:
    cx = int(width_cm * EMU_PER_CM)
    cy = int(cx * h_px / max(1, w_px))
    max_cy = int(FIG_MAX_H_CM * EMU_PER_CM)
    if cy > max_cy:
        cx, cy = int(cx * max_cy / cy), max_cy
    nm = _x(name)[:200]
    return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{pid}" name="{nm}"/>'
            f'<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{pid}" name="{nm}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            f'</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')


def equation_table(om: str, number_runs: str) -> str:
    """独立公式：无边框三栏表（左空、中公式、右编号），这样公式保持“显示”样式且编号靠右。"""
    side = 900
    mid = TEXT_W - 2 * side
    nob = "".join(f'<w:{b} w:val="nil"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))

    def cell(w: int, content: str) -> str:
        return (f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>'
                f"{content}</w:tc>")

    return (f'<w:tbl><w:tblPr><w:tblStyle w:val="EquationTable"/><w:tblW w:w="{TEXT_W}" w:type="dxa"/><w:jc w:val="center"/>'
            f'<w:tblBorders>{nob}</w:tblBorders><w:tblLayout w:type="fixed"/>'
            f'<w:tblLook w:val="0000" w:firstRow="0" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:noHBand="1" w:noVBand="1"/>'
            f'</w:tblPr><w:tblGrid><w:gridCol w:w="{side}"/><w:gridCol w:w="{mid}"/><w:gridCol w:w="{side}"/></w:tblGrid>'
            f"<w:tr><w:trPr><w:cantSplit/></w:trPr>"
            + cell(side, para("", "Equation"))
            + cell(mid, f'<w:p><w:pPr><w:pStyle w:val="Equation"/></w:pPr>{om}</w:p>')
            + cell(side, para(number_runs, "Equation", align="right"))
            + "</w:tr></w:tbl>")


def three_line_table(headers: List[str], rows: List[List[str]], cell_xml: Callable[[str, bool], str]) -> str:
    """三线表：顶线、表头下线、底线（与 LaTeX 的 booktabs 一致）。样式另存为 Three-line Table，可在 Word 里换成 Table Grid。"""
    ncol = max([len(headers)] + [len(r) for r in rows] + [1])
    colw = TEXT_W // ncol
    top = '<w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
    bot = '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
    mid = '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
    out = [f'<w:tbl><w:tblPr><w:tblStyle w:val="ThreeLineTable"/><w:tblW w:w="{TEXT_W}" w:type="dxa"/><w:jc w:val="center"/>'
           f'<w:tblBorders>{top}<w:left w:val="nil"/>{bot}<w:right w:val="nil"/><w:insideH w:val="nil"/><w:insideV w:val="nil"/></w:tblBorders>'
           f'<w:tblLook w:val="0020" w:firstRow="1" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:noHBand="1" w:noVBand="1"/>'
           f"</w:tblPr><w:tblGrid>" + f'<w:gridCol w:w="{colw}"/>' * ncol + "</w:tblGrid>"]
    pad = lambda r: list(r) + [""] * (ncol - len(r))

    def row(cells: List[str], head: bool, last: bool) -> str:
        tr = ["<w:tr>" + ("<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>" if head else "<w:trPr><w:cantSplit/></w:trPr>")]
        for i, c in enumerate(pad(cells)):
            borders = (mid if head else "") + (bot if last and not head else "")
            tcb = f"<w:tcBorders>{top if head else ''}{borders}</w:tcBorders>" if (head or last) else ""
            content = cell_xml(c, head)
            tr.append(f'<w:tc><w:tcPr><w:tcW w:w="{colw}" w:type="dxa"/>{tcb}</w:tcPr>'
                      f"{para(content, 'TableText', align='left' if i == 0 else 'center')}</w:tc>")
        tr.append("</w:tr>")
        return "".join(tr)

    if headers:
        out.append(row(headers, True, not rows))
    for j, r in enumerate(rows):
        out.append(row(r, False, j == len(rows) - 1))
    out.append("</w:tbl>")
    return "".join(out)


# ====================================================================== 模板部件
def _fonts(lang: str) -> Tuple[str, str]:
    body = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体" w:cs="Times New Roman"/>'
    head = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="黑体" w:cs="Times New Roman"/>'
    return body, head


def styles_xml(lang: str) -> str:
    body, head = _fonts(lang)
    indent = '<w:ind w:firstLineChars="200" w:firstLine="480"/>' if lang == "zh" else '<w:ind w:firstLine="360"/>'
    lang_tag = '<w:lang w:val="zh-CN" w:eastAsia="zh-CN"/>' if lang == "zh" else '<w:lang w:val="en-US" w:eastAsia="zh-CN"/>'

    def pstyle(sid: str, name: str, ppr: str = "", rpr: str = "", based: str = "Normal", nxt: str = "", extra: str = "") -> str:
        return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/>'
                + (f'<w:basedOn w:val="{based}"/>' if based else "") + (f'<w:next w:val="{nxt}"/>' if nxt else "")
                + extra + "<w:qFormat/>" + (f"<w:pPr>{ppr}</w:pPr>" if ppr else "") + (f"<w:rPr>{rpr}</w:rPr>" if rpr else "")
                + "</w:style>")

    def heading(level: int, size: int, before: int, after: int) -> str:
        num = f'<w:numPr><w:ilvl w:val="{level - 1}"/><w:numId w:val="1"/></w:numPr>'
        return pstyle(f"Heading{level}", f"heading {level}",
                      f'<w:keepNext/><w:keepLines/>{num}<w:spacing w:before="{before}" w:after="{after}" w:line="240" w:lineRule="auto"/>'
                      f'<w:jc w:val="left"/><w:outlineLvl w:val="{level - 1}"/>',
                      f"{head}<w:b/><w:bCs/><w:sz w:val=\"{size}\"/><w:szCs w:val=\"{size}\"/>", nxt="BodyText",
                      extra='<w:uiPriority w:val="9"/>')

    no_border = "".join(f'<w:{b} w:val="nil"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
    grid = "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
                   for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return (XML_HEAD + f"<w:styles {W_ONLY}>"
            f"<w:docDefaults><w:rPrDefault><w:rPr>{body}<w:sz w:val=\"24\"/><w:szCs w:val=\"24\"/>{lang_tag}</w:rPr></w:rPrDefault>"
            '<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="360" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/>'
            '<w:pPr><w:widowControl/><w:jc w:val="both"/></w:pPr></w:style>'
            '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default Paragraph Font"/>'
            '<w:uiPriority w:val="1"/><w:semiHidden/><w:unhideWhenUsed/></w:style>'
            '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:uiPriority w:val="99"/>'
            '<w:semiHidden/><w:unhideWhenUsed/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar>'
            '<w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
            '<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
            + pstyle("Title", "Title", '<w:spacing w:before="240" w:after="240" w:line="240" w:lineRule="auto"/><w:jc w:val="center"/>',
                     f"{head}<w:b/><w:bCs/><w:sz w:val=\"36\"/><w:szCs w:val=\"36\"/>", nxt="Author")
            + pstyle("Author", "Author", '<w:spacing w:after="360"/><w:jc w:val="center"/>',
                     '<w:sz w:val="24"/><w:szCs w:val="24"/>', nxt="BodyText")
            + heading(1, 30, 360, 180) + heading(2, 26, 240, 120) + heading(3, 24, 180, 60)
            + pstyle("HeadingUnnumbered", "Heading (unnumbered)",
                     '<w:keepNext/><w:keepLines/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="0"/></w:numPr>'
                     '<w:spacing w:before="360" w:after="180" w:line="240" w:lineRule="auto"/><w:outlineLvl w:val="0"/>',
                     based="Heading1", nxt="BodyText")
            + pstyle("AbstractHeading", "Abstract Heading",
                     '<w:keepNext/><w:spacing w:before="120" w:after="120"/><w:jc w:val="center"/>',
                     f"{head}<w:b/><w:bCs/><w:sz w:val=\"24\"/><w:szCs w:val=\"24\"/>", nxt="Abstract")
            + pstyle("Abstract", "Abstract", '<w:ind w:left="567" w:right="567"/><w:jc w:val="both"/>',
                     '<w:sz w:val="21"/><w:szCs w:val="21"/>')
            + pstyle("BodyText", "Body Text", f"{indent}<w:jc w:val=\"both\"/>")
            + pstyle("Caption", "caption", '<w:keepLines/><w:spacing w:before="60" w:after="240" w:line="240" w:lineRule="auto"/>'
                     '<w:jc w:val="center"/>', '<w:sz w:val="21"/><w:szCs w:val="21"/>', nxt="BodyText",
                     extra='<w:uiPriority w:val="35"/><w:unhideWhenUsed/>')
            + pstyle("Figure", "Figure", '<w:keepNext/><w:spacing w:before="240" w:after="60" w:line="240" w:lineRule="auto"/>'
                     '<w:jc w:val="center"/>')
            + pstyle("Equation", "Equation", '<w:spacing w:before="60" w:after="60"/><w:jc w:val="center"/>')
            + pstyle("TableText", "Table Text", '<w:spacing w:before="20" w:after="20" w:line="240" w:lineRule="auto"/>',
                     '<w:sz w:val="21"/><w:szCs w:val="21"/>')
            + pstyle("TableNote", "Table Note", '<w:spacing w:before="40" w:after="240" w:line="240" w:lineRule="auto"/>',
                     '<w:sz w:val="18"/><w:szCs w:val="18"/>')
            + pstyle("Bibliography", "Bibliography", '<w:spacing w:after="60" w:line="276" w:lineRule="auto"/>'
                     '<w:ind w:left="480" w:hanging="480"/><w:jc w:val="left"/>', '<w:sz w:val="21"/><w:szCs w:val="21"/>',
                     extra='<w:uiPriority w:val="37"/><w:unhideWhenUsed/>')
            + pstyle("Provenance", "Provenance", '<w:spacing w:after="40" w:line="240" w:lineRule="auto"/><w:jc w:val="left"/>',
                     '<w:sz w:val="18"/><w:szCs w:val="18"/>')
            + pstyle("Footer", "footer", '<w:jc w:val="center"/>', '<w:sz w:val="18"/><w:szCs w:val="18"/>',
                     extra='<w:uiPriority w:val="99"/><w:unhideWhenUsed/>')
            + '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:basedOn w:val="TableNormal"/>'
            f'<w:uiPriority w:val="39"/><w:pPr><w:jc w:val="center"/></w:pPr><w:tblPr><w:tblBorders>{grid}</w:tblBorders></w:tblPr></w:style>'
            '<w:style w:type="table" w:styleId="ThreeLineTable"><w:name w:val="Three-line Table"/><w:basedOn w:val="TableNormal"/>'
            '<w:uiPriority w:val="40"/><w:tblPr><w:jc w:val="center"/><w:tblBorders>'
            '<w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/><w:left w:val="nil"/>'
            '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/><w:right w:val="nil"/>'
            '<w:insideH w:val="nil"/><w:insideV w:val="nil"/></w:tblBorders></w:tblPr>'
            '<w:tblStylePr w:type="firstRow"><w:rPr><w:b/><w:bCs/></w:rPr><w:tcPr><w:tcBorders>'
            '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders></w:tcPr></w:tblStylePr></w:style>'
            '<w:style w:type="table" w:styleId="EquationTable"><w:name w:val="Equation Table"/><w:basedOn w:val="TableNormal"/>'
            f'<w:uiPriority w:val="41"/><w:tblPr><w:tblBorders>{no_border}</w:tblBorders></w:tblPr></w:style>'
            "</w:styles>")


NUMBERING = (XML_HEAD + f"<w:numbering {W_ONLY}>"
             '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="multilevel"/>'
             + "".join(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
                       f'<w:pStyle w:val="Heading{i + 1}"/><w:suff w:val="space"/>'
                       f'<w:lvlText w:val="{".".join("%" + str(j + 1) for j in range(i + 1))}"/><w:lvlJc w:val="left"/>'
                       f'<w:pPr><w:ind w:left="0" w:firstLine="0"/></w:pPr></w:lvl>' for i in range(3))
             + '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')

SETTINGS = (XML_HEAD + f'<w:settings {W_ONLY} xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
            '<w:zoom w:percent="100"/><w:defaultTabStop w:val="420"/><w:characterSpacingControl w:val="compressPunctuation"/>'
            '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/>'
            '</w:compat>'
            '<m:mathPr><m:mathFont m:val="Cambria Math"/><m:brkBin m:val="before"/><m:brkBinSub m:val="--"/>'
            '<m:smallFrac m:val="0"/><m:dispDef/><m:lMargin m:val="0"/><m:rMargin m:val="0"/><m:defJc m:val="centerGroup"/>'
            '<m:wrapIndent m:val="1440"/><m:intLim m:val="subSup"/><m:naryLim m:val="undOvr"/></m:mathPr>'
            "</w:settings>")

FOOTER = (XML_HEAD + f"<w:ftr {NS}>"
          '<w:p><w:pPr><w:pStyle w:val="Footer"/><w:jc w:val="center"/></w:pPr>'
          + field("PAGE", "1") + "</w:p></w:ftr>")

CONTENT_TYPES = (XML_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>'
                 '<Default Extension="png" ContentType="image/png"/>'
                 '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                 '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                 '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
                 '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
                 '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
                 '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                 '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
                 "</Types>")
ROOT_RELS = (XML_HEAD + f'<Relationships xmlns="{PKG_REL_NS}">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
             '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
             '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
             "</Relationships>")
CORE = (XML_HEAD + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>"
        '<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        '<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')
APP = (XML_HEAD + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
       "<Application>SPC Lab</Application></Properties>")

SECT = (f'<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter1"/>'
        f'<w:pgSz w:w="{PAGE_W}" w:h="{PAGE_H}"/>'
        f'<w:pgMar w:top="{MARGIN}" w:right="{MARGIN}" w:bottom="{MARGIN}" w:left="{MARGIN}" w:header="851" w:footer="851" w:gutter="0"/>'
        '<w:pgNumType w:start="1"/><w:cols w:space="425"/></w:sectPr>')


def png_size(data: bytes) -> Tuple[int, int]:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是 PNG")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def package(body: List[str], media: List[Tuple[str, bytes, str]], title: str, author: str, lang: str) -> bytes:
    """把正文段落和图片打成 .docx 字节。media：[(word/ 下的路径, 字节, 关系编号)]。"""
    document = XML_HEAD + f"<w:document {NS}><w:body>" + "".join(body) + SECT + "</w:body></w:document>"
    rels = [XML_HEAD + f'<Relationships xmlns="{PKG_REL_NS}">',
            '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
            '<Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>',
            '<Relationship Id="rIdNumbering" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>',
            '<Relationship Id="rIdFooter1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>']
    for path, _, rid in media:
        rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{path}"/>')
    rels.append("</Relationships>")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles_xml(lang))
        z.writestr("word/settings.xml", SETTINGS)
        z.writestr("word/numbering.xml", NUMBERING)
        z.writestr("word/footer1.xml", FOOTER)
        z.writestr("word/_rels/document.xml.rels", "".join(rels))
        for path, data, _ in media:
            z.writestr("word/" + path, data)
        z.writestr("docProps/core.xml", CORE.format(title=_x(title)[:200], author=_x(author or "SPC Lab")[:200], now=now))
        z.writestr("docProps/app.xml", APP)
    return buf.getvalue()
