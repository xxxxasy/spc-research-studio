from __future__ import annotations

import json
from typing import Tuple

from .router import LLMRouter
from .types import ChatMessage, LLMError, LLMRequest


def ping_alias(router: LLMRouter, alias: str) -> Tuple[bool, str]:
    """直接调用某个模型别名，检查能否返回可解析的 JSON。"""
    spec = router.models[alias]
    prov = router.providers[spec.provider]
    req = LLMRequest(messages=[ChatMessage("user", '请只输出这个 JSON 对象：{"ok": true, "lang": "中文"}')],
                     system="你只输出 JSON 对象。", max_tokens=200)
    try:
        resp = prov.chat(spec.resolve_model(), req)
    except LLMError as e:
        return False, str(e)
    text = resp.text.strip()
    try:
        start, end = text.find("{"), text.rfind("}")
        obj = json.loads(text[start:end + 1])
        return bool(obj.get("ok")), f"返回 {text[:80]}"
    except (ValueError, json.JSONDecodeError):
        return False, f"返回内容不是 JSON：{text[:80]}"
