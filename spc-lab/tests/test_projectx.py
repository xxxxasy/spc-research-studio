"""项目导出（保存/打开项目的补充内容、整个项目的压缩包、复现脚本）、使用指南、新手引导和五个模块的新名字。
每个测试用临时的 SPC_LAB_HOME，不联网。"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from collections import OrderedDict
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.studio import method_api as M
from spc_lab.studio import paper as P
from spc_lab.studio import projectx as X
from spc_lab.studio import report, server
from spc_lab.studio.store import STORE

LAB = Path(__file__).resolve().parents[1]
REPO = LAB.parent
STATIC = Path(server.__file__).resolve().parent / "static"
HAVE_NODE = shutil.which("node") is not None
EWMA_FORMULA = "param lam = 0.1  # 平滑系数\nz = lam*x + (1-lam)*z_prev\nstat = abs(z)/sqrt(lam/(2-lam))"
EWMA_CODE = '''def init(n, p, params):
    return {"z": np.zeros(n)}

def statistic(x, state, params):
    lam = params["lam"]
    z = lam * x + (1 - lam) * state["z"]
    return np.abs(z) / np.sqrt(lam / (2 - lam)), {"z": z}
'''
PNG_1PX = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")).decode()


def node_eval(path, expr):
    script = ("const m=require(process.argv[1]);"
              f"process.stdout.write(JSON.stringify({expr}));")
    out = subprocess.run(["node", "-e", script, str(path)], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        M.reset_for_tests()

    def tearDown(self):
        M.reset_for_tests()
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ====================================================================== 路由与打包
class RoutesTests(unittest.TestCase):
    def test_routes_registered(self):
        for r in ("/api/project/extras", "/api/project/restore_extras", "/api/project/zip", "/api/guide/manual"):
            self.assertIn(r, server.ROUTES, r)
        self.assertGreaterEqual(server.BIG_BODY["/api/project/zip"], 100 * 1024 * 1024)

    def test_manual_shipped_in_desktop_build(self):
        spec = (REPO / "desktop" / "pyinstaller.spec").read_text("utf-8")
        self.assertIn('(str(REPO / "docs" / "使用手册.md"), "docs")', spec)

    def test_new_static_files_served_and_loaded(self):
        html = (STATIC / "index.html").read_text("utf-8")
        for f in ("projectx.js", "guide.js", "tour.js"):
            self.assertTrue((STATIC / f).is_file(), f)
            self.assertIn(f'<script src="/static/{f}"></script>', html)
            self.assertIsNotNone(server._static_file("/static/" + f), f)


# ====================================================================== 使用指南
class ManualTests(unittest.TestCase):
    def test_manual_found_in_repo(self):
        r = X.manual_api({})
        self.assertTrue(r["found"])
        self.assertIn("# ", r["text"])
        for name in ("数据中心", "方法设计", "仿真实验", "案例应用", "项目导出", "新手引导", "使用指南"):
            self.assertIn(name, r["text"], name)

    def test_manual_found_under_resources_root(self):
        tmp = tempfile.mkdtemp()
        try:
            (Path(tmp) / "docs").mkdir()
            (Path(tmp) / "docs" / "使用手册.md").write_text("# 打包里的手册\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"SPC_LAB_RESOURCES": tmp}):
                r = X.manual_api({})
            self.assertTrue(r["found"])
            self.assertEqual(r["text"], "# 打包里的手册\n")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== 方法设计与论文初稿：存进项目、放回
class ExtrasTests(HomeCase):
    def _save(self, name, kind="formula"):
        req = {"kind": kind, "text": EWMA_FORMULA if kind == "formula" else EWMA_CODE, "name": name, "direction": "two_sided"}
        if kind == "code":
            req["params"] = [{"name": "lam", "default": 0.1}]
        return M.save_api(req)["method"]

    def test_methods_round_trip_keep_id(self):
        m = self._save("我的 EWMA")
        ex = X.extras_api({})
        self.assertEqual([x["id"] for x in ex["methods"]], [m["id"]])
        self.assertEqual(ex["methods"][0]["text"], EWMA_FORMULA)
        M.delete_api({"id": m["id"]})
        r = X.restore_methods(ex["methods"])
        self.assertEqual(r["restored"], ["我的 EWMA"])
        self.assertEqual(r["id_map"], {m["id"]: m["id"]})
        self.assertEqual([x["id"] for x in M.list_api()["methods"]], [m["id"]])
        again = X.restore_methods(ex["methods"])          # 已经在库里：跳过
        self.assertEqual(again["restored"], [])
        self.assertEqual(again["skipped"][0]["why"], "exists")

    def test_code_methods_need_permission(self):
        m = self._save("代码 EWMA", "code")
        ex = X.extras_api({})
        M.delete_api({"id": m["id"]})
        r = X.restore_methods(ex["methods"], allow_code=False)
        self.assertEqual(r["restored"], [])
        self.assertEqual(r["skipped"], [{"name": "代码 EWMA", "why": "code"}])
        self.assertEqual(M.list_api()["methods"], [])
        r = X.restore_methods(ex["methods"], allow_code=True)
        self.assertEqual(r["restored"], ["代码 EWMA"])

    def test_bad_method_reported_not_raised(self):
        r = X.restore_methods([{"id": "custom_0123456789", "name": "坏的", "kind": "formula", "text": "stat = nope(x)"}])
        self.assertEqual(r["restored"], [])
        self.assertEqual(len(r["errors"]), 1)
        with self.assertRaises(Exception):
            X.restore_methods("不是列表")

    def test_papers_round_trip(self):
        p, _ = P.save_paper({"title": "可解释 EWMA", "lang": "zh"})
        ex = X.extras_api({})
        self.assertEqual([x["title"] for x in ex["papers"]], ["可解释 EWMA"])
        r = X.restore_papers(ex["papers"])
        self.assertEqual(r["skipped"], ["可解释 EWMA"])       # 同一篇还在
        P.delete_paper(p["id"])
        r = X.restore_extras_api({"methods": [], "papers": ex["papers"]})
        self.assertEqual(r["papers"]["restored"], ["可解释 EWMA"])
        self.assertEqual([x["title"] for x in P.list_papers()], ["可解释 EWMA"])


# ====================================================================== 整个项目的压缩包
class ZipTests(HomeCase):
    def setUp(self):
        super().setUp()
        rng = np.random.default_rng(3)
        self.ds = STORE.add("测试：轴径", OrderedDict([("diameter", np.round(10 + rng.normal(0, 0.01, 40), 4)),
                                                     ("lot", [f"L{i % 4}" for i in range(40)])]),
                            "simulated", {"seed": 3})
        self.addCleanup(lambda: STORE.remove(self.ds.id))

    def _project(self):
        data = report.project_export({"datasets": [self.ds.id]})
        M.save_api({"kind": "formula", "text": EWMA_FORMULA, "name": "我的 EWMA"})
        P.save_paper({"title": "测试论文", "lang": "zh"})
        return {"format": report.PROJECT_FORMAT, "version": 1, "app": "SPC 科研控制台", "saved": "2026-12-15T10:00:00",
                "datasets": data["datasets"],
                "forms": {"seed": {"v": "2026"}, "causalSeed": {"v": "7"}, "diagText": {"v": "标题: 路线\nA -> B"}},
                "hooks": {"causal": {"text": "X = e\nY = 0.8*X + e", "pos": {}}},
                "calls": {"/api/stats/normality": {"api": "/api/stats/normality", "time": "t",
                                                   "request": {"dataset": self.ds.id, "column": "diameter"}}},
                "report": {"title": "报告", "items": []},
                "extras": X.extras_api({}), "results": {"sweep": {"last": {"response": {"ok": 1}}}}, "page": "project"}

    def test_zip_contents(self):
        proj = self._project()
        figs = [{"page": "sim", "title": "ARL 曲线", "svg": "<svg xmlns='http://www.w3.org/2000/svg'/>", "png": PNG_1PX},
                {"page": "cc", "title": "Xbar-R", "svg": "<svg xmlns='http://www.w3.org/2000/svg'><g/></svg>"}]
        r = X.zip_api({"project": proj, "figures": figs, "lang": "zh"})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        names = set(z.namelist())
        for need in ("README.md", "project.spcproj.json", "data/测试_轴径.csv", "data/datasets.json", "settings/settings.json",
                     "settings/random_seeds.txt", "settings/last_computations.json", "code/reproduce.py",
                     "code/custom_statistics/我的_EWMA.txt", "code/causal_model.txt", "code/diagram.txt",
                     "figures/01_sim_ARL_曲线.svg", "figures/01_sim_ARL_曲线.png", "figures/02_cc_Xbar-R.svg",
                     "paper/测试论文.md", "paper/测试论文.json"):
            self.assertIn(need, names, need)
        csv = z.read("data/测试_轴径.csv").decode("utf-8-sig").splitlines()
        self.assertEqual(csv[0], "diameter,lot")
        self.assertEqual(len(csv), 41)
        seeds = z.read("settings/random_seeds.txt").decode()
        for s in ("forms.seed = 2026", "forms.causalSeed = 7", "seed = 3"):
            self.assertIn(s, seeds)
        readme = z.read("README.md").decode()
        self.assertIn("reproduce.py", readme)
        self.assertIn("forms.seed = 2026", readme)
        self.assertIn(EWMA_FORMULA, z.read("code/custom_statistics/我的_EWMA.txt").decode())
        self.assertEqual(json.loads(z.read("project.spcproj.json"))["format"], "spc-lab-project")
        self.assertEqual(r["errors"], [])
        en = X.zip_api({"project": proj, "figures": [], "lang": "en"})
        z2 = zipfile.ZipFile(io.BytesIO(base64.b64decode(en["base64"])))
        self.assertIn("What is inside", z2.read("README.md").decode())

    def test_zip_rejects_bad_input(self):
        with self.assertRaises(Exception):
            X.zip_api({"project": {"format": "nope"}})
        proj = {"format": report.PROJECT_FORMAT, "version": 1, "datasets": []}
        r = X.zip_api({"project": proj, "figures": [{"title": "x", "png": "not base64!!"}]})
        self.assertTrue(r["errors"])

    def test_reproduce_script_reruns_recorded_computation(self):
        proj = self._project()
        r = X.zip_api({"project": proj, "figures": []})
        out = tempfile.mkdtemp()
        try:
            zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"]))).extractall(out)
            env = dict(os.environ, PYTHONPATH=str(LAB), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
            env.pop("SPC_LAB_HOME", None)
            p = subprocess.run([sys.executable, str(Path(out) / "code" / "reproduce.py")], capture_output=True, text=True,
                               timeout=120, env=env, cwd=out)
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            res = json.loads((Path(out) / "results" / "api_stats_normality.json").read_text("utf-8"))
            self.assertIn("result", res)
            self.assertNotIn("error", res["result"])
            self.assertTrue((Path(out) / ".spc-lab-home").is_dir())     # 没碰用户自己的设置目录
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_find_seeds(self):
        s = X.find_seeds({"calls": {"a": {"request": {"seed": 5, "x": {"random_seed": 9}}}}, "forms": {"optSeed": {"v": "1"}}})
        self.assertEqual(sorted(s), ["calls.a.request.seed = 5", "calls.a.request.x.random_seed = 9", "forms.optSeed = 1"])


# ====================================================================== 新名字、导出项目页、引导、指南（前端）
class RenameTests(unittest.TestCase):
    def test_new_module_names_everywhere_user_sees(self):
        html = (STATIC / "index.html").read_text("utf-8")
        nav = html[html.index('<nav class="nav" id="mainNav">'):html.index("</nav>")]
        common = (STATIC / "common.js").read_text("utf-8")
        help_js = (STATIC / "help.js").read_text("utf-8")
        for old in ("论文导出", "实证分析<", "数值模拟<", ">方法论<"):
            self.assertNotIn(old, nav)
        for new in ("数据中心", "方法设计", "仿真实验", "案例应用", "项目导出"):
            self.assertIn(new, nav)
            self.assertIn(f'name: "{new}"', common)
        self.assertIn("1 数据中心、2 方法设计、3 仿真实验、4 案例应用、5 项目导出", help_js)
        self.assertIn('data-tab="project"', nav)
        self.assertIn('data-tab="guide"', nav)
        for need in ('id="topProjSave"', 'id="topProjOpen"', 'id="helpMenuBtn"', 'id="tourReplay"', 'data-goto="guide"',
                     'id="tab-project"', 'id="projectBox"', 'id="tab-guide"', 'id="guideBox"'):
            self.assertIn(need, html, need)
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for zh, en in (("数据中心", "Data Center"), ("方法设计", "Method Design"), ("仿真实验", "Simulation Experiments"),
                       ("案例应用", "Case Studies"), ("项目导出", "Project Export")):
            self.assertIn(f'"{zh}": "{en}"', i18n)

    def test_old_hashes_still_route(self):
        js = (STATIC / "common.js").read_text("utf-8")
        self.assertIn('if (want === "repro") want = "method";', js)
        self.assertIn("PAGE_ALIASES[want]", js)
        self.assertRegex(js, r'export: "project"')

    def test_pages_open_clean(self):
        home = (STATIC / "home.js").read_text("utf-8")
        self.assertNotIn('$("runPath").click()', home)
        self.assertNotIn('$("anRun").click()', home)
        cc = (STATIC / "cc.js").read_text("utf-8")
        self.assertNotIn('$("ccRun").click()', cc)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FrontendTests(unittest.TestCase):
    def test_tour_steps_cover_five_modules(self):
        steps = node_eval(STATIC / "tour.js", "m.TOUR_STEPS")
        mods = [s["mod"] for s in steps if s.get("mod")]
        self.assertEqual(mods, ["data", "method", "sim", "empirical", "export"])
        for s in steps:
            self.assertEqual(len(s["zh"]), 2)
            self.assertEqual(len(s["en"]), 2)
        self.assertEqual(node_eval(STATIC / "tour.js", "m.TOUR_DONE_KEY"), "spc-tour-done")
        self.assertEqual(node_eval(STATIC / "tour.js", "m.TOUR_SAMPLE"), "轴径")
        js = (STATIC / "tour.js").read_text("utf-8")
        for needle in ("loadSampleData({ match: TOUR_SAMPLE })", "跳过引导", "上一步", "下一步", "tour-dots", "Escape", "tourReplay"):
            self.assertIn(needle, js)
        # 示例只在引导里跑：控制图和模拟路径
        self.assertIn('$("ccRun").click()', js)
        self.assertIn("run.click()", js)

    def test_guide_markdown_render(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
class El { constructor(t){ this.tagName=t.toUpperCase(); this.children=[]; this.attrs={}; this._t=""; }
  setAttribute(k,v){ this.attrs[k]=String(v); if(k==="id") this.id=String(v); } append(...n){ n.forEach(x=>this.children.push(x)); }
  addEventListener(){}
  set textContent(t){ this._t=t; this.children=[]; } get textContent(){ return this._t + this.children.map(c=>c.textContent||"").join(""); } }
global.document = { createElement: t => new El(t), createTextNode: t => ({ textContent: t }) };
global.el = (tag, attrs = {}, text) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };
global.module = { exports: {} };
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
const md = "# 手册\n\n## 1. 数据中心\n\n段落 **粗体** 和 `代码`，见 [官网](https://example.org) 与 [下文](#2-方法设计)。\n\n- 一\n  - 一点一\n- 二\n\n1. 甲\n2. 乙\n\n| 列 | 说明 |\n|---|---|\n| a | b |\n\n```\ncode here\n```\n\n> 提示\n\n### 1.1 小节\n\n## 2. 方法设计\n";
const r = module.exports.guideRender(md);
const tags = r.body.children.map(c => c.tagName);
const ul = r.body.children.find(c => c.tagName === "UL");
const link = (n) => { if (n.tagName === "A") return n; for (const c of n.children || []) { const f = link(c); if (f) return f; } return null; };
const p = r.body.children.find(c => c.tagName === "P");
console.log(JSON.stringify({ heads: r.heads.map(h => [h.level, h.text]), tags, nested: ul.children[0].children.some(c => c.tagName === "UL"),
  ulItems: ul.children.length, href: link(p).attrs.href, target: link(p).attrs.target,
  table: r.body.children.find(c => c.attrs.class === "scroll guide-table").textContent }));
"""
        out = subprocess.run(["node", "-e", script, str(STATIC / "guide.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(r["heads"], [[1, "手册"], [2, "1. 数据中心"], [3, "1.1 小节"], [2, "2. 方法设计"]])
        self.assertEqual(r["tags"], ["H2", "H3", "P", "UL", "OL", "DIV", "PRE", "BLOCKQUOTE", "H4", "H3"])
        self.assertTrue(r["nested"])
        self.assertEqual(r["ulItems"], 2)
        self.assertEqual((r["href"], r["target"]), ("https://example.org", "_blank"))
        self.assertIn("列说明ab", r["table"])

    def test_projectx_page_and_hooks(self):
        js = (STATIC / "projectx.js").read_text("utf-8")
        for needle in ("/api/project/extras", "/api/project/restore_extras", "/api/project/zip", "PROJECT_HOOKS.causal",
                       "PROJECT_HOOKS.storage", "allow_code", "保存项目文件", "导出全部（zip）", "论文初稿", "topProjSave", "topProjOpen"):
            self.assertIn(needle, js)
        skip = node_eval(STATIC / "projectx.js", "m.PX_STORAGE_SKIP")
        self.assertEqual(sorted(skip), ["spcCausal.v1", "spcFlows.v1", "spcReport.v1"])


if __name__ == "__main__":
    unittest.main()
