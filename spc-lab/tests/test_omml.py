"""LaTeX → Word 原生公式（OMML）。没有 Word 可打开：用 XML 解析检查结构（ECMA-376 第 1 部分 22.1 节规定的子元素次序），
并核对转换后的文字。"""
import re
import unittest
import xml.etree.ElementTree as ET

from spc_lab.studio import omml

M = "{%s}" % omml.M_NS
W = "{%s}" % omml.W_NS

# 元素 → 子元素次序（正则，子元素用本地名，空格分隔）
CHILDREN = {
    "f": r"(fPr )?num den ",
    "nary": r"naryPr sub sup e ",
    "sSub": r"e sub ",
    "sSup": r"e sup ",
    "sSubSup": r"e sub sup ",
    "rad": r"(radPr )?deg e ",
    "d": r"dPr (e )+",
    "acc": r"accPr e ",
    "bar": r"barPr e ",
    "groupChr": r"groupChrPr e ",
    "limLow": r"e lim ",
    "limUpp": r"e lim ",
    "m": r"mPr (mr )+",
    "mr": r"(e )+",
    "eqArr": r"(e )+",
    "r": r"(rPr )?(w:rPr )?t ",
    "oMathPara": r"(oMathParaPr )?(oMath )+",
}


def _local(tag):
    if tag.startswith(M):
        return tag[len(M):]
    if tag.startswith(W):
        return "w:" + tag[len(W):]
    return tag


def check_omml_tree(tc, node):
    """递归检查一个 OMML 元素（ElementTree）的子元素次序；矩阵每行单元格数等于 m:count。"""
    name = _local(node.tag)
    if name in CHILDREN:
        seq = "".join(_local(c.tag) + " " for c in node)
        tc.assertRegex(seq, "^" + CHILDREN[name] + "$", f"{name}: {seq}")
    if name == "m":
        count = int(node.find(f"{M}mPr/{M}mcs/{M}mc/{M}mcPr/{M}count").get(f"{M}val"))
        for mr in node.findall(f"{M}mr"):
            tc.assertEqual(len(mr.findall(f"{M}e")), count)
    if name == "rPr":
        seq = [_local(c.tag) for c in node]
        tc.assertEqual(seq, sorted(seq, key=["lit", "nor", "scr", "sty", "brk", "aln"].index))
    for c in node:
        if not _local(c.tag).startswith("w:"):
            check_omml_tree(tc, c)


def parse(xml):
    root = ET.fromstring(omml.wrap_fragment(xml))
    return root[0]


def text(node):
    return "".join(t.text or "" for t in node.iter(f"{M}t"))


