"""验收修复 1：没有校准到目标 ARL₀ 的图不能照常排名。

复现：带标签对比、按第一阶段数据重抽样校准、第一阶段 150 行、目标 ARL₀ 200。Shewhart 图的统计量只有 150 个取值，
ARL₀ 只能在 75、150 之后直接跳到“永不报警”，二分把 h 推到最大值之上，校准 ARL₀ 停在模拟上限 4000（= 20 × 目标）。
以前它照常参加排名，解读标题写“Shewhart 排在第一”——它的误报水平是目标的 1/20，和其他图根本不是同一 ARL₀。
"""
import unittest
from collections import OrderedDict
from unittest import mock

import numpy as np

from spc_lab.studio import compare, interpret, sweep
from spc_lab.studio.store import STORE


def _labeled_ds():
    rng = np.random.default_rng(1)
    x = rng.standard_normal(1000)
    x[150:] += 1.0
    lab = np.r_[np.zeros(150), np.ones(850)].astype(int)
    return STORE.add("重抽样校准排名", OrderedDict(x2=x, fault=lab), "simulated").id


class LabeledUncalibratedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = _labeled_ds()

    def run_cmp(self, charts):
        return compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x2"], "label": "fault",
                                    "calibration": "empirical", "charts": charts, "target_arl0": 200, "n_cal": 600})

    def test_capped_chart_flagged_and_not_ranked(self):
        r = self.run_cmp([{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}])
        shew, ewma, cus = r["results"]
        # 独立核对：150 个取值的重抽样，Shewhart 的 ARL₀ 只能取 150/k（k = 超出 h 的取值个数）或“永不报警”，
        # 200 落在 150 与“永不报警”之间，所以一定校准不到
        self.assertGreater(shew["calibration_arl0"], 0.9 * 4000)
        self.assertEqual(shew["calibration_status"], "capped")
        self.assertEqual(shew["calibration_horizon"], 4000)
        for x in (ewma, cus):
            self.assertEqual(x["calibration_status"], "ok")
            self.assertLess(abs(x["calibration_arl0"] - 200), 10)
        it = r["interpretation"]
        hz, he = it["zh"]["headline"], it["en"]["headline"]
        self.assertFalse(hz.startswith(shew["display"]), hz)
        self.assertNotIn(f"{shew['display']} 排在第一", hz)
        self.assertNotIn(f"{shew['display']} 综合最好", hz)
        self.assertIn("没有校准到目标 ARL₀，不参与排名", hz)
        self.assertIn("left out of the ranking", he)
        self.assertEqual(it["level"], "warn")
        self.assertTrue(any("不参与排名" in c and shew["display"] in c for c in it["zh"]["cautions"]))
        self.assertTrue(any(ok is False and shew["display"] in t for ok, t in it["zh"]["checks"]))
        self.assertIn("不参与排名", r["calibration_note"]["zh"])
        self.assertIn("模拟上限", r["calibration_note"]["zh"])
        # 判断依据里不再写已经不用的“1 − 1/ARL₀ 分位数”做法
        self.assertFalse(any("分位数" in t for _, t in it["zh"]["checks"]))

    def test_only_uncalibrated_chart_no_ranking_claim(self):
        r = self.run_cmp([{"type": "shewhart"}])
        hz = r["interpretation"]["zh"]["headline"]
        self.assertIn("没有校准到目标 ARL₀", hz)
        self.assertEqual(r["interpretation"]["level"], "warn")

    def test_simulated_calibration_unaffected(self):
        r = compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x2"], "label": "fault",
                                 "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}], "target_arl0": 200,
                                 "n_cal": 600})
        self.assertEqual([x["calibration_status"] for x in r["results"]], ["ok", "ok"])
        self.assertNotIn("不参与排名", r["interpretation"]["zh"]["headline"])

    def test_status_rule(self):
        st = compare.calibration_status
        self.assertEqual(st({"calibration_arl0": 205, "calibration_mcse": 4}, 200, 4000), "ok")
        self.assertEqual(st({"calibration_arl0": 260, "calibration_mcse": 4}, 200, 4000), "off_target")
        self.assertEqual(st({"calibration_arl0": 3990, "calibration_mcse": 0, "calibration_censored": 1.0}, 200, 4000), "capped")
        self.assertEqual(st({}, 200, 4000), "ok")


