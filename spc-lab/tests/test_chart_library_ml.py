"""机器学习控制图（第 3 批）的测试：参考实现、求解器最优性条件、梯度、向量化、引擎接入与校准。"""
import math
import unittest

import numpy as np

from spc_lab.charts import REGISTRY, get_chart
from spc_lab.charts.ml import _c, smo_svdd
from spc_lab.engine.charts import ChartSpec, ChartState
from spc_lab.engine.metrics import summarize
from spc_lab.engine.path import chart_on_path, simulate_path
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import PURPOSE, calibrate_h, judge_ic, make_rng, simulate_run_lengths

ML = [k for k, c in REGISTRY.items() if c.family == "ml"]
ML5 = ["autoencoder", "isolation_forest", "kde", "knn", "svdd"]   # 第 3 批；第 4 批（ml_extra.py）见 test_ml_extra.py


def lib(method, **params):
    return ChartSpec(type="library", method=method, params=params)


def train_data(m=300, p=3, seed=0):
    rng = np.random.default_rng(seed)
    cov = 0.5 * np.ones((p, p)) + 0.5 * np.eye(p)
    return rng.multivariate_normal(np.zeros(p), cov, m)


class RegistryTests(unittest.TestCase):
    def test_five_methods_registered(self):
        self.assertTrue(set(ML5) <= set(ML))
        for k in ML:
            d = REGISTRY[k]().describe()
            self.assertEqual(d["family"], "ml")
            self.assertIn("smooth", [p["name"] for p in d["params"]])

    def test_must_fit_first_and_bad_training_data(self):
        with self.assertRaises(ValueError):
            get_chart("knn", {}).statistic(np.zeros(5))
        with self.assertRaises(ValueError):
            get_chart("knn", {}).fit(np.zeros((10, 2)))
        with self.assertRaises(ValueError):
            get_chart("knn", {}).fit(np.c_[np.random.default_rng(0).standard_normal(50), np.ones(50)])
        with self.assertRaises(ValueError):
            get_chart("autoencoder", {}).fit(np.random.default_rng(0).standard_normal(100))
        with self.assertRaises(ValueError):
            get_chart("autoencoder", {"bottleneck": 3}).fit(train_data(p=3))
        with self.assertRaises(ValueError):
            get_chart("knn", {"k": 0})


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.X = train_data()
        self.U = np.random.default_rng(1).standard_normal((40, 3)) * 1.5

    def std(self, c, A):
        return (A - c.mu) / c.sd

    def test_knn_matches_brute_force(self):
        c = get_chart("knn", {"k": 7}).fit(self.X)
        Z, V = self.std(c, self.X), self.std(c, self.U)
        ref = [np.mean(np.sort(np.linalg.norm(Z - v, axis=1))[:7]) for v in V]
        np.testing.assert_allclose(c.statistic(self.U), ref, rtol=1e-9, atol=1e-9)
        loo = [np.mean(np.sort(np.linalg.norm(np.delete(Z, i, 0) - Z[i], axis=1))[:7]) for i in range(len(Z))]
        np.testing.assert_allclose(c.train_scores, loo, rtol=1e-9, atol=1e-9)

    def test_kde_matches_brute_force(self):
        c = get_chart("kde", {"bw_scale": 0.7}).fit(self.X)
        Z, V = self.std(c, self.X), self.std(c, self.U)
        b = 0.7 * len(Z) ** (-1 / 7)
        ref = [-math.log(np.mean(np.exp(-np.sum((Z - v) ** 2, axis=1) / (2 * b * b)))) for v in V]
        np.testing.assert_allclose(c.statistic(self.U), ref, rtol=1e-9)
        far = c.statistic(np.full((1, 3), 50.0))[0]  # 远离数据时不下溢为 inf
        self.assertTrue(np.isfinite(far) and far > 100)

    def test_isolation_forest_paths(self):
        self.assertAlmostEqual(float(_c(256)), 2 * (math.log(255) + 0.5772156649015329) - 2 * 255 / 256)
        self.assertEqual(float(_c(2)), 1.0)
        self.assertEqual(float(_c(1)), 0.0)
        c = get_chart("isolation_forest", {"n_trees": 30, "subsample": 64}).fit(self.X)
        V = self.std(c, self.U)
        # 逐点逐树用纯 Python 递归遍历，与向量化结果比对
        for i in range(5):
            for t, root in enumerate(c.roots[:10]):
                node, depth = int(root), 0
                while c.left[node] != node:
                    node = int(c.left[node] + (V[i, c.feat[node]] >= c.thr[node]))
                    depth += 1
                self.assertAlmostEqual(c.path_lengths(V[i:i + 1])[0, t], depth + c.leaf_adj[node])
        s = c.statistic(np.vstack([np.zeros(3), np.full(3, 8.0)]))
        self.assertTrue(0 < s[0] < 0.55 < s[1] < 1)

    def test_svdd_solution_satisfies_kkt(self):
        rng = np.random.default_rng(2)
        Z = rng.standard_normal((120, 2))
        K = np.exp(-np.sum((Z[:, None] - Z[None]) ** 2, axis=2) / 2.0)
        C = 1 / (0.1 * 120)
        a, it = smo_svdd(K, C, 100000)
        self.assertLess(it, 100000)
        self.assertAlmostEqual(a.sum(), 1.0, places=12)
        self.assertTrue(np.all(a >= -1e-12) and np.all(a <= C + 1e-12))
        d = 1 - 2 * K @ a + a @ K @ a  # 到球心距离平方
        free = (a > 1e-8) & (a < C - 1e-8)
        self.assertTrue(free.any())
        r2 = d[free].mean()
        np.testing.assert_allclose(d[free], r2, atol=1e-6)
        self.assertTrue(np.all(d[a <= 1e-8] <= r2 + 1e-6))
        self.assertTrue(np.all(d[a >= C - 1e-8] >= r2 - 1e-6))
        # ν 性质：球外训练点比例 ≤ ν ≤ 支持向量比例
        self.assertLessEqual(np.mean(d > r2 + 1e-6), 0.1 + 1e-9)
        self.assertGreaterEqual(np.mean(a > 1e-8), 0.1 - 1e-9)
        # 目标函数不劣于随机可行点
        for _ in range(20):
            b = rng.dirichlet(np.ones(120))
            if b.max() <= C:
                self.assertLessEqual(a @ K @ a, b @ K @ b + 1e-12)

    def test_svdd_chart_scores_are_kernel_distances(self):
        c = get_chart("svdd", {"nu": 0.1, "width": 1.5}).fit(self.X)
        Z, V = self.std(c, self.X), self.std(c, self.U)
        K = np.exp(-np.sum((Z[:, None] - Z[None]) ** 2, axis=2) / (2 * 1.5 ** 2))
        ref = 1 - 2 * np.exp(-np.sum((V[:, None] - Z[None]) ** 2, axis=2) / (2 * 1.5 ** 2)) @ c.alpha + c.alpha @ K @ c.alpha
        np.testing.assert_allclose(c.statistic(self.U), ref, atol=1e-10)

    def test_autoencoder_gradient_and_fit(self):
        c = get_chart("autoencoder", {"epochs": 50, "weight_decay": 0.01}).fit(self.X)
        Z = self.std(c, self.X)
        _, grads = c.loss_and_grads(Z)
        params = [c.W1, c.b1, c.W2, c.b2]
        eps = 1e-6
        for w, g in zip(params, grads):
            for idx in [(0,) * w.ndim, tuple(s - 1 for s in w.shape)]:
                old = w[idx]
                w[idx] = old + eps
                lp, _ = c.loss_and_grads(Z)
                w[idx] = old - eps
                lm, _ = c.loss_and_grads(Z)
                w[idx] = old
                self.assertAlmostEqual((lp - lm) / (2 * eps), g[idx], places=6)
        # 数据落在一条直线上时，瓶颈为 1 的自编码器几乎可以完美重构
        t = np.random.default_rng(3).uniform(-1, 1, 400)
        line = np.c_[t, 2 * t, -t] + 1e-3 * np.random.default_rng(4).standard_normal((400, 3))
        ae = get_chart("autoencoder", {"bottleneck": 1}).fit(line)
        self.assertLess(ae.loss[-1], 0.02 * ae.loss[0])
        self.assertLess(np.mean(ae.train_scores), 0.02)
        self.assertGreater(ae.statistic(np.array([[1.0, -2.0, -1.0]]))[0], 1.0)  # 违反变量关系


