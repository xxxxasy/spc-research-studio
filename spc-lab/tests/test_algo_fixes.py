"""核心算法核对（2026-12-21）发现的问题的回归测试：每一节对应一条修复。"""
import math
import unittest

import numpy as np

from spc_lab.engine.calibrate import UnreachableLimitError, arl_markov, calibrate_markov
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import make_rng, simulate_run_lengths


class BoundedNoiseMarkov(unittest.TestCase):
    """gamma 噪声有下界：下侧 CUSUM 在大偏移下永远到不了 h，以前 (I−Q) 奇异抛 LinAlgError。"""
    proc = ProcessSpec(noise="gamma", gamma_shape=2.0)

    def test_one_side_unreachable_gives_finite_arl(self):
        c = ChartSpec(type="cusum", k=0.5)
        h = calibrate_markov(self.proc, c, 370)["h"]
        a = arl_markov(c, self.proc, h, 1.0)
        self.assertTrue(math.isfinite(a))
        rl = simulate_run_lengths(self.proc, c, h, 8000, 2000, make_rng(3, 1),
                                  FaultSpec(type="mean_shift", delta=1.0, tau=1)).run_length
        self.assertLess(abs(a - rl.mean()), 4 * rl.std() / math.sqrt(rl.size) + 0.01 * a)
        self.assertLess(arl_markov(c, self.proc, h, 3.0), arl_markov(c, self.proc, h, 2.0))

    def test_in_control_k_above_lower_bound_calibrates(self):
        # k ≥ √shape：在控时下侧也不可达，只靠上侧，校准仍应成功
        c = ChartSpec(type="cusum", k=1.5)
        r = calibrate_markov(self.proc, c, 370)
        self.assertAlmostEqual(r["arl0"], 370, delta=0.5)

    def test_both_sides_unreachable_is_clear_error(self):
        with self.assertRaises(UnreachableLimitError) as cm:
            arl_markov(ChartSpec(type="cusum", k=40.0), ProcessSpec(), 4.0, 0.0)
        self.assertIn("不可达", str(cm.exception))

    def test_heatmap_with_gamma_noise(self):
        from spc_lab.studio import simfigs
        req = {"process": {"model": "iid", "noise": "gamma", "gamma_shape": 2.0, "dim": 1},
               "charts": [{"type": "cusum", "k": 0.5}], "fault": {"type": "mean_shift", "tau": 1}, "seed": 7,
               "figures": ["heatmap"], "heatmap": {"mode": "k_delta", "values": [0.25, 0.5, 1.5], "cols": [1.0, 2.0, 3.0]}}
        hm = simfigs.simfigs_api(req)["figures"]["heatmap"]
        self.assertEqual(hm["method"], "markov")
        for row in hm["cells"]:
            for c in row:
                self.assertTrue(c["arl"] is None or c["arl"] > 0)
        self.assertTrue(all(c["arl"] for c in hm["cells"][1]))

    def test_estimated_exact_route_with_gamma(self):
        from spc_lab.engine import estimated
        st = estimated.parse_settings({"m": 100, "n": 1, "sigma_est": "mr", "limits": "known"}, 1)
        st.update(reps=100)
        out = estimated.evaluate(self.proc, [ChartSpec(type="cusum", k=0.5)], [1.0, 3.0], 370.0, st, 5, "fast")
        self.assertFalse(out["failed"], out["failed"])
        r = out["results"][0]
        self.assertEqual(r["route"], "exact")
        self.assertTrue(all(math.isfinite(o["aarl"]) for o in r["oc"]))



def _ref_gammp(a, x, prec=50):
    """高精度参照值 P(a, x)：Decimal 级数 x^a e^{−x}/Γ(a+1)·Σ x^k/((a+1)…(a+k))，lnΓ 用 Stirling 级数（a 大时极准）。"""
    from decimal import Decimal, getcontext
    getcontext().prec = prec
    A, X = Decimal(a), Decimal(x)
    pi = Decimal("3.14159265358979323846264338327950288419716939937510")
    z = A + 1
    lng = (z - Decimal("0.5")) * z.ln() - z + (2 * pi).ln() / 2 + 1 / (12 * z) - 1 / (360 * z ** 3) + 1 / (1260 * z ** 5)
    term, total, k = Decimal(1), Decimal(1), 0
    while term > total * Decimal(10) ** (-(prec - 5)):
        k += 1
        term = term * X / (A + k)
        total += term
    return float((A * X.ln() - X - lng).exp() * total)


