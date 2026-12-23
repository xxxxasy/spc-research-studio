"""控制图常数（stats/constants.py）与特殊函数（stats/special.py）的测试：对照教科书表值和已知的精确值，
并确认各处旧的导入路径都指向同一份实现。"""
import importlib
import math
import unittest

import numpy as np

from spc_lab.stats import constants as K
from spc_lab.stats import special as S
from spc_lab.stats._util import StatsError


class ConstantsTableTests(unittest.TestCase):
    def test_montgomery_values(self):
        # Montgomery《统计质量控制导论》附表 VI
        for n, v in {2: 1.128, 5: 2.326, 10: 3.078, 25: 3.931}.items():
            self.assertAlmostEqual(K.d2(n), v, delta=6e-4)
        for n, v in {2: 0.853, 5: 0.864, 25: 0.708}.items():
            self.assertEqual(K.d3(n), v)
            self.assertAlmostEqual(K.d3_exact(n), v, delta=6e-4)
        for n, v in {2: 0.7979, 5: 0.9400, 25: 0.9896}.items():
            self.assertAlmostEqual(K.c4(n), v, delta=6e-5)
        self.assertEqual((K.A2(5), K.D3(5), K.D4(5)), (0.577, 0.0, 2.114))
        self.assertEqual((K.A3(5), K.B3(6), K.B4(5), K.D3(7)), (1.427, 0.030, 2.089, 0.076))

    def test_exact_closed_forms(self):
        self.assertAlmostEqual(K.d2(2), 2 / math.sqrt(math.pi), places=14)
        self.assertAlmostEqual(K.d2(3), 3 / math.sqrt(math.pi), places=14)
        self.assertAlmostEqual(K.c4(2), math.sqrt(2 / math.pi), places=15)
        self.assertAlmostEqual(K.d3_exact(2), math.sqrt(2 - 4 / math.pi), places=11)

    def test_tables_agree_with_definitions(self):
        """表值（三位或四位小数）与由精确 d₂、d₃、c₄ 算出的定义式一致。"""
        for n in range(2, K.TABLE_MAX + 1):
            d2, d3, c4 = K.d2(n), K.d3_exact(n), K.c4(n)
            self.assertAlmostEqual(K.D2_TABLE[n], d2, delta=6e-4)
            self.assertAlmostEqual(K.D3_TABLE[n], d3, delta=6e-4)
            self.assertAlmostEqual(K.C4_TABLE[n], c4, delta=6e-5)
            w = 3 * math.sqrt(1 - c4 * c4) / c4
            want = {"A2": 3 / (d2 * math.sqrt(n)), "A3": 3 / (c4 * math.sqrt(n)), "B3": max(0.0, 1 - w),
                    "B4": 1 + w, "D3": max(0.0, 1 - 3 * d3 / d2), "D4": 1 + 3 * d3 / d2}
            for name, v in want.items():
                self.assertAlmostEqual(K.FACTOR_TABLE[name][n], v, delta=1.1e-3, msg=f"{name}({n})")

    def test_large_n_continuity_at_table_boundary(self):
        # 表的最后一格与积分值相差不到表的舍入误差；26 起用积分，单调下降
        self.assertAlmostEqual(K.d3(25), K.d3_exact(25), delta=6e-4)
        self.assertLess(K.d3(26), K.d3(25) + 6e-4)
        self.assertLess(K.d3(26), K.d3_exact(25))
        for n in (50, 100):
            self.assertLess(K.d3(n), K.d3(n - 1))
            self.assertGreater(K.d2(n), K.d2(n - 1))
            self.assertGreater(K.c4(n), K.c4(n - 1))
        # 公开文献中的大样本值：d₂(50) ≈ 4.498，d₂(100) ≈ 5.015，c₄(100) ≈ 0.99748
        self.assertAlmostEqual(K.d2(50), 4.498, delta=6e-4)
        self.assertAlmostEqual(K.d2(100), 5.015, delta=6e-4)
        self.assertAlmostEqual(K.c4(100), 0.99748, delta=1e-5)
        # 超出表格后的系数按定义式，紧接着表的最后一格
        for name in ("A2", "A3", "B3", "B4", "D3", "D4"):
            f = getattr(K, name)
            self.assertAlmostEqual(f(26), f(25), delta=0.02, msg=name)

    def test_vectorized_and_errors(self):
        out = K.d2(np.array([2, 5, 10]))
        self.assertEqual(out.shape, (3,))
        self.assertEqual(float(out[1]), K.d2(5))
        self.assertTrue(np.allclose(K.c4([2, 25]), [K.c4(2), K.c4(25)]))
        for bad in (1, 0, 2.5):
            with self.assertRaises(StatsError):
                K.d2(bad)
        with self.assertRaises(ValueError):     # StatsError 是 ValueError 的子类，引擎沿用 ValueError
            K.c4(1)

    def test_old_import_paths_use_one_implementation(self):
        cap = importlib.import_module("spc_lab.stats.capability")
        sig = importlib.import_module("spc_lab.stats.sigma")
        est = importlib.import_module("spc_lab.engine.estimated")
        self.assertIs(cap.d2, K.d2)
        self.assertIs(cap.c4, K.c4)
        self.assertIs(est.d2, K.d2)
        self.assertIs(est.c4, K.c4)
        self.assertIs(sig.D3_TABLE, K.D3_TABLE)
        ctl = importlib.import_module("spc_lab.stats.control")
        cx = importlib.import_module("spc_lab.stats.capability_ext")
        self.assertEqual(ctl.d3(10), 0.797)
        with self.assertRaises(StatsError):
            ctl.d3(26)                      # 极差图仍只到 25
        self.assertGreater(sig.d3(40), 0.6)
        with self.assertRaises(StatsError):
            sig.d3(101)
        self.assertEqual(cx.d3(5), K.d3_exact(5))


