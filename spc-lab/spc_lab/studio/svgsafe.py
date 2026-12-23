"""SVG 白名单清理（服务器端）：论文里的图、导出的 figures/*.svg、打印预览都用它。

和网页里的 static/sanitize.js 用同一套口径：先交给解析器拆成元素和属性（不用正则一条条删，
删掉后面的东西会重新拼出前面已检查过的写法），再只按白名单把允许的元素、属性一个个重新写出来，
文字和属性值全部转义。只取第一个 <svg> 根元素，它前后夹带的任何东西都不要。

去掉：script、foreignObject、动画元素（set / animate…）、iframe / object / embed 等整棵；
所有 on* 事件属性；链接只留图内的 #id 和 <image> 的 PNG/JPEG/GIF/WebP 图片数据；
样式里带 url()（指向本图 #id 的除外）、@import、expression()、反斜杠转义、javascript: 等的整条不要；
position: fixed / sticky / absolute 和 z-index（可做盖住整个窗口的透明层）也不要。
"""
from __future__ import annotations

import re
from html import escape
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

_ws = lambda s: [x for x in s.split() if x]

# 元素：写出时用 SVG 规定的大小写（解析器会把名字变成小写）
SVG_TAGS = {t.lower(): t for t in _ws("""
    svg g defs symbol use path rect circle ellipse line polyline polygon text tspan textPath title desc
    linearGradient radialGradient stop clipPath mask pattern marker image a switch
    filter feBlend feColorMatrix feComponentTransfer feComposite feFlood feGaussianBlur feMerge feMergeNode feOffset
    feFuncA feFuncB feFuncG feFuncR feDropShadow feMorphology style""")}

# 整棵丢掉（连同里面的文字）
DROP = set(_ws("""script style iframe frame frameset object embed applet noscript template textarea select option optgroup button input
    form fieldset legend label datalist output meta link base title xmp noembed noframes plaintext audio video source track canvas portal
    foreignobject animate animatemotion animatetransform animatecolor set discard handler listener annotation-xml maction"""))
# SVG 里的 style、title 不在整棵丢掉之列（style 的规则另外检查）
DROP_EXCEPT_SVG = {"style", "title"}

GLOBAL_ATTRS = set(_ws("class title lang dir role style tabindex hidden"))
_SVG_ATTR_LIST = _ws("""id xmlns xmlns:xlink version baseProfile viewBox preserveAspectRatio x y x1 x2 y1 y2 cx cy r rx ry fx fy fr d points
    width height transform pathLength fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-dasharray stroke-dashoffset
    stroke-linecap stroke-linejoin stroke-miterlimit opacity visibility display color clip-rule clip-path clipPathUnits mask maskUnits
    maskContentUnits marker-start marker-mid marker-end markerWidth markerHeight markerUnits refX refY orient
    gradientUnits gradientTransform spreadMethod offset stop-color stop-opacity patternUnits patternContentUnits patternTransform
    font-family font-size font-weight font-style font-variant font-stretch letter-spacing word-spacing text-anchor dominant-baseline
    alignment-baseline baseline-shift text-decoration writing-mode direction unicode-bidi dx dy rotate textLength lengthAdjust startOffset
    method spacing side vector-effect shape-rendering text-rendering image-rendering color-interpolation color-interpolation-filters
    paint-order pointer-events cursor overflow filter filterUnits primitiveUnits stdDeviation in in2 result operator k1 k2 k3 k4 mode
    values type tableValues slope intercept amplitude exponent flood-color flood-opacity lighting-color radius edgeMode order
    href xlink:href xml:space requiredFeatures systemLanguage""")
SVG_ATTRS = {a.lower(): a for a in _SVG_ATTR_LIST}

SAFE_IMG = re.compile(r"^data:image/(png|jpe?g|gif|webp);base64,[a-z0-9+/=\s]*$", re.I)
_CSS_BAD = re.compile(r"[\\<]|@import|expression\s*\(|javascript:|vbscript:|behavior\s*:|-moz-binding|image-set\s*\(|image\s*\(", re.I)
# 能盖住整个窗口、把点击引到别处的定位写法（和 sanitize.js 的 CSS_OVERLAY 相同）
CSS_OVERLAY = re.compile(r"position\s*:\s*(fixed|sticky|absolute|-webkit-sticky)|z-index\s*:", re.I)
_URL = re.compile(r"url\(\s*(['\"]?)([^'\")]*)\1\s*\)", re.I)
_CTRL = re.compile(r"[\u0000-\u0020\u007f-\u009f]")
_BAD_SCHEME = re.compile(r"(^|[\s;,(])(javascript|vbscript|data):", re.I)
_ATTR_NAME_OK = re.compile(r"^[\w:.-]+$")
MAX_DEPTH = 200


