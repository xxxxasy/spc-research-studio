"""第 4 批（用户手工测试 12 月 21 日）统计与解读修正 S1–S15 的回归测试。"""
import os
import unittest

import numpy as np

from spc_lab import stats
from spc_lab.stats import hypothesis as H
from spc_lab.stats.dist import binom_pmf
from spc_lab.studio import interpret

STATIC = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")


def _text(t, lang="zh"):
    d = t[lang]
    out = [d["headline"]]
    for k in ("findings", "cautions", "next"):
        out += d[k]
    out += [c[1] for c in d.get("checks", [])]
    return "\n".join(out)


def _hyp(res, tid):
    res = dict(res)
    res["input"] = {"test": tid}
    return interpret.hypothesis(res)


class S1Proportions(unittest.TestCase):
    def test_zero_events_interval_not_collapsed(self):
        r = stats.prop_two(0, 10, 0, 20)
        lo, hi = r["ci"]
        # Newcombe 方法 10：Wilson(0/10) 上限 0.2775，Wilson(0/20) 上限 0.1611
        self.assertAlmostEqual(lo, -0.161125, delta=1e-5)
        self.assertAlmostEqual(hi, 0.277533, delta=1e-5)
        self.assertEqual(r["ci_method"], "Newcombe 混合得分区间")
        self.assertEqual(r["primary"], "fisher")
        self.assertEqual(r["p"], r["fisher_p"])
        txt = _text(_hyp(r, "prop_two"))
        self.assertIn("Fisher", txt)
        self.assertIn("Newcombe", txt)

    def test_newcombe_reference_values(self):
        # Newcombe (1998) 表 II 例 (a)：56/70 − 48/80，95% 区间 0.0524 到 0.3339
        lo, hi = H.newcombe_ci(56, 70, 48, 80)
        self.assertAlmostEqual(lo, 0.0524, delta=5e-4)
        self.assertAlmostEqual(hi, 0.3339, delta=5e-4)
        # 例 (h)：10/10 − 0/10 → 0.6075 到 1
        lo, hi = H.newcombe_ci(10, 10, 0, 10)
        self.assertAlmostEqual(lo, 0.6075, delta=5e-4)
        self.assertAlmostEqual(hi, 1.0, delta=1e-9)

    def test_boundaries_and_one_sided(self):
        for k1, n1, k2, n2 in ((0, 10, 0, 20), (10, 10, 20, 20), (0, 5, 5, 5), (5, 5, 0, 5), (1, 3, 2, 4)):
            for alt in ("two-sided", "greater", "less"):
                ci = H.newcombe_ci(k1, n1, k2, n2, 0.95, alt)
                vals = [v for v in ci if v is not None]
                self.assertTrue(all(-1 <= v <= 1 for v in vals))
                if alt == "two-sided":
                    self.assertLess(ci[0], ci[1])
                elif alt == "greater":
                    self.assertIsNone(ci[1])
                else:
                    self.assertIsNone(ci[0])
        r = stats.prop_two(0, 10, 0, 20, "less")
        self.assertEqual(r["param_range"], [-1, 1])
        txt = _text(_hyp(r, "prop_two"))
        self.assertIn("下限为 -1", txt)
        self.assertNotIn("负无穷", txt)

    def test_large_counts_keep_z_primary(self):
        r = stats.prop_two(40, 100, 25, 100)
        self.assertEqual(r["primary"], "z")
        self.assertEqual(r["p"], r["z_p"])

    def test_one_proportion_one_sided_display(self):
        r = stats.prop_one(0, 125, 0.1, "less")
        self.assertIsNone(r["ci"][0])
        self.assertAlmostEqual(r["ci"][1], 0.0237, delta=1e-4)
        self.assertEqual(r["param_range"], [0, 1])
        txt = _text(_hyp(r, "prop_one"))
        self.assertIn("下限为 0", txt)
        self.assertNotIn("负无穷", txt)
        # 正态近似法在 0 事件时也不塌缩（Wilson）
        ci = stats.prop_one(0, 10, 0.5, method="normal")["ci"]
        self.assertEqual(ci[0], 0.0)
        self.assertGreater(ci[1], 0.25)
        js = open(os.path.join(STATIC, "analysis.js"), encoding="utf-8").read()
        self.assertIn("param_range", js)
        self.assertIn("单侧上限", js)

    def test_newcombe_exact_coverage_small_samples(self):
        """穷举二项分布算出的真实覆盖率（不是模拟），小样本也接近名义 95%。"""
        for n1, n2, p1, p2 in ((10, 20, .1, .1), (10, 10, .3, .1), (15, 25, .5, .4), (20, 20, .05, .2), (8, 12, .2, .5)):
            cov = 0.0
            for k1 in range(n1 + 1):
                for k2 in range(n2 + 1):
                    lo, hi = H.newcombe_ci(k1, n1, k2, n2)
                    if lo <= p1 - p2 <= hi:
                        cov += binom_pmf(k1, n1, p1) * binom_pmf(k2, n2, p2)
            self.assertGreaterEqual(cov, 0.93, (n1, n2, p1, p2))

    def test_newcombe_one_sided_coverage_simulation(self):
        rng = np.random.default_rng(20261221)
        for n1, n2, p1, p2 in ((12, 18, .15, .1), (25, 15, .4, .3)):
            k1s, k2s = rng.binomial(n1, p1, 2000), rng.binomial(n2, p2, 2000)
            hit_up = np.mean([H.newcombe_ci(a, n1, b, n2, 0.95, "less")[1] >= p1 - p2 for a, b in zip(k1s, k2s)])
            hit_lo = np.mean([H.newcombe_ci(a, n1, b, n2, 0.95, "greater")[0] <= p1 - p2 for a, b in zip(k1s, k2s)])
            self.assertGreaterEqual(hit_up, 0.93)
            self.assertGreaterEqual(hit_lo, 0.93)


if __name__ == "__main__":
    unittest.main()
