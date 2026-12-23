"""调用角色并把输出解析为经过校验的 JSON。解析或校验失败时把错误反馈给模型重试。"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..llm import ChatMessage, LLMRequest, LLMRouter
from .prompts import system_prompt

FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> Dict[str, Any]:
    m = FENCE.search(text)
    body = m.group(1) if m else text
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("输出中没有 JSON 对象")
    obj = json.loads(body[start:end + 1])
    if not isinstance(obj, dict):
        raise ValueError("顶层必须是 JSON 对象")
    return obj


Validator = Callable[[Dict[str, Any]], List[str]]


def require(*keys: str) -> Validator:
    def v(obj: Dict[str, Any]) -> List[str]:
        return [f"缺少字段 {k}" for k in keys if k not in obj]
    return v


class AgentCaller:
    def __init__(self, router: LLMRouter, run_dir: Path, max_retries: int = 2):
        self.router = router
        self.dir = run_dir / "llm"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_retries = max_retries
        self.counter = len(list(self.dir.glob("*.json")))

    def call(self, role: str, user_content: str, validator: Optional[Validator] = None,
             stage: str = "", max_tokens: int = 16000) -> Dict[str, Any]:
        messages = [ChatMessage("user", user_content)]
        last_err = ""
        for attempt in range(self.max_retries + 1):
            req = LLMRequest(messages=list(messages), system=system_prompt(role), max_tokens=max_tokens,
                             metadata={"stage": stage, "attempt": attempt})
            resp = self.router.chat(role, req)
            self.counter += 1
            record = {"role": role, "stage": stage, "attempt": attempt, "provider": resp.provider,
                      "model": resp.model, "time": time.time(), "user": user_content if attempt == 0 else None,
                      "response": resp.text}
            (self.dir / f"{self.counter:04d}_{stage}_{role}.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
            try:
                obj = extract_json(resp.text)
                errs = validator(obj) if validator else []
                if not errs:
                    obj["_meta"] = {"provider": resp.provider, "model": resp.model, "role": role}
                    return obj
                last_err = "；".join(errs)
            except (ValueError, json.JSONDecodeError) as e:
                last_err = str(e)
            messages += [ChatMessage("assistant", resp.text),
                         ChatMessage("user", f"你的输出不符合要求：{last_err}。请只输出一个修正后的 JSON 代码块。")]
        raise RuntimeError(f"角色 {role} 连续 {self.max_retries + 1} 次输出不合格：{last_err}")
