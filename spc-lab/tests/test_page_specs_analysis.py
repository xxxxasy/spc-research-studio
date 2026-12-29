"""AI 操作页面：“统计分析”页的七个页面工具（page_specs/g_analysis.py）。

每个工具测：补默认值（参数清单里的默认值 = index.html 里输入框的默认值）、超出常用范围的提醒、没法算的拒绝、
页面填不了时的原因（drivable）、页面请求核对（check）、一句话里的数字（用真的计算函数算一份结果，和页面同样的写法）、
窗口不在时按补好的参数在后台算；再用一个“假窗口”走一遍服务器来回（页面请求带动作编号 → 记下结果 → 总结）。
真实浏览器里的填表、点运行在 tests_e2e/test_drive_analysis.py。"""
import html
import json
import os
import re
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from tests.test_assistant import A, AssistantBase
from spc_lab.studio import analysis, page_drive as PD, quality_api as Q
from spc_lab.studio.page_specs import g_analysis as G
from spc_lab.studio.server import make_server
from spc_lab.studio.store import STORE
from tests.test_page_drive import http

INDEX = Path(PD.__file__).resolve().parent / "static" / "index.html"
TOOLS = ("normality_test", "capability_analysis", "hypothesis_test", "capability_nonnormal", "capability_sixpack",
         "tolerance_interval", "rational_subgroup")


def page_default(el_id):
    """index.html 里输入框 / 下拉框刚打开时的值（input 的 value；select 的 selected 或第一个 option）。"""
    src = INDEX.read_text("utf-8")
    m = re.search(r'<(input|select)\b[^>]*\bid="%s"[^>]*>' % re.escape(el_id), src)
    assert m, el_id
    if m.group(1) == "input":
        v = re.search(r'\bvalue="([^"]*)"', m.group(0))
        return html.unescape(v.group(1)) if v else ""
    body = src[m.end():src.index("</select>", m.end())]
    opts = re.findall(r'<option\b([^>]*)>', body)
    for o in opts:
        if "selected" in o:
            return re.search(r'value="([^"]*)"', o).group(1)
    return re.search(r'value="([^"]*)"', opts[0]).group(1)


def options(el_id):
    src = INDEX.read_text("utf-8")
    m = re.search(r'<select\b[^>]*\bid="%s"[^>]*>' % re.escape(el_id), src)
    body = src[m.end():src.index("</select>", m.end())]
    return re.findall(r'<option\b[^>]*value="([^"]*)"', body)


def num(s):
    return float(s) if s not in ("", None) else None


class Data:
    @staticmethod
    def make():
        rng = np.random.default_rng(20251229)
        x = rng.normal(50, 2, 120)
        y = x + rng.normal(0.6, 1, 120)
        z = rng.normal(51, 3, 120)
        w = rng.gamma(2.5, 1.2, 120)
        g = ["甲"] * 60 + ["乙"] * 60
        sg = [f"s{i // 4}" for i in range(120)]
        e = (rng.random(120) < 0.25).astype(float)
        return STORE.add("统计分析页测试", {"x": x, "y": y, "z": z, "w": w, "g": g, "sg": sg, "e": e}, "imported").id


def page_req(tool, p):
    """按 analysis.js 的 analysisRequest 构造页面请求（和 pagedrive_analysis.js 的填法一致）。"""
    base = {"dataset": p.get("dataset"), "column": p.get("column")}
    sub = G._subgroup_req(p)
    if tool == "normality_test":
        return base
    if tool == "capability_analysis":
        return {**base, "lsl": p.get("lsl"), "usl": p.get("usl"), "target": p.get("target"), "subgroup": sub,
                "within": p["within"], "transform": p["transform"], "lambda": p.get("lambda"), "conf": p["conf"],
                "ci_bound": p["ci_bound"]}
    if tool == "capability_nonnormal":
        return {**base, "lsl": p.get("lsl"), "usl": p.get("usl"), "dist": p["dist"]}
    if tool == "capability_sixpack":
        return {**base, "lsl": p.get("lsl"), "usl": p.get("usl"), "target": p.get("target"), "subgroup": sub,
                "within": p["within"], "conf": p["conf"]}
    if tool == "rational_subgroup":
        return {**base, "subgroup": sub}
    if tool == "tolerance_interval":
        return {**base, "p": p["p"], "conf": p["conf"], "sides": p["sides"], "method": p.get("method", "exact")}
    return G.test_page_request(p)


