"""方法论页的 AI 生成代码、文件上传（PDF / Word / LaTeX / Markdown）、参数合并、统一上传入口和代码框 / 公式排版。

每个测试用临时的 SPC_LAB_HOME；AI 调用全部用假的传输函数，不联网。"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from spc_lab.studio import api, assistant as A, method_ai as MA, method_api as M, pdftext, repro_api as RA

from tests.test_repro import make_pdf

STATIC = Path(M.__file__).resolve().parent / "static"
KEY = "sk-test-0123456789abcdef"

GOOD_CODE = '''def init(n, p, params):
    return {"z": np.zeros(n)}

def statistic(x, state, params):
    lam = params["lam"]
    z = lam * x + (1 - lam) * state["z"]
    return np.abs(z) / np.sqrt(lam / (2 - lam)) * params["c"], {"z": z}
'''


def reply(code=GOOD_CODE, **extra):
    d = {"name": "加权 EWMA", "description": "对小偏移敏感", "latex": ["z_t = \\lambda x_t + (1-\\lambda) z_{t-1}"],
         "code": code, "params": [{"name": "lam", "default": 0.2, "min": 0.05, "max": 0.5, "label": "平滑系数", "why": "常用"},
                                  {"name": "c", "default": 2, "min": 0.5, "max": 3, "why": "放大系数"}],
         "direction": "upper", "explanation": "EWMA 形式", "questions": ["只看向上偏移吗？"]}
    d.update(extra)
    return "```json\n" + json.dumps(d, ensure_ascii=False) + "\n```"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        env["SPC_LAB_HOME"] = self.tmp
        self._env = mock.patch.dict(os.environ, env, clear=True)
        self._env.start()
        A.SETTINGS.__init__()
        self.orig = A._transport
        self.calls = []

    def tearDown(self):
        A._transport = self.orig
        self._env.stop()
        A.SETTINGS.__init__()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def configure(self, **kw):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY, **kw})

    def fake(self, texts):
        replies = list(texts)

        def transport(url, headers, body, timeout):
            self.calls.append((url, body))
            return {"content": [{"type": "text", "text": replies.pop(0)}], "stop_reason": "end_turn"}
        A._transport = transport


# ====================================================================== AI 生成代码
class GenerateTests(Base):
    def test_not_configured_payload(self):
        r = MA.ai_generate_api({"description": "对小偏移敏感的 EWMA 变体"})
        self.assertEqual(r["status"], "not_configured")
        self.assertIn("API 密钥", r["message"])
        self.assertEqual((r["configure_route"], r["test_route"]), ("/api/ai/configure", "/api/ai/test"))
        self.assertFalse(r["ai"]["ready"])
        self.assertEqual(self.calls, [])
        with self.assertRaises(api.InputError):
            MA.ai_generate_api({})

    def test_description_to_code_formula_params(self):
        self.configure()
        self.fake([reply()])
        r = MA.ai_generate_api({"description": "对小偏移敏感的 EWMA 变体", "notes": "λ 在 0.05–0.3", "dim": 1})
        self.assertEqual(r["status"], "ok", r)
        self.assertTrue(r["validation"]["ok"])
        self.assertEqual(r["draft"]["kind"], "code")
        self.assertIn("def statistic", r["draft"]["text"])
        self.assertEqual(r["draft"]["latex"], ["z_t = \\lambda x_t + (1-\\lambda) z_{t-1}"])
        ps = {p["name"]: p for p in r["draft"]["params"]}
        self.assertEqual((ps["lam"]["default"], ps["lam"]["min"], ps["lam"]["max"], ps["lam"]["source"]), (0.2, 0.05, 0.5, "ai"))
        self.assertEqual(ps["c"]["why"], "放大系数")
        self.assertEqual(r["questions"], ["只看向上偏移吗？"])
        self.assertEqual(len(r["attempts"]), 1)
        sent = self.calls[0][1]["messages"][0]["content"]
        self.assertIn("λ 在 0.05–0.3", sent)                # 说明交给 AI
        self.assertIn("忽略", self.calls[0][1]["system"])     # 文件和说明只当数据
        # 同样的请求第二次走本机缓存，不再调用
        self.fake([])
        r2 = MA.ai_generate_api({"description": "对小偏移敏感的 EWMA 变体", "notes": "λ 在 0.05–0.3", "dim": 1})
        self.assertEqual(r2["status"], "ok")
        self.assertTrue(r2["cached"])
        self.assertEqual(len(self.calls), 1)

    def test_fix_rounds_then_ok(self):
        self.configure()
        self.fake(["没有 JSON", reply(code="import os\ndef statistic(x, state, params):\n    return x, state"), reply()])
        r = MA.ai_generate_api({"description": "EWMA 变体"})
        self.assertEqual(r["status"], "ok")
        self.assertEqual([a["ok"] for a in r["attempts"]], [False, False, True])
        self.assertIn("上一次的回复", self.calls[1][1]["messages"][0]["content"])

    def test_at_most_three_fix_rounds(self):
        self.configure()
        bad = reply(code="def statistic(x, state, params):\n    while True:\n        pass")
        self.fake([bad] * 6)
        r = MA.ai_generate_api({"description": "EWMA 变体"})
        self.assertEqual(r["status"], "failed")
        self.assertEqual(len(self.calls), 1 + MA.AI_FIX_ROUNDS)
        self.assertEqual(len(r["attempts"]), 4)
        self.assertIn("手动修改", r["note"])
        self.assertTrue(r["raw"])
        # 没通过的回复不进缓存
        self.fake([bad] * 4)
        MA.ai_generate_api({"description": "EWMA 变体"})
        self.assertEqual(len(self.calls), 8)

    def test_user_params_kept_ai_only_suggests(self):
        self.configure()
        self.fake([reply()])
        r = MA.ai_generate_api({"description": "EWMA 变体",
                                "params": [{"name": "c", "default": 1, "label": "我的系数", "source": "user"},
                                           {"name": "lam", "default": 0.9, "source": "ai"}]})
        self.assertEqual(r["status"], "ok", r)
        ps = {p["name"]: p for p in r["draft"]["params"]}
        self.assertEqual((ps["c"]["default"], ps["c"]["label"], ps["c"]["source"]), (1.0, "我的系数", "user"))
        self.assertEqual((ps["lam"]["default"], ps["lam"]["source"]), (0.2, "ai"))   # 旧的 AI 参数被替换
        s = next(s for s in r["suggestions"] if s["name"] == "c")
        self.assertEqual(s["suggested"], {"default": 2.0, "min": 0.5, "max": 3.0})
        self.assertEqual(s["current"]["default"], 1.0)

    def test_merge_params_rules(self):
        users = MA.user_params([{"name": "a", "default": None}, {"name": "b", "default": 3, "min": 1, "max": 5},
                                {"name": "a", "default": 9}, {"name": "bad name!", "default": 1}])
        self.assertEqual([p["name"] for p in users], ["a", "b"])
        m = MA.merge_params(users, [{"name": "a", "default": 0.5}, {"name": "b", "default": 3, "min": 1, "max": 5},
                                    {"name": "k", "default": None}, {"name": "h", "default": 4}])
        ps = {p["name"]: p for p in m["params"]}
        self.assertEqual((ps["a"]["default"], ps["a"]["source"], ps["a"]["filled_by_ai"]), (0.5, "user", True))
        self.assertNotIn("k", ps)                               # 没有默认值的 AI 参数不加入
        self.assertEqual(ps["h"]["source"], "ai")
        self.assertEqual(m["suggestions"], [])                  # a 已用 AI 的值补上，b 与 AI 一致：都没有建议
        self.assertTrue(any("k" in n for n in m["notes"]))
        # 字典形式的参数也当作用户参数
        self.assertEqual(MA.user_params({"lam": 0.1})[0]["source"], "user")

    def test_images_only_on_official_endpoint(self):
        png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
        self.configure()
        self.fake([reply()])
        r = MA.from_file_api({"text": "We propose the statistic in Figure 1.", "mode": "define",
                              "images": [{"data": png, "name": "eq.png"}]})
        self.assertEqual(r["generate"]["images"]["sent"], 1)
        content = self.calls[0][1]["messages"][0]["content"]
        self.assertEqual(content[0]["type"], "image")
        self.assertEqual(content[-1]["type"], "text")
        # 自定义接口地址：图片不发送，并说明原因
        self.configure(base_url="http://127.0.0.1:9/v1")
        self.fake([reply(name="另一版")])
        r = MA.from_file_api({"text": "We propose the statistic in Figure 1 (local).", "mode": "define",
                              "images": [{"data": png, "name": "eq.png"}]})
        self.assertEqual(r["generate"]["images"]["sent"], 0)
        self.assertIn("图片没有发送", r["generate"]["images"]["note"])
        self.assertIsInstance(self.calls[-1][1]["messages"][0]["content"], str)


# ====================================================================== 读文件
def make_docx() -> bytes:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = (f'<w:document xmlns:w="{w}"><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Proposed statistic</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Let z_t = λ x_t + (1-λ) z_{t-1}.</w:t></w:r></w:p>'
            '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>δ</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>ARL</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            '<w:p><w:r><w:drawing/></w:r></w:p>'
            '</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", body)
        z.writestr("word/media/image1.png", b"png")
    return buf.getvalue()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class ReadFileTests(Base):
    def test_docx(self):
        r = MA.read_file_api({"file_base64": b64(make_docx()), "filename": "plan.docx"})
        text = "\n".join(r["pages"])
        self.assertEqual(r["kind"], "docx")
        self.assertIn("Proposed statistic", text)
        self.assertIn("z_t = λ x_t", text)
        self.assertIn("δ  ARL", text)
        self.assertTrue(any("图" in w for w in r["warnings"]))
        evil = io.BytesIO()
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY e "boom">]><w:document>&e;</w:document>')
        with self.assertRaises(api.InputError):
            MA.read_file_api({"file_base64": b64(evil.getvalue()), "filename": "evil.docx"})
        with self.assertRaises(api.InputError):
            MA.read_file_api({"file_base64": b64(b"not a zip"), "filename": "x.docx"})

    def test_tex_and_md_and_txt(self):
        tex = ("\\documentclass{article}\n\\title{A New Chart}\n\\begin{document}\n% a comment IGNOREME\n"
               "\\begin{abstract}We propose a chart.\\end{abstract}\n\\section{Method}\n"
               "\\begin{equation} z_t = \\lambda x_t + (1-\\lambda) z_{t-1} \\end{equation}\n\\end{document}\n")
        r = MA.read_file_api({"file_base64": b64(tex.encode()), "filename": "paper.tex"})
        text = "\n".join(r["pages"])
        self.assertEqual(r["kind"], "tex")
        self.assertNotIn("IGNOREME", text)
        self.assertIn("1 Method", text)
        self.assertIn("\\lambda x_t", text)
        md = "# Intro\nhello\n## Proposed statistic\nS_t = max(0, S_{t-1} + x_t - k)\n"
        r = MA.read_file_api({"file_base64": b64(md.encode("utf-8")), "filename": "notes.md"})
        self.assertEqual(r["kind"], "md")
        self.assertIn("1.1 Proposed statistic", "\n".join(r["pages"]))
        r = MA.read_file_api({"file_base64": b64("统计量 S_t = |z_t|".encode("gb18030")), "filename": "a.txt"})
        self.assertIn("统计量", r["pages"][0])
        with self.assertRaises(api.InputError):
            MA.read_file_api({"file_base64": b64(b"x"), "filename": "old.doc"})

    def test_pdf(self):
        r = MA.read_file_api({"file_base64": b64(make_pdf()), "filename": "paper.pdf"})
        self.assertEqual(r["kind"], "pdf")
        self.assertIn("EWMA", "\n".join(r["pages"]))
        self.assertTrue(r["sections"])

    def test_select_statistic_sends_relevant_sections_only(self):
        filler = "\n".join("Background sentence number %d about history." % i for i in range(800))
        pages = ["Title\nAbstract\nWe propose a new statistic.\n1. Introduction\n" + filler,
                 "2. Proposed statistic\nLet z_t = λ x_t + (1-λ) z_{t-1} and S_t = |z_t|.\n"
                 "References\nZZREFMARKER Some Author 1990\n" + filler]
        s = MA.select_statistic(pages, 3000)
        self.assertFalse(s["whole"])
        self.assertIn("z_t = λ x_t", s["text"])
        self.assertNotIn("ZZREFMARKER", s["text"])
        self.assertLessEqual(s["chars"], 3600)
        self.assertGreater(s["total_chars"], s["chars"])


# ====================================================================== 统一上传入口（两种模式）
class FromFileTests(Base):
    def test_define_mode_identifies_statistic_and_generates_code(self):
        self.configure()
        sim = {"model": "ar1", "phi": 0.5, "fault_type": "mean_step", "deltas": [0.5, 1, 2], "charts": ["ewma", "cusum"],
               "summary": "AR(1) 过程上的小偏移"}
        self.fake([reply(found={"where": "第 2 节", "quote": "Let z_t = λ x_t"}, sim=sim)])
        doc = MA.read_file_api({"file_base64": b64(make_docx()), "filename": "plan.docx"})
        r = MA.from_file_api({"pages": doc["pages"], "filename": "plan.docx", "mode": "define",
                              "params": [{"name": "c", "default": 1.5, "source": "user"}]})
        g = r["generate"]
        self.assertEqual(g["status"], "ok", g)
        self.assertEqual(g["found"]["where"], "第 2 节")
        self.assertEqual({p["name"]: p["source"] for p in g["draft"]["params"]}, {"c": "user", "lam": "ai"})
        self.assertEqual(r["design"]["process"]["model"], "ar1")
        self.assertIn("deltas", r["ai_plan"]["used_fields"])
        self.assertTrue(r["table"])
        self.assertIn("z_t = λ x_t", r["snippet"])
        sent = self.calls[0][1]["messages"][0]["content"]
        self.assertIn("<<<", sent)                                 # 文件文字放在数据分隔符里
        self.assertIn("plan.docx", sent)

    def test_define_mode_without_key_still_suggests_simulation(self):
        r = MA.from_file_api({"text": "多元自相关过程，5 维，方差增大。We propose a statistic.", "mode": "define"})
        self.assertEqual(r["generate"]["status"], "not_configured")
        self.assertEqual(r["design"]["process"]["dim"], 5)
        self.assertEqual(self.calls, [])

    def test_repro_mode_rules_plan_and_compare(self):
        pages = pdftext.extract_pdf_text(make_pdf(), "stdlib")["pages"]
        r = MA.from_file_api({"pages": pages, "mode": "repro", "filename": "paper.pdf",
                              "options": {"precision": "fast"}})           # 没有配置 AI：自动用规则
        self.assertEqual(r["source"], "rules")
        self.assertEqual(r["ai"]["status"], "not_configured")
        plan = r["plan"]
        self.assertTrue(any(c["family"] == "ewma" for c in plan["charts"]))
        ewma_only = json.loads(json.dumps(plan))
        ewma_only["charts"] = [c for c in ewma_only["charts"] if c["family"] == "ewma"]
        cmp = RA.run_api({"plan": ewma_only, "extraction": r["extraction"]})["compare"]
        cells = {(row["delta"], c["col"]): c for row in cmp["tables"][0]["rows"] for c in row["cells"]}
        self.assertTrue(cells[(0.5, "EWMA")]["flag"])            # 论文里故意写错的格子仍被标出
        with self.assertRaises(api.InputError):
            MA.from_file_api({"text": "x", "mode": "other"})

    def test_routes_registered(self):
        from spc_lab.studio import server
        for route in ("/api/method/ai_generate", "/api/method/read_file", "/api/method/from_file"):
            self.assertIn(route, M.ROUTES)
            self.assertIn(route, server.ROUTES)
        self.assertGreaterEqual(M.BIG_BODY["/api/method/read_file"], 40 * 1024 * 1024)

    def test_saved_method_keeps_formula_notes_param_meta(self):
        r = M.save_api({"name": "我的", "kind": "code", "text": GOOD_CODE.replace(' * params["c"]', ""),
                        "params": [{"name": "lam", "default": 0.1, "min": 0.05, "max": 0.3, "source": "user", "why": "x"}],
                        "formula_tex": ["z_t = \\lambda x_t"], "notes": "只看向上"})
        m = M.get_api({"id": r["method"]["id"]})["method"]
        self.assertEqual(m["formula_tex"], ["z_t = \\lambda x_t"])
        self.assertEqual(m["notes"], "只看向上")
        self.assertEqual(m["param_meta"]["lam"]["min"], 0.05)

    def test_no_model_identifiers(self):
        for f in (Path(MA.__file__), Path(M.__file__), STATIC / "method.js", STATIC / "repro.js"):
            self.assertIsNone(re.search(r"claude-|gpt-|opus|sonnet|haiku", f.read_text("utf-8").lower()), f)


# ====================================================================== 前端
@unittest.skipUnless(shutil.which("node"), "需要 node")
class FrontendTests(unittest.TestCase):
    def test_node_check(self):
        for f in ("method.js", "repro.js", "common.js", "i18n.js"):
            r = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, f + r.stderr)

    def test_highlighter_and_formula_renderer(self):
        script = r"""
