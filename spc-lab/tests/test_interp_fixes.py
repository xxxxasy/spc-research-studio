"""智能解读的口径与措辞修正（全面检查报告 2.2 第 5–8 条、第八章 4/4b/8/10/11 条）。"""
import os
import re
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab import stats
from spc_lab.studio import analysis, interpret
from spc_lab.studio.store import STORE
from spc_lab.studio.sweep import interpret_sweep, sweep_latex

STATIC = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")


def _add(values, name="x"):
    return STORE.add("测试", OrderedDict([(name, np.asarray(values, float))]), "simulated").id


def _all_text(t):
    out = []
    for lang in ("zh", "en"):
        d = t[lang]
        out.append(d["headline"])
        for k in ("findings", "cautions", "next"):
            out += d[k]
        out += [c[1] for c in d["checks"]]
    return "\n".join(out)


def _ar1(phi, n, seed):
    rng = np.random.default_rng(seed)
    e = rng.normal(0, 1, n)
    x = np.zeros(n)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + e[i]
    return x


# ---------------------------------------------------------------- 第 5 条：循环稳态
class CyclicSteadyStateTests(unittest.TestCase):
    def _res(self, steady):
        oc = lambda ced, cs: {"delta": 0.5, "arl": 30.0, "mcse": 0.5, "censored": 0, "ced": ced, "ced_mcse": 0.4,
                              "steady_ced": cs, "steady_ced_se": 0.4}
        return {"tau": 100, "steady": steady, "target_arl0": 370, "results": [
            {"name": "EWMA", "arl0": 371, "arl0_mcse": 5, "status": "ok", "chart": {"type": "ewma"}, "oc": [oc(28.11, 27.04)]},
            {"name": "Shewhart", "arl0": 369, "arl0_mcse": 5, "status": "ok", "chart": {"type": "shewhart"}, "oc": [oc(80.0, 79.0)]}]}

    def test_cyclic_uses_steady_values(self):
        t = interpret.arl_study(self._res("cyclic"))
        text = _all_text(t)
        self.assertIn("27.04", text)
        self.assertNotIn("28.11", text)
        self.assertIn("循环稳态检测延迟", text)
        self.assertNotIn("表中是条件检测延迟", text)
        self.assertIn("cyclic steady-state delay", text)

    def test_conditional_keeps_ced(self):
        text = _all_text(interpret.arl_study(self._res("conditional")))
        self.assertIn("28.11", text)
        self.assertIn("表中是条件检测延迟", text)

    def test_all_ties_within_error_are_listed(self):
        r = self._res("conditional")
        r["results"].append({"name": "CUSUM", "arl0": 370, "arl0_mcse": 5, "status": "ok", "chart": {"type": "cusum"},
                             "oc": [{"delta": 0.5, "arl": 30, "mcse": 0.5, "ced": 28.5, "ced_mcse": 0.4, "censored": 0}]})
        t = interpret.arl_study(r)
        f = [x for x in t["zh"]["findings"] if x.startswith("δ = 0.5")][0]
        self.assertIn("EWMA", f)
        self.assertIn("CUSUM", f)
        self.assertIn("相当", f)


# ---------------------------------------------------------------- 第 6 条：零状态的说法
class ZeroStateWordingTests(unittest.TestCase):
    def test_no_wrong_claim_in_ui_or_phrases(self):
        for fn in ("index.html", "sweep.js", "simfigs.js", "i18n.js"):
            with open(os.path.join(STATIC, fn), encoding="utf-8") as fh:
                s = fh.read()
            self.assertNotIn("零状态 ARL 偏乐观", s, fn)
            self.assertNotIn("显得偏快", s, fn)
            self.assertNotIn("往往偏乐观", s, fn)
            self.assertNotIn("flatters EWMA", s, fn)
            self.assertNotIn("zero-state ARL is optimistic", s, fn)
        for lang in ("zh", "en"):
            for v in interpret.PHRASES["ced"][lang] + interpret.PHRASES["steady_state"][lang]:
                self.assertNotIn("乐观", v)
                self.assertNotIn("optimistic", v)

    def test_new_text_is_translated(self):
        with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(STATIC, "i18n.js"), encoding="utf-8") as fh:
            i18n = fh.read()
        m = re.search(r"<b>零状态 ARL</b>(：[^<]+)</p>", html)
        self.assertTrue(m)
        self.assertIn('"' + m.group(1) + '":', i18n)
        self.assertIn("哪个更大因图而异", m.group(1))


