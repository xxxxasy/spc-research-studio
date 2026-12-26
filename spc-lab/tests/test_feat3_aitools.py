"""AI 工具的几个缺口（补充实验 4“AI 途径与界面途径的一致性”查出的）：

1. 页面参数被 AI 工具静默丢掉（run_arl_study 的 steady / ml_reps，capability_analysis 的 ci_bound 等）：
   写进工具说明并转交；工具说明里没有的参数不再静默忽略，结果里写明“这些参数没有用上”。
2. 模型不给种子时看不到实际种子：结果里回显 used_settings（种子、目标 ARL₀、重复 / 校准次数）。
3. 结果超过 8000 字：先截短长列表（注明“共 N 条，只列前 k 条”），规则解读、输入回显、汇总数保留。
4. control_chart 的 t2 / gv 图用 columns，column 不再列为必填。
5. 模型省略参数时与界面默认值一致（只改 AI 工具这一层，接口自己的默认值不动）。

全部用模拟模型回复，不发任何真实或付费请求（_transport 和 urllib 都换成会报错的假函数）。
界面途径：直接调用网页用的接口函数（server.ROUTES），请求体按页面 JS 不改设置时发送的内容写。
页面默认值从 static/index.html、*.js 的源文字里读出来核对，不调用软件自己的函数核对自己。
"""
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from test_assistant import HAVE_NUMPY, anth_text, anth_tool
from test_ai_tools_all import ToolsBase

if HAVE_NUMPY:
    from spc_lab.studio import ai_tools as T
    from spc_lab.studio import analysis, api, server
    from spc_lab.studio import assistant as A
    from spc_lab.studio.store import STORE

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
FAST = {"n_cal": 500, "n_val": 500, "n_oc": 200}
EWMA = {"type": "ewma", "lambda": 0.1, "limits": "steady"}
SHEW = {"type": "shewhart"}
PROC1 = {"model": "iid", "phi": 0.5, "noise": "normal", "df": 5, "gamma_shape": 2, "lognorm_sigma": 0.5,
         "dim": 1, "corr": 0.5, "corr_type": "equi", "shift_dir": "first"}   # sim.js base().process 的页面默认


def ai(name, args, raw=False):
    ok, out = A.run_tool(name, args, raw_rows=raw)
    return ok, out, (json.loads(out) if out.startswith("{") and not out.endswith("已截断）") else None)


def ui(path, body):
    """界面途径：网页用的同一个接口函数（server.ROUTES）。"""
    return server.ROUTES[path](json.loads(json.dumps(body)))


