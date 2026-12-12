"""Claude 适配器，使用官方 anthropic Python SDK（需要 Python >= 3.10、anthropic>=1）。"""
from __future__ import annotations

from typing import Any, Dict

from ..types import (FatalRequestError, LLMRefusal, LLMRequest, LLMResponse,
                     ProviderConfigError, ProviderUnavailable, Usage)
from .base import Provider

# 这些模型支持服务端拒答回退（server-side fallbacks）。
_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5",
                    "claude-opus-5", "claude-sonnet-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(Provider):
    type_name = "anthropic"

    def default_family(self) -> str:
        return "anthropic"

    def __init__(self, name: str, cfg: Dict[str, Any]):
        super().__init__(name, cfg)
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as e:
                raise ProviderConfigError(
                    f"{self.name}: 未安装 anthropic SDK（pip install 'anthropic>=1,<2'，需 Python>=3.10）") from e
            kwargs: Dict[str, Any] = {}
            key = self._env("api_key_env", required=False)
            if key:
                kwargs["api_key"] = key
            base = self._base_url()
            if base:
                kwargs["base_url"] = base
            # 未提供密钥时，SDK 会按 ANTHROPIC_AUTH_TOKEN / `ant auth login` 档案等顺序自行解析凭据。
            self._client = anthropic.Anthropic(**kwargs)
        return self._client

    def chat(self, model: str, req: LLMRequest) -> LLMResponse:
        import anthropic  # _get_client 已检查过可导入

        client = self._get_client()
        params: Dict[str, Any] = {
            "model": model,
            "max_tokens": req.max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in req.messages],
        }
        if req.system:
            params["system"] = req.system
        if req.effort:
            params["output_config"] = {"effort": req.effort}

        use_fallback = self.cfg.get("server_side_fallback", True) and model in _FALLBACK_MODELS
        try:
            if use_fallback:
                # 拒答时由服务端按类别自动换模型重试（fallbacks="default"）。
                with client.beta.messages.stream(betas=[_FALLBACK_BETA], fallbacks="default",
                                                 **params) as stream:
                    msg = stream.get_final_message()
            else:
                with client.messages.stream(**params) as stream:
                    msg = stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise ProviderConfigError(f"{self.name}: 认证失败") from e
        except anthropic.PermissionDeniedError as e:
            raise ProviderConfigError(f"{self.name}: 无权限使用 {model}") from e
        except anthropic.NotFoundError as e:
            raise ProviderConfigError(f"{self.name}: 模型或端点不存在 {model}") from e
        except anthropic.BadRequestError as e:
            raise FatalRequestError(f"{self.name}: 请求无效 {e.message}") from e
        except anthropic.RateLimitError as e:
            raise ProviderUnavailable(f"{self.name}: 限流") from e
        except anthropic.APIStatusError as e:
            if e.status_code >= 500:
                raise ProviderUnavailable(f"{self.name}: 服务端错误 {e.status_code}") from e
            raise FatalRequestError(f"{self.name}: API 错误 {e.status_code} {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ProviderUnavailable(f"{self.name}: 网络错误") from e

        if msg.stop_reason == "refusal":
            raise LLMRefusal(f"{self.name}: {model} 拒答")
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        served = getattr(msg, "model", model)
        return LLMResponse(
            text=text, provider=self.name, model=model, stop_reason=msg.stop_reason or "",
            usage=Usage(msg.usage.input_tokens, msg.usage.output_tokens),
            served_by=served if served != model else None,
        )
