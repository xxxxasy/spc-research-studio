"""案例应用 → 真实数据集（studio/realcases.py、static/cases.js）。

  - 列出真实数据：内置 NIST / NAB 实测数据（隐藏了的也列，标“已隐藏”）、已下载的公开数据集、导入的数据和
    “我的数据集”库里的导入数据；模拟、示例数据不算；
  - 自动选择：子组列 → Xbar 图、计数 → C 图、单值 → I-MR、超过 5000 行 → 相邻点取均值的 EWMA；
  - 一键案例分析：第一阶段估计、第二阶段监控、诊断（在控 ARL₀、自相关、过度离散、带标签时的检出延迟）、下一步；
  - 结果能进论文初稿（paper.autofill_analysis）和报告草稿（draft.method_sentence）；
  - 页面：导航、页面结构、公开数据集目录搬到本页、node 下的卡片渲染。

每个测试用临时的 SPC_LAB_HOME，不联网，不碰你电脑上的真实数据。
"""
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from spc_lab.studio import draft, library, paper, realcases, samples, server
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(server.__file__).resolve().parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
HAVE_REPO = (samples.DATA_DIR / "nist_lithography" / "lithography.csv").is_file()


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = os.environ.get("SPC_LAB_HOME")
        os.environ["SPC_LAB_HOME"] = self.tmp
        STORE.clear()

    def tearDown(self):
        STORE.clear()
        if self.old is None:
            os.environ.pop("SPC_LAB_HOME", None)
        else:
            os.environ["SPC_LAB_HOME"] = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def imported(self, name, cols, **meta):
        m = {"file": f"{name}.csv"}
        m.update(meta)
        return STORE.add(name, OrderedDict(cols), "imported", m)


# ====================================================================== 列出真实数据
class ListTests(TempHome):
    @unittest.skipUnless(HAVE_REPO, "需要仓库的 datasets 目录")
    def test_builtin_cards_have_source_licence_size_variables(self):
        L = realcases.datasets_api({})
        self.assertEqual(set(L), {"builtin", "public", "mine", "library", "hidden", "checked"})
        keys = [b["key"] for b in L["builtin"]]
        self.assertIn("nist_lithography", keys)
        self.assertIn("nab_machine_temperature", keys)
        lit = next(b for b in L["builtin"] if b["key"] == "nist_lithography")
        self.assertEqual(lit["kind"], "builtin")
        self.assertEqual(lit["origin"], "NIST")
        self.assertTrue(lit["license"])
        self.assertTrue(lit["source"])
        self.assertTrue(lit["size"])
        self.assertEqual(lit["rows"], 450)
        self.assertIn("linewidth", lit["variables"])
        self.assertIn("cassette", lit["variables"])
        self.assertIn("X̄-S", lit["suggest"])
        self.assertTrue(lit["steps"])
        nab = next(b for b in L["builtin"] if b["key"] == "nab_machine_temperature")
        self.assertEqual(nab["origin"], "NAB")
        self.assertEqual(nab["rows"], samples.NAB_ROWS)
        self.assertEqual(nab["variables"][0], "t")
        self.assertEqual(nab["variables"][-1], "in_anomaly_window")

    @unittest.skipUnless(HAVE_REPO, "需要仓库的 datasets 目录")
    def test_hidden_builtin_still_listed(self):
        name = samples.BUILTIN_BY_KEY["nist_lithography"]["name"]
        samples.hide_example_api({"name": name})
        L = realcases.list_real()
        lit = next(b for b in L["builtin"] if b["key"] == "nist_lithography")
        self.assertTrue(lit["hidden"])
        self.assertIn(name, L["hidden"])

    def test_mine_only_real_imports(self):
        rng = np.random.default_rng(1)
        mine = self.imported("我的轴径", {"x": rng.normal(size=40)})
        STORE.add("模拟数据", OrderedDict(x=rng.normal(size=40)), "simulated", {"process": "iid"})
        STORE.add("示例（模拟）：轴径，25 组 × 5 件", OrderedDict(x=rng.normal(size=40)), "imported", {"sample": True})
        STORE.add(samples._PUBLIC_PREFIX + "skab", OrderedDict(x=rng.normal(size=40)), "imported", {"public": "skab"})
        L = realcases.list_real()
        self.assertEqual([m["id"] for m in L["mine"]], [mine.id])
        self.assertEqual(L["mine"][0]["variables"], ["x"])
        self.assertEqual(L["mine"][0]["rows"], 40)

    def test_library_imports_listed_until_loaded(self):
        rng = np.random.default_rng(2)
        ds = self.imported("存进库的数据", {"y": rng.normal(size=30)})
        library.save_api({"dataset": ds.id})
        STORE.clear()
        L = realcases.list_real()
        self.assertEqual([x["name"] for x in L["library"]], ["存进库的数据"])
        self.assertEqual(L["library"][0]["variables"], ["y"])
        r = realcases.open_api({"kind": "library", "id": L["library"][0]["id"]})
        self.assertEqual(r["dataset"]["name"], "存进库的数据")
        L2 = realcases.list_real()
        self.assertEqual(L2["library"], [])                 # 放回内存后列在“我的真实数据”里
        self.assertEqual([m["name"] for m in L2["mine"]], ["存进库的数据"])

    def test_open_errors(self):
        with self.assertRaises(InputError):
            realcases.open_api({"kind": "nope"})
        with self.assertRaises(InputError):
            realcases.open_api({"kind": "builtin", "key": "no_such_key"})

    @unittest.skipUnless(HAVE_REPO, "需要仓库的 datasets 目录")
    def test_open_builtin_loads_once(self):
        r = realcases.open_api({"kind": "builtin", "key": "nist_wafer_defects"})
        self.assertEqual(r["plan"]["chart"], "c")
        r2 = realcases.open_api({"kind": "builtin", "key": "nist_wafer_defects"})
        self.assertEqual(r["dataset"]["id"], r2["dataset"]["id"])
        self.assertEqual(sum(1 for d in STORE.list() if d["name"] == r["dataset"]["name"]), 1)
        self.assertTrue(next(b for b in realcases.list_real()["builtin"] if b["key"] == "nist_wafer_defects")["loaded"])


