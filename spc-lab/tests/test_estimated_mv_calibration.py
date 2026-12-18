"""回归测试：估计参数模式下，多元图"参数已知"控制限要按真实协方差白化后校准。
以前用单位矩阵，ρ = 0.5、p = 4 的 T² 限被校准成 21.4（应约 14.86 = χ²₄ 的 1 − 1/200 分位数），
在控 ARL 变成两千多，小偏移下的 ARL 也比 200 大。"""
import unittest

from spc_lab.engine import estimated
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec


def _run(charts, m=500, reps=60, inner=40, seed=5):
    proc = ProcessSpec(dim=4, corr=0.5)
    st = estimated.parse_settings({"m": m, "n": 1, "sigma_est": "mr", "limits": "known"}, 4)
    st.update(reps=reps, inner=inner)
    return estimated.evaluate(proc, charts, [0.5], 200.0, st, seed, "fast", fault_extra={"vars": (0,)})


class EstimatedMultivariateCalibration(unittest.TestCase):
    def test_known_limits_match_chi2_and_lowry(self):
        out = _run([ChartSpec(type="library", method="hotelling_t2", params={}),
                    ChartSpec(type="library", method="mewma", params={"lam": 0.1})])
        t2, mewma = out["results"]
        self.assertAlmostEqual(t2["h_known"], 14.86, delta=0.6)       # χ²₄ 的 0.995 分位数
        self.assertAlmostEqual(mewma["h_known"], 12.73, delta=0.6)    # Lowry 等（1992）p = 4、λ = 0.1、ARL₀ = 200
        for r in out["results"]:
            self.assertLess(r["ic"]["aarl"], 260, r["name"])
            self.assertGreater(r["ic"]["aarl"], 130, r["name"])
            self.assertLess(r["oc"][0]["aarl"], r["ic"]["aarl"], r["name"])   # 偏移后 ARL 必须变小

    def test_large_phase1_recovers_target(self):
        out = _run([ChartSpec(type="library", method="hotelling_t2", params={})], m=5000, reps=40, inner=60, seed=7)
        self.assertAlmostEqual(out["results"][0]["ic"]["aarl"], 200, delta=30)


if __name__ == "__main__":
    unittest.main()


class EstimatedCED(unittest.TestCase):
    def test_tau_gives_ced(self):
        proc = ProcessSpec(dim=4)
        st = estimated.parse_settings({"m": 300, "n": 1, "sigma_est": "mr", "limits": "known"}, 4)
        st.update(reps=30, inner=40)
        ch = [ChartSpec(type="library", method="mewma", params={"lam": 0.1})]
        a = estimated.evaluate(proc, ch, [1.0], 200.0, st, 5, "fast", fault_extra={"vars": (0,)})
        c = estimated.evaluate(proc, ch, [1.0], 200.0, st, 5, "fast", fault_extra={"vars": (0,)}, tau=20)
        self.assertEqual((a["oc_kind"], c["oc_kind"]), ("ARL1", "CED"))
        self.assertAlmostEqual(a["results"][0]["ic"]["aarl"], c["results"][0]["ic"]["aarl"])   # 在控部分不变
        self.assertGreater(c["results"][0]["oc"][0]["aarl"], 3)
        self.assertLess(c["results"][0]["oc"][0]["aarl"], a["results"][0]["oc"][0]["aarl"] * 1.5)
