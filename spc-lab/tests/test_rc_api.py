"""上线前接口压力测试的修复（组 api）：类型 / 数值不对的请求一律 400 + 中文说明（不再 500、不露英文原文），
请求体过大回 413 而不是连接被重置，排队上限、坏 JSON、HEAD / OPTIONS、UTF-16 CSV、后台任务的报错、结果里的 NaN。
不联网；服务在本机随机端口上启动，数据目录用临时目录。"""
import http.client
import json
import math
import os
import re
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

from spc_lab.studio import analysis, api, demo, errmap, importer, jobs, server
from spc_lab.studio.api import InputError

CJK = re.compile(r"[\u4e00-\u9fff]")
ENGLISH_LEAKS = re.compile(r"Error|object|attribute|iterable|unhashable|could not convert|invalid literal|"
                           r"math domain|Expecting value|codec|\bNone\b|\bnan\b|\binf\b|Traceback")


def chinese_ok(test, msg):
    test.assertIsInstance(msg, str)
    test.assertRegex(msg, CJK)
    test.assertNotRegex(msg, ENGLISH_LEAKS)


class ServerBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        self.srv = server.make_server(0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]
        self.extra = {}

    def tearDown(self):
        for k in self.extra:
            server.ROUTES.pop(k, None)
        self.srv.shutdown()
        self.srv.server_close()
        self._env.stop()

    def raw(self, method, path, body=b"", headers=None, timeout=30):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        h = {"Host": f"127.0.0.1:{self.port}"}
        h.update(headers or {})
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            c.putheader(k, v)
        if body is not None and "Content-Length" not in h:
            c.putheader("Content-Length", str(len(body)))
        c.endheaders()
        if body:
            c.send(body)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, data

    def post(self, path, obj, **kw):
        body = json.dumps(obj, ensure_ascii=False, allow_nan=True).encode("utf-8")
        st, hd, data = self.raw("POST", path, body, {"Content-Type": "application/json"}, **kw)
        return st, json.loads(data.decode("utf-8")) if data else None

    def route(self, path, fn):
        self.extra[path] = fn
        server.ROUTES[path] = fn


