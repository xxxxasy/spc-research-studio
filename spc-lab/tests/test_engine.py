"""P1 实验引擎测试。数值正确性以 R spc 的数值解和 Shewhart 精确公式为标准答案。

判定准则：|MC − 参考值| ≤ 4·MCSE（42+ 次比较下单次误判概率约 6e-5）。
"""
import hashlib
import json
import unittest
from collections import defaultdict
from pathlib import Path

try:
    import numpy as np
    from scipy.stats import norm
    HAVE_NUMPY = True
except ImportError:  # 系统 Python 3.9 无 numpy 时跳过
    HAVE_NUMPY = False

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmark"
Z = 4.0

if HAVE_NUMPY:
    from spc_lab.engine import (ChartSpec, FaultSpec, IC, ProcessSpec, RunLengths, calibrate_h,
                                make_rng, protocol_hash, run_experiment, simulate_run_lengths,
                                summarize, to_runs_import, to_workbench_import)
    from spc_lab.engine.process import ProcessState
    from spc_lab.engine.simulate import Records


def load_reference():
    return json.loads((BENCH / "reference_arl.json").read_text(encoding="utf-8"))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy/scipy（请用 research 环境运行）")
class BenchmarkTests(unittest.TestCase):
    def test_reference_files_unchanged(self):
        for line in (BENCH / "MANIFEST.sha256").read_text().splitlines():
            digest, name = line.split()
            self.assertEqual(hashlib.sha256((BENCH / name).read_bytes()).hexdigest(), digest, name)

    def test_shewhart_matches_exact_formula(self):
        for i, d in enumerate([0.0, 0.5, 1.0, 2.0]):
            exact = 1.0 / (norm.cdf(-3 - d) + norm.sf(3 - d))
            r = simulate_run_lengths(ProcessSpec(), ChartSpec("shewhart"), 3.0, 20000,
                                     int(20 * exact) + 50, make_rng(11, i), FaultSpec("mean_shift", d) if d else IC)
            s = summarize(r)
            self.assertEqual(s["censored"], 0.0)
            self.assertLess(abs(s["restricted_mean"] - exact), Z * s["mcse"], (d, s["restricted_mean"], exact))

    def test_ewma_and_cusum_match_r_spc(self):
        for i, row in enumerate(load_reference()["arl"]):
            p = row["params"]
            chart = ChartSpec("ewma", lam=p["lam"]) if row["chart"] == "ewma" else ChartSpec("cusum", k=p["k"])
            fault = FaultSpec("mean_shift", row["mu"]) if row["mu"] else IC
            r = simulate_run_lengths(ProcessSpec(), chart, row["h"], 20000, int(20 * row["arl"]) + 50,
                                     make_rng(12, i), fault)
            s = summarize(r)
            self.assertEqual(s["censored"], 0.0)
            self.assertLess(abs(s["restricted_mean"] - row["arl"]), Z * s["mcse"],
                            (row["chart"], p, row["h"], row["mu"], s["restricted_mean"], row["arl"]))

    def test_calibration_recovers_r_critical_values(self):
        wanted = {("ewma", 0.1), ("ewma", 0.2), ("cusum", 0.5), ("cusum", 0.25)}
        for i, row in enumerate(load_reference()["critical_values"]):
            key = (row["chart"], row["params"].get("lam", row["params"].get("k")))
            if row["target_arl0"] != 370 or key not in wanted:
                continue
            chart = ChartSpec("ewma", lam=key[1]) if key[0] == "ewma" else ChartSpec("cusum", k=key[1])
            cal = calibrate_h(ProcessSpec(), chart, 370, 20000, 7400, 13, i)
            self.assertLess(abs(cal["h"] - row["h"]), 0.05, (key, cal["h"], row["h"]))
            s = summarize(simulate_run_lengths(ProcessSpec(), chart, cal["h"], 20000, 7400, make_rng(14, i)))
            self.assertLess(abs(s["restricted_mean"] - 370), Z * s["mcse"], (key, s["restricted_mean"]))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class EngineTests(unittest.TestCase):
    def test_records_give_exact_first_exceedance(self):
        rng = np.random.default_rng(0)
        n, T = 300, 60
        S = np.abs(rng.standard_normal((n, T))).cumsum(axis=1) * rng.uniform(0.02, 0.2, (n, 1))
        reps, times, vals = [], [], []
        runmax = np.full(n, -np.inf)
        for t in range(T):
            b = S[:, t] > runmax
            reps.append(np.nonzero(b)[0]); times.append(np.full(b.sum(), t + 1)); vals.append(S[b, t])
            runmax[b] = S[b, t]
        rec = Records(np.concatenate(reps), np.concatenate(times), np.concatenate(vals), n, T, h_stop=1e9)
        for h in [0.1, 0.5, 1.0, 2.0, 5.0]:
            got = rec.run_lengths(h)
            exceed = S > h
            first = np.where(exceed.any(axis=1), exceed.argmax(axis=1) + 1, T)
            np.testing.assert_array_equal(got.run_length, first)
            np.testing.assert_array_equal(got.event, exceed.any(axis=1))

    def test_reproducible_and_independent_streams(self):
        a = simulate_run_lengths(ProcessSpec(), ChartSpec("ewma"), 2.7, 500, 5000, make_rng(5, 0, 2))
        b = simulate_run_lengths(ProcessSpec(), ChartSpec("ewma"), 2.7, 500, 5000, make_rng(5, 0, 2))
        c = simulate_run_lengths(ProcessSpec(), ChartSpec("ewma"), 2.7, 500, 5000, make_rng(5, 0, 3))
        np.testing.assert_array_equal(a.run_length, b.run_length)
        self.assertFalse(np.array_equal(a.run_length, c.run_length))

    def test_fault_definitions(self):
        x = np.array([1.0, -2.0])
        np.testing.assert_allclose(FaultSpec("sd_scale", 1.0).apply(x, 1), x * 2)
        np.testing.assert_allclose(FaultSpec("variance_scale", 1.0).apply(x, 1), x * np.sqrt(2))
        np.testing.assert_allclose(FaultSpec("mean_shift", 0.5, tau=3).apply(x, 2), x)
        np.testing.assert_allclose(FaultSpec("drift", 1.0, tau=3, drift_period=10).apply(x, 5), x + 0.3)

    def test_process_marginal_variance_is_one(self):
        for spec in [ProcessSpec("ar1", phi=0.7), ProcessSpec(noise="t", df=5)]:
            ps = ProcessState(spec, 20000, make_rng(9))
            xs = np.concatenate([ps.step() for _ in range(20)])
            self.assertLess(abs(xs.var() - 1.0), 0.03, spec)

    def test_summary_censoring_and_ced(self):
        r = RunLengths(np.array([3, 10, 12, 20]), np.array([True, True, True, False]), 20, tau=5)
        s = summarize(r)
        self.assertAlmostEqual(s["restricted_mean"], 11.25)
        self.assertAlmostEqual(s["censored"], 0.25)
        self.assertFalse(s["is_complete_arl"])
        self.assertAlmostEqual(s["p_alarm_before_tau"], 0.25)
        self.assertEqual(s["n_survivors"], 3)
        self.assertAlmostEqual(s["restricted_ced"], ((10 - 4) + (12 - 4) + (20 - 4)) / 3)
        self.assertIsNone(s["q90"])  # 90% 分位落在删失区，不可识别

    def test_invalid_run_lengths_rejected(self):
        with self.assertRaises(ValueError):
            RunLengths(np.array([5]), np.array([False]), 20)  # 未报警却不等于 horizon
        with self.assertRaises(ValueError):
            RunLengths(np.array([25]), np.array([True]), 20)

    def test_ic_judgement_uses_combined_error(self):
        from spc_lab.engine.simulate import judge_ic
        # 2.5 倍验证 MCSE 的偏差，在计入校准误差后不算显著
        self.assertEqual(judge_ic(360.9, 2.5, 370, 0.02, 0.01, 2.6), "ok")
        # 明显的误校准（-8%）必须被拦下
        self.assertEqual(judge_ic(340.0, 2.5, 370, 0.02, 0.01, 2.6), "off_target")
        # 显著但实际可忽略（< 容差）的偏差不算偏离
        self.assertEqual(judge_ic(366.0, 0.5, 370, 0.02, 0.01, 0.5), "ok")
        self.assertEqual(judge_ic(370.0, 10.0, 370, 0.02, 0.01, 10.0), "imprecise")

    def test_protocol_hash(self):
        a = {"seed": 1, "charts": [{"type": "ewma"}]}
        b = {"charts": [{"type": "ewma"}], "seed": 1}
        self.assertEqual(protocol_hash(a), protocol_hash(b))
        self.assertNotEqual(protocol_hash(a), protocol_hash({**a, "seed": 2}))

    def test_experiment_end_to_end_and_runs_export(self):
        cfg = {
            "schema": "spc-lab-experiment/1", "seed": 20261203,
            "process": {"model": "ar1", "phi": 0.5},
            "charts": [{"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}],
            "calibration": {"target_arl0": 200, "n_cal": 3000, "n_val": 3000, "precision": 0.05},
            "faults": [{"type": "mean_shift", "deltas": [0.25, 1.0], "tau": 1},
                       {"type": "mean_shift", "deltas": [0.5], "tau": 50}],
            "n_oc": 1000,
        }
        res = run_experiment(cfg, export_runs=True)
        self.assertEqual(len(res["protocol_hash"]), 64)
        for r in res["results"]:
            self.assertIn(r["ic_validation"]["status"], ("ok", "imprecise"))
            delayed = [o for o in r["oc"] if o["tau"] == 50][0]
            self.assertIn("restricted_ced", delayed)
            arl = {o["fault"]["delta"]: o["restricted_mean"] for o in r["oc"] if o["tau"] == 1}
            self.assertLess(arl[1.0], arl[0.25])
        imp = to_runs_import(res, "plan-x", 3)
        self.assertIs(to_workbench_import, to_runs_import)  # 旧名仍可用
        self.assertEqual(imp["schema"], "spc-runs/1")
        # 研究笔记本的逐次记录审计能直接读这个文件
        from spc_lab.studio.notebook import audit_runs
        self.assertTrue(audit_runs(imp["runs"]))
        # 组内一致性规则（与 audit_runs 相同）
        groups = defaultdict(list)
        for row in imp["runs"]:
            self.assertTrue(1 <= row["run_length"] <= row["horizon"])
            if not row["event"]:
                self.assertEqual(row["run_length"], row["horizon"])
            if row["state"] == "OC":
                self.assertIsInstance(row["tau"], int)
            groups[(row["method"], row["scenario"], row["state"], row["phase1_id"])].append(row)
        for rows in groups.values():
            self.assertEqual(len({(r["horizon"], r.get("tau")) for r in rows}), 1)

    def test_fixed_mode_is_labelled_uncalibrated(self):
        cfg = {"schema": "spc-lab-experiment/1", "seed": 1, "charts": [{"type": "shewhart", "h": 3.0}],
               "calibration": {"mode": "fixed", "n_val": 500, "horizon": 5000}, "faults": [], "n_oc": 100}
        res = run_experiment(cfg)
        self.assertEqual(res["results"][0]["ic_validation"]["status"], "uncalibrated")
        self.assertTrue(any("固定控制限" in w for w in res["warnings"]))


if __name__ == "__main__":
    unittest.main()
