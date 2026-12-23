"""模拟工作台：偏态分布、单条路径、计算接口与本地网页服务的测试。"""
import http.client
import json
import os
import threading
import unittest

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.engine import ChartSpec, FaultSpec, IC, ProcessSpec, make_rng, simulate_run_lengths
    from spc_lab.engine.path import PATH_PURPOSE, chart_on_path, simulate_path
    from spc_lab.engine.process import ProcessState
    from spc_lab.studio import api
    from spc_lab.studio.presets import PRESETS
    from spc_lab.studio.server import make_server
    from spc_lab.studio.store import STORE, DataError, Store


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class NoiseTests(unittest.TestCase):
    def moments(self, spec, n=400_000):
        x = ProcessState(spec, n, np.random.default_rng(11)).step()
        m, v = x.mean(), x.var()
        return m, v, ((x - m) ** 3).mean() / v ** 1.5

    def test_skewed_noise_is_standardized(self):
        # 理论偏度：gamma 为 2/sqrt(k)；对数正态为 (e^{σ²}+2)·sqrt(e^{σ²}−1)
        for spec, skew in ((ProcessSpec(noise="gamma", gamma_shape=2.0), 2 / np.sqrt(2)),
                           (ProcessSpec(noise="gamma", gamma_shape=8.0), 2 / np.sqrt(8)),
                           (ProcessSpec(noise="lognormal", lognorm_sigma=0.5),
                            (np.exp(0.25) + 2) * np.sqrt(np.exp(0.25) - 1))):
            m, v, s = self.moments(spec)
            self.assertAlmostEqual(m, 0, delta=0.01, msg=spec.label())
            self.assertAlmostEqual(v, 1, delta=0.02, msg=spec.label())
            self.assertAlmostEqual(s, skew, delta=0.12 * skew, msg=spec.label())

    def test_ar1_with_skewed_noise_keeps_unit_variance(self):
        m, v, _ = self.moments(ProcessSpec(model="ar1", phi=0.6, noise="gamma", gamma_shape=3.0, burn_in=300))
        self.assertAlmostEqual(m, 0, delta=0.01)
        self.assertAlmostEqual(v, 1, delta=0.02)

    def test_invalid_parameters_rejected(self):
        for kw in ({"noise": "gamma", "gamma_shape": 0}, {"noise": "lognormal", "lognorm_sigma": 3},
                   {"noise": "cauchy"}):
            with self.assertRaises(ValueError):
                ProcessSpec(**kw)

    def test_labels(self):
        self.assertEqual(ProcessSpec(noise="gamma", gamma_shape=2).label(), "iid-gamma2")
        self.assertEqual(ProcessSpec(model="ar1", phi=0.5, noise="lognormal").label(), "AR1(phi=0.5)-lognorm0.5")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class PathTests(unittest.TestCase):
    def test_reproducible_and_fault_only_after_tau(self):
        proc = ProcessSpec(model="ar1", phi=0.5)
        a = simulate_path(proc, 200, 5)
        np.testing.assert_array_equal(a, simulate_path(proc, 200, 5))
        b = simulate_path(proc, 200, 5, FaultSpec("mean_shift", 1.5, tau=80))
        np.testing.assert_allclose(b - a, np.where(np.arange(1, 201) >= 80, 1.5, 0.0), atol=1e-12)
        c = simulate_path(proc, 200, 5, FaultSpec("sd_scale", 1.0, tau=50))
        np.testing.assert_allclose(c[49:], 2 * a[49:])
        np.testing.assert_array_equal(c[:49], a[:49])

    def test_first_alarm_matches_monte_carlo_engine(self):
        # 同一随机流下，单条路径的第一次报警必须等于蒙特卡洛引擎的运行长度
        cases = [(ProcessSpec(), ChartSpec("ewma", lam=0.2), 2.6, IC),
                 (ProcessSpec(noise="gamma"), ChartSpec("cusum", k=0.5), 4.0, FaultSpec("mean_shift", 0.5, tau=30)),
                 (ProcessSpec(model="ar1", phi=0.7), ChartSpec("shewhart", residual=True, phi_model=0.7), 2.8, IC)]
        for proc, chart, h, fault in cases:
            for seed in range(5):
                x = simulate_path(proc, 3000, seed, fault)
                r = chart_on_path(chart, x, h)
                rl = simulate_run_lengths(proc, chart, h, 1, 3000, make_rng(seed, PATH_PURPOSE), fault)
                self.assertEqual(r["first_alarm"] or 3000, int(rl.run_length[0]), (chart.label(), seed))
                self.assertTrue(all(r["stat"][t - 1] > h for t in r["alarms"]))
                self.assertEqual(len(r["alarms"]), int((r["stat"] > h).sum()))

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            simulate_path(ProcessSpec(), 0, 1)
        with self.assertRaises(ValueError):
            chart_on_path(ChartSpec("ewma"), np.zeros(5), 0)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ApiTests(unittest.TestCase):
    def test_presets_are_valid_requests(self):
        for p in PRESETS:
            proc = api.parse_process(p["process"])
            api.parse_fault(p["fault"])
            for c in p["charts"]:
                api.parse_chart(c, proc)
            for d in p["deltas"]:
                api.parse_fault({**p["fault"], "type": "mean_shift" if p["fault"]["type"] == "none" else p["fault"]["type"]}, d)

    def test_rejects_unsafe_or_invalid_input(self):
        proc = api.parse_process({})
        bad = [lambda: api.parse_chart({"type": "plugin", "plugin_path": "/tmp/x.py"}, proc),
               lambda: api.parse_chart({"type": "ewma", "residual": True}, proc),
               lambda: api.parse_chart({"type": "ewma", "lambda": 0}, proc),
               lambda: api.parse_chart({"type": "library", "method": "os.system"}, proc),
               lambda: api.parse_chart({"type": "library", "method": "ewma", "params": {"lam": 5}}, proc),
               lambda: api.parse_chart({"type": "library", "method": "ewma", "params": {"plugin_path": "x"}}, proc),
               lambda: api.parse_chart({"type": "library", "method": "ewma", "params": [1, 2]}, proc),
               lambda: api.parse_process({"model": "ar1", "phi": 1.0}),
               lambda: api.parse_process({"noise": "t", "df": "abc"}),
               lambda: api.parse_fault({"type": "sd_scale", "delta": -1.5}),
               lambda: api.path_demo({"charts": [{"type": "ewma"}], "length": 10**6}),
               lambda: api.path_demo({"charts": []}),
               lambda: api.arl_study({"charts": [{"type": "ewma"}], "fault": {"type": "none"}}),
               lambda: api.arl_study({"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift", "deltas": list(range(20))}})]
        for f in bad:
            with self.assertRaises(api.InputError):
                f()

    def test_path_demo(self):
        r = api.path_demo({"process": {"model": "ar1", "phi": 0.5}, "fault": {"type": "mean_shift", "delta": 2, "tau": 60},
                           "charts": [{"type": "ewma", "lambda": 0.2}, {"type": "cusum", "residual": True}],
                           "length": 150, "target_arl0": 200, "n_cal": 1000, "seed": 3})
        self.assertEqual(len(r["x"]), 150)
        self.assertEqual(r["tau"], 60)
        for c in r["charts"]:
            self.assertEqual(len(c["stat"]), 150)
            self.assertGreater(c["h"], 0)
            self.assertAlmostEqual(c["calibration_arl0"], 200, delta=40)

    def test_library_charts_in_path_demo(self):
        charts = [{"type": "library", "method": "shewhart_rules", "params": {"run": 8}},
                  {"type": "library", "method": "adaptive_ewma", "params": {"lam": 0.2, "k": 2.5}}]
        r = api.path_demo({"fault": {"type": "mean_shift", "delta": 1.5, "tau": 50}, "charts": charts,
                           "length": 120, "target_arl0": 100, "n_cal": 1000, "seed": 2})
        for c in r["charts"]:
            self.assertTrue(all(isinstance(v, float) and v == v for v in c["stat"]))  # 无穷大已换成有限数
        keys = {m["key"] for m in api.methods()["methods"]}
        self.assertIn("glr_mean", keys)

    def test_multivariate_requests(self):
        proc = {"dim": 3, "corr": 0.4}
        r = api.path_demo({"process": proc, "fault": {"type": "mean_shift", "delta": 2, "tau": 40},
                           "charts": [{"type": "library", "method": "mewma"}], "length": 80,
                           "target_arl0": 100, "n_cal": 1000, "seed": 1})
        self.assertEqual(r["dim"], 3)
        self.assertEqual(len(r["x"][0]), 3)
        with self.assertRaises(api.InputError):  # 单变量图用于多元过程
            api.path_demo({"process": proc, "charts": [{"type": "ewma"}], "length": 50})
        with self.assertRaises(api.InputError):  # 多元图用于单变量过程
            api.path_demo({"charts": [{"type": "library", "method": "mewma"}], "length": 50})
        with self.assertRaises(api.InputError):
            api.parse_process({"dim": 100})
        with self.assertRaises(api.InputError):
            api.parse_process({"dim": 3, "corr": -0.9})  # 等相关矩阵不正定

    def test_ml_chart_requests(self):
        # 机器学习图对单变量和多元过程都可用；自编码器需要至少 2 个变量；不支持残差
        r = api.path_demo({"process": {"noise": "gamma"}, "fault": {"type": "mean_shift", "delta": 3, "tau": 40},
                           "charts": [{"type": "library", "method": "knn", "params": {"n_train": 100}}],
                           "length": 60, "target_arl0": 50, "n_cal": 300, "seed": 2})
        self.assertEqual(r["charts"][0]["name"], "knn(n_train=100)")
        api.path_demo({"process": {"dim": 2}, "charts": [{"type": "library", "method": "autoencoder"}],
                       "length": 30, "target_arl0": 30, "n_cal": 300})
        with self.assertRaises(api.InputError):
            api.path_demo({"charts": [{"type": "library", "method": "autoencoder"}], "length": 30})
        with self.assertRaises(api.InputError):
            api.path_demo({"process": {"model": "ar1", "phi": 0.5},
                           "charts": [{"type": "library", "method": "knn", "residual": True, "phi_model": 0.5}],
                           "length": 30})
        with self.assertRaises(api.InputError):
            api.parse_chart({"type": "library", "method": "svdd", "params": {"nu": 2}}, None)
        self.assertIn("ml", {m["family"] for m in api.methods()["methods"]})

    def test_arl_study_orders_shifts(self):
        r = api.arl_study({"process": {"noise": "normal"}, "charts": [{"type": "ewma", "lambda": 0.1}],
                           "fault": {"type": "mean_shift", "deltas": [0.5, 1.0, 2.0], "tau": 1},
                           "target_arl0": 200, "n_cal": 2000, "n_val": 2000, "n_oc": 1000, "seed": 4})
        arl = [o["arl"] for o in r["results"][0]["oc"]]
        self.assertTrue(arl[0] > arl[1] > arl[2])
        self.assertIn(r["results"][0]["status"], ("ok", "imprecise", "off_target"))
        self.assertEqual(len(r["protocol_hash"]), 64)



