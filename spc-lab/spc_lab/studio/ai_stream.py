"""接 Claude 时的流式读取、回答长度上限和“写不完接着写”的共用小件（assistant.py 调用）。

为什么要流式：以前一次回答最多 16000 token、不流式地等整段回答，超过 180 秒没收到任何字节就当作超时。
模型想得久、写得长时两头都会断。Claude 官方文档的做法是回答长度上限给足（Agent 类用途从 64000 起），
并且长请求用流式读取（https://platform.claude.com/docs/en/build-with-claude/streaming）：服务方边写边发，
中间还有 ping 事件，读的一方只要求“隔多久必须收到一点东西”，不再限制整段回答的总时长。

这里做三件事：
1. parse_sse：把流式事件（message_start、content_block_start / delta / stop、message_delta、message_stop、
   ping、error）拼回和不流式时一样的 Message 字典（content、stop_reason、stop_details、usage），后面的代码不用改。
   没写完就断的块（content_block_stop 带 incomplete、没收到 content_block_stop、工具参数拼不成 JSON、
   没有签名的 thinking 块）不放进 content，另记在 incomplete 里。
2. max_output：每个模型一次回答最多能写多少 token（官方模型列表的 Max output；官方接口上另用 Models API
   查，拿不到时用下面的表）；实际用 min(模型上限, DEFAULT_MAX_TOKENS)。
3. 出错时的识别：max_tokens 超过模型上限的 400（从服务的原话里取出允许的最大值重发一次）、
   服务不认识“接着写”（Resumable Messages，beta）字段的 400。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, Iterable, List, Optional

# Agent 类用途的起点（官方“成本优化”说明：max_tokens 是兜底，不是调节用量的旋钮；从 64000 起，
# 更大的回答流式读取）。直连对比测试里也用 64000。
DEFAULT_MAX_TOKENS = 64000
# 流式读取：隔这么久一个字节都没收到就当作断线（服务方在想的时候也会定时发 ping）
STREAM_IDLE_SECONDS = 300
# 整段回答最长等这么久（服务方自己的上限约 60 分钟）
STREAM_TOTAL_SECONDS = 60 * 60
# 不流式的请求（OpenAI 兼容接口、Bedrock）一次最多等这么久
NONSTREAM_TIMEOUT = 600
# 流式回答最多读这么多字节（事件的包装比正文多好几倍）
MAX_STREAM_BYTES = 48 * 1024 * 1024

# Resumable Messages（beta）：回答到长度上限、服务方超时时，服务方给一个接续令牌，带着已写完的块再发一次就接着写
# （https://platform.claude.com/docs/en/build-with-claude/resumption）。
RESUME_BETA = "resumption-2026-10-08"
RESUME_STOPS = ("max_tokens", "server_timeout", "pause_turn")
MAX_RESUMES = 4                # 一次回答最多接着写几次
MAX_CONTINUES = 3              # 服务方不给令牌时，最多用“请接着写”的消息接几次

# 官方模型列表的 Max output（https://platform.claude.com/docs/en/about-claude/models/overview）。
# 按模型名里的片段从上往下匹配，第一条匹配的为准；都不匹配时用 UNKNOWN_MAX。
_MAX_OUT = [
    (r"claude-3-haiku", 4096),
    (r"claude-3-5|claude-3\.5", 8192),
    (r"claude-3-7|claude-3\.7", 64000),
    (r"claude-3-opus|claude-3-sonnet", 4096),
    (r"opus-4-1|opus-4\.1|opus-4-2025|opus-4@|opus-4$|opus-4-0|claude-4-opus", 32000),
    (r"opus-4-5|opus-4\.5", 64000),
    (r"sonnet-4-5|sonnet-4\.5|sonnet-4-2025|sonnet-4@|sonnet-4$|sonnet-4-0|claude-4-sonnet", 64000),
    (r"haiku-4-5|haiku-4\.5", 64000),
    (r"opus-4-[6-9]|opus-4\.[6-9]|sonnet-4-[6-9]|sonnet-4\.[6-9]", 128000),
    (r"(opus|sonnet|haiku|fable|mythos)-[5-9]", 128000),
]
UNKNOWN_MAX = 32000     # 不认识的模型（兼容接口上的其他模型等）：先用这个，服务说太大时按它的原话改小

_LEARNED: Dict[str, int] = {}     # 这次运行里从服务的原话或 Models API 知道的上限：{接口|模型: 上限}


def _table_max(model: str) -> Optional[int]:
    m = str(model or "").lower()
    for pat, n in _MAX_OUT:
        if re.search(pat, m):
            return n
    return None


def learned_key(endpoint: str, model: str) -> str:
    return f"{endpoint}|{model}"


def learn(endpoint: str, model: str, n: int) -> None:
    if isinstance(n, int) and n > 0:
        _LEARNED[learned_key(endpoint, model)] = n


def model_max(endpoint: str, model: str) -> int:
    """这个模型一次回答最多能写多少 token（已知的上限；不知道时用 UNKNOWN_MAX）。"""
    got = _LEARNED.get(learned_key(endpoint, model))
    if got:
        return got
    return _table_max(model) or UNKNOWN_MAX


def max_output(endpoint: str, model: str) -> int:
    """这次请求填的 max_tokens：min(模型上限, DEFAULT_MAX_TOKENS)。"""
    return max(1024, min(model_max(endpoint, model), DEFAULT_MAX_TOKENS))


def known(endpoint: str, model: str) -> bool:
    return learned_key(endpoint, model) in _LEARNED or _table_max(model) is not None


_TOO_BIG = [re.compile(r"max_tokens[^0-9]{0,40}?(\d{3,7})\s*>\s*(\d{3,7})", re.I),
            re.compile(r"max[_ ]tokens.{0,120}?(?:maximum|max|at most|up to|less than or equal to|<=)\D{0,30}(\d{3,7})", re.I),
            re.compile(r"(?:maximum|max)[^0-9]{0,40}?output[^0-9]{0,40}?(\d{3,7})", re.I)]


def allowed_max_from_error(text: str, sent: int) -> Optional[int]:
    """服务说 max_tokens 太大时，从它的原话里取出允许的最大值（取不到、或不比发出去的小时返回 None）。"""
    t = str(text or "")
    if not re.search(r"max[_ ]?tokens|max_output|output tokens|maxTokens", t, re.I):
        return None
    for rx in _TOO_BIG:
        m = rx.search(t)
        if not m:
            continue
        n = int(m.group(m.lastindex))
        if 256 <= n < sent:
            return n
    return None


def resumption_unsupported(text: str) -> bool:
    """服务不认识接续字段或这个 beta（兼容接口、较旧的网关等）。"""
    t = str(text or "").lower()
    return "resumption" in t or RESUME_BETA in t or ("anthropic-beta" in t and "resum" in t)


# ---------------------------------------------------------------------- 流式事件
class StreamError(Exception):
    """流里收到 error 事件（例如 overloaded_error）。code 是不流式时对应的 HTTP 状态码。"""

    def __init__(self, code: int, detail: Any):
        super().__init__(str(detail))
        self.code = code
        self.detail = detail


_ERROR_CODES = {"overloaded_error": 529, "api_error": 500, "rate_limit_error": 429, "invalid_request_error": 400,
                "authentication_error": 401, "permission_error": 403, "not_found_error": 404,
                "request_too_large": 413, "timeout_error": 504}


def _sse_events(lines: Iterable[bytes]) -> Iterable[Dict[str, Any]]:
    """按 SSE 格式把一行行字节拼成事件（只用 data 字段；event 行的名字 data 里的 type 也有）。"""
    data: List[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line == "":
            if data:
                payload = "\n".join(data)
                data = []
                try:
                    ev = json.loads(payload)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    yield ev
            continue
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
    if data:
        try:
            ev = json.loads("\n".join(data))
            if isinstance(ev, dict):
                yield ev
        except ValueError:
            pass


class _Reader:
    """一行行读流；累计字节数、总时长，并在用户点“停止”时马上停下。"""

    def __init__(self, r, cancelled=None, total_s: float = STREAM_TOTAL_SECONDS, max_bytes: int = MAX_STREAM_BYTES):
        self.r = r
        self.cancelled = cancelled
        self.t0 = time.monotonic()
        self.total_s = total_s
        self.max_bytes = max_bytes
        self.n = 0
        self.stopped = False

    def __iter__(self):
        while True:
            if self.cancelled is not None and self.cancelled():
                self.stopped = True
                return
            line = self.r.readline()
            if not line:
                return
            self.n += len(line)
            if self.n > self.max_bytes:
                raise ValueError(f"AI 服务返回的内容太大（超过 {self.max_bytes // 1024 // 1024} MB），已停止读取")
            if time.monotonic() - self.t0 > self.total_s:
                raise TimeoutError("stream total")
            yield line


def parse_sse(lines: Iterable[bytes]) -> Dict[str, Any]:
    """把 Claude 的流式事件拼回一条 Message。返回的字典另有 incomplete（没写完的块，只供显示和判断）
    和 stream_ended（收到了 message_stop）。"""
    msg: Dict[str, Any] = {"type": "message", "role": "assistant", "content": [], "stop_reason": None,
                           "stop_sequence": None, "usage": {}}
    blocks: Dict[int, Dict[str, Any]] = {}
    partial: Dict[int, str] = {}
    closed: Dict[int, bool] = {}
    bad: Dict[int, bool] = {}
    ended = False
    for ev in lines if isinstance(lines, list) and lines and isinstance(lines[0], dict) else _sse_events(lines):
        t = ev.get("type")
        if t == "message_start":
            m = ev.get("message") or {}
            for k in ("id", "model", "role", "container"):
                if k in m:
                    msg[k] = m[k]
            msg["usage"] = dict(m.get("usage") or {})
        elif t == "content_block_start":
            i = int(ev.get("index", len(blocks)))
            b = dict(ev.get("content_block") or {})
            blocks[i] = b
            if b.get("type") in ("tool_use", "server_tool_use", "mcp_tool_use"):
                partial[i] = ""
        elif t == "content_block_delta":
            i = int(ev.get("index", 0))
            b = blocks.setdefault(i, {"type": "text", "text": ""})
            d = ev.get("delta") or {}
            dt = d.get("type")
            if dt == "text_delta":
                b["text"] = str(b.get("text") or "") + str(d.get("text") or "")
            elif dt == "input_json_delta":
                partial[i] = partial.get(i, "") + str(d.get("partial_json") or "")
            elif dt == "thinking_delta":
                b["thinking"] = str(b.get("thinking") or "") + str(d.get("thinking") or "")
            elif dt == "signature_delta":
                b["signature"] = str(b.get("signature") or "") + str(d.get("signature") or "")
            elif dt == "citations_delta":
                b.setdefault("citations", []).append(d.get("citation"))
        elif t == "content_block_stop":
            i = int(ev.get("index", 0))
            closed[i] = True
            if ev.get("incomplete"):
                bad[i] = True
        elif t == "message_delta":
            d = ev.get("delta") or {}
            for k in ("stop_reason", "stop_sequence", "stop_details", "container"):
                if k in d:
                    msg[k] = d[k]
            u = ev.get("usage") or {}
            for k, v in u.items():       # message_delta 里的用量是累计值：直接覆盖
                if v is not None:
                    msg["usage"][k] = v
        elif t == "message_stop":
            ended = True
        elif t == "error":
            err = ev.get("error") or {}
            raise StreamError(_ERROR_CODES.get(str(err.get("type")), 500), {"error": err})
        # ping 和不认识的事件：忽略（官方说明以后可能加新的事件类型）
    content: List[Dict[str, Any]] = []
    incomplete: List[Dict[str, Any]] = []
    for i in sorted(blocks):
        b = blocks[i]
        ok = closed.get(i, False) and not bad.get(i, False)
        if i in partial:
            raw = partial[i]
            try:
                b["input"] = json.loads(raw) if raw.strip() else {}
                if not isinstance(b["input"], dict):
                    ok = False
            except ValueError:
                ok = False
        if b.get("type") == "thinking" and not b.get("signature"):
            ok = False     # 没有签名的 thinking 块送回去会被拒绝
        (content if ok else incomplete).append(b)
    msg["content"] = content
    msg["incomplete"] = incomplete
    msg["stream_ended"] = ended
    return msg


def read_stream(r, cancelled=None) -> Dict[str, Any]:
    rd = _Reader(r, cancelled)
    out = parse_sse(rd)
    if rd.stopped:
        out["stopped_by_user"] = True
    return out


def tail_tool_dropped(content: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """回答在长度上限处断了、服务不给接续令牌时：去掉这一轮里的工具调用（参数可能没写完，
    也不能只执行一部分），只留文字和写完的 thinking 块。"""
    return [b for b in content if isinstance(b, dict) and b.get("type") not in ("tool_use", "server_tool_use", "mcp_tool_use")
            and not (b.get("type") == "thinking" and not b.get("signature"))]


CONTINUE_NOTE = ("（控制台自动附加：你上一条回答写到一次回答的长度上限就断了，没写完；没写完的功能调用已经去掉、没有执行。"
                 "请从断开的地方接着写，不要从头重复；还需要调用功能时请重新调用，一次只调用必要的几个，长结果分几次写。）")
CONTINUE_NOTE_EN = ("(Added by the console: your previous reply hit the per-reply length limit and was cut off; unfinished "
                    "tool calls were removed and not run. Continue from where it stopped without repeating; call tools again "
                    "if still needed, and split long output over several replies.)")
