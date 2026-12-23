"""智能解读（规则版）和 AI 增强解读的测试；不联网。"""
import json
import unittest

import numpy as np

from spc_lab.studio import analysis, api, assistant, interpret
from collections import OrderedDict
from unittest import mock

from spc_lab.studio.store import STORE


def _add(values, name="x"):
    return STORE.add("测试", OrderedDict([(name, np.asarray(values, float))]), "simulated").id


def _shape(t, case):
    case.assertIn(t["level"], ("good", "warn", "bad", "info"))
    for lang in ("zh", "en"):
        d = t[lang]
        case.assertTrue(d["headline"])
        for k in ("findings", "cautions", "next", "checks"):
            case.assertIsInstance(d[k], list)
    case.assertEqual(len(t["zh"]["checks"]), len(t["en"]["checks"]))


class RuleTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(7)
        self.normal = _add(rng.normal(10, 1, 200))
        self.skewed = _add(rng.exponential(1, 200))

    def test_normality(self):
        t = analysis.normality({"dataset": self.normal, "column": "x"})["interpretation"]
        _shape(t, self)
        self.assertEqual(t["level"], "good")
        t = analysis.normality({"dataset": self.skewed, "column": "x"})["interpretation"]
        self.assertEqual(t["level"], "warn")
        self.assertTrue(any("Box-Cox" in s for s in t["zh"]["next"]))

    def test_capability_levels(self):
        good = analysis.capability({"dataset": self.normal, "column": "x", "lsl": 4, "usl": 16})["interpretation"]
        _shape(good, self)
        self.assertEqual(good["level"], "good")
        bad = analysis.capability({"dataset": self.normal, "column": "x", "lsl": 9, "usl": 11})["interpretation"]
        self.assertEqual(bad["level"], "bad")
        off = analysis.capability({"dataset": self.normal, "column": "x", "lsl": 4, "usl": 13})["interpretation"]
        self.assertTrue(any("偏离规格中心" in s for s in off["zh"]["findings"]))

    def test_hypothesis(self):
        r = analysis.hypothesis_test({"test": "t_one", "dataset": self.normal, "column": "x", "mu0": 10})
        t = r["interpretation"]
        _shape(t, self)
        self.assertIn("不能拒绝" if r["p"] >= 0.05 else "拒绝", t["zh"]["headline"])
        r = analysis.hypothesis_test({"test": "t_one", "dataset": self.normal, "column": "x", "mu0": 12})
        self.assertIn("拒绝原假设", r["interpretation"]["zh"]["headline"])
        self.assertIn("Reject", r["interpretation"]["en"]["headline"])
        r = analysis.hypothesis_test({"test": "prop_one", "summary": {"k": 7, "n": 40}, "p0": 0.1})
        _shape(r["interpretation"], self)

    def test_arl_rules(self):
        res = {"tau": 1, "target_arl0": 370, "results": [
            {"name": "A", "arl0": 368, "arl0_mcse": 5, "status": "ok",
             "oc": [{"delta": 0.5, "arl": 30, "mcse": 1, "censored": 0}, {"delta": 2, "arl": 3, "mcse": 0.1, "censored": 0}]},
            {"name": "B", "arl0": 300, "arl0_mcse": 5, "status": "off_target",
             "oc": [{"delta": 0.5, "arl": 60, "mcse": 1, "censored": 0}, {"delta": 2, "arl": 2.0, "mcse": 0.05, "censored": 0.1}]}]}
        t = interpret.arl_study(res)
        _shape(t, self)
        self.assertEqual(t["level"], "warn")
        self.assertTrue(any("B" in s for s in t["zh"]["cautions"]))

    def test_path_rules(self):
        t = interpret.path_demo({"tau": 50, "charts": [{"name": "A", "first_alarm": 55}, {"name": "B", "first_alarm": 20},
                                                       {"name": "C", "first_alarm": None}]})
        _shape(t, self)
        self.assertIn("A", t["zh"]["headline"])
        self.assertTrue(any("误报" in s for s in t["zh"]["findings"]))


class ExplainTests(unittest.TestCase):
    def setUp(self):
        S = assistant.SETTINGS
        self.old = (assistant._transport, S.provider, S.model, dict(S._keys), dict(S._saved))
        S._keys, S._saved = {}, {}
        self.env = mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": ""})
        self.env.start()
        self.sent = []

    def tearDown(self):
        self.env.stop()
        S = assistant.SETTINGS
        assistant._transport, S.provider, S.model, S._keys, S._saved = self.old

    def test_needs_key(self):
        with self.assertRaises(api.InputError):
            assistant.explain({"kind": "normality", "result": {"p": 1}})

    def test_anthropic_explain(self):
        def fake(url, headers, body, timeout):
            self.sent.append(body)
            return {"content": [{"type": "text", "text": "结论：正态。"}], "stop_reason": "end_turn"}
        assistant._transport = fake
        S = assistant.SETTINGS
        S.provider, S.model, S._keys = "anthropic", "m", {"anthropic": "k-test"}
        r = assistant.explain({"kind": "capability", "lang": "zh",
                               "result": {"n": 5, "histogram": list(range(500)), "interpretation": {"zh": {"headline": "h"}}}})
        self.assertEqual(r["text"], "结论：正态。")
        body = self.sent[0]
        self.assertNotIn("tools", body)
        txt = body["messages"][0]["content"]
        self.assertIn("rule_based", txt)
        self.assertNotIn("histogram", txt)

    def test_bad_kind(self):
        with self.assertRaises(api.InputError):
            assistant.explain({"kind": "rm", "result": {}})


if __name__ == "__main__":
    unittest.main()
