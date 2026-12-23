"""第三轮：估计参数下的 ARL、目标不可达、单图失败不影响整批、漂移周期、独立验证、
带标签对比的区间与胜者判定、VSI/VSS、CED 置信带与循环稳态。"""
import math
import os
import re
import unittest

import numpy as np

from spc_lab.engine import calibrate as C
from spc_lab.engine import estimated as E
from spc_lab.engine import reach, vsi
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.metrics import summarize
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import calibrate_h, make_rng, simulate_run_lengths
from spc_lab.engine.steady import cyclic_delays
from spc_lab.studio import api, compare, interpret, phase1_api, sweep
from spc_lab.studio.compare import boot_mean_ci, clopper_pearson, wilson

STATIC = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


RULES8 = {"type": "library", "method": "shewhart_rules", "params": {"run": 8}}


class EstimatedParameters(unittest.TestCase):
    def _shewhart(self, m, reps, seed=11):
        st = dict(E.parse_settings({"m": m, "n": 1, "sigma_est": "sd", "limits": "known"}, 1), reps=reps)
        h = 3.0
        return E.evaluate(ProcessSpec(), [ChartSpec(type="shewhart")], [0.0], 370.4, st, seed, "fast", known_h=[h])

    def test_aarl_matches_numerical_integration(self):
        # 个体值 Shewhart，σ 用 S/c4 估计、m = 100、代入法 h = 3：
        # 蒙特卡洛（每份第一阶段样本精确算条件 ARL）与独立的二维数值积分（Gauss–Hermite × 对数网格）对照
        r = self._shewhart(100, 6000)["results"][0]
        integral = E.aarl_shewhart_integral(100, 3.0, n=1, est="sd")
        self.assertAlmostEqual(integral, 468.5, delta=1.5)
        self.assertEqual(r["route"], "exact")
        self.assertLess(abs(r["ic"]["aarl"] - integral), 4 * r["ic"]["aarl_se"] + 1.0,
                        (r["ic"]["aarl"], r["ic"]["aarl_se"], integral))
        # 已知参数下 ARL₀ = 1/(2Φ(−3)) = 370.4；估计参数让 AARL 偏大，同时有相当比例的样本误报偏多
        self.assertGreater(r["ic"]["aarl"], 400)
        self.assertGreater(r["ic"]["p_below"], 0.2)

    def test_sdarl_decreases_with_m(self):
        sd = [self._shewhart(m, 1500)["results"][0]["ic"]["sdarl"] for m in (30, 100, 500)]
        self.assertGreater(sd[0], sd[1])
        self.assertGreater(sd[1], sd[2])

    def test_three_charts_fast_and_shared_phase1(self):
        st = E.parse_settings({"m": 50, "n": 1, "sigma_est": "sd"}, 1)
        charts = [ChartSpec(type="shewhart"), ChartSpec(type="ewma", lam=0.1), ChartSpec(type="cusum", k=0.5)]
        r = E.evaluate(ProcessSpec(), charts, [1.0], 370, st, 3, "fast")
        self.assertEqual(len(r["results"]), 3)
        self.assertLess(r["seconds"], 20)
        for x in r["results"]:
            for k in ("aarl", "sdarl", "q10", "q50", "q90", "p_below"):
                self.assertIn(k, x["ic"])
            self.assertLess(x["ic"]["q10"], x["ic"]["q50"])
            self.assertLess(x["ic"]["q50"], x["ic"]["q90"])

    def test_gicp_and_bootstrap_control_p_below(self):
        for lim in ("gicp", "bootstrap"):
            st = dict(E.parse_settings({"m": 50, "n": 1, "sigma_est": "sd", "limits": lim, "eps": 0.1, "p": 0.1}, 1), reps=600)
            r = E.evaluate(ProcessSpec(), [ChartSpec(type="shewhart")], [0.0], 370.4, st, 5, "fast")["results"][0]
            self.assertLess(r["ic"]["p_below"], 0.2, lim)          # 目标 0.1，独立样本上允许抽样误差
            self.assertGreater(r["h"], 3.2, lim)

    def test_multivariate_and_fallback(self):
        p = ProcessSpec(dim=2, corr=0.5)
        st = E.parse_settings({"m": 100, "n": 1}, 2)
        r = E.evaluate(p, [ChartSpec(type="library", method="hotelling_t2"), ChartSpec(type="library", method="mewma")],
                       [1.0], 200, st, 1, "fast")
        self.assertEqual(len(r["results"]), 2)
        # 残差图没有估计参数版本：单独列为失败并说明原因，不影响其他图
        pa = ProcessSpec(model="ar1", phi=0.5)
        r2 = E.evaluate(pa, [ChartSpec(type="shewhart"), ChartSpec(type="shewhart", residual=True, phi_model=0.5)],
                        [1.0], 370, E.parse_settings({"m": 100, "n": 1}, 1), 1, "fast")
        self.assertEqual(len(r2["results"]), 1)
        self.assertEqual(len(r2["failed"]), 1)
        self.assertTrue(r2["failed"][0]["error"])

    def test_api_and_phase1_size(self):
        r = phase1_api.arl_estimated({"charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}],
                                      "fault": {"type": "mean_shift", "deltas": [1.0]}, "target_arl0": 370,
                                      "phase1": {"m": 50, "n": 1, "sigma_est": "sd"}})
        self.assertEqual(r["names"][0], "Shewhart 单值/均值图")
        s = phase1_api.phase1_size({"chart": {"type": "shewhart"}, "target_arl0": 370,
                                    "phase1": {"m": 50, "n": 5, "sigma_est": "pooled"}, "criterion": "prob"})
        self.assertIsNotNone(s["m"])
        ok = [row for row in s["table"] if row["m"] == s["m"]][0]
        self.assertTrue(ok["ok"])
        self.assertTrue(all(not row["ok"] for row in s["table"] if row["m"] < s["m"] and row["m"] < 0.5 * s["m"]))

    def test_known_mode_ml_label(self):
        r = api.arl_study({"process": {"dim": 2, "corr": 0.5}, "charts": [{"type": "library", "method": "knn"}],
                           "fault": {"type": "mean_shift", "deltas": [1.0]}, "target_arl0": 200,
                           "n_cal": 600, "n_val": 600, "n_oc": 300, "ml_reps": 2})
        ml = r["results"][0]["ml"]
        self.assertGreater(ml["n_train"], 0)
        self.assertIn(f"N = {ml['n_train']}", ml["note"])
        self.assertEqual(ml["reps"], 2)
        self.assertIn("arl_train_sd", r["results"][0]["oc"][0])