class LargeShapeGamma(unittest.TestCase):
    """形状参数大时级数 / 连分式不能被截断（以前 chi2_sf(50000, 50000) = 0.528，应约 0.4992）。"""

    def test_chi2_sf_large_df(self):
        from spc_lab.stats.dist import chi2_cdf, chi2_sf
        ref = 1.0 - _ref_gammp(25000, 25000)
        self.assertAlmostEqual(chi2_sf(50000, 50000), ref, delta=1e-9)
        self.assertAlmostEqual(ref, 0.49916, delta=1e-4)
        for x, df in ((49000.0, 50000.0), (51500.0, 50000.0), (2.0e5, 2.0e5), (30.0, 20.0)):
            r = _ref_gammp(df / 2, x / 2)
            self.assertAlmostEqual(chi2_cdf(x, df), r, delta=1e-9, msg=(x, df))
            self.assertAlmostEqual(chi2_sf(x, df), 1.0 - r, delta=1e-9, msg=(x, df))

    def test_gammp_large_shape(self):
        from spc_lab.stats.special import gammp
        for a, x in ((25000.0, 25000.0), (25000.0, 25300.0), (4000.0, 3900.0)):
            self.assertAlmostEqual(gammp(a, x), _ref_gammp(a, x), delta=1e-9, msg=(a, x))

    def test_variance_test_large_n(self):
        # 方差检验 n = 50001、样本方差 = 假设方差：p 值应接近 1（双侧时 2·min(P, Q) ≈ 0.998）
        from spc_lab.stats.dist import chi2_cdf, chi2_sf
        df = 50000.0
        p2 = 2 * min(chi2_cdf(df, df), chi2_sf(df, df))
        self.assertGreater(p2, 0.997)

    def test_non_convergence_raises(self):
        from spc_lab.stats.special import GammaConvergenceError, log_gammaincc
        with self.assertRaises(GammaConvergenceError):
            log_gammaincc(50000.0, np.array([50000.0]), iters=50)



class HypothesisConfidenceLevel(unittest.TestCase):
    """F1–F3：结论句、Wilcoxon / Mann-Whitney、符号检验都按用户的 α = 1 − conf 判断。"""

    @classmethod
    def setUpClass(cls):
        from collections import OrderedDict
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(3)
        x = rng.normal(0.35, 1.0, 40)
        cls.ds = STORE.add("置信水平测试", OrderedDict([("x", x), ("y", rng.normal(0, 1, 40)),
                                                    ("g", ["a"] * 20 + ["b"] * 20)]), "imported", {})

    def run_test(self, **req):
        from spc_lab.studio import analysis
        return analysis.hypothesis_test({"dataset": self.ds.id, "column": "x", **req})

    def test_conf_reaches_every_test(self):
        for test, extra in (("wilcoxon", {}), ("mann_whitney", {"by": "g"}), ("sign", {}), ("anova", {"by": "g"}),
                            ("t_one", {})):
            r = self.run_test(test=test, conf=0.99, **extra)
            self.assertEqual(r["conf"], 0.99, test)
            text = json_text(r["interpretation"])
            self.assertIn("0.01", text, test)

    def test_sign_test_level_separate_from_ci(self):
        from spc_lab import stats
        r = stats.sign_test(np.arange(1.0, 16.0), 8.0, conf=0.9)
        self.assertEqual(r["conf"], 0.9)
        self.assertNotEqual(r["ci_conf"], 0.9)
        self.assertGreaterEqual(r["ci_conf"], 0.9)

    def test_wilcoxon_rejects_bad_conf(self):
        from spc_lab import stats
        with self.assertRaises(stats.StatsError):
            stats.wilcoxon([1.0, 2.0, 3.0], conf=1.0)

    def test_front_end_uses_backend_conf(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parents[1] / "spc_lab/studio/static/analysis.js").read_text("utf-8")
        self.assertNotIn("verdict(r.p))", js)
        self.assertIn("verdict(r.p, 1 - (r.conf", js)


