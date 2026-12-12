"""离线空跑用的模拟模型：按角色返回固定格式的输出，用来检验编排流程，不代表任何研究结论。"""
from __future__ import annotations

import json
from pathlib import Path

from ..llm import LLMRequest, LLMRouter

CLAUDE_LIKE, GPT_LIKE = "mockA", "mockB"

DUAL_EWMA = '''import numpy as np


class Method:
    """双 λ 残差 EWMA：取两条标准化 EWMA 统计量的最大值。"""

    def __init__(self, n, params):
        self.phi = float(params["phi"])
        self.l1 = float(params.get("lam_small", 0.05))
        self.l2 = float(params.get("lam_large", 0.3))
        self.prev = np.zeros(n)
        self.z1 = np.zeros(n)
        self.z2 = np.zeros(n)
        self.sd = np.sqrt(1.0 - self.phi ** 2)

    def update(self, x, t):
        y = x if t == 1 else (x - self.phi * self.prev) / self.sd
        self.prev = x
        self.z1 = self.l1 * y + (1 - self.l1) * self.z1
        self.z2 = self.l2 * y + (1 - self.l2) * self.z2
        s1 = np.abs(self.z1) / np.sqrt(self.l1 / (2 - self.l1))
        s2 = np.abs(self.z2) / np.sqrt(self.l2 / (2 - self.l2))
        return np.maximum(s1, s2)

    def keep(self, mask):
        self.prev = self.prev[mask]
        self.z1 = self.z1[mask]
        self.z2 = self.z2[mask]
'''

BROKEN = "import os\nclass Method:\n    pass\n"


def _respond(req: LLMRequest) -> str:
    sys_ = req.system
    user = req.messages[-1].content
    first = req.messages[0].content

    def j(obj):
        return "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"

    if "角色：局限提取者" in sys_:
        return j({"limitations": [
            {"id": "L1", "statement": "原始 EWMA 在自相关下控制限需重校准，且对小偏移的稳态响应被自相关稀释",
             "affected_baselines": ["EWMA"], "evidence_type": "推导分析", "how_to_test": "φ=0.5，δ=0.25"},
            {"id": "L2", "statement": "残差图在偏移首步之后只能看到 δ(1−φ) 的残差均值，正自相关越强越难检测",
             "affected_baselines": ["Res-EWMA"], "evidence_type": "推导分析", "how_to_test": "φ=0.75，δ=0.2–0.4"}]})
    if "角色：局限核验者" in sys_:
        return j({"sufficient": True, "issues": [], "missing": []})
    if "角色：想法生成者" in sys_:
        return j({"ideas": [
            {"id": "I1", "title": "双 λ 残差 EWMA", "targets": ["L2"], "mechanism": "同时监控慢、快两条残差 EWMA",
             "statistic": "max(|z1|/σ1, |z2|/σ2)", "design_parameters": {"lam_small": 0.05, "lam_large": 0.3},
             "expected_gain": "小偏移与中等偏移兼顾", "risks": "两条统计量取最大值会抬高控制限"},
            {"id": "I2", "title": "残差—观测混合统计量", "targets": ["L1", "L2"], "mechanism": "加权组合观测与残差",
             "statistic": "w·z_obs + (1−w)·z_res", "design_parameters": {"w": 0.5},
             "expected_gain": "补回残差图丢失的稳态信号", "risks": "权重依赖 φ"}]})
    if "角色：查新者" in sys_:
        return j({"scores": [{"id": "I1", "novelty": 4, "closest_known": "双 EWMA / 组合 EWMA 图", "comment": "思路已有，残差版本少见",
                              "verified_by_search": False},
                             {"id": "I2", "novelty": 5, "closest_known": "不确定", "comment": "", "verified_by_search": False}]})
    if "角色：方法实现者" in sys_:
        code = BROKEN if "残差—观测混合" in first else DUAL_EWMA
        return j({"code": code, "params": {"lam_small": 0.05, "lam_large": 0.3}, "notes": "模拟输出"})
    if "角色：工程修复者" in sys_:
        return j({"code": DUAL_EWMA, "params": {"lam_small": 0.05, "lam_large": 0.3}, "changes": "修正接口"})
    if "角色：筛选评审" in sys_:
        return j({"decision": "Good", "reason": "模拟评审", "fix_suggestion": ""})
    if "角色：全量评审" in sys_:
        return j({"assessment": "模拟评审意见", "supported_claims": [], "unsupported_claims": [],
                  "losses_explained": "", "ablations_needed": ["去掉快 EWMA 分支"]})
    return j({})


def mock_router(run_dir: Path) -> LLMRouter:
    example = json.loads((Path(__file__).resolve().parents[2] / "config" / "models.example.json").read_text(encoding="utf-8"))
    models = {}
    for alias, m in example["models"].items():
        fam = GPT_LIKE if alias.startswith("gpt") else CLAUDE_LIKE
        models[alias] = {"provider": fam, "model": f"mock-{alias}"}
    cfg = {"schema": "spc-lab-models/1",
           "providers": {CLAUDE_LIKE: {"type": "mock", "family": CLAUDE_LIKE},
                         GPT_LIKE: {"type": "mock", "family": GPT_LIKE}},
           "models": models, "roles": example["roles"], "separation": example["separation"],
           "log_path": "_llm_calls.jsonl"}
    r = LLMRouter(cfg, base_dir=run_dir)
    for p in r.providers.values():
        p.responder = _respond
    return r
