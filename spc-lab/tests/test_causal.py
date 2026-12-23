"""因果结构方程（SEM）模拟：解析器安全性、因果图、模拟正确性、故障传播标签与网页接口。"""
import os
import shutil
import subprocess
import unittest

import numpy as np

from spc_lab.engine import causal
from spc_lab.engine.causal import CausalError, graph_to_equations, parse_text, simulate
from spc_lab.studio import causal_api
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

CHAIN = "x1 = e1\nx2 = 0.8*x1 + e2\nx3 = 0.8*x2 + e3\nx4 = e4"


def edge_set(edges):
    return sorted((e["from"], e["to"], e["lag"], e["coef"], e["nonlinear"]) for e in edges)


class ParserTest(unittest.TestCase):
    def test_accepts_valid(self):
        m = parse_text("x1 = e1\nx2 = 0.8*x1 + e2  # 注释\n"
                       "x3 = 0.5*x2[t-1] + 0.3*x3[t-1] + sin(x1) + clip(x2, -1, 1) + max(x1, x2, 0) + e3\n"
                       "x2 ~ t(0.5, df=6)\nx3 ~ uniform(2)")
        self.assertEqual(m.names, ["x1", "x2", "x3"])
        self.assertEqual(m.kind, "dynamic")
        self.assertEqual(m.max_lag, 1)
        self.assertEqual(m.noise["x2"], {"noise_sd": 0.5, "noise": "t", "df": 6.0})
        self.assertEqual(m.noise["x3"]["noise"], "uniform")
        self.assertEqual(m.order.index("x1") < m.order.index("x2"), True)

    def test_rejects_unsafe(self):
        bad = ["x1 = __import__('os')", "x1 = e1.real", "x1 = (lambda: 1)()", "x1 = foo(e1)",
               "x1 = e1 if 1 else 2", "x1 = 'a'", "x1 = e1 ^ 2", "x1 = [e1][0]", "x1 = e1 < 2",
               "x1 = e1\nx2 = x1[1:2] + e2", "x1 = e1\nx2 = x1[t+1] + e2", "x1 = sin(x=e1)",
               "x1 = e2", "x1 = y + e1", "x1 = " + "1+" * 300 + "e1", "__x = e", "pi = e", "x1 = e1\nx2 = x1[t-21] + e2",
               "x1 = e1[t-1]", "x1 = True + e1"]
        for src in bad:
            with self.subTest(src=src):
                with self.assertRaises(CausalError):
                    parse_text(src)

    def test_error_messages_are_chinese(self):
        with self.assertRaises(CausalError) as cm:
            parse_text("x1 = __import__('os')")
        self.assertIn("未知函数", str(cm.exception))
        with self.assertRaises(CausalError) as cm:
            parse_text("x1 = e1 ^ 2")
        self.assertIn("**", str(cm.exception))

    def test_limits(self):
        with self.assertRaises(CausalError):
            parse_text("\n".join(f"v{i} = e" for i in range(31)))
        with self.assertRaises(CausalError):
            simulate("x1 = e1", 100001, 1)

    def test_cycle_detection(self):
        with self.assertRaises(CausalError) as cm:
            parse_text("x1 = 0.5*x3 + e1\nx2 = x1 + e2\nx3 = x2 + e3")
        self.assertIn("有环", str(cm.exception))
        self.assertIn("x1", str(cm.exception))
        with self.assertRaises(CausalError):
            parse_text("x1 = 0.5*x1 + e1")
        parse_text("x1 = 0.5*x3[t-1] + e1\nx2 = x1 + e2\nx3 = x2 + e3")   # 滞后反馈允许

    def test_static_kind_rejects_lags(self):
        with self.assertRaises(CausalError):
            parse_text("x1 = 0.5*x1[t-1] + e1", kind="static")
        self.assertEqual(parse_text("x1 = e1\nx2 = x1[t] + e2").kind, "static")

    def test_edges_and_coefficients(self):
        m = parse_text("x1 = e1\nx2 = 0.8*x1 - x1/4 + e2\nx3 = 2*(0.5*x2[t-2]) - 0.3*x3[t-1] + exp(x1) + 1 + e3")
        es = {(e["from"], e["to"], e["lag"]): e for e in m.edges}
        self.assertAlmostEqual(es[("x1", "x2", 0)]["coef"], 0.55)
        self.assertAlmostEqual(es[("x2", "x3", 2)]["coef"], 1.0)
        self.assertAlmostEqual(es[("x3", "x3", 1)]["coef"], -0.3)
        self.assertTrue(es[("x1", "x3", 0)]["nonlinear"])
        self.assertIsNone(es[("x1", "x3", 0)]["coef"])
        node = m.nodes[2]
        self.assertEqual(node["const"], 1.0)
        self.assertIn("exp(x1)", node["extra"])

    def test_graph_round_trip(self):
        src = causal.TEMPLATES[4]["text"] + "\nTc ~ t(0.5, df=4)"
        src = src.replace("Tc ~ normal(0.5)\n", "")
        m = parse_text(src)
        txt = graph_to_equations({"nodes": m.nodes, "edges": m.edges})
        m2 = parse_text(txt)
        self.assertEqual(edge_set(m.edges), edge_set(m2.edges))
        self.assertEqual(m.noise, m2.noise)
        # 改一条边的系数、加一条滞后边，再生成
        edges = [dict(e) for e in m.edges]
        edges[0]["coef"] = -0.25
        edges.append({"from": "Q", "to": "F", "lag": 2, "coef": 0.1})
        m3 = parse_text(graph_to_equations({"nodes": m.nodes, "edges": edges}))
        es = {(e["from"], e["to"], e["lag"]): e["coef"] for e in m3.edges}
        self.assertAlmostEqual(es[(edges[0]["from"], edges[0]["to"], edges[0]["lag"])], -0.25)
        self.assertAlmostEqual(es[("Q", "F", 2)], 0.1)
        with self.assertRaises(CausalError):
            graph_to_equations({"nodes": [{"name": "a"}], "edges": [{"from": "a", "to": "a", "coef": 1, "lag": 0}]})


