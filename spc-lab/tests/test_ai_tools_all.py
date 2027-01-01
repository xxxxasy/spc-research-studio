"""AI 助手接上控制台全部功能（ai_tools.py）：每个新工具都能调用、参数错误给中文提示、受限操作不在清单里、
工具按组按需加载。全部用模拟回复，不发任何真实或付费请求（_transport 和 urllib 都换成假的）。"""
import json
import os
import re
import unittest
from unittest import mock

from test_assistant import KEY, AssistantBase, FakeService, anth_text, anth_tool, oai_text, oai_tool, HAVE_NUMPY

if HAVE_NUMPY:
    from spc_lab.studio import ai_tools as T
    from spc_lab.studio import assistant as A
    from spc_lab.studio import samples
    from spc_lab.studio.api import InputError
    from spc_lab.studio.store import STORE

CJK = re.compile(r"[\u4e00-\u9fff]")
FORMULA = "param lam = 0.1\nz = lam*x + (1-lam)*z_prev\nstat = abs(z)/sqrt(lam/(2-lam))"
CAUSAL = "x1 = e1\nx2 = 0.8*x1 + e2\nx3 = 0.6*x2 + e3"
SIM_DATA = {"source": "sim", "length": 160, "tau": 80, "shift_vars": [0], "delta": 2.0, "seed": 3}


def no_network(*a, **k):
    raise AssertionError("测试里不应联网")


class ToolsBase(AssistantBase):
    def setUp(self):
        super().setUp()
        samples.load_examples()
        self.ids = {d["name"]: d["id"] for d in STORE.list()}
        # 任何工具都不能联网、不能嵌套调用 AI
        for target in ("urllib.request.urlopen", "spc_lab.studio.assistant._transport"):
            p = mock.patch(target, side_effect=no_network)
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        STORE.clear()
        super().tearDown()

    def ds(self, word):
        return next(i for n, i in self.ids.items() if word in n)

    def run_ok(self, name, args, raw=False):
        ok, out = A.run_tool(name, args, raw_rows=raw)
        self.assertTrue(ok, (name, out[:400]))
        self.assertLessEqual(len(out), A.MAX_RESULT_CHARS + 20, name)
        self.assertNotIn(os.environ["SPC_LAB_HOME"], out, f"{name} 的结果里有本机路径")
        return json.loads(out) if not out.endswith("已截断）") else out


