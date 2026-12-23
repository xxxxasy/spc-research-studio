"""论文证据（统计模块与 R 对照，2026-12-23）发现的问题的回归测试。参照值取自 R 4.3.3：
rstatix::games_howell_test、stats::qtukey 等（见 论文证据/算法核对/stats/）。"""
import math
import unittest

import numpy as np

# R datasets::InsectSprays
INSECT = {"A": [10, 7, 20, 14, 14, 12, 10, 23, 17, 20, 14, 13], "B": [11, 17, 21, 11, 16, 14, 17, 17, 19, 21, 7, 13],
          "C": [0, 1, 7, 2, 3, 1, 2, 1, 3, 0, 1, 4], "D": [3, 5, 12, 6, 4, 3, 5, 5, 5, 5, 2, 4],
          "E": [3, 5, 3, 5, 3, 6, 1, 1, 3, 2, 6, 4], "F": [11, 9, 15, 22, 15, 16, 13, 10, 26, 26, 24, 13]}


class GamesHowellCriticalValueTests(unittest.TestCase):
    """Games–Howell 区间的临界值：以前把 Welch 自由度取到 0.1（df ≥ 1000 时一律按 1e6）再算 q，
    区间端点与 R rstatix::games_howell_test 差到相对 2e-4（InsectSprays D − C 下限 −0.047573，R −0.047940）。"""

    def test_insectsprays_vs_rstatix(self):
        from spc_lab.stats import hypothesis as H
        gs = [np.array(v, float) for v in INSECT.values()]
        gh = {(q["a"], q["b"]): q for q in H.welch_anova(*gs, labels=list(INSECT))["games_howell"]}
        # R: games_howell_test(InsectSprays, count ~ spray)：estimate, conf.low, conf.high
        for (a, b), (lo, hi) in {("C", "D"): (-0.04794022217, 5.714606889), ("B", "E"): (-16.17495614, -7.491710529),
                                 ("D", "F"): (5.437299796, 18.0627002)}.items():
            self.assertAlmostEqual(gh[(a, b)]["lower"], lo, delta=1e-5)
            self.assertAlmostEqual(gh[(a, b)]["upper"], hi, delta=1e-5)

    def test_large_df_uses_actual_df(self):
        from spc_lab.stats import hypothesis as H
        from spc_lab.stats.glm import qtukey
        rng = np.random.default_rng(3)
        g = [rng.normal(0, 1, 1500), rng.normal(0.1, 2, 1500), rng.normal(0.2, 1.5, 1500)]
        for q in H.welch_anova(*g)["games_howell"]:
            df = q["df"]
            self.assertGreater(df, 1000)
            se = math.sqrt(2) * (q["upper"] - q["diff"]) / qtukey(0.95, 3, df)   # 由区间反推的 √2·se
            self.assertAlmostEqual(se, q["se"], delta=2e-5 * q["se"])


class StudentizedRangeLargeDfTests(unittest.TestCase):
    """glm.ptukey 对 s 的积分下限固定为 1e-8：df 大时 s 的密度集中在 1 附近（宽约 1/√(2df)），
    401 个网格点几乎都落在密度为 0 处。df ≈ 500–1e5 时 ptukey 绝对误差 1e-4 到 0.99，
    qtukey(0.95, 3, 2000) 算成 50（R 3.31697）。影响误差自由度大的 Tukey 比较（N 大于几百）和 Games–Howell。"""

    def test_vs_r(self):
        from spc_lab.stats.glm import ptukey, qtukey
        # R 4.3.3 stats::qtukey / ptukey
        for p, k, df, ref in [(0.95, 3, 1000, 3.31944489916), (0.95, 3, 2000, 3.31696748229), (0.95, 5, 500, 3.87177530585),
                              (0.99, 10, 5000, 5.16000091471)]:
            self.assertAlmostEqual(qtukey(p, k, df), ref, delta=2e-6)
        self.assertAlmostEqual(ptukey(3.3, 3, 2000), 0.948465860466, delta=1e-7)
        self.assertAlmostEqual(ptukey(4.0, 5, 10000), 0.962243254682, delta=1e-7)

    def test_tukey_hsd_large_n(self):
        from collections import OrderedDict
        from spc_lab.stats.glm import anova_glm
        rng = np.random.default_rng(8)
        y = np.concatenate([rng.normal(m, 1, 400) for m in (0, 0.1, 0.25)])
        g = ["a"] * 400 + ["b"] * 400 + ["c"] * 400
        t = anova_glm(y, OrderedDict([("g", g)]), interactions="none")["effects"][0]["tukey"]
        self.assertAlmostEqual(t["q_crit"], 3.3186291, delta=6e-5)       # R qtukey(0.95, 3, 1197) = 3.3186291（以前 2.9956）；q_crit 显示 5 位有效数字


class DistExtremeQuantileTests(unittest.TestCase):
    """dist.py 的两处极端尾部问题（与 R qf / qgamma 对照发现）。"""

    def test_f_cdf_huge_argument(self):
        from spc_lab.stats import dist as D
        # d1·f/(d1·f + d2) 舍入成 1 时 cdf 恒为 1，f_ppf(1 − 1e-9, 1, 1) 以前停在 2⁵³ ≈ 9.007e15（R qf：4.0528e17）
        self.assertLess(D.f_cdf(1e17, 1, 1), 1.0)
        self.assertAlmostEqual(D.f_sf(1e17, 1, 1) / 2.01316848417948e-09, 1.0, delta=1e-9)       # R pf(1e17, 1, 1, lower = FALSE)
        self.assertAlmostEqual((1 - D.f_cdf(1e17, 1, 1)) / 2.01316848417948e-09, 1.0, delta=1e-6)
        self.assertAlmostEqual(D.f_ppf(1 - 1e-9, 1, 1) / 4.05284757494e17, 1.0, delta=1e-6)

    def test_tiny_quantile_no_underflow(self):
        from spc_lab.stats import dist as D
        # 分位数 < 1e-154 时 √(lo·hi) 下溢为 0，二分来回跳：gamma_ppf(1e-12, 0.05, 2.5) 以前 1.87e-240（R qgamma 1.4612e-240）
        self.assertAlmostEqual(D.gamma_ppf(1e-12, 0.05, 2.5) / 1.46115801432e-240, 1.0, delta=1e-9)
        self.assertAlmostEqual(D.beta_ppf(1e-12, 0.05, 1.0) / 1e-240, 1.0, delta=1e-9)


if __name__ == "__main__":
    unittest.main()
