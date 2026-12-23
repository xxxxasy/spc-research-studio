"""经典控制图（spc_lab.stats.control）与控制图接口、智能解读的测试。"""
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.stats import StatsError
from spc_lab.stats import control as C
from spc_lab.stats.capability import c4, d2


class ConstantTests(unittest.TestCase):
    def test_textbook_factors(self):
        # Montgomery 附表 VI 的常用系数
        table = {2: (1.880, 3.267, 3.267, 2.659), 5: (0.577, 2.114, 2.089, 1.427), 10: (0.308, 1.777, 1.716, 0.975)}
        for n, (a2, d4, b4, a3) in table.items():
            self.assertAlmostEqual(3 / (d2(n) * n ** 0.5), a2, delta=0.002)
            self.assertAlmostEqual(1 + 3 * C.d3(n) / d2(n), d4, delta=0.002)
            self.assertAlmostEqual(1 + 3 * np.sqrt(1 - c4(n) ** 2) / c4(n), b4, delta=0.002)
            self.assertAlmostEqual(3 / (c4(n) * n ** 0.5), a3, delta=0.002)

    def test_d3_table_matches_simulation(self):
        rng = np.random.default_rng(11)
        for n in (2, 5, 12, 25):
            rg = np.ptp(rng.standard_normal((120000, n)), axis=1)
            self.assertAlmostEqual(rg.std(), C.d3(n), delta=0.006)
        with self.assertRaises(StatsError):
            C.d3(26)


class RuleTests(unittest.TestCase):
    def rr(self, y, tests):
        y = np.asarray(y, float)
        return C.run_rules(y, np.zeros(len(y)), np.ones(len(y)), tests)

    def test_each_rule_triggers_at_the_right_point(self):
        self.assertEqual(self.rr([0, 3.2, 0, -3.1], [1]), {1: [1, 3]})
        self.assertEqual(self.rr([0.5] * 8, [2]), {})
        self.assertEqual(self.rr([0.5] * 9, [2]), {2: [8]})
        self.assertEqual(self.rr([0, .1, .2, .3, .4], [3]), {})
        self.assertEqual(self.rr([0, .1, .2, .3, .4, .5], [3]), {3: [5]})
        self.assertEqual(self.rr([(-1) ** i * .5 for i in range(13)], [4]), {})
        self.assertEqual(self.rr([(-1) ** i * .5 for i in range(14)], [4]), {4: [13]})
        self.assertEqual(self.rr([2.5, 0, 2.5], [5]), {5: [2]})
        self.assertEqual(self.rr([2.5, 0, -2.5], [5]), {})
        self.assertEqual(self.rr([1.5, 1.5, 0, 1.5, 1.5], [6]), {6: [4]})
        self.assertEqual(self.rr([0.2] * 14, [7]), {})
        self.assertEqual(self.rr([0.2] * 15, [7]), {7: [14]})
        self.assertEqual(self.rr([1.5, -1.5] * 4, [8]), {8: [7]})

    def test_missing_points_break_counts(self):
        # 缺失点打断连续计数（与函数说明一致）：5 点 + 缺失 + 4 点不算“连续 9 点”；缺失后重新数满 9 点才报警
        y = [0.5] * 5 + [np.nan] + [0.5] * 4
        self.assertEqual(self.rr(y, [2]), {})
        y = [0.5] * 5 + [np.nan] + [0.5] * 9
        self.assertEqual(self.rr(y, [2]), {2: [14]})

    def test_rule1_false_alarm_rate(self):
        rng = np.random.default_rng(3)
        x = rng.standard_normal(200000)
        res = C.individuals(x[:5000], rules="1", mu=0.0, sigma=1.0)
        self.assertEqual(res["panels"][0]["tests"], [1])
        frac = np.mean(np.abs(x) > 3)
        self.assertAlmostEqual(frac, 0.0027, delta=0.0004)

    def test_rule_sets(self):
        self.assertEqual(C._tests("we"), [1, 2, 5, 6])
        self.assertEqual(C._tests("nelson", dispersion=True), [1, 2, 3, 4])
        self.assertEqual(C._tests([6, 1]), [1, 6])
        with self.assertRaises(StatsError):
            C._tests([9])


