"""论文导出、文献核查和有文献依据的写引言。每个测试用临时的 SPC_LAB_HOME；所有联网（arXiv、Crossref、OpenAlex、
Semantic Scholar、AI 接口）都用假的 urllib / 传输函数代替，不会真的联网。"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "spc_lab" / "studio" / "static"

if HAVE_NUMPY:
    from spc_lab.studio import assistant as A
    from spc_lab.studio import intro, litcheck, notebook, paper, paper_api
    from spc_lab.studio.api import InputError

BIB = """@article{a, title={Adaptive EWMA control charts for small shifts}, author={Smith, John and Doe, Jane}, year={2020},
journal={Technometrics}, doi={10.1080/00401706.2020.1}}
@article{b, title={A CUSUM chart for autocorrelated processes}, author={Lee, Kim}, year={2018}, journal={JQT},
doi={10.1080/00224065.2018.2}}
@article{c, title={Interpretable multivariate monitoring}, author={Wang, Li}, year={2021}, journal={IISE Trans}}
"""
SVG = '<svg viewBox="0 0 200 100" width="200" height="100"><rect x="1" y="1" width="50" height="20" fill="#336"/><script>alert(1)</script></svg>'


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        env["SPC_LAB_HOME"] = self.tmp
        self._env = mock.patch.dict(os.environ, env, clear=True)
        self._env.start()
        A.SETTINGS.__init__()

    def tearDown(self):
        self._env.stop()
        A.SETTINGS.__init__()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cards(self):
        notebook.import_refs_api({"text": BIB, "fmt": "bibtex"})
        return {c["cite_key"]: c for c in notebook.paper_cards()}


# ====================================================================== 保存与编号
class PersistenceTests(Home):
    def test_roundtrip_and_atomic_file(self):
        r = paper_api.save_api({"paper": {"title": "我的论文", "lang": "zh"}})
        p = r["paper"]
        self.assertRegex(p["id"], r"^p-[0-9a-f]+$")
        self.assertEqual([c["key"] for c in p["chapters"]], paper.CHAPTER_KEYS)
        self.assertEqual(p["chapters"][1]["title"], "引言")
        p["chapters"][1]["blocks"] = [{"type": "paragraph", "text": "第一段"},
                                     {"type": "figure", "caption": "图题", "svg": SVG},
                                     {"type": "table", "caption": "表题", "headers": ["a", "b"], "rows": [["1", "2"]]}]
        p2 = paper_api.save_api({"paper": p})["paper"]
        f = Path(self.tmp) / "papers" / f"{p['id']}.json"
        self.assertTrue(f.exists())
        self.assertEqual(list(f.parent.glob("*.tmp")), [])
        got = paper_api.get_api({"id": p["id"]})["paper"]
        self.assertEqual(got["chapters"][1]["blocks"][0]["text"], "第一段")
        fig = got["chapters"][1]["blocks"][1]
        self.assertEqual(fig["key"], "fig:intro-1")          # 保存时补齐编号键
        self.assertNotIn("<script", fig["svg"])                # 脚本被去掉
        self.assertEqual(got["created"], p2["created"])
        self.assertEqual([x["id"] for x in paper_api.list_api({})["papers"]], [p["id"]])
        self.assertTrue(paper_api.delete_api({"id": p["id"]})["deleted"])
        self.assertFalse(f.exists())
        with self.assertRaises(InputError):
            paper_api.get_api({"id": p["id"]})

    def test_bad_ids_and_input(self):
        for bad in ("../x", "p-zz", "", None, "p-1234"):
            with self.assertRaises(InputError):
                paper_api.get_api({"id": bad})
        with self.assertRaises(InputError):
            paper_api.save_api({"paper": {"chapters": [{"key": "intro", "blocks": [{"type": "script"}]}]}})
        with self.assertRaises(InputError):
            paper_api.save_api({"paper": {"chapters": [{"key": "intro", "blocks": [{"type": "figure", "svg": "<html>"}]}]}})
        with self.assertRaises(InputError):
            paper_api.save_api({"paper": {"chapters": [{"key": "intro", "blocks": [{"type": "table", "key": "fig:x"}]}]}})

    def test_numbering_and_cross_references(self):
        p = paper.empty_paper("t")
        intro_, method, sim = p["chapters"][1], p["chapters"][2], p["chapters"][3]
        intro_["blocks"] = [{"type": "paragraph", "text": "见 [[fig:b]]、[[tab:t1]]、[[eq:e1]] 和 [[fig:nope]]。"}]
        method["blocks"] = [{"type": "equation", "key": "eq:e1", "latex": "a=b"},
                            {"type": "figure", "key": "fig:a", "svg": SVG, "caption": "A"}]
        sim["blocks"] = [{"type": "figure", "key": "fig:b", "svg": SVG, "caption": "B"},
                         {"type": "table", "key": "tab:t1", "caption": "T", "headers": ["x"], "rows": [["1"]]},
                         {"type": "figure", "key": "fig:b", "svg": SVG, "caption": "dup"}]
        clean, notes = paper.clean_paper(p)
        self.assertTrue(any("fig:b" in n for n in notes))       # 重复的键被改名
        n = paper.numbering(clean)
        self.assertEqual(n["labels"]["fig:a"]["number"], 1)
        self.assertEqual(n["labels"]["fig:b"]["number"], 2)
        self.assertEqual(n["labels"]["fig:b-2"]["number"], 3)
        self.assertEqual(n["labels"]["tab:t1"]["number"], 1)
        self.assertEqual(n["labels"]["eq:e1"]["number"], 1)
        self.assertEqual(n["missing_refs"], ["fig:nope"])
        md, _, warn = paper.to_markdown(clean, {})
        self.assertIn("见 图 2、表 1、式 (1) 和 图 ??。", md)
        self.assertTrue(any("fig:nope" in w for w in warn))
        tex, _, _ = paper.to_latex(clean, {}, {})
        self.assertIn(r"图~\ref{fig:b}", tex)
        self.assertIn(r"表~\ref{tab:t1}", tex)
        self.assertIn(r"式~\eqref{eq:e1}", tex)
        self.assertIn(r"\label{fig:b-2}", tex)


# ====================================================================== 导出
class ExportTests(Home):
    def make(self):
        p = paper.empty_paper("SPC 论文 & 测试_1")
        p["chapters"][0]["blocks"] = [{"type": "paragraph", "text": "摘要 50%"}]
        p["chapters"][1]["blocks"] = [{"type": "paragraph", "text": "EWMA 很常用 [@smith2020; @ghost1999]，CUSUM 见 [@lee2018]；$x_t \\sim N(0,1)$。"},
                                     {"type": "citation", "keys": ["wang2021"]}]
        p["chapters"][2]["blocks"] = [{"type": "heading", "text": "统计量"},
                                     {"type": "equation", "key": "eq:s", "latex": "S_t = \\max(0, S_{t-1} + x_t - k)"},
                                     {"type": "equation", "key": "eq:al", "latex": "a &= b \\\\\n c &= d"}]
        p["chapters"][3]["blocks"] = [{"type": "figure", "key": "fig:arl", "svg": SVG, "caption": "ARL 曲线 δ"},
                                     {"type": "table", "key": "tab:arl", "caption": "ARL 表", "headers": ["δ", "EWMA"],
                                      "rows": [["0.5", "**27.9 (1.3)**"]], "note": "注"}]
        return p

    def test_latex_bundle_structure(self):
        self.cards()
        r = paper_api.export_api({"paper": self.make(), "format": "latex"})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        names = set(z.namelist())
        self.assertTrue({"main.tex", "refs.bib", "figures/fig-arl.svg", "README.md", "latexmkrc"} <= names)
        tex = z.read("main.tex").decode("utf-8")
        bib = z.read("refs.bib").decode("utf-8")
        self.assertIn("$pdf_mode = 5;", z.read("latexmkrc").decode())          # Overleaf / latexmk 用 XeLaTeX
        self.assertIn("XeLaTeX", z.read("README.md").decode("utf-8"))
        self.assertIn("Overleaf", z.read("README.md").decode("utf-8"))
        self.assertEqual(tex.count(r"\begin{document}"), 1)
        self.assertTrue(tex.rstrip().endswith(r"\end{document}"))
        assert_tex_structure(self, tex)
        for pkg in ("booktabs", "amsmath", "graphicx", "natbib", "hyperref", "ctex"):
            self.assertRegex(tex, r"\\usepackage(\[[^]]*\])?\{[^}]*" + pkg)
        self.assertIn(r"\documentclass[11pt,a4paper]{article}", tex)
        self.assertLess(tex.index("natbib"), tex.index("{hyperref}"))           # hyperref 最后加载
        self.assertIn(r"\citep{smith2020}", tex)
        self.assertIn(r"\citep{lee2018}", tex)
        self.assertIn(r"\citep{wang2021}", tex)
        self.assertNotIn("ghost1999", tex)
        self.assertTrue(any("ghost1999" in w for w in r["warnings"]))
        cited = set(re.findall(r"\\citep\{([^}]*)\}", tex))
        keys = {k for c in cited for k in c.split(",")}
        for k in keys:
            self.assertIn("@article{" + k + ",", bib)
        self.assertEqual(len(re.findall(r"@article\{", bib)), 3)
        self.assertIn(r"\bibliographystyle{plainnat}", tex)
        self.assertIn("\\begin{equation}\n\\begin{aligned}\na &= b", tex)     # 多行公式：一个编号的 aligned
        self.assertNotIn(r"\begin{align}", tex)
        self.assertIn(r"\textbf{27.9 (1.3)}", tex)
        self.assertIn(r"SPC 论文 \& 测试\_1", tex)
        self.assertIn(r"$x_t \sim N(0,1)$", tex)               # 行内公式原样保留
        self.assertIn(r"\IfFileExists{figures/", tex)           # 没有位图时：有同名 PDF 才用，否则占位（不用 svg 宏包）
        self.assertNotIn(r"\usepackage{svg}", tex)
        self.assertNotIn("shell-escape", tex.replace("不用 svg 宏包", ""))
        self.assertIn(r"\bibliography{refs}", tex)
        self.assertIn(r"\toprule", tex)
        self.assertIn(r"$\delta$ & EWMA \\", tex)            # 表头里的 δ 换成公式

    def test_latex_escaping_and_bad_equation(self):
        p = self.make()
        p["chapters"][1]["blocks"].append({"type": "paragraph", "text": "比例 100% & #1 ~x^2 <a> | {b} \\ end，单价 \\$5"})
        p["chapters"][2]["blocks"].append({"type": "equation", "key": "eq:bad", "latex": "\\frac{a}{b"})
        p["chapters"][2]["blocks"].append({"type": "paragraph", "text": "坏的行内公式 $x^{2$ 后面"})
        p["chapters"][3]["blocks"][1]["caption"] = "多行\n题注 50%"
        r = paper_api.export_api({"paper": p, "format": "latex"})
        tex = r["text"]
        assert_tex_structure(self, tex)
        self.assertIn(r"100\% \& \#1 \textasciitilde{}x\textasciicircum{}2 \textless{}a\textgreater{} \textbar{} \{b\}", tex)
        self.assertIn(r"单价 \$5", tex)
        self.assertIn(r"\caption{多行 题注 50\%}", tex)
        self.assertIn("% \\frac{a}{b", tex)                   # 坏公式注释掉
        self.assertTrue(any("eq:bad" in w for w in r["warnings"]))
        self.assertTrue(any("括号不配对" in w and "x^{2" in w for w in r["warnings"]))
        self.assertIn(r"\label{eq:bad}", tex)                  # 编号仍保留，交叉引用不断

    def test_latex_english_pdflatex(self):
        p = self.make()
        p["lang"] = "en"
        for ch in p["chapters"]:
            ch["title"] = dict((k, en) for k, _, en in paper.CHAPTERS)[ch["key"]]
            for b in ch["blocks"]:
                for f in ("text", "caption", "note"):
                    if isinstance(b.get(f), str):
                        b[f] = re.sub(r"[^\x00-\x7fδ]", "", b[f]) or "x"
                if b["type"] == "table":
                    b["headers"] = ["δ", "EWMA"]
        p["title"] = "Adaptive EWMA"
        p["chapters"][2]["blocks"].append({"type": "equation", "key": "eq:u", "latex": "σ = 1"})
        r = paper_api.export_api({"paper": p, "format": "latex"})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        tex = r["text"]
        assert_tex_structure(self, tex)
        self.assertNotIn("ctex", tex)
        self.assertNotIn("latexmkrc", z.namelist())
        self.assertIn(r"\usepackage[T1]{fontenc}", tex)
        self.assertIn("pdflatex", tex)
        self.assertIn(r"\sigma  = 1", tex)                     # 公式里的 Unicode 希腊字母换成命令

    def test_latex_with_raster_pdf(self):
        jpeg = base64.b64decode(
            "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////"
            "wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAA//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AN//Z")
        r = paper_api.export_api({"paper": self.make(), "format": "latex",
                                  "rasters": {"fig:arl": {"jpeg": base64.b64encode(jpeg).decode()}}})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        self.assertIn("figures/fig-arl.pdf", z.namelist())
        self.assertTrue(z.read("figures/fig-arl.pdf").startswith(b"%PDF"))
        tex = z.read("main.tex").decode("utf-8")
        self.assertIn(r"\includegraphics[width=0.9\linewidth]{figures/fig-arl.pdf}", tex)
        self.assertNotIn(r"\usepackage{svg}", tex)
        # 同时有 PNG 时优先 PNG（无损）
        r = paper_api.export_api({"paper": self.make(), "format": "latex",
                                  "rasters": {"fig:arl": {"jpeg": base64.b64encode(jpeg).decode(), "png": PNG_B64}}})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        self.assertIn("figures/fig-arl.png", z.namelist())
        self.assertNotIn("figures/fig-arl.pdf", z.namelist())
        self.assertIn(r"{figures/fig-arl.png}", z.read("main.tex").decode("utf-8"))

    def test_markdown_pandoc_bundle(self):
        self.cards()
        r = paper_api.export_api({"paper": self.make(), "format": "markdown", "rasters": {"fig:arl": {"png": PNG_B64}}})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        self.assertTrue({"paper.md", "refs.bib", "README.md", "figures/fig-arl.svg", "figures/fig-arl.png"} <= set(z.namelist()))
        md = z.read("paper.md").decode("utf-8")
        self.assertEqual(md, r["text"])
        head = md.split("---\n")[1]
        self.assertIn('title: "SPC 论文 & 测试_1"', head)
        self.assertIn("bibliography: refs.bib", head)
        self.assertIn("lang: zh-CN", head)
        self.assertIn("abstract: |\n  摘要 50%", head)
        self.assertIn("EWMA 很常用 [@smith2020]，CUSUM 见 [@lee2018]", md)     # ghost1999 被拿掉
        self.assertNotIn("ghost1999", md)
        self.assertIn("[@wang2021]", md)
        self.assertIn("$x_t \\sim N(0,1)$", md)
        self.assertIn("$$\nS_t = \\max(0, S_{t-1} + x_t - k) \\qquad (1)\n$$", md)
        self.assertIn("\\begin{aligned}", md)
        self.assertIn("![图 1  ARL 曲线 δ](figures/fig-arl.png)", md)
        self.assertIn("Table: 表 1  ARL 表", md)
        self.assertIn("| δ | EWMA |", md)
        self.assertIn("::: {#refs}", md)
        self.assertEqual(len(re.findall(r"@article\{", z.read("refs.bib").decode())), 3)
        self.assertIn("pandoc paper.md --citeproc", z.read("README.md").decode("utf-8"))

    def test_docx_template_and_native_equations(self):
        self.cards()
        r = paper_api.export_api({"paper": self.make(), "format": "docx", "rasters": {"fig:arl": {"png": PNG_B64}}})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        parts = check_docx_package(self, z)
        doc = parts["word/document.xml"]
        W, M = "{%s}" % WNS, "{%s}" % MNS
        # 公式：两个独立公式 + 一个行内公式都是 Word 原生公式，正文里不留 $…$
        self.assertEqual(len(doc.findall(f".//{M}oMathPara")), 2)
        self.assertEqual(len(doc.findall(f".//{M}oMath")), 3)
        self.assertGreaterEqual(len(doc.findall(f".//{M}sSub")), 3)
        texts = "".join(t.text or "" for t in doc.iter(f"{W}t"))
        self.assertNotIn("$", texts)
        self.assertNotIn("**", texts)
        styles_used = {e.get(f"{W}val") for e in doc.iter(f"{W}pStyle")}
        self.assertTrue({"Title", "Heading1", "Heading2", "BodyText", "Caption", "Bibliography", "AbstractHeading"} <= styles_used)
        instr = [e.get(f"{W}instr") for e in doc.iter(f"{W}fldSimple")]
        self.assertIn(" SEQ Figure \\* ARABIC ", instr)
        self.assertIn(" SEQ Table \\* ARABIC ", instr)
        self.assertEqual(sum(1 for i in instr if "SEQ Equation" in i), 2)
        self.assertIn("word/media/image1.png", z.namelist())
        self.assertEqual(len(doc.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline")), 1)
        # 参考文献：[1]…[3]，ghost1999 不在
        bibs = ["".join(t.text or "" for t in p.iter(f"{W}t")) for p in doc.iter(f"{W}p")
                if any(s.get(f"{W}val") == "Bibliography" for s in p.iter(f"{W}pStyle"))]
        self.assertEqual(len(bibs), 3)
        self.assertTrue(bibs[0].startswith("[1]\tSmith, John; Doe, Jane"))
        self.assertIn("EWMA 很常用 [1]", texts)
        self.assertNotIn("ghost1999", texts)
        # 三线表：表头加粗，样式 ThreeLineTable；公式在无边框表里
        tbl_styles = [e.get(f"{W}val") for e in doc.iter(f"{W}tblStyle")]
        self.assertEqual(tbl_styles.count("ThreeLineTable"), 1)
        self.assertEqual(tbl_styles.count("EquationTable"), 2)
        self.assertFalse(any("PNG" in w for w in r["warnings"]))
        # 没有 PNG 时留占位并提示
        r = paper_api.export_api({"paper": self.make(), "format": "docx"})
        self.assertTrue(any("PNG" in w for w in r["warnings"]))
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        check_docx_package(self, z)
        self.assertNotIn("word/media/image1.png", z.namelist())

    def test_docx_equation_fallback_and_english(self):
        p = self.make()
        p["lang"] = "en"
        p["chapters"][2]["blocks"].append({"type": "equation", "key": "eq:weird", "latex": "\\weirdmacro{x} = 1"})
        r = paper_api.export_api({"paper": p, "format": "docx"})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        parts = check_docx_package(self, z)
        doc = parts["word/document.xml"]
        texts = "".join(t.text or "" for t in doc.iter("{%s}t" % WNS))
        self.assertIn("\\weirdmacro{x} = 1", texts)                 # 转不了的按文字写入
        self.assertTrue(any("eq:weird" in w for w in r["warnings"]))
        self.assertIn('w:val="en-US"', z.read("word/styles.xml").decode())
        self.assertIn("Figure ", texts)

    def test_preview_is_html_not_pdf(self):
        self.cards()
        r = paper_api.export_api({"paper": self.make(), "format": "preview"})
        self.assertEqual(r["mime"], "text/html")
        self.assertIn("不是交付稿", r["html"])
        self.assertIn("<svg", r["html"])
        self.assertNotIn("<script", r["html"])
        self.assertIn("[1] Smith, John; Doe, Jane", r["html"])
        with self.assertRaises(InputError):
            paper_api.export_api({"paper": self.make(), "format": "pdf"})

    def test_project_files_have_all_editable_formats(self):
        self.cards()
        files, warn = paper.project_files(self.make())
        names = {n for n, _ in files}
        for need in ("latex/main.tex", "latex/refs.bib", "latex/latexmkrc", "latex/figures/fig-arl.svg",
                     "markdown/paper.md", "markdown/refs.bib", "SPC_论文_&_测试_1.docx"):
            self.assertIn(need, names)
        data = dict(files)["SPC_论文_&_测试_1.docx"]
        check_docx_package(self, zipfile.ZipFile(io.BytesIO(data)))
        self.assertTrue(any("ghost1999" in w for w in warn))

    def test_whole_project_zip_includes_paper_formats(self):
        from spc_lab.studio import projectx
        self.cards()
        p = self.make()
        r = projectx.build_zip({"project": {"format": "spc-lab-project", "extras": {"papers": [p]}}, "lang": "zh"})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        names = set(z.namelist())
        base = "paper/SPC_论文_&_测试_1"
        for need in (base + ".md", base + ".json", base + "/latex/main.tex", base + "/latex/refs.bib",
                     base + "/markdown/paper.md", base + "/SPC_论文_&_测试_1.docx"):
            self.assertIn(need, names)
        self.assertEqual(r["errors"], [])
        self.assertIn("Overleaf", z.read("README.md").decode("utf-8"))

    def test_bib_entry_escapes(self):
        e = paper.bib_entry({"title": "R&D of 100% EWMA_x {charts}", "author": "Smith, J; Doe, K", "year": 2020,
                             "venue": "J. Qual. & Tech.", "doi": "10.1/ab_c"}, "k1")
        self.assertIn("title = {{R\\&D of 100\\% EWMA\\_x charts}}", e)
        self.assertIn("author = {Smith, J and Doe, K}", e)
        self.assertIn("journal = {J. Qual. \\& Tech.}", e)
        self.assertIn("doi = {10.1/ab_c}", e)


WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MNS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
PNG_B64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def assert_tex_structure(tc, tex):
    """没有 TeX 可编译：检查结构。去掉注释后花括号配对、环境成对且次序正确、$ 成对、表格每行列数一致。"""
    body = "\n".join(re.sub(r"(?<!\\)%.*$", "", ln) for ln in tex.splitlines())
    tc.assertTrue(paper.tex_balanced(body), "花括号或环境不配对")
    stack = []
    for kind, name in re.findall(r"\\(begin|end)\{([^}]*)\}", body):
        if kind == "begin":
            stack.append(name)
        else:
            tc.assertEqual(stack.pop(), name)
    tc.assertEqual(stack, [])
    tc.assertEqual(len(re.findall(r"(?<!\\)\$", body)) % 2, 0, "$ 不成对")
    for tab in re.findall(r"\\begin\{tabular\}\{([lcr]+)\}(.*?)\\end\{tabular\}", body, re.S):
        ncol = len(tab[0])
        for row in tab[1].split("\\\\"):
            row = re.sub(r"\\(toprule|midrule|bottomrule)", "", row).strip()
            if row:
                tc.assertEqual(len(re.findall(r"(?<!\\)&", row)) + 1, ncol, row)
    for line in body.splitlines():
        tc.assertNotRegex(line, r"(?<!\\)[#](?![0-9])", line)          # 没有未转义的 #


def check_docx_package(tc, z):
    """没有 Word 可打开：检查包结构。每个 XML 部件都能解析；[Content_Types] 覆盖全部部件；关系目标都存在；
    A4 页面、页脚页码、兼容模式 15（否则 Word 把公式变成图片）、模板样式齐全。返回 {部件名: 解析后的根}。"""
    import xml.etree.ElementTree as ET
    names = set(z.namelist())
    parts = {}
    for n in names:
        if n.endswith(".xml") or n.endswith(".rels"):
            parts[n] = ET.fromstring(z.read(n))
    ct = parts["[Content_Types].xml"]
    CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
    defaults = {e.get("Extension") for e in ct.iter(CT + "Default")}
    overrides = {e.get("PartName").lstrip("/") for e in ct.iter(CT + "Override")}
    for n in names:
        if n == "[Content_Types].xml":
            continue
        tc.assertTrue(n in overrides or n.rsplit(".", 1)[-1] in defaults, n)
    for o in overrides:
        tc.assertIn(o, names)
    R = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    for rel_name in [n for n in names if n.endswith(".rels")]:
        base = rel_name.replace("_rels/", "").rsplit(".rels", 1)[0]
        folder = base.rsplit("/", 1)[0] + "/" if "/" in base else ""
        for rel in parts[rel_name].iter(R + "Relationship"):
            tc.assertIn(folder + rel.get("Target"), names, rel.get("Target"))
    W = "{%s}" % WNS
    doc = parts["word/document.xml"]
    rel_ids = {r.get("Id") for r in parts["word/_rels/document.xml.rels"].iter(R + "Relationship")}
    RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    for e in doc.iter():
        for k in (RID + "id", RID + "embed"):
            if e.get(k):
                tc.assertIn(e.get(k), rel_ids)
    sect = doc.find(f".//{W}sectPr")
    tc.assertEqual(sect.find(f"{W}pgSz").get(f"{W}w"), "11906")
    tc.assertEqual(sect.find(f"{W}pgSz").get(f"{W}h"), "16838")
    tc.assertEqual(sect.find(f"{W}pgMar").get(f"{W}left"), "1440")
    tc.assertIsNotNone(sect.find(f"{W}footerReference"))
    tc.assertIn("PAGE", parts["word/footer1.xml"].find(f".//{W}fldSimple").get(f"{W}instr"))
    compat = parts["word/settings.xml"].find(f".//{W}compatSetting")
    tc.assertEqual((compat.get(f"{W}name"), compat.get(f"{W}val")), ("compatibilityMode", "15"))
    ids = {s.get(f"{W}styleId") for s in parts["word/styles.xml"].iter(f"{W}style")}
    for need in ("Normal", "Title", "Heading1", "Heading2", "Heading3", "Caption", "TableGrid", "ThreeLineTable",
                 "Bibliography", "Footer", "Equation", "BodyText", "Abstract"):
        tc.assertIn(need, ids)
    used = {e.get(f"{W}val") for e in doc.iter() if e.tag in (f"{W}pStyle", f"{W}tblStyle")}
    tc.assertTrue(used <= ids, used - ids)
    lvl = parts["word/numbering.xml"].findall(f".//{W}lvl")
    tc.assertEqual([x.find(f"{W}lvlText").get(f"{W}val") for x in lvl], ["%1", "%1.%2", "%1.%2.%3"])
    # 每个 OMML 片段结构正确
    try:
        from tests.test_omml import check_omml_tree
    except ImportError:
        from test_omml import check_omml_tree
    for om in doc.iter("{%s}oMath" % MNS):
        check_omml_tree(tc, om)
    return parts


# ====================================================================== 自动填入
@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class AutofillTests(Home):
    @classmethod
    def setUpClass(cls):
        from spc_lab.studio import sweep
        cls.res = sweep.sweep_api({"process": {"model": "iid"}, "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}],
                                   "fault": {"type": "mean_shift"}, "precision": "fast", "seed": 4242,
                                   "method": "markov_chain", "grid": {"start": 0.5, "stop": 1.0, "step": 0.5}, "n_oc": 200})

    def test_sweep_autofill_carries_seed_provenance(self):
        r = paper_api.autofill_api({"source": "sweep", "result": self.res, "svg": SVG, "ran_at": "2026-12-14 10:00"})
        self.assertEqual(r["chapter"], "simulation")
        prov = r["provenance"]
        self.assertEqual(prov["seed"], 4242)
        self.assertEqual(prov["config_hash"], paper.config_hash(self.res["config"]))
        self.assertEqual(prov["time"], "2026-12-14 10:00")
        types = [b["type"] for b in r["blocks"]]
        self.assertIn("table", types)
        self.assertIn("figure", types)
        for b in r["blocks"]:
            if b["type"] != "heading":
                self.assertEqual(b.get("prov"), prov["id"])
        setup = r["blocks"][1]["text"]
        self.assertIn("4242", setup)
        self.assertIn(prov["config_hash"], setup)
        tab = next(b for b in r["blocks"] if b["type"] == "table")
        self.assertEqual(tab["headers"][0], "δ")
        self.assertEqual(len(tab["rows"]), 1 + len(self.res["deltas"]))   # h 一行 + 每个偏移一行
        # 放进论文、保存、导出：出处写进 LaTeX 附录
        p = paper.empty_paper("x")
        p["chapters"][3]["blocks"] = r["blocks"]
        p["provenance"] = [prov]
        saved = paper_api.save_api({"paper": p})["paper"]
        tex = paper_api.export_api({"id": saved["id"], "format": "latex"})["text"]
        self.assertIn("随机种子 4242", tex)
        self.assertIn(r"\section{可复现信息}", tex)
        self.assertIn(r"\ref{" + tab["key"] + "}", tex)

    def test_method_builtin_and_custom(self):
        r = paper_api.autofill_api({"source": "builtin", "chart": "ewma"})
        self.assertEqual(r["chapter"], "method")
        self.assertTrue(any(b["type"] == "equation" for b in r["blocks"]))
        from spc_lab.studio import method_api as M
        M.reset_for_tests()
        saved = M.save_api({"kind": "formula", "name": "我的 EWMA", "description": "测试",
                            "text": "param lam = 0.1\nz = lam*x + (1-lam)*z_prev\nstat = abs(z)/sqrt(lam/(2-lam))"})
        mid = saved.get("id") or saved.get("method", {}).get("id")
        r = paper_api.autofill_api({"source": "method", "id": mid, "calibration": {"h": 2.7, "arl0": 370.1, "seed": 9}})
        eqs = [b for b in r["blocks"] if b["type"] == "equation"]
        self.assertTrue(eqs)
        self.assertEqual(r["provenance"]["seed"], 9)
        self.assertTrue(any(b["type"] == "heading" for b in r["blocks"]))
        M.reset_for_tests()
        with self.assertRaises(InputError):
            paper_api.autofill_api({"source": "builtin", "chart": "nope"})
        with self.assertRaises(InputError):
            paper_api.autofill_api({"source": "sweep", "result": None})

    def test_health_autofill(self):
        fake = {"input": {"dataset": "d1", "name": "轴径", "columns": ["x"]},
                "metrics": {"n_rows": 100, "dim": 1, "columns": ["x"]},
                "checks": [{"key": "size", "name": {"zh": "样本量"}, "status": "ok", "value": {"zh": "100 行"}}],
                "meta": {"n": 100}, "interpretation": {"level": "warn", "zh": {"headline": "有自相关", "findings": ["r1=0.8"], "cautions": ["注意"]}},
                "advice": {"rules": [{"id": "r", "zh": {"title": "先拟合 AR 模型"}}], "plan": {"phase1": [1, 50], "phase2": [51, 100]}}}
        r = paper_api.autofill_api({"source": "health", "result": fake})
        self.assertEqual(r["chapter"], "empirical")
        text = " ".join(b.get("text", "") for b in r["blocks"])
        self.assertIn("轴径", text)
        self.assertIn("先拟合 AR 模型", text)
        self.assertIn("第 1–50 行", text)


# ====================================================================== 文献核查（假的 urllib）
ARXIV_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/2401.00001v1</id><published>2024-01-02T00:00:00Z</published>
<title>Adaptive EWMA control charts for small mean shifts</title><summary>We propose an adaptive EWMA chart for monitoring small shifts.</summary>
<author><name>A. Author</name></author><arxiv:doi>10.1080/00401706.2020.1</arxiv:doi>
<link rel="alternate" href="http://arxiv.org/abs/2401.00001v1"/></entry>
<entry><id>http://arxiv.org/abs/2402.00002v1</id><published>2024-02-02T00:00:00Z</published>
<title>Deep learning for image classification</title><summary>Unrelated.</summary>
<link rel="alternate" href="http://arxiv.org/abs/2402.00002v1"/></entry></feed>"""
CROSSREF_JSON = {"message": {"items": [
    {"DOI": "10.1080/00401706.2020.1", "title": ["Adaptive EWMA Control Charts for Small Mean Shifts"],
     "issued": {"date-parts": [[2020]]}, "container-title": ["Technometrics"], "URL": "https://doi.org/10.1080/00401706.2020.1"},
    {"DOI": "10.1/other", "title": ["CUSUM charts for autocorrelated data"], "issued": {"date-parts": [[2019]]},
     "container-title": ["JQT"], "abstract": "<jats:p>CUSUM monitoring of autocorrelated processes.</jats:p>"}]}}