class MultivariateDefaultArl0(unittest.TestCase):
    """F4、F5：可解释报警页和神经网络结构页的默认 ARL₀ 按维数取（单变量 370、多变量 200）。"""

    def test_alarm_backend_default(self):
        from collections import OrderedDict
        from spc_lab.studio import analysis
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(11)
        X = rng.normal(size=(400, 3))
        X[300:, 0] += 3
        ds = STORE.add("ARL0 默认测试", OrderedDict([("a", X[:, 0]), ("b", X[:, 1]), ("c", X[:, 2])]), "simulated", {})
        mv = analysis.explain_alarm({"dataset": ds.id, "columns": ["a", "b", "c"], "ref_rows": 200})
        uv = analysis.explain_alarm({"dataset": ds.id, "columns": ["a"], "ref_rows": 200})
        self.assertAlmostEqual(mv["arl0"], 200)
        self.assertAlmostEqual(uv["arl0"], 370)
        given = analysis.explain_alarm({"dataset": ds.id, "columns": ["a", "b"], "ref_rows": 200, "arl0": 500})
        self.assertAlmostEqual(given["arl0"], 500)

    def test_front_end_defaults(self):
        from pathlib import Path
        st = Path(__file__).resolve().parents[1] / "spc_lab/studio/static"
        alarm = (st / "alarm.js").read_text("utf-8")
        self.assertIn("alDefaultArl0", alarm)
        self.assertNotIn('|| 370', alarm)
        self.assertIn('dataset.userSet', alarm)       # 用户改过就不再自动切换
        nn = (st / "nnarch.js").read_text("utf-8")
        self.assertNotIn('|| 200', nn)
        self.assertNotIn('nnNum("nnTarget", 200', nn)


class DelayColumnsAndInControlRow(unittest.TestCase):
    """F6 与第 6 条：CED 口径下 δ = 0 一行给在控 ARL₀；“中位数”分成延迟中位数（与 CED 同口径）和报警时刻中位数。"""

    def test_compare_delay_median(self):
        from spc_lab.studio import compare
        r = compare.simulation({"process": {"dim": 1}, "charts": [{"type": "shewhart"}],
                                "fault": {"type": "mean_shift", "tau": 100, "deltas": [3]}, "target_arl0": 370,
                                "n_cal": 300, "n_val": 300, "n_oc": 400, "seed": 2})
        o = r["results"][0]["oc"][0]
        self.assertLess(o["delay_median"], 5)          # 从故障起点算：δ = 3 时约 2
        self.assertGreaterEqual(o["median"], 99)       # 报警时刻中位数从第 1 点算
        self.assertLess(abs(o["delay_median"] - o["ced"]), 2)

    def test_sweep_in_control_row_and_exports(self):
        from spc_lab.studio import sweep
        s = sweep.sweep({"process": {"dim": 1}, "charts": [{"type": "shewhart"}], "fault": {"type": "mean_shift", "tau": 50},
                         "grid": {"deltas": [0, 3]}, "precision": "fast", "seed": 3})
        self.assertEqual(s["metric"], "ced")
        row0 = s["charts"][0]["rows"][0]
        tex = s["exports"]["latex"]
        line0 = [ln for ln in tex.splitlines() if ln.startswith("0.00 &")][0]
        self.assertIn(f"{row0['arl']:.1f}", line0)      # δ = 0 一行是复核的 ARL₀，不是 δ = 0 时的 CED
        self.assertIn("in-control ARL$_0$", tex)
        self.assertIn("ced_median", s["exports"]["csv"].splitlines()[0])
        self.assertLess(s["charts"][0]["rows"][1]["ced_median"], 5)

    def test_metrics_ced_median(self):
        from spc_lab.engine.metrics import RunLengths, summarize
        rl = RunLengths(np.array([5, 60, 61, 70, 1000]), np.array([True, True, True, True, False]), 1000, tau=60)
        s = summarize(rl)
        self.assertEqual(s["ced_median"], 6.5)          # 存活：60、61、70、1000 → 延迟 1、2、11、941，中位数 6.5

    def test_front_end_labels(self):
        from pathlib import Path
        st = Path(__file__).resolve().parents[1] / "spc_lab/studio/static"
        cmp = (st / "cmp.js").read_text("utf-8")
        self.assertIn("延迟中位数", cmp)
        self.assertIn("报警时刻中位数（从第 1 点算）", cmp)
        sw = (st / "sweep.js").read_text("utf-8")
        self.assertIn('const k0 = d === 0 ? "arl" : key', sw)


