"""AI 操作页面（cc 组）：质量控制图（全部图和页面上的全部设置）、判异规则 ARL₀、预测、可解释报警、机器学习监控。

每个工具测：补默认值（和页面刚打开时一样）、超出常用范围的提醒、没法算时拒绝、页面上没有的设置改在后台算（drivable）、
页面请求的核对（check / verify）、一句话里的数字和真的计算结果一致（summarize，用真的计算函数算一份结果喂进去）。
真实浏览器里的填表、点运行在 tests_e2e/test_drive_cc.py 里测。"""
import json
import re
import shutil
import subprocess
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from spc_lab.studio import analysis, cc_api, ml_api, page_drive as PD
from spc_lab.studio.page_specs import g_cc
from spc_lab.studio.store import STORE

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def _data():
    rng = np.random.default_rng(20261229)
    n = 160
    x = rng.normal(10, 1, n)
    x[110:] += 1.6
    a = rng.normal(0, 1, n)
    b = 0.6 * a + rng.normal(0, 0.8, n)
    a[120:] += 2.0
    cols = OrderedDict([
        ("x", x), ("a", a), ("b", b), ("d", rng.poisson(4, n).astype(float)), ("n", np.full(n, 100.0)),
        ("g", np.array([i // 5 + 1 for i in range(n)], float)),
        ("cat", [str(c) for c in rng.choice(list("ABCDEF"), n, p=[.4, .25, .15, .1, .06, .04])]),
        ("part", [str(c) for c in rng.choice(list("PQ"), n)]), ("gap", rng.geometric(0.05, n).astype(float)),
        ("stage", ["一" if i < 80 else "二" for i in range(n)]),
        ("y", 50 + 0.3 * np.arange(n) + 3 * np.sin(np.arange(n) * 2 * np.pi / 12) + rng.normal(0, 1, n)),
    ])
    return STORE.add("cc 组单元测试", cols, "simulated", {}).id


class ControlChartResolve(unittest.TestCase):
    def test_defaults_follow_the_page(self):
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x"})
        self.assertEqual(r["params"]["chart"], "xbar_r")          # 页面下拉框默认选中 X̄-R 图
        self.assertEqual(r["params"]["size"], 5)                  # 子组大小框默认 5
        self.assertEqual(r["params"]["method"], "auto")
        self.assertEqual(r["params"]["partial"], "drop")
        names = [u["name"] for u in r["defaults_used"]]
        for k in ("chart", "size", "rules", "limits_from", "method", "partial"):
            self.assertIn(k, names)
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "d", "chart": "p"})
        self.assertEqual(r["params"]["size"], 100)                # 计数型图的样本量框默认 100
        self.assertIn("样本量（每次） 100", PD.defaults_text(r["defaults_used"]))
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "d", "chart": "c"})
        self.assertNotIn("size", r["params"])                    # C 图没有样本量
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "np_sign"})
        self.assertEqual((r["params"]["size"], r["params"]["alpha"]), (5, 0.0027))
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "gap", "chart": "g"})
        self.assertEqual((r["params"]["event_input"], r["params"]["g_limits"]), ("gaps", "prob"))
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "gap", "chart": "t"})
        self.assertEqual(r["params"]["t_dist"], "weibull")
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "zmr", "by": "part"})
        self.assertEqual(r["params"]["sigma_by"], "part")
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "cat", "chart": "pareto"})
        self.assertEqual(r["params"]["other_after"], 0.95)
        self.assertNotIn("rules", r["params"])                   # 帕累托图、运行图没有判异规则
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "ewma"})
        self.assertNotIn("size", r["params"])                    # EWMA 没给子组：按单值画

    def test_given_values_win_and_known_parameters(self):
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "imr", "mu": 10, "sigma": 1})
        self.assertEqual(r["params"]["limits_from"], "known")    # 给了已知参数：页面上选“给定参数”
        self.assertNotIn("limits_from", [u["name"] for u in r["defaults_used"]])
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "imr", "limits_from": "auto"})
        self.assertEqual(r["params"]["limits_from"], "estimate")
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "imr", "rules": [1, 5, 2],
                                         "rule_params": {"2": {"n": 7}}, "exclude": "3, 7-9", "auto_exclude": True})
        p = r["params"]
        self.assertEqual(p["rules"], [1, 2, 5])
        self.assertEqual(p["rule_params"], {"2": {"n": 7}})
        self.assertEqual(p["exclude"], [3, 7, 8, 9])
        self.assertEqual((p["auto_exclude"], p["auto_rules"]), (1, "1"))
        self.assertTrue(any("1 轮" in w for w in r["warnings"]))

    def test_page_unused_settings_are_dropped_and_said(self):
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "imr", "by": "g", "count_column": "n"})
        self.assertNotIn("by", r["params"])
        self.assertNotIn("count_column", r["params"])
        self.assertEqual(len([w for w in r["warnings"] if "用不到" in w]), 2)
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "xbar_r", "by": "g", "label": "part"})
        self.assertNotIn("label", r["params"])                   # 子组图页面上没有标签列
        self.assertEqual(r["params"]["by"], "g")

    def test_warn_and_hard(self):
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "xbar_s", "size": 40})
        self.assertTrue(any("超出常用范围 2–25" in w for w in r["warnings"]))
        r = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "ma", "span": 30})
        self.assertTrue(any("移动平均跨度" in w for w in r["warnings"]))
        bad = [{"chart": "xbar_r", "size": 1}, {"chart": "t2", "columns": ["a"]}, {"chart": "p", "p0": 1.5, "column": "d"},
               {"chart": "imr", "rules": [9]}, {"chart": "imr", "rule_params": {"1": {"k": 9}}},
               {"chart": "np_sign", "alpha": 0.5}, {"chart": "imr", "exclude": "a-b"}, {"chart": "imr", "auto_exclude": 30},
               {"chart": "imr", "row_from": 50, "row_to": 10}, {"chart": "imr", "transform": "boxcox", "lambda": 9},
               {"chart": "zz"}]
        for extra in bad:
            with self.subTest(extra=extra), self.assertRaises(PD.PageInputError) as c:
                PD.resolve("control_chart", {"dataset": "d1", "column": "x", **extra})
            self.assertTrue("没有运行" in str(c.exception) or "没有" in str(c.exception), str(c.exception))

    def test_drivable(self):
        for chart in PD.CC_CHARTS:
            a = {"dataset": "d1", "chart": chart, "column": "x"}
            if chart in ("t2", "gv"):
                a = {"dataset": "d1", "chart": chart, "columns": ["a", "b"]}
            if chart == "zmr":
                a["by"] = "part"
            with self.subTest(chart=chart):
                self.assertIsNone(PD.drivable("control_chart", PD.resolve("control_chart", a)["params"]))
        self.assertIn("三个选项", PD.drivable("control_chart", PD.resolve(
            "control_chart", {"dataset": "d1", "chart": "pareto", "column": "cat", "other_after": 0.8})["params"]))
        self.assertIn("没有这些设置", PD.drivable("control_chart", {"chart": "imr", "annotations": []}))
        self.assertEqual(set(PD.CC_CHARTS), set(re.findall(r'<option value="([a-z0-9_]+)"', _cc_select_html())))


