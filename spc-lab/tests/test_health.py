"""数据体检、实证建议规则、本机 kNN 元学习器、表述库和接口的测试。
不联网；案例库用临时的 SPC_LAB_HOME，不碰你电脑上的真实文件。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from collections import OrderedDict
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.stats.dist import chi2_sf
from spc_lab.studio import advice_rules, health, health_api, interpret, meta_learner
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "spc_lab" / "studio" / "static"


def ar1(n, phi, seed):
    rng = np.random.default_rng(seed)
    e = rng.normal(size=n)
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = phi * x[t - 1] + e[t]
    return x


def status(res, key):
    return next(c["status"] for c in res["checks"] if c["key"] == key)


class ComputationTests(unittest.TestCase):
    def test_ljung_box_matches_hand_computation(self):
        x = np.random.default_rng(5).normal(size=60)
        m = 6
        n = x.size
        xc = x - x.mean()
        den = sum(v * v for v in xc)
        q = 0.0
        for k in range(1, m + 1):
            rk = sum(xc[t] * xc[t + k] for t in range(n - k)) / den
            q += rk * rk / (n - k)
        q *= n * (n + 2)
        lb = health.ljung_box(x, m)
        self.assertAlmostEqual(lb["Q"], q, places=10)
        self.assertEqual(lb["df"], m)
        self.assertAlmostEqual(lb["p"], float(chi2_sf(q, m)), places=12)

    def test_autocorrelation_flagged_iid_not(self):
        res = health.run({"x": ar1(400, 0.7, 1)})
        self.assertEqual(status(res, "autocorr"), "bad")
        self.assertLess(res["per_column"]["x"]["ljung_box"]["p"], 1e-6)
        self.assertGreater(res["per_column"]["x"]["lag1"], 0.5)
        iid = health.run({"x": np.random.default_rng(2).normal(size=400)})
        self.assertEqual(status(iid, "autocorr"), "ok")
        self.assertGreater(iid["per_column"]["x"]["ljung_box"]["p"], 0.01)

    def test_skewed_flagged_non_normal(self):
        res = health.run({"x": np.random.default_rng(3).lognormal(0, 0.8, 300)})
        self.assertEqual(status(res, "normality"), "bad")
        self.assertGreater(res["per_column"]["x"]["skewness"], 1)
        self.assertLess(res["per_column"]["x"]["jarque_bera"]["p"], 0.001)
        ok = health.run({"x": np.random.default_rng(4).normal(10, 2, 300)})
        self.assertEqual(status(ok, "normality"), "ok")

    def test_jarque_bera_formula(self):
        x = np.random.default_rng(9).gamma(2.0, size=200)
        m = x.mean()
        s2 = np.mean((x - m) ** 2)
        s = np.mean((x - m) ** 3) / s2 ** 1.5
        k = np.mean((x - m) ** 4) / s2 ** 2 - 3
        jb = 200 / 6 * (s ** 2 + k ** 2 / 4)
        out = health.jarque_bera(x)
        self.assertAlmostEqual(out["JB"], jb, places=9)
        self.assertAlmostEqual(out["p"], float(chi2_sf(jb, 2)), places=9)

    def test_collinear_multivariate_flagged(self):
        rng = np.random.default_rng(6)
        a = rng.normal(size=300)
        cols = {"a": a, "b": a + 0.01 * rng.normal(size=300), "c": rng.normal(size=300)}
        res = health.run(cols)
        self.assertEqual(status(res, "collinearity"), "bad")
        self.assertGreater(res["multivariate"]["cond"], 1000)
        self.assertGreater(res["meta"]["max_abs_corr"], 0.99)
        ind = health.run({k: rng.normal(size=300) for k in "abc"})
        self.assertEqual(status(ind, "collinearity"), "ok")
        self.assertLess(ind["multivariate"]["cond"], 30)

    def test_count_and_binary_detected(self):
        rng = np.random.default_rng(7)
        res = health.run({"defects": rng.poisson(2.5, 200).astype(float),
                          "fail": rng.binomial(1, 0.1, 200).astype(float),
                          "y": rng.normal(size=200)})
        kinds = {c: res["per_column"][c]["discrete"]["kind"] for c in res["columns"]}
        self.assertEqual(kinds, {"defects": "count", "fail": "binary", "y": "continuous"})
        self.assertEqual(status(res, "discrete"), "warn")
        rare = health.run({"r": (rng.random(400) < 0.03).astype(float)})   # 少见的二值事件不是“近似常数列”
        self.assertEqual(rare["near_constant"], [])
        over = health.discreteness(rng.negative_binomial(2, 0.2, 500).astype(float))
        self.assertGreater(over["dispersion"], 1.5)

    def test_missing_values_counted(self):
        rng = np.random.default_rng(8)
        a, b = rng.normal(size=200), rng.normal(size=200)
        a[[5, 50, 120]] = np.nan
        b[100:110] = np.nan
        res = health.run({"a": a, "b": b})
        mi = res["missing"]
        self.assertEqual(mi["total"], 13)
        self.assertEqual(mi["per_column"]["a"]["count"], 3)
        self.assertEqual(mi["per_column"]["a"]["pattern"], "scattered")
        self.assertEqual(mi["per_column"]["b"]["pattern"], "block")
        self.assertEqual(mi["per_column"]["b"]["longest_run"], 10)
        self.assertEqual(mi["rows_any"], 13)
        self.assertEqual(res["complete_rows"], 187)
        self.assertIn(status(res, "missing"), ("warn", "bad"))

    def test_change_point_near_true_location(self):
        rng = np.random.default_rng(10)
        x = rng.normal(size=500)
        x[300:] += 1.5
        cp = health.change_points(x)
        self.assertTrue(cp["found"])
        self.assertLessEqual(abs(cp["main"]["index"] - 301), 15)
        self.assertAlmostEqual(cp["main"]["shift_sd"], 1.5, delta=0.4)
        self.assertFalse(health.change_points(rng.normal(size=500))["found"])
        res = health.run({"x": x})
        self.assertNotEqual(status(res, "change"), "ok")
        self.assertEqual(res["phase1"]["source"], "change")
        self.assertLessEqual(abs(res["phase1"]["end"] - 300), 15)

    def test_adf_random_walk_vs_iid(self):
        rng = np.random.default_rng(11)
        rw = np.cumsum(rng.normal(size=400))
        self.assertFalse(health.adf(rw)["stationary"])
        self.assertTrue(health.adf(rng.normal(size=400))["stationary"])
        a = health.adf(rng.normal(size=400))
        self.assertLess(a["crit"]["1%"], a["crit"]["5%"])
        self.assertLess(a["crit"]["5%"], a["crit"]["10%"])

    def test_outliers_and_constant(self):
        rng = np.random.default_rng(12)
        x = rng.normal(size=300)
        x[[10, 200]] = [9.0, -8.0]
        out = health.outliers(x)
        self.assertIn(10, out["robust_z"]["index"])
        self.assertIn(200, out["iqr"]["index"])
        res = health.run({"x": x, "k": np.full(300, 2.0)})
        self.assertEqual(res["constant"], ["k"])
        self.assertEqual(status(res, "constant"), "bad")

    def test_label_and_time(self):
        lab = health.label_summary([0] * 120 + [1] * 30 + [0] * 10, True)
        self.assertEqual((lab["first_fault"], lab["faults"], lab["episodes"]), (121, 30, 1))
        self.assertEqual(lab["phase1"], [1, 120])
        txt = health.label_summary(["normal"] * 50 + ["fault3"] * 5, False)
        self.assertEqual(txt["first_fault"], 51)
        tm = health.time_summary([1, 1, 1, 2, 2, 2, 3, 3, 3], True)
        self.assertEqual((tm["subgroups"], tm["subgroup_size"]), (3, 3))
        self.assertTrue(tm["sorted"])
        self.assertFalse(health.time_summary([3, 1, 2], True)["sorted"])


class AdviceTests(unittest.TestCase):
    def ids(self, res):
        return {a["id"]: a for a in advice_rules.evaluate(res)}

    def test_rules_univariate_autocorrelated(self):
        res = health.run({"x": ar1(400, 0.7, 13)})
        a = self.ids(res)
        self.assertIn("autocorr_residuals", a)
        self.assertIn("forecast", [p["key"] for p in a["autocorr_residuals"]["pages"]])
        self.assertIn("bench_univariate", a)
        self.assertTrue({"shewhart", "ewma", "cusum"} <= {c["key"] for c in a["bench_univariate"]["charts"]})
        self.assertIn("ARL₀ = 370", a["limits_calibrate"]["zh"]["title"])
        self.assertNotIn("bench_multivariate", a)

    def test_rules_multivariate_labelled(self):
        rng = np.random.default_rng(14)
        base = rng.normal(size=300)
        cols = {"a": base, "b": base + 0.05 * rng.normal(size=300), "c": rng.normal(size=300)}
        lab = [0] * 200 + [1] * 100
        res = health.run(cols, label=("fault", lab, True))
        a = self.ids(res)
        for rid in ("collinear_pca", "bench_multivariate", "phase_label", "eval_labelled", "root_cause"):
            self.assertIn(rid, a)
        self.assertIn("ARL₀ = 200", a["limits_calibrate"]["zh"]["title"])
        self.assertEqual(res["phase1"]["end"], 200)
        self.assertIn("pca", {c["key"] for c in a["collinear_pca"]["charts"]})
        plan = advice_rules.plan(res, list(a.values()))
        self.assertEqual(plan["target_arl0"], 200)
        self.assertEqual(plan["phase2"], [201, 300])
        self.assertIn("detection_delay", plan["metrics"])

    def test_rules_count_nonnormal(self):
        rng = np.random.default_rng(15)
        a = self.ids(health.run({"d": rng.poisson(1.5, 300).astype(float)}))
        self.assertIn("count_attribute", a)
        self.assertTrue({"c", "u"} <= {c["key"] for c in a["count_attribute"]["cc_charts"]})
        self.assertNotIn("bench_univariate", a)
        b = self.ids(health.run({"x": rng.lognormal(0, 0.9, 300)}))
        self.assertIn("nonnormal", b)
        self.assertIn("2512.23602", b["nonnormal"]["cite_ids"])

    def test_chart_keys_exist_in_library(self):
        lib = set(advice_rules.chart_titles())
        self.assertTrue(lib)
        for r in advice_rules.RULES:
            for k in r.charts:
                self.assertIn(k, lib, f"{r.id}: {k}")
            for k in r.cc:
                self.assertIn(k, advice_rules.CC_CHARTS)
            for p in r.pages:
                self.assertIn(p, advice_rules.PAGE_NAMES)

    def test_citations_resolve_to_cards(self):
        cards = advice_rules.load_cards(refresh=True)
        papers = ROOT.parent / "docs" / "knowledge" / "papers"
        if not papers.is_dir():
            self.skipTest("没有 docs/knowledge 目录")
        files = {p.stem for p in papers.glob("*.md")}
        ids = {c for r in advice_rules.RULES for c in r.cites}
        self.assertTrue(ids)
        self.assertTrue(ids <= files, ids - files)
        self.assertTrue(ids <= set(cards))
        out = advice_rules.resolve(["2206.15033"])
        self.assertEqual(out[0]["year"], 2022)
        self.assertIn("Causal", out[0]["title"])

    def test_citations_skipped_without_docs(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_KNOWLEDGE": "/nonexistent/knowledge"}):
            advice_rules.load_cards(refresh=True)
            recs = advice_rules.evaluate(health.run({"x": ar1(300, 0.6, 16)}))
            r = next(a for a in recs if a["id"] == "autocorr_residuals")
            self.assertEqual(r["cites"], [])
            self.assertTrue(r["cite_ids"])
        advice_rules.load_cards(refresh=True)


class MetaLearnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_knn_takes_over_after_ten_cases(self):
        res = health.run({"x": ar1(300, 0.7, 17)})
        rules = advice_rules.evaluate(res)
        out = meta_learner.recommend(res["meta"], rules)
        self.assertEqual(out["layer_used"], "rules")
        self.assertEqual(out["knn"], [])
        for i in range(9):
            r = health.run({"x": ar1(300, 0.6 + 0.02 * i, 100 + i)})
            meta_learner.add_case(r["meta"], {"rules": ["autocorr_residuals"], "charts": ["ewma", "svdd"],
                                              "outcome": f"case {i}"}, dataset=f"d{i}")
        self.assertEqual(meta_learner.recommend(res["meta"], advice_rules.evaluate(res))["layer_used"], "rules")
        # 一个很不一样的案例（多元、计数）不应主导近邻投票
        far = health.run({"d": np.random.default_rng(1).poisson(2, 300).astype(float),
                          "e": np.random.default_rng(2).poisson(2, 300).astype(float)})
        meta_learner.add_case(far["meta"], {"rules": ["count_attribute"], "charts": ["c"]})
        self.assertEqual(len(meta_learner.load_cases()), 10)
        out = meta_learner.recommend(res["meta"], advice_rules.evaluate(res))
        self.assertEqual(out["layer_used"], "rules+knn")
        keys = {(it["kind"], it["key"]): it for it in out["knn"]}
        self.assertIn(("chart", "svdd"), keys)          # 规则没给、案例里常选的
        self.assertEqual(keys[("chart", "svdd")]["layer"], "knn")
        self.assertNotIn(("chart", "ewma"), keys)        # 规则已经给了，不重复
        ac = next(a for a in out["rules"] if a["id"] == "autocorr_residuals")
        self.assertGreater(ac["knn_support"], 0.9)
        self.assertEqual(len(out["neighbours"]), meta_learner.K)
        self.assertNotIn("count_attribute", {it["key"] for it in out["knn"]})

    def test_case_file_hygiene(self):
        with self.assertRaises(ValueError):
            meta_learner.add_case({}, {"rules": ["x"]})
        with self.assertRaises(ValueError):
            meta_learner.add_case({"log_n": 2}, {"rules": []})
        c = meta_learner.add_case({"log_n": 2, "junk": "drop me", "frac_autocorr": float("inf")},
                                  {"rules": ["a" * 200, "ok"], "outcome": "x" * 900})
        self.assertNotIn("junk", c["meta"])
        self.assertEqual(c["rules"], ["ok"])
        self.assertEqual(len(c["outcome"]), meta_learner.MAX_NOTE)
        with open(meta_learner.cases_path(), "a", encoding="utf-8") as f:
            f.write("not json\n")
        self.assertEqual(len(meta_learner.load_cases()), 1)
        self.assertTrue(meta_learner.delete_case(c["id"]))
        self.assertEqual(meta_learner.load_cases(), [])


class InterpretTests(unittest.TestCase):
    def test_phrase_library(self):
        for key, item in interpret.PHRASES.items():
            self.assertEqual(len(item["zh"]), len(item["en"]), key)
            self.assertTrue(item["zh"])
        zh, en = interpret.phrase("arl1_small")
        self.assertIn("检测延迟短", zh)
        self.assertIn("detection delay", en)
        self.assertTrue(any("ARL₀" in t["zh"] for t in interpret.term_table()))

    def test_backward_compatible(self):
        r = interpret.normality({"shapiro_wilk": {"p": 0.5}, "anderson_darling": {"p": 0.4}, "describe": {"n": 100}})
        self.assertEqual(set(r["zh"]), {"headline", "findings", "checks", "cautions", "next"})
        arl = interpret.arl_study({"tau": 1, "target_arl0": 370, "results": [
            {"name": "A", "arl0": 368, "arl0_mcse": 5, "status": "ok", "oc": [{"delta": 1, "arl": 10, "mcse": 0.5}]}]})
        for k in ("headline", "findings", "checks", "cautions", "next"):
            self.assertIn(k, arl["zh"])
        self.assertTrue(any("检测延迟短" in s for s in arl["zh"]["alt"]))
        self.assertEqual(len(arl["zh"]["alt"]), len(arl["en"]["alt"]))

    def test_health_interpretation_shape(self):
        res = health.run({"x": ar1(300, 0.7, 18)})
        adv = {"rules": advice_rules.evaluate(res)}
        t = interpret.health(res, adv)
        self.assertEqual(t["level"], "bad")
        self.assertEqual(len(t["zh"]["checks"]), len(res["checks"]))
        self.assertIn("自相关", t["zh"]["headline"])
        self.assertTrue(any("虚警" in s for s in t["zh"]["alt"]))
        self.assertTrue(t["zh"]["next"])
        good = interpret.health(health.run({"x": np.random.default_rng(19).normal(size=300)}), {"rules": []})
        self.assertEqual(good["level"], "good")


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        STORE.clear()
        rng = np.random.default_rng(20)
        n = 300
        x = ar1(n, 0.5, 21)
        self.ds = STORE.add("体检测试", OrderedDict(
            t=np.arange(1, n + 1, dtype=float), x1=x, x2=x * 0.8 + 0.2 * rng.normal(size=n),
            x3=rng.lognormal(0, 0.5, n), fault=np.r_[np.zeros(220), np.ones(80)],
            root_cause=["" if i < 220 else "x1" for i in range(n)]), "simulated")

    def tearDown(self):
        STORE.clear()
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_routes(self):
        self.assertEqual(set(health_api.ROUTES),
                         {"/api/health/check", "/api/health/confirm", "/api/health/cases", "/api/health/terms"})
        self.assertIn("health", __import__("spc_lab.studio.assistant", fromlist=["x"]).EXPLAIN_KINDS)

    def test_check_auto_columns_and_json(self):
        out = health_api.ROUTES["/api/health/check"]({"dataset": self.ds.id})
        json.dumps(out, allow_nan=False)
        self.assertEqual(out["input"]["time_col"], "t")
        self.assertEqual(out["input"]["label_col"], "fault")
        self.assertEqual(out["input"]["columns"], ["x1", "x2", "x3"])
        self.assertEqual(out["metrics"]["phase1"]["end"], 220)
        for k in ("metrics", "checks", "interpretation", "advice"):
            self.assertIn(k, out)
        self.assertEqual(out["advice"]["layer_used"], "rules")
        self.assertIn("rules", out["advice"]) and self.assertIn("knn", out["advice"])
        self.assertNotIn("x1", json.dumps(out["ai_summary"]["meta"]))  # 摘要里只有统计量
        # 明确不用时间列 / 标签列
        out2 = health_api.check({"dataset": self.ds.id, "columns": ["x1"], "time_col": "", "label_col": ""})
        self.assertIsNone(out2["metrics"]["label"])
        self.assertEqual(out2["metrics"]["dim"], 1)

    def test_check_errors(self):
        with self.assertRaises(InputError):
            health_api.check({"dataset": "nope"})
        with self.assertRaises(InputError):
            health_api.check({"dataset": self.ds.id, "columns": ["root_cause"]})
        with self.assertRaises(InputError):
            health_api.check({"dataset": self.ds.id, "columns": "x1"})
        with self.assertRaises(InputError):
            health_api.check({"dataset": self.ds.id, "label_col": "missing_col"})

    def test_confirm_and_cases(self):
        out = health_api.check({"dataset": self.ds.id})
        r = health_api.confirm({"dataset": self.ds.id, "meta": out["meta"],
                                "choices": {"rules": [a["id"] for a in out["advice"]["rules"][:3]], "charts": ["ewma"],
                                            "outcome": "残差 EWMA 最好"}})
        self.assertEqual(r["n_cases"], 1)
        r = health_api.confirm({"dataset": self.ds.id, "choices": {"charts": ["mewma"]}})  # 不带 meta 时重新体检
        self.assertEqual(r["n_cases"], 2)
        lst = health_api.cases({"action": "list"})
        self.assertEqual(lst["n_cases"], 2)
        self.assertEqual(lst["cases"][0]["charts"], ["mewma"])
        with self.assertRaises(InputError):
            health_api.confirm({"dataset": self.ds.id, "choices": {}})
        self.assertEqual(health_api.cases({"action": "clear"})["cleared"], 2)
        self.assertEqual(health_api.cases({})["n_cases"], 0)
        with self.assertRaises(InputError):
            health_api.cases({"action": "drop"})

    def test_terms(self):
        t = health_api.terms({})
        self.assertTrue(t["terms"] and t["rules"])


FAKE_DOM = r"""
const fs = require('fs'), vm = require('vm');
const dir = process.argv[1], data = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const byId = {}, handlers = {};
class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.attrs = {}; this.dataset = {}; this._text = ""; this.style = {};
    const cls = new Set(); this._cls = cls;
    this.classList = { add: (...c) => c.forEach(x => cls.add(x)), remove: (...c) => c.forEach(x => cls.delete(x)),
      contains: c => cls.has(c), toggle: (c, on) => { const v = on === undefined ? !cls.has(c) : !!on; v ? cls.add(c) : cls.delete(c); return v; } }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") byId[v] = this; if (k === "class") { this._cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach(c => this._cls.add(c)); }
    if (k === "value") this.value = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5)] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  append(...ns) { ns.forEach(n => { const c = typeof n === "string" ? { nodeType: 3, textContent: n } : n; this.children.push(c);
    if (this.tagName === "select" && this.value === undefined && c.tagName === "option") this.value = c.value; }); }
  appendChild(n) { this.append(n); return n; }
  get options() { return this.children.filter(c => c.tagName === "option"); }
  get selectedOptions() { return []; }
  get childNodes() { return this.children; }
  set textContent(t) { this._text = t; this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent || "").join(""); }
  set innerHTML(h) { this.children = []; if (this.tagName === "select") this.value = undefined; }
  get isConnected() { return true; }
  querySelector() { return null; } querySelectorAll() { return []; }
  addEventListener() {} dispatchEvent() {}
}
global.Node = El;
const box = new El("div"); box.setAttribute("id", "healthBox");
global.window = global;
global.document = { createElement: t => new El(t), createTextNode: t => ({ nodeType: 3, textContent: t }),
  createElementNS: (_, t) => new El(t), getElementById: id => byId[id] || null, querySelectorAll: () => [],
  addEventListener: (n, f) => (handlers[n] = handlers[n] || []).push(f), head: new El("head"),
  dispatchEvent: ev => (handlers[ev.type] || []).forEach(f => f(ev)), body: new El("body"), documentElement: new El("html") };
