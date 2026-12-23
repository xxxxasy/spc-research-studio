"""把常见的 LaTeX 公式写成 Word 的原生公式（OMML，Office Math Markup Language，ECMA-376 第 1 部分 22.1 节）。

Word 打开后公式可以直接编辑（不是图片）。支持：

* 分式 ``\\frac`` / ``\\dfrac`` / ``\\tfrac``、二项式 ``\\binom``；上下标（含 ``x'``）；希腊字母；
* 求和 / 连乘 / 积分等大型运算符（带上下限，``\\limits`` / ``\\nolimits``），被加项取到下一个关系符或 + / − 为止；
* 根号 ``\\sqrt[n]{…}``；``\\hat`` ``\\bar`` ``\\tilde`` ``\\dot`` ``\\vec`` ``\\overline`` ``\\underbrace`` 等；
* ``\\left( … \\middle| … \\right)`` 定界符，``\\big(`` 之类当作普通括号；
* ``\\mathrm`` ``\\mathbf`` ``\\boldsymbol`` ``\\mathbb`` ``\\mathcal`` ``\\text`` ``\\operatorname(*)``，``\\max`` ``\\log`` 等函数名，
  ``\\lim_{…}`` / ``\\max_{…}`` 写成下方极限；
* 矩阵 ``matrix`` / ``pmatrix`` / ``bmatrix`` / ``vmatrix`` / ``Bmatrix`` / ``array``，``cases``，
  ``aligned`` / ``align`` / ``split`` / ``gathered``，以及顶层的 ``\\\\`` 换行和 ``&`` 对齐点
  （Word 的公式数组 m:eqArr 里，文字中的 & 就是对齐点）；
* 常用关系符、运算符、箭头、``\\not``。

遇到不认识的命令或括号不配对时 :func:`to_omml` 返回 None，调用方改用纯文字（LaTeX 原文）。只用标准库。
"""
from __future__ import annotations

import re
from typing import Dict, List, NamedTuple, Optional, Tuple
from xml.sax.saxutils import escape

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "ϕ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
SYMBOLS = {
    "le": "≤", "leq": "≤", "leqslant": "⩽", "ge": "≥", "geq": "≥", "geqslant": "⩾", "ne": "≠", "neq": "≠",
    "approx": "≈", "sim": "∼", "simeq": "≃", "asymp": "≍", "cong": "≅", "lesssim": "≲", "gtrsim": "≳",
    "equiv": "≡", "propto": "∝", "times": "×", "cdot": "⋅", "pm": "±", "mp": "∓", "div": "÷", "infty": "∞",
    "in": "∈", "notin": "∉", "ni": "∋", "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "cup": "∪", "cap": "∩", "setminus": "∖", "to": "→", "rightarrow": "→", "longrightarrow": "⟶",
    "leftarrow": "←", "gets": "←", "Rightarrow": "⇒", "Leftarrow": "⇐", "Longrightarrow": "⟹", "leftrightarrow": "↔",
    "iff": "⟺", "implies": "⟹", "mapsto": "↦", "uparrow": "↑", "downarrow": "↓",
    "ldots": "…", "cdots": "⋯", "dots": "…", "dotsc": "…", "dotsb": "⋯", "vdots": "⋮", "ddots": "⋱",
    "partial": "∂", "nabla": "∇", "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬", "land": "∧", "wedge": "∧",
    "lor": "∨", "vee": "∨", "ell": "ℓ", "hbar": "ℏ", "circ": "∘", "ast": "∗", "star": "⋆", "bullet": "∙",
    "oplus": "⊕", "otimes": "⊗", "odot": "⊙", "dagger": "†", "prime": "′", "mid": "∣", "parallel": "∥",
    "vert": "|", "Vert": "‖", "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "lvert": "|", "rvert": "|", "lVert": "‖", "rVert": "‖", "lbrace": "{", "rbrace": "}",
    "{": "{", "}": "}", "%": "%", "$": "$", "&": "&", "#": "#", "_": "_", "|": "‖",
    "ll": "≪", "gg": "≫", "perp": "⊥", "emptyset": "∅", "varnothing": "∅", "top": "⊤", "intercal": "⊺",
    "angle": "∠", "triangle": "△", "square": "□", "therefore": "∴", "because": "∵", "aleph": "ℵ",
    "Re": "ℜ", "Im": "ℑ", "wp": "℘", "colon": ":",
}
NOT = {"=": "≠", "≤": "≰", "≥": "≱", "∈": "∉", "<": "≮", ">": "≯", "∼": "≁", "≡": "≢", "⊂": "⊄", "⊆": "⊈", "≈": "≉"}
SPACES = {",": " ", ";": " ", ":": " ", ">": " ", "!": "", " ": " ", "quad": " ", "qquad": "  ",
          "enspace": " ", "thinspace": " "}