class SpecialFunctionTests(unittest.TestCase):
    def test_normal(self):
        self.assertAlmostEqual(S.norm_cdf(1.959963984540054), 0.975, places=15)
        self.assertAlmostEqual(S.norm_sf(8.0), 6.22096057427178e-16, delta=1e-28)
        x = np.linspace(-5, 5, 101)
        self.assertTrue(np.allclose(S.norm_cdf(x) + S.norm_sf(x), 1.0, atol=1e-15))
        self.assertTrue(np.allclose(S.norm_cdf_erf(x), S.norm_cdf(x), atol=1e-15))
        self.assertLess(float(np.max(np.abs(S.norm_cdf_nr(x) - S.norm_cdf(x)))), 2e-7)
        self.assertLess(float(np.max(np.abs(S.norm_sf_nr(x) / S.norm_sf(x) - 1))), 1.2e-7)
        self.assertIsInstance(S.norm_cdf(0.3), float)
        self.assertAlmostEqual(S.norm_pdf(0.0), 1 / math.sqrt(2 * math.pi), places=15)
        self.assertAlmostEqual(float(S.erf(np.array([0.5]))[0]), 0.5204998778130465, places=15)

    def test_gamma(self):
        # P(1, x) = 1 − e^{−x}；P(0.5, x) = erf(√x)
        for x in (0.1, 1.0, 5.0, 30.0):
            self.assertAlmostEqual(S.gammp(1.0, x), -math.expm1(-x), places=13)
            self.assertAlmostEqual(S.gammp(0.5, x), math.erf(math.sqrt(x)), places=13)
        self.assertEqual(S.gammp(2.0, 0.0), 0.0)
        q = np.exp(S.log_gammaincc(1.0, np.array([0.5, 3.0, 50.0])))
        self.assertTrue(np.allclose(q, np.exp(-np.array([0.5, 3.0, 50.0])), rtol=1e-13))
        # 卡方 3 自由度在 7.814727903 处的上尾 0.05
        self.assertAlmostEqual(float(np.exp(S.chi2_logsf(np.array([7.814727903251178]), 3))[0]), 0.05, places=12)

    def test_beta_and_t(self):
        # I_x(1, b) = 1 − (1 − x)^b；I_x(a, 1) = x^a
        for x in (0.05, 0.3, 0.7, 0.99):
            self.assertAlmostEqual(S.betainc(1.0, 3.5, x), 1 - (1 - x) ** 3.5, places=13)
            self.assertAlmostEqual(S.betainc(2.5, 1.0, x), x ** 2.5, places=13)
            self.assertAlmostEqual(S.betaincc(2.0, 3.0, x), 1 - S.betainc(2.0, 3.0, x), places=13)
        # t 分布：t₀.₉₇₅(10) = 2.228138851986，Cauchy（ν = 1）的分布函数是 1/2 + atan(t)/π
        self.assertAlmostEqual(S.t_cdf_scalar(2.228138851986, 10), 0.975, places=11)
        for t in (-3.0, -0.4, 0.0, 1.7):
            self.assertAlmostEqual(S.t_cdf_scalar(t, 1.0), 0.5 + math.atan(t) / math.pi, places=13)
            self.assertAlmostEqual(S.t_sf_scalar(t, 1.0) + S.t_cdf_scalar(t, 1.0), 1.0, places=14)
        self.assertAlmostEqual(S.t_sf_scalar(1.0, math.inf), 0.15865525393145707, places=15)

    def test_old_import_paths(self):
        dist = importlib.import_module("spc_lab.stats.dist")
        cal = importlib.import_module("spc_lab.engine.calibrate")
        est = importlib.import_module("spc_lab.engine.estimated")
        opt = importlib.import_module("spc_lab.stats.optimize")
        cs = importlib.import_module("spc_lab.charts.special")
        self.assertIs(dist.norm_cdf, S.norm_cdf)
        self.assertIs(dist.betainc, S.betainc)
        self.assertIs(cal._gammp, S.gammp)
        self.assertIs(cal._t_cdf, S.t_cdf_scalar)
        self.assertIs(est.norm_cdf, S.norm_cdf_nr)
        self.assertIs(opt.phi, S.norm_cdf_nr)
        self.assertIs(cs.log_gammaincc, S.log_gammaincc)
        self.assertAlmostEqual(float(dist.t_cdf(2.228138851986, 10)), 0.975, places=11)


if __name__ == "__main__":
    unittest.main()
