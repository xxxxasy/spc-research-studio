"""与厂商无关的请求/响应类型。各适配器只认这里的结构。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ChatMessage:
    role: str  # "user" 或 "assistant"
    content: str


@dataclass
class LLMRequest:
    messages: List[ChatMessage]
    system: str = ""
    max_tokens: int = 16000
    # 推理强度：low/medium/high/xhigh/max。不支持的厂商忽略该字段。
    effort: Optional[str] = None
    # 附加元数据（如运行 ID、阶段），只写日志，不发给模型。
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    stop_reason: str = ""
    usage: Usage = field(default_factory=Usage)
    # 实际服务的模型与请求不同（例如服务端回退）时记录在这里。
    served_by: Optional[str] = None


class LLMError(Exception):
    """所有模型调用错误的基类。"""


class ProviderUnavailable(LLMError):
    """暂时性失败（限流、超时、5xx、网络）。路由器会尝试下一个候选模型。"""


class ProviderConfigError(LLMError):
    """配置错误（缺密钥、缺模型 ID、未安装 SDK）。路由器跳过该候选并记录原因。"""


class LLMRefusal(LLMError):
    """模型拒答。路由器会尝试下一个候选模型。"""


class FatalRequestError(LLMError):
    """请求本身有问题（400 等），换模型也不会好，直接上抛。"""
