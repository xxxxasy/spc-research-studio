"""新的 Claude 模型会核对 thinking 块：产生它时的 system、tools 和前面的消息，之后每次请求都必须原样不变，
只能在末尾追加；变了就返回 400（Invalid `signature` in `thinking` block…）。用户 12-30 在首页问
“这个控制台能帮我做哪些研究？”连续两次碰到这个错误。

这里用会执行这项核对的模拟服务（claude_binding_fake.py）跑一遍各种对话场景：首页的问题、中途加载工具组、
连续多问、换页面再问、到上限后“继续”、停止后再问、重开控制台接回对话、旧版本存下的对话、Bedrock。
"""
import copy
import json
import os
import tempfile
import unittest
from unittest import mock

try:
    import numpy as np  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

from claude_binding_fake import FakeClaude, FakeHTTPError, check_bindings

if HAVE_NUMPY:
    from spc_lab.studio import ai_history, assistant as A
    from spc_lab.studio.store import STORE

KEY = "sk-ant-test-0123456789abcdef"


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class Base(unittest.TestCase):
    provider = "anthropic"
    model = "claude-opus-5-6"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != "AWS_BEARER_TOKEN_BEDROCK"}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        A.CONV.reset()
        A.CONV.history_loaded = False
        STORE.clear()
        self.orig = A._transport
        self.fake = FakeClaude()

        def transport(url, headers, body, timeout):
            try:
                return self.fake.converse(body) if "/converse" in url else self.fake.call(body)
            except FakeHTTPError as e:
                raise A._http_error(e.code, e.body) from None
        A._transport = transport
        A.configure({"provider": self.provider, "model": self.model, "api_key": KEY})

    def tearDown(self):
        A._transport = self.orig
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()
        A.CONV.reset()

    def ask(self, msg, page="home", **kw):
        return A.chat({"message": msg, "context": {"page": page, "page_title": page}, **kw})

    def assert_no_binding_errors(self):
        self.assertEqual(self.fake.errors, [], f"模拟服务拒绝了请求：{self.fake.errors[:1]}")

    def assert_frozen(self):
        """同一段对话里，每次请求的 system 和工具集合都相同（只往 messages 末尾追加）。"""
        reqs = self.fake.requests
        sys0 = json.dumps(reqs[0].get("system"), ensure_ascii=False, sort_keys=True)
        tools = lambda r: sorted(json.dumps(t, ensure_ascii=False, sort_keys=True) for t in
                                 ((r.get("toolConfig") or {}).get("tools") if self.provider == "bedrock" else r.get("tools")) or [])
        strip = lambda s: s.replace('"cache_control": {"type": "ephemeral"}, ', "").replace(', "cache_control": {"type": "ephemeral"}', "")
        for r in reqs[1:]:
            self.assertEqual(strip(json.dumps(r.get("system"), ensure_ascii=False, sort_keys=True)), strip(sys0))
            self.assertEqual(tools(r), tools(reqs[0]))


class HomeQuestions(Base):
    def test_home_question_with_tool_group_load(self):
        r = self.ask("这个控制台能帮我做哪些研究？")
        self.assert_no_binding_errors()
        self.assertEqual([s["tool"] for s in r["steps"]], ["load_tool_group", "list_custom_methods"])
        self.assertGreaterEqual(len(self.fake.requests), 3)
        self.assert_frozen()

    def test_both_suggested_questions_and_more_in_one_conversation(self):
        self.ask("这个控制台能帮我做哪些研究？")
        self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.ask('看看有哪些数据 [[script: [[{"name": "list_datasets", "args": {}}], [{"name": "list_presets", "args": {}}]]]]')
        self.ask("[[say: 好的]]")
        self.assert_no_binding_errors()
        self.assert_frozen()
        # 后面的请求带着前面每一轮的 thinking 块（原样传回，不删）
        last = self.fake.requests[-1]["messages"]
        n_think = sum(1 for m in last if m["role"] == "assistant" and isinstance(m["content"], list)
                      and any(isinstance(b, dict) and (b.get("type") == "thinking" or "reasoningContent" in b) for b in m["content"]))
        self.assertGreaterEqual(n_think, 6)

    def test_change_page_then_ask(self):
        self.ask("这个控制台能帮我做哪些研究？", page="home")
        self.ask('画个图 [[script: [[{"name": "list_datasets", "args": {}}]]]]', page="cc")
        self.ask('再看看 [[script: [[{"name": "list_custom_methods", "args": {}}]]]]', page="sim")
        self.assert_no_binding_errors()
        self.assert_frozen()

    def test_drive_flag_question(self):
        """网页发来的问题（drive=True）：页面工具在页面上执行，系统提示里有页面参数清单。"""
        self.ask("这个控制台能帮我做哪些研究？", drive=True)
        self.ask('[[script: [[{"name": "list_datasets", "args": {}}]]]] 再看看数据', page="cc", drive=True)
        self.assert_no_binding_errors()
        self.assert_frozen()


