"""2026-12-22 系统复查·结果与措辞核查第 1–33 条（控制图页、假设检验、正态性/能力/容差、多元与测量）的回归测试。
例子取自复查人的脚本（/tmp/review-wording/t1–t23），数据用内置示例或同样构造的小样本。"""
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.stats import hypothesis as H
from spc_lab.studio import analysis, cc_api, quality_api, samples
from spc_lab.studio.store import STORE

SHAFT = "示例（模拟）：轴径，25 组 × 5 件"
SHIFT = "示例（模拟）：均值偏移 1σ，从第 101 点开始"
MV3 = "示例（模拟）：三变量过程，带故障标签"
GAGE = "示例（模拟）：量具 R&R，10 零件 × 3 人 × 3 次"
LITHO = "内置：光刻线宽（NIST 实测）"


def _sample(name):
    samples.load_examples(include_hidden=True, only=[name])
    for d in STORE.list():
        if d["name"] == name:
            return d["id"]
    raise KeyError(name)


def _add(cols, name="测试"):
    return STORE.add(name, OrderedDict((k, np.asarray(v, float) if not isinstance(v[0], str) else list(v))
                                       for k, v in cols.items()), "imported").id


def _text(t, lang="zh"):
    d = t[lang]
    out = [d["headline"]] + d["findings"] + d["cautions"] + d["next"] + [c[1] for c in d["checks"]]
    return "\n".join(out)


def _chart(**req):
    return cc_api.control_chart(req)


def _test(**req):
    return analysis.hypothesis_test(req)