def _cc_select_html():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    i = html.index('<select id="ccChart">')
    return html[i:html.index("</select>", i)]


def page_request(p):
    """按 cc.js ccRequest() 的写法，从补好的参数拼出页面会发出的请求（用来测核对）。"""
    k = PD.CC_KIND[p["chart"]]
    req = {"dataset": p["dataset"], "chart": p["chart"]}
    if k == "mv":
        req["columns"] = p["columns"]
    else:
        req["column"] = p.get("column")
    if k not in ("run", "pareto"):
        req["rules"] = p["rules"]
        if p.get("rule_params"):
            req["rule_params"] = p["rule_params"]
        req["limits_from"] = p["limits_from"]
        req["auto_exclude"] = p.get("auto_exclude", 0)
        req["auto_rules"] = p.get("auto_rules", "1")
        for key in ("phase1", "stage", "mu", "sigma", "p0"):
            if p.get(key) is not None:
                req[key] = p[key]
        if p.get("exclude"):
            req["exclude"] = ", ".join(str(v) for v in p["exclude"])
    for key in ("size", "by", "partial", "method", "lam", "L", "k", "h", "fir", "span", "event_input", "g_limits", "t_dist",
                "alpha", "sigma_by", "other_after", "size_column", "count_column", "label"):
        if p.get(key) is not None:
            req[key] = p[key]
    if k in ("var", "sub", "tw"):
        req["transform"] = p.get("transform") or "none"
    return req


