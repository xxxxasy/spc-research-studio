"""2026-12-22 核心算法复核（findings.md）的回归测试：S1、M1–M6 与轻微问题。数字来自复核报告。"""
import math
import os
import unittest

import numpy as np

os.environ.setdefault("OMP_NUM_THREADS", "1")


class TestS1PCAEstimatedComponents(unittest.TestCase):
    """S1：估计参数模式下 PCA 的保留主成分数要与校准控制限时一致。"""

    def test_equicorrelated_default_pca_aarl0_near_target(self):
        from spc_lab.engine import estimated as E
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        proc = ProcessSpec(dim=4, corr=0.5)                     # 等相关：真实 Σ 有三重特征值，a = 1
        st = E.parse_settings({"m": 400, "n": 1, "sigma_est": "sd", "limits": "known"}, 4)
        r = E.evaluate(proc, [ChartSpec("library", method="pca", params={"stat": "spe", "use_corr": True})],
                       [0.0], 200.0, st, seed=7, precision="fast")
        res = r["results"][0]
        # 修复前：每份 Σ̂ 自动选 a = 3，AARL₀ = 2288（截尾 11%）
        self.assertLess(abs(res["ic"]["aarl"] - 200.0) / 200.0, 0.10, res["ic"]["aarl"])
        self.assertTrue(any("a = 1" in s for s in res["notes"]), res["notes"])


class TestM1OutputPrecision(unittest.TestCase):
    """M1：输出不再统一截成 6 位有效数字；显示位数按数据尺度决定。"""

    def test_individuals_large_offset_keeps_limits(self):
        from spc_lab.stats import control as C
        from spc_lab.stats import sigma as SG
        rng = np.random.default_rng(3)
        x = 125000 + rng.normal(0, 0.01, 30)
        p = C.individuals(x, rules="1")["panels"][0]
        true_ucl = x.mean() + 3 * SG.sigma_mr(x)
        # 修复前：点、UCL、LCL 都是 125000.0
        self.assertAlmostEqual(p["ucl"][0], true_ucl, delta=1e-7)
        self.assertGreater(p["ucl"][0] - p["lcl"][0], 0.03)
        self.assertGreater(len(set(p["y"])), 25)

    def test_small_spread_not_quantized(self):
        from spc_lab.stats import control as C
        from spc_lab.stats import hypothesis as H
        rng = np.random.default_rng(4)
        x = 125.0034 + rng.normal(0, 0.002, 40)
        p = C.individuals(x, rules="1")["panels"][0]
        np.testing.assert_allclose(p["y"], x, rtol=0, atol=1e-10)       # 修复前量化到 0.001（0.5σ 的台阶）
        ci = H.t_one(x, mu0=125.0)["ci"]
        lo, hi = x.mean() - 2.0227 * x.std(ddof=1) / math.sqrt(40), x.mean() + 2.0227 * x.std(ddof=1) / math.sqrt(40)
        self.assertAlmostEqual(ci[0], lo, delta=2e-6)
        self.assertAlmostEqual(ci[1], hi, delta=2e-6)

    def test_fmt_res(self):
        from spc_lab.stats._util import fmt_res
        self.assertEqual(fmt_res(125000.0034, 1e-5), "125000.0034")
        self.assertEqual(fmt_res(1234.5678, 0.05), "1234.5678")       # 普通数据与原写法一致
        self.assertEqual(fmt_res(None, 1), "—")

    def test_js_formatters(self):
        import shutil
        import subprocess
        from pathlib import Path
        if not shutil.which("node"):
            self.skipTest("没有 node")
        src = (Path(__file__).resolve().parents[1] / "spc_lab/studio/static/common.js").read_text(encoding="utf-8")
        start, end = src.index("const fmt = ("), src.index("function table(")
        code = src[start:end] + (";console.log(JSON.stringify([fmt(125000.035), fmtRes(125000.035, 0.0005), "
                                 "fmtRes(12.3456, 0.01), fmtRes(125.0034, 0.0003, 3), resOf([1, 2, 3], 100)]));")
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        import json
        self.assertEqual(json.loads(out.stdout), ["125000.035", "125000.0350", "12.3456", "125.0034", 0.02])


class TestM5DegenerateRankTests(unittest.TestCase):
    def test_mann_whitney_all_equal_readable_error(self):
        from spc_lab.stats import hypothesis as H
        from spc_lab.stats._util import StatsError
        with self.assertRaises(StatsError):            # 修复前：ZeroDivisionError（接口返回服务器错误）
            H.mann_whitney([1, 1, 1], [1, 1])

    def test_kendall_tau_b_n2(self):
        from spc_lab.stats import msa
        kt = msa.kendall_tau_b(np.array([1.0, 2.0]), np.array([1.0, 2.0]))   # 修复前：除以 0
        self.assertEqual(kt["tau"], 1.0)
        self.assertAlmostEqual(kt["var_S"], 1.0)        # n(n−1)(2n+5)/18 = 1
        self.assertIsNone(msa.kendall_tau_b(np.array([1.0]), np.array([1.0]))["tau"])


