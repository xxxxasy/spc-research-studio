"""OpenAI 及兼容 Chat Completions 协议的厂商（DeepSeek、通义千问、Ollama、vLLM 等），使用官方 openai SDK。"""
from __future__ import annotations

from typing import Any, Dict

from ..types import (FatalRequestError, LLMRefusal, LLMRequest, LLMResponse,
                     ProviderConfigError, ProviderUnavailable, Usage)
from .base import Provider


class OpenAICompatibleProvider(Provider):
    type_name = "openai_compatible"

    def __init__(self, name: str, cfg: Dict[str, Any]):
        super().__init__(name, cfg)
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                import openai
            except ImportError as e:
                raise ProviderConfigError(f"{self.name}: 未安装 openai SDK（pip install openai）") from e
            needs_key = bool(self.cfg.get("api_key_env"))
            key = self._env("api_key_env", required=needs_key) or "not-needed"
            base = self._base_url()
            if not base:
                raise ProviderConfigError(f"{self.name}: 未配置 base_url")
            kwargs: Dict[str, Any] = {"api_key": key, "base_url": base}
            if self.cfg.get("timeout_s"):
                kwargs["timeout"] = float(self.cfg["timeout_s"])   # 本地模型生成慢，可放宽
            if "max_retries" in self.cfg:
                kwargs["max_retries"] = int(self.cfg["max_retries"])
            self._client = openai.OpenAI(**kwargs)
        return self._client

    def chat(self, model: str, req: LLMRequest) -> LLMResponse:
        import openai

        client = self._get_client()
        messages = []
        if req.system:
            messages.append({"role": "system", "content": req.system})
        messages += [{"role": m.role, "content": m.content} for m in req.messages]
        params: Dict[str, Any] = {"model": model, "messages": messages}
        # 不同兼容厂商对 max_tokens 字段名支持不一，可在配置里指定。
        params[self.cfg.get("max_tokens_field", "max_completion_tokens")] = req.max_tokens
        if req.effort and self.cfg.get("supports_reasoning_effort"):
            params["reasoning_effort"] = req.effort
        if self.cfg.get("json_mode"):
            # 要求服务端只返回 JSON 对象；对小模型显著减少格式错误
            params["response_format"] = {"type": "json_object"}
        if self.cfg.get("extra_body"):
            params["extra_body"] = dict(self.cfg["extra_body"])   # 厂商特有参数原样透传
        try:
            resp = client.chat.completions.create(**params)
        except openai.AuthenticationError as e:
            raise ProviderConfigError(f"{self.name}: 认证失败") from e
        except openai.PermissionDeniedError as e:
            raise ProviderConfigError(f"{self.name}: 无权限使用 {model}") from e
        except openai.NotFoundError as e:
            raise ProviderConfigError(f"{self.name}: 模型或端点不存在 {model}") from e
        except openai.BadRequestError as e:
            raise FatalRequestError(f"{self.name}: 请求无效 {e}") from e
        except openai.RateLimitError as e:
            raise ProviderUnavailable(f"{self.name}: 限流") from e
        except openai.APIStatusError as e:
            if e.status_code >= 500:
                raise ProviderUnavailable(f"{self.name}: 服务端错误 {e.status_code}") from e
            raise FatalRequestError(f"{self.name}: API 错误 {e.status_code}") from e
        except openai.APIConnectionError as e:
            raise ProviderUnavailable(f"{self.name}: 网络错误") from e

        choice = resp.choices[0]
        if getattr(choice.message, "refusal", None):
            raise LLMRefusal(f"{self.name}: {model} 拒答")
        usage = getattr(resp, "usage", None)
        return LLMResponse(
            text=choice.message.content or "", provider=self.name, model=model,
            stop_reason=choice.finish_reason or "",
            usage=Usage(getattr(usage, "prompt_tokens", 0) or 0,
                        getattr(usage, "completion_tokens", 0) or 0),
            served_by=resp.model if getattr(resp, "model", model) != model else None,
        )