# ---------------------------------------------------------------- 第八章 4 / 4b：正态性按样本量分级
class NormalityGradingTests(unittest.TestCase):
    def _t(self, x):
        return interpret.normality(stats.normality_report(x))

    def test_tiny_sample(self):
        t = self._t([1.2, 1.3, 1.5])
        self.assertEqual(t["level"], "warn")
        self.assertIn("样本太少", t["zh"]["headline"])
        self.assertIn("无法判断分布", t["zh"]["headline"])
        self.assertTrue(any("收集" in s for s in t["zh"]["next"]))
        self.assertTrue(any("不建议直接做过程能力" in s for s in t["zh"]["next"]))

    def test_small_sample(self):
        t = self._t(np.random.default_rng(1).normal(0, 1, 15))
        self.assertEqual(t["level"], "info")
        self.assertIn("没有拒绝正态假设（样本较少", t["zh"]["headline"])
        self.assertTrue(any("概率图" in s for s in t["zh"]["next"]))

    def test_moderate_sample(self):
        t = self._t(np.random.default_rng(7).normal(10, 1, 200))
        self.assertEqual(t["level"], "good")
        self.assertEqual(t["zh"]["headline"], "没有拒绝正态假设。")
        self.assertTrue(any("没有拒绝正态）" in c[1] for c in t["zh"]["checks"]))

    def test_never_claims_normal(self):
        for x in ([1.2, 1.3, 1.5], np.random.default_rng(1).normal(0, 1, 15), np.random.default_rng(2).normal(0, 1, 300)):
            text = _all_text(self._t(x))
            self.assertNotIn("可以按正态处理", text)
            self.assertNotIn("视为正态", text)
            self.assertNotIn("treated as normal", text)

    def test_next_depends_on_n(self):
        a = self._t([1.2, 1.3, 1.5])["zh"]["next"]
        b = self._t(np.random.default_rng(1).normal(0, 1, 15))["zh"]["next"]
        c = self._t(np.random.default_rng(2).normal(0, 1, 300))["zh"]["next"]
        self.assertNotEqual(a, b)
        self.assertNotEqual(b, c)

    def test_large_sample_note(self):
        t = self._t(np.random.default_rng(3).normal(0, 1, 3000))
        self.assertTrue(any("很轻微的偏离" in s for s in t["zh"]["cautions"]))


