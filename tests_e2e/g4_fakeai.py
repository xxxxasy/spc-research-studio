"""模拟的 AI 服务（OpenAI 兼容格式），只在 127.0.0.1 上监听，不联网、不花钱。

它不是真的大模型：回答完全由提问里的指令决定，用来测控制台这一侧——工具调用有没有真的执行、
结果和错误怎么显示、删除确认框、对话记录、用量记录。**测出来的不代表任何真实模型的效果。**

提问里可以写（可以和普通文字混在一起）：
  [[tools: [{"name": "list_datasets", "args": {}}, ...]]]   第一轮返回这些工具调用；收到工具结果后回一段文字，
                                                           里面带每个工具结果的前 400 个字（方便核对结果确实回到了模型）
  [[say: 文字]]          直接回这段文字（不调用工具）
  [[http: 500]]          返回这个 HTTP 状态码和一段英文错误
  [[garbage]]            返回 200 但内容不是 JSON
  [[noformat]]           返回 200 的 JSON，但没有 choices
  [[sleep: 3]]           先等 3 秒再回答
  [[redirect]]           302 跳到 http://localhost:同一端口/v1/redirected（主机名变了：看密钥会不会跟着过去）
  [[badargs]]            返回一个参数不是合法 JSON 的工具调用
  [[unknown]]            调用一个不存在的工具
没写指令时回“模拟模型的回答：……”。
"""
from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

import pytest

LOG: List[Dict[str, Any]] = []
PORT = [0]
MODELS = ["fake-model-a", "fake-model-b", "fake-model-中文"]


def _text_of(content: Any) -> str:
    if isinstance(content, list):
        return "".join(x.get("text", "") for x in content if isinstance(x, dict))
    return str(content or "")


def _reply(body: Dict[str, Any]) -> tuple:
    msgs = body.get("messages") or []
    last_user = max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=-1)
    q = _text_of(msgs[last_user].get("content")) if last_user >= 0 else ""
    after = msgs[last_user + 1:] if last_user >= 0 else []
    tool_msgs = [m for m in after if m.get("role") == "tool"]
    m = re.search(r"\[\[sleep:\s*([\d.]+)\]\]", q)
    if m:
        time.sleep(float(m.group(1)))
    m = re.search(r"\[\[http:\s*(\d{3})\]\]", q)
    if m and not tool_msgs:
        code = int(m.group(1))
        return code, {"error": {"message": f"Simulated upstream failure {code}", "type": "server_error"}}
    if "[[redirect]]" in q and not tool_msgs:
        return 302, {"__redirect__": f"http://localhost:{PORT[0]}/v1/redirected"}
    if "[[garbage]]" in q:
        return 200, b"<html>not json</html>"
    if "[[noformat]]" in q:
        return 200, {"id": "x", "object": "chat.completion"}
    usage = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}

    def done(text):
        return 200, {"id": "fake", "object": "chat.completion", "created": 0, "model": body.get("model"),
                     "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
                     "usage": usage}

    def calls(tcs):
        return 200, {"id": "fake", "object": "chat.completion", "created": 0, "model": body.get("model"),
                     "choices": [{"index": 0, "finish_reason": "tool_calls",
                                  "message": {"role": "assistant", "content": "", "tool_calls": tcs}}], "usage": usage}

    if tool_msgs:
        parts = [f"模拟模型：收到 {len(tool_msgs)} 个工具结果。"]
        for i, t in enumerate(tool_msgs, 1):
            parts.append(f"结果{i}：{_text_of(t.get('content'))[:400]}")
        return done("\n".join(parts))
    if body.get("tool_choice") == "none":
        return done("模拟模型：这一轮不让调用工具。")
    if "[[badargs]]" in q:
        return calls([{"id": "c1", "type": "function", "function": {"name": "list_datasets", "arguments": "{not json"}}])
    if "[[unknown]]" in q:
        return calls([{"id": "c1", "type": "function", "function": {"name": "drop_all_tables", "arguments": "{}"}}])
    m = re.search(r"\[\[tools:\s*(\[.*?\])\s*\]\]", q, re.S)
    if m:
        try:
            spec = json.loads(m.group(1))
        except ValueError:
            return done("模拟模型：测试脚本写的工具指令不是合法 JSON")
        return calls([{"id": f"call_{i}", "type": "function",
                       "function": {"name": s["name"], "arguments": json.dumps(s.get("args", {}), ensure_ascii=False)}}
                      for i, s in enumerate(spec)])
    m = re.search(r"\[\[say:\s*(.*?)\]\]", q, re.S)
    if m:
        return done(m.group(1))
    return done("模拟模型的回答：我看到了你的问题。")


class _H(BaseHTTPRequestHandler):
    def _send(self, code: int, obj: Any) -> None:
        if isinstance(obj, dict) and "__redirect__" in obj:
            self.send_response(code)
            self.send_header("Location", obj["__redirect__"])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json" if not isinstance(obj, bytes) else "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        LOG.append({"method": "GET", "path": self.path, "auth": self.headers.get("Authorization", ""),
                    "host": self.headers.get("Host", ""), "time": time.time()})
        if self.path.rstrip("/").endswith("/models"):
            self._send(200, {"object": "list", "data": [{"id": m, "object": "model"} for m in MODELS]})
        else:
            self._send(404, {"error": {"message": "not found"}})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        LOG.append({"method": "POST", "path": self.path, "auth": self.headers.get("Authorization", ""), "body": body,
                    "time": time.time()})
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": "not found"}})
            return
        code, obj = _reply(body)
        self._send(code, obj)

    def log_message(self, *a):
        pass


class FakeAI:
    def __init__(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self.port = self.srv.server_port
        PORT[0] = self.port
        self.base = f"http://127.0.0.1:{self.port}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def log(self):
        return LOG

    def chats(self):
        return [x for x in LOG if x["method"] == "POST" and x["path"].endswith("/chat/completions")]

    def stop(self):
        self.srv.shutdown()


@pytest.fixture(scope="session")
def fakeai():
    f = FakeAI()
    yield f
    f.stop()