def fix_urls(v: str) -> Optional[str]:
    """url(...) 只认本图内部的 #id；别的都不要（返回 None 表示整条不要）。"""
    bad = False

    def rep(m: "re.Match[str]") -> str:
        nonlocal bad
        u = m.group(2).strip()
        if u.startswith("#"):
            return f"url({u})"
        bad = True
        return ""
    out = _URL.sub(rep, str(v))
    if bad or re.search(r"url\s*\(", re.sub(r"url\(#[^)]*\)", "", out, flags=re.I), re.I):
        return None
    return out


def safe_css(v: Any) -> Optional[str]:
    s = re.sub(r"/\*[\s\S]*?\*/", "", str(v))
    if _CSS_BAD.search(s) or CSS_OVERLAY.search(s):
        return None
    return fix_urls(s)


def safe_url(v: str, tag: str) -> Optional[str]:
    u = _CTRL.sub("", str(v))
    if u.startswith("#"):
        return u
    if tag == "image" and SAFE_IMG.match(str(v).strip()):
        return str(v).strip()
    return None        # SVG 里的 <a> 也只许链接到图内的 #id


def clean_attr(name: str, value: Optional[str], tag: str) -> Optional[Tuple[str, str]]:
    """返回 (写出时的属性名, 值)；不要的返回 None。name 已是小写。"""
    value = "" if value is None else str(value)
    if name.startswith("on") or not _ATTR_NAME_OK.match(name):
        return None
    if name in ("xmlns", "xmlns:xlink"):
        return None                          # 根元素统一写 xmlns，别的命名空间声明不要
    if name == "style":
        v = safe_css(value)
        return None if v is None else ("style", v)
    if name in ("href", "xlink:href", "src"):
        if name == "src":
            return None
        v = safe_url(value, tag)
        return None if v is None else ("xlink:href", v)   # 单独的 .svg 文件给 Inkscape 等老软件看：用 xlink 写法
    if re.match(r"^(aria-[\w-]+|data-[\w.-]+)$", name):
        return None if re.search(r"javascript:|vbscript:", value, re.I) else (name, value)
    if name in GLOBAL_ATTRS:
        out = name
    elif name in SVG_ATTRS:
        out = SVG_ATTRS[name]
    else:
        return None
    if _BAD_SCHEME.search(value):
        return None
    if re.search(r"url\s*\(", value, re.I):
        v = fix_urls(value)
        return None if v is None else (out, v)
    return out, value


class _Node:
    __slots__ = ("tag", "attrs", "kids", "parent")

    def __init__(self, tag: str, attrs: List[Tuple[str, Optional[str]]], parent: Optional["_Node"]):
        self.tag = tag
        self.attrs = attrs
        self.kids: List[Any] = []     # _Node 或 str（文字）
        self.parent = parent