# ====================================================================== 自动选择
class PlanTests(TempHome):
    def test_subgroup_column_gives_xbar(self):
        rng = np.random.default_rng(3)
        ds = self.imported("子组数据", {"subgroup": np.repeat(np.arange(1, 26), 5).astype(float),
                                      "diameter": rng.normal(10, 0.01, 125)})
        p = realcases.plan_case(ds)
        self.assertEqual(p["column"], "diameter")
        self.assertEqual(p["by"], "subgroup")
        self.assertEqual(p["chart"], "xbar_r")
        self.assertTrue(p["subgrouped"])
        self.assertEqual(p["units"], 25)
        self.assertTrue(2 <= p["phase1"] < 25)
        self.assertTrue(p["reasons"] and p["reasons_en"])

    def test_counts_give_c_chart(self):
        rng = np.random.default_rng(4)
        ds = self.imported("缺陷", {"defects": rng.poisson(6, 40).astype(float)})
        self.assertEqual(realcases.plan_case(ds)["chart"], "c")

    def test_index_column_skipped_and_imr(self):
        rng = np.random.default_rng(5)
        ds = self.imported("单值", {"t": np.arange(1, 101, dtype=float), "温度": rng.normal(50, 2, 100)})
        p = realcases.plan_case(ds)
        self.assertEqual(p["column"], "温度")
        self.assertEqual(p["chart"], "imr")
        self.assertEqual(p["phase1"], 50)                   # 单值数据：max(20, n // 3, min(100, n // 2))，至少留一半给第二阶段

    def test_long_series_uses_means_and_ewma(self):
        rng = np.random.default_rng(6)
        ds = self.imported("长序列", {"v": rng.normal(size=12001)})
        p = realcases.plan_case(ds)
        self.assertEqual(p["chart"], "ewma")
        self.assertEqual(p["size"], 3)
        self.assertEqual(p["units"], 4001)

    def test_overrides_and_errors(self):
        rng = np.random.default_rng(7)
        ds = self.imported("覆盖", {"a": rng.normal(size=60), "b": rng.normal(size=60)})
        p = realcases.plan_case(ds, {"column": "b", "chart": "cusum", "phase1": 30})
        self.assertEqual((p["column"], p["chart"], p["phase1"]), ("b", "cusum", 30))
        txt = STORE.add("文字", OrderedDict(c=["x"] * 10), "imported", {})
        with self.assertRaises(InputError):
            realcases.plan_case(txt)
        with self.assertRaises(InputError):
            realcases.run_api({"dataset": ds.id, "chart": "pareto"})


