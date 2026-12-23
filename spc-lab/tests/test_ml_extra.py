"""第 4 批机器学习控制图（随机森林分类、核 PCA、深度自编码器）、异常分自助法控制限（ml_calib）和
质量控制图页的机器学习监控接口（/api/ml/monitor）。"""
import math
import unittest

import numpy as np

from spc_lab.charts import REGISTRY, get_chart
from spc_lab.charts.ml_calib import calibrate_scores, quick_h_hi, tail_h
from spc_lab.charts.ml_extra import MLP, _gini_split
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.metrics import summarize
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import PURPOSE, calibrate_h, judge_ic, make_rng, simulate_run_lengths

NEW = ["rf_contrast", "kernel_pca", "deep_autoencoder"]


def data(m=300, p=3, rho=0.6, seed=0):
    rng = np.random.default_rng(seed)
    cov = rho * np.ones((p, p)) + (1 - rho) * np.eye(p)
    return rng.multivariate_normal(np.zeros(p), cov, m)


class RegistryTests(unittest.TestCase):
    def test_registered_with_chinese_titles_and_references(self):
        for k in NEW:
            c = REGISTRY[k]
            self.assertEqual(c.family, "ml")
            d = c().describe()
            self.assertTrue(d["title"] and d["reference"] and d["note"])
            self.assertIn("smooth", [p["name"] for p in d["params"]])
        self.assertIn("OCSVM", REGISTRY["svdd"].title)
        self.assertIn("ν-OCSVM", REGISTRY["svdd"].__doc__)

    def test_parameter_validation(self):
        with self.assertRaises(ValueError):
            get_chart("rf_contrast", {"contrast": "gauss"})
        with self.assertRaises(ValueError):
            get_chart("kernel_pca", {"var_explained": 1.5})
        with self.assertRaises(ValueError):
            get_chart("deep_autoencoder", {"activation": "sigmoid"})
        with self.assertRaises(ValueError):
            get_chart("rf_contrast", {"contrast": "marginal"}).fit(np.random.default_rng(0).standard_normal(100))
        with self.assertRaises(ValueError):          # 单变量、窗口 1：输入只有 1 维，自编码器没意义
            get_chart("deep_autoencoder", {"window": 1}).fit(np.random.default_rng(0).standard_normal(100))
        with self.assertRaises(ValueError):
            get_chart("deep_autoencoder", {"bottleneck": 6, "window": 1}).fit(data(p=3))

    def test_api_accepts_many_parameters(self):
        from spc_lab.studio import api
        proc = api.parse_process({"dim": 2})
        ps = {p.name: p.default for p in REGISTRY["deep_autoencoder"].PARAMS}
        self.assertGreater(len(ps), 10)
        api.parse_chart({"type": "library", "method": "deep_autoencoder", "params": ps}, proc)


class RandomForestTests(unittest.TestCase):
    def test_gini_split_matches_brute_force(self):
        rng = np.random.default_rng(1)
        for _ in range(20):
            x = np.round(rng.normal(size=40), 1)
            y = (x + rng.normal(0, 0.7, 40) > 0).astype(float)
            imp, t = _gini_split(x, y, 3)
            best = math.inf
            for c in np.unique(x)[:-1]:
                xs = np.sort(np.unique(x))
                thr = 0.5 * (c + xs[xs > c][0])
                L, R = y[x < thr], y[x >= thr]
                if L.size < 3 or R.size < 3:
                    continue
                g = L.size * L.mean() * (1 - L.mean()) + R.size * R.mean() * (1 - R.mean())
                best = min(best, g)
            self.assertAlmostEqual(imp, best, places=9)

    def test_vectorised_traversal_equals_recursive(self):
        c = get_chart("rf_contrast", {"n_trees": 8, "n_train": 200}).fit(data(200))
        f = c.forest
        U = (data(30, seed=3) - c.mu) / c.sd
        vals = f.leaf_values(U)
        for i in range(10):
            for t, root in enumerate(f.roots):
                node = root
                while f.left[node] != node:
                    node = f.left[node] + (1 if U[i, f.feat[node]] >= f.thr[node] else 0)
                self.assertEqual(vals[i, t], f.value[node])
        self.assertTrue(np.all((c.train_scores >= 0) & (c.train_scores <= 1)))

    def test_marginal_contrast_sees_broken_correlation(self):
        X = data(500, p=2, rho=0.9)
        c = get_chart("rf_contrast", {"contrast": "marginal", "n_trees": 40}).fit(X)
        ic = c.statistic(data(200, p=2, rho=0.9, seed=4))
        broken = c.statistic(np.array([[1.5, -1.5], [-1.5, 1.5], [1.2, -1.2]]))
        self.assertTrue(np.all(broken > np.quantile(ic, 0.95)))


