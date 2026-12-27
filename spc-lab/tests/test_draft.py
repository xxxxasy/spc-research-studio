"""按规则写报告正文草稿（方法、结果、讨论）的测试；不需要 AI。"""
import base64
import io
import unittest
import zipfile

try:
    import numpy as np  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import draft, report, samples
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import ROUTES
    from spc_lab.studio.store import STORE


def insight(head, checks=(), finds=(), cautions=(), nexts=()):
    secs = []
    if checks:
        secs.append({"title": "判断依据", "items": [{"ok": ok, "text": t} for ok, t in checks]})
    if finds:
        secs.append({"title": "主要发现", "items": [{"text": t} for t in finds]})
    if cautions:
        secs.append({"title": "注意事项", "items": list(cautions)})
    if nexts:
        secs.append({"title": "下一步建议", "items": list(nexts)})
    return {"type": "insight", "headline": head, "sections": secs}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DraftTests(unittest.TestCase):
    def setUp(self):
        STORE.clear()
        samples.load_examples()
        self.d10 = next(d["id"] for d in STORE.list() if "轴径" in d["name"])

    def tearDown(self):
        STORE.clear()      # 不把示例数据留给后面的测试

    def items(self):
        return [
            {"page": "过程能力", "note": "数据来自 3 月",
             "config": {"api": "/api/stats/capability",
                        "request": {"dataset": self.d10, "column": "diameter", "lsl": 9.96, "usl": 10.04}},
             "blocks": [insight("Cpk = 0.9，能力不足", checks=[(True, "样本量足够"), (False, "数据不服从正态")],
                                finds=["过程偏向上限"], cautions=["结论只适用于这批数据"],
                                nexts=["先找偏移原因"])]},
            {"page": "可解释报警",
             "config": {"api": "/api/stats/alarm", "request": {"dataset": self.d10, "columns": ["diameter"],
                                                                 "ref_rows": 50}},
             "blocks": [insight("第 61 点报警，主要由 diameter 引起", finds=["diameter 贡献 100%"],
                                cautions=["结论只适用于这批数据"])]},
            {"page": "没有解读的一项", "note": "只有图", "blocks": [{"type": "figure"}]},
        ]

    def test_zh_sections(self):
        d = draft.build_draft(self.items(), "zh")
        self.assertEqual([s["title"] for s in d["sections"]], ["方法", "结果", "讨论与注意事项"])
        self.assertEqual(d["n_items"], 3)
        meth, res, disc = (s["text"] for s in d["sections"])
        self.assertIn("本报告共包含 3 项分析", meth)
        self.assertIn("轴径", meth)
        self.assertIn("diameter", meth)
        self.assertNotIn("对数据集", meth)
        self.assertIn("（1）过程能力：Cpk = 0.9，能力不足。过程偏向上限。数据来自 3 月。", res)
        self.assertIn("（3）没有解读的一项：只有图。", res)
        self.assertIn("未满足——数据不服从正态", disc)
        self.assertNotIn("样本量足够", disc)
        self.assertIn("过程能力：结论只适用于这批数据", disc)
        self.assertIn("先找偏移原因", disc)
        self.assertTrue(d["text"].startswith("方法\n"))

    def test_en(self):
        d = draft.build_draft(self.items(), "en")
        self.assertEqual([s["title"] for s in d["sections"]], ["Methods", "Results", "Discussion and cautions"])
        self.assertIn("3 analysis items", d["sections"][0]["text"])
        self.assertNotIn("、", d["sections"][0]["text"])
        self.assertIn("not met: 数据不服从正态", d["sections"][2]["text"])

    def test_method_sentences(self):
        cases = {
            "/api/stats/normality": {"dataset": self.d10, "column": "diameter"},
            "/api/stats/chart": {"dataset": self.d10, "chart": "xbar_r", "column": "diameter", "subgroup": "subgroup"},
            "/api/stats/forecast": {"dataset": self.d10, "column": "diameter", "model": "holt_winters", "h": 6},
            "/api/optimize": {"problem": "statistical", "chart": "ewma", "delta": 1, "arl0": 370},
            "/api/stats/gage": {"dataset": self.d10, "column": "diameter", "part": "p", "operator": "o"},
            "/api/stats/glm": {"dataset": self.d10, "column": "diameter", "factors": ["a", "b"]},
            "/api/stats/t2": {"dataset": self.d10, "columns": ["diameter", "subgroup"], "method": "pca"},
            "/api/stats/alarm": {"dataset": self.d10, "columns": ["diameter"], "ref_rows": 50},
            "/api/stats/test": {"dataset": self.d10, "test": "t_one", "column": "diameter"},
        }
        for api, req in cases.items():
            for lang in ("zh", "en"):
                s = draft.method_sentence(api, req, lang)
                self.assertTrue(s.strip(), (api, lang))
        self.assertEqual(draft.method_sentence("/api/unknown", {}, "zh").strip(), "")

    def test_errors(self):
        for bad in (None, [], "x", [1, 2]):
            with self.assertRaises(InputError):
                draft.build_draft(bad, "zh")
        with self.assertRaises(InputError):
            draft.build_draft([{"page": "p"}] * (draft.MAX_ITEMS + 1), "zh")

    def test_route(self):
        r = ROUTES["/api/report/draft"]({"items": self.items(), "lang": "en"})
        self.assertEqual(r["lang"], "en")
        with self.assertRaises(InputError):
            ROUTES["/api/report/draft"]({"items": []})

    def test_body_in_docx(self):
        body = draft.build_draft(self.items(), "zh")["text"]
        r = report.report_docx({"report": {"title": "T", "lang": "zh", "body": body,
                                           "items": [{"title": "a", "blocks": []}]}})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        doc = z.read("word/document.xml").decode()
        self.assertIn("Heading2", z.read("word/styles.xml").decode())
        self.assertIn('w:val="Heading2"', doc)
        self.assertEqual(doc.count("过程偏向上限"), 1)
        self.assertIn("讨论与注意事项", doc)


    def test_page_has_flow_and_dock(self):
        import os
        static = os.path.join(os.path.dirname(report.__file__), "static")
        html = open(os.path.join(static, "index.html"), encoding="utf-8").read()
        html += open(os.path.join(static, "boot.js"), encoding="utf-8").read()   # 启动顺序在 boot.js
        for need in ('data-tab="flow"', 'id="tab-flow"', "aidock.js", "flow.js", 'id="repBody"', "\"dockInit\"",
                     "\"flowInit\""):
            self.assertIn(need, html)
        flow = open(os.path.join(static, "flow.js"), encoding="utf-8").read()
        for api in ("/api/stats/chart", "/api/stats/capability", "/api/stats/t2", "/api/stats/glm",
                    "/api/stats/forecast", "/api/stats/alarm"):
            self.assertIn(api, flow)


if __name__ == "__main__":
    unittest.main()
