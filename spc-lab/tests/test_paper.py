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
        self.assertTrue({"main.tex", "refs.bib", "figures/fig-arl.svg"} <= names)
        tex = z.read("main.tex").decode("utf-8")
        bib = z.read("refs.bib").decode("utf-8")
        self.assertEqual(tex.count(r"\begin{document}"), 1)
        self.assertTrue(tex.rstrip().endswith(r"\end{document}"))
        for env in set(re.findall(r"\\begin\{(\w+\*?)\}", tex)):
            self.assertEqual(tex.count("\\begin{" + env + "}"), tex.count("\\end{" + env + "}"), env)
        for pkg in ("booktabs", "amsmath", "graphicx"):
            self.assertIn(pkg, tex)
        self.assertIn(r"\documentclass[11pt]{article}", tex)
        self.assertIn(r"\cite{smith2020}", tex)
        self.assertIn(r"\cite{lee2018}", tex)
        self.assertIn(r"\cite{wang2021}", tex)
        self.assertNotIn("ghost1999", tex)
        self.assertTrue(any("ghost1999" in w for w in r["warnings"]))
        cited = set(re.findall(r"\\cite\{([^}]*)\}", tex))
        keys = {k for c in cited for k in c.split(",")}
        for k in keys:
            self.assertIn("@article{" + k + ",", bib)
        self.assertEqual(len(re.findall(r"@article\{", bib)), 3)
        self.assertIn(r"\begin{align}", tex)                  # 多行公式用 align
        self.assertIn(r"\textbf{27.9 (1.3)}", tex)
        self.assertIn(r"SPC 论文 \& 测试\_1", tex)
        self.assertIn(r"$x_t \sim N(0,1)$", tex)               # 行内公式原样保留
        self.assertIn(r"\includesvg", tex)                     # 没有位图时用 svg 宏包
        self.assertIn(r"\bibliography{refs}", tex)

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
        self.assertIn(r"\includegraphics[width=0.9\linewidth]{figures/fig-arl}", tex)
        self.assertNotIn(r"\usepackage{svg}", tex)

    def test_markdown_and_docx(self):
        self.cards()
        r = paper_api.export_api({"paper": self.make(), "format": "markdown"})
        md = r["text"]
        self.assertIn("EWMA 很常用 [1]", md)      # ghost1999 被拿掉
        self.assertIn("[1] Smith, John; Doe, Jane", md)
        self.assertIn("![图 1", md)
        self.assertIn("| δ | EWMA |", md)
        r = paper_api.export_api({"paper": self.make(), "format": "docx"})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        doc = z.read("word/document.xml").decode("utf-8")
        self.assertIn("表 1", doc)
        self.assertIn("参考文献", doc)
        self.assertTrue(any("PNG" in w for w in r["warnings"]))
        with self.assertRaises(InputError):
            paper_api.export_api({"paper": self.make(), "format": "pdf"})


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
        self.assertIn(r"\cite{smith2020}", r["latex"])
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