# ====================================================================== 一键案例分析
class RunTests(TempHome):
    def labelled(self, n=400, shift_at=300, seed=11):
        rng = np.random.default_rng(seed)
        x = rng.normal(0, 1, n)
        x[shift_at:] += 3.0
        y = np.zeros(n)
        y[shift_at:] = 1
        return self.imported("带标签", {"x": x, "fault": y})

    def test_labelled_detection_delay(self):
        ds = self.labelled()
        r = realcases.run_api({"dataset": ds.id})
        p = r["plan"]
        self.assertEqual((p["chart"], p["column"], p["label_col"]), ("imr", "x", "fault"))
        self.assertEqual(p["phase1"], 133)
        self.assertEqual(r["request"]["limits_from"], "estimate")
        self.assertEqual(r["request"]["phase1"], 133)
        sig = sorted(f["i"] for f in r["result"]["panels"][0]["flagged"] if f["i"] >= 300)
        delay = sig[0] - 300
        line = next(t for t in r["diagnosis"]["zh"] if "检出延迟" in t)
        self.assertIn(f"其后 {delay} 个点", line)
        self.assertIn("检出延迟", " ".join(r["diagnosis"]["zh"]))
        self.assertEqual(len(r["diagnosis"]["zh"]), len(r["diagnosis"]["en"]))
        pages = [n["page"] for n in r["next"]]
        for pg in ("cc", "cmp", "analysis", "alarm", "msa", "paper", "project"):
            self.assertIn(pg, pages)

    def test_reproducible(self):
        ds = self.labelled()
        a = realcases.run_api({"dataset": ds.id})
        b = realcases.run_api({"dataset": ds.id})
        self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))

    def test_design_arl0(self):
        ds = self.labelled()
        rw = realcases.run_api({"dataset": ds.id, "chart": "ewma"})
        # 按图上的时变限算出的值（稳态约 500，Lucas & Saccucci 1990）
        self.assertAlmostEqual(rw["arl0"]["arl"], rw["result"]["estimates"]["arl0"])
        self.assertAlmostEqual(rw["arl0"]["arl"], 500.0, delta=10)
        r = realcases.run_api({"dataset": ds.id, "chart": "cusum"})
        self.assertAlmostEqual(r["arl0"]["arl"], r["result"]["estimates"]["arl0"])   # 图上的马尔可夫链值（约 368.5）
        self.assertAlmostEqual(r["arl0"]["arl"], 370.0, delta=5)
        self.assertEqual((r["request"]["k"], r["request"]["h"]), (0.5, 4.77))
        imr = realcases.run_api({"dataset": ds.id})["arl0"]["arl"]
        self.assertAlmostEqual(imr, 91.75, delta=0.01)      # 西方电气 4 条（规则 2 为 8 点）：Champ & Woodall 1987

    def test_autocorrelation_warning(self):
        rng = np.random.default_rng(12)
        e = rng.normal(size=300)
        x = np.zeros(300)
        for i in range(1, 300):
            x[i] = 0.9 * x[i - 1] + e[i]
        ds = self.imported("自相关", {"x": x})
        r = realcases.run_api({"dataset": ds.id})
        self.assertTrue(any("自相关" in t for t in r["diagnosis"]["zh"]))
        self.assertIn("forecast", [n["page"] for n in r["next"]])

    def test_case_interpretation_for_paper_and_draft(self):
        ds = self.labelled()
        r = realcases.run_api({"dataset": ds.id})
        ci = r["case_interpretation"]
        self.assertIn("带标签", ci["zh"]["headline"])
        self.assertEqual(ci["zh"]["findings"][:len(r["diagnosis"]["zh"])], r["diagnosis"]["zh"])
        self.assertTrue(ci["en"]["headline"].startswith("Case study"))
        # 论文初稿“从分析结果填入”拿到的就是这一份（网页把它登记成 /api/stats/chart 的最近结果）
        out = paper.autofill_analysis([{"title": "质量控制图", "interpretation": ci,
                                        "config": {"api": "/api/stats/chart", "request": r["request"]}}])
        text = " ".join(b.get("text", "") for b in out["blocks"])
        self.assertIn("第二阶段", text)
        self.assertEqual(out["chapter"], "empirical")
        # 报告草稿的“方法”一句话
        s = draft.method_sentence("/api/stats/chart", r["request"], "zh")
        self.assertIn("133", s)
        self.assertIn("西方电气", s)

    @unittest.skipUnless(HAVE_REPO, "需要仓库的 datasets 目录")
    def test_builtin_presets(self):
        lit = realcases.open_api({"kind": "builtin", "key": "nist_lithography"})["dataset"]
        r = realcases.run_api({"dataset": lit["id"]})
        self.assertEqual((r["plan"]["chart"], r["plan"]["by"], r["plan"]["phase1"]), ("xbar_s", "cassette", 20))
        self.assertEqual(r["plan"]["units"], 30)
        self.assertTrue(r["plan"]["preset"])
        self.assertTrue(any("第二阶段" in t for t in r["diagnosis"]["zh"]))
        wd = realcases.open_api({"kind": "builtin", "key": "nist_wafer_defects"})["dataset"]
        r = realcases.run_api({"dataset": wd["id"]})
        self.assertEqual(r["plan"]["chart"], "c")
        self.assertTrue(any("过度离散" in t for t in r["diagnosis"]["zh"]))
        self.assertTrue(any("按泊松分布算" in t for t in r["diagnosis"]["zh"]))

    def test_routes_registered(self):
        for path in ("/api/case/datasets", "/api/case/open", "/api/case/run"):
            self.assertIs(server.ROUTES[path], realcases.ROUTES[path])


