"""按中位运行长度 / 窗口误报概率校准（engine/calibrate_quantile.py）。"""
import math
import unittest

import numpy as np

from spc_lab.engine.calibrate_quantile import (calibrate_false_alarm, calibrate_quantile, calibrate_target,
                                               shewhart_h_for_window, shewhart_mrl, window_maxima)
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec
from spc_lab.engine.simulate import make_rng, simulate_records

P = ProcessSpec()
SHEW = ChartSpec("shewhart")


class AnalyticTests(unittest.TestCase):
    def test_shewhart_mrl_closed_form(self):
        # 3σ：p = 0.0027，ln 0.5 / ln(1 − p) ≈ 256.4，离散中位数 = ⌈·⌉ = 257
        p = math.erfc(3 / math.sqrt(2))
        self.assertAlmostEqual(p, 0.0026998, places=6)
        self.assertAlmostEqual(math.log(0.5) / math.log(1 - p), 256.39, delta=0.01)
        self.assertEqual(shewhart_mrl(3.0), 257)
        self.assertLess(1 - (1 - p) ** 256, 0.5)
        self.assertGreaterEqual(1 - (1 - p) ** 257, 0.5)

    def test_simulated_median_at_h3(self):
        rec = simulate_records(P, SHEW, 20000, 3000, make_rng(2, 0, 1), 3.5)
        rl = rec.run_lengths(3.0)
        med = float(np.median(rl.run_length))
        # 中位数的抽样标准误 ≈ sqrt(q(1−q)/n)/f(M)，f(M) ≈ p·0.5：约 4.3
        self.assertLess(abs(med - shewhart_mrl(3.0)), 15)


class CalibrationTests(unittest.TestCase):
    def test_mrl_shewhart_recovers_3sigma(self):
        r = calibrate_quantile(P, SHEW, 257, n=40000, seed=3)
        exact = shewhart_h_for_window(257, 0.5)
        self.assertAlmostEqual(exact, 3.0, delta=0.002)      # MRL = 257 对应的 h 就在 3 附近
        self.assertEqual(r["criterion"], "mrl")
        self.assertLessEqual(r["h_ci95"][0], exact)
        self.assertGreaterEqual(r["h_ci95"][1], exact)
        self.assertAlmostEqual(r["p_hat"], 0.5, delta=1e-3)

    def test_false_alarm_window_matches_closed_form(self):
        for m, a in ((100, 0.05), (50, 0.2)):
            r = calibrate_false_alarm(P, SHEW, m, a, n=20000, seed=5)
            exact = shewhart_h_for_window(m, a)
            self.assertTrue(r["h_ci95"][0] - 1e-9 <= exact <= r["h_ci95"][1] + 1e-9, (m, a, r["h_ci95"], exact))
            self.assertAlmostEqual(r["p_hat"], a, delta=1.0 / 20000 + 1e-12)

    def test_ewma_monotone_and_consistent_with_records(self):
        ew = ChartSpec("ewma", lam=0.1)
        lo = calibrate_target(P, ew, "false_alarm_prob", 0.10, window=100, n=4000, seed=7)
        hi = calibrate_target(P, ew, "false_alarm_prob", 0.02, window=100, n=4000, seed=7)
        self.assertLess(lo["h"], hi["h"])                     # 误报概率越小，控制限越宽
        # 用独立路径核对：P(RL ≤ 100) 接近 0.10
        mx = window_maxima(P, ew, 100, 4000, make_rng(99, 0, 1), 10.0)
        self.assertAlmostEqual(float(np.mean(mx > lo["h"])), 0.10, delta=4 * math.sqrt(0.09 / 4000) * 1.5)

    def test_dispatch_and_errors(self):
        r = calibrate_target(P, SHEW, "arl", 370, method="markov_chain")
        self.assertAlmostEqual(r["h"], 3.0, delta=0.002)
        q = calibrate_target(P, SHEW, "quantile", 50, q=0.1, n=5000)
        self.assertEqual(q["criterion"], "quantile")
        self.assertAlmostEqual(q["h"], shewhart_h_for_window(50, 0.1), delta=0.06)
        with self.assertRaises(ValueError):
            calibrate_target(P, SHEW, "nope", 1)
        with self.assertRaises(ValueError):
            calibrate_false_alarm(P, SHEW, 100, 0.0001, n=1000)
        with self.assertRaises(ValueError):
            calibrate_target(P, SHEW, "false_alarm_prob", 0.05)


if __name__ == "__main__":
    unittest.main()
