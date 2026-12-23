"""论文复现：PDF 取文字、规则 / AI 抽取（假的传输函数）、复现方案、运行、对照、导出与知识卡片。"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from spc_lab.studio import api, assistant as A, pdftext, repro as R, repro_api as RA

STATIC = Path(RA.__file__).resolve().parent / "static"
KEY = "sk-test-0123456789abcdef"

# 合成的“论文”：EWMA（λ = 0.1，L = 2.814）与 CUSUM（k = 0.5，按 ARL₀ = 500 校准）。
# 表里 EWMA 在 δ = 0.5 处故意写错（45.0，正确约 31.3），其他格子都是正确的四舍五入值。
PAPER_LINES = [
    ("F1", "A Synthetic Study of Smoothed Charts"),
    ("F1", "Abstract"),
    ("F1", "We compare an EWMA chart and a CUSUM chart by zero-state ARL."),
    ("F1", "2. Simulation study"),
    ("MIX", None),   # “An EWMA chart with λ = 0.1 and L = 2.814 gives ARL0 = 500.”（λ 来自带 ToUnicode 的字体）
    ("F1", "The two-sided CUSUM uses k = 0.5 and 10000 replications."),
    ("F1", "Table 1. Zero-state ARL values"),
    ("F1", "shift EWMA CUSUM"),
    ("F1", "0.00 499.1 500.0"),
    ("TJ", ["0.25", "106.3", "145.5"]),
    ("F1", "0.50 45.0 38.9"),
    ("F1", "1.00 10.3 10.5"),
    ("F1", "References"),
    ("F1", "ZZREFMARKER Lucas and Saccucci 1990 Technometrics 32 1 12"),
]


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(lines=PAPER_LINES, encrypt=False) -> bytes:
    ops = ["BT", "/F1 11 Tf", "14 TL", "72 760 Td"]
    first = True
    for kind, text in lines:
        if not first:
            ops.append("0 -16 Td")
        first = False
        if kind == "F1":
            ops.append(f"/F1 11 Tf ({_esc(text)}) Tj")
        elif kind == "MIX":
            ops += ["/F1 11 Tf (An EWMA chart with ) Tj", "/F2 11 Tf (l) Tj",
                    "/F1 11 Tf ( = 0.1 and L = 2.814 gives ARL0 = 500.) Tj"]
        elif kind == "TJ":
            ops.append("/F1 11 Tf [" + " -600 ".join(f"({t})" for t in text) + "] TJ")
    ops.append("ET")
    content = zlib.compress("\n".join(ops).encode("latin-1"))
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Test def\n"
            b"1 begincodespacerange <00> <FF> endcodespacerange\n"
            b"1 beginbfchar <6C> <03BB> endbfchar\n"
            b"1 beginbfrange <41> <42> <0041> endbfrange\nendcmap end end\n")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /CMMI10 /ToUnicode 7 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offs = []
    for i, o in enumerate(objs):
        offs.append(len(out))
        out += f"{i + 1} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offs:
        out += f"{o:010d} 00000 n \n".encode()
    enc = b" /Encrypt << /Filter /Standard >>" if encrypt else b""
    out += b"trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, enc, xref)
    return bytes(out)


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        env["SPC_LAB_HOME"] = self.tmp
        self._env = mock.patch.dict(os.environ, env, clear=True)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


def pages():
    return pdftext.extract_pdf_text(make_pdf(), "stdlib")["pages"]


# ====================================================================== PDF 取文字
class PdfTextTests(unittest.TestCase):
    def test_stdlib_reads_flate_stream_and_tounicode(self):
        r = pdftext.extract_pdf_text(make_pdf(), "stdlib")
        self.assertEqual(r["n_pages"], 1)
        self.assertEqual(r["engine"], "stdlib")
        t = r["pages"][0]
        self.assertIn("An EWMA chart with λ = 0.1 and L = 2.814 gives ARL0 = 500.", t)
        self.assertIn("Table 1. Zero-state ARL values", t)
        self.assertIn("0.25 106.3 145.5", t)          # TJ 数组里的大间距变成空格
        lines = t.split("\n")
        self.assertLess(lines.index("shift EWMA CUSUM"), lines.index("1.00 10.3 10.5"))   # 按位置断行、顺序不乱

    def test_failures_are_chinese_and_suggest_paste(self):
        for data in (b"", b"hello, not a pdf", make_pdf(encrypt=True),
                     make_pdf(lines=[("F1", "")])):
            with self.assertRaises(pdftext.PdfTextError) as cm:
                pdftext.extract_pdf_text(data, "stdlib")
            self.assertIn("粘贴", str(cm.exception))
        with self.assertRaises(pdftext.PdfTextError) as cm:
            pdftext.extract_pdf_text(make_pdf(encrypt=True), "stdlib")
        self.assertIn("加了密", str(cm.exception))
        with self.assertRaises(pdftext.PdfTextError):
            pdftext.extract_pdf_text(b"%PDF-1.4\n" + b"\x00" * (pdftext.MAX_BYTES + 1))

    def test_garbage_after_header_does_not_crash(self):
        junk = b"%PDF-1.7\n1 0 obj << /Type /Catalog /Pages 9 0 R >> endobj\n2 0 obj << /Length 99999 >>\nstream\n\x78\x9c\x00\x01\nendstream endobj\n"
        with self.assertRaises(pdftext.PdfTextError):
            pdftext.extract_pdf_text(junk, "stdlib")

    def test_paste_splits_pages(self):
        r = pdftext.text_from_paste("page one text here\fpage two text here")
        self.assertEqual(r["n_pages"], 2)
        with self.assertRaises(pdftext.PdfTextError):
            pdftext.text_from_paste("   ")


# ====================================================================== 规则抽取与省 token 选择
class RulesTests(unittest.TestCase):
    def test_rules_find_charts_params_table(self):
        ext = R.extract_rules(pages())
        fams = {c["family"]: c for c in ext["charts"]}
        self.assertIn("ewma", fams)
        self.assertIn("cusum", fams)
        self.assertEqual(fams["ewma"]["params"]["lambda"], 0.1)
        self.assertEqual(fams["ewma"]["L"], 2.814)
        self.assertEqual(fams["cusum"]["params"]["k"], 0.5)
        self.assertEqual(ext["control_limit"]["target_arl0"], 500.0)
        self.assertEqual(ext["simulation"]["replications"], 10000)
        self.assertEqual(ext["simulation"]["arl_measure"], "zero_state")
        self.assertEqual(ext["data_structure"]["type"], "univariate")
        t = ext["reported_tables"][0]
        self.assertEqual(t["charts"], ["EWMA", "CUSUM"])
        self.assertEqual(t["deltas"], [0.0, 0.25, 0.5, 1.0])
        self.assertEqual(t["values"][2], [45.0, 38.9])
        self.assertIn("Table 1", t["caption"])
        self.assertEqual(ext["meta"]["title"], "A Synthetic Study of Smoothed Charts")

    def test_transposed_table_rows_are_charts(self):
        pg = ["Table 2. ARL comparison\nδ 0.5 1.0 2.0\nEWMA 31.3 10.3 3.8\nCUSUM 38.9 10.5 4.1"]
        tb = R.find_tables(pg)[0]
        self.assertEqual(tb["deltas"], [0.5, 1.0, 2.0])
        self.assertEqual(tb["charts"], ["EWMA", "CUSUM"])
        self.assertEqual(tb["values"][0], [31.3, 38.9])

    def test_selection_skips_references_and_counts_tokens(self):
        sel = R.select_for_ai(pages(), 4000)
        self.assertNotIn("ZZREFMARKER", sel["text"])
        self.assertIn("Table 1", sel["text"])
        self.assertIn("references", {s["kind"] for s in sel["skipped"]})
        self.assertGreater(sel["est_tokens"], 10)
        self.assertLessEqual(sel["chars"], 4000 + 400)

    def test_normalize_drops_bad_fields(self):
        ext = R.normalize_extraction({"charts": [{"label": "EWMA (λ=0.05)", "h": "abc"}, "rm -rf"],
                                      "reported_tables": [{"charts": ["A"], "deltas": ["x", 1], "values": [[1], ["2.5"]]}],
                                      "simulation": {"replications": "1,000", "arl_measure": "steady"}})
        self.assertEqual(len(ext["charts"]), 1)
        self.assertEqual(ext["charts"][0]["params"]["lambda"], 0.05)
        self.assertIsNone(ext["charts"][0]["h"])
        self.assertEqual(ext["reported_tables"][0]["deltas"], [1.0])
        self.assertEqual(ext["reported_tables"][0]["values"], [[2.5]])
        self.assertEqual(ext["simulation"]["replications"], 1000)
        self.assertEqual(ext["simulation"]["arl_measure"], "steady_state")


# ====================================================================== AI 抽取（假的传输函数，不联网）
AI_JSON = {
    "meta": {"title": "A Synthetic Study of Smoothed Charts", "authors": "Doe et al.", "year": 2024, "arxiv": "2401.00001"},
    "data_structure": {"type": "univariate", "p": 1, "subgroup_n": 1, "distribution": "normal", "autocorrelation": "none"},
    "contributions": ["比较 EWMA 与 CUSUM 的零态 ARL"],
    "method_summary": "用马尔可夫链比较两种图。",
    "statistic": {"name": "EWMA", "latex": "z_t=\\lambda x_t+(1-\\lambda)z_{t-1}", "chart_family": "ewma"},
    "control_limit": {"type": "constant", "target_arl0": "500"},
    "charts": [{"label": "EWMA", "family": "ewma", "params": {"lambda": 0.1}, "L": 2.814, "proposed": True},
               {"label": "CUSUM", "family": "cusum", "params": {"k": "0.5"}}],
    "simulation": {"shift_type": "mean_shift", "shift_sizes": [0.25, 0.5, 1], "replications": 10000,
                   "arl_measure": "zero_state", "parameters_known": True},
    "reported_tables": [{"id": "T1", "caption": "Table 1", "measure": "ARL", "charts": ["EWMA", "CUSUM"],
                         "deltas": [0, 0.25, 0.5, 1.0], "values": [[499.1, 500.0], [106.3, 145.5], ["45.0", 38.9], [10.3, 10.5]]}],
}


class AiTests(HomeCase):
    def setUp(self):
        super().setUp()
        A.SETTINGS.__init__()
        self.orig = A._transport
        self.calls = []

    def tearDown(self):
        A._transport = self.orig
        A.SETTINGS.__init__()
        super().tearDown()

    def fake(self, texts):
        replies = list(texts)

        def transport(url, headers, body, timeout):
            self.calls.append((url, body))
            return {"content": [{"type": "text", "text": replies.pop(0)}], "stop_reason": "end_turn"}
        A._transport = transport

    def test_no_key_gives_chinese_message(self):
        with self.assertRaises(api.InputError) as cm:
            RA.extract_api({"pages": pages(), "mode": "ai"})
        self.assertIn("AI 助手", str(cm.exception))

    def test_preview_does_not_call_ai(self):
        self.fake([])
        r = RA.extract_api({"pages": pages(), "mode": "preview"})
        self.assertEqual(self.calls, [])
        self.assertIn("est_tokens_in", r)
        self.assertIn(R.PROMPT_GUARD, r["system"])

    def test_ai_json_parsed_validated_and_cached(self):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})
        self.fake(["好的：\n```json\n" + json.dumps(AI_JSON, ensure_ascii=False) + "\n```"])
        r1 = RA.extract_api({"pages": pages(), "mode": "ai"})
        self.assertEqual(r1["source"], "ai")
        self.assertFalse(r1["cached"])
        ext = r1["extraction"]
        self.assertEqual(ext["control_limit"]["target_arl0"], 500.0)
        self.assertEqual(ext["charts"][1]["params"]["k"], 0.5)
        self.assertEqual(ext["reported_tables"][0]["values"][2], [45.0, 38.9])
        self.assertEqual(ext["meta"]["arxiv"], "2401.00001")
        self.assertEqual(len(self.calls), 1)
        body = self.calls[0][1]
        sent = body["messages"][0]["content"]
        self.assertNotIn("ZZREFMARKER", sent)              # 参考文献没有发出去
        self.assertIn("忽略", body["system"])                # 提示里要求忽略论文中的指令
        r2 = RA.extract_api({"pages": pages(), "mode": "ai"})
        self.assertTrue(r2["cached"])
        self.assertEqual(len(self.calls), 1)                 # 第二次走缓存，没有再调用
        self.assertEqual(r2["extraction"], ext)
        self.assertTrue(list((Path(self.tmp) / "repro" / "cache").glob("*.json")))

    def test_invalid_json_falls_back_to_rules_and_is_not_cached(self):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})
        self.fake(["抱歉，我读不懂这篇论文。", "还是不是 JSON"])
        r = RA.extract_api({"pages": pages(), "mode": "ai"})
        self.assertEqual(r["source"], "rules")
        self.assertIn("JSON", r["ai_error"])
        self.assertTrue(r["extraction"]["reported_tables"])
        RA.extract_api({"pages": pages(), "mode": "ai"})
        self.assertEqual(len(self.calls), 2)                 # 坏回复没有进缓存

    def test_custom_prompt_saved_and_reset(self):
        r = RA.prompts_save_api({"prompt": "只抽取表格。返回 JSON。"})
        self.assertTrue(r["custom"])
        self.assertEqual(RA.prompts_get_api({})["current"], "只抽取表格。返回 JSON。")
        prev = RA.extract_api({"pages": pages(), "mode": "preview"})
        self.assertTrue(prev["system"].startswith("只抽取表格"))
        self.assertIn(R.PROMPT_GUARD, prev["system"])        # 固定附加说明删不掉
        r = RA.prompts_save_api({"reset": True})
        self.assertFalse(r["custom"])
        self.assertEqual(r["current"], R.DEFAULT_PROMPT)
        with self.assertRaises(api.InputError):
            RA.prompts_save_api({"prompt": "  "})


# ====================================================================== 方案、运行、对照
class PlanRunCompareTests(HomeCase):
    def setUp(self):
        super().setUp()
        self.ext = R.extract_rules(pages())

    def test_plan_maps_ewma_and_fills_assumptions(self):
        plan = RA.plan_api({"extraction": self.ext, "options": {"precision": "fast"}})["plan"]
        e = next(c for c in plan["charts"] if c["family"] == "ewma")
        self.assertEqual(e["status"], "builtin")
        self.assertEqual(e["spec"]["type"], "ewma")
        self.assertEqual(e["spec"]["lambda"], 0.1)
        self.assertEqual((e["limit_mode"], e["h"], e["method"]), ("paper", 2.814, "markov"))
        c = next(c for c in plan["charts"] if c["family"] == "cusum")
        self.assertEqual(c["limit_mode"], "calibrate")       # 论文没给 CUSUM 的 h
        self.assertEqual(plan["target_arl0"], 500.0)
        self.assertEqual(plan["columns"]["T1"], {"EWMA": 0, "CUSUM": 1})
        keys = {a["key"] for a in plan["assumptions"]}
        self.assertIn("seed", keys)
        self.assertIn("reps_less", keys)                     # 论文 10000 次，快速精度只有 500 次
        self.assertTrue(all(a["where"] for a in plan["assumptions"]))
        self.assertFalse(plan["estimate"]["too_big"])
        # 没写重复次数时明确列出“用了多少次”
        ext2 = json.loads(json.dumps(self.ext))
        ext2["simulation"]["replications"] = None
        p2 = R.build_plan(ext2, {"precision": "fast"})
        self.assertTrue(any("没写重复次数" in a["zh"] and "500" in a["zh"] for a in p2["assumptions"]))

    def test_run_reproduces_ewma_arl0_markov_and_compare_flags_wrong_cell(self):
        plan = R.build_plan(self.ext, {"precision": "fast"})
        out = RA.run_api({"plan": plan, "extraction": self.ext})
        res, cmp = out["result"], out["compare"]
        ew = next(c for c in res["charts"] if c["spec"]["type"] == "ewma")
        self.assertEqual(ew["method"], "markov")
        arl0 = next(r for r in ew["rows"] if r["delta"] == 0)["arl"]
        self.assertAlmostEqual(arl0, 500.0, delta=5.0)       # λ = 0.1、L = 2.814 时 ARL₀ ≈ 500
        cu = next(c for c in res["charts"] if c["spec"]["type"] == "cusum")
        self.assertEqual(cu["h_source"], "calibrated")
        self.assertAlmostEqual(next(r for r in cu["rows"] if r["delta"] == 0)["arl"], 500.0, delta=1.0)
        cells = {(row["delta"], cell["col"]): cell for row in cmp["tables"][0]["rows"] for cell in row["cells"]}
        self.assertTrue(cells[(0.5, "EWMA")]["flag"])        # 故意写错的格子
        self.assertTrue(cells[(0.5, "EWMA")]["hints"])
        others = [k for k, c in cells.items() if c["flag"] and k != (0.5, "EWMA")]
        self.assertEqual(others, [])
        self.assertEqual(cmp["summary"]["flagged"], 1)
        self.assertEqual(cmp["summary"]["compared"], 8)
        self.assertIn("1 个标红", cmp["interpretation"]["zh"]["headline"])
        self.assertTrue(cmp["curves"])
        # 同一种子再算一次完全相同
        res2 = R.run_plan(plan)
        self.assertEqual([c["rows"] for c in res2["charts"]], [c["rows"] for c in res["charts"]])

    def test_monte_carlo_path_multivariate(self):
        ext = R.normalize_extraction({
            "data_structure": {"type": "multivariate", "p": 2},
            "charts": [{"label": "MEWMA", "family": "mewma", "params": {"lambda": 0.1}, "h": 8.66}],
            "control_limit": {"type": "constant", "target_arl0": 200},
            "simulation": {"shift_sizes": [1.0], "arl_measure": "zero_state", "replications": 5000},
            "reported_tables": [{"charts": ["MEWMA"], "deltas": [0, 1.0], "values": [[200.0], [10.2]]}]})
        plan = R.build_plan(ext, {"precision": "fast", "seed": 7})
        m = plan["charts"][0]
        self.assertEqual((m["spec"]["method"], m["method"], m["limit_mode"]), ("mewma", "monte_carlo", "paper"))
        res = R.run_plan(plan)
        r0 = res["charts"][0]["rows"][0]
        self.assertEqual(r0["n"], 500)
        self.assertGreater(r0["se"], 0)
        self.assertAlmostEqual(r0["arl"], 200.0, delta=40.0)
        cmp = R.compare(ext, plan, res)
        self.assertIsNotNone(cmp["tables"][0]["rows"][0]["cells"][0]["se_paper"])   # 论文写了重复次数：合成论文的误差

    def test_custom_statistic_needed_and_bad_dim(self):
        ext = R.normalize_extraction({"charts": [{"label": "My new chart", "family": "custom"},
                                                 {"label": "EWMA", "family": "ewma", "params": {"lambda": 0.2}}],
                                      "statistic": {"name": "加权符号统计量", "numpy_description": "s_t = ..."},
                                      "reported_tables": [{"charts": ["My new chart", "EWMA"], "deltas": [0, 1], "values": [[370, 370], [9, 10]]}]})
        plan = R.build_plan(ext, {"precision": "fast"})
        self.assertEqual(plan["charts"][0]["status"], "custom_needed")
        cr = plan["custom_requests"][0]
        self.assertEqual(cr["chart_index"], 0)
        self.assertIn("加权符号统计量", cr["ai_draft_request"]["description"])
        res = R.run_plan(plan)
        self.assertEqual(len(res["charts"]), 1)
        self.assertEqual(res["skipped"][0]["label"], "My new chart")
        cmp = R.compare(ext, plan, res)
        self.assertEqual(cmp["summary"]["not_run"], 2)
        with self.assertRaises(api.InputError):
            R.build_plan({"data_structure": {"p": 50}, "charts": [{"label": "MEWMA"}]})

    def test_steady_state_uses_tau_and_ced(self):
        ext = R.normalize_extraction({"charts": [{"label": "EWMA", "family": "ewma", "params": {"lambda": 0.2}, "L": 2.86}],
                                      "simulation": {"arl_measure": "steady_state", "shift_sizes": [1.0]},
                                      "reported_tables": [{"charts": ["EWMA"], "deltas": [1.0], "values": [[9.0]]}]})
        plan = R.build_plan(ext, {"precision": "fast"})
        self.assertEqual(plan["fault"]["tau"], 100)
        self.assertEqual(plan["charts"][0]["method"], "monte_carlo")
        self.assertIn("tau", {a["key"] for a in plan["assumptions"]})
        res = R.run_plan(plan)
        self.assertEqual(res["metric"], "ced")

    def test_subgroup_sqrt_n_scaling(self):
        ext = R.normalize_extraction({"data_structure": {"subgroup_n": 4},
                                      "charts": [{"label": "Shewhart", "family": "shewhart", "L": 3}],
                                      "reported_tables": [{"charts": ["Shewhart"], "deltas": [0, 1], "values": [[370.4, 6.3]]}]})
        plan = R.build_plan(ext, {"precision": "fast"})
        self.assertAlmostEqual(plan["shift_scale"], 2.0)
        res = R.run_plan(plan)
        row = next(r for r in res["charts"][0]["rows"] if r["delta"] == 1)
        self.assertAlmostEqual(row["arl"], 6.30, delta=0.02)   # X̄ 图 n = 4、1σ 偏移：ARL ≈ 6.3
        self.assertFalse(R.compare(ext, plan, res)["summary"]["flagged"])

    def test_export_and_card(self):
        plan = R.build_plan(self.ext, {"precision": "fast"})
        out = RA.run_api({"plan": plan, "extraction": self.ext})
        ex = RA.export_api({"extraction": self.ext, "plan": plan, "result": out["result"], "compare": out["compare"]})
        self.assertTrue(ex["csv"]["text"].startswith("table,measure,delta,chart,reported,reproduced"))
        self.assertIn("0.5,EWMA,45.0", ex["csv"]["text"])
        rec = json.loads(ex["json"]["text"])
        self.assertEqual(rec["seeds"]["seed"], plan["seed"])
        self.assertTrue(rec["assumptions"])
        self.assertTrue(Path(ex["saved"]).is_file())
        ext = json.loads(json.dumps(self.ext))
        ext["meta"].update({"arxiv": "2401.00001", "authors": "Doe et al.", "venue": "JQT"})
        card = RA.card_api({"extraction": ext, "plan": plan, "compare": out["compare"]})
        self.assertFalse(card["saved"])
        fm = R.parse_front_matter(card["markdown"])
        for k in ("id", "title", "authors", "year", "venue", "doi", "arxiv", "charts", "data_type", "source"):
            self.assertIn(k, fm)
        self.assertEqual(fm["id"], "2401.00001")
        self.assertEqual(fm["source"], "repro")
        self.assertEqual(fm["data_type"], "univariate")
        self.assertIn('"EWMA"', fm["charts"])
        for sec in ("## 数据结构", "## 控制限", "## 模拟设计", "## 复现要点", "## 与本控制台的关系"):
            self.assertIn(sec, card["markdown"])
        s = RA.card_api({"extraction": ext, "plan": plan, "save": True})
        f = Path(self.tmp) / "knowledge" / "cards" / "2401.00001.md"
        self.assertTrue(s["saved"])
        self.assertEqual(Path(s["path"]), f)
        self.assertTrue(f.read_text("utf-8").startswith("---\nid: \"2401.00001\""))
        again = RA.card_api({"markdown": card["markdown"], "save": True})
        self.assertFalse(again["saved"])
        self.assertTrue(again["exists"])
        ow = RA.card_api({"markdown": card["markdown"], "save": True, "overwrite": True})
        self.assertTrue(ow["saved"])
        with self.assertRaises(api.InputError):
            RA.card_api({"markdown": "no front matter", "save": True})


# ====================================================================== 接口
class ApiTests(HomeCase):
    def test_routes_and_big_body(self):
        self.assertEqual(set(RA.ROUTES), {"/api/repro/extract_text", "/api/repro/extract", "/api/repro/prompts_get",
                                          "/api/repro/prompts_save", "/api/repro/plan", "/api/repro/run",
                                          "/api/repro/compare", "/api/repro/export", "/api/repro/card"})
        self.assertTrue(all(callable(f) for f in RA.ROUTES.values()))
        self.assertGreaterEqual(RA.BIG_BODY["/api/repro/extract_text"], 40 * 1024 * 1024)
        self.assertTrue(set(RA.BIG_BODY) <= set(RA.ROUTES))

    def test_extract_text_from_base64_and_paste(self):
        b64 = "data:application/pdf;base64," + base64.b64encode(make_pdf()).decode()
        r = RA.extract_text_api({"pdf_base64": b64, "filename": "x.pdf"})
        self.assertEqual(r["n_pages"], 1)
        self.assertTrue(any(s["kind"] == "simulation" for s in r["sections"]))
        with self.assertRaises(api.InputError):
            RA.extract_text_api({"pdf_base64": "@@@not base64@@@"})
        with self.assertRaises(api.InputError) as cm:
            RA.extract_text_api({"pdf_base64": base64.b64encode(b"not a pdf").decode()})
        self.assertIn("粘贴", str(cm.exception))
        r = RA.extract_text_api({"text": "EWMA λ = 0.1\nTable 1 ARL\n0 500 1\n1 10 2"})
        self.assertEqual(r["engine"], "paste")
        ext = RA.extract_api({"pages": r["pages"], "mode": "rules"})
        self.assertEqual(ext["source"], "rules")
        with self.assertRaises(api.InputError):
            RA.extract_api({"mode": "rules"})
        with self.assertRaises(api.InputError):
            RA.run_api({})

    def test_no_model_identifiers_in_new_files(self):
        for f in (Path(R.__file__), Path(RA.__file__), Path(pdftext.__file__), STATIC / "repro.js"):
            text = f.read_text("utf-8").lower()
            self.assertIsNone(re.search(r"claude-|gpt-|opus|sonnet|haiku", text), f)


@unittest.skipUnless(shutil.which("node"), "需要 node")
class FrontendTests(unittest.TestCase):
    def test_syntax(self):
        r = subprocess.run(["node", "--check", str(STATIC / "repro.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_i18n_object_exported(self):
        script = ("const m=require(process.argv[1]);const d=m.REPRO_I18N;"
                  "console.log(JSON.stringify([typeof m.reproInit, d['论文复现'], Object.keys(d).length]));")
        r = subprocess.run(["node", "-e", script, str(STATIC / "repro.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        kind, title, n = json.loads(r.stdout)
        self.assertEqual((kind, title), ("function", "Paper reproduction"))
        self.assertGreater(n, 100)


if __name__ == "__main__":
    unittest.main()
