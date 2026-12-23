"""AI 用量记录：从各家接口的回复里取 token 数、按单价估算花费、按请求的 ai_task_id 归到任务、标对 / 错、导出 CSV。
全部用假的 AI 服务，不发真实请求。"""
import csv
import http.client
import io
import json
import os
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
    from spc_lab.studio import ai_usage as U
    from spc_lab.studio import assistant as A
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE

KEY = "sk-test-0123456789abcdef"


def anth_reply(text="好", inp=120, out=30, cr=None, cw=None):
    u = {"input_tokens": inp, "output_tokens": out}
    if cr is not None:
        u["cache_read_input_tokens"] = cr
    if cw is not None:
        u["cache_creation_input_tokens"] = cw
    return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "usage": u}


class Fake:
    def __init__(self, replies):
        self.replies = list(replies)

    def __call__(self, url, headers, body, timeout):
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ExtractTests(unittest.TestCase):
    def test_anthropic_counts_cache_in_input(self):
        u = U.extract("anthropic", anth_reply(inp=100, out=20, cr=400, cw=50))
        self.assertEqual((u["input_tokens"], u["output_tokens"], u["cache_read_tokens"], u["cache_write_tokens"]),
                         (550, 20, 400, 50))

    def test_openai_gemini_bedrock_ollama(self):
        u = U.extract("openai_compat", {"choices": [{"message": {"content": "x"}, "finish_reason": "stop"}],
                                        "usage": {"prompt_tokens": 900, "completion_tokens": 80,
                                                  "prompt_tokens_details": {"cached_tokens": 512},
                                                  "completion_tokens_details": {"reasoning_tokens": 40}}})
        self.assertEqual((u["input_tokens"], u["output_tokens"], u["cache_read_tokens"], u["reasoning_tokens"]),
                         (900, 80, 512, 40))
        u = U.extract("gemini", {"usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 50,
                                                   "thoughtsTokenCount": 25}})
        self.assertEqual((u["input_tokens"], u["output_tokens"], u["reasoning_tokens"]), (300, 75, 25))
        u = U.extract("bedrock", {"usage": {"inputTokens": 10, "outputTokens": 5, "cacheReadInputTokens": 90}})
        self.assertEqual((u["input_tokens"], u["output_tokens"], u["cache_read_tokens"]), (100, 5, 90))
        u = U.extract("ollama", {"prompt_eval_count": 33, "eval_count": 7})
        self.assertEqual((u["input_tokens"], u["output_tokens"]), (33, 7))
        u = U.extract("openai_compat", {"choices": []})   # 服务没给用量：记为空，不估算
        self.assertIsNone(u["input_tokens"])
        self.assertEqual(U.stop_of("openai_compat", {"choices": [{"finish_reason": "length"}]}), "length")

    def test_cost(self):
        row = {"input_tokens": 1_000_000, "output_tokens": 200_000, "cache_read_tokens": 400_000, "cache_write_tokens": 0}
        self.assertAlmostEqual(U.cost(row, {"input": 3.0, "output": 15.0}), 3.0 + 3.0)
        self.assertAlmostEqual(U.cost(row, {"input": 3.0, "output": 15.0, "cache_read": 0.3}), 0.6 * 3 + 0.4 * 0.3 + 3.0)
        self.assertIsNone(U.cost(row, None))
        self.assertIsNone(U.cost({"input_tokens": None, "output_tokens": None}, {"input": 1, "output": 1}))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class RecordTests(unittest.TestCase):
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

    def test_llm_chat_records_one_row_with_task(self):
        A._transport = Fake([anth_reply(inp=1000, out=200)])
        with U.scope("/api/test", "T01"):
            self.assertEqual(A.llm_chat("hi"), "好")
        rs = U.rows()
        self.assertEqual(len(rs), 1)
        r = rs[0]
        self.assertEqual((r["task_id"], r["purpose"], r["provider"], r["model"]), ("T01", "/api/test", "anthropic", "test-model"))
        self.assertEqual((r["input_tokens"], r["output_tokens"], r["total_tokens"], r["ok"], r["stop"]),
                         (1000, 200, 1200, True, "end_turn"))
        self.assertIsNone(r["est_cost_usd"])          # 没填单价：不估算
        U.usage_api({"action": "set_prices", "models": {"test": {"input": 3, "output": 15}}})   # 前缀匹配
        self.assertAlmostEqual(U.rows()[0]["est_cost_usd"], (1000 * 3 + 200 * 15) / 1e6)
        # 内容不进记录
        self.assertNotIn("hi", U.usage_file().read_text())

    def test_failed_call_recorded_and_no_secret(self):
        A._transport = Fake([A._HTTPFail(429, f"too many requests {KEY}")])
        with self.assertRaises(A.AssistantError):
            A.llm_chat("hi")
        r = U.rows()[0]
        self.assertFalse(r["ok"])
        self.assertNotIn(KEY, U.usage_file().read_text())

    def test_tool_loop_records_each_round(self):
        tool = {"content": [{"type": "tool_use", "id": "t1", "name": "simulate_dataset", "input": {"length": 30}}],
                "stop_reason": "tool_use", "usage": {"input_tokens": 500, "output_tokens": 40}}
        A._transport = Fake([tool, anth_reply("完成", inp=700, out=60)])
        with U.scope("/api/ai/chat", "T02"):
            out = A.chat({"message": "生成数据"})
        self.assertEqual(out["reply"], "完成")
        s = U.summary(U.rows("T02"))
        self.assertEqual(s["calls"], 2)
        self.assertEqual((s["by_task"][0]["input_tokens"], s["by_task"][0]["output_tokens"]), (1200, 100))

    def test_mark_export_clear_and_switch(self):
        A._transport = Fake([anth_reply(), anth_reply(), anth_reply()])
        with U.scope("p", "Q1"):
            A.llm_chat("a")
            A.llm_chat("b")
        with U.scope("p", "Q2"):
            A.llm_chat("c")
        rs = U.rows()
        U.usage_api({"action": "mark", "call_id": rs[0]["call_id"], "correct": True, "note": "对"})
        U.usage_api({"action": "mark", "task_id": "Q2", "correct": False})
        with self.assertRaises(InputError):
            U.usage_api({"action": "mark", "call_id": "nope", "correct": True})
        out = U.usage_api({"action": "export"})
        rows = list(csv.DictReader(io.StringIO(out["csv"])))
        self.assertEqual(out["rows"], 3)
        self.assertEqual(list(rows[0]), U.CSV_COLUMNS)
        self.assertEqual([r["correct"] for r in rows], ["true", "", "false"])
        self.assertEqual(U.usage_api({"action": "export", "task_id": "Q1"})["rows"], 2)
        U.usage_api({"action": "set", "enabled": False})
        A._transport = Fake([anth_reply()])
        A.llm_chat("d")
        self.assertEqual(len(U.rows()), 3)          # 关闭后不再记
        with self.assertRaises(InputError):
            U.usage_api({"action": "clear"})
        U.usage_api({"action": "clear", "confirm": True})
        self.assertEqual(U.rows(), [])

    def test_bad_inputs(self):
        for bad in ({"action": "set_prices", "models": {"m": {"input": -1, "output": 1}}},
                    {"action": "set_prices", "models": {"m": {"input": 1}}},
                    {"action": "set_prices", "models": []},
                    {"action": "list", "task_id": "x" * 200},
                    {"action": "nope"}):
            with self.assertRaises(InputError):
                U.usage_api(bad)

    def test_demo_mode_writes_nothing(self):
        with mock.patch.object(U.demo, "enabled", return_value=True):
            self.assertIsNone(U.record("anthropic", "anthropic", "m", anth_reply()))
        self.assertFalse(U.usage_file().exists())


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class HTTPTaskIdTests(RecordTests):
    def setUp(self):
        super().setUp()
        self.srv = make_server(0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request("POST", path, body=json.dumps(body).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        conn.close()
        return out

    def test_request_task_id_and_route(self):
        A._transport = Fake([anth_reply("好了", inp=10, out=2)])
        st, j = self.req("/api/ai/chat", {"message": "你好", "ai_task_id": "exp-01"})
        self.assertEqual(st, 200, j)
        st, j = self.req("/api/ai/usage", {"action": "list"})
        self.assertEqual(st, 200)
        self.assertEqual(j["total_rows"], 1)
        self.assertEqual((j["rows"][0]["task_id"], j["rows"][0]["purpose"]), ("exp-01", "/api/ai/chat"))
        st, j = self.req("/api/ai/chat", {"message": "你好", "ai_task_id": "坏<编号>"})
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