NARY = {"sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮",
        "bigcup": "⋃", "bigcap": "⋂", "bigvee": "⋁", "bigwedge": "⋀", "bigoplus": "⨁", "bigotimes": "⨂"}
INTEGRALS = {"∫", "∬", "∭", "∮"}
FUNCS = {"max", "min", "log", "ln", "lg", "exp", "sin", "cos", "tan", "cot", "sec", "csc", "sup", "inf", "lim",
         "arg", "det", "Pr", "sgn", "limsup", "liminf", "sinh", "cosh", "tanh", "coth", "arcsin", "arccos", "arctan",
         "deg", "dim", "ker", "hom", "gcd", "lcm", "mod", "bmod", "var", "Var", "Cov", "cov", "E", "tr", "diag",
         "rank", "argmax", "argmin", "erf", "logit"}
LIMIT_FUNCS = {"max", "min", "sup", "inf", "lim", "limsup", "liminf", "argmax", "argmin", "det", "Pr", "gcd"}
ACCENTS = {"hat": "\u0302", "widehat": "\u0302", "tilde": "\u0303", "widetilde": "\u0303", "dot": "\u0307",
           "ddot": "\u0308", "vec": "\u20d7", "check": "\u030c", "breve": "\u0306", "acute": "\u0301",
           "grave": "\u0300", "mathring": "\u030a", "overrightarrow": "\u20d7"}
BARS = {"bar": "top", "overline": "top", "underline": "bot"}
GROUPS = {"underbrace": ("⏟", "bot"), "overbrace": ("⏞", "top")}
# 字体命令 → (m:scr, m:sty)。text* 系列取原文（保留空格），其余把参数当公式解析
FONTS: Dict[str, Tuple[Optional[str], Optional[str]]] = {
    "mathrm": (None, "p"), "textrm": (None, "p"), "rm": (None, "p"),
    "mathbf": (None, "b"), "textbf": (None, "b"), "bf": (None, "b"), "boldsymbol": (None, "bi"), "bm": (None, "bi"),
    "mathit": (None, "i"), "textit": (None, "i"), "it": (None, "i"),
    "mathcal": ("script", "p"), "mathscr": ("script", "p"), "mathbb": ("double-struck", "p"),
    "mathfrak": ("fraktur", "p"), "mathsf": ("sans-serif", "p"), "mathtt": ("monospace", "p"),
}
TEXT_CMDS = {"text", "mbox", "hbox", "textnormal", "textup"}
DELIMS = {"(": "(", ")": ")", "[": "[", "]": "]", "\\{": "{", "\\}": "}", "|": "|", "\\|": "‖", ".": "",
          "\\langle": "⟨", "\\rangle": "⟩", "\\lvert": "|", "\\rvert": "|", "\\lVert": "‖", "\\rVert": "‖",
          "\\lfloor": "⌊", "\\rfloor": "⌋", "\\lceil": "⌈", "\\rceil": "⌉", "\\vert": "|", "\\Vert": "‖",
          "\\lbrace": "{", "\\rbrace": "}", "<": "⟨", ">": "⟩", "/": "/"}
RELATIONS = set("=<>") | {"≤", "≥", "≠", "≈", "∼", "≡", "→", "⇒", "∝", "≃", "∈", "⩽", "⩾", "≪", "≫", "⟹", "⟺",
                          "⊂", "⊆", "↦", "≅", "≲", "≳"}