# ====================================================================== 一、质量控制图页
class ControlChartPage(unittest.TestCase):
    def test_01_zmr_computes(self):
        out = _chart(dataset=_sample(GAGE), chart="zmr", column="measurement", by="part")
        self.assertEqual([p["key"] for p in out["panels"]], ["Z", "MR"])
        self.assertIn("中心线 0", _text(out["interpretation"]))

    def test_02_dispersion_rule_meaning(self):
        # 光刻线宽按 cassette 分组的 X̄-S 图：S 图规则 2 不再说“均值偏移”
        out = _chart(dataset=_sample(LITHO), chart="xbar_s", column="linewidth", by="cassette")
        s_find = [f for f in out["interpretation"]["zh"]["findings"] if f.startswith("子组标准差图 规则")]
        self.assertTrue(s_find)
        self.assertTrue(all("均值" not in f for f in s_find), s_find)
        self.assertTrue(any("组内波动" in f for f in s_find))
        en = [f for f in out["interpretation"]["en"]["findings"] if "rule" in f and "SD" in f]
        self.assertTrue(all("mean has" not in f for f in en))

    def test_03_g_t_probability_rule1(self):
        rng = np.random.default_rng(1)
        d = _add({"gap": list(rng.geometric(0.05, 30) - 1.0), "tbe": list(rng.exponential(10, 30))})
        for chart, col in (("g", "gap"), ("t", "tbe")):
            t = _chart(dataset=d, chart=chart, column=col)["interpretation"]
            txt = _text(t)
            self.assertIn("超出概率控制限", txt)
            self.assertNotIn("3σ 控制限外", txt)

    def test_04_mr_and_cusum_centre_lines(self):
        d = _sample(SHIFT)
        t = _chart(dataset=d, chart="mr", column="x")["interpretation"]
        self.assertTrue(any("中心线 MR̄ = 1.1679" in c[1] for c in t["zh"]["checks"]))
        t = _chart(dataset=d, chart="cusum", column="x")["interpretation"]
        chk = "\n".join(c[1] for c in t["zh"]["checks"])
        self.assertIn("目标值 μ₀ = 0.451", chk)
        self.assertIn("中心线为 0", chk)
        self.assertNotIn("中心线 0.451", chk)

    def test_05_cusum_units_and_segments(self):
        t = _chart(dataset=_sample(SHIFT), chart="cusum", column="x")["interpretation"]
        txt = _text(t)
        self.assertNotIn("sigma_{\\bar{x}}$ 单位", txt)
        self.assertIn("以 σ 为单位", txt)
        self.assertIn("K = 0.5175", txt)
        self.assertIn("首次报警", t["zh"]["headline"])
        self.assertIn("段连续高于 H", t["zh"]["headline"])
        self.assertNotIn("71 处超出控制限", t["zh"]["headline"])
        sub = _chart(dataset=_sample(SHAFT), chart="cusum", column="diameter", by="subgroup")["interpretation"]
        self.assertIn("σ/√n", _text(sub))

    def test_06_imr_r_sigma_names(self):
        t = _chart(dataset=_sample(SHAFT), chart="imr_r", column="diameter", by="subgroup")["interpretation"]
        chk = "\n".join(c[1] for c in t["zh"]["checks"])
        self.assertIn("子组均值图：", chk)
        self.assertNotIn("组间/组内合成）", chk)
        self.assertTrue(any("组间波动可以忽略" in f for f in t["zh"]["findings"]))

    def test_07_t2_contributions_not_percent(self):
        t = _chart(dataset=_sample(MV3), chart="t2", columns=["temperature", "pressure", "flow"], size=5)["interpretation"]
        f = [x for x in t["zh"]["findings"] if x.startswith("子组 64 ")]
        self.assertTrue(f)
        self.assertNotIn("%", f[0])
        self.assertIn("贡献项", f[0])
        self.assertTrue(any("可以为负" in c for c in t["zh"]["cautions"]))

    def test_08_no_signal_is_not_proof(self):
        # 离散度不变、没有超限的数据（g2-01 修正 |S| 限之后，MV3 上按 3σ 近似会有几次误报，另用一份没有信号的数据）
        X = np.random.default_rng(3).normal(size=(100, 3))
        dv = _add({"a": list(X[:, 0]), "b": list(X[:, 1]), "c": list(X[:, 2])})
        t = _chart(dataset=dv, chart="gv", columns=["a", "b", "c"], size=5)["interpretation"]
        self.assertNotIn("统计受控状态", t["zh"]["headline"])
        self.assertIn("离散度没有失控信号", t["zh"]["headline"])
        rng = np.random.default_rng(1)
        d = _add({"def": list(rng.binomial(50, 0.1, 30) * 1.0)})
        t = _chart(dataset=d, chart="p", column="def", size=50)["interpretation"]
        self.assertIn("不能证明过程受控", t["zh"]["headline"])

    def test_09_pareto_blank_rows(self):
        t = _chart(dataset=_sample(MV3), chart="pareto", column="cause")["interpretation"]
        self.assertTrue(any("1040 行类别为空" in c[1] for c in t["zh"]["checks"]))
        self.assertNotIn("应优先处理", t["zh"]["headline"])

    def test_10_11_subgroup_unit_and_lag1(self):
        t = _chart(dataset=_sample(SHAFT), chart="xbar_r", column="diameter", by="subgroup")["interpretation"]
        txt = _text(t)
        self.assertIn("个子组误报一次", txt)
        self.assertIn("子组均值的一阶自相关", txt)
        t = _chart(dataset=_sample(SHAFT), chart="xbar_s", column="diameter", by="subgroup", phase1=15)["interpretation"]
        txt = _text(t)
        self.assertNotIn("其中子组有", txt)
        self.assertNotIn("其中点有", txt)

    def test_12_partial_wording(self):
        d = _add({"x": list(np.random.default_rng(2).normal(10, 1, 32))})
        out = _chart(dataset=d, chart="xbar_r", column="x", size=3, partial="drop")
        self.assertTrue(any("只丢弃只有 1 个值的子组" in c for c in out["interpretation"]["zh"]["cautions"]))

    def test_13_wilcoxon_zero_vs_tie_and_gv_caution(self):
        t = _chart(dataset=_sample(SHAFT), chart="np_wilcoxon", column="diameter", by="subgroup")["interpretation"]
        c = "\n".join(t["zh"]["cautions"])
        self.assertIn("零差", c)
        self.assertIn("本次 2 个", c)
        self.assertIn("本次没有平局", c)
        t = _chart(dataset=_sample(MV3), chart="gv", columns=["temperature", "pressure", "flow"], size=5)["interpretation"]
        self.assertFalse(any("T² 的控制限" in x for x in t["zh"]["cautions"]))
        self.assertTrue(any("|S| 的控制限" in x for x in t["zh"]["cautions"]))