class ControlChartCheck(unittest.TestCase):
    def test_page_request_matches(self):
        for a in ({"chart": "ewma", "lam": 0.15}, {"chart": "p", "column": "d"}, {"chart": "t2", "columns": ["a", "b"]},
                  {"chart": "imr", "rules": [1, 2, 5, 6], "exclude": [4, 5]}, {"chart": "zmr", "by": "part"},
                  {"chart": "imr", "rules": "we", "rule_params": {"2": {"n": 9}}}):
            p = PD.resolve("control_chart", {"dataset": "d1", "column": "x", **a})["params"]
            with self.subTest(a=a):
                self.assertEqual(PD.verify("control_chart", p, page_request(p)), [])

    def test_mismatch_is_reported(self):
        p = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "imr"})["params"]
        req = page_request(p)
        self.assertTrue(PD.verify("control_chart", p, dict(req, stage="s")))          # 上一次留下的阶段列
        self.assertTrue(PD.verify("control_chart", p, dict(req, rules="nelson")))
        self.assertTrue(PD.verify("control_chart", p, dict(req, exclude="3")))
        self.assertTrue(PD.verify("control_chart", p, dict(req, transform="boxcox")))
        # 西方电气预设的规则 2 是 8 点；页面只发出和预设默认值不同的参数，核对按完整参数比
        p2 = PD.resolve("control_chart", {"dataset": "d1", "column": "x", "chart": "imr", "rules": [1, 2, 5, 6]})["params"]
        self.assertTrue(PD.verify("control_chart", p2, dict(page_request(p2), rules="we")))


class ControlChartSummary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = _data()

    def run_chart(self, a):
        prep = PD.resolve("control_chart", {"dataset": self.ds, **a})
        req = page_request(prep["params"])
        r = analysis.control_chart(dict(req))
        return req, r, PD.summarize("control_chart", req, r)

    def test_alarm_line_matches_result(self):
        for a in ({"chart": "imr", "column": "x"}, {"chart": "p", "column": "d"}, {"chart": "t2", "columns": ["a", "b"]},
                  {"chart": "zmr", "column": "x", "by": "part"}, {"chart": "np_wilcoxon", "column": "x"}):
            req, r, (res, line) = self.run_chart(a)
            with self.subTest(a=a):
                best = None
                for pnl in r["panels"]:
                    for f in pnl["flagged"][:1]:
                        if best is None or f["i"] < best[0]:
                            best = (f["i"], pnl["x"][f["i"]])
                n = sum(pnl["n_flagged"] for pnl in r["panels"])
                if best:
                    self.assertIn(f"第 {best[1]} 个点第一次报警，共 {n} 个报警点", line)
                    self.assertEqual(res["first_alarm_point"], best[1])
                else:
                    self.assertIn("没有报警点", line)
                self.assertTrue(line.startswith("在“质量控制图”页画了"))
        _, _, (_, line) = self.run_chart({"chart": "p", "column": "d"})
        self.assertIn("样本量 100", line)

    def test_run_and_pareto_lines(self):
        _, r, (res, line) = self.run_chart({"chart": "run", "column": "x"})
        mr = r["median_runs"]
        self.assertIn(f"围绕中位数 {PD.jsfmt(mr['observed'])} 个游程", line)
        self.assertIn(f"聚集 p = {PD.jsfmt(mr['p_clustering'])}", line)
        self.assertIn(f"振荡 p = {PD.jsfmt(r['updown_runs']['p_oscillation'])}", line)
        _, r, (res, line) = self.run_chart({"chart": "pareto", "column": "cat"})
        vf = r["vital_few"]
        self.assertIn(f"{r['n_categories']} 类", line)
        self.assertIn(f"前 {vf} 类", line)
        self.assertIn(f"累计占 {PD.jsfmt(r['bars'][vf - 1]['cum_pct'], 2)}%", line)


