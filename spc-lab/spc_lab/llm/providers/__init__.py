"""适配器注册表。接入新厂商：写一个 Provider 子类，再用 register_provider_type 登记。"""
from __future__ import annotations

from typing import Dict, Type

from .anthropic_provider import AnthropicProvider
from .base import Provider
from .claude_code_cli import ClaudeCodeCLIProvider
from .mock import MockProvider
from .openai_compat import OpenAICompatibleProvider

PROVIDER_TYPES: Dict[str, Type[Provider]] = {
    "anthropic": AnthropicProvider,
    "openai_compatible": OpenAICompatibleProvider,
    "claude_code_cli": ClaudeCodeCLIProvider,
    "mock": MockProvider,
}


def register_provider_type(type_name: str, cls: Type[Provider]) -> None:
    PROVIDER_TYPES[type_name] = cls


__all__ = ["Provider", "PROVIDER_TYPES", "register_provider_type"]