class VariableChartTests(unittest.TestCase):
    def test_individuals_limits(self):
        x = np.array([10, 12, 11, 13, 12, 11, 10, 12, 13, 11.0])
        res = C.individuals(x)
        mrbar = np.mean(np.abs(np.diff(x)))
        sig = mrbar / d2(2)
        i, mr = res["panels"]
        self.assertAlmostEqual(i["ucl"][0], x.mean() + 3 * sig, places=3)
        self.assertAlmostEqual(mr["cl"][0], mrbar, places=3)
        self.assertAlmostEqual(mr["ucl"][0], 3.267 * mrbar, delta=0.01 * mrbar)
        self.assertIsNone(mr["y"][0])
        self.assertEqual(mr["lcl"][0], 0.0)

    def test_phase1_uses_first_points_only(self):
        rng = np.random.default_rng(5)
        x = np.r_[rng.normal(0, 1, 50), rng.normal(3, 1, 50)]
        res = C.individuals(x, rules="1", phase1=50)
        self.assertAlmostEqual(res["estimates"]["mean"], x[:50].mean(), places=4)
        i = res["panels"][0]
        self.assertGreater(sum(1 for f in i["flagged"] if f["i"] >= 50), 10)
        self.assertEqual(sum(1 for f in i["flagged"] if f["i"] < 50), 0)

    def test_xbar_r_and_s(self):
        rng = np.random.default_rng(7)
        x = rng.normal(5, 2, 125)
        r = C.xbar_chart(x, size=5, spread="r")
        subs = x.reshape(25, 5)
        sig = np.mean(np.ptp(subs, axis=1)) / d2(5)
        self.assertAlmostEqual(r["estimates"]["sigma"], sig, places=3)
        self.assertAlmostEqual(r["panels"][0]["ucl"][0], x.mean() + 3 * sig / np.sqrt(5), places=3)
        self.assertAlmostEqual(r["panels"][1]["ucl"][0], 2.114 * np.mean(np.ptp(subs, axis=1)), delta=0.01)
        s = C.xbar_chart(x, size=5, spread="s")
        sbar = np.mean(np.std(subs, axis=1, ddof=1))
        self.assertAlmostEqual(s["panels"][1]["ucl"][0], 2.089 * sbar, delta=0.01)
        self.assertAlmostEqual(abs(s["estimates"]["sigma"] - 2), 0, delta=0.4)

    def test_unequal_subgroups_vary_limits(self):
        rng = np.random.default_rng(9)
        groups = [g for g, n in enumerate([3, 5, 4, 6, 5, 3] * 4) for _ in range(n)]
        x = rng.normal(0, 1, len(groups))
        r = C.xbar_chart(x, groups=groups, spread="r")
        u = r["panels"][0]["ucl"]
        self.assertFalse(r["panels"][0]["constant_limits"])
        self.assertGreater(u[0], u[1])     # n=3 比 n=5 的限宽
        with self.assertRaises(StatsError):
            C.xbar_chart(rng.normal(size=60), size=30, spread="r")

    def test_zmr_standardizes_each_part(self):
        rng = np.random.default_rng(2)
        x = np.r_[rng.normal(5, .1, 20), rng.normal(50, 2, 20)]
        res = C.zmr(x, ["A"] * 20 + ["B"] * 20)
        z = np.array(res["panels"][0]["y"])
        self.assertAlmostEqual(z[:20].mean(), 0, places=6)
        self.assertAlmostEqual(z[20:].mean(), 0, places=6)
        self.assertLess(abs(np.std(z) - 1), 0.5)
        with self.assertRaises(StatsError):
            C.zmr(np.r_[x, 7.0], ["A"] * 20 + ["B"] * 20 + ["C"])


class AttributeChartTests(unittest.TestCase):
    def test_p_np_limits(self):
        rng = np.random.default_rng(4)
        d = rng.binomial(100, 0.1, 30)
        p = C.attribute("p", d, 100)
        pbar = d.sum() / 3000
        self.assertAlmostEqual(p["panels"][0]["ucl"][0], pbar + 3 * np.sqrt(pbar * (1 - pbar) / 100), places=5)
        npc = C.attribute("np", d, 100)
        self.assertAlmostEqual(npc["panels"][0]["cl"][0], 100 * pbar, places=4)
        with self.assertRaises(StatsError):
            C.attribute("np", d, np.r_[np.full(29, 100), 50])
        sizes = np.r_[np.full(15, 50), np.full(15, 200)]
        pv = C.attribute("p", rng.binomial(sizes, 0.1), sizes)
        self.assertGreater(pv["panels"][0]["ucl"][0], pv["panels"][0]["ucl"][-1])

    def test_c_u_limits(self):
        rng = np.random.default_rng(6)
        c = rng.poisson(9, 30)
        res = C.attribute("c", c)
        cbar = c.mean()
        self.assertAlmostEqual(res["panels"][0]["ucl"][0], cbar + 3 * np.sqrt(cbar), places=4)
        self.assertAlmostEqual(res["panels"][0]["lcl"][0], max(0, cbar - 3 * np.sqrt(cbar)), places=4)
        units = rng.integers(2, 6, 30)
        u = C.attribute("u", rng.poisson(3 * units), units)
        self.assertEqual(len(set(u["panels"][0]["ucl"])) > 1, True)

    def test_laney_detects_overdispersion(self):
        rng = np.random.default_rng(8)
        plain = C.attribute("laney_p", rng.binomial(500, 0.05, 60), 500)
        self.assertLess(abs(plain["estimates"]["sigma_z"] - 1), 0.3)
        over = rng.binomial(5000, rng.beta(10, 190, 60))
        lp = C.attribute("laney_p", over, 5000)
        self.assertGreater(lp["estimates"]["sigma_z"], 2)
        p = C.attribute("p", over, 5000)
        self.assertGreater(p["estimates"]["dispersion"], 2)
        self.assertGreater(p["panels"][0]["n_flagged"], lp["panels"][0]["n_flagged"])


