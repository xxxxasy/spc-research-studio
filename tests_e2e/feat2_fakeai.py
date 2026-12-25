"""feat2-ai 用的模拟 AI 服务（OpenAI 兼容格式），只在 127.0.0.1 上监听，不联网、不花钱。

和 g4_fakeai.py 不同，这个“模型”会**一步一个功能地走完整条流程**（最费请求次数的情形）：
加载工具组 → 因果模板 → 造评价用的数据（带故障）→ 造参考数据（无故障）→ 数据体检 → 网络模板 → 控制图库 →
统一校准并比较（样本外参考数据、块长、慢漂移补偿、边际排序）→ 解释报警 → 报告草稿 → 作答。
每一步的参数只从对话里前面的功能结果文字里取（数据集 id 用正则找），像真模型读结果一样。
**它不是真的大模型，测出来的只是控制台这一侧（工具真的执行、步骤列表、停止、用量），不代表任何真实模型的效果。**

提问里写 [[flow]] 开始这条流程（从这条提问之后的功能结果数起）；[[pause: 2]] 每次回答前先等 2 秒（测“停止”）。
不让调用功能（tool_choice = none，控制台到了每问上限）时回一段进度说明。
每次回答报 usage：输入 120、输出 30 token。
"""
from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

import pytest

VARS = ["x1", "x2", "x3", "x4"]
USAGE = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}


def _text(content: Any) -> str:
    if isinstance(content, list):
        return "".join(x.get("text", "") for x in content if isinstance(x, dict))
    return str(content or "")


def ds_id(text: str):
    m = re.search(r'"dataset": \{"id": "(d\d+)"', text)
    return m.group(1) if m else None


def _interp(text: str):
    try:
        return json.loads(text).get("interpretation")
    except ValueError:
        m = re.search(r'"headline": "([^"]*)"', text)
        return {"headline": m.group(1)} if m else None


def _chain(r):
    return next(t for t in json.loads(r[1])["templates"] if t["key"] == "chain")["text"]


FLOW = [
    ("load_tool_group", lambda r, a: {"groups": ["data", "causal", "nn", "sim", "explain", "export"]}),
    ("causal_templates", lambda r, a: {}),
    ("causal_simulate", lambda r, a: {"text": _chain(r), "fault": {"root": "x2", "type": "mean_shift", "delta": 2, "tau": 300},
                                      "n": 500, "seed": 3, "name": "E2E-feat2-链式评价"}),
    ("causal_simulate", lambda r, a: {"text": _chain(r), "n": 400, "seed": 11, "name": "E2E-feat2-链式参考"}),
    ("data_health_check", lambda r, a: {"dataset": ds_id(r[2]), "columns": VARS, "label_col": "fault"}),
    ("nn_templates", lambda r, a: {"p": 4}),
    ("list_chart_methods", lambda r, a: {"family": "multivariate"}),
    ("compare_charts", lambda r, a: {
        "mode": "labeled", "dataset": ds_id(r[2]), "columns": VARS, "label": "fault", "cause_column": "root_cause",
        "phase1": 200, "charts": [{"type": "library", "method": "hotelling_t2"},
                                  {"type": "library", "method": "mewma", "params": {"lam": 0.2}}],
        "target_arl0": 200, "calibration": "reference", "reference": {"datasets": [ds_id(r[3])], "standardize": "own"},
        "block": 5, "n_cal": 400, "drift": {"columns": ["x1"], "time_constant": 200, "guard": 30, "clip": 3},
        "loc_method": "marginal"}),
    ("explain_alarm", lambda r, a: {"dataset": ds_id(r[2]), "columns": VARS, "ref_rows": 200}),
    ("report_draft", lambda r, a: {"items": [
        {"title": "多图对比", "interpretation": _interp(r[7]), "tool": "compare_charts", "input": a[7]},
        {"title": "可解释报警", "interpretation": _interp(r[8]), "tool": "explain_alarm", "input": a[8]}]}),
]
TITLES = ["加载工具组", "因果模板", "因果模拟", "因果模拟", "数据体检", "网络模板", "查看控制图库", "多图对比", "可解释报警", "报告草稿"]


def _reply(body: Dict[str, Any]):
    msgs = body.get("messages") or []
    starts = [i for i, m in enumerate(msgs) if m.get("role") == "user" and "[[flow" in _text(m.get("content"))]

    def done(text):
        return {"id": "fake", "object": "chat.completion", "created": 0, "model": body.get("model"),
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
                "usage": dict(USAGE)}

    if not starts:
        return done("模拟模型：这一问没有 [[flow]]。")
    i0 = starts[-1]
    q = _text(msgs[i0].get("content"))
    m = re.search(r"\[\[pause:\s*([\d.]+)\]\]", q)
    if m:
        time.sleep(float(m.group(1)))
    after = msgs[i0 + 1:]
    results = [_text(x.get("content")) for x in after if x.get("role") == "tool"]
    inputs = []
    for x in after:
        for tc in ((x.get("tool_calls") or []) if x.get("role") == "assistant" else []):
            try:
                inputs.append(json.loads((tc.get("function") or {}).get("arguments") or "{}"))
            except ValueError:
                inputs.append({})
    if body.get("tool_choice") == "none":
        return done(f"模拟模型：到上限了，已完成 {len(results)} 步。")
    k = len(results)
    if k >= len(FLOW):
        return done("模拟模型：流程做完了，报告草稿见最后一步。")
    name, fn = FLOW[k]
    args = fn(results, inputs)
    return {"id": "fake", "object": "chat.completion", "created": 0, "model": body.get("model"),
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": f"call_{k}", "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}}],
            "usage": dict(USAGE)}


LOG: List[Dict[str, Any]] = []


class _H(BaseHTTPRequestHandler):
    def _send(self, code: int, obj: Any) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._send(200, {"object": "list", "data": [{"id": "fake-flow-model", "object": "model"}]})
        else:
            self._send(404, {"error": {"message": "not found"}})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            body = {}
        LOG.append({"path": self.path, "body": body, "time": time.time()})
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": "not found"}})
            return
        try:
            self._send(200, _reply(body))
        except Exception as e:   # noqa: BLE001 —— 脚本自己出错时返回 500，用例里能看到原因
            self._send(500, {"error": {"message": f"fake flow script error: {e!r}"}})

    def log_message(self, *a):
        pass


class FlowAI:
    def __init__(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self.base = f"http://127.0.0.1:{self.srv.server_port}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def chats(self):
        return [x for x in LOG if x["path"].endswith("/chat/completions")]

    def stop(self):
        self.srv.shutdown()


@pytest.fixture(scope="session")
def flowai():
    f = FlowAI()
    yield f
    f.stop()
