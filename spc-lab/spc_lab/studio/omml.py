"""把常见的 LaTeX 公式写成 Word 的原生公式（OMML，Office Math Markup Language）。

支持：分式 \\frac / \\dfrac / \\tfrac、上下标、希腊字母、求和 / 连乘 / 积分（带上下限）、根号 \\sqrt[n]{…}、
\\left( … \\right) 等定界符、\\hat / \\bar / \\tilde / \\dot / \\vec / \\overline、\\mathrm / \\text / \\operatorname、
\\max / \\min / \\log 等函数名、常用关系符和运算符、cases 环境、多行（\\\\，& 对齐点忽略）。
遇到不认识的命令时 to_omml 返回 None，调用方改用纯文字（LaTeX 原文）。只用标准库。
"""
from __future__ import annotations

from typing import List, Optional, Tuple
from xml.sax.saxutils import escape

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "ϕ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
SYMBOLS = {
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "sim": "∼", "simeq": "≃",
    "equiv": "≡", "propto": "∝", "times": "×", "cdot": "⋅", "pm": "±", "mp": "∓", "div": "÷", "infty": "∞",
    "in": "∈", "notin": "∉", "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐", "leftrightarrow": "↔", "iff": "⇔", "mapsto": "↦",
    "ldots": "…", "cdots": "⋯", "dots": "…", "vdots": "⋮", "ddots": "⋱", "partial": "∂", "nabla": "∇", "forall": "∀",
    "exists": "∃", "neg": "¬", "land": "∧", "lor": "∨", "ell": "ℓ", "circ": "∘", "ast": "∗", "star": "⋆",
    "prime": "′", "mid": "∣", "vert": "|", "Vert": "‖", "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋",
    "lceil": "⌈", "rceil": "⌉", "{": "{", "}": "}", "%": "%", "$": "$", "&": "&", "#": "#", "_": "_",
    "ll": "≪", "gg": "≫", "perp": "⊥", "emptyset": "∅", "top": "⊤", "intercal": "⊺",
}
SPACES = {",": " ", ";": " ", ":": " ", "!": "", " ": " ", "quad": " ", "qquad": "  "}
NARY = {"sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂", "coprod": "∐"}
FUNCS = {"max", "min", "log", "ln", "exp", "sin", "cos", "tan", "sup", "inf", "lim", "arg", "det", "Pr", "var",
         "Var", "Cov", "cov", "E", "sgn", "argmax", "argmin", "limsup", "liminf", "tr", "diag", "rank", "sinh", "cosh",
         "tanh", "arcsin", "arccos", "arctan", "deg", "dim", "ker", "gcd", "mod"}
LIMIT_FUNCS = {"max", "min", "sup", "inf", "lim", "argmax", "argmin", "limsup", "liminf"}
ACCENTS = {"hat": "̂", "widehat": "̂", "tilde": "̃", "widetilde": "̃", "dot": "̇",
           "ddot": "̈", "vec": "⃗", "check": "̌", "breve": "̆", "acute": "́", "grave": "̀"}
BARS = {"bar": "top", "overline": "top", "underline": "bot"}
FONTS = {"mathrm": "p", "textrm": "p", "operatorname": "p", "mathbf": "b", "boldsymbol": "bi", "bm": "bi",
         "mathit": "i", "mathcal": "p", "mathbb": "p", "mathsf": "p", "mathtt": "p"}
TEXT_CMDS = {"text", "textit", "textbf", "mbox", "hbox"}
DELIMS = {"(": "(", ")": ")", "[": "[", "]": "]", "\\{": "{", "\\}": "}", "|": "|", "\\|": "‖", ".": "",
          "\\langle": "⟨", "\\rangle": "⟩", "\\lvert": "|", "\\rvert": "|", "\\lVert": "‖", "\\rVert": "‖",
          "\\lfloor": "⌊", "\\rfloor": "⌋", "\\lceil": "⌈", "\\rceil": "⌉", "\\vert": "|", "\\Vert": "‖"}
RELATIONS = set("=<>") | {"≤", "≥", "≠", "≈", "∼", "≡", "→", "⇒", "∝", "≃", "∈"}
IGNORE = {"displaystyle", "textstyle", "scriptstyle", "limits", "nolimits", "left.", "right.", "big", "Big", "bigg",
          "Bigg", "bigl", "bigr", "Bigl", "Bigr", "nonumber", "notag", "label"}
BBB = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "E": "𝔼", "P": "ℙ"}