class Unreachable(unittest.TestCase):
    def test_run_rule_cap(self):
        self.assertAlmostEqual(reach.run_rule_arl(0.5, 8), 255.0, places=6)
        self.assertAlmostEqual(reach.run_rule_arl(0.5, 9), 511.0, places=6)

    def test_detected_before_simulation(self):
        chart = ChartSpec.from_dict(RULES8)
        import time
        t = time.time()
        with self.assertRaises(reach.UnreachableTargetError) as cm:
            calibrate_h(ProcessSpec(), chart, 370, 2000, 10000, 1)
        self.assertLess(time.time() - t, 3)
        info = cm.exception.info
        self.assertAlmostEqual(info["max_arl0"], 255, delta=0.5)
        self.assertIn(chart.label(), str(cm.exception))
        self.assertTrue(info["suggestions_zh"])
        # 目标低于上限时可以照常校准
        self.assertGreater(calibrate_h(ProcessSpec(), chart, 150, 1000, 5000, 1)["h"], 0)

    def test_failing_chart_does_not_fail_batch(self):
        req = {"charts": [{"type": "shewhart"}, RULES8], "fault": {"type": "mean_shift", "deltas": [1.0]},
               "target_arl0": 370, "n_cal": 600, "n_val": 600, "n_oc": 300}
        r = api.arl_study(req)
        self.assertEqual([x["name"] for x in r["results"]], ["Shewhart"])
        self.assertEqual(len(r["failed"]), 1)
        self.assertIn("255", r["failed"][0]["error"])
        s = sweep.sweep({**req, "grid": {"deltas": [0, 1]}, "precision": "fast"})
        self.assertEqual(len(s["charts"]), 1)
        self.assertEqual(len(s["failed"]), 1)
        c = compare.simulation(req)
        self.assertEqual(len(c["results"]), 1)
        self.assertEqual(len(c["failed"]), 1)
        with self.assertRaises(api.InputError):       # 全部失败时才报错
            sweep.sweep({**req, "charts": [RULES8], "grid": {"deltas": [0, 1]}, "precision": "fast"})


