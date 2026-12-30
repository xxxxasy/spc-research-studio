"""feat2-ai：AI 助手从一句话走完整条流程（每问上限、到上限后“继续”、防空转、用量），以及比较功能向 AI 开放的设置。

全部用假的 AI 服务（A._transport 换成按脚本回复的函数），不发真实请求、不花钱。
脚本里的“模型”像真模型一样只看对话里的功能结果文字来决定下一步的参数（例如数据集 id 用正则从结果里找），
这样能检查后一步确实用的是前一步的结果。**这里测的是控制台这一侧，不代表任何真实模型的效果。**
"""
import json
import os
import re
import tempfile
import unittest
from unittest import mock

try:
    import numpy as np  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import assistant as A
    from spc_lab.studio import compare
    from spc_lab.studio.api import InputError
    from spc_lab.studio.store import STORE

KEY = "sk-test-0123456789abcdef"
USAGE = {"input_tokens": 100, "output_tokens": 20}
VARS = ["x1", "x2", "x3", "x4"]


def anth_text(text):
    return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "usage": dict(USAGE)}


def anth_tools(calls, tid):
    return {"content": [{"type": "tool_use", "id": f"{tid}_{i}", "name": n, "input": a} for i, (n, a) in enumerate(calls)],
            "stop_reason": "tool_use", "usage": dict(USAGE)}


def tool_results(body):
    """整段对话里（不只是这一问）按顺序的功能结果文字。"""
    out = []
    for m in body["messages"]:
        if m["role"] == "user" and isinstance(m["content"], list):
            out += [b["content"] for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
    return out


def ds_id(text):
    m = re.search(r'"dataset": \{"id": "(d\d+)"', text)
    return m.group(1) if m else None


def interp(text):
    try:
        return json.loads(text).get("interpretation")
    except ValueError:      # 结果被截断（超过 8000 字）时模型只能读到前面的文字
        m = re.search(r'"headline": "([^"]*)"', text)
        return {"headline": m.group(1)} if m else None


# 从一句话到报告草稿：每次请求只调一个功能（最费请求次数的情形）。参数只从前面的功能结果文字里取。
def _a_sim_eval(r):
    tpl = next(t for t in json.loads(r[1])["templates"] if t["key"] == "chain")
    return {"text": tpl["text"], "fault": {"root": "x2", "type": "mean_shift", "delta": 2, "tau": 300},
            "n": 500, "seed": 3, "name": "AI-链式-评价"}


def _a_sim_ref(r):
    tpl = next(t for t in json.loads(r[1])["templates"] if t["key"] == "chain")
    return {"text": tpl["text"], "n": 400, "seed": 11, "name": "AI-链式-参考（无故障）"}


def _a_compare(r):
    keys = [m["key"] for m in json.loads(r[6])["methods"]]
    assert "hotelling_t2" in keys and "mewma" in keys, keys
    return {"mode": "labeled", "dataset": ds_id(r[2]), "columns": VARS, "label": "fault", "cause_column": "root_cause",
            "phase1": 200, "charts": [{"type": "library", "method": "hotelling_t2"},
                                      {"type": "library", "method": "mewma", "params": {"lam": 0.2}}],
            "target_arl0": 200, "calibration": "reference",
            "reference": {"datasets": [ds_id(r[3])], "standardize": "own"}, "block": 5, "n_cal": 400,
            "drift": {"columns": ["x1"], "time_constant": 200, "guard": 30, "clip": 3}, "loc_method": "marginal"}


def _a_alarm(r):
    return {"dataset": ds_id(r[2]), "columns": VARS, "ref_rows": 200}


def _a_report(r, inputs):
    return {"items": [{"title": "多图对比", "interpretation": interp(r[7]), "tool": "compare_charts", "input": inputs[7]},
                      {"title": "可解释报警", "interpretation": interp(r[8]), "tool": "explain_alarm", "input": inputs[8]}]}


PLAN = [
    ("load_tool_group", lambda r: {"groups": ["data", "causal", "nn", "sim", "explain", "export"]}),
    ("causal_templates", lambda r: {}),
    ("causal_simulate", _a_sim_eval),          # 用因果模板造评价用的数据（带故障）
    ("causal_simulate", _a_sim_ref),           # 同一模型、不同种子、无故障：样本外参考数据
    ("data_health_check", lambda r: {"dataset": ds_id(r[2]), "columns": VARS, "label_col": "fault"}),
    ("nn_templates", lambda r: {"p": 4}),      # 选方法：看网络模板和内置图
    ("list_chart_methods", lambda r: {"family": "multivariate"}),
    ("compare_charts", _a_compare),            # 统一校准（样本外参考数据、块长、慢漂移补偿、边际排序）并比较
    ("explain_alarm", _a_alarm),
    ("report_draft", None),                    # 参数要用前两步的结果和当时的参数，见 FlowModel
]


class FlowModel:
    """按 PLAN 一步一个功能地往下走；不让调用功能的那一轮（到上限）回一段进度说明。"""

    def __init__(self):
        self.bodies = []
        self.inputs = {}

    def __call__(self, url, headers, body, timeout):
        body = json.loads(json.dumps(body))
        self.bodies.append(body)
        r = tool_results(body)
        if body.get("tool_choice") == {"type": "none"}:
            return anth_text(f"（模拟模型）已完成 {len(r)} 步，还剩 {len(PLAN) - len(r)} 步没做。")
        k = len(r)
        if k >= len(PLAN):
            return anth_text("（模拟模型）流程做完了：报告草稿见最后一步。")
        name, fn = PLAN[k]
        args = _a_report(r, self.inputs) if name == "report_draft" else fn(r)
        self.inputs[k] = args
        return anth_tools([(name, args)], f"t{k}")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        A.CONV.reset()
        STORE.clear()
        self.orig = A._transport
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})

    def tearDown(self):
        A._transport = self.orig
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()
        A.CONV.reset()
        STORE.clear()


