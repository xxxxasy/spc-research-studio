"""机器学习辅助优化（stats/surrogate.py）：高斯过程、期望改进、贝叶斯优化与 GP 代理辅助 GA / PSO。"""
import math
import unittest

import numpy as np

from spc_lab.stats import optimize as opt
from spc_lab.stats import surrogate as sg
from spc_lab.stats._util import StatsError


def branin(x):
    """Branin 函数 + 1（全局最小值 0.397887 + 1，三个最小点），取正数以便对数变换。"""
    a, b, c, r, s, t = 1, 5.1 / (4 * math.pi ** 2), 5 / math.pi, 6, 10, 1 / (8 * math.pi)
    return a * (x[1] - b * x[0] ** 2 + c * x[0] - r) ** 2 + s * (1 - t) * math.cos(x[0]) + s + 1.0


BR_LO, BR_HI, BR_MIN = [-5.0, 0.0], [10.0, 15.0], 1.397887


class GaussianProcessTests(unittest.TestCase):
    def test_normal_cdf_and_ei(self):
        z = np.linspace(-8, 8, 161)
        ref = np.array([0.5 * math.erfc(-v / math.sqrt(2)) for v in z])
        np.testing.assert_allclose(sg._ncdf(z), ref, atol=2e-7)
        mu, sd, best = np.array([0.0, 1.0, -1.0]), np.array([1.0, 0.5, 2.0]), 0.2
        zz = (best - mu) / sd
        ref = (best - mu) * np.array([0.5 * math.erfc(-v / math.sqrt(2)) for v in zz]) + sd * np.exp(-zz ** 2 / 2) / math.sqrt(2 * math.pi)
        np.testing.assert_allclose(sg.expected_improvement(mu, sd, best), ref, atol=1e-7)
        self.assertTrue(np.all(sg.expected_improvement(np.array([5.0]), np.array([1e-20]), 0.0) == 0.0))

    def test_matern_kernel(self):
        rng = np.random.default_rng(0)
        A = rng.random((30, 2))
        K = sg.matern52(A, A, np.array([0.3, 0.7]))
        np.testing.assert_allclose(np.diag(K), 1.0)
        np.testing.assert_allclose(K, K.T, atol=1e-12)
        self.assertGreater(np.linalg.eigvalsh(K).min(), -1e-10)
        r = np.linalg.norm((A[0] - A[1]) / [0.3, 0.7])
        self.assertAlmostEqual(K[0, 1], (1 + math.sqrt(5) * r + 5 * r * r / 3) * math.exp(-math.sqrt(5) * r))

    def test_interpolates_and_loo_matches_refit(self):
        rng = np.random.default_rng(1)
        X = rng.uniform(0, 1, (25, 2))
        y = np.sin(5 * X[:, 0]) + X[:, 1] ** 2
        gp = sg.GP([0, 0], [1, 1]).fit(X, y)
        mu, sd = gp.predict(X)
        np.testing.assert_allclose(mu, y, atol=0.05)
        loo_mu, loo_sd = gp.loo()
        for i in (0, 7, 13):
            keep = np.arange(25) != i
            g = sg.GP([0, 0], [1, 1])
            g.ls, g.g = gp.ls.copy(), gp.g
            g.fit(X[keep], y[keep], tune=False)
            # 留一法公式（同一组超参数、同一个 y 标准化）与真正去掉一个点重拟合一致
            g.ym, g.ys = gp.ym, gp.ys
            g.alpha = g.Linv.T @ (g.Linv @ ((y[keep] - gp.ym) / gp.ys))
            m_i, _ = g.predict(X[i:i + 1])
            self.assertAlmostEqual(float(m_i[0]), float(loo_mu[i]), places=6)

    def test_input_validation(self):
        with self.assertRaises(ValueError):
            sg.GP([0, 1], [1, 1])
        with self.assertRaises(ValueError):
            sg.GP([0], [1, 2])
        with self.assertRaises(ValueError):
            sg.GP([0, 0], [1, 1]).fit(np.zeros((5, 2)), np.zeros(4))
        with self.assertRaises(ValueError):
            sg.GP([0, 0], [1, 1]).fit(np.zeros((5, 3)), np.zeros(5))
        with self.assertRaises(ValueError):
            sg.GP([0], [1]).fit(np.array([[0.1], [0.5]]), np.array([1.0, np.nan]))
        with self.assertRaises(StatsError):
            opt.minimize("bayes", branin, BR_LO, BR_HI, budget=40)
        with self.assertRaises(StatsError):
            opt.minimize("bo", branin, [0, 0], [0, 1], budget=40)
        with self.assertRaises(StatsError):
            opt.minimize("bo", branin, BR_LO, BR_HI, budget=5)
        with self.assertRaises(StatsError):
            opt._methods(["bo", "nope"])


