"""预测模型（第 5 批）：趋势回归、ARIMA、Holt-Winters、GM(1,1) 和残差控制图。"""
import http.client
import json
import math
import threading
import unittest
from collections import OrderedDict

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.stats import forecast as F
    from spc_lab.stats import StatsError
    from spc_lab.studio import analysis, interpret
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE


def ar1(n, phi, seed, mu=0.0, sd=1.0):
    rng = np.random.default_rng(seed)
    e = rng.normal(0, sd, n + 200)
    z = np.zeros(n + 200)
    for t in range(1, n + 200):
        z[t] = phi * z[t - 1] + e[t]
    return mu + z[200:]


def seasonal(n=96, seed=3, slope=0.8, amp=8.0, sd=2.0, base=200.0):
    rng = np.random.default_rng(seed)
    t = np.arange(1, n + 1)
    return base + slope * t + amp * np.sin(2 * np.pi * (t - 1) / 12) + rng.normal(0, sd, n)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class RegressionTests(unittest.TestCase):
    def test_recovers_slope_and_season(self):
        x = seasonal()
        r = F.regression(x, trend="linear", period=12, h=12)
        slope = next(p for p in r["params"] if p["name"] == "时间 t")
        self.assertAlmostEqual(slope["estimate"], 0.8, delta=0.05)
        self.assertLess(slope["p"], 1e-6)
        self.assertGreater(r["regression"]["r2"], 0.95)
        self.assertEqual(len(r["params"]), 1 + 1 + 11)
        self.assertEqual(slope["name_en"], "Time t")
        f = r["forecast"]
        self.assertEqual(len(f["mean"]), 12)
        self.assertEqual(f["index"][0], 97)
        self.assertTrue(all(lo < m < hi for lo, m, hi in zip(f["lo"], f["mean"], f["hi"])))
        # 预测值接近真实均值函数
        t = np.arange(97, 109)
        truth = 200 + 0.8 * t + 8 * np.sin(2 * np.pi * (t - 1) / 12)
        self.assertLess(float(np.max(np.abs(np.array(f["mean"]) - truth))), 3.0)

    def test_errors(self):
        with self.assertRaises(StatsError):
            F.regression([1, 2, 3], trend="linear")
        with self.assertRaises(StatsError):
            F.regression(seasonal(20), period=30)
        with self.assertRaises(StatsError):
            F.regression(seasonal(), trend="cubic")
        with self.assertRaises(StatsError):
            F.regression([5.0] * 30)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ArimaTests(unittest.TestCase):
    def test_ar1_matches_ols(self):
        x = ar1(2000, 0.7, seed=11)
        r = F.arima(x, p=1, d=0, q=0, h=5)
        phi = r["params"][0]["estimate"]
        ols = float(np.polyfit(x[:-1] - x.mean(), x[1:] - x.mean(), 1)[0])
        self.assertAlmostEqual(phi, ols, delta=0.02)
        self.assertAlmostEqual(phi, 0.7, delta=0.05)
        self.assertEqual(r["name"]["zh"], "ARIMA(1,0,0)")
        # 预测区间随步数变宽
        w = np.array(r["forecast"]["hi"]) - np.array(r["forecast"]["lo"])
        self.assertTrue(np.all(np.diff(w) > 0))
        self.assertGreater(r["ljung_box"]["p"], 0.01)

    def test_auto_order_and_differencing(self):
        rng = np.random.default_rng(5)
        x = np.cumsum(rng.normal(0.5, 1, 300)) + 50
        r = F.arima(x, h=10)
        self.assertEqual(r["arima"]["order"][1], 1)
        self.assertTrue(r["arima"]["auto"])
        self.assertGreater(len(r["arima"]["candidates"]), 1)
        drift = next(p for p in r["params"] if p["name"].startswith("漂移"))
        self.assertAlmostEqual(drift["estimate"], 0.5, delta=0.25)
        self.assertTrue(all(isinstance(n, dict) and n["en"] for n in r["notes"]))

    def test_interval_coverage(self):
        # 一步预测区间的覆盖率：AR(1)，多次重复，95% 区间应覆盖约 95%
        hits, reps = 0, 120
        for s in range(reps):
            x = ar1(201, 0.5, seed=100 + s)
            r = F.arima(x[:200], p=1, d=0, q=0, h=1, level=0.95)
            if r["forecast"]["lo"][0] <= x[200] <= r["forecast"]["hi"][0]:
                hits += 1
        self.assertGreater(hits / reps, 0.88)
        self.assertLess(hits / reps, 0.995)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class HoltWintersTests(unittest.TestCase):
    def test_additive_season(self):
        x = seasonal(seed=8)
        r = F.holt_winters(x, trend=True, seasonal="add", period=12, h=12)
        self.assertLess(r["metrics"]["rmse"], 3.5)
        self.assertEqual(len(r["forecast"]["mean"]), 12)
        t = np.arange(97, 109)
        truth = 200 + 0.8 * t + 8 * np.sin(2 * np.pi * (t - 1) / 12)
        self.assertLess(float(np.mean(np.abs(np.array(r["forecast"]["mean"]) - truth))), 4.0)
        self.assertIsNotNone(r["holt_winters"]["aic"])

    def test_fixed_constants_and_ses(self):
        x = ar1(200, 0.0, seed=2, mu=10)
        r = F.holt_winters(x, trend=False, seasonal="none", alpha=0.3, h=5)
        a = next(p for p in r["params"] if p["name"].startswith("α"))
        self.assertAlmostEqual(a["estimate"], 0.3, places=6)
        self.assertTrue(a["fixed"])
        # 简单指数平滑：预测为常数
        self.assertAlmostEqual(min(r["forecast"]["mean"]), max(r["forecast"]["mean"]), places=9)

    def test_multiplicative_needs_positive(self):
        x = seasonal(seed=4) - 400
        with self.assertRaises(StatsError):
            F.holt_winters(x, seasonal="mul", period=12)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class GreyTests(unittest.TestCase):
    def test_textbook_example(self):
        # 常见教材例子：x0 = [2.874, 3.278, 3.337, 3.390, 3.679]，a ≈ -0.0372，b ≈ 3.065
        r = F.gm11([2.874, 3.278, 3.337, 3.390, 3.679], h=3)
        g = r["gm11"]
        self.assertAlmostEqual(g["a"], -0.0372, delta=0.001)
        self.assertAlmostEqual(g["b"], 3.065, delta=0.01)
        self.assertEqual(g["grade"].split("（")[0], "一级")
        self.assertIsNone(r["forecast"]["lo"])
        self.assertEqual(len(r["forecast"]["mean"]), 3)
        self.assertGreater(r["forecast"]["mean"][0], 3.679)

    def test_rejects_nonpositive(self):
        with self.assertRaises(StatsError):
            F.gm11([1, 2, -1, 3, 4])
        with self.assertRaises(StatsError):
            F.gm11([1, 2, 3])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ResidualChartAndApiTests(unittest.TestCase):
    def setUp(self):
        x = seasonal(seed=9)
        x[70:73] -= 20                       # 人为异常
        self.ds = STORE.add("预测测试", OrderedDict([("y", x), ("label", ["a"] * x.size)]), "simulated", {})

    def tearDown(self):
        STORE.remove(self.ds.id if hasattr(self.ds, "id") else self.ds["id"])

    def _id(self):
        return self.ds.id if hasattr(self.ds, "id") else self.ds["id"]

    def test_residual_chart_flags_anomaly(self):
        r = analysis.forecast({"dataset": self._id(), "column": "y", "model": "regression", "period": 12, "h": 6})
        p = r["residual_chart"]["panels"][0]
        self.assertGreater(p["n_flagged"], 0)
        self.assertTrue(any(70 <= int(f["label"]) <= 74 for f in p["flagged"]))
        it = r["interpretation"]
        self.assertEqual(it["level"], "warn")
        self.assertTrue(it["zh"]["headline"] and it["en"]["headline"])
        self.assertEqual(len(it["zh"]["checks"]), len(it["en"]["checks"]))

    def test_all_models_via_api(self):
        for req in ({"model": "regression", "trend": "quadratic"}, {"model": "arima", "p": 1, "d": "auto", "q": 0},
                    {"model": "holt_winters", "seasonal": "add", "period": 12}, {"model": "gm11", "last": 8, "h": 3}):
            req.update(dataset=self._id(), column="y")
            r = analysis.forecast(req)
            self.assertIn("interpretation", r)
            self.assertEqual(r["input"]["column"], "y")
            json.dumps(r)                        # 结果能转成 JSON（没有 NaN 以外的怪东西）
            for v in r["forecast"]["mean"]:
                self.assertTrue(math.isfinite(v))

    def test_input_errors(self):
        bad = [{"model": "nope"}, {"model": "arima", "h": 999}, {"model": "arima", "level": 2},
               {"model": "arima", "p": 9}, {"model": "regression", "period": 1}]
        for b in bad:
            b.update(dataset=self._id(), column="y")
            with self.assertRaises(InputError, msg=str(b)):
                analysis.forecast(b)
        with self.assertRaises(InputError):
            analysis.forecast({"dataset": self._id(), "column": "label", "model": "arima"})

    def test_interpret_handles_sparse_result(self):
        it = interpret.forecast({"model": "arima", "name": {"zh": "ARIMA", "en": "ARIMA"}, "n": 10})
        self.assertIn("headline", it["zh"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ForecastServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("POST", "/api/stats/forecast", body=json.dumps(body).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, raw

    def test_route(self):
        ds = STORE.add("预测路由测试", OrderedDict([("y", seasonal(seed=12))]), "simulated", {})
        did = ds.id if hasattr(ds, "id") else ds["id"]
        try:
            st, raw = self.req({"dataset": did, "column": "y", "model": "holt_winters", "seasonal": "add", "period": 12})
            self.assertEqual(st, 200, raw)
            self.assertEqual(len(json.loads(raw)["forecast"]["mean"]), 12)
            st, raw = self.req({"dataset": did, "column": "y", "model": "bad"})
            self.assertEqual(st, 400)
        finally:
            STORE.remove(did)


if __name__ == "__main__":
    unittest.main()