class FullFlowTests(Base):
    def check_chain(self, steps, inputs):
        """后一步用的是前一步的结果：数据集 id、参考数据 id、规则解读都从前面的结果里来。"""
        by = {i: s for i, s in enumerate(steps)}
        d_eval = ds_id(by[2]["result"])
        d_ref = ds_id(by[3]["result"])
        self.assertTrue(d_eval and d_ref and d_eval != d_ref, (d_eval, d_ref))
        self.assertEqual(json.loads(by[2]["result"])["dataset"]["name"], "AI-链式-评价")
        self.assertEqual(by[4]["input"]["dataset"], d_eval)
        cmp_in = by[7]["input"]
        self.assertEqual(cmp_in["dataset"], d_eval)
        self.assertEqual(cmp_in["reference"]["datasets"], [d_ref])
        self.assertEqual(by[8]["input"]["dataset"], d_eval)
        cmp_out = json.loads(by[7]["result"])
        # 比较功能真的按开放给 AI 的设置算了：样本外参考数据校准、块长 5、慢漂移补偿、根因列
        self.assertEqual(cmp_out["calibration"], "reference")
        self.assertEqual(cmp_out["block"], 5.0)
        self.assertEqual(cmp_out["drift"], {"columns": ["x1"], "time_constant": 200.0, "guard": 30, "clip": 3.0})
        self.assertEqual(cmp_out["cause_column"], "root_cause")
        self.assertEqual(cmp_out["reference"]["standardize"], "own")
        names = [x["name"].lower() for x in cmp_out["results"]]
        self.assertEqual(len(names), 2)
        self.assertIn("hotelling", names[0])
        self.assertIn("mewma", names[1])
        for x in cmp_out["results"]:     # 两张图都校准了、都有检出结果
            self.assertIn("h", x)
        head = cmp_out["interpretation"]["headline"]
        self.assertTrue(head)
        rep_in = by[9]["input"]["items"]
        self.assertEqual(rep_in[0]["interpretation"]["headline"], head)
        rep = json.loads(by[9]["result"])
        self.assertIn(head.rstrip("。"), rep["text"])            # 草稿“结果”一节写进了比较的结论
        self.assertIn("AI-链式-评价", rep["text"])                 # “方法”一句按当时的参数写（数据集名）
        al_head = json.loads(by[8]["result"])["interpretation"]["headline"]
        self.assertIn(al_head.rstrip("。")[:20], rep["text"])

    def test_one_sentence_to_report_within_new_limits(self):
        fake = FlowModel()
        A._transport = fake
        r = A.chat({"message": "用因果链模板造一份带故障的数据，体检后选几张多元图，用无故障数据统一校准到 ARL₀=200 比较，"
                               "解释第一次报警，最后写报告草稿"})
        steps = r["steps"]
        self.assertEqual([s["tool"] for s in steps], [p[0] for p in PLAN])
        for s in steps:
            self.assertTrue(s["ok"], (s["tool"], s["result"][:300]))
            self.assertNotIn("error", json.loads(s["result"]) if s["result"].startswith("{") and s["result"].endswith("}") else {})
        self.check_chain(steps, fake.inputs)
        self.assertEqual(len(fake.bodies), len(PLAN) + 1)          # 每步一次请求 + 最后作答
        self.assertLessEqual(len(fake.bodies), A.MAX_ROUNDS)
        self.assertLessEqual(len(steps), A.MAX_TOOL_CALLS)
        self.assertIsNone(r["limit"])
        self.assertIn("流程做完了", r["reply"])
        self.assertNotIn("继续", r["reply"])
        self.assertIsNone(A.CONV.carry)
        # 两份新数据集真的生成了
        self.assertEqual(sorted(d["name"] for d in STORE.list()), ["AI-链式-参考（无故障）", "AI-链式-评价"])
        # 用量：11 次请求，每次 100 / 20 token
        u = r["usage"]
        self.assertEqual((u["requests"], u["input_tokens"], u["output_tokens"], u["tokens_missing"], u["tool_calls"]),
                         (11, 1100, 220, 0, 10))
        self.assertEqual((u["max_rounds"], u["max_tool_calls"]), (A.MAX_ROUNDS, A.MAX_TOOL_CALLS))
        # 用了 load_tool_group 之后，下一次请求就带上了比较和报告的功能
        names = {t["name"] for t in fake.bodies[1]["tools"]}
        self.assertTrue({"compare_charts", "explain_alarm", "report_draft", "causal_simulate"} <= names)

    def test_old_limits_stop_midway_and_continue_finishes(self):
        fake = FlowModel()
        A._transport = fake
        with mock.patch.object(A, "MAX_ROUNDS", 8), mock.patch.object(A, "MAX_TOOL_CALLS", 16):
            r = A.chat({"message": "从造数据一直做到报告草稿"})
        # 旧上限（8 次请求）走不完：7 次请求调了 7 个功能，第 8 次不让调用，比较、解释、报告都没做
        self.assertEqual(len(fake.bodies), 8)
        self.assertEqual(fake.bodies[-1]["tool_choice"], {"type": "none"})
        # 到上限的说明追加在最后一条用户消息里（Claude：不改系统提示，见 test_thinking_binding）
        self.assertIn("控制台说明", json.dumps(fake.bodies[-1]["messages"][-1]["content"], ensure_ascii=False))
        self.assertEqual([s["tool"] for s in r["steps"]], [p[0] for p in PLAN[:7]])
        lim = r["limit"]
        self.assertEqual((lim["reason"], lim["last_step"], lim["done"], lim["max_rounds"]), ("rounds", 7, 7, 8))
        self.assertIn("请求模型 8 次", r["reply"])
        self.assertIn("第 7 步「查看控制图库」", r["reply"])
        self.assertIn("发“继续”", r["reply"])
        self.assertIsNotNone(A.CONV.carry)
        # 新上限下发“继续”：接着做剩下的 3 步，模型收到了上一问停在哪里的说明
        n0 = len(fake.bodies)
        r2 = A.chat({"message": "继续"})
        first = fake.bodies[n0]["messages"]
        last_user = [m for m in first if m["role"] == "user" and isinstance(m["content"], str)][-1]["content"]
        self.assertTrue(last_user.startswith("继续"))
        self.assertIn("上一问", last_user)
        self.assertIn("7. 查看控制图库", last_user)
        self.assertEqual([s["tool"] for s in r2["steps"]], ["compare_charts", "explain_alarm", "report_draft"])
        self.assertTrue(all(s["ok"] for s in r2["steps"]))
        self.assertIsNone(r2["limit"])
        self.assertIsNone(A.CONV.carry)
        self.check_chain(r["steps"] + r2["steps"], fake.inputs)
        self.assertEqual(r2["usage"]["requests"], 4)


