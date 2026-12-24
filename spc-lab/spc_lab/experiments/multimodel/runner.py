"""多模型对比的运行器：同一批 SPC 计算题，分别让各个模型“只靠对话”（A 臂）和“在控制台里用平台功能”（B 臂）作答，
自动评分、记账、按预算停止、断点续跑。

安全约定
- 不在代码里写任何密钥。密钥只从环境变量或控制台本机已保存的密钥（系统钥匙串 / assistant.json）读取，
  走控制台 assistant.Settings 的同一套规则；不写进任何文件、日志或结果，也不打印。
- 付费模式下缺密钥就拒绝开始。--mock 用假的 AI 服务（不联网）；--dry-run 只打印计划和估算，不发任何请求。
- 每次真正发请求之前（包括 B 臂对话里的每一轮）都先按“保守的单次上限”检查预算：
  已花 + 这次最多可能花的 > 预算上限，就不发这次请求，停止这个服务的后续作答。
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from unittest import mock as _mock

from . import costs, data, report, scoring

BENCH = data.BENCH
DEFAULT_RESULTS = Path.home() / "spc-multimodel-results"
ARMS = ("A", "B", "C")
MOCK_KEY = "mock-key-not-a-real-key-0000"

A_SYSTEM = ("你是统计过程控制（SPC）和统计学方面的专家。这一题只能靠你自己计算：你没有任何工具，也不能运行代码或联网。"
            "请简要写出计算要点，再给出最终数值。")

RESULT_COLUMNS = ["item_id", "task", "category", "model_alias", "model", "provider", "arm", "rep", "status", "correct",
                  "answer_json", "field_ok_json", "rel_err_json", "input_tokens", "output_tokens", "cache_read_tokens",
                  "cache_write_tokens", "reasoning_tokens", "calls", "cost_usd", "cost_uncached_usd", "latency_s",
                  "tool_calls", "tools_used", "note", "error_kind", "error", "mode", "started_at", "finished_at"]


class BudgetStop(Exception):
    """这次请求可能超出预算，没有发出。"""


class CallCapStop(Exception):
    """达到本次运行的调用次数上限（--max-calls）。"""


class LocalContextTooSmall(Exception):
    """本机 Ollama 的上下文长度太小，请求被截断。"""


@dataclass
class Item:
    task: Dict[str, Any]
    alias: str
    arm: str
    rep: int

    @property
    def item_id(self) -> str:
        return f"{self.task['id']}-{self.alias}-{self.arm}-r{self.rep}"


# ====================================================================== 读配置
def load_tasks() -> List[Dict[str, Any]]:
    return json.loads((BENCH / "tasks.json").read_text(encoding="utf-8"))["tasks"]


def load_models() -> Dict[str, Any]:
    return json.loads((BENCH / "models.json").read_text(encoding="utf-8"))


def skills_text() -> str:
    return (BENCH / "skills_zh.md").read_text(encoding="utf-8").strip()


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(BENCH), capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except Exception:   # noqa: BLE001
        return ""


# ====================================================================== 题目文字
def task_datasets(task_id: str) -> List[str]:
    return data.manifest()["tasks"].get(task_id, [])


def prompt_A(task: Dict[str, Any], data_dir: Path, a_data: str = "csv") -> str:
    text = task["prompt"]
    for name in task_datasets(task["id"]):
        info = data.manifest()["datasets"][name]
        if a_data == "csv":
            text += (f"\n\n数据 {name}（{info['describe']}），CSV 格式，第一行是列名：\n```csv\n"
                     f"{data.csv_text(data_dir, name)}\n```")
        else:
            text += f"\n\n（数据 {name}：{info['describe']}。这里没有附上数据。）"
    return text + scoring.format_request(task["answer_fields"], scoring.example_for(task["reference"]))


def prompt_B(task: Dict[str, Any], loaded: List[Tuple[str, str, List[str]]]) -> str:
    text = task["prompt"]
    for ds_id, name, cols in loaded:
        info = data.manifest()["datasets"][name]
        text += (f"\n\n[数据已导入控制台：数据集编号 {ds_id}，名称 {name}，列：{', '.join(cols)}。{info['describe']}]")
    return text + scoring.format_request(task["answer_fields"], scoring.example_for(task["reference"]))


# ====================================================================== 运行器
class Runner:
    def __init__(self, models: Optional[List[str]] = None, arms: Optional[List[str]] = None, reps: int = 3,
                 tasks: Optional[List[str]] = None, results_dir: Optional[Path] = None, data_dir: Optional[Path] = None,
                 mode: str = "real", fake: Optional[Callable] = None, budgets: Optional[Dict[str, float]] = None,
                 max_calls: Optional[int] = None, a_data: str = "csv", max_retries: int = 2, home: Optional[Path] = None,
                 raw_rows: bool = False, log: Callable[[str], None] = print):
        self.cfg = load_models()
        self.models = models or list(self.cfg["default_models"])
        unknown = [m for m in self.models if m not in self.cfg["models"]]
        if unknown:
            raise SystemExit(f"models.json 里没有这些模型：{', '.join(unknown)}（可选：{', '.join(self.cfg['models'])}）")
        self.arms = arms or ["A", "B"]
        bad = [a for a in self.arms if a not in ARMS]
        if bad:
            raise SystemExit(f"不认识的臂：{', '.join(bad)}（可选 A、B、C）")
        self.reps = int(reps)
        all_tasks = load_tasks()
        if tasks:
            want = set(tasks)
            all_tasks = [t for t in all_tasks if t["id"] in want]
            missing = want - {t["id"] for t in all_tasks}
            if missing:
                raise SystemExit(f"tasks.json 里没有这些题号：{', '.join(sorted(missing))}")
        self.tasks = all_tasks
        self.mode = mode            # real / mock
        self.fake = fake
        self.results_dir = Path(results_dir or DEFAULT_RESULTS)
        self.data_dir = Path(data_dir) if data_dir else self.results_dir / "data"
        self.budgets = dict(self.cfg.get("budgets_usd") or {})
        self.budgets.update(budgets or {})
        self.max_calls = max_calls
        self.a_data = a_data
        self.max_retries = max_retries
        self.home = home
        self.raw_rows = raw_rows
        self.log = log
        self.calls_made = 0
        self.spent: Dict[str, float] = {}
        self.stopped_groups: Dict[str, str] = {}
        self._ctx: Dict[str, Any] = {}
        self._keys_seen: List[str] = []

    # ------------------------------------------------------------------ 路径
    @property
    def results_csv(self) -> Path:
        return self.results_dir / "results.csv"

    @property
    def ledger(self) -> Path:
        return self.results_dir / "ledger.jsonl"

    @property
    def replies(self) -> Path:
        return self.results_dir / "replies.jsonl"

    @property
    def state_file(self) -> Path:
        return self.results_dir / "state.json"

    def mcfg(self, alias: str) -> Dict[str, Any]:
        from spc_lab.studio import ai_providers as P
        c = dict(self.cfg["models"][alias])
        c["kind"] = P.PROVIDERS[c["provider"]]["kind"]
        return c

    # ------------------------------------------------------------------ 计划
    def order(self) -> List[str]:
        """先跑便宜的模型（同一预算组里小模型先跑完，大模型超预算时小模型不受影响）。"""
        def unit(a):
            p = self.cfg["models"][a]["prices"]
            return p["input"] + p["output"]
        return sorted(self.models, key=unit)

    def plan(self) -> List[Item]:
        out = []
        for alias in self.order():
            for rep in range(1, self.reps + 1):
                for arm in self.arms:
                    for t in self.tasks:
                        out.append(Item(t, alias, arm, rep))
        return out

    def plan_hash(self) -> str:
        ids = sorted(i.item_id for i in self.plan())
        return hashlib.sha256("\n".join(ids).encode()).hexdigest()[:12]

    # ------------------------------------------------------------------ 估算（不联网）
    def overhead_text(self, arm: str) -> str:
        from spc_lab.studio import assistant as A
        sp = A.SYSTEM_PROMPT + ("\n\n" + skills_text() if arm == "C" else "")
        return sp + json.dumps(A._openai_tools(), ensure_ascii=False)

    def estimate(self) -> Dict[str, Any]:
        rows = []
        for alias in self.order():
            c = self.mcfg(alias)
            for arm in self.arms:
                lo = {"input": 0.0, "output": 0.0, "cost": 0.0, "calls": 0.0}
                hi = dict(lo)
                for t in self.tasks:
                    if arm == "A":
                        text = A_SYSTEM + (prompt_A(t, self.data_dir, self.a_data)
                                           if not data.missing(self.data_dir, task_datasets(t["id"]))
                                           else t["prompt"] + " " * 3000)
                        e = costs.task_estimate(c, "A", text, "")
                    else:
                        e = costs.task_estimate(c, arm, t["prompt"] + " " * 600, self.overhead_text(arm))
                    for k in lo:
                        lo[k] += e[k][0] * self.reps
                        hi[k] += e[k][1] * self.reps
                rows.append({"alias": alias, "model": c["model"], "group": c["budget_group"], "arm": arm,
                             "n": len(self.tasks) * self.reps, "low": lo, "high": hi})
        groups: Dict[str, List[float]] = {}
        for r in rows:
            g = groups.setdefault(r["group"], [0.0, 0.0])
            g[0] += r["low"]["cost"]
            g[1] += r["high"]["cost"]
        return {"rows": rows, "groups": groups}

    def print_plan(self) -> Dict[str, Any]:
        est = self.estimate()
        n = len(self.plan())
        self.log(f"计划：{len(self.tasks)} 道题 × {self.reps} 次 × {len(self.arms)} 个臂（{'、'.join(self.arms)}）"
                 f" × {len(self.models)} 个模型 = {n} 次作答")
        self.log(f"结果文件夹：{self.results_dir}")
        self.log("")
        self.log("模型                模型 ID                  臂  次数   输入 token（低–高）        输出 token（低–高）      花费美元（低–高）")
        for r in est["rows"]:
            lo, hi = r["low"], r["high"]
            self.log(f"{r['alias']:<18}  {r['model']:<22}  {r['arm']}  {r['n']:>4}   "
                     f"{lo['input'] / 1e6:6.2f}M–{hi['input'] / 1e6:6.2f}M          "
                     f"{lo['output'] / 1e6:6.2f}M–{hi['output'] / 1e6:6.2f}M       "
                     f"{lo['cost']:7.2f}–{hi['cost']:7.2f}")
        self.log("")
        for g, (lo, hi) in est["groups"].items():
            cap = self.budgets.get(g)
            capt = "不花 API 费用" if g == "local" else (f"预算上限 {cap:.2f} 美元" if cap is not None else "没有设预算上限")
            fit = "" if g == "local" or cap is None else ("，高估也在上限内" if hi <= cap else
                                                           ("，低估在上限内、高估超出：可能跑不完，超出时会自动停止" if lo <= cap
                                                            else "，低估也超出上限：请减少题目或模型"))
            self.log(f"  {g}: 估计 {lo:.2f}–{hi:.2f} 美元（{capt}{fit}）")
        self.log("估算方法见 costs.task_estimate；实际花费以服务返回的 token 数和官网单价为准，写在 results.csv 和 ledger.jsonl。")
        return est

    # ------------------------------------------------------------------ 环境（控制台在本进程里运行，不开网页）
    @contextlib.contextmanager
    def console(self) -> Iterator[Any]:
        tmp = None
        env = {}
        if self.home is not None:
            env["SPC_LAB_HOME"] = str(self.home)
        elif self.mode == "mock":
            tmp = tempfile.TemporaryDirectory(prefix="spc-mm-mock-")
            env["SPC_LAB_HOME"] = tmp.name
        patch_env = _mock.patch.dict(os.environ, env)
        patch_env.start()
        try:
            from spc_lab.studio import ai_history
            from spc_lab.studio import assistant as A
            A.SETTINGS.__init__()
            A.CONV.reset()
            orig = A._transport
            A._transport = self._guarded
            # 实验的对话不写进用户的“AI 对话记录”（ai_history）；用量记录（ai_usage）照常写，用来记账和标对错
            with _mock.patch.object(ai_history, "record_turn", lambda *a, **k: False), \
                    _mock.patch.object(ai_history, "archive_current", lambda *a, **k: None), \
                    _mock.patch.object(ai_history, "restore", lambda conv: setattr(conv, "history_loaded", True)):
                try:
                    yield A
                finally:
                    A._transport = orig
                    A.SETTINGS.__init__()
                    A.CONV.reset()
        finally:
            patch_env.stop()
            if tmp is not None:
                tmp.cleanup()

    def configure(self, A, alias: str) -> None:
        c = self.mcfg(alias)
        req = {"provider": c["provider"], "model": c["model"], "base_url": c.get("base_url", "")}
        if self.mode == "mock" and A.PROVIDERS[c["provider"]]["key_required"]:
            req["api_key"] = MOCK_KEY   # 只在本进程内存里
        A.SETTINGS.update(req)

    def key_status(self, A, alias: str) -> Tuple[bool, str]:
        """(能不能用, 说明)。只说来源，不显示密钥本身。"""
        self.configure(A, alias)
        c = self.mcfg(alias)
        info = A.PROVIDERS[c["provider"]]
        if not info["key_required"]:
            return True, "本机服务，不需要密钥"
        if self.mode == "mock":
            return True, "模拟运行，不用密钥"
        key, source = A.SETTINGS.key()
        if key:
            return True, {"env": f"环境变量 {info['env']}", "saved": "控制台保存的密钥", "entered": "本次运行输入的密钥"}.get(source, source)
        return False, (f"没有找到 {info['label']} 的 API 密钥。请先在控制台“AI 助手”页选 {info['label']}、填写密钥并勾选“记住”，"
                       f"或者在运行前设置环境变量 {info['env']}（见 运行步骤.md）。缺密钥时不会开始付费运行。")

    def preflight(self, A) -> List[str]:
        problems = []
        need = sorted({n for t in self.tasks for n in task_datasets(t["id"])})
        miss = data.missing(self.data_dir, need)
        if miss:
            problems.append(f"缺数据文件：{', '.join(miss)}。请先运行 python3 -m spc_lab.experiments.multimodel prepare-data"
                            + (f" --data-dir {self.data_dir}" if self.data_dir != self.results_dir / "data" else ""))
        for alias in self.models:
            ok, why = self.key_status(A, alias)
            if not ok and self.mode == "real":
                problems.append(why)
            else:
                self.log(f"  {alias}：{why}")
        return problems

    # ------------------------------------------------------------------ 记账与预算
    def _ledger_rows(self) -> List[Dict[str, Any]]:
        if not self.ledger.is_file():
            return []
        out = []
        for line in self.ledger.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def _load_spent(self, A) -> None:
        """已花的钱：本结果文件夹的记账（ledger）和控制台用量记录（ai_usage，限本计划的任务编号）里取较大的。"""
        from spc_lab.studio import ai_usage
        ids = {i.item_id for i in self.plan()}
        led: Dict[str, float] = {}
        for r in self._ledger_rows():
            g = r.get("budget_group", "")
            led[g] = led.get(g, 0.0) + float(r.get("cost_budget_usd") or 0)
        use: Dict[str, float] = {}
        try:
            urows = ai_usage.rows()
        except Exception:   # noqa: BLE001
            urows = []
        started = self._state().get("started_local", "")
        for r in urows:
            tid = r.get("task_id") or ""
            if tid not in ids or (started and str(r.get("time", "")) < started):
                continue
            alias = tid.split("-", 1)[1].rsplit("-", 2)[0]
            if alias not in self.cfg["models"]:
                continue
            c = self.cfg["models"][alias]
            g = c["budget_group"]
            use[g] = use.get(g, 0.0) + costs.call_cost(r, c["prices"], force_peak=True)
        for g in set(led) | set(use):
            self.spent[g] = max(led.get(g, 0.0), use.get(g, 0.0))

    def _redact(self, text: str) -> str:
        from spc_lab.studio import ai_providers as P
        for k in self._keys_seen:
            text = P.redact(text, k)
        return text

    def _guarded(self, url: str, headers: Dict[str, str], body: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        """装在 assistant._transport 上：每次真正发请求前查预算和调用次数，发完记账。"""
        ctx = self._ctx
        if not ctx:
            raise RuntimeError("多模型对比运行器：没有当前作答的上下文")
        c, kind, group = ctx["cfg"], ctx["cfg"]["kind"], ctx["cfg"]["budget_group"]
        for hk in ("x-api-key", "Authorization", "api-key"):
            v = headers.get(hk)
            if v:
                v = v[len("Bearer "):] if v.startswith("Bearer ") else v
                if v and v not in self._keys_seen:
                    self._keys_seen.append(v)
        if self.max_calls is not None and self.calls_made >= self.max_calls:
            raise CallCapStop(f"已达到本次运行的调用次数上限 --max-calls {self.max_calls}")
        if c.get("cache") and kind == "anthropic" and "cache_control" not in body:
            body = {**body, "cache_control": {"type": "ephemeral"}}   # 自动提示缓存（官网 Prompt caching：顶层 cache_control）
        upper = costs.call_upper_cost(body, kind, c)
        cap = self.budgets.get(group)
        if group != "local" and cap is not None and self.spent.get(group, 0.0) + upper > cap:
            raise BudgetStop(f"{group} 已花约 {self.spent.get(group, 0.0):.2f} 美元，这次请求最多可能再花 {upper:.2f} 美元，"
                             f"会超过预算上限 {cap:.2f} 美元：不再发请求")
        self.calls_made += 1
        ctx["calls"] += 1
        t0 = time.monotonic()
        err = ""
        r: Any = None
        try:
            if self.fake is not None:      # 测试里替换的假服务（参数多一个 ctx）
                r = self.fake(url, headers, body, timeout, ctx)
            elif self.mode == "mock":
                r = mock_transport(url, headers, body, timeout, ctx)
            else:
                from spc_lab.studio import assistant as A
                r = A._urllib_post(url, headers, body, timeout)
            return r
        except Exception as e:   # noqa: BLE001
            err = self._redact(str(e))[:300]
            raise
        finally:
            from spc_lab.studio import ai_usage
            u = ai_usage.extract(kind, r) if r is not None else {k: None for k in
                                                                 ("input_tokens", "output_tokens", "cache_read_tokens",
                                                                  "cache_write_tokens", "reasoning_tokens")}
            if r is not None and kind != "anthropic":
                u = _deepseek_cache(u, r)
            cost = costs.call_cost(u, c["prices"])
            cost_b = costs.call_cost(u, c["prices"], force_peak=True)
            # 失败的请求服务一般不收费；没有 token 数时按 0 记，不估算
            self.spent[group] = self.spent.get(group, 0.0) + cost_b
            row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "item_id": ctx["item_id"], "alias": ctx["alias"],
                   "model": c["model"], "provider": c["provider"], "budget_group": group, "call_no": ctx["calls"],
                   **u, "cost_usd": round(cost, 8), "cost_budget_usd": round(cost_b, 8),
                   "cost_uncached_usd": round(costs.uncached_cost(u, c["prices"]), 8),
                   "upper_estimate_usd": round(upper, 6), "latency_s": round(time.monotonic() - t0, 3),
                   "ok": not err, "error": err, "mode": self.mode}
            ctx["usage"].append(row)
            with open(self.ledger, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if (r is not None and kind == "ollama" and c.get("min_context") and ctx.get("arm") in ("B", "C")
                    and u.get("input_tokens") is not None):
                lo, _ = costs.estimate_tokens(json.dumps(body, ensure_ascii=False), "other")
                if lo > 3500 and u["input_tokens"] < 0.6 * lo:
                    ctx["context_problem"] = (lo, u["input_tokens"])

    # ------------------------------------------------------------------ 结果文件
    def _state(self) -> Dict[str, Any]:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_state(self) -> None:
        st = self._state()
        if not st:
            st = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "started_local": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "runs": []}
        st["runs"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "mode": self.mode, "git": _git_commit(),
                           "models": {a: {k: self.cfg["models"][a][k] for k in ("provider", "model", "prices", "source")}
                                      for a in self.models},
                           "arms": self.arms, "reps": self.reps, "tasks": [t["id"] for t in self.tasks],
                           "budgets_usd": self.budgets, "max_calls": self.max_calls, "a_data": self.a_data,
                           "plan_hash": self.plan_hash()})
        self.state_file.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")

    def _append_result(self, row: Dict[str, Any]) -> None:
        import csv
        new = not self.results_csv.is_file()
        with open(self.results_csv, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=RESULT_COLUMNS, extrasaction="ignore", lineterminator="\n")
            if new:
                w.writeheader()
            w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in RESULT_COLUMNS})

    # ------------------------------------------------------------------ 一次作答
    def _load_data(self, A, task) -> List[Tuple[str, str, List[str]]]:
        from spc_lab.studio.store import STORE
        STORE.clear()
        out = []
        for name in task_datasets(task["id"]):
            cols = data.columns(self.data_dir, name)
            ds = STORE.add(name, cols, "imported", {"origin": "multimodel benchmark"})
            out.append((ds.id, ds.name, list(ds.columns)))
        return out

    def run_item(self, A, item: Item) -> Dict[str, Any]:
        from spc_lab.studio import ai_usage
        c = self.mcfg(item.alias)
        self.configure(A, item.alias)
        A.CONV.reset()
        self._ctx = {"item_id": item.item_id, "alias": item.alias, "cfg": c, "arm": item.arm, "task": item.task,
                     "calls": 0, "usage": []}
        started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        t0 = time.monotonic()
        row: Dict[str, Any] = {"item_id": item.item_id, "task": item.task["id"], "category": item.task["category"],
                               "model_alias": item.alias, "model": c["model"], "provider": c["provider"],
                               "arm": item.arm, "rep": item.rep, "mode": self.mode, "started_at": started}
        reply, steps, note, stop = "", [], None, None
        try:
            if item.arm == "A":
                with ai_usage.scope("multimodel/A", item.item_id):
                    reply, note = A.llm_chat_full(prompt_A(item.task, self.data_dir, self.a_data), system=A_SYSTEM,
                                                  max_tokens=int(c.get("max_output_tokens") or 16000))
            else:
                loaded = self._load_data(A, item.task)
                msg = prompt_B(item.task, loaded)
                sys_prompt = A.SYSTEM_PROMPT + ("\n\n" + skills_text() if item.arm == "C" else "")
                with ai_usage.scope("multimodel/" + item.arm, item.item_id), \
                        _mock.patch.object(A, "SYSTEM_PROMPT", sys_prompt):
                    r = A.chat({"message": msg, "raw_rows": self.raw_rows})
                reply, note, steps = r.get("reply") or "", r.get("note"), r.get("steps") or []
                note = "length" if note and "截断" in note else ("refusal" if note and "拒绝" in note else note)
            sc = scoring.score(item.task, reply)
            row.update(status="done", correct=sc["correct"],
                       answer_json=json.dumps(sc["answer"], ensure_ascii=False) if sc["answer"] is not None else "",
                       field_ok_json=json.dumps(sc["field_ok"], ensure_ascii=False),
                       rel_err_json=json.dumps(sc["rel_err"], ensure_ascii=False),
                       error_kind=sc["error_kind"] if not sc["correct"] else "",
                       note=note or "")
            if not sc["correct"] and note in ("length", "refusal"):
                row["error_kind"] = note
            if self._ctx.get("context_problem"):
                lo, got = self._ctx["context_problem"]
                row.update(status="error", error_kind="local_context",
                           error=f"Ollama 只收到约 {got} 个 token（请求约 {lo} 个以上）：上下文长度太小")
                stop = LocalContextTooSmall(row["error"])
        except BudgetStop as e:
            row.update(status="budget_stop", error_kind="budget", error=str(e))
            stop = e
        except CallCapStop as e:
            row.update(status="call_cap", error_kind="max_calls", error=str(e))
            stop = e
        except Exception as e:   # noqa: BLE001 —— 网络、服务报错等：记下来，续跑时重试
            from spc_lab.studio import ai_providers as P
            code = getattr(e, "code", None)
            row.update(status="error", error_kind=f"http_{code}" if code else type(e).__name__,
                       error=self._redact(str(e))[:300])
            if isinstance(e, P.AssistantError) and code in (401, 403):
                stop = e
        u = self._ctx["usage"]
        tot = lambda k: sum(int(x.get(k) or 0) for x in u)   # noqa: E731
        row.update(input_tokens=tot("input_tokens"), output_tokens=tot("output_tokens"),
                   cache_read_tokens=tot("cache_read_tokens"), cache_write_tokens=tot("cache_write_tokens"),
                   reasoning_tokens=tot("reasoning_tokens"), calls=len(u),
                   cost_usd=round(sum(float(x["cost_usd"]) for x in u), 8),
                   cost_uncached_usd=round(sum(float(x["cost_uncached_usd"]) for x in u), 8),
                   latency_s=round(time.monotonic() - t0, 2), tool_calls=len(steps),
                   tools_used=";".join(str(s.get("tool")) for s in steps),
                   finished_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        self._append_result(row)
        with open(self.replies, "a", encoding="utf-8") as f:
            f.write(json.dumps({"item_id": item.item_id, "status": row["status"], "reply": reply,
                                "steps": [{"tool": s.get("tool"), "input": s.get("input"), "ok": s.get("ok"),
                                           "result": str(s.get("result"))[:3000]} for s in steps]},
                               ensure_ascii=False, default=str) + "\n")
        if row["status"] == "done":
            try:   # 把对 / 错写回控制台的用量记录（/api/ai/usage 的 mark）
                ai_usage.usage_api({"action": "mark", "task_id": item.item_id, "correct": bool(row["correct"]),
                                    "note": "多模型对比自动评分" + (f"（{row['error_kind']}）" if row.get("error_kind") else "")})
            except Exception:   # noqa: BLE001
                pass
        self._ctx = {}
        row["_stop"] = stop
        return row

    # ------------------------------------------------------------------ 主循环
    def run(self, confirm: Callable[[str], bool] = None) -> int:
        self.results_dir.mkdir(parents=True, exist_ok=True)
        with self.console() as A:
            self.log("检查运行条件：")
            problems = self.preflight(A)
            if problems:
                self.log("\n不能开始：")
                for p in problems:
                    self.log("  - " + p)
                return 2
            if self.mode == "real" and "local" in {self.cfg["models"][m]["budget_group"] for m in self.models}:
                why = self._check_ollama(A)
                if why:
                    self.log("\n不能开始：\n  - " + why)
                    return 2
            est = self.print_plan()
            self._load_spent(A)
            for g, v in self.spent.items():
                if v:
                    self.log(f"  {g}: 本结果文件夹里之前已经花了约 {v:.2f} 美元（计入预算）")
            if self.mode == "real" and confirm is not None:
                if not confirm("这是付费运行，会用你的 API 额度。确认开始请输入 yes："):
                    self.log("没有开始。")
                    return 1
            self._write_state()
            prev = report.latest(report.read_results(self.results_csv))
            done = {r["item_id"] for r in prev if report.finished(r)}
            attempts: Dict[str, int] = {}
            for r in report.read_results(self.results_csv):
                attempts[r["item_id"]] = attempts.get(r["item_id"], 0) + 1
            plan = self.plan()
            todo = [i for i in plan if i.item_id not in done]
            self.log(f"\n开始：共 {len(plan)} 次，之前已完成 {len(plan) - len(todo)} 次，这次要做 {len(todo)} 次。\n")
            for k, item in enumerate(todo, 1):
                group = self.cfg["models"][item.alias]["budget_group"]
                if group in self.stopped_groups:
                    continue
                if attempts.get(item.item_id, 0) > self.max_retries:
                    self.log(f"[{k}/{len(todo)}] {item.item_id}：已经失败 {attempts[item.item_id]} 次，跳过（--max-retries）")
                    continue
                row = self.run_item(A, item)
                mark = {"done": "对" if row.get("correct") else "错"}.get(row["status"], row["status"])
                self.log(f"[{k}/{len(todo)}] {item.item_id}：{mark}  token {row['input_tokens']}/{row['output_tokens']}"
                         f"  {row['cost_usd']:.4f} 美元  {row['latency_s']} 秒"
                         + (f"  {row['error_kind']}" if row.get("error_kind") else ""))
                stop = row.get("_stop")
                if isinstance(stop, CallCapStop):
                    self.log("\n" + str(stop) + "。下次运行同一条命令会从这里接着做。")
                    break
                if stop is not None:
                    self.stopped_groups[group] = str(stop)
                    self.log(f"\n停止 {group} 的后续作答：{row['error']}\n")
            self.write_summary(A)
        if self.stopped_groups:
            self.log("\n有服务提前停止：")
            for g, why in self.stopped_groups.items():
                self.log(f"  {g}: {self._redact(why)}")
        self.log(f"\n结果在 {self.results_dir}：results.csv（每次作答一行）、summary.md、summary_by_model_arm.csv、"
                 f"summary_by_category.csv、ledger.jsonl（每次 API 调用一行）、replies.jsonl（回答原文）。")
        return 0

    def _check_ollama(self, A) -> Optional[str]:
        """真实运行前确认本机 Ollama 开着、模型已下载（只访问本机 localhost）。"""
        for alias in self.models:
            c = self.mcfg(alias)
            if c["provider"] != "ollama":
                continue
            base = (c.get("base_url") or A.PROVIDERS["ollama"]["base_url"]).rstrip("/")
            try:
                tags = A._get_transport(base + "/api/tags", {}, 10)
            except Exception:   # noqa: BLE001
                return f"连不上本机的 Ollama（{base}）：请先打开 Ollama 应用，再运行。"
            names = {m.get("name") or m.get("model") for m in (tags or {}).get("models", []) if isinstance(m, dict)}
            if c["model"] not in names and c["model"] + ":latest" not in names:
                return f"本机 Ollama 里还没有模型 {c['model']}：请先在终端运行 ollama pull {c['model']}。"
        return None

    def write_summary(self, A=None) -> None:
        rows = report.read_results(self.results_csv)
        overall = report.summarize(rows)
        cats = report.summarize(rows, by_category=True)
        report.write_csv(self.results_dir / "summary_by_model_arm.csv", overall, report.SUMMARY_COLUMNS)
        report.write_csv(self.results_dir / "summary_by_category.csv", cats, report.SUMMARY_COLUMNS)
        latest = report.latest(rows)
        meta = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": ",".join(sorted({r.get("mode", "") for r in latest})),
                "done": sum(1 for r in latest if report.finished(r)), "planned": len(self.plan())}
        (self.results_dir / "summary.md").write_text(report.markdown(overall, cats, meta), encoding="utf-8")
        if A is not None:
            try:   # 控制台用量记录里本计划的行（导出 CSV，与 ledger 互相核对）
                from spc_lab.studio import ai_usage
                ids = {i.item_id for i in self.plan()}
                urows = [r for r in ai_usage.rows() if r.get("task_id") in ids]
                (self.results_dir / "usage_export.csv").write_text(ai_usage.to_csv(urows), encoding="utf-8")
            except Exception:   # noqa: BLE001
                pass


def _deepseek_cache(u: Dict[str, Any], r: Any) -> Dict[str, Any]:
    """DeepSeek 在 usage 里用 prompt_cache_hit_tokens 报缓存命中（官网 KV Cache 指南）。"""
    uu = r.get("usage") if isinstance(r, dict) and isinstance(r.get("usage"), dict) else {}
    if u.get("cache_read_tokens") is None and isinstance(uu.get("prompt_cache_hit_tokens"), int):
        u = dict(u, cache_read_tokens=uu["prompt_cache_hit_tokens"])
    return u


# ====================================================================== 假的 AI 服务（--mock）
def mock_transport(url: str, headers: Dict[str, str], body: Dict[str, Any], timeout: float,
                   ctx: Dict[str, Any]) -> Dict[str, Any]:
    """不联网的假服务：B 臂先调用一次 list_datasets，再给答案；A 臂直接给答案。
    答案由参考答案按题号和臂确定地“弄错”一部分，只用来检查流程（评分、记账、汇总），数字没有意义。"""
    task = ctx["task"]
    arm = ctx["arm"]
    kind = ctx["cfg"]["kind"]
    seed = int(hashlib.sha256(ctx["item_id"].encode()).hexdigest()[:8], 16)
    wrong = (seed % 100) < (55 if arm == "A" else 20)
    ans = {}
    for k, v in task["reference"].items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            ans[k] = float(v) * (1.1 if wrong else 1.0)
        else:
            ans[k] = v
    text = "（模拟回答）\n```json\n" + json.dumps(ans, ensure_ascii=False) + "\n```"
    n_in = len(json.dumps(body, ensure_ascii=False)) // 3
    has_tools = bool(body.get("tools"))
    if kind == "anthropic":
        msgs = body.get("messages") or []
        done_tool = any(isinstance(m.get("content"), list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                                   for b in m["content"]) for m in msgs)
        usage = {"input_tokens": max(1, n_in // 4), "output_tokens": 120, "cache_read_input_tokens": n_in // 2,
                 "cache_creation_input_tokens": n_in - n_in // 4 - n_in // 2}
        if has_tools and not done_tool and body.get("tool_choice", {}).get("type") != "none":
            return {"content": [{"type": "text", "text": "先看看数据。"},
                                {"type": "tool_use", "id": "toolu_mock1", "name": "list_datasets", "input": {}}],
                    "stop_reason": "tool_use", "usage": usage}
        return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "usage": usage}
    msgs = body.get("messages") or []
    done_tool = any(m.get("role") == "tool" for m in msgs)
    usage = {"prompt_tokens": n_in, "completion_tokens": 150}
    if ctx["cfg"]["provider"] == "deepseek":
        usage.update(prompt_cache_hit_tokens=n_in // 2, prompt_cache_miss_tokens=n_in - n_in // 2)
    if has_tools and not done_tool and body.get("tool_choice") != "none":
        msg = {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_mock1", "type": "function", "function": {"name": "list_datasets", "arguments": "{}"}}]}
        if ctx["cfg"]["provider"] == "deepseek":
            msg["reasoning_content"] = "（模拟的思考内容）"
        return {"choices": [{"message": msg, "finish_reason": "tool_calls"}], "usage": usage}
    if ctx["cfg"]["provider"] == "deepseek" and has_tools:
        prev = [m for m in msgs if m.get("role") == "assistant" and m.get("tool_calls")]
        if prev and not all(m.get("reasoning_content") for m in prev):
            # DeepSeek 思考模式：带工具时必须把 reasoning_content 传回，否则返回 400（官网 Thinking Mode 指南）
            from spc_lab.studio.assistant import _HTTPFail
            raise _HTTPFail(400, "reasoning_content must be passed back")
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": usage}