class FaultVariableNumbering(unittest.TestCase):
    """F7：故障“指定变量”只用“从 1 开始编号”，越界时报错写清编号范围。F8：交互作用阈值填 0 不被换成 0.25。"""

    def test_backend_message_and_catalog(self):
        from spc_lab.studio import api
        with self.assertRaises(api.InputError) as cm:
            api.parse_fault({"type": "mean_shift", "vars": [-1]}, 1.0, dim=3)
        self.assertIn("第 1–3 个变量", str(cm.exception))
        with self.assertRaises(api.InputError):
            api.parse_fault({"type": "mean_shift", "vars": [0.5]}, 1.0, dim=3)
        f = api.parse_fault({"type": "mean_shift", "vars": [2]}, 1.0, dim=3)
        self.assertEqual(tuple(f.vars), (2,))
        labels = [p.get("label_zh", "") for x in api.fault_catalog() for p in x.get("params", []) if p.get("key") == "vars"]
        self.assertTrue(labels)
        self.assertFalse(any("0 起算" in s for s in labels))

    def test_front_end(self):
        from pathlib import Path
        st = Path(__file__).resolve().parents[1] / "spc_lab/studio/static"
        sim = (st / "sim.js").read_text("utf-8")
        self.assertIn("从 1 开始编号", sim)
        self.assertNotIn("parseInt(x, 10) - 1", sim)       # 1.5 不再被截成 1
        msa = (st / "msa.js").read_text("utf-8")
        self.assertNotIn('+$("msaGint").value || 0.25', msa)


class IndividualsMissingValues(unittest.TestCase):
    """第 5 条：单值图默认在缺失处断开（不跨缺失求移动极差，判异规则的连续计数重新开始），并给出说明。"""

    def test_user_example(self):
        from spc_lab.stats import control as cc
        r = cc.individuals([1.2, 1.3, np.nan, 1.5])
        self.assertEqual(r["panels"][0]["x"], ["1", "2", "4"])          # 原标签保留
        self.assertAlmostEqual(r["estimates"]["mrbar"], 0.1)            # 以前跨缺失求 0.2，MR̄ = 0.15
        self.assertIsNone(r["panels"][1]["y"][2])                       # 跨缺失的移动极差不画
        self.assertEqual(r["missing"]["n"], 1)
        self.assertIn("已在缺失处断开", r["missing"]["note"]["zh"])
        self.assertEqual(r["panels"][0]["gaps"], [2])
        c = cc.individuals([1.2, 1.3, np.nan, 1.5], missing="connect")
        self.assertAlmostEqual(c["estimates"]["mrbar"], 0.15)
        self.assertIsNone(cc.individuals([1.2, 1.3, 1.5])["missing"])

    def test_run_counts_restart_after_gap(self):
        from spc_lab.stats import control as cc
        x = np.array([-1.0, 1.0] * 5 + [0.5] * 5 + [np.nan] + [0.5] * 4 + [-1.0, 1.0] * 5)
        brk = cc.individuals(x, "nelson", mu=0, sigma=1)
        con = cc.individuals(x, "nelson", mu=0, sigma=1, missing="connect")
        self.assertNotIn("2", brk["panels"][0]["violations"])           # 5 + 4 点隔着缺失，不算连续 9 点
        self.assertIn("2", con["panels"][0]["violations"])

    def test_nan_in_statistic_breaks_counts(self):
        from spc_lab.stats import control as cc
        y = np.array([0.5] * 5 + [np.nan] + [0.5] * 4)
        self.assertNotIn(2, cc.run_rules(y, np.zeros(10), np.ones(10), [2]))
        self.assertIn(2, cc.run_rules(np.full(10, 0.5), np.zeros(10), np.ones(10), [2]))

    def test_ewma_sigma_ignores_gap(self):
        from spc_lab.stats import control_ext as cx
        x = [1.0, 1.1, np.nan, 3.0, 3.1, 3.0]
        brk = cx.ewma_chart(x)
        con = cx.ewma_chart(x, missing="connect")
        self.assertLess(brk["estimates"]["sigma"], con["estimates"]["sigma"])
        self.assertEqual(brk["missing"]["n"], 1)

    def test_api_option(self):
        from collections import OrderedDict
        from spc_lab.studio import cc_api
        from spc_lab.studio.store import STORE
        ds = STORE.add("缺失值测试", OrderedDict([("y", np.array([1.2, 1.3, np.nan, 1.5, 1.4, 1.35]))]), "imported", {})
        r = cc_api.control_chart({"dataset": ds.id, "chart": "imr", "column": "y"})
        self.assertEqual(r["missing"]["mode"], "break")
        r2 = cc_api.control_chart({"dataset": ds.id, "chart": "imr", "column": "y", "missing": "connect"})
        self.assertEqual(r2["missing"]["mode"], "connect")


