"""模拟的 Claude 服务（Anthropic Messages 和 Bedrock Converse 两种格式），会像新的 Claude 模型那样核对 thinking 块。

不是真的模型，只模拟接口这一侧的规则，用来测控制台的对话循环：
- 每个回答的第一块是 thinking 块（文字为空，和默认的 display: "omitted" 一样），签名记下产生它时的
  system、tools（按名字排序的集合）和它前面的全部消息。
- 下一次请求里带回的每个 thinking 块都重新核对：system、tools 或它前面的消息有一点不同，就返回和真实服务
  一样的 400（“Invalid `signature` in `thinking` block. The block is bound to a different conversation…”）。
  thinking 块本身不算在前缀里（真实服务允许从前面或后面整段去掉 thinking 块）；cache_control 标记不算。
- 新模型不接受的参数（temperature、top_p、top_k、thinking 的 budget_tokens / enabled / disabled、
  强制 tool_choice any / tool）也返回 400。
- 带工具调用的回答之后，下一条消息必须给出对应的工具结果，否则 400。

回答由这一问（最后一条文字消息）里的指令决定：
  [[script: [[{"name": ..., "args": {...}}, ...], [...], ...]]]   第 1、2…轮依次调用这些工具，之后回一段文字
  [[say: 文字]]                                                    直接回答
  [[sleep: 秒]]                                                    第 1 轮先等这么久再回答
没有指令时按默认剧本：第 1 轮 load_tool_group(["method"])，第 2 轮 list_custom_methods，第 3 轮回答
（和真实模型在首页回答“这个控制台能帮我做哪些研究？”时的做法相似：先加载工具组，再用组里的工具）。
到了每问的上限（请求里 tool_choice 为 none）时不再调用工具，直接回答。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple

BIND_MSG = ("messages.{i}.content.{j}: Invalid `signature` in `thinking` block. The block is bound to a different "
            "conversation. Remove the block, or set `thinking.block_binding.prefix_mismatch_behavior` to \"drop_block\". "
            "That setting requires the `thinking-binding-controls-2026-08-01` value in the `anthropic-beta` header.")

CONT_PREFIX = "（控制台自动附加"   # 回答写到长度上限后控制台追加的说明的开头

DEFAULT_SCRIPT = [[{"name": "load_tool_group", "args": {"groups": ["method"]}}],
                  [{"name": "list_custom_methods", "args": {}}]]


class FakeHTTPError(Exception):
    def __init__(self, code: int, body: Dict[str, Any]):
        super().__init__(json.dumps(body, ensure_ascii=False))
        self.code, self.body = code, body


def _err(msg: str, code: int = 400) -> FakeHTTPError:
    return FakeHTTPError(code, {"type": "error", "error": {"type": "invalid_request_error", "message": msg}})


def _strip(v: Any) -> Any:
    """去掉 cache_control 和 thinking 块；纯文字内容统一成一个 text 块。"""
    if isinstance(v, dict):
        return {k: _strip(x) for k, x in v.items() if k not in ("cache_control", "cachePoint")}
    if isinstance(v, list):
        return [_strip(x) for x in v if not _is_thinking(x) and not (isinstance(x, dict) and "cachePoint" in x)]
    return v


def _is_thinking(b: Any) -> bool:
    return isinstance(b, dict) and (b.get("type") in ("thinking", "redacted_thinking") or "reasoningContent" in b)


def _norm_msg(m: Dict[str, Any]) -> Dict[str, Any]:
    c = m.get("content")
    if isinstance(c, str):
        c = [{"type": "text", "text": c}]
    return {"role": m.get("role"), "content": _strip(c)}


def _tools_key(tools: Any) -> List[Any]:
    out = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        if "toolSpec" in t:
            t = t["toolSpec"]
        elif "cachePoint" in t:
            continue
        out.append(_strip(t))
    return sorted(out, key=lambda t: str(t.get("name")))


def _system_key(system: Any) -> str:
    if isinstance(system, list):
        return "".join(str(b.get("text", "")) for b in system if isinstance(b, dict) and "cachePoint" not in b)
    return str(system or "")


def _sig(system: Any, tools: Any, prefix: List[Dict[str, Any]], partial: List[Any]) -> str:
    blob = json.dumps({"system": _system_key(system), "tools": _tools_key(tools),
                       "messages": [_norm_msg(m) for m in prefix], "partial": _strip(partial)},
                      ensure_ascii=False, sort_keys=True)
    return "fake-sig:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def check_bindings(system: Any, tools: Any, messages: List[Dict[str, Any]]) -> None:
    for i, m in enumerate(messages):
        c = m.get("content")
        if m.get("role") != "assistant" or not isinstance(c, list):
            continue
        for j, b in enumerate(c):
            if not _is_thinking(b):
                continue
            sig = b.get("signature") if "reasoningContent" not in b else \
                ((b["reasoningContent"].get("reasoningText") or {}).get("signature"))
            if sig != _sig(system, tools, messages[:i], c[:j]):
                raise _err(BIND_MSG.format(i=i, j=j))


def _check_params(body: Dict[str, Any]) -> None:
    for k in ("temperature", "top_p", "top_k"):
        if k in body or k in (body.get("inferenceConfig") or {}):
            raise _err(f"`{k}` is deprecated for this model.")
    th = body.get("thinking")
    if isinstance(th, dict) and (th.get("type") in ("enabled", "disabled") or "budget_tokens" in th):
        raise _err("thinking.type: only \"adaptive\" is supported for this model.")
    tc = body.get("tool_choice")
    if isinstance(tc, dict) and tc.get("type") in ("any", "tool"):
        raise _err("tool_choice: forcing tool use is not supported for this model; use \"auto\".")
    if body.get("messages") and isinstance(body["messages"][-1], dict) and body["messages"][-1].get("role") == "assistant":
        raise _err("This model does not support assistant message prefill.")


def _check_tool_results(messages: List[Dict[str, Any]], bedrock: bool) -> None:
    for i, m in enumerate(messages):
        c = m.get("content")
        if m.get("role") != "assistant" or not isinstance(c, list):
            continue
        ids = [((b.get("toolUse") or {}).get("toolUseId") if bedrock else b.get("id")) for b in c
               if isinstance(b, dict) and (("toolUse" in b) if bedrock else b.get("type") == "tool_use")]
        if not ids:
            continue
        nxt = messages[i + 1] if i + 1 < len(messages) else None
        got = set()
        if nxt and isinstance(nxt.get("content"), list):
            for b in nxt["content"]:
                if isinstance(b, dict):
                    got.add((b.get("toolResult") or {}).get("toolUseId") if bedrock else b.get("tool_use_id"))
        if not set(ids) <= got:
            raise _err(f"messages.{i}: `tool_use` ids were found without `tool_result` blocks immediately after")


def _text_of(c: Any) -> str:
    if isinstance(c, str):
        return c
    return "".join(str(b.get("text", "")) for b in c or [] if isinstance(b, dict)
                   and (b.get("type") == "text" or ("text" in b and "type" not in b)))


def _plan(messages: List[Dict[str, Any]], bedrock: bool) -> Tuple[str, int, List[List[Dict[str, Any]]], Optional[str]]:
    """(这一问的文字, 这一问已经过了几轮, 剧本, 直接回答的文字)"""
    q_at = -1
    for i, m in enumerate(messages):
        if m.get("role") != "user":
            continue
        c = m.get("content")
        has_result = isinstance(c, list) and any(isinstance(b, dict) and (b.get("type") == "tool_result" or "toolResult" in b) for b in c)
        if _text_of(c).startswith(CONT_PREFIX):
            continue     # 控制台追加的“请接着写”：不算新的一问
        if not has_result:
            q_at = i
    q = _text_of(messages[q_at].get("content")) if q_at >= 0 else ""
    rnd = sum(1 for m in messages[q_at + 1:] if m.get("role") == "assistant")
    say = re.search(r"\[\[say:\s*(.*?)\]\]", q, re.S)
    if say:
        return q, rnd, [], say.group(1).strip()
    sc = re.search(r"\[\[script:\s*(\[.*\])\s*\]\]", q, re.S)
    script = json.loads(sc.group(1)) if sc else DEFAULT_SCRIPT
    lp = re.search(r"\[\[loop:\s*(\d+)\]\]", q)
    if lp:   # [[loop: N]]：连着 N 轮各调用一次 help_search（参数各不相同），测每问的上限
        script = [[{"name": "help_search", "args": {"query": f"q{i}"}}] for i in range(int(lp.group(1)))]
    return q, rnd, script, None


class FakeClaude:
    """call(body) 返回 Messages 格式的回答，出错抛 FakeHTTPError。converse(body) 是 Bedrock Converse 格式。"""

    def __init__(self, check: bool = True):
        self.check = check   # False：不核对 thinking 绑定（只用来量旧版本每次请求的大小）
        self.requests: List[Dict[str, Any]] = []
        self.errors: List[str] = []
        self.n = 0

    def _answer(self, body: Dict[str, Any], bedrock: bool) -> Tuple[List[Dict[str, Any]], bool]:
        msgs = body.get("messages") or []
        q, rnd, script, say = _plan(msgs, bedrock)
        m = re.search(r"\[\[sleep:\s*([\d.]+)\]\]", q)
        if m and rnd == 0:
            time.sleep(float(m.group(1)))   # 慢一点回答（网页上测“停止”）
        no_tools = (not bedrock and isinstance(body.get("tool_choice"), dict) and body["tool_choice"].get("type") == "none")
        names = {(t.get("toolSpec") or t).get("name") for t in ((body.get("toolConfig") or {}).get("tools") if bedrock else body.get("tools")) or []
                 if isinstance(t, dict)}
        calls = [] if (say is not None or no_tools or rnd >= len(script)) else script[rnd]
        calls = [c for c in calls if c.get("name") in names] if calls else []
        if not calls:
            text = say if say is not None else f"模拟 Claude 的回答（第 {rnd + 1} 轮，问题：{q[:40]}）"
            return [{"type": "text", "text": text}], False
        out = [{"type": "text", "text": f"第 {rnd + 1} 轮：调用 {', '.join(c['name'] for c in calls)}"}]
        for c in calls:
            self.n += 1
            out.append({"type": "tool_use", "id": f"toolu_fake{self.n}", "name": c["name"], "input": c.get("args") or {}})
        return out, True

    def call(self, body: Dict[str, Any]) -> Dict[str, Any]:
        body = copy.deepcopy(body)
        self.requests.append(body)
        try:
            _check_params(body)
            msgs = body.get("messages") or []
            _check_tool_results(msgs, False)
            if self.check:
                check_bindings(body.get("system"), body.get("tools"), msgs)
        except FakeHTTPError as e:
            self.errors.append(e.body["error"]["message"])
            raise
        content, tool = self._answer(body, False)
        sig = _sig(body.get("system"), body.get("tools"), body.get("messages") or [], [])
        stop = "tool_use" if tool else "end_turn"
        # [[cut: N]]：这一问的前 N 次回答写到一半就到长度上限（stop_reason=max_tokens），看控制台会不会接着写
        msgs = body.get("messages") or []
        q, _, _, _ = _plan(msgs, False)
        m = re.search(r"\[\[cut:\s*(\d+)\]\]", q)
        done = sum(1 for x in msgs if x.get("role") == "user" and _text_of(x.get("content")).startswith(CONT_PREFIX))
        if m and done < int(m.group(1)):
            content = [{"type": "text", "text": f"长回答第 {done + 1} 段，"},
                       {"type": "tool_use", "id": f"toolu_cut{len(self.requests)}", "name": "help_search", "input": {"query": "写到一半"}}]
            stop = "max_tokens"
        return {"id": f"msg_fake{len(self.requests)}", "type": "message", "role": "assistant", "model": body.get("model"),
                "content": [{"type": "thinking", "thinking": "", "signature": sig}] + content,
                "stop_reason": stop,
                "usage": {"input_tokens": 100, "output_tokens": 20}}

    def converse(self, body: Dict[str, Any]) -> Dict[str, Any]:
        body = copy.deepcopy(body)
        self.requests.append(body)
        tools = (body.get("toolConfig") or {}).get("tools")
        try:
            _check_params(body)
            msgs = body.get("messages") or []
            _check_tool_results(msgs, True)
            check_bindings(body.get("system"), tools, msgs)
        except FakeHTTPError as e:
            self.errors.append(e.body["error"]["message"])
            raise
        content, tool = self._answer(body, True)
        sig = _sig(body.get("system"), tools, body.get("messages") or [], [])
        conv = [{"reasoningContent": {"reasoningText": {"text": "", "signature": sig}}}]
        for b in content:
            if b["type"] == "text":
                conv.append({"text": b["text"]})
            else:
                conv.append({"toolUse": {"toolUseId": b["id"], "name": b["name"], "input": b["input"]}})
        return {"output": {"message": {"role": "assistant", "content": conv}},
                "stopReason": "tool_use" if tool else "end_turn", "usage": {"inputTokens": 100, "outputTokens": 20}}


def to_sse(msg: Dict[str, Any]) -> bytes:
    """把一条回答写成 Claude 的流式事件（控制台发 stream: true 时模拟服务这样回；格式见官方流式说明）。"""
    evs: List[Dict[str, Any]] = [{"type": "message_start", "message": {
        **{k: v for k, v in msg.items() if k not in ("content", "stop_reason", "stop_sequence", "usage")},
        "content": [], "stop_reason": None, "usage": {"input_tokens": (msg.get("usage") or {}).get("input_tokens", 0), "output_tokens": 1}}}]
    for i, b in enumerate(msg.get("content") or []):
        t = b.get("type")
        if t == "text":
            evs.append({"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
            txt = b.get("text") or ""
            for j in range(0, max(len(txt), 1), 20):
                evs.append({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": txt[j:j + 20]}})
        elif t == "thinking":
            evs.append({"type": "content_block_start", "index": i, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
            evs.append({"type": "content_block_delta", "index": i, "delta": {"type": "thinking_delta", "thinking": b.get("thinking") or ""}})
            evs.append({"type": "content_block_delta", "index": i, "delta": {"type": "signature_delta", "signature": b.get("signature") or ""}})
        elif t == "tool_use":
            evs.append({"type": "content_block_start", "index": i, "content_block": {"type": "tool_use", "id": b.get("id"), "name": b.get("name"), "input": {}}})
            raw = json.dumps(b.get("input") or {}, ensure_ascii=False)
            evs.append({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": ""}})
            for j in range(0, len(raw), 15):
                evs.append({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": raw[j:j + 15]}})
        else:
            continue
        evs.append({"type": "content_block_stop", "index": i})
        evs.append({"type": "ping"})
    evs.append({"type": "message_delta", "delta": {"stop_reason": msg.get("stop_reason"), "stop_sequence": None},
                "usage": {"output_tokens": (msg.get("usage") or {}).get("output_tokens", 1)}})
    evs.append({"type": "message_stop"})
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in evs).encode("utf-8")

