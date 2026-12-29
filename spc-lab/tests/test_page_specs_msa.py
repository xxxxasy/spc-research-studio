"""AI 操作页面：“多元与测量系统”页的七个工具（page_specs/g_msa.py）。

测参数清单（默认值和页面 index.html 里的一致、超出常用范围的提醒、没法算的拒绝、必填的列）、drivable（页面上没有的输入框）、
summarize（用真的计算函数算一份结果，看那句话里的数字和结果一致）、check（页面实际发出的请求和要求的参数核对），
最后用一个“假窗口”按页面 msaRequest() 的写法带着动作编号调页面接口，走一遍 run_on_page。
真实浏览器里的填表、点运行在 tests_e2e/test_drive_msa.py 里测。"""
import re
import threading
import time
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from tests.test_page_drive import DriveBase, http
from spc_lab.studio import analysis, page_drive as PD, quality_api, samples
from spc_lab.studio.page_specs import g_msa as G
from spc_lab.studio.store import STORE

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
TOOLS = ("multivariate_chart", "gauge_rr", "gauge_nested", "attribute_agreement", "gauge_linearity", "gauge_type1", "anova_glm")


# ---------------------------------------------------------------- 测试用的模拟数据（不是用户数据）
def add_nested():
    rng = np.random.default_rng(71)
    part, op, y = [], [], []
    for o in "ABC":
        for i in range(5):
            base = rng.normal(0, 1.0)
            for _ in range(2):
                part.append(f"{o}{i + 1}"); op.append(o); y.append(round(50 + base + rng.normal(0, 0.15), 4))
    return STORE.add("测试：嵌套量具", OrderedDict([("part", part), ("operator", op), ("y", np.array(y))]), "simulated", {}).id


def add_attr():
    rng = np.random.default_rng(72)
    std = ["合格" if rng.random() < 0.6 else "不合格" for _ in range(20)]
    s, a, v, st = [], [], [], []
    for who, err in (("甲", 0.05), ("乙", 0.1), ("丙", 0.2)):
        for t in range(2):
            for i in range(20):
                flip = rng.random() < err
                val = std[i] if not flip else ("不合格" if std[i] == "合格" else "合格")
                s.append(f"S{i + 1:02d}"); a.append(who); v.append(val); st.append(std[i])
    return STORE.add("测试：属性一致性", OrderedDict([("sample", s), ("appraiser", a), ("rating", v), ("std", st)]), "simulated", {}).id


def add_lin():
    rng = np.random.default_rng(73)
    ref, y = [], []
    for r in (2.0, 4.0, 6.0, 8.0, 10.0):
        for _ in range(12):
            ref.append(r); y.append(round(r + 0.03 * (r - 6) + rng.normal(0, 0.05), 4))
    return STORE.add("测试：线性研究", OrderedDict([("ref", np.array(ref)), ("y", np.array(y))]), "simulated", {}).id


def add_t1():
    rng = np.random.default_rng(74)
    y = np.round(10.003 + rng.normal(0, 0.002, 50), 5)
    return STORE.add("测试：类型1", OrderedDict([("y", y)]), "simulated", {}).id


