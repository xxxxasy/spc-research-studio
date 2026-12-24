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


EWMA, CUSUM = {"type": "ewma", "lam": 0.1}, {"type": "cusum", "k": 0.5}


def brute_aarl(kind, h, m, N, seed, cap=60000):
    """完全另写的核对：每次抽一份第一阶段样本、估计 μ̂ 和 S/c4，再逐点模拟第二阶段直到报警（不用软件里的任何计算函数）。"""
    import math
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((N, m))
    c4 = math.sqrt(2 / (m - 1)) * math.exp(math.lgamma(m / 2) - math.lgamma((m - 1) / 2))
    mu, sd = x.mean(1), x.std(1, ddof=1) / c4
    z, u, d = np.zeros(N), np.zeros(N), np.zeros(N)
    rl, idx = np.full(N, float(cap)), np.arange(N)
    lim = h * math.sqrt(0.1 / 1.9)
    for t in range(1, cap + 1):
        y = (rng.standard_normal(idx.size) - mu) / sd
        if kind == "shewhart":
            hit = np.abs(y) > h
        elif kind == "ewma":
            z = 0.9 * z + 0.1 * y
            hit = np.abs(z) > lim
        else:
            u, d = np.maximum(0, u + y - 0.5), np.maximum(0, d - y - 0.5)
            hit = (u > h) | (d > h)
        if hit.any():
            rl[idx[hit]] = t
            k = ~hit
            idx, mu, sd, z, u, d = idx[k], mu[k], sd[k], z[k], u[k], d[k]
            if not idx.size:
                break
    return rl.mean(), rl.std(ddof=1) / math.sqrt(N)