class KernelPCATests(unittest.TestCase):
    def test_training_t2_mean_equals_components_and_projection_is_consistent(self):
        X = data(150)
        c = get_chart("kernel_pca", {"stat": "t2", "n_components": 4}).fit(X)
        Z = (X - c.mu) / c.sd
        t2, spe = c._parts(Z)
        self.assertAlmostEqual(float(t2.mean()), 4.0, places=6)       # Σ_k mean(t_k²)/var_k = a
        self.assertTrue(np.all(spe >= 0))
        # 训练点的投影 = 中心化核矩阵 × 系数
        K = np.exp(-np.sum((Z[:, None] - Z[None]) ** 2, axis=2) / c.s2)
        H = np.eye(150) - 1 / 150
        k = c._kern(Z)
        kc = k - k.mean(axis=1, keepdims=True) - c.kcol[None, :] + c.kall
        np.testing.assert_allclose(kc @ c.A, (H @ K @ H) @ c.A, atol=1e-9)

    def test_auto_components_and_outlier(self):
        c = get_chart("kernel_pca", {}).fit(data(200))
        self.assertGreaterEqual(c.eig_share, 0.9 - 1e-9)
        s = c.statistic(np.vstack([np.zeros(3), np.array([4.0, -4.0, 4.0])]))
        self.assertGreater(s[1], 5 * s[0])


class DeepAutoencoderTests(unittest.TestCase):
    def test_mlp_gradient(self):
        rng = np.random.default_rng(0)
        for act in ("tanh", "relu"):
            net = MLP([3, 5, 2, 5, 3], act, rng)
            for b in net.params[1::2]:                 # 偏置初始为 0 时 ReLU 正好在折点上，换成随机偏置再比
                b += rng.normal(0, 0.3, b.shape)
            X = rng.normal(size=(20, 3))
            _, grads = net.loss_and_grads(X, X, 0.01)
            eps = 1e-6
            for w, g in zip(net.params, grads):
                idx = tuple(s - 1 for s in w.shape)
                old = w[idx]
                w[idx] = old + eps
                lp, _ = net.loss_and_grads(X, X, 0.01)
                w[idx] = old - eps
                lm, _ = net.loss_and_grads(X, X, 0.01)
                w[idx] = old
                self.assertAlmostEqual((lp - lm) / (2 * eps), g[idx], places=5)

    def test_window_univariate_contributions_and_early_stopping(self):
        x = np.random.default_rng(2).standard_normal(400)
        c = get_chart("deep_autoencoder", {"epochs": 40, "window": 4}).fit(x)
        self.assertEqual(c.win, 4)
        self.assertLessEqual(c.train_info["epochs_run"], 40)
        W = c.windows(((x - c.mu) / c.sd)[:, None], 4)
        self.assertEqual(W.shape, (397, 4))
        np.testing.assert_allclose(c.reconstruction_contributions(W[:5]).sum(axis=1), c.score_std(W[:5]), rtol=1e-12)
        self.assertEqual(c.input_groups(), [[0, 1, 2, 3]])
        self.assertEqual(c.encode(np.ones((2, 1))).shape, (2, 4))

    def test_seed_reproduces(self):
        X, U = data(300), data(20, seed=9)
        a = get_chart("deep_autoencoder", {"epochs": 30, "seed": 5}).fit(X).statistic(U)
        np.testing.assert_array_equal(a, get_chart("deep_autoencoder", {"epochs": 30, "seed": 5}).fit(X).statistic(U))
        b = get_chart("deep_autoencoder", {"epochs": 30, "seed": 6}).fit(X).statistic(U)
        self.assertFalse(np.allclose(a, b))