class DefaultsMatchPage(unittest.TestCase):
    """参数清单里的默认值和页面输入框一致（去 index.html 里核对，不凭印象）。"""

    def spec(self, tool):
        return {p["name"]: p for p in PD.PAGES[tool]["params"]}

    def test_capability_defaults(self):
        sp = self.spec("capability_analysis")
        self.assertEqual(sp["within"]["default"], page_default("anWithin"))
        self.assertEqual(sp["transform"]["default"], page_default("anTransform"))
        self.assertEqual(sp["conf"]["default"], num(page_default("anCapConf")))
        self.assertEqual(sp["ci_bound"]["default"], page_default("anCapBound"))
        self.assertEqual(page_default("anSubMode"), "none")          # 子组默认“单值数据”：清单里不填子组
        for k in ("lsl", "usl", "target", "lambda", "subgroup_size", "subgroup_column"):
            self.assertIsNone(sp[k]["default"], k)
        self.assertEqual(page_default("anLsl"), "")
        self.assertEqual(page_default("anLam"), "")
        # 页面上有的选项都在清单里；清单里页面没有的（pooled、mr）由 drivable 交给后台
        self.assertTrue(set(options("anWithin")) <= set(sp["within"]["choices"]))
        self.assertEqual(set(sp["within"]["choices"]) - set(options("anWithin")), {"pooled", "mr"})
        self.assertEqual(set(options("anTransform")), set(sp["transform"]["choices"]))
        self.assertEqual(set(options("anCapBound")), set(sp["ci_bound"]["choices"]))

    def test_sixpack_and_nonnormal_defaults(self):
        sp = self.spec("capability_sixpack")
        self.assertEqual(sp["within"]["default"], page_default("anWithin"))
        self.assertEqual(sp["conf"]["default"], num(page_default("anCapConf")))
        nn = self.spec("capability_nonnormal")
        self.assertEqual(nn["dist"]["default"], page_default("anDist"))
        self.assertEqual(set(options("anDist")), set(nn["dist"]["choices"]))

    def test_tolerance_defaults(self):
        sp = self.spec("tolerance_interval")
        self.assertEqual(sp["p"]["default"], num(page_default("anTolP")))
        self.assertEqual(sp["conf"]["default"], num(page_default("anTolConf")))
        self.assertEqual(sp["sides"]["default"], page_default("anTolSides"))
        self.assertEqual(sp["method"]["default"], page_default("anTolMethod"))
        self.assertEqual(set(options("anTolSides")), set(sp["sides"]["choices"]))
        self.assertEqual(set(options("anTolMethod")), set(sp["method"]["choices"]))

    def test_test_defaults(self):
        sp = self.spec("hypothesis_test")
        self.assertEqual(sp["test"]["default"], page_default("anTest"))
        self.assertEqual(set(options("anTest")), set(sp["test"]["choices"]))
        self.assertEqual(sp["alternative"]["default"], page_default("anAlt"))
        self.assertEqual(sp["conf"]["default"], num(page_default("anConf")))
        self.assertEqual(sp["equal_var"]["default"], page_default("anEq") == "1")
        self.assertEqual(sp["method"]["default"], page_default("anMethod"))
        # 假设值：换检验时页面填 TEST_FORM 的 h0Default（没有就 0）
        js = (INDEX.parent / "analysis.js").read_text("utf-8")
        h0def = dict(re.findall(r'(\w+): \{[^}]*h0Default: ([\d.]+)', js))
        self.assertEqual(sp["p0"]["default"], float(h0def["prop_one"]))
        self.assertEqual(sp["sigma0"]["default"], float(h0def["var_one"]))
        for k in ("mu0", "diff0", "m0"):
            self.assertEqual(sp[k]["default"], 0.0, k)
        self.assertEqual(page_default("anH0"), "0")
        self.assertEqual(G.H0_KEY, {"t_one": "mu0", "t_two": "diff0", "t_paired": "diff0", "prop_one": "p0",
                                    "var_one": "sigma0", "sign": "m0", "wilcoxon": "m0"})
        # JS 一侧的默认表和 index.html 一致
        drv = (INDEX.parent / "pagedrive_analysis.js").read_text("utf-8")
        block = drv[drv.index("const AN_DEFAULTS"):drv.index("};", drv.index("const AN_DEFAULTS"))]
        for k, v in re.findall(r'(an\w+): "([^"]*)"', block):
            self.assertEqual(v, page_default(k), k)

    def test_every_tool_is_on_the_analysis_page(self):
        for t in TOOLS:
            self.assertEqual(PD.PAGES[t]["page"], "analysis")
            self.assertIn(t, PD.AGENT_TOOLS)
        self.assertIn("job:nonnormal", PD.CAPTURE_APIS)
        self.assertIn("/api/stats/capability_nonnormal", PD.CAPTURE_APIS)


