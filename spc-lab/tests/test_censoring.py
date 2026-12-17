"""删失运行长度的几何尾外推 ARL（engine/censoring.py，summarize 的附加字段）。"""
import unittest

import numpy as np

from spc_lab.engine.censoring import km_survival, tail_adjusted
from spc_lab.engine.metrics import RunLengths, summarize


def geometric_runs(mean, n, horizon, seed):
    rl = np.random.default_rng(seed).geometric(1.0 / mean, n)
    ev = rl <= horizon
    return RunLengths(np.minimum(rl, horizon).astype(np.int64), ev, horizon)


class TailAdjustedTests(unittest.TestCase):
    def test_recovers_geometric_mean(self):
        for mean, horizon in ((370.0, 400), (200.0, 150), (50.0, 100)):
            zs = []
            for seed in range(5):
                r = geometric_runs(mean, 20000, horizon, seed)
                s = summarize(r)
                self.assertGreater(s["censored"], 0)
                self.assertLess(s["restricted_mean"], mean * 0.95)          # 受限均值明显偏低
                zs.append((s["arl_tail_adjusted"] - mean) / s["arl_tail_adjusted_se"])
                self.assertAlmostEqual(s["arl_tail_km"] / mean, 1, delta=0.08)
                self.assertAlmostEqual(s["km_restricted_mean"], s["restricted_mean"], places=6)
            self.assertLess(max(abs(z) for z in zs), 4.0)
            self.assertLess(abs(np.mean(zs)), 4.0 / np.sqrt(len(zs)))

    def test_se_is_calibrated(self):
        # 200 次重复：外推估计的离散程度与报告的 SE 相符
        est, ses = [], []
        for seed in range(200):
            t = tail_adjusted(*(lambda r: (r.run_length, r.event, r.horizon))(geometric_runs(100.0, 2000, 80, seed)))
            est.append(t["arl_tail_adjusted"])
            ses.append(t["arl_tail_adjusted_se"])
        self.assertAlmostEqual(np.std(est, ddof=1) / np.mean(ses), 1, delta=0.2)
        self.assertLess(abs(np.mean(est) - 100.0), 4 * np.std(est) / np.sqrt(200) + 0.5)

    def test_no_censoring_no_fields(self):
        r = geometric_runs(20.0, 3000, 2000, 1)
        self.assertTrue(r.event.all())
        s = summarize(r)
        self.assertNotIn("arl_tail_adjusted", s)
        self.assertIsNone(tail_adjusted(r.run_length, r.event, r.horizon))

    def test_restricted_mean_unchanged_and_km(self):
        r = RunLengths(np.array([1, 3, 3, 5, 5]), np.array([True, True, True, False, False]), 5)
        s = summarize(r)
        self.assertAlmostEqual(s["restricted_mean"], 3.4)
        km = km_survival(r.run_length, r.event, 5)
        self.assertTrue(np.allclose(km, [1, 0.8, 0.8, 0.4, 0.4, 0.4]))
        self.assertIn("arl_tail_adjusted", s)          # 窗口内报警少，退回整段估计
        self.assertIn("整段", s["arl_tail_note"])

    def test_all_censored(self):
        r = RunLengths(np.full(10, 50), np.zeros(10, dtype=bool), 50)
        s = summarize(r)
        self.assertNotIn("arl_tail_adjusted", s)       # 没有报警，无法估计尾部风险
        self.assertEqual(s["restricted_mean"], 50.0)


if __name__ == "__main__":
    unittest.main()