class DriftPeriod(unittest.TestCase):
    def test_passed_for_all_drifts(self):
        for ft in ("drift", "quad_drift", "exp_drift"):
            f = api.parse_fault({"type": ft, "drift_period": 7, "tau": 1}, 1.0)
            self.assertEqual(f.drift_period, 7, ft)
            r = api.arl_study({"charts": [{"type": "shewhart"}], "fault": {"type": ft, "deltas": [1.0], "drift_period": 7},
                               "n_cal": 500, "n_val": 500, "n_oc": 200})
            self.assertEqual(r["config"]["faults"][0]["drift_period"], 7, ft)
        p, c = ProcessSpec(), ChartSpec(type="shewhart")
        a = [summarize(simulate_run_lengths(p, c, 3.0, 400, 5000, make_rng(1, 9), FaultSpec(type="quad_drift", delta=1.0, drift_period=dp)))["restricted_mean"]
             for dp in (5, 200)]
        self.assertLess(a[0], a[1])

    def test_ui_shows_period_for_all_drifts(self):
        js = read("sim.js")
        self.assertRegex(js, r'periodBox"\)\.classList\.toggle\("hidden", !\["drift", "quad_drift", "exp_drift"\]')


class IndependentVerification(unittest.TestCase):
    def test_verification_stream_is_fresh(self):
        p, c = ProcessSpec(), ChartSpec(type="ewma", lam=0.2)
        r = C.calibrate_mc_bisect(p, c, 370, tolerance=1.0, n_runs=800, max_runs=4000, seed=5, chart_index=0)
        v = r["verification"]
        self.assertTrue(v["independent"])
        self.assertIn(f"purpose={C.CAL_PURPOSE['final_check']}", v["stream"])
        self.assertNotIn(C.CAL_PURPOSE["final_check"], (C.CAL_PURPOSE["bisect"],))
        # 报告的 ARL₀ 正是用这条全新随机流重算的结果
        rl = simulate_run_lengths(p, c, r["h"], v["n"], r["horizon"], make_rng(5, 0, C.CAL_PURPOSE["final_check"]))
        self.assertAlmostEqual(summarize(rl)["restricted_mean"], r["arl0"], places=9)
        # 校准各轮的 ARL₀ 来自另外的随机数：与验证值不同
        self.assertTrue(all(abs(hh["calibration_arl0"] - r["arl0"]) > 1e-9 for hh in r["history"]))
        self.assertAlmostEqual(r["pass_band"], max(1.0, 3 * r["arl0_se_combined"]))   # 统一判据：3·SE
        self.assertEqual(r["passed"], abs(r["arl0"] - 370) <= r["pass_band"])

    def test_sweep_quick_precision_passes_with_3se(self):
        s = sweep.sweep({"charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}], "fault": {"type": "mean_shift"},
                         "grid": {"deltas": [0, 1]}, "precision": "fast", "tolerance": 1})
        for c in s["charts"]:
            cal = c["calibration"]
            self.assertGreaterEqual(cal["pass_band"], 1.0)
            self.assertEqual(cal["passed"], abs(cal["arl0"] - 370) <= cal["pass_band"])
        self.assertIn("3 × SE", s["pass_rule"]["zh"])
        js = read("sweep.js")
        self.assertIn("✓ 通过", js)
        self.assertNotIn("✓ 在容差内", js)