class ResolveTests(unittest.TestCase):
    def test_normality(self):
        r = PD.resolve("normality_test", {"dataset": "d1", "column": "x"})
        self.assertEqual(r["params"], {"dataset": "d1", "column": "x"})
        self.assertEqual(r["defaults_used"], [])
        with self.assertRaises(PD.PageInputError):
            PD.resolve("normality_test", {"dataset": "d1"})

    def test_capability_defaults_warn_hard(self):
        r = PD.resolve("capability_analysis", {"dataset": "d1", "column": "x", "usl": 56})
        p = r["params"]
        self.assertEqual((p["within"], p["transform"], p["conf"], p["ci_bound"]), ("auto", "none", 0.95, "two"))
        names = [u["name"] for u in r["defaults_used"]]
        self.assertEqual(set(names), {"within", "transform", "conf", "ci_bound", "subgroup"})
        self.assertNotIn("lambda", names)
        r = PD.resolve("capability_analysis", {"dataset": "d1", "column": "x", "usl": 56, "transform": "boxcox"})
        self.assertIn("lambda", [u["name"] for u in r["defaults_used"]])
        r = PD.resolve("capability_analysis", {"dataset": "d1", "column": "x", "lsl": 44, "usl": 56, "subgroup_size": 40})
        self.assertTrue(any("子组大小" in w and "超出常用范围" in w for w in r["warnings"]))
        r = PD.resolve("capability_analysis", {"dataset": "d1", "column": "x", "lsl": 44, "conf": 0.999})
        self.assertTrue(any("置信水平" in w for w in r["warnings"]))
        r = PD.resolve("capability_analysis", {"dataset": "d1", "column": "x", "lsl": 44, "subgroup_column": "sg",
                                               "subgroup_size": 4})
        self.assertNotIn("subgroup_size", r["params"])
        self.assertTrue(any("子组大小没用上" in w for w in r["warnings"]))
        for bad in ({"usl": 56, "conf": 1.2}, {"usl": 56, "subgroup_size": 1}, {"lsl": 56, "usl": 44}, {},
                    {"usl": 56, "transform": "boxcox", "lambda": 9}, {"usl": 56, "ci_bound": "upper"}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("capability_analysis", {"dataset": "d1", "column": "x", **bad})

    def test_tests_defaults_by_kind(self):
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "x", "test": "t_one"})
        self.assertEqual(r["params"]["mu0"], 0.0)
        self.assertEqual({u["name"] for u in r["defaults_used"]}, {"mu0", "alternative", "conf"})
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "x", "test": "var_one"})
        self.assertEqual(r["params"]["sigma0"], 1.0)
        self.assertNotIn("mu0", r["params"])
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "e", "test": "prop_one"})
        self.assertEqual((r["params"]["p0"], r["params"]["method"]), (0.5, "exact"))
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "x", "by": "g", "test": "t_two"})
        self.assertEqual((r["params"]["diff0"], r["params"]["equal_var"]), (0.0, False))
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "x", "by": "g", "test": "levene"})
        self.assertEqual({u["name"] for u in r["defaults_used"]}, set())      # 等方差检验没有假设值、备择假设、置信水平
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "x"})
        self.assertEqual(r["params"]["test"], "t_one")                         # 没说检验：页面默认单样本 t
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "x", "test": "t_one", "conf": 0.6})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))

    def test_tests_data_layouts(self):
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "test": "t_two", "columns": ["x", "z"]})
        self.assertEqual((r["params"]["column"], r["params"]["column2"]), ("x", "z"))
        self.assertNotIn("columns", r["params"])
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "test": "anova", "column": "x", "column2": "z"})
        self.assertEqual(r["params"]["columns"], ["x", "z"])
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "test": "anova", "columns": ["x", "y", "z"]})
        self.assertEqual(r["params"]["columns"], ["x", "y", "z"])
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "test": "t_two", "column": "x", "by": "g", "column2": "z"})
        self.assertNotIn("column2", r["params"])
        self.assertTrue(any("按分组列分组" in w for w in r["warnings"]))
        r = PD.resolve("hypothesis_test", {"test": "prop_two", "summary": {"k1": 3, "n1": 40, "k2": 9.0, "n2": 40}})
        self.assertEqual(r["params"]["summary"], {"k1": 3, "n1": 40, "k2": 9, "n2": 40})
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "e", "test": "prop_one", "event": 1})
        self.assertEqual(r["params"]["event"], "1")
        r = PD.resolve("hypothesis_test", {"dataset": "d1", "column": "x", "by": "g", "test": "t_two", "equal_var": "true"})
        self.assertIs(r["params"]["equal_var"], True)

    def test_tests_refused(self):
        bad = [{"test": "t_two", "column": "x"},                                   # 没有第二组
               {"test": "t_paired", "column": "x"},                                # 配对没有第 2 列
               {"test": "anova", "column": "x"},
               {"test": "var_one", "column": "x", "sigma0": 0},
               {"test": "var_one", "column": "x", "sigma0": -1},
               {"test": "prop_one", "column": "e", "p0": 1},
               {"test": "prop_one", "column": "e", "p0": 0},
               {"test": "t_one", "column": "x", "conf": 1},
               {"test": "t_one", "column": "x", "alternative": "both"},
               {"test": "ztest", "column": "x"},
               {"test": "prop_one", "summary": {"k": 12, "n": 10}},
               {"test": "prop_one", "summary": {"k": 1.5, "n": 10}},
               {"test": "prop_two", "summary": {"k1": 1, "n1": 10}},
               {"test": "t_one", "summary": {"k": 1, "n": 10}},
               {"test": "t_two", "column": "x", "by": "g", "equal_var": "maybe"}]
        for b in bad:
            with self.assertRaises(PD.PageInputError, msg=b):
                PD.resolve("hypothesis_test", {"dataset": "d1", **b})

    def test_nonnormal_tolerance_rational(self):
        r = PD.resolve("capability_nonnormal", {"dataset": "d1", "column": "w", "usl": 9})
        self.assertEqual(r["params"]["dist"], "auto")
        self.assertEqual([u["name"] for u in r["defaults_used"]], ["dist"])
        with self.assertRaises(PD.PageInputError):
            PD.resolve("capability_nonnormal", {"dataset": "d1", "column": "w", "usl": 9, "dist": "cauchy"})
        with self.assertRaises(PD.PageInputError):
            PD.resolve("capability_nonnormal", {"dataset": "d1", "column": "w"})
        r = PD.resolve("tolerance_interval", {"dataset": "d1", "column": "x"})
        p = r["params"]
        self.assertEqual((p["p"], p["conf"], p["sides"], p["method"]), (0.9, 0.95, "two", "exact"))
        r = PD.resolve("tolerance_interval", {"dataset": "d1", "column": "x", "sides": "upper"})
        self.assertNotIn("method", r["params"])                  # 单侧区间不用 k 因子算法，不说用了默认
        r = PD.resolve("tolerance_interval", {"dataset": "d1", "column": "x", "sides": "upper", "method": "howe"})
        self.assertTrue(any("没用上" in w for w in r["warnings"]))
        r = PD.resolve("tolerance_interval", {"dataset": "d1", "column": "x", "p": 0.9995})
        self.assertTrue(any("覆盖比例" in w for w in r["warnings"]))
        for b in ({"p": 1}, {"p": 0.3}, {"conf": 1}, {"method": "nonparametric"}, {"sides": "both"}):
            with self.assertRaises(PD.PageInputError, msg=b):
                PD.resolve("tolerance_interval", {"dataset": "d1", "column": "x", **b})
        r = PD.resolve("rational_subgroup", {"dataset": "d1", "column": "x", "subgroup_size": 4})
        self.assertEqual(r["params"]["subgroup_size"], 4)
        with self.assertRaises(PD.PageInputError) as c:
            PD.resolve("rational_subgroup", {"dataset": "d1", "column": "x"})
        self.assertIn("子组", str(c.exception))
        with self.assertRaises(PD.PageInputError):
            PD.resolve("rational_subgroup", {"dataset": "d1", "column": "x", "subgroup_size": 2.5})