class OtherChartTests(unittest.TestCase):
    def test_run_chart(self):
        trend = C.run_chart(np.arange(30.0) + np.random.default_rng(1).normal(0, .1, 30))
        self.assertLess(trend["median_runs"]["p_clustering"], 0.01)
        osc = C.run_chart(np.array([(-1) ** i for i in range(30)], float))
        self.assertLess(osc["updown_runs"]["p_oscillation"], 0.01)
        self.assertLess(osc["median_runs"]["p_mixtures"], 0.01)
        with self.assertRaises(StatsError):
            C.run_chart([1, 2, 3])

    def test_pareto(self):
        cats = ["划伤"] * 50 + ["气泡"] * 30 + ["色差"] * 10 + ["变形"] * 5 + ["其他杂项"] * 3 + ["毛刺"] * 2
        p = C.pareto(cats)
        self.assertEqual([b["name"] for b in p["bars"][:3]], ["划伤", "气泡", "色差"])
        self.assertTrue(p["bars"][-1].get("other"))
        self.assertAlmostEqual(p["bars"][-1]["cum_pct"], 100.0)
        self.assertEqual(p["vital_few"], 2)
        w = C.pareto(["a", "b", "a"], [1, 10, 2], other_after=1.0)
        self.assertEqual(w["bars"][0], {"name": "b", "count": 10.0, "pct": 76.92, "cum_pct": 76.92})


class EndpointTests(unittest.TestCase):
    def setUp(self):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(10)
        x = np.r_[rng.normal(10, .01, 90), rng.normal(10.03, .01, 35)]
        self.ds = STORE.add("控制图测试", OrderedDict(
            x=x, g=np.repeat(np.arange(1, 26), 5).astype(float),
            d=rng.binomial(80, .06, 125).astype(float), cat=np.array([float(i % 4) for i in range(125)])), "simulated").id

    def call(self, **req):
        from spc_lab.studio.analysis import control_chart
        return control_chart({"dataset": self.ds, **req})

    def test_charts_and_interpretation(self):
        from spc_lab.studio.api import InputError
        r = self.call(chart="xbar_r", column="x", by="g")
        self.assertEqual([p["key"] for p in r["panels"]], ["Xbar", "R"])
        self.assertIn(r["interpretation"]["level"], ("bad", "warn"))
        self.assertTrue(r["interpretation"]["en"]["headline"])
        r = self.call(chart="imr", column="x", phase1=90, rules="1")
        self.assertEqual(r["estimates"]["phase1"], 90)
        self.assertEqual(r["interpretation"]["level"], "bad")
        r = self.call(chart="p", column="d", size=80)
        self.assertEqual(r["panels"][0]["key"], "P")
        r = self.call(chart="pareto", column="cat")
        self.assertEqual(r["n_categories"], 4)
        r = self.call(chart="run", column="x")
        self.assertEqual(r["interpretation"]["level"], "warn")
        with self.assertRaises(InputError):
            self.call(chart="p", column="d")
        with self.assertRaises(InputError):
            self.call(chart="zmr", column="x")
        with self.assertRaises(InputError):
            self.call(chart="nope", column="x")

    def test_in_control_reads_good(self):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(12)
        ds = STORE.add("受控", OrderedDict(x=rng.normal(0, 1, 100)), "simulated").id
        from spc_lab.studio.analysis import control_chart
        r = control_chart({"dataset": ds, "chart": "imr", "column": "x", "rules": "1"})
        self.assertEqual(r["interpretation"]["level"], "good")

    def test_ai_tool_summarizes(self):
        import json
        from spc_lab.studio import assistant as A
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(13)
        ds = STORE.add("AI 控制图", OrderedDict(x=rng.normal(0, 1, 400)), "simulated").id
        self.assertIn("control_chart", A.TOOL_INDEX)
        self.assertIn("control_chart", A.EXPLAIN_KINDS)
        ok, text = A.run_tool("control_chart", {"dataset": ds, "chart": "imr", "column": "x"})
        self.assertTrue(ok)
        r = json.loads(text)
        self.assertEqual([p["key"] for p in r["panels"]], ["I", "MR"])
        self.assertNotIn("y", r["panels"][0])          # 不把几百个点交给模型
        self.assertIn("headline", r["interpretation"])  # 只给中文解读
        ok, text = A.run_tool("control_chart", {"dataset": ds, "chart": "p", "column": "x"})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
