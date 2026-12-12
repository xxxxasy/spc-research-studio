"""通过 Claude Code 命令行（claude -p）执行的适配器，适合需要读写文件、跑代码的编码类角色。

注意：claude -p 会在 cwd 指定的目录里行动。编排器应为每个想法分配独立工作目录，
且只读基准库不应放在该目录内。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any, Dict

from ..types import LLMRequest, LLMResponse, ProviderConfigError, ProviderUnavailable, Usage
from .base import Provider


class ClaudeCodeCLIProvider(Provider):
    type_name = "claude_code_cli"

    def default_family(self) -> str:
        return "anthropic"

    def chat(self, model: str, req: LLMRequest) -> LLMResponse:
        cmd = self.cfg.get("command", "claude")
        if not shutil.which(cmd):
            raise ProviderConfigError(f"{self.name}: 找不到命令 {cmd}")
        prompt = "\n\n".join(f"[{m.role}]\n{m.content}" for m in req.messages)
        args = [cmd, "-p", prompt, "--output-format", "json", "--model", model]
        if req.system:
            args += ["--append-system-prompt", req.system]
        cwd = req.metadata.get("workdir")
        try:
            proc = subprocess.run(args, capture_output=True, text=True, cwd=cwd,
                                  timeout=int(self.cfg.get("timeout_s", 3600)))
        except subprocess.TimeoutExpired as e:
            raise ProviderUnavailable(f"{self.name}: 超时") from e
        if proc.returncode != 0:
            raise ProviderUnavailable(f"{self.name}: 退出码 {proc.returncode}: {proc.stderr[-500:]}")
        try:
            data: Dict[str, Any] = json.loads(proc.stdout)
        except json.JSONDecodeError:
            data = {"result": proc.stdout}
        u = data.get("usage") or {}
        return LLMResponse(text=str(data.get("result", "")), provider=self.name, model=model,
                           stop_reason=str(data.get("subtype", "")),
                           usage=Usage(int(u.get("input_tokens", 0) or 0), int(u.get("output_tokens", 0) or 0)))
