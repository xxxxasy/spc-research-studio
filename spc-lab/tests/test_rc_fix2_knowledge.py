"""g4-06：文献知识库“只用规则”提取时，题目不带“Title:”，编号不变成 anon-title。"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from spc_lab.studio import knowledge as K

PAPER_A = """Title: A self-starting EWMA chart for AR(1) processes
Abstract: We propose a self-starting EWMA control chart for autocorrelated AR(1) data. The in-control ARL0 = 370.
Simulation: 10000 replications; mean shifts delta = 0.5, 1, 2. Compared with CUSUM and Shewhart charts.
Conclusion: the chart detects small shifts faster."""
PAPER_B = """Title: Monitoring multivariate profiles with a PCA-based T2 chart
Authors: Jane Smith, Li Wei
Abstract: We monitor multivariate profiles using Hotelling T2 on PCA scores, with ARL0 = 200 and 5000 replications."""


class RulesTitle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": os.path.join(self.tmp, "home"),
                                                "SPC_LAB_KNOWLEDGE": os.path.join(self.tmp, "nobuiltin")})
        self.env.start()
        self.ai = mock.patch.object(K, "_ai_ready", return_value=False)
        self.ai.start()

    def tearDown(self):
        self.ai.stop()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_meta(self):
        m = K.first_page_meta(PAPER_A)
        self.assertEqual(m["title"], "A self-starting EWMA chart for AR(1) processes")
        m = K.first_page_meta(PAPER_B)
        self.assertEqual(m["title"], "Monitoring multivariate profiles with a PCA-based T2 chart")
        self.assertEqual(m["authors"], "Jane Smith, Li Wei")

    def test_cards(self):
        for t in (PAPER_A, PAPER_B):
            K.queue_add({"text": t, "use_ai": False})
        cards = []
        while True:
            r = K.queue_run({"rules_only": True})
            if not r["item"]:
                break
            self.assertEqual(r["item"]["status"], "done", r["item"].get("error"))
            cards.append(r.get("card") or {})
        titles = [c.get("title") for c in K.all_cards().values()]
        self.assertIn("A self-starting EWMA chart for AR(1) processes", titles)
        self.assertFalse(any(str(t).startswith("Title:") for t in titles), titles)
        ids = list(K.all_cards())
        self.assertFalse(any("title" in str(i) for i in ids), ids)
        self.assertTrue(any(str(i).startswith("smith") for i in ids), ids)


if __name__ == "__main__":
    unittest.main()


class ReproTitle(unittest.TestCase):
    def test_label_stripped(self):
        from spc_lab.studio import repro
        e = repro.extract_rules(["Title: A self-starting EWMA chart for AR(1) processes\nAbstract: text here."])
        self.assertEqual(e["meta"]["title"], "A self-starting EWMA chart for AR(1) processes")
