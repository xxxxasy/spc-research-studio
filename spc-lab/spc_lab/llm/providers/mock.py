"""离线模拟适配器：用于测试和空跑流程，不联网、不花钱。"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from ..types import LLMRefusal, LLMRequest, LLMResponse, ProviderUnavailable, Usage
from .base import Provider


class MockProvider(Provider):
    type_name = "mock"

    def __init__(self, name: str, cfg: Dict[str, Any]):
        super().__init__(name, cfg)
        # 测试可注入：fail 为 "unavailable"/"refusal" 时模拟失败。
        self.fail: Optional[str] = cfg.get("fail")
        self.responder: Optional[Callable[[LLMRequest], str]] = None
        self.calls: List[LLMRequest] = []

    def default_family(self) -> str:
        return "mock"

    def chat(self, model: str, req: LLMRequest) -> LLMResponse:
        self.calls.append(req)
        if self.fail == "unavailable":
            raise ProviderUnavailable(f"{self.name}: 模拟不可用")
        if self.fail == "refusal":
            raise LLMRefusal(f"{self.name}: 模拟拒答")
        text = self.responder(req) if self.responder else f"[{self.name}/{model}] " + (
            req.messages[-1].content[:200] if req.messages else "")
        return LLMResponse(text=text, provider=self.name, model=model, stop_reason="end_turn",
                           usage=Usage(sum(len(m.content) for m in req.messages) // 4, len(text) // 4))