class PcaComponentsAndCounts(unittest.TestCase):
    """第 7 条：主成分被压到 p−1 个时如实报告；超限次数按参考段 / 监控段分别给出，参考段预计数用联合率。"""

    @classmethod
    def setUpClass(cls):
        from spc_lab.studio import samples
        from spc_lab.studio.store import STORE
        samples._labeled_mv()
        cls.ds = [x for x in STORE.list() if "三变量" in x["name"]][-1]["id"]

    def run_pca(self, **kw):
        from spc_lab.studio import analysis
        return analysis.multivariate({"dataset": self.ds, "columns": ["temperature", "pressure", "flow"], "method": "pca",
                                      "phase": "phase2", "ref_rows": 300, **kw})

    def test_cap_reported(self):
        for tgt in (0.85, 0.86):
            r = self.run_pca(var_target=tgt)
            self.assertEqual(r["k"], 2)
            self.assertTrue(r["k_capped"])
            self.assertFalse(r["target_met"])
            text = json_text(r["interpretation"]["zh"])
            self.assertIn(f"为保留 SPE 残差，主成分最多取 p−1 = 2 个；实际累计 {100 * r['achieved_var']:.2f}%，未达到目标 {100 * tgt:g}%", text)
        r = self.run_pca(var_target=0.6)
        self.assertFalse(r["k_capped"])
        self.assertTrue(r["target_met"])

    def test_counts_by_segment(self):
        r = self.run_pca(var_target=0.85)
        c = r["counts"]
        self.assertEqual(c["ref"]["rows"] + c["monitor"]["rows"], r["n"] - r["missing_rows"])
        for seg in ("ref", "monitor"):
            self.assertGreaterEqual(c[seg]["t2"] + c[seg]["spe"], c[seg]["joint"])
            self.assertGreaterEqual(c[seg]["joint"], max(c[seg]["t2"], c[seg]["spe"]))
        self.assertEqual(c["ref"]["t2"] + c["monitor"]["t2"], r["n_flag_t2"])
        self.assertEqual(c["monitor"]["joint"], r["n_flag_new"])
        self.assertAlmostEqual(r["expected_ref_joint"], 300 * (1 - (1 - 0.0027) ** 2), places=3)
        text = json_text(r["interpretation"]["zh"])
        self.assertIn("1 − (1 − α)²", text)
        self.assertIn("只作粗略对照", text)


class WesternElectricRule2(unittest.TestCase):
    """第 8 条：西方电气 4 条的规则 2 是连续 8 点（9 点是 Nelson 的写法）。"""

    def test_presets(self):
        from spc_lab.stats import control as cc
        from spc_lab.stats import runrules as RR
        x = np.array([1.0, -1.0] * 5 + [0.5] * 8 + [-1.0, 1.0] * 5)
        we = cc.individuals(x, "we", mu=0, sigma=1)["panels"][0]
        nel = cc.individuals(x, "nelson", mu=0, sigma=1)["panels"][0]
        self.assertEqual(we["violations"].get("2"), [17])
        self.assertNotIn("2", nel["violations"])
        self.assertIn("连续 8 点", json_text(we["tests_text"]))
        self.assertNotIn("rule_params", we)
        self.assertEqual(RR.in_control_arl([1, 2, 5, 6], RR.normalize_params(None, preset="we"))["arl"], 91.75)
        # 改成 9 点就不再是预设常数，按模拟给出（约 109）
        a9 = RR.in_control_arl([1, 2, 5, 6], RR.normalize_params({2: {"n": 9}}, preset="we"), reps=4000)
        self.assertEqual(a9["method"], "simulation")
        self.assertIn("西方电气", RR.preset_note("we"))
        self.assertIn("8 点", RR.preset_note("we"))

    def test_front_end(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parents[1] / "spc_lab/studio/static/cc.js").read_text("utf-8")
        self.assertIn("RULE_PRESET_PARAMS = { we: { 2: { n: 8 } } }", js)