def page_request(tool, p):
    """和 static/msa.js 的 msaRequest() 一样构造页面请求（窗口里的写法；这里代替浏览器）。"""
    if tool == "multivariate_chart":
        r = {"dataset": p["dataset"], "method": p["method"], "columns": list(p["columns"]), "phase": p["phase"], "alpha": p["alpha"]}
        if p["phase"] == "phase2":
            r["ref_rows"] = p["ref_rows"]
        elif p.get("phase1_rows"):
            r["phase1_rows"] = p["phase1_rows"]
        if p.get("label"):
            r["label"] = p["label"]
        if p["method"] == "hotelling":
            r["cov"] = p["cov"]
            if p["phase"] == "phase1":
                r["iterate"] = p["iterate"]
        else:
            r["n_components"] = str(p.get("n_components", "auto"))
            r["var_target"] = p.get("var_target", 0.85)
        return "/api/stats/t2", r
    if tool == "gauge_rr":
        r = {k: p.get(k) for k in ("dataset", "column", "part", "k", "alpha_int")}
        r["operator"] = p.get("operator") or ""
        for k in ("tolerance", "process_sd"):
            if p.get(k) is not None:
                r[k] = p[k]
        return "/api/stats/gage", r
    if tool == "gauge_nested":
        return "/api/stats/gage_nested", {**{k: p.get(k) for k in ("dataset", "column", "part", "operator", "k")},
                                          "tolerance": p.get("tolerance"), "process_sd": p.get("process_sd")}
    if tool == "attribute_agreement":
        return "/api/stats/attribute", {**{k: p.get(k) for k in ("dataset", "column", "sample", "appraiser", "conf")},
                                        "standard": p.get("standard") or None, "ordinal": bool(p.get("ordinal"))}
    if tool == "gauge_linearity":
        return "/api/stats/gage_linearity", {**{k: p.get(k) for k in ("dataset", "column", "reference")},
                                             "part": p.get("part") or None, "process_var": p.get("process_var")}
    if tool == "gauge_type1":
        return "/api/stats/gage_type1", {**{k: p.get(k) for k in ("dataset", "column", "reference", "tolerance", "lsl", "usl",
                                                                   "resolution", "k_pct")}, "width": float(p["width"])}
    if tool == "anova_glm":
        return "/api/stats/glm", {k: p.get(k) for k in ("dataset", "column", "factors", "interactions", "alpha")}
    raise KeyError(tool)


class MsaBase(unittest.TestCase):
    def setUp(self):
        STORE.clear()
        samples._labeled_mv(); samples._gauge(); samples._yield_doe()
        ids = {d["name"]: d["id"] for d in STORE.list()}
        self.mv = next(i for n, i in ids.items() if "三变量" in n)
        self.gage = next(i for n, i in ids.items() if "量具" in n)
        self.doe = next(i for n, i in ids.items() if "收率" in n)
        self.nested, self.attr, self.lin, self.t1 = add_nested(), add_attr(), add_lin(), add_t1()

    def tearDown(self):
        STORE.clear()


