"""第 8 批：可解释报警——变点估计、变化类型判断、MYT 分解、与历史故障比对。
数据都是固定种子的模拟数据，变化的位置和类型已知。"""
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
    from spc_lab.stats import alarm as A
    from spc_lab.studio import analysis
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE


def _corr_data(n, seed, rho=0.7):
    rng = np.random.default_rng(seed)
    C = np.array([[1, rho, 0.3], [rho, 1, 0.3], [0.3, 0.3, 1.0]])
    return rng.normal(size=(n, 3)) @ np.linalg.cholesky(C).T


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ExplainTests(unittest.TestCase):
    NAMES = ["a", "b", "c"]

    def test_step_change_point(self):
        X = _corr_data(500, 1)
        X[300:, 0] += 2.0
        r0 = A.explain(X, self.NAMES, 200, after=300)       # 自动找报警：变化后很快报警
        self.assertGreaterEqual(r0["alarm"], 300)
        r = A.explain(X, self.NAMES, 200, alarm=325)          # 变点之后有 25 个点，类型才分得清
        self.assertIn(r["best"], ("step", "step_variance"))
        cr = r["best_info"]["change_row"]
        self.assertLessEqual(abs(cr - 300), 3)
        lo, hi = r["best_info"]["ci_rows"]
        self.assertLessEqual(lo, 300)
        self.assertGreaterEqual(hi, 300)
        self.assertEqual(r["lead"][0], "a")
        self.assertAlmostEqual(r["shift"]["delta_sd"][0], 2.0, delta=0.8)

    def test_drift(self):
        X = _corr_data(600, 2)
        t = np.arange(600)
        X[350:, 1] += 0.04 * (t[350:] - 349)
        r = A.explain(X, self.NAMES, 250)
        self.assertEqual(r["best"], "drift")
        self.assertLessEqual(abs(r["best_info"]["change_row"] - 350), 25)
        self.assertGreater(r["best_info"]["slope_sd"][1], 0.01)

    def test_variance(self):
        rng = np.random.default_rng(3)
        x = rng.normal(size=500)
        x[300:] *= 3.0
        r = A.explain(x[:, None], ["y"], 200, method="shewhart", alarm=None, window=200)
        # 方差变大以后第一次报警可能很快；只要求模型判成波动变大（或阶跃 + 波动变大），变点在 300 附近
        r2 = A.explain(x[:, None], ["y"], 200, alarm=330)
        self.assertIn(r2["best"], ("variance", "step_variance"))
        self.assertLessEqual(abs(r2["best_info"]["change_row"] - 300), 8)
        self.assertGreater(r2["best_info"]["sd_ratio"], 2.0)
        self.assertGreaterEqual(r["alarm"], 300)

    def test_outlier(self):
        rng = np.random.default_rng(4)
        x = rng.normal(size=(400, 2))
        x[320] = [6.0, -6.0]
        r = A.explain(x, ["u", "v"], 200)
        self.assertEqual(r["alarm"], 320)
        self.assertEqual(r["best"], "outlier")

    def test_univariate_detectors(self):
        rng = np.random.default_rng(5)
        x = rng.normal(size=600)
        x[400:] += 1.5
        # 控制限都校准到 ARL0 = 1/α = 370.4（第 3 轮）：EWMA L = 2.8594，CUSUM h = 4.7749（原来固定 h = 5 时 ARL0 ≈ 465）
        for m, lim in (("shewhart", 3.0), ("ewma", 2.8594 * (0.2 / 1.8) ** 0.5), ("cusum", 4.7749)):
            r = A.explain(x[:, None], ["y"], 300, method=m, after=400)
            self.assertGreaterEqual(r["alarm"], 400, m)
            self.assertAlmostEqual(r["limit"], lim, places=3)
            self.assertAlmostEqual(r["lower"], -lim, places=3)
            r = A.explain(x[:, None], ["y"], 300, method=m, alarm=430)
            self.assertLessEqual(abs(r["shift"]["change_row"] - 400), 6, m)
        with self.assertRaises(StatsError):
            A.explain(np.c_[x, x], ["y", "z"], 300, method="ewma")

    def test_common_arl0_calibration(self):
        # 各方法校准到同一 ARL0（默认 370）：CUSUM k = 0.5 的 h ≈ 4.77（Montgomery 表 9.3 双侧 ARL0 ≈ 370）
        c = A.calibration(370)
        self.assertAlmostEqual(c["cusum"]["h"], 4.77, delta=0.01)
        for m in ("shewhart", "ewma", "cusum"):
            self.assertAlmostEqual(c[m]["arl0"], 370, delta=0.5, msg=m)
        self.assertAlmostEqual(c["shewhart"]["L"], 3.0, delta=0.001)
        rng = np.random.default_rng(6)
        x = rng.normal(size=500)
        x[350:] += 2
        r = A.explain(x[:, None], ["y"], 200, method="cusum", arl0=1000)
        self.assertAlmostEqual(r["arl0"], 1000)
        self.assertGreater(r["limit"], 4.77)
        used = [rw for rw in r["calibration"]["rows"] if rw["used"]]
        self.assertEqual(used[0]["method"], "cusum")
        self.assertAlmostEqual(used[0]["arl0"], 1000, delta=1.5)

    def test_relation_broken(self):
        # a 与 b 强相关（ρ = 0.95）；故障后 a 上移而 b 没跟着动：单看 b 没偏，但按 a 推算它“该动没动”
        X = _corr_data(600, 6, rho=0.95)
        X[400:, 0] += 1.5
        r = A.explain(X, self.NAMES, 300, alarm=440)
        self.assertTrue(r["myt"][1]["cond_sig"])
        self.assertFalse(r["myt"][1]["uncond_sig"])
        self.assertIn("b", r["relation_broken"])

    def test_similar_and_episode_cut(self):
        rng = np.random.default_rng(9)
        n = 1200
        X = rng.normal(size=(n, 3))
        lab = [""] * n
        def ev(s, v, name):
            X[s:s + 50] += v
            for i in range(s, s + 50):
                lab[i] = name
        ev(400, [2.0, 1.0, 0], "冷却")
        ev(600, [0, 0, -2.0], "传感器")
        ev(800, [2.0, 1.0, 0], "冷却")
        ev(1000, [0, 0, -2.0], "传感器")
        # 1100 起一次没记录的“冷却”类故障
        X[1100:] += [2.0, 1.0, 0]
        r = A.explain(X, self.NAMES, 300, labels=lab, after=1060)
        self.assertGreaterEqual(r["alarm"], 1100)
        self.assertEqual(r["similar"][0]["label"], "冷却")
        self.assertGreater(r["similar"][0]["similarity"], 0.9)
        self.assertEqual(r["label_at_alarm"], "")
        # 第二次“传感器”故障：窗口不应退回到上一段（800–849）的报警里
        r2 = A.explain(X, self.NAMES, 300, labels=lab, after=1000, window=400)
        self.assertGreaterEqual(r2["window_start"], 800)
        self.assertTrue(r2["window_cut_by_alarm"])
        self.assertEqual(r2["similar"][0]["label"], "传感器")
        self.assertLessEqual(abs(r2["shift"]["change_row"] - 1000), 3)

    def test_errors(self):
        X = _corr_data(300, 10)
        with self.assertRaises(StatsError):
            A.explain(X, self.NAMES, 3)                 # 参考数据太少
        with self.assertRaises(StatsError):
            A.explain(X, self.NAMES, 300)               # 没有监控数据
        with self.assertRaises(StatsError):
            A.explain(X, self.NAMES, 100, alarm=50)     # 报警落在参考数据里
        with self.assertRaises(StatsError):
            A.explain(X * 0.01, self.NAMES, 200, after=250, alpha=1e-6)   # 这一段没有报警
        Y = X.copy()
        Y[5, 0] = np.nan
        with self.assertRaises(StatsError):
            A.explain(Y, self.NAMES, 100)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ApiTests(unittest.TestCase):
    def setUp(self):
        X = _corr_data(500, 11)
        X[320:, 2] += 2.5
        lab = ["正常"] * 500
        for i in range(150, 200):
            lab[i] = "旧故障"
        self.ds = STORE.add("报警测试", OrderedDict([("a", X[:, 0]), ("b", X[:, 1]), ("c", X[:, 2]), ("log", lab)]), "simulated", {})

    def test_explain_alarm(self):
        r = analysis.explain_alarm({"dataset": self.ds.id, "columns": ["a", "b", "c"], "ref_rows": 140, "after": 301, "label": "log"})
        self.assertGreaterEqual(r["alarm"], 319)
        self.assertIn("headline", r["interpretation"]["zh"])
        self.assertIn("headline", r["interpretation"]["en"])
        self.assertEqual(r["lead"][0], "c")
        self.assertIn("row_labels", r["similar"][0])
        json.dumps(r)
        # 指定报警行（从 1 数）
        r2 = analysis.explain_alarm({"dataset": self.ds.id, "columns": ["c"], "ref_rows": 140, "alarm": 340})
        self.assertEqual(r2["alarm"], 339)
        self.assertEqual(r2["method"], "shewhart")
        for bad in ({"columns": [], "ref_rows": 100}, {"columns": ["a", "log"], "ref_rows": 100},
                    {"columns": ["a"], "ref_rows": 100, "method": "xyz"},
                    {"columns": ["a"], "ref_rows": 100, "label": "a"}, {"columns": ["a"], "ref_rows": 2}):
            with self.assertRaises(InputError, msg=str(bad)):
                analysis.explain_alarm({"dataset": self.ds.id, **bad})


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        X = _corr_data(400, 12)
        X[300:, 0] += 3
        cls.ds = STORE.add("报警路由测试", OrderedDict([("a", X[:, 0]), ("b", X[:, 1])]), "simulated", {})

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_route(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("POST", "/api/stats/alarm", body=json.dumps({"dataset": self.ds.id, "columns": ["a", "b"], "ref_rows": 200}).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        self.assertEqual(r.status, 200, raw)
        self.assertEqual(json.loads(raw)["best"] in A.MODEL_NAMES, True)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("POST", "/api/stats/alarm", body=json.dumps({"dataset": self.ds.id, "columns": ["a"], "ref_rows": 399}).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        r.read()
        conn.close()
        self.assertEqual(r.status, 400)


if __name__ == "__main__":
    unittest.main()