class DrivableTests(unittest.TestCase):
    def d(self, tool, args):
        return PD.drivable(tool, PD.resolve(tool, args)["params"])

    def test_on_page(self):
        self.assertIsNone(self.d("normality_test", {"dataset": "d1", "column": "x"}))
        self.assertIsNone(self.d("capability_analysis", {"dataset": "d1", "column": "x", "usl": 3, "within": "rbar",
                                                         "subgroup_size": 4}))
        for t in G.TEST_NAMES:
            a = {"dataset": "d1", "column": "x", "test": t}
            if t in G.TWO_GROUP + G.MULTI:
                a["by"] = "g"
            if t in G.PAIRED:
                a["column2"] = "y"
            self.assertIsNone(self.d("hypothesis_test", a), t)
        self.assertIsNone(self.d("hypothesis_test", {"test": "prop_two", "summary": {"k1": 1, "n1": 9, "k2": 2, "n2": 9}}))
        self.assertIsNone(self.d("hypothesis_test", {"dataset": "d1", "column": "x", "column2": "y", "test": "wilcoxon"}))

    def test_not_on_page(self):
        self.assertIn("组内标准差", self.d("capability_analysis", {"dataset": "d1", "column": "x", "usl": 3, "within": "pooled"}))
        self.assertIn("组内标准差", self.d("capability_sixpack", {"dataset": "d1", "column": "x", "usl": 3, "within": "mr"}))
        self.assertIn("参与比较的分布", self.d("capability_nonnormal", {"dataset": "d1", "column": "w", "usl": 3,
                                                                       "dists": ["gamma", "weibull"]}))
        self.assertIn("不合并", self.d("hypothesis_test", {"dataset": "d1", "column": "e", "by": "g", "test": "prop_two",
                                                          "pooled": False}))
        self.assertIsNone(self.d("hypothesis_test", {"dataset": "d1", "column": "e", "by": "g", "test": "prop_two",
                                                     "pooled": True}))
        self.assertIn("配对", self.d("hypothesis_test", {"dataset": "d1", "column": "x", "column2": "y", "by": "g",
                                                        "test": "t_paired"}))
        self.assertIn("正好两组", self.d("hypothesis_test", {"dataset": "d1", "columns": ["x", "y", "z"], "test": "t_two"}))
        self.assertIn("只用一列", self.d("hypothesis_test", {"dataset": "d1", "column": "x", "by": "g", "test": "t_one"}))