const m = require(process.argv[1]);
const out = {
  hl: m.methodHighlightPy('def statistic(x, state, params):\n    z = np.abs(x) * 0.5  # 注释 <b>\n    return "s", state'),
  ewma: m.methodTexHtml('z_t = \\lambda x_t + (1-\\lambda) z_{t-1}'),
  frac: m.methodTexHtml('S_t = \\frac{a}{\\sqrt{b}} + \\hat{\\mu}'),
  sum: m.methodTexHtml('\\sum_{i=1}^{n} x_i'),
  bad: m.methodTexHtml('\\frac{a}{b'),
  xss: m.methodTexHtml('<script>alert(1)</script>'),
};
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", script, str(STATIC / "method.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertIn('<span class="hl-k">def</span>', o["hl"])
        self.assertIn('<span class="hl-c"># 注释 &lt;b&gt;</span>', o["hl"])
        self.assertIn('<span class="hl-n">0.5</span>', o["hl"])
        self.assertIn('class="hl-s"', o["hl"])
        self.assertNotIn("<b>", o["hl"])
        self.assertIn("<math", o["ewma"])
        self.assertIn("<mi>λ</mi>", o["ewma"])
        self.assertIn("<msub>", o["ewma"])
        self.assertIn("<mfrac>", o["frac"])
        self.assertIn("<msqrt>", o["frac"])
        self.assertIn("<mover", o["frac"])
        self.assertIn("∑", o["sum"])
        self.assertIn("munderover", o["sum"])
        self.assertIn('class="method-tex-src"', o["bad"])          # 写错时退回显示源码
        self.assertNotIn("<script>", o["xss"])

    def test_single_upload_entry_and_no_bottom_plan_block(self):
        html = (STATIC / "index.html").read_text("utf-8")
        js = (STATIC / "method.js").read_text("utf-8")
        for gone in ("methodPlanBtn", "methodPlanText", "methodPlanFile", "methodPlanAi"):
            self.assertNotIn(gone, js)
        for one in ("methodUpload", "methodFile", "methodModeDefine", "methodModeRepro", "methodAiGenBtn",
                    "methodCodeBox", "methodFormulaView", "methodParamSugg", "methodAiSetup", "methodWays"):
            self.assertEqual(len(re.findall(r'id: "%s"' % one, js)), 1, one)
        self.assertNotIn('data-tab="repro"', html)
        self.assertNotIn('id="tab-repro"', html)
        self.assertEqual(html.count('data-tab="method"'), 1)
        repro = (STATIC / "repro.js").read_text("utf-8")
        self.assertIn("reproStartWith", repro)
        self.assertNotIn('id: "reproPdfBtn"', repro)
        common = (STATIC / "common.js").read_text("utf-8")
        self.assertNotIn('"repro"', common[common.index("const MODULES"):common.index("const PAGE_ICONS")])
        self.assertNotIn('go: "repro"', common)
