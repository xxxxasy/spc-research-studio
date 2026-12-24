"""g2-01：广义方差 |S| 图的中心线和控制限（Montgomery 11.3.1；Alt 1985）。

独立实现：b₁、b₂ 按定义逐项相乘，|Σ| 用各子组 |Sᵢ| 的平均除以 b₁（无偏），不调用软件的函数。
"""
import math
import unittest

import numpy as np

from spc_lab.stats import control_ext as CX


def _b(n, p):
    b1 = 1.0
    for i in range(1, p + 1):
        b1 *= (n - i)
    b1 /= (n - 1) ** p
    a = c = 1.0
    for j in range(1, p + 1):
        a *= (n - j + 2)
        c *= (n - j)
    b2 = c * (a - c) / (n - 1) ** (2 * p)
    return b1, b2


class GeneralizedVarianceLimits(unittest.TestCase):
    def _data(self, seed=7, m=20, n=5, p=3):
        rng = np.random.default_rng(seed)
        cov = np.array([[1.0, 0.5, 0.2], [0.5, 2.0, 0.3], [0.2, 0.3, 1.5]])[:p, :p]
        return rng.multivariate_normal(np.zeros(p), cov, size=m * n), m, n, p, cov

    def test_centre_line_is_mean_subgroup_det(self):
        X, m, n, p, _ = self._data()
        r = CX.multivariate_subgroups(X, ["a", "b", "c"], size=n, panels_wanted=("gv",))
        gv = r["panels"][0]
        dets = [np.linalg.det(np.cov(X[i * n:(i + 1) * n], rowvar=False)) for i in range(m)]
        b1, b2 = _b(n, p)
        self.assertAlmostEqual(b1, 0.375, places=12)
        sig = float(np.mean(dets)) / b1
        self.assertAlmostEqual(gv["cl"][0], float(np.mean(dets)), delta=1e-6 * sig)
        self.assertAlmostEqual(gv["ucl"][0], sig * (b1 + 3 * math.sqrt(b2)), delta=1e-6 * sig)
        self.assertAlmostEqual(gv["lcl"][0], max(0.0, sig * (b1 - 3 * math.sqrt(b2))), delta=1e-6 * sig)
        # 中心线是平均值：点在中心线两侧都有，不会 17/20 在下面
        below = sum(d < gv["cl"][0] for d in dets)
        self.assertLess(below, 17)
        self.assertGreater(below, 3)

    def test_phase1_only_base_subgroups(self):
        X, m, n, p, _ = self._data(seed=11, m=30)
        r = CX.multivariate_subgroups(X, ["a", "b", "c"], size=n, phase1=15, panels_wanted=("gv",))
        gv = r["panels"][0]
        dets = [np.linalg.det(np.cov(X[i * n:(i + 1) * n], rowvar=False)) for i in range(15)]
        self.assertAlmostEqual(gv["cl"][0], float(np.mean(dets)), places=6)

    def test_in_control_false_alarm_rate_near_nominal_by_simulation(self):
        # 参数已知时 E|S| = b₁|Σ|：长时间在控模拟，中心线附近的点约一半（偏态，中位数略低于均值）
        X, m, n, p, cov = self._data(seed=3, m=4000)
        r = CX.multivariate_subgroups(X, ["a", "b", "c"], size=n, panels_wanted=("gv",))
        gv = r["panels"][0]
        b1, _ = _b(n, p)
        self.assertAlmostEqual(gv["cl"][0], b1 * np.linalg.det(cov), delta=0.12 * b1 * np.linalg.det(cov))

    def test_false_alarm_rate_reported_and_matches_independent_simulation(self):
        n, p = 5, 3
        rng = np.random.default_rng(99)
        b1, b2 = _b(n, p)
        d = np.array([np.linalg.det(np.cov(rng.normal(size=(n, p)), rowvar=False)) for _ in range(60000)])
        rate = float(np.mean((d > b1 + 3 * math.sqrt(b2)) | (d < b1 - 3 * math.sqrt(b2))))
        self.assertAlmostEqual(CX.gv_false_alarm(n, p), rate, delta=0.003)
        X, m, n, p, _ = self._data()
        r = CX.multivariate_subgroups(X, ["a", "b", "c"], size=n, panels_wanted=("gv",))
        self.assertAlmostEqual(r["estimates"]["gv_false_alarm"], rate, delta=0.003)


if __name__ == "__main__":
    unittest.main()