class EveryNewToolRuns(ToolsBase):
    """每个新加的工具都用合法参数调一次（与网页同一个接口函数）。"""

    def cases(self):
        tri, shaft, gauge = self.ds("三变量"), self.ds("轴径"), self.ds("量具")
        return [
            ("list_tool_groups", {}), ("load_tool_group", {"groups": ["nn", "causal"]}),
            ("describe_tools", {"names": ["control_chart", "nn_train"]}),
            ("request_delete_datasets", {"datasets": [tri]}),   # 只登记请求、不删（确认流程见 test_rc_aitools2）
            ("profile_dataset", {"dataset": tri}),
            ("filter_dataset_rows", {"dataset": tri, "filters": [{"column": "fault", "op": "=", "value": 1}]}),
            ("data_health_check", {"dataset": tri}),
            ("merge_by_time", "MERGE"),
            ("run_data_code", "CODE"),
            ("structure_catalog", {}), ("structure_catalog", {"key": "iid_normal"}),
            ("structure_simulate", {"structure": "iid_normal", "n": 200, "fault": {"type": "mean_shift", "delta": 1, "tau": 100}}),
            ("causal_templates", {}),
            ("causal_check", {"text": CAUSAL}),
            ("causal_preview", {"text": CAUSAL, "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 100}, "n": 300}),
            ("causal_simulate", {"text": CAUSAL, "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 100}, "n": 400}),
            ("dataset_fault_view", "CAUSAL_DS"),
            ("nn_templates", {}), ("nn_templates", {"key": "lstm_pred"}),
            ("nn_check", {"template": "cnn_ae", "p": 2}),
            ("nn_train", {"template": "mlp_ae", "source": "simulate", "train": {"epochs": 3, "n_train": 200},
                          "fault": {"type": "mean_shift", "delta": 2, "tau": 101}, "length": 200}),
            ("nn_export_code", {"template": "mlp_ae", "format": "pytorch"}),
            ("list_custom_methods", {}),
            ("validate_formula_statistic", {"text": FORMULA}),
            ("save_formula_statistic", {"text": FORMULA, "name": "测试 EWMA"}),
            ("get_custom_method", "SAVED_ID"),
            ("methods_section_text", {"text": FORMULA}),
            ("plan_from_text", {"text": "研究自相关多元过程的小偏移，比较 EWMA 和 MEWMA"}),
            ("interpret_check", {"text": "stat = mahal(x)", "dim": 3}),
            ("interpret_decompose", {"text": "stat = mahal(x)", "dim": 3, "data": SIM_DATA}),
            ("interpret_model", {"model": "sparse_ae", "dim": 3, "data": SIM_DATA}),
            ("diagnosis_methods", {}),
            ("arl_sweep", {"charts": [{"type": "ewma"}, {"type": "cusum"}], "fault": {"type": "mean_shift"}, "deltas": [1],
                           "precision": "fast", "target_arl0": 100}),
            ("arl_estimated", {"charts": [{"type": "shewhart"}], "fault": {"type": "mean_shift", "deltas": [1]},
                               "precision": "fast", "phase1": {"m": 50, "n": 1}}),
            ("phase1_size", {"chart": {"type": "shewhart"}, "precision": "fast", "target_arl0": 100}),
            ("vsi_study", {"chart": "xbar", "deltas": [0.5, 1]}),
            ("sim_figures", {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift"}, "figures": ["arl"],
                             "target_arl0": 100}),
            ("rules_arl", {"rules": "we"}),
            ("ml_monitor", {"dataset": tri, "columns": ["temperature", "pressure", "flow"], "phase1": 600, "method": "knn"}),
            ("capability_nonnormal", {"dataset": shaft, "column": "diameter", "lsl": 9.95, "usl": 10.05}),
            ("capability_sixpack", {"dataset": shaft, "column": "diameter", "lsl": 9.95, "usl": 10.05,
                                    "subgroup_column": "subgroup"}),
            ("tolerance_interval", {"dataset": shaft, "column": "diameter"}),
            ("rational_subgroup", {"dataset": shaft, "column": "diameter", "subgroup_size": 5}),
            ("gauge_nested", {"dataset": gauge, "column": "measurement", "part": "part", "operator": "operator"}),
            ("attribute_agreement", "ATTR"),
            ("gauge_linearity", "LIN"),
            ("gauge_type1", {"dataset": gauge, "column": "measurement", "reference": 10, "tolerance": 1}),
            ("list_real_datasets", {}), ("public_data_catalog", {}),
            ("open_real_dataset", {"kind": "builtin", "key": "nist_lithography"}),
            ("run_case_analysis", {"dataset": self.ds("均值偏移")}),
            ("knowledge_search", {"q": "causal"}), ("knowledge_get", "CARD"), ("knowledge_ask", {"question": "自编码器监控"}),
            ("knowledge_patterns", {}),
            ("notebook_list", {}), ("notebook_plan_template", {"topic": "自相关过程的 EWMA 残差图"}), ("notebook_get", "NOTE"),
            ("report_draft", {"items": [{"title": "EWMA 图", "interpretation": {"headline": "第 105 点报警"},
                                         "config": {"api": "/api/stats/chart", "request": {"chart": "ewma"}}}]}),
            ("paper_list", {}), ("paper_get", "PAPER"), ("paper_autofill", {"source": "builtin", "chart": "ewma"}),
            ("diagram_check", {"text": "a[数据] -> b[方法] -> c[结论]"}),
            ("help_search", {"query": "因果"}), ("spc_terms", {"query": "ARL"}),
        ]

    def special(self, key, ctx):
        from spc_lab.studio import notebook, paper_api, store, knowledge_api
        if key == "CAUSAL_DS":
            return {"dataset": ctx["causal"]}
        if key == "SAVED_ID":
            return {"id": ctx["saved"]}
        if key == "CARD":
            return {"id": knowledge_api.list_api({})["cards"][0]["id"]}
        if key == "ATTR":
            rows = [(s, a, ("ok" if (s + a) % 3 else "ng")) for s in range(6) for a in range(3) for _ in range(2)]
            d = STORE.add("属性", {"sample": [str(r[0]) for r in rows], "appraiser": ["A%d" % r[1] for r in rows],
                                  "rating": [r[2] for r in rows]}, "imported", {})
            return {"dataset": d.id, "column": "rating", "sample": "sample", "appraiser": "appraiser"}
        if key == "CODE":
            import numpy as np
            d = STORE.add("代码输入", {"x": np.arange(10.0)}, "imported", {})
            return {"code": "x = data[0]['x']\nsave_dataset('翻倍', {'y': x * 2})\nresult = {'n': int(x.size)}", "datasets": [d.id]}
        if key == "MERGE":
            import numpy as np
            a = STORE.add("记录仪甲", {"time": ["2026-01-03 08:00:%02d" % (2 * i) for i in range(30)],
                                     "temp": np.arange(30.0)}, "imported", {})
            b = STORE.add("记录仪乙", {"t": np.arange(0.0, 60.0, 3.0), "press": np.arange(20.0)}, "imported", {})
            return {"inputs": [{"dataset": a.id, "time_column": "time", "tz": "+08:00"},
                               {"dataset": b.id, "time_column": "t", "time_unit": "elapsed_s", "start": "2026-01-03 00:00:00"}],
                    "bin": 10, "bin_unit": "s"}
        if key == "LIN":
            import numpy as np
            ref = np.repeat([2.0, 4.0, 6.0, 8.0, 10.0], 6)
            y = ref + 0.02 * ref + np.random.default_rng(1).normal(0, 0.05, ref.size)
            d = STORE.add("线性", {"ref": ref, "y": y}, "imported", {})
            return {"dataset": d.id, "column": "y", "reference": "ref"}
        if key == "NOTE":
            e = notebook.save_api({"entry": {"kind": "note", "title": "笔记一", "body": "只是测试"}})
            eid = (e.get("entry") or {}).get("id") or notebook.list_api({})["entries"][0]["id"]
            return {"id": eid}
        if key == "PAPER":
            p = paper_api.save_api({"paper": {"title": "测试论文", "lang": "zh"}})
            return {"id": p["paper"]["id"]}
        raise KeyError(key)

    def test_every_new_tool_runs(self):
        ctx = {}
        seen = set()
        for name, args in self.cases():
            if isinstance(args, str):
                args = self.special(args, ctx)
            r = self.run_ok(name, args)
            seen.add(name)
            if name == "causal_simulate":
                ctx["causal"] = r["dataset"]["id"]
                self.assertIn("root_cause", r["dataset"]["columns"])
            if name == "save_formula_statistic":
                ctx["saved"] = r["method"]["id"]
        new = {t[0] for t in T.EXTRA_TOOLS + T.GROUP_TOOLS}
        self.assertEqual(new - seen, {"fault_diagnosis"}, "有新工具没测到")   # fault_diagnosis 见 DiagnosisPlugin

    def test_fault_diagnosis_without_plugin_explains_in_chinese(self):
        ok, out = A.run_tool("fault_diagnosis", {"method": "nope", "data": SIM_DATA})
        self.assertFalse(ok)
        self.assertIn("插件", out)

    def test_tool_results_have_no_local_paths(self):
        home = os.environ["SPC_LAB_HOME"]
        for name, args in (("list_custom_methods", {}), ("diagnosis_methods", {}), ("knowledge_search", {}),
                           ("notebook_list", {}), ("public_data_catalog", {})):
            ok, out = A.run_tool(name, args)
            self.assertTrue(ok, out)
            self.assertNotIn(home, out)
        self.assertEqual(A._no_local_paths({"dir": home + "/m", "note": f"见 {home}/x"}, [home]),
                         {"dir": A.PATH_HIDDEN, "note": "见 ～/x"})


class DiagnosisPlugin(ToolsBase):
    """带诊断的统计量来自本机插件：用测试插件（不是用户自己的统计线插件）验证 fault_diagnosis。"""

    def test_fault_diagnosis_with_test_plugin(self):
        import tempfile
        from pathlib import Path
        from test_local_plugins import make_plugin
        from spc_lab.studio import local_plugins as lp
        d = Path(tempfile.mkdtemp()) / "plugins"
        d.mkdir()
        with mock.patch.dict(os.environ, {"SPC_LAB_PLUGINS_DIR": str(d)}):
            lp.reset_for_tests()
            try:
                make_plugin(d)
                lp.load_all(force=True)
                ms = self.run_ok("diagnosis_methods", {})
                self.assertEqual([m["key"] for m in ms["methods"]], ["demo_t2diag"])
                r = self.run_ok("fault_diagnosis", {"method": "demo_t2diag", "dim": 3,
                                                    "data": dict(SIM_DATA, length=200, tau=100), "arl0": 100})
                self.assertTrue(r["events"])
                self.assertNotIn(str(d), json.dumps(r))
            finally:
                lp.reset_for_tests()


class NeuralNetworkAndCausal(ToolsBase):
    """用户点名的两块：可调神经网络、因果数据设计。"""

    def test_own_architecture_runs_in_arl_study_and_compare(self):
        from spc_lab.studio import nnarch
        arch = nnarch.template_arch("mlp_ae")
        arch["layers"][1]["units"] = 12          # 改一层：自己的结构
        chk = self.run_ok("nn_check", {"arch": arch, "p": 1})
        self.assertTrue(chk["ok"])
        self.assertTrue(all("explain" in L for L in chk["layers"]))
        self.assertIn("tips", chk)
        bad = dict(arch, layers=arch["layers"] + [{"id": "L9", "type": "lstm", "hidden": 999}])
        r = self.run_ok("nn_check", {"arch": bad})          # 检查本身成功，结论是结构有错
        self.assertFalse(r["ok"])
        self.assertTrue(r["errors"] and all(CJK.search(e) for e in r["errors"]), r["errors"])
        ok, out = A.run_tool("nn_check", {"arch": {"task": "classify", "layers": []}})
        self.assertFalse(ok)
        self.assertTrue(CJK.search(out), out)
        nn = {"type": "library", "method": "nn_custom", "params": {"arch": arch, "n_train": 200, "epochs": 2}}
        r = self.run_ok("run_arl_study", {"charts": [{"type": "ewma"}, nn], "fault": {"type": "mean_shift", "deltas": [2]},
                                          "n_cal": 500, "n_val": 500, "n_oc": 300, "target_arl0": 50})
        names = [x["name"] for x in r["results"]]
        self.assertTrue(any(n.startswith("nn_custom(arch=") for n in names), names)
        r = self.run_ok("compare_charts", {"mode": "simulation", "charts": [{"type": "ewma"}, nn], "target_arl0": 50,
                                           "fault": {"type": "mean_shift", "deltas": [2]}, "n_cal": 500, "n_val": 500,
                                           "n_oc": 300})
        self.assertIn("results", r)
        tr = self.run_ok("nn_train", {"arch": arch, "train": {"epochs": 2, "n_train": 200}, "length": 150,
                                      "fault": {"type": "mean_shift", "delta": 2, "tau": 80}})
        self.assertEqual(tr["chart_spec"]["method"], "nn_custom")
        self.assertNotIn("stat", tr["path"])
        detail = self.run_ok("nn_templates", {"key": "res_ae"})
        self.assertIn("residuals", detail["template"]["arch"])
        self.assertTrue(detail["check"]["ok"])

    def test_causal_graph_edit_check_and_generate(self):
        r = self.run_ok("causal_check", {"text": CAUSAL, "edits": [
            {"op": "add_edge", "from": "x1", "to": "x3", "coef": 0.3},
            {"op": "set_coef", "from": "x1", "to": "x2", "coef": 0.5},
            {"op": "add_variable", "name": "x4"}, {"op": "add_edge", "from": "x3", "to": "x4", "coef": 0.9, "lag": 1}]})
        self.assertEqual(r["equations"]["x2"], "0.5*x1 + e2")
        self.assertIn("0.3*x1", r["equations"]["x3"])
        self.assertEqual(r["kind"], "dynamic")
        r2 = self.run_ok("causal_check", {"text": r["text"], "edits": [{"op": "remove_variable", "name": "x4"}]})
        self.assertEqual(r2["variables"], ["x1", "x2", "x3"])
        g = self.run_ok("causal_check", {"nodes": [{"name": "a"}, {"name": "b"}], "edges": [{"from": "a", "to": "b", "coef": 0.7}]})
        self.assertEqual(g["edges"][0]["coef"], 0.7)
        for bad in ({"text": CAUSAL, "edits": [{"op": "remove_edge", "from": "x3", "to": "x1"}]},
                    {"text": CAUSAL, "edits": [{"op": "drop_all"}]},
                    {"text": "x1 = __import__('os')"},
                    {"text": "x1 = x2 + e1\nx2 = x1 + e2"}):
            ok, out = A.run_tool("causal_check", bad)
            self.assertFalse(ok, bad)
            self.assertTrue(CJK.search(json.loads(out)["error"]), out)
        pv = self.run_ok("causal_preview", {"text": r["text"], "fault": {"root": "x1", "type": "drift", "delta": 2, "tau": 50},
                                            "n": 200})
        self.assertNotIn("series", pv)
        self.assertEqual(pv["labels"]["roots"], ["x1"])
        n0 = len(STORE.list())
        sim = self.run_ok("causal_simulate", {"text": r["text"], "n": 300,
                                              "fault": [{"root": "x2", "type": "mean_shift", "delta": 1.5, "tau": 150}]})
        self.assertEqual(len(STORE.list()), n0 + 1)
        self.assertEqual(sim["labels"]["roots"], ["x2"])
        # 生成的数据集可直接用于多图对比（带标签）
        cmp = self.run_ok("compare_charts", {"mode": "labeled", "dataset": sim["dataset"]["id"], "columns": ["x1", "x2", "x3"],
                                             "label": "fault", "charts": [{"type": "library", "method": "hotelling_t2"}],
                                             "target_arl0": 100, "calibration": "simulated", "n_cal": 500, "n_val": 500})
        self.assertIn("results", cmp)


class ChineseErrors(ToolsBase):
    """参数错了，回给模型的是中文说明（不是英文异常原文或调用栈）。"""

    BAD_NO_REQUIRED = {
        "structure_catalog": {"key": "nope"}, "causal_check": {}, "nn_templates": {"key": "nope"},
        "nn_check": {"template": "nope"}, "nn_train": {"source": "x"}, "nn_export_code": {"format": "drawio"},
        "methods_section_text": {}, "interpret_check": {}, "interpret_decompose": {}, "vsi_study": {"chart": "bad"},
        "rules_arl": {"rules": "bad"}, "notebook_list": {"kind": "bad"}, "load_tool_group": {"groups": ["nope"]},
        "arl_sweep": {"charts": "x", "fault": 3},
    }
    ALWAYS_OK = {"list_tool_groups", "list_custom_methods", "diagnosis_methods", "causal_templates", "list_real_datasets",
                 "public_data_catalog", "knowledge_search", "knowledge_patterns", "paper_list", "spc_terms",
                 "profile_dataset_x"}

    def check_cn(self, name, args):
        ok, out = A.run_tool(name, args)
        self.assertFalse(ok, (name, args, out[:200]))
        err = json.loads(out)["error"]
        self.assertTrue(CJK.search(err), (name, err))
        self.assertNotIn("Traceback", err)
        self.assertNotRegex(err, r"\b(KeyError|TypeError|AttributeError|NoneType)\b")

    def test_missing_or_wrong_arguments_give_chinese(self):
        for name, desc, schema, fn in T.EXTRA_TOOLS + T.GROUP_TOOLS:
            if schema.get("required"):
                self.check_cn(name, {})
                wrong = {k: [1, 2] for k in schema["required"]}   # 类型全错
                self.check_cn(name, wrong)
            elif name in self.BAD_NO_REQUIRED:
                self.check_cn(name, self.BAD_NO_REQUIRED[name])
            else:
                self.assertIn(name, self.ALWAYS_OK, f"{name} 没有错误参数的用例")
        self.check_cn("profile_dataset", {"dataset": "d999"})
        self.check_cn("ml_monitor", {"dataset": self.ds("三变量"), "columns": ["nope"], "method": "knn"})

    def test_program_error_inside_a_tool_is_chinese_and_does_not_break_chat(self):
        with mock.patch.object(T, "_t_terms", side_effect=ZeroDivisionError("division by zero")):
            with mock.patch.dict(A.TOOL_INDEX, {"spc_terms": ("spc_terms", "", {}, T._t_terms)}):
                ok, out = A.run_tool("spc_terms", {})
        self.assertFalse(ok)
        err = json.loads(out)["error"]
        self.assertIn("术语表", err)
        self.assertTrue(CJK.search(err))
        self.assertNotIn("division", err)


class Restrictions(ToolsBase):
    """受限操作确实不在清单里，接了的也只开放安全的一部分。"""

    FORBIDDEN = ("delete", "remove", "rename", "import", "configure", "config", "api_key", "secret", "password", "login",
                 "plugin", "download", "upload", "exec", "eval", "shell", "run_code", "python", "read_file", "write_file",
                 "settings", "encrypt")

    # 唯一例外：request_delete_datasets 只登记删除请求，删不删由用户在网页确认框里点（ai_delete.py，测试见 test_rc_aitools2）
    ALLOWED = {"request_delete_datasets"}

    def test_no_dangerous_tool_names(self):
        for name in set(A.TOOL_INDEX) - self.ALLOWED:
            for w in self.FORBIDDEN:
                self.assertNotIn(w, name, name)

    def test_every_server_route_is_classified(self):
        from spc_lab.studio import server
        routes = set(server.ROUTES) | set(server.GET_ROUTES)
        classified = set(T.ROUTE_TOOLS) | set(T.UI_ONLY) | set(T.NOT_FOR_AI)
        self.assertEqual(routes - classified, set(), "server.py 有新接口：请在 ai_tools 里登记接给哪个工具或为什么不接")
        self.assertFalse(set(T.ROUTE_TOOLS) & set(T.NOT_FOR_AI))
        for route, tool in T.ROUTE_TOOLS.items():
            self.assertIn(tool, A.TOOL_INDEX, route)
        # 不接的接口函数确实没有直接出现在任何工具里
        banned = {server.ROUTES[r] for r in T.NOT_FOR_AI if r in server.ROUTES}
        self.assertFalse(banned & {t[3] for t in A.TOOLS})

    def test_formula_only_and_create_only(self):
        for name in ("validate_formula_statistic", "save_formula_statistic", "interpret_check", "methods_section_text"):
            ok, out = A.run_tool(name, {"kind": "code", "text": "def statistic(x, state, params):\n    return x, state",
                                        "name": "代码"})
            self.assertFalse(ok, name)
            self.assertIn("公式写法", out)
        r = self.run_ok("save_formula_statistic", {"text": FORMULA, "name": "甲"})
        first = r["method"]["id"]
        r2 = self.run_ok("save_formula_statistic", {"text": FORMULA.replace("0.1", "0.2"), "name": "乙", "id": first})
        self.assertNotEqual(r2["method"]["id"], first)   # 给了 id 也是新建，不覆盖
        ok, out = A.run_tool("save_formula_statistic", {"text": FORMULA, "name": "甲"})
        self.assertFalse(ok)
        self.assertIn("已经有一个叫", out)
        got = self.run_ok("get_custom_method", {"id": first})
        self.assertIn("0.1", got["method"]["text"])
        # 新建的统计量可直接放进 ARL 比较
        arl = self.run_ok("run_arl_study", {"charts": [r["chart_spec"]], "fault": {"type": "mean_shift", "deltas": [1]},
                                            "n_cal": 500, "n_val": 500, "n_oc": 300, "target_arl0": 50})
        self.assertEqual(len(arl["results"]), 1)

    def test_no_download_and_no_nested_ai(self):
        from spc_lab.studio import knowledge_api, method_api, samples as S
        with mock.patch.object(S, "_download_script", side_effect=AssertionError("不应下载")):
            ok, out = A.run_tool("open_real_dataset", {"kind": "public", "key": "skab"})
        self.assertFalse(ok)
        self.assertTrue(CJK.search(out))
        with mock.patch.object(knowledge_api.K, "ask", return_value={"local": {"text": "x"}}) as ask:
            self.run_ok("knowledge_ask", {"question": "EWMA", "mode": "ai"})
        self.assertEqual(ask.call_args.kwargs.get("use_ai"), False)
        with mock.patch.object(method_api, "plan_upload_api", wraps=method_api.plan_upload_api) as plan:
            self.run_ok("plan_from_text", {"text": "EWMA 自相关", "use_ai": True})
        self.assertIs(plan.call_args.args[0]["use_ai"], False)
        ok, out = A.run_tool("paper_autofill", {"source": "repro"})
        self.assertFalse(ok)

    def test_raw_rows_follow_consent(self):
        args = {"dataset": self.ds("三变量"), "filters": [{"column": "fault", "op": "=", "value": 1}], "limit": 5}
        off = self.run_ok("filter_dataset_rows", args)
        self.assertNotIn("rows", off)
        self.assertEqual(off["note"], A.RAW_OFF_NOTE)
        self.assertEqual(off["matched"], 160)
        on = self.run_ok("filter_dataset_rows", args, raw=True)
        self.assertEqual(len(on["rows"]), 5)
        prof = self.run_ok("profile_dataset", {"dataset": self.ds("三变量")})
        self.assertNotIn("top", json.dumps(prof))

    def test_tools_do_not_change_existing_data(self):
        before = {d["id"]: (d["name"], d["rows"]) for d in STORE.list()}
        tri = self.ds("三变量")
        for name, args in (("transform_dataset", {"dataset": tri, "op": "select", "columns": ["temperature"]}),
                           ("filter_dataset_rows", {"dataset": tri, "sort": {"column": "temperature", "desc": True}}),
                           ("data_health_check", {"dataset": tri}), ("run_case_analysis", {"dataset": self.ds("均值偏移")})):
            self.run_ok(name, args)
        after = {d["id"]: (d["name"], d["rows"]) for d in STORE.list()}
        for k, v in before.items():
            self.assertEqual(after.get(k), v)


class LazyLoading(AssistantBase):
    """工具按组按需加载：核心组 + 页面组 + 对话里用过 / 加载过的组。"""

    def setUp(self):
        super().setUp()
        p = mock.patch("urllib.request.urlopen", side_effect=no_network)
        p.start()
        self.addCleanup(p.stop)

    def test_groups_cover_every_tool_once(self):
        seen = [n for g in T.GROUPS.values() for n in g["tools"]]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(set(seen), set(A.TOOL_INDEX))
        # 第 9 个是 describe_tools（查功能的完整参数），第 10 个是 run_data_code（现成功能做不到的数据整理用代码做）
        self.assertLessEqual(len(T.GROUPS["core"]["tools"]), 10)
        for page, gs in T.PAGE_GROUPS.items():
            for g in gs:
                self.assertIn(g, T.GROUPS, page)
        self.assertEqual(A.active_groups(), ["core"])
        self.assertEqual(A.active_groups("nn"), ["core", "nn"])
        self.assertEqual(A.active_groups("causal", extra=["nn"]), ["core", "causal", "nn"])
        self.assertEqual(set(A.active_tools(A.active_groups(extra="all"))), set(A.TOOL_INDEX))

    def test_model_loads_a_group_then_uses_it_anthropic_tools_stay_fixed(self):
        self.ready("anthropic")
        fake = self.use([
            anth_tool("load_tool_group", {"groups": ["nn"]}, "toolu_a"),
            anth_tool("nn_templates", {"key": "mlp_ae"}, "toolu_b"),
            anth_text("模板的结构见上面。"),
        ])
        from spc_lab.studio import ai_usage
        n0 = len(ai_usage.rows())
        r = A.chat({"message": "给我一个自编码器结构"})
        self.assertEqual([s["tool"] for s in r["steps"]], ["load_tool_group", "nn_templates"])
        self.assertTrue(all(s["ok"] for s in r["steps"]), r["steps"])
        self.assertEqual(r["steps"][1]["title"], "网络模板")
        # Claude 的接口：一段对话里工具和系统提示固定（全部工具一开始就带上），加载工具组不改它们；
        # 新的 Claude 模型把 thinking 块绑定在系统提示和工具上，变了就返回 400
        tools = [{t["name"] for t in c["body"]["tools"]} for c in fake.calls]
        self.assertTrue(all(t == set(A.TOOL_INDEX) for t in tools))
        sys0 = "".join(b["text"] for b in fake.calls[0]["body"]["system"])
        self.assertIn("不需要先调用 load_tool_group", sys0)
        self.assertIn("- nn 可调神经网络：", sys0)
        self.assertTrue(all(c["body"]["system"] == fake.calls[0]["body"]["system"] for c in fake.calls))
        self.assertEqual(r["tool_groups"], ["core", "nn"])
        self.assertEqual(len(ai_usage.rows()) - n0, 3)   # 用量记账照旧：每次请求一条
        # 下一问不用再加载：对话里用过的组一直带着
        fake2 = self.use([anth_text("好的")])
        A.chat({"message": "谢谢"})
        self.assertTrue(set(T.GROUPS["nn"]["tools"]) <= {t["name"] for t in fake2.calls[0]["body"]["tools"]})

    def test_page_context_brings_its_group_openai_compatible(self):
        self.ready("deepseek")
        fake = self.use([
            oai_tool("causal_simulate", {"text": CAUSAL, "n": 200,
                                         "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 100}}),
            oai_text("数据已生成。"),
        ])
        r = A.chat({"message": "按这个因果图生成数据", "context": {"page": "causal", "page_title": "因果数据集"}})
        self.assertTrue(r["steps"][0]["ok"], r["steps"])
        names = {t["function"]["name"] for t in fake.calls[0]["body"]["tools"]}
        self.assertTrue(set(T.GROUPS["causal"]["tools"]) <= names)
        self.assertNotIn("nn_train", names)
        self.assertEqual(fake.calls[0]["body"]["messages"][0]["role"], "system")
        # 换到 AI 助手页（没有页面信息）再问：历史里用过 causal_simulate，causal 组仍在，各家接口看到历史里的调用都对得上
        fake2 = self.use([oai_text("好")])
        A.chat({"message": "再说说"})
        names2 = {t["function"]["name"] for t in fake2.calls[0]["body"]["tools"]}
        self.assertIn("causal_simulate", names2)

    def test_all_groups_on_request_and_bad_option(self):
        self.ready("anthropic")
        fake = self.use([anth_text("好")])
        A.chat({"message": "hi", "tool_groups": "all"})
        self.assertEqual({t["name"] for t in fake.calls[0]["body"]["tools"]}, set(A.TOOL_INDEX))
        for bad in ("everything", [1], {"a": 1}):
            with self.assertRaises(InputError):
                A.chat({"message": "hi", "tool_groups": bad})

    def test_bedrock_tool_config_is_fixed_full_set(self):
        self.ready("bedrock")
        reply = {"output": {"message": {"role": "assistant", "content": [{"text": "好"}]}}, "stopReason": "end_turn"}
        fake = self.use([reply])
        A.chat({"message": "hi", "context": {"page": "msa"}})
        names = {t["toolSpec"]["name"] for t in fake.calls[0]["body"]["toolConfig"]["tools"]}
        self.assertEqual(names, set(A.TOOL_INDEX))   # Bedrock 上多是 Claude：同样整段对话固定带全部工具

    def test_bad_group_name_is_chinese_and_ignored(self):
        ok, out = A.run_tool("load_tool_group", {"groups": ["nope"]})
        self.assertFalse(ok)
        self.assertIn("没有这个工具组", out)
        msgs = [{"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "load_tool_group",
                                                   "input": {"groups": ["nope"]}}]}]
        self.assertEqual(A.active_groups("", msgs), ["core"])
        ok, out = A.run_tool("load_tool_group", {"groups": ["all"]})
        self.assertTrue(ok)
        self.assertEqual(set(json.loads(out)["loaded"]), set(T.group_names()))

    def test_unloaded_registered_tool_still_runs_with_same_checks(self):
        # 小模型偶尔直接调用还没加载的组里的工具：照常执行（同样的检查），它所在的组随后自动带上
        ok, out = A.run_tool("spc_terms", {"query": "CUSUM"})
        self.assertTrue(ok)
        msgs = [{"role": "assistant", "tool_calls": [{"id": "c", "type": "function",
                                                      "function": {"name": "spc_terms", "arguments": "{}"}}]}]
        self.assertEqual(A.active_groups("", msgs), ["core", "help"])

    def test_old_callers_still_get_all_tools(self):
        # 多模型对比的估算等旧调用方式：不带参数时仍是全部工具
        self.assertEqual(len(A._openai_tools()), len(A.TOOLS))
        self.assertEqual(len(A._anthropic_tools()), len(A.TOOLS))
        self.assertEqual(len(A._bedrock_tools()["tools"]), len(A.TOOLS))


class TokenEstimate(unittest.TestCase):
    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_core_is_much_smaller_than_before(self):
        r = T.token_report()
        self.assertLess(r["core"]["chars"], 0.5 * r["before_19"]["chars"])
        self.assertGreater(r["all"]["chars"], r["before_19"]["chars"])
        for k, v in r.items():
            if k.startswith("core+"):
                self.assertLess(v["chars"], r["before_19"]["chars"], k)   # 核心 + 任一组都比改动前的 19 个小
        lo, hi = r["core"]["other"]
        self.assertLess(lo, hi)


if __name__ == "__main__":
    unittest.main()
