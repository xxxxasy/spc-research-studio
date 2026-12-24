"""多图对比与故障定位（studio/compare.py）。"""
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.studio import compare
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

FAST = {"n_cal": 600, "n_val": 600, "n_oc": 300}


class LocalizeTests(unittest.TestCase):
    def test_conditional_finds_shifted_variable_under_correlation(self):
        rng = np.random.default_rng(3)
        sig = np.array([[1, .8, .8], [.8, 1, .8], [.8, .8, 1]])
        sinv = np.linalg.inv(sig)
        right = {"conditional": 0, "marginal": 0}
        for k in range(200):
            x = rng.multivariate_normal(np.zeros(3), sig, 30)
            x[20:, 1] += 1.5
            for m in right:
                right[m] += compare.localize(x, 30, sinv, m) == 1
        # 强相关下，条件标准化比只看各变量自己更容易找对
        self.assertGreater(right["conditional"], 150)
        self.assertGreater(right["conditional"], right["marginal"])


class SimulationTests(unittest.TestCase):
    def run_sim(self, **kw):
        req = {"mode": "simulation", "process": {}, "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}],
               "fault": {"type": "mean_shift", "deltas": [0.5, 3.0]}, "target_arl0": 200, "seed": 4, **FAST}
        req.update(kw)
        return compare.compare_api(req)

    def test_univariate_ranking_and_metrics(self):
        r = self.run_sim(window=5)
        self.assertEqual(r["metric"], "arl")
        shew, ewma = r["results"]
        # 小偏移 EWMA 快，大偏移 Shewhart 快（教科书结论）
        self.assertEqual(r["best"][0]["best"], ewma["name"])
        self.assertEqual(r["best"][1]["best"], shew["name"])
        self.assertLess(ewma["oc"][0]["arl"], shew["oc"][0]["arl"])
        for x in r["results"]:
            self.assertAlmostEqual(x["arl0"] / 200, x["arl0_ratio"], places=3)
            self.assertTrue(0 <= x["p_false_in_window"] < 0.2)
            for o in x["oc"]:
                self.assertTrue(0 <= o["detect_rate"] <= 1)
        self.assertIsNone(ewma["oc"][0]["vs_best"])            # 自己是最优者
        self.assertTrue(shew["oc"][0]["vs_best"]["significant"])
        self.assertIsNone(r["localization"])
        it = r["interpretation"]
        self.assertIn("没有一张图处处最好：δ = 0.5 时", it["zh"]["headline"])
        self.assertTrue(it["en"]["headline"])

    def test_reproducible_with_seed(self):
        a, b = self.run_sim(), self.run_sim()
        self.assertEqual(a["results"], b["results"])

    def test_delayed_fault_uses_ced(self):
        r = self.run_sim(fault={"type": "mean_shift", "deltas": [1.0], "tau": 30})
        self.assertEqual(r["metric"], "ced")
        o = r["results"][0]["oc"][0]
        self.assertIsNotNone(o["ced"])
        self.assertTrue(0 <= o["p_false_before_tau"] < 0.5)

    def test_multivariate_localization(self):
        r = compare.compare_api({"mode": "simulation", "process": {"dim": 3, "corr": 0.5},
                                 "charts": [{"type": "library", "method": "mewma"}],
                                 "fault": {"type": "mean_shift", "deltas": [2.0]}, "target_arl0": 100, "seed": 5,
                                 "n_loc": 40, **FAST})
        loc = r["localization"]
        self.assertEqual(loc["true_vars"], [1])
        c = loc["by_delta"][0]["charts"][0]
        self.assertEqual(sum(c["picked"]), c["alarmed"])
        self.assertGreater(c["accuracy"], 0.7)

    def test_errors(self):
        with self.assertRaises(InputError):
            self.run_sim(fault={"type": "none", "deltas": [1]})
        with self.assertRaises(InputError):
            self.run_sim(charts=[])
        with self.assertRaises(InputError):
            compare.compare_api({"mode": "nope"})


class LabeledTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(8)
        n = 1500
        X = rng.normal(size=(n, 2))
        lab = np.zeros(n)
        cause = [""] * n
        for a, j in ((600, 0), (900, 1), (1200, 0)):
            X[a:a + 50, j] += 2.0
            lab[a:a + 50] = 1
            for i in range(a, a + 50):
                cause[i] = f"x{j + 1}"
        state = ["正常" if v == 0 else "故障" for v in lab]
        cls.ds = STORE.add("带标签", OrderedDict(x1=X[:, 0], x2=X[:, 1], y=lab, state=state, cause=cause),
                           "simulated").id

    def test_multivariate_detection_and_localization(self):
        r = compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x1", "x2"], "label": "y",
                                 "cause_column": "cause", "charts": [{"type": "library", "method": "mewma"}],
                                 "target_arl0": 200, "n_cal": 600})
        self.assertEqual(r["phase1"], 600)
        self.assertEqual(r["n_segments"], 3)
        x = r["results"][0]
        self.assertEqual(x["segments_detected"], 3)
        self.assertLess(x["mean_delay"], 20)
        self.assertLess(x["false_alarm_rate"], 0.05)   # 报警后重启，误报率应接近 1/200
        self.assertEqual(x["localization"]["checked"], 3)
        self.assertGreaterEqual(x["localization"]["accuracy"], 2 / 3)
        self.assertEqual([s["start"] for s in x["segments"]], [601, 901, 1201])
        self.assertTrue(r["interpretation"]["zh"]["headline"])

    def test_text_labels_and_empirical(self):
        r = compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x1"], "label": "state",
                                 "normal": "正常", "calibration": "empirical",
                                 "charts": [{"type": "shewhart"}, {"type": "cusum", "k": 0.5}], "target_arl0": 100})
        self.assertEqual(r["n_segments"], 3)
        self.assertEqual(r["calibration"], "empirical")
        cus = r["results"][1]
        self.assertGreaterEqual(cus["segments_detected"], 2)

    def test_errors(self):
        base = {"mode": "labeled", "dataset": self.ds, "columns": ["x1"], "label": "y", "charts": [{"type": "shewhart"}]}
        with self.assertRaises(InputError):
            compare.compare_api({**base, "label": "state"})          # 文字标签未指定正常值
        with self.assertRaises(InputError):
            compare.compare_api({**base, "phase1": 700})              # 第一阶段里有故障
        with self.assertRaises(InputError):
            compare.compare_api({**base, "columns": ["state"]})       # 非数值列
        with self.assertRaises(InputError):
            compare.compare_api({**base, "columns": ["x1", "x2"]})    # 单变量图用于多元数据

    def test_ai_tool(self):
        import json
        from spc_lab.studio import assistant as A
        self.assertIn("compare", A.EXPLAIN_KINDS)
        ok, text = A.run_tool("compare_charts", {"mode": "labeled", "dataset": self.ds, "columns": ["x1"], "label": "y",
                                                 "charts": [{"type": "shewhart"}], "n_cal": 300})
        self.assertTrue(ok, text)
        r = json.loads(text)
        self.assertNotIn("stats", r)
        self.assertIn("headline", r["interpretation"])


if __name__ == "__main__":
    unittest.main()


class LabeledCalibrationFixTests(unittest.TestCase):
    """2026-12-23 论文证据核对发现并改正：带标签实际数据的多图对比里
    A：PCA 以前拿到白化后的数据（特征值全相等，主成分拆分无意义）；B：机器学习图以前在模拟的 N(0, I) 上训练；
    C：“第一阶段经验校准”以前取逐点统计量的 1 − 1/ARL₀ 分位数，对 EWMA、CUSUM 这类有记忆的图达不到目标 ARL₀
    （独立正态、第一阶段 20 万点时 MEWMA 实际 435、MCUSUM 1725，目标 200）。"""

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(5)
        p, m = 3, 8000
        C = np.full((p, p), 0.6) + 0.4 * np.eye(p)
        X = rng.standard_normal((m + 100, p)) @ np.linalg.cholesky(C).T
        X[m:, 0] += 2.0
        lab = np.r_[np.zeros(m), np.ones(100)].astype(int)
        cls.m, cls.X = m, X
        cls.ds = STORE.add("标注校准修正", OrderedDict(x1=X[:, 0], x2=X[:, 1], x3=X[:, 2], y=lab), "simulated").id

    def run_cmp(self, charts, calib, n_cal=600):
        return compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x1", "x2", "x3"], "label": "y",
                                    "charts": charts, "target_arl0": 200, "calibration": calib, "n_cal": n_cal, "seed": 2})

    def test_pca_uses_phase1_correlation(self):
        from spc_lab.engine.process import ProcessSpec
        proc = ProcessSpec(dim=3)
        ch = compare._charts({"charts": [{"type": "library", "method": "pca"}]}, proc)[0]
        self.assertEqual(compare._chart_kind(ch), "pca")
        R = np.corrcoef(self.X[:self.m], rowvar=False)
        cs = compare._state_factory(ch, proc, "pca", R, None)(1)
        ev = np.linalg.eigvalsh(cs.lib.cov)
        self.assertGreater(ev.max() - ev.min(), 1.0)      # 相关阵 ρ≈0.6：最大特征值约 2.2，最小约 0.4
        r = self.run_cmp([{"type": "library", "method": "pca", "params": {"stat": "t2", "n_components": 1}}], "simulated")
        self.assertAlmostEqual(r["results"][0]["calibration_arl0"], 200, delta=4 * r["results"][0]["calibration_mcse"])

    def test_ml_trained_on_phase1(self):
        r = self.run_cmp([{"type": "library", "method": "knn"}], "empirical", n_cal=300)
        x = r["results"][0]
        self.assertEqual(x["ml_train_rows"], int(self.m * 2 / 3))
        self.assertEqual(x["ml_holdout_rows"], self.m - int(self.m * 2 / 3))
        self.assertEqual(x["segments_detected"], 1)

    def test_empirical_matches_simulated_for_memory_charts(self):
        charts = [{"type": "library", "method": "mewma"}, {"type": "library", "method": "mcusum"}]
        emp = self.run_cmp(charts, "empirical")["results"]
        sim = self.run_cmp(charts, "simulated")["results"]
        for e, s in zip(emp, sim):
            self.assertAlmostEqual(e["calibration_arl0"], 200, delta=4 * e["calibration_mcse"])
            self.assertLess(abs(e["h"] - s["h"]) / s["h"], 0.05, (e["name"], e["h"], s["h"]))