class SimulationOffTargetTests(unittest.TestCase):
    """模拟对比：验证 ARL₀ 偏离目标（off_target）的图不能当“最快”。"""

    def test_off_target_excluded_from_best(self):
        real = compare.judge_ic
        calls = []

        def fake(*a, **k):
            calls.append(1)
            return "off_target" if len(calls) == 1 else real(*a, **k)
        with mock.patch.object(compare, "judge_ic", fake):
            r = compare.compare_api({"mode": "simulation", "process": {}, "target_arl0": 200, "seed": 4,
                                     "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}],
                                     "fault": {"type": "mean_shift", "deltas": [0.5, 3.0]},
                                     "n_cal": 600, "n_val": 600, "n_oc": 300})
        shew, ewma = r["results"]
        self.assertEqual(shew["status"], "off_target")
        # 以前 δ = 3 时 Shewhart 是最快的；现在它不参加排名
        self.assertEqual([b["best"] for b in r["best"]], [ewma["name"], ewma["name"]])
        self.assertTrue(all(o.get("unranked") for o in shew["oc"]))
        self.assertTrue(all(o["vs_best"] is None for o in shew["oc"]))
        it = r["interpretation"]
        self.assertNotIn(shew["name"] + " 最快", it["zh"]["headline"])
        self.assertTrue(any("不参与“最快”的排名" in c for c in it["zh"]["cautions"]))

    def test_all_off_target_headline(self):
        res = [{"name": n, "status": "off_target", "arl0": 150, "arl0_mcse": 3, "arl0_ratio": 0.75,
                "oc": [{"delta": 1.0, "arl": 10.0}]} for n in ("A", "B")]
        it = interpret.compare({"mode": "simulation", "results": res, "target_arl0": 200, "window": 10,
                                "best": [{"delta": 1.0, "best": None, "ties": []}]})
        self.assertIn("不能排名", it["zh"]["headline"])
        self.assertIn("cannot be ranked", it["en"]["headline"])


class ArlStudyOffTargetTests(unittest.TestCase):
    """ARL 实验（模拟页）：偏离目标的图不进“最快”。"""

    def res(self, st_a, st_b):
        return {"target_arl0": 370, "tau": 1, "results": [
            {"name": "A", "status": st_a, "arl0": 300, "arl0_mcse": 5, "oc": [{"delta": 1.0, "arl": 5.0, "mcse": 0.1}]},
            {"name": "B", "status": st_b, "arl0": 370, "arl0_mcse": 5, "oc": [{"delta": 1.0, "arl": 9.0, "mcse": 0.1}]}]}

    def test_off_target_not_fastest(self):
        it = interpret.arl_study(self.res("off_target", "ok"))
        self.assertFalse(any("A 最快" in f for f in it["zh"]["findings"]), it["zh"]["findings"])
        self.assertTrue(any("B 最快" in f for f in it["zh"]["findings"]))
        self.assertNotIn("A 都最快", it["zh"]["headline"])
        self.assertTrue(any("不参与“最快”的排名" in c for c in it["zh"]["cautions"]))

    def test_all_off_target(self):
        it = interpret.arl_study(self.res("off_target", "off_target"))
        self.assertIn("不能排名", it["zh"]["headline"])
        self.assertEqual(it["level"], "warn")


class SweepOffTargetTests(unittest.TestCase):
    """偏移扫描：校准明显偏离目标（_cal_status 为 False）的图不进“最快”。"""

    def charts(self, passed_a):
        def ch(name, arl, passed):
            return {"name": name, "rows": [{"arl": 200.0}, {"arl": arl, "steady_ced": arl, "steady_ced_se": 0.1}],
                    "calibration": {"passed": passed, "consistent": passed}}
        return [ch("A", 4.0, passed_a), ch("B", 8.0, True)]

    def test_best_skips_failed_calibration(self):
        b = sweep._best(self.charts(False), [[None, None], [None, None]], [0.0, 1.0], "arl", 200)
        self.assertEqual(b[1]["best"], "B")
        self.assertEqual(b[1]["unranked"], ["A"])
        b2 = sweep._best(self.charts(True), [[None, None], [None, None]], [0.0, 1.0], "steady_ced", 200)
        self.assertEqual(b2[1]["best"], "A")
        self.assertEqual(b2[1]["unranked"], [])


if __name__ == "__main__":
    unittest.main()
