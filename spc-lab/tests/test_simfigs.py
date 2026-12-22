"""仿真实验“生成论文图”（/api/simfigs，simfigs.js）的测试：
接口返回的形状、同一种子可复现、马尔可夫链与蒙特卡洛一致、标准误公式、输入检查、页面接线和前端画图（有 node 时）。"""
import json
import math
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.engine.calibrate import arl_markov
    from spc_lab.engine.charts import ChartSpec
    from spc_lab.engine.process import ProcessSpec
    from spc_lab.engine.simulate import make_rng, simulate_run_lengths
    from spc_lab.studio import server, simfigs
    from spc_lab.studio.api import InputError

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
UNI = {"process": {"model": "iid", "noise": "normal", "dim": 1},
       "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}],
       "fault": {"type": "mean_shift", "tau": 1}, "seed": 7}
MV = {"process": {"model": "iid", "dim": 3, "corr": 0.5},
      "charts": [{"type": "library", "method": "hotelling_t2"}, {"type": "library", "method": "mewma", "params": {"lam": 0.1}}],
      "seed": 4, "figures": ["mv"], "mv": {"delta": 1.5}}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class SimFigsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t0 = time.time()
        cls.uni = simfigs.simfigs_api({**UNI, "figures": ["arl", "heatmap", "tuning", "rldist", "delay", "calib"]})
        cls.uni_seconds = time.time() - t0
        cls.mv = simfigs.simfigs_api(MV)

    def test_shapes_univariate(self):
        r = self.uni
        self.assertEqual(r["errors"], {})
        self.assertEqual(set(r["figures"]), {"arl", "heatmap", "tuning", "rldist", "delay", "calib"})
        self.assertEqual(r["seed"], 7)
        self.assertEqual(r["precision"], "fast")
        a = r["figures"]["arl"]
        self.assertEqual(a["metric"], "arl")
        self.assertEqual(a["deltas"], simfigs.DEFAULT_DELTAS)
        self.assertEqual(len(a["charts"]), 3)
        for c in a["charts"]:
            self.assertEqual(len(c["rows"]), len(a["deltas"]))
            for row in c["rows"]:
                for k in ("arl", "se", "sdrl", "sdrl_se", "mrl", "censored", "arl_markov"):
                    self.assertIn(k, row)
                self.assertGreater(row["se"], 0)
                self.assertAlmostEqual(row["se"], row["sdrl"] / math.sqrt(row["n"]), delta=1e-3 * row["se"])
        hm = r["figures"]["heatmap"]
        self.assertEqual((hm["mode"], hm["param"], hm["col_param"], hm["method"]), ("lambda_delta", "lambda", "delta", "markov"))
        self.assertEqual(len(hm["cells"]), len(hm["values"]))
        self.assertTrue(all(len(row) == len(hm["cols"]) for row in hm["cells"]))
        tu = r["figures"]["tuning"]
        self.assertEqual(len(tu["best"]), len(tu["deltas"]))
        # 小偏移的最优 λ 不大于大偏移的最优 λ（Lucas & Saccucci 1990 的经典结论）
        self.assertLessEqual(tu["best"][0]["value"], tu["best"][-1]["value"])
        rl = r["figures"]["rldist"]
        self.assertEqual([s["in_control"] for s in rl["states"]], [True, False])
        for s in rl["states"]:
            for c in s["charts"]:
                self.assertEqual(len(c["samples"]), rl["n"])
                st = c["stats"]
                self.assertLessEqual(st["min"], st["wlo"])
                self.assertLessEqual(st["wlo"], st["q1"])
                self.assertLessEqual(st["q1"], st["median"])
                self.assertLessEqual(st["median"], st["q3"])
                self.assertLessEqual(st["q3"], st["whi"])
                self.assertLessEqual(st["whi"], st["max"])
        dl = r["figures"]["delay"]
        self.assertEqual(dl["taus"], [1, 25, 50, 100, 200])
        for c in dl["charts"]:
            self.assertEqual([b["tau"] for b in c["by_tau"]], dl["taus"])
            self.assertEqual(c["by_tau"][0]["p_false_before_tau"], 0.0)   # τ = 1 时不可能在 τ 之前误报
        cal = r["figures"]["calib"]
        for c in cal["charts"]:
            self.assertGreater(len(c["trace"]), 10)
            self.assertEqual(c["trace"][-1]["n"], cal["n"])
            self.assertTrue(c["bisect"])
            self.assertEqual(len(c["h_curve"]), 25)
            arls = [p[1] for p in c["h_curve"]]
            self.assertEqual(arls, sorted(arls))     # 共同随机数下 ARL₀(h) 单调不减
        self.assertEqual([c["h_source"] for c in r["charts"]], ["calibrated"] * 3)

    def test_fast_precision_time_budget(self):
        # “快速”精度：6 种单变量图一起算，在普通电脑上约 3 秒；这里给宽松的上限
        self.assertLess(self.uni_seconds, 20)

    def test_markov_reference_agrees_with_monte_carlo(self):
        for c in self.uni["figures"]["arl"]["charts"]:
            for row in c["rows"]:
                gap = abs(row["arl"] - row["arl_markov"])
                self.assertLess(gap, 4.5 * row["se"] + 0.01 * row["arl_markov"], (c["name"], row))

    def test_grid_monte_carlo_matches_markov(self):
        req = {**UNI, "figures": ["heatmap"], "heatmap": {"mode": "k_delta", "values": [0.25, 1.0], "cols": [0.5, 1.0, 2.0]}}
        mk = simfigs.simfigs_api(req)["figures"]["heatmap"]
        with mock.patch.object(simfigs._Ctx, "markov_ok", lambda self, chart, ftype: False):
            mc = simfigs.simfigs_api(req)["figures"]["heatmap"]
        self.assertEqual((mk["method"], mc["method"]), ("markov", "monte_carlo"))
        for i, (rm, rc) in enumerate(zip(mk["cells"], mc["cells"])):
            self.assertAlmostEqual(mk["h"][i], mc["h"][i], delta=0.08 * mk["h"][i])
            for a, b in zip(rm, rc):
                # 蒙特卡洛先校准（n_cal = 1000）再评价：误差 = 评价标准误 + 校准误差（约几个百分点）
                self.assertLess(abs(a["arl"] - b["arl"]), 4 * b["se"] + 0.08 * a["arl"], (a, b))

    def test_ewma_limit_multiplier_matches_markov(self):
        # λ × L 热图：控制限 L 即标准化统计量的倍数，模拟与马尔可夫链定义一致
        proc = ProcessSpec()
        spec = ChartSpec(type="ewma", lam=0.2)
        for L, d in ((2.8, 0.0), (2.8, 1.0)):
            from spc_lab.engine.process import FaultSpec, IC
            fault = IC if d == 0 else FaultSpec(type="mean_shift", delta=d)
            rl = simulate_run_lengths(proc, spec, L, 3000, 20000, make_rng(3, 999, int(d * 10)), fault)
            x = rl.run_length.astype(float)
            mk = arl_markov(spec, proc, L, d)
            self.assertLess(abs(x.mean() - mk), 4 * x.std(ddof=1) / math.sqrt(x.size), (L, d, x.mean(), mk))

    def test_reproducible_with_seed(self):
        req = {**UNI, "figures": ["arl", "rldist", "delay"], "deltas": [0, 1]}
        a = simfigs.simfigs_api(req)
        b = simfigs.simfigs_api(req)
        self.assertEqual(json.dumps(a["figures"], sort_keys=True), json.dumps(b["figures"], sort_keys=True))
        c = simfigs.simfigs_api({**req, "seed": 8})
        self.assertNotEqual(a["figures"]["rldist"]["states"][0]["charts"][0]["samples"],
                            c["figures"]["rldist"]["states"][0]["charts"][0]["samples"])
        m2 = simfigs.simfigs_api(MV)
        self.assertEqual(json.dumps(self.mv["figures"], sort_keys=True), json.dumps(m2["figures"], sort_keys=True))

    def test_given_limits_skip_calibration(self):
        r = simfigs.simfigs_api({**UNI, "charts": [{"type": "shewhart"}], "figures": ["arl"], "deltas": [0],
                                 "hs": {"Shewhart": 3.0}})
        self.assertEqual(r["charts"][0]["h_source"], "given")
        self.assertEqual(r["figures"]["arl"]["charts"][0]["h"], 3.0)
        self.assertAlmostEqual(r["figures"]["arl"]["charts"][0]["rows"][0]["arl_markov"], 1 / (2 * (1 - 0.998650102)), delta=0.5)

    def test_ced_when_change_point_later(self):
        r = simfigs.simfigs_api({**UNI, "charts": [{"type": "ewma", "lambda": 0.1}], "figures": ["arl"], "deltas": [1.0],
                                 "fault": {"type": "mean_shift", "tau": 50}})
        a = r["figures"]["arl"]
        self.assertEqual((a["metric"], a["tau"]), ("ced", 50))
        row = a["charts"][0]["rows"][0]
        self.assertNotIn("arl_markov", row)
        self.assertGreater(row["ced"], 1)
        self.assertGreater(row["ced_se"], 0)
        self.assertGreater(row["p_false_before_tau"], 0)

    def test_multivariate_shapes(self):
        m = self.mv["figures"]["mv"]
        self.assertEqual(m["dim"], 3)
        self.assertEqual([g["label"] for g in m["by_direction"]], ["x1", "x2", "x3", "all"])
        self.assertEqual(len(m["polar"]["angles"]), 12)
        t2 = [p["arl"] for p in m["polar"]["charts"][0]["points"]]
        # Hotelling T² 只依赖马氏距离：各方向的 ARL₁ 相近（差别只来自模拟误差）
        self.assertLess(max(t2) / min(t2), 1.6)
        c = m["contribution"]
        self.assertEqual(len(c["obs"]), 3)
        self.assertEqual(c["true_vars"], [1])
        mc = m["contribution_mc"]
        for k in ("obs", "ewma"):
            self.assertAlmostEqual(sum(mc[k]["share"]), 1.0, delta=1e-4)
            self.assertAlmostEqual(sum(mc[k]["top_freq"]), 1.0, delta=1e-4)
            self.assertGreater(mc[k]["top_correct"], 1 / 3)   # 比随便猜好
        self.assertGreaterEqual(mc["ewma"]["top_correct"], mc["obs"]["top_correct"] - 0.1)

    def test_contribution_formula(self):
        rng = np.random.default_rng(0)
        a = rng.standard_normal((4, 4))
        sig = a @ a.T + 4 * np.eye(4)
        si = np.linalg.inv(sig)
        z = rng.standard_normal(4)
        t2 = z @ si @ z
        d = simfigs._contrib_rows(z, si)[0]
        for j in range(4):
            keep = [k for k in range(4) if k != j]
            t2j = z[keep] @ np.linalg.inv(sig[np.ix_(keep, keep)]) @ z[keep]
            self.assertAlmostEqual(d[j], t2 - t2j, places=9)

    def test_sdrl_standard_error(self):
        # 指数分布 n = 400：样本标准差的实际抽样标准差与矩方法公式一致（±15%）
        rng = np.random.default_rng(1)
        sets = rng.exponential(50.0, (1500, 400))
        sds = sets.std(axis=1, ddof=1)
        est = np.mean([simfigs._sdrl_se(s) for s in sets[:200]])
        self.assertAlmostEqual(est, sds.std(ddof=1), delta=0.15 * sds.std(ddof=1))

    def test_quantiles_tukey(self):
        v = np.r_[np.arange(1, 101), 1000.0]
        q = simfigs._quantiles(v)
        self.assertEqual(q["whi"], 100.0)
        self.assertEqual(q["outliers"], [1000.0])
        self.assertEqual(q["n"], 101)
        self.assertEqual(simfigs._quantiles(np.array([]))["n"], 0)

    def test_input_validation(self):
        bad = [
            {**UNI, "figures": ["nope"]},
            {**UNI, "figures": "arl"},
            {**UNI, "figures": ["arl"], "precision": "ultra"},
            {**UNI, "figures": ["arl"], "deltas": list(range(13))},
            {**UNI, "figures": ["arl"], "deltas": ["a"]},
            {**UNI, "figures": ["arl"], "deltas": [True]},
            {**UNI, "figures": ["arl"], "deltas": [99]},
            {**UNI, "figures": ["heatmap"], "heatmap": {"mode": "x"}},
            {**UNI, "figures": ["heatmap"], "heatmap": {"values": [2.0]}},
            {**UNI, "figures": ["tuning"], "tuning": {"param": "h"}},
            {**UNI, "figures": ["delay"], "delay": {"taus": [0]}},
            {**UNI, "figures": ["mv"]},
            {**UNI, "figures": ["arl"], "hs": [1, 2]},
            {**UNI, "figures": ["arl"], "seed": -1},
            {**UNI, "charts": [], "figures": ["arl"]},
            {**MV, "figures": ["heatmap"]},
        ]
        for req in bad:
            with self.assertRaises(InputError, msg=json.dumps(req)[:120]):
                simfigs.simfigs_api(req)
        # 一次要多张图时，某张图不适用只记在 errors 里，其他图照常返回
        r = simfigs.simfigs_api({**UNI, "figures": ["arl", "mv"], "deltas": [0, 1]})
        self.assertIn("arl", r["figures"])
        self.assertIn("mv", r["errors"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class SimFigsWiringTests(unittest.TestCase):
    def test_route_registered(self):
        self.assertIs(server.ROUTES["/api/simfigs"], simfigs.simfigs_api)
        src = (Path(simfigs.__file__).parent / "server.py").read_text(encoding="utf-8")
        self.assertIn("from . import simfigs", src)
        self.assertNotIn("__import__(\"simfigs\"", src)

    def test_http_round_trip(self):
        import http.client
        import threading
        srv = server.make_server(0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            def post(body):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
                conn.request("POST", "/api/simfigs", body=json.dumps(body).encode(),
                             headers={"Host": f"127.0.0.1:{port}", "Content-Type": "application/json"})
                r = conn.getresponse()
                out = r.status, json.loads(r.read())
                conn.close()
                return out
            st, body = post({**UNI, "charts": [{"type": "shewhart"}], "figures": ["arl"], "deltas": [0, 1]})
            self.assertEqual(st, 200, body)
            self.assertEqual(len(body["figures"]["arl"]["charts"][0]["rows"]), 2)
            st, body = post({**UNI, "figures": ["bogus"]})
            self.assertEqual(st, 400)
            self.assertIn("要画的图", body["error"])   # 报错用中文说明，不露出字段名 figures
        finally:
            srv.shutdown()
            srv.server_close()

    def test_page_wiring(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="/static/simfigs.js"></script>', html)
        for dep in ("common.js", "figstyle.js", "sim.js", "sweep.js", "cmp.js"):
            self.assertLess(html.index(f'/static/{dep}"'), html.index('/static/simfigs.js"'), dep)
        js = (STATIC / "simfigs.js").read_text(encoding="utf-8")
        for page in ("sim", "sweep", "cmp"):
            self.assertIn(f'id="tab-{page}"', html)
            self.assertIn(f'{page}: "tab-{page}"', js)
        self.assertIn('post("/api/simfigs"', js)
        self.assertIn("figure(title, svg)", js)            # 每张图都走 figure()：统一的“导出 ▾”（SVG / PNG / PDF）
        self.assertIn("FigStyle.errorBar", js)
        for fig in simfigs.FIGURES:
            self.assertIn(f'["{fig}", ', js)

    def test_english_strings(self):
        js = (STATIC / "simfigs.js").read_text(encoding="utf-8")
        i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
        panel = js[js.index("function mkPanel()"):js.index("const nums =")]
        zh = set(re.findall(r'"([^"]*[一-鿿][^"]*)"', panel))
        figs = js[js.index("const FIGS = ["):js.index("const DEFAULT_ON")]
        zh |= set(re.findall(r'\["\w+", "([^"]+)"', figs))
        self.assertGreater(len(zh), 20)
        missing = [s for s in zh if f'"{s}"' not in i18n]
        self.assertEqual(missing, [])


SMOKE = r"""
const fs = require("fs"), vm = require("vm");
function mk(tag) { return { tag, attrs: {}, children: [], style: {}, textContent: "",
  setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return this.attrs[k]; },
  append(...c) { this.children.push(...c); }, prepend(...c) { this.children.unshift(...c); } }; }
global.window = global;
global.localStorage = { getItem() { return null; }, setItem() {} };
global.document = { readyState: "complete", createElementNS: (ns, t) => mk(t), createElement: t => mk(t),
  getElementById: () => null, addEventListener() {}, head: mk("head"), body: mk("body") };
global.LANG = process.argv[3];
vm.runInThisContext(fs.readFileSync(process.argv[2], "utf8"));
const data = JSON.parse(fs.readFileSync(0, "utf8")), F = window.SimFigs, C = F.caps, u = data.uni.figures, m = data.mv.figures;
const bad = [];
const scan = (k, svg) => { const [, , W, H] = svg.attrs.viewBox.split(" ").map(Number);
  const walk = n => { for (const [a, v] of Object.entries(n.attrs)) {
      if (/NaN|undefined|Infinity/.test(v)) bad.push(`${k}: ${n.tag}.${a}=${v}`);
      if (["x", "x1", "x2", "cx"].includes(a) && (+v < -2 || +v > W + 2)) bad.push(`${k}: ${n.tag}.${a}=${v} out of frame`);
      if (["y", "y1", "y2", "cy"].includes(a) && (+v < -2 || +v > H + 2)) bad.push(`${k}: ${n.tag}.${a}=${v} out of frame`); }
    if (/undefined|NaN/.test(n.textContent)) bad.push(`${k}: text ${n.textContent}`);
    n.children.forEach(walk); };
  walk(svg); };
scan("arl", F.drawArl(u.arl, true)); scan("arl_lin", F.drawArl(u.arl, false)); scan("table", F.drawTable(u.arl));
scan("heat", F.drawHeat(u.heatmap)); scan("tuning", F.drawTuning(u.tuning, true));
u.rldist.states.forEach((s, i) => scan("rl" + i, F.drawRl(s, true)));
scan("delay", F.drawDelay(u.delay, true)); scan("calib", F.drawCalib(u.calib));
scan("mvdir", F.drawMvDir(m.mv, true)); scan("polar", F.drawMvPolar(m.mv));
scan("contrib", F.drawContrib(m.mv.contribution)); scan("contribmc", F.drawContribMc(m.mv.contribution_mc));
scan("path", F.drawPath(data.path));
const caps = [C.capArl(u.arl), C.capHeat(u.heatmap), C.capTuning(u.tuning), C.capDelay(u.delay), C.capCalib(u.calib),
  C.capMvDir(m.mv), C.capMvPolar(m.mv), C.capContrib(m.mv.contribution), C.capContribMc(m.mv.contribution_mc),
  ...u.rldist.states.map(s => C.capRl(u.rldist, s)), C.capPath(data.path)];
caps.forEach(c => { if (/undefined|NaN|\[object/.test(c)) bad.push("caption: " + c.slice(0, 80)); });
const csv = F.tableCsv(u.arl).trim().split("\n"), tex = F.tableLatex(u.arl);
console.log(JSON.stringify({ bad, csvRows: csv.length, csvHead: csv[0], tex: tex.includes("\\toprule") && tex.includes("\\bottomrule"),
  enCap: C.capArl(u.arl).slice(0, 40) }));
"""


@unittest.skipUnless(HAVE_NUMPY and shutil.which("node"), "需要 numpy 和 node")
class SimFigsRenderTests(unittest.TestCase):
    def test_draw_functions_render_clean_svg(self):
        uni = simfigs.simfigs_api({**UNI, "seed": 11, "figures": ["arl", "heatmap", "tuning", "rldist", "delay", "calib"],
                                   "precision": "fast"})
        mv = simfigs.simfigs_api(MV)
        path = server.ROUTES["/api/path"]({**UNI, "length": 120, "fault": {"type": "mean_shift", "tau": 40}, "delta": 1.5})
        data = json.dumps({"uni": uni, "mv": mv, "path": path})
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "smoke.js"
            script.write_text(SMOKE, encoding="utf-8")
            for lang in ("zh", "en"):
                out = subprocess.run(["node", str(script), str(STATIC / "simfigs.js"), lang], input=data,
                                     capture_output=True, text=True, timeout=60)
                self.assertEqual(out.returncode, 0, out.stderr)
                r = json.loads(out.stdout.strip().splitlines()[-1])
                self.assertEqual(r["bad"], [], lang)
                self.assertEqual(r["csvRows"], 1 + 3 * len(uni["figures"]["arl"]["deltas"]))
                self.assertTrue(r["csvHead"].startswith("chart,h,delta,arl,se,sdrl"))
                self.assertTrue(r["tex"])
                if lang == "en":
                    self.assertTrue(r["enCap"].startswith("ARL (left)"), r["enCap"])


CED_SMOKE = r"""
const fs = require("fs"), vm = require("vm");
function mk(tag) { return { tag, attrs: {}, children: [], style: {}, textContent: "",
  setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return this.attrs[k]; },
  append(...c) { this.children.push(...c); }, prepend(...c) { this.children.unshift(...c); } }; }
global.window = global;
global.localStorage = { getItem() { return null; }, setItem() {} };
global.document = { readyState: "complete", createElementNS: (ns, t) => mk(t), createElement: t => mk(t),
  getElementById: () => null, addEventListener() {}, head: mk("head"), body: mk("body") };
global.LANG = "zh";
vm.runInThisContext(fs.readFileSync(process.argv[2], "utf8"));
const F = window.SimFigs;
// δ = 0：验证的在控 ARL₀ = 370，而 CED 口径的值只有 40（假数据，故意差得很远）
const d = { deltas: [0, 1, 2], metric: "ced", tau: 50, target_arl0: 370, fault_type: "mean_shift", n: 100,
  charts: [{ name: "EWMA", h: 2.7, rows: [
    { delta: 0, arl: 370, se: 10, sdrl: 360, sdrl_se: 8, ced: 40, ced_se: 1, ced_sd: 30, ced_sd_se: 1 },
    { delta: 1, arl: 60, se: 1, sdrl: 20, sdrl_se: 1, ced: 10, ced_se: 0.5, ced_sd: 6, ced_sd_se: 0.3 },
    { delta: 2, arl: 55, se: 1, sdrl: 10, sdrl_se: 1, ced: 4, ced_se: 0.2, ced_sd: 2, ced_sd_se: 0.1 }] }] };
const svg = F.drawArl(d, false);
const circles = [], lines = [];
const walk = n => { if (n.tag === "circle" && n.attrs["data-delta"] !== undefined) circles.push(n.attrs); if (n.tag === "line") lines.push(n.attrs); (n.children || []).forEach(walk); };
walk(svg);
const left = circles.slice(0, 3);   // 左边一幅：均值（CED / ARL₀）
console.log(JSON.stringify({ cy: left.map(c => +c.cy), hollow0: left[0].fill === "#fff", filled1: left[1].fill !== "#fff",
  cap: F.caps.capArl(d), tex: F.tableLatex(d) }));
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class SimFigsCedZeroTests(unittest.TestCase):
    def test_curve_uses_verified_arl0_at_delta_zero(self):
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "ced.js"
            script.write_text(CED_SMOKE, encoding="utf-8")
            out = subprocess.run(["node", str(script), str(STATIC / "simfigs.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout.strip().splitlines()[-1])
        y0, y1, y2 = r["cy"]
        # 线性纵轴、y 向下：δ = 0 的点画的是 370（远高于 CED 的 10、4），不是 CED 口径的 40
        self.assertLess(y0, y1 - 100)
        self.assertTrue(r["hollow0"] and r["filled1"])
        self.assertIn("空心点是在控 ARL₀", r["cap"])
        self.assertIn("\\textbf{4.00 (0.20)}", r["tex"])          # 三线表 LaTeX 的并列加粗也生效了


if __name__ == "__main__":
    unittest.main()