# ====================================================================== 1. 分发层的错误分类
class DispatchErrorTests(ServerBase):
    def test_type_errors_are_400_chinese_with_id(self):
        def boom_type(req):
            return len(req["x"])          # x = 3 → TypeError

        def boom_attr(req):
            return req["x"].get("a")      # x = "s" → AttributeError

        def boom_over(req):
            return int(float("inf"))      # OverflowError

        def boom_key(req):
            return {}[tuple(req)]         # KeyError
        for p, fn, body in (("/api/_rc/type", boom_type, {"x": 3}), ("/api/_rc/attr", boom_attr, {"x": "s"}),
                            ("/api/_rc/over", boom_over, {}), ("/api/_rc/key", boom_key, {"a": 1})):
            self.route(p, fn)
            with self.assertLogs("spc_lab.studio.server", level="WARNING") as logs:
                st, j = self.post(p, body)
            self.assertEqual(st, 400, p)
            chinese_ok(self, j["error"])
            self.assertRegex(j["error_id"], r"^[0-9a-f]{8}$")
            self.assertIn(j["error_id"], j["error"])
            self.assertIn(j["error_id"], "\n".join(logs.output))   # 调用栈和编号在日志里

    def test_english_value_error_translated(self):
        self.route("/api/_rc/math", lambda req: math.log(0))
        self.route("/api/_rc/int", lambda req: int("abc"))
        self.route("/api/_rc/zh", lambda req: (_ for _ in ()).throw(InputError("样本太少", field="n")))
        with self.assertLogs("spc_lab.studio.server", level="WARNING"):
            st, j = self.post("/api/_rc/math", {})
        self.assertEqual(st, 400)
        chinese_ok(self, j["error"])
        self.assertIn("数据不满足", j["error"])
        with self.assertLogs("spc_lab.studio.server", level="WARNING"):
            st, j = self.post("/api/_rc/int", {})
        self.assertEqual(st, 400)
        chinese_ok(self, j["error"])
        st, j = self.post("/api/_rc/zh", {})
        self.assertEqual((st, j["error"], j["field"]), (400, "样本太少", "n"))

    def test_runtime_error_english_is_internal_chinese_passthrough(self):
        self.route("/api/_rc/rt_zh", lambda req: (_ for _ in ()).throw(RuntimeError("达不到目标 ARL₀")))
        self.route("/api/_rc/rt_en", lambda req: (_ for _ in ()).throw(RuntimeError("cuda failure")))
        self.assertEqual(self.post("/api/_rc/rt_zh", {}), (422, {"error": "达不到目标 ARL₀"}))
        with self.assertLogs("spc_lab.studio.server", level="ERROR"):
            st, j = self.post("/api/_rc/rt_en", {})
        self.assertEqual(st, 500)
        self.assertNotIn("cuda", j["error"])
        chinese_ok(self, j["error"])

    def test_memory_error_is_422(self):
        def big(req):
            raise MemoryError()
        self.route("/api/_rc/mem", big)
        with self.assertLogs("spc_lab.studio.server", level="WARNING"):
            st, j = self.post("/api/_rc/mem", {})
        self.assertEqual(st, 422)
        self.assertIn("内存", j["error"])

    def test_nan_in_result_becomes_null(self):
        self.route("/api/_rc/nan", lambda req: {"a": float("nan"), "b": [1.0, float("inf")], "c": {"d": -float("inf")}})
        st, hd, data = self.raw("POST", "/api/_rc/nan", b"{}", {"Content-Type": "application/json"})
        self.assertEqual(st, 200)
        text = data.decode()
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)
        self.assertEqual(json.loads(text), {"a": None, "b": [1.0, None], "c": {"d": None}})

    def test_unserializable_result_is_500(self):
        self.route("/api/_rc/obj", lambda req: {"x": object()})
        with self.assertLogs("spc_lab.studio.server", level="ERROR"):
            st, j = self.post("/api/_rc/obj", {})
        self.assertEqual(st, 500)