class BehaviourTests(unittest.TestCase):
    def test_deterministic_and_seed_matters(self):
        X, U = train_data(), train_data(30, seed=5)
        for k in ML:
            with self.subTest(method=k):
                a = get_chart(k, {}).fit(X).statistic(U)
                # Intel Mac（苹果 Accelerate）上实测同一台机器、单线程，两次 SVDD 打分末位也差 1 ulp（2.2e-16），
                # 原因在线性代数库内部（可能与数组在内存里的对齐有关）；这里检查可复现到 1e-12，跨平台一致见 test_rc_iforest_repro.py
                np.testing.assert_allclose(a, get_chart(k, {}).fit(X).statistic(U), rtol=1e-12, atol=0)
        a = get_chart("isolation_forest", {"seed": 1}).fit(X).statistic(U)
        b = get_chart("isolation_forest", {"seed": 2}).fit(X).statistic(U)
        self.assertFalse(np.allclose(a, b))

    def test_vectorised_step_equals_paths_and_select(self):
        X = train_data()
        paths = np.random.default_rng(6).standard_normal((7, 25, 3))
        for k in ML:
            with self.subTest(method=k):
                c = get_chart(k, {"smooth": 0.3}).fit(X)
                st = c.start(7)
                out = np.stack([c.step(st, paths[:, t], t + 1).copy() for t in range(25)], axis=1)
                for i in range(7):
                    np.testing.assert_allclose(out[i], c.statistic(paths[i]), rtol=1e-10, atol=1e-12)
                st = c.start(7)
                c.step(st, paths[:, 0], 1)
                st = c.select(st, np.array([True, False] * 3 + [True]))
                self.assertEqual(st["z"].shape, (4,))

    def test_smoothing_is_ewma_of_scores(self):
        X, U = train_data(), train_data(40, seed=8)
        raw = get_chart("knn", {}).fit(X)
        sm = get_chart("knn", {"smooth": 0.25}).fit(X)
        s, z, ref = raw.statistic(U), raw.z0, []
        for v in s:
            z = 0.25 * v + 0.75 * z
            ref.append(z)
        np.testing.assert_allclose(sm.statistic(U), ref, rtol=1e-12)

    def test_detects_shift_on_real_scale(self):
        X = train_data(400)
        shifted = train_data(60, seed=9) + np.array([3.0, -3.0, 0.0])
        for k in ML:
            with self.subTest(method=k):
                c = get_chart(k, {}).fit(X)
                ic = c.statistic(train_data(200, seed=10))
                self.assertGreater(np.mean(c.statistic(shifted) > np.quantile(ic, 0.99)), 0.8)