class LimitsStopsAndHistory(Base):
    def test_limit_then_continue(self):
        script = [[{"name": "help_search", "args": {"query": f"q{i}"}}] for i in range(8)]   # 上限改成 4 次请求时够用
        with mock.patch.object(A, "MAX_ROUNDS", 4):
            r = self.ask("一直查 [[script: " + json.dumps(script) + "]]")
            self.assertIsNotNone(r["limit"])
            r2 = self.ask("继续 [[script: " + json.dumps(script[:1]) + "]]")
        self.assert_no_binding_errors()
        self.assert_frozen()
        # 到上限时的说明追加在最后一条用户消息里，不改系统提示
        has_note = lambda q: any(isinstance(b, dict) and "上限" in str(b.get("text", ""))
                                 for b in q["messages"][-1]["content"] if isinstance(q["messages"][-1]["content"], list))
        final_req = next(q for q in self.fake.requests if has_note(q))
        if self.provider == "anthropic":
            self.assertEqual((final_req.get("tool_choice") or {}).get("type"), "none")
        self.assertNotIn("上限", json.dumps(final_req["system"], ensure_ascii=False).split("工具按组提供")[0][-200:])
        self.assertTrue(r2["reply"])

    def test_real_limits_long_task(self):
        """按真实上限跑一道要调用 90 次功能的题：请求 80 次后停下（不是 40 次），说明写明上限和“继续”。"""
        r = self.ask("一直查 [[loop: 90]]")
        self.assertEqual(len(self.fake.requests), A.MAX_ROUNDS)
        self.assertEqual(len(r["steps"]), A.MAX_ROUNDS - 1)
        self.assertEqual((r["limit"] or {}).get("reason"), "rounds")
        self.assertIn(f"请求模型 {A.MAX_ROUNDS} 次", r["limit"]["text"])
        self.assertIn("继续", r["limit"]["text"])
        self.assertEqual((A.MAX_ROUNDS, A.MAX_TOOL_CALLS), (80, 120))
        self.assert_no_binding_errors()

    def test_stop_then_ask_again(self):
        self.ask("这个控制台能帮我做哪些研究？")
        orig = A._until_done_or_stopped
        calls = {"n": 0}

        def stop_on_second(fn, token):
            calls["n"] += 1
            if calls["n"] == 2:
                token.cancel()
                raise A.jobctl.JobCancelled(A.STOPPED)
            return orig(fn, token)
        with mock.patch.object(A, "_until_done_or_stopped", stop_on_second):
            r = self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.assertTrue(r.get("stopped"))
        self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.assert_no_binding_errors()
        self.assert_frozen()

    def test_error_then_ask_again(self):
        self.ask("这个控制台能帮我做哪些研究？")
        orig = A._transport
        n = {"k": 0}

        def flaky(url, headers, body, timeout):
            n["k"] += 1
            if n["k"] == 2:
                raise A._http_error(529, {"error": {"message": "Overloaded"}})
            return orig(url, headers, body, timeout)
        A._transport = flaky
        with self.assertRaises(A.AssistantError):
            self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.assert_no_binding_errors()

    def test_restart_and_resume_saved_conversation(self):
        self.ask("这个控制台能帮我做哪些研究？")
        saved = copy.deepcopy(A.CONV.messages)
        # 重开控制台：内存里的对话没了，从本机对话记录接回来
        A.CONV.reset()
        A.CONV.messages, A.CONV.provider = [], None
        A.CONV.history_loaded = False
        self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.assert_no_binding_errors()
        sent = self.fake.requests[-1]["messages"]
        self.assertEqual(sent[:len(saved)], json.loads(json.dumps(saved)))   # 接回的记录逐条不变
        self.assert_frozen()

    def test_restart_with_key_only_in_memory_resumes_after_reentering_same_settings(self):
        """密钥只在内存里：重开后要重新填服务、模型和密钥。填的和上次一样时接着上次的对话，不当成换了服务。"""
        self.ask("这个控制台能帮我做哪些研究？")
        n = len(A.CONV.messages)
        A.SETTINGS.__init__()
        A.CONV.reset()
        A.CONV.history_loaded = False
        A.configure({"provider": self.provider, "model": self.model, "api_key": KEY})
        self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.assertGreater(len(self.fake.requests[-1]["messages"]), n)
        self.assert_no_binding_errors()
        # 换了模型：开新对话
        A.configure({"provider": self.provider, "model": self.model + "-other", "api_key": KEY})
        self.ask("[[say: 新对话]]")
        self.assertEqual(len(self.fake.requests[-1]["messages"]), 1)

    def test_conversation_saved_by_old_version_still_continues(self):
        """旧版本存下的对话：thinking 块绑定的是旧版本的系统提示和工具。接回后第一问自动去掉旧的 thinking 块重试，
        之后正常；不会一直报同一个错。"""
        self.ask("这个控制台能帮我做哪些研究？")
        d = ai_history._read()
        cur = d["current"]
        cur.pop("frozen", None)
        # 把旧记录里的 thinking 块改成绑定在别的系统提示上（模拟旧版本存下的对话）
        for m in cur["messages"]:
            if m["role"] == "assistant" and isinstance(m["content"], list):
                for b in m["content"]:
                    if isinstance(b, dict) and b.get("type") == "thinking":
                        b["signature"] = "fake-sig:old-version"
        ai_history._write(d)
        A.CONV.reset()
        A.CONV.history_loaded = False
        self.fake.errors.clear()
        r = self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.assertTrue(r["reply"])
        self.assertLessEqual(len(self.fake.errors), 1)   # 最多一次（去掉旧 thinking 块后重试成功）
        n_err = len(self.fake.errors)
        self.ask("[[say: 好]]")
        self.ask('[[script: [[{"name": "list_datasets", "args": {}}]]]] 再问一个')
        self.assertEqual(len(self.fake.errors), n_err)   # 之后不再出错