class SimulateTest(unittest.TestCase):
    def test_chain_covariance_matches_theory(self):
        r = simulate("x1 = e1\nx2 = 0.8*x1 + e2", 40000, 11)
        c = np.cov(r["columns"]["x1"], r["columns"]["x2"])
        self.assertAlmostEqual(c[0, 1], 0.8, delta=0.04)
        self.assertAlmostEqual(c[1, 1], 1.64, delta=0.06)
        self.assertAlmostEqual(c[0, 0], 1.0, delta=0.04)

    def test_noise_sd_and_reproducible(self):
        a = simulate("x1 = e1\nx1 ~ uniform(2)", 20000, 3)["columns"]["x1"]
        b = simulate("x1 = e1\nx1 ~ uniform(2)", 20000, 3)["columns"]["x1"]
        np.testing.assert_array_equal(a, b)
        self.assertAlmostEqual(a.std(), 2.0, delta=0.06)

    def test_fault_propagates_to_descendants_only(self):
        f = {"root": "x2", "type": "mean_shift", "delta": 3, "tau": 2001}
        r = simulate(CHAIN, 4000, 5, fault=f)
        c = r["columns"]
        change = {v: c[v][2000:].mean() - c[v][:2000].mean() for v in ("x1", "x2", "x3", "x4")}
        self.assertAlmostEqual(change["x2"], 3.0, delta=0.15)
        self.assertAlmostEqual(change["x3"], 2.4, delta=0.15)
        self.assertLess(abs(change["x1"]), 0.15)
        self.assertLess(abs(change["x4"]), 0.15)
        self.assertEqual(r["onset"], {"x2": 2001, "x3": 2001})
        self.assertEqual(c["fault"][1999], 0)
        self.assertEqual(c["fault"][2000], 1)
        self.assertEqual(c["root_cause"][2000], "x2")
        self.assertEqual(c["root_cause"][0], "")
        self.assertEqual(c["affected"][2000], "x2,x3")
        self.assertEqual(c["fault_type"][2000], "mean_shift")

    def test_sensor_fault_does_not_propagate(self):
        f = {"root": "x2", "type": "mean_shift", "delta": 3, "tau": 2001, "mode": "sensor"}
        r = simulate(CHAIN, 4000, 5, fault=f)
        c = r["columns"]
        self.assertAlmostEqual(c["x2"][2000:].mean() - c["x2"][:2000].mean(), 3.0, delta=0.15)
        self.assertLess(abs(c["x3"][2000:].mean() - c["x3"][:2000].mean()), 0.15)
        self.assertEqual(r["onset"], {"x2": 2001})
        self.assertEqual(c["affected"][3000], "x2")

    def test_dynamic_lag_onset(self):
        src = "x1 = 0.5*x1[t-1] + e1\nx2 = 0.6*x1[t-2] + e2\nx3 = 0.4*x2[t-1] + 0.3*x1 + e3\nx4 = e4"
        r = simulate(src, 300, 2, fault={"root": "x1", "type": "drift", "delta": 1, "tau": 100, "period": 20})
        self.assertEqual(r["onset"], {"x1": 100, "x3": 100, "x2": 102})
        c = r["columns"]
        self.assertEqual(c["affected"][98], "")
        self.assertEqual(c["affected"][99], "x1,x3")
        self.assertEqual(c["affected"][101], "x1,x2,x3")
        # 根因自身的 AR 项使均值偏移累积：δ/(1−0.5) = 2 倍
        rs = simulate("x1 = 0.5*x1[t-1] + e1", 6000, 3, fault={"root": "x1", "type": "mean_shift", "delta": 1, "tau": 3001})
        x = rs["columns"]["x1"]
        self.assertAlmostEqual(x[3100:].mean() - x[:3000].mean(), 2.0, delta=0.2)

    def test_nonlinear_dynamic_and_fault_types(self):
        src = causal.TEMPLATES[4]["text"]
        for ft in causal.FAULT_TYPES:
            with self.subTest(ft=ft):
                r = simulate(src, 400, 4, fault={"root": "Tc", "type": ft, "delta": 2, "tau": 200, "period": 30, "prob": 0.2})
                self.assertTrue(all(np.all(np.isfinite(r["columns"][v])) for v in ("F", "Tin", "Tc", "T", "C", "Q")))
                self.assertEqual(set(r["onset"]), {"Tc", "T", "C", "Q"})

    def test_variance_scale(self):
        r = simulate("x1 = e1\nx2 = x1 + e2", 8000, 9, fault={"root": "x1", "type": "variance_scale", "delta": 3, "tau": 4001})
        x1 = r["columns"]["x1"]
        self.assertAlmostEqual(x1[4000:].var() / x1[:4000].var(), 4.0, delta=0.4)

    def test_multiple_roots(self):
        r = simulate(CHAIN, 300, 1, fault=[{"root": "x1", "type": "mean_shift", "delta": 1, "tau": 200},
                                           {"root": "x4", "type": "spike", "delta": 5, "tau": 100, "prob": 0.5}])
        c = r["columns"]
        self.assertEqual(c["root_cause"][150], "x4")
        self.assertEqual(c["root_cause"][250], "x1,x4")
        self.assertEqual(c["fault_type"][250], "mean_shift,spike")
        self.assertEqual(c["affected"][250], "x1,x2,x3,x4")

    def test_stability_warning(self):
        m = parse_text("x1 = 1.1*x1[t-1] + e1")
        self.assertTrue(any("不平稳" in w for w in m.warnings))
        m = parse_text("x1 = 0.5*x1[t-1] + e1\nx2 = 2*x1 + 0.7*x2[t-1] + e2")
        self.assertFalse(any("不平稳" in w for w in m.warnings))
        # 同期结构放大滞后反馈：x1 = 0.6 x2[t-1]，x2 = 2 x1 → x1_t = 1.2 x1_{t-1}
        m = parse_text("x1 = 0.6*x2[t-1] + e1\nx2 = 2*x1 + e2")
        self.assertTrue(any("不平稳" in w for w in m.warnings))
        with self.assertRaises(CausalError):
            simulate("x1 = 3*x1[t-1] + e1", 2000, 1, burn_in=500)

    def test_bad_fault(self):
        with self.assertRaises(CausalError):
            simulate(CHAIN, 100, 1, fault={"root": "zz", "type": "mean_shift"})
        with self.assertRaises(CausalError):
            simulate(CHAIN, 100, 1, fault={"root": "x1", "type": "mean_shift", "tau": 500})