# ====================================================================== 2. 协议：坏 JSON、BOM、查询串、HEAD / OPTIONS、GET 目录
class ProtocolTests(ServerBase):
    def setUp(self):
        super().setUp()
        self.route("/api/_rc/echo", lambda req: {"got": req})

    def json_post(self, path, body):
        st, hd, data = self.raw("POST", path, body, {"Content-Type": "application/json"})
        return st, json.loads(data.decode())

    def test_bad_json_chinese(self):
        for body in (b'{"dataset": ', b'{"x": "\xff\xfe"}', b"[" * 30000 + b"]" * 30000):
            st, j = self.json_post("/api/_rc/echo", body)
            self.assertEqual(st, 400, body[:20])
            chinese_ok(self, j["error"])
        st, j = self.json_post("/api/_rc/echo", b"[1, 2]")
        self.assertEqual(st, 400)
        chinese_ok(self, j["error"])

    def test_utf8_bom_accepted(self):
        st, j = self.json_post("/api/_rc/echo", b"\xef\xbb\xbf" + json.dumps({"a": 1}).encode())
        self.assertEqual((st, j), (200, {"got": {"a": 1}}))

    def test_query_string_ignored_on_post(self):
        st, j = self.json_post("/api/_rc/echo?x=1", b'{"a": 2}')
        self.assertEqual((st, j), (200, {"got": {"a": 2}}))

    def test_head_and_other_methods(self):
        st, hd, data = self.raw("HEAD", "/", None)
        self.assertEqual(st, 200)
        self.assertEqual(data, b"")
        self.assertGreater(int(hd["content-length"]), 100)
        for m in ("OPTIONS", "PUT", "DELETE", "PATCH"):
            st, hd, data = self.raw(m, "/api/stats/normality", b"{}", {"Content-Type": "application/json"})
            self.assertEqual(st, 405, m)
            self.assertIn("POST", hd["allow"])
            self.assertIn("content-security-policy", hd)
            chinese_ok(self, json.loads(data.decode())["error"])

    def test_catalog_get_and_post(self):
        st, hd, data = self.raw("GET", "/api/data/catalog", None)
        self.assertEqual(st, 200)
        self.assertIn("datasets", json.loads(data.decode()))
        st, j = self.json_post("/api/data/catalog", b"{}")
        self.assertEqual(st, 200)
        self.assertIn("datasets", j)
        js = open(os.path.join(os.path.dirname(server.__file__), "static", "data.js"), encoding="utf-8").read()
        self.assertTrue('getJSON("/api/data/catalog")' in js or 'post("/api/data/catalog"' in js)   # 网页用哪种都行：服务器两种都接受   # 网页用 GET 读目录：服务器两种都接受

    def test_backlog(self):
        self.assertGreaterEqual(self.srv.request_queue_size, 128)

    def test_concurrent_requests_not_reset(self):
        self.route("/api/_rc/slow", lambda req: (time.sleep(0.05), {"ok": True})[1])
        res = []

        def one():
            try:
                res.append(self.post("/api/_rc/slow", {}, timeout=30)[0])
            except OSError as e:
                res.append(repr(e))
        ts = [threading.Thread(target=one) for _ in range(40)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        self.assertEqual(res, [200] * 40)


# ====================================================================== 3. 请求体：过大 413（收得到）、空、发不完
class BodyTests(ServerBase):
    def test_too_big_gets_413_not_reset(self):
        limit = server.BIG_BODY["/api/report/draft"]
        body = b"x" * (limit + 1)
        st, hd, data = self.raw("POST", "/api/report/draft", body, {"Content-Type": "application/json"}, timeout=60)
        self.assertEqual(st, 413)
        msg = json.loads(data.decode())["error"]
        self.assertIn("4 MB", msg)
        self.assertIn("上限", msg)

    def test_declared_huge_but_not_sent_is_quick_413(self):
        for path, n in (("/api/project/import", 120 * 1024 * 1024 + 1), ("/api/stats/normality", 10 ** 12),
                        ("/api/stats/normality", 200 * 1024)):
            t0 = time.time()
            st, hd, data = self.raw("POST", path, b"{}", {"Content-Type": "application/json", "Content-Length": str(n)}, timeout=15)
            self.assertEqual(st, 413, path)
            self.assertLess(time.time() - t0, 5)
            self.assertIn("上限", json.loads(data.decode())["error"])

    def test_small_route_limit_message(self):
        st, hd, data = self.raw("POST", "/api/stats/normality", b"x" * (70 * 1024), {"Content-Type": "application/json"})
        self.assertEqual(st, 413)
        msg = json.loads(data.decode())["error"]
        self.assertIn("70 KB", msg)
        self.assertIn("64 KB", msg)

    def test_empty_body_message(self):
        st, hd, data = self.raw("POST", "/api/stats/normality", b"", {"Content-Type": "application/json"})
        self.assertEqual(st, 413)
        self.assertIn("空", json.loads(data.decode())["error"])

    def test_upload_too_big_message(self):
        with mock.patch.object(importer, "MAX_UPLOAD", 1000):
            st, hd, data = self.raw("POST", "/api/data/upload", b"a,b\n" * 600, {"Content-Type": "application/octet-stream"})
        self.assertEqual(st, 413)
        self.assertIn("上限", json.loads(data.decode())["error"])

    def test_short_body_closes_without_500(self):
        with mock.patch.object(server, "BODY_TIMEOUT", 1), mock.patch.object(server, "_internal_error") as ie:
            s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
            s.sendall(f"POST /api/stats/normality HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                      "Content-Type: application/json\r\nContent-Length: 5000\r\n\r\n".encode() + b"{" * 50)
            t0 = time.time()
            got = s.recv(1000)
            s.close()
        self.assertLess(time.time() - t0, 8)
        self.assertEqual(got, b"")      # 直接关连接，不回 500
        ie.assert_not_called()


# ====================================================================== 4. 共用的参数解析：指出哪一项、期望什么
class ParserTests(unittest.TestCase):
    def assert_field(self, fn, field, *args):
        with self.assertRaises(InputError) as cm:
            fn(*args)
        chinese_ok(self, str(cm.exception))
        self.assertEqual(cm.exception.field, field)
        return str(cm.exception)

    def test_process_fault_chart(self):
        p = api.parse_process({})
        for bad in (0, "abc", [], 1.5):
            self.assert_field(api.parse_process, "process", bad)
            self.assert_field(api.parse_fault, "fault", bad)
            self.assert_field(api.parse_chart, "charts", bad, p)
        for bad in ([], {}, None, float("nan")):
            self.assert_field(api.parse_fault, "fault", {"type": bad})
        self.assert_field(api._charts, "charts", {"charts": 0}, p)
        self.assert_field(api._charts, "charts", {"charts": "abc"}, p)
        self.assert_field(api._charts, "charts", {"charts": [{"type": "library", "method": []}]}, p)

    def test_field_helpers(self):
        self.assertEqual(api.obj_field({}, "a", "设置"), {})
        self.assertEqual(api.obj_field({"a": None}, "a", "设置", {"x": 1}), {"x": 1})
        self.assertIn("设置", self.assert_field(api.obj_field, "a", {"a": 3}, "a", "设置"))
        self.assertEqual(api.list_field({"a": [1]}, "a", "列表"), [1])
        self.assert_field(api.list_field, "a", {"a": "x"}, "a", "列表")
        self.assertEqual(api.str_field({"a": "x"}, "a", "方法", choices=("x",)), "x")
        self.assert_field(api.str_field, "a", {"a": []}, "a", "方法")
        self.assert_field(api.str_field, "a", {"a": "y"}, "a", "方法", None, ("x",))
        self.assertTrue(api.bool_field({"a": 1}, "a", "开关"))
        self.assert_field(api.bool_field, "a", {"a": "yes"}, "a", "开关")

    def test_num_empty_range_says_too_little_data(self):
        msg = self.assert_field(api._num, "ref_rows", {"ref_rows": 5}, "ref_rows", 10, 30, 1, int)
        self.assertIn("数据太少", msg)
        self.assertNotIn("30–1", msg)

    def test_job_error_is_chinese(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"SPC_LAB_HOME": d}):
            r = jobs.start({"kind": "sweep", "payload": {"charts": "x"}})
            jid = r["job_id"]
            for _ in range(200):
                st = jobs.status({"job_id": jid})
                if st["state"] in ("done", "error", "cancelled"):
                    break
                time.sleep(0.05)
        self.assertEqual(st["state"], "error")
        self.assertEqual(st["code"], 400)
        chinese_ok(self, st["error"])
        self.assertNotIn("AttributeError", st["error"])


# ====================================================================== 5. 接口：报告里列出的 500 / 卡住 / 英文报错
class RouteTests(unittest.TestCase):
    """用 demo.dispatch（与网页服务同一套错误分类）逐个发报告里出过问题的请求：都应是 400 + 中文，没有 500。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": cls.tmp, "OPENBLAS_NUM_THREADS": "1"})
        cls._env.start()
        from spc_lab.studio import samples
        samples.load_examples()
        st, txt = demo.dispatch("GET", "/api/data/list")
        cls.ds = {d["name"]: d["id"] for d in json.loads(txt)["datasets"]}

    @classmethod
    def tearDownClass(cls):
        cls._env.stop()

    def ds_id(self, frag):
        return next(v for k, v in self.ds.items() if frag in k)

    def call(self, path, body, want=400):
        t0 = time.time()
        code, txt = demo.dispatch("POST", path, json.dumps(body, allow_nan=True))
        self.assertLess(time.time() - t0, 20, path)
        self.assertNotIn("NaN", txt)
        self.assertNotIn("Infinity", txt)
        j = json.loads(txt)
        self.assertEqual(code, want, (path, body, j))
        if want == 400:
            chinese_ok(self, j["error"])
        return j

    def test_simulation_routes(self):
        ok = {"charts": [{"type": "shewhart"}], "fault": {"type": "mean_shift", "deltas": [1.0]},
              "process": {"model": "iid"}, "target_arl0": 50, "n_cal": 500, "n_val": 500, "n_oc": 200}
        for k, bad in (("charts", 0), ("charts", "abc"), ("charts", None), ("fault", "abc"), ("fault", -1), ("fault", []),
                       ("process", 0), ("process", "abc"), ("process", [])):
            for path in ("/api/arl", "/api/path", "/api/compare_sim" if "/api/compare_sim" in server.ROUTES else "/api/arl"):
                self.call(path, dict(ok, **{k: bad}))
        self.call("/api/sweep", {"charts": [{"type": "shewhart"}], "fault": 1.5, "process": {"model": "iid"}})
        self.call("/api/sweep", {"charts": [{"type": "shewhart"}], "precision": [], "process": {"model": "iid"}})
        self.call("/api/data/simulate", {"length": 50, "process": "abc"})
        self.call("/api/data/simulate", {"length": 50, "process": {"model": "iid"}, "fault": 1e308})
        self.call("/api/fault/preview", {"fault": -1, "process": {"dim": 4}})

    def test_estimated_and_vsi(self):
        base = {"charts": [{"type": "shewhart"}], "fault": {"deltas": [1.0], "type": "mean_shift"},
                "phase1": {"m": 50, "n": 1, "sigma_est": "sd"}, "target_arl0": 50}
        for ph in (-1, "abc", {"m": []}, {"m": None, "n": []}, {"m": float("nan")}, {"m": "abc"}):
            self.call("/api/arl_estimated", dict(base, phase1=ph))
        self.call("/api/phase1_size", {"chart": -1, "phase1": {"m": 50, "n": 5, "sigma_est": "pooled"}})
        self.call("/api/phase1_size", {"chart": {"type": "shewhart"}, "phase1": {"m": 50, "n": 5, "sigma_est": "pooled"},
                                       "precision": []})
        vsi = {"chart": "ewma", "d2": 0.5, "deltas": [1.0], "lam": 0.1, "n0": 4, "n1": 2, "n2": 8, "n_sim": 0,
               "target_arl0": 50, "w": 0.8}
        for k, bad in (("d2", []), ("lam", {}), ("n0", float("inf")), ("n1", float("nan")), ("n2", "abc"), ("n0", 1.5)):
            j = self.call("/api/vsi", dict(vsi, **{k: bad}))
            self.assertEqual(j.get("field"), k)

    def test_capability_target_far_from_spec_is_quick_400(self):
        shaft = self.ds_id("轴径")
        base = {"dataset": shaft, "column": "diameter", "lsl": 9.97, "usl": 10.03, "subgroup": {"column": "subgroup"}}
        for t in (74, 2 ** 63, 1e308):
            for path in ("/api/stats/capability", "/api/stats/sixpack"):
                j = self.call(path, dict(base, target=t))
                self.assertEqual(j["field"], "target")
        self.call("/api/stats/capability", dict(base, subgroup=-1))
        self.call("/api/stats/capability", dict(base, target=10.0), want=200)

    def test_quality_and_analysis_routes(self):
        shaft, gage, mv3 = self.ds_id("轴径"), self.ds_id("量具"), self.ds_id("三变量")
        self.call("/api/stats/capability_nonnormal", {"dataset": shaft, "column": "diameter", "lsl": 9.97, "usl": 10.03, "dist": []})
        self.call("/api/stats/test", {"dataset": shaft, "test": [], "column": "diameter"})
        self.call("/api/stats/chart", {"dataset": shaft, "chart": {}, "column": "diameter"})
        self.call("/api/stats/gage", {"dataset": gage, "column": "measurement", "part": "part", "operator": "operator",
                                      "process_sd": 1e308})
        j = self.call("/api/stats/gage", {"dataset": gage, "column": "measurement", "part": "part", "operator": "operator",
                                          "tolerance": "abc"})
        self.assertIn("公差", j["error"])
        self.call("/api/stats/gage_nested", {"dataset": gage, "column": "measurement", "part": [], "operator": "operator"})
        self.call("/api/stats/t2", {"dataset": mv3, "method": "hotelling", "columns": ["temperature", "pressure", "flow"],
                                    "label": {"a": 1}})
        self.call("/api/compare", {"mode": "labeled", "dataset": mv3, "columns": -1, "label": "fault",
                                   "charts": [{"type": "library", "method": "hotelling_t2", "params": {}}], "normal": "0"})

    def test_constant_column_nonnormal(self):
        from spc_lab.studio.store import STORE
        import numpy as np
        ds = STORE.add("常数列", {"x": np.full(60, 5.0)}, "imported")
        ds_id = ds[0].id if isinstance(ds, tuple) else ds.id
        j = self.call("/api/stats/capability_nonnormal", {"dataset": ds_id, "column": "x", "lsl": 0, "usl": 10, "dist": "auto"})
        self.assertIn("没有波动", j["error"])

    def test_too_little_data_not_contradictory(self):
        from spc_lab.studio.store import STORE
        import numpy as np
        ds = STORE.add("一行", {"x": np.array([1.0]), "y": np.array([2.0])}, "imported")
        ds_id = ds[0].id if isinstance(ds, tuple) else ds.id
        for path, body in (("/api/ml/monitor", {"dataset": ds_id, "columns": ["x", "y"], "method": "knn"}),
                           ("/api/stats/t2", {"dataset": ds_id, "columns": ["x", "y"], "method": "hotelling", "phase": "phase2",
                                              "ref_rows": 5}),
                           ("/api/stats/alarm", {"dataset": ds_id, "columns": ["x", "y"], "ref_rows": 10})):
            j = self.call(path, body)
            self.assertNotRegex(j["error"], r"须在 \d+\s*(–|到)\s*[01] 之间", path)

    def test_misc_routes(self):
        for path, body in (("/api/ai/config", {"provider": []}), ("/api/ai/explain", {"kind": [], "result": {"p": 1}}),
                           ("/api/ai/models", {"provider": {"a": 1}}), ("/api/method/ai_draft", {"description": "x", "kind": []}),
                           ("/api/method/validate", {"kind": "formula", "text": "stat = abs(x)", "dim": float("inf")}),
                           ("/api/notebook/list", {"kind": []}), ("/api/notebook/save", {"entry": {"kind": {}, "title": "t"}}),
                           ("/api/profile/save", {"item": -1, "section": "scenarios"}),
                           ("/api/profile/save", {"item": "abc", "section": "scenarios"}),
                           ("/api/project/export", {"datasets": 0}), ("/api/paper/autofill", {"chart": {"a": 1}, "source": "builtin"}),
                           ("/api/structures/preview", {"structure": [], "n": 200}),
                           ("/api/structures/simulate", {"structure": "mvn_cs", "n": 300, "fault": {"type": [], "tau": 150}}),
                           ("/api/causal/parse", {"text": float("nan")}), ("/api/causal/parse", {"text": [1, 2]}),
                           ("/api/causal/from_graph", {"nodes": [{"name": "x1"}, {"name": "x2"}],
                                                       "edges": [{"from": None, "to": "x2", "coef": 0.8}]}),
                           ("/api/jobs/start", {"kind": "sweep", "payload": 0}), ("/api/jobs/status", {"job_id": 0})):
            j = self.call(path, body)
            for word in ("payload", "job_id", "choices", "None", "nan"):
                self.assertNotIn(word, j["error"], path)


class AutoSaveDedupTests(unittest.TestCase):
    def test_same_file_imported_twice_saved_once(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"SPC_LAB_HOME": d}):
            def imp():
                code, txt = demo.dispatch("POST", "/api/data/upload", "厚度,批次\n1.5,a\n1.7,b\n1.6,a\n".encode(), "重要.csv")
                self.assertEqual(code, 200, txt)
                code, txt = demo.dispatch("POST", "/api/data/import", {"token": json.loads(txt)["token"], "header": True})
                self.assertEqual(code, 200, txt)
                return json.loads(txt)["library"]
            first, second = imp(), imp()
            self.assertTrue(first["saved"])
            self.assertTrue(second.get("duplicate"))
            self.assertEqual(second["saved"]["id"], first["saved"]["id"])
            code, txt = demo.dispatch("POST", "/api/library/list", {})
            self.assertEqual(len(json.loads(txt)["items"]), 1)


# ====================================================================== 6. 导入：UTF-16 / UTF-32 / 二进制
class ImporterTests(unittest.TestCase):
    def rows(self, data):
        return importer.read_csv(data)["sheets"][0]["rows"]

    def test_utf16_with_bom(self):
        text = "温度,压力\n1,2\n3,4\n"
        self.assertEqual(self.rows(text.encode("utf-16")), [["温度", "压力"], ["1", "2"], ["3", "4"]])
        self.assertEqual(self.rows("温度\t压力\n1\t2\n".encode("utf-16-be"))[0], ["温度", "压力"])   # Excel“Unicode 文本”
        self.assertEqual(self.rows(text.encode("utf-32"))[0], ["温度", "压力"])
        self.assertEqual(importer.read_csv(text.encode("utf-16"))["warnings"], [])   # 有 BOM：不提示“不是 UTF-8”

    def test_utf16_without_bom_and_fallbacks(self):
        self.assertEqual(self.rows("x,y\n1,2\n".encode("utf-16-le")), [["x", "y"], ["1", "2"]])
        self.assertEqual(self.rows("温度,压力\n1,2\n".encode("gbk"))[0], ["温度", "压力"])
        self.assertEqual(self.rows("\ufeffa,b\n1,2\n".encode("utf-8")), [["a", "b"], ["1", "2"]])

    def test_binary_rejected(self):
        with self.assertRaises(importer.ImportError_) as cm:
            importer.read_csv(bytes(range(256)) * 16)
        self.assertIn("不像文本表格", str(cm.exception))


# ====================================================================== 7. 其余：密码控制字符、连不上 AI 的中文原因
class MiscTests(unittest.TestCase):
    def test_password_control_chars(self):
        from spc_lab.studio import auth
        with self.assertRaises(auth.AuthError):
            auth.check_password_policy("密码\u0000密码1234")
        self.assertEqual(auth.check_password_policy("密码 密码1234"), "密码 密码1234")

    def test_net_reason_chinese(self):
        from spc_lab.studio import assistant as A
        import urllib.error
        e = A._net_error(urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")))
        self.assertIn("拒绝连接", str(e))
        self.assertNotIn("Errno", str(e))
        e = A._net_error(urllib.error.URLError(socket.gaierror(-2, "Name or service not known")))
        self.assertIn("找不到这个服务器", str(e))

    def test_errmap_dumps(self):
        self.assertEqual(json.loads(errmap.dumps({"a": [float("nan")]})), {"a": [None]})


if __name__ == "__main__":
    unittest.main()