# ====================================================================== 二、假设检验
class HypothesisTests(unittest.TestCase):
    def test_14_english_has_no_chinese(self):
        import re
        d = _sample(SHAFT)
        x = np.random.default_rng(3).normal(0, 1, 20)
        dd = _add({"x": list(x), "y": list(x + 0.1), "g": ["a"] * 10 + ["b"] * 10})
        for req in ({"test": "sign", "dataset": d, "column": "diameter", "m0": 10},
                    {"test": "wilcoxon", "dataset": d, "column": "diameter", "m0": 10},
                    {"test": "mann_whitney", "dataset": dd, "column": "x", "by": "g", "alternative": "greater"},
                    {"test": "anova", "dataset": d, "column": "diameter", "by": "subgroup"},
                    {"test": "levene", "dataset": d, "column": "diameter", "by": "subgroup"},
                    {"test": "t_paired", "dataset": dd, "column": "x", "column2": "y"},
                    {"test": "prop_two", "summary": {"k1": 0, "n1": 10, "k2": 3, "n2": 10}}):
            t = _test(**req)["interpretation"]
            bad = [s for s in _text(t, "en").split("\n") if re.search(r"[\u4e00-\u9fff]", s.replace("a", "").replace("b", ""))]
            self.assertEqual(bad, [], req["test"])
        t = _test(test="mann_whitney", dataset=dd, column="x", by="g", alternative="greater")["interpretation"]
        self.assertIn("tend to be larger", t["en"]["headline"])

    def test_15_hl_confidence_intervals(self):
        # 单样本：Walsh 平均的次序统计量；n ≤ 50 时按精确分布，报告实际达到的置信度
        import itertools
        x = np.array([1.83, 0.50, 1.62, 2.48, 1.68, 1.88, 1.55, 3.06, 1.30])
        out = H.wilcoxon(x, 0.0)
        lo, hi = out["ci"]
        # 独立核对：穷举 2⁹ 种符号得到 W⁺ 的零分布，取最大的 k 使 P(W⁺ ≤ k − 1) ≤ 0.025，区间 [W_(k), W_(M−k+1)]
        n = x.size
        ws = np.array([sum(i + 1 for i, s_ in enumerate(sg) if s_) for sg in itertools.product((0, 1), repeat=n)])
        k = max(kk for kk in range(1, 30) if np.mean(ws <= kk - 1) <= 0.025)
        walsh = np.sort([(x[i] + x[j]) / 2 for i in range(n) for j in range(i, n)])
        self.assertAlmostEqual(out["estimate"], float(np.median(walsh)), places=4)
        self.assertAlmostEqual(lo, walsh[k - 1], places=4)
        self.assertAlmostEqual(hi, walsh[walsh.size - k], places=4)
        self.assertAlmostEqual(out["ci_conf"], 1 - 2 * np.mean(ws <= k - 1), places=4)
        self.assertGreaterEqual(out["ci_conf"], 0.95)
        # 区间与检验对偶：区间内的 m0 不被拒绝，区间外的被拒绝
        self.assertGreater(H.wilcoxon(x, lo + 1e-6)["p"], 0.05)
        self.assertLessEqual(H.wilcoxon(x, lo - 1e-6)["p"], 0.05)
        # 两样本：两组间差值的次序统计量
        rng = np.random.default_rng(5)
        a, b = rng.normal(0, 1, 12), rng.normal(1, 1, 15)
        mw = H.mann_whitney(a, b)
        lo, hi = mw["ci"]
        self.assertLess(lo, mw["estimate"])
        self.assertGreater(hi, mw["estimate"])
        d = np.sort(np.subtract.outer(a, b).ravel())
        j = int(np.argmin(abs(d - lo)))
        self.assertGreater(H.mann_whitney(a - (d[j] + 1e-9), b)["p"], 0.05)
        self.assertLessEqual(H.mann_whitney(a - (d[j] - 1e-9), b)["p"], 0.05)
        # 样本很大时换成中位数，标签照实写
        big = H.wilcoxon(rng.normal(0, 1, 2100), 0.0)
        self.assertIn("没有计算 Hodges–Lehmann", big["estimate_label"])
        # 界面解读里有置信区间
        t = _test(test="wilcoxon", dataset=_sample(SHAFT), column="diameter", m0=10)["interpretation"]
        self.assertTrue(any("置信区间" in f for f in t["zh"]["findings"]))

    def test_16_wilcoxon_zero_pairs_and_ties(self):
        x = np.array([1.0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20])
        y = x.copy()
        y[:8] = x[:8] + np.array([1, 1, 2, 2, 3, 1, 2, 1])
        dd = _add({"x": list(x), "y": list(y)})
        out = _test(test="wilcoxon", dataset=dd, column="x", column2="y", alternative="less")
        txt = _text(out["interpretation"])
        self.assertIn("原始 20 对，12 对差值为 0，已去掉，检验用 n = 8", txt)
        self.assertIn("一半以上", txt)
        self.assertIn("配对差值的位置", out["interpretation"]["zh"]["headline"])
        self.assertIn("精确", out["method"])           # 小样本有结：条件精确分布，不再用正态近似

    def test_17_prop_two_statistic(self):
        dd = _add({"ev": [0.0] * 20, "g": ["a"] * 10 + ["b"] * 10})
        out = _test(test="prop_two", dataset=dd, column="ev", by="g", event=1)
        self.assertIsNone(out["statistic"]["value"])
        self.assertTrue(any("无定义" in f for f in out["interpretation"]["zh"]["findings"]))
        out = _test(test="prop_two", summary={"k1": 0, "n1": 10, "k2": 3, "n2": 10}, alternative="less")
        self.assertIn("仅供参考", out["statistic"]["name"])

    def test_18_group_names(self):
        x = np.random.default_rng(3).normal(0, 1, 20)
        dd = _add({"x": list(x), "g": ["a"] * 10 + ["b"] * 10})
        t = _test(test="t_two", dataset=dd, column="x", by="g")["interpretation"]
        self.assertTrue(any("第 1 组（μ₁）=「a」" in f for f in t["zh"]["findings"]))

    def test_19_ci_digits(self):
        t = _test(test="t_one", dataset=_sample(SHAFT), column="diameter", mu0=10)["interpretation"]
        self.assertTrue(any("10.0032 到 10.0079" in f for f in t["zh"]["findings"]))

    def test_20_21_df_and_levene_wording(self):
        t = _test(test="levene", dataset=_sample(SHAFT), column="diameter", by="subgroup")["interpretation"]
        txt = _text(t)
        self.assertIn("自由度 (24, 100)", txt)
        self.assertNotIn("[24, 100]", txt)
        self.assertIn("至少有一组方差不同", t["zh"]["headline"])
        self.assertNotIn("可能是样本太少", t["zh"]["headline"])
        t = _test(test="anova", dataset=_sample(SHAFT), column="diameter", by="subgroup")["interpretation"]
        self.assertIn("25 组，每组 n = 5", _text(t))

    def test_22_sign_conf_digits_and_mw_null(self):
        t = _test(test="sign", dataset=_sample(SHAFT), column="diameter", m0=10)["interpretation"]
        self.assertTrue(any("95.13% 置信区间" in f for f in t["zh"]["findings"]))
        self.assertNotIn("95.1338", _text(t))
        dd = _add({"x": list(np.arange(10.0)), "y": list(np.arange(10.0) + 0.5)})
        out = _test(test="mann_whitney", dataset=dd, column="x", column2="y")
        self.assertIn("P(X > Y) = P(X < Y)", out["hypothesis"])

    def test_23_zero_events_lower_bound(self):
        dd = _add({"ev": [0.0] * 20})
        t = _test(test="prop_one", dataset=dd, column="ev", event=1, p0=0.1, alternative="greater")["interpretation"]
        self.assertTrue(any("下界只能取 0" in f for f in t["zh"]["findings"]))