class SummaryAndCheck(AssistantBase):
    """用真的计算函数算一份结果：一句话里的数字和页面显示的写法一致；页面请求核对。"""

    def setUp(self):
        super().setUp()
        self.ds = Data.make()

    def page_req(self, tool, p):
        return page_req(tool, p)

    def run_tool(self, tool, args, fn):
        r = PD.resolve(tool, {"dataset": self.ds, **args})
        req = self.page_req(tool, r["params"])
        self.assertEqual(PD.verify(tool, r["params"], req), [], (tool, args))
        res = fn(req)
        out, line = PD.summarize(tool, req, res)
        json.dumps(out)
        self.assertTrue(line.startswith("在“统计分析”页"), line)
        self.assertLess(len(json.dumps(out, ensure_ascii=False)), 12000)
        return r, req, res, out, line

    def test_jsfmt_like_page(self):
        self.assertEqual(G.jsfmt(0.5656629), "0.5657")
        self.assertEqual(G.jsfmt(0.89423, 3), "0.894")
        self.assertEqual(G.jsfmt(2.0), "2")
        self.assertEqual(G.jsfmt(2.217e-209), "2.217e-209")
        self.assertEqual(G.jsfmt(0.000123456), "1.235e-4")
        self.assertEqual(G.jsfmt(125000.0351), "125000.0351")
        self.assertEqual(G.jsfmt(None), "—")
        self.assertEqual(G.verdict(0.03, 0.95), "p = 0.0300 < 0.05：在 5% 水平上拒绝原假设。")
        self.assertEqual(G.verdict(0.03, 0.99), "p = 0.0300 ≥ 0.01：没有足够证据拒绝原假设。")
        self.assertEqual(G.verdict(0.2, 0.9), "p = 0.2000 ≥ 0.1：没有足够证据拒绝原假设。")

    def test_normality_line(self):
        _, _, res, out, line = self.run_tool("normality_test", {"column": "x"}, analysis.normality)
        sw, ad = res["shapiro_wilk"], res["anderson_darling"]
        self.assertIn(f"W = {G.jsfmt(sw['W'])}，p = {G.jsfmt(sw['p'])}", line)
        self.assertIn(f"A² = {G.jsfmt(ad['A2'])}，p = {G.jsfmt(ad['p'])}", line)
        self.assertNotIn("plot", out)

    def test_capability_line(self):
        _, req, res, out, line = self.run_tool("capability_analysis", {"column": "x", "lsl": 44, "usl": 56,
                                                                       "subgroup_column": "sg"}, analysis.capability)
        self.assertEqual(req["subgroup"], {"column": "sg"})
        for k, v in (("Cp", res["within"]["Cp"]), ("Cpk", res["within"]["Cpk"]), ("Pp", res["overall"]["Pp"]),
                     ("Ppk", res["overall"]["Ppk"])):
            self.assertIn(f"{k} = {G.jsfmt(v, 3)}", line)
        self.assertIn(f"{res['subgroups']['count']} 个子组", line)
        self.assertIn(f"{G.jsfmt(res['ppm']['expected_overall']['total'], 1)} PPM", line)
        self.assertNotIn("histogram", out)
        # 单侧规格：Cp / Pp 没有，不写
        _, _, res, _, line = self.run_tool("capability_analysis", {"column": "x", "usl": 56, "transform": "boxcox"},
                                           analysis.capability)
        self.assertNotIn("Cp =", line)
        self.assertIn(f"Cpk = {G.jsfmt(res['within']['Cpk'], 3)}", line)
        self.assertIn("Box-Cox λ", line)

    def test_check_finds_differences(self):
        r = PD.resolve("capability_analysis", {"dataset": self.ds, "column": "x", "lsl": 44, "usl": 56, "subgroup_size": 4})
        req = self.page_req("capability_analysis", r["params"])
        self.assertEqual(PD.verify("capability_analysis", r["params"], req), [])
        for k, v in (("lsl", 45), ("usl", None), ("subgroup", None), ("subgroup", {"size": 5}), ("conf", 0.9),
                     ("target", 50), ("within", "rbar"), ("lambda", 0.5)):
            bad = dict(req, **{k: v})
            self.assertTrue(PD.verify("capability_analysis", r["params"], bad), (k, v))
        r = PD.resolve("hypothesis_test", {"dataset": self.ds, "column": "x", "by": "g", "test": "t_two", "diff0": 0.5})
        req = self.page_req("hypothesis_test", r["params"])
        self.assertEqual(PD.verify("hypothesis_test", r["params"], req), [])
        for k, v in (("diff0", 0), ("by", "sg"), ("equal_var", True), ("alternative", "less"), ("column2", "y")):
            self.assertTrue(PD.verify("hypothesis_test", r["params"], dict(req, **{k: v})), (k, v))
        r = PD.resolve("hypothesis_test", {"dataset": self.ds, "test": "anova", "columns": ["x", "y", "z"]})
        req = self.page_req("hypothesis_test", r["params"])
        self.assertEqual(PD.verify("hypothesis_test", r["params"], dict(req, columns=["z", "x", "y"], column="w")), [])
        self.assertTrue(PD.verify("hypothesis_test", r["params"], dict(req, columns=["x", "y"])))
        # 汇总数：页面请求里留着的分组列不核对
        r = PD.resolve("hypothesis_test", {"test": "prop_two", "summary": {"k1": 3, "n1": 40, "k2": 9, "n2": 40}})
        req = self.page_req("hypothesis_test", r["params"])
        self.assertEqual(PD.verify("hypothesis_test", r["params"], dict(req, by="g", column="x", dataset=self.ds)), [])
        self.assertTrue(PD.verify("hypothesis_test", r["params"], dict(req, summary={"k1": 3, "n1": 40, "k2": 9, "n2": 41})))
        r = PD.resolve("tolerance_interval", {"dataset": self.ds, "column": "x", "sides": "lower"})
        req = self.page_req("tolerance_interval", r["params"])
        self.assertEqual(PD.verify("tolerance_interval", r["params"], dict(req, method="howe")), [])   # 单侧不用 k 算法
        self.assertTrue(PD.verify("tolerance_interval", r["params"], dict(req, p=0.95)))
        r = PD.resolve("rational_subgroup", {"dataset": self.ds, "column": "x", "subgroup_column": "sg"})
        req = self.page_req("rational_subgroup", r["params"])
        self.assertTrue(PD.verify("rational_subgroup", r["params"], dict(req, subgroup={"size": 4})))
        r = PD.resolve("capability_nonnormal", {"dataset": self.ds, "column": "w", "usl": 9, "dist": "gamma"})
        req = self.page_req("capability_nonnormal", r["params"])
        self.assertTrue(PD.verify("capability_nonnormal", r["params"], dict(req, dist="auto")))
        self.assertTrue(PD.verify("capability_nonnormal", r["params"], dict(req, lsl=1)))
        self.assertTrue(PD.verify("normality_test", {"dataset": self.ds, "column": "x"}, {"dataset": self.ds, "column": "y"}))

    def test_every_test_kind(self):
        cases = {
            "t_one": {"column": "x", "mu0": 50}, "t_two": {"column": "x", "by": "g"},
            "t_paired": {"column": "x", "column2": "y", "diff0": -0.5}, "anova": {"columns": ["x", "y", "z"]},
            "welch_anova": {"column": "x", "by": "g"}, "prop_one": {"column": "e", "p0": 0.3},
            "prop_two": {"summary": {"k1": 5, "n1": 50, "k2": 14, "n2": 50}}, "var_one": {"column": "x", "sigma0": 2},
            "var_two": {"column": "x", "column2": "z"}, "levene": {"column": "x", "by": "g"},
            "sign": {"column": "x", "m0": 50, "alternative": "greater"}, "wilcoxon": {"column": "x", "column2": "y"},
            "mann_whitney": {"column": "x", "column2": "z", "conf": 0.9},
        }
        self.assertEqual(set(cases), set(G.TEST_NAMES))
        for t, a in cases.items():
            _, req, res, out, line = self.run_tool("hypothesis_test", {"test": t, **a}, analysis.hypothesis_test)
            st = res["statistic"]
            self.assertIn(f"{st['name']} = {G.jsfmt(st['value'], 4)}", line, t)
            self.assertIn(G.verdict(res["p"], res.get("conf")).rstrip("。"), line, t)
            self.assertIn(res["name"], line, t)
            self.assertEqual(out["conclusion"], G.verdict(res["p"], res.get("conf")))
            if t in G.H0_KEY:
                self.assertIn(G._fmt(req[G.H0_KEY[t]]), line, t)

    def test_nonnormal_sixpack_tolerance_rational_lines(self):
        _, _, res, out, line = self.run_tool("capability_nonnormal", {"column": "w", "usl": 9}, Q.nonnormal)
        self.assertIn(f"Ppk = {G.jsfmt(res['indices']['percentile']['Ppk'], 3)}", line)
        self.assertIn(res["dist_name"]["zh"], line)
        self.assertIn("自动选出", line)
        self.assertIn(f"{G.jsfmt(res['ppm']['expected']['total'], 1)} PPM", line)
        self.assertNotIn("probplot", out)
        _, _, res, out, line = self.run_tool("capability_sixpack", {"column": "x", "lsl": 44, "usl": 56, "subgroup_size": 4},
                                             Q.sixpack)
        c = res["capability"]
        self.assertIn(f"Cpk = {G.jsfmt(c['within']['Cpk'], 3)}", line)
        self.assertIn(f"Ppk = {G.jsfmt(c['overall']['Ppk'], 3)}", line)
        self.assertIn(f"超限 {res['n_out_top']} 点", line)
        self.assertNotIn("charts", out)
        _, _, res, out, line = self.run_tool("tolerance_interval", {"column": "x", "p": 0.99}, Q.tolerance_interval)
        nm = res["normal"]
        self.assertIn(f"正态 [{G.jsfmt(nm['lower'], 4)}, {G.jsfmt(nm['upper'], 4)}]（k = {G.jsfmt(nm['k'], 4)}）", line)
        self.assertIn("p = 0.9900", line)
        _, _, res, out, line = self.run_tool("tolerance_interval", {"column": "x", "sides": "upper"}, Q.tolerance_interval)
        self.assertIn(f"正态 [−∞, {G.jsfmt(res['normal']['upper'], 4)}]", line)
        _, _, res, out, line = self.run_tool("rational_subgroup", {"column": "x", "subgroup_column": "sg"}, Q.rational)
        self.assertIn(f"{res['k']} 个子组", line)
        self.assertIn(f"= {G.jsfmt(res['ratio_means'], 3)}", line)
        self.assertIn(f"p = {G.jsfmt(res['anova']['p'], 4)}", line)

    def test_background_uses_resolved_params(self):
        """窗口不在时调用方按补好的参数在后台算（assistant.run_on_page_or_tool → run_tool(prep["params"])）。"""
        cases = [("normality_test", {"column": "x"}), ("capability_analysis", {"column": "x", "lsl": 44, "usl": 56,
                                                                               "subgroup_size": 4}),
                 ("hypothesis_test", {"test": "t_two", "column": "x", "by": "g"}),
                 ("hypothesis_test", {"test": "anova", "column": "x", "column2": "z"}),
                 ("hypothesis_test", {"test": "prop_two", "summary": {"k1": 5, "n1": 50, "k2": 14, "n2": 50}}),
                 ("capability_nonnormal", {"column": "w", "usl": 9}),
                 ("capability_sixpack", {"column": "x", "lsl": 44, "usl": 56, "subgroup_column": "sg"}),
                 ("tolerance_interval", {"column": "x"}), ("rational_subgroup", {"column": "x", "subgroup_size": 4})]
        for tool, a in cases:
            prep = PD.resolve(tool, {"dataset": self.ds, **a})
            ok, text = A.run_tool(tool, prep["params"], raw_rows=False)
            self.assertTrue(ok, (tool, text[:300]))
            self.assertNotIn('"error"', text[:40], tool)