class _Builder(HTMLParser):
    """宽松地把文字拆成元素树：没写结束标签、结束标签对不上都能接受（和浏览器一样不报错）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", [], None)
        self.cur = self.root
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if self.depth >= MAX_DEPTH:
            return
        n = _Node(tag.lower(), [(k.lower(), v) for k, v in attrs], self.cur)
        self.cur.kids.append(n)
        self.cur = n
        self.depth += 1

    def handle_startendtag(self, tag, attrs):
        if self.depth >= MAX_DEPTH:
            return
        self.cur.kids.append(_Node(tag.lower(), [(k.lower(), v) for k, v in attrs], self.cur))

    def handle_endtag(self, tag):
        tag = tag.lower()
        n = self.cur
        while n is not None and n is not self.root and n.tag != tag:
            n = n.parent
        if n is None or n is self.root:
            return                           # 对不上的结束标签：不理
        self.cur = n.parent
        d, m = 0, self.cur
        while m is not None and m is not self.root:
            d, m = d + 1, m.parent
        self.depth = d

    def handle_data(self, data):
        if data:
            self.cur.kids.append(data)
    # 注释、<!DOCTYPE>、<?xml?>、<![CDATA[ 等：不要（不覆盖 handle_comment 等，默认什么也不做）


def _find_svg(n: _Node) -> Optional[_Node]:
    for k in n.kids:
        if isinstance(k, _Node):
            if k.tag == "svg":
                return k
            if k.tag in DROP:
                continue
            f = _find_svg(k)
            if f is not None:
                return f
    return None


def _esc_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _esc_attr(s: str) -> str:
    return _esc_text(s).replace('"', "&quot;").replace("'", "&#39;")


def _clean(n: _Node, out: List[str], depth: int) -> None:
    if depth > MAX_DEPTH:
        return
    tag = n.tag
    if tag in DROP and tag not in DROP_EXCEPT_SVG:
        return
    if tag not in SVG_TAGS:                   # 不认识的外层元素去掉、里面认识的内容保留
        for k in n.kids:
            if isinstance(k, _Node):
                _clean(k, out, depth + 1)
            else:
                out.append(_esc_text(k))
        return
    name = SVG_TAGS[tag]
    if tag == "style":                        # 图里的样式表：只留纯文字，规则要安全
        css = safe_css("".join(k for k in n.kids if isinstance(k, str)))
        if css is not None:
            out.append(f"<style>{_esc_text(css)}</style>")
        return
    attrs: Dict[str, str] = {}
    for k, v in n.attrs:
        r = clean_attr(k, v, tag)
        if r is not None and r[0] not in attrs:
            attrs[r[0]] = r[1]
    if depth == 0:
        attrs = {"xmlns": SVG_NS, "xmlns:xlink": XLINK_NS, **attrs}
    a = "".join(f' {k}="{_esc_attr(v)}"' for k, v in attrs.items())
    out.append(f"<{name}{a}>")
    for k in n.kids:
        if isinstance(k, _Node):
            _clean(k, out, depth + 1)
        else:
            out.append(_esc_text(k))
    out.append(f"</{name}>")


def svg_string(text: Any) -> str:
    """清理后的 SVG 文字（只有第一个 <svg> 根元素）；没有 <svg> 时返回空字符串。"""
    if not isinstance(text, str) or not text:
        return ""
    b = _Builder()
    try:
        b.feed(text)
        b.close()
    except Exception:                         # 解析器本身出错：按“没有图”处理，不让原文通过
        return ""
    root = _find_svg(b.root)
    if root is None:
        return ""
    out: List[str] = []
    _clean(root, out, 0)
    return "".join(out)


# ====================================================================== 独立打开的 HTML（打印页、论文预览）
# 这些页面会写成临时文件、用默认浏览器以 file:// 打开，那里没有控制台服务器的安全策略头，
# 所以页面里自带一条严格的策略：不运行任何脚本（只放行打印用的那一行，按哈希认）、不连任何网站、
# 图片只认 data:，不能提交表单、不能被嵌进别的页面。网页里的 report.js / common.js 用同一条（测试核对）。
PRINT_SCRIPT = "setTimeout(function(){window.print()},400)"
PRINT_SCRIPT_SHA256 = "mCiGzRkujJzZbWF6YeUYWNAxMZy7y9efc1hmEdtWLzw="
PREVIEW_CSP = ("default-src 'none'; script-src 'sha256-" + PRINT_SCRIPT_SHA256 + "'; style-src 'unsafe-inline'; "
               "img-src data:; font-src data:; form-action 'none'; base-uri 'none'")
PREVIEW_CSP_META = f'<meta http-equiv="Content-Security-Policy" content="{PREVIEW_CSP}">'


def with_preview_csp(html: str) -> str:
    """在整页 HTML 最前面（<!DOCTYPE> 之后）放上 PREVIEW_CSP。已有的策略保留：几条策略同时生效，取最严的。"""
    s = str(html or "")
    m = re.match(r"\s*<!DOCTYPE[^>]*>", s, re.I)
    i = m.end() if m else 0
    return s[:i] + PREVIEW_CSP_META + s[i:]
