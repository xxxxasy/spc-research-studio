"""收尾的小功能：论文初稿“从统计分析 / 论文复现填入”、我的偏好的写作偏好附进 AI 请求、AI 解读新增的两种类型。

每个测试用临时的 SPC_LAB_HOME；AI 调用全部用假的传输函数，不联网。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "spc_lab" / "studio" / "static"

if HAVE_NUMPY:
    from spc_lab.studio import assistant as A
    from spc_lab.studio import paper, paper_api, profile
    from spc_lab.studio import repro as R
    from spc_lab.studio.api import InputError

KEY = "sk-test-wrapup-0123456789"


class FakeService:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "body": json.loads(json.dumps(body))})
        return self.replies.pop(0)


def anth_text(text):
    return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}


def oai_text(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]}


def fake_compare():
    """形状与 repro.compare 的返回相同的对照结果（两张图、三个偏移，其中一格超出阈值，一格没运行）。"""
    def cell(col, rep, got, se, flag=False, status="ok", exact=False):
        c = {"col": col, "reported": rep, "reproduced": got, "se_reproduced": se, "status": status, "flag": flag,
             "exact": exact, "abs_diff": None if got is None else round(got - rep, 5),
             "rel_diff": None if got is None else round((got - rep) / rep, 4)}
        return c
    rows = [{"delta": 0.0, "cells": [cell("EWMA", 500.0, 499.1, None, exact=True), cell("CUSUM", 500.0, 503.2, 4.1)]},
            {"delta": 0.5, "cells": [cell("EWMA", 31.3, 26.0, None, flag=True, exact=True), cell("CUSUM", 38.0, 37.6, 0.5)]},
            {"delta": 1.0, "cells": [cell("EWMA", 10.3, 10.31, None, exact=True),
                                     cell("CUSUM", 10.4, None, None, status="not_run")]}]
    return {"tables": [{"id": "T1", "caption": "ARL", "measure": "arl", "charts": ["EWMA", "CUSUM"], "rows": rows}],
            "summary": {"cells": 6, "compared": 5, "flagged": 1, "not_run": 1, "agree_pct": 80.0,
                        "max_abs_rel": 0.1693, "tolerance_pct": 5.0},
            "assumptions": [{"key": "seed", "zh": "随机种子 20261214（同一种子完全复现）", "en": "Random seed 20261214",
                             "where": "④"}],
            "hints": [], "curves": []}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        env["SPC_LAB_HOME"] = self.tmp
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        A.CONV.reset()
        self.orig = A._transport

        def no_network(*a, **k):
            raise AssertionError("测试里不应该真的联网")
        A._transport = no_network

    def tearDown(self):
        A._transport = self.orig
        A.SETTINGS.__init__()
        A.CONV.reset()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ====================================================================== 论文初稿：从论文复现填入
class ReproAutofillTests(HomeCase):
    def test_table_rows_and_provenance(self):
        r = paper_api.autofill_api({"source": "repro", "compare": fake_compare(), "plan": {"seed": 20261214},
                                    "result": {"config": {"seed": 20261214}},
                                    "meta": {"title": "An EWMA paper", "year": 2020}, "ran_at": "2026-12-14 10:00"})
        self.assertEqual(r["chapter"], "simulation")
        prov = r["provenance"]
        self.assertEqual(prov["kind"], "repro")
        self.assertEqual(prov["seed"], 20261214)
        self.assertEqual(prov["detail"]["seeds"], {"seed": 20261214})
        self.assertIn("An EWMA paper", prov["label"])
        types = [b["type"] for b in r["blocks"]]
        self.assertEqual(types[:3], ["heading", "paragraph", "table"])
        self.assertEqual(r["blocks"][0]["text"], "复现结果与原文对比")
        tb = r["blocks"][2]
        self.assertEqual(tb["caption"], "复现结果与原文对比")
        self.assertEqual(tb["headers"], ["控制图", "偏移 δ", "原文报告", "复现（± SE）", "差异（相对差）"])
        self.assertEqual(len(tb["rows"]), 6)                        # 每格一行：图 × 偏移
        row = {(x[0], x[1]): x for x in tb["rows"]}
        self.assertEqual(row[("EWMA", "0.50")][2], "31.30")
        self.assertEqual(row[("EWMA", "0.50")][3], "26.00")          # 马尔可夫链：没有 ± SE
        self.assertTrue(row[("EWMA", "0.50")][4].endswith("*"))      # 超出阈值的格子标 *
        self.assertIn("-16.9%", row[("EWMA", "0.50")][4])
        self.assertIn("±", row[("CUSUM", "0.00")][3])
        self.assertEqual(row[("CUSUM", "1.00")][3], "未运行")
        para = r["blocks"][1]["text"]
        self.assertIn(f"[[{tb['key']}]]", para)                      # 段落交叉引用这张表
        self.assertIn("80.0% 与原文一致", para)
        self.assertIn("随机种子为 20261214", para)
        self.assertTrue(all(b.get("prov") == prov["id"] for b in r["blocks"] if b["type"] != "heading"))
        self.assertTrue(any("补充的假设" in b.get("text", "") for b in r["blocks"]))

    def test_blocks_save_into_paper_and_export(self):
        r = paper.autofill_repro(fake_compare(), lang="en")
        self.assertIn("Reproduced", r["blocks"][0]["text"])
        p, _ = paper.save_paper({"title": "T"})
        sim = next(c for c in p["chapters"] if c["key"] == "simulation")
        sim["blocks"].extend(r["blocks"])
        p["provenance"].append(r["provenance"])
        p2, _ = paper.save_paper(p)
        n = paper.numbering(p2)
        self.assertEqual(n["tables"], 1)
        self.assertEqual(n["missing_refs"], [])
        md = paper.export(p2, "markdown")
        self.assertTrue(md["filename"].endswith("_markdown.zip"))
        text = paper.to_markdown(p2, {})[0]
        self.assertIn("Reproduced results versus the original paper", text)

    def test_missing_compare_rejected(self):
        with self.assertRaises(InputError):
            paper_api.autofill_api({"source": "repro"})
        with self.assertRaises(InputError):
            paper_api.autofill_api({"source": "repro", "compare": {"tables": []}})
        with self.assertRaises(InputError):
            paper_api.autofill_api({"source": "nope"})

    def test_end_to_end_with_real_reproduction(self):
        ext = R.normalize_extraction({
            "data_structure": {"type": "univariate", "p": 1},
            "charts": [{"label": "EWMA (λ=0.1)", "family": "ewma", "params": {"lambda": 0.1}, "h": 2.814}],
            "control_limit": {"type": "constant", "target_arl0": 500},
            "simulation": {"shift_sizes": [0.5, 1.0], "arl_measure": "zero_state"},
            "reported_tables": [{"charts": ["EWMA (λ=0.1)"], "deltas": [0, 0.5, 1.0],
                                 "values": [[500.0], [31.3], [10.3]]}]})
        plan = R.build_plan(ext, {"precision": "fast", "seed": 11})
        res = R.run_plan(plan)
        cmp = R.compare(ext, plan, res)
        out = paper_api.autofill_api({"source": "repro", "compare": cmp, "plan": plan,
                                      "result": {"config": res.get("config", {})}, "meta": ext.get("meta")})
        tb = next(b for b in out["blocks"] if b["type"] == "table")
        self.assertEqual(len(tb["rows"]), 3)
        self.assertEqual(out["provenance"]["seed"], 11)
        self.assertEqual(tb["rows"][0][2], "500.0")


# ====================================================================== 论文初稿：从统计分析填入（网页整理好的结果）
class AnalysisAutofillTests(HomeCase):
    def test_results_shaped_like_paper_js(self):
        results = [{"title": "过程能力：diameter",
                    "interpretation": {"level": "warn", "zh": {"headline": "Cpk = 0.9，能力不足", "findings": ["偏向上限"],
                                                               "cautions": ["数据不正态"]}},
                    "table": {"headers": ["指标", "组内（Cp 系列）", "整体（Pp 系列）"], "rows": [["Cp / Pp", "1.100", "1.050"]]},
                    "config": {"api": "/api/stats/capability", "request": {"dataset": "d3", "column": "diameter"}}},
                   {"title": "正态性检验：diameter", "config": {"api": "/api/stats/normality", "request": {}}}]
        r = paper_api.autofill_api({"source": "analysis", "results": results})
        self.assertEqual(r["chapter"], "empirical")
        self.assertEqual(len(r["provenances"]), 2)
        self.assertTrue(any(b["type"] == "table" and b["rows"][0][0] == "Cp / Pp" for b in r["blocks"]))
        self.assertTrue(any("Cpk = 0.9" in b.get("text", "") for b in r["blocks"]))

    def test_paper_js_has_both_buttons(self):
        js = (STATIC / "paper.js").read_text("utf-8")
        self.assertIn("从“统计分析”结果填入", js)
        self.assertIn("从“复现这篇论文”填入", js)
        self.assertIn('source: "analysis"', js)
        self.assertIn('source: "repro"', js)
        self.assertIn("LAST_RESULTS", js)
        self.assertIn("REPRO", js)
        # repro.js 把对照结果放在全局 REPRO.compare（paper.js 读它）
        self.assertIn("REPRO.compare = r.compare", (STATIC / "repro.js").read_text("utf-8"))

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        for f in ("paper.js", "repro.js"):
            r = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


# ====================================================================== 我的偏好的写作偏好附进 AI 请求
class StyleInPromptTests(HomeCase):
    def ready(self, provider):
        A.configure({"provider": provider, "model": "test-model", "api_key": KEY})

    def add_style(self):
        profile.save_api({"section": "style", "item": {"kind": "note", "text": "句子简短，少用被动语态。"}})
        profile.save_api({"section": "style", "item": {"kind": "term", "from": "报警", "to": "信号"}})

    def test_style_prompt_empty_and_filled(self):
        self.assertEqual(profile.style_prompt(), "")
        self.assertEqual(A.with_style("SYS"), "SYS")
        self.add_style()
        s = profile.style_prompt()
        self.assertIn("句子简短", s)
        self.assertIn("“报警” → “信号”", s)
        w = A.with_style("SYS")
        self.assertTrue(w.startswith("SYS\n\n用户的写作偏好"))

    def test_style_prompt_is_capped(self):
        profile.save_api({"section": "style", "item": {"kind": "note", "text": "长" * 1900}})
        s = profile.style_prompt()
        self.assertLessEqual(len(s), 600)
        self.assertTrue(s.endswith("…"))
        self.ready("anthropic")
        fake = FakeService([anth_text("好")])
        A._transport = fake
        A.chat({"message": "你好"})
        system = fake.calls[0]["body"]["system"]
        base = A.SYSTEM_PROMPT + A.groups_prompt()   # 对话的系统提示末尾固定附有工具组说明（按需加载）
        self.assertLessEqual(len(system) - len(base), 600 + len(A.STYLE_HEADER["zh"]) + 4)

    def test_absent_when_profile_empty(self):
        self.ready("anthropic")
        fake = FakeService([anth_text("好"), anth_text("解读"), anth_text("正文")])
        A._transport = fake
        A.chat({"message": "你好"})
        A.explain({"kind": "capability", "result": {"Cpk": 1.2}})
        A.ai_report({"draft": "方法\n用了 EWMA。"})
        sys_of = lambda b: b["system"] if isinstance(b["system"], str) else "".join(x["text"] for x in b["system"])
        for c in fake.calls:
            self.assertNotIn("用户的写作偏好", sys_of(c["body"]))
        # Claude 对话：这段对话固定的系统提示（全部工具一开始就带上）
        self.assertEqual(sys_of(fake.calls[0]["body"]), A.SYSTEM_PROMPT + A.frozen_groups_prompt())
        self.assertEqual(fake.calls[2]["body"]["system"], A.REPORT_PROMPT["zh"])

    def test_anthropic_requests_include_style(self):
        self.add_style()
        self.ready("anthropic")
        fake = FakeService([anth_text("好"), anth_text("解读"), anth_text("正文")])
        A._transport = fake
        A.chat({"message": "你好"})
        A.explain({"kind": "capability", "result": {"Cpk": 1.2}})
        A.ai_report({"draft": "方法\n用了 EWMA。"})
        self.assertEqual(len(fake.calls), 3)
        for c in fake.calls:
            sysp = c["body"]["system"]
            sysp = sysp if isinstance(sysp, str) else "".join(x["text"] for x in sysp)
            self.assertIn("用户的写作偏好", sysp)
            self.assertIn("句子简短，少用被动语态。", sysp)
            self.assertIn("“报警” → “信号”", sysp)
            self.assertNotIn("用户的写作偏好", json.dumps(c["body"]["messages"], ensure_ascii=False))
        self.assertTrue(fake.calls[0]["body"]["system"][0]["text"].startswith(A.SYSTEM_PROMPT))
        self.assertTrue(fake.calls[1]["body"]["system"].startswith(A.EXPLAIN_PROMPT["zh"]))
        self.assertTrue(fake.calls[2]["body"]["system"].startswith(A.REPORT_PROMPT["zh"]))

    def test_openai_requests_include_style(self):
        self.add_style()
        self.ready("openai")
        fake = FakeService([oai_text("好"), oai_text("解读"), oai_text("Methods")])
        A._transport = fake
        A.chat({"message": "你好"})
        A.explain({"kind": "normality", "result": {"p": 0.3}, "lang": "en"})
        A.ai_report({"draft": "Methods\nWe used EWMA.", "lang": "en"})
        for c in fake.calls:
            first = c["body"]["messages"][0]
            self.assertEqual(first["role"], "system")
            self.assertIn("用户的写作偏好", first["content"])
            self.assertIn("“报警” → “信号”", first["content"])
        self.assertIn("writing preferences", fake.calls[1]["body"]["messages"][0]["content"])

    def test_deleting_style_removes_it_again(self):
        self.add_style()
        self.assertNotEqual(profile.style_prompt(), "")
        profile.clear_api({"confirm": True, "section": "style"})
        self.assertEqual(profile.style_prompt(), "")
        self.assertEqual(A.with_style("SYS"), "SYS")


# ====================================================================== AI 解读新增的类型
class ExplainKindsTests(HomeCase):
    def test_repro_and_knowledge_kinds(self):
        self.assertIn("repro", A.EXPLAIN_KINDS)
        self.assertIn("knowledge", A.EXPLAIN_KINDS)
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})
        fake = FakeService([anth_text("复现基本一致。"), anth_text("这张卡片……")])
        A._transport = fake
        cmp = fake_compare()
        cmp["interpretation"] = {"zh": {"headline": "1 个标红"}, "en": {"headline": "1 flagged"}}
        r = A.explain({"kind": "repro", "result": cmp})
        self.assertEqual(r["text"], "复现基本一致。")
        sent = fake.calls[0]["body"]["messages"][0]["content"]
        self.assertIn("论文复现", sent)
        self.assertIn("rule_based", sent)
        A.explain({"kind": "knowledge", "result": {"title": "A paper", "problem": "small shifts"}})
        self.assertIn("文献知识库", fake.calls[1]["body"]["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
