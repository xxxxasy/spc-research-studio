"""方法设计 → 可解释性设计：分解检查、贡献分解、设计上可解释的模型、页面接线。"""
import os
import re
import unittest

import numpy as np

from spc_lab.charts import REGISTRY, get_chart
from spc_lab.engine import interpretability as I
from spc_lab.studio import server

ROOT = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")
R = server.ROUTES


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def _f(text, p=4, corr=0.5):
    return I.StatFn({"kind": "formula", "text": text, "direction": "upper"}, p, I.cs_cov(p, corr))


def _path(p=4, corr=0.5, T=120, seed=3):
    return I.simulate(p, corr, T, 61, [1], 2.0, seed)[0]


class TestCheck(unittest.TestCase):
    def test_classes(self):
        cases = {
            "stat = sum(square(x))": ("additive", True),
            "stat = mahal(x)": ("quadratic", True),
            "param lam = 0.2\nz = lam*x + (1-lam)*z_prev\nstat = mahal(z)": ("quadratic", False),
            "stat = max(abs(white(x)))": ("general", True),
            "stat = sqrt(mahal(x))": ("general", True),
        }
        for text, (cls, mem) in cases.items():
            r = I.check(_f(text))
            self.assertEqual(r["class"], cls, text)
            self.assertEqual(r["memoryless"], mem, text)
            self.assertTrue(r["verdict"])

    def test_myt_only_when_memoryless(self):
        mem = [m["key"] for m in I.check(_f("stat = mahal(x)"))["methods"]]
        ewma = [m["key"] for m in I.check(_f("param lam = 0.2\nz = lam*x + (1-lam)*z_prev\nstat = mahal(z)"))["methods"]]
        self.assertIn("myt", mem)
        self.assertNotIn("myt", ewma)

    def test_univariate_refused(self):
        with self.assertRaises(I.InterpretError):
            I.StatFn({"kind": "formula", "text": "stat = x", "direction": "upper"}, 1, np.eye(1))


class TestDecompose(unittest.TestCase):
    def _sums(self, res):
        total = res["contrib"].sum(axis=1) + res["residual"]
        np.testing.assert_allclose(total, res["stat"] - res["base"], atol=1e-8)

    def test_additive_exact(self):
        res = I.decompose(_f("stat = sum(square(x))"), _path(), "additive")
        self.assertTrue(res["exact"])
        self.assertLess(np.max(np.abs(res["residual"])), 1e-9)
        self._sums(res)

    def test_quadratic_equals_exact_shapley(self):
        f, X = _f("stat = mahal(x)"), _path(T=40)
        q = I.decompose(f, X, "quadratic")
        s = I.decompose(f, X, "shapley")
        self.assertTrue(q["exact"] and s["exact"])
        np.testing.assert_allclose(q["contrib"], s["contrib"], atol=1e-8)
        self._sums(q)

    def test_mewma_quadratic_exact(self):
        res = I.decompose(_f("param lam = 0.2\nz = lam*x + (1-lam)*z_prev\nstat = mahal(z)"), _path(), "quadratic")
        self.assertLess(np.max(np.abs(res["residual"])), 1e-8)
        top = np.argmax(res["contrib"][70:].sum(axis=0))
        self.assertEqual(top, 1)   # 偏移加在 x2 上

    def test_myt_sums_to_t2(self):
        f, X = _f("stat = mahal(x)"), _path(T=50)
        res = I.decompose(f, X, "myt", order=[2, 0, 3, 1])
        self.assertEqual(res["order"], [2, 0, 3, 1])
        np.testing.assert_allclose(res["contrib"].sum(axis=1), res["stat"] - res["base"], atol=1e-8)
        # 顺序里第一个变量的项就是它自己的标准化平方
        Sigma = I.cs_cov(4, 0.5)
        np.testing.assert_allclose(res["contrib"][:, 2], X[:, 2] ** 2 / Sigma[2, 2], atol=1e-8)

    def test_shapley_permutation_close_to_exact(self):
        f, X = _f("stat = max(abs(white(x)))"), _path(T=30)
        ex = I.decompose(f, X, "shapley")
        old = I.EXACT_SHAPLEY_P
        try:
            I.EXACT_SHAPLEY_P = 2
            ap = I.decompose(f, X, "shapley", n_perm=400, seed=1)
        finally:
            I.EXACT_SHAPLEY_P = old
        self.assertFalse(ap["exact"])
        self.assertIn("se", ap)
        np.testing.assert_allclose(ap["contrib"].sum(axis=1), ex["contrib"].sum(axis=1), atol=1e-8)
        self.assertLess(np.max(np.abs(ap["contrib"] - ex["contrib"])), 0.35)

    def test_approx_h_t2(self):
        h = I.approx_h(_f("stat = mahal(x)"), I.cs_cov(4, 0.5), 200)
        self.assertAlmostEqual(h, 14.86, delta=1.2)   # χ²₄ 的 0.995 分位


