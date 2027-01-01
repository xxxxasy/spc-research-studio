"""回答长度上限、流式读取和“写不完接着写”（studio/ai_stream.py 与 assistant 的各服务请求一轮）。

以前：Claude 每次回答最多 16000 token，写到上限就停（“回答太长被截断了。”），等回答固定 180 秒；
对比测试 30 次里 5 次因此 0 分。现在：
- max_tokens = min(模型上限, 64000)，模型上限来自官方模型列表，服务说太大时按它的原话改小；
- Claude 流式读取，只要求隔 300 秒内收到一点东西；
- 写到上限时：官方接口带接续令牌接着写（Resumable Messages）；不给令牌时去掉没写完的工具调用，
  写完的部分放进对话，追加“请接着写”的说明，最多 3 次；
- OpenAI 兼容接口、Bedrock 同样接着写。
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

from spc_lab.studio import ai_stream as S  # noqa: E402

if HAVE_NUMPY:
    from spc_lab.studio import assistant as A
    from spc_lab.studio.store import STORE

KEY = "sk-test-0123456789abcdef"


def sse(events):
    out = []
    for ev in events:
        out.append(f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n")
    return "".join(out).encode("utf-8")


def text_stream(text, stop="end_turn", token=None, start_index=0):
    evs = [{"type": "message_start", "message": {"id": "m1", "role": "assistant", "content": [], "model": "x",
                                                  "usage": {"input_tokens": 11, "output_tokens": 1,
                                                            "cache_read_input_tokens": 5}}},
           {"type": "content_block_start", "index": start_index, "content_block": {"type": "text", "text": ""}},
           {"type": "ping"}]
    for i in range(0, len(text), 3):
        evs.append({"type": "content_block_delta", "index": start_index, "delta": {"type": "text_delta", "text": text[i:i + 3]}})
    evs.append({"type": "content_block_stop", "index": start_index})
    delta = {"stop_reason": stop, "stop_sequence": None}
    if token:
        delta["stop_details"] = {"type": stop, "resumption": {"type": "available", "token": token}}
    evs += [{"type": "message_delta", "delta": delta, "usage": {"output_tokens": 42}}, {"type": "message_stop"}]
    return evs


class ParseTests(unittest.TestCase):
    def test_text_usage_and_stop(self):
        m = S.parse_sse(iter(sse(text_stream("你好，世界。这是一段流式回答。")).splitlines(keepends=True)))
        self.assertEqual(m["content"], [{"type": "text", "text": "你好，世界。这是一段流式回答。"}])
        self.assertEqual(m["stop_reason"], "end_turn")
        # message_start 的输入用量 + message_delta 的累计输出用量
        self.assertEqual(m["usage"]["input_tokens"], 11)
        self.assertEqual(m["usage"]["output_tokens"], 42)
        self.assertEqual(m["usage"]["cache_read_input_tokens"], 5)
        self.assertTrue(m["stream_ended"])

    def test_tool_use_thinking_and_incomplete(self):
        evs = [{"type": "message_start", "message": {"usage": {"input_tokens": 3}}},
               {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
               {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "想一想"}},
               {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "SIG"}},
               {"type": "content_block_stop", "index": 0},
               {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "f", "input": {}}},
               {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": ""}},
               {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"a\": 1, \"b\""}},
               {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": ": [2, 3]}"}},
               {"type": "content_block_stop", "index": 1},
               # 第三块：参数写到一半就到上限（JSON 不完整）
               {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "t2", "name": "g", "input": {}}},
               {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": "{\"x\": [1, 2"}},
               {"type": "content_block_stop", "index": 2},
               # 第四块：服务标明没写完
               {"type": "content_block_start", "index": 3, "content_block": {"type": "text", "text": ""}},
               {"type": "content_block_delta", "index": 3, "delta": {"type": "text_delta", "text": "半句"}},
               {"type": "content_block_stop", "index": 3, "incomplete": True},
               {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {"output_tokens": 9}},
               {"type": "message_stop"}]
        m = S.parse_sse(iter(sse(evs).splitlines(keepends=True)))
        self.assertEqual(m["content"][0], {"type": "thinking", "thinking": "想一想", "signature": "SIG"})
        self.assertEqual(m["content"][1]["input"], {"a": 1, "b": [2, 3]})
        self.assertEqual(len(m["content"]), 2)
        self.assertEqual([b.get("id") or b.get("type") for b in m["incomplete"]], ["t2", "text"])
        self.assertEqual(m["stop_reason"], "max_tokens")

    def test_thinking_without_signature_is_not_kept(self):
        evs = [{"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
               {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "a"}},
               {"type": "content_block_stop", "index": 0}]
        m = S.parse_sse(iter(sse(evs).splitlines(keepends=True)))
        self.assertEqual(m["content"], [])

    def test_error_event(self):
        evs = [{"type": "message_start", "message": {}}, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}]
        with self.assertRaises(S.StreamError) as cm:
            S.parse_sse(iter(sse(evs).splitlines(keepends=True)))
        self.assertEqual(cm.exception.code, 529)

    def test_unknown_events_and_comments_ignored(self):
        raw = b": keep-alive\n\n" + sse([{"type": "brand_new_event", "x": 1}]) + sse(text_stream("ok"))
        m = S.parse_sse(iter(raw.splitlines(keepends=True)))
        self.assertEqual(m["content"], [{"type": "text", "text": "ok"}])

    def test_cancel_stops_reading(self):
        flag = {"c": False}
        lines = iter(sse(text_stream("abcdefghijk")).splitlines(keepends=True))

        class R:
            def readline(self):
                flag["c"] = True     # 读了第一行之后用户点了停止
                return next(lines, b"")
        m = S.read_stream(R(), cancelled=lambda: flag["c"])
        self.assertTrue(m.get("stopped_by_user"))
        self.assertEqual(m["content"], [])


class LimitTests(unittest.TestCase):
    def setUp(self):
        S._LEARNED.clear()

    def test_model_table(self):
        # 官方模型列表的 Max output；请求里填 min(上限, 64000)
        self.assertEqual(S.model_max("e", "claude-opus-4-1-20250805"), 32000)
        self.assertEqual(S.max_output("e", "claude-opus-4-1-20250805"), 32000)
        self.assertEqual(S.model_max("e", "claude-sonnet-4-5"), 64000)
        self.assertEqual(S.model_max("e", "claude-haiku-4-5"), 64000)
        self.assertEqual(S.model_max("e", "claude-opus-4-6"), 128000)
        self.assertEqual(S.max_output("e", "claude-opus-4-6"), 64000)
        self.assertEqual(S.max_output("e", "claude-sonnet-5-5"), 64000)
        self.assertEqual(S.model_max("e", "claude-3-5-haiku-latest"), 8192)
        self.assertEqual(S.model_max("e", "claude-3-haiku-20240307"), 4096)
        self.assertEqual(S.model_max("e", "some-proxy-model"), S.UNKNOWN_MAX)
        # 服务的原话改小以后记住
        S.learn("e", "some-proxy-model", 8192)
        self.assertEqual(S.max_output("e", "some-proxy-model"), 8192)
        self.assertEqual(S.max_output("other", "some-proxy-model"), S.UNKNOWN_MAX)

    def test_allowed_max_from_error(self):
        msg = "max_tokens: 64000 > 32000, which is the maximum allowed number of output tokens for claude-opus-4-1"
        self.assertEqual(S.allowed_max_from_error(msg, 64000), 32000)
        self.assertEqual(S.allowed_max_from_error("max_tokens must be less than or equal to 8192", 64000), 8192)
        self.assertIsNone(S.allowed_max_from_error("invalid x-api-key", 64000))
        self.assertIsNone(S.allowed_max_from_error("max_tokens: 64000 > 128000", 64000))


class LocalSSE(http.server.BaseHTTPRequestHandler):
    bodies = []
    plan = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        LocalSSE.bodies.append({"body": json.loads(self.rfile.read(n)), "beta": self.headers.get("anthropic-beta")})
        kind, payload = LocalSSE.plan.pop(0)
        if kind == "sse":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in payload:
                self.wfile.write(chunk)
                self.wfile.flush()
                time.sleep(0.05)
        elif kind == "json":
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif kind == "hang":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(sse([{"type": "message_start", "message": {}}]))
            self.wfile.flush()
            time.sleep(payload)

    def log_message(self, *a):
        pass


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class TransportTests(unittest.TestCase):
    """真的走 HTTP：本机起一个会流式发事件的服务。"""

    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LocalSSE)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/v1/messages"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        LocalSSE.bodies.clear()
        LocalSSE.plan.clear()

    def test_stream_over_http_in_pieces(self):
        raw = sse(text_stream("一段慢慢写出来的回答" * 20))
        LocalSSE.plan.append(("sse", [raw[i:i + 37] for i in range(0, len(raw), 37)]))
        m = A._urllib_post(self.url, {}, {"stream": True, "x": 1}, 5)
        self.assertEqual(m["content"][0]["text"], "一段慢慢写出来的回答" * 20)
        self.assertEqual(LocalSSE.bodies[0]["body"]["stream"], True)

    def test_json_reply_still_works_when_service_ignores_stream(self):
        LocalSSE.plan.append(("json", {"content": [{"type": "text", "text": "整段"}], "stop_reason": "end_turn"}))
        m = A._urllib_post(self.url, {}, {"stream": True}, 5)
        self.assertEqual(m["content"][0]["text"], "整段")

    def test_long_total_time_is_fine_but_silence_is_not(self):
        # 总时长超过旧的固定上限没关系（这里把上限缩成 1 秒演示）：只要一直有内容过来
        old_idle = S.STREAM_IDLE_SECONDS
        try:
            S.STREAM_IDLE_SECONDS = 1
            raw = sse(text_stream("x" * 60))
            LocalSSE.plan.append(("sse", [raw[i:i + 40] for i in range(0, len(raw), 40)]))   # 每块间隔 0.05 秒，合计 >1 秒
            t0 = time.monotonic()
            m = A._urllib_post(self.url, {}, {"stream": True}, 1)
            self.assertGreater(time.monotonic() - t0, 1.0)
            self.assertEqual(m["content"][0]["text"], "x" * 60)
            # 一直没有内容：按静默时长判超时，说明里写了等了多久
            LocalSSE.plan.append(("hang", 3))
            with self.assertRaises(A.AssistantError) as cm:
                A._urllib_post(self.url, {}, {"stream": True}, 1)
            self.assertIn("1 秒", str(cm.exception))
        finally:
            S.STREAM_IDLE_SECONDS = old_idle


class FakeService:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": dict(headers), "body": json.loads(json.dumps(body)), "timeout": timeout})
        r = self.replies.pop(0)
        if callable(r):
            r = r(body)
        if isinstance(r, Exception):
            raise r
        return json.loads(json.dumps(r))


def anth(content, stop="end_turn", token=None):
    r = {"content": content, "stop_reason": stop}
    if token:
        r["stop_details"] = {"type": stop, "resumption": {"type": "available", "token": token}}
    return r


def T(t):
    return {"type": "text", "text": t}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class LoopBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items()
               if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "AWS_BEARER_TOKEN_BEDROCK")}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        A.CONV.reset()
        A.CONV.history_loaded = True
        STORE.clear()
        S._LEARNED.clear()
        A._NO_RESUME.clear()
        self.saved = A._transport

    def tearDown(self):
        A._transport = self.saved
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()
        A.CONV.reset()

    def use(self, replies):
        f = FakeService(replies)
        A._transport = f
        return f


class AnthropicLengthTests(LoopBase):
    def official(self, model="claude-sonnet-4-5"):
        A.configure({"provider": "anthropic", "model": model, "api_key": KEY})

    def test_max_tokens_and_stream_flag(self):
        self.official("claude-opus-4-1")
        f = self.use([anth([T("好")])])
        A.chat({"message": "x"})
        b = f.calls[0]["body"]
        self.assertEqual(b["max_tokens"], 32000)       # 以前写死 16000
        self.assertTrue(b["stream"])
        self.assertEqual(b["resumption"], {"type": "enabled"})
        self.assertEqual(f.calls[0]["headers"]["anthropic-beta"], S.RESUME_BETA)

    def test_resume_with_token_continues_same_answer(self):
        self.official()
        f = self.use([anth([{"type": "thinking", "thinking": "", "signature": "S1"}, T("第一部分")], "max_tokens", "TOK1"),
                      anth([T("第二部分")], "max_tokens", "TOK2"),
                      anth([T("结尾。")])])
        r = A.chat({"message": "写一篇长报告"})
        self.assertEqual(r["reply"], "第一部分\n第二部分\n结尾。")
        self.assertIn("接着写了 2 次", r["note"])
        # 第二次请求：原来的消息 + 一条助手消息（已写完的块），带令牌；其余字段不变
        b0, b1, b2 = (c["body"] for c in f.calls)
        self.assertEqual(b1["resumption"], {"type": "enabled", "token": "TOK1"})
        self.assertEqual(b2["resumption"], {"type": "enabled", "token": "TOK2"})
        self.assertEqual(b1["messages"][:-1], b0["messages"])
        self.assertEqual(b1["messages"][-1]["role"], "assistant")
        self.assertEqual([x.get("text") or x.get("signature") for x in b2["messages"][-1]["content"]], ["S1", "第一部分", "第二部分"])
        for k in ("system", "tools", "model"):
            self.assertEqual(b1[k], b0[k])
        # 对话里留下的是合成的一条助手消息
        last = A.CONV.messages[-1]
        self.assertEqual(last["role"], "assistant")
        self.assertEqual([x.get("text") for x in last["content"] if x["type"] == "text"], ["第一部分", "第二部分", "结尾。"])

    def test_no_token_falls_back_to_continue_message(self):
        # 兼容接口（不是官方地址）：不带接续字段；写到上限时去掉没写完的工具调用、追加说明再发
        A.configure({"provider": "anthropic", "model": "claude-sonnet-4-5", "api_key": KEY, "base_url": "https://proxy.example.com"})
        f = self.use([anth([T("前半"), {"type": "tool_use", "id": "t1", "name": "help_search", "input": {"query": "半"}}], "max_tokens"),
                      anth([T("后半。")])])
        r = A.chat({"message": "x"})
        self.assertNotIn("resumption", f.calls[0]["body"])
        self.assertNotIn("anthropic-beta", f.calls[0]["headers"])
        self.assertEqual(r["steps"], [])                        # 没写完的调用没执行
        self.assertEqual(r["reply"], "前半\n后半。")
        msgs = f.calls[1]["body"]["messages"]
        self.assertEqual(msgs[-2], {"role": "assistant", "content": [T("前半")]})
        self.assertIn("接着写", msgs[-1]["content"][0]["text"])
        # 只往后加：第二次请求的前面和第一次发出的完全一样
        self.assertEqual(msgs[:len(f.calls[0]["body"]["messages"])], f.calls[0]["body"]["messages"])

    def test_gives_up_after_limit(self):
        self.official()
        self.use([anth([T("a")], "max_tokens")] * (1 + S.MAX_CONTINUES))
        r = A.chat({"message": "x"})
        self.assertIn("截断", r["note"])
        self.assertIn(f"接着写了 {S.MAX_CONTINUES} 次", r["note"])

    def test_resume_refused_falls_back(self):
        self.official()
        f = self.use([anth([T("前")], "max_tokens", "TOK"),
                      A._http_error(400, {"error": {"type": "invalid_request_error", "message": "resumption token unusable"}}),
                      anth([T("后")])])
        r = A.chat({"message": "x"})
        self.assertEqual(r["reply"], "前\n后")
        self.assertIn("接着写", f.calls[2]["body"]["messages"][-1]["content"][0]["text"])

    def test_resumption_unknown_field_is_dropped(self):
        self.official()
        f = self.use([A._http_error(400, {"error": {"type": "invalid_request_error", "message": "resumption: Extra inputs are not permitted"}}),
                      anth([T("好")]), anth([T("再好")])])
        self.assertEqual(A.chat({"message": "x"})["reply"], "好")
        self.assertNotIn("resumption", f.calls[1]["body"])
        A.chat({"message": "y"})
        self.assertNotIn("resumption", f.calls[2]["body"])     # 记住了，这次运行里不再带

    def test_max_tokens_too_big_is_learned(self):
        A.configure({"provider": "anthropic", "model": "weird-model", "api_key": KEY, "base_url": "https://proxy.example.com"})
        f = self.use([A._http_error(400, {"error": {"type": "invalid_request_error",
                                                    "message": "max_tokens: 32000 > 8192, which is the maximum allowed"}}),
                      anth([T("好")]), anth([T("好")])])
        A.chat({"message": "x"})
        self.assertEqual(f.calls[1]["body"]["max_tokens"], 8192)
        A.chat({"message": "y"})
        self.assertEqual(f.calls[2]["body"]["max_tokens"], 8192)

    def test_tool_calls_still_work(self):
        self.official()
        f = self.use([anth([{"type": "tool_use", "id": "t1", "name": "help_search", "input": {"query": "EWMA"}}], "tool_use"),
                      anth([T("查到了")])])
        r = A.chat({"message": "x"})
        self.assertEqual(len(r["steps"]), 1)
        self.assertTrue(r["steps"][0]["ok"])
        self.assertIsNone(r["note"])
        self.assertEqual(len(f.calls), 2)


class BindingCheckedTests(LoopBase):
    """用会核对 thinking 块的模拟 Claude（claude_binding_fake）：接着写时对话只往后加，不会被拒。"""

    def test_cut_twice_then_finish(self):
        from claude_binding_fake import FakeClaude, FakeHTTPError
        fake = FakeClaude()

        def t(url, headers, body, timeout):
            try:
                return fake.call(body)
            except FakeHTTPError as e:
                raise A._http_error(e.code, e.body) from None
        A._transport = t
        A.configure({"provider": "anthropic", "model": "claude-opus-5-5", "api_key": KEY, "base_url": "http://127.0.0.1:9"})
        r = A.chat({"message": "[[cut: 2]] [[say: 写完了。]] 很长的说明"})
        self.assertEqual(fake.errors, [])
        self.assertEqual(len(fake.requests), 3)
        self.assertIn("长回答第 1 段", r["reply"])
        self.assertIn("长回答第 2 段", r["reply"])
        self.assertIn("写完了。", r["reply"])
        self.assertEqual(r["steps"], [])
        r2 = A.chat({"message": "[[say: 下一问]]"})
        self.assertEqual(fake.errors, [])
        self.assertEqual(r2["reply"], "下一问")


class OpenAILengthTests(LoopBase):
    def test_continue_after_length(self):
        A.configure({"provider": "deepseek", "model": "deepseek-chat", "api_key": KEY})
        f = self.use([{"choices": [{"message": {"role": "assistant", "content": "上半"}, "finish_reason": "length"}]},
                      {"choices": [{"message": {"role": "assistant", "content": "下半"}, "finish_reason": "stop"}]}])
        r = A.chat({"message": "x"})
        self.assertEqual(r["reply"], "上半\n下半")
        self.assertIn("接着写了 1 次", r["note"])
        msgs = f.calls[1]["body"]["messages"]
        self.assertEqual(msgs[-2], {"role": "assistant", "content": "上半"})
        self.assertIn("接着写", msgs[-1]["content"])
        self.assertEqual(f.calls[0]["timeout"], S.NONSTREAM_TIMEOUT)     # 以前 180 秒

    def test_cut_tool_call_not_run(self):
        A.configure({"provider": "deepseek", "model": "deepseek-chat", "api_key": KEY})
        self.use([{"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "help_search", "arguments": "{\"query\": \"EW"}}]},
            "finish_reason": "length"}]},
            {"choices": [{"message": {"role": "assistant", "content": "好"}, "finish_reason": "stop"}]}])
        r = A.chat({"message": "x"})
        self.assertEqual(r["steps"], [])
        last_sent = A.CONV.messages
        self.assertFalse(any(m.get("tool_calls") for m in last_sent if isinstance(m, dict)))


class BedrockLengthTests(LoopBase):
    def test_max_tokens_and_continue(self):
        A.configure({"provider": "bedrock", "model": "anthropic.claude-sonnet-4-5", "api_key": KEY})
        out = lambda c, stop: {"output": {"message": {"role": "assistant", "content": c}}, "stopReason": stop}  # noqa: E731
        f = self.use([out([{"text": "一"}, {"toolUse": {"toolUseId": "u", "name": "help_search", "input": {}}}], "max_tokens"),
                      out([{"text": "二"}], "end_turn")])
        r = A.chat({"message": "x"})
        self.assertEqual(f.calls[0]["body"]["inferenceConfig"], {"maxTokens": 64000})
        self.assertEqual(r["reply"], "一\n二")
        self.assertEqual(r["steps"], [])
        self.assertEqual(f.calls[1]["body"]["messages"][-2], {"role": "assistant", "content": [{"text": "一"}]})


if __name__ == "__main__":
    unittest.main()


class TurnResultCap(unittest.TestCase):
    """一问里交给模型的功能结果累计字数上限：只有上下文 100 万 token 的 Claude 模型放宽。"""
    def test_cap_by_model(self):
        from spc_lab.studio import assistant as A
        class S:
            def __init__(self, kind, model): self.kind, self.model = kind, model
            def info(self): return {"kind": self.kind}
        long_, short = A.MAX_TURN_RESULT_CHARS_LONG, A.MAX_TURN_RESULT_CHARS
        for kind, model, want in [("anthropic", "claude-opus-4-6", long_), ("anthropic", "claude-sonnet-5", long_),
                                  ("anthropic", "claude-haiku-4-5", short), ("anthropic", "claude-sonnet-4-5", short),
                                  ("bedrock", "us.anthropic.claude-opus-4-7", long_), ("openai", "gpt-x", short),
                                  ("openai", "claude-opus-5 via proxy", short)]:
            self.assertEqual(A._turn_result_cap(S(kind, model)), want, (kind, model))
