"""核心算法核对（2026-12-21）发现的问题的回归测试：每一节对应一条修复。"""
import math
import unittest

import numpy as np

from spc_lab.engine.calibrate import UnreachableLimitError, arl_markov, calibrate_markov
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import make_rng, simulate_run_lengths


class BoundedNoiseMarkov(unittest.TestCase):
    """gamma 噪声有下界：下侧 CUSUM 在大偏移下永远到不了 h，以前 (I−Q) 奇异抛 LinAlgError。"""
    proc = ProcessSpec(noise="gamma", gamma_shape=2.0)

    def test_one_side_unreachable_gives_finite_arl(self):
        c = ChartSpec(type="cusum", k=0.5)
        h = calibrate_markov(self.proc, c, 370)["h"]
        a = arl_markov(c, self.proc, h, 1.0)
        self.assertTrue(math.isfinite(a))
        rl = simulate_run_lengths(self.proc, c, h, 8000, 2000, make_rng(3, 1),
                                  FaultSpec(type="mean_shift", delta=1.0, tau=1)).run_length
        self.assertLess(abs(a - rl.mean()), 4 * rl.std() / math.sqrt(rl.size) + 0.01 * a)
        self.assertLess(arl_markov(c, self.proc, h, 3.0), arl_markov(c, self.proc, h, 2.0))

    def test_in_control_k_above_lower_bound_calibrates(self):
        # k ≥ √shape：在控时下侧也不可达，只靠上侧，校准仍应成功
        c = ChartSpec(type="cusum", k=1.5)
        r = calibrate_markov(self.proc, c, 370)
        self.assertAlmostEqual(r["arl0"], 370, delta=0.5)

    def test_both_sides_unreachable_is_clear_error(self):
        with self.assertRaises(UnreachableLimitError) as cm:
            arl_markov(ChartSpec(type="cusum", k=40.0), ProcessSpec(), 4.0, 0.0)
        self.assertIn("不可达", str(cm.exception))

    def test_heatmap_with_gamma_noise(self):
        from spc_lab.studio import simfigs
        req = {"process": {"model": "iid", "noise": "gamma", "gamma_shape": 2.0, "dim": 1},
               "charts": [{"type": "cusum", "k": 0.5}], "fault": {"type": "mean_shift", "tau": 1}, "seed": 7,
               "figures": ["heatmap"], "heatmap": {"mode": "k_delta", "values": [0.25, 0.5, 1.5], "cols": [1.0, 2.0, 3.0]}}
        hm = simfigs.simfigs_api(req)["figures"]["heatmap"]
        self.assertEqual(hm["method"], "markov")
        for row in hm["cells"]:
            for c in row:
                self.assertTrue(c["arl"] is None or c["arl"] > 0)
        self.assertTrue(all(c["arl"] for c in hm["cells"][1]))

    def test_estimated_exact_route_with_gamma(self):
        from spc_lab.engine import estimated
        st = estimated.parse_settings({"m": 100, "n": 1, "sigma_est": "mr", "limits": "known"}, 1)
        st.update(reps=100)
        out = estimated.evaluate(self.proc, [ChartSpec(type="cusum", k=0.5)], [1.0, 3.0], 370.0, st, 5, "fast")
        self.assertFalse(out["failed"], out["failed"])
        r = out["results"][0]
        self.assertEqual(r["route"], "exact")
        self.assertTrue(all(math.isfinite(o["aarl"]) for o in r["oc"]))


if __name__ == "__main__":
    unittest.main()
