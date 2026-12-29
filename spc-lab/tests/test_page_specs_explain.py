"""AI 操作页面：可解释性设计页、定义统计量页和文字 / 资料类页面的参数清单（page_specs/g_explain.py）。

每个工具测：补默认值（= 页面刚打开时输入框里的值）、超出常用范围的提醒、没法算的值拒绝、页面填不了时的原因（drivable）、
用真的计算函数算一份结果喂给 summarize（那句话里的数字和结果一致）、页面请求和要求的参数核对（verify / check）。
最后用一个“假窗口”线程走一遍 run_on_page：像页面一样带着动作编号调接口，看服务器记下的结果和那句话。
真实浏览器里的填表、点运行在 tests_e2e/test_drive_explain.py。"""
import json
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from spc_lab.studio import page_drive as PD
from spc_lab.studio.page_specs import g_explain as G

SIM = {"source": "sim", "length": 200, "tau": 101, "delta": 1.5, "seed": 1, "shift_vars": [0]}


def names(r):
    return [u["name"] for u in r["defaults_used"]]


class HomeCase(unittest.TestCase):
    """每个用例一个临时个人目录（自定义统计量、笔记本都存在这里）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": os.path.join(self.tmp.name, "home"),
                                                "SPC_LAB_PLUGINS_DIR": os.path.join(self.tmp.name, "plugins")})
        self.env.start()
        os.makedirs(os.environ["SPC_LAB_PLUGINS_DIR"])
        from spc_lab.studio import method_api, local_plugins
        method_api.reset_for_tests()
        local_plugins.reset_for_tests()

    def tearDown(self):
        from spc_lab.studio import method_api, local_plugins
        method_api.reset_for_tests()
        local_plugins.reset_for_tests()
        self.env.stop()
        self.tmp.cleanup()


# ====================================================================== 可解释性设计页
class InterpretResolveTests(HomeCase):
    def test_check_defaults_are_page_defaults(self):
        r = PD.resolve("interpret_check", {})
        p = r["params"]
        self.assertEqual(p["text"], "stat = mahal(x)")          # 页面“统计量”下拉框第一项 Hotelling T²
        self.assertEqual((p["dim"], p["corr"]), (4, 0.5))       # xplDim 4、xplCorr 0.5
        self.assertEqual(names(r)[:3], ["text", "dim", "corr"])
        self.assertIn("Hotelling", r["defaults_used"][0]["text"])
        self.assertEqual(r["warnings"], [])

    def test_check_user_values_win(self):
        r = PD.resolve("interpret_check", {"text": "stat = max(abs(white(x)))", "dim": 6, "corr": 0.3})
        self.assertEqual((r["params"]["dim"], r["params"]["corr"]), (6, 0.3))
        self.assertEqual(names(r), [])
        self.assertEqual(G.preset_of(r["params"]["text"])[0], "MAX")

    def test_check_warn_and_hard(self):
        r = PD.resolve("interpret_check", {"dim": 14})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        for bad in ({"dim": 1}, {"dim": 21}, {"corr": 0.99}, {"dim": 4, "corr": -0.4}, {"kind": "code"}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("interpret_check", bad)

    def test_saved_method_uses_its_own_dim(self):
        from spc_lab.studio import method_api
        m = method_api.save_api({"kind": "formula", "text": "stat = sum(square(white(x)))", "dim": 3, "name": "三元平方和"})["method"]
        r = PD.resolve("interpret_check", {"method_id": m["id"]})
        self.assertEqual(r["params"]["dim"], 3)                 # 页面选它时变量个数跟着它
        self.assertNotIn("text", r["params"])
        self.assertIn("这个统计量的变量个数", next(u["text"] for u in r["defaults_used"] if u["name"] == "dim"))

    def test_decompose_defaults(self):
        r = PD.resolve("interpret_decompose", {})
        p = r["params"]
        self.assertEqual(p["data"], SIM)
        self.assertEqual((p["method"], p["arl0"]), ("auto", 200))
        self.assertNotIn("h", p)
        self.assertIn("x1", next(u["text"] for u in r["defaults_used"] if u["name"] == "data.shift_vars"))
        self.assertIsNone(PD.drivable("interpret_decompose", p))

    def test_decompose_hard_and_warn(self):
        with self.assertRaises(PD.PageInputError) as c:
            PD.resolve("interpret_decompose", {"data": {"length": 80}})      # 页面默认 τ = 101 > 80
        self.assertIn("页面默认", str(c.exception))
        for bad in ({"data": {"shift_vars": [4]}}, {"data": {"delta": 11}}, {"data": {"length": 10}},
                    {"method": "pca"}, {"arl0": 1}, {"data": {"source": "dataset"}},
                    {"data": {"source": "dataset", "dataset": "d1", "columns": ["a"]}}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("interpret_decompose", bad)
        r = PD.resolve("interpret_decompose", {"data": {"delta": 6, "shift_vars": [2, 0]}, "arl0": 5000})
        self.assertEqual(len(r["warnings"]), 2)
        self.assertEqual(r["params"]["data"]["shift_vars"], [0, 2])

    def test_decompose_dataset(self):
        r = PD.resolve("interpret_decompose", {"data": {"source": "dataset", "dataset": "d1"}})
        self.assertEqual(r["params"]["data"], {"source": "dataset", "dataset": "d1"})
        self.assertNotIn("dim", r["params"])                    # 用数据集时变量个数由列决定
        self.assertIn("页面自动勾选", next(u["text"] for u in r["defaults_used"] if u["name"] == "data.columns"))

    def test_decompose_drivable(self):
        self.assertIn("param_values", PD.drivable("interpret_decompose", {"param_values": {"lam": 0.3}}))
        self.assertIn("n_perm", PD.drivable("interpret_decompose", {"n_perm": 128}))

    def test_model_defaults_follow_model(self):
        a = PD.resolve("interpret_model", {})
        self.assertEqual(a["params"]["model"], "attn_pred")
        self.assertEqual(a["params"]["params"], {"epochs": 800, "smooth": 1.0})
        s = PD.resolve("interpret_model", {"model": "sparse_ae"})
        self.assertEqual(s["params"]["params"], {"epochs": 1500, "smooth": 1.0, "group_lasso": 0.3})
        self.assertEqual(sorted(n for n in names(s) if n.startswith("params.")),
                         ["params.epochs", "params.group_lasso", "params.smooth"])
        with self.assertRaises(PD.PageInputError):
            PD.resolve("interpret_model", {"model": "attn_pred", "params": {"group_lasso": 0.5}})
        with self.assertRaises(PD.PageInputError):
            PD.resolve("interpret_model", {"params": {"epochs": 10}})
        with self.assertRaises(PD.PageInputError):
            PD.resolve("interpret_model", {"params": {"smooth": 0}})
        w = PD.resolve("interpret_model", {"params": {"epochs": 8000}})
        self.assertTrue(w["warnings"])
        self.assertIn("lr", PD.drivable("interpret_model", PD.resolve("interpret_model", {"params": {"lr": 0.1}})["params"]))

    def test_diagnosis(self):
        r = PD.resolve("fault_diagnosis", {"method": "demo"})
        p = r["params"]
        self.assertEqual((p["coldstart"], p["arl0"], p["dim"]), (False, 200, 4))
        self.assertNotIn("m_confirm", p)                         # 不勾冷启动时用不到
        r2 = PD.resolve("fault_diagnosis", {"method": "demo", "coldstart": True})
        self.assertEqual(r2["params"]["m_confirm"], 30)
        for bad in ({}, {"method": "demo", "arl0": 5}, {"method": "demo", "coldstart": True, "m_confirm": 2},
                    {"method": "demo", "coldstart": "yes"}, {"method": "demo", "h": 0}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("fault_diagnosis", bad)
        self.assertIn("params", PD.drivable("fault_diagnosis", {"params": {"a": 1}}))


class InterpretSummaryTests(HomeCase):
    def test_check_summary_matches_result(self):
        from spc_lab.studio import interpret_api
        req = {"kind": "formula", "text": "stat = mahal(x)", "name": "Hotelling T²（当前观测）", "dim": 4, "corr": 0.5,
               "direction": "upper"}
        r = interpret_api.check_api(req)
        res, line = PD.summarize("interpret_check", req, r)
        self.assertIn("“可解释性设计”页", line)
        self.assertIn("二次型（精确求和）", line)
        self.assertIn("p = 4", line)
        label = next(m["label"] for m in r["methods"] if m["key"] == r["default_method"])
        self.assertIn(label, line)
        self.assertEqual(res["default_method"], r["default_method"])

    def test_decompose_summary_first_alarm(self):
        from spc_lab.studio import interpret_api
        req = {"kind": "formula", "text": "stat = mahal(x)", "dim": 4, "corr": 0.5, "data": dict(SIM, seed=7, delta=2.5),
               "method": "auto", "arl0": 200}
        r = interpret_api.decompose_api(req)
        res, line = PD.summarize("interpret_decompose", req, r)
        a0 = r["alarms"][0]
        self.assertIn(f"第 {a0} 个点", line)
        self.assertIn(r["label"], line)
        self.assertIn(f"h = {PD._fmt(r['h'])}", line)
        self.assertIn("、".join(r["at_alarm"][0]["top"]), line)
        self.assertNotIn("contrib", res)                         # 逐点数据不交给 AI
        self.assertNotIn("stat", res)
        if a0 < 101:
            self.assertIn("误报", line)
        n = len(r["alarms"])
        self.assertIn(f"至少 {n} 个" if n >= 20 else f"共 {n} 个报警点", line)

    def test_model_summary(self):
        from spc_lab.studio import interpret_api
        req = {"model": "sparse_ae", "params": {"epochs": 120, "smooth": 1, "group_lasso": 0.3}, "dim": 3, "corr": 0.5,
               "data": dict(SIM, delta=3), "arl0": 200}
        r = interpret_api.model_api(req)
        res, line = PD.summarize("interpret_model", req, r)
        self.assertIn("组 Lasso 稀疏输入自编码器", line)
        self.assertIn(f"实际训练 {r['epochs_run']} 轮", line)
        self.assertIn(f"h = {PD._fmt(r['h'])}", line)
        if r["alarms"]:
            self.assertIn(f"第 {r['alarms'][0]} 个点", line)
        self.assertNotIn("contrib", res)

    def test_diagnosis_summary_with_test_plugin(self):
        from tests.test_local_plugins import make_plugin
        from spc_lab.studio import interpret_api, local_plugins
        make_plugin(Path(os.environ["SPC_LAB_PLUGINS_DIR"]))
        local_plugins.reset_for_tests()
        req = {"method": "demo_t2diag", "dim": 4, "corr": 0.5, "data": dict(SIM, delta=3), "arl0": 100, "coldstart": True,
               "m_confirm": 30}
        r = interpret_api.diagnosis_api(req)
        res, line = PD.summarize("fault_diagnosis", req, r)
        self.assertIn("测试用带诊断的 T²", line)
        self.assertIn(f"第 {r['alarms'][0]} 个点", line)
        self.assertIn(r["events"][0]["text"], line)
        self.assertIn(f"共 {len(r['alarms'])} 个报警点", line)
        self.assertIn("故障库", line)

    def test_verify(self):
        p = PD.resolve("interpret_check", {"text": "stat   = mahal(x)\n"})["params"]
        ok = {"kind": "formula", "text": "stat = mahal(x)", "name": "T2", "dim": 4, "corr": 0.5, "direction": "upper"}
        self.assertEqual(PD.verify("interpret_check", p, ok), [])
        self.assertTrue(PD.verify("interpret_check", p, dict(ok, dim=5)))
        self.assertTrue(PD.verify("interpret_check", p, dict(ok, text="stat = max(abs(white(x)))")))
        d = PD.resolve("interpret_decompose", {"data": {"shift_vars": [1, 0]}})["params"]
        req = {"kind": "formula", "text": "stat = mahal(x)", "dim": 4, "corr": 0.5, "method": "auto", "arl0": 200,
               "data": dict(SIM, shift_vars=[0, 1])}
        self.assertEqual(PD.verify("interpret_decompose", d, req), [])
        self.assertTrue(PD.verify("interpret_decompose", d, dict(req, data=dict(SIM))))
        ds = PD.resolve("interpret_decompose", {"data": {"source": "dataset", "dataset": "d3", "columns": ["x2", "x1"]}})["params"]
        dreq = {"kind": "formula", "text": "stat = mahal(x)", "dim": 4, "corr": 0.5, "method": "auto", "arl0": 200,
                "data": {"source": "dataset", "dataset": "d3", "columns": ["x1", "x2"]}}
        self.assertEqual(PD.verify("interpret_decompose", ds, dreq), [])
        self.assertTrue(PD.verify("interpret_decompose", ds, dict(dreq, data={"source": "dataset", "dataset": "d3", "columns": ["x1", "x3"]})))
        m = PD.resolve("interpret_model", {})["params"]
        mreq = {"model": "attn_pred", "params": {"epochs": 800, "smooth": 1}, "dim": 4, "corr": 0.5, "data": SIM, "arl0": 200}
        self.assertEqual(PD.verify("interpret_model", m, mreq), [])
        self.assertTrue(PD.verify("interpret_model", m, dict(mreq, params={"epochs": 1500, "smooth": 1})))


# ====================================================================== 定义统计量页
FORMULA = "param a = 0.25\nz = a*x + (1-a)*z_prev\nstat = abs(z)"


class MethodPageTests(HomeCase):
    def test_validate_defaults_and_params(self):
        r = PD.resolve("validate_formula_statistic", {"text": FORMULA, "params": {"a": 0.4}})
        p = r["params"]
        self.assertEqual((p["direction"], p["dim"], p["kind"]), ("upper", 1, "formula"))   # 页面：单侧上限、p = 1、公式
        self.assertEqual(p["params"], [{"name": "a", "default": 0.4}])
        self.assertEqual(sorted(names(r)), ["dim", "direction"])
        for bad in ({}, {"text": ""}, {"text": FORMULA, "kind": "code"}, {"text": FORMULA, "dim": 0},
                    {"text": FORMULA, "direction": "lower"}, {"text": FORMULA, "params": [{"default": 1}]}):
            with self.assertRaises(PD.PageInputError, msg=bad):
                PD.resolve("validate_formula_statistic", bad)
        self.assertIn("初值", PD.drivable("validate_formula_statistic", {"init": {"z": 1}}))
        self.assertIn("相关", PD.drivable("validate_formula_statistic", {"corr": 0.2}))
        self.assertIsNone(PD.drivable("validate_formula_statistic", {"corr": 0.5}))

    def test_validate_summary_and_verify(self):
        from spc_lab.studio import method_api
        p = PD.resolve("validate_formula_statistic", {"text": FORMULA})["params"]
        req = {"kind": "formula", "text": FORMULA, "params": [], "direction": "upper", "dim": 1, "name": "我的统计量",
               "description": "", "formula_tex": [], "notes": ""}
        self.assertEqual(PD.verify("validate_formula_statistic", p, req), [])
        self.assertTrue(PD.verify("validate_formula_statistic", p, dict(req, dim=2)))
        self.assertTrue(PD.verify("validate_formula_statistic", p, dict(req, params=[{"name": "a", "default": 0.9}])))
        r = method_api.validate_api(req)
        res, line = PD.summarize("validate_formula_statistic", req, r)
        self.assertIn("试运行通过", line)
        self.assertIn(f"{r['ic_summary']['n']} 条在控路径 × {r['ic_summary']['T']} 步", line)
        self.assertIn(PD._fmt(round(r["ic_summary"]["q99"], 4)), line)
        bad = method_api.validate_api(dict(req, text="stat = nosuch(x)"))
        _, line2 = PD.summarize("validate_formula_statistic", req, bad)
        self.assertIn("没通过", line2)

    def test_save_and_methods_text(self):
        from spc_lab.studio import method_api
        r = PD.resolve("save_formula_statistic", {"text": FORMULA, "name": "加权绝对值"})
        p = r["params"]
        with self.assertRaises(PD.PageInputError):
            PD.resolve("save_formula_statistic", {"text": FORMULA})
        req = {"kind": "formula", "text": FORMULA, "params": [], "direction": "upper", "dim": 1, "name": "加权绝对值",
               "description": "", "formula_tex": [], "notes": ""}
        self.assertEqual(PD.verify("save_formula_statistic", p, req), [])
        self.assertTrue(any("覆盖" in b for b in PD.verify("save_formula_statistic", p, dict(req, id="custom_0123456789"))))
        out = method_api.save_api(req)
        res, line = PD.summarize("save_formula_statistic", req, out)
        mid = out["method"]["id"]
        self.assertIn(mid, line)
        self.assertIn("“加权绝对值”", line)
        self.assertIn("a=0.25", line)
        self.assertEqual(res["chart_spec"]["method"], mid)
        # 方法章节：页面只能给已保存的
        self.assertIn("已保存", PD.drivable("methods_section_text", {"text": FORMULA}))
        self.assertIn("校准", PD.drivable("methods_section_text", {"id": mid, "calibration": {"h": 1}}))
        self.assertIsNone(PD.drivable("methods_section_text", {"id": mid}))
        t = method_api.methods_text_api({"id": mid})
        _, line3 = PD.summarize("methods_section_text", {"id": mid}, t)
        self.assertIn("“加权绝对值”", line3)
        self.assertIn(f"ARL₀ = {PD._fmt(t['target_arl0'])}", line3)
        self.assertIn(f"{len(t['equations'])} 个公式", line3)
        self.assertEqual(PD.verify("methods_section_text", {"id": mid}, {"id": mid}), [])


# ====================================================================== 文字和资料类页面
class TextPageTests(HomeCase):
    def test_knowledge(self):
        from spc_lab.studio import knowledge_api
        with self.assertRaises(PD.PageInputError):
            PD.resolve("knowledge_ask", {"question": "  "})
        q = "多元自相关数据应该和哪些方法比较"
        p = PD.resolve("knowledge_ask", {"question": q})["params"]
        req = {"question": q, "mode": "local"}
        self.assertEqual(PD.verify("knowledge_ask", p, req), [])
        self.assertTrue(PD.verify("knowledge_ask", p, dict(req, mode="ai")))
        r = knowledge_api.ask_api(req)
        _, line = PD.summarize("knowledge_ask", req, r)
        if r["cards"]:
            self.assertIn(f"依据 {len(r['cards'])} 张", line)
            self.assertIn(r["cards"][0]["id"], line)
        r2 = knowledge_api.ask_api({"question": "你好", "mode": "local"})
        self.assertIn("没有能回答", PD.summarize("knowledge_ask", {"question": "你好"}, r2)[1])

    def test_notebook_template(self):
        from spc_lab.studio import notebook
        r = PD.resolve("notebook_plan_template", {"topic": "过程能力的可解释监控"})
        self.assertEqual(r["params"]["plan_kind"], "auto")       # 页面“模板路线”默认“自动判断”
        self.assertEqual(names(r), ["plan_kind"])
        with self.assertRaises(PD.PageInputError):
            PD.resolve("notebook_plan_template", {"topic": "x", "plan_kind": "other"})
        req = {"topic": "过程能力的可解释监控", "plan_kind": "auto"}
        self.assertEqual(PD.verify("notebook_plan_template", r["params"], req), [])
        out = notebook.template_api(req)
        res, line = PD.summarize("notebook_plan_template", req, out)
        self.assertIn("还没有保存", line)
        self.assertIn("通用 SPC 路线", line)
        self.assertIn("“过程能力的可解释监控”", line)

    def test_diagram(self):
        from spc_lab.studio import diagram
        txt = "收集数据[收集数据] -> 校准[按 ARL₀ 校准]\n校准 -> 比较[比较控制图]"
        p = PD.resolve("diagram_check", {"text": txt})["params"]
        with self.assertRaises(PD.PageInputError):
            PD.resolve("diagram_check", {"text": ""})
        self.assertEqual(PD.verify("diagram_check", p, {"text": txt}), [])
        L = diagram.diagram_api({"text": txt})
        res, line = PD.summarize("diagram_check", {"text": txt}, L)
        self.assertIn(f"{len(L['nodes'])} 个节点、{len(L['edges'])} 条箭头", line)
        self.assertNotIn("nodes", res)

    def test_not_on_page_tools(self):
        for t in ("report_draft", "paper_autofill", "plan_from_text"):
            r = PD.resolve(t, {"text": "x", "items": [], "source": "builtin"})
            why = PD.drivable(t, r["params"])
            self.assertTrue(why, t)
            self.assertEqual(r["defaults_used"], [])
            self.assertNotIn(t, PD.AGENT_TOOLS)                # 本机 AI 程序那边不开放（页面做不了，它也没有后台算这条路）
            self.assertIn("总在后台算", PD.catalog_text())
        self.assertIn("interpret_check", PD.AGENT_TOOLS)

    def test_catalog_and_capture(self):
        t = PD.catalog_text()
        for name in ("interpret_check", "interpret_decompose", "interpret_model", "fault_diagnosis",
                     "validate_formula_statistic", "save_formula_statistic", "methods_section_text", "knowledge_ask",
                     "notebook_plan_template", "diagram_check", "data.tau", "params.epochs"):
            self.assertIn(name, t)
        for api in ("/api/interpret/check", "/api/interpret/decompose", "/api/interpret/model", "/api/interpret/diagnosis",
                    "/api/method/validate", "/api/method/save", "/api/method/methods_text", "/api/knowledge/ask",
                    "/api/notebook/template", "/api/diagram"):
            self.assertIn(api, PD.CAPTURE_APIS)

    def test_tool_names_exist(self):
        from spc_lab.studio import assistant as A
        have = {t[0] for t in A.TOOLS}
        for t in G.SPECS:
            self.assertIn(t, have)


# ====================================================================== 走一遍 run_on_page（假窗口代替网页）
class FakeExplainWindow:
    """像网页一样：取动作，按页面的写法发请求（带动作编号），报告做完。"""

    def __init__(self, port):
        from tests.test_page_drive import http
        self.http, self.port, self.stop, self.seen = http, port, False, []
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def loop(self):
        while not self.stop:
            code, r = self.http(self.port, "/api/drive/next", {"wait": 1})
            act = r.get("action") if code == 200 else None
            if not act:
                continue
            self.seen.append(act)
            p, hdr = act["params"], {PD.DRIVE_HEADER: act["id"]}
            if act["tool"] == "interpret_check":
                pre = G.preset_of(p.get("text"))
                req = {"kind": "formula", "text": pre[2], "name": pre[1], "dim": p["dim"], "corr": p["corr"], "direction": "upper"}
                code, res = self.http(self.port, "/api/interpret/check", req, hdr)
            elif act["tool"] == "diagram_check":
                code, res = self.http(self.port, "/api/diagram", {"text": p["text"]}, hdr)
            else:
                code, res = 400, {"error": "假窗口不会这个"}
            self.http(self.port, "/api/drive/done", {"id": act["id"], "ok": code == 200, "error": res.get("error", "")})


class RunOnPageTests(unittest.TestCase):
    def setUp(self):
        from tests.test_page_drive import DriveBase
        self.base = DriveBase("run")
        self.base.setUp()
        self.win = FakeExplainWindow(self.base.port)
        for _ in range(60):
            if PD.window_open():
                break
            time.sleep(0.05)

    def tearDown(self):
        self.win.stop = True
        self.win.th.join(5)
        self.base.tearDown()

    def test_check_on_page(self):
        out = PD.run_on_page("interpret_check", {"text": "stat = max(abs(white(x)))", "dim": 5})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["page"], "explain")
        self.assertIn("p = 5", out["line"])
        self.assertIn("变量间相关", PD.defaults_text(out["defaults_used"]))
        self.assertEqual(out["request"]["dim"], 5)
        self.assertEqual(self.win.seen[-1]["params"]["corr"], 0.5)

    def test_diagram_on_page_and_page_error(self):
        out = PD.run_on_page("diagram_check", {"text": "开始[开始] -> 结束[结束]"})
        self.assertTrue(out["ok"], out)
        self.assertIn("2 个节点、1 条箭头", out["line"])
        bad = PD.run_on_page("diagram_check", {"text": "a[开始] -> "})
        self.assertFalse(bad["ok"])
        self.assertIn("没有算出结果", bad["line"])

    def test_refused_value_never_reaches_window(self):
        n = len(self.win.seen)
        with self.assertRaises(PD.PageInputError):
            PD.run_on_page("interpret_check", {"dim": 30})
        self.assertEqual(len(self.win.seen), n)

    def test_not_drivable_raises(self):
        with self.assertRaises(PD.NotOnPage):
            PD.run_on_page("plan_from_text", {"text": "EWMA 小偏移"})


if __name__ == "__main__":
    unittest.main()