class OmmlTests(unittest.TestCase):
    def conv(self, latex, display=False):
        x = omml.to_omml(latex, display)
        self.assertIsNotNone(x, latex)
        node = parse(x)
        check_omml_tree(self, node)
        return node

    def test_fractions_and_scripts(self):
        n = self.conv(r"\frac{a+b}{c_1}")
        f = n.find(f"{M}f")
        self.assertEqual(text(f.find(f"{M}num")), "a+b")
        self.assertEqual(text(f.find(f"{M}den")), "c1")
        n = self.conv(r"\frac12")                       # 简写：两个单独的数字
        self.assertEqual(text(n.find(f".//{M}num")), "1")
        self.assertEqual(text(n.find(f".//{M}den")), "2")
        n = self.conv(r"x_i^2 + y_{t-1} + z^{n} + 3.14")
        self.assertIsNotNone(n.find(f"{M}sSubSup"))
        self.assertEqual(text(n.find(f"{M}sSub/{M}sub")), "t−1")      # 减号写成 U+2212
        self.assertIn("3.14", [t.text for t in n.iter(f"{M}t")])        # 小数连成一段
        n = self.conv(r"f'(x) + g''")
        self.assertEqual(text(n.find(f"{M}sSup/{M}sup")), "′")

    def test_greek_symbols_and_functions(self):
        n = self.conv(r"\alpha \le \beta \cdot \Sigma \ne \infty, \quad \max(0, x) \log y")
        s = text(n)
        for ch in "α≤β⋅Σ≠∞":
            self.assertIn(ch, s)
        self.assertIn("max", s)
        upright = [r for r in n.iter(f"{M}r") if r.find(f"{M}rPr/{M}sty") is not None]
        self.assertTrue(any(text(r) == "max" and r.find(f"{M}rPr/{M}sty").get(f"{M}val") == "p" for r in upright))
        self.assertTrue(any(text(r) == "Σ" for r in upright))           # 大写希腊字母正体

    def test_nary_with_limits(self):
        n = self.conv(r"\sum_{i=1}^{n} x_i + \int_0^1 f(t)\,dt = \prod\limits_{j} a_j")
        naries = n.findall(f"{M}nary")
        self.assertEqual(len(naries), 3)
        chr_ = [x.find(f"{M}naryPr/{M}chr").get(f"{M}val") for x in naries]
        self.assertEqual(chr_, ["∑", "∫", "∏"])
        self.assertEqual(text(naries[0].find(f"{M}sub")), "i=1")
        self.assertEqual(text(naries[0].find(f"{M}sup")), "n")
        self.assertEqual(text(naries[0].find(f"{M}e")), "xi")           # 被加项到 + 为止
        self.assertEqual(naries[1].find(f"{M}naryPr/{M}limLoc").get(f"{M}val"), "subSup")
        self.assertIsNotNone(naries[2].find(f"{M}naryPr/{M}supHide"))   # 没有上限就隐藏

    def test_roots_accents_bars(self):
        n = self.conv(r"\sqrt{x} + \sqrt[3]{y} + \hat{\mu}_0 + \bar x + \tilde{\sigma} + \overline{AB} + \vec{v} + \dot{x}")
        rads = n.findall(f"{M}rad")
        self.assertIsNotNone(rads[0].find(f"{M}radPr/{M}degHide"))
        self.assertEqual(text(rads[1].find(f"{M}deg")), "3")
        accs = [a.find(f"{M}accPr/{M}chr").get(f"{M}val") for a in n.iter(f"{M}acc")]
        self.assertEqual(accs, ["̂", "̃", "⃗", "̇"])
        self.assertEqual(len(list(n.iter(f"{M}bar"))), 2)
        sub = n.find(f"{M}sSub")                                         # \hat{\mu}_0：带帽子的 μ 再加下标
        self.assertIsNotNone(sub.find(f"{M}e/{M}acc"))

    def test_delimiters(self):
        n = self.conv(r"\left( \frac{a}{b} \right) + \left[ x \right] + \left\{ x \middle| x>0 \right\} + \left. y \right|")
        ds = n.findall(f"{M}d")
        self.assertEqual(len(ds), 4)
        pr = lambda d, k: d.find(f"{M}dPr/{M}{k}").get(f"{M}val")
        self.assertEqual((pr(ds[0], "begChr"), pr(ds[0], "endChr")), ("(", ")"))
        self.assertEqual((pr(ds[1], "begChr"), pr(ds[1], "endChr")), ("[", "]"))
        self.assertEqual((pr(ds[2], "begChr"), pr(ds[2], "sepChr"), pr(ds[2], "endChr")), ("{", "|", "}"))
        self.assertEqual(len(ds[2].findall(f"{M}e")), 2)
        self.assertEqual((pr(ds[3], "begChr"), pr(ds[3], "endChr")), ("", "|"))
        n = self.conv(r"\big( x \big) < y")                              # \big 当普通括号；< 被转义
        self.assertIn("<", text(n))

    def test_matrices_and_cases(self):
        n = self.conv(r"\begin{pmatrix} 1 & 2 & 3 \\ 4 & 5 \end{pmatrix}")
        d = n.find(f"{M}d")
        self.assertEqual(d.find(f"{M}dPr/{M}begChr").get(f"{M}val"), "(")
        m = d.find(f"{M}e/{M}m")
        self.assertEqual(len(m.findall(f"{M}mr")), 2)                     # 第二行补齐到 3 格（检查在 check_omml_tree）
        n = self.conv(r"\begin{bmatrix} a \\ b \end{bmatrix} \begin{vmatrix} a & b \\ c & d \end{vmatrix}")
        self.assertEqual([x.find(f"{M}dPr/{M}begChr").get(f"{M}val") for x in n.findall(f"{M}d")], ["[", "|"])
        n = self.conv(r"\begin{array}{cc} 1 & 0 \\ 0 & 1 \end{array}")
        self.assertIsNotNone(n.find(f"{M}m"))
        n = self.conv(r"S_t = \begin{cases} 1 & \text{if } x > h, \\ 0 & \text{otherwise} \end{cases}")
        arr = n.find(f".//{M}eqArr")
        self.assertEqual(len(arr.findall(f"{M}e")), 2)
        self.assertIn("&", text(arr.findall(f"{M}e")[0]))                # & 是 Word 公式数组的对齐点
        nor = [r for r in n.iter(f"{M}r") if r.find(f"{M}rPr/{M}nor") is not None]
        self.assertEqual([text(r) for r in nor], ["if ", "otherwise"])   # \text 保留空格
        self.assertEqual(nor[0].find(f"{M}t").get("{http://www.w3.org/XML/1998/namespace}space"), "preserve")

    def test_aligned_and_top_level_rows(self):
        n = self.conv(r"a &= b + c \\ &= d", display=True)
        self.assertEqual(n.tag, f"{M}oMathPara")
        arr = n.find(f"{M}oMath/{M}eqArr")
        self.assertEqual(len(arr.findall(f"{M}e")), 2)
        self.assertTrue(all("&" in text(e) for e in arr.findall(f"{M}e")))
        n = self.conv(r"\begin{aligned} x &= 1 \\[2pt] y &= 2 \end{aligned}")
        self.assertEqual(len(n.find(f"{M}eqArr").findall(f"{M}e")), 2)
        n = self.conv(r"a & = b")                                        # 单行的 & 去掉
        self.assertNotIn("&", text(n))

    def test_fonts_and_operators(self):
        n = self.conv(r"\mathbf{x}^\top \boldsymbol{\Sigma}^{-1} \mathbf{x} \in \mathbb{R}^p, \mathcal{L}, \mathrm{d}t")
        sty = {text(r): (r.find(f"{M}rPr/{M}sty").get(f"{M}val") if r.find(f"{M}rPr/{M}sty") is not None else None,
                         r.find(f"{M}rPr/{M}scr").get(f"{M}val") if r.find(f"{M}rPr/{M}scr") is not None else None)
               for r in n.iter(f"{M}r")}
        self.assertEqual(sty["x"], ("b", None))
        self.assertEqual(sty["Σ"], ("bi", None))
        self.assertEqual(sty["R"], ("p", "double-struck"))
        self.assertEqual(sty["L"], ("p", "script"))
        self.assertEqual(sty["d"], ("p", None))
        self.assertIn("⊤", text(n))
        n = self.conv(r"\operatorname*{arg\,max}_{\theta} \ell(\theta) \quad \lim_{n \to \infty} a_n \quad \operatorname{E}[X]")
        lows = n.findall(f"{M}limLow")
        self.assertEqual([text(x.find(f"{M}e")) for x in lows], ["arg max", "lim"])
        self.assertEqual(text(lows[1].find(f"{M}lim")), "n→∞")
        n = self.conv(r"x \not= y,\ a \not\in B, \binom{n}{k}, \underbrace{a+b}_{2}, \overset{d}{\to}")
        s = text(n)
        self.assertIn("≠", s)
        self.assertIn("∉", s)
        self.assertIsNotNone(n.find(f".//{M}f/{M}fPr/{M}type"))
        self.assertIsNotNone(n.find(f"{M}limLow/{M}e/{M}groupChr"))
        self.assertIsNotNone(n.find(f"{M}limUpp"))

    def test_spc_formulas_from_the_console(self):
        """控制台内置方法的公式（paper.BUILTIN_EQ）全部能转。"""
        from spc_lab.studio import paper
        for eqs in paper.BUILTIN_EQ.values():
            for e in eqs:
                self.conv(e, display=True)
        self.conv(r"\mathrm{ARL}_0 = \frac{1}{\alpha}, \quad h = L\sigma\sqrt{\frac{\lambda}{2-\lambda}\left[1-(1-\lambda)^{2t}\right]}")
        self.conv(r"T^2 = n(\bar{\mathbf{x}} - \boldsymbol{\mu}_0)^\top \mathbf{S}^{-1}(\bar{\mathbf{x}} - \boldsymbol{\mu}_0)")
        self.conv(r"\hat{\sigma} = \frac{\overline{MR}}{d_2} = \frac{1}{1.128}\cdot\frac{1}{m-1}\sum_{i=2}^{m} |x_i - x_{i-1}|")

    def test_unsupported_falls_back(self):
        for bad in (r"\weirdmacro{x}", r"\frac{a}{", r"x^", r"a}", r"\begin{tikzpicture}\end{tikzpicture}",
                    r"\left( x", r"\text{$x$}", r"x_1_2", "", "   ", "x" * 5000, "\\"):
            self.assertIsNone(omml.to_omml(bad), bad)
        self.assertIsNone(omml.to_omml("{" * 200 + "x" + "}" * 200))   # 嵌套太深也不出错
        self.assertEqual(omml.text_fallback("$\\weird{x}$"), "\\weird{x}")
        self.assertEqual(omml.text_fallback("\\[a\\]"), "a")

    def test_wrappers_and_escaping(self):
        n = self.conv("$$a<b \\& c$$")
        self.assertEqual(text(n), "a<b&c")
        x = omml.to_omml(r"a < b")
        self.assertIn("&lt;", x)
        self.assertIsNotNone(omml.to_omml(r"\[ x \]"))
        n = self.conv("σ + x")                                            # 直接写 Unicode 也行
        self.assertIn("σ", text(n))


if __name__ == "__main__":
    unittest.main()
