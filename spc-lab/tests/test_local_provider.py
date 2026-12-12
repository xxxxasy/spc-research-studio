"""用本机假服务验证 OpenAI 兼容适配器（真实 openai SDK → HTTP → 解析）。"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

try:
    import openai  # noqa: F401
    HAVE_OPENAI = True
except ImportError:
    HAVE_OPENAI = False

from spc_lab.llm import ChatMessage, LLMRequest, LLMRouter

RECEIVED = []


class FakeOllama(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        RECEIVED.append({"path": self.path, "body": body})
        reply = {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                 "choices": [{"index": 0, "finish_reason": "stop",
                              "message": {"role": "assistant", "content": '{"ok": true}'}}],
                 "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@unittest.skipUnless(HAVE_OPENAI, "需要 openai SDK（research 环境）")
class LocalProviderTests(unittest.TestCase):
    def test_request_shape_and_parsing(self):
        srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}/v1"
            prov = {"type": "openai_compatible", "api_key_env": "", "base_url": base,
                    "max_tokens_field": "max_tokens", "json_mode": True, "timeout_s": 30, "max_retries": 0,
                    "extra_body": {"options": {"num_ctx": 16384}}}
            cfg = {"schema": "spc-lab-models/1",
                   "providers": {"a": {**prov, "family": "A"}, "b": {**prov, "family": "B"}},
                   "models": {"A": {"provider": "a", "model": "model-a"}, "B": {"provider": "b", "model": "model-b"}},
                   "roles": {"drafter": ["A"], "reviewer": ["B"]}, "separation": [["drafter", "reviewer"]]}
            r = LLMRouter(cfg)
            resp = r.chat("reviewer", LLMRequest(messages=[ChatMessage("user", "hi")], system="sys", max_tokens=99))
            self.assertEqual(resp.text, '{"ok": true}')
            self.assertEqual((resp.usage.input_tokens, resp.usage.output_tokens), (12, 3))
            body = RECEIVED[-1]["body"]
            self.assertEqual(RECEIVED[-1]["path"], "/v1/chat/completions")
            self.assertEqual(body["model"], "model-b")
            self.assertEqual(body["max_tokens"], 99)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertEqual(body["options"], {"num_ctx": 16384})
            self.assertEqual(body["messages"][0], {"role": "system", "content": "sys"})
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