OPENALEX_JSON = {"results": [{"display_name": "Self-starting EWMA monitoring", "publication_year": 2022,
                              "doi": "https://doi.org/10.5/ss", "primary_location": {"source": {"display_name": "QREI"}},
                              "abstract_inverted_index": {"EWMA": [1], "Self-starting": [0], "monitoring": [2]}}]}


class LitcheckTests(Home):
    def fake_urlopen(self, seen):
        def urlopen(req, timeout=None):
            url = req.full_url
            seen.append((url, dict(req.header_items())))
            if "export.arxiv.org" in url:
                return Resp(ARXIV_XML)
            if "api.crossref.org/works?" in url:
                return Resp(json.dumps(CROSSREF_JSON).encode())
            if "api.openalex.org" in url:
                return Resp(json.dumps(OPENALEX_JSON).encode())
            if "semanticscholar" in url:
                raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
            raise AssertionError("意外的网址 " + url)
        return urlopen

    def test_off_by_default(self):
        with mock.patch("urllib.request.urlopen") as u:
            with self.assertRaises(InputError):
                paper_api.litcheck_api({"description": "adaptive EWMA"})
            u.assert_not_called()

    def test_four_sources_one_failing(self):
        seen = []
        desc = "我们提出一种自适应指数加权移动平均控制图，用于监控小幅均值偏移。The adaptive EWMA chart secret-dataset-name."
        with mock.patch("urllib.request.urlopen", side_effect=self.fake_urlopen(seen)):
            r = paper_api.litcheck_api({"enabled": True, "description": desc, "max_results": 5})
        self.assertEqual(len(seen), 4)
        self.assertTrue(r["sources"]["arxiv"]["ok"])
        self.assertTrue(r["sources"]["crossref"]["ok"])
        self.assertTrue(r["sources"]["openalex"]["ok"])
        self.assertFalse(r["sources"]["semanticscholar"]["ok"])
        self.assertIn("429", r["sources"]["semanticscholar"]["error"])
        self.assertIn("EWMA", r["keywords"])
        # 只发送检索词：描述原文不出现在网址里，请求头不带邮箱
        for url, headers in seen:
            self.assertNotIn("%E6%88%91%E4%BB%AC", url)      # “我们”
            ua = headers.get("User-agent") or headers.get("User-Agent")
            self.assertEqual(ua, litcheck.USER_AGENT)
            self.assertNotIn("@", ua)
        titles = [x["title"] for x in r["results"]]
        # arXiv 与 Crossref 的同一篇按 DOI 合并
        same = [x for x in r["results"] if x["doi"] == "10.1080/00401706.2020.1"]
        self.assertEqual(len(same), 1)
        self.assertEqual(sorted(same[0]["sources"]), ["arxiv", "crossref"])
        self.assertEqual(titles[0], same[0]["title"])          # 最相近的排第一
        self.assertGreater(same[0]["similarity"]["score"], r["results"][-1]["similarity"]["score"])
        oa = next(x for x in r["results"] if x["sources"] == ["openalex"])
        self.assertEqual(oa["abstract"], "Self-starting EWMA monitoring")   # 倒排索引还原摘要
        self.assertEqual(oa["doi"], "10.5/ss")
        self.assertIn("检索词", r["privacy_note"])

    def test_keywords_only_and_ai_summary(self):
        seen = []
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": "sk-test-1234567890"})
        sent = []

        def transport(url, headers, body, timeout):
            sent.append(body)
            return {"content": [{"type": "text", "text": "1. 相似：都用 EWMA；不同：……"}], "stop_reason": "end_turn"}
        orig = A._transport
        A._transport = transport
        try:
            with mock.patch("urllib.request.urlopen", side_effect=self.fake_urlopen(seen)):
                r = paper_api.litcheck_api({"enabled": True, "keywords": "adaptive EWMA, small shift",
                                            "sources": ["arxiv", "crossref"], "ai": True})
        finally:
            A._transport = orig
        self.assertEqual(len(seen), 2)
        self.assertTrue(all("adaptive+EWMA" in u or "adaptive%20EWMA" in u or "adaptive" in u for u, _ in seen))
        self.assertIn("相似", r["ai_summary"])
        self.assertEqual(len(sent), 1)
        self.assertIn("Adaptive EWMA", sent[0]["messages"][0]["content"])