# ---------------------------------------------------------------- 默认值 = 页面上的默认值
class DefaultsMatchPage(unittest.TestCase):
    def test_defaults_equal_index_html(self):
        html = (STATIC / "index.html").read_text("utf-8")
        tab = html[html.index('id="tab-msa"'):html.index('id="msaOut"')]

        def val(i):
            m = re.search(r'id="%s"[^>]*value="([^"]*)"' % i, tab)
            return m.group(1) if m else None

        def first_opt(i):
            m = re.search(r'<select id="%s">\s*<option value="([^"]*)"' % i, tab)
            return m.group(1)
        d = {t: {p["name"]: p["default"] for p in PD.PAGES[t]["params"]} for t in TOOLS}
        self.assertEqual(first_opt("msaKind"), d["multivariate_chart"]["method"])
        self.assertEqual(first_opt("msaPhase"), d["multivariate_chart"]["phase"])
        self.assertEqual(float(val("msaRef")), d["multivariate_chart"]["ref_rows"])
        self.assertEqual(float(val("msaAlpha")), d["multivariate_chart"]["alpha"])
        self.assertEqual(float(val("msaIter")), d["multivariate_chart"]["iterate"])
        self.assertEqual(first_opt("msaCov"), d["multivariate_chart"]["cov"])
        self.assertEqual(val("msaNc"), d["multivariate_chart"]["n_components"])
        self.assertEqual(float(val("msaVar")), d["multivariate_chart"]["var_target"])
        for t in ("gauge_rr", "gauge_nested"):
            self.assertEqual(float(val("msaGk")), d[t]["k"])
            self.assertIsNone(d[t]["tolerance"])
            self.assertIsNone(val("msaGtol"))            # 公差框默认空着
        self.assertEqual(float(val("msaGint")), d["gauge_rr"]["alpha_int"])
        self.assertEqual(first_opt("msaTord"), "1" if d["attribute_agreement"]["ordinal"] else "0")
        self.assertEqual(float(val("msaTconf")), d["attribute_agreement"]["conf"])
        self.assertEqual(float(val("msaOk")), d["gauge_type1"]["k_pct"])
        self.assertEqual(float(first_opt("msaOw")), d["gauge_type1"]["width"])
        self.assertEqual(first_opt("msaAint"), d["anova_glm"]["interactions"])
        self.assertEqual(float(val("msaAalpha")), d["anova_glm"]["alpha"])
        # 页面请求构造函数里没填时的回退值也一样
        js = (STATIC / "msa.js").read_text("utf-8")
        for pat, v in (('numOpt("msaAlpha", 0.0027)', 0.0027), ('numOpt("msaGk", 6)', 6), ('numOpt("msaGint", 0.25)', 0.25),
                       ('numOpt("msaTconf", 0.95)', 0.95), ('numOpt("msaOk", 20)', 20), ('numOpt("msaAalpha", 0.05)', 0.05),
                       ('numOpt("msaVar", 0.85)', 0.85)):
            self.assertIn(pat, js)

    def test_every_tool_is_on_msa_page_and_catalogued(self):
        cat = PD.catalog_text()
        for t in TOOLS:
            self.assertEqual(PD.PAGES[t]["page"], "msa")
            self.assertEqual(PD.PAGES[t]["title"], "多元与测量系统")
            self.assertIn(f"- {t}（", cat)
            self.assertIn(t, PD.AGENT_TOOLS)
        for api in ("/api/stats/t2", "/api/stats/gage", "/api/stats/glm", "/api/stats/gage_nested", "/api/stats/attribute",
                    "/api/stats/gage_linearity", "/api/stats/gage_type1"):
            self.assertIn(api, PD.CAPTURE_APIS)
        js = (STATIC / "pagedrive_msa.js").read_text("utf-8")
        for t in TOOLS:
            self.assertIn(f"async {t}(act)", js)

    def test_param_names_match_tool_schema(self):
        from spc_lab.studio import assistant as A
        schema = {name: sch for name, _d, sch, _f in A.TOOLS}
        for t in TOOLS:
            props = set(schema[t]["properties"])
            names = {p["name"] for p in PD.PAGES[t]["params"]}
            self.assertEqual(names - props, set(), f"{t} 的参数清单里有工具没有的参数")
            self.assertEqual(props - names, set(), f"{t} 的工具参数没有全写进参数清单")


