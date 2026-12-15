"""第 3 轮测量系统分析：嵌套型量具 R&R、属性一致性（Fleiss κ、Kendall）、线性与偏倚、类型 1 量具研究。"""
import math
import unittest
from collections import OrderedDict

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab import stats
    from spc_lab.stats import msa
    from spc_lab.stats.dist import t_sf
    from spc_lab.studio import api, quality_api
    from spc_lab.studio.store import STORE

# Fleiss (1971) 的例子（Wikipedia “Fleiss' kappa” 条目）：10 个对象、14 名评价者、5 个类别，κ = 0.210
FLEISS_TABLE = [[0, 0, 0, 0, 14], [0, 2, 6, 4, 2], [0, 0, 3, 5, 6], [0, 3, 9, 2, 0], [2, 2, 8, 1, 1],
                [7, 7, 0, 0, 0], [3, 2, 6, 3, 0], [2, 5, 3, 2, 2], [6, 5, 2, 1, 0], [0, 2, 2, 3, 7]]


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class KappaKendallTests(unittest.TestCase):
    def test_fleiss_textbook(self):
        r = msa.fleiss_kappa(np.array(FLEISS_TABLE))
        self.assertAlmostEqual(r["P_bar"], 0.378, places=3)
        self.assertAlmostEqual(r["P_e"], 0.213, places=3)
        self.assertAlmostEqual(r["kappa"], 0.210, places=3)
        # 类别 1 的 κⱼ 独立计算：1 − Σxᵢⱼ(m − xᵢⱼ) / (N·m(m − 1)·pⱼqⱼ)
        X = np.array(FLEISS_TABLE, float)
        pj = X[:, 0].sum() / 140
        kj = 1 - np.sum(X[:, 0] * (14 - X[:, 0])) / (10 * 14 * 13 * pj * (1 - pj))
        self.assertAlmostEqual(r["per_category"][0]["kappa"], kj, places=10)

    def test_kendall_w(self):
        # 完全一致 W = 1；无结时 W = 12S / (m²(N³ − N))
        self.assertAlmostEqual(msa.kendall_w(np.array([[1, 2, 3, 4, 5]] * 3))["W"], 1.0)
        R = np.array([[1, 2, 3, 4, 5, 6], [2, 1, 3, 5, 4, 6], [1, 3, 2, 4, 6, 5], [3, 1, 2, 4, 5, 6]], float)
        Rj = R.sum(0)
        W = 12 * np.sum((Rj - Rj.mean()) ** 2) / (16 * (216 - 6))
        self.assertAlmostEqual(msa.kendall_w(R)["W"], W, places=12)

    def test_kendall_tau_b(self):
        x = np.array([1, 2, 3, 4, 5, 6, 7.0])
        self.assertAlmostEqual(msa.kendall_tau_b(x, x)["tau"], 1.0)
        self.assertAlmostEqual(msa.kendall_tau_b(x, -x)["tau"], -1.0)
        y = np.array([1, 3, 2, 4, 5, 7, 6.0])  # 2 对不一致：τ = (21 − 4)/21
        self.assertAlmostEqual(msa.kendall_tau_b(x, y)["tau"], 17 / 21, places=12)

    def test_attribute_agreement(self):
        rng = np.random.default_rng(3)
        truth = rng.integers(0, 2, 20)
        resp, samp, app, std = [], [], [], []
        for a in "ABC":
            for _ in range(2):
                for i in range(20):
                    v = truth[i] if rng.random() < 0.9 else 1 - truth[i]
                    resp.append("PF"[v]); samp.append(i); app.append(a); std.append("PF"[truth[i]])
        r = msa.attribute_agreement(resp, samp, app, std)
        # 检验员自身一致率独立计算
        R = np.array(resp).reshape(3, 2, 20)
        for j, row in enumerate(r["within"]):
            self.assertEqual(row["matched"], int(np.sum(R[j, 0] == R[j, 1])))
        allsame = int(np.sum([(R[:, :, i] == np.array(list("PF"))[truth[i]]).all() for i in range(20)]))
        self.assertEqual(r["all_vs_standard"]["matched"], allsame)
        self.assertGreater(r["kappa_all_vs_standard"]["overall"]["kappa"], 0.5)
        # 有序数据：给出 Kendall W
        o = msa.attribute_agreement([1 + (ord(v) - 70) // 10 for v in resp], samp, app, None, ordinal=True)
        self.assertIsNotNone(o["kendall_between"]["W"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class NestedLinearityType1Tests(unittest.TestCase):
    def test_nested_variance_components(self):
        rng = np.random.default_rng(4)
        a, b, n = 3, 5, 3
        y, part, op = [], [], []
        for i in range(a):
            oi = rng.normal(0, 0.3)
            for j in range(b):
                pj = rng.normal(0, 1.0)
                for _ in range(n):
                    y.append(10 + oi + pj + rng.normal(0, 0.2)); part.append(j + 1); op.append(f"O{i}")
        r = msa.gauge_rr_nested(y, part, op, tolerance=8)
        Y = np.array(y).reshape(a, b, n)
        g = Y.mean()
        mo, mp = Y.mean((1, 2)), Y.mean(2)
        ms_o = b * n * np.sum((mo - g) ** 2) / (a - 1)
        ms_po = n * np.sum((mp - mo[:, None]) ** 2) / (a * (b - 1))
        ms_e = np.sum((Y - mp[:, :, None]) ** 2) / (a * b * (n - 1))
        tab = {t["source_en"]: t for t in r["anova"]}
        self.assertAlmostEqual(tab["Operator"]["ms"], ms_o, places=4)
        self.assertAlmostEqual(tab["Part (Operator)"]["ms"], ms_po, places=4)
        self.assertAlmostEqual(tab["Repeatability"]["ms"], ms_e, places=4)
        comp = {c["source_en"]: c for c in r["components"]}
        var_o = max(0, (ms_o - ms_po) / (b * n))
        self.assertAlmostEqual(comp["Total gauge R&R"]["var"], ms_e + var_o, places=4)
        self.assertAlmostEqual(comp["Part-to-part"]["var"], max(0, (ms_po - ms_e) / n), places=4)
        with self.assertRaises(stats.StatsError):
            msa.gauge_rr_nested(y[:-1], part[:-1], op[:-1])

    def test_linearity_regression(self):
        rng = np.random.default_rng(5)
        ref = np.repeat([2, 4, 6, 8, 10.0], 12)
        y = ref + 0.02 * ref - 0.05 + rng.normal(0, 0.05, ref.size)
        r = msa.linearity_bias(y, ref, process_var=6.0)
        slope, icpt = np.polyfit(ref, y - ref, 1)
        self.assertAlmostEqual(r["regression"]["slope"], slope, places=6)
        self.assertAlmostEqual(r["regression"]["intercept"], icpt, places=6)
        self.assertLess(r["regression"]["p_slope"], 1e-6)
        self.assertAlmostEqual(r["linearity"], abs(slope) * 6.0, places=5)
        self.assertAlmostEqual(r["pct_linearity"], 100 * abs(slope), places=3)

    def test_type1_formula(self):
        # Cg = (0.2·T)/(6s)，Cgk = (0.1·T − |x̄ − Xm|)/(3s)（Bosch Booklet 10，K = 20%，L = 6）
        rng = np.random.default_rng(6)
        y = 10.002 + rng.normal(0, 0.002, 50)
        r = msa.type1_gage(y, 10.0, tolerance=0.1)
        m, s = y.mean(), y.std(ddof=1)
        self.assertAlmostEqual(r["Cg"], 0.2 * 0.1 / (6 * s), places=3)
        self.assertAlmostEqual(r["Cgk"], (0.1 * 0.1 - abs(m - 10)) / (3 * s), places=3)
        t = (m - 10) / (s / math.sqrt(50))
        self.assertAlmostEqual(r["p"], 2 * float(t_sf(abs(t), 49)), places=4)
        r4 = msa.type1_gage(y, 10.0, lsl=9.95, usl=10.05, width=4)
        self.assertAlmostEqual(r4["Cg"], 0.2 * 0.1 / (4 * s), places=3)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class MsaApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(8)
        n = 60
        cls.ds = STORE.add("第3轮测量", OrderedDict([
            ("y", 10 + rng.normal(0, 0.01, n)), ("ref", np.repeat([9.0, 10, 11], 20)),
            ("lin", np.repeat([9.0, 10, 11], 20) + rng.normal(0, 0.01, n)),
            ("part", np.tile(np.repeat(np.arange(1, 6), 2), 6).astype(float)),
            ("op", ["A"] * 20 + ["B"] * 20 + ["C"] * 20),
            ("rate", ["P" if v > 0 else "F" for v in rng.normal(size=n)]),
            ("smp", np.tile(np.arange(1, 11), 6).astype(float)),
            ("std", ["P" if i % 2 else "F" for i in range(n)])]), "imported", {})

    def call(self, fn, **req):
        return fn({"dataset": self.ds.id, **req})

    def test_endpoints(self):
        r = self.call(quality_api.gage_nested, column="y", part="part", operator="op", tolerance=0.5)
        self.assertIn("interpretation", r)
        r = self.call(quality_api.type1, column="y", reference=10, tolerance=0.5)
        self.assertGreater(r["Cg"], 1)
        r = self.call(quality_api.linearity, column="lin", reference="ref")
        self.assertIn("regression", r)
        r = self.call(quality_api.attribute, column="rate", sample="smp", appraiser="op", standard="std")
        self.assertTrue(r["has_standard"])
        with self.assertRaises(api.InputError):
            self.call(quality_api.type1, column="y", tolerance=0.5)
        with self.assertRaises(api.InputError):
            self.call(quality_api.gage_nested, column="y", part="y", operator="op")


if __name__ == "__main__":
    unittest.main()