class Captured(Exception):
    pass


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DroppedParams(ToolsBase):
    """第 1 条：页面会发送的参数，AI 工具要么转交，要么明说没有用上。"""

    def test_arl_steady_cyclic_and_ml_reps_reach_the_api(self):
        args = {"process": PROC1, "charts": [EWMA], "fault": {"type": "mean_shift", "tau": 50, "deltas": [1]},
                "target_arl0": 100, "seed": 5, **FAST, "steady": "cyclic", "ml_reps": 2}
        with mock.patch.object(api, "arl_study", wraps=api.arl_study) as spy:
            ok, out, r = ai("run_arl_study", args)
        self.assertTrue(ok, out[:300])
        sent = spy.call_args[0][0]
        self.assertEqual(sent["steady"], "cyclic")
        self.assertEqual(sent["ml_reps"], 2)
        self.assertEqual(r["steady"], "cyclic")
        self.assertNotIn("unused_args", r)
        # 与界面同一请求（页面“循环稳态”）的数字逐位相同，且有循环稳态的 steady_ced
        page = ui("/api/arl", dict(args, fault={"type": "mean_shift", "tau": 50, "drift_period": 50, "deltas": [1]}))
        self.assertEqual(page["steady"], "cyclic")
        for a_row, u_row in zip(r["results"], page["results"]):
            self.assertIn("steady_ced", a_row["oc"][0])
            self.assertEqual(a_row["oc"][0]["steady_ced"], u_row["oc"][0]["steady_ced"])
            self.assertEqual(a_row["h"], u_row["h"])
        self.assertEqual(r["used_settings"]["steady"], "cyclic")

    def test_capability_one_sided_bound(self):
        shaft = self.ds("轴径")
        base = {"dataset": shaft, "column": "diameter", "lsl": 9.95, "usl": 10.05, "conf": 0.95}
        ok, out, r = ai("capability_analysis", dict(base, subgroup_column="subgroup", ci_bound="lower"))
        self.assertTrue(ok, out[:300])
        page = ui("/api/stats/capability", dict(base, subgroup={"column": "subgroup"}, within="auto", transform="none",
                                                target=None, ci_bound="lower"))
        self.assertEqual(r["ci"]["bound"], "lower")
        self.assertEqual(page["ci"]["bound"], "lower")
        self.assertEqual([x["lower"] for x in r["ci"]["rows"]], [x["lower"] for x in page["ci"]["rows"]])
        self.assertTrue(all(x["upper"] is None for x in r["ci"]["rows"]))
        self.assertIn("单侧", json.dumps(r["interpretation"], ensure_ascii=False))
        # 两侧（默认）与单侧下限确实不同：转交前会被丢掉的就是这一项
        ok, out, two = ai("capability_analysis", dict(base, subgroup_column="subgroup"))
        self.assertEqual(two["ci"]["bound"], "two")
        self.assertNotEqual(two["ci"]["rows"][1]["lower"], r["ci"]["rows"][1]["lower"])

    def test_unknown_params_are_reported_not_silently_ignored(self):
        shaft = self.ds("轴径")
        ok, out, r = ai("normality_test", {"dataset": shaft, "column": "diameter", "fooo": 1, "steady_mode": "x"})
        self.assertTrue(ok)                                    # 流程不中断：按其余参数照常算
        self.assertEqual(r["unused_args"]["params"], ["fooo", "steady_mode"])
        self.assertIn("这些参数没有用上：fooo、steady_mode", r["unused_args"]["note"])
        self.assertIn("shapiro_wilk", json.dumps(r).lower().replace("-", "_"))
        # 出错时也写明
        ok, out, r = ai("normality_test", {"dataset": "d999", "column": "x", "colum": "x"})
        self.assertFalse(ok)
        self.assertEqual(r["unused_args"]["params"], ["colum"])
        self.assertIn("error", r)

    def test_params_that_cannot_be_used_together_are_reported(self):
        shaft = self.ds("轴径")
        ok, out, r = ai("capability_analysis", {"dataset": shaft, "column": "diameter", "lsl": 9.95, "usl": 10.05,
                                                "subgroup_column": "subgroup", "subgroup_size": 4, "zz": 1})
        self.assertTrue(ok, out[:300])
        self.assertEqual(r["unused_args"]["params"], ["zz", "subgroup_size"])
        saved = self.run_ok("save_formula_statistic", {"text": "stat = abs(x)", "name": "丙"})
        ok, out, r = ai("methods_section_text", {"id": saved["method"]["id"], "text": "stat = x"})
        self.assertTrue(ok, out[:300])
        self.assertEqual(r["unused_args"]["params"], ["text"])

    def test_unknown_params_note_reaches_the_model(self):
        self.ready("anthropic")
        shaft = self.ds("轴径")
        fake = self.use([anth_tool("normality_test", {"dataset": shaft, "column": "diameter", "alpha_level": 0.1}),
                         anth_text("好的。")])
        r = A.chat({"message": "检验正态性"})
        step = r["steps"][0]
        self.assertTrue(step["ok"])
        msgs = fake.calls[1]["body"]["messages"]
        blocks = [b for m in msgs if isinstance(m.get("content"), list) for b in m["content"]
                  if isinstance(b, dict) and b.get("type") == "tool_result"]
        text = blocks[-1]["content"] if isinstance(blocks[-1]["content"], str) else json.dumps(blocks[-1]["content"],
                                                                                             ensure_ascii=False)
        self.assertIn("这些参数没有用上：alpha_level", text)
        self.assertEqual(text, step["result"])                 # 模型看到的与“调用步骤”里列出的相同

    # 用白名单挑字段转交的工具：工具说明里写了的每个参数都要到达接口（逐个工具抓接口收到的请求）
    PICK_TOOLS = {
        "simulate_dataset": ("api", "data_simulate"), "run_arl_study": ("api", "arl_study"),
        "run_path_demo": ("api", "path_demo"), "capability_analysis": ("analysis", "capability"),
        "transform_dataset": ("api", "data_transform"), "filter_dataset_rows": ("datapreview", "data_explore"),
        "data_health_check": ("health_api", "check"), "structure_simulate": ("structures", "simulate_api"),
        "causal_preview": ("causal_api", "causal_preview"), "causal_simulate": ("causal_api", "causal_simulate"),
        "nn_check": ("nnarch_api", "validate_api"), "nn_train": ("nnarch_api", "train_api"),
        "validate_formula_statistic": ("method_api", "validate_api"), "save_formula_statistic": ("method_api", "save_api"),
        "rules_arl": ("cc_api", "rules_arl"), "ml_monitor": ("ml_api", "ml_monitor"),
        "open_real_dataset": ("realcases", "open_api"), "run_case_analysis": ("realcases", "run_api"),
        "knowledge_search": ("knowledge_api", "list_api"), "notebook_list": ("notebook", "list_api"),
        "notebook_plan_template": ("notebook", "template_api"), "report_draft": ("draft", "draft_api"),
        "paper_autofill": ("paper_api", "autofill_api"), "nn_export_code": ("nnarch_api", "export_api"),
        "methods_section_text": ("method_api", "methods_text_api"),
    }
    # 工具层改了名或换了形式再转交的参数（不是丢掉）
    RENAMED = {"capability_analysis": {"subgroup_column": "subgroup", "subgroup_size": "subgroup"},
               "nn_check": {"template": "arch"}, "nn_train": {"template": "arch"}, "nn_export_code": {"template": "arch"}}

    @staticmethod
    def sample(spec, key):
        t = spec.get("type")
        t = t[0] if isinstance(t, list) else t
        if spec.get("enum"):
            return spec["enum"][0]
        return {"string": "a", "number": 1.5, "integer": 2, "boolean": True, "array": [], "object": {}}.get(t, "a")

    def test_every_documented_param_reaches_the_api(self):
        import importlib
        for name, (mod, fn) in self.PICK_TOOLS.items():
            schema = A.TOOL_INDEX[name][2]
            args = {k: self.sample(v, k) for k, v in schema["properties"].items()}
            if name == "methods_section_text":
                args.pop("id")          # 给 id 时按已保存的统计量写（只用 id、calibration），这里查公式那一支
            if name == "paper_autofill":
                args["source"] = "builtin"
            if name in ("nn_check", "nn_train", "nn_export_code"):
                args["template"] = "mlp_ae"
                args.pop("arch")
            if name == "nn_train":
                args["budget"] = "std"
            if name == "capability_analysis":
                args.pop("subgroup_size")
            if name == "filter_dataset_rows":
                args["dataset"] = self.ds("轴径")
            if "charts" in args:
                args["charts"] = [SHEW]
            got = {}

            def capture(req, *a, **k):
                got["req"] = dict(req)
                raise Captured()
            m = importlib.import_module("spc_lab.studio." + mod)
            with mock.patch.object(m, fn, side_effect=capture):
                ok, out = A.run_tool(name, args, raw_rows=True)
            self.assertIn("req", got, (name, out[:300]))
            self.assertNotIn("unused_args", out, name)
            ren = self.RENAMED.get(name, {})
            for k in schema["properties"]:
                if k not in args:
                    continue
                want = ren.get(k, k)
                self.assertIn(want, got["req"], f"{name}：工具说明里的参数 {k} 没有交给接口")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class SettingsEcho(ToolsBase):
    """第 2 条：模型不给种子时，结果里写着实际用的种子、目标 ARL₀ 和重复次数，按这些设置在界面上重做得到同样的数字。"""

    def test_arl_echo_and_redo(self):
        args = {"charts": [SHEW, EWMA], "fault": {"type": "mean_shift", "deltas": [1]}, **FAST}
        ok, out, r = ai("run_arl_study", args)
        self.assertTrue(ok, out[:300])
        u = r["used_settings"]
        self.assertEqual(u["seed"], 20261212)
        self.assertEqual(u["target_arl0"], 370)
        self.assertEqual((u["n_cal"], u["n_val"], u["n_oc"]), (500, 500, 200))
        self.assertEqual(sorted(r["defaults_filled"]["params"]), ["seed", "target_arl0"])
        redo = ui("/api/arl", dict(args, seed=u["seed"], target_arl0=u["target_arl0"]))
        self.assertEqual([x["arl0"] for x in r["results"]], [x["arl0"] for x in redo["results"]])
        # 模型给了种子：照用，不算“补上的”
        ok, out, r2 = ai("run_arl_study", dict(args, seed=7, target_arl0=200))
        self.assertEqual(r2["used_settings"]["seed"], 7)
        self.assertNotIn("defaults_filled", r2)

    def test_path_compare_sweep_echo_seed(self):
        ok, out, p = ai("run_path_demo", {"charts": [SHEW], "fault": {"type": "mean_shift", "delta": 1, "tau": 100},
                                          "n_cal": 300})
        self.assertTrue(ok, out[:300])
        self.assertEqual(p["used_settings"]["seed"], 20261212)
        self.assertEqual(p["used_settings"]["length"], 300)
        self.assertEqual(p["used_settings"]["n_cal"], 300)
        tri = self.ds("三变量")
        ok, out, c = ai("compare_charts", {"mode": "labeled", "dataset": tri, "columns": ["temperature", "pressure"],
                                           "label": "fault", "charts": [{"type": "library", "method": "hotelling_t2",
                                                                         "params": {}}], "n_cal": 300})
        self.assertTrue(ok, out[:300])
        self.assertEqual(c["used_settings"]["seed"], 20261212)
        self.assertEqual(c["used_settings"]["target_arl0"], 200)
        self.assertEqual(c["used_settings"]["calibration"], "simulated")
        self.assertEqual(c["used_settings"]["n_cal"], 300)
        ok, out, s = ai("arl_sweep", {"charts": [SHEW], "fault": {"type": "mean_shift"}, "precision": "fast",
                                      "grid": {"start": 0, "stop": 1, "step": 1}})
        self.assertTrue(ok, out[:300])
        self.assertEqual(s["used_settings"]["seed"], 20261212)
        self.assertEqual(s["used_settings"]["precision"], "fast")
        self.assertIn("n_runs", s["used_settings"])
        self.assertIn("seed", s["defaults_filled"]["params"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class Truncation(ToolsBase):
    """第 3 条：超过 8000 字时先截短长列表，解读、输入回显、汇总数一定在。"""

    def test_synthetic_long_result(self):
        interp = {"level": "warn", "headline": "第二阶段有 812 个点超限", "checks": [["x" * 50, "说明" * 100]] * 3}
        res = {"input": {"dataset": "d1", "columns": ["a", "b"], "alpha": 0.0027}, "n_flag": 812,
               "flagged": [{"i": i, "t2": i * 0.5, "top": [{"var": "a", "share": 0.6}]} for i in range(812)],
               "loadings": [[0.1] * 3] * 40, "interpretation": interp}
        text = A.fit_result(res, 8000)
        self.assertLessEqual(len(text), 8000)
        r = json.loads(text)
        self.assertEqual(r["interpretation"], interp)
        self.assertEqual(r["input"], res["input"])
        self.assertEqual(r["n_flag"], 812)
        m = re.match(r"^…（共 812 条，只列前 (\d+) 条）$", r["flagged"][-1])
        self.assertTrue(m, r["flagged"][-1])
        self.assertEqual(int(m.group(1)), len(r["flagged"]) - 1)
        self.assertEqual(r["flagged"][:3], res["flagged"][:3])   # 留下的是开头几条，原样
        self.assertIn("共 N 条", r["shortened_note"])
        # 不超过上限时原样
        small = {"a": [1, 2, 3], "interpretation": {"x": 1}}
        self.assertEqual(A.fit_result(small, 8000), json.dumps(small, ensure_ascii=False))

    def test_saved_history_keeps_interpretation(self):
        # 本机保存的对话记录每步最多 4000 字：功能结果同样先截列表，解读保留
        from spc_lab.studio import ai_history
        interp = {"headline": "解读还在"}
        res = {"flagged": [{"i": i, "v": i * 1.5} for i in range(600)], "interpretation": interp}
        s = ai_history._clip(json.dumps(res, ensure_ascii=False))
        self.assertLessEqual(len(s), ai_history.MAX_STEP_CHARS)
        self.assertEqual(json.loads(s)["interpretation"], interp)
        self.assertTrue(ai_history._clip("字" * 5000).endswith("已截断）"))   # 不是 JSON 的文字照旧截尾

    def test_long_text_and_fallbacks(self):
        r = json.loads(A.fit_result({"text": "字" * 20000, "interpretation": {"h": "解读"}}, 3000))
        self.assertEqual(r["interpretation"], {"h": "解读"})
        self.assertIn("共 20000 字", r["text"])
        # 受保护的部分本身就超过上限：才整体截断，仍不超过上限
        out = A.fit_result({"interpretation": {"h": "长" * 5000}, "x": [1] * 100}, 2000)
        self.assertLessEqual(len(out), 2000)
        self.assertTrue(out.endswith("已截断）"))

    def test_pca_multivariate_keeps_interpretation(self):
        tri = self.ds("三变量")
        args = {"dataset": tri, "method": "pca", "columns": ["temperature", "pressure", "flow"], "phase": "phase2",
                "alpha": 0.0027, "ref_rows": 300, "n_components": "auto", "var_target": 0.85}
        ok, out = A.run_tool("multivariate_chart", args, raw_rows=True)
        self.assertTrue(ok)
        self.assertLessEqual(len(out), A.MAX_RESULT_CHARS)
        r = json.loads(out)
        with mock.patch.object(A, "MAX_RESULT_CHARS", 10 ** 9):
            ok, full_text = A.run_tool("multivariate_chart", args, raw_rows=True)
        full = json.loads(full_text)
        self.assertGreater(len(full_text), A.MAX_RESULT_CHARS)   # 这一项确实超过上限（补充实验 A38）
        self.assertEqual(r["interpretation"], full["interpretation"])
        self.assertEqual(r["input"], full["input"])
        for k in ("n_flag_t2", "n_flag_spe", "n_flag_ref", "n_flag_new", "ucl_t2", "ucl_spe"):
            self.assertEqual(r[k], full[k], k)
        self.assertIn("shortened_note", r)

    def test_long_lists_say_how_many(self):
        for name in ("list_chart_methods", "public_data_catalog", "list_datasets"):
            with mock.patch.object(A, "MAX_RESULT_CHARS", 3000):
                ok, out = A.run_tool(name, {})
                self.assertTrue(ok, name)
                self.assertLessEqual(len(out), 3000, name)
            r = json.loads(out)
            marks = [x for v in r.values() if isinstance(v, list) for x in v
                     if isinstance(x, str) and x.startswith("…（共 ")]
            self.assertTrue(marks, name)
        ok, out = A.run_tool("list_chart_methods", {})
        r = json.loads(out)
        total = int(re.search(r"共 (\d+) 条", r["methods"][-1]).group(1))
        with mock.patch.object(A, "MAX_RESULT_CHARS", 10 ** 9):
            ok, full = A.run_tool("list_chart_methods", {})
        self.assertEqual(total, len(json.loads(full)["methods"]))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ControlChartRequired(ToolsBase):
    """第 4 条：t2 / gv 图用 columns；column 不再是必填。"""

    def test_schema_and_calls(self):
        spec = A.TOOL_INDEX["control_chart"][2]
        self.assertEqual(spec["required"], ["dataset", "chart"])
        self.assertIn("t2", spec["properties"]["column"]["description"])
        tri = self.ds("三变量")
        ok, out, r = ai("control_chart", {"dataset": tri, "chart": "t2", "columns": ["temperature", "pressure", "flow"],
                                          "phase1": 200})
        self.assertTrue(ok, out[:300])
        self.assertNotIn("unused_args", r)
        ok, out, r = ai("control_chart", {"dataset": tri, "chart": "imr"})   # 单值图缺 column：中文报错
        self.assertFalse(ok)
        self.assertRegex(r["error"], r"[\u4e00-\u9fff]")


def _input_value(html, el_id):
    m = re.search(r'id="%s"[^>]*\svalue="([^"]*)"' % re.escape(el_id), html)
    return m.group(1) if m else None


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class PageDefaults(ToolsBase):
    """第 5 条：模型省略参数时，AI 途径与界面途径（页面不改设置时发送的请求）结果相同。"""

    def test_page_sources_hold_these_defaults(self):
        html = (STATIC / "index.html").read_text("utf-8")
        self.assertEqual(int(_input_value(html, "seed")), A.PAGE_SEED)
        self.assertEqual(float(_input_value(html, "vsiTarget")), A.VSI_PAGE_TARGET)
        self.assertRegex(html, r'<select id="ccRules">.*?<option value="we" selected>')   # 控制图页默认西电规则
        self.assertRegex(html, r'<select id="precision">.*?<option value="std" selected>')  # 5000/5000/3000
        mlcc = (STATIC / "mlcc.js").read_text("utf-8")
        self.assertRegex(mlcc, r'id: "mlccSeed"[^}]*value: "1"')                          # 机器学习监控页种子 1
        self.assertRegex(mlcc, r'id: "mlccPaths"[^}]*value: "2000"')
        sim = (STATIC / "sim.js").read_text("utf-8")
        self.assertIn('t.value = +$("dim").value > 1 ? 200 : 370;', sim)
        self.assertIn("std: [5000, 5000, 3000]", sim)
        cmp = (STATIC / "cmp.js").read_text("utf-8")
        self.assertIn("if (n) t.value = n > 1 ? 200 : 370;", cmp)
        # 接口自己的默认值没有改（别处也在用）：不给种子时接口仍用 1
        r = api.arl_study({"charts": [SHEW], "fault": {"type": "mean_shift", "deltas": [1]}, **FAST})
        self.assertEqual(r["config"]["seed"], 1)

    def same(self, a, b, keys):
        for k in keys:
            self.assertEqual(a[k], b[k], k)

    def test_arl_and_path_omitted(self):
        args = {"charts": [SHEW, EWMA], "fault": {"type": "mean_shift", "deltas": [1]}, **FAST}
        ok, out, r = ai("run_arl_study", args)
        page = ui("/api/arl", {"process": PROC1, "charts": [SHEW, EWMA],
                               "fault": {"type": "mean_shift", "tau": 1, "drift_period": 50, "deltas": [1]},
                               "target_arl0": 370, "seed": 20261212, **FAST, "steady": "conditional", "ml_reps": 1})
        for x, y in zip(r["results"], page["results"]):
            self.same(x, y, ("h", "arl0", "arl0_mcse"))
            self.assertEqual(x["oc"][0]["arl"], y["oc"][0]["arl"])
        # 多元：页面目标 ARL₀ 200
        mv = {"process": dict(PROC1, dim=3), "charts": [{"type": "library", "method": "hotelling_t2", "params": {}}],
              "fault": {"type": "mean_shift", "deltas": [1]}, **FAST}
        ok, out, r = ai("run_arl_study", mv)
        self.assertEqual(r["target_arl0"], 200)
        page = ui("/api/arl", dict(mv, target_arl0=200, seed=20261212,
                                   fault={"type": "mean_shift", "tau": 1, "drift_period": 50, "deltas": [1]}))
        self.same(r["results"][0], page["results"][0], ("h", "arl0"))
        ok, out, p = ai("run_path_demo", {"charts": [SHEW], "fault": {"type": "mean_shift", "delta": 1, "tau": 100}})
        page = ui("/api/path", {"process": PROC1, "charts": [SHEW], "fault": {"type": "mean_shift", "delta": 1, "tau": 100,
                                                                             "drift_period": 50},
                                "target_arl0": 370, "seed": 20261212, "length": 300})
        self.assertEqual(p["charts"][0]["h"], page["charts"][0]["h"])
        self.assertEqual(p["charts"][0]["first_alarm"], page["charts"][0]["first_alarm"])

    def test_compare_labeled_vsi_ml_cc_omitted(self):
        tri, shift = self.ds("三变量"), self.ds("均值偏移")
        cols = ["temperature", "pressure", "flow"]
        mv = [{"type": "library", "method": "hotelling_t2", "params": {}}]
        ok, out, c = ai("compare_charts", {"mode": "labeled", "dataset": tri, "columns": cols, "label": "fault",
                                           "charts": mv})
        self.assertTrue(ok, out[:300])
        page = ui("/api/compare", {"mode": "labeled", "dataset": tri, "columns": cols, "label": "fault",
                                   "calibration": "simulated", "target_arl0": 200, "charts": mv, "seed": 20261212})
        self.assertEqual(json.dumps(c["results"][0]["h"]), json.dumps(page["results"][0]["h"]))
        ok, out, c1 = ai("compare_charts", {"mode": "labeled", "dataset": tri, "columns": cols[:1], "label": "fault",
                                            "charts": [SHEW]})
        self.assertEqual(c1["target_arl0"], 370)                 # 只监控一列：370
        ok, out, v = ai("vsi_study", {"chart": "xbar", "deltas": [0.5, 1]})
        page = ui("/api/vsi", {"chart": "xbar", "lam": 0.1, "w": 0.67, "target_arl0": 370.4, "n0": 5, "n1": 5, "n2": 5,
                               "d1": 1.9, "d2": 0.1, "match": True, "deltas": [0.5, 1], "n_sim": 0, "seed": 20261212})
        self.assertEqual(json.dumps(v["settings"], sort_keys=True), json.dumps(_zh(page["settings"]), sort_keys=True))
        self.assertEqual(v["used_settings"]["target_arl0"], 370.4)
        ok, out, m = ai("ml_monitor", {"dataset": tri, "columns": cols, "phase1": 600, "method": "knn"})
        self.assertTrue(ok, out[:300])
        page = ui("/api/ml/monitor", {"dataset": tri, "columns": cols, "method": "knn", "params": {}, "phase1": 600,
                                      "holdout": 0.3, "n_paths": 2000, "seed": 1})
        self.assertEqual(m["h"], page["h"])
        self.assertEqual(m["seed"], 1)
        for chart, extra in (("imr", {}), ("cusum", {"k": 0.5, "h": 4.0})):
            ok, out, a = ai("control_chart", dict({"dataset": shift, "chart": chart, "column": "x"}, **extra))
            page = ui("/api/stats/chart", dict({"dataset": shift, "chart": chart, "column": "x", "rules": "we",
                                                "limits_from": "estimate", "transform": "none"},
                                               **extra, **({"fir": 0.0} if chart == "cusum" else {})))
            self.assertEqual(a["rules_set"], page["rules_set"])
            self.assertEqual([p["n_flagged"] for p in a["panels"]], [p["n_flagged"] for p in page["panels"]])

    def test_tool_descriptions_state_defaults(self):
        d = json.dumps([A.TOOL_INDEX[n][2] for n in ("run_arl_study", "run_path_demo", "compare_charts", "arl_sweep",
                                                    "vsi_study", "arl_estimated", "phase1_size", "sim_figures")],
                       ensure_ascii=False)
        self.assertGreaterEqual(d.count("20261212"), 8)
        self.assertIn("370.4", d)
        cc = json.dumps(A.TOOL_INDEX["control_chart"], ensure_ascii=False, default=str)
        self.assertIn("西电规则（默认", cc)


def _zh(v):
    if isinstance(v, dict):
        if "zh" in v and set(v) <= {"zh", "en"}:
            return _zh(v["zh"])
        return {k: _zh(x) for k, x in v.items() if k != "en" and not k.endswith("_en")}
    if isinstance(v, list):
        return [_zh(x) for x in v]
    return v


if __name__ == "__main__":
    unittest.main()