class EngineTests(unittest.TestCase):
    def test_training_is_cached_and_reproducible(self):
        proc = ProcessSpec(dim=2, corr=0.3)
        a = ChartState(lib("isolation_forest"), 3, proc).lib
        b = ChartState(lib("isolation_forest"), 5, proc).lib
        np.testing.assert_array_equal(a.thr, b.thr)
        c = ChartState(lib("isolation_forest", seed=9), 3, proc).lib
        self.assertFalse(np.array_equal(a.thr, c.thr))
        d = ChartState(lib("isolation_forest"), 3, ProcessSpec(dim=2, corr=0.6)).lib
        self.assertFalse(np.allclose(a.mu, d.mu))

    def test_univariate_and_restrictions(self):
        for k in ("knn", "kde", "isolation_forest", "svdd"):
            ChartState(lib(k), 4, ProcessSpec())
        with self.assertRaises(ValueError):
            ChartState(lib("autoencoder"), 4, ProcessSpec())
        with self.assertRaises(ValueError):
            ChartState(ChartSpec(type="library", method="knn", residual=True, phi_model=0.5), 4,
                       ProcessSpec(model="ar1", phi=0.5))
        with self.assertRaises(ValueError):
            ChartState(lib("knn"), 4, None)

    def test_path_demo(self):
        proc = ProcessSpec(dim=3, corr=0.5)
        x = simulate_path(proc, 150, 2, FaultSpec("mean_shift", 3.0, tau=80))
        r = chart_on_path(lib("autoencoder", smooth=0.3), x, 3.0, proc)
        self.assertEqual(len(r["stat"]), 150)
        self.assertTrue(r["alarms"] and r["alarms"][-1] >= 80)

    def test_every_ml_method_calibrates_and_detects(self):
        target, proc = 100.0, ProcessSpec(dim=2, corr=0.4)
        fast = {"knn": {"n_train": 100}, "kde": {"n_train": 100},
                "isolation_forest": {"n_trees": 30, "subsample": 64, "n_train": 200}}
        for i, k in enumerate(ML5):
            spec = lib(k, smooth=0.3, **fast.get(k, {}))
            with self.subTest(method=k):
                cal = calibrate_h(proc, spec, target, 1000, 3000, 7, i)
                val = summarize(simulate_run_lengths(proc, spec, cal["h"], 1000, 3000,
                                                     make_rng(7, i, PURPOSE["validation"])))
                self.assertNotEqual(judge_ic(val["restricted_mean"], val["mcse"], target, 0.05, 0.25,
                                             cal["calibration_mcse"]), "off_target")
                oc = summarize(simulate_run_lengths(proc, spec, cal["h"], 300, 1000, make_rng(7, i, PURPOSE["oc"]),
                                                    fault=FaultSpec("mean_shift", 2.0)))
                self.assertLess(oc["restricted_mean"], 0.5 * target)


if __name__ == "__main__":
    unittest.main()