class OptimizerTests(unittest.TestCase):
    def test_bo_beats_random_search_on_branin(self):
        budget = 40
        res = opt.minimize("bo", branin, BR_LO, BR_HI, budget=budget, seed=1)
        self.assertEqual(res["evals"], budget)
        self.assertLess(res["f"], BR_MIN + 0.05)
        rnd = []
        for s in range(10):
            rng = np.random.default_rng(100 + s)
            X = np.array(BR_LO) + rng.random((budget, 2)) * (np.array(BR_HI) - BR_LO)
            rnd.append(min(branin(x) for x in X))
        self.assertLess(res["f"], np.median(rnd))
        self.assertLess(res["f"] - BR_MIN, 0.2 * (min(rnd) - BR_MIN) + 1e-3)

    def test_seed_reproduces(self):
        for m in ("bo", "ga_gp", "pso_gp"):
            with self.subTest(method=m):
                a = opt.minimize(m, branin, BR_LO, BR_HI, budget=60, seed=4)
                b = opt.minimize(m, branin, BR_LO, BR_HI, budget=60, seed=4)
                np.testing.assert_array_equal(a["x"], b["x"])
                self.assertEqual(a["history"], b["history"])
                c = opt.minimize(m, branin, BR_LO, BR_HI, budget=60, seed=5)
                self.assertFalse(np.array_equal(a["x"], c["x"]))

    def test_gp_assisted_ga_pso_use_budget_and_converge(self):
        sphere = lambda x: 1.0 + float(np.sum((x - 0.3) ** 2))
        for m in ("ga_gp", "pso_gp"):
            with self.subTest(method=m):
                r = opt.minimize(m, sphere, [-2, -2, -2], [2, 2, 2], budget=240, seed=2)
                self.assertEqual(r["evals"], 240)
                self.assertLess(r["f"], 1.0 + 1e-3)
                s = r["surrogate"]
                self.assertGreater(s["n"], 50)
                self.assertGreater(s["loo"]["r2_log"], 0.9)

    def test_integer_parameters_terminate(self):
        f = lambda x: 1.0 + (x[0] - 3) ** 2 + (x[1] - 0.5) ** 2
        for m in ("bo", "ga_gp", "pso_gp"):
            with self.subTest(method=m):
                r = opt.minimize(m, f, [1, 0], [6, 1], integer=[True, False], budget=80, seed=1)
                self.assertEqual(r["x"][0], 3.0)
                self.assertLessEqual(r["evals"], 80)

    def test_slices_describe_the_final_surrogate(self):
        r = opt.minimize("bo", branin, BR_LO, BR_HI, budget=30, seed=3)
        sl = r["surrogate"]["slices"]
        self.assertEqual([s["dim"] for s in sl], [0, 1])
        for s in sl:
            self.assertEqual(len(s["x"]), len(s["mean"]))
            self.assertTrue(all(lo <= m <= hi for lo, m, hi in zip(s["lo"], s["mean"], s["hi"])))
            self.assertAlmostEqual(max(s["ei"]), 1.0)
            self.assertAlmostEqual(s["best_f"], r["f"])
        self.assertAlmostEqual(sl[0]["best_x"], float(r["x"][0]))

    def test_constraint_penalty_handled(self):
        # 罚函数式约束：x0 + x1 ≥ 1，否则 1e4 起罚（与统计设计相同的写法）
        def f(x):
            v = 1.0 + (x[0] - 0.2) ** 2 + (x[1] - 0.2) ** 2
            return v if x[0] + x[1] >= 1 else 1e4 + v
        r = opt.minimize("bo", f, [0, 0], [1, 1], budget=50, seed=1)
        self.assertGreaterEqual(r["x"].sum(), 1 - 1e-9)
        self.assertLess(r["f"], 1.0 + 0.18 + 0.06)        # 约束最优值 1.18（x = (0.5, 0.5)），50 次评价内接近即可
        self.assertGreater(r["surrogate"]["n_infeasible"], 0)


