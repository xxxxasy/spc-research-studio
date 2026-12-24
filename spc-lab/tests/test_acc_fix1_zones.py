"""验收修复 2：1σ、2σ 参考线与区域判异（规则 5–8）要按该图统计量的 σ，不能按 (UCL − CL)/3 反推。

规则 1 改成 kσ（例如 k = 2.8）或上限被截断（P 图截在 1）时 UCL − CL ≠ 3σ。以前界面按 (UCL − CL)/3 画区，
k = 2.8 时 2σ 线画在 1.87σ。后端判异一直按 σ 分区（这里独立核对）；现在每个面板另给 zone_sigma 供画图用。
"""
import unittest

import numpy as np

from spc_lab.stats import control
from spc_lab.stats import runrules as RR


def _m_of_k(flag, m, n):
    """独立实现：最近 n 点里至少 m 点为真，且当前点为真时报警（Nelson 规则 5、6 的写法）。"""
    out = np.zeros(len(flag), bool)
    for i in range(len(flag)):
        w = flag[max(0, i - n + 1):i + 1]
        out[i] = len(w) == n and flag[i] and w.sum() >= m
    return out


class ZoneSigmaTests(unittest.TestCase):
    def test_individuals_rule1_at_2_8_sigma(self):
        rng = np.random.default_rng(11)
        x = rng.standard_normal(200) * 2.0 + 10.0
        x[120:126] += 4.4          # 约 2.2σ：落在 2σ 和 2.8σ 之间，规则 5 应报警
        params = RR.normalize_params({1: {"k": 2.8}})
        rules = {"tests": [1, 2, 5, 6], "params": params}
        out = control.individuals(x, rules=rules)
        p = out["panels"][0]
        # 独立算 σ = MR̄ / d₂(2)，d₂(2) = 2/√π = 1.1284
        mr = np.abs(np.diff(x))
        sig = mr.mean() / (2 / np.sqrt(np.pi))
        cl = x.mean()
        self.assertAlmostEqual(p["zone_sigma"], sig, places=9)
        self.assertAlmostEqual(p["ucl"][0] - p["cl"][0], 2.8 * sig, places=9)
        # 旧画法 (UCL − CL)/3 会把 σ 当成 0.933σ
        self.assertGreater(abs((p["ucl"][0] - p["cl"][0]) / 3 - sig), 0.05 * sig)
        z = (x - cl) / sig
        want5 = _m_of_k(z > 2, 2, 3) | _m_of_k(z < -2, 2, 3)
        want6 = _m_of_k(z > 1, 4, 5) | _m_of_k(z < -1, 4, 5)
        self.assertEqual(p["violations"].get("5", []), [int(i) for i in np.flatnonzero(want5)])
        self.assertEqual(p["violations"].get("6", []), [int(i) for i in np.flatnonzero(want6)])
        self.assertTrue(want5.any())

    def test_p_chart_capped_upper_limit(self):
        # p̄ 大、n 小：UCL = p̄ + 3σ 超过 1，被截在 1；zone_sigma 仍是 √(p̄(1−p̄)/n)
        rng = np.random.default_rng(3)
        n = 10
        c = rng.binomial(n, 0.85, 60)
        out = control.attribute("p", c, sizes=n, rules="nelson")
        p = out["panels"][0]
        pbar = c.sum() / (n * len(c))
        sd = np.sqrt(pbar * (1 - pbar) / n)
        self.assertEqual(p["ucl"][0], 1.0)
        self.assertAlmostEqual(p["zone_sigma"], sd, places=9)
        self.assertGreater(abs((p["ucl"][0] - p["cl"][0]) / 3 - sd), 0.05 * sd)

    def test_varying_sigma_gives_none(self):
        c = [3, 4, 2, 5, 3, 4, 6, 2, 3, 4]
        out = control.attribute("p", c, sizes=[20, 25, 30, 20, 25, 30, 20, 25, 30, 20], rules="nelson")
        self.assertIsNone(out["panels"][0]["zone_sigma"])

    def test_standard_three_sigma_unchanged(self):
        rng = np.random.default_rng(2)
        x = rng.standard_normal(100)
        p = control.individuals(x, rules="nelson")["panels"][0]
        self.assertAlmostEqual(p["zone_sigma"], (p["ucl"][0] - p["cl"][0]) / 3, places=9)


if __name__ == "__main__":
    unittest.main()
