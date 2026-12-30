"""多模型对比运行器：评分、记账与预算停止、断点续跑、密钥处理（密钥不进任何输出）、试算不联网、数据转换。
全部用假的 AI 服务（Anthropic 格式和 OpenAI 兼容格式；DeepSeek、Ollama 都走 OpenAI 兼容格式），不发任何真实请求。"""
import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy as np  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.experiments.multimodel import costs, data, report, runner, scoring
    from spc_lab.studio import ai_usage
    from spc_lab.studio import assistant as A

SECRET = "sk-ant-test-SECRET-0123456789abcdef"


def ref(task_id):
    return next(t for t in runner.load_tasks() if t["id"] == task_id)


def answer_text(task, scale=1.0, extra=""):
    ans = {k: (v * scale if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
           for k, v in task["reference"].items()}
    return f"计算如下。{extra}\n```json\n{json.dumps(ans, ensure_ascii=False)}\n```"


class AnthropicFake:
    """Anthropic Messages 格式：带工具时第一轮先调用 list_datasets。"""

    def __init__(self, scale=1.0, usage=None, error=None):
        self.scale, self.calls, self.error = scale, [], error
        self.usage = usage or {"input_tokens": 1000, "output_tokens": 200}

    def __call__(self, url, headers, body, timeout, ctx):
        self.calls.append({"url": url, "headers": dict(headers), "body": json.loads(json.dumps(body))})
        if self.error:
            raise self.error
        msgs = body["messages"]
        done = any(isinstance(m["content"], list) and any(b.get("type") == "tool_result" for b in m["content"])
                   for m in msgs)
        if body.get("tools") and not done:
            return {"content": [{"type": "tool_use", "id": "t1", "name": "list_datasets", "input": {}}],
                    "stop_reason": "tool_use", "usage": self.usage}
        return {"content": [{"type": "text", "text": answer_text(ctx["task"], self.scale)}], "stop_reason": "end_turn",
                "usage": self.usage}


class OpenAIFake:
    """OpenAI chat/completions 格式（DeepSeek、Ollama 用的格式）；deepseek=True 时像 DeepSeek 思考模式那样要求传回 reasoning_content。"""

    def __init__(self, scale=1.0, deepseek=False):
        self.scale, self.deepseek, self.calls = scale, deepseek, []

    def __call__(self, url, headers, body, timeout, ctx):
        self.calls.append({"url": url, "headers": dict(headers), "body": json.loads(json.dumps(body))})
        msgs = body["messages"]
        n = len(json.dumps(body, ensure_ascii=False)) // 2     # 像真的服务一样，提示越长 token 越多（本机上下文检查用）
        usage = {"prompt_tokens": n, "completion_tokens": 300, "prompt_cache_hit_tokens": n // 2}
        if body.get("tools") and not any(m["role"] == "tool" for m in msgs):
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "list_datasets", "arguments": "{}"}}]}
            if self.deepseek:
                msg["reasoning_content"] = "思考"
            return {"choices": [{"message": msg, "finish_reason": "tool_calls"}], "usage": usage}
        if self.deepseek and body.get("tools"):
            for m in msgs:
                if m["role"] == "assistant" and m.get("tool_calls") and m.get("reasoning_content") != "思考":
                    raise A._HTTPFail(400, "reasoning_content must be passed back")
        return {"choices": [{"message": {"role": "assistant", "content": answer_text(ctx["task"], self.scale)},
                             "finish_reason": "stop"}], "usage": usage}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ScoringTests(unittest.TestCase):
    def test_extract_fenced_and_bare(self):
        t = ref("T07")
        self.assertTrue(scoring.score(t, answer_text(t))["correct"])
        bare = '答：{"Center": 74.0012, "UCL": "74.0143", "lcl": 73.988, "beyond": "37, 38, 39"}'
        s = scoring.score(t, bare)
        self.assertTrue(s["correct"], s)
        # 最后一个、字段最多的对象为准
        two = '先猜 {"center": 1} 最后 {"center": 74.0012, "ucl": 74.0143, "lcl": 73.988, "beyond": [39, 38, 37]}'
        self.assertTrue(scoring.score(t, two)["correct"])

    def test_tolerance_lists_strings_and_missing(self):
        t = ref("T01")
        self.assertTrue(scoring.score(t, json.dumps({"arl0": 370.398 * 1.0049, "arl1_d1": 43.8947}))["correct"])
        self.assertFalse(scoring.score(t, json.dumps({"arl0": 370.398 * 1.006, "arl1_d1": 43.8947}))["correct"])
        s = scoring.score(t, json.dumps({"arl0": 370.4}))
        self.assertEqual((s["correct"], s["error_kind"]), (False, "missing_field"))
        self.assertEqual(scoring.score(t, "没有 JSON")["error_kind"], "no_json")
        t12 = ref("T12")
        self.assertTrue(scoring.score(t12, json.dumps({"ucl": 14.0903, "beyond": "无"}))["correct"])
        self.assertFalse(scoring.score(t12, json.dumps({"ucl": 14.0903, "beyond": [3]}))["correct"])
        t23 = ref("T23")
        self.assertTrue(scoring.score(t23, json.dumps({"ewma_arl1": 28.3, "cusum_arl1": 35.2, "faster": " ewma "}))["correct"])
        self.assertFalse(scoring.score(t23, json.dumps({"ewma_arl1": 28.3, "cusum_arl1": 35.2, "faster": "CUSUM"}))["correct"])
        self.assertFalse(scoring.score(t, json.dumps({"arl0": "约 370", "arl1_d1": 43.89}))["correct"])

    def test_format_request_hides_reference(self):
        t = ref("T05")
        text = scoring.format_request(t["answer_fields"], scoring.example_for(t["reference"]))
        self.assertIn('"h"', text)
        self.assertNotIn("4.77", text)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class CostTests(unittest.TestCase):
    def test_cache_tier_and_offpeak(self):
        p = {"input": 4.0, "output": 20.0, "cache_write": 5.0, "cache_read": 0.2}
        u = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_tokens": 600_000, "cache_write_tokens": 300_000}
        self.assertAlmostEqual(costs.call_cost(u, p), (100_000 * 4 + 100_000 * 20 + 600_000 * 0.2 + 300_000 * 5) / 1e6)
        self.assertAlmostEqual(costs.uncached_cost(u, p), (1_000_000 * 4 + 100_000 * 20) / 1e6)
        h = {"input": 0.1, "output": 0.5, "long_context": {"threshold": 100000, "input": 0.5, "output": 2.5}}
        self.assertAlmostEqual(costs.call_cost({"input_tokens": 200_000, "output_tokens": 0}, h), 0.1)
        d = {"input": 1.0, "output": 2.0, "offpeak_factor": 0.5, "peak_utc": [[1, 4]], "peak_weekdays_only": True}
        import calendar
        mon_peak = calendar.timegm((2026, 12, 21, 2, 0, 0))     # 周一 02:00 UTC
        mon_off = calendar.timegm((2026, 12, 21, 12, 0, 0))
        sat = calendar.timegm((2026, 12, 26, 2, 0, 0))
        u2 = {"input_tokens": 1_000_000, "output_tokens": 0}
        self.assertAlmostEqual(costs.call_cost(u2, d, when=mon_peak), 1.0)
        self.assertAlmostEqual(costs.call_cost(u2, d, when=mon_off), 0.5)
        self.assertAlmostEqual(costs.call_cost(u2, d, when=sat), 0.5)
        self.assertAlmostEqual(costs.call_cost(u2, d, when=mon_off, force_peak=True), 1.0)

    def test_upper_estimate_is_conservative(self):
        cfg = runner.load_models()["models"]["claude-large"]
        body = {"model": "x", "max_tokens": 16000, "messages": [{"role": "user", "content": "题目" * 500}],
                "tools": A._anthropic_tools(), "system": A.SYSTEM_PROMPT}
        up = costs.call_upper_cost(body, "anthropic", cfg)
        self.assertGreater(up, 16000 * 20 / 1e6)
        lo, hi = costs.estimate_tokens("中文" * 100 + "abcd" * 100, "claude")
        self.assertLess(lo, hi)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DataTests(unittest.TestCase):
    def test_r_source_frame(self):
        src = ('demo <- data.frame(a = c(1, 2.5, -3), g = gl(1, 3, labels = c("u")),\n'
               '  f = factor(c(2, 1, 2), levels=1:2, labels = c("A", "B")), id = rep.int(1:3, 1),\n'
               '  d = rep(c(0.5, 1), each = 1, times = 1)[1:1] )')
        with self.assertRaises(data.DataError):   # 不支持的写法（下标）一律报错，不会去“执行”
            data.r_source_frame(src)
        src = ('demo <- data.frame(a = c(1, 2.5, -3), g = gl(1, 3, labels = c("u")),\n'
               '  f = factor(c(2, 1, 2), levels=1:2, labels = c("A", "B")), id = rep.int(1:3, 1),\n'
               '  d = rep(c(0.5, 1, 2), each = 1, times = 1))')
        fr = data.r_source_frame(src)
        self.assertEqual(fr["a"], [1.0, 2.5, -3.0])
        self.assertEqual(fr["g"], ["u", "u", "u"])
        self.assertEqual(fr["f"], ["B", "A", "B"])
        self.assertEqual(fr["id"], [1.0, 2.0, 3.0])
        self.assertIn("a,g,f,id,d\n1,u,B,1,0.5", data.frame_text(fr))
        with self.assertRaises(data.DataError):
            data.r_source_frame('x <- system("rm -rf /")')

    def test_hash_mismatch_refused(self):
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td) / "raw.R"
            raw.write_text('x <- data.frame(a = c(1, 2))', encoding="utf-8")
            info = {"sha256": "0" * 64, "format": "r_source", "rows": 2}
            with self.assertRaises(data.DataError):
                data.convert("x", info, raw, Path(td))
            self.assertFalse((Path(td) / "x.csv").exists())

    def test_task_set_unchanged_and_consistent(self):
        import hashlib
        for line in (data.BENCH / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
            digest, name = line.split()
            self.assertEqual(hashlib.sha256((data.BENCH / name).read_bytes()).hexdigest(), digest, name)
        refs = json.loads((data.BENCH / "reference_answers.json").read_text(encoding="utf-8"))
        tasks = runner.load_tasks()
        self.assertEqual(len(tasks), 23)
        for t in tasks:
            self.assertEqual(t["reference"], refs[t["id"]])
            self.assertEqual(sorted(t["answer_fields"]), sorted(t["reference"]))

    def test_manifest_covers_tasks(self):
        m = data.manifest()
        for tid, names in m["tasks"].items():
            self.assertIn(tid, {t["id"] for t in runner.load_tasks()})
            for n in names:
                self.assertIn(n, m["datasets"])
                self.assertEqual(len(m["datasets"][n]["sha256"]), 64)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class RunnerBase(unittest.TestCase):   # 子类继承这个跳过条件
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.res = self.root / "results"
        self.datadir = self.root / "data"
        self.datadir.mkdir()
        # 合成的小数据（不是真实数据），只用来检查“B 臂把数据载入控制台”这一步
        with open(self.datadir / "sleep.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["extra", "group", "ID"])
            for i in range(20):
                w.writerow([i * 0.1, 1 + i // 10, 1 + i % 10])
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.out = []

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def make(self, **kw):
        kw.setdefault("results_dir", self.res)
        kw.setdefault("data_dir", self.datadir)
        kw.setdefault("home", self.home)
        kw.setdefault("log", self.out.append)
        return runner.Runner(**kw)

    def rows(self):
        return report.read_results(self.res / "results.csv")

    def all_output_text(self):
        parts = ["\n".join(self.out)]
        for p in self.res.rglob("*"):
            if p.is_file():
                parts.append(p.read_text(encoding="utf-8", errors="replace"))
        for p in self.home.rglob("*") if self.home.exists() else []:
            if p.is_file():
                parts.append(p.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(parts)


class RunnerTests(RunnerBase):
    def test_anthropic_format_end_to_end_scoring_and_marks(self):
        fake = AnthropicFake()
        r = self.make(models=["claude-small"], tasks=["T01", "T16"], reps=1, mode="mock", fake=fake)
        self.assertEqual(r.run(), 0)
        rows = {x["item_id"]: x for x in self.rows()}
        self.assertEqual(set(rows), {"T01-claude-small-A-r1", "T16-claude-small-A-r1", "T01-claude-small-B-r1",
                                     "T16-claude-small-B-r1"})
        self.assertTrue(all(x["status"] == "done" and x["correct"] == "True" for x in rows.values()))
        b = rows["T16-claude-small-B-r1"]
        self.assertEqual((b["calls"], b["tool_calls"], b["tools_used"]), ("2", "1", "list_datasets"))
        # B 臂的题目里写了数据集编号，数据真的在控制台里
        b_body = [c for c in fake.calls if c["body"].get("tools") and "sleep" in json.dumps(c["body"])][0]["body"]
        self.assertIn("数据已导入控制台：数据集编号 d", json.dumps(b_body, ensure_ascii=False))
        self.assertEqual(len(b_body["messages"]), 1)
        # 平台臂默认开 Anthropic 自动缓存
        self.assertEqual(b_body.get("cache_control"), {"type": "ephemeral"})
        # A 臂不带工具，B 臂用控制台的系统提示和功能说明
        a_body = [c for c in fake.calls if not c["body"].get("tools")][0]["body"]
        self.assertIn("没有任何工具", a_body["system"])
        self.assertIn("SPC 科研控制台", json.dumps(b_body["system"], ensure_ascii=False))
        # 用量记录：每个任务编号都有调用、并被标为对
        with mock.patch.dict(os.environ, {"SPC_LAB_HOME": str(self.home)}):
            urows = ai_usage.rows()
        self.assertEqual({u["task_id"] for u in urows}, set(rows))
        self.assertTrue(all(u["correct"] is True for u in urows))
        self.assertTrue((self.res / "summary.md").is_file())
        summ = report.read_results(self.res / "summary_by_model_arm.csv")
        self.assertEqual({(s["arm"], s["accuracy"]) for s in summ}, {("A", "1.0"), ("B", "1.0")})
        # 实验对话不进用户的 AI 对话记录
        self.assertFalse((self.home / "ai_history.json").exists())

    def test_openai_format_deepseek_and_ollama(self):
        fake = OpenAIFake(scale=1.5, deepseek=True)
        r = self.make(models=["deepseek", "local"], tasks=["T03"], reps=1, mode="mock", fake=fake)
        self.assertEqual(r.run(), 0)
        rows = self.rows()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(x["status"] == "done" and x["correct"] == "False" for x in rows), rows)
        self.assertTrue(all(x["error_kind"] == "" for x in rows))   # 答错但格式对
        urls = {c["url"] for c in fake.calls}
        self.assertIn("https://api.deepseek.com/chat/completions", urls)
        self.assertIn("http://localhost:11434/v1/chat/completions", urls)
        led = [json.loads(x) for x in (self.res / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
        ds = [x for x in led if x["alias"] == "deepseek"]
        self.assertTrue(all(x["cache_read_tokens"] > 0 for x in ds))
        self.assertTrue(all(x["cost_usd"] == 0 for x in led if x["alias"] == "local"))

    def test_budget_stop_before_exceeding(self):
        big = {"input_tokens": 50_000, "output_tokens": 200_000}    # Haiku：0.005 + 0.1 = 0.105 美元一次
        fake = AnthropicFake(usage=big)
        ofake = OpenAIFake()

        def both(url, headers, body, timeout, ctx):
            return (fake if ctx["cfg"]["kind"] == "anthropic" else ofake)(url, headers, body, timeout, ctx)
        r = self.make(models=["claude-small", "local"], tasks=["T01", "T03", "T05"], reps=1, arms=["A"], mode="mock",
                      fake=both, budgets={"anthropic": 0.215})
        self.assertEqual(r.run(), 0)
        rows = self.rows()
        anth = [x for x in rows if x["model_alias"] == "claude-small"]
        self.assertEqual([x["status"] for x in anth], ["done", "done", "budget_stop"])
        self.assertEqual(len(fake.calls), 2)      # 第三次没有发出
        spent = sum(float(x["cost_usd"]) for x in anth)
        self.assertLessEqual(spent, 0.215)
        self.assertTrue(all(x["status"] == "done" for x in rows if x["model_alias"] == "local"))  # 本机模型不受影响
        # 再运行：之前花的钱仍计入预算，不会再发请求
        fake.calls.clear()
        r2 = self.make(models=["claude-small"], tasks=["T01", "T03", "T05"], reps=1, arms=["A"], mode="mock", fake=both,
                       budgets={"anthropic": 0.215})
        r2.run()
        self.assertEqual(len(fake.calls), 0)

    def test_resume_after_interruption(self):
        fake = AnthropicFake()
        r = self.make(models=["claude-small"], tasks=["T01", "T03", "T05"], reps=2, arms=["A"], mode="mock", fake=fake,
                      max_calls=4)
        r.run()
        done = [x for x in self.rows() if x["status"] == "done"]
        self.assertEqual(len(done), 4)
        self.assertEqual(self.rows()[-1]["status"], "call_cap")
        r2 = self.make(models=["claude-small"], tasks=["T01", "T03", "T05"], reps=2, arms=["A"], mode="mock", fake=fake)
        r2.run()
        self.assertEqual(len(fake.calls), 6)      # 只补做了没做完的 2 次
        latest = report.latest(self.rows())
        self.assertEqual(len(latest), 6)
        self.assertTrue(all(report.finished(x) for x in latest))
        self.assertEqual(sum(1 for x in report.summarize(self.rows())), 1)
        self.assertEqual(report.summarize(self.rows())[0]["n"], 6)

    def test_network_error_retried_on_resume_then_given_up(self):
        err = A.AssistantError("连不上 AI 服务（网络连接失败）")
        fake = AnthropicFake(error=err)
        for _ in range(4):
            self.make(models=["claude-small"], tasks=["T01"], reps=1, arms=["A"], mode="mock", fake=fake,
                      max_retries=2).run()
        self.assertEqual(len(fake.calls), 3)      # 第一次 + 重试 2 次，之后跳过
        self.assertTrue(all(x["status"] == "error" for x in self.rows()))


class KeyTests(RunnerBase):
    def test_paid_run_refused_without_key(self):
        fake = AnthropicFake()
        r = self.make(models=["claude-small"], tasks=["T01"], reps=1, mode="real", fake=fake)
        self.assertEqual(r.run(confirm=lambda m: True), 2)
        self.assertEqual(fake.calls, [])
        self.assertTrue(any("没有找到" in line and "ANTHROPIC_API_KEY" in line for line in self.out), self.out)

    def test_key_used_but_never_written_or_printed(self):
        os.environ["ANTHROPIC_API_KEY"] = SECRET
        fake = AnthropicFake()
        r = self.make(models=["claude-small"], tasks=["T01", "T16"], reps=1, mode="real", fake=fake)
        self.assertEqual(r.run(confirm=lambda m: True), 0)
        self.assertTrue(fake.calls)
        self.assertTrue(all(c["headers"].get("x-api-key") == SECRET for c in fake.calls))
        self.assertTrue(any("环境变量 ANTHROPIC_API_KEY" in line for line in self.out))
        text = self.all_output_text()
        self.assertNotIn(SECRET, text)
        self.assertNotIn(SECRET[8:24], text)

    def test_key_in_error_message_is_redacted(self):
        os.environ["ANTHROPIC_API_KEY"] = SECRET
        fake = AnthropicFake(error=A._HTTPFail(401, f"invalid x-api-key {SECRET}"))
        r = self.make(models=["claude-small"], tasks=["T01", "T03"], reps=1, arms=["A"], mode="real", fake=fake)
        r.run(confirm=lambda m: True)
        rows = self.rows()
        self.assertEqual(rows[0]["error_kind"], "http_401")
        self.assertEqual(len(rows), 1)            # 401：密钥不对，停止这个服务的后续作答
        self.assertNotIn(SECRET, self.all_output_text())

    def test_confirmation_required(self):
        os.environ["ANTHROPIC_API_KEY"] = SECRET
        fake = AnthropicFake()
        r = self.make(models=["claude-small"], tasks=["T01"], reps=1, mode="real", fake=fake)
        self.assertEqual(r.run(confirm=lambda m: False), 1)
        self.assertEqual(fake.calls, [])


class DryRunTests(RunnerBase):
    def test_dry_run_calls_nothing(self):
        def boom(*a, **k):
            raise AssertionError("试算不应发请求")
        with mock.patch.object(A, "_transport", boom), mock.patch.object(A, "_urllib_post", boom):
            from spc_lab.experiments.multimodel.__main__ import main
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main(["run", "--dry-run", "--results", str(self.res), "--data-dir", str(self.datadir)])
        self.assertEqual(rc, 0)
        text = buf.getvalue()
        self.assertIn("552 次作答", text)
        self.assertIn("anthropic", text)
        self.assertFalse((self.res / "results.csv").exists())
        est = self.make().estimate()
        lo, hi = est["groups"]["anthropic"]
        self.assertLess(lo, hi)
        self.assertLess(hi, 100)       # 默认模型在 100 美元赠送额度内（高估）


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ConsoleFixTests(unittest.TestCase):
    """多模型对比发现的控制台问题。"""

    def test_openai_round_keeps_reasoning_content_with_tool_calls(self):
        class S:
            provider, model, api_version = "deepseek", "deepseek-v4-pro", ""

            def endpoint(self):
                return "https://api.deepseek.com"

            def info(self):
                return A.PROVIDERS["deepseek"]
        reply = {"choices": [{"message": {"role": "assistant", "content": None, "reasoning_content": "想一想",
                                          "tool_calls": [{"id": "c1", "type": "function",
                                                          "function": {"name": "list_datasets", "arguments": "{}"}}]},
                              "finish_reason": "tool_calls"}]}
        msgs = []
        with mock.patch.object(A, "_post", lambda *a, **k: reply):
            text, calls, note = A._openai_round(S(), "k" * 10, msgs, True)
        self.assertEqual(calls[0][1], "list_datasets")
        self.assertEqual(msgs[-1]["reasoning_content"], "想一想")
        msgs = []
        with mock.patch.object(A, "_post", lambda *a, **k: reply):
            A._openai_round(S(), "k" * 10, msgs, False)    # 不执行的调用：连同思考内容一起去掉
        self.assertNotIn("reasoning_content", msgs[-1])
        self.assertNotIn("tool_calls", msgs[-1])

    def test_usage_reads_deepseek_cache_hits(self):
        u = ai_usage.extract("openai_compat", {"usage": {"prompt_tokens": 900, "completion_tokens": 10,
                                                         "prompt_cache_hit_tokens": 640, "prompt_cache_miss_tokens": 260}})
        self.assertEqual(u["cache_read_tokens"], 640)


if __name__ == "__main__":
    unittest.main()