class EstimatedTable(unittest.TestCase):
    def test_shewhart_adjusted_seed_that_showed_302(self):
        """种子 20261212 以前表里是 302.6 ± 22.3（只用 200 份样本）；真值用二维数值积分核对。"""
        r = est(20261212, {"type": "shewhart"}, "aarl")
        true = estimated.aarl_shewhart_integral(50, r["h"])          # 不靠模拟
        self.assertAlmostEqual(true, 370.0, delta=0.02 * 370)
        self.assertEqual(r["ic"]["n_reps"], 100000)
        self.assertLess(abs(r["ic"]["aarl"] - true), 3.5 * r["ic"]["aarl_se"])
        self.assertLess(r["ic"]["aarl_se"] / r["ic"]["aarl"], 0.01)
        self.assertNotIn("unstable", r["ic"])

    def test_ewma_cusum_limits_reach_target(self):
        """以前只用 200 份样本求控制限：目标 370，独立核对 EWMA 409、CUSUM 426。现在两批独立样本都应在 370 的 2.5% 以内。"""
        for ch in (EWMA, CUSUM):
            r = est(20261212, ch, "aarl", deltas=(0.0, 1.0))
            self.assertTrue(r["ic_independent"])
            self.assertEqual((r["fit_reps"], r["ic"]["n_reps"]), (100000, 100000))
            self.assertAlmostEqual(r["ic"]["aarl"], 370.0, delta=0.025 * 370)
            self.assertLess(r["ic"]["aarl_se"], 0.01 * 370)
            self.assertFalse(r["rough"])
            m, se = brute_aarl(ch["type"], r["h"], 50, 6000, 99)
            self.assertLess(abs(m - r["ic"]["aarl"]), 4 * se, ch)

    def test_gicp_holds_on_new_samples(self):
        r = est(5, EWMA, "gicp", deltas=(0.0,))
        self.assertAlmostEqual(r["ic"]["p_below"], 0.1, delta=0.006)

    def test_plug_in_table_matches_integral(self):
        r = est(7, {"type": "shewhart"}, "known")
        true = estimated.aarl_shewhart_integral(50, r["h"])
        self.assertLess(abs(r["ic"]["aarl"] - true), 4 * r["ic"]["aarl_se"])

    def test_no_systematic_bias_over_seeds(self):
        vals = [est(s, {"type": "shewhart"}, "aarl")["ic"]["aarl"] for s in range(1, 13)]
        self.assertLess(abs(np.mean(vals) - 370), 3)

    def test_unstable_value_says_so(self):
        """m = 10：条件 ARL 的尾部极重，平均由少数样本决定，加到 100 万份也不稳，要写明。"""
        r = est(1, {"type": "shewhart"}, "known", m=10, deltas=(0.0,))
        self.assertTrue(r["ic"]["unstable"])
        txt = " ".join(r["notes"])
        self.assertIn("这个数还不稳", txt)
        self.assertIn("1,000,000 份第一阶段样本", txt)

    def test_interpolation_matches_direct_solution(self):
        from spc_lab.engine import carl_surface as cs
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        ps, ch = ProcessSpec(), ChartSpec(type="cusum", k=0.5)
        rng = np.random.default_rng(3)
        b = 1 / np.sqrt(rng.chisquare(49, 5000) / 49)
        a = rng.standard_normal(5000) / 7 * b
        f = lambda x, y: estimated.carl_exact(ps, ch, 4.8, x, y)
        s = cs.carl_many(f, a, b, True)
        i = np.arange(7, 5000, 25)
        np.testing.assert_allclose(s[i], f(a[i], b[i]), rtol=5e-3)

    def test_shift_from_later_point_keeps_exact_limit(self):
        """故障不从第 1 点起：失控用模拟，控制限和在控结果仍是精确途径的（以前两者都退回只有 200 份的模拟）。"""
        r0 = est(4, EWMA, "aarl", deltas=(0.0,))
        r = phase1_api.arl_estimated({"process": {"model": "iid"}, "charts": [EWMA], "fault": {"type": "mean_shift", "deltas": [1.0], "tau": 30},
                                      "target_arl0": 370, "seed": 4, "precision": "fast",
                                      "phase1": {"m": 50, "n": 1, "sigma_est": "sd", "limits": "aarl"}})["results"][0]
        self.assertEqual(r["route"], "stack")
        self.assertEqual((r["h"], r["ic"]["aarl"]), (r0["h"], r0["ic"]["aarl"]))
        self.assertGreater(r["oc"][0]["aarl"], 5)

    def test_multivariate_limits_and_rough_mark(self):
        req = {"process": {"dim": 3}, "charts": [{"type": "library", "method": "hotelling_t2"}, {"type": "library", "method": "pca"}],
               "fault": {"type": "mean_shift", "deltas": [1.0]}, "target_arl0": 100, "seed": 3,
               "phase1": {"m": 60, "n": 1, "sigma_est": "sd", "limits": "aarl"}}
        out = phase1_api.arl_estimated(req)                    # 缺省“标准”
        self.assertEqual(out["settings"]["precision"], "std")
        for r in out["results"]:
            self.assertFalse(r["rough"])
            self.assertEqual(r["ic"]["n_reps"], 20000)
            self.assertAlmostEqual(r["ic"]["aarl"], 100.0, delta=5.0)
        out = phase1_api.arl_estimated(dict(req, precision="fast"))
        self.assertTrue(all(r["rough"] for r in out["results"]))
        self.assertIn("粗估", str(out["interpretation"]["zh"]["cautions"]))

    def test_pca_batch_equals_one_chart_per_sample(self):
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import FaultSpec, ProcessSpec, ProcessState
        from spc_lab.engine.simulate import make_rng
        ps = ProcessSpec(dim=4)
        mu, cov = estimated._phase1_cov(ps, 60, 1, 12, make_rng(1, 1))
        for stat in ("max", "t2", "spe"):
            ch = ChartSpec(type="library", method="pca", params={"n_components": 2, "stat": stat})
            o = estimated._PcaBatch(ps, ch, np.arange(12), 1, FaultSpec(), make_rng(3, 3), mu, cov)
            st = ProcessState(ps, 12, make_rng(3, 3), None)
            libs = []
            for c in cov:
                lib = ch.library_chart()
                lib.set_incontrol(np.zeros(4), c)
                libs.append(lib)
            for t in range(1, 60):
                x = st.step(t)
                want = [libs[r].step({}, x[r:r + 1] - mu[r], t)[0] for r in range(12)]
                np.testing.assert_allclose(o.step(t), want, atol=1e-3)

    def test_large_phase1_limits_memory(self):
        self.assertEqual(estimated._exact_reps(50, 1), 100000)
        self.assertEqual(estimated._exact_reps(5000, 5), 1600)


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