class LabeledCI(unittest.TestCase):
    def test_intervals(self):
        lo, hi = clopper_pearson(5, 100)
        self.assertAlmostEqual(lo, 0.01643, places=4)
        self.assertAlmostEqual(hi, 0.11283, places=4)
        self.assertEqual(clopper_pearson(0, 10)[0], 0.0)
        self.assertAlmostEqual(clopper_pearson(0, 10)[1], 1 - 0.025 ** 0.1, places=6)
        w = wilson(5, 100)
        self.assertAlmostEqual(w[0], 0.02154, places=4)
        b = boot_mean_ci([1, 2, 3, 4, 10], 1)
        self.assertLess(b[0], 4.0)
        self.assertGreater(b[1], 4.0)

    def test_winner_only_when_intervals_separate(self):
        top = {"name": "a", "segments_detected": 10, "n_segments": 10, "segment_rate_ci": [0.69, 1.0],
               "mean_delay_ci": [2.0, 3.0], "false_alarm_ci": [0.001, 0.004]}
        close = {"name": "b", "segments_detected": 9, "n_segments": 10, "segment_rate_ci": [0.55, 0.997],
                 "mean_delay_ci": [2.5, 4.0], "false_alarm_ci": [0.001, 0.004]}
        far_delay = dict(close, mean_delay_ci=[6.0, 9.0])
        far_rate = dict(close, segments_detected=1, segment_rate_ci=[0.003, 0.44], mean_delay_ci=None)
        self.assertEqual(interpret.labeled_winner(top, [close]), (False, [close]))
        self.assertEqual(interpret.labeled_winner(top, [far_delay])[0], True)
        self.assertEqual(interpret.labeled_winner(top, [far_rate])[0], True)
        self.assertFalse(interpret.labeled_winner(top, [far_rate, close])[0])
        res = {"mode": "labeled", "phase1": 200, "columns": ["x"], "n_ic": 100, "n_oc": 50, "n_segments": 10,
               "calibration": "simulated", "target_arl0": 370,
               "results": [dict(top, display="Shewhart 单值/均值图", detect_rate_points=0.5, mean_delay=2.5, false_alarms=1, false_alarm_rate=0.01, localization=None),
                           dict(close, display="Hotelling T² 图", name="hotelling_t2", detect_rate_points=0.4, mean_delay=3.0, false_alarms=1, false_alarm_rate=0.01, localization=None)]}
        out = interpret.compare(res)
        self.assertIn("差异不显著", out["zh"]["headline"])
        self.assertIn("Hotelling T² 图", out["zh"]["headline"])
        self.assertNotIn("hotelling_t2", out["zh"]["headline"])

    def test_labeled_run_has_cis_and_display_names(self):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(3)
        x = rng.standard_normal(600)
        lab = np.zeros(600)
        for a in range(250, 600, 70):
            x[a:a + 20] += 2.5
            lab[a:a + 20] = 1
        ds = STORE.add("round3 labeled", {"x": x, "label": lab}, "uploaded", {})
        try:
            r = compare.labeled({"dataset": ds.id, "columns": ["x"], "label": "label",
                                 "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.2}], "n_cal": 500})
        finally:
            STORE.remove(ds.id)
        for row in r["results"]:
            for k in ("segment_rate_ci", "false_alarm_ci", "detect_rate_points_ci", "mean_delay_ci"):
                self.assertIn(k, row)
            self.assertLessEqual(row["segment_rate_ci"][0], row["segment_rate"])
        self.assertEqual(r["results"][1]["display"], "EWMA（λ=0.2）")


class VSI(unittest.TestCase):
    S = {"chart": "xbar", "h": 3.0, "w": 0.67, "n1": 5, "n2": 5, "n0": 5, "d1": 1.9, "d2": 0.1, "start": "relaxed"}

    def test_two_state_chain_by_hand(self):
        s = vsi.parse(self.S)
        for delta in (0.0, 0.5, 1.0):
            mu = delta * math.sqrt(5)
            Phi = lambda z: 0.5 * math.erfc(-z / math.sqrt(2))
            pc = Phi(0.67 - mu) - Phi(-0.67 - mu)
            pw = Phi(3 - mu) - Phi(-3 - mu) - pc
            # 独立推导：两状态链的基本矩阵
            Q = np.array([[pc, pw], [pc, pw]])
            N = np.linalg.inv(np.eye(2) - Q)
            tau = Q @ np.array([1.9, 0.1])
            ats = 1.9 + (N @ tau)[0]
            anss = N.sum(axis=1)[0]
            m = vsi.markov(s, delta)
            self.assertAlmostEqual(m["ats"], ats, places=8)
            self.assertAlmostEqual(m["anss"], anss, places=8)
        self.assertAlmostEqual(vsi.markov(s, 0.0)["anss"], 1 / (2 * 0.5 * math.erfc(3 / math.sqrt(2))), places=6)

    def test_matched_design_and_fixed_interval(self):
        s = vsi.parse(dict(self.S, start="stationary"))
        d1 = vsi.match_d1(s)
        self.assertAlmostEqual(d1, 1.905, delta=0.002)           # 经典的匹配设计（w = 0.67、d2 = 0.1）
        m = vsi.markov(dict(s, d1=d1), 0.0)
        self.assertAlmostEqual(m["ats"], 370.398, delta=0.01)
        f = vsi.fsi(s, 1.0)
        self.assertAlmostEqual(f["aats"], f["anss"] - 0.5, places=8)   # 固定间隔：AATS = ARL₁ − 0.5
        self.assertLess(vsi.markov(dict(s, d1=d1), 1.0)["aats"], f["aats"])

    def test_monte_carlo_agrees(self):
        s = dict(vsi.parse(self.S), d1=1.9006)
        for delta in (0.5, 1.0):
            z = vsi.simulate(s, delta, 4000, make_rng(2, 51, int(10 * delta)))
            self.assertLess(abs(z["ats"] - vsi.markov(s, delta)["ats"]), 4 * z["ats_se"])
            zs = vsi.simulate(s, delta, 4000, make_rng(3, 51, int(10 * delta)), steady=True, warm=60)
            self.assertLess(abs(zs["aats"] - vsi.markov(s, delta)["aats"]), 4 * zs["aats_se"] + 0.05)

    def test_ewma_vss_and_api(self):
        r = phase1_api.vsi_api({"chart": "ewma", "lam": 0.1, "w": 0.8, "n0": 4, "n1": 2, "n2": 8, "d2": 0.5,
                                "target_arl0": 300, "deltas": [0.5, 1.0], "n_sim": 2000})
        row = [x for x in r["rows"] if x["delta"] == 1.0][0]
        self.assertLess(abs(row["sim_ats"] - row["ats"]), 4 * row["sim_ats_se"] + 0.1)
        ic = r["rows"][0]
        self.assertAlmostEqual(ic["ats"], ic["fsi_ats"], delta=0.5)     # 匹配设计：在控 ATS 相同
        self.assertIn("Reynolds", r["refs"])


class SteadyState(unittest.TestCase):
    def test_ced_bands_and_cyclic(self):
        s = sweep.sweep({"charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}],
                         "fault": {"type": "mean_shift", "tau": 50}, "grid": {"deltas": [0, 0.5, 1]},
                         "precision": "fast", "steady": "cyclic"})
        self.assertEqual(s["metric"], "steady_ced")
        for c in s["charts"]:
            for row in c["rows"][1:]:
                self.assertIsNotNone(row["ced_se"])
                self.assertIsNotNone(row["steady_ced_se"])
        self.assertIn("steady_ced", s["exports"]["csv"].splitlines()[0])
        self.assertIn("循环稳态", s["arl_kind"]["zh"])
        js = read("sweep.js")
        self.assertIn("ced-band", js)
        self.assertIn('"cyclic"', js)

    def test_cyclic_counts_every_run(self):
        r = cyclic_delays(ProcessSpec(), ChartSpec(type="ewma", lam=0.1), 2.7, 3000, 3000, make_rng(1, 2),
                          FaultSpec(type="mean_shift", delta=1.0, tau=100))
        self.assertEqual(r["censored"], 0)
        self.assertGreater(r["false_alarms_before_tau"], 0.1)
        self.assertLess(abs(r["steady_ced"] - 9.4), 1.0)            # EWMA λ=0.1、h=2.7、δ=1 的稳态延迟约 9

    def test_explained_on_pages(self):
        html = read("index.html")
        self.assertIn('id="arlKindHelp"', html)
        self.assertIn('id="simSettings"', html)
        self.assertIn('id="swSettingsHost"', html)
        self.assertIn('id="cmpSettingsHost"', html)
        self.assertIn("makeCollapsible", read("sim.js"))


if __name__ == "__main__":
    unittest.main()