class JsFmt(unittest.TestCase):
    def test_same_as_page_fmt(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 node")
        src = (STATIC / "common.js").read_text(encoding="utf-8")
        m = re.search(r"const fmt = \(v, d = 4\) =>[\s\S]*?String\(v\)\);", src)
        self.assertIsNotNone(m, "common.js 里找不到 fmt")
        vals = [0, 3, 61.0, 1.5, -2.25, 0.00012, 0.0027, 91.75, 370.398, 125000.035, 123456.0, 3.2e16, 1e-9, 0.123456789]
        js = m.group(0) + f"\nconsole.log(JSON.stringify({json.dumps(vals)}.map(v => [fmt(v), fmt(v, 2)])));"
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30).stdout)
        self.assertEqual(out, [[PD.jsfmt(v), PD.jsfmt(v, 2)] for v in vals])


class RulesArl(unittest.TestCase):
    def test_resolve(self):
        r = PD.resolve("rules_arl", {})
        self.assertEqual(r["params"]["rules"], "we")
        self.assertIn("判异规则 西方电气 4 条", PD.defaults_text(r["defaults_used"]))
        r = PD.resolve("rules_arl", {"rules": [5, 1], "rule_params": {2: {"n": 7}}})
        self.assertEqual(r["params"]["rules"], [1, 5])
        self.assertEqual(r["params"]["rule_params"], {"2": {"n": 7}})
        for bad in ({"rules": []}, {"rules": ["x"]}, {"rules": "abc"}, {"rule_params": {"5": {"m": 9}}}):
            with self.subTest(bad=bad), self.assertRaises(PD.PageInputError):
                PD.resolve("rules_arl", bad)
        self.assertIsNone(PD.drivable("rules_arl", PD.resolve("rules_arl", {"rules": "nelson"})["params"]))
        self.assertIn("模拟次数", PD.drivable("rules_arl", PD.resolve("rules_arl", {"reps": 5000})["params"]))

    def test_summary_and_check(self):
        for args in ({"rules": "we"}, {"rules": "1"}, {"rules": [1, 2], "rule_params": {"2": {"n": 7}}}):
            p = PD.resolve("rules_arl", args)["params"]
            req = {"rules": p["rules"], **({"rule_params": p["rule_params"]} if p.get("rule_params") else {})}
            r = cc_api.rules_arl(dict(req))
            res, line = PD.summarize("rules_arl", req, r)
            with self.subTest(args=args):
                self.assertIn(f"ARL₀ ≈ {PD.jsfmt(r['arl'], 4)}", line)
                self.assertEqual(res["arl"], r["arl"])
                self.assertEqual(PD.verify("rules_arl", p, req), [])
        self.assertIn("规则 1、2、5、6", PD.summarize("rules_arl", {"rules": "we"}, cc_api.rules_arl({"rules": "we"}))[1])
        p = PD.resolve("rules_arl", {"rules": "we"})["params"]
        self.assertTrue(PD.verify("rules_arl", p, {"rules": "we", "rule_params": {"2": {"n": 9}}}))
        self.assertTrue(PD.verify("rules_arl", p, {"rules": [1, 2, 5, 6]}))