IGNORE = {"displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "limits", "nolimits", "big", "Big",
          "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "Biggl", "Biggr", "bigm", "Bigm",
          "nonumber", "notag", "allowbreak", "nobreak", "strut", "mathstrut"}
ARG_IGNORE = {"label", "tag", "vspace", "hspace", "phantom", "hphantom", "vphantom"}
ESCAPED_TEXT = {"\\{": "{", "\\}": "}", "\\%": "%", "\\$": "$", "\\&": "&", "\\_": "_", "\\#": "#", "\\ ": " ",
                "\\,": " ", "\\;": " ", "\\:": " ", "\\!": "", "~": " ", "\\qquad": "  ", "\\quad": " "}
MATRIX_BRACKETS = {"pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "vmatrix": ("|", "|"), "Vmatrix": ("‖", "‖"),
                   "Bmatrix": ("{", "}")}
MAX_LEN = 4000
MAX_DEPTH = 60


class Unsupported(ValueError):
    """公式里有转换不了的写法。"""


class Tok(NamedTuple):
    t: str      # 记号
    a: int      # 在原文里的起点
    b: int      # 终点


# ====================================================================== 词法
def tokenize(s: str) -> List[Tok]:
    """LaTeX → 记号：\\命令、\\符号、单个字符；空白丢掉，% 到行末是注释。"""
    out: List[Tok] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            if i + 1 < n and s[i + 1].isalpha():
                j = i + 1
                while j < n and s[j].isalpha():
                    j += 1
                out.append(Tok(s[i:j], i, j))
                i = j
            elif i + 1 < n:
                out.append(Tok(s[i:i + 2], i, i + 2))
                i += 2
            else:
                raise Unsupported("末尾的反斜杠")
        elif c.isspace():
            i += 1
        elif c == "%":
            while i < n and s[i] != "\n":
                i += 1
        else:
            out.append(Tok(c, i, i + 1))
            i += 1
    return out


# ====================================================================== XML 构件
def _attr(v: str) -> str:
    return escape(v, {'"': "&quot;"})


def _t(text: str) -> str:
    if text != text.strip() or "  " in text:
        return f'<m:t xml:space="preserve">{escape(text)}</m:t>'
    return f"<m:t>{escape(text)}</m:t>"


def _e(x: str) -> str:
    return f"<m:e>{x}</m:e>"


def _d(beg: str, end: str, parts: List[str], sep: str = "") -> str:
    pr = f'<m:begChr m:val="{_attr(beg)}"/>' + (f'<m:sepChr m:val="{_attr(sep)}"/>' if sep else "") + \
         f'<m:endChr m:val="{_attr(end)}"/>'
    return f"<m:d><m:dPr>{pr}</m:dPr>" + "".join(_e(p) for p in parts) + "</m:d>"


# 公式里的字体：Word 自己也这样写（Cambria Math）
_WRPR = '<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr>'
_AMP = f"<m:r>{_WRPR}<m:t>&amp;</m:t></m:r>"      # 公式数组里的对齐点
_ENV_AMP = "\x03"     # 环境里的对齐点（先占位，最后换成 _AMP；只有一行时去掉）
_TOP_AMP = "\x02"     # 顶层的对齐点


