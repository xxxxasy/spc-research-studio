"""12-24 准确性修正：估计参数的 AARL₀ 用足够多的样本并写明误差；第一阶段不能填满全部数据；复现方案表写中文故障名。"""
import unittest

import numpy as np

from spc_lab.engine import estimated
from spc_lab.studio import phase1_api, repro
from spc_lab.studio.api import InputError


def est(seed, chart, lim, prec="fast", m=50, deltas=(1.0,)):
    return phase1_api.arl_estimated({"process": {"model": "iid"}, "charts": [chart], "fault": {"type": "mean_shift", "deltas": list(deltas)},
                                     "target_arl0": 370, "seed": seed, "precision": prec,
                                     "phase1": {"m": m, "n": 1, "sigma_est": "sd", "limits": lim}})["results"][0]


class EstimatedTable(unittest.TestCase):
    def test_shewhart_adjusted_seed_that_showed_302(self):
        """种子 20261212 以前表里是 302.6 ± 22.3（只用 200 份样本）；真值用二维数值积分核对。"""
        r = est(20261212, {"type": "shewhart"}, "aarl")
        true = estimated.aarl_shewhart_integral(50, r["h"])          # 不靠模拟
        self.assertAlmostEqual(true, 370.0, delta=0.04 * 370)
        self.assertEqual(r["ic"]["n_reps"], 20000)
        self.assertLess(abs(r["ic"]["aarl"] - true), 3.5 * r["ic"]["aarl_se"])
        self.assertLess(r["ic"]["aarl_se"] / r["ic"]["aarl"], 0.03)
        self.assertNotIn("unstable", r["ic"])

    def test_plug_in_table_matches_integral(self):
        r = est(7, {"type": "shewhart"}, "known")
        true = estimated.aarl_shewhart_integral(50, r["h"])
        self.assertEqual(r["ic"]["n_reps"], 20000)
        self.assertLess(abs(r["ic"]["aarl"] - true), 4 * r["ic"]["aarl_se"])

    def test_no_systematic_bias_over_seeds(self):
        vals = [est(s, {"type": "shewhart"}, "aarl")["ic"]["aarl"] for s in range(1, 13)]
        self.assertLess(abs(np.mean(vals) - 370), 8)

    def test_unstable_value_says_so(self):
        r = est(20261212, {"type": "ewma", "lam": 0.1}, "gicp")
        self.assertTrue(r["ic"]["unstable"])
        txt = " ".join(r["notes"])
        self.assertIn("这个数还不稳", txt)
        self.assertIn("2,000 份第一阶段样本", txt)
        self.assertIn("控制限只用 200 份第一阶段样本求出", txt)

    def test_sample_size_search_unchanged(self):
        """样本量建议一次要评价十几个 m：仍用原来的份数，不变慢、结果不变。"""
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        st = estimated.parse_settings({"m": 50, "n": 1, "sigma_est": "sd", "limits": "known"}, 1)
        r = estimated.evaluate(ProcessSpec(), [ChartSpec(type="shewhart")], [0.0], 370.0, st, 3, "fast")["results"][0]
        self.assertEqual(r["ic"]["n_reps"], 200)

    def test_large_phase1_limits_memory(self):
        self.assertEqual(estimated._closed_form_reps(50, 1, 200), 20000)
        self.assertEqual(estimated._closed_form_reps(5000, 5, 200), 2000)


class PhaseOneLeavesRows(unittest.TestCase):
    def setUp(self):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(1)
        x = rng.standard_normal((400, 2))
        self.ds = STORE.add("nn400", {"a": x[:, 0], "b": x[:, 1]}, "imported").id

    def go(self, phase1, **k):
        from spc_lab.studio import nnarch, nnarch_api
        return nnarch_api.train_api({"source": "dataset", "dataset": self.ds, "columns": ["a", "b"], "arch": nnarch.template_arch("lstm_pred"),
                                     "phase1": phase1, "epochs": 2, "budget": "fast", **k})

    def test_all_rows_as_phase1_is_refused_with_range(self):
        with self.assertRaises(InputError) as cm:
            self.go(400)
        msg = str(cm.exception)
        self.assertEqual(cm.exception.field, "phase1")
        self.assertRegex(msg, r"第一阶段行数须在 \d+–\d+ 之间：数据共 400 行，至少要留 \d+ 行给第二阶段监控")
        import re
        lo, hi = map(int, re.search(r"须在 (\d+)–(\d+) 之间", msg).groups())
        with self.assertRaises(InputError):
            self.go(lo - 1)
        for ok in (lo, hi):                      # 报错里写的两头都真的能算
            self.assertIsNotNone(self.go(ok)["path"]["phase2_alarm_rate"])


class ReproPlanWords(unittest.TestCase):
    def test_fault_name_is_chinese(self):
        for k in repro.SHIFT_TYPES:
            self.assertRegex(repro._FAULT_ZH[k], r"[\u4e00-\u9fff]")
        plan = {"process": {"model": "iid", "noise": "normal", "dim": 1}, "fault": {"type": "mean_shift", "tau": 1}, "deltas": [0, 1],
                "shift_scale": 1, "target_arl0": 370, "precision": "fast", "n_oc": 500, "seed": 1, "charts": [],
                "estimate": {"seconds": 1, "cells": 2, "too_big": False}}
        rows = dict((a, b) for a, b in repro.plan_table(plan))
        self.assertEqual(rows["故障"], "均值阶跃偏移，零态（从第 1 点开始）")


if __name__ == "__main__":
    unittest.main()