global.CustomEvent = class { constructor(type, o) { this.type = type; } };
global.Event = class { constructor(type) { this.type = type; } };
global.MutationObserver = class { observe() {} };
global.localStorage = { getItem: () => null, setItem() {} };
global.matchMedia = () => ({ matches: false });
global.history = { replaceState() {} };
global.fetch = () => Promise.reject(new Error("offline"));
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
for (const f of ["common.js", "health.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
vm.runInThisContext(`
  healthInit();
  const ui = healthInstances[0];
  ui.res = data; ui.req = { dataset: data.input.dataset };
  healthRender(ui);
  const txt = box.textContent;
  console.log(JSON.stringify({ style: !!document.head.children.find(c => c.id === "health-style"),
    hasTitle: txt.includes("数据体检与实证建议"), hasAdvice: txt.includes("实证分析建议"),
    hasConfirm: txt.includes("采纳这些建议"), hasAi: txt.includes("问 AI 补充"), len: txt.length }));
`);
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class FrontendTests(unittest.TestCase):
    def test_node_check(self):
        res = subprocess.run(["node", "--check", str(STATIC / "health.js")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_render_with_fake_dom(self):
        STORE.clear()
        rng = np.random.default_rng(22)
        x = ar1(200, 0.6, 23)
        ds = STORE.add("前端", OrderedDict(x=x, y=x + rng.normal(size=200), d=rng.poisson(3, 200).astype(float)), "simulated")
        out = health_api.check({"dataset": ds.id})
        STORE.clear()
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        try:
            res = subprocess.run(["node", "-", str(STATIC), f.name], input="process.argv.splice(1, 1);\n" + FAKE_DOM, capture_output=True, text=True, timeout=30)
        finally:
            os.unlink(f.name)
        self.assertEqual(res.returncode, 0, res.stderr)
        r = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertTrue(all(r[k] for k in ("style", "hasTitle", "hasAdvice", "hasConfirm", "hasAi")), r)

    def test_no_forbidden_edits_needed(self):
        js = (STATIC / "health.js").read_text(encoding="utf-8")
        for need in ("function healthInit", "/api/health/check", "/api/health/confirm", "/api/ai/explain",
                     "insightBlock(", "datasetSelect(", "goPage(", "health-style"):
            self.assertIn(need, js)


if __name__ == "__main__":
    unittest.main()
