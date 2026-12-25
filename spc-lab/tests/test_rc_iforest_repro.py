"""同一随机种子的机器学习控制图在不同计算机上要给出同样的结果（孤立森林在 33 次水泵试验里换计算机后误报 46 → 52 次）。

根因：多图对比把数据白化再还原（矩阵乘，末位随线性代数库变），只有几个档位的变量多出相差 1e-13 的“不同取值”，
孤立森林的切分随之改变；用 Adam 训练很多轮的自编码器则会把矩阵乘、tanh 末位的差别一轮轮放大。
这里检查：① 机器学习图拿到的标准化数据保留原来的相同取值；② 模拟另一台计算机的线性代数库（结果末位加减几个 ulp）
后结果不变；③ 固定种子的关键输出与黄金值一致（GitHub Actions 在 Linux、Windows、苹果芯片和 Intel 的 Mac 上都跑）。
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ml_repro_cases as C  # noqa: E402

from spc_lab import detmath as dm  # noqa: E402


class _Perturb:
    """把 np.linalg.solve / cholesky 和 np.cov 的结果末位随机加减几个 ulp，模拟另一台计算机的线性代数库。"""

    def __init__(self, seed, ulps=2):
        self.r, self.ulps, self.orig = np.random.default_rng(seed), ulps, []

    def _wrap(self, f):
        def g(*a, **k):
            y = np.asarray(f(*a, **k), float)
            return y + y * np.finfo(float).eps * self.r.integers(-self.ulps, self.ulps + 1, y.shape)
        return g

    def __enter__(self):
        for mod, name in ((np.linalg, "solve"), (np.linalg, "cholesky"), (np, "cov")):
            self.orig.append((mod, name, getattr(mod, name)))
            setattr(mod, name, self._wrap(getattr(mod, name)))
        return self

    def __exit__(self, *e):
        for mod, name, f in self.orig:
            setattr(mod, name, f)


class DetMathTests(unittest.TestCase):
    def test_matmul_order_is_fixed(self):
        r = np.random.default_rng(3)
        for n, k, m in [(5, 8, 4), (1, 8, 1), (64, 16, 16), (3, 1, 5), (7, 37, 1)]:
            A, B = r.normal(size=(n, k)), r.normal(size=(k, m))
            P = [A[:, t:t + 1] * B[t:t + 1, :] for t in range(k)]     # 同样的两两相加顺序，用 Python 逐项算
            while len(P) > 1:
                P = [P[i] + P[i + 1] for i in range(0, len(P) - 1, 2)] + ([P[-1]] if len(P) % 2 else [])
            self.assertTrue(np.array_equal(dm.mm(A, B), P[0]), (n, k, m))
            np.testing.assert_allclose(dm.mm(A, B), A @ B, rtol=1e-12, atol=1e-13)
            np.testing.assert_allclose(dm.mm_tn(A.T, B), A @ B, rtol=1e-12, atol=1e-13)
        X = r.normal(size=(2, 5, 3))
        W = r.normal(size=(3, 4))
        np.testing.assert_allclose(dm.mm(X, W), X @ W, rtol=1e-12, atol=1e-13)

    def test_elementary_functions_match_numpy(self):
        x = np.concatenate([np.linspace(-30, 30, 20001), np.random.default_rng(1).normal(0, 1e-3, 500), [0.0, 1e-300]])
        t = np.tanh(x)
        self.assertLessEqual(float(np.max(np.abs(dm.tanh(x) - t) / np.spacing(np.maximum(np.abs(t), 1e-300)))), 4)
        y = np.linspace(-700, 700, 20001)
        self.assertLess(float(np.max(np.abs(dm.exp(y) / np.exp(y) - 1))), 1e-15)
        self.assertEqual(list(dm.exp(np.array([-np.inf, -800.0]))), [0.0, 0.0])
        self.assertAlmostEqual(dm.powi(0.999, 1500), 0.999 ** 1500, places=14)
        np.testing.assert_allclose(dm.sigmoid(x), 1 / (1 + np.exp(-x)), rtol=1e-14, atol=1e-16)
        X = np.random.default_rng(2).normal(size=(50, 3))
        mu, sd = dm.mean_std0(X)
        np.testing.assert_allclose(mu, X.mean(axis=0), rtol=1e-13, atol=1e-15)
        np.testing.assert_allclose(sd, X.std(axis=0, ddof=1), rtol=1e-13)


class TiesKeptTests(unittest.TestCase):
    def test_ml_charts_get_standardized_data_with_ties_kept(self):
        """多图对比给机器学习图的训练数据：取值相同的观测仍相同（以前白化再还原后压力列 5 档变成几十个不同值）。"""
        from spc_lab.charts.ml import IsolationForestChart
        d = C.make_data()
        raw = C.matrix(d)[:C.PHASE1]
        caught = []
        old = IsolationForestChart.fit

        def fit(self, U, *a, **k):
            caught.append(np.array(U))
            return old(self, U, *a, **k)
        IsolationForestChart.fit = fit
        try:
            from spc_lab.studio import compare
            from spc_lab.studio.store import STORE
            ds = STORE.add("档位", d, "imported").id
            compare.labeled({"mode": "labeled", "dataset": ds, "columns": C.COLS, "label": "anomaly",
                             "calibration": "simulated", "target_arl0": 20, "seed": 1, "phase1": C.PHASE1,
                             "n_cal": 200, "charts": [C.LABELED_CHARTS[0]]})
        finally:
            IsolationForestChart.fit = old
        # 先有一次在模拟在控过程上的训练（500 行，建图时做的），带标签的第一阶段训练是 300 行的那一次
        U = [c for c in caught if c.shape[0] == C.PHASE1][0]
        self.assertEqual(U.shape, raw.shape)
        for j in range(raw.shape[1]):
            self.assertEqual(len(np.unique(U[:, j])), len(np.unique(raw[:, j])), C.COLS[j])
        self.assertEqual(len(np.unique(raw[:, 3])), 5)

    def test_tree_charts_put_equal_values_on_same_side(self):
        """取值只差末位的观测（来自别处的舍入误差）在孤立森林、随机森林里得到同样的异常分。"""
        from spc_lab.charts import get_chart
        X = C.matrix()
        Xn = X * (1 + np.finfo(float).eps * np.random.default_rng(5).integers(-2, 3, X.shape))
        for key in ("isolation_forest", "rf_contrast"):
            a = get_chart(key, {}).fit(X[:C.PHASE1])
            b = get_chart(key, {}).fit(Xn[:C.PHASE1])
            np.testing.assert_array_equal(a.series_scores(X), b.series_scores(Xn), err_msg=key)


class OtherComputerTests(unittest.TestCase):
    """模拟另一台计算机的线性代数库：多图对比里孤立森林、自编码器的控制限和报警不变。"""

    def test_labeled_compare_unchanged_under_lapack_roundoff(self):
        base = C.labeled_outputs()
        for seed in (1, 2):
            with _Perturb(seed):
                other = C.labeled_outputs()
            for name in ("isolation_forest", "autoencoder(epochs=300)"):
                self.assertIn(name, base)
                a, b = base[name], other[name]
                self.assertEqual(a["alarms"], b["alarms"], name)
                self.assertEqual(a["false_alarms"], b["false_alarms"], name)
                self.assertLess(C.rel(b["h"], a["h"]), 1e-6, name)

    def test_new_features_unchanged_under_lapack_roundoff(self):
        """差分、慢漂移补偿、第一阶段重抽样、样本外参考数据校准（本单元 / 本数据的均值方差）下，孤立森林和自编码器的
        控制限、报警位置也不随线性代数库的末位变。"""
        for case in C.FEAT_CASES:
            base = C.feat_outputs(case)
            with _Perturb(3):
                other = C.feat_outputs(case)
            for name, a in base.items():
                b = other[name]
                self.assertEqual(a["alarms"], b["alarms"], f"{case} {name}")
                self.assertEqual(a["false_alarms"], b["false_alarms"], f"{case} {name}")
                self.assertLess(C.rel(b["h"], a["h"]), 1e-6, f"{case} {name}")

    def test_networks_identical_when_inputs_differ_in_last_digit(self):
        """训练数据末位不同（例如模拟时相关数据的矩阵乘）时，训练出的网络逐位相同。"""
        from spc_lab.charts import get_chart
        X = C.matrix()[:C.PHASE1]
        Xn = X * (1 + np.finfo(float).eps * np.random.default_rng(9).integers(-1, 2, X.shape))
        for key, kw in (("autoencoder", {"epochs": 300}), ("deep_autoencoder", {"epochs": 20}),
                        ("nn_custom", {"template": "mlp_ae", "epochs": 8})):
            a = get_chart(key, dict(kw)).fit(X)
            b = get_chart(key, dict(kw)).fit(Xn)
            np.testing.assert_array_equal(a.train_scores, b.train_scores, err_msg=key)


@unittest.skipIf(os.environ.get("SPC_WRITE_GOLDEN") == "1", "正在重新生成黄金值")
class GoldenTests(unittest.TestCase):
    """固定种子的关键输出与黄金值比较。逐位相同最好；矩阵乘留在打分这一步，末位可以差，所以异常分、控制限按相对误差
    1e-9 比较，报警位置、误报数、检出数、延迟要完全相同。"""

    @classmethod
    def setUpClass(cls):
        cls.golden = C.load_golden()

    def test_fit_outputs(self):
        X = C.matrix()
        for s in C.FIT_SPECS:
            name = C.spec_name(s)
            g = self.golden["fits"][name]
            o = C.fit_outputs(s, X)
            for k in ("scores_sum", "train_q99", "z0", "h_hi"):
                self.assertLess(C.rel(o[k], g[k]), 1e-9, f"{name} {k}: {o[k]!r} ≠ {g[k]!r}")
            for i, (a, b) in enumerate(zip(o["scores_rows"], g["scores_rows"])):
                self.assertLess(C.rel(a, b), 1e-9, f"{name} 第 {i} 个异常分: {a!r} ≠ {b!r}")

    def test_labeled_outputs(self):
        o = C.labeled_outputs()
        for name, g in self.golden["labeled"].items():
            a = o[name]
            self.assertEqual(a["alarms"], g["alarms"], name)
            for k in ("false_alarms", "segments_detected", "median_delay"):
                self.assertEqual(a[k], g[k], f"{name} {k}")
            for k in ("h", "calibration_arl0"):
                self.assertLess(C.rel(a[k], g[k]), 1e-9, f"{name} {k}: {a[k]!r} ≠ {g[k]!r}")

    def test_new_feature_outputs(self):
        for case in C.FEAT_CASES:
            o = C.feat_outputs(case)
            for name, g in self.golden["feat"][case].items():
                a = o[name]
                self.assertEqual(a["alarms"], g["alarms"], f"{case} {name}")
                for k in ("false_alarms", "segments_detected", "median_delay"):
                    self.assertEqual(a[k], g[k], f"{case} {name} {k}")
                for k in ("h", "calibration_arl0"):
                    self.assertLess(C.rel(a[k], g[k]), 1e-9, f"{case} {name} {k}: {a[k]!r} ≠ {g[k]!r}")


class WriteGolden(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("SPC_WRITE_GOLDEN") == "1", "只在重新生成黄金值时运行")
    def test_write(self):
        import json
        import platform
        out = C.compute_all()
        out["generated_on"] = {"platform": platform.platform(), "machine": platform.machine(),
                               "python": platform.python_version(), "numpy": np.__version__}
        with open(C.GOLDEN, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    unittest.main()