class TestL3VarTwoTiny(unittest.TestCase):
    def test_two_values_each_keeps_f_test(self):
        from spc_lab.stats import hypothesis as H
        r = H.var_two([1, 2], [3, 5])                   # 修复前：Brown–Forsythe 报错导致整个检验报错
        self.assertAlmostEqual(r["statistic"]["value"], 0.5 / 2.0)
        self.assertIsNone(r["levene"]["p"])
        self.assertIn("error", r["levene"])


class TestM2AdjustedLimitsValidation(unittest.TestCase):
    def test_shewhart_aarl_independent_validation(self):
        from spc_lab.engine import estimated as E
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        st = E.parse_settings({"m": 50, "n": 1, "sigma_est": "sd", "limits": "aarl", "eps": 0.1, "p": 0.1}, 1)
        r = E.evaluate(ProcessSpec(), [ChartSpec("shewhart")], [0.0], 370.0, st, seed=4, precision="std")["results"][0]
        v = r["validation"]
        self.assertTrue(v["independent"])
        self.assertGreaterEqual(v["n_reps"], 20000)
        # 修复前：h = 2.850 在同一批 500 份样本上 AARL₀ = 370.0，独立验证 345（−6.8%）
        self.assertLess(abs(v["aarl"] - 370.0), max(0.04 * 370.0, 3 * v["aarl_se"]), v)
        self.assertGreater(r["h"], 2.855)
        self.assertTrue(any("独立验证" in s for s in r["notes"]))

    def test_gicp_validation_reports_p_below(self):
        from spc_lab.engine import estimated as E
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        st = E.parse_settings({"m": 50, "n": 1, "sigma_est": "sd", "limits": "gicp", "eps": 0.1, "p": 0.1}, 1)
        r = E.evaluate(ProcessSpec(), [ChartSpec("shewhart")], [0.0], 370.0, st, seed=4, precision="std")["results"][0]
        self.assertLess(abs(r["validation"]["p_below"] - 0.10), 0.015)


class TestM6CalibrationValidationSize(unittest.TestCase):
    def test_mc_bisect_validation_not_smaller_than_last_round(self):
        from spc_lab.engine.calibrate import calibrate
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        c = calibrate(ProcessSpec(), ChartSpec("cusum", k=0.5), 370, method="mc_bisect", seed=3)
        self.assertGreaterEqual(c["verification"]["n"], c["n_last"])
        self.assertLessEqual(c["n_runs"], 40000)
        self.assertLess(c["arl0_se"], 3.0)               # 修复前只验证 2000 次：355.8 ± 7.6
        self.assertLess(abs(c["arl0"] - 370.0), 3 * c["arl0_se_combined"] + 1)
        self.assertIn("独立验证 ARL₀", c["note"])

    def test_robbins_monro_validation_quarter_budget(self):
        from spc_lab.engine.calibrate import calibrate
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        c = calibrate(ProcessSpec(), ChartSpec("ewma", lam=0.1), 370, method="robbins_monro", seed=3)
        self.assertGreaterEqual(c["verification"]["n"], 10000)
        self.assertLess(c["arl0_se"], 4.5)


class TestM3MLNominalARLUncertainty(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(5)
        X = rng.multivariate_normal([0, 0], [[1, .6], [.6, 1]], 1500)
        cls.ds = STORE.add("f22_m3", {"a": X[:, 0], "b": X[:, 1]}, "test")
        X2 = X[:300]
        cls.small = STORE.add("f22_m3s", {"a": X2[:, 0], "b": X2[:, 1]}, "test")

    def _call(self, **kw):
        from spc_lab.studio import ml_api
        req = {"dataset": self.ds.id, "columns": ["a", "b"], "method": "knn", "phase1": 500, "target_arl0": 370}
        req.update(kw)
        return ml_api.ml_monitor(req)

    def test_spread_reported_and_wide(self):
        r = self._call()
        sp = r["arl0_spread"]
        self.assertIsNotNone(sp)
        self.assertLess(sp["q10"], 0.6 * 370)            # 复核：真实 ARL₀ 范围 43–2532，标称 370 不可当真
        self.assertGreater(sp["q90"], 1.5 * 370)
        self.assertTrue(any("外层自助" in n for n in r["notes"]))

    def test_smoothed_chart_also_warned(self):
        r = self._call(params={"smooth": 0.2})            # 修复前 λ < 1 时没有任何提示
        self.assertTrue(any("抽不到" in n for n in r["notes"]), r["notes"])
        self.assertIsNotNone(r["arl0_spread"])

    def test_bounded_score_limit_above_sup_warned(self):
        r = self._call(dataset=self.small.id, method="isolation_forest", phase1=100, target_arl0=5000)
        self.assertLess(r["score_sup"], 1.0)
        if r["h"] >= r["score_sup"]:
            self.assertTrue(any("不会报警" in n for n in r["notes"]), r["notes"])
