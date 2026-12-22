"""上线前数值核对（num 组）的回归测试：每条都先复现问题，再验证修正后的数值。
全部用固定种子的模拟数据或手算参照，不联网。"""
import math
import unittest

import numpy as np

from spc_lab.stats import alarm as A


class AlarmCalibrationTests(unittest.TestCase):
    """发现 2：变点是在窗口里挑出来的，只按 AIC 比会把在控数据也说成“有变化”。"""

    def _null_rate(self, p, m0, reps, seed):
        rng = np.random.default_rng(seed)
        new_bad = old_bad = 0
        for _ in range(reps):
            ref = rng.normal(size=(m0, p))
            S = np.atleast_2d(np.cov(ref, rowvar=False))
            W = rng.normal(size=(150, p)) - ref.mean(axis=0)
            f = A._fit_models(W, np.linalg.inv(S), m0)
            new_bad += f["models"][0]["model"] != "none"
            old_bad += min(f["models"], key=lambda m: m["aic"])["model"] != "none"   # 旧做法：只按 AIC
        return new_bad / reps, old_bad / reps

    def test_in_control_rarely_called_change(self):
        for p, m0 in ((1, 200), (3, 200), (2, 40)):
            new, old = self._null_rate(p, m0, 400, 11 + p)
            # 名义 5%；400 次的标准误约 1.1%
            self.assertLess(new, 0.085, (p, m0, new))
            self.assertGreater(new, 0.015, (p, m0, new))
            self.assertGreater(old, 0.5, (p, m0, old))       # 复现：旧做法一半以上判成有变化

    def test_vectorised_gains_match_loop(self):
        rng = np.random.default_rng(3)
        W = rng.normal(size=(40, 2))
        S = np.array([[1.0, 0.4], [0.4, 2.0]])
        Si = np.linalg.inv(S)
        pr = A._profiles(W, Si, 2)
        n, p = W.shape
        for idx, t in enumerate(range(0, n - 1)):
            seg = W[t:]
            m = seg.shape[0]
            d = seg.mean(axis=0)
            self.assertAlmostEqual(pr["gains"]["step"][idx], 0.5 * m * d @ Si @ d, places=9)
            u = np.arange(1, m + 1.0)
            sv = u @ seg
            self.assertAlmostEqual(pr["gains"]["drift"][idx], 0.5 * sv @ Si @ sv / (u @ u), places=9)

    def test_myt_false_flags_near_nominal(self):
        rng = np.random.default_rng(8)
        C = np.array([[1, 0.6], [0.6, 1.0]])
        L = np.linalg.cholesky(C)
        ref = rng.normal(size=(3000, 2)) @ L.T           # 参考数据很长：μ₀、Σ₀ 近似已知
        flags = naive = 0
        reps = 150
        for _ in range(reps):
            X = np.vstack([ref, rng.normal(size=(120, 2)) @ L.T])
            o = A.explain(X, ["a", "b"], ref_rows=3000, alarm=3100, window=100)
            flags += sum(m["uncond_sig"] or m["cond_sig"] for m in o["myt"])
            naive += sum(max(m["uncond"], m["cond"]) > o["myt_crit_naive"] for m in o["myt"])
        self.assertLess(flags / (2 * reps), 0.03)        # 名义每个变量 1%
        self.assertGreater(naive / (2 * reps), 0.05)     # 复现：χ²₁(0.99) 临界值下远超 1%
        self.assertGreater(o["myt_crit"], o["myt_crit_naive"])

    def test_real_step_still_found(self):
        rng = np.random.default_rng(21)
        found = 0
        for _ in range(30):
            X = rng.normal(size=(500, 1))
            X[300:, 0] += 1.5
            o = A.explain(X, ["x"], ref_rows=200, alarm=360, window=200)
            found += o["best"] in ("step", "step_variance")
            self.assertIn("p_any_change", o["selection"])
        self.assertGreaterEqual(found, 25)

    def test_few_after_flag_and_text(self):
        from spc_lab.studio import interpret
        rng = np.random.default_rng(2)
        X = rng.normal(size=(400, 1))
        X[396:, 0] += 4.0
        o = A.explain(X, ["x"], ref_rows=200, alarm=399, window=200)
        if o["best"] in ("step", "drift", "variance", "step_variance"):
            self.assertTrue(o["best_info"]["few_after"])
            txt = str(interpret.alarm(o))
            self.assertIn("类型待定", txt)


if __name__ == "__main__":
    unittest.main()
