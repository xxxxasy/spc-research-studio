"""统计线：冷启动故障库、报警诊断接口、成对相关变化故障。"""
import sys
import unittest

import numpy as np

from spc_lab.charts import get_chart
from spc_lab.charts.statline_chart import _chi2_ppf, coldstart_monitor, load_library_module
from spc_lab.engine.process import FaultSpec, ProcessSpec, ProcessState
from spc_lab.studio import server


class LibraryTests(unittest.TestCase):
    def test_chi2_ppf_shim(self):
        q = _chi2_ppf([0.0025, 0.5, 0.9975], 29)
        np.testing.assert_allclose(q, [12.12, 28.34, 54.97], atol=0.05)

    def test_library_module_loads_without_leaking_scipy(self):
        had = "scipy" in sys.modules
        mod = load_library_module()
        self.assertTrue(hasattr(mod, "estimate_entry"))
        self.assertEqual("scipy" in sys.modules, had)

    def test_coldstart_learns_and_recognises_recurrence(self):
        c = get_chart("bayes_struct")
        c.set_incontrol(np.zeros(6), np.eye(6))
        rng = np.random.default_rng(2)
        X = rng.standard_normal((600, 6))
        for a in (100, 300, 500):
            X[a:a + 60, 1] += 2.0
        r = coldstart_monitor(c, X, 8.0)
        self.assertEqual(len(r["library"]), 1)
        self.assertEqual(r["library"][0]["vars"], ["x2"])
        self.assertGreater(r["library"][0]["n"], 1)
        self.assertTrue(any("复发" in e["library_action"] for e in r["events"]))


class PairCorrFaultTests(unittest.TestCase):
    def test_only_the_pair_changes(self):
        f = FaultSpec.from_dict({"type": "corr_change", "corr_new": 0.8, "vars": [2, 6], "tau": 1})
        x = ProcessState(ProcessSpec(dim=10), 100000, np.random.default_rng(1), f).step(1)
        c = np.corrcoef(x.T)
        self.assertAlmostEqual(c[2, 6], 0.8, delta=0.01)
        self.assertAlmostEqual(c[0, 1], 0.0, delta=0.01)

    def test_pair_needs_two_variables(self):
        f = FaultSpec.from_dict({"type": "corr_change", "corr_new": 0.5, "vars": [1], "tau": 1})
        with self.assertRaises(ValueError):
            f.check_process(ProcessSpec(dim=4))


class StatlineApiTests(unittest.TestCase):
    def test_monitor_with_given_limit(self):
        R = server.ROUTES["/api/interpret/statline"]
        req = {"dim": 4, "corr": 0.3, "h": 6.0,
               "data": {"source": "sim", "length": 150, "tau": 76, "shift_vars": [3], "delta": 3, "seed": 4}}
        r = R(req)
        late = [e for e in r["events"] if e["t"] > 80]
        self.assertTrue(late)
        self.assertEqual(late[0]["type"], "mean")
        self.assertIn("x4", late[0]["vars"])
        r2 = R({**req, "coldstart": True})
        self.assertTrue(r2["library"])


if __name__ == "__main__":
    unittest.main()


class LoopAarlLimitTests(unittest.TestCase):
    def test_statline_chart_adjusted_to_target_under_estimation(self):
        from spc_lab.engine import estimated
        from spc_lab.engine.charts import ChartSpec
        proc = ProcessSpec(dim=4)
        st = estimated.parse_settings({"m": 200, "n": 1, "sigma_est": "mr", "limits": "aarl"}, 4)
        st.update(reps=20, inner=30, ml_reps=6)
        out = estimated.evaluate(proc, [ChartSpec(type="library", method="bayes_struct", params={})], [1.0], 100.0,
                                 st, 3, "fast", fault_extra={"vars": (0,)})
        r = out["results"][0]
        self.assertEqual(r["limits"], "aarl")
        self.assertAlmostEqual(r["ic"]["aarl"], 100.0, delta=8)
        self.assertGreater(r["h"], r["h_known"] * 0.8)
        self.assertLess(r["oc"][0]["aarl"], r["ic"]["aarl"])