class LoopGuardTests(Base):
    def test_endless_identical_call_is_stopped(self):
        bodies = []

        def model(url, headers, body, timeout):
            bodies.append(json.loads(json.dumps(body)))
            if body.get("tool_choice") == {"type": "none"}:
                return anth_text("（模拟模型）只好停下。")
            return anth_tools([("list_datasets", {})], f"t{len(bodies)}")

        A._transport = model
        r = A.chat({"message": "一直查"})
        st = r["steps"]
        ran = [s for s in st if not s.get("skipped")]
        self.assertEqual(len(ran), A.MAX_SAME_CALL)                 # 完全相同的调用只真的执行 2 次
        self.assertTrue(all(s["ok"] for s in ran))
        skipped = [s for s in st if s.get("skipped")]
        self.assertEqual(len(skipped), A.MAX_FAIL_STREAK)          # 之后 5 次没执行，连续 5 次就停下
        self.assertIn("已经执行过 2 次", skipped[0]["result"])
        self.assertEqual(len(bodies), A.MAX_SAME_CALL + A.MAX_FAIL_STREAK + 1)
        self.assertLess(len(bodies), A.MAX_ROUNDS)
        self.assertEqual(bodies[-1]["tool_choice"], {"type": "none"})
        self.assertEqual(r["limit"]["reason"], "loop")
        self.assertIn("为免空转已停下", r["reply"])
        self.assertIn("第 2 步「列出数据集」", r["reply"])

    def test_same_failing_call_is_stopped(self):
        bodies = []

        def model(url, headers, body, timeout):
            bodies.append(1)
            if body.get("tool_choice") == {"type": "none"}:
                return anth_text("停")
            return anth_tools([("normality_test", {"dataset": "nope", "column": "x"})], f"t{len(bodies)}")

        A._transport = model
        r = A.chat({"message": "检验"})
        self.assertEqual(r["limit"]["reason"], "loop")
        self.assertEqual(len([s for s in r["steps"] if not s.get("skipped")]), 2)
        self.assertEqual(len(r["steps"]), A.MAX_FAIL_STREAK)
        self.assertEqual(len(bodies), A.MAX_FAIL_STREAK + 1)
        self.assertIn("还没有一步算成功", r["reply"])

    def test_endless_different_calls_stop_at_round_limit(self):
        bodies = []

        def model(url, headers, body, timeout):
            bodies.append(json.loads(json.dumps(body)))
            if body.get("tool_choice") == {"type": "none"}:
                return anth_text("到上限了")
            return anth_tools([("help_search", {"query": f"第{len(bodies)}问"})], f"t{len(bodies)}")

        A._transport = model
        r = A.chat({"message": "一直查手册"})
        self.assertEqual(len(bodies), A.MAX_ROUNDS)
        self.assertEqual(len(r["steps"]), A.MAX_ROUNDS - 1)
        self.assertEqual(r["limit"]["reason"], "rounds")
        self.assertEqual(r["usage"]["requests"], A.MAX_ROUNDS)

    def test_parallel_calls_stop_at_call_limit(self):
        bodies = []

        def model(url, headers, body, timeout):
            bodies.append(1)
            if body.get("tool_choice") == {"type": "none"}:
                return anth_text("到上限了")
            return anth_tools([("help_search", {"query": f"{len(bodies)}-{j}"}) for j in range(6)], f"t{len(bodies)}")

        A._transport = model
        r = A.chat({"message": "并行查"})
        ran = [s for s in r["steps"] if not s.get("skipped")]
        self.assertEqual(len(ran), A.MAX_TOOL_CALLS)               # 40 次之后的调用不执行
        self.assertTrue(all(s["ok"] for s in ran))
        self.assertEqual(r["limit"]["reason"], "calls")
        self.assertEqual(len(bodies), -(-A.MAX_TOOL_CALLS // 6) + 1)
        self.assertIn(f"调用控制台功能 {A.MAX_TOOL_CALLS} 次", r["reply"])

    def test_stop_keeps_finished_steps_and_reports_usage(self):
        from spc_lab.engine import jobctl
        bodies = []

        def model(url, headers, body, timeout):
            bodies.append(1)
            if len(bodies) == 3:
                A.stop()                     # 用户在第 3 次请求等回答时点了“停止”
            return anth_tools([("help_search", {"query": f"q{len(bodies)}"})], f"t{len(bodies)}")

        A._transport = model
        r = A.chat({"message": "查"})
        self.assertTrue(r["stopped"])
        self.assertEqual(len(r["steps"]), 2)
        self.assertEqual(r["usage"]["requests"], 3)
        self.assertEqual(A.CONV.messages, [])                       # 这一问撤回
        self.assertIsNone(A.CONV.job)
        self.assertTrue(isinstance(jobctl.Token(), jobctl.Token))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class CompareOptionsForAITests(unittest.TestCase):
    def setUp(self):
        STORE.clear()

    def tearDown(self):
        STORE.clear()

    def props(self):
        spec = next(t for t in A.TOOLS if t[0] == "compare_charts")
        return spec[2]["properties"]

    def test_schema_documents_units_and_meaning(self):
        p = self.props()
        self.assertIn("行", p["block"]["description"])
        self.assertIn("1（默认）= 逐行独立抽", p["block"]["description"])
        for m in ("conditional", "marginal", "network"):
            self.assertIn(m, p["loc_method"]["description"])
        self.assertIn("条件排序", p["loc_method"]["description"])
        self.assertIn("边际排序", p["loc_method"]["description"])
        d = p["drift"]["properties"]
        self.assertEqual(set(d), {"columns", "time_constant", "guard", "clip"})
        self.assertIn("采样点", d["time_constant"]["description"])
        self.assertIn("默认 300", d["time_constant"]["description"])
        self.assertIn("采样点", d["guard"]["description"])
        self.assertIn("默认 60", d["guard"]["description"])
        self.assertIn("第一阶段标准差的倍数", d["clip"]["description"])
        self.assertIn("默认 3", d["clip"]["description"])
        ref = p["reference"]["properties"]
        self.assertEqual(set(ref), {"datasets", "rows", "rows_by", "standardize", "normal_only", "others"})
        self.assertEqual(ref["standardize"]["enum"], ["own", "current"])
        self.assertIn("reference", p["calibration"]["enum"])
        # 默认值和后端一致（compare.py 的 _drift_option）
        self.assertEqual(compare._drift_option({"drift": {"columns": ["a"]}}, ["a"]),
                         {"columns": ["a"], "time_constant": 300.0, "guard": 60, "clip": 3.0})

    def test_ai_tool_goes_through_the_web_endpoint_function(self):
        from spc_lab.studio import server
        self.assertIs(server.ROUTES["/api/compare"], compare.compare_api)   # 网页的接口就是这个函数
        rng = np.random.default_rng(5)
        n = 300
        x = rng.standard_normal((n, 2))
        lab = [0] * n
        for i in range(200, 240):
            lab[i] = 1
            x[i] += 3
        from collections import OrderedDict
        d = STORE.add("cmp-ai", OrderedDict([("a", x[:, 0].copy()), ("b", x[:, 1].copy()),
                                              ("fault", np.array(lab, dtype=float))]), "imported", {})
        req = {"mode": "labeled", "dataset": d.id, "columns": ["a", "b"], "label": "fault", "phase1": 150,
               "charts": [{"type": "library", "method": "hotelling_t2"}], "target_arl0": 100, "n_cal": 300,
               "calibration": "empirical", "block": 4, "loc_method": "marginal",
               "drift": {"columns": ["a"], "time_constant": 50, "guard": 10, "clip": 2}}
        seen = []
        real = compare.compare_api

        def spy(r):
            seen.append(dict(r))
            return real(r)

        with mock.patch.object(compare, "compare_api", spy):
            ok, out = A.run_tool("compare_charts", req)
        self.assertTrue(ok, out[:300])
        self.assertEqual(len(seen), 1)
        self.assertEqual({k: seen[0][k] for k in ("block", "loc_method", "drift")},
                         {k: req[k] for k in ("block", "loc_method", "drift")})
        res = json.loads(out)
        self.assertEqual(res["block"], 4.0)
        self.assertEqual(res["drift"]["time_constant"], 50.0)
        # 参数检查和网页同一套：错误的设置给出与网页相同的中文提示
        for bad, field in (({"block": 0}, "块长"), ({"drift": {"columns": ["zzz"]}}, "慢漂移补偿"),
                           ({"drift": {"columns": ["a"], "guard": -1}}, "保护期"),
                           ({"loc_method": "best"}, "定位方法"),
                           ({"calibration": "reference"}, "参考数据")):
            r2 = dict(req, **bad)
            try:
                compare.compare_api(dict(r2))
                web = None
            except InputError as e:
                web = str(e)
            ok, out = A.run_tool("compare_charts", r2)
            self.assertFalse(ok, bad)
            self.assertIsNotNone(web, bad)
            self.assertEqual(json.loads(out)["error"], web, bad)
            if field:
                self.assertIn(field, web)


if __name__ == "__main__":
    unittest.main()
