"""统计线的结构化贝叶斯混合 CUSUM 接入控制图库（算法文件原样，适配层在 statline_chart.py）。"""
import unittest

import numpy as np

from spc_lab.charts import REGISTRY, get_chart
from spc_lab.charts.statline_chart import _sym_inv_sqrt
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec
from spc_lab.engine.simulate import calibrate_h


def _chart(p=6, cov=None, **kw):
    c = get_chart("bayes_struct", kw)
    c.set_incontrol(np.zeros(p), np.eye(p) if cov is None else cov)
    return c


class BayesStructTests(unittest.TestCase):
    def test_registered_with_statline_defaults(self):
        cls = REGISTRY["bayes_struct"]
        self.assertEqual(cls.family, "multivariate")
        c = get_chart("bayes_struct")
        self.assertEqual((c.max_size, c.sparsity, c.w_unknown, c.recursion, c.size_prior, c.mean_sizes),
                         (2, 1.0, 0.05, "cusum", "per_size", "0.5,1,2"))

    def test_vectorised_step_matches_single_path(self):
        c = _chart()
        X = np.random.default_rng(1).standard_normal((30, 3, 6))
        st = c.start(3)
        many = np.array([c.step(st, X[t], t + 1) for t in range(30)])
        for i in range(3):
            np.testing.assert_allclose(many[:, i], c.monitor(X[:, i, :], 1e9)["stat"], rtol=1e-12)
        self.assertTrue(np.all(many >= 0))

    def test_select_keeps_paths(self):
        c = _chart()
        st = c.start(4)
        c.step(st, np.ones((4, 6)), 1)
        st2 = c.select(st, np.array([True, False, True, False]))
        self.assertEqual(st2["logR"].shape[0], 2)
        self.assertEqual(c.step(st2, np.zeros((2, 6)), 2).shape, (2,))

    def test_diagnosis_finds_mean_shift_variable(self):
        rho = 0.5
        cov = np.full((6, 6), rho) + (1 - rho) * np.eye(6)
        c = _chart(cov=cov)
        rng = np.random.default_rng(3)
        X = rng.standard_normal((120, 6)) @ np.linalg.cholesky(cov).T
        X[60:, 2] += 2.0
        r = c.monitor(X, 6.0)
        late = [d for d in r["diagnosis"] if d["t"] > 60]
        self.assertTrue(late)
        d = late[-1]
        self.assertEqual(d["type"], "mean")
        self.assertIn("x3", d["vars"])
        self.assertLessEqual(len(d["top3"]), 3)
        self.assertTrue(d["credible_set"])

    def test_symmetric_whitening(self):
        cov = np.array([[2.0, 0.6], [0.6, 1.0]])
        W = _sym_inv_sqrt(cov)
        np.testing.assert_allclose(W, W.T, atol=1e-12)
        np.testing.assert_allclose(W @ cov @ W.T, np.eye(2), atol=1e-12)

    def test_calibrates_to_target(self):
        proc = ProcessSpec(dim=4)
        cal = calibrate_h(proc, ChartSpec(type="library", method="bayes_struct", params={}), 100.0, 600, 3000, 2, 0)
        self.assertGreater(cal["h"], 0)
        self.assertAlmostEqual(cal["calibration_arl0"], 100.0, delta=15)


if __name__ == "__main__":
    unittest.main()
