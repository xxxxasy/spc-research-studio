"""“问 AI”接 Claude 时工具清单只发简短目录，详细参数用 describe_tools 查（12-31 压缩 token 用量）。

这里核对：目录里一个功能都不少、每个都有一句说明和必填参数名；describe_tools 查到的说明、参数和页面参数
与原来完整清单里的一字不差（AI 查到的就是原来能看到的）；参数填错时把原因和“先查参数”的提示交回给模型；
先查再调用的整段对话在会核对 thinking 绑定的模拟服务下不出错；以前存下的完整清单对话接回后照旧用完整清单。
"""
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

from claude_binding_fake import FakeClaude, FakeHTTPError

if HAVE_NUMPY:
    from spc_lab.studio import ai_history, ai_tools, assistant as A, page_drive
    from spc_lab.studio.store import STORE


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class Catalog(unittest.TestCase):
    def test_every_tool_is_in_the_short_catalog(self):
        full = {t[0]: t for t in A.TOOLS}
        short = {t[0]: t for t in A.compact_tools()}
        self.assertEqual(set(short), set(full))
        for n, (name, desc, schema, fn) in short.items():
            self.assertTrue(desc.strip(), n)
            self.assertLessEqual(len(desc), 140, n)
            self.assertIs(fn, full[n][3])
            for r in full[n][2].get("required") or []:
                self.assertIn(r, desc, f"{n} 的一句说明里应写出必填参数 {r}")
            self.assertEqual(schema.get("type"), "object")
        self.assertIn("describe_tools", short)

    def test_describe_returns_exactly_the_full_definition(self):
        for name, desc, schema, _ in A.TOOLS:
            ok, out = A.run_tool("describe_tools", {"names": [name]})
            self.assertTrue(ok, (name, out[:300]))
            r = json.loads(out)
            self.assertNotIn("…（结果太长，已截断）", out, name)
            self.assertNotIn("not_included", r, name)
            item = r["tools"][0]
            self.assertEqual(item["name"], name)
            self.assertEqual(item["description"], desc)
            self.assertEqual(item["parameters"], json.loads(json.dumps(schema, ensure_ascii=False)))
            if name in page_drive.PAGES:
                self.assertEqual(item["page"]["title"], page_drive.PAGES[name]["title"])
                self.assertEqual(item["page"]["params"], page_drive.page_param_lines(name))
            else:
                self.assertNotIn("page", item)

    def test_page_lines_carry_what_the_old_catalog_had(self):
        """原来系统提示里的页面参数清单（catalog_text）每一行，现在都能在 describe_tools 的 page 里查到。"""
        old = page_drive.catalog_text(None)
        for name in page_drive.PAGES:
            for line in page_drive.page_param_lines(name):
                self.assertIn(line, old, name)

    def test_describe_limits_and_unknown_names(self):
        ok, out = A.run_tool("describe_tools", {"names": ["compare_charts", "control_chart", "run_arl_study", "list_datasets"]})
        r = json.loads(out)
        self.assertTrue(ok)
        got = [t["name"] for t in r["tools"]]
        self.assertLessEqual(len(got), 3)
        self.assertEqual(set(got) | set(r["not_included"]), {"compare_charts", "control_chart", "run_arl_study", "list_datasets"})
        self.assertIn("再调用一次", r["how"])
        ok, out = A.run_tool("describe_tools", {"names": ["nope"]})
        self.assertEqual(json.loads(out)["unknown"], ["nope"])
        ok, out = A.run_tool("describe_tools", {})
        self.assertFalse(ok)

    def test_wrong_args_tell_the_model_to_look_up_parameters(self):
        STORE.clear()
        A.run_tool("simulate_dataset", {"length": 60})
        ds = STORE.list()[0]["id"]
        ok, out = A.run_tool("control_chart", {"dataset": ds, "column": "x", "chart": "ewma", "lambda_": 0.1})
        self.assertIn("describe_tools", out)
        ok, out = A.run_tool("capability_analysis", {"dataset": ds, "column": "x", "lsl": "很小"})
        self.assertFalse(ok)
        self.assertIn("describe_tools", out)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class CompactConversation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__(); A.CONV.reset(); A.CONV.history_loaded = False; STORE.clear()
        self.fake = FakeClaude()
        self.orig = A._transport

        def transport(url, headers, body, timeout):
            try:
                return self.fake.call(body)
            except FakeHTTPError as e:
                raise A._http_error(e.code, e.body) from None
        A._transport = transport
        A.configure({"provider": "anthropic", "model": "claude-opus-5-6", "api_key": "sk-ant-test-0123456789"})

    def tearDown(self):
        A._transport = self.orig
        self.env.stop(); self.tmp.cleanup()
        A.SETTINGS.__init__(); A.CONV.reset()

    def test_first_request_is_small_and_lookup_then_call_works(self):
        A.run_tool("simulate_dataset", {"length": 80})
        ds = STORE.list()[0]["id"]
        script = [[{"name": "describe_tools", "args": {"names": ["control_chart"]}}],
                  [{"name": "control_chart", "args": {"dataset": ds, "column": "x", "chart": "ewma", "lam": 0.1}}]]
        r = A.chat({"message": "画 EWMA [[script: " + json.dumps(script) + "]]", "context": {"page": "cc"}, "drive": True})
        self.assertEqual(self.fake.errors, [])
        self.assertEqual([s["tool"] for s in r["steps"]], ["describe_tools", "control_chart"])
        self.assertTrue(all(s["ok"] for s in r["steps"]), r["steps"])
        first = self.fake.requests[0]
        size = len(json.dumps(first["system"], ensure_ascii=False)) + len(json.dumps(first["tools"], ensure_ascii=False))
        self.assertLess(size, 20000, "对话开头（系统提示 + 工具清单）应在 2 万字以内")
        self.assertEqual({t["name"] for t in first["tools"]}, set(A.TOOL_INDEX))
        for q in self.fake.requests[1:]:
            self.assertEqual(q["tools"], first["tools"])
            self.assertEqual(q["system"], first["system"])
        # 查到的参数作为工具结果接在对话后面
        res = self.fake.requests[1]["messages"][-1]["content"][0]["content"]
        self.assertIn('"lam"', res)
        self.assertIn("EWMA", res)

    def test_conversation_saved_with_full_catalog_keeps_full_catalog(self):
        """12-30 那一版存下的对话（完整工具清单）：接回后照旧用完整清单，不换成简短目录（换了 thinking 块就对不上）。"""
        A.chat({"message": "[[say: 第一问]]"})
        d = ai_history._read()
        d["current"]["frozen"] = {"system": "旧版本的系统提示", "names": [t[0] for t in A.TOOLS if t[0] != "describe_tools"],
                                  "drive": False}
        ai_history._write(d)
        A.CONV.reset(); A.CONV.history_loaded = False
        self.fake.requests.clear()
        A.chat({"message": "[[say: 第二问]]"})
        body = self.fake.requests[-1]
        self.assertEqual(body["system"][0]["text"], "旧版本的系统提示")
        full = {t[0]: t[1] for t in A.TOOLS}
        self.assertTrue(all(t["description"] == full[t["name"]] for t in body["tools"]))


if __name__ == "__main__":
    unittest.main()
