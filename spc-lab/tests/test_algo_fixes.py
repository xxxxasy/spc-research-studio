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



def _ref_gammp(a, x, prec=50):
    """高精度参照值 P(a, x)：Decimal 级数 x^a e^{−x}/Γ(a+1)·Σ x^k/((a+1)…(a+k))，lnΓ 用 Stirling 级数（a 大时极准）。"""
    from decimal import Decimal, getcontext
    getcontext().prec = prec
    A, X = Decimal(a), Decimal(x)
    pi = Decimal("3.14159265358979323846264338327950288419716939937510")
    z = A + 1
    lng = (z - Decimal("0.5")) * z.ln() - z + (2 * pi).ln() / 2 + 1 / (12 * z) - 1 / (360 * z ** 3) + 1 / (1260 * z ** 5)
    term, total, k = Decimal(1), Decimal(1), 0
    while term > total * Decimal(10) ** (-(prec - 5)):
        k += 1
        term = term * X / (A + k)
        total += term
    return float((A * X.ln() - X - lng).exp() * total)


class LargeShapeGamma(unittest.TestCase):
    """形状参数大时级数 / 连分式不能被截断（以前 chi2_sf(50000, 50000) = 0.528，应约 0.4992）。"""

    def test_chi2_sf_large_df(self):
        from spc_lab.stats.dist import chi2_cdf, chi2_sf
        ref = 1.0 - _ref_gammp(25000, 25000)
        self.assertAlmostEqual(chi2_sf(50000, 50000), ref, delta=1e-9)
        self.assertAlmostEqual(ref, 0.49916, delta=1e-4)
        for x, df in ((49000.0, 50000.0), (51500.0, 50000.0), (2.0e5, 2.0e5), (30.0, 20.0)):
            r = _ref_gammp(df / 2, x / 2)
            self.assertAlmostEqual(chi2_cdf(x, df), r, delta=1e-9, msg=(x, df))
            self.assertAlmostEqual(chi2_sf(x, df), 1.0 - r, delta=1e-9, msg=(x, df))

    def test_gammp_large_shape(self):
        from spc_lab.stats.special import gammp
        for a, x in ((25000.0, 25000.0), (25000.0, 25300.0), (4000.0, 3900.0)):
            self.assertAlmostEqual(gammp(a, x), _ref_gammp(a, x), delta=1e-9, msg=(a, x))

    def test_variance_test_large_n(self):
        # 方差检验 n = 50001、样本方差 = 假设方差：p 值应接近 1（双侧时 2·min(P, Q) ≈ 0.998）
        from spc_lab.stats.dist import chi2_cdf, chi2_sf
        df = 50000.0
        p2 = 2 * min(chi2_cdf(df, df), chi2_sf(df, df))
        self.assertGreater(p2, 0.997)

    def test_non_convergence_raises(self):
        from spc_lab.stats.special import GammaConvergenceError, log_gammaincc
        with self.assertRaises(GammaConvergenceError):
            log_gammaincc(50000.0, np.array([50000.0]), iters=50)



class HypothesisConfidenceLevel(unittest.TestCase):
    """F1–F3：结论句、Wilcoxon / Mann-Whitney、符号检验都按用户的 α = 1 − conf 判断。"""

    @classmethod
    def setUpClass(cls):
        from collections import OrderedDict
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(3)
        x = rng.normal(0.35, 1.0, 40)
        cls.ds = STORE.add("置信水平测试", OrderedDict([("x", x), ("y", rng.normal(0, 1, 40)),
                                                    ("g", ["a"] * 20 + ["b"] * 20)]), "imported", {})

    def run_test(self, **req):
        from spc_lab.studio import analysis
        return analysis.hypothesis_test({"dataset": self.ds.id, "column": "x", **req})

    def test_conf_reaches_every_test(self):
        for test, extra in (("wilcoxon", {}), ("mann_whitney", {"by": "g"}), ("sign", {}), ("anova", {"by": "g"}),
                            ("t_one", {})):
            r = self.run_test(test=test, conf=0.99, **extra)
            self.assertEqual(r["conf"], 0.99, test)
            text = json_text(r["interpretation"])
            self.assertIn("0.01", text, test)

    def test_sign_test_level_separate_from_ci(self):
        from spc_lab import stats
        r = stats.sign_test(np.arange(1.0, 16.0), 8.0, conf=0.9)
        self.assertEqual(r["conf"], 0.9)
        self.assertNotEqual(r["ci_conf"], 0.9)
        self.assertGreaterEqual(r["ci_conf"], 0.9)

    def test_wilcoxon_rejects_bad_conf(self):
        from spc_lab import stats
        with self.assertRaises(stats.StatsError):
            stats.wilcoxon([1.0, 2.0, 3.0], conf=1.0)

    def test_front_end_uses_backend_conf(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parents[1] / "spc_lab/studio/static/analysis.js").read_text("utf-8")
        self.assertNotIn("verdict(r.p))", js)
        self.assertIn("verdict(r.p, 1 - (r.conf", js)


class MultivariateDefaultArl0(unittest.TestCase):
    """F4、F5：可解释报警页和神经网络结构页的默认 ARL₀ 按维数取（单变量 370、多变量 200）。"""

    def test_alarm_backend_default(self):
        from collections import OrderedDict
        from spc_lab.studio import analysis
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(11)
        X = rng.normal(size=(400, 3))
        X[300:, 0] += 3
        ds = STORE.add("ARL0 默认测试", OrderedDict([("a", X[:, 0]), ("b", X[:, 1]), ("c", X[:, 2])]), "simulated", {})
        mv = analysis.explain_alarm({"dataset": ds.id, "columns": ["a", "b", "c"], "ref_rows": 200})
        uv = analysis.explain_alarm({"dataset": ds.id, "columns": ["a"], "ref_rows": 200})
        self.assertAlmostEqual(mv["arl0"], 200)
        self.assertAlmostEqual(uv["arl0"], 370)
        given = analysis.explain_alarm({"dataset": ds.id, "columns": ["a", "b"], "ref_rows": 200, "arl0": 500})
        self.assertAlmostEqual(given["arl0"], 500)

    def test_front_end_defaults(self):
        from pathlib import Path
        st = Path(__file__).resolve().parents[1] / "spc_lab/studio/static"
        alarm = (st / "alarm.js").read_text("utf-8")
        self.assertIn("alDefaultArl0", alarm)
        self.assertNotIn('|| 370', alarm)
        self.assertIn('dataset.userSet', alarm)       # 用户改过就不再自动切换
        nn = (st / "nnarch.js").read_text("utf-8")
        self.assertNotIn('|| 200', nn)
        self.assertNotIn('nnNum("nnTarget", 200', nn)


def json_text(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