# ====================================================================== 页面
class PageTests(unittest.TestCase):
    def tab(self, name):
        a = HTML.index(f'<section class="tab hidden" id="tab-{name}">')
        return HTML[a:HTML.index("</section>", a)]

    def test_nav_and_layout(self):
        emp = HTML[HTML.index('data-mod="empirical"'):HTML.index('data-mod="export"')]
        self.assertLess(emp.index('data-tab="cases"'), emp.index('data-tab="analysis"'))
        t = self.tab("cases")
        self.assertIn('id="casesBox"', t)
        self.assertIn('id="dsCatalog"', t)                 # 公开数据集目录搬到这里
        self.assertIn('id="dsSites"', t)
        d = self.tab("data")
        self.assertNotIn('id="builtinBox"', d)
        self.assertNotIn('id="dsCatalog"', d)
        self.assertIn('id="dpRealPointer"', d)
        self.assertIn('data-goto="cases"', d)
        self.assertIn('<script src="/static/cases.js"></script>', HTML)
        common = (STATIC / "common.js").read_text("utf-8")
        self.assertIn('cases: "真实数据集与案例分析"', common)
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for s in ("真实数据集", "真实数据集与案例分析", "真实数据在“案例应用”"):
            self.assertIn(f'"{s}":', i18n)

    def test_tutorial_mentions_where_real_data_live(self):
        for f in ("help.js", "tour.js"):
            self.assertIn("案例应用 → 真实数据集", (STATIC / f).read_text("utf-8"), f)
        manual = Path(server.__file__).resolve().parents[3] / "docs" / "使用手册.md"
        if manual.is_file():
            m = manual.read_text("utf-8")
            self.assertIn("#### 真实数据集", m)
            self.assertIn("案例应用 → 真实数据集", m)

    def test_cases_js_wiring(self):
        js = (STATIC / "cases.js").read_text("utf-8")
        for s in ('"/api/case/datasets"', '"/api/case/open"', '"/api/case/run"', 'recordCall("/api/stats/chart"',
                  'recordResult("/api/stats/chart"', "attachRepBar", "renderCatalog", "insightBlock", "renderCc"):
            self.assertIn(s, js)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_node_check_and_card(self):
        out = subprocess.run(["node", "--check", str(STATIC / "cases.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        harness = textwrap.dedent(r"""
            class E { constructor(t) { this.tag = t; this.children = []; this.attrs = {}; this._t = ""; this.className = ""; }
              setAttribute(k, v) { this.attrs[k] = v; } append(...xs) { xs.forEach(x => this.children.push(typeof x === "string" ? Object.assign(new E("#t"), { _t: x }) : x)); }
              set textContent(v) { this._t = String(v); this.children = []; } get textContent() { return this._t + this.children.map(c => c.textContent).join(""); }
              set innerHTML(v) { this.children = []; } all() { return [this, ...this.children.flatMap(c => c.all ? c.all() : [])]; } }
            global.document = { createTextNode: t => Object.assign(new E("#t"), { _t: t }), addEventListener() {}, getElementById: () => null };
            global.el = (t, a = {}, x) => { const e = new E(t); Object.entries(a).forEach(([k, v]) => e.setAttribute(k, v)); if (x !== undefined) e.textContent = x; return e; };
            global.$ = () => null;
            const went = []; global.goPage = p => went.push(p);
            const m = require(process.argv[2]);
            const card = m.csCard({ kind: "builtin", key: "k", name: "内置：测试", origin: "NIST", license: "Public domain (US Gov)",
              source: "NIST/SEMATECH e-Handbook", source_page: "https://www.itl.nist.gov/", rows: 450, cols: 7, size: "24 KB",
              variables: ["linewidth", "cassette"], suggest: "按晶圆盒分子组画 Xbar-S 图", steps: ["第一步"], purpose: "用途" });
            m.CS.ds = { id: "d1" }; m.CS.plan = {};
            m.csGoNext("paper"); m.csGoNext("project");
            console.log(JSON.stringify({ text: card.textContent, went,
              buttons: card.all().filter(e => e.tag === "button").map(e => e.textContent) }));
        """)
        tmp = tempfile.mkdtemp()
        try:
            h = os.path.join(tmp, "h.js")
            Path(h).write_text(harness, "utf-8")
            res = subprocess.run(["node", h, str(STATIC / "cases.js")], capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr)
            o = json.loads(res.stdout.strip().splitlines()[-1])
            for s in ("内置：测试", "Public domain", "NIST/SEMATECH", "450 行 × 7 列", "24 KB", "linewidth、cassette",
                      "建议分析", "Xbar-S", "怎么用", "第一步"):
                self.assertIn(s, o["text"], s)
            self.assertEqual(o["buttons"], ["用这个数据做案例分析"])
            self.assertEqual(o["went"], ["paper", "project"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class Phase1RangeUnifiedTests(unittest.TestCase):
    """第一阶段点数的有效范围：质量控制图页和案例分析页都是 2–N；等于 N 时两页都明确写出“没有第二阶段”。"""

    def test_same_range_and_note_on_both_pages(self):
        import numpy as np
        from spc_lab.studio import api, cc_api, realcases
        from spc_lab.studio.store import STORE
        ds = STORE.add("范围", {"x": np.random.default_rng(3).normal(size=30)}, "imported", {})
        full_cc = cc_api.control_chart({"dataset": ds.id, "column": "x", "chart": "imr", "phase1": 30})
        self.assertEqual(full_cc["phase1_all"], 30)
        self.assertNotIn("phase1_all", cc_api.control_chart({"dataset": ds.id, "column": "x", "chart": "imr", "phase1": 29}))
        with self.assertRaises(api.InputError) as cm:
            cc_api.control_chart({"dataset": ds.id, "column": "x", "chart": "imr", "phase1": 31})
        self.assertIn("2 到 30", str(cm.exception))
        case = realcases.run_api({"dataset": ds.id, "column": "x", "chart": "imr", "phase1": 30})
        self.assertEqual(case["plan"]["phase1"], 30)
        self.assertTrue(any("没有第二阶段" in t for t in case["diagnosis"]["zh"]))
        with self.assertRaises(api.InputError) as cm:
            realcases.run_api({"dataset": ds.id, "column": "x", "chart": "imr", "phase1": 31})
        self.assertIn("2–30", str(cm.exception))
        js = (Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static" / "cc.js").read_text(encoding="utf-8")
        self.assertIn("r.phase1_all", js)