class SingleTurnParams(Base):
    def test_explain_and_report_send_no_rejected_params(self):
        A.explain({"kind": "normality", "result": {"p": 0.3, "rule_based": "看起来正态"}})
        for body in self.fake.requests:
            for k in ("temperature", "top_p", "top_k"):
                self.assertNotIn(k, body)
            self.assertNotIn("budget_tokens", json.dumps(body.get("thinking") or {}))
        self.assert_no_binding_errors()


class BedrockClaude(HomeQuestions):
    provider = "bedrock"
    model = "us.anthropic.claude-opus-5-6-v1:0"


class BedrockHistory(LimitsStopsAndHistory):
    provider = "bedrock"
    model = "us.anthropic.claude-opus-5-6-v1:0"

    def test_conversation_saved_by_old_version_still_continues(self):
        self.ask("这个控制台能帮我做哪些研究？")
        d = ai_history._read()
        cur = d["current"]
        cur.pop("frozen", None)
        for m in cur["messages"]:
            if m["role"] == "assistant" and isinstance(m["content"], list):
                for b in m["content"]:
                    if isinstance(b, dict) and "reasoningContent" in b:
                        b["reasoningContent"]["reasoningText"]["signature"] = "fake-sig:old-version"
        ai_history._write(d)
        A.CONV.reset()
        A.CONV.history_loaded = False
        self.fake.errors.clear()
        r = self.ask("研究可解释 SPC，应该从哪一页开始？")
        self.assertTrue(r["reply"])
        self.assertLessEqual(len(self.fake.errors), 1)
        n_err = len(self.fake.errors)
        self.ask("[[say: 好]]")
        self.assertEqual(len(self.fake.errors), n_err)


class FakeSelfCheck(unittest.TestCase):
    """模拟服务自己的核对：改了 system、工具或前面的消息就报错，原样追加不报错。"""

    def test_detects_edits(self):
        f = FakeClaude()
        tools = [{"name": "a", "description": "A", "input_schema": {"type": "object"}}]
        msgs = [{"role": "user", "content": "hi [[script: [[{\"name\": \"a\", \"args\": {}}]]]]"}]
        r = f.call({"model": "m", "system": "S", "tools": tools, "messages": msgs})
        msgs2 = msgs + [{"role": "assistant", "content": r["content"]},
                        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": r["content"][-1]["id"], "content": "ok"}]}]
        check_bindings("S", tools, msgs2)                                       # 原样：通过
        check_bindings("S", list(reversed(tools + [])), msgs2)                  # 工具换顺序：通过
        with self.assertRaises(FakeHTTPError):
            check_bindings("S2", tools, msgs2)                                  # 系统提示变了
        with self.assertRaises(FakeHTTPError):
            check_bindings("S", tools + [{"name": "b", "description": "B", "input_schema": {}}], msgs2)   # 多了工具
        edited = copy.deepcopy(msgs2)
        edited[0]["content"] = "hi!"
        with self.assertRaises(FakeHTTPError):
            check_bindings("S", tools, edited)                                  # 前面的消息改了
        with self.assertRaises(FakeHTTPError) as cm:
            f.call({"model": "m", "system": "S", "tools": tools, "messages": msgs, "temperature": 0.2})
        self.assertIn("temperature", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