class Forecast(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = _data()

    def test_resolve(self):
        r = PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "arima"})
        p = r["params"]
        self.assertEqual((p["p"], p["d"], p["q"], p["max_order"], p["ic"], p["h"], p["level"], p["rules"]),
                         ("auto", "auto", "auto", 2, "bic", 12, 0.95, "we"))
        self.assertNotIn("seasonal", p)
        r = PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "holt_winters", "period": 12})
        self.assertEqual((r["params"]["seasonal"], r["params"]["trend_hw"]), ("add", True))   # 页面默认：有趋势、加法季节
        r = PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "regression"})
        self.assertEqual(r["params"]["trend"], "linear")
        r = PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "arima", "p": 1, "d": "1"})
        self.assertEqual((r["params"]["p"], r["params"]["d"]), ("1", "1"))
        with self.assertRaises(PD.PageInputError) as c:     # 页面默认加法季节，没给周期：没法算
            PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "holt_winters"})
        self.assertIn("period", str(c.exception))
        for bad in ({"model": "arima", "p": 6}, {"model": "arima", "d": 3}, {"model": "arima", "q": 1.5}, {"h": 300},
                    {"level": 0.3}, {"model": "zz"}, {"model": "holt_winters", "seasonal": "none", "alpha": 1.2},
                    {"model": "regression", "period": 1}, {"model": "gm11", "last": 2}):
            with self.subTest(bad=bad), self.assertRaises(PD.PageInputError):
                PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "arima", **bad})
        self.assertIsNone(PD.drivable("forecast", PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "arima",
                                                                          "p": 3})["params"]))
        self.assertIn("只到 3", PD.drivable("forecast", PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "arima",
                                                                               "p": 4})["params"]))
        self.assertIn("1、2、3", PD.drivable("forecast", PD.resolve("forecast", {"dataset": "d1", "column": "y", "model": "arima",
                                                                                "max_order": 0})["params"]))

    def test_summary_and_verify(self):
        for args in ({"model": "arima"}, {"model": "holt_winters", "period": 12, "h": 6}, {"model": "regression", "period": 12},
                     {"model": "gm11", "h": 0, "last": 20}):
            p = PD.resolve("forecast", {"dataset": self.ds, "column": "y", **args})["params"]
            req = dict(p)          # 页面请求和工具参数同名（forecast.js fcRequest）
            r = analysis.forecast(dict(req))
            res, line = PD.summarize("forecast", req, r)
            with self.subTest(args=args):
                self.assertTrue(line.startswith("在“预测”页用"))
                f = r["forecast"]
                if f.get("mean"):
                    self.assertIn(f"第 {f['index'][0]} 期 {PD.jsfmt(f['mean'][0])}", line)
                    self.assertIn(f"第 {f['index'][-1]} 期 {PD.jsfmt(f['mean'][-1])}", line)
                    if f.get("lo"):
                        self.assertIn(f"区间 {PD.jsfmt(f['lo'][0])}–{PD.jsfmt(f['hi'][0])}", line)
                    self.assertEqual(res["forecast_first"]["mean"], f["mean"][0])
                else:
                    self.assertIn("只做了拟合", line)
                n = sum(pn["n_flagged"] for pn in r["residual_chart"]["panels"])
                self.assertIn(f"残差控制图 {n} 个报警点" if n else "残差控制图没有报警点", line)
                self.assertNotIn("fitted", res)
                self.assertEqual(PD.verify("forecast", p, req), [])
        self.assertIn("ARIMA(", PD.summarize("forecast", {"column": "y"}, analysis.forecast(
            {"dataset": self.ds, "column": "y", "model": "arima"}))[1])
        self.assertTrue(PD.verify("forecast", p, dict(req, h=5)))


class ExplainAlarm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = _data()

    def test_resolve(self):
        r = PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a"]})
        p = r["params"]
        self.assertEqual((p["ref_rows"], p["method"], p["window"], p["arl0"]), (300, "auto", 200, 370))
        self.assertIn("370（单变量）", PD.defaults_text(r["defaults_used"]))
        self.assertEqual(PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a", "b"]})["params"]["arl0"], 200)
        self.assertEqual(PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a", "b"], "arl0": 500})["params"]["arl0"], 500)
        r = PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a"], "arl0": 5000})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        r = PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a"], "alarm": 130, "after": 100})
        self.assertNotIn("after", r["params"])
        self.assertTrue(any("用不上" in w for w in r["warnings"]))
        for bad in ({"columns": []}, {"window": 2}, {"ref_rows": 1}, {"arl0": 5}, {"similar_check": True},
                    {"label": "a"}, {"method": "zz"}):
            with self.subTest(bad=bad), self.assertRaises(PD.PageInputError):
                PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a"], **bad})
        self.assertIsNone(PD.drivable("explain_alarm", PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a"]})["params"]))
        self.assertIn("alpha", PD.drivable("explain_alarm", PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a"],
                                                                                        "alpha": 0.01})["params"]))
        self.assertIn("行标签", PD.drivable("explain_alarm", PD.resolve("explain_alarm", {"dataset": "d1", "columns": ["a"],
                                                                                       "row_label": "x"})["params"]))

    def test_summary_and_check(self):
        p = PD.resolve("explain_alarm", {"dataset": self.ds, "columns": ["a", "b"], "ref_rows": 100})["params"]
        req = dict(p)
        r = analysis.explain_alarm(dict(req))
        res, line = PD.summarize("explain_alarm", req, r)
        self.assertIn(f"解释了第 {r['alarm_label']} 行的报警（自动找到", line)
        self.assertIn(r["interpretation"]["zh"]["headline"], line)
        self.assertIn(f"之后的报警次数 {r['n_alarms']}", line)
        self.assertNotIn("stat", res)
        self.assertEqual(PD.verify("explain_alarm", p, req), [])
        self.assertTrue(PD.verify("explain_alarm", p, dict(req, after=50)))
        self.assertTrue(PD.verify("explain_alarm", p, dict(req, columns=["a"])))
        self.assertTrue(PD.verify("explain_alarm", p, dict(req, window=100)))