# ---------------------------------------------------------------- resolve
class ResolveMsa(unittest.TestCase):
    def test_multivariate_defaults(self):
        r = PD.resolve("multivariate_chart", {"dataset": "d1", "columns": ["a", "b"]})
        p = r["params"]
        self.assertEqual((p["method"], p["phase"], p["ref_rows"], p["alpha"], p["cov"]), ("hotelling", "phase2", 600, 0.0027, "classic"))
        names = [u["name"] for u in r["defaults_used"]]
        self.assertEqual(names, ["method", "phase", "ref_rows", "alpha", "cov"])
        self.assertNotIn("iterate", p)                  # 第二阶段用不到
        self.assertNotIn("n_components", p)             # Hotelling 用不到
        r = PD.resolve("multivariate_chart", {"dataset": "d1", "columns": ["a", "b", "c"], "method": "pca", "phase": "phase1"})
        p = r["params"]
        self.assertEqual((p["n_components"], p["var_target"]), ("auto", 0.85))
        self.assertNotIn("ref_rows", p)
        self.assertNotIn("cov", p)
        r = PD.resolve("multivariate_chart", {"dataset": "d1", "columns": ["a", "b", "c"], "method": "pca", "n_components": "2"})
        self.assertEqual(r["params"]["n_components"], 2)
        self.assertNotIn("var_target", r["params"])     # 给了主成分数时不提累计方差目标
        r = PD.resolve("multivariate_chart", {"dataset": "d1", "columns": ["a", "b"], "phase": "phase1"})
        self.assertEqual(r["params"]["iterate"], 0)
        self.assertIn("iterate", [u["name"] for u in r["defaults_used"]])

    def test_multivariate_warn_and_hard(self):
        r = PD.resolve("multivariate_chart", {"dataset": "d1", "columns": ["a", "b"], "alpha": 0.1})
        self.assertEqual(r["params"]["alpha"], 0.1)
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        for bad in ({"alpha": 0.5}, {"alpha": 0}, {"ref_rows": 2}, {"phase": "phase3"}, {"method": "mewma"},
                    {"phase": "phase1", "iterate": 11}, {"method": "pca", "var_target": 1.2}, {"method": "pca", "n_components": 0},
                    {"method": "pca", "n_components": 2}, {"method": "pca", "n_components": "abc"}, {"columns": ["a", "a"]}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("multivariate_chart", {"dataset": "d1", "columns": ["a", "b"], **bad})
        with self.assertRaises(PD.PageInputError) as c:
            PD.resolve("multivariate_chart", {"dataset": "d1"})
        self.assertIn("变量列", str(c.exception))
        with self.assertRaises(PD.PageInputError) as c:
            PD.resolve("multivariate_chart", {"columns": ["a", "b"]})
        self.assertIn("数据集", str(c.exception))

    def test_gauge(self):
        r = PD.resolve("gauge_rr", {"dataset": "d1", "column": "y", "part": "p"})
        self.assertEqual((r["params"]["k"], r["params"]["alpha_int"]), (6.0, 0.25))
        self.assertEqual([u["name"] for u in r["defaults_used"]], ["k", "alpha_int"])
        self.assertNotIn("tolerance", r["params"])
        r = PD.resolve("gauge_rr", {"dataset": "d1", "column": "y", "part": "p", "k": 8})
        self.assertTrue(any("研究变异倍数 k = 8" in w for w in r["warnings"]))
        for bad in ({"k": 0.5}, {"k": 11}, {"alpha_int": 1.5}, {"tolerance": 0}, {"tolerance": -1}, {"process_sd": 0}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("gauge_rr", {"dataset": "d1", "column": "y", "part": "p", **bad})
        with self.assertRaises(PD.PageInputError):
            PD.resolve("gauge_rr", {"dataset": "d1", "column": "y"})
        r = PD.resolve("gauge_nested", {"dataset": "d1", "column": "y", "part": "p", "operator": "o"})
        self.assertEqual([u["name"] for u in r["defaults_used"]], ["k"])
        self.assertNotIn("alpha_int", r["params"])
        with self.assertRaises(PD.PageInputError) as c:
            PD.resolve("gauge_nested", {"dataset": "d1", "column": "y", "part": "p"})
        self.assertIn("操作员列", str(c.exception))

    def test_attribute(self):
        r = PD.resolve("attribute_agreement", {"dataset": "d1", "column": "r", "sample": "s", "appraiser": "a"})
        self.assertEqual((r["params"]["ordinal"], r["params"]["conf"]), (False, 0.95))
        self.assertEqual([u["name"] for u in r["defaults_used"]], ["ordinal", "conf"])
        r = PD.resolve("attribute_agreement", {"dataset": "d1", "column": "r", "sample": "s", "appraiser": "a", "ordinal": "true",
                                               "conf": 0.8})
        self.assertIs(r["params"]["ordinal"], True)
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        for bad in ({"conf": 1.0}, {"conf": 0.4}, {"ordinal": "maybe"}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("attribute_agreement", {"dataset": "d1", "column": "r", "sample": "s", "appraiser": "a", **bad})
        with self.assertRaises(PD.PageInputError):
            PD.resolve("attribute_agreement", {"dataset": "d1", "column": "r", "sample": "s"})

    def test_linearity_and_type1(self):
        r = PD.resolve("gauge_linearity", {"dataset": "d1", "column": "y", "reference": "r"})
        self.assertEqual(r["defaults_used"], [])
        self.assertNotIn("conf", r["params"])
        with self.assertRaises(PD.PageInputError):
            PD.resolve("gauge_linearity", {"dataset": "d1", "column": "y", "reference": "r", "process_var": 0})
        r = PD.resolve("gauge_type1", {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1})
        self.assertEqual((r["params"]["k_pct"], r["params"]["width"]), (20.0, 6.0))
        self.assertEqual([u["name"] for u in r["defaults_used"]], ["k_pct", "width"])
        self.assertNotIn("alpha", r["params"])
        r = PD.resolve("gauge_type1", {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1, "k_pct": 30})
        self.assertTrue(any("公差百分比 K = 30" in w for w in r["warnings"]))
        for bad in ({"tolerance": 0}, {"k_pct": 0}, {"k_pct": 120}, {"width": 0.5}, {"tolerance": None},
                    {"tolerance": None, "lsl": 10.1, "usl": 9.9}, {"reference": None}, {"resolution": -0.001}):
            args = {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1, **bad}
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("gauge_type1", {k: v for k, v in args.items() if v is not None})
        r = PD.resolve("gauge_type1", {"dataset": "d1", "column": "y", "reference": 10, "lsl": 9.95, "usl": 10.05})
        self.assertNotIn("tolerance", r["params"])

    def test_glm(self):
        r = PD.resolve("anova_glm", {"dataset": "d1", "column": "y", "factors": ["a", "b"]})
        self.assertEqual((r["params"]["interactions"], r["params"]["alpha"]), ("two", 0.05))
        r = PD.resolve("anova_glm", {"dataset": "d1", "column": "y", "factors": "a, b", "alpha": 0.15})
        self.assertEqual(r["params"]["factors"], ["a", "b"])
        self.assertTrue(r["warnings"])
        for bad in ({"alpha": 0.3}, {"interactions": "three"}, {"factors": []}, {"factors": [1, 2]}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("anova_glm", {"dataset": "d1", "column": "y", "factors": ["a"], **bad})


class DrivableMsa(unittest.TestCase):
    def test_reasons(self):
        ok = {"multivariate_chart": {"dataset": "d1", "columns": ["a", "b"]},
              "gauge_rr": {"dataset": "d1", "column": "y", "part": "p"},
              "gauge_nested": {"dataset": "d1", "column": "y", "part": "p", "operator": "o"},
              "attribute_agreement": {"dataset": "d1", "column": "r", "sample": "s", "appraiser": "a"},
              "gauge_linearity": {"dataset": "d1", "column": "y", "reference": "r"},
              "gauge_type1": {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1, "width": 4},
              "anova_glm": {"dataset": "d1", "column": "y", "factors": ["a"]}}
        for t, a in ok.items():
            self.assertIsNone(PD.drivable(t, PD.resolve(t, a)["params"]), t)
        p = PD.resolve("gauge_type1", {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1, "width": 5})["params"]
        self.assertIn("只能选 6 或 4", PD.drivable("gauge_type1", p))
        p = PD.resolve("gauge_type1", {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1, "alpha": 0.01})["params"]
        self.assertIn("显著性水平", PD.drivable("gauge_type1", p))
        p = PD.resolve("gauge_type1", {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1, "alpha": 0.05})["params"]
        self.assertIsNone(PD.drivable("gauge_type1", p))
        p = PD.resolve("gauge_linearity", {"dataset": "d1", "column": "y", "reference": "r", "conf": 0.9})["params"]
        self.assertIn("置信水平", PD.drivable("gauge_linearity", p))


# ---------------------------------------------------------------- summarize：一句话里的数字 = 计算结果
class SummarizeMsa(MsaBase):
    def run_sum(self, tool, args):
        prep = PD.resolve(tool, args)
        api, req = page_request(tool, prep["params"])
        fn = {"/api/stats/t2": analysis.multivariate, "/api/stats/gage": analysis.gauge, "/api/stats/glm": analysis.glm,
              "/api/stats/gage_nested": quality_api.gage_nested, "/api/stats/attribute": quality_api.attribute,
              "/api/stats/gage_linearity": quality_api.linearity, "/api/stats/gage_type1": quality_api.type1}[api]
        res = fn(dict(req))
        self.assertEqual(PD.verify(tool, prep["params"], req), [], "页面请求和要求的参数应一致")
        out, line = PD.summarize(tool, req, res)
        self.assertTrue(line.startswith("在“多元与测量系统”页"), line)
        return res, out, line

    def test_hotelling_phase2(self):
        r, out, line = self.run_sum("multivariate_chart", {"dataset": self.mv, "columns": ["temperature", "pressure", "flow"]})
        self.assertIn(f"监控数据中第 {r['first_new_label']} 行第一次报警", line)
        self.assertIn(f"监控段共 {r['n_flagged_new']} 个报警点（参考段 {r['n_flagged_ref']} 个）", line)
        self.assertIn("前 600 行作参考", line)
        self.assertEqual(out["first_alarm_point"], r["first_new_label"])
        self.assertNotIn("t2", out)                    # 不带逐点数据

    def test_hotelling_phase1_and_pca(self):
        r, out, line = self.run_sum("multivariate_chart", {"dataset": self.mv, "columns": ["temperature", "pressure"], "phase": "phase1",
                                                           "phase1_rows": 600})
        self.assertIn("第一阶段，600 行", line)
        if r["flagged"]:
            self.assertIn(f"第 {r['flagged'][0]['label']} 行第一次报警，共 {r['n_flagged']} 个报警点", line)
        else:
            self.assertIn("没有报警点", line)
        r, out, line = self.run_sum("multivariate_chart", {"dataset": self.mv, "columns": ["temperature", "pressure", "flow"],
                                                           "method": "pca", "phase": "phase1", "alpha": 0.01})
        f = r["flagged"][0]
        self.assertIn(f"保留 {r['k']} 个主成分", line)
        self.assertIn(f"第 {f['label']} 行第一次报警", line)
        self.assertIn(f"T² 超限 {r['counts']['ref']['t2']} 个、SPE 超限 {r['counts']['ref']['spe']} 个", line)
        r, out, line = self.run_sum("multivariate_chart", {"dataset": self.mv, "columns": ["temperature", "pressure", "flow"],
                                                           "method": "pca"})
        mon = [f for f in r["flagged"] if f["i"] >= 600]
        self.assertIn(f"监控数据中第 {mon[0]['label']} 行第一次报警", line)
        self.assertIn(f"监控段 T² 超限 {r['counts']['monitor']['t2']} 个", line)

    def test_gauge(self):
        r, out, line = self.run_sum("gauge_rr", {"dataset": self.gage, "column": "measurement", "part": "part", "operator": "operator",
                                                 "tolerance": 0.3})
        self.assertIn(f"%研究变异 = {r['pct_study_grr']:.2f}%", line)
        self.assertIn(f"%公差 = {r['pct_tol_grr']:.2f}%", line)
        self.assertIn(f"可区分类别数 ndc = {r['ndc']}", line)
        self.assertIn("已并入重复性" if not r["interaction_kept"] else "保留在模型里", line)
        self.assertEqual(out["ndc"], r["ndc"])
        r, out, line = self.run_sum("gauge_rr", {"dataset": self.gage, "column": "measurement", "part": "part"})
        self.assertIn("只有一名操作员", line)
        self.assertNotIn("%公差", line)
        r, out, line = self.run_sum("gauge_nested", {"dataset": self.nested, "column": "y", "part": "part", "operator": "operator"})
        self.assertIn("嵌套型量具 R&R", line)
        self.assertIn(f"%研究变异 = {r['pct_study_grr']:.2f}%", line)
        self.assertIn(f"ndc = {r['ndc']}", line)

    def test_attribute(self):
        r, out, line = self.run_sum("attribute_agreement", {"dataset": self.attr, "column": "rating", "sample": "sample",
                                                            "appraiser": "appraiser", "standard": "std"})
        self.assertIn(f"检验员之间一致率 {r['between']['pct']:.2f}%", line)
        self.assertIn(f"Fleiss κ = {r['kappa_between']['overall']['kappa']:.4f}", line)
        self.assertIn(f"全部检验员与标准一致率 {r['all_vs_standard']['pct']:.2f}%", line)
        self.assertIn("3 名检验员 × 20 个样品 × 2 次", line)

    def test_linearity_type1(self):
        r, out, line = self.run_sum("gauge_linearity", {"dataset": self.lin, "column": "y", "reference": "ref", "process_var": 1.5})
        self.assertIn(f"斜率 = {r['regression']['slope']:.5f}", line)
        self.assertIn(f"%线性 = {r['pct_linearity']:.2f}%", line)
        self.assertIn(f"%偏倚 = {r['bias_avg']['pct_bias']:.2f}%", line)
        r, out, line = self.run_sum("gauge_type1", {"dataset": self.t1, "column": "y", "reference": 10, "tolerance": 0.1})
        self.assertIn(f"Cg = {r['Cg']:.4f}，Cgk = {r['Cgk']:.4f}", line)
        self.assertIn("K = 20%，L = 6", line)
        self.assertNotIn("values", out)

    def test_glm(self):
        r, out, line = self.run_sum("anova_glm", {"dataset": self.doe, "column": "yield", "factors": ["catalyst", "temperature"]})
        for a in r["table"]:
            if a.get("p") is not None:
                self.assertIn(f"{a['source']} " + ("p < 0.001" if a["p"] < 0.001 else f"p = {a['p']:.4f}"), line)
        self.assertIn(f"R² = {100 * r['r2']:.1f}%", line)
        self.assertIn("两两交互", line)


# ---------------------------------------------------------------- check：页面请求和要求的参数核对
class CheckMsa(unittest.TestCase):
    def test_column_order_does_not_matter_but_values_do(self):
        p = PD.resolve("multivariate_chart", {"dataset": "d1", "columns": ["b", "a"]})["params"]
        _, req = page_request("multivariate_chart", p)
        req["columns"] = ["a", "b"]           # 页面多选框按数据集里列的顺序读出
        self.assertEqual(PD.verify("multivariate_chart", p, req), [])
        req["columns"] = ["a", "c"]
        self.assertTrue(PD.verify("multivariate_chart", p, req))
        req["columns"] = ["a", "b"]
        req["ref_rows"] = 500
        self.assertTrue(any("ref_rows" in x for x in PD.verify("multivariate_chart", p, req)))

    def test_mismatch_is_reported(self):
        cases = [("gauge_rr", {"dataset": "d1", "column": "y", "part": "p", "tolerance": 0.3}, "tolerance", 0.5),
                 ("gauge_nested", {"dataset": "d1", "column": "y", "part": "p", "operator": "o"}, "k", 5.15),
                 ("attribute_agreement", {"dataset": "d1", "column": "r", "sample": "s", "appraiser": "a"}, "ordinal", True),
                 ("gauge_linearity", {"dataset": "d1", "column": "y", "reference": "r"}, "reference", "z"),
                 ("gauge_type1", {"dataset": "d1", "column": "y", "reference": 10, "tolerance": 0.1}, "width", 4.0),
                 ("anova_glm", {"dataset": "d1", "column": "y", "factors": ["a", "b"]}, "factors", ["a"])]
        for tool, args, key, wrong in cases:
            p = PD.resolve(tool, args)["params"]
            _, req = page_request(tool, p)
            self.assertEqual(PD.verify(tool, p, req), [], tool)
            req[key] = wrong
            self.assertTrue(any(key in x for x in PD.verify(tool, p, req)), (tool, key))


# ---------------------------------------------------------------- 整条路：假窗口按页面的写法调接口
class FakeMsaWindow:
    def __init__(self, port):
        self.port, self.stop, self.seen = port, False, []
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def loop(self):
        while not self.stop:
            code, r = http(self.port, "/api/drive/next", {"wait": 1})
            act = r.get("action") if code == 200 else None
            if not act:
                continue
            self.seen.append(act)
            api, req = page_request(act["tool"], act["params"])
            code, res = http(self.port, api, req, {PD.DRIVE_HEADER: act["id"]})
            http(self.port, "/api/drive/done", {"id": act["id"], "ok": code == 200, "error": res.get("error", "")})


class OnPageMsa(DriveBase):
    def window(self, **kw):
        self.win = FakeMsaWindow(self.port)
        for _ in range(50):
            if PD.window_open():
                return self.win
            time.sleep(0.05)
        raise AssertionError("假窗口没有开始取动作")

    def test_round_trip_every_tool(self):
        samples._labeled_mv(); samples._gauge(); samples._yield_doe()
        ids = {d["name"]: d["id"] for d in STORE.list()}
        mv = next(i for n, i in ids.items() if "三变量" in n)
        gage = next(i for n, i in ids.items() if "量具" in n)
        doe = next(i for n, i in ids.items() if "收率" in n)
        nested, attr, lin, t1 = add_nested(), add_attr(), add_lin(), add_t1()
        self.window()
        calls = [("multivariate_chart", {"dataset": mv, "columns": ["temperature", "pressure", "flow"]}, "Hotelling T² 图"),
                 ("gauge_rr", {"dataset": gage, "column": "measurement", "part": "part", "operator": "operator", "k": 8}, "ndc ="),
                 ("gauge_nested", {"dataset": nested, "column": "y", "part": "part", "operator": "operator"}, "嵌套型"),
                 ("attribute_agreement", {"dataset": attr, "column": "rating", "sample": "sample", "appraiser": "appraiser"}, "一致率"),
                 ("gauge_linearity", {"dataset": lin, "column": "y", "reference": "ref"}, "%线性"),
                 ("gauge_type1", {"dataset": t1, "column": "y", "reference": 10, "lsl": 9.95, "usl": 10.05}, "Cgk ="),
                 ("anova_glm", {"dataset": doe, "column": "yield", "factors": ["temperature", "catalyst"]}, "R² =")]
        for tool, args, want in calls:
            out = PD.run_on_page(tool, args, source="agent")
            self.assertTrue(out["ok"], (tool, out))
            self.assertIn(want, out["line"], tool)
            self.assertTrue(out["tool_result"]["on_page"])
        self.assertTrue(any("超出常用范围" in w for w in PD.resolve("gauge_rr", calls[1][1])["warnings"]))
        # 页面上没有输入框的设置：不交给窗口，改在后台算（调用方据此处理）
        with self.assertRaises(PD.NotOnPage) as c:
            PD.run_on_page("gauge_type1", {"dataset": t1, "column": "y", "reference": 10, "tolerance": 0.1, "width": 5})
        self.assertIn("只能选 6 或 4", str(c.exception))
        # 没法算：不运行，窗口什么也没收到
        n = len(self.win.seen)
        with self.assertRaises(PD.PageInputError):
            PD.run_on_page("gauge_rr", {"dataset": gage, "column": "measurement", "part": "part", "alpha_int": 2})
        self.assertEqual(len(self.win.seen), n)


if __name__ == "__main__":
    unittest.main()