# ---------------------------------------------------------------- 第 7 条与第八章 4b：过程能力
class CapabilityGradingTests(unittest.TestCase):
    def test_tiny_sample_reference_only(self):
        x = np.random.default_rng(3).normal(10, 1, 12)
        t = interpret.capability(stats.capability(x, 6, 14))
        self.assertIn("样本太少", t["zh"]["headline"])
        self.assertIn("只作参考", t["zh"]["headline"])
        self.assertIn("95% 置信区间下限", t["zh"]["headline"])
        self.assertNotEqual(t["level"], "good")

    def test_small_sample_tag_and_conf_label(self):
        x = np.random.default_rng(3).normal(10, 1, 50)
        r = stats.capability(x, 6, 14, conf=0.9)
        t = interpret.capability(r)
        self.assertIn("（样本偏少）", t["zh"]["headline"])
        self.assertIn("(small sample)", t["en"]["headline"])
        text = _all_text(t)
        self.assertIn("90%", text)
        self.assertNotIn("95%", text)

    def test_one_sided_lower_bound_label(self):
        x = np.random.default_rng(3).normal(10, 1, 50)
        t = interpret.capability(stats.capability(x, 6, 14, ci_bound="lower"))
        self.assertTrue(any("单侧 95% 置信下限" in c[1] for c in t["zh"]["checks"]))

    def test_ar1_downgraded_and_leads_with_ppk(self):
        x = _ar1(0.7, 300, 1)
        r = stats.capability(x, -5.5, 5.5)
        self.assertTrue(r["stability"]["lag1_notable"])
        self.assertTrue(r["stability"]["unstable"])
        self.assertGreater(r["within"]["Cpk"], 2.0)       # 短期 σ 偏小，Cpk 虚高
        self.assertLess(r["overall"]["Ppk"], 1.8)
        t = interpret.capability(r)
        self.assertIn(t["level"], ("warn", "bad"))
        h = t["zh"]["headline"]
        self.assertNotIn("过程能力很好", h)
        self.assertLess(h.index("Ppk"), h.index("Cpk"))
        self.assertTrue(any("自相关" in c[1] for c in t["zh"]["checks"] if c[0] is False))

    def test_stable_iid_not_flagged(self):
        r = stats.capability(np.random.default_rng(7).normal(10, 1, 200), 4, 16)
        self.assertFalse(r["stability"]["unstable"])
        self.assertEqual(interpret.capability(r)["level"], "good")

    def test_shift_flagged_by_xbar_chart(self):
        rng = np.random.default_rng(4)
        x = np.r_[rng.normal(10, 1, 100), rng.normal(13, 1, 100)]
        r = stats.capability(x, 0, 25, size=5)
        self.assertEqual(r["stability"]["chart"], "Xbar")
        self.assertTrue(r["stability"]["beyond_notable"])
        self.assertIn("Ppk", interpret.capability(r)["zh"]["headline"])

    def test_johnson_recognised_as_transformed(self):
        x = np.random.default_rng(3).lognormal(0, 0.5, 200)
        t = interpret.capability(stats.capability(x, 0.2, 6, transform="johnson"))
        self.assertTrue(any("Johnson" in s for s in t["zh"]["findings"]))
        self.assertTrue(any(c[1].startswith("变换后正态性") for c in t["zh"]["checks"]))


# ---------------------------------------------------------------- 第八章 8：假设检验
class HypothesisWordingTests(unittest.TestCase):
    def _t(self, res, tid):
        res["input"] = {"test": tid}
        return interpret.hypothesis(res)

    def test_one_sided_example(self):
        r = stats.t_one([1.2, 1.3, 1.5], 1.3, "greater", 0.95)
        self.assertAlmostEqual(r["statistic"]["value"], 0.378, places=3)
        self.assertEqual(r["df"], 2)
        self.assertAlmostEqual(r["p"], 0.371, places=3)
        self.assertAlmostEqual(r["ci"][0], 1.076, places=3)
        t = self._t(r, "t_one")
        self.assertIn("没有足够证据说明均值大于 1.3", t["zh"]["headline"])
        self.assertIn("可能是样本太少", t["zh"]["headline"])
        self.assertIn("not enough evidence that the mean is greater than 1.3", t["en"]["headline"])
        text = _all_text(t)
        self.assertIn("单侧 95% 下置信限 1.076（上限为正无穷）", text)
        self.assertNotIn("到 —", text)
        self.assertNotIn("差异", t["zh"]["headline"])

    def test_reject_follows_direction(self):
        r = stats.t_one(np.random.default_rng(1).normal(2, 0.2, 40), 1.3, "greater", 0.95)
        t = self._t(r, "t_one")
        self.assertIn("有证据表明均值大于 1.3", t["zh"]["headline"])
        self.assertNotIn("样本太少", t["zh"]["headline"])

    def test_upper_bound_analogue(self):
        t = self._t(stats.t_one([1.2, 1.3, 1.5, 1.1], 2.0, "less", 0.95), "t_one")
        self.assertTrue(any("单侧 95% 上置信限" in s and "下限为负无穷" in s for s in t["zh"]["findings"]))
        self.assertIn("均值小于 2", t["zh"]["headline"])
        t = self._t(stats.prop_one(5, 20, 0.5, "less", 0.95, "exact"), "prop_one")
        self.assertTrue(any("下限为 0" in s for s in t["zh"]["findings"]))

    def test_two_sided_interval(self):
        t = self._t(stats.t_two([1, 2, 3, 4] * 10, [3, 4, 5, 6] * 10), "t_two")
        self.assertIn("不等于 0", t["zh"]["headline"])
        self.assertTrue(any("95% 置信区间：" in s for s in t["zh"]["findings"]))


