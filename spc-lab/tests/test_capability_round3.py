"""第 3 轮：能力置信区间、非正态能力（分布拟合）、Johnson 变换、容差区间、六合图、合理子组检验、
经济设计（X̄ / EWMA / CUSUM）的测试。数值对照已发表的表或独立计算。"""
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
    from spc_lab.stats import capability_ext as cx
    from spc_lab.stats import distfit, johnson, optimize as O, tolerance as T
    from spc_lab.stats.dist import (chi2_ppf, digamma, gamma_cdf, nct_cdf, nct_ppf, norm_cdf, norm_ppf, t_cdf, trigamma)
    from spc_lab.studio import api, quality_api
    from spc_lab.studio.store import STORE


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DistributionFunctionTests(unittest.TestCase):
    def test_digamma_trigamma(self):
        self.assertAlmostEqual(digamma(1.0), -0.5772156649015329, places=12)
        self.assertAlmostEqual(digamma(0.5), -0.5772156649015329 - 2 * math.log(2), places=12)
        self.assertAlmostEqual(trigamma(1.0), math.pi ** 2 / 6, places=10)

    def test_gamma_cdf_closed_form(self):
        # 形状 3、尺度 1：P(X ≤ 2) = 1 − e⁻²(1 + 2 + 2)
        self.assertAlmostEqual(float(gamma_cdf(2.0, 3.0)), 1 - math.exp(-2) * 5, places=10)

    def test_noncentral_t(self):
        # δ = 0 时退化为 t 分布
        for t in (-2.0, 0.3, 1.7):
            self.assertAlmostEqual(float(nct_cdf(t, 7, 0.0)), float(t_cdf(t, 7)), places=9)
        # 大自由度时近似 N(δ, 1)
        self.assertAlmostEqual(float(nct_cdf(2.5, 5000, 1.5)), float(norm_cdf(1.0)), delta=2e-3)
        q = float(nct_ppf(0.95, 9, norm_ppf(0.9) * math.sqrt(10)))
        self.assertAlmostEqual(float(nct_cdf(q, 9, norm_ppf(0.9) * math.sqrt(10))), 0.95, places=8)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ToleranceTests(unittest.TestCase):
    def test_k_factors_published(self):
        # n = 10，p = 0.90，γ = 0.95：双侧精确 k = 2.856（Odeh & Owen 1980；NIST/SEMATECH 手册 7.2.6.3），
        # 单侧 k = 2.355（非中心 t：t'(0.95; 9, 1.2816·√10)/√10）
        self.assertAlmostEqual(T.k_exact(10, 0.90, 0.95), 2.856, delta=0.001)
        self.assertAlmostEqual(T.k_one_sided(10, 0.90, 0.95), 2.355, delta=0.001)
        self.assertAlmostEqual(T.k_exact(5, 0.95, 0.95), 5.079, delta=0.003)
        # Howe 近似略小、Guenther 修正略大于精确值
        self.assertLess(T.k_howe(10, 0.9, 0.95), T.k_exact(10, 0.9, 0.95))
        self.assertAlmostEqual(T.k_guenther(10, 0.9, 0.95), T.k_exact(10, 0.9, 0.95), delta=0.01)

    def test_nonparametric_sample_size(self):
        # Wilks：双侧 90%/95% 需要 n = 46；单侧 95%/95% 需要 n = 59
        self.assertEqual(T._n_needed(0.90, 0.95, 2), 46)
        self.assertEqual(T._n_needed(0.95, 0.95, 1), 59)

    def test_interval(self):
        x = np.random.default_rng(2).normal(50, 2, 60)
        r = T.tolerance_interval(x, 0.9, 0.95)
        m, s = x.mean(), x.std(ddof=1)
        self.assertAlmostEqual(r["normal"]["lower"], m - r["normal"]["k"] * s, places=4)
        self.assertTrue(r["nonparametric"]["attained"])
        u = T.tolerance_interval(x, 0.9, 0.95, sides="upper")
        self.assertIsNone(u["normal"]["lower"])
        self.assertLess(u["normal"]["upper"], r["normal"]["upper"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class CapabilityCITests(unittest.TestCase):
    def test_cp_chi_square_ci(self):
        # 单值数据、组内用合并……这里用子组大小 5 的合并标准差：ν = Σ(nᵢ − 1) = 80
        x = np.random.default_rng(11).normal(10, 1, 100)
        c = stats.capability(x, 7, 13, size=5, within="pooled", conf=0.95)
        row = next(rw for rw in c["ci"]["rows"] if rw["index"] == "Cp")
        cp = c["within"]["Cp"]
        nu = 80
        self.assertAlmostEqual(row["lower"], cp * math.sqrt(chi2_ppf(0.025, nu) / nu), places=3)
        self.assertAlmostEqual(row["upper"], cp * math.sqrt(chi2_ppf(0.975, nu) / nu), places=3)
        pp = next(rw for rw in c["ci"]["rows"] if rw["index"] == "Pp")
        self.assertAlmostEqual(pp["lower"], c["overall"]["Pp"] * math.sqrt(chi2_ppf(0.025, 99) / 99), places=3)

    def test_bissell_cpk(self):
        x = np.random.default_rng(12).normal(10.5, 1, 100)
        c = stats.capability(x, 7, 13, conf=0.90, ci_bound="lower")
        row = next(rw for rw in c["ci"]["rows"] if rw["index"] == "Ppk")
        ppk, n = c["overall"]["Ppk"], 100
        se = math.sqrt(1 / (9 * n) + ppk ** 2 / (2 * (n - 1)))
        self.assertAlmostEqual(row["lower"], ppk - norm_ppf(0.90) * se, places=3)
        self.assertIsNone(row["upper"])

    def test_cpm_ci_with_target(self):
        x = np.random.default_rng(13).normal(10, 1, 80)
        c = stats.capability(x, 7, 13, 10, conf=0.95)
        row = next(rw for rw in c["ci"]["rows"] if rw["index"] == "Cpm")
        self.assertLess(row["lower"], row["estimate"])
        self.assertGreater(row["upper"], row["estimate"])

    def test_d3_table(self):
        for n, v in ((2, 0.853), (3, 0.888), (5, 0.864), (10, 0.797)):
            self.assertAlmostEqual(cx.d3(n), v, delta=0.001)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DistFitTests(unittest.TestCase):
    def test_weibull_mle(self):
        # 独立核对：Weibull MLE 的形状参数满足 Σxᵏ ln x / Σxᵏ − 1/k − mean(ln x) = 0，尺度 = (Σxᵏ/n)^(1/k)
        x = np.random.default_rng(7).weibull(2.5, 500) * 10
        f = distfit.fit("weibull", x)
        k, lam = f["shape"], f["scale"]
        lx = np.log(x)
        g = np.sum(x ** k * lx) / np.sum(x ** k) - 1 / k - lx.mean()
        self.assertAlmostEqual(g, 0.0, places=7)
        self.assertAlmostEqual(lam, np.mean(x ** k) ** (1 / k), places=6)
        self.assertAlmostEqual(k, 2.5, delta=0.2)
        ident = distfit.identify(x)
        top = [f_["dist"] for f_ in ident["fits"][:4]]
        self.assertIn("weibull", top)

    def test_gamma_mle(self):
        x = np.random.default_rng(8).gamma(3.0, 2.0, 2000)
        f = distfit.fit("gamma", x)
        k = f["shape"]
        # MLE 条件：ln k − ψ(k) = ln(mean) − mean(ln x)
        self.assertAlmostEqual(math.log(k) - digamma(k), math.log(x.mean()) - np.log(x).mean(), places=8)

    def test_nonnormal_capability(self):
        x = np.random.default_rng(9).lognormal(1.0, 0.4, 300)
        r = cx.nonnormal_capability(x, usl=10.0, dist="lognormal")
        mu, s = np.log(x).mean(), np.log(x).std(ddof=0)
        q50, q99 = math.exp(mu), math.exp(mu + norm_ppf(0.99865) * s)
        self.assertAlmostEqual(r["indices"]["percentile"]["PPU"], (10 - q50) / (q99 - q50), places=3)
        exp_ppm = (1 - float(norm_cdf((math.log(10) - mu) / s))) * 1e6
        self.assertAlmostEqual(r["ppm"]["expected"]["total"], exp_ppm, delta=max(0.01, 1e-4 * exp_ppm))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class JohnsonTests(unittest.TestCase):
    def test_recovers_normality(self):
        z = norm_ppf((np.arange(1, 2001) - 0.5) / 2000)
        su = 10 + 2 * np.sinh((z - (-1)) / 1.5)            # SU：γ = −1，η = 1.5，λ = 2，ε = 10
        sb = 1 + 5 / (1 + np.exp(-(z - 0.5) / 1.2))         # SB：γ = 0.5，η = 1.2，λ = 5，ε = 1
        for x, fam in ((su, "SU"), (sb, "SB")):
            f = johnson.johnson_fit(np.random.default_rng(1).permutation(x))
            self.assertEqual(f["family"], fam)
            t = johnson.johnson_transform(x, f)
            self.assertGreater(f["p"], 0.5)
            self.assertAlmostEqual(float(np.corrcoef(t, z)[0, 1]), 1.0, places=3)
            back = johnson.johnson_inverse(t, f)
            self.assertTrue(np.allclose(back, x, rtol=1e-8, atol=1e-8))

    def test_capability_with_johnson(self):
        x = np.random.default_rng(3).lognormal(0, 0.5, 150)
        c = stats.capability(x, None, 5.0, transform="johnson")
        self.assertIn("johnson", c)
        self.assertGreater(c["normality"]["p"], 0.05)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class SixpackRationalTests(unittest.TestCase):
    def test_sixpack(self):
        x = np.random.default_rng(4).normal(10, 1, 125)
        r = cx.sixpack(x, 6, 14, size=5)
        self.assertEqual(r["charts"]["top"]["kind"], "Xbar")
        self.assertEqual(r["charts"]["bottom"]["kind"], "R")
        self.assertEqual(len(r["last"]["values"]), 25)
        self.assertIn("ci", r["capability"])
        r1 = cx.sixpack(x[:40], 6, 14)
        self.assertEqual(r1["charts"]["bottom"]["kind"], "MR")

    def test_rational_subgroups(self):
        rng = np.random.default_rng(5)
        ok = rng.normal(0, 1, 125)
        r = cx.rational_subgroups(ok, size=5)
        self.assertEqual(r["verdict"], "ok")
        # 子组内只有很小的波动、子组间有大的批间差：不合理子组
        bad = np.repeat(rng.normal(0, 3, 25), 5) + rng.normal(0, 0.3, 125)
        r = cx.rational_subgroups(bad, size=5)
        self.assertEqual(r["verdict"], "not_rational")
        self.assertLess(r["anova"]["p"], 1e-6)
        # 独立核对 F：单因子方差分析
        g = bad.reshape(25, 5)
        msb = 5 * np.sum((g.mean(1) - g.mean()) ** 2) / 24
        msw = np.sum((g - g.mean(1, keepdims=True)) ** 2) / 100
        self.assertAlmostEqual(r["anova"]["F"], msb / msw, delta=1e-3 * msb / msw)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class EconomicDesignTests(unittest.TestCase):
    def test_ewma_economic_reproducible(self):
        a = O.economic_design(chart="ewma", budget=300, seed=3, methods=("ga", "sa"))
        b = O.economic_design(chart="ewma", budget=300, seed=3, methods=("ga", "sa"))
        self.assertEqual(a["best"]["x"], b["best"]["x"])
        self.assertEqual(a["best"]["objective"], b["best"]["objective"])
        # 表中的费用和 ARL 由显示的（取整后的）参数重算即可复现
        x = [a["best"]["x"][k] for k in a["names"]]
        c = O.econ_eval("ewma", x, a["params"], O.ECON_CHARTS["ewma"]["m_report"])
        self.assertAlmostEqual(c["cost"], a["best"]["objective"], places=5)
        self.assertAlmostEqual(c["arl0"], a["best"]["arl0"], places=3)
        self.assertLess(a["best"]["objective"], a["reference"]["cost"])

    def test_xbar_displayed_values_consistent(self):
        r = O.economic_design(budget=400, seed=1)
        x = r["best"]["x"]
        self.assertEqual(x["L"], round(x["L"], 4))
        alpha = 2 * float(norm_cdf(-x["L"]))
        self.assertAlmostEqual(r["best"]["arl0"], 1 / alpha, places=4)
        self.assertIn("tied", r["equivalence"])

    def test_cusum_economic_and_calibration(self):
        h = O.calibrate_fine("cusum", 0.5, 370.0)
        self.assertAlmostEqual(h, 4.77, delta=0.01)
        r = O.economic_design(chart="cusum", budget=200, seed=2, methods=("pso",), min_arl0=200)
        self.assertTrue(r["best"]["feasible"])
        self.assertGreaterEqual(r["best"]["arl0"], 200)

    def test_bad_chart(self):
        with self.assertRaises(stats.StatsError):
            O.economic_design(chart="xyz")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class QualityApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(21)
        x = rng.lognormal(1, 0.3, 100)
        cls.ds = STORE.add("第3轮能力", OrderedDict([("x", x), ("g", np.repeat(np.arange(1, 21), 5).astype(float))]), "imported", {})

    def call(self, fn, **req):
        return fn({"dataset": self.ds.id, **req})

    def test_endpoints(self):
        r = self.call(quality_api.nonnormal, column="x", usl=8.0)
        self.assertIn("interpretation", r)
        self.assertEqual(len(r["transforms"]), 3)
        r = self.call(quality_api.sixpack, column="x", lsl=0.5, usl=8.0, subgroup={"column": "g"})
        self.assertIn("zh", r["interpretation"])
        r = self.call(quality_api.tolerance_interval, column="x", p=0.9, conf=0.95)
        self.assertIn("headline", r["interpretation"]["en"])
        r = self.call(quality_api.rational, column="x", subgroup={"size": 5})
        self.assertIn(r["verdict"], ("ok", "check", "not_rational"))
        with self.assertRaises(api.InputError):
            self.call(quality_api.rational, column="x")
        with self.assertRaises(api.InputError):
            self.call(quality_api.nonnormal, column="x", usl=8, dist="nope")

    def test_routes_registered(self):
        from spc_lab.studio import server
        for k in quality_api.ROUTES:
            self.assertIn(k, server.ROUTES)


if __name__ == "__main__":
    unittest.main()
