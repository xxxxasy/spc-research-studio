"""控制图优化设计（第 6 批）：马尔可夫链 ARL、遗传算法 / 粒子群 / 模拟退火、统计设计和经济设计。"""
import http.client
import json
import math
import threading
import unittest

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.stats import optimize as O
    from spc_lab.stats import StatsError
    from spc_lab.studio import analysis, interpret
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class MarkovArlTests(unittest.TestCase):
    """与常见文献表格（Lucas & Saccucci 1990 的 EWMA 表，Montgomery 教材的 CUSUM 表）比较。"""

    def test_ewma_table(self):
        for lam, L, a0, a1 in [(0.1, 2.814, 500, 10.3), (0.05, 2.615, 500, 11.4), (0.4, 3.054, 500, 14.3)]:
            self.assertAlmostEqual(O.arl_ewma(lam, L, 0.0) / a0, 1, delta=0.01)
            self.assertAlmostEqual(O.arl_ewma(lam, L, 1.0) / a1, 1, delta=0.01)

    def test_cusum_table(self):
        self.assertAlmostEqual(O.arl_cusum(0.5, 4.0, 0.0), 168, delta=2)
        self.assertAlmostEqual(O.arl_cusum(0.5, 4.0, 1.0), 8.38, delta=0.1)
        self.assertAlmostEqual(O.arl_cusum(0.5, 5.0, 0.0), 465, delta=5)
        self.assertAlmostEqual(O.arl_cusum(0.5, 5.0, 1.0), 10.4, delta=0.1)

    def test_shewhart(self):
        self.assertAlmostEqual(O.arl_shewhart(3.0, 0.0), 370.4, delta=0.5)
        self.assertAlmostEqual(O.arl_shewhart(3.0, 1.0), 43.9, delta=0.2)

    def test_arl_decreases_with_shift(self):
        a = [O.arl_ewma(0.2, 2.86, d) for d in (0, 0.5, 1, 2)]
        self.assertTrue(all(x > y for x, y in zip(a, a[1:])))

    def test_calibrate(self):
        L = O.calibrate("ewma", 0.2, 370)
        self.assertAlmostEqual(O.arl_ewma(0.2, L, 0.0), 370, delta=1)
        h = O.calibrate("cusum", 0.5, 370)
        self.assertAlmostEqual(O.arl_cusum(0.5, h, 0.0), 370, delta=1)

    def test_monte_carlo_agrees(self):
        sim = O.simulate_arl("ewma", [0.1, 2.814], [0.0, 1.0], reps=1500, seed=4)
        for row in sim:
            self.assertLess(abs(row["arl_mc"] - row["arl_markov"]), 4 * row["se"] + 0.02 * row["arl_markov"], row)
        sim = O.simulate_arl("cusum", [0.5, 4.0], [1.0], reps=1500, seed=5)
        self.assertLess(abs(sim[0]["arl_mc"] - sim[0]["arl_markov"]), 4 * sim[0]["se"] + 0.2)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class OptimizerTests(unittest.TestCase):
    """在已知最优点的函数上检验四种方法。"""

    @staticmethod
    def sphere(x):
        return float((x[0] - 1.3) ** 2 + 2 * (x[1] + 0.7) ** 2)

    def test_each_method_finds_minimum(self):
        for m in ("ga", "pso", "sa", "grid"):
            r = O.minimize(m, self.sphere, [-5, -5], [5, 5], budget=800, seed=3)
            self.assertLess(r["f"], 0.05, m)
            self.assertLessEqual(r["evals"], 800)

    def test_rastrigin_stochastic_methods(self):
        def rast(x):
            return float(20 + sum(v * v - 10 * math.cos(2 * math.pi * v) for v in x))
        for m in ("ga", "pso"):
            r = O.minimize(m, rast, [-5.12, -5.12], [5.12, 5.12], budget=3000, seed=1)
            self.assertLess(r["f"], 1.1, m)   # 全局最小 0；局部最小至少为 1

    def test_integer_variable_and_bounds(self):
        r = O.minimize("ga", lambda x: (x[0] - 3.4) ** 2 + (x[1] - 0.5) ** 2, [1, 0], [9, 1], integer=[True, False], budget=400, seed=2)
        self.assertEqual(r["x"][0], 3)
        self.assertTrue(0 <= r["x"][1] <= 1)

    def test_same_seed_same_result(self):
        a = O.minimize("sa", self.sphere, [-5, -5], [5, 5], budget=300, seed=9)
        b = O.minimize("sa", self.sphere, [-5, -5], [5, 5], budget=300, seed=9)
        self.assertEqual(list(a["x"]), list(b["x"]))

    def test_history_is_nonincreasing(self):
        r = O.minimize("pso", self.sphere, [-5, -5], [5, 5], budget=400, seed=1)
        fs = [p[1] for p in r["history"]]
        self.assertTrue(all(x >= y for x, y in zip(fs, fs[1:])))

    def test_errors(self):
        with self.assertRaises(StatsError):
            O.minimize("nope", self.sphere, [0, 0], [1, 1])
        with self.assertRaises(StatsError):
            O.minimize("ga", self.sphere, [0, 0], [1, 0])
        with self.assertRaises(StatsError):
            O.minimize("ga", self.sphere, [0, 0], [1, 1], budget=10)

    def test_failing_objective_is_survived(self):
        def f(x):
            if x[0] < 0:
                raise ZeroDivisionError
            return float(x[0] ** 2)
        r = O.minimize("ga", f, [-1], [1], budget=200, seed=1)
        self.assertTrue(math.isfinite(r["f"]))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class StatisticalDesignTests(unittest.TestCase):
    def test_ewma_classic(self):
        r = O.statistical_design("ewma", delta=1.0, arl0=370, methods=["ga", "pso"], budget=300, seed=1)
        best = r["best"]
        self.assertAlmostEqual(best["arl0"], 370, delta=3)
        self.assertLessEqual(best["arl1"], r["reference"]["arl1"] + 1e-6)
        self.assertTrue(0.08 <= best["x"]["λ"] <= 0.25, best)
        self.assertLess(best["arl1"], 9.8)
        self.assertEqual(len(r["landscape"]["x"]), 21)
        self.assertEqual(len(r["curve"]["series"]), 2)

    def test_cusum_k_near_half_delta(self):
        r = O.statistical_design("cusum", delta=1.0, arl0=370, methods=["ga"], budget=300, seed=2)
        self.assertAlmostEqual(r["best"]["x"]["k"], 0.5, delta=0.12)
        self.assertAlmostEqual(r["best"]["arl0"], 370, delta=3)

    def test_polish_never_worse(self):
        r = O.statistical_design("ewma", delta=1.0, arl0=370, methods=["sa"], budget=200, seed=3)
        run = r["runs"][0]
        if run.get("raw") and run["raw"]["feasible"]:
            self.assertLessEqual(run["arl1"], run["raw"]["arl1"] + 1e-6)

    def test_shift_range(self):
        r = O.statistical_design("ewma", delta=0.5, delta_hi=2.0, arl0=370, methods=["pso"], budget=200, seed=1)
        self.assertEqual(len(r["shifts"]), 8)
        self.assertLess(r["best"]["x"]["λ"], 0.2)   # 小偏移为主时 λ 偏小

    def test_verify(self):
        r = O.statistical_design("ewma", delta=1.0, arl0=370, methods=["grid"], budget=100, seed=1, verify=800)
        self.assertEqual(len(r["verify"]), 2)

    def test_errors(self):
        with self.assertRaises(StatsError):
            O.statistical_design("shewhart")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class EconomicDesignTests(unittest.TestCase):
    def brute(self, p, min_arl0=None):
        best = (math.inf, None)
        for n in range(2, 11):
            for h in np.arange(0.3, 1.5, 0.01):
                for L in np.arange(2.3, 3.7, 0.01):
                    c = O.econ_cost(n, h, L, p)
                    if min_arl0 and c["arl0"] < min_arl0:
                        continue
                    if c["cost"] < best[0]:
                        best = (c["cost"], (n, h, L))
        return best

    def test_matches_brute_force(self):
        r = O.economic_design(methods=["ga", "pso"], budget=1500, seed=1)
        bf = self.brute(dict(O.ECON_DEFAULT))
        self.assertLess(r["best"]["objective"], bf[0] * 1.003)
        self.assertEqual(r["best"]["x"]["n"], bf[1][0])
        self.assertLess(r["best"]["objective"], r["reference"]["cost"])

    def test_cost_parts_add_up(self):
        c = O.econ_cost(5, 1.0, 3.0, dict(O.ECON_DEFAULT))
        self.assertAlmostEqual(c["quality"] + c["sampling"] + c["repair"] + c["false_alarm"], c["cost"], places=9)
        self.assertAlmostEqual(c["arl0"], 370.4, delta=0.5)

    def test_arl0_constraint(self):
        r = O.economic_design(methods=["ga"], budget=1200, seed=2, min_arl0=500)
        self.assertGreaterEqual(r["best"]["arl0"], 500 * 0.999)

    def test_costlier_false_alarms_widen_limits(self):
        a = O.economic_design(methods=["pso"], budget=1200, seed=1)
        b = O.economic_design(params={"Y": 2000}, methods=["pso"], budget=1200, seed=1)
        self.assertGreater(b["best"]["x"]["L"], a["best"]["x"]["L"])

    def test_errors(self):
        for kw in ({"params": {"theta": 0}}, {"params": {"C1": -1}}, {"n_max": 1}, {"h_range": (2, 1)}, {"methods": ["x"]}):
            with self.assertRaises(StatsError, msg=kw):
                O.economic_design(**kw)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class OptimizeApiTests(unittest.TestCase):
    def test_statistical_with_interpretation(self):
        r = analysis.optimize({"problem": "statistical", "chart": "ewma", "delta": 1, "arl0": 370, "budget": 150,
                               "methods": ["ga", "grid"], "seed": 1})
        self.assertIn("headline", r["interpretation"]["zh"])
        self.assertTrue(r["interpretation"]["en"]["headline"])
        json.dumps(r)

    def test_economic_with_interpretation(self):
        r = analysis.optimize({"problem": "economic", "budget": 300, "methods": ["pso"], "params": {"C1": 150}})
        self.assertEqual(r["params"]["C1"], 150)
        self.assertIn("headline", r["interpretation"]["zh"])
        json.dumps(r)

    def test_bad_input(self):
        bad = [{"problem": "x"}, {"problem": "statistical", "methods": ["ga", "ga2"]}, {"problem": "statistical", "budget": 99999},
               {"problem": "statistical", "bounds1": [1]}, {"problem": "economic", "params": "x"},
               {"problem": "statistical", "delta": "abc"}]
        for req in bad:
            with self.assertRaises(InputError, msg=req):
                analysis.optimize(req)

    def test_explain_strips_bulky_parts(self):
        from spc_lab.studio import assistant
        r = analysis.optimize({"problem": "statistical", "budget": 100, "methods": ["grid"]})
        d = assistant._strip_deep(r)
        self.assertNotIn("landscape", d)
        self.assertIn("x", d["best"])
        self.assertIn("optimize", assistant.EXPLAIN_KINDS)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class OptimizeServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("POST", "/api/optimize", body=json.dumps(body).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, raw

    def test_route(self):
        st, raw = self.req({"problem": "economic", "budget": 200, "methods": ["ga"]})
        self.assertEqual(st, 200, raw)
        self.assertIn("best", json.loads(raw))
        st, _ = self.req({"problem": "nope"})
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
