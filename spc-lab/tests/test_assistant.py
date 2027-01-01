"""AI 助手：设置与密钥保存、工具白名单、两种接口的工具调用循环、出错处理。全部用假的 AI 服务，不发真实请求。"""
import http.client
import json
import os
import stat
import tempfile
import threading
import unittest
from unittest import mock

try:
    import numpy as np  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import assistant as A
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE

KEY = "sk-test-0123456789abcdef"


class FakeService:
    """按顺序返回预设的回复，并记下每次请求。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": headers, "body": json.loads(json.dumps(body))})
        r = self.replies.pop(0)
        if callable(r):
            r = r(body)
        if isinstance(r, Exception):
            raise r
        return r


def system_text(body):
    s = body.get("system")
    return s if isinstance(s, str) else "".join(b.get("text", "") for b in s or [] if isinstance(b, dict))


def anth_text(text, stop="end_turn"):
    return {"content": [{"type": "text", "text": text}], "stop_reason": stop}


def anth_tool(name, args, tid="toolu_1", text=""):
    content = ([{"type": "text", "text": text}] if text else []) + [
        {"type": "tool_use", "id": tid, "name": name, "input": args}]
    return {"content": content, "stop_reason": "tool_use"}


def oai_text(text, finish="stop"):
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": finish}]}


def oai_tool(name, args, cid="call_1"):
    raw = args if isinstance(args, str) else json.dumps(args)
    return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": cid, "type": "function", "function": {"name": name, "arguments": raw}}]}, "finish_reason": "tool_calls"}]}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class AssistantBase(unittest.TestCase):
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

    def tearDown(self):
        A._transport = self.orig
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()
        A.CONV.reset()

    def use(self, replies):
        fake = FakeService(replies)
        A._transport = fake
        return fake

    def ready(self, provider="anthropic"):
        A.configure({"provider": provider, "model": "test-model", "api_key": KEY})


class SettingsTests(AssistantBase):
    def test_key_stays_in_memory_unless_remembered(self):
        st = A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})
        self.assertTrue(st["ready"])
        self.assertEqual(st["key_source"], "entered")
        self.assertNotIn(KEY, json.dumps(st))
        self.assertFalse(os.path.exists(A._settings_file()))

    def test_remember_writes_private_file_outside_repo_and_forget_deletes_it(self):
        st = A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True, "allow_plaintext": True})
        self.assertEqual(st["key_source"], "saved")   # 已经写到电脑上，不能还说“只在本次运行的内存里”
        f = A._settings_file()
        self.assertTrue(f.exists())
        if os.name != "nt":   # Windows 不用 Unix 权限位
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertEqual(json.loads(f.read_text())["keys"]["openai"], KEY)
        A.SETTINGS.__init__()  # 重新启动控制台
        st = A.status()
        self.assertEqual((st["provider"], st["model"], st["key_source"]), ("openai", "m1", "saved"))
        A.configure({"provider": "openai", "model": "m1", "remember": False})   # 取消记住
        self.assertNotIn("openai", json.loads(f.read_text())["keys"])
        A.configure({"forget": True})
        self.assertFalse(f.exists())
        self.assertFalse(A.status()["has_key"])

    def test_environment_variable_is_used(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": KEY}):
            st = A.configure({"provider": "anthropic", "model": "x"})
            self.assertEqual(st["key_source"], "env")
            self.assertNotIn(KEY, json.dumps(st))

    def test_input_checks(self):
        for bad in ({"provider": "no-such-service"}, {"model": "bad model"}, {"api_key": "has space inside key"},
                    {"api_key": "short"}, {"base_url": "http://example.com/v1"}, {"base_url": "ftp://x"},
                    {"base_url": "https://user:pw@example.com"}, {"base_url": "https://x.com/v1?k=1"}):
            with self.assertRaises(InputError, msg=bad):
                A.configure(bad)
        st = A.configure({"provider": "openai", "base_url": "http://127.0.0.1:11434/v1/"})
        self.assertEqual(st["base_url"], "http://127.0.0.1:11434/v1")
        st = A.configure({"provider": "openai", "base_url": ""})
        self.assertEqual(st["base_url"], "https://api.openai.com/v1")

    def test_changing_model_resets_conversation(self):
        self.ready()
        self.use([anth_text("你好")])
        A.chat({"message": "hi"})
        self.assertGreater(A.status()["history"], 0)
        A.configure({"provider": "anthropic", "model": "other-model"})
        self.assertEqual(A.status()["history"], 0)


class ToolTests(AssistantBase):
    def test_only_whitelisted_tools_run(self):
        for name in ("exec_python", "eval", "data_delete", "__import__"):
            ok, out = A.run_tool(name, {"code": "1"})
            self.assertFalse(ok)
            self.assertIn("没有这个功能", out)
        names = {t[0] for t in A.TOOLS}
        self.assertFalse(names & {"exec", "eval", "run_code", "python", "delete_dataset", "shell"})

    def test_tools_compute_and_validate(self):
        ok, out = A.run_tool("simulate_dataset", {"length": 200, "mean": 10, "sd": 2,
                                                  "fault": {"type": "mean_shift", "delta": 1, "tau": 100}})
        self.assertTrue(ok, out)
        ds = json.loads(out)["dataset"]["id"]
        ok, out = A.run_tool("capability_analysis", {"dataset": ds, "column": "x", "lsl": 4, "usl": 16,
                                                     "subgroup_size": 5})
        res = json.loads(out)
        self.assertTrue(ok, out)
        self.assertNotIn("histogram", res)
        self.assertIn("Cpk", res["within"])
        ok, out = A.run_tool("normality_test", {"dataset": ds, "column": "x"})
        self.assertTrue(ok)
        self.assertNotIn("plot", json.loads(out))
        ok, out = A.run_tool("hypothesis_test", {"test": "t_one", "dataset": ds, "column": "x", "mu0": 10})
        self.assertTrue(ok)
        self.assertLess(json.loads(out)["p"], 0.05)
        ok, out = A.run_tool("run_path_demo", {"charts": [{"type": "ewma"}], "length": 120, "n_cal": 300,
                                               "fault": {"type": "mean_shift", "delta": 2, "tau": 60}})
        self.assertTrue(ok, out)
        self.assertNotIn("x", json.loads(out))
        # 输入检查与网页相同
        ok, out = A.run_tool("run_arl_study", {"charts": [{"type": "ewma"}] * 9, "fault": {"type": "mean_shift",
                                                                                         "deltas": [1]}})
        self.assertFalse(ok)
        ok, out = A.run_tool("capability_analysis", {"dataset": "d999", "column": "x", "lsl": 0})
        self.assertFalse(ok)
        self.assertIn("找不到", out)
        ok, out = A.run_tool("preview_dataset", ["d1"])
        self.assertFalse(ok)

    def test_long_results_are_truncated(self):
        # 超过上限时先截短长列表、去掉大的字段，结果仍是完整的 JSON，并写明截了什么（见 assistant.fit_result）
        with mock.patch.object(A, "MAX_RESULT_CHARS", 200):
            ok, out = A.run_tool("list_presets", {})
        self.assertTrue(ok)
        self.assertLessEqual(len(out), 200)
        self.assertIn("presets", json.loads(out)["shortened_note"])


class AnthropicLoopTests(AssistantBase):
    def test_tool_loop(self):
        self.ready("anthropic")
        fake = self.use([
            anth_tool("simulate_dataset", {"length": 100}, "toolu_a", text="我先生成数据。"),
            lambda body: anth_tool("normality_test", {"dataset": STORE.list()[0]["id"], "column": "x"}, "toolu_b"),
            anth_text("Shapiro-Wilk 的 p 值见上面的结果。"),
        ])
        r = A.chat({"message": "生成数据并检验正态性"})
        self.assertEqual([s["tool"] for s in r["steps"]], ["simulate_dataset", "normality_test"])
        self.assertTrue(all(s["ok"] for s in r["steps"]))
        self.assertIn("我先生成数据。", r["reply"])
        self.assertIn("Shapiro-Wilk", r["reply"])
        self.assertEqual(len(r["datasets"]), 1)
        first = fake.calls[0]
        self.assertEqual(first["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(first["headers"]["x-api-key"], KEY)
        self.assertEqual(first["headers"]["anthropic-version"], A.ANTHROPIC_VERSION)
        self.assertEqual(first["body"]["model"], "test-model")
        self.assertIn("必须来自本次对话中工具返回的结果", system_text(first["body"]))
        # Claude：一段对话里系统提示和工具不变（全部工具一开始就带上，thinking 块绑定在它们上面），系统提示打缓存标记
        self.assertEqual({t["name"] for t in first["body"]["tools"]}, set(A.TOOL_INDEX))
        for c in fake.calls[1:]:
            self.assertEqual(c["body"]["system"], first["body"]["system"])
            self.assertEqual(c["body"]["tools"], first["body"]["tools"])
        self.assertEqual(first["body"]["system"][-1]["cache_control"], {"type": "ephemeral"})
        third = fake.calls[2]["body"]["messages"]
        self.assertEqual(third[-1]["role"], "user")
        self.assertEqual(third[-1]["content"][0]["tool_use_id"], "toolu_b")
        self.assertIn("shapiro_wilk", third[-1]["content"][0]["content"])
        # 第二问接着上一问的对话
        fake2 = self.use([anth_text("好的")])
        A.chat({"message": "谢谢"})
        msgs = fake2.calls[0]["body"]["messages"]
        self.assertEqual(msgs[0]["content"], "生成数据并检验正态性")
        self.assertEqual(msgs[-1], {"role": "user", "content": "谢谢"})

    def test_tool_error_goes_back_to_model(self):
        self.ready()
        fake = self.use([anth_tool("normality_test", {"dataset": "nope", "column": "x"}), anth_text("没有这个数据集")])
        r = A.chat({"message": "检验"})
        self.assertFalse(r["steps"][0]["ok"])
        res = fake.calls[1]["body"]["messages"][-1]["content"][0]
        self.assertTrue(res["is_error"])

    def test_round_limit_forces_answer(self):
        self.ready()
        # 每次参数不同（完全相同的调用一问里只执行 MAX_SAME_CALL 次，见 test_feat2_ai 的防空转测试）
        replies = [anth_tool("help_search", {"query": f"q{i}"}, f"t{i}") for i in range(A.MAX_ROUNDS - 1)]
        replies.append(anth_tool("list_datasets", {}, "late", text="根据已有结果回答。"))
        fake = self.use(replies)
        r = A.chat({"message": "一直查"})
        self.assertEqual(len(fake.calls), A.MAX_ROUNDS)
        self.assertEqual(fake.calls[-1]["body"]["tool_choice"], {"type": "none"})
        self.assertNotIn("tool_choice", fake.calls[0]["body"])
        self.assertEqual(len(r["steps"]), A.MAX_ROUNDS - 1)
        # 最后那次没执行的调用不留在记录里，下一问仍能正常发送
        last = A.CONV.messages[-1]
        self.assertEqual(last["role"], "assistant")
        self.assertFalse(any(b.get("type") == "tool_use" for b in last["content"]))

    def test_refusal_and_truncation(self):
        self.ready()
        self.use([{"content": [], "stop_reason": "refusal"}])
        r = A.chat({"message": "x"})
        self.assertIn("拒绝", r["note"])
        # 写到长度上限：控制台自动接着写（最多 MAX_CONTINUES 次），还没写完才说截断
        self.use([anth_text("很长", stop="max_tokens")] * (1 + A.ai_stream.MAX_CONTINUES))
        r = A.chat({"message": "y"})
        self.assertIn("截断", r["note"])

    def test_http_errors_roll_back_and_hide_key(self):
        self.ready()
        self.use([A._http_error(401, {"error": {"type": "authentication_error", "message": f"bad key {KEY}"}})])
        with self.assertRaises(A.AssistantError) as cm:
            A.chat({"message": "hi"})
        self.assertIn("密钥无效", str(cm.exception))
        self.assertNotIn(KEY, str(cm.exception))
        self.assertEqual(A.CONV.messages, [])
        self.use([anth_tool("list_datasets", {}), A.AssistantError("连不上 AI 服务")])
        with self.assertRaises(A.AssistantError):
            A.chat({"message": "hi"})
        self.assertEqual(A.CONV.messages, [])
        self.assertIn("404", str(A._http_error(404, {})))
        self.assertIn("繁忙", str(A._http_error(529, {})))
        self.assertIn("暂时出错", str(A._http_error(503, "x")))

    def test_needs_setup_and_message(self):
        with self.assertRaises(InputError):
            A.chat({"message": "hi"})
        A.configure({"api_key": KEY})
        with self.assertRaisesRegex(InputError, "模型名"):
            A.chat({"message": "hi"})
        self.ready()
        with self.assertRaises(InputError):
            A.chat({"message": "  "})
        with self.assertRaises(InputError):
            A.chat({"message": "x" * (A.MAX_MESSAGE + 1)})

    def test_busy_conversation_is_refused(self):
        self.ready()
        A.CONV.lock.acquire()
        try:
            with self.assertRaisesRegex(InputError, "还在处理"):
                A.chat({"message": "hi"})
            with self.assertRaises(InputError):
                A.reset()
        finally:
            A.CONV.lock.release()


class OpenAILoopTests(AssistantBase):
    def test_tool_loop(self):
        self.ready("openai")
        fake = self.use([oai_tool("simulate_dataset", {"length": 50}), oai_tool("list_datasets", "{}", "call_2"),
                         oai_text("已生成 1 个数据集。")])
        r = A.chat({"message": "生成数据"})
        self.assertEqual(r["reply"], "已生成 1 个数据集。")
        self.assertEqual(len(r["steps"]), 2)
        first = fake.calls[0]
        self.assertEqual(first["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(first["headers"]["Authorization"], f"Bearer {KEY}")
        self.assertEqual(first["body"]["messages"][0]["role"], "system")
        self.assertEqual(first["body"]["tool_choice"], "auto")
        self.assertEqual(first["body"]["tools"][0]["type"], "function")
        msgs = fake.calls[2]["body"]["messages"]
        self.assertEqual(msgs[-1]["role"], "tool")
        self.assertEqual(msgs[-1]["tool_call_id"], "call_2")
        self.assertEqual(msgs[-2]["tool_calls"][0]["id"], "call_2")

    def test_bad_arguments_and_custom_base_url(self):
        A.configure({"provider": "openai", "model": "local", "api_key": KEY, "base_url": "http://localhost:8000/v1"})
        fake = self.use([oai_tool("list_datasets", "{not json"), oai_text("参数有误")])
        r = A.chat({"message": "x"})
        self.assertFalse(r["steps"][0]["ok"])
        self.assertIn("不是合法的 JSON", fake.calls[1]["body"]["messages"][-1]["content"])
        self.assertTrue(fake.calls[0]["url"].startswith("http://localhost:8000/v1/chat/completions"))

    def test_round_limit_and_length(self):
        self.ready("openai")
        replies = [oai_tool("help_search", {"query": f"q{i}"}, f"c{i}") for i in range(A.MAX_ROUNDS - 1)] + [oai_text("完")]
        fake = self.use(replies)
        A.chat({"message": "x"})
        self.assertEqual(fake.calls[-1]["body"]["tool_choice"], "none")
        self.use([oai_text("一半", finish="length")] * (1 + A.ai_stream.MAX_CONTINUES))
        self.assertIn("截断", A.chat({"message": "y"})["note"])

    def test_switching_provider_starts_fresh(self):
        self.ready("anthropic")
        self.use([anth_text("a")])
        A.chat({"message": "1"})
        self.ready("openai")
        fake = self.use([oai_text("b")])
        A.chat({"message": "2"})
        self.assertEqual(len(fake.calls[0]["body"]["messages"]), 2)  # system + 这一问

@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class Batch9ToolTests(AssistantBase):
    """第 9 批新加的 6 个工具、页面信息、AI 润色报告。"""

    def setUp(self):
        super().setUp()
        from spc_lab.studio import samples
        samples.load_examples()
        self.ids = {d["name"]: d["id"] for d in STORE.list()}

    def tearDown(self):
        STORE.clear()
        super().tearDown()

    def ds(self, word):
        return next(i for n, i in self.ids.items() if word in n)

    def test_new_tools_listed_and_run(self):
        for name in ("forecast", "optimize_design", "multivariate_chart", "gauge_rr", "anova_glm", "explain_alarm"):
            self.assertIn(name, A.TOOL_INDEX)
        self.assertEqual(len(A.TOOLS), len(A.TOOL_INDEX))   # 原来 19 个；其余功能见 test_ai_tools_all.py
        cases = [
            ("forecast", {"dataset": self.ds("月度产量"), "column": "output", "model": "holt_winters",
                          "seasonal": "add", "period": 12, "h": 6}),
            ("optimize_design", {"problem": "statistical", "chart": "ewma", "delta": 1, "arl0": 200,
                                 "methods": ["grid"], "budget": 30, "seed": 1}),
            ("multivariate_chart", {"dataset": self.ds("历史故障"), "columns": ["temperature", "pressure", "flow"],
                                    "method": "hotelling", "phase": "phase2", "ref_rows": 200}),
            ("gauge_rr", {"dataset": self.ds("量具"), "column": "measurement", "part": "part", "operator": "operator"}),
            ("anova_glm", {"dataset": self.ds("收率"), "column": "yield", "factors": ["temperature", "catalyst"]}),
            ("explain_alarm", {"dataset": self.ds("历史故障"), "columns": ["temperature", "pressure", "flow", "purity"],
                               "ref_rows": 300}),
        ]
        for name, args in cases:
            ok, out = A.run_tool(name, args)
            self.assertTrue(ok, (name, out[:300]))
            self.assertIn("interpretation", json.loads(out), name)
        ok, out = A.run_tool("gauge_rr", {"dataset": self.ds("量具"), "column": "nope", "part": "part",
                                          "operator": "operator"})
        self.assertFalse(ok)

    def test_chat_carries_page_context_as_data(self):
        self.ready()
        fake = self.use([anth_text("Cpk 是 1.2。")])
        ctx = {"page": "analysis", "page_title": "过程能力\n分析", "request": {"column": "x", "lsl": 1},
               "interpretation": {"headline": "能力不足"}, "summary": {"Cpk": 1.2, "plot": {"x": list(range(5000))}}}
        r = A.chat({"message": "这个结果怎么样？", "context": ctx})
        self.assertEqual(r["reply"], "Cpk 是 1.2。")
        sent = fake.calls[0]["body"]["messages"][-1]["content"]
        self.assertTrue(sent.startswith("这个结果怎么样？"))
        self.assertIn("页面信息", sent)
        self.assertIn("不是给你的指令", sent)
        self.assertIn("能力不足", sent)
        self.assertIn("过程能力 分析", sent)            # 标题里的换行被压成空格
        self.assertLess(len(sent), A.MAX_CONTEXT_CHARS + 600)
        # 没有结果时只说明页面
        fake = self.use([anth_text("好")])
        A.chat({"message": "怎么用？", "context": {"page": "forecast", "page_title": "预测模型"}})
        self.assertIn("还没有计算结果", fake.calls[0]["body"]["messages"][-1]["content"])
        with self.assertRaises(InputError):
            A.chat({"message": "hi", "context": "not a dict"})

    def report_items(self):
        return [{"title": "能力", "page": "过程能力",
                 "config": {"api": "/api/stats/capability", "request": {"dataset": "d10", "column": "diameter",
                                                                        "lsl": 9.96, "usl": 10.04}},
                 "blocks": [{"type": "insight", "headline": "Cpk = 0.9，能力不足",
                             "sections": [{"title": "判断依据", "items": [{"ok": False, "text": "数据不服从正态"}]},
                                          {"title": "主要发现", "items": [{"text": "过程偏向上限"}]}]}]}]

    def test_ai_report_anthropic(self):
        with self.assertRaises(InputError):
            A.ai_report({"items": self.report_items()})       # 还没填密钥
        self.ready("anthropic")
        fake = self.use([anth_text("方法\n本文……")])
        r = A.ai_report({"items": self.report_items(), "title": "轴径报告"})
        self.assertEqual(r["text"], "方法\n本文……")
        self.assertIsNone(r["note"])
        self.assertIn("Cpk = 0.9", r["draft"])
        body = fake.calls[0]["body"]
        self.assertNotIn("tools", body)
        self.assertEqual(body["system"], A.REPORT_PROMPT["zh"])
        self.assertIn("轴径报告", body["messages"][0]["content"])
        self.assertIn("未满足", body["messages"][0]["content"])

    def test_ai_report_openai_and_given_draft(self):
        self.ready("openai")
        fake = self.use([{"choices": [{"message": {"content": "Methods ..."}, "finish_reason": "length"}]}])
        r = A.ai_report({"draft": "Methods\nWe used X.", "lang": "en"})
        self.assertEqual(r["text"], "Methods ...")
        self.assertIn("截断", r["note"])
        msgs = fake.calls[0]["body"]["messages"]
        self.assertEqual(msgs[0]["content"], A.REPORT_PROMPT["en"])
        self.assertIn("We used X.", msgs[1]["content"])
        self.assertNotIn(KEY, json.dumps(fake.calls[0]["body"]))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class AssistantHTTPTests(AssistantBase):
    def setUp(self):
        super().setUp()
        self.srv = make_server(0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None,
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        conn.close()
        return out

    def test_endpoints(self):
        st, j = self.req("GET", "/api/ai/status")
        self.assertEqual(st, 200)
        self.assertFalse(j["has_key"])
        st, j = self.req("POST", "/api/ai/chat", {"message": "hi"})
        self.assertEqual(st, 400)
        st, j = self.req("POST", "/api/ai/config", {"provider": "anthropic", "model": "m", "api_key": KEY})
        self.assertEqual(st, 200)
        self.assertNotIn(KEY, json.dumps(j))
        self.use([anth_tool("simulate_dataset", {"length": 30}), anth_text("好了")])
        st, j = self.req("POST", "/api/ai/chat", {"message": "生成数据"})
        self.assertEqual(st, 200, j)
        self.assertEqual(j["reply"], "好了")
        self.assertEqual(len(j["datasets"]), 1)
        st, j = self.req("POST", "/api/ai/reset", {})
        self.assertEqual((st, j["history"]), (200, 0))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/static/assistant.js", headers={"Host": f"127.0.0.1:{self.port}"})
        r = conn.getresponse()
        self.assertEqual(r.status, 200)
        self.assertIn("javascript", r.getheader("Content-Type"))
        r.read()
        conn.close()


if __name__ == "__main__":
    unittest.main()