class TestInterpretableCharts(unittest.TestCase):
    def _data(self, n=600, p=4, seed=0):
        rng = np.random.default_rng(seed)
        L = np.linalg.cholesky(I.cs_cov(p, 0.5))
        return rng.standard_normal((n, p)) @ L.T

    def test_registered_as_ml(self):
        for key in ("sparse_ae", "attn_pred"):
            self.assertIn(key, REGISTRY)
            self.assertEqual(REGISTRY[key].family, "ml")

    def test_contributions_add_up(self):
        X = self._data()
        for key, params in (("sparse_ae", {"epochs": 200}), ("attn_pred", {"epochs": 100})):
            ch = get_chart(key, params)
            ch.fit(X)
            Y = self._data(n=80, seed=5)
            Y[40:, 2] += 4.0
            C = ch.contributions(Y)
            np.testing.assert_allclose(C.sum(axis=1), ch.statistic(Y), rtol=1e-8, atol=1e-8)
            self.assertEqual(int(np.argmax(C[40:].sum(axis=0))), 2, key)

    def test_attention_rows_sum_to_one(self):
        ch = get_chart("attn_pred", {"epochs": 60})
        ch.fit(self._data(n=300))
        A = ch.attention(self._data(n=10, seed=2))
        np.testing.assert_allclose(A.sum(axis=2), 1.0, atol=1e-9)
        np.testing.assert_allclose(np.diagonal(A, axis1=1, axis2=2), 0.0, atol=1e-12)

    def test_group_lasso_prunes_unrelated_variable(self):
        rng = np.random.default_rng(1)
        X = self._data(n=800)
        X = np.column_stack([X, rng.standard_normal(800)])   # x5 与其他变量无关
        ch = get_chart("sparse_ae", {"group_lasso": 1.0, "epochs": 1500, "bottleneck": 2})
        ch.fit(X)
        w = ch.weights([f"x{j + 1}" for j in range(5)])
        self.assertIn("x5", w["pruned"])
        self.assertNotIn("x1", w["pruned"])


class TestApi(unittest.TestCase):
    def test_routes(self):
        for r in ("/api/interpret/check", "/api/interpret/decompose", "/api/interpret/model"):
            self.assertIn(r, R)

    def test_check_and_decompose(self):
        b = {"kind": "formula", "text": "stat = mahal(x)", "dim": 3, "corr": 0.4}
        c = R["/api/interpret/check"](b)
        self.assertEqual(c["class"], "quadratic")
        d = R["/api/interpret/decompose"]({**b, "method": "auto", "data": {"source": "sim", "length": 150, "tau": 76,
                                                                           "shift_vars": [2], "delta": 3, "seed": 2}})
        self.assertEqual(d["method"], "quadratic")
        self.assertTrue(d["exact"])
        self.assertEqual(len(d["contrib"]), 150)
        self.assertTrue(d["h_note"])
        late = [a for a in d["at_alarm"] if a["t"] > 80]
        self.assertTrue(late)
        self.assertEqual(late[0]["top"][0], "x3")

    def test_model_api(self):
        r = R["/api/interpret/model"]({"model": "attn_pred", "params": {"epochs": 80}, "dim": 3, "corr": 0.4,
                                       "data": {"source": "sim", "length": 120, "tau": 61, "shift_vars": [0], "delta": 3}})
        self.assertEqual(r["weights"]["kind"], "attention")
        self.assertEqual(len(r["weights"]["attention"]), 3)
        self.assertGreater(r["h"], 0)
        self.assertTrue(r["notes"])

    def test_bad_input(self):
        from spc_lab.studio.interpret_api import InputError
        with self.assertRaises(InputError):
            R["/api/interpret/model"]({"model": "nope"})
        with self.assertRaises(Exception):
            R["/api/interpret/decompose"]({"kind": "formula", "text": "stat = mahal(x)", "dim": 3,
                                           "data": {"source": "sim", "shift_vars": [9]}})


class TestPage(unittest.TestCase):
    def test_page_wired(self):
        html = _read("index.html")
        self.assertIn('data-tab="explain"', html)
        self.assertIn('id="tab-explain"', html)
        self.assertIn('id="explainBox"', html)
        self.assertIn("/static/explainability.js", html)
        js = _read("explainability.js")
        for api in ("/api/interpret/check", "/api/interpret/decompose", "/api/interpret/model"):
            self.assertIn(api, js)

    def test_english_for_page_strings(self):
        i18n = _read("i18n.js")
        for s in ("可解释性设计", "一、这个统计量能按变量分解吗？", "三、设计上就可解释的模型", "检查可分解性", "训练并解释"):
            self.assertRegex(i18n, '"' + re.escape(s) + '"\\s*:')


if __name__ == "__main__":
    unittest.main()
