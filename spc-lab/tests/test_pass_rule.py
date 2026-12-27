"""统一的在控 ARL₀ 通过判据：|ARL₀̂ − 目标| ≤ max(5% × 目标, 3·SE)，“单条路径与 ARL”页和偏移扫描共用（检查报告第 17 条）。"""
import math
import unittest
from pathlib import Path

from spc_lab.engine import calibrate as cal_mod
from spc_lab.engine.simulate import PASS_K_SE, PASS_REL_TOL, judge_ic, pass_band
from spc_lab.studio import api
from spc_lab.studio.sweep import _judge, sweep_api

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
REQ = {"process": {}, "charts": [{"type": "shewhart"}], "fault": {"type": "mean_shift"}, "deltas": [1.0],
       "precision": "fast", "seed": 3}


class PassRuleTests(unittest.TestCase):
    def test_constants_and_band(self):
        self.assertEqual((PASS_REL_TOL, PASS_K_SE), (0.05, 3.0))
        self.assertAlmostEqual(pass_band(370, 2.0), 18.5)          # 精度高：5% 起作用
        self.assertAlmostEqual(pass_band(370, 10.0), 30.0)         # SE 大：放宽到 3·SE
        self.assertAlmostEqual(cal_mod.pass_band(370, 18.5, 10.0), 30.0)

    def test_judge_ic_uses_the_band(self):
        self.assertEqual(judge_ic(370 + 29, 10.0, 370, 0.05, 0.5), "ok")
        self.assertEqual(judge_ic(370 + 31, 10.0, 370, 0.05, 0.5), "off_target")
        self.assertEqual(judge_ic(370 + 18, 1.0, 370, 0.05, 0.5), "ok")
        self.assertEqual(judge_ic(370 + 19, 1.0, 370, 0.05, 0.5), "off_target")

    def test_sweep_reports_relative_tolerance_and_band(self):
        r = sweep_api(dict(REQ))
        self.assertEqual(r["rel_tol"], 0.05)
        self.assertAlmostEqual(r["tolerance"], 18.5)
        c = r["charts"][0]["calibration"]
        se = c["arl0_se_combined"]
        self.assertAlmostEqual(c["pass_band"], max(18.5, 3 * se), places=3)
        self.assertEqual(c["passed"], abs(c["arl0"] - 370) <= c["pass_band"])
        self.assertIn("max(5% × 目标, 3 × SE)", r["pass_rule"]["zh"])
        self.assertIn("统一判据", c["note"])
        self.assertNotIn("容差 ±1", c["note"])
        legacy = sweep_api(dict(REQ, tolerance=1))               # 旧请求（ARL 单位的绝对容差）仍可用
        self.assertAlmostEqual(legacy["rel_tol"] * 370, 1.0)
        # 判据只改通过与否，不改校准本身：两种请求的控制限一样
        self.assertEqual(legacy["charts"][0]["h"], r["charts"][0]["h"])

    def test_judge_helper(self):
        base = {"method": "mc_bisect", "arl0": 400.0, "arl0_se": 5.0, "arl0_se_combined": 6.0, "note": "x。独立验证 ARL₀ 与目标相差超过容差 ±1。"}
        j = _judge(base, 370, 0.05)
        self.assertAlmostEqual(j["pass_band"], 18.5)
        self.assertFalse(j["passed"])
        self.assertTrue(j["consistent"])                          # 30 ≤ 18.5 + 3·6
        self.assertNotIn("容差 ±1", j["note"])
        self.assertEqual(base["note"], "x。独立验证 ARL₀ 与目标相差超过容差 ±1。")   # 原字典不改

    def test_simulation_page_reports_band(self):
        r = api.arl_study({"process": {}, "charts": [{"type": "shewhart"}], "fault": {"type": "mean_shift", "deltas": [1.0]},
                           "n_cal": 500, "n_val": 500, "n_oc": 200, "seed": 2})
        row = r["results"][0]
        self.assertGreaterEqual(row["pass_band"], 18.5)
        self.assertIn("同一判据", r["pass_rule"]["zh"])
        self.assertEqual(row["status"] == "off_target", abs(row["arl0"] - 370) > row["pass_band"] + 1e-9)

    def test_sweep_page_defaults(self):
        js = (STATIC / "sweep.js").read_text(encoding="utf-8")
        self.assertIn('sel("swPrecision", SWEEP_PRECISION, "std")', js)
        self.assertIn('rel_tol: numReq("swTol") / 100', js)   # 空框不再当成 0（2026-12-22）
        self.assertIn('num("swTol", 5', js)
        self.assertIn("相对容差（% 目标）", js)
        self.assertNotIn("max(容差, 2·SE)", js)


if __name__ == "__main__":
    unittest.main()