# ---------------------------------------------------------------- 第 8 条与第八章 10：控制图
class ControlChartGradingTests(unittest.TestCase):
    def _cc(self, values, chart="imr", **kw):
        return analysis.control_chart(dict({"dataset": _add(values), "chart": chart, "column": "x"}, **kw))["interpretation"]

    def test_three_points_not_in_control(self):
        t = self._cc([1.2, 1.3, 1.5], rules="nelson")
        self.assertNotIn("统计受控状态", t["zh"]["headline"])
        self.assertIn("当前 3 个点没有触发", t["zh"]["headline"])
        self.assertIn("不能据此认定受控", t["zh"]["headline"])
        checks = [c[1] for c in t["zh"]["checks"] if c[0] is None]
        self.assertTrue(any("规则 2" in c and "未评估（需要至少 9 个点" in c for c in checks))
        self.assertTrue(any("规则 4" in c and "需要至少 14 个点" in c for c in checks))
        self.assertTrue(any("not evaluated" in c[1] for c in t["en"]["checks"]))

    def test_enough_points_in_control(self):
        t = self._cc(np.random.default_rng(4).normal(0, 1, 40), rules="1")
        self.assertEqual(t["level"], "good")
        # 没有信号只说明没有发现失控证据，不写“可以认为过程处于统计受控状态”（F22 措辞第 8 条）
        self.assertIn("没有发现失控信号", t["zh"]["headline"])
        self.assertIn("不能证明过程受控", t["zh"]["headline"])
        self.assertNotIn("统计受控状态", t["zh"]["headline"])
        self.assertNotIn("不能据此认定受控", t["zh"]["headline"])

    def test_lognormal_individuals_warning(self):
        t = self._cc(np.random.default_rng(5).lognormal(0, 1, 150), rules="1")
        self.assertTrue(any("1/370" in s for s in t["zh"]["cautions"]))
        self.assertTrue(any("非参数控制图" in s for s in t["zh"]["cautions"]))
        self.assertTrue(any("1/370" in s for s in t["en"]["cautions"]))

    def test_normal_individuals_no_warning(self):
        t = self._cc(np.random.default_rng(6).normal(0, 1, 150), rules="1")
        self.assertFalse(any("1/370" in s for s in t["zh"]["cautions"]))

    def test_phase1_individuals_threshold(self):
        t = self._cc(np.random.default_rng(2).normal(0, 1, 60), rules="1")
        self.assertTrue(any("第一阶段样本量建议" in s for s in t["zh"]["cautions"]))
        t = self._cc(np.random.default_rng(2).normal(0, 1, 150), rules="1")
        self.assertFalse(any("第一阶段样本量建议" in s for s in t["zh"]["cautions"]))

    def test_few_subgroups_and_attribute_and_ewma(self):
        rng = np.random.default_rng(8)
        t = self._cc(rng.normal(0, 1, 50), chart="xbar_r", subgroup={"size": 5}, rules="nelson")
        self.assertIn("当前 10 个子组没有触发", t["zh"]["headline"])
        self.assertIn("不能据此认定受控", t["zh"]["headline"])
        t = self._cc([3, 5, 4, 6, 5, 4, 5, 6, 4, 5], chart="c")
        self.assertIn("不能据此认定受控", t["zh"]["headline"])
        t = self._cc(rng.normal(0, 1, 12), chart="ewma")
        self.assertIn("不能据此认定受控", t["zh"]["headline"])


