"""AI 服务登记表：每个服务的请求地址、请求头、请求体、回复解析、图片格式、模型列表、错误说明、旧设置迁移、
多用户限制。全部用假的网络（替换 urlopen 或 assistant._transport），不发真实请求。"""
import io
import json
import os
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

try:
    import numpy as np  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import ai_providers as P
    from spc_lab.studio import assistant as A
    from spc_lab.studio import resources
    from spc_lab.studio.api import InputError

KEY = "sk-test-0123456789abcdefXYZ"
PNG = {"media_type": "image/png", "data": "iVBORw0KGgoAAAANSUhEUg=="}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class FakeUrlopen:
    """替换 urllib.request.urlopen：记下请求（地址、方法、请求头、JSON 请求体），按顺序返回预设的回复。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, req, timeout=None):
        body = json.loads(req.data.decode("utf-8")) if req.data else None
        self.calls.append({"url": req.full_url, "method": req.get_method(),
                           "headers": {k.lower(): v for k, v in req.header_items()}, "body": body, "timeout": timeout})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return FakeResponse(json.dumps(r).encode("utf-8"))


def http_error(url, code, payload):
    return urllib.error.HTTPError(url, code, "err", {}, io.BytesIO(json.dumps(payload).encode()))


# 每种接口格式的一条最小回复
REPLY = {
    "anthropic": {"content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn"},
    "openai_compat": {"choices": [{"message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}]},
    "gemini": {"candidates": [{"content": {"role": "model", "parts": [{"text": "OK"}]}, "finishReason": "STOP"}]},
    "bedrock": {"output": {"message": {"role": "assistant", "content": [{"text": "OK"}]}}, "stopReason": "end_turn"},
}
REPLY["azure"] = REPLY["ollama"] = REPLY["openai_compat"]

# 每个服务预期的请求地址（默认地址或第一个地域；azure、custom 用测试里填的地址）
EXPECTED_URL = {
    "anthropic": "https://api.anthropic.com/v1/messages",
    "openai": "https://api.openai.com/v1/chat/completions",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent",
    "azure": "https://myres.openai.azure.com/openai/v1/chat/completions",
    "bedrock": "https://bedrock-runtime.us-east-1.amazonaws.com/model/test-model/converse",
    "xai": "https://api.x.ai/v1/chat/completions",
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "together": "https://api.together.ai/v1/chat/completions",
    "fireworks": "https://api.fireworks.ai/inference/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "perplexity": "https://api.perplexity.ai/chat/completions",
    "deepseek": "https://api.deepseek.com/chat/completions",
    "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
    "moonshot": "https://api.moonshot.cn/v1/chat/completions",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4/chat/completions",
    "qianfan": "https://qianfan.baidubce.com/v2/chat/completions",
    "doubao": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
    "hunyuan": "https://api.hunyuan.cloud.tencent.com/v1/chat/completions",
    "minimax": "https://api.minimax.cn/v1/chat/completions",
    "stepfun": "https://api.stepfun.com/v1/chat/completions",
    "siliconflow": "https://api.siliconflow.cn/v1/chat/completions",
    "ollama": "http://localhost:11434/v1/chat/completions",
    "lmstudio": "http://localhost:1234/v1/chat/completions",
    "vllm": "http://localhost:8000/v1/chat/completions",
    "custom": "https://llm.example.com/v1/chat/completions",
}
EXTRA_BASE = {"azure": "https://myres.openai.azure.com", "custom": "https://llm.example.com/v1"}

EXPECTED_LIST = {
    "anthropic": "https://api.anthropic.com/v1/models?limit=1000",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
    "ollama": "http://localhost:11434/api/tags",
    "openai": "https://api.openai.com/v1/models",
    "deepseek": "https://api.deepseek.com/models",
    "groq": "https://api.groq.com/openai/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
    "lmstudio": "http://localhost:1234/v1/models",
}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items()
               if not k.endswith("_API_KEY") and k not in ("AWS_BEARER_TOKEN_BEDROCK", "SPC_LAB_MULTIUSER")}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        A.CONV.reset()
        self.orig = (A._transport, A._get_transport)

    def tearDown(self):
        A._transport, A._get_transport = self.orig
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()
        A.CONV.reset()

    def setup_provider(self, pid, key=KEY, **kw):
        req = {"provider": pid, "model": "test-model", **kw}
        if key:
            req["api_key"] = key
        if pid in EXTRA_BASE and "base_url" not in kw:
            req["base_url"] = EXTRA_BASE[pid]
        return A.configure(req)

    def urlopen(self, replies):
        fake = FakeUrlopen(replies)
        self.patch = mock.patch("urllib.request.urlopen", fake)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        return fake


class RegistryTests(Base):
    def test_every_entry_is_complete(self):
        ids = set(P.PROVIDERS)
        for must in ("anthropic", "openai", "gemini", "azure", "deepseek", "qwen", "moonshot", "zhipu", "qianfan",
                     "doubao", "hunyuan", "minimax", "xai", "mistral", "groq", "together", "openrouter",
                     "siliconflow", "ollama", "lmstudio", "vllm", "custom"):
            self.assertIn(must, ids)
        self.assertEqual(set(EXPECTED_URL), ids)
        groups = {g["id"] for g in P.GROUPS}
        for pid, p in P.PROVIDERS.items():
            with self.subTest(pid):
                self.assertIn(p["kind"], P.KINDS)
                self.assertIn(p["group"], groups)
                self.assertIn(p["models"], ("yes", "try", "no"))
                self.assertTrue(p["label"] and p["label_en"] and p["note"] and p["note_en"])
                self.assertTrue(p["doc"].startswith("https://"))
                if p["key_url"]:
                    self.assertTrue(p["key_url"].startswith("https://"))
                for url in [p["base_url"]] + [r["base_url"] for r in p["regions"]]:
                    if not url:
                        self.assertTrue(p["needs_base"])
                    elif p["local"]:
                        self.assertTrue(url.startswith("http://localhost:"))
                    else:
                        self.assertTrue(url.startswith("https://") and not url.endswith("/"), url)
                if p["kind"] in ("azure", "bedrock"):
                    self.assertEqual(p["models"], "no")
        # 分组顺序：国际、国内、本地与自定义
        order = [p["group"] for p in P.public_list()]
        self.assertEqual(order, sorted(order, key=["intl", "cn", "local"].index))

    def test_no_model_identifiers_in_code(self):
        here = Path(P.__file__).parent
        pat = re.compile(r"claude-[a-z0-9]|gpt-\d|gemini-\d|deepseek-(chat|reasoner|v\d)", re.I)   # 不写死任何模型名
        for f in ("ai_providers.py", "assistant.py", "static/assistant.js"):
            self.assertIsNone(pat.search((here / f).read_text(encoding="utf-8")), f)

    def test_status_lists_grouped_providers(self):
        st = A.status()
        self.assertEqual([g["id"] for g in st["groups"]], ["intl", "cn", "local"])
        qwen = next(p for p in st["providers"] if p["id"] == "qwen")
        self.assertEqual([r["id"] for r in qwen["regions"]], ["cn-beijing", "singapore", "us-virginia", "cn-hongkong"])
        self.assertEqual(qwen["kind"], "openai_compat")
        self.assertFalse(st["ready"])


class ChatRequestTests(Base):
    """每个服务：llm_chat 发出的地址、请求头、请求体，以及回复解析。走真正的 urllib 代码，只替换 urlopen。"""

    def test_every_provider_request_and_parse(self):
        for pid, p in P.PROVIDERS.items():
            with self.subTest(pid):
                A.SETTINGS.__init__()
                key = None if not p["key_required"] and pid != "vllm" else KEY
                self.setup_provider(pid, key=key)
                fake = FakeUrlopen([REPLY[p["kind"]]])
                with mock.patch("urllib.request.urlopen", fake):
                    text = A.llm_chat("hi", "sys", 100)
                self.assertEqual(text, "OK")
                c = fake.calls[0]
                self.assertEqual(c["method"], "POST")
                self.assertEqual(c["url"], EXPECTED_URL[pid])
                self.assertEqual(c["headers"]["content-type"], "application/json")
                h, b = c["headers"], c["body"]
                kind = p["kind"]
                if kind == "anthropic":
                    self.assertEqual(h["x-api-key"], KEY)
                    self.assertEqual(h["anthropic-version"], P.ANTHROPIC_VERSION)
                    self.assertEqual(b, {"model": "test-model", "max_tokens": 100, "system": "sys",
                                         "messages": [{"role": "user", "content": "hi"}]})
                elif kind == "gemini":
                    self.assertEqual(h["x-goog-api-key"], KEY)
                    self.assertNotIn("authorization", h)
                    self.assertEqual(b, {"contents": [{"role": "user", "parts": [{"text": "hi"}]}],
                                         "generationConfig": {"maxOutputTokens": 100},
                                         "system_instruction": {"parts": [{"text": "sys"}]}})
                elif kind == "bedrock":
                    self.assertEqual(h["authorization"], f"Bearer {KEY}")
                    self.assertEqual(b, {"messages": [{"role": "user", "content": [{"text": "hi"}]}],
                                         "inferenceConfig": {"maxTokens": 100}, "system": [{"text": "sys"}]})
                elif kind == "azure":
                    self.assertEqual(h["api-key"], KEY)
                    self.assertNotIn("authorization", h)
                    self.assertEqual(b, {"model": "test-model", "messages": [
                        {"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]})
                else:
                    if key:
                        self.assertEqual(h["authorization"], f"Bearer {KEY}")
                    else:
                        self.assertNotIn("authorization", h)   # 本机服务不填密钥时不发 Authorization
                    self.assertEqual(b, {"model": "test-model", "messages": [
                        {"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]})

    def test_temperature_and_history(self):
        self.setup_provider("anthropic")
        fake = self.urlopen([REPLY["anthropic"]])
        A.llm_chat([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                    {"role": "user", "content": "c"}], "s", 50, temperature=0.3)
        self.assertNotIn("temperature", fake.calls[0]["body"])     # API 2026-10-21 起不接受 temperature
        self.assertEqual([m["role"] for m in fake.calls[0]["body"]["messages"]], ["user", "assistant", "user"])
        A.SETTINGS.__init__()
        self.setup_provider("gemini")
        fake = self.urlopen([REPLY["gemini"]])
        A.llm_chat([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                    {"role": "user", "content": "c"}], "", 50, temperature=0.3)
        b = fake.calls[0]["body"]
        self.assertEqual([c["role"] for c in b["contents"]], ["user", "model", "user"])
        self.assertEqual(b["generationConfig"]["temperature"], 0.3)
        self.assertNotIn("system_instruction", b)
        A.SETTINGS.__init__()
        self.setup_provider("deepseek")
        fake = self.urlopen([REPLY["openai_compat"]])
        A.llm_chat("x", "", 50, temperature=0)
        self.assertEqual(fake.calls[0]["body"]["temperature"], 0.0)
        self.assertNotIn("max_tokens", fake.calls[0]["body"])

    def test_regions_and_gemini_model_prefix(self):
        st = self.setup_provider("qwen", base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
        self.assertEqual(st["region"], "singapore")
        fake = self.urlopen([REPLY["openai_compat"]])
        A.llm_chat("x")
        self.assertEqual(fake.calls[0]["url"], "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions")
        A.SETTINGS.__init__()
        self.setup_provider("bedrock", base_url="https://bedrock-runtime.eu-central-1.amazonaws.com",
                            model="vendor.some-model-v1:0")
        fake = self.urlopen([REPLY["bedrock"]])
        A.llm_chat("x")
        self.assertEqual(fake.calls[0]["url"],
                         "https://bedrock-runtime.eu-central-1.amazonaws.com/model/vendor.some-model-v1%3A0/converse")
        A.SETTINGS.__init__()
        self.setup_provider("gemini", model="models/test-model")
        fake = self.urlopen([REPLY["gemini"]])
        A.llm_chat("x")
        self.assertTrue(fake.calls[0]["url"].endswith("/v1beta/models/test-model:generateContent"))

    def test_azure_legacy_deployment_path(self):
        st = self.setup_provider("azure", api_version="2024-10-21")
        self.assertEqual(st["api_version"], "2024-10-21")
        fake = self.urlopen([REPLY["azure"]])
        A.llm_chat("x", "s")
        c = fake.calls[0]
        self.assertEqual(c["url"], "https://myres.openai.azure.com/openai/deployments/test-model/chat/completions"
                                   "?api-version=2024-10-21")
        self.assertNotIn("model", c["body"])
        self.assertEqual(c["headers"]["api-key"], KEY)
        with self.assertRaises(InputError):
            A.configure({"provider": "azure", "api_version": "bad version"})
        with self.assertRaises(InputError):   # 没有接口地址时不能用
            A.SETTINGS.__init__()
            A.configure({"provider": "azure", "model": "d", "api_key": KEY})
            A.llm_chat("x")

    def test_parse_notes(self):
        self.assertEqual(P.parse_chat("anthropic", {"content": [], "stop_reason": "max_tokens"}), ("", "length"))
        self.assertEqual(P.parse_chat("openai", {"choices": [{"message": {"content": "a"}, "finish_reason":
                                                                "content_filter"}]}), ("a", "refusal"))
        self.assertEqual(P.parse_chat("gemini", {"candidates": [{"content": {"parts": [
            {"text": "思考", "thought": True}, {"text": "答"}]}, "finishReason": "MAX_TOKENS"}]}), ("答", "length"))
        self.assertEqual(P.parse_chat("gemini", {"promptFeedback": {"blockReason": "SAFETY"}}), ("", "refusal"))
        self.assertEqual(P.parse_chat("bedrock", {"output": {"message": {"content": [{"text": "x"}]}},
                                                  "stopReason": "guardrail_intervened"}), ("x", "refusal"))
        self.assertEqual(P.parse_chat("openai", {"choices": [{"message": {"content": [
            {"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}}]}), ("ab", None))
        for pid in ("anthropic", "openai", "gemini", "bedrock"):
            with self.assertRaises(A.AssistantError):
                P.parse_chat(pid, {"unexpected": 1})
        self.setup_provider("openai")
        self.urlopen([{"choices": [{"message": {"content": "", "refusal": "no"}, "finish_reason": "stop"}]}])
        with self.assertRaisesRegex(A.AssistantError, "拒绝"):
            A.llm_chat("x")


class ImageTests(Base):
    def sent(self, pid, **kw):
        A.SETTINGS.__init__()
        self.setup_provider(pid, **kw)
        fake = FakeUrlopen([REPLY[P.PROVIDERS[pid]["kind"]]])
        with mock.patch("urllib.request.urlopen", fake):
            A.llm_chat("看图", "s", 100, images=[PNG])
        return fake.calls[0]["body"]

    def test_image_formats(self):
        b = self.sent("anthropic")
        self.assertEqual(b["messages"][0]["content"], [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG["data"]}},
            {"type": "text", "text": "看图"}])
        url = "data:image/png;base64," + PNG["data"]
        for pid in ("openai", "qwen", "zhipu", "hunyuan", "together", "siliconflow", "minimax", "ollama"):
            b = self.sent(pid, key=KEY)
            self.assertEqual(b["messages"][-1]["content"], [
                {"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": "看图"}], pid)
        b = self.sent("mistral")
        self.assertEqual(b["messages"][-1]["content"][0], {"type": "image_url", "image_url": url})   # Mistral：字符串
        b = self.sent("azure")
        self.assertEqual(b["messages"][-1]["content"][0]["image_url"], {"url": url})
        b = self.sent("gemini")
        self.assertEqual(b["contents"][0]["parts"], [
            {"inline_data": {"mime_type": "image/png", "data": PNG["data"]}}, {"text": "看图"}])
        b = self.sent("bedrock")
        self.assertEqual(b["messages"][0]["content"], [
            {"image": {"format": "png", "source": {"bytes": PNG["data"]}}}, {"text": "看图"}])

    def test_no_vision_and_bad_images(self):
        self.setup_provider("deepseek")
        self.urlopen([])
        with self.assertRaisesRegex(A.AssistantError, "不支持发送图片"):
            A.llm_chat("x", images=[PNG])
        with self.assertRaises(InputError):
            P.check_images([{"media_type": "application/pdf", "data": "x"}])
        self.assertFalse(A.images_supported())
        A.SETTINGS.__init__()
        self.setup_provider("gemini")
        self.assertTrue(A.images_supported())
        A.SETTINGS.__init__()
        self.setup_provider("anthropic", base_url="http://127.0.0.1:9")   # 自定义地址不发图片
        self.assertFalse(A.images_supported())
        A.SETTINGS.__init__()
        self.setup_provider("qwen", base_url="https://dashscope-us.aliyuncs.com/compatible-mode/v1")   # 地域地址可以
        self.assertTrue(A.images_supported())

    def test_method_ai_once_uses_provider_image_format(self):
        from spc_lab.studio import method_api
        self.setup_provider("gemini")
        fake = self.urlopen([REPLY["gemini"]])
        self.assertEqual(method_api._ai_once("系统", "用户", max_tokens=300, images=[PNG]), "OK")
        b = fake.calls[0]["body"]
        self.assertEqual(b["system_instruction"], {"parts": [{"text": "系统"}]})
        self.assertEqual(b["contents"][0]["parts"][0]["inline_data"]["mime_type"], "image/png")
        self.assertEqual(b["generationConfig"]["maxOutputTokens"], 300)


class ListModelsTests(Base):
    def test_list_urls_headers_and_parsing(self):
        canned = {
            "anthropic": {"data": [{"id": "m-b", "display_name": "B"}, {"id": "m-a", "display_name": "A"}],
                          "has_more": False},
            "gemini": {"models": [{"name": "models/m-a", "displayName": "A",
                                   "supportedGenerationMethods": ["generateContent"]},
                                  {"name": "models/emb", "supportedGenerationMethods": ["embedContent"]}]},
            "ollama": {"models": [{"name": "m-a", "model": "m-a"}]},
        }
        for pid, url in EXPECTED_LIST.items():
            with self.subTest(pid):
                A.SETTINGS.__init__()
                kind = P.PROVIDERS[pid]["kind"]
                reply = canned.get(kind, {"object": "list", "data": [{"id": "m-a", "object": "model"}]})
                fake = FakeUrlopen([reply])
                with mock.patch("urllib.request.urlopen", fake):
                    r = A.list_models({"provider": pid, "api_key": KEY})
                self.assertEqual(r["status"], "ok", r)
                self.assertEqual(r["models"][0]["id"], "m-a")
                c = fake.calls[0]
                self.assertEqual((c["method"], c["url"]), ("GET", url))
                h = c["headers"]
                if kind == "anthropic":
                    self.assertEqual((h["x-api-key"], h["anthropic-version"]), (KEY, P.ANTHROPIC_VERSION))
                elif kind == "gemini":
                    self.assertEqual(h["x-goog-api-key"], KEY)
                    self.assertEqual([m["id"] for m in r["models"]], ["m-a"])   # 只列能 generateContent 的
                elif kind == "ollama":
                    self.assertNotIn("authorization", h)
                else:
                    self.assertEqual(h["authorization"], f"Bearer {KEY}")
                self.assertNotIn(KEY, c["url"])        # 密钥只在请求头里

    def test_unsupported_and_try(self):
        for pid in ("azure", "bedrock", "perplexity"):
            r = A.list_models({"provider": pid, "api_key": KEY, "base_url": EXTRA_BASE.get(pid, "")})
            self.assertEqual(r["status"], "unsupported", pid)
            self.assertTrue(r["message"])
        fake = self.urlopen([http_error("https://qianfan.baidubce.com/v2/models", 404, {"error": {"message": "nf"}})])
        r = A.list_models({"provider": "qianfan", "api_key": KEY})
        self.assertEqual(r["status"], "unsupported")
        self.assertEqual(fake.calls[0]["url"], "https://qianfan.baidubce.com/v2/models")
        r = A.list_models({"provider": "openai"})
        self.assertEqual(r["status"], "error")                     # 没有密钥
        self.assertIn("密钥", r["message"])

    def test_uses_saved_key_and_base(self):
        self.setup_provider("custom", base_url="https://llm.example.com/v1")
        fake = self.urlopen([{"data": [{"id": "x"}]}])
        r = A.list_models({})
        self.assertEqual(r["models"], [{"id": "x", "label": "x"}])
        self.assertEqual(fake.calls[0]["url"], "https://llm.example.com/v1/models")
        self.assertEqual(fake.calls[0]["headers"]["authorization"], f"Bearer {KEY}")


class ErrorTests(Base):
    def test_error_mapping_in_plain_chinese(self):
        self.setup_provider("openai")
        cases = [(401, {"error": {"message": f"Incorrect API key provided: {KEY}"}}, "密钥无效"),
                 (429, {"error": {"message": "quota"}}, "额度不足"),
                 (404, {"error": {"message": "model not found"}}, "找不到模型"),
                 (400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.",
                                  "status": "INVALID_ARGUMENT"}}, "密钥无效"),          # Gemini 的写法
                 (403, {"message": "The security token included in the request is invalid."}, "没有权限"),  # AWS 的写法
                 (503, {}, "暂时出错")]
        for code, payload, want in cases:
            fake = self.urlopen([http_error("https://api.openai.com/v1/chat/completions", code, payload)])
            with self.assertRaises(A.AssistantError) as cm:
                A.llm_chat("x")
            msg = str(cm.exception)
            self.assertIn(want, msg, code)
            self.assertIn(f"HTTP {code}", msg)
            self.assertNotIn(KEY, msg)
            self.assertNotIn(KEY[:12], msg)
            self.assertEqual(fake.calls[0]["headers"]["authorization"], f"Bearer {KEY}")

    def test_timeout_and_network(self):
        self.setup_provider("deepseek")
        self.urlopen([urllib.error.URLError(TimeoutError("timed out"))])
        with self.assertRaisesRegex(A.AssistantError, "超时"):
            A.llm_chat("x")
        self.urlopen([TimeoutError()])
        with self.assertRaisesRegex(A.AssistantError, "超时"):
            A.llm_chat("x")
        self.urlopen([urllib.error.URLError(ConnectionRefusedError("refused"))])
        with self.assertRaisesRegex(A.AssistantError, "连不上"):
            A.llm_chat("x")

    def test_key_never_in_messages_or_status(self):
        self.setup_provider("anthropic", remember=True, allow_plaintext=True)
        A._transport = lambda url, h, b, t: (_ for _ in ()).throw(A.AssistantError(f"boom {KEY}"))
        t = A.test_connection()
        self.assertEqual(t["status"], "error")
        self.assertNotIn(KEY, json.dumps(t, ensure_ascii=False))
        A._get_transport = lambda url, h, t: (_ for _ in ()).throw(A._http_error(401, {"error": {"message": KEY}}))
        r = A.list_models({})
        self.assertNotIn(KEY, json.dumps(r, ensure_ascii=False))
        self.assertIn("密钥无效", r["message"])
        self.assertNotIn(KEY, json.dumps(A.status(), ensure_ascii=False))

    def test_connection_reports_provider_model_latency(self):
        self.setup_provider("moonshot")
        fake = self.urlopen([REPLY["openai_compat"]])
        t = A.test_connection()
        self.assertEqual(t["status"], "ok", t)
        self.assertIn("月之暗面", t["message"])
        self.assertIn("test-model", t["message"])
        self.assertIsInstance(t["latency_ms"], int)
        self.assertEqual(fake.calls[0]["url"], "https://api.moonshot.cn/v1/chat/completions")
        self.urlopen([{"something": "else"}])
        self.assertEqual(A.test_connection()["status"], "error")


class MigrationTests(Base):
    def write_old(self, data):
        f = A._settings_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data))
        A.SETTINGS.__init__()

    def test_old_openai_compatible_settings(self):
        self.write_old({"provider": "openai", "model": "m", "base_url": "https://api.deepseek.com",
                        "keys": {"openai": KEY}})
        st = A.status()
        self.assertEqual((st["provider"], st["base_url"], st["key_source"]), ("deepseek", "https://api.deepseek.com",
                                                                              "saved"))
        self.write_old({"provider": "openai", "model": "m", "base_url": "http://127.0.0.1:11434/v1",
                        "keys": {"openai": KEY}})
        st = A.status()
        self.assertEqual((st["provider"], st["base_url"]), ("custom", "http://127.0.0.1:11434/v1"))
        self.assertTrue(st["ready"])
        self.write_old({"provider": "openai", "model": "m", "base_url": "", "keys": {"openai": KEY}})
        self.assertEqual(A.status()["provider"], "openai")
        self.write_old({"provider": "anthropic", "model": "m", "base_url": "", "keys": {"anthropic": KEY}})
        st = A.status()
        self.assertEqual((st["provider"], st["key_source"], st["ready"]), ("anthropic", "saved", True))
        self.write_old({"provider": "no-longer-here", "model": "m"})
        self.assertEqual(A.status()["provider"], "anthropic")

    def test_configure_keeps_base_when_not_sent(self):
        A.configure({"provider": "qwen", "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                     "model": "m", "api_key": KEY})
        A.configure({"provider": "qwen", "model": "m2"})            # 方法页的简易表单不传接口地址
        self.assertEqual(A.status()["base_url"], "https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
        A.configure({"provider": "deepseek", "model": "m"})         # 换服务：用新服务的默认地址
        self.assertEqual(A.status()["base_url"], "https://api.deepseek.com")
        self.assertIn("/api/ai/configure", A.EXTRA_ROUTES)
        self.assertIn("/api/ai/models", A.EXTRA_ROUTES)

    def test_env_key_per_provider(self):
        with mock.patch.dict(os.environ, {"DASHSCOPE_API_KEY": KEY}):
            st = A.configure({"provider": "qwen", "model": "m"})
            self.assertEqual((st["key_source"], st["ready"]), ("env", True))
        st = A.configure({"provider": "ollama", "model": "m"})
        self.assertEqual((st["has_key"], st["ready"]), (False, True))   # 本机服务不需要密钥


class MultiuserTests(Base):
    def setUp(self):
        super().setUp()
        self.mu = mock.patch.object(resources, "multiuser", return_value=True)
        self.mu.start()

    def tearDown(self):
        self.mu.stop()
        super().tearDown()

    def test_local_services_blocked(self):
        for pid in ("ollama", "lmstudio", "vllm"):
            with self.assertRaisesRegex(InputError, "多用户"):
                A.configure({"provider": pid, "model": "m"})
            r = A.list_models({"provider": pid})
            self.assertEqual(r["status"], "error")
            self.assertIn("多用户", r["message"])
        for url in ("http://127.0.0.1:8000/v1", "https://10.0.0.5/v1", "https://localhost/v1"):
            with self.assertRaises(InputError):
                A.configure({"provider": "custom", "base_url": url})
        st = A.configure({"provider": "custom", "base_url": "https://llm.example.com/v1", "model": "m"})
        self.assertEqual(st["base_url"], "https://llm.example.com/v1")
        self.assertTrue(st["multiuser"])

    def test_saved_local_setting_is_not_used(self):
        A.SETTINGS.provider, A.SETTINGS.model = "ollama", "m"       # 例如单用户时保存的设置
        self.assertFalse(A.status()["ready"])
        self.assertIn("多用户", A.status()["blocked"])
        with self.assertRaisesRegex(InputError, "多用户"):
            A.llm_chat("x")
        with self.assertRaisesRegex(InputError, "多用户"):
            A.chat({"message": "hi"})
        self.assertEqual(A.test_connection()["status"], "error")

    def test_env_keys_ignored(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": KEY}):
            st = A.configure({"provider": "gemini", "model": "m"})
        self.assertEqual(st["key_source"], "none")


class ToolLoopTests(Base):
    def test_gemini_uses_openai_compatible_endpoint_with_safe_schema(self):
        self.setup_provider("gemini")
        calls = []

        def fake(url, headers, body, timeout):
            calls.append((url, headers, body))
            return {"choices": [{"message": {"role": "assistant", "content": "好"}, "finish_reason": "stop"}]}
        A._transport = fake
        r = A.chat({"message": "hi", "tool_groups": "all"})   # 带上全部工具组，才有 type 为列表的参数
        self.assertEqual(r["reply"], "好")
        url, headers, body = calls[0]
        self.assertEqual(url, "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
        self.assertEqual(headers, {"Authorization": f"Bearer {KEY}"})
        self.assertEqual(body["model"], "test-model")
        dumped = json.dumps(body["tools"])
        self.assertNotIn('"type": ["integer", "string"]', dumped)
        self.assertIn("anyOf", dumped)

    def test_azure_and_ollama_tool_loop(self):
        self.setup_provider("azure", api_version="2024-10-21")
        calls = []
        A._transport = lambda url, h, b, t: calls.append((url, h, b)) or {
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}
        A.chat({"message": "hi"})
        self.assertTrue(calls[0][0].startswith("https://myres.openai.azure.com/openai/deployments/test-model/"))
        self.assertEqual(calls[0][1], {"api-key": KEY})
        self.assertNotIn("model", calls[0][2])
        A.SETTINGS.__init__()
        A.CONV.reset()
        self.setup_provider("ollama", key=None)
        calls.clear()
        A.chat({"message": "hi"})
        self.assertEqual(calls[0][0], "http://localhost:11434/v1/chat/completions")
        self.assertEqual(calls[0][1], {})

    def test_bedrock_converse_tool_loop(self):
        self.setup_provider("bedrock")
        replies = [
            {"output": {"message": {"role": "assistant", "content": [
                {"text": "先看数据集。"}, {"toolUse": {"toolUseId": "tu1", "name": "list_datasets", "input": {}}}]}},
             "stopReason": "tool_use"},
            {"output": {"message": {"role": "assistant", "content": [{"text": "没有数据集。"}]}},
             "stopReason": "end_turn"}]
        calls = []

        def fake(url, headers, body, timeout):
            calls.append((url, headers, json.loads(json.dumps(body))))
            return replies.pop(0)
        A._transport = fake
        r = A.chat({"message": "有哪些数据？"})
        self.assertEqual([s["tool"] for s in r["steps"]], ["list_datasets"])
        self.assertIn("没有数据集", r["reply"])
        url, headers, body = calls[0]
        self.assertEqual(url, "https://bedrock-runtime.us-east-1.amazonaws.com/model/test-model/converse")
        self.assertEqual(headers, {"Authorization": f"Bearer {KEY}"})
        self.assertEqual(body["messages"][0], {"role": "user", "content": [{"text": "有哪些数据？"}]})
        self.assertEqual(body["toolConfig"]["toolChoice"], {"auto": {}})
        spec = body["toolConfig"]["tools"][0]["toolSpec"]
        self.assertEqual(set(spec), {"name", "description", "inputSchema"})
        self.assertIn("json", spec["inputSchema"])
        res = calls[1][2]["messages"][-1]
        self.assertEqual(res["role"], "user")
        self.assertEqual(res["content"][0]["toolResult"]["toolUseId"], "tu1")
        self.assertIn("datasets", res["content"][0]["toolResult"]["content"][0]["text"])

    def test_provider_without_tools(self):
        self.setup_provider("perplexity")
        with self.assertRaisesRegex(InputError, "不支持工具调用"):
            A.chat({"message": "hi"})
        fake = self.urlopen([REPLY["openai_compat"]])
        self.assertEqual(A.llm_chat("单轮可以"), "OK")              # 单轮功能可以用
        self.assertEqual(fake.calls[0]["url"], "https://api.perplexity.ai/chat/completions")


if __name__ == "__main__":
    unittest.main()
