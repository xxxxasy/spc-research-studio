"""按角色把请求路由到具体模型。

- 每个角色配置一串候选模型，按顺序尝试；暂时性失败或拒答时换下一个。
- separation 中的每对角色必须由不同厂商家族的模型担任（写/审分离）。
- 每次调用写一行 JSONL 日志：角色、模型、token、耗时、结果，以及提示词哈希（不存原文）。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .providers import PROVIDER_TYPES, Provider
from .types import (FatalRequestError, LLMError, LLMRefusal, LLMRequest, LLMResponse,
                    ProviderConfigError, ProviderUnavailable)

SCHEMA = "spc-lab-models/1"


@dataclass
class ModelSpec:
    alias: str
    provider: str
    model_ref: str          # 可能是 "env:VAR"
    effort: Optional[str] = None

    def resolve_model(self) -> str:
        if self.model_ref.startswith("env:"):
            var = self.model_ref[4:]
            val = os.environ.get(var, "").strip()
            if not val:
                raise ProviderConfigError(f"模型 {self.alias}: 环境变量 {var} 未设置模型 ID")
            return val
        return self.model_ref


class ConfigError(ValueError):
    pass


class LLMRouter:
    def __init__(self, config: Dict[str, Any], base_dir: Optional[Path] = None):
        self.base_dir = Path(base_dir or ".")
        if config.get("schema") != SCHEMA:
            raise ConfigError(f"配置 schema 应为 {SCHEMA}")
        self.providers: Dict[str, Provider] = {}
        for name, pcfg in config.get("providers", {}).items():
            if pcfg.get("enabled", True) is False:
                continue
            cls = PROVIDER_TYPES.get(pcfg.get("type", ""))
            if cls is None:
                raise ConfigError(f"未知适配器类型: {pcfg.get('type')}（厂商 {name}）")
            self.providers[name] = cls(name, pcfg)

        self.models: Dict[str, ModelSpec] = {}
        for alias, m in config.get("models", {}).items():
            self.models[alias] = ModelSpec(alias, m["provider"], m["model"], m.get("effort"))

        self.roles: Dict[str, List[str]] = {}
        for role, chain in config.get("roles", {}).items():
            chain = [chain] if isinstance(chain, str) else list(chain)
            for alias in chain:
                if alias not in self.models:
                    raise ConfigError(f"角色 {role} 引用了未定义的模型别名 {alias}")
            # 只保留厂商已启用的候选
            active = [a for a in chain if self.models[a].provider in self.providers]
            if not active:
                raise ConfigError(f"角色 {role} 没有可用的候选模型（厂商均未启用）")
            self.roles[role] = active

        self.separation: List[Tuple[str, str]] = []
        for pair in config.get("separation", []):
            a, b = pair
            for r in (a, b):
                if r not in self.roles:
                    raise ConfigError(f"separation 引用了未配置的角色 {r}")
            self.separation.append((a, b))
            if self.primary_family(a) == self.primary_family(b):
                raise ConfigError(
                    f"写审分离冲突：{a} 与 {b} 的首选模型同属 {self.primary_family(a)}，请调整 roles")

        log = config.get("log_path")
        self.log_path: Optional[Path] = (self.base_dir / log) if log else None

    # ---------- 构造 ----------
    @classmethod
    def from_file(cls, path: str | os.PathLike) -> "LLMRouter":
        p = Path(path)
        with p.open(encoding="utf-8") as f:
            cfg = json.load(f)
        return cls(cfg, base_dir=p.parent.parent if p.parent.name == "config" else p.parent)

    # ---------- 查询 ----------
    def family_of(self, alias: str) -> str:
        return self.providers[self.models[alias].provider].family

    def primary_family(self, role: str) -> str:
        return self.family_of(self.roles[role][0])

    def forbidden_families(self, role: str) -> Set[str]:
        """与该角色成对的另一方首选模型所属家族，本角色的任何候选都不能落在这些家族。"""
        out: Set[str] = set()
        for a, b in self.separation:
            if a == role:
                out.add(self.primary_family(b))
            elif b == role:
                out.add(self.primary_family(a))
        return out

    def candidates(self, role: str) -> List[str]:
        if role not in self.roles:
            raise ConfigError(f"未配置角色 {role}")
        bad = self.forbidden_families(role)
        return [a for a in self.roles[role] if self.family_of(a) not in bad]

    def same_model_violations(self) -> List[str]:
        """家族标签不同但实际是同一个模型 ID 时，写审分离名存实亡。返回冲突说明（模型 ID 未设置的跳过）。"""
        out = []
        for a, b in self.separation:
            try:
                ma = self.models[self.candidates(a)[0]].resolve_model()
                mb = self.models[self.candidates(b)[0]].resolve_model()
            except (ProviderConfigError, IndexError):
                continue
            if ma == mb:
                out.append(f"{a} 与 {b} 实际使用同一模型 {ma}")
        return out

    def is_local_only(self) -> bool:
        """所有启用的厂商都在本机（不产生费用、数据不出本机）。"""
        local = ("127.0.0.1", "localhost", "[::1]")
        for p in self.providers.values():
            if p.type_name == "mock":
                continue
            base = p._base_url() if hasattr(p, "_base_url") else None
            if not (p.type_name == "openai_compatible" and base and any(h in base for h in local)):
                return False
        return True

    def describe(self) -> Dict[str, Any]:
        """给界面显示的路由表。"""
        return {role: [{"alias": a, "provider": self.models[a].provider, "family": self.family_of(a)}
                       for a in self.candidates(role)] for role in self.roles}

    # ---------- 调用 ----------
    def chat(self, role: str, req: LLMRequest) -> LLMResponse:
        errors: List[str] = []
        for alias in self.candidates(role):
            spec = self.models[alias]
            provider = self.providers[spec.provider]
            t0 = time.time()
            model = spec.model_ref
            try:
                model = spec.resolve_model()
                if req.effort is None and spec.effort:
                    req = LLMRequest(messages=req.messages, system=req.system, max_tokens=req.max_tokens,
                                     effort=spec.effort, metadata=req.metadata)
                resp = provider.chat(model, req)
            except (ProviderUnavailable, ProviderConfigError, LLMRefusal) as e:
                self._log(role, alias, spec.provider, model, req, t0, None, f"{type(e).__name__}: {e}")
                errors.append(f"{alias}: {e}")
                continue
            except FatalRequestError as e:
                self._log(role, alias, spec.provider, model, req, t0, None, f"{type(e).__name__}: {e}")
                raise
            self._log(role, alias, spec.provider, model, req, t0, resp, None)
            return resp
        raise LLMError(f"角色 {role} 的所有候选模型都失败：" + "；".join(errors))

    def _log(self, role: str, alias: str, provider: str, model: str, req: LLMRequest,
             t0: float, resp: Optional[LLMResponse], error: Optional[str]) -> None:
        if not self.log_path:
            return
        prompt = req.system + "\n" + "\n".join(m.content for m in req.messages)
        rec = {
            "ts": round(t0, 3), "role": role, "alias": alias, "provider": provider, "model": model,
            "latency_s": round(time.time() - t0, 3), "ok": resp is not None, "error": error,
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "input_tokens": resp.usage.input_tokens if resp else 0,
            "output_tokens": resp.usage.output_tokens if resp else 0,
            "served_by": resp.served_by if resp else None,
            "metadata": req.metadata,
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