# ====================================================================== 三、正态性、能力、容差、非正态能力
class NormalityCapability(unittest.TestCase):
    def test_24_normality_rejected_check_text(self):
        d = _add({"x": [1, 1.2, 1.1, 5, 1.05]})
        t = analysis.normality({"dataset": d, "column": "x"})["interpretation"]
        sw = [c for c in t["zh"]["checks"] if c[1].startswith("Shapiro-Wilk")][0]
        self.assertFalse(sw[0])
        self.assertIn("< 0.05：拒绝正态", sw[1])
        self.assertNotIn("没有拒绝", sw[1])
        self.assertFalse(any("“没有拒绝”不等于" in c for c in t["zh"]["cautions"]))
        self.assertTrue(any("极端值" in c for c in t["zh"]["cautions"]))
        self.assertIn("normality rejected", [c for c in t["en"]["checks"] if c[1].startswith("Shapiro")][0][1])

    def test_25_capability_singletons_and_ci_grading(self):
        d = _add({"x": [1.0, 1.2, 1.1, 5.0, 1.05], "g": [1, 1, 2, 2, 3]})
        out = analysis.capability({"dataset": d, "column": "x", "lsl": 0, "usl": 10, "subgroup": {"column": "g"}})
        self.assertEqual(out["subgroups"]["singletons"], 1)
        self.assertTrue(any("子组 3" in c for c in out["interpretation"]["zh"]["cautions"]))
        rng = np.random.default_rng(11)
        d = _add({"x": list(rng.normal(10, 1, 35))})
        t = analysis.capability({"dataset": d, "column": "x", "lsl": 4.6, "usl": 15.4})["interpretation"]
        self.assertIn("不能确认 ≥ 1.67", t["zh"]["headline"])
        self.assertNotIn("过程能力很好", t["zh"]["headline"])
        d = _add({"x": [1.0, 1.2, 1.1, 5.0, 1.05]})
        t = analysis.capability({"dataset": d, "column": "x", "usl": 10})["interpretation"]
        cpk = [c for c in t["zh"]["checks"] if c[1].startswith("Cpk")][0]
        self.assertIsNone(cpk[0])            # n < 30：点估计达标也用中性标记

    def test_26_tolerance_rejected_normality(self):
        # 复查脚本 t11：8 个对数正态值，上侧，p = 0.99（AD p ≈ 0.03，非参数区间需要 299 个）
        d = _add({"y": list(np.random.default_rng(5).lognormal(0, 1, 8))})
        out = quality_api.tolerance_interval({"dataset": d, "column": "y", "sides": "upper", "p": 0.99})
        self.assertLess(out["normality"]["p"], 0.05)
        h = out["interpretation"]["zh"]["headline"]
        self.assertIn("数据不像正态", h)
        self.assertIn("不可信", h)
        self.assertIn("299", h)
        self.assertNotIn("落在 ≤", h)
        self.assertIn("不超过", h)

    def test_27_nonnormal_no_p(self):
        from spc_lab.studio import quality_interpret as qi
        r = {"dist_name": {"zh": "3 参数对数正态", "en": "3-parameter lognormal"}, "dist": "lognormal3",
             "p": None, "p_text": "—", "A2": 0.164, "indices": {"percentile": {"Ppk": 1.07}}}
        t = qi.nonnormal(r)
        self.assertIn("按 3 参数", t["zh"]["headline"])
        self.assertTrue(any("没有可用的 AD p 值" in c[1] for c in t["zh"]["checks"]))


