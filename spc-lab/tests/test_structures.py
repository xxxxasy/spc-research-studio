"""预设数据结构、结构图示与故障可视化（studio/structures.py、static/structviz.js）的测试。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from spc_lab.studio import api, causal_api, library, server
from spc_lab.studio import structures as S
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(S.__file__).resolve().parent / "static"
HAVE_NODE = shutil.which("node") is not None


def gen(key, params=None, fault=None, n=4000, seed=5):
    s = S.BY_KEY[key]
    prm = S._params(s, params or {})
    names = S._names(s, prm)
    f = S._fault(s, fault, n, len(names) if s["viz"] == "corr" else 1, names)
    return S.generate(s, prm, n, seed, f)


def lag1(x):
    return float(np.corrcoef(x[:-1], x[1:])[0, 1])


class CatalogTests(unittest.TestCase):
    def test_catalog_complete_and_cited(self):
        cat = S.catalog_api()
        keys = [s["key"] for s in cat["structures"]]
        for k in ("iid_normal", "ar1", "ar1_noise", "arma11", "mvn_cs", "mvn_toeplitz", "mvn_block", "hd_sparse", "poisson",
                  "binomial", "linear_profile", "nonlinear_profile", "nonnormal_gamma", "nonnormal_t", "nonnormal_lognormal",
                  "te_like", "causal_sem"):
            self.assertIn(k, keys)
        for s in cat["structures"]:
            self.assertTrue(s["refs"], s["key"])
            self.assertTrue(s["desc_zh"] and s["desc_en"] and s["name_en"])
            for f in s["faults"]:
                self.assertIn(f, cat["faults"], (s["key"], f))
            self.assertIn(s["default_fault"]["type"], s["faults"])
            self.assertIn(s["viz"], ("ts", "corr", "density", "pmf", "profile", "layers", "dag"))
        txt = json.dumps(cat, ensure_ascii=False)
        for must in ("Technometrics, 34(1), 46–53", "Journal of Quality Technology, 31(2), 166–188", "30(3), 291–303",
                     "104(488), 1586–1596", "32(4), 418–426", "17(3), 245–255", "31(3), 309–316"):
            self.assertIn(must, txt)
        te = S.BY_KEY["te_like"]
        self.assertIn("不是真实的 TE 仿真器", te["desc_zh"])
        json.dumps(cat, allow_nan=False)

    def test_routes_registered(self):
        for r in ("/api/structures/catalog", "/api/structures/preview", "/api/structures/simulate",
                  "/api/structures/dataset_view", "/api/fault/preview"):
            self.assertIn(r, server.ROUTES)

    def test_every_structure_and_fault_previews(self):
        for s in S.STRUCTURES:
            for ft in (None,) + tuple(s["faults"]):
                f = dict(s["default_fault"]) if ft is None else {"type": ft, "delta": 0.5, "tau": 60, "vars": [0, 1]}
                if s["viz"] != "corr":
                    f.pop("vars", None)
                r = S.preview_api({"structure": s["key"], "fault": f, "n": 150, "seed": 2})
                json.dumps(r, allow_nan=False)
                self.assertEqual(r["viz"]["kind"], s["viz"])
                self.assertTrue(r["sample"]["vars"])
                self.assertEqual(len(r["sample"]["t"]), 150)


class GeneratorTests(unittest.TestCase):
    def test_autocorrelated(self):
        x = gen("ar1", {"phi": 0.7, "sigma": 2}, n=20000)["columns"]["x"]
        self.assertAlmostEqual(x.std(), 2.0, delta=0.12)
        self.assertAlmostEqual(lag1(x), 0.7, delta=0.03)
        x = gen("arma11", {"phi": 0.7, "theta": 0.3}, n=20000)["columns"]["x"]
        self.assertAlmostEqual(x.std(), 1.0, delta=0.06)
        self.assertAlmostEqual(lag1(x), S._acf_ts("arma11", {"phi": 0.7, "theta": 0.3})[1], delta=0.03)
        x = gen("ar1_noise", {"phi": 0.8, "psi": 0.5}, n=20000)["columns"]["x"]
        self.assertAlmostEqual(lag1(x), 0.4, delta=0.03)

    def test_nonnormal_standardised(self):
        for k, p, skew in (("nonnormal_gamma", {"shape": 2}, 2 / np.sqrt(2)), ("nonnormal_t", {"df": 6}, 0.0),
                           ("nonnormal_lognormal", {"s": 0.5}, (np.exp(.25) + 2) * np.sqrt(np.exp(.25) - 1))):
            x = gen(k, dict(p, mu=10, sigma=2), n=100000)["columns"]["x"]
            self.assertAlmostEqual(x.mean(), 10, delta=0.04)
            self.assertAlmostEqual(x.std(), 2, delta=0.06)
            z = (x - x.mean()) / x.std()
            self.assertAlmostEqual(float((z ** 3).mean()), skew, delta=0.25)
            viz = S.viz_spec(S.BY_KEY[k], S._params(S.BY_KEY[k], p), None)
            area = np.trapezoid(viz["pdf"], viz["z"]) if hasattr(np, "trapezoid") else np.trapz(viz["pdf"], viz["z"])
            self.assertAlmostEqual(float(area), 1.0, delta=0.05)

    def test_multivariate_correlation(self):
        for k, p in (("mvn_cs", {"p": 4, "rho": 0.6}), ("mvn_toeplitz", {"p": 5, "rho": 0.5}),
                     ("mvn_block", {"p": 6, "blocks": 2, "rho_in": 0.7, "rho_out": 0.1})):
            g = gen(k, p, n=20000)
            X = np.column_stack([g["columns"][v] for v in g["names"]])
            np.testing.assert_allclose(np.corrcoef(X.T), g["extra"]["corr"], atol=0.04)
        with self.assertRaises(InputError):
            S._params(S.BY_KEY["mvn_cs"], {"p": 5, "rho": -0.3})
        with self.assertRaises(InputError):
            S._params(S.BY_KEY["mvn_block"], {"p": 6, "blocks": 2, "rho_in": 0.1, "rho_out": 0.9})

    def test_counts_and_profiles(self):
        c = gen("poisson", {"lam": 4}, {"type": "mean_shift", "delta": 1, "tau": 10001}, n=20000)["columns"]["count"]
        self.assertAlmostEqual(c[:10000].mean(), 4, delta=0.1)
        self.assertAlmostEqual(c[10000:].mean(), 6, delta=0.1)
        b = gen("binomial", {"n_trials": 50, "p": 0.1}, n=20000)["columns"]
        self.assertAlmostEqual(b["prop"].mean(), 0.1, delta=0.005)
        g = gen("linear_profile", {}, {"type": "profile_slope", "delta": 0.5, "tau": 10001}, n=20000)["columns"]
        self.assertAlmostEqual(g["b0_hat"][:10000].mean(), 3, delta=0.05)
        self.assertAlmostEqual(g["b1_hat"][:10000].mean(), 2, delta=0.01)
        self.assertAlmostEqual(g["b1_hat"][10000:].mean(), 2.5, delta=0.01)
        self.assertEqual([k for k in g if k.startswith("y")], ["y1", "y2", "y3", "y4"])

    def test_fault_only_touches_affected_variables(self):
        f = {"type": "sparse_shift", "delta": 2, "tau": 100, "vars": [1, 3]}
        g1 = gen("mvn_toeplitz", {"p": 5}, f, n=300)
        g0 = gen("mvn_toeplitz", {"p": 5}, None, n=300)
        self.assertEqual(g1["onset"], {"x2": 100, "x4": 100})
        for v in ("x1", "x3", "x5"):
            np.testing.assert_array_equal(g1["columns"][v], g0["columns"][v])
        d = g1["columns"]["x2"] - g0["columns"]["x2"]
        np.testing.assert_allclose(d[:99], 0)
        np.testing.assert_allclose(d[99:], 2)
        self.assertEqual(g1["columns"]["fault"][98], 0)
        self.assertEqual(g1["columns"]["fault"][99], 1)
        g = gen("mvn_cs", {"p": 3}, {"type": "sequential", "delta": 1, "tau": 50, "vars": [2, 0], "seq_gap": 10}, n=200)
        self.assertEqual(g["onset"], {"x3": 50, "x1": 60})

    def test_corr_change(self):
        g = gen("mvn_cs", {"p": 4, "rho": 0.6}, {"type": "corr_change", "corr_new": -0.2, "tau": 10001}, n=20000)
        X = np.column_stack([g["columns"][v] for v in g["names"]])
        self.assertAlmostEqual(np.corrcoef(X[:10000].T)[0, 1], 0.6, delta=0.03)
        self.assertAlmostEqual(np.corrcoef(X[10000:].T)[0, 1], -0.2, delta=0.03)
        r = S.preview_api({"structure": "mvn_cs", "params": {"p": 4}, "fault": {"type": "corr_change", "corr_new": 0, "tau": 100}})
        self.assertIn("matrix_after", r["viz"])
        self.assertIsNotNone(r["sample"]["corr_after"])

    def test_te_like_propagation_and_sensor(self):
        g = gen("te_like", None, {"type": "mean_shift", "delta": 2, "tau": 300, "root": "R_P"}, n=600)
        on = g["onset"]
        self.assertEqual(on["R_P"], 300)
        self.assertNotIn("F_A", on)              # 上游不受影响
        self.assertIn("Q_G", on)                 # 传到产品质量
        self.assertTrue(all(v >= 300 for v in on.values()))
        g = gen("te_like", None, {"type": "mean_shift", "delta": 2, "tau": 300, "root": "R_P", "mode": "sensor"}, n=600)
        self.assertEqual(list(g["onset"]), ["R_P"])
        with self.assertRaises(InputError):
            gen("te_like", None, {"type": "mean_shift", "root": "nope"})

    def test_validation(self):
        with self.assertRaises(InputError):
            S.preview_api({"structure": "nope"})
        with self.assertRaises(InputError):
            S.preview_api({"structure": "poisson", "fault": {"type": "corr_change"}})
        with self.assertRaises(InputError):
            S.preview_api({"structure": "mvn_cs", "params": {"p": 3}, "fault": {"type": "mean_shift", "vars": [5]}})
        with self.assertRaises(InputError):
            S.preview_api({"structure": "hd_sparse", "fault": {"type": "sparse_shift"}})


class StoreAndViewTests(unittest.TestCase):
    def test_simulate_stores_and_reproduces(self):
        req = {"structure": "hd_sparse", "params": {"p": 20}, "n": 400, "seed": 9,
               "fault": {"type": "sparse_shift", "delta": 1.5, "tau": 200, "vars": [3, 7]}}
        r = S.simulate_api(req)
        ds = STORE.get(r["dataset"]["id"])
        m = ds.meta
        self.assertEqual(m["generator"], "structure")
        self.assertEqual(m["tau"], 200)
        self.assertEqual(m["onset"], {"x4": 200, "x8": 200})
        self.assertIn("Zou", m["references"])
        json.dumps(m, allow_nan=False)
        self.assertEqual(library._regen_kind(m), "structure")
        r2 = library._regenerate({"meta": m, "name": "x"})
        ds2 = STORE.get(r2["dataset"]["id"])
        np.testing.assert_array_equal(ds.numeric("x4"), ds2.numeric("x4"))
        v = S.dataset_view_api({"dataset": ds.id})
        self.assertEqual(v["vars"][:2], ["x4", "x8"])
        self.assertEqual(v["viz"]["kind"], "corr")
        self.assertIsNotNone(v["corr_before"])
        json.dumps(v, allow_nan=False)

    def test_view_for_sim_and_causal_datasets(self):
        r = api.data_simulate({"process": {"dim": 3, "corr": 0.5, "shift_dir": "first"},
                               "fault": {"type": "mean_shift", "delta": 1, "tau": 50}, "length": 200})
        v = S.dataset_view_api({"dataset": r["dataset"]["id"]})
        self.assertEqual(v["onset"], {"x1": 50})
        self.assertEqual(v["tau"], 50)
        r = causal_api.causal_simulate({"text": "x1 = e1\nx2 = 0.8*x1 + e2", "n": 300,
                                        "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 100}})
        v = S.dataset_view_api({"dataset": r["dataset"]["id"]})
        self.assertEqual(v["viz"]["kind"], "dag")
        self.assertEqual(v["tau"], 100)
        self.assertIn("x2", v["onset"])
        big = S.simulate_api({"structure": "iid_normal", "n": 5000, "fault": {"type": "drift", "tau": 2000}})
        v = S.dataset_view_api({"dataset": big["dataset"]["id"]})
        self.assertLessEqual(len(v["t"]), S.LIMITS["view_points"])

    def test_fault_preview_for_sim_page(self):
        r = S.fault_preview_api({"process": {"dim": 4, "corr": 0.5}, "fault": {"type": "sparse_shift", "delta": 2, "tau": 80, "vars": [2]}})
        self.assertEqual(r["onset"], {"x3": 80})
        self.assertEqual(r["vars"][0], "x3")
        np.testing.assert_allclose(np.array(r["series"]["x1"]), np.array(r["ic"]["x1"]))
        self.assertEqual(r["process_viz"]["kind"], "corr")
        r = S.fault_preview_api({"process": {"dim": 3, "corr": 0.5}, "fault": {"type": "corr_change", "tau": 100, "corr_new": -0.3}})
        self.assertIn("matrix_after", r["process_viz"])
        self.assertIsNotNone(r["corr_after"])
        r = S.fault_preview_api({"process": {"model": "ar1", "phi": 0.6}, "fault": {"type": "ar_change", "tau": 100, "phi_new": 0.0}})
        self.assertEqual(r["process_viz"]["kind"], "ts")
        self.assertIn("acf_after", r["process_viz"])
        r = S.fault_preview_api({"process": {"noise": "gamma"}, "fault": {"type": "none"}})
        self.assertIsNone(r["ic"])
        self.assertEqual(r["process_viz"]["kind"], "density")
        json.dumps(r, allow_nan=False)


class FrontendStaticTests(unittest.TestCase):
    def test_page_wiring(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="structBox"', html)
        self.assertIn('src="/static/structviz.js"', html)
        self.assertLess(html.index("/static/data.js"), html.index("/static/structviz.js"))
        self.assertIn("SV.datasetView", (STATIC / "data.js").read_text(encoding="utf-8"))
        i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
        for s in ("常用文献数据结构（预设）", "按此结构生成数据集", "故障预览：加入这个故障后数据长什么样"):
            self.assertIn(f'"{s}"', i18n)

    @unittest.skipUnless(HAVE_NODE, "需要 node")
    def test_node_check(self):
        for name in ("structviz.js", "data.js", "i18n.js"):
            r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, name + r.stderr)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FrontendNodeTests(unittest.TestCase):
    """在简化的假 DOM 里跑 structviz.js：预设结构选择器、故障图示条、故障预览和数据集视图都能画出来。"""

    def test_picker_gallery_and_views(self):
        from tests.test_panels import FAKE_DOM
        previews = {}
        for s in S.STRUCTURES:
            previews[s["key"]] = S.preview_api({"structure": s["key"], "fault": s["default_fault"], "n": 200, "seed": 1})
        sim = S.simulate_api({"structure": "mvn_cs", "n": 300, "fault": {"type": "mean_shift", "tau": 150, "vars": [0]}})
        data = {"catalog": S.catalog_api(), "previews": previews, "faults": api.fault_catalog(),
                "fprev": S.fault_preview_api({"process": {"dim": 3, "corr": 0.4}, "fault": {"type": "mean_shift", "delta": 1, "tau": 100}}),
                "sim": {"dataset": sim["dataset"], "datasets": []},
                "view": S.dataset_view_api({"dataset": sim["dataset"]["id"]})}
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(data, tmp, ensure_ascii=False)
        tmp.close()
        scenario = r"""
