"""模拟的 Claude 服务（Anthropic Messages 格式），只在 127.0.0.1 上监听，不联网、不花钱。

核对规则和回答剧本在 spc-lab/tests/claude_binding_fake.py：像新的 Claude 模型一样，每次请求都核对带回的 thinking 块
是否绑定在同样的系统提示、工具和前面的消息上，不一致就返回真实服务的那个 400。**测出来的不代表任何真实模型的效果。**
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "spc-lab" / "tests"))
from claude_binding_fake import FakeClaude, FakeHTTPError  # noqa: E402


class ClaudeServer:
    def __init__(self):
        self.fake = FakeClaude()
        fake = self.fake

        class H(BaseHTTPRequestHandler):
            def _send(self, code, obj):
                b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    body = {}
                if not self.path.rstrip("/").endswith("/v1/messages"):
                    self._send(404, {"type": "error", "error": {"type": "not_found_error", "message": "not found"}})
                    return
                try:
                    self._send(200, fake.call(body))
                except FakeHTTPError as e:
                    self._send(e.code, e.body)

            def do_GET(self):
                if self.path.rstrip("/").endswith("/v1/models"):
                    self._send(200, {"data": [{"id": "claude-opus-5-6", "display_name": "Claude Opus 5.6"}], "has_more": False})
                else:
                    self._send(404, {"error": {"message": "not found"}})

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()


@pytest.fixture(scope="module")
def claude():
    s = ClaudeServer()
    yield s
    s.stop()