# ---------------------------------------------------------------- 假窗口：服务器来回
class FakeAnalysisWindow:
    """代替网页：取动作，像统计分析页那样带编号调接口（非正态能力走后台任务），报告做完。"""

    def __init__(self, port, make_req):
        self.port, self.make_req = port, make_req
        self.stop, self.seen = False, []
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def loop(self):
        while not self.stop:
            code, r = http(self.port, "/api/drive/next", {"wait": 1})
            act = r.get("action") if code == 200 else None
            if not act:
                continue
            self.seen.append(act)
            hdr = {PD.DRIVE_HEADER: act["id"]}
            url, req = self.make_req(act["tool"], act["params"])
            if url == "job":
                code, j = http(self.port, "/api/jobs/start", {"kind": "nonnormal", "payload": req}, hdr)
                st = {}
                for _ in range(600):
                    code, st = http(self.port, "/api/jobs/status", {"job_id": j.get("job_id")})
                    if st.get("state") in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.1)
                ok, err = st.get("state") == "done", st.get("error", "")
            else:
                code, res = http(self.port, url, req, hdr)
                ok, err = code == 200, res.get("error", "")
            http(self.port, "/api/drive/done", {"id": act["id"], "ok": ok, "error": err})


class RoundTrip(AssistantBase):
    def setUp(self):
        super().setUp()
        os.environ["SPC_LAB_NO_LAUNCH_TOKEN"] = "1"
        self.httpd = make_server(0)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        PD.STATE.__init__()
        self.ds = Data.make()
        urls = {"normality_test": "/api/stats/normality", "capability_analysis": "/api/stats/capability",
                "hypothesis_test": "/api/stats/test", "capability_nonnormal": "job", "capability_sixpack": "/api/stats/sixpack",
                "tolerance_interval": "/api/stats/tolerance", "rational_subgroup": "/api/stats/rational"}
        self.tamper = {}
        self.win = FakeAnalysisWindow(self.port, lambda t, p: (urls[t], {**page_req(t, p), **self.tamper}))
        for _ in range(50):
            if PD.window_open():
                break
            time.sleep(0.05)

    def tearDown(self):
        self.win.stop = True
        self.win.th.join(5)
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def test_each_tool_round_trip(self):
        cases = [("normality_test", {"column": "x"}, "正态性检验"),
                 ("capability_analysis", {"column": "x", "lsl": 44, "usl": 56}, "Cpk = "),
                 ("hypothesis_test", {"test": "t_one", "column": "x", "mu0": 50}, "单样本 t 检验"),
                 ("capability_nonnormal", {"column": "w", "usl": 9}, "非正态过程能力"),
                 ("capability_sixpack", {"column": "x", "lsl": 44, "usl": 56}, "能力六合图"),
                 ("tolerance_interval", {"column": "x"}, "容差区间"),
                 ("rational_subgroup", {"column": "x", "subgroup_size": 4}, "合理子组检验")]
        for tool, a, word in cases:
            r = PD.run_on_page(tool, {"dataset": self.ds, **a}, source="agent")
            self.assertTrue(r["ok"], (tool, r))
            self.assertIn(word, r["line"], tool)
            self.assertTrue(r["tool_result"]["on_page"])
            self.assertEqual(r["page"], "analysis")
        self.assertEqual([a["tool"] for a in self.win.seen], [c[0] for c in cases])

    def test_page_used_other_settings(self):
        self.tamper = {"lsl": 45}
        r = PD.run_on_page("capability_analysis", {"dataset": self.ds, "column": "x", "lsl": 44, "usl": 56}, source="agent")
        self.assertFalse(r["ok"])
        self.assertIn("页面上实际用的设置和要求的不一样", r["line"])

    def test_page_error_is_passed_through(self):
        r = PD.run_on_page("capability_analysis", {"dataset": self.ds, "column": "g", "usl": 56}, source="agent")
        self.assertFalse(r["ok"])
        self.assertIn("没有算出结果", r["line"])

    def test_agent_call_text(self):
        out = PD.agent_call({"tool": "tolerance_interval", "args": {"dataset": self.ds, "column": "x", "p": 0.9995}})
        self.assertTrue(out["ok"], out)
        first = out["text"].split("\n")
        self.assertIn("容差区间", first[0])
        self.assertTrue(any("没指定的参数按页面默认值" in x and "置信水平 0.95" in x for x in first))
        self.assertTrue(any("超出常用范围" in x for x in first))
        out = PD.agent_call({"tool": "tolerance_interval", "args": {"dataset": self.ds, "column": "x", "p": 1.5}})
        self.assertFalse(out["ok"])
        self.assertIn("没法计算", out["text"])


if __name__ == "__main__":
    unittest.main()