class ApiTest(unittest.TestCase):
    def tearDown(self):
        STORE.clear()

    def test_templates(self):
        t = causal_api.causal_templates()
        self.assertGreaterEqual(len(t["templates"]), 4)
        for tp in t["templates"]:
            causal_api.causal_preview({"text": tp["text"], "n": 200, "fault": tp["fault"]})

    def test_parse_and_from_graph(self):
        r = causal_api.causal_parse({"text": CHAIN})
        self.assertEqual(r["order"][:3], ["x1", "x2", "x3"])
        self.assertEqual(set(r["layout"]), {"x1", "x2", "x3", "x4"})
        self.assertLess(r["layout"]["x1"]["x"], r["layout"]["x3"]["x"])
        edges = r["edges"] + [{"from": "x3", "to": "x4", "coef": 0.5, "lag": 1}]
        g = causal_api.causal_from_graph({"nodes": r["nodes"], "edges": edges})
        self.assertIn("x4 = 0.5*x3[t-1] + e4", g["text"])
        self.assertEqual(g["kind"], "dynamic")
        with self.assertRaises(InputError):
            causal_api.causal_parse({"text": "x1 = os.system('ls')"})
        with self.assertRaises(InputError):
            causal_api.causal_from_graph({"nodes": r["nodes"], "edges": r["edges"] + [{"from": "x3", "to": "x1", "coef": 1, "lag": 0}]})
        m = causal_api.causal_parse({"model": {"variables": [{"name": "a", "noise_sd": 2}], "equations": {"b": "a + e"}}})
        self.assertEqual(m["variables"], ["a", "b"])

    def test_preview(self):
        r = causal_api.causal_preview({"text": CHAIN, "n": 300, "seed": 2,
                                       "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 150}})
        self.assertEqual(len(r["series"]["x1"]), 300)
        self.assertEqual(r["labels"]["roots"], ["x1"])
        self.assertEqual(r["labels"]["onset"], {"x1": 150, "x2": 150, "x3": 150})
        self.assertEqual(len(r["corr"]["matrix"]), 4)
        self.assertEqual(r["corr"]["matrix"][0][0], 1.0)
        none = causal_api.causal_preview({"text": CHAIN, "fault": {"root": "", "type": "mean_shift"}})
        self.assertEqual(none["labels"]["roots"], [])
        with self.assertRaises(InputError):
            causal_api.causal_preview({"text": CHAIN, "n": 5000})

    def test_simulate_stores_dataset(self):
        fault = {"root": "x2", "type": "mean_shift", "delta": 2, "tau": 500}
        r = causal_api.causal_simulate({"text": CHAIN, "n": 1000, "seed": 7, "fault": fault, "name": "因果测试"})
        ds = STORE.get(r["dataset"]["id"])
        self.assertEqual(ds.name, "因果测试")
        self.assertEqual(list(ds.columns), ["t", "x1", "x2", "x3", "x4", "fault", "fault_type", "root_cause", "affected"])
        self.assertTrue(ds.is_numeric("fault"))
        self.assertFalse(ds.is_numeric("root_cause"))
        self.assertEqual(ds.columns["root_cause"][600], "x2")
        self.assertEqual(ds.meta["seed"], 7)
        self.assertEqual(ds.meta["onset"], {"x2": 500, "x3": 500})
        # 用元信息精确重现
        again = simulate(ds.meta["model_text"], ds.meta["n"], ds.meta["seed"], ds.meta["burn_in"], ds.meta["fault"])
        np.testing.assert_array_equal(again["columns"]["x3"], ds.columns["x3"])
        self.assertEqual(len(r["datasets"]), 1)


class FrontendTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        path = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static", "causal.js")
        res = subprocess.run(["node", "--check", path], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