class EngineCalibrationTests(unittest.TestCase):
    """蒙特卡洛校准（"快速"量级的路径数）后在控 ARL 达标、能检出大的均值偏移。"""

    def test_calibrates_and_detects(self):
        target, proc = 100.0, ProcessSpec(dim=2, corr=0.4)
        fast = {"rf_contrast": {"n_trees": 30, "n_train": 300},
                "kernel_pca": {"n_train": 200},
                "deep_autoencoder": {"n_train": 400, "epochs": 60}}
        for i, k in enumerate(NEW):
            spec = ChartSpec(type="library", method=k, params=dict(smooth=0.3, **fast[k]))
            with self.subTest(method=k):
                cal = calibrate_h(proc, spec, target, 800, 3000, 7, i)
                val = summarize(simulate_run_lengths(proc, spec, cal["h"], 800, 3000,
                                                     make_rng(7, i, PURPOSE["validation"])))
                self.assertNotEqual(judge_ic(val["restricted_mean"], val["mcse"], target, 0.05, 0.25,
                                             cal["calibration_mcse"]), "off_target")
                oc = summarize(simulate_run_lengths(proc, spec, cal["h"], 300, 1000, make_rng(7, i, PURPOSE["oc"]),
                                                    fault=FaultSpec("mean_shift", 2.0)))
                self.assertLess(oc["restricted_mean"], 0.3 * target)


class ScoreBootstrapTests(unittest.TestCase):
    def test_tail_solves_kde_equation(self):
        s = np.random.default_rng(0).gamma(2.0, size=300)
        h = tail_h(s, 200.0)
        from spc_lab.charts.ml_calib import _sf, silverman_bw
        self.assertAlmostEqual(float(np.mean(_sf((h - s) / silverman_bw(s)))), 1 / 200, places=7)
        big = np.random.default_rng(1).standard_normal(200000)
        self.assertAlmostEqual(tail_h(big, 100.0), 2.326, delta=0.03)

    def test_ewma_calibration_matches_fresh_simulation(self):
        s = np.random.default_rng(2).standard_normal(5000)
        cal = calibrate_scores(s, 0.2, 0.0, 200.0, n_paths=2000, seed=3)
        self.assertEqual(cal["method"], "smoothed_bootstrap")
        again = calibrate_scores(s, 0.2, 0.0, 200.0, n_paths=2000, seed=3)
        self.assertEqual(cal["h"], again["h"])
        # 新抽的正态异常分做 EWMA，ARL 应接近 200
        rng = np.random.default_rng(4)
        z, alive, rl = np.zeros(3000), np.ones(3000, bool), np.zeros(3000)
        for t in range(1, 3000):
            z = 0.2 * rng.standard_normal(3000) + 0.8 * z
            hit = alive & (z > cal["h"])
            rl[hit] = t
            alive &= ~hit
            if not alive.any():
                break
        rl[alive] = 3000
        self.assertLess(abs(rl.mean() / 200 - 1), 0.15)

    def test_block_bootstrap_raises_limit_for_correlated_scores(self):
        e = np.random.default_rng(5).standard_normal(4000)
        s = np.convolve(e, np.ones(6) / 6, mode="valid")       # 6 期移动平均：强正相关
        iid = calibrate_scores(s, 0.3, float(s.mean()), 100.0, n_paths=1500, seed=1)
        blk = calibrate_scores(s, 0.3, float(s.mean()), 100.0, n_paths=1500, seed=1, block=12)
        self.assertEqual(blk["method"], "stationary_bootstrap")
        self.assertGreater(blk["h"], iid["h"])

    def test_input_validation_and_quick_upper_bound(self):
        with self.assertRaises(ValueError):
            calibrate_scores(np.ones(50), 0.5, 1.0, 100.0)
        with self.assertRaises(ValueError):
            calibrate_scores(np.arange(5.0), 0.5, 1.0, 100.0)
        with self.assertRaises(ValueError):
            calibrate_scores(np.arange(50.0), 1.5, 1.0, 100.0)
        c = get_chart("knn", {"smooth": 0.3}).fit(data(200))
        self.assertGreater(c.h_hi, c.z0)
        self.assertIsNone(quick_h_hi(np.ones(30), 0.3, 1.0))


class MonitorApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(11)
        X = rng.multivariate_normal([0, 0, 0], [[1, .6, .3], [.6, 1, .4], [.3, .4, 1]], 6600)
        cls.ic = STORE.add("ml_ic", {"a": X[:, 0], "b": X[:, 1], "c": X[:, 2]}, "test")
        Y = X[:700].copy()
        Y[500:] += [4.0, -4.0, 0.0]
        cls.shift = STORE.add("ml_shift", {"a": Y[:, 0], "b": Y[:, 1], "c": Y[:, 2]}, "test")

    def call(self, **kw):
        from spc_lab.studio import ml_api
        req = {"dataset": self.shift.id, "columns": ["a", "b"], "method": "knn", "phase1": 400, "target_arl0": 100}
        req.update(kw)
        return ml_api.ml_monitor(req)

    def test_in_control_false_alarm_rate_near_target(self):
        r = self.call(dataset=self.ic.id, phase1=600, target_arl0=50, params={"smooth": 1.0}, method="kde")
        rate = r["alarm_rate_phase2"]
        self.assertGreater(rate, 0.4 / 50)
        self.assertLess(rate, 2.2 / 50)

    def test_detects_large_shift_with_every_method(self):
        light = {"rf_contrast": {"n_trees": 20}, "deep_autoencoder": {"epochs": 30}, "isolation_forest": {"n_trees": 50}}
        for k in ["knn", "kde", "isolation_forest", "svdd", "autoencoder"] + NEW:
            with self.subTest(method=k):
                r = self.call(method=k, params=dict(light.get(k, {}), smooth=0.5))
                self.assertIsNotNone(r["first_alarm"])
                self.assertGreater(np.mean([t > 500 for t in r["alarms"]]), 0.9)
                self.assertLessEqual(r["first_alarm"], 510 if min(r["alarms"]) > 500 else 10 ** 9)

    def test_explainers(self):
        r = self.call(method="isolation_forest", columns=["a"])
        self.assertEqual(r["explain"]["kind"], "curve")
        self.assertEqual(r["tree"]["kind"], "isolation_forest")
        self.assertIn("var", r["tree"]["root"])
        r = self.call(method="kde")
        self.assertEqual(r["explain"]["kind"], "contour")
        self.assertEqual(len(r["explain"]["z"]), len(r["explain"]["y"]))
        self.assertEqual([c["value"] for c in r["sensitivity"]["curves"]], [0.5, 1.0, 2.0])
        r = self.call(method="svdd", columns=["a", "b", "c"])
        self.assertIn("pc_share", r["explain"])
        self.assertEqual(len(r["sensitivity"]["curves"]), 3)
        self.assertEqual(len(r["contrib"][0]["values"]), 3)
        r = self.call(method="rf_contrast", params={"n_trees": 10})
        self.assertIn("value", r["tree"]["root"])
        r = self.call(method="deep_autoencoder", params={"epochs": 20})
        self.assertEqual(r["contrib"][0]["kind"], "reconstruction")

    def test_seed_reproduces(self):
        a = self.call(method="isolation_forest", seed=3, params={"seed": 2, "smooth": 0.3})
        b = self.call(method="isolation_forest", seed=3, params={"seed": 2, "smooth": 0.3})
        self.assertEqual(a["h"], b["h"])
        self.assertEqual(a["stat"], b["stat"])

    def test_input_validation(self):
        from spc_lab.studio.api import InputError
        for kw in ({"columns": []}, {"columns": ["zz"]}, {"method": "ewma"}, {"phase1": 10},
                   {"params": {"k": 0}}, {"target_arl0": 1},
                   {"method": "autoencoder", "columns": ["a"]}):
            with self.subTest(kw=kw), self.assertRaises(InputError):
                self.call(**kw)
        # 训练 / 保留部分按比例不够 20 行时自动调整并写明（第 4 批 S11），不再报错
        r = self.call(phase1=40, holdout=0.3)
        self.assertEqual((r["n_train"], r["n_hold"]), (20, 20))
        self.assertTrue(any("自动调整" in n for n in r["notes"]))
        r = self.call(holdout=0, method="svdd")
        self.assertTrue(any("样本内" in n for n in r["notes"]))

    def test_route_registered(self):
        from spc_lab.studio import server
        self.assertIn("/api/ml/monitor", server.ROUTES)