class DesignIntegrationTests(unittest.TestCase):
    def test_statistical_design_with_surrogate_methods(self):
        r = opt.statistical_design("ewma", 1.0, arl0=370, methods=["ga", "bo", "pso_gp"], budget=120, seed=1)
        runs = {rw["method"]: rw for rw in r["runs"]}
        self.assertNotIn("surrogate", runs["ga"])
        for m in ("bo", "pso_gp"):
            self.assertTrue(runs[m]["feasible"])
            self.assertEqual(len(runs[m]["surrogate"]["slices"]), 2)
        self.assertLess(abs(runs["bo"]["arl1"] / runs["ga"]["arl1"] - 1), 0.05)

    def test_analysis_endpoint_accepts_all_seven_methods(self):
        from spc_lab.studio import analysis
        from spc_lab.studio.api import InputError
        r = analysis.optimize({"problem": "economic", "methods": list(opt.METHODS), "budget": 60, "seed": 2})
        self.assertEqual(len(r["runs"]), 7)
        with self.assertRaises(InputError):
            analysis.optimize({"problem": "economic", "methods": list(opt.METHODS) + ["ga"], "budget": 60})


if __name__ == "__main__":
    unittest.main()


class FrontEndNodeTests(unittest.TestCase):
    """在 node 的小假 DOM 里跑 opt.js：代理模型的剖面图、留一法图和收敛曲线（虚线 = GP 辅助版）。"""

    def test_render_surrogate_panel(self):
        import json
        from tests.test_panels import HAVE_NODE, run_node
        if not HAVE_NODE:
            self.skipTest("需要 node")
        r = opt.statistical_design("ewma", 1.0, arl0=370, methods=["ga", "bo", "ga_gp"], budget=80, seed=1)
        r["interpretation"] = None
        out = run_node("""
global.FigStyle = undefined;
for (const m of ["createElement", "createElementNS"]) { const f = document[m].bind(document);
  document[m] = (...a) => { const e = f(...a); e.style.setProperty = (k, v) => { e.style[k] = v; }; return e; }; } global.insightBlock = () => el("div");
for (const f of ["cc.js"]) { try { vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f }); } catch (e) {} }
vm.runInThisContext(fs.readFileSync(dir + "/opt.js", "utf8"), { filename: "opt.js" });
const box = el("div"); renderOpt(%s, box);
const dashed = box.querySelectorAll("path").filter(p => p.getAttribute("stroke-dasharray") === "6 3").length;
console.log(JSON.stringify({ svgs: box.querySelectorAll("svg").length, dashed, opts: box.querySelectorAll("option").length,
  text: box.textContent.includes("代理模型") }));
""" % json.dumps(r))
        self.assertTrue(out["text"])
        self.assertEqual(out["opts"], 2)          # 两个用了代理模型的方法可选
        self.assertGreaterEqual(out["dashed"], 1)  # GA+GP 的收敛曲线是虚线
        self.assertGreaterEqual(out["svgs"], 6)    # 收敛、地形、ARL 曲线、两张剖面、留一法