# ====================================================================== 写引言（假的 AI 与 Crossref）
class IntroTests(Home):
    def setUp(self):
        super().setUp()
        self.orig = A._transport

    def tearDown(self):
        A._transport = self.orig
        super().tearDown()

    def test_skeleton_without_ai(self):
        self.cards()
        with mock.patch("urllib.request.urlopen") as u:
            r = paper_api.intro_api({"outline": "1. adaptive EWMA charts for small shifts\n2. CUSUM for autocorrelated processes"})
            u.assert_not_called()
        self.assertEqual(r["mode"], "skeleton")
        self.assertEqual(r["skeleton"][0]["candidates"][0]["key"], "smith2020")
        self.assertEqual(r["skeleton"][1]["candidates"][0]["key"], "lee2018")

    def test_ai_drops_fabricated_and_bad_doi(self):
        self.cards()
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": "sk-test-1234567890"})
        sent = []
        reply = json.dumps({"paragraphs": [
            {"outline": 1, "text": "自适应 EWMA 对小偏移敏感 [@smith2020]。已有很多工作 [@fake2023; @wang2021]。"},
            {"outline": 2, "text": "自相关过程可用 CUSUM [@lee2018]，另见 \\cite{nobody2000}。"}]}, ensure_ascii=False)

        def transport(url, headers, body, timeout):
            sent.append(body)
            return {"content": [{"type": "text", "text": reply}], "stop_reason": "end_turn"}
        A._transport = transport
        cross = []

        def urlopen(req, timeout=None):
            cross.append(req.full_url)
            if req.full_url.endswith("10.1080/00401706.2020.1"):
                return Resp(json.dumps({"message": {"title": ["Adaptive EWMA control charts for small shifts"]}}).encode())
            if req.full_url.endswith("10.1080/00224065.2018.2"):   # DOI 指向别的文章
                return Resp(json.dumps({"message": {"title": ["Bayesian networks for crop yields"]}}).encode())
            raise AssertionError(req.full_url)
        with mock.patch("urllib.request.urlopen", side_effect=urlopen):
            r = paper_api.intro_api({"outline": "1. EWMA 方法\n2. 自相关", "use_ai": True})
        self.assertEqual(r["mode"], "ai")
        self.assertEqual(len(cross), 2)                          # 只查有 DOI 的两条
        self.assertTrue(all(u.startswith("https://api.crossref.org/works/10.") for u in cross))
        self.assertEqual(r["cited"], ["smith2020", "wang2021"])
        dropped = {d["key"]: d for d in r["dropped"]}
        self.assertEqual(set(dropped), {"fake2023", "lee2018", "nobody2000"})
        self.assertIn("编造", dropped["fake2023"]["reason"])
        self.assertIn("不符", dropped["lee2018"]["reason"])
        self.assertIn("CUSUM", dropped["lee2018"]["sentence"])
        md = r["markdown"]
        self.assertIn("[@smith2020]", md)
        self.assertIn("[@wang2021]", md)
        for k in ("fake2023", "lee2018", "nobody2000"):
            self.assertNotIn(k, md)
            self.assertNotIn(k, r["latex"])
            self.assertNotIn(k, r["bib"])
        self.assertIn(r"\citep{smith2020}", r["latex"])
        self.assertIn("@article{smith2020,", r["bib"])
        self.assertIn("@article{wang2021,", r["bib"])     # 没有 DOI：只核对在库里
        # 发给 AI 的只有提纲和题录摘要，不含笔记全文之外的东西
        payload = json.loads(sent[0]["messages"][0]["content"])
        self.assertEqual(set(payload), {"outline", "candidates"})
        self.assertTrue(all(set(c) <= {"key", "title", "authors", "year", "venue", "abstract_snippet", "reading_notes"}
                            for c in payload["candidates"]))

    def test_crossref_unreachable_strips_doi_items(self):
        self.cards()
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": "sk-test-1234567890"})
        A._transport = lambda *a: {"content": [{"type": "text", "text": json.dumps({"paragraphs": [{"outline": 1, "text": "x [@smith2020]."}]})}]}
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            r = paper_api.intro_api({"outline": "EWMA", "use_ai": True})
        self.assertEqual(r["cited"], [])
        self.assertIn("无法核对", r["dropped"][0]["reason"])
        self.assertNotIn("smith2020", r["markdown"])