class MlMonitor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = _data()

    def test_resolve(self):
        r = PD.resolve("ml_monitor", {"dataset": "d1", "columns": ["a", "b"]})
        p = r["params"]
        self.assertEqual((p["method"], p["holdout"], p["n_paths"], p["seed"], p["params"]), ("isolation_forest", 0.3, 2000, 1, {}))
        txt = PD.defaults_text(r["defaults_used"])
        self.assertIn("多变量 200", txt)
        self.assertIn("前一半", txt)
        r = PD.resolve("ml_monitor", {"dataset": "d1", "columns": ["a"], "method": "knn", "params": {"k": 5}, "target_arl0": 3000})
        self.assertEqual(r["params"]["params"], {"k": 5})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        for bad in ({"method": "zz"}, {"params": {"k": 0}}, {"params": {"nope": 1}}, {"holdout": 0.9}, {"n_paths": 10},
                    {"columns": []}, {"columns": ["a", "a"]}, {"phase1": 5}):
            with self.subTest(bad=bad), self.assertRaises(PD.PageInputError):
                PD.resolve("ml_monitor", {"dataset": "d1", "columns": ["a"], "method": "knn", **bad})
        self.assertIsNone(PD.drivable("ml_monitor", PD.resolve("ml_monitor", {"dataset": "d1", "columns": ["a"]})["params"]))
        self.assertIn("训练样本量", PD.drivable("ml_monitor", PD.resolve(
            "ml_monitor", {"dataset": "d1", "columns": ["a"], "method": "knn", "params": {"n_train": 100}})["params"]))

    def test_summary_and_check(self):
        p = PD.resolve("ml_monitor", {"dataset": self.ds, "columns": ["a", "b"], "method": "knn", "n_paths": 300,
                                      "phase1": 100})["params"]
        defaults = {q["name"]: q["default"] for q in g_cc._ml_methods()["knn"]["params"]
                    if q["name"] != "n_train"}
        req = {k: v for k, v in p.items() if k != "params"}
        req["params"] = dict(defaults)          # 页面把这种方法的全部参数（默认值）都发出去
        r = ml_api.ml_monitor(dict(req))
        res, line = PD.summarize("ml_monitor", req, r)
        self.assertIn(f"控制限 h = {PD.jsfmt(r['h'], 4)}", line)
        if r["first_alarm"]:
            row = r["rows"][r["first_alarm"] - 1] if r.get("rows") else r["first_alarm"]   # 页面同样写法（mlcc.js）
            self.assertIn(f"首次报警在第 {row} 行，超限 {len(r['alarms'])} 点", line)
        self.assertEqual(res["n_alarms_phase2"], len(r["alarms"]))
        self.assertNotIn("stat", res)
        self.assertEqual(PD.verify("ml_monitor", p, req), [])
        self.assertTrue(PD.verify("ml_monitor", p, dict(req, params=dict(defaults, k=3))))
        self.assertTrue(PD.verify("ml_monitor", p, dict(req, seed=2)))


class Catalog(unittest.TestCase):
    def test_tools_in_catalog_and_agent(self):
        t = PD.catalog_text()
        for tool in ("rules_arl", "forecast", "explain_alarm", "ml_monitor"):
            self.assertIn(f"- {tool}（", t)
            self.assertIn(tool, PD.AGENT_TOOLS)
        for name in ("event_input", "other_after", "seasonal", "ref_rows", "holdout", "p：", "method："):
            self.assertIn(name, t)
        for api in ("/api/stats/rules_arl", "/api/stats/forecast", "/api/stats/alarm", "job:ml_monitor", "/api/ml/monitor"):
            self.assertIn(api, PD.CAPTURE_APIS)


if __name__ == "__main__":
    unittest.main()
