"""研究闭环编排器（P2：S0–S5，人工审核点 H0–H2）。

阶段
  S0 研究契约 → [H0 签署契约]
  S1 局限发现（提取者 ⇄ 核验者）
  S2 想法生成与查新 → [H1 选定想法，可 revise 重新生成]
  S3 基线复现（引擎计算 + 数值基准自检）→ [H2 确认基线]
  S4 快速筛选（实现 → 静态检查 → 沙箱运行 → 评审 → 工程修复循环）
  S5 全量评估（全网格在控验证 + 成对比较闸门 + 全量评审）→ 等待 P3（消融、写稿……）

所有状态保存在 runs/<run_id>/：contract.json（只读）、state.json、approvals.jsonl、
review/（给人看的审核材料）、ideas/、baselines/、llm/（每次模型调用的输入输出，仅存本地）。
"""
from __future__ import annotations

import copy
import json
import os
import stat
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..engine.experiment import protocol_hash
from ..llm import LLMRouter
from ..sandbox import check_plugin_source, run_task
from .agents import AgentCaller, require
from .review import write_review

TOPIC_SCHEMA = "spc-lab-topic/1"
GATES = ("H0", "H1", "H2")


class OrchestratorError(RuntimeError):
    pass


# ---------------------------------------------------------------- 契约
def build_contract(topic: Dict[str, Any]) -> Dict[str, Any]:
    if topic.get("schema") != TOPIC_SCHEMA:
        raise OrchestratorError(f"课题文件 schema 应为 {TOPIC_SCHEMA}")
    for k in ("title", "question", "process_grid", "target_arl0", "baselines", "deltas", "focus_deltas",
              "screening", "full", "budget", "seed"):
        if k not in topic:
            raise OrchestratorError(f"课题文件缺少 {k}")
    if not set(topic["focus_deltas"]) <= set(topic["deltas"]):
        raise OrchestratorError("focus_deltas 必须是 deltas 的子集")
    if not set(topic["screening"]["deltas"]) <= set(topic["deltas"]):
        raise OrchestratorError("筛选 deltas 必须是 deltas 的子集")
    c = copy.deepcopy(topic)
    c["schema"] = "spc-lab-contract/1"
    c["known_parameters"] = topic.get("known_parameters", ["phi"])
    c["decision_rule"] = {
        "primary": "焦点 δ 上相对最佳基线的平均 ARL1 相对改进（成对比较）",
        "pass_if": "主指标 95% 下界 > margin 且新方法各过程在控验证均为 ok",
        "margin": topic.get("margin", 0.0),
        "significant_loss": "单元相对改进 + 2SE < -10% 记为显著变差，单列报告",
    }
    return c