class ObsidianTests(Home):
    def test_reader_refuses_outside_and_symlinks(self):
        vault = Path(self.tmp) / "vault"
        (vault / "lit").mkdir(parents=True)
        (vault / ".obsidian").mkdir()
        (vault / ".obsidian" / "x.md").write_text("hidden", "utf-8")
        (vault / "lit" / "@smith2020.md").write_text("---\ntitle: Smith 2020\ncitekey: smith2020\n---\n# 笔记\n自适应 EWMA 的关键是权重随误差调整。", "utf-8")
        (vault / "lit" / "doi.md").write_text("读书笔记 DOI 10.1080/00224065.2018.2 很有意思", "utf-8")
        outside = Path(self.tmp) / "secret"
        outside.mkdir()
        (outside / "s.md").write_text("SECRET", "utf-8")
        try:
            os.symlink(outside / "s.md", vault / "lit" / "link.md")
            os.symlink(outside, vault / "linkdir")
            have_links = True
        except (OSError, NotImplementedError):
            have_links = False
        r = intro.read_vault(str(vault))
        paths = sorted(n["path"] for n in r["notes"])
        self.assertEqual(paths, [os.path.join("lit", "@smith2020.md"), os.path.join("lit", "doi.md")])
        self.assertFalse(any("SECRET" in n["summary"] for n in r["notes"]))
        if have_links:
            self.assertEqual(r["skipped"]["symlink"], 2)
        for bad in ("../secret", "/etc", "lit/../../secret", ".obsidian"):
            with self.assertRaises(InputError):
                intro.read_vault(str(vault), bad)
        with self.assertRaises(InputError):
            intro.read_vault("relative/path")
        with self.assertRaises(InputError):
            intro.read_vault(str(vault / "nope"))
        # 笔记挂到卡片上（按引用键和 DOI）
        cards = list(self.cards().values())
        links = intro.link_notes(cards, r["notes"])
        self.assertIn("smith2020", links)
        self.assertIn("lee2018", links)
        self.assertNotIn("wang2021", links)


# ====================================================================== 接口与前端
class RoutesTests(unittest.TestCase):
    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_routes(self):
        self.assertEqual(set(paper_api.ROUTES), {f"/api/paper/{x}" for x in
                         ("list", "get", "save", "delete", "preview", "autofill", "export", "litcheck", "intro")})
        self.assertTrue(set(paper_api.BIG_BODY) <= set(paper_api.ROUTES))
        self.assertLessEqual(max(paper_api.BIG_BODY.values()), 30 * 1024 * 1024)
        for f in paper_api.ROUTES.values():
            self.assertTrue(callable(f))

    def test_paper_js_syntax(self):
        js = STATIC / "paper.js"
        text = js.read_text("utf-8")
        self.assertIn("window.paperInit", text)
        self.assertIn("paperBox", text)
        self.assertIn('id: "paper-style"', text)
        self.assertNotRegex(text, r"\.innerHTML\s*=\s*[^\"\s]")   # 不把任意内容写进 innerHTML
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 node")
        r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