class Unsupported(ValueError):
    pass


# ====================================================================== 词法
def tokenize(s: str) -> List[str]:
    out: List[str] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            if i + 1 < n and s[i + 1].isalpha():
                j = i + 1
                while j < n and s[j].isalpha():
                    j += 1
                out.append(s[i:j])
                i = j
            elif i + 1 < n:
                out.append(s[i:i + 2])
                i += 2
            else:
                raise Unsupported("末尾的反斜杠")
        elif c.isspace():
            i += 1
        elif c == "%":
            while i < n and s[i] != "\n":
                i += 1
        else:
            out.append(c)
            i += 1
    return out


# ====================================================================== XML 构件
def _t(text: str) -> str:
    return f'<m:t xml:space="preserve">{escape(text)}</m:t>' if text != text.strip() else f"<m:t>{escape(text)}</m:t>"


def run(text: str, sty: Optional[str] = None, nor: bool = False) -> str:
    if text == "":
        return ""
    pr = ""
    if nor:
        pr = "<m:rPr><m:nor/></m:rPr>"
    elif sty:
        pr = f'<m:rPr><m:sty m:val="{sty}"/></m:rPr>'
    return f"<m:r>{pr}{_t(text)}</m:r>"


def _e(x: str) -> str:
    return f"<m:e>{x}</m:e>"


