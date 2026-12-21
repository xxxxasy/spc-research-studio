"""统计分析模块的测试：分布函数对照教科书表值，检验的 p 值对照 R 的已知输出、穷举或蒙特卡洛。"""
import itertools
import math
import unittest

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab import stats
    from spc_lab.stats import dist


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DistributionTests(unittest.TestCase):
    def test_table_values(self):
        cases = [(dist.norm_ppf(0.975), 1.959963985), (dist.norm_ppf(0.001), -3.090232306),
                 (dist.t_ppf(0.975, 10), 2.228138852), (dist.t_ppf(0.975, 1), 12.70620474),
                 (dist.t_ppf(0.95, 30), 1.697260887), (dist.t_ppf(0.025, 5), -2.570581836),
                 (dist.chi2_ppf(0.95, 10), 18.30703805), (dist.chi2_ppf(0.05, 10), 3.940299136),
                 (dist.chi2_ppf(0.975, 1), 5.023886187), (dist.f_ppf(0.95, 5, 10), 3.325834530),
                 (dist.f_ppf(0.99, 2, 20), 5.848932), (dist.t_sf(2.0, 5) * 2, 0.1019394788)]
        for got, want in cases:
            self.assertAlmostEqual(float(got), want, delta=2e-6 * max(1, abs(want)))

    def test_cdf_ppf_roundtrip_and_tails(self):
        for p in (1e-8, 0.01, 0.3, 0.5, 0.9, 0.999999):
            self.assertAlmostEqual(float(dist.norm_cdf(dist.norm_ppf(p))), p, delta=1e-12 + 1e-9 * p)
            self.assertAlmostEqual(float(dist.t_cdf(dist.t_ppf(p, 7.5), 7.5)), p, delta=1e-9)
            self.assertAlmostEqual(float(dist.chi2_cdf(dist.chi2_ppf(p, 3), 3)), p, delta=1e-9)
            self.assertAlmostEqual(float(dist.f_cdf(dist.f_ppf(p, 4, 9), 4, 9)), p, delta=1e-9)
        self.assertAlmostEqual(dist.betainc(3.0, 3.0, 0.5), 0.5, places=14)
        self.assertGreater(float(dist.norm_sf(9.0)), 0)  # 尾部不下溢为 0
        self.assertAlmostEqual(dist.binom_cdf(3, 10, 0.5), 176 / 1024, places=14)
        self.assertAlmostEqual(dist.binom_sf(7, 10, 0.5), 176 / 1024, places=14)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class NormalityTests(unittest.TestCase):
    def test_shapiro_known_value(self):
        # R: shapiro.test(c(148,154,158,160,161,162,166,170,182,195,236)) → W = 0.78881, p = 0.006704
        r = stats.shapiro_wilk([148, 154, 158, 160, 161, 162, 166, 170, 182, 195, 236])
        self.assertAlmostEqual(r["W"], 0.78881, places=4)
        self.assertAlmostEqual(r["p"], 0.006704, delta=2e-5)

    def test_p_values_uniform_under_normality(self):
        rng = np.random.default_rng(2024)
        for n in (6, 15, 60):
            sw = np.array([stats.shapiro_wilk(rng.standard_normal(n))["p"] for _ in range(3000)])
            ad = np.array([stats.anderson_darling(rng.standard_normal(max(n, 8)))["p"] for _ in range(3000)])
            for p in (sw, ad):
                self.assertAlmostEqual(float(np.mean(p < 0.05)), 0.05, delta=0.015, msg=n)
                self.assertAlmostEqual(float(np.mean(p < 0.20)), 0.20, delta=0.03, msg=n)

    def test_detects_skewness_and_invariance(self):
        rng = np.random.default_rng(1)
        x = rng.exponential(size=80)
        self.assertLess(stats.shapiro_wilk(x)["p"], 0.001)
        self.assertLess(stats.anderson_darling(x)["p"], 0.001)
        a, b = stats.shapiro_wilk(x), stats.shapiro_wilk(3 * x + 100)
        self.assertAlmostEqual(a["W"], b["W"], places=10)
        with self.assertRaises(stats.StatsError):
            stats.shapiro_wilk([1, 1, 1, 1])
        rep = stats.normality_report([1.0, 2.0, 2.5, 4.0, 5.5])
        self.assertIn("error", rep["anderson_darling"])  # n < 8
        self.assertIn("p", rep["shapiro_wilk"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class CapabilityTests(unittest.TestCase):
    def test_constants(self):
        for n, v in ((2, 1.128), (3, 1.693), (5, 2.326), (10, 3.078), (25, 3.931)):
            self.assertAlmostEqual(stats.d2(n), v, delta=6e-4)
        for n, v in ((2, 0.7979), (5, 0.9400), (10, 0.9727), (25, 0.9896)):
            self.assertAlmostEqual(stats.c4(n), v, delta=1e-4)

    def test_indices_by_hand(self):
        x = np.array([9.8, 10.2, 10.1, 9.9, 10.0, 10.4, 9.7, 10.1, 10.0, 9.9, 10.3, 9.8])
        r = stats.capability(x, lsl=9.0, usl=11.0, target=10.0)
        sw = np.mean(np.abs(np.diff(x))) / stats.d2(2)
        so = np.std(x, ddof=1)
        m = x.mean()
        self.assertAlmostEqual(r["sd_within"], sw, delta=1e-5)
        self.assertAlmostEqual(r["within"]["Cp"], 2 / (6 * sw), delta=1e-3)
        self.assertAlmostEqual(r["within"]["Cpk"], min(m - 9, 11 - m) / (3 * sw), delta=1e-3)
        self.assertAlmostEqual(r["overall"]["Ppk"], min(m - 9, 11 - m) / (3 * so), delta=1e-3)
        self.assertAlmostEqual(r["overall"]["Cpm"], 2 / (6 * math.sqrt(np.sum((x - 10) ** 2) / 11)), delta=1e-3)
        one = stats.capability(x, usl=11.0)
        self.assertIsNone(one["within"]["Cp"])
        self.assertAlmostEqual(one["within"]["Cpk"], one["within"]["CPU"])
        with self.assertRaises(stats.StatsError):
            stats.capability(x)
        with self.assertRaises(stats.StatsError):
            stats.capability(x, lsl=11, usl=9)

    def test_subgroup_methods(self):
        rng = np.random.default_rng(7)
        x = rng.normal(50, 2, (40, 5))
        sp = math.sqrt(np.mean(np.var(x, axis=1, ddof=1))) / stats.c4(40 * 4 + 1)
        rbar = np.mean(np.ptp(x, axis=1)) / stats.d2(5)
        sbar = np.mean(np.std(x, axis=1, ddof=1)) / stats.c4(5)
        for method, want in (("auto", sp), ("rbar", rbar), ("sbar", sbar)):
            r = stats.capability(x.ravel(), 44, 56, size=5, within=method)
            self.assertAlmostEqual(r["sd_within"], want, delta=1e-4, msg=method)
            self.assertEqual(r["subgroups"]["count"], 40)
        big = rng.normal(0, 2, (400, 5))  # 大样本时三种估计都接近真值 2
        for method in ("auto", "rbar", "sbar"):
            self.assertAlmostEqual(stats.capability(big.ravel(), -6, 6, size=5, within=method)["sd_within"], 2,
                                   delta=0.08, msg=method)
        labels = np.repeat(np.arange(40), 5)
        a = stats.capability(x.ravel(), 44, 56, groups=list(labels))
        b = stats.capability(x.ravel(), 44, 56, size=5)
        self.assertEqual(a["within"], b["within"])

    def test_boxcox(self):
        rng = np.random.default_rng(3)
        y = np.exp(rng.normal(0, 0.5, 400))
        self.assertAlmostEqual(stats.boxcox_lambda(y)["lambda"], 0, delta=0.2)
        z = rng.normal(3, 0.6, 400) ** 2  # 平方根变换后为正态：λ 的置信区间应包含 0.5
        lo, hi = stats.boxcox_lambda(z)["ci"]
        self.assertLessEqual(lo, 0.5)
        self.assertGreaterEqual(hi, 0.5)
        r = stats.capability(y, usl=4.0, transform="boxcox", lam=0.0)
        # 对数正态 σ=0.5：P(X > 4) = P(Z > ln4/0.5)，Ppk ≈ z/3
        self.assertAlmostEqual(r["overall"]["Ppk"], math.log(4) / 0.5 / 3, delta=0.12)
        raw = stats.capability(y, usl=4.0)
        self.assertTrue(any("Box-Cox" in n for n in raw["notes"]))
        with self.assertRaises(stats.StatsError):
            stats.capability(np.r_[y, -1.0], usl=4.0, transform="boxcox")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class HypothesisTests(unittest.TestCase):
    def test_known_results(self):
        # R: binom.test(7, 20) → p = 0.2632，95% CI 0.1539092–0.5921885
        r = stats.prop_one(7, 20)
        self.assertAlmostEqual(r["p"], 0.2632, delta=1e-4)
        self.assertAlmostEqual(r["ci"][0], 0.1539092, delta=1e-6)
        self.assertAlmostEqual(r["ci"][1], 0.5921885, delta=1e-6)
        # 品茶实验：fisher.test(matrix(c(3,1,1,3),2)) → p = 0.4857
        self.assertAlmostEqual(stats.fisher_exact(3, 4, 1, 4), 0.4857, delta=1e-4)
        self.assertAlmostEqual(stats.fisher_exact(3, 4, 1, 4, "greater"), 0.2429, delta=1e-4)

    def test_identities(self):
        rng = np.random.default_rng(11)
        x, y = rng.normal(0, 1, 13), rng.normal(0.5, 1, 9)
        pooled = stats.t_two(x, y, equal_var=True)
        an = stats.anova_oneway(x, y)
        self.assertAlmostEqual(pooled["p"], an["p"], places=5)
        self.assertAlmostEqual(pooled["statistic"]["value"] ** 2, an["statistic"]["value"], places=3)
        a, b = stats.t_paired(x[:9], y), stats.t_one(x[:9] - y)
        self.assertEqual(a["p"], b["p"])
        one = stats.t_one(x, 0.2, "greater")
        self.assertIsNone(one["ci"][1])
        self.assertAlmostEqual(stats.t_one(x, 0.2, "less")["p"] + one["p"], 1.0, places=5)

    def test_type_one_error_and_coverage(self):
        rng = np.random.default_rng(99)
        rej = {"welch": 0, "var": 0, "lev": 0, "mw": 0, "wil": 0, "sign": 0}
        cover = 0
        N = 1500
        for _ in range(N):
            x, y = rng.normal(5, 1, 12), rng.normal(5, 3, 20)
            w = stats.t_two(x, y)
            rej["welch"] += w["p"] < 0.05
            cover += w["ci"][0] <= 0 <= w["ci"][1]
            a, b = rng.normal(0, 2, 15), rng.normal(0, 2, 18)
            rej["var"] += stats.var_two(a, b)["p"] < 0.05
            rej["lev"] += stats.levene(a, b)["p"] < 0.05
            rej["mw"] += stats.mann_whitney(a, b)["p"] < 0.05
            rej["wil"] += stats.wilcoxon(a)["p"] < 0.05
            rej["sign"] += stats.sign_test(a)["p"] < 0.05
        for k, v in rej.items():
            limit = 0.05 if k == "sign" else 0.065  # 符号检验离散，实际水平偏低
            self.assertLess(v / N, limit, k)
            self.assertGreater(v / N, 0.02, k)
        self.assertAlmostEqual(cover / N, 0.95, delta=0.015)

    def test_exact_rank_tests_against_enumeration(self):
        rng = np.random.default_rng(5)
        x, y = rng.normal(size=5), rng.normal(0.8, 1, size=4)
        allv = np.concatenate([x, y])
        u_obs = sum(a > b for a in x for b in y)
        us = []
        for comb in itertools.combinations(range(9), 5):
            xs, ys = allv[list(comb)], np.delete(allv, list(comb))
            us.append(sum(a > b for a in xs for b in ys))
        us = np.array(us)
        r = stats.mann_whitney(x, y, "less")
        self.assertEqual(r["method"], "精确")
        self.assertAlmostEqual(r["p"], float(np.mean(us <= u_obs)), places=5)
        self.assertAlmostEqual(stats.mann_whitney(x, y, "greater")["p"], float(np.mean(us >= u_obs)), places=5)
        d = rng.normal(0.3, 1, 8)
        ranks = np.argsort(np.argsort(np.abs(d))) + 1
        w_obs = ranks[d > 0].sum()
        ws = [sum(rk for rk, s in zip(ranks, signs) if s) for signs in itertools.product([0, 1], repeat=8)]
        self.assertAlmostEqual(stats.wilcoxon(d, 0, "greater")["p"], float(np.mean(np.array(ws) >= w_obs)), places=5)

    def test_sign_test_interval(self):
        x = np.arange(1.0, 16.0)
        r = stats.sign_test(x, 8.0)
        self.assertEqual(r["counts"], {"above": 7, "below": 7, "equal": 1})
        self.assertAlmostEqual(r["p"], 1.0)
        self.assertEqual(r["conf"], 0.95)                 # 检验水平 = 用户的置信水平
        self.assertGreaterEqual(r["ci_conf"], 0.95)       # 区间实际达到的置信度另报
        self.assertEqual(r["ci"], [4.0, 12.0])  # 次序统计量 x(4)、x(12)，置信度 0.9648

    def test_bad_inputs(self):
        for call in (lambda: stats.t_one([1.0]), lambda: stats.t_one([2.0, 2.0, 2.0]),
                     lambda: stats.prop_one(5, 3), lambda: stats.var_one([1, 2, 3], 0),
                     lambda: stats.t_one([1, 2, 3], alternative="bigger"), lambda: stats.wilcoxon([0.0, 0.0])):
            with self.assertRaises(stats.StatsError):
                call()


if __name__ == "__main__":
    unittest.main()
