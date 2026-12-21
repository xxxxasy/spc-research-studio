"""第 4 批（用户手工测试 12 月 21 日）统计与解读修正 S1–S15 的回归测试。"""
import os
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab import stats
from spc_lab.stats import hypothesis as H
from spc_lab.stats.dist import binom_pmf
from spc_lab.studio import analysis, cc_api, interpret, quality_interpret
from spc_lab.studio.store import STORE

STATIC = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")


def _js(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def _shaft_values():
    """内置示例“轴径，25 组 × 5 件”（samples._shaft 的同一组数）。"""
    rng = np.random.default_rng(20261213)
    sub = np.repeat(np.arange(1, 26), 5).astype(float)
    x = np.round(10.0 + np.where(sub > 18, 0.012, 0.0) + rng.normal(0, 0.012, 125), 4)
    return x, sub


def _shaft():
    x, sub = _shaft_values()
    return STORE.add("轴径", OrderedDict([("diameter", x), ("subgroup", sub)]), "simulated").id


def _cc(**req):
    return cc_api.control_chart(req)


def _text(t, lang="zh"):
    d = t[lang]
    out = [d["headline"]]
    for k in ("findings", "cautions", "next"):
        out += d[k]
    out += [c[1] for c in d.get("checks", [])]
    return "\n".join(out)


def _hyp(res, tid):
    res = dict(res)
    res["input"] = {"test": tid}
    return interpret.hypothesis(res)


class S1Proportions(unittest.TestCase):
    def test_zero_events_interval_not_collapsed(self):
        r = stats.prop_two(0, 10, 0, 20)
        lo, hi = r["ci"]
        # Newcombe 方法 10：Wilson(0/10) 上限 0.2775，Wilson(0/20) 上限 0.1611
        self.assertAlmostEqual(lo, -0.161125, delta=1e-5)
        self.assertAlmostEqual(hi, 0.277533, delta=1e-5)
        self.assertEqual(r["ci_method"], "Newcombe 混合得分区间")
        self.assertEqual(r["primary"], "fisher")
        self.assertEqual(r["p"], r["fisher_p"])
        txt = _text(_hyp(r, "prop_two"))
        self.assertIn("Fisher", txt)
        self.assertIn("Newcombe", txt)

    def test_newcombe_reference_values(self):
        # Newcombe (1998) 表 II 例 (a)：56/70 − 48/80，95% 区间 0.0524 到 0.3339
        lo, hi = H.newcombe_ci(56, 70, 48, 80)
        self.assertAlmostEqual(lo, 0.0524, delta=5e-4)
        self.assertAlmostEqual(hi, 0.3339, delta=5e-4)
        # 例 (h)：10/10 − 0/10 → 0.6075 到 1
        lo, hi = H.newcombe_ci(10, 10, 0, 10)
        self.assertAlmostEqual(lo, 0.6075, delta=5e-4)
        self.assertAlmostEqual(hi, 1.0, delta=1e-9)

    def test_boundaries_and_one_sided(self):
        for k1, n1, k2, n2 in ((0, 10, 0, 20), (10, 10, 20, 20), (0, 5, 5, 5), (5, 5, 0, 5), (1, 3, 2, 4)):
            for alt in ("two-sided", "greater", "less"):
                ci = H.newcombe_ci(k1, n1, k2, n2, 0.95, alt)
                vals = [v for v in ci if v is not None]
                self.assertTrue(all(-1 <= v <= 1 for v in vals))
                if alt == "two-sided":
                    self.assertLess(ci[0], ci[1])
                elif alt == "greater":
                    self.assertIsNone(ci[1])
                else:
                    self.assertIsNone(ci[0])
        r = stats.prop_two(0, 10, 0, 20, "less")
        self.assertEqual(r["param_range"], [-1, 1])
        txt = _text(_hyp(r, "prop_two"))
        self.assertIn("下限为 -1", txt)
        self.assertNotIn("负无穷", txt)

    def test_large_counts_keep_z_primary(self):
        r = stats.prop_two(40, 100, 25, 100)
        self.assertEqual(r["primary"], "z")
        self.assertEqual(r["p"], r["z_p"])

    def test_one_proportion_one_sided_display(self):
        r = stats.prop_one(0, 125, 0.1, "less")
        self.assertIsNone(r["ci"][0])
        self.assertAlmostEqual(r["ci"][1], 0.0237, delta=1e-4)
        self.assertEqual(r["param_range"], [0, 1])
        txt = _text(_hyp(r, "prop_one"))
        self.assertIn("下限为 0", txt)
        self.assertNotIn("负无穷", txt)
        # 正态近似法在 0 事件时也不塌缩（Wilson）
        ci = stats.prop_one(0, 10, 0.5, method="normal")["ci"]
        self.assertEqual(ci[0], 0.0)
        self.assertGreater(ci[1], 0.25)
        js = _js("analysis.js")
        self.assertIn("param_range", js)
        self.assertIn("单侧上限", js)

    def test_newcombe_exact_coverage_small_samples(self):
        """穷举二项分布算出的真实覆盖率（不是模拟），小样本也接近名义 95%。"""
        for n1, n2, p1, p2 in ((10, 20, .1, .1), (10, 10, .3, .1), (15, 25, .5, .4), (20, 20, .05, .2), (8, 12, .2, .5)):
            cov = 0.0
            for k1 in range(n1 + 1):
                for k2 in range(n2 + 1):
                    lo, hi = H.newcombe_ci(k1, n1, k2, n2)
                    if lo <= p1 - p2 <= hi:
                        cov += binom_pmf(k1, n1, p1) * binom_pmf(k2, n2, p2)
            self.assertGreaterEqual(cov, 0.93, (n1, n2, p1, p2))

    def test_newcombe_one_sided_coverage_simulation(self):
        rng = np.random.default_rng(20261221)
        for n1, n2, p1, p2 in ((12, 18, .15, .1), (25, 15, .4, .3)):
            k1s, k2s = rng.binomial(n1, p1, 2000), rng.binomial(n2, p2, 2000)
            hit_up = np.mean([H.newcombe_ci(a, n1, b, n2, 0.95, "less")[1] >= p1 - p2 for a, b in zip(k1s, k2s)])
            hit_lo = np.mean([H.newcombe_ci(a, n1, b, n2, 0.95, "greater")[0] <= p1 - p2 for a, b in zip(k1s, k2s)])
            self.assertGreaterEqual(hit_up, 0.93)
            self.assertGreaterEqual(hit_lo, 0.93)



class S2GChart(unittest.TestCase):
    def test_stamps_converted_to_non_events_between(self):
        pos = np.cumsum([1, 3, 1, 5, 2, 8, 1, 1, 4, 6, 2, 3, 9, 1, 2, 5, 3, 7, 2, 1., 4, 2, 6, 1, 3])
        i = STORE.add("g", OrderedDict([("pos", pos)]), "simulated").id
        r = _cc(dataset=i, chart="g", column="pos", event_input="stamps")
        y = [v for v in r["panels"][0]["y"] if v is not None]
        self.assertEqual(y[:4], [2.0, 0.0, 4.0, 1.0])          # 相邻序号差 − 1
        gbar = float(np.mean(np.diff(pos) - 1))
        self.assertAlmostEqual(r["estimates"]["gbar"], gbar, places=4)
        p = 1 / (gbar + 1)
        self.assertAlmostEqual(r["estimates"]["center"], np.log(0.5) / np.log(1 - p) - 1, places=3)
        self.assertEqual(r["estimates"]["convention"], "non_events_between")
        self.assertIn("没有发生事件的机会数", _text(r["interpretation"]))

    def test_consecutive_positions_degenerate_with_clear_message(self):
        i = STORE.add("g1", OrderedDict([("pos", np.arange(1., 26))]), "simulated").id
        with self.assertRaises(Exception) as cm:
            _cc(dataset=i, chart="g", column="pos", event_input="stamps")
        self.assertIn("退化", str(cm.exception))

    def test_frequent_events_centre_zero_explained(self):
        from spc_lab.stats import control_ext as cx
        r = cx.g_chart(np.r_[np.zeros(20), [1, 1, 0, 2]])
        self.assertEqual(r["panels"][0]["cl"][0], 0.0)
        self.assertTrue(any("中位数（中心线）是 0" in t for t in r["estimates"]["notes"]))


class S3TChart(unittest.TestCase):
    def test_constant_gaps_caution(self):
        i = STORE.add("t", OrderedDict([("gap", np.full(20, 5.0))]), "simulated").id
        r = _cc(dataset=i, chart="t", column="gap", t_dist="exponential")
        self.assertIn("分布拟合可能不合适", _text(r["interpretation"]))
        with self.assertRaises(Exception) as cm:
            _cc(dataset=i, chart="t", column="gap", t_dist="weibull")
        self.assertIn("分布拟合可能不合适", str(cm.exception))


class S4ThreeWay(unittest.TestCase):
    def test_mr_of_means_not_called_within_spread(self):
        r = _cc(dataset=_shaft(), chart="imr_r", column="diameter", by="subgroup", phase1=15, rules="we")
        keys = {p["key"]: p for p in r["panels"]}
        self.assertTrue(keys["MR"]["n_flagged"] and not keys["R"]["n_flagged"])
        t = _text(r["interpretation"])
        self.assertNotIn("组内波动本身不稳定", t)
        self.assertNotIn("离散程度图（R 或 S）有异常", t)
        self.assertIn("组间（子组与子组之间）的波动不稳定", t)

    def test_within_signal_mapped_for_xbar_r(self):
        x, sub = _shaft_values()
        x = x.copy()
        x[sub == 10] = x[sub == 10] + np.array([-0.08, 0, 0, 0, 0.08])       # 第 10 组组内极差很大
        i = STORE.add("轴径R", OrderedDict([("diameter", x), ("subgroup", sub)]), "simulated").id
        r = _cc(dataset=i, chart="xbar_r", column="diameter", by="subgroup", rules="we")
        self.assertIn("组内极差图有信号", _text(r["interpretation"]))


class S5Sixpack(unittest.TestCase):
    def test_run_rules_reported_like_control_chart_page(self):
        x, sub = _shaft_values()
        from spc_lab.stats.capability_ext import sixpack
        r = sixpack(x, 9.95, 10.05, groups=sub)
        pts = sorted({i + 1 for ii in r["charts"]["top"]["rule_flags"].values() for i in ii})
        self.assertEqual(pts, [20, 22])
        t = quality_interpret.sixpack(r)
        txt = _text(t)
        self.assertIn("只查超出控制限，即规则 1", txt)
        self.assertIn("第 20、22", txt)
        self.assertNotIn("没有发现明显不稳定", txt)


class S6Rational(unittest.TestCase):
    def test_headline_and_autocorrelation_bias(self):
        from spc_lab.stats.capability_ext import rational_subgroups, within_lag1_test
        x, sub = _shaft_values()
        r = rational_subgroups(x, sub)
        self.assertAlmostEqual(r["anova"]["F"], 1.472, delta=1e-3)
        self.assertAlmostEqual(r["anova"]["p"], 0.0952, delta=1e-3)
        self.assertAlmostEqual(r["within_lag1"], -0.33, delta=5e-3)
        wl = r["within_lag1_test"]
        self.assertAlmostEqual(wl["expected_independent"], -0.2, delta=1e-9)     # 独立时 E[r₁] = −1/n（n = 5）
        self.assertGreater(wl["p"], 0.05)
        t = quality_interpret.rational(r)
        txt = _text(t)
        self.assertIn("没有检出子组间的异常波动", txt)
        self.assertIn("不能证明", txt)
        self.assertNotIn("子组划分看起来合理", txt)
        self.assertNotIn("低估", txt)                  # 不显著时不提组内自相关
        # 独立数据的置换分布：r₁ 的均值接近 −1/n
        rng = np.random.default_rng(5)
        subs = [rng.normal(size=5) for _ in range(400)]
        self.assertAlmostEqual(within_lag1_test(subs, n_perm=200)["r1"], -0.2, delta=0.04)

    def test_direction_of_bias(self):
        from spc_lab.stats.capability_ext import rational_subgroups
        rng = np.random.default_rng(11)
        alt = np.array([1, -1, 1, -1, 1, -1]) * 1.0                 # 组内高低交替：负相关 → s² 偏大
        x = np.concatenate([10 + alt * 0.5 + rng.normal(0, 0.1, 6) for _ in range(25)])
        sub = np.repeat(np.arange(25), 6)
        r = rational_subgroups(x, sub)
        txt = _text(quality_interpret.rational(r))
        self.assertIn("负相关", txt)
        self.assertIn("高估", txt)


class S7PartialSubgroup(unittest.TestCase):
    def test_single_value_subgroup_gap_and_n1_limits(self):
        r = _cc(dataset=_shaft(), chart="xbar_s", column="diameter", size=4, partial="include", phase1=15, rules="we")
        xb, s = r["panels"]
        self.assertAlmostEqual(xb["y"][-1], 9.9941, places=4)
        self.assertAlmostEqual(xb["cl"][-1], 10.0036, places=4)
        self.assertAlmostEqual(xb["ucl"][-1], 10.0447, places=4)
        self.assertAlmostEqual(xb["ucl"][-1] - xb["cl"][-1], 3 * r["estimates"]["sigma"], places=4)   # n = 1
        self.assertIsNone(s["y"][-1])
        self.assertEqual(s["not_computable"], ["32"])
        txt = _text(r["interpretation"])
        self.assertIn("可评估的 31 个子组", txt)
        self.assertIn("均值图按 n = 1 画", txt)


class S8NP(unittest.TestCase):
    def test_np_centre_labels(self):
        d = np.array([16, 14, 18, 15, 17, 13, 16, 19, 14, 15, 16, 17, 15, 18, 14.])
        i = STORE.add("np", OrderedDict([("d", d)]), "simulated").id
        r = _cc(dataset=i, chart="np", column="d", size=100)
        e = r["estimates"]
        self.assertAlmostEqual(e["np_center"], 100 * e["center"], places=3)
        self.assertAlmostEqual(r["panels"][0]["cl"][0], e["np_center"], places=3)
        self.assertIn("估计不合格品率 p̄", e["center_label"])
        txt = _text(r["interpretation"])
        self.assertIn("NP 图中心线 n·p̄", txt)
        self.assertIn("NP 图中心线 n·p̄", _js("cc.js"))


class S9Excluded(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        d = rng.binomial(100, 0.15, 25).astype(float)
        d[2], d[23] = 40, 35
        self.d = d
        self.ds = STORE.add("laney", OrderedDict([("d", d)]), "simulated").id

    def test_excluded_point_not_counted_or_recommended(self):
        r = _cc(dataset=self.ds, chart="laney_p", column="d", size=100, exclude="3")
        t = r["interpretation"]
        self.assertIn("共有 1 处超出控制限", t["zh"]["headline"])
        txt = _text(t)
        self.assertIn("已剔除的第 3 点仍触发规则", txt)
        self.assertIn("未剔除的 24 个", txt)
        self.assertNotIn("第 3、24", txt)

    def test_laney_sigma_z_skips_excluded_moving_ranges(self):
        r = _cc(dataset=self.ds, chart="laney_p", column="d", size=100, exclude="3")
        keep = np.ones(25, bool)
        keep[2] = False
        pbar = self.d[keep].sum() / (100 * keep.sum())
        z = (self.d / 100 - pbar) / np.sqrt(pbar * (1 - pbar) / 100)
        mr = [abs(z[i + 1] - z[i]) for i in range(24) if keep[i] and keep[i + 1]]
        self.assertAlmostEqual(r["estimates"]["sigma_z"], np.mean(mr) / 1.128379, places=3)


class S10Nonparametric(unittest.TestCase):
    def test_given_target_has_no_phase_one(self):
        r = _cc(dataset=_shaft(), chart="np_sign", column="diameter", by="subgroup", phase1=15, theta0=0)
        self.assertIsNone(r["estimates"]["phase1"])
        self.assertEqual(r["phase1_ignored"], 15)
        self.assertEqual(r["params_given"], "all")
        self.assertAlmostEqual(r["estimates"]["alpha_actual"], 0.0625)
        self.assertAlmostEqual(r["estimates"]["arl0"], 16.0)
        txt = _text(r["interpretation"])
        self.assertNotIn("第一阶段）", txt)
        self.assertNotIn("含异常点的全部数据估计", txt)
        self.assertIn("没有第一阶段", txt)

    def test_estimated_target_actual_rate(self):
        r = _cc(dataset=_shaft(), chart="np_sign", column="diameter", by="subgroup", phase1=15)
        e = r["estimates"]
        self.assertAlmostEqual(e["theta0"], 10.0036, places=4)
        self.assertAlmostEqual(e["alpha_actual"], 0.0675, places=4)     # 两组各有一个值等于估计中位数：n_eff = 4
        self.assertTrue(e["alpha_actual_varies"])
        self.assertIsNone(e["arl0"])
        self.assertIsNotNone(e["arl0_sequence"])

    def test_wilcoxon_zero_difference(self):
        i = STORE.add("t", OrderedDict([("时间", np.array([1., 2, 3, 4]))]), "simulated").id
        r = _cc(dataset=i, chart="np_wilcoxon", column="时间", size=2, theta0=2.5)
        self.assertEqual(r["panels"][0]["y"], [-3.0, 3.0])
        self.assertAlmostEqual(r["estimates"]["alpha_actual"], 0.5)
        self.assertAlmostEqual(r["estimates"]["arl0"], 2.0)
        r = _cc(dataset=i, chart="np_wilcoxon", column="时间", size=2, theta0=2)
        e = r["estimates"]
        self.assertEqual(e["n_eff"], [1, 2])
        self.assertEqual(e["not_evaluated"], ["1"])          # n_eff = 1 的子组误报率为 1，不判异
        self.assertIsNone(r["panels"][0]["ucl"][0])
        txt = _text(r["interpretation"])
        self.assertIn("对称", txt)
        self.assertIn("独立", txt)
        self.assertIn("没有判异", txt)

    def test_arl_cycle(self):
        from spc_lab.stats.control_ext import _arl_cycle
        self.assertAlmostEqual(_arl_cycle([0.5]), 2.0)
        self.assertAlmostEqual(_arl_cycle([1.0, 0.5]), 1.0)
        self.assertAlmostEqual(_arl_cycle([0.5, 1.0]), 1.5)

    def test_partial_given_says_estimated(self):
        r = _cc(dataset=_shaft(), chart="xbar_r", column="diameter", by="subgroup", phase1=15, limits_from="known", mu=10)
        self.assertEqual(r["params_given"], "partial")
        txt = _text(r["interpretation"])
        self.assertIn("其余参数仍从前 15 个子组", txt)
        self.assertNotIn("整张图都是第二阶段", txt)


class S11ML(unittest.TestCase):
    def test_default_example_runs_with_adjusted_holdout(self):
        from spc_lab.studio import ml_api
        r = ml_api.ml_monitor({"dataset": _shaft(), "columns": ["diameter"], "method": "isolation_forest",
                               "holdout": 0.3, "n_paths": 300})
        self.assertEqual((r["n_train"], r["n_hold"]), (42, 20))
        self.assertTrue(any("自动调整" in t for t in r["notes"]))
        self.assertTrue(r["calibration"]["arl0_by_construction"])
        js = _js("mlcc.js")
        self.assertIn("按构造等于目标，未估计不确定性", js)
        self.assertIn("不含尾部模型与 h 选择的不确定性", js)


class S12Contributions(unittest.TestCase):
    def test_additive_model_contributions_sum_to_score(self):
        from spc_lab.studio import ml_api
        rng = np.random.default_rng(0)
        n = 200
        a = rng.normal(size=n)
        X = np.column_stack([a, 0.8 * a + 0.6 * rng.normal(size=n), rng.normal(size=n)])
        X[150:, 1] += 3
        i = STORE.add("mv", OrderedDict([("温度", X[:, 0]), ("压力", X[:, 1]), ("流量", X[:, 2])]), "simulated").id
        r = ml_api.ml_monitor({"dataset": i, "columns": ["温度", "压力", "流量"], "method": "attn_pred", "phase1": 120,
                               "holdout": 0.3, "params": {"epochs": 100}, "target_arl0": 50, "n_paths": 300})
        self.assertTrue(r["contrib"])
        c = r["contrib"][0]
        self.assertEqual(c["kind"], "additive")
        self.assertAlmostEqual(sum(c["values"]), c["score"], delta=1e-3 * max(1.0, abs(c["score"])))
        self.assertTrue(all(v >= 0 for v in c["values"]))
        self.assertIn("替换效应", _js("mlcc.js"))


class S13TestOutputs(unittest.TestCase):
    def setUp(self):
        self.ds = STORE.add("t", OrderedDict([("时间", np.array([1., 2, 3, 4])),
                                              ("测量", np.array([1.2, 1.3, np.nan, 1.5]))]), "simulated").id

    def run_test(self, **req):
        req["dataset"] = self.ds
        return analysis.hypothesis_test(req)

    def test_missing_and_effective_n_reported(self):
        r = self.run_test(test="var_one", column="测量", sigma0=0.1)
        self.assertIn("「测量」缺失 1 个、有效 3 个", _text(r["interpretation"]))
        r = self.run_test(test="t_paired", column="时间", column2="测量")
        txt = _text(r["interpretation"])
        self.assertIn("按行配对", txt)
        self.assertIn("有效 3 对", txt)
        self.assertIn("差值", txt)
        self.assertIn("几乎没有检验力", txt)

    def test_nonparametric_estimates_labelled(self):
        w = self.run_test(test="wilcoxon", column="时间", column2="测量")
        self.assertAlmostEqual(w["estimate"], 0.925)
        self.assertIn("Hodges–Lehmann 伪中位数", w["estimate_label"])
        self.assertIn("对称", w["hypothesis"])
        self.assertNotIn("中位数 =", w["hypothesis"])
        mw = self.run_test(test="mann_whitney", column="时间", column2="测量")
        self.assertAlmostEqual(mw["estimate"], 1.15)
        self.assertIn("两样本位移", mw["estimate_label"])
        self.assertIn("位置相同", mw["hypothesis"])

    def test_sign_test_no_finite_ci(self):
        r = self.run_test(test="sign", column="时间", m0=2)
        self.assertEqual((r["n_total"], r["n"]), (4, 3))
        self.assertAlmostEqual(r["ci_max_conf"], 0.875)
        txt = _text(r["interpretation"])
        self.assertIn("87.5%", txt)
        self.assertIn("原始 4 个值", txt)
        self.assertTrue(any("87.5" in n for n in r["notes"]))

    def test_variance_and_anova_wording(self):
        r = self.run_test(test="var_two", column="时间", column2="测量")
        txt = _text(r["interpretation"]) + "".join(r["notes"])
        self.assertNotIn("为准", txt)
        self.assertIn("基于中位数的 Levene", txt)
        a = analysis.hypothesis_test({"test": "anova", "dataset": _shaft(), "column": "diameter", "by": "subgroup"})
        txt = _text(a["interpretation"])
        self.assertNotIn("确认各组方差相近", txt)
        self.assertIn("不能证明方差相等", txt)


class S14LabelColumns(unittest.TestCase):
    def test_causal_label_blanks_not_missing(self):
        from spc_lab.studio import causal_api
        from spc_lab.studio.datapreview import data_profile
        r = causal_api.causal_simulate({"text": "x1 = e1\nx2 = 0.8*x1 + e2", "n": 300, "seed": 1,
                                        "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 150}})
        ds = STORE.get(r["dataset"]["id"])
        self.assertEqual(int(np.sum(ds.numeric("fault") == 0)), 149)        # τ = 150、t 从 1 数：前 149 行无故障
        summ = {s["name"]: s for s in ds.summary()}
        for c in ("fault_type", "root_cause", "affected"):
            self.assertEqual(summ[c]["missing"], 0)
            self.assertEqual(summ[c]["role"], "label")
            self.assertEqual(summ[c]["not_applicable"], 149)
        prof = {p["name"]: p for p in data_profile({"dataset": ds.id})["columns"]}
        self.assertEqual(prof["root_cause"]["missing"], 0)
        self.assertEqual(ds.text("root_cause")[0], "")      # 不填补、不删除


class S15WelchCheck(unittest.TestCase):
    def test_user_example(self):
        a = stats.t_two([1, 2, 3, 4], [1.2, 1.3, 1.5])
        b = stats.t_two([1, 2, 3, 4], [1.2, 1.3, 1.5], equal_var=True)
        # 独立核对：t 分布密度数值积分得到 p = 0.167959（Welch，df 3.1114）、0.188876（合并，df 5）
        self.assertAlmostEqual(a["statistic"]["value"], 1.7908, delta=1e-4)
        self.assertAlmostEqual(a["df"], 3.1114, places=3)
        self.assertAlmostEqual(a["p"], 0.167959, places=5)
        self.assertAlmostEqual(b["statistic"]["value"], 1.5204, delta=1e-4)
        self.assertAlmostEqual(b["p"], 0.188876, places=5)


if __name__ == "__main__":
    unittest.main()
