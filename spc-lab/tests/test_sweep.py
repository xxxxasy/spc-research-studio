"""ARL₀ 校准（engine/calibrate.py）与一键偏移扫描（studio/sweep.py）。"""
import math
import unittest

from spc_lab.engine.calibrate import arl_markov, calibrate, default_target, markov_unsupported
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec
from spc_lab.studio.api import InputError
from spc_lab.studio.sweep import sweep_api, sweep_csv, sweep_latex

P = ProcessSpec()
SHEW, EWMA, CUSUM = ChartSpec("shewhart"), ChartSpec("ewma", lam=0.1), ChartSpec("cusum", k=0.5)


class MarkovChainTests(unittest.TestCase):
    def test_shewhart_closed_form(self):
        self.assertAlmostEqual(arl_markov(SHEW, P, 3.0), 370.398, places=2)
        # 均值偏移 1σ：p = 1 − Φ(2) + Φ(−4)
        p = 1 - 0.5 * (1 + math.erf(2 / math.sqrt(2))) + 0.5 * (1 + math.erf(-4 / math.sqrt(2)))
        self.assertAlmostEqual(arl_markov(SHEW, P, 3.0, 1.0), 1 / p, places=6)

    def test_ewma_matches_lucas_saccucci(self):
        # Lucas & Saccucci (1990)：λ = 0.10、L = 2.814 时 ARL₀ ≈ 500，δ = 1 时 ARL ≈ 10.3
        self.assertAlmostEqual(arl_markov(EWMA, P, 2.814) / 500, 1, delta=0.01)
        self.assertAlmostEqual(arl_markov(EWMA, P, 2.814, 1.0), 10.3, delta=0.15)
        # λ = 0.10、L ≈ 2.703 时 ARL₀ ≈ 370
        self.assertAlmostEqual(arl_markov(EWMA, P, 2.703) / 370, 1, delta=0.02)

    def test_two_sided_cusum(self):
        # 两侧 CUSUM k = 0.5：h = 4.77 → ARL₀ ≈ 370，h = 5 → 465，h = 4 → 168（Montgomery 表）
        self.assertAlmostEqual(arl_markov(CUSUM, P, 4.77) / 370, 1, delta=0.05)
        self.assertAlmostEqual(arl_markov(CUSUM, P, 5.0) / 465, 1, delta=0.02)
        self.assertAlmostEqual(arl_markov(CUSUM, P, 4.0) / 168, 1, delta=0.02)

    def test_calibrate_markov_hits_target(self):
        for chart, h_ref in ((SHEW, 3.0), (EWMA, 2.70), (CUSUM, 4.77)):
            r = calibrate(P, chart, method="markov_chain")
            self.assertAlmostEqual(r["arl0"], 370, delta=1e-3)
            self.assertTrue(r["within_tolerance"])
            self.assertAlmostEqual(r["h"], h_ref, delta=0.02)

    def test_non_normal_noise(self):
        # 伽马 k = 0.5：2G ~ χ²₁，P(G > 4.5) = P(χ²₁ > 9) = 0.0026998 → ARL ≈ 370.4
        g = ProcessSpec(noise="gamma", gamma_shape=0.5)
        self.assertAlmostEqual(arl_markov(SHEW, g, (4.5 - 0.5) / math.sqrt(0.5)), 370.4, delta=0.5)
        for proc in (ProcessSpec(noise="t", df=5), ProcessSpec(noise="lognormal", lognorm_sigma=0.5)):
            self.assertAlmostEqual(calibrate(proc, EWMA, 370, method="markov_chain")["arl0"], 370, delta=1e-3)

    def test_unsupported_raises_chinese_error(self):
        self.assertIsNotNone(markov_unsupported(ProcessSpec(model="ar1", phi=0.5), EWMA))
        self.assertIsNotNone(markov_unsupported(P, ChartSpec("ewma", limits="time")))
        self.assertIsNotNone(markov_unsupported(ProcessSpec(dim=2), EWMA))
        with self.assertRaisesRegex(ValueError, "马尔可夫链"):
            arl_markov(ChartSpec("ewma", limits="time"), P, 3.0)

    def test_default_target(self):
        self.assertEqual(default_target(P), 370)
        self.assertEqual(default_target(ProcessSpec(dim=3)), 200)