def _baseline_charts(contract: Dict[str, Any], proc: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for b in contract["baselines"]:
        b = dict(b)
        if b.get("residual"):
            b["phi_model"] = proc.get("phi", 0.0)   # 已知参数情形
        out.append(b)
    return out


def _label(chart: Dict[str, Any]) -> str:
    from ..engine.charts import ChartSpec
    return ChartSpec.from_dict(chart).label()


class Run:
    def __init__(self, run_dir: Path):
        self.dir = Path(run_dir)
        self.state_path = self.dir / "state.json"
        if not self.state_path.exists():
            raise OrchestratorError(f"运行目录不存在或未初始化：{self.dir}")
        self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.contract = json.loads((self.dir / "contract.json").read_text(encoding="utf-8"))
        if protocol_hash(self.contract) != self.state["protocol_hash"]:
            raise OrchestratorError("contract.json 已被改动，与签署时的协议哈希不一致")
        self._router: Optional[LLMRouter] = None

    # ------------------------------------------------------------ 创建
    @classmethod
    def init(cls, topic_path: Path, runs_root: Path, run_id: str, llm_config: Optional[str],
             mock: bool = False) -> "Run":
        topic = json.loads(Path(topic_path).read_text(encoding="utf-8"))
        contract = build_contract(topic)
        if not mock:
            bad = LLMRouter.from_file(llm_config).same_model_violations()
            if bad:
                raise OrchestratorError("写审分离冲突：" + "；".join(bad) + "。请为两组角色指定不同来源的模型")
        d = Path(runs_root) / run_id
        if d.exists():
            raise OrchestratorError(f"运行目录已存在：{d}")
        d.mkdir(parents=True)
        cpath = d / "contract.json"
        cpath.write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
        os.chmod(cpath, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        state = {
            "run_id": run_id, "protocol_hash": protocol_hash(contract), "created": time.time(),
            "stage": "S0", "status": "awaiting_human", "pending_gate": "H0",
            "llm": {"mock": mock, "config": llm_config},
            "limitations": None, "ideas": [], "baselines": None, "feedback": [], "log": [],
        }
        (d / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        run = cls(d)
        run._log("S0", "研究契约已生成，等待 H0 签署")
        write_review(run, "H0")
        return run

    # ------------------------------------------------------------ 基础
    def save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    def _log(self, stage: str, msg: str) -> None:
        self.state["log"].append({"t": time.time(), "stage": stage, "msg": msg})
        self.save()

    @property
    def router(self) -> LLMRouter:
        if self._router is None:
            if self.state["llm"]["mock"]:
                from .mock import mock_router
                self._router = mock_router(self.dir)
            else:
                self._router = LLMRouter.from_file(self.state["llm"]["config"])
        return self._router

    def agents(self) -> AgentCaller:
        return AgentCaller(self.router, self.dir)

    def idea(self, iid: str) -> Dict[str, Any]:
        for i in self.state["ideas"]:
            if i["id"] == iid:
                return i
        raise OrchestratorError(f"没有想法 {iid}")

    # ------------------------------------------------------------ 人工审核
    def approve(self, gate: str, by: str, note: str = "", select: Optional[List[str]] = None) -> None:
        self._require_gate(gate)
        if not by.strip():
            raise OrchestratorError("审批必须署名（--by）")
        if gate == "H1":
            if not select:
                raise OrchestratorError("H1 需要用 --select 指定进入筛选的想法")
            ids = {i["id"] for i in self.state["ideas"] if i["status"] == "proposed"}
            unknown = set(select) - ids
            if unknown:
                raise OrchestratorError(f"未知或不可选的想法：{', '.join(sorted(unknown))}")
            for i in self.state["ideas"]:
                if i["status"] == "proposed":
                    i["status"] = "selected" if i["id"] in select else "not_selected"
        self._record(gate, "approve", by, note, select)
        nxt = {"H0": "S1", "H1": "S3", "H2": "S4"}[gate]
        self.state.update(stage=nxt, status="ready", pending_gate=None)
        self._log(gate, f"{by} 批准：{note}")

    def revise(self, gate: str, by: str, note: str) -> None:
        """目前只支持 H1：带着人的意见重新生成想法。"""
        self._require_gate(gate)
        if gate != "H1":
            raise OrchestratorError("只有 H1 支持 revise；H0 请修改课题文件后新建运行，H2 请 reject")
        if not note.strip():
            raise OrchestratorError("revise 需要写明修改意见（--note）")
        self._record(gate, "revise", by, note, None)
        for i in self.state["ideas"]:
            if i["status"] == "proposed":
                i["status"] = "withdrawn"
        self.state["feedback"].append({"gate": gate, "by": by, "note": note})
        self.state.update(stage="S2", status="ready", pending_gate=None)
        self._log(gate, f"{by} 要求重新生成想法：{note}")

    def reject(self, gate: str, by: str, note: str) -> None:
        self._require_gate(gate)
        self._record(gate, "reject", by, note, None)
        self.state.update(status="stopped", pending_gate=None)
        self._log(gate, f"{by} 驳回，运行停止：{note}")

    def _require_gate(self, gate: str) -> None:
        if gate not in GATES:
            raise OrchestratorError(f"未知审核点 {gate}")
        if self.state.get("pending_gate") != gate:
            raise OrchestratorError(f"当前待审核的是 {self.state.get('pending_gate')}，不是 {gate}")

    def _record(self, gate, action, by, note, select) -> None:
        rec = {"t": time.time(), "gate": gate, "action": action, "by": by, "note": note,
               "select": select, "protocol_hash": self.state["protocol_hash"]}
        with (self.dir / "approvals.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ------------------------------------------------------------ 推进
    def step(self, progress=print) -> None:
        while self.state["status"] == "ready":
            stage = self.state["stage"]
            progress(f"[{self.state['run_id']}] 执行 {stage}")
            try:
                {"S1": self._s1, "S2": self._s2, "S3": self._s3, "S4": self._s4, "S5": self._s5}[stage]()
            except Exception as e:
                self.state.update(status="failed", error=f"{type(e).__name__}: {e}")
                self._log(stage, f"失败：{e}")
                raise

    def _await(self, gate: str, stage: str) -> None:
        self.state.update(stage=stage, status="awaiting_human", pending_gate=gate)
        self.save()
        write_review(self, gate)
        self._log(stage, f"等待人工审核 {gate}")

    # S1 ---------------------------------------------------------
    def _s1(self) -> None:
        ag, c = self.agents(), self.contract
        brief = json.dumps({k: c[k] for k in ("title", "question", "process_grid", "baselines",
                                               "known_parameters", "deltas", "focus_deltas", "target_arl0")},
                           ensure_ascii=False, indent=1)
        lims = ag.call("limitation_extractor", f"研究契约：\n{brief}", require("limitations"), "S1")
        verdict = None
        for _ in range(int(c["budget"].get("max_limitation_rounds", 3))):
            verdict = ag.call("limitation_verifier",
                              f"研究契约：\n{brief}\n\n局限清单：\n{json.dumps(lims['limitations'], ensure_ascii=False, indent=1)}",
                              require("sufficient"), "S1")
            if verdict["sufficient"]:
                break
            lims = ag.call("limitation_extractor",
                           f"研究契约：\n{brief}\n\n上一版局限清单：\n{json.dumps(lims['limitations'], ensure_ascii=False)}\n\n"
                           f"核验意见：{json.dumps(verdict, ensure_ascii=False)}\n请补充修订。",
                           require("limitations"), "S1")
        self.state["limitations"] = {"items": lims["limitations"], "verifier": verdict,
                                     "by": lims["_meta"], "verified_by": verdict["_meta"] if verdict else None}
        self.state["stage"] = "S2"
        self._log("S1", f"局限 {len(lims['limitations'])} 条，核验{'通过' if verdict and verdict['sufficient'] else '未通过（已达轮数上限）'}")

    # S2 ---------------------------------------------------------
    def _s2(self) -> None:
        ag, c = self.agents(), self.contract
        n = int(c["budget"].get("n_seed_ideas", 6))
        fb = "\n".join(f"- {f['note']}" for f in self.state["feedback"] if f["gate"] == "H1")
        prev = [i["title"] for i in self.state["ideas"]]
        prompt = (f"研究问题：{c['question']}\n已知参数（可在方法中使用）：{c['known_parameters']}\n"
                  f"局限清单：\n{json.dumps(self.state['limitations']['items'], ensure_ascii=False, indent=1)}\n"
                  f"请提出 {n} 个想法。" + (f"\n此前已提出（不要重复）：{prev}" if prev else "")
                  + (f"\n人工审核意见：\n{fb}" if fb else ""))
        ideas = ag.call("idea_generator", prompt, require("ideas"), "S2")["ideas"][:n]
        scores = ag.call("novelty_checker", json.dumps(ideas, ensure_ascii=False, indent=1),
                         require("scores"), "S2")["scores"]
        by_id = {s.get("id"): s for s in scores}
        base = len(self.state["ideas"])
        for k, idea in enumerate(ideas):
            old_id = idea.get("id")
            idea["id"] = f"I{base + k + 1}"
            idea["novelty"] = by_id.get(old_id) or by_id.get(idea["id"])
            idea.update(status="proposed", history=[])
            self.state["ideas"].append(idea)
        ideas_sorted = sorted([i for i in self.state["ideas"] if i["status"] == "proposed"],
                              key=lambda i: -(i.get("novelty") or {}).get("novelty", 0))
        self.state["proposed_order"] = [i["id"] for i in ideas_sorted]
        self._await("H1", "S2")

    # S3 ---------------------------------------------------------
    def _s3(self) -> None:
        c = self.contract
        sanity = engine_sanity_check()
        if not sanity["ok"]:
            raise OrchestratorError(f"引擎数值自检未通过：{sanity}")
        per_proc = []
        for pi, proc in enumerate(c["process_grid"]):
            cfg = self._exp_config(proc, _baseline_charts(c, proc), c["full"], c["deltas"], c["seed"])
            res = run_task({"task": "experiment", "config": cfg}, self.dir / "baselines", f"proc{pi}",
                           timeout_s=int(c["budget"].get("timeout_s", 3600)))
            if not res["ok"]:
                raise OrchestratorError(f"基线计算失败：{res['error']}")
            per_proc.append(_compact(res["result"]))
        ic_problems = [f"{p['process']}: {r['name']} {r['status']}" for p in per_proc for r in p["charts"]
                       if r["status"] != "ok"]
        self.state["baselines"] = {"sanity": sanity, "per_process": per_proc, "ic_problems": ic_problems}
        self._await("H2", "S3")

    # S4 ---------------------------------------------------------
    def _s4(self) -> None:
        c = self.contract
        ag = self.agents()
        max_eng = int(c["budget"].get("max_engineer", 2))
        for idea in [i for i in self.state["ideas"] if i["status"] == "selected"]:
            idea["status"] = "screening"
            self.save()
            code = ag.call("idea_coder", self._coder_prompt(idea), require("code", "params"), "S4")
            for attempt in range(max_eng + 1):
                verdict = self._screen_once(idea, code, attempt)
                if verdict in ("Good", "Bad", "CalibrationFail") or attempt == max_eng:
                    break
                code = ag.call("engineer", self._engineer_prompt(idea, code), require("code", "params"), "S4")
            final = verdict if verdict in ("Good", "Bad", "CalibrationFail") else "Bad"
            if verdict == "Engineer":
                idea["history"].append({"stage": "S4", "note": "工程修复次数用尽，按 Bad 处理"})
            idea["status"] = {"Good": "good", "Bad": "bad", "CalibrationFail": "calibration_fail"}[final]
            self._log("S4", f"{idea['id']} 筛选结论 {idea['status']}")
        self.state["stage"] = "S5"
        self.save()

    def _screen_once(self, idea: Dict[str, Any], code: Dict[str, Any], attempt: int) -> str:
        c = self.contract
        sc = c["screening"]
        wd = self.dir / "ideas" / idea["id"]
        wd.mkdir(parents=True, exist_ok=True)
        path = wd / f"method_v{attempt}.py"
        path.write_text(code["code"], encoding="utf-8")
        idea["method_path"], idea["params"] = str(path), code.get("params", {})
        errs = check_plugin_source(code["code"])
        if errs:
            idea["history"].append({"stage": "S4", "attempt": attempt, "static_errors": errs})
            idea["last_error"] = "静态检查未通过：" + "；".join(errs)
            self.save()
            return "Engineer"
        screen_rows = []
        for pi in sc["process_indices"]:
            proc = c["process_grid"][pi]
            chart = self._plugin_chart(idea, proc)
            cfg = self._exp_config(proc, [chart], sc, sc["deltas"], c["seed"] + 1_000_003 + attempt)
            res = run_task({"task": "experiment", "config": cfg}, wd, f"screen_v{attempt}_p{pi}",
                           timeout_s=int(c["budget"].get("timeout_s", 3600)))
            if not res["ok"]:
                idea["history"].append({"stage": "S4", "attempt": attempt, "runtime_error": res["error"]})
                idea["last_error"] = res["error"]
                self.save()
                return "Engineer"
            new = _compact(res["result"])["charts"][0]
            base = self.state["baselines"]["per_process"][pi]
            screen_rows.append({"process": base["process"], "new": new,
                                "baselines": [{"name": b["name"], "arl1": {d: b["arl1"].get(d) for d in new["arl1"]}}
                                              for b in base["charts"]]})
        idea["last_error"] = None
        if any(r["new"]["status"] == "off_target" for r in screen_rows):
            decision = {"decision": "CalibrationFail", "reason": "确定性闸门：独立在控验证显著偏离目标 ARL0"}
        else:
            decision = self.agents().call("subset_critic", json.dumps(
                {"idea": _idea_brief(idea), "target_arl0": c["target_arl0"], "focus_deltas": c["focus_deltas"],
                 "screening": screen_rows,
                 "note": "基线数值来自 S3 全量计算；新方法为筛选规模，存在更大的蒙特卡洛误差"},
                ensure_ascii=False, indent=1), require("decision"), "S4")
            if decision["decision"] not in ("Good", "Bad", "Engineer", "CalibrationFail"):
                decision = {"decision": "Bad", "reason": f"评审给出未知结论 {decision['decision']}"}
        idea["history"].append({"stage": "S4", "attempt": attempt, "screen": screen_rows,
                                "critic": {k: v for k, v in decision.items()}})
        idea["last_critic"] = decision
        self.save()
        return decision["decision"]

    # S5 ---------------------------------------------------------
    def _s5(self) -> None:
        c = self.contract
        full = c["full"]
        for idea in [i for i in self.state["ideas"] if i["status"] == "good"]:
            wd = self.dir / "ideas" / idea["id"]
            ic_status, h_by_proc = [], []
            for pi, proc in enumerate(c["process_grid"]):
                chart = self._plugin_chart(idea, proc)
                cfg = self._exp_config(proc, [chart], full, [], c["seed"] + 2_000_003)
                res = run_task({"task": "experiment", "config": cfg}, wd, f"full_ic_p{pi}",
                               timeout_s=int(c["budget"].get("timeout_s", 3600)))
                if not res["ok"]:
                    raise OrchestratorError(f"{idea['id']} 全量在控验证失败：{res['error']}")
                r = res["result"]["results"][0]
                ic_status.append(r["ic_validation"]["status"])
                h = {"NEW": r["h"]}
                h.update({b["name"]: b["h"] for b in self.state["baselines"]["per_process"][pi]["charts"]})
                h_by_proc.append(h)
            # 残差基线的 phi_model 随过程变化：按过程分别做成对比较，再合并
            results_by_proc = []
            for pi, proc in enumerate(c["process_grid"]):
                bl = {_label(b): b for b in _baseline_charts(c, proc)}
                task = {"task": "compare", "process_grid": [proc], "new_name": "NEW",
                        "new_spec": self._plugin_chart(idea, proc), "baselines": bl,
                        "h_by_process": [h_by_proc[pi]], "ic_status_new": [ic_status[pi]],
                        "deltas": c["deltas"], "focus": c["focus_deltas"], "n": full["n_oc"],
                        "horizon": full.get("horizon", 20 * c["target_arl0"]),
                        "seed": c["seed"] + 3_000_017 + pi, "margin": c["decision_rule"]["margin"]}
                res = run_task(task, wd, f"compare_p{pi}", timeout_s=int(c["budget"].get("timeout_s", 3600)))
                if not res["ok"]:
                    raise OrchestratorError(f"{idea['id']} 成对比较失败：{res['error']}")
                results_by_proc.append(res["result"])
            gate = _pool_gate(results_by_proc, ic_status, c["decision_rule"]["margin"])
            critic = self.agents().call("fullset_critic", json.dumps(
                {"idea": _idea_brief(idea), "gate": {k: v for k, v in gate.items() if k != "cells"},
                 "cells": gate["cells"]}, ensure_ascii=False, indent=1), require("assessment"), "S5")
            idea["full"] = {"gate": gate, "critic": critic, "ic_status": ic_status, "h": h_by_proc}
            idea["status"] = "full_pass" if gate["passed"] else "full_fail"
            self._log("S5", f"{idea['id']} 全量闸门 {'通过' if gate['passed'] else '未通过'}，"
                            f"主指标 {gate['primary']:.3f}（95% 下界 {gate['lower_95']:.3f}）")
        self.state.update(stage="S5", status="done", pending_gate=None)
        self.save()
        write_review(self, "S5")
        self._log("S5", "P2 阶段完成，等待 P3（消融、理论、写稿）")

    # ------------------------------------------------------------ 工具
    def _exp_config(self, proc, charts, size, deltas, seed) -> Dict[str, Any]:
        c = self.contract
        faults = [{"type": "mean_shift", "deltas": list(deltas), "tau": 1}] if deltas else []
        return {"schema": "spc-lab-experiment/1", "seed": int(seed), "process": proc, "charts": charts,
                "calibration": {"mode": "calibrated", "target_arl0": c["target_arl0"],
                                "n_cal": size["n_cal"], "n_val": size["n_val"],
                                "tolerance": size.get("tolerance", 0.02), "precision": size.get("precision", 0.01)},
                "faults": faults, "n_oc": size.get("n_oc", 1000)}

    def _plugin_chart(self, idea, proc) -> Dict[str, Any]:
        params = dict(idea.get("params") or {})
        for k in self.contract["known_parameters"]:
            if k in proc:
                params[k] = proc[k]          # 契约声明的已知参数由引擎按过程注入
        return {"type": "plugin", "name": f"{idea['id']}", "plugin_path": idea["method_path"], "params": params,
                "h_hi": params.get("h_hi")}

    def _coder_prompt(self, idea) -> str:
        return (f"请实现以下想法。\n{json.dumps(_idea_brief(idea), ensure_ascii=False, indent=1)}\n"
                f"过程模型：{json.dumps(self.contract['process_grid'], ensure_ascii=False)}；"
                f"契约声明的已知参数 {self.contract['known_parameters']} 会由引擎写入 params（例如 params['phi']），"
                f"不要在代码里写死。")

    def _engineer_prompt(self, idea, code) -> str:
        return (f"想法：\n{json.dumps(_idea_brief(idea), ensure_ascii=False, indent=1)}\n当前代码：\n```python\n{code['code']}\n```\n"
                f"当前参数：{json.dumps(code.get('params', {}), ensure_ascii=False)}\n"
                f"问题：{idea.get('last_error') or json.dumps(idea.get('last_critic'), ensure_ascii=False)}")


# ---------------------------------------------------------------- 辅助函数
def _idea_brief(idea: Dict[str, Any]) -> Dict[str, Any]:
    return {k: idea.get(k) for k in ("id", "title", "targets", "mechanism", "statistic",
                                     "design_parameters", "expected_gain", "risks")}


def _compact(result: Dict[str, Any]) -> Dict[str, Any]:
    proc = result["process"]
    from ..engine.process import ProcessSpec
    out = {"process": ProcessSpec.from_dict(proc).label(), "protocol_hash": result["protocol_hash"], "charts": []}
    for r in result["results"]:
        ic = r["ic_validation"]
        out["charts"].append({
            "name": r["name"], "h": r["h"], "status": ic["status"],
            "arl0": ic["restricted_mean"], "arl0_mcse": ic["mcse"],
            "arl1": {str(o["fault"]["delta"]): round(o["restricted_mean"], 3) for o in r["oc"]},
            "arl1_mcse": {str(o["fault"]["delta"]): round(o["mcse"] or 0, 3) for o in r["oc"]},
        })
    return out


def _pool_gate(per_proc: List[Dict[str, Any]], ic_status: List[str], margin: float) -> Dict[str, Any]:
    """合并各过程的成对比较：主指标为各过程主指标的等权平均，各过程随机流独立，标准误按独立合成。"""
    import math
    cells = [cell for res in per_proc for cell in res["cells"]]
    k = len(per_proc)
    primary = sum(r["primary"] for r in per_proc) / k
    se = math.sqrt(sum(r["primary_se"] ** 2 for r in per_proc)) / k
    lower = primary - 1.96 * se
    ic_ok = all(s == "ok" for s in ic_status)
    losses = [l for res in per_proc for l in res["significant_losses"]]
    return {"primary_metric": per_proc[0]["primary_metric"] + "（各过程等权平均）",
            "primary": primary, "primary_se": se, "lower_95": lower, "margin": margin,
            "ic_ok": ic_ok, "passed": bool(lower > margin and ic_ok),
            "per_process": [{"primary": r["primary"], "lower_95": r["lower_95"]} for r in per_proc],
            "significant_losses": losses, "cells": cells}


def engine_sanity_check() -> Dict[str, Any]:
    """S3 前的数值自检：内置 EWMA 在 R spc 基准点上的 ARL 必须吻合。"""
    from ..engine import ChartSpec, ProcessSpec, make_rng, simulate_run_lengths, summarize
    ref_path = Path(__file__).resolve().parents[2] / "benchmark" / "reference_arl.json"
    ref = json.loads(ref_path.read_text(encoding="utf-8"))
    row = next(r for r in ref["arl"] if r["chart"] == "ewma" and r["params"]["lam"] == 0.1 and r["mu"] == 0)
    s = summarize(simulate_run_lengths(ProcessSpec(), ChartSpec("ewma", lam=0.1), row["h"], 10000,
                                       int(20 * row["arl"]), make_rng(424242)))
    ok = abs(s["restricted_mean"] - row["arl"]) < 4 * s["mcse"]
    return {"ok": bool(ok), "reference": row["arl"], "simulated": s["restricted_mean"], "mcse": s["mcse"],
            "source": row["source"]}