# ====================================================================== 语法
class _P:
    def __init__(self, src: str):
        self.src = src
        self.toks = tokenize(src)
        self.i = 0
        self.style: List[Tuple[Optional[str], Optional[str]]] = []   # 字体命令的作用范围：(m:scr, m:sty)
        self.depth = 0

    # ---------------------------------------------------------- 基本操作
    def peek(self, k: int = 0) -> Optional[str]:
        j = self.i + k
        return self.toks[j].t if j < len(self.toks) else None

    def next(self) -> Tok:
        if self.i >= len(self.toks):
            raise Unsupported("公式不完整")
        t = self.toks[self.i]
        self.i += 1
        return t

    def expect(self, t: str) -> Tok:
        got = self.next()
        if got.t != t:
            raise Unsupported(f"缺少 {t}")
        return got

    def run(self, text: str, sty: Optional[str] = None, nor: bool = False) -> str:
        """一段公式文字 <m:r>。sty：p 正体、b 粗体、i 斜体、bi 粗斜体；nor：普通文字（\\text）。外层字体命令优先。"""
        if text == "":
            return ""
        scr = None
        if self.style and not nor:
            scr, s_sty = self.style[-1]
            sty = s_sty or sty
        pr = ""
        if nor:
            pr = "<m:nor/>"
        else:
            if scr:
                pr += f'<m:scr m:val="{scr}"/>'
            if sty:
                pr += f'<m:sty m:val="{sty}"/>'
        pr = f"<m:rPr>{pr}</m:rPr>" if pr else ""
        return f"<m:r>{pr}{_WRPR}{_t(text)}</m:r>"

    # ---------------------------------------------------------- 原文参数（\text{…}、环境名）
    def raw_arg(self) -> str:
        """{…} 里的原文（保留空格）；没有花括号时取下一个记号。"""
        if self.peek() != "{":
            t = self.next().t
            return ESCAPED_TEXT.get(t, t.lstrip("\\") if len(t) > 2 else t)
        open_ = self.next()
        depth = 1
        while True:
            t = self.next()
            if t.t == "{":
                depth += 1
            elif t.t == "}":
                depth -= 1
                if depth == 0:
                    return self.src[open_.b:t.a]

    def text_arg(self) -> str:
        s = self.raw_arg()
        if "$" in s.replace("\\$", ""):
            raise Unsupported("文字里有公式")
        s = re.sub(r"\\(textbf|textit|emph|textrm|textnormal|mathrm)\s*\{([^{}]*)\}", r"\2", s)
        for k, v in ESCAPED_TEXT.items():
            s = s.replace(k, v)
        s = s.replace("{", "").replace("}", "")
        if "\\" in s:
            raise Unsupported("文字里有命令")
        return s

    def opt_arg(self) -> Optional[str]:
        if self.peek() != "[":
            return None
        self.next()
        body = self.seq(stop={"]"})
        self.expect("]")
        return body

    # ---------------------------------------------------------- 序列与原子
    def group(self) -> str:
        """命令的参数：{…} 或单个记号（单个数字不和后面的数字连起来，\\frac12 = 1/2）。"""
        if self.peek() == "{":
            self.next()
            body = self.seq(stop={"}"})
            self.expect("}")
            return body
        return self.atom(scripts=False, single=True)

    def seq(self, stop=frozenset()) -> str:
        out: List[str] = []
        while True:
            t = self.peek()
            if t is None or t in stop:
                break
            if t in ("\\right", "\\middle", "&", "\\\\", "\\end", "\\cr"):
                break
            if t == "}":
                raise Unsupported("多余的 }")
            out.append(self.atom())
        return "".join(out)

    def _scripts(self, base: str) -> str:
        sub = sup = None
        primes = ""
        while self.peek() in ("_", "^", "'"):
            t = self.next().t
            if t == "'":
                primes += "′"
                continue
            g = self.group()
            if t == "_":
                if sub is not None:
                    raise Unsupported("重复的下标")
                sub = g
            else:
                if sup is not None:
                    raise Unsupported("重复的上标")
                sup = g
        if primes:
            sup = self.run(primes) + (sup or "")
        if sub is not None and sup is not None:
            return f"<m:sSubSup>{_e(base)}<m:sub>{sub}</m:sub><m:sup>{sup}</m:sup></m:sSubSup>"
        if sub is not None:
            return f"<m:sSub>{_e(base)}<m:sub>{sub}</m:sub></m:sSub>"
        if sup is not None:
            return f"<m:sSup>{_e(base)}<m:sup>{sup}</m:sup></m:sSup>"
        return base

    def atom(self, scripts: bool = True, single: bool = False) -> str:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Unsupported("嵌套太深")
        try:
            tok = self.next()
            if tok.t.startswith("\\") and tok.t[1:] in NARY:
                return self._nary(NARY[tok.t[1:]])
            base = self._atom(tok.t, single)
            return self._scripts(base) if scripts else base
        finally:
            self.depth -= 1

    def _nary(self, chr_: str) -> str:
        sub = sup = ""
        while self.peek() in ("_", "^", "\\limits", "\\nolimits", "\\displaystyle"):
            t = self.next().t
            if t.startswith("\\"):
                continue
            g = self.group()
            if t == "_":
                sub = g
            else:
                sup = g
        body: List[str] = []
        while True:
            t = self.peek()
            if t is None or t in ("}", "]", "&", "\\\\", "\\right", "\\middle", "\\end", "\\cr"):
                break
            if t in RELATIONS or SYMBOLS.get(t[1:] if t.startswith("\\") else "", "") in RELATIONS:
                break
            if t in ("+", "-", ",") and body:
                break
            body.append(self.atom())
        hide = ("" if sub else '<m:subHide m:val="1"/>') + ("" if sup else '<m:supHide m:val="1"/>')
        loc = "subSup" if chr_ in INTEGRALS else "undOvr"
        return (f'<m:nary><m:naryPr><m:chr m:val="{chr_}"/><m:limLoc m:val="{loc}"/>{hide}</m:naryPr>'
                f"<m:sub>{sub}</m:sub><m:sup>{sup}</m:sup>{_e(''.join(body))}</m:nary>")

    # ---------------------------------------------------------- 环境
    def _env(self) -> str:
        name = self.raw_arg().strip()
        if name in ("equation", "equation*", "displaymath", "math"):
            body = self.seq()
            self._end(name)
            return body
        if name in ("cases", "dcases", "rcases"):
            rows = self._rows(name, cells=False)
            arr = "<m:eqArr>" + "".join(_e(r) for r in rows) + "</m:eqArr>"
            return _d("", "}", [arr]) if name == "rcases" else _d("{", "", [arr])
        if name in ("aligned", "align", "align*", "alignat", "alignat*", "alignedat", "gathered", "gather",
                    "gather*", "split", "multline", "multline*", "eqnarray", "eqnarray*"):
            if name.startswith("alignat") or name == "alignedat":
                self.raw_arg()
            rows = self._rows(name, cells=False)
            if not rows:
                raise Unsupported("空环境")
            return rows[0].replace(_ENV_AMP, "") if len(rows) == 1 else \
                "<m:eqArr>" + "".join(_e(r) for r in rows) + "</m:eqArr>"
        if name in ("matrix", "smallmatrix", "array") or name in MATRIX_BRACKETS:
            if name == "array":
                if self.peek() == "[":
                    self.raw_arg()
                self.raw_arg()
            rows = self._rows(name, cells=True)
            if not rows:
                raise Unsupported("空矩阵")
            ncol = max(len(r) for r in rows)
            mr = "".join("<m:mr>" + "".join(_e(c) for c in (r + [""] * (ncol - len(r)))) + "</m:mr>" for r in rows)
            mat = (f'<m:m><m:mPr><m:mcs><m:mc><m:mcPr><m:count m:val="{ncol}"/><m:mcJc m:val="center"/></m:mcPr></m:mc>'
                   f"</m:mcs></m:mPr>{mr}</m:m>")
            br = MATRIX_BRACKETS.get(name)
            return _d(br[0], br[1], [mat]) if br else mat
        raise Unsupported(f"环境 {name}")

    def _end(self, name: str) -> None:
        self.expect("\\end")
        if self.raw_arg().strip() != name:
            raise Unsupported("环境没有正确结束")

    def _rows(self, name: str, cells: bool):
        """读到 \\end{name}。cells=True 时每行是单元格列表；否则每行一段 XML，& 写成 Word 的对齐点。"""
        rows: List = []
        cur: List[str] = []
        while True:
            cur.append(self.seq(stop={"&", "\\\\", "\\end", "\\cr"}))
            t = self.next().t
            if t == "&":
                continue
            rows.append(cur if cells else _ENV_AMP.join(cur))
            cur = []
            if t in ("\\\\", "\\cr"):
                self._skip_row_space()
                continue
            if t == "\\end":
                if self.raw_arg().strip() != name:
                    raise Unsupported("环境没有正确结束")
                return [r for r in rows if r not in ("", [""])]
            raise Unsupported(f"多余的 {t}")

    def _skip_row_space(self) -> None:
        if self.peek() == "[":          # \\[2pt]
            while self.next().t != "]":
                pass

    # ---------------------------------------------------------- 单个记号
    def _styled(self, scr: Optional[str], sty: Optional[str]) -> str:
        self.style.append((scr, sty))
        try:
            return self.group()
        finally:
            self.style.pop()

    def _atom(self, t: str, single: bool = False) -> str:
        if t == "{":
            body = self.seq(stop={"}"})
            self.expect("}")
            return body
        if t in ("}", "&"):
            raise Unsupported(f"多余的 {t}")
        if t == "\\begin":
            return self._env()
        if not t.startswith("\\"):
            if t.isdigit():
                s = t
                while not single and self.peek() is not None and (
                        self.peek().isdigit() or (self.peek() == "." and (self.peek(1) or "").isdigit())):
                    s += self.next().t
                return self.run(s)
            if t == "~":
                return self.run(" ")
            if t in "#$^_":
                raise Unsupported(f"多余的 {t}")
            if t in "+-*/=<>()[],;:!|.?@\"'":
                return self.run({"-": "−", "*": "∗"}.get(t, t))
            return self.run(t)
        name = t[1:]
        if name in GREEK:
            return self.run(GREEK[name], sty="p" if name[0].isupper() else None)
        if name in SPACES:
            return self.run(SPACES[name]) if SPACES[name] else ""
        if name in SYMBOLS:
            return self.run(SYMBOLS[name])
        if name in IGNORE:
            return ""
        if name in ARG_IGNORE:
            if self.peek() == "*":
                self.next()
            self.raw_arg()
            return ""
        if name == "not":
            nxt = self.atom(scripts=False, single=True)
            m = re.search(r"<m:t[^>]*>([^<]*)</m:t>", nxt)
            ch = m.group(1) if m else ""
            ch = {"&lt;": "<", "&gt;": ">"}.get(ch, ch)
            return self.run(NOT.get(ch, ch + "\u0338"))
        if name in ("frac", "dfrac", "tfrac", "cfrac"):
            a = self.group()
            b = self.group()
            return f"<m:f><m:num>{a}</m:num><m:den>{b}</m:den></m:f>"
        if name in ("binom", "dbinom", "tbinom"):
            a = self.group()
            b = self.group()
            return _d("(", ")", [f'<m:f><m:fPr><m:type m:val="noBar"/></m:fPr><m:num>{a}</m:num><m:den>{b}</m:den></m:f>'])
        if name == "sqrt":
            deg = self.opt_arg()
            body = self.group()
            if deg is None:
                return f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/>{_e(body)}</m:rad>'
            return f"<m:rad><m:deg>{deg}</m:deg>{_e(body)}</m:rad>"
        if name in ACCENTS:
            body = self.group()
            return f'<m:acc><m:accPr><m:chr m:val="{ACCENTS[name]}"/></m:accPr>{_e(body)}</m:acc>'
        if name in BARS:
            body = self.group()
            return f'<m:bar><m:barPr><m:pos m:val="{BARS[name]}"/></m:barPr>{_e(body)}</m:bar>'
        if name in GROUPS:
            ch, pos = GROUPS[name]
            body = self.group()
            vj = "top" if pos == "bot" else "bot"
            g = (f'<m:groupChr><m:groupChrPr><m:chr m:val="{ch}"/><m:pos m:val="{pos}"/><m:vertJc m:val="{vj}"/>'
                 f"</m:groupChrPr>{_e(body)}</m:groupChr>")
            lim_tok = "_" if pos == "bot" else "^"
            if self.peek() == lim_tok:
                self.next()
                lim = self.group()
                tag = "limLow" if pos == "bot" else "limUpp"
                return f"<m:{tag}>{_e(g)}<m:lim>{lim}</m:lim></m:{tag}>"
            return g
        if name in TEXT_CMDS:
            return self.run(self.text_arg(), nor=True)
        if name == "operatorname":
            star = self.peek() == "*"
            if star:
                self.next()
            fn = self.run(re.sub(r"\s+", " ", self.text_arg()).strip(), sty="p")
            return self._limits(fn) if star else fn
        if name in FONTS:
            scr, sty = FONTS[name]
            if name.startswith("text"):
                return self.run(self.text_arg(), sty=sty)
            return self._styled(scr, sty)
        if name in FUNCS:
            fn = self.run(name, sty="p")
            return self._limits(fn) if name in LIMIT_FUNCS else fn
        if name == "left":
            return self._left()
        if name in ("mathrel", "mathop", "mathbin", "mathord", "mathpunct", "mathopen", "mathclose", "mathinner"):
            return self.group()
        if name in ("overset", "stackrel"):
            top = self.group()
            base = self.group()
            return f"<m:limUpp>{_e(base)}<m:lim>{top}</m:lim></m:limUpp>"
        if name == "underset":
            bot = self.group()
            base = self.group()
            return f"<m:limLow>{_e(base)}<m:lim>{bot}</m:lim></m:limLow>"
        if name == "pmod":
            arg = self.group()
            return self.run(" ") + _d("(", ")", [self.run("mod", sty="p") + self.run(" ") + arg])
        raise Unsupported(f"不认识的命令 {t}")

    def _limits(self, fn: str) -> str:
        if self.peek() == "\\limits":
            self.next()
        if self.peek() == "_":
            self.next()
            lim = self.group()
            return f"<m:limLow>{_e(fn)}<m:lim>{lim}</m:lim></m:limLow>"
        return fn

    def _delim(self) -> str:
        tok = self.next().t
        if tok not in DELIMS:
            raise Unsupported("定界符")
        return DELIMS[tok]

    def _left(self) -> str:
        open_ = self._delim()
        parts = [self.seq(stop={"\\right", "\\middle"})]
        sep = ""
        while self.peek() == "\\middle":
            self.next()
            s = self._delim()
            if sep and s != sep:
                raise Unsupported("不同的 \\middle 分隔符")
            sep = s
            parts.append(self.seq(stop={"\\right", "\\middle"}))
        self.expect("\\right")
        close = self._delim()
        return _d(open_, close, parts, sep)


