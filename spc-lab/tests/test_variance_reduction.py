"""控制变量法（engine/variance_reduction.py）与多图对比的可选 control_variate 字段。"""
import unittest

import numpy as np

from spc_lab.engine.calibrate import arl_markov
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.metrics import RunLengths
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import make_rng, simulate_run_lengths
from spc_lab.engine.variance_reduction import (control_variate_estimate, exact_arl, shewhart_arl,
                                               shewhart_restricted_mean)
from spc_lab.studio import compare


class ToyTests(unittest.TestCase):
    def test_unbiased_and_se_reduced(self):
        # X ~ 几何(均值 50，精确已知)，Y = X + 几何(均值 5)：E[Y] = 55，ρ ≈ 0.99
        rng = np.random.default_rng(0)
        est, ses, plain_ses, vrs = [], [], [], []
        for _ in range(400):
            x = rng.geometric(1 / 50, 300)
            y = x + rng.geometric(1 / 5, 300)
            r = control_variate_estimate(y, x, 50.0)
            est.append(r["arl"])
            ses.append(r["se"])
            plain_ses.append(r["se_plain"])
            vrs.append(r["variance_reduction"])
        est = np.array(est)
        self.assertLess(abs(est.mean() - 55.0), 4 * est.std(ddof=1) / np.sqrt(est.size))
        self.assertAlmostEqual(est.std(ddof=1) / np.mean(ses), 1, delta=0.15)   # SE 校准良好
        self.assertLess(np.mean(ses), 0.25 * np.mean(plain_ses))
        self.assertGreater(np.median(vrs), 15)

    def test_independent_control_gives_no_gain(self):
        rng = np.random.default_rng(1)
        y, x = rng.geometric(0.1, 2000), rng.geometric(0.02, 2000)
        r = control_variate_estimate(y, x, 50.0)
        self.assertLess(abs(r["rho"]), 0.1)
        self.assertAlmostEqual(r["variance_reduction"], 1, delta=0.1)

    def test_censored_control_rejected_unless_restricted(self):
        rl = RunLengths(np.array([3, 10, 10, 4]), np.array([True, False, False, True]), 10)
        y = RunLengths(np.array([2, 5, 10, 3]), np.array([True, True, False, True]), 10)
        with self.assertRaises(ValueError):
            control_variate_estimate(y, rl, 7.0)
        r = control_variate_estimate(y, rl, 6.5, control_mean_is_restricted=True)
        self.assertEqual(r["target_censored"], 0.25)
        with self.assertRaises(ValueError):
            control_variate_estimate([1, 2, 3], [1, 2], 2.0)

    def test_shewhart_closed_forms(self):
        self.assertAlmostEqual(shewhart_arl(3.0), 370.398, places=2)
        self.assertAlmostEqual(shewhart_restricted_mean(3.0, 10 ** 6), shewhart_arl(3.0), places=6)
        p = 1 / shewhart_arl(3.0)
        self.assertAlmostEqual(shewhart_restricted_mean(3.0, 100), (1 - (1 - p) ** 100) / p, places=10)


class ChartTests(unittest.TestCase):
    def test_cusum_target_with_ewma_control(self):
        # 成对：CUSUM（目标）与 EWMA（控制，马尔可夫链精确 ARL）看到同一串观测
        proc = ProcessSpec()
        ewma, cusum = ChartSpec("ewma", lam=0.1), ChartSpec("cusum", k=0.5)
        f = FaultSpec(type="mean_shift", delta=1.0, tau=1)
        y = simulate_run_lengths(proc, cusum, 4.77, 3000, 5000, make_rng(5, 3, 0), f, paired=True)
        x = simulate_run_lengths(proc, ewma, 2.703, 3000, 5000, make_rng(5, 3, 0), f, paired=True)
        mu = exact_arl(ewma, proc, 2.703, 1.0)
        self.assertAlmostEqual(mu, arl_markov(ewma, proc, 2.703, 1.0))
        r = control_variate_estimate(y, x, mu)
        truth = arl_markov(cusum, proc, 4.77, 1.0)
        self.assertLess(abs(r["arl"] - truth), 4 * r["se"])
        self.assertGreater(r["rho"], 0.6)
        self.assertGreater(r["variance_reduction"], 1.5)

    def test_exact_arl_unsupported_returns_none(self):
        self.assertIsNone(exact_arl(ChartSpec("ewma", lam=0.1, limits="time"), ProcessSpec(), 2.7, 1.0))
        self.assertIsNone(exact_arl(ChartSpec("ewma", lam=0.1), ProcessSpec(), 2.7, 1.0, "drift"))


class CompareFlagTests(unittest.TestCase):
    REQ = {"mode": "simulation", "process": {}, "charts": [{"type": "cusum", "k": 0.5}, {"type": "ewma", "lambda": 0.1}],
           "fault": {"type": "mean_shift", "deltas": [1.0]}, "target_arl0": 200, "seed": 4,
           "n_cal": 600, "n_val": 600, "n_oc": 400}

    def test_flag_adds_fields_only(self):
        base = compare.compare_api(dict(self.REQ))
        cv = compare.compare_api({**self.REQ, "control_variate": True})
        self.assertNotIn("control_variate", base)
        self.assertEqual(cv["control_variate"]["control"], cv["results"][0]["name"])   # CUSUM 是第一张可精确计算的图
        for a, b in zip(base["results"], cv["results"]):
            self.assertEqual(a["oc"][0]["arl"], b["oc"][0]["arl"])                     # 原有字段不变
            self.assertIn("control_variate", b["oc"][0])
        e = cv["results"][1]["oc"][0]["control_variate"]
        self.assertLessEqual(e["se"], e["se_plain"] * 1.01)
        self.assertTrue(cv["results"][0]["oc"][0]["control_variate"]["exact"])


if __name__ == "__main__":
    unittest.main()
