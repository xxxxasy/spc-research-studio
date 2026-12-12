from __future__ import annotations

import os
from typing import Any, Dict, Optional

from ..types import LLMRequest, LLMResponse, ProviderConfigError


class Provider:
    """适配器基类。新增厂商时继承它并实现 chat()。"""

    type_name = "base"

    def __init__(self, name: str, cfg: Dict[str, Any]):
        self.name = name
        self.cfg = cfg

    @property
    def family(self) -> str:
        """厂商家族，用于'写/审分离'检查。可在配置中用 family 覆盖。"""
        return self.cfg.get("family") or self.default_family()

    def default_family(self) -> str:
        return self.name

    def chat(self, model: str, req: LLMRequest) -> LLMResponse:  # pragma: no cover
        raise NotImplementedError

    # ---- 公共工具 ----
    def _env(self, key_field: str, required: bool) -> Optional[str]:
        var = self.cfg.get(key_field) or ""
        if not var:
            return None
        val = os.environ.get(var)
        if required and not val:
            raise ProviderConfigError(f"{self.name}: 环境变量 {var} 未设置")
        return val or None

    def _base_url(self) -> Optional[str]:
        return self._env("base_url_env", required=False) or self.cfg.get("base_url")