if __name__ == "__main__":
    unittest.main()


class FrontEndNodeTests(unittest.TestCase):
    """在 node 的小假 DOM 里跑 mlcc.js：用真实接口结果画出控制图和各张示意图。"""

    def test_render_all_explainers(self):
        import json
        from tests.test_panels import HAVE_NODE, run_node
        if not HAVE_NODE:
            self.skipTest("需要 node")
        from spc_lab.studio import ml_api
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(3)
        X = rng.multivariate_normal([0, 0, 0], [[1, .5, .2], [.5, 1, .3], [.2, .3, 1]], 500)
        X[420:] += [3, -3, 0]
        ds = STORE.add("ml_node", {"a": X[:, 0], "b": X[:, 1], "c": X[:, 2]}, "test")
        res = {}
        for name, kw in {"iforest3": {"method": "isolation_forest", "columns": ["a", "b", "c"]},
                         "kde1": {"method": "kde", "columns": ["a"]},
                         "rf2": {"method": "rf_contrast", "columns": ["a", "b"], "params": {"n_trees": 10}},
                         "dae2": {"method": "deep_autoencoder", "columns": ["a", "b"], "params": {"epochs": 20}}}.items():
            res[name] = ml_api.ml_monitor(dict({"dataset": ds.id, "phase1": 300, "target_arl0": 100}, **kw))
        import tempfile
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(res, tmp)
        tmp.close()
        self.addCleanup(lambda: __import__("os").unlink(tmp.name))
        out = run_node("""
global.FigStyle = undefined;
for (const m of ["createElement", "createElementNS"]) { const f = document[m].bind(document);
  document[m] = (...a) => { const e = f(...a); e.style.setProperty = (k, v) => { e.style[k] = v; }; return e; }; }
for (const f of ["cc.js", "mlcc.js"]) { try { vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f }); } catch (e) { if (f === "mlcc.js") throw e; } }
const R = JSON.parse(fs.readFileSync(%s, "utf8")), out = {};
for (const k of Object.keys(R)) {
  const box = el("div"); mlccRender(R[k], box);
  out[k] = { svgs: box.querySelectorAll("svg").length, paths: box.querySelectorAll("path").length, text: box.textContent.length };
}
const iso = mlccIso([[0, 0, 0], [0, 2, 0], [0, 0, 0]], 1);
out.iso = iso.length;
console.log(JSON.stringify(out));
""" % json.dumps(tmp.name))
        self.assertEqual(out["iso"], 4)                 # 中间一个高点：四个格子各一段
        self.assertGreaterEqual(out["iforest3"]["svgs"], 4)   # 控制图、地形、树、贡献
        self.assertGreaterEqual(out["kde1"]["svgs"], 3)       # 控制图、曲线、带宽影响
        self.assertGreaterEqual(out["rf2"]["svgs"], 3)
        self.assertGreaterEqual(out["dae2"]["svgs"], 3)