# ====================================================================== 语法
class _P:
    def __init__(self, toks: List[str]):
        self.toks = toks
        self.i = 0

    def peek(self) -> Optional[str]:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self) -> str:
        if self.i >= len(self.toks):
            raise Unsupported("公式不完整")
        t = self.toks[self.i]
        self.i += 1
        return t

    def expect(self, t: str) -> None:
        if self.next() != t:
            raise Unsupported(f"缺少 {t}")

    # 一组：{…} 或单个记号
    def group(self) -> str:
        t = self.peek()
        if t == "{":
            self.next()
            body = self.seq(stop={"}"})
            self.expect("}")
            return body
        return self.atom(scripts=False)

    def raw_group(self) -> str:
        """{…} 里的原文（\\text 之类）。"""
        if self.peek() != "{":
            return self.next()
        self.next()
        depth, parts = 1, []
        while True:
            t = self.next()
            if t == "{":
                depth += 1
            elif t == "}":
                depth -= 1
                if depth == 0:
                    break
            parts.append(t[1:] if t in ("\\{", "\\}", "\\%", "\\$", "\\&", "\\_", "\\#") else t)
        return " ".join(parts) if any(len(p) > 1 for p in parts) else "".join(parts)

    def opt_arg(self) -> Optional[str]:
        if self.peek() != "[":
            return None
        self.next()
        body = self.seq(stop={"]"})
        self.expect("]")
        return body

    def seq(self, stop=frozenset()) -> str:
        """一串记号，直到 stop 里的记号（不消耗）。求和号的被加项取到下一个关系符为止。"""
        out: List[str] = []
        while True:
            t = self.peek()
            if t is None or t in stop:
                break
            if t in ("\\right", "&", "\\\\") and t not in stop:
                break
            if t == "\\end":
                break
            out.append(self.atom())
        return "".join(out)

    def _scripts(self, base: str) -> str:
        sub = sup = None
        while self.peek() in ("_", "^", "'"):
            t = self.next()
            if t == "'":
                sup = (sup or "") + run("′")
                continue
            g = self.group()
            if t == "_":
                if sub is not None:
                    raise Unsupported("重复的下标")
                sub = g
            else:
                if sup is not None and not sup.endswith("′</m:t></m:r>"):
                    raise Unsupported("重复的上标")
                sup = (sup or "") + g
        if sub is not None and sup is not None:
            return f"<m:sSubSup>{_e(base)}<m:sub>{sub}</m:sub><m:sup>{sup}</m:sup></m:sSubSup>"
        if sub is not None:
            return f"<m:sSub>{_e(base)}<m:sub>{sub}</m:sub></m:sSub>"
        if sup is not None:
            return f"<m:sSup>{_e(base)}<m:sup>{sup}</m:sup></m:sSup>"
        return base

    def atom(self, scripts: bool = True) -> str:
        t = self.next()
        base = self._atom(t)
        if base is None:      # 求和号等自己处理了上下标
            return self._nary_rest
        return self._scripts(base) if scripts else base

    def _nary(self, chr_: str) -> str:
        sub = sup = ""
        while self.peek() in ("_", "^", "\\limits", "\\nolimits"):
            t = self.next()
            if t in ("\\limits", "\\nolimits"):
                continue
            g = self.group()
            if t == "_":
                sub = g
            else:
                sup = g
        body: List[str] = []
        while True:
            t = self.peek()
            if t is None or t in ("}", "]", "&", "\\\\", "\\right", "\\end"):
                break
            if t in RELATIONS or SYMBOLS.get(t[1:] if t.startswith("\\") else "", "") in RELATIONS:
                break
            if t in ("+", "-") and body:
                break
            body.append(self.atom())
        hide = ("" if sub else '<m:subHide m:val="1"/>') + ("" if sup else '<m:supHide m:val="1"/>')
        loc = "subSup" if chr_ in ("∫", "∬", "∮") else "undOvr"
        return (f'<m:nary><m:naryPr><m:chr m:val="{chr_}"/><m:limLoc m:val="{loc}"/>{hide}</m:naryPr>'
                f"<m:sub>{sub}</m:sub><m:sup>{sup}</m:sup>{_e(''.join(body))}</m:nary>")

    def _env(self) -> str:
        name = self.raw_group()
        if name in ("cases", "dcases"):
            rows = self._rows(name)
            return (f'<m:d><m:dPr><m:begChr m:val="{{"/><m:endChr m:val=""/></m:dPr>'
                    f"{_e('<m:eqArr>' + ''.join(_e(r) for r in rows) + '</m:eqArr>')}</m:d>")
        if name in ("aligned", "align", "align*", "gathered", "split", "array"):
            if name == "array":
                self.raw_group()
            rows = self._rows(name)
            return "<m:eqArr>" + "".join(_e(r) for r in rows) + "</m:eqArr>"
        if name in ("matrix", "pmatrix", "bmatrix", "vmatrix", "Bmatrix"):
            rows = self._rows(name, cells=True)
            ncol = max(len(r) for r in rows) if rows else 1
            mr = "".join("<m:mr>" + "".join(_e(c) for c in (r + [""] * (ncol - len(r)))) + "</m:mr>" for r in rows)
            mat = (f'<m:m><m:mPr><m:mcs><m:mc><m:mcPr><m:count m:val="{ncol}"/><m:mcJc m:val="center"/></m:mcPr></m:mc>'
                   f"</m:mcs></m:mPr>{mr}</m:m>")
            br = {"pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "vmatrix": ("|", "|"), "Bmatrix": ("{", "}")}.get(name)
            if br:
                return f'<m:d><m:dPr><m:begChr m:val="{br[0]}"/><m:endChr m:val="{br[1]}"/></m:dPr>{_e(mat)}</m:d>'
            return mat
        raise Unsupported(f"环境 {name}")

    def _rows(self, name: str, cells: bool = False):
        rows: List = []
        cur: List[str] = []
        while True:
            body = self.seq(stop={"&", "\\\\", "\\end"})
            cur.append(body)
            t = self.next()
            if t == "&":
                continue
            rows.append(cur if cells else run(" ").join(cur) if len(cur) > 1 else cur[0])
            cur = []
            if t == "\\\\":
                continue
            if t == "\\end":
                end = self.raw_group()
                if end != name:
                    raise Unsupported("环境没有正确结束")
                return [r for r in rows if r not in ("", [""])]

    def _atom(self, t: str) -> Optional[str]:
        if t == "{":
            body = self.seq(stop={"}"})
            self.expect("}")
            return body
        if t in ("}", "]") or t == "&":
            raise Unsupported(f"多余的 {t}")
        if t == "\\begin":
            return self._env()
        if not t.startswith("\\"):
            if t.isdigit():
                s = t
                while self.peek() is not None and (self.peek().isdigit() or (self.peek() == "." and s[-1:].isdigit())):
                    s += self.next()
                return run(s)
            if t in "+-*/=<>()[],;:!|.?":
                return run({"-": "−", "*": "∗"}.get(t, t))
            return run(t)
        name = t[1:]
        if name in GREEK:
            return run(GREEK[name], sty="p" if name[0].isupper() else None)
        if name in SYMBOLS:
            return run(SYMBOLS[name])
        if name in SPACES:
            return run(SPACES[name]) if SPACES[name] else ""
        if name in IGNORE:
            if name == "label":
                self.raw_group()
            return ""
        if name in NARY:
            self._nary_rest = self._nary(NARY[name])
            return None
        if name in ("frac", "dfrac", "tfrac", "cfrac"):
            a = self.group()
            b = self.group()
            return f"<m:f><m:num>{a}</m:num><m:den>{b}</m:den></m:f>"
        if name == "binom":
            a = self.group()
            b = self.group()
            return (f'<m:d><m:dPr><m:begChr m:val="("/><m:endChr m:val=")"/></m:dPr>'
                    f'{_e(f"<m:f><m:fPr><m:type m:val=\"noBar\"/></m:fPr><m:num>{a}</m:num><m:den>{b}</m:den></m:f>")}</m:d>')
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
        if name in TEXT_CMDS:
            return run(self.raw_group(), nor=True)
        if name == "mathbb":
            s = self.raw_group()
            return run("".join(BBB.get(ch, ch) for ch in s), sty="p")
        if name in FONTS:
            if self.peek() == "{":
                s = self.raw_group()
                if all(ch.isalnum() or ch in " -" for ch in s):
                    return run(s, sty=FONTS[name])
                raise Unsupported("字体命令里有公式")
            return run(self.next().lstrip("\\"), sty=FONTS[name])
        if name in FUNCS:
            fn = run(name, sty="p")
            if name in LIMIT_FUNCS and self.peek() == "_":
                self.next()
                lim = self.group()
                return f"<m:limLow>{_e(fn)}<m:lim>{lim}</m:lim></m:limLow>"
            return fn
        if name == "left":
            open_ = self.next()
            body = self.seq(stop={"\\right"})
            self.expect("\\right")
            close = self.next()
            if open_ not in DELIMS or close not in DELIMS:
                raise Unsupported("定界符")
            return (f'<m:d><m:dPr><m:begChr m:val="{escape(DELIMS[open_])}"/><m:endChr m:val="{escape(DELIMS[close])}"/></m:dPr>'
                    f"{_e(body)}</m:d>")
        if name in ("lvert", "rvert", "lVert", "rVert", "lbrace", "rbrace"):
            return run({"lvert": "|", "rvert": "|", "lVert": "‖", "rVert": "‖", "lbrace": "{", "rbrace": "}"}[name])
        if name in ("mathrel", "mathop", "mathbin", "mathord"):
            return self.group()
        if name in ("overset", "stackrel"):
            top = self.group()
            base = self.group()
            return f'<m:limUpp>{_e(base)}<m:lim>{top}</m:lim></m:limUpp>'
        if name == "underset":
            bot = self.group()
            base = self.group()
            return f"<m:limLow>{_e(base)}<m:lim>{bot}</m:lim></m:limLow>"
        raise Unsupported(f"不认识的命令 {t}")


def to_omml(latex: str, display: bool = False) -> Optional[str]:
    """LaTeX → <m:oMath>…</m:oMath>（display 为真时外面再包 <m:oMathPara>）。转不了时返回 None。"""
    src = (latex or "").strip()
    if src.startswith("$$") and src.endswith("$$") and len(src) >= 4:
        src = src[2:-2]
    elif src.startswith("$") and src.endswith("$") and len(src) >= 2:
        src = src[1:-1]
    if not src.strip() or len(src) > 4000:
        return None
    try:
        toks = tokenize(src)
        p = _P(toks)
        rows: List[str] = []
        cur = ""
        while True:
            cur += p.seq()
            t = p.peek()
            if t is None:
                rows.append(cur)
                break
            p.next()
            if t == "&":          # 对齐点：Word 里忽略
                continue
            if t == "\\\\":
                rows.append(cur)
                cur = ""
                continue
            raise Unsupported(f"多余的 {t}")
        rows = [r for r in rows if r]
        if not rows:
            return None
        body = rows[0] if len(rows) == 1 else "<m:eqArr>" + "".join(_e(r) for r in rows) + "</m:eqArr>"
    except (Unsupported, IndexError, RecursionError):
        return None
    if not body:
        return None
    om = f"<m:oMath>{body}</m:oMath>"
    return f"<m:oMathPara>{om}</m:oMathPara>" if display else om


def text_fallback(latex: str) -> str:
    """转不了时给 Word 的纯文字：去掉 $，留下 LaTeX 原文。"""
    s = (latex or "").strip()
    while s.startswith("$") and s.endswith("$") and len(s) >= 2:
        s = s[1:-1]
    return s.strip()


def split(text: str) -> List[Tuple[bool, str]]:
    """正文按 $…$ 拆开（与 paper.split_math 相同的规则）。"""
    from .paper import split_math
    return split_math(text)