@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DatasetTests(unittest.TestCase):
    def test_simulated_dataset_scale_and_columns(self):
        r = api.data_simulate({"process": {"noise": "gamma"}, "fault": {"type": "none"}, "length": 4000,
                               "mean": 50.0, "sd": 2.0, "seed": 3})
        ds = STORE.get(r["dataset"]["id"])
        self.assertEqual(list(ds.columns), ["t", "x"])
        x = ds.numeric("x")
        self.assertAlmostEqual(x.mean(), 50.0, delta=0.15)
        self.assertAlmostEqual(x.std(), 2.0, delta=0.15)
        # 和单条路径演示用同一随机流：同种子同数据
        np.testing.assert_allclose(x, simulate_path(ProcessSpec(noise="gamma"), 4000, 3) * 2 + 50)
        r = api.data_simulate({"process": {"dim": 3, "corr": 0.5}, "fault": {"type": "none"}, "length": 20})
        self.assertEqual(r["dataset"]["columns"], ["t", "x1", "x2", "x3"])

    def test_store_limits_and_text_columns(self):
        st = Store()
        ds = st.add("a", {"g": ["A", "B", ""], "y": np.array([1.0, np.nan, 3.0])}, "imported")
        summ = {s["name"]: s for s in ds.summary()}
        self.assertEqual(summ["g"]["missing"], 1)
        self.assertEqual(summ["y"]["missing"], 1)
        self.assertEqual(ds.text("y"), ["1", "", "3"])
        with self.assertRaises(DataError):
            st.add("b", {"a": [1, 2], "b": [1]}, "imported")
        with self.assertRaises(DataError):
            ds.numeric("g")
        # 满了以后：没保存的数据一份也不会被悄悄删掉，新数据被拒绝并说明怎么腾地方
        for i in range(29):
            st.add(f"n{i}", {"y": np.zeros(3)}, "imported")
        with self.assertRaises(DataError) as cm:
            st.add("n29", {"y": np.zeros(3)}, "imported")
        self.assertIn("不会自动删掉没保存的数据", str(cm.exception))
        self.assertEqual(len(st.list()), 30)
        self.assertIs(st.get(ds.id), ds)
        # 能找回来的（示例、已存进“我的数据集”的）可以移走，移走的写明去哪里找回
        st2 = Store()
        first = st2.add("示例", {"y": np.zeros(3)}, "simulated", {"sample": True})
        for i in range(30):
            st2.add(f"m{i}", {"y": np.zeros(3)}, "imported", {"library_id": f"lib_{i:012x}"})
        self.assertLessEqual(len(st2.list()), 30)
        with self.assertRaises(DataError) as cm:
            st2.get(first.id)
        self.assertIn("示例", str(cm.exception))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json", **(headers or {})}
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        out = r.status, r.read()
        conn.close()
        return out

    def test_pages_and_api(self):
        st, body = self.request("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("SPC 科研控制台".encode(), body)
        st, body = self.request("GET", "/api/methods")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(json.loads(body)["methods"]), 9)
        st, body = self.request("GET", "/api/presets")
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(body)["presets"]), len(PRESETS))
        st, body = self.request("POST", "/api/path", {"charts": [{"type": "shewhart"}], "length": 50, "n_cal": 500})
        self.assertEqual(st, 200, body)
        st, body = self.request("POST", "/api/path", {"charts": [{"type": "plugin"}]})
        self.assertEqual(st, 400)

    def test_static_files_and_datasets(self):
        for f in ("common.js", "sim.js", "data.js", "console.css"):
            st, body = self.request("GET", "/static/" + f)
            self.assertEqual(st, 200, f)
        self.assertEqual(self.request("GET", "/static/../server.py")[0], 404)
        self.assertEqual(self.request("GET", "/static/index.html")[0], 404)  # 只提供 js/css
        st, body = self.request("POST", "/api/data/simulate",
                                {"process": {"dim": 2}, "fault": {"type": "none"}, "length": 30, "mean": 10, "sd": 0.1})
        self.assertEqual(st, 200, body)
        ds = json.loads(body)["dataset"]
        st, body = self.request("GET", "/api/data/list")
        self.assertIn(ds["id"], [d["id"] for d in json.loads(body)["datasets"]])
        st, body = self.request("POST", "/api/data/preview", {"dataset": ds["id"], "limit": 5})
        self.assertEqual(len(json.loads(body)["rows"]), 5)
        self.assertEqual(self.request("POST", "/api/data/delete", {"dataset": ds["id"]})[0], 200)
        self.assertEqual(self.request("POST", "/api/data/preview", {"dataset": ds["id"]})[0], 400)

    def test_index_scripts_served_and_samples(self):
        import re
        html = open(os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static", "index.html"), encoding="utf-8").read()
        refs = re.findall(r'(?:src|href)="/static/([^"]+)"', html)
        self.assertIn("i18n.js", refs)
        self.assertIn("home.js", refs)
        for f in refs:
            self.assertEqual(self.request("GET", "/static/" + f)[0], 200, f)
        st, body = self.request("POST", "/api/data/samples", {})
        self.assertEqual(st, 200, body)
        first = json.loads(body)
        st, body = self.request("POST", "/api/data/samples", {})
        self.assertEqual(json.loads(body)["added"], [])     # 第二次不重复添加
        names = [d["name"] for d in json.loads(body)["datasets"]]
        self.assertTrue(any("轴径" in n for n in names))
        self.assertEqual(len(first["added"]), 10)
        for d in json.loads(body)["datasets"]:
            if d["name"] in first["added"]:
                self.request("POST", "/api/data/delete", {"dataset": d["id"]})

    def test_security_checks(self):
        self.assertEqual(self.request("GET", "/", headers={"Host": "evil.example:80"})[0], 403)
        self.assertEqual(self.request("POST", "/api/path", {"charts": []},
                                      headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/api/path", b"x" * (70 * 1024))[0], 413)
        self.assertEqual(self.request("POST", "/api/path", {"a": 1}, headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request("GET", "/../README.md")[0], 404)


if __name__ == "__main__":
    unittest.main()