# ---------------------------------------------------------------- 第八章 11：扫描页开头结论
def _sweep_res(calib_ok=True):
    def cal(ok, a0=370.0):
        return {"passed": ok, "consistent": ok, "arl0": a0, "arl0_se": 12.0, "pass_band": 24.0, "method": "mc_bisect"}

    def rows(vals):
        return [{"delta": d, "arl": v, "se": se, "sdrl": v, "n": 500, "mrl": v} for d, (v, se) in zip([0.0, 1.0, 3.0], vals)]
    charts = [
        {"name": "Shewhart", "type": "shewhart", "h": 3.0, "calibration": cal(True), "rows": rows([(371, 14), (43.9, 2.0), (1.98, 0.06)])},
        {"name": "EWMA", "type": "ewma", "h": 2.86, "calibration": cal(True), "rows": rows([(369, 14), (9.62, 0.3), (2.75, 0.04)])},
        {"name": "CUSUM", "type": "cusum", "h": 4.77, "calibration": cal(calib_ok, 370.0 if calib_ok else 402.0),
         "rows": rows([(370 if calib_ok else 402, 14), (9.66, 0.3), (2.48, 0.04)])},
    ]
    best = [{"delta": 0.0, "in_control": True, "best": None, "significant": None, "ties": []},
            {"delta": 1.0, "in_control": False, "best": "EWMA", "value": 9.62, "significant": False, "ties": ["CUSUM"]},
            {"delta": 3.0, "in_control": False, "best": "Shewhart", "value": 1.98, "significant": True, "ties": []}]
    return {"charts": charts, "deltas": [0.0, 1.0, 3.0], "target_arl0": 370, "tolerance": 1.0, "best": best,
            "method": "mc_bisect", "precision": "fast", "metric": "arl", "fault_type": "mean_shift", "tau": 1,
            "sizes": {"n_oc": 500, "horizon": 100000}, "config": {"seed": 1}}


class SweepHeadlineTests(unittest.TestCase):
    def test_headline_per_range_with_ties(self):
        t = interpret_sweep(_sweep_res())
        h = t["zh"]["headline"]
        self.assertIn("δ = 1σ：EWMA 与 CUSUM 相当（差别在误差内）", h)
        self.assertIn("δ = 3σ：Shewhart 最快", h)
        self.assertNotIn("大偏移", h)
        self.assertNotIn("最灵敏", h)
        self.assertNotIn("CUSUM 更好", h)
        self.assertIn("EWMA and CUSUM are level", t["en"]["headline"])
        self.assertEqual(t["level"], "good")
        self.assertTrue(any("误报水平相同" in s for s in t["zh"]["findings"]))
        self.assertTrue(any("经典结论一致" in s for s in t["zh"]["findings"]))

    def test_theory_only_when_results_agree(self):
        r = _sweep_res()
        r["best"][2].update(best="CUSUM", value=2.48)
        r["charts"][2]["rows"][2]["arl"] = 1.9
        t = interpret_sweep(r)
        self.assertFalse(any("经典结论" in s or "理论一致" in s for s in t["zh"]["findings"]))

    def test_off_target_downgrades(self):
        t = interpret_sweep(_sweep_res(calib_ok=False))
        self.assertEqual(t["level"], "warn")
        # 验收修复 1：校准明显偏离目标的图不参与排名（以前只写“比较需谨慎”，仍和 EWMA 并列“相当”）
        self.assertIn("CUSUM 没有校准到目标 ARL₀，不参与排名", t["zh"]["headline"])
        self.assertNotIn("EWMA 与 CUSUM 相当", t["zh"]["headline"])
        self.assertIn("δ = 1σ：EWMA 最快", t["zh"]["headline"])
        self.assertFalse(any("误报水平相同" in s for s in t["zh"]["findings"]))
        self.assertTrue(any("不完全公平" in s for s in t["zh"]["findings"]))

    def test_latex_bolds_ties(self):
        tex = sweep_latex(_sweep_res())
        line1 = [x for x in tex.splitlines() if x.startswith("1.00 &")][0]
        self.assertEqual(line1.count(r"\textbf{"), 2)
        line3 = [x for x in tex.splitlines() if x.startswith("3.00 &")][0]
        self.assertEqual(line3.count(r"\textbf{"), 1)
        self.assertIn("within 2 standard errors", tex)

    def test_js_tables_mark_ties(self):
        with open(os.path.join(STATIC, "sim.js"), encoding="utf-8") as fh:
            sim = fh.read()
        with open(os.path.join(STATIC, "sweep.js"), encoding="utf-8") as fh:
            sw = fh.read()
        self.assertIn("Math.hypot(best[j].se", sim)
        self.assertIn("bst.ties", sw)
        self.assertIn("视为并列", sim)
        self.assertIn("视为并列", sw)


if __name__ == "__main__":
    unittest.main()