# ====================================================================== 四、多元与测量
class MultivariateMsa(unittest.TestCase):
    def test_28_t2_phase1_excess(self):
        out = analysis.multivariate({"dataset": _sample(MV3), "columns": ["temperature", "pressure", "flow"]})
        h = out["interpretation"]["zh"]["headline"]
        self.assertEqual(out["n_flagged"], 7)
        self.assertNotIn("可视为受控", h)
        self.assertIn("多于随机误报的预计数", h)
        self.assertIn("P ≈ 0.04", h)

    def test_28b_t2_phase1_ok_is_not_proof(self):
        rng = np.random.default_rng(0)
        d = _add({"a": list(rng.normal(0, 1, 300)), "b": list(rng.normal(0, 1, 300))})
        h = analysis.multivariate({"dataset": d, "columns": ["a", "b"]})["interpretation"]["zh"]["headline"]
        self.assertIn("不能证明受控", h)

    def test_29_gauge_both_bases(self):
        out = analysis.gauge({"dataset": _sample(GAGE), "column": "measurement", "part": "part", "operator": "operator",
                              "tolerance": 2})
        t = out["interpretation"]["zh"]
        self.assertIn("%公差", t["headline"])
        self.assertIn("%研究变异", t["headline"])
        sv = [c for c in t["checks"] if c[1].startswith("%研究变异")][0]
        self.assertIsNone(sv[0])

    def test_30_nested_on_crossed_data(self):
        out = quality_api.gage_nested({"dataset": _sample(GAGE), "column": "measurement", "part": "part",
                                       "operator": "operator"})
        self.assertTrue(out["crossed_like"])
        self.assertTrue(any("交叉型量具 R&R" in c for c in out["interpretation"]["zh"]["cautions"]))

    def test_31_t2_phase2_counts(self):
        out = analysis.multivariate({"dataset": _sample(MV3), "columns": ["temperature", "pressure", "flow"],
                                     "phase": "phase2", "ref_rows": 200})
        t = out["interpretation"]["zh"]
        self.assertIn("第一次在第 628 行", t["headline"])
        n_new = out["n_flagged_new"]
        self.assertTrue(any(f"/{n_new} 次" in f for f in t["findings"]))

    def test_32_glm_counts_and_level_error(self):
        out = analysis.glm({"dataset": _sample("示例（模拟）：收率试验，温度 × 催化剂"), "column": "yield",
                            "factors": ["temperature", "catalyst"]})
        self.assertTrue(any("有效 n =" in f for f in out["interpretation"]["zh"]["findings"]))
        from spc_lab.studio.api import InputError
        d = _add({"x": [1.0, float("nan"), 3.0], "txt": ["a", "b", "a"]})
        with self.assertRaises(InputError) as cm:
            analysis.glm({"dataset": d, "column": "x", "factors": ["txt"]})
        self.assertIn("去掉缺失值后", str(cm.exception))

    def test_33_attribute_few_samples(self):
        S, A, T = [], [], []
        truth = ["好", "坏"] * 5
        for s in range(10):
            for a in ["甲", "乙", "丙"]:
                for _ in range(2):
                    S.append(f"s{s}"); A.append(a); T.append(truth[s])
        d = _add({"resp": T, "sample": S, "app": A, "std": T})
        out = quality_api.attribute({"dataset": d, "column": "resp", "sample": "sample", "appraiser": "app", "standard": "std"})
        t = out["interpretation"]["zh"]
        self.assertIn("10 个样品", t["headline"])
        self.assertIn("69.2%", t["headline"])
        self.assertNotEqual(out["interpretation"]["level"], "good")


if __name__ == "__main__":
    unittest.main()
