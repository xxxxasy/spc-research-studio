"""验收修复 3：同一 ARL₀ = 200 时两页的 T² 控制限不同（21.955 对 22.866）。

查明是口径不同，不是错误：
- 模拟页（ARL 实验、多图对比、偏移扫描）：参数已知，h = χ²_p(1 − 1/ARL₀)；p = 8 时 21.955（χ² 表值 21.955）。
- “报警解释”页：用前 m 行参考数据估计均值和协方差，第二阶段 F 分布限
  p(m+1)(m−1)/(m(m−p))·F(1 − α; p, m−p)；p = 8、m = 400 时 22.863（m → ∞ 时趋于 21.955）。
两页现在都写明各用哪种、另一页为什么不同。
"""
import unittest

import numpy as np

from spc_lab.engine.calibrate import exact_known_h
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec
from spc_lab.stats import alarm

try:
    from scipy import stats as sps
except ImportError:      # 没有 scipy 时用表值
    sps = None

CHI2_8_995 = 21.955      # χ² 分布表：自由度 8、上 0.005 分位数（Pearson & Hartley 表 8）


def _f_limit(m, p, a):
    q = sps.f.ppf(1 - a, p, m - p)
    return p * (m + 1) * (m - 1) / (m * (m - p)) * q


class T2LimitBasisTests(unittest.TestCase):
    def test_simulation_pages_use_known_parameter_chi2(self):
        h = exact_known_h(ProcessSpec(dim=8), ChartSpec(type="library", method="hotelling_t2"), 200)
        self.assertAlmostEqual(h, CHI2_8_995, places=3)

    def test_alarm_page_uses_f_limit_and_says_so(self):
        rng = np.random.default_rng(7)
        X = rng.standard_normal((600, 8))
        X[500:, 0] += 3.0
        out = alarm.explain(X, [f"x{i}" for i in range(1, 9)], ref_rows=400, method="t2", arl0=200)
        if sps is not None:
            self.assertAlmostEqual(out["limit"], _f_limit(400, 8, 1 / 200), delta=6e-4)   # 结果里的控制限保留 3 位小数
        self.assertAlmostEqual(out["limit"], 22.863, places=2)
        self.assertGreater(out["limit"], CHI2_8_995)
        row = next(x for x in out["calibration"]["rows"] if x["method"] == "t2")
        self.assertIn("UCL = 22.86", row["params"])
        self.assertIn("χ²_8(1−α) = 21.955", row["how"])
        self.assertIn("参数已知口径", row["how"])
        self.assertIn("21.955", row["how_en"])
        # 说明不再笼统地写“各方法都按参数已知校准”
        self.assertIn("T² 用第二阶段 F 分布限", out["calibration"]["note"]["zh"])

    def test_arl_experiment_and_compare_explain_basis(self):
        from spc_lab.studio import api, compare
        req = {"process": {"dim": 8}, "charts": [{"type": "library", "method": "hotelling_t2"}],
               "fault": {"type": "mean_shift", "deltas": [1.0]}, "target_arl0": 200, "seed": 1,
               "n_cal": 300, "n_val": 300, "n_oc": 200}
        r = compare.compare_api(dict(req, mode="simulation"))
        x = r["results"][0]
        self.assertAlmostEqual(x["h"], CHI2_8_995, places=3)
        self.assertIn("报警解释", x["limit_basis"]["zh"])
        checks = [t for _, t in r["interpretation"]["zh"]["checks"]]
        self.assertTrue(any("参数已知口径" in t and "F 分布限" in t for t in checks), checks)
        a = api.arl_study(dict(req, n_cal=500, n_val=500))
        checks = [t for _, t in a["interpretation"]["zh"]["checks"]]
        self.assertTrue(any("参数已知口径" in t for t in checks), checks)
        en = [t for _, t in a["interpretation"]["en"]["checks"]]
        self.assertTrue(any("known parameters" in t for t in en), en)


if __name__ == "__main__":
    unittest.main()
