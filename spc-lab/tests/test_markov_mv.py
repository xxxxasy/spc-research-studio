"""MEWMA 马尔可夫链 ARL（engine/markov_mv.py，Runger & Prabhu 1996）。"""
import math
import unittest

import numpy as np

from spc_lab.engine.calibrate import METHODS, arl_markov, calibrate, markov_unsupported
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.markov_mv import calibrate_mewma_h, mewma_arl, ncx2_cdf_matrix
from spc_lab.engine.metrics import summarize
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import make_rng, simulate_run_lengths

MEWMA = ChartSpec(type="library", method="mewma", params={"lam": 0.1, "limits": "steady"})


class NoncentralChi2Tests(unittest.TestCase):
    def test_central_closed_forms(self):
        x = np.array([0.5, 2.0, 7.0])
        # χ²₂：F = 1 − e^{−x/2}；χ²₁：F = erf(√(x/2))
        self.assertTrue(np.allclose(ncx2_cdf_matrix(2, np.array([0.0]), x)[0], 1 - np.exp(-x / 2), atol=1e-12))
        self.assertTrue(np.allclose(ncx2_cdf_matrix(1, np.array([0.0]), x)[0],
                                    [math.erf(math.sqrt(v / 2)) for v in x], atol=1e-12))

    def test_noncentral_against_simulation(self):
        rng = np.random.default_rng(3)
        for df, nc in ((1, 3.0), (3, 20.0), (9, 50.0)):
            z = rng.standard_normal((100000, df))
            z[:, 0] += math.sqrt(nc)
            s = (z ** 2).sum(axis=1)
            x = np.array([df + nc * 0.5, df + nc, 2 * (df + nc)])
            f = ncx2_cdf_matrix(df, np.array([nc]), x)[0]
            emp = np.array([(s <= v).mean() for v in x])
            self.assertTrue(np.all(np.abs(f - emp) < 0.006), (df, nc, f, emp))


class MewmaArlTests(unittest.TestCase):
    def test_published_limits(self):
        # Prabhu & Runger (1997) 表 / Montgomery 表 11.3：λ = 0.1、ARL₀ = 200 时 H = 8.64（p=2）、12.73（p=4）、22.67（p=10）
        for p, h in ((2, 8.64), (4, 12.73), (10, 22.67)):
            self.assertAlmostEqual(mewma_arl(p, 0.1, h) / 200, 1, delta=0.006)
            self.assertAlmostEqual(calibrate_mewma_h(p, 0.1, 200)["h"] / h, 1, delta=0.002)

    def test_published_oc(self):
        # Prabhu & Runger (1997)：p = 2、λ = 0.1、H = 8.64 时 δ = 1 → ARL ≈ 10.15，δ = 3 → ≈ 2.91
        self.assertAlmostEqual(mewma_arl(2, 0.1, 8.64, 1.0), 10.15, delta=0.15)
        self.assertAlmostEqual(mewma_arl(2, 0.1, 8.64, 3.0), 2.91, delta=0.05)

    def test_convergence_and_monotone(self):
        a = [mewma_arl(4, 0.1, 12.73, 0.0, m) for m in (100, 200, 400)]
        self.assertLess(abs(a[2] - a[1]), 0.05)
        oc = [mewma_arl(4, 0.1, 12.73, d) for d in (0.5, 1.0, 2.0)]
        self.assertTrue(oc[0] > oc[1] > oc[2] > 1)
        # 二维链在 δ → 0 时接近一维在控链
        self.assertAlmostEqual(mewma_arl(3, 0.2, 10.0, 1e-9, (40, 40)) / mewma_arl(3, 0.2, 10.0), 1, delta=0.02)

    def test_against_monte_carlo(self):
        # 用现有模拟器（控制图库 mewma，稳态限）核对：在控与 δ = 1 的失控
        proc = ProcessSpec(dim=2, corr=0.4)
        r = simulate_run_lengths(proc, MEWMA, 8.64, 6000, 4000, make_rng(11, 1))
        s = summarize(r)
        self.assertLess(abs(s["restricted_mean"] - mewma_arl(2, 0.1, 8.64)), 4 * s["mcse"])
        r = simulate_run_lengths(proc, MEWMA, 8.64, 6000, 4000, make_rng(11, 2),
                                 FaultSpec(type="mean_shift", delta=1.0, tau=1))
        s = summarize(r)
        self.assertLess(abs(s["restricted_mean"] - mewma_arl(2, 0.1, 8.64, 1.0)), 4 * s["mcse"] + 0.02)

    def test_bad_args(self):
        for args in ((1, 0.1, 8.0), (2, 0.0, 8.0), (2, 0.1, -1.0)):
            with self.assertRaises(ValueError):
                mewma_arl(*args)


class CalibrateDispatchTests(unittest.TestCase):
    def test_markov_method_for_mewma(self):
        self.assertIn("markov_chain", METHODS)
        proc = ProcessSpec(dim=4, corr=0.5)
        self.assertIsNone(markov_unsupported(proc, MEWMA))
        res = calibrate(proc, MEWMA, method="markov_chain")
        self.assertEqual(res["method"], "markov_chain")
        self.assertAlmostEqual(res["arl0"], 200.0, places=4)
        self.assertAlmostEqual(res["h"], 12.72, delta=0.02)
        self.assertAlmostEqual(arl_markov(MEWMA, proc, res["h"], 1.0), mewma_arl(4, 0.1, res["h"], 1.0))

    def test_unsupported_cases_keep_message(self):
        timev = ChartSpec(type="library", method="mewma", params={"lam": 0.1, "limits": "time"})
        for proc, chart in ((ProcessSpec(dim=2), timev), (ProcessSpec(dim=2, noise="t"), MEWMA),
                            (ProcessSpec(dim=2, model="ar1", phi=0.5), MEWMA)):
            self.assertIsNotNone(markov_unsupported(proc, chart))
            with self.assertRaises(ValueError):
                calibrate(proc, chart, method="markov_chain")
        # 2026-12-22（复核轻 4）：参数已知、正态、独立时 T² 直接用精确的 χ² 分位数，不再报"不支持马尔可夫链"
        t2 = ChartSpec(type="library", method="hotelling_t2")
        self.assertIsNotNone(markov_unsupported(ProcessSpec(dim=2), t2))
        self.assertEqual(calibrate(ProcessSpec(dim=2), t2, method="markov_chain")["method"], "exact_quantile")
        with self.assertRaises(ValueError):
            calibrate(ProcessSpec(dim=2, noise="t"), t2, method="markov_chain")
        with self.assertRaises(ValueError):
            arl_markov(MEWMA, ProcessSpec(dim=2), 8.6, 1.0, "sd_scale")


if __name__ == "__main__":
    unittest.main()