def _strip_wrappers(src: str) -> str:
    s = (src or "").strip()
    for a, b in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)"), ("$", "$")):
        if s.startswith(a) and s.endswith(b) and len(s) >= len(a) + len(b):
            return s[len(a):len(s) - len(b)].strip()
    return s


def to_omml(latex: str, display: bool = False) -> Optional[str]:
    """LaTeX → ``<m:oMath>…</m:oMath>``（display 为真时外面再包居中的 ``<m:oMathPara>``）。转不了时返回 None。

    结果里用到 ``m:`` 和 ``w:`` 两个前缀，放进 Word 文档时根元素要声明这两个命名空间。"""
    src = _strip_wrappers(latex)
    if not src or len(src) > MAX_LEN:
        return None
    try:
        p = _P(src)
        rows: List[str] = []
        cur: List[str] = []
        while True:
            cur.append(p.seq())
            t = p.peek()
            if t is None:
                rows.append(_TOP_AMP.join(cur))
                break
            p.next()
            if t == "&":          # 顶层对齐点：多行时是 Word 公式数组的对齐点，单行时忽略
                continue
            if t in ("\\\\", "\\cr"):
                rows.append(_TOP_AMP.join(cur))
                cur = []
                p._skip_row_space()
                continue
            raise Unsupported(f"多余的 {t}")
        rows = [r for r in rows if r]
        if not rows:
            return None
        if len(rows) == 1:
            body = rows[0].replace(_TOP_AMP, "")
        else:
            body = "<m:eqArr>" + "".join(_e(r.replace(_TOP_AMP, _AMP)) for r in rows) + "</m:eqArr>"
        body = body.replace(_ENV_AMP, _AMP)
    except (Unsupported, IndexError, RecursionError):
        return None
    om = f"<m:oMath>{body}</m:oMath>"
    if display:
        return f'<m:oMathPara><m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>{om}</m:oMathPara>'
    return om


def text_fallback(latex: str) -> str:
    """转不了时给 Word 的纯文字：去掉 $ 等外壳，留下 LaTeX 原文。"""
    return _strip_wrappers(latex)


def wrap_fragment(xml: str) -> str:
    """把公式片段包进一个声明了 m: 和 w: 的根元素，便于单独用 XML 解析器检查。"""
    return f'<root xmlns:m="{M_NS}" xmlns:w="{W_NS}">{xml}</root>'