const D = JSON.parse(fs.readFileSync(process.env.SV_JSON, "utf8"));
Object.getPrototypeOf(document.body).after = function (...ns) { const p = this.parentNode; let i = p.childNodes.indexOf(this);
  ns.forEach(n => { n = p._adopt(n); p.childNodes.splice(++i, 0, n); }); };
global.LANG = "zh";
const sent = [];
global.fetch = (url, opt) => {
  const body = opt && opt.body ? JSON.parse(opt.body) : {};
  sent.push({ url, body });
  let res = null;
  if (url === "/api/structures/catalog") res = D.catalog;
  else if (url === "/api/structures/preview") res = D.previews[body.structure];
  else if (url === "/api/structures/simulate") res = D.sim;
  else if (url === "/api/structures/dataset_view") res = D.view;
  else if (url === "/api/faults") res = { faults: D.faults };
  else if (url === "/api/fault/preview") res = D.fprev;
  if (!res) return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ error: "离线测试 " + url }) });
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(JSON.stringify(res))) });
};
// 数据页容器 + “单条路径与 ARL”页的几个控件
const box = el("div", { id: "structBox" }); document.body.append(box);
const settings = el("div", { id: "simSettings" }); document.body.append(settings);
const p2 = el("div", { class: "panel" }); const mv = el("div", { id: "mvBox" }); p2.append(mv); settings.append(p2);
const p3 = el("div", { class: "panel" }); settings.append(p3);
const ft = el("select", { id: "ftype" }); ["none", "mean_shift", "drift"].forEach(v => { const o = el("option", { value: v }, v); ft.append(o); });
ft.value = "mean_shift";
const fd = el("p", { id: "faultDesc" }); p3.append(ft, fd);
for (const [id, v] of [["dim", "3"], ["delta", "1"], ["seed", "1"]]) { const i = el("input", { id, value: v }); settings.append(i); }
global.base = () => ({ process: { dim: 3, corr: 0.4 }, seed: 1, charts: [] });
global.faultBase = () => ({ type: $("ftype").value, tau: 100 });
const tc = el("section", { id: "tab-causal" }); const crow = el("div", { class: "row" }); const cf = el("select", { id: "causalFtype" });
["mean_shift", "drift"].forEach(v => cf.append(el("option", { value: v }, v))); cf.value = "mean_shift"; crow.append(cf); tc.append(crow); document.body.append(tc);
let previewed = null; global.preview = (id) => { previewed = id; };
let setDs = 0; global.setDatasets = () => { setDs++; };
vm.runInThisContext(fs.readFileSync(dir + "/structviz.js", "utf8"), { filename: "structviz.js" });
const wait = (ms) => new Promise(r => setTimeout(r, ms));
(async () => { try {
  await wait(60);
  const out = {};
  out.cards = box.querySelectorAll(".sv-card").length;
  out.kinds = {};
  for (const c of box.querySelectorAll(".sv-card")) {
    c.click(); await wait(25);
    const main = box.querySelector(".sv-main");
    out.kinds[c.getAttribute("data-skey")] = {
      figs: main.querySelectorAll(".figure").length,
      marks: main.querySelectorAll("rect").length + main.querySelectorAll("path").length + main.querySelectorAll("circle").length,
      gallery: main.querySelectorAll(".sv-fbtn").length,
      on: main.querySelectorAll(".sv-fbtn.on").length };
  }
  // 选多元结构，点“均值阶跃偏移”的图示，再生成
  box.querySelectorAll(".sv-card").find(c => c.getAttribute("data-skey") === "mvn_cs").click(); await wait(25);
  const fb = box.querySelectorAll(".sv-fbtn").find(b => b.getAttribute("data-ftype") === "drift"); fb.click(); await wait(320);
  out.ftypeAfterClick = $("sv_ftype").value;
  out.hasPeriod = !!$("sv_f_drift_period");
  $("svGen").click(); await wait(25);
  const gen = sent.filter(s => s.url === "/api/structures/simulate").pop();
  out.genBody = gen && gen.body;
  out.previewed = previewed; out.setDs = setDs;
  // 数据集视图
  const holder = el("div"); document.body.append(holder);
  SV.datasetView(D.sim.dataset, holder); await wait(25);
  out.viewFigs = holder.querySelectorAll(".figure").length;
  out.viewSummary = holder.querySelector("summary") ? holder.querySelector("summary").textContent : "";
  // 模拟页：故障图示条 + 预览
  await wait(700);
  out.simGallery = settings.querySelectorAll(".sv-fbtn").length;
  // 故障预览默认折叠（不画图），点开后才算、才画
  const fp = $("svFaultPrev");
  out.simPrevClosedFigs = fp ? fp.querySelectorAll(".figure").length : -1;
  out.simPrevOpen0 = fp ? !!fp.open : null;
  if (fp) { fp.open = true; fp.dispatchEvent(new Event("toggle")); await wait(700); }
  out.simPrevFigs = fp ? fp.querySelectorAll(".figure").length : -1;
  out.procFigs = $("svProcViz") ? $("svProcViz").querySelectorAll(".figure").length : -1;
  const sb = settings.querySelectorAll(".sv-fbtn").find(b => b.getAttribute("data-ftype") === "drift"); sb.click();
  out.simFtype = $("ftype").value;
  out.mvDisabled = settings.querySelectorAll(".sv-fbtn").filter(b => b.disabled).length;
  out.causalGallery = tc.querySelectorAll(".sv-fbtn").length;
  tc.querySelectorAll(".sv-fbtn")[1].click(); out.causalFtype = cf.value;
  console.log(JSON.stringify(out));
} catch (e) { console.log(JSON.stringify({ error: String(e && e.stack || e) })); } })();
"""
        try:
            r = subprocess.run(["node", "-e", FAKE_DOM + scenario, str(STATIC)], capture_output=True, text=True, timeout=60,
                               env={**os.environ, "SV_JSON": tmp.name})
        finally:
            os.unlink(tmp.name)
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertNotIn("error", res, res.get("error"))
        self.assertEqual(res["cards"], len(S.STRUCTURES))
        for k, v in res["kinds"].items():
            self.assertGreaterEqual(v["figs"], 2, k)          # 结构图示 + 故障预览
            self.assertGreater(v["marks"], 20, k)
            self.assertEqual(v["gallery"], len(S.BY_KEY[k]["faults"]) + 1, k)
            self.assertEqual(v["on"], 1, k)
        self.assertEqual(res["ftypeAfterClick"], "drift")
        self.assertTrue(res["hasPeriod"])
        self.assertEqual(res["genBody"]["structure"], "mvn_cs")
        self.assertEqual(res["genBody"]["fault"]["type"], "drift")
        self.assertEqual(res["genBody"]["fault"]["vars"], [0])
        self.assertEqual(res["previewed"], data["sim"]["dataset"]["id"])
        self.assertGreaterEqual(res["viewFigs"], 3)
        self.assertIn("故障", res["viewSummary"])
        self.assertEqual(res["simGallery"], len(data["faults"]))
        self.assertFalse(res["simPrevOpen0"])
        self.assertEqual(res["simPrevClosedFigs"], 0)
        self.assertGreaterEqual(res["simPrevFigs"], 1)
        self.assertGreaterEqual(res["procFigs"], 2)
        self.assertEqual(res["simFtype"], "drift")
        self.assertEqual(res["mvDisabled"], 0)
        self.assertEqual(res["causalGallery"], 2)
        self.assertEqual(res["causalFtype"], "drift")


if __name__ == "__main__":
    unittest.main()
