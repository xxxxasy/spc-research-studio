"""报告导出（Word、单图 PDF）和项目保存与打开的测试。"""
import base64
import http.client
import io
import json
import re
import struct
import threading
import unittest
import zipfile
import zlib
from xml.dom import minidom

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from collections import OrderedDict

    from spc_lab.studio import report
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE


def make_png(w=40, h=20):
    raw = b"".join(b"\x00" + b"".join(bytes([(x * 7) % 256, 90, (y * 11) % 256]) for x in range(w)) for y in range(h))

    def ch(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))


def make_jpeg_header(w=300, h=200):
    """只含文件头和尺寸段的 JPEG（足够检查读尺寸和 PDF 结构；不需要能解码）。"""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, h, w, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def sample_report(png_b64):
    return {"title": "测试 <报告> & 复现", "author": "A", "lang": "zh", "items": [
        {"title": "控制图：有 2 点超限", "page": "质量控制图", "time": "10:00", "note": "第一段说明",
         "config": {"api": "/api/stats/chart", "request": {"chart": "xbar_r", "dataset": "d1", "seed": 7}},
         "blocks": [
             {"type": "insight", "level": "warn", "label": "需要注意", "headline": "有 2 点超出控制限",
              "sections": [{"title": "判断依据", "items": [{"ok": True, "text": "子组大小一致"},
                                                         {"ok": False, "text": "第 7 点超限 \x07"}]},
                           {"title": "下一步建议", "items": ["查找第 7 组的原因"]}]},
             {"type": "figure", "title": "Xbar 图", "png": png_b64},
             {"type": "table", "title": "估计", "headers": ["量", "值"], "rows": [["μ", "1.2"], ["σ", "0.3"]]},
             {"type": "heading", "text": "小节"}, {"type": "paragraph", "text": "一段文字"}]},
        {"title": "第二项", "page": "统计分析", "blocks": [{"type": "figure", "title": "", "png": png_b64}]},
    ]}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DocxTests(unittest.TestCase):
    def build(self, rep):
        r = report.report_docx({"report": rep})
        return r, zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))

    def test_docx_structure_and_escaping(self):
        r, z = self.build(sample_report(base64.b64encode(make_png()).decode()))
        self.assertTrue(r["filename"].endswith(".docx"))
        self.assertNotIn("<", r["filename"])
        names = z.namelist()
        for need in ("[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml",
                     "word/_rels/document.xml.rels", "docProps/core.xml", "word/media/image1.png", "word/media/image2.png"):
            self.assertIn(need, names)
        for n in names:
            if n.endswith((".xml", ".rels")):
                minidom.parseString(z.read(n))          # 每个部分都是合法 XML
        doc = z.read("word/document.xml").decode()
        self.assertIn("测试 &lt;报告&gt; &amp; 复现", doc)
        self.assertNotIn("\x07", doc)
        for text in ("有 2 点超出控制限", "✓ ", "✗ ", "图 1", "图 2", "表 1", "附录：计算设置", "xbar_r", "第一段说明"):
            self.assertIn(text, doc)
        rels = z.read("word/_rels/document.xml.rels").decode()
        self.assertEqual(len(re.findall(r"relationships/image", rels)), 2)
        self.assertEqual(z.read("word/media/image1.png")[:8], b"\x89PNG\r\n\x1a\n")
        # 图片按 16 厘米宽、保持比例
        cx, cy = map(int, re.search(r'<wp:extent cx="(\d+)" cy="(\d+)"', doc).groups())
        self.assertEqual(cx, 16 * 360000)
        self.assertAlmostEqual(cy / cx, 20 / 40, places=3)

    def test_english_and_no_appendix(self):
        rep = sample_report(base64.b64encode(make_png()).decode())
        rep.update(lang="en", appendix=False)
        _, z = self.build(rep)
        doc = z.read("word/document.xml").decode()
        self.assertIn("Figure 1", doc)
        self.assertNotIn("Appendix", doc)

    def test_long_table_is_cut(self):
        rep = {"items": [{"title": "t", "blocks": [{"type": "table", "headers": ["a"], "rows": [[str(i)] for i in range(800)]}]}]}
        _, z = self.build(rep)
        doc = z.read("word/document.xml").decode()
        self.assertIn("另有 300 行未列出", doc)

    def test_errors(self):
        with self.assertRaises(InputError):
            report.report_docx({"report": {"items": []}})
        bad = {"items": [{"title": "t", "blocks": [{"type": "figure", "png": base64.b64encode(b"GIF89a....").decode()}]}]}
        with self.assertRaises(InputError):
            report.report_docx({"report": bad})
        with self.assertRaises(InputError):
            report.report_docx({"report": {"items": [{"blocks": [{"type": "figure", "png": "@@@"}]}]}})
        with self.assertRaises(InputError):
            report.report_docx({"report": {"items": [{"title": str(i)} for i in range(report.MAX_ITEMS + 1)]}})


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class FigurePdfTests(unittest.TestCase):
    def test_pdf_structure(self):
        jpg = make_jpeg_header(600, 300)
        self.assertEqual(report.jpeg_info(jpg), (600, 300, 3))
        r = report.figure_pdf({"jpeg": base64.b64encode(jpg).decode(), "dpi": 300, "title": "图 1 Xbar"})
        self.assertEqual((r["width_pt"], r["height_pt"]), (144.0, 72.0))      # 600 点 / 300 dpi = 2 英寸
        pdf = base64.b64decode(r["base64"])
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        xref = int(re.search(rb"startxref\n(\d+)", pdf).group(1))
        self.assertTrue(pdf[xref:].startswith(b"xref"))
        offs = [int(x) for x in re.findall(rb"(\d{10}) 00000 n", pdf)]
        for i, off in enumerate(offs, 1):                                    # 交叉引用表的位置都对
            self.assertTrue(pdf[off:].startswith(f"{i} 0 obj".encode()))
        self.assertIn(b"/DCTDecode", pdf)
        self.assertIn(b"/MediaBox [0 0 144.000 72.000]", pdf)

    def test_pdf_errors(self):
        with self.assertRaises(InputError):
            report.figure_pdf({"jpeg": base64.b64encode(make_png()).decode()})
        with self.assertRaises(InputError):
            report.figure_pdf({"jpeg": base64.b64encode(make_jpeg_header()).decode(), "dpi": 5})


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ProjectTests(unittest.TestCase):
    def test_round_trip(self):
        x = np.array([1.5, np.nan, -2.0, 3.25])
        ds = STORE.add("项目测试", OrderedDict([("x", x), ("组", ["a", "", "b", "c"])]), "simulated", {"seed": 3})
        exp = report.project_export({"datasets": [ds.id]})
        self.assertEqual(len(exp["datasets"]), 1)
        d = exp["datasets"][0]
        self.assertEqual(d["columns"][0]["values"], [1.5, None, -2.0, 3.25])
        json.dumps(exp)                                                     # 能写成 JSON（NaN 变成 null）
        # 在另一台电脑上打开：本机没有这份（同一个控制台里有完全相同的一份时直接用它，见 test_rc_fix2_project）
        STORE.remove(ds.id)
        back = report.project_import(json.loads(json.dumps(exp)))
        self.assertFalse(back["errors"])
        new_id = back["mapping"][ds.id]
        self.assertNotEqual(new_id, ds.id)
        nd = STORE.get(new_id)
        np.testing.assert_array_equal(np.isnan(nd.numeric("x")), np.isnan(x))
        np.testing.assert_allclose(nd.numeric("x")[[0, 2, 3]], x[[0, 2, 3]])
        self.assertEqual(nd.text("组"), ["a", "", "b", "c"])
        self.assertEqual(nd.source, "simulated")
        self.assertTrue(nd.meta.get("from_project"))
        self.assertEqual(nd.meta.get("seed"), 3)

    def test_import_errors(self):
        with self.assertRaises(InputError):
            report.project_import({"format": "other", "version": 1})
        with self.assertRaises(InputError):
            report.project_import({"format": report.PROJECT_FORMAT, "version": 99})
        r = report.project_import({"format": report.PROJECT_FORMAT, "version": 1,
                                   "datasets": [{"id": "z", "name": "坏", "columns": [{"name": "a", "kind": "number", "values": 3}]}]})
        self.assertEqual(r["mapping"], {})
        self.assertEqual(len(r["errors"]), 1)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ReportServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def post(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("POST", path, body=json.dumps(body).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        out = r.status, json.loads(r.read())
        conn.close()
        return out

    def test_large_report_accepted_small_routes_still_limited(self):
        png = base64.b64encode(make_png(400, 300)).decode()
        rep = sample_report(png)
        rep["summary"] = "长" * 30000                                          # 请求体超过 64 KB
        st, body = self.post("/api/report/docx", {"report": rep})
        self.assertEqual(st, 200, body)
        self.assertGreater(body["bytes"], 1000)
        st, _ = self.post("/api/path", {"charts": [{"type": "shewhart"}], "pad": "x" * 70000})
        self.assertEqual(st, 413)
        st, body = self.post("/api/project/export", {})
        self.assertEqual(st, 200)
        self.assertEqual(body["format"], "spc-lab-project")

    def test_page_has_report_tab(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        for path in ("/", "/static/report.js"):
            conn.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
            r = conn.getresponse()
            body = r.read()
            self.assertEqual(r.status, 200)
            if path == "/":
                self.assertIn(b'id="tab-report"', body)
                self.assertIn(b"/static/report.js", body)
        conn.close()


if __name__ == "__main__":
    unittest.main()