class ShaftSpecLimitsConsistent(unittest.TestCase):
    """第 9 条：轴径示例的规格限在数据说明、教程、一键流程、讲解里一致（9.95 / 10.05）。"""

    def test_same_everywhere(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / "spc_lab" / "studio"
        files = [root / "samples.py", root / "__main__.py"] + [root / "static" / f for f in ("help.js", "flow.js", "explainers.js")]
        for f in files:
            txt = f.read_text("utf-8")
            self.assertNotIn("9.96", txt, f.name)
            self.assertNotIn("10.04", txt, f.name)
        self.assertIn("9.95", (root / "samples.py").read_text("utf-8"))
        self.assertIn("9.95", (root / "static" / "help.js").read_text("utf-8"))


class NaNStatistics(unittest.TestCase):
    """第 10 条：统计量出现 NaN 时明确报错，不再当成“没报警”记为截尾。"""

    def test_simulation_raises(self):
        from unittest import mock
        from spc_lab.engine import charts as CH
        from spc_lab.engine.simulate import NaNStatisticError, calibrate_h
        orig = CH.ChartState.update

        def bad(self, x, t):
            s = orig(self, x, t)
            if t == 5:
                s = s.copy()
                s[0] = np.nan
            return s
        with mock.patch.object(CH.ChartState, "update", bad):
            with self.assertRaises(NaNStatisticError) as cm:
                simulate_run_lengths(ProcessSpec(), ChartSpec(type="ewma", lam=0.1), 3.0, 50, 100, make_rng(1, 1))
            self.assertIn("NaN", str(cm.exception))
            with self.assertRaises(ValueError):
                calibrate_h(ProcessSpec(), ChartSpec(type="ewma", lam=0.2), 50.0, 100, 500, 99, 7)

    def test_infinite_counts_as_alarm(self):
        from spc_lab.engine.simulate import check_stat
        check_stat(np.array([np.inf, 1.0]), "x", 1)      # +∞ 不报错（视为超出控制限）


class EstimatedModeDisplay(unittest.TestCase):
    """第 11 条：估计参数模式的设置行按实际途径显示；AARL 调整后的 AARL₀ 标明按构造等于目标。"""

    def test_route_returned_and_labelled(self):
        from pathlib import Path
        from spc_lab.engine import estimated
        st = estimated.parse_settings({"m": 50, "n": 1, "sigma_est": "mr", "limits": "aarl"}, 1)
        st.update(reps=40)
        out = estimated.evaluate(ProcessSpec(), [ChartSpec(type="shewhart")], [1.0], 370.0, st, 3, "fast")
        r = out["results"][0]
        self.assertEqual(r["route"], "exact")
        # 2026-12-22（复核 M2）：Shewhart 的调整限改用 20000 份第一阶段样本求出，表中 40 份样本上的 AARL₀
        # 不再按构造等于目标；改看用全新样本做的独立验证
        self.assertEqual(r.get("fit_reps"), 20000)
        v = r["validation"]
        self.assertLess(abs(v["aarl"] - 370.0), max(0.05 * 370.0, 3 * v["aarl_se"]))
        js = (Path(__file__).resolve().parents[1] / "spc_lab/studio/static/sim.js").read_text("utf-8")
        self.assertNotIn("条第二阶段路径（模拟途径）·", js)
        self.assertIn("（调整后，按构造等于目标，不是独立验证）", js)
        self.assertIn('routeName = { exact: "精确途径", stack: "模拟途径", loop: "逐份循环" }', js)


def json_text(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