class MonteCarloCalibrationTests(unittest.TestCase):
    def test_mc_bisect_close_to_exact_h(self):
        r = calibrate(P, EWMA, 370, 1.0, "mc_bisect", seed=3, n_runs=1000, max_runs=4000)
        self.assertEqual(r["method"], "mc_bisect")
        for k in ("h", "arl0", "arl0_se", "n_runs", "within_tolerance", "iterations", "note"):
            self.assertIn(k, r)
        self.assertLessEqual(r["n_runs"], 4000)
        self.assertAlmostEqual(r["h"], 2.7013, delta=0.06)     # 精确值来自马尔可夫链
        self.assertLess(abs(r["arl0"] - 370), 5 * r["arl0_se"])

    def test_robbins_monro(self):
        r = calibrate(P, CUSUM, 370, 1.0, "robbins_monro", seed=4, n_runs=1000, max_runs=4000)
        self.assertAlmostEqual(r["h"], 4.774, delta=0.12)
        self.assertGreater(r["iterations"], 5)


class SweepApiTests(unittest.TestCase):
    REQ = {"process": {"model": "iid"},
           "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}],
           "fault": {"type": "mean_shift", "tau": 50}, "precision": "fast", "seed": 11,
           "grid": {"start": 0.5, "stop": 2, "step": 0.5}, "n_oc": 300}

    @classmethod
    def setUpClass(cls):
        cls.res = sweep_api(dict(cls.REQ, method="markov_chain", fault={"type": "mean_shift"}))

    def test_rows_best_interpretation(self):
        r = self.res
        self.assertEqual(r["deltas"], [0.0, 0.5, 1.0, 1.5, 2.0])     # δ = 0 自动加入
        self.assertEqual(r["target_arl0"], 370)
        for c in r["charts"]:
            self.assertEqual([row["delta"] for row in c["rows"]], r["deltas"])
            for row in c["rows"]:
                for k in ("arl", "se", "sdrl", "mrl", "n", "arl_markov"):
                    self.assertIn(k, row)
            self.assertTrue(c["calibration"]["within_tolerance"])
        self.assertEqual(len(r["best"]), len(r["deltas"]))
        self.assertTrue(r["best"][0]["in_control"])
        self.assertEqual(r["best"][1]["best"], "EWMA(lambda=0.1,steady)")   # 小偏移 EWMA 最快
        for lang in ("zh", "en"):
            self.assertTrue(r["interpretation"][lang]["headline"])
            self.assertTrue(r["interpretation"][lang]["findings"])
        self.assertTrue(any("ARL₁ 越小" in x for x in r["interpretation"]["zh"]["findings"]))
        self.assertEqual(r["config"]["seed"], 11)

    def test_exports(self):
        csv_text = sweep_csv(self.res)
        self.assertEqual(len(csv_text.strip().splitlines()), 1 + 3 * 5)
        tex = sweep_latex(self.res)
        self.assertIn(r"\toprule", tex)
        self.assertIn(r"\textbf{", tex)
        self.assertIn(r"$\lambda$", tex)
        out = sweep_api({"format": "latex", "result": self.res})
        self.assertTrue(out["filename"].endswith(".tex"))
        self.assertEqual(out["text"], tex)
        out = sweep_api({"format": "csv", "result": self.res})
        self.assertTrue(out["filename"].endswith(".csv"))

    def test_mc_bisect_sweep_with_tau(self):
        r = sweep_api(dict(self.REQ, charts=self.REQ["charts"][1:]))
        self.assertEqual(r["metric"], "ced")
        self.assertIn("ced", r["charts"][0]["rows"][1])
        self.assertEqual(r["charts"][0]["calibration"]["method"], "mc_bisect")
        # 同一种子完全复现
        r2 = sweep_api(dict(self.REQ, charts=self.REQ["charts"][1:]))
        self.assertEqual(r["charts"][1]["rows"], r2["charts"][1]["rows"])

    def test_invalid_input(self):
        bad = [
            {"charts": [{"type": "shewhart"}], "fault": {"type": "none"}},
            {"charts": [{"type": "shewhart"}], "method": "nope"},
            {"charts": [{"type": "shewhart"}], "grid": {"start": 0, "stop": 10, "step": 0.01}},
            {"charts": [{"type": "ewma", "limits": "time"}], "method": "markov_chain"},
            {"process": {"model": "ar1", "phi": 0.5}, "charts": [{"type": "ewma"}], "method": "markov_chain"},
            {"charts": [{"type": "shewhart"}] * 1 + [{"type": "ewma", "lambda": l} for l in (0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6)],
             "precision": "fine", "max_runs": 1000000, "n_oc": 20000},
            {"charts": []},
            {"format": "csv", "result": {"charts": "x"}},
        ]
        for req in bad:
            with self.assertRaises(InputError, msg=str(req)):
                sweep_api(req)


if __name__ == "__main__":
    unittest.main()
