"""第 7 批：Hotelling T² 与 PCA 多元控制图、量具 R&R、方差分析（含 Tukey）。
数值与教科书例子或表格对照：Montgomery《实验设计与分析》电池寿命例子，学生化极差分布表。"""
import http.client
import json
import threading
import unittest
from collections import OrderedDict

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.stats import StatsError
    from spc_lab.stats import glm as G
    from spc_lab.stats import msa as M
    from spc_lab.stats import multivariate as MV
    from spc_lab.studio import analysis
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE

# Montgomery 例 5.1：电池寿命，材料 3 种 × 温度 3 个水平 × 4 次重复
BATTERY = {
    (1, 15): [130, 155, 74, 180], (1, 70): [34, 40, 80, 75], (1, 125): [20, 70, 82, 58],
    (2, 15): [150, 188, 159, 126], (2, 70): [136, 122, 106, 115], (2, 125): [25, 70, 58, 45],
    (3, 15): [138, 110, 168, 160], (3, 70): [174, 120, 150, 139], (3, 125): [96, 104, 82, 60],
}


def battery():
    y, mat, temp = [], [], []
    for (m, t), vals in BATTERY.items():
        for v in vals:
            y.append(v); mat.append(m); temp.append(t)
    return np.array(y, float), mat, temp


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class TukeyDistributionTests(unittest.TestCase):
    def test_table_values(self):
        for p, k, df, q in [(0.95, 3, 10, 3.877), (0.95, 4, 20, 3.958), (0.95, 5, float("inf"), 3.858),
                            (0.99, 3, 10, 5.270), (0.95, 2, 5, 3.635), (0.95, 10, 30, 4.824)]:
            self.assertAlmostEqual(G.qtukey(p, k, df), q, delta=0.005, msg=(p, k, df))

    def test_inverse(self):
        q = G.qtukey(0.95, 4, 15)
        self.assertAlmostEqual(G.ptukey(q, 4, 15), 0.95, places=4)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class GlmTests(unittest.TestCase):
    def test_montgomery_battery(self):
        y, mat, temp = battery()
        r = G.anova_glm(y, OrderedDict([("Material", mat), ("Temperature", temp)]), interactions="two")
        rows = {row["source"]: row for row in r["table"]}
        self.assertAlmostEqual(rows["Material"]["ss"], 10683.72, delta=0.1)
        self.assertAlmostEqual(rows["Temperature"]["ss"], 39118.72, delta=0.1)
        inter = [row for row in r["table"] if len(row.get("term", [])) == 2][0]
        self.assertAlmostEqual(inter["ss"], 9613.78, delta=0.1)
        self.assertEqual(inter["df"], 4)
        self.assertAlmostEqual(inter["p"], 0.0186, delta=0.0005)
        self.assertEqual(r["df_error"], 27)
        self.assertAlmostEqual(r["mse"], 675.21, delta=0.05)
        self.assertAlmostEqual(r["r2"], 0.765, delta=0.001)
        self.assertTrue(r["balanced"])
        # 温度三个水平两两都显著，字母各不相同
        temp_eff = [e for e in r["effects"] if e["factor"] == "Temperature"][0]
        self.assertEqual(len({g["group"] for g in temp_eff["tukey"]["groups"]}), 3)

    def test_one_way_tukey_letters(self):
        rng = np.random.default_rng(1)
        g = ["a"] * 8 + ["b"] * 8 + ["c"] * 8
        y = np.concatenate([rng.normal(10, 1, 8), rng.normal(10.2, 1, 8), rng.normal(15, 1, 8)])
        r = G.anova_glm(y, OrderedDict([("g", g)]), interactions="none")
        groups = {x["level"]: x["group"] for x in r["effects"][0]["tukey"]["groups"]}
        self.assertEqual(groups["a"], groups["b"])
        self.assertNotEqual(groups["a"], groups["c"])

    def test_unbalanced_sums(self):
        y, mat, temp = battery()
        keep = np.ones(y.size, bool); keep[[0, 5, 17]] = False
        r = G.anova_glm(y[keep], OrderedDict([("M", list(np.array(mat)[keep])), ("T", list(np.array(temp)[keep]))]))
        self.assertFalse(r["balanced"])
        err = [row for row in r["table"] if row["source"] == "误差"][0]
        self.assertEqual(err["df"], keep.sum() - 9)
        self.assertTrue(0 < r["r2"] < 1)

    def test_empty_cell(self):
        y, mat, temp = battery()
        keep = ~((np.array(mat) == 1) & (np.array(temp) == 15))
        with self.assertRaises(StatsError):
            G.anova_glm(y[keep], OrderedDict([("M", list(np.array(mat)[keep])), ("T", list(np.array(temp)[keep]))]))
        # 不含交互作用时可以算
        r = G.anova_glm(y[keep], OrderedDict([("M", list(np.array(mat)[keep])), ("T", list(np.array(temp)[keep]))]), interactions="none")
        self.assertEqual(len(r["table"]), 4)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class GaugeTests(unittest.TestCase):
    def sim(self, parts=10, ops=3, reps=3, sp=1.0, so=0.3, se=0.2, sint=0.0, seed=0):
        rng = np.random.default_rng(seed)
        P = rng.normal(0, sp, parts); O = rng.normal(0, so, ops); PO = rng.normal(0, sint, (parts, ops))
        y, pa, op = [], [], []
        for i in range(parts):
            for j in range(ops):
                for _ in range(reps):
                    y.append(10 + P[i] + O[j] + PO[i, j] + rng.normal(0, se)); pa.append(i); op.append("ABCDEFGHIJ"[j])
        return np.array(y), pa, op

    def test_sums_and_percentages(self):
        y, pa, op = self.sim()
        r = M.gauge_rr(y, pa, op, tolerance=6)
        tot = sum(row["ss"] for row in r["anova_full"][:-1])
        self.assertAlmostEqual(tot / r["anova_full"][-1]["ss"], 1, places=4)
        comp = {c["source_en"]: c for c in r["components"]}
        self.assertAlmostEqual(comp["Total gauge R&R"]["var"] / (comp["Repeatability"]["var"] + comp["Reproducibility"]["var"]), 1, places=4)
        self.assertAlmostEqual((comp["Total gauge R&R"]["var"] + comp["Part-to-part"]["var"]) / comp["Total variation"]["var"], 1, places=4)
        self.assertAlmostEqual(comp["Total variation"]["pct_contribution"], 100, places=6)
        self.assertGreaterEqual(r["ndc"], 1)

    def test_recovers_components(self):
        y, pa, op = self.sim(parts=60, ops=8, reps=4, sp=1.0, so=0.4, se=0.25, seed=3)
        r = M.gauge_rr(y, pa, op)
        comp = {c["source_en"]: c for c in r["components"]}
        self.assertAlmostEqual(comp["Repeatability"]["sd"], 0.25, delta=0.03)
        self.assertAlmostEqual(comp["Part-to-part"]["sd"], 1.0, delta=0.25)
        self.assertFalse(r["interaction_kept"])

    def test_interaction_kept(self):
        y, pa, op = self.sim(sint=0.5, seed=5)
        r = M.gauge_rr(y, pa, op)
        self.assertTrue(r["interaction_kept"])
        self.assertLess(r["p_interaction"], 0.25)

    def test_unbalanced(self):
        y, pa, op = self.sim()
        with self.assertRaises(StatsError):
            M.gauge_rr(y[:-1], pa[:-1], op[:-1])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class MultivariateTests(unittest.TestCase):
    def test_phase1_false_alarm_rate(self):
        rng = np.random.default_rng(11)
        C = np.array([[1, 0.6, 0.3], [0.6, 1, 0.4], [0.3, 0.4, 1]])
        flags = 0
        for _ in range(40):
            X = rng.multivariate_normal(np.zeros(3), C, size=100)
            flags += MV.hotelling(X, ["a", "b", "c"], alpha=0.01)["n_flagged"]
        self.assertAlmostEqual(flags / 4000, 0.01, delta=0.006)

    def test_contributions_sum_to_t2(self):
        rng = np.random.default_rng(2)
        X = rng.normal(size=(300, 4)); X[250:, 1] += 5
        r = MV.hotelling(X, list("abcd"), phase="phase2", ref_rows=200)
        for i in (260, 280):
            self.assertAlmostEqual(sum(r["contrib"][i]), r["t2"][i], delta=1e-3 * max(1, r["t2"][i]))
        self.assertGreater(r["n_flagged_new"], 20)
        lead = [f["top"][0]["var"] for f in r["flagged"] if f["i"] >= 250]
        self.assertGreater(lead.count("b") / len(lead), 0.8)

    def test_pca_spe_catches_broken_correlation(self):
        rng = np.random.default_rng(4)
        z = rng.normal(size=(400, 1))
        X = np.hstack([z + 0.1 * rng.normal(size=(400, 1)) for _ in range(4)])
        X[300:, 2] = -X[300:, 2]          # 相关结构被破坏，但单变量范围不变
        r = MV.pca_monitor(X, list("abcd"), ref_rows=300)
        self.assertEqual(r["k"], 1)
        new_spe = sum(1 for i in r["flags_spe"] if i >= 300)
        self.assertGreater(new_spe, 50)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ApiTests(unittest.TestCase):
    def setUp(self):
        y, mat, temp = battery()
        self.bat = STORE.add("电池寿命测试", OrderedDict([("life", y), ("material", [f"M{m}" for m in mat]), ("temp", np.array(temp, float))]), "simulated", {})
        rng = np.random.default_rng(8)
        X = rng.normal(size=(200, 3))
        self.mv = STORE.add("多元测试", OrderedDict([("x1", X[:, 0]), ("x2", X[:, 1]), ("x3", X[:, 2]), ("txt", ["a"] * 200)]), "simulated", {})

    def test_glm(self):
        r = analysis.glm({"dataset": self.bat.id, "column": "life", "factors": ["material", "temp"]})
        self.assertAlmostEqual(r["r2"], 0.765, delta=0.001)
        self.assertIn("headline", r["interpretation"]["zh"])
        json.dumps(r)
        with self.assertRaises(InputError):
            analysis.glm({"dataset": self.bat.id, "column": "life", "factors": []})
        with self.assertRaises(InputError):
            analysis.glm({"dataset": self.bat.id, "column": "life", "factors": ["life"]})

    def test_multivariate(self):
        for method in ("hotelling", "pca"):
            r = analysis.multivariate({"dataset": self.mv.id, "columns": ["x1", "x2", "x3"], "method": method,
                                       "phase": "phase2", "ref_rows": 100})
            self.assertEqual(len(r["t2"]), 200)
            json.dumps(r)
        with self.assertRaises(InputError):
            analysis.multivariate({"dataset": self.mv.id, "columns": ["x1"], "method": "hotelling"})
        with self.assertRaises(InputError):
            analysis.multivariate({"dataset": self.mv.id, "columns": ["x1", "txt"], "method": "hotelling"})
        with self.assertRaises(InputError):
            analysis.multivariate({"dataset": self.mv.id, "columns": ["x1", "x2"], "phase": "phase3"})

    def test_gauge(self):
        # 不载入示例数据（其他测试依赖示例数据的首次载入），这里自己造一份 10 × 3 × 3 的研究
        rng = np.random.default_rng(9)
        parts = rng.normal(10, 0.03, 10)
        y, pa, op = [], [], []
        for t in range(3):
            for o in "ABC":
                for i in range(10):
                    y.append(parts[i] + rng.normal(0, 0.005)); pa.append(float(i + 1)); op.append(o)
        ds = STORE.add("量具测试", OrderedDict([("part", np.array(pa)), ("operator", op), ("measurement", np.array(y))]), "simulated", {})
        r = analysis.gauge({"dataset": ds.id, "column": "measurement", "part": "part", "operator": "operator", "tolerance": 0.3})
        self.assertEqual(r["n"], 90)
        self.assertTrue(r["interpretation"]["zh"]["headline"])
        json.dumps(r)
        with self.assertRaises(InputError):
            analysis.gauge({"dataset": ds.id, "column": "measurement", "part": "measurement", "operator": "operator"})


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        y, mat, temp = battery()
        cls.ds = STORE.add("电池路由测试", OrderedDict([("life", y), ("material", [str(m) for m in mat]), ("temp", [str(t) for t in temp])]), "simulated", {})

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("POST", path, body=json.dumps(body).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, raw

    def test_routes(self):
        st, raw = self.req("/api/stats/glm", {"dataset": self.ds.id, "column": "life", "factors": ["material", "temp"]})
        self.assertEqual(st, 200, raw)
        st, raw = self.req("/api/stats/gage", {"dataset": self.ds.id, "column": "life", "part": "temp", "operator": "material"})
        self.assertEqual(st, 200, raw)
        self.assertIn("components", json.loads(raw))
        st, _ = self.req("/api/stats/t2", {"dataset": self.ds.id, "columns": ["life"]})
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
