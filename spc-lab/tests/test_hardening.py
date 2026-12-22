"""安全与健壮性（第五轮）：代码写法统计量的限制与子进程试运行、项目文件里的统计量编号、
接口错误分类、本机启动令牌、AI 密钥存系统钥匙串、AI 接口地址防内网访问、数据导入的健壮性。
不联网；子进程测试只在支持的平台（macOS / Linux）上运行。"""
import http.client
import json
import os
import sys
import stat
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.engine import custom_stat as cs
from spc_lab.sandbox import codestat
from spc_lab.stats._util import StatsError
from spc_lab.studio import assistant as A
from spc_lab.studio import demo, importer, server
from spc_lab.studio import method_api as M
from spc_lab.studio import projectx as X
from spc_lab.studio import resources
from spc_lab.studio.api import InputError

KEY = "sk-test-0123456789abcdefXYZ"
EWMA_CODE = '''def init(n, p, params):
    return {"z": np.zeros(n)}

def statistic(x, state, params):
    lam = params["lam"]
    z = lam * x + (1 - lam) * state["z"]
    return np.abs(z) / np.sqrt(lam / (2 - lam)), {"z": z}
'''


def body(line: str) -> str:
    return "def statistic(x, state, params):\n    " + line.replace("\n", "\n    ") + "\n    return x, state\n"


def run_code(text: str):
    comp = cs.compile_definition({"kind": "code", "text": text})
    return cs.run_on_array(comp, np.zeros((3, 4)), {}, cs.Ctx(1))


# ====================================================================== 1. 代码写法：运行时上限
class CodeGuardTests(unittest.TestCase):
    def rejects(self, line, word):
        t0 = time.perf_counter()
        with self.assertRaises(cs.CustomStatError) as cm:
            run_code(body(line))
        self.assertIn(word, str(cm.exception))
        self.assertLess(time.perf_counter() - t0, 2.0)

    def test_sequence_repetition_capped(self):
        self.rejects("a = [0] * 10**9", "太长")
        self.rejects("a = 10**9 * [0]", "太长")
        self.rejects("a = 'x' * 10**9", "太长")
        self.rejects("a = (1, 2) * 10**8", "太长")
        self.rejects("a = [0]\na *= 10**9", "太长")
        self.rejects("a = [1]\nfor i in range(40):\n    a = a + a", "太长")

    def test_big_ints_and_broadcasting_capped(self):
        self.rejects("a = 3\nfor i in range(40):\n    a = a * a", "整数太大")
        self.rejects("a = 1 << 10**6", "整数太大")
        self.rejects("a = 7 ** 60\na = a ** 60", "整数太大")
        self.rejects("a = np.ones((5000, 1)) * np.ones((1, 5000))", "太大")
        self.rejects("a = np.ones((5000, 1)) + np.ones((1, 5000))", "太大")
        self.rejects("a = np.eye(100000)", "太大")
        self.rejects("a = np.outer(np.ones(10**5), np.ones(10**5))", "太大")

    def test_object_arrays_rejected(self):
        self.rejects("a = np.full(3, None)", "object")
        with self.assertRaisesRegex(cs.CustomStatError, "dtype"):
            cs.check_code(body("a = np.array([1, 2], dtype=float)\nb = np.zeros(3, dtype=a)"))
        for line in ("a = np.zeros(3, 'O')", "a = np.array([1], dtype='object')"):
            with self.assertRaises(cs.CustomStatError, msg=line):
                cs.check_code(body(line))
        cs.check_code(body("a = np.zeros(3, dtype=float)\nb = np.asarray(a, dtype='float64')"))

    def test_recursion_rejected_statically(self):
        with self.assertRaisesRegex(cs.CustomStatError, "递归"):
            cs.check_code("def statistic(x, state, params):\n    return statistic(x, state, params)\n")
        with self.assertRaisesRegex(cs.CustomStatError, "递归"):
            cs.check_code("def init(n, p, params):\n    return init(n, p, params)\n"
                          "def statistic(x, state, params):\n    return x, state\n")

    def test_inplace_semantics_kept(self):
        code = ("def statistic(x, state, params):\n    z = state.get('z', x * 0)\n    z += 1\n    z *= 2\n"
                "    lst = [1]\n    lst *= 3\n    return z + len(lst) * 0, {'z': z}\n")
        out = cs.run_on_array(cs.compile_definition({"kind": "code", "text": code}), np.zeros((2, 3)), {}, cs.Ctx(1))
        np.testing.assert_allclose(out[0], [2, 6, 14])
        out = cs.run_on_array(cs.compile_definition({"kind": "code", "text": EWMA_CODE, "params": {"lam": 0.2}}),
                              np.ones((2, 3)), {"lam": 0.2}, cs.Ctx(1))
        self.assertTrue(np.all(np.isfinite(out)))


# ====================================================================== 1. 代码写法：子进程试运行
@unittest.skipUnless(codestat.available(), "这个平台不用子进程试运行")
class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.saved = dict(codestat.ISOLATION)

    def tearDown(self):
        codestat.ISOLATION.clear()
        codestat.ISOLATION.update(self.saved)

    def test_good_code_validated_in_subprocess(self):
        r = cs.validate({"kind": "code", "text": EWMA_CODE, "params": {"lam": 0.1}, "direction": "two_sided"})
        self.assertTrue(r["ok"], r["errors"])
        self.assertTrue(r["isolated"])
        self.assertEqual([p["name"] for p in r["params"]], ["lam"])
        self.assertIn("preview", r)
        self.assertNotIn("isolated", cs.validate({"kind": "formula", "text": "stat = abs(x)"}))

    def test_static_errors_do_not_start_a_process(self):
        r = cs.validate({"kind": "code", "text": "import os\n"})
        self.assertFalse(r["ok"])
        self.assertNotIn("isolated", r)

    @unittest.skipIf(sys.platform in ("darwin", "win32"), "macOS 不执行 RLIMIT_AS、Windows 没有 RLIMIT，只靠总时间上限")
    def test_memory_limit(self):
        codestat.ISOLATION.update(mem_bytes=1024 ** 3, wall_seconds=20)
        t0 = time.perf_counter()
        r = cs.validate({"kind": "code", "text": body("a = np.einsum('i,j->ij', np.ones(12000), np.ones(12000))")})
        self.assertFalse(r["ok"])
        self.assertTrue(r["isolated"])
        self.assertTrue(any("内存" in e for e in r["errors"]), r["errors"])
        self.assertLess(time.perf_counter() - t0, 15)

    def test_cpu_and_wall_limit(self):
        codestat.ISOLATION.update(cpu_seconds=1, wall_seconds=3)
        t0 = time.perf_counter()
        r = cs.validate({"kind": "code", "text": body("a = np.linalg.eigh(np.ones((3000, 3000)) + np.eye(3000))")},
                        time_limit=100)
        self.assertFalse(r["ok"])
        self.assertIn("上限", r["errors"][0])
        self.assertLess(time.perf_counter() - t0, 8)

    def test_in_process_fallback_switch(self):
        with mock.patch.dict(os.environ, {codestat.INPROCESS_ENV: "1"}):
            self.assertFalse(codestat.available())
            r = cs.validate({"kind": "code", "text": EWMA_CODE, "params": {"lam": 0.1}})
        self.assertTrue(r["ok"])
        self.assertNotIn("isolated", r)

    def test_broken_interpreter_falls_back(self):
        with mock.patch.object(codestat.sys, "executable", "/nonexistent/python"):
            self.assertIsNone(codestat.validate_isolated({"kind": "code", "text": EWMA_CODE}))


# ====================================================================== 1. 服务器版 / 在线演示不允许代码写法
class CodeBlockedTests(unittest.TestCase):
    def test_multiuser_and_demo_refuse_code(self):
        for env in ({"SPC_LAB_MULTIUSER": "1"}, {"SPC_LAB_DEMO": "1"}):
            with mock.patch.dict(os.environ, env):
                with self.assertRaisesRegex(InputError, "公式"):
                    M.validate_api({"kind": "code", "text": EWMA_CODE, "params": {"lam": 0.1}})
                with self.assertRaisesRegex(cs.CustomStatError, "公式"):
                    cs.compile_definition({"kind": "code", "text": EWMA_CODE})
                r = cs.validate({"kind": "code", "text": EWMA_CODE, "params": {"lam": 0.1}})
                self.assertFalse(r["ok"])
                self.assertTrue(M.validate_api({"kind": "formula", "text": "stat = abs(x)"})["ok"])
        self.assertIsNone(cs.code_blocked())


# ====================================================================== 2. 项目文件里的统计量编号
class ProjectIdTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        M.reset_for_tests()

    def tearDown(self):
        M.reset_for_tests()
        self._env.stop()

    def test_existing_registry_id_not_overwritten(self):
        from spc_lab.charts import REGISTRY
        taken = "custom_0123456789"
        sentinel = type("Other", (), {})
        REGISTRY[taken] = sentinel           # 例如别的账号登记的、或内置的同编号
        try:
            proj = [{"id": taken, "name": "项目里的 EWMA", "kind": "formula", "text": "z = 0.1*x + 0.9*z_prev\nstat = abs(z)"},
                    {"id": "../../etc", "name": "坏编号", "kind": "formula", "text": "stat = abs(x)"}]
            r = X.restore_methods(proj)
            self.assertEqual(r["restored"], ["项目里的 EWMA", "坏编号"], r["errors"])
            new = r["id_map"][taken]
            self.assertNotEqual(new, taken)
            self.assertRegex(new, r"^custom_[0-9a-f]{10}$")
            self.assertIs(REGISTRY[taken], sentinel)
            self.assertIn(new, REGISTRY)
            self.assertRegex(r["id_map"]["../../etc"], r"^custom_[0-9a-f]{10}$")
            ids = {m["id"] for m in M.list_api()["methods"]}
            self.assertEqual(ids, {new, r["id_map"]["../../etc"]})
        finally:
            REGISTRY.pop(taken, None)

    def test_rerun_script_remaps_method_ids(self):
        src = X.REPRODUCE_PY
        ns = {}
        exec(compile(src[src.index("def remap_methods("):src.index("def main():")], "<reproduce>", "exec"), ns)
        out = ns["remap_methods"]({"charts": [{"method": "custom_a"}, "custom_b"]}, {"custom_a": "custom_x"})
        self.assertEqual(out, {"charts": [{"method": "custom_x"}, "custom_b"]})
        compile(src, "<reproduce>", "exec")


# ====================================================================== 3/4. 网页服务：错误分类、超时、启动令牌
class ServerBase(unittest.TestCase):
    token = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        self.srv = server.make_server(0, launch_token=self.token)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self._env.stop()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, dict(r.getheaders()), raw


class ErrorMappingTests(ServerBase):
    def setUp(self):
        super().setUp()

        def bad_value(req):
            raise ValueError("参数 h 须为正数")

        def bad_stats(req):
            raise StatsError("样本太少")

        def crash(req):
            raise OSError(2, "No such file", "/Users/someone/secret/data.json")
        self.routes = {"/api/_t/value": bad_value, "/api/_t/stats": bad_stats, "/api/_t/crash": crash}
        server.ROUTES.update(self.routes)

    def tearDown(self):
        for k in self.routes:
            server.ROUTES.pop(k, None)
        super().tearDown()

    def test_value_errors_are_400_with_message(self):
        for path, msg in (("/api/_t/value", "参数 h 须为正数"), ("/api/_t/stats", "样本太少")):
            code, _, raw = self.req("POST", path, {})
            self.assertEqual(code, 400)
            self.assertEqual(json.loads(raw)["error"], msg)

    def test_500_hides_details_and_logs(self):
        with self.assertLogs("spc_lab.studio.server", level="ERROR") as logs:
            code, _, raw = self.req("POST", "/api/_t/crash", {})
        self.assertEqual(code, 500)
        j = json.loads(raw)
        self.assertNotIn("/Users", raw.decode())
        self.assertNotIn("OSError", raw.decode())
        self.assertRegex(j["error_id"], r"^[0-9a-f]{8}$")
        self.assertIn(j["error_id"], j["error"])
        self.assertIn(j["error_id"], "\n".join(logs.output))
        self.assertIn("secret", "\n".join(logs.output))   # 完整信息在日志里

    def test_demo_dispatch_same_mapping(self):
        self.assertEqual(demo.dispatch("POST", "/api/_t/stats", {})[0], 400)
        with self.assertLogs("spc_lab.studio.server", level="ERROR"):
            code, text = demo.dispatch("POST", "/api/_t/crash", {})
        self.assertEqual(code, 500)
        self.assertNotIn("secret", text)

    def test_socket_timeout_set(self):
        self.assertEqual(server.Handler.timeout, 60)


class LaunchTokenTests(ServerBase):
    token = "tok_" + "a1b2c3d4" * 4

    def test_requests_need_token_cookie(self):
        code, h, raw = self.req("GET", "/api/data/list")
        self.assertEqual(code, 403)
        self.assertTrue(json.loads(raw)["relaunch"])
        self.assertEqual(self.req("POST", "/api/data/list", {})[0], 403)
        code, h, raw = self.req("GET", "/")
        self.assertEqual(code, 200)                       # 提示页（桌面版靠它认出控制台）
        self.assertTrue(h["Server"].startswith("SPCConsole"))
        self.assertIn("启动程序".encode(), raw)
        self.assertEqual(self.req("GET", "/static/common.js")[0], 200)
        self.assertIn("启动程序".encode(), self.req("GET", "/?t=wrong")[2])
        self.assertEqual(self.req("POST", "/api/auth/setup", {"password": "x-pass-0001"})[0], 403)

    def test_token_url_sets_cookie_and_redirects(self):
        code, h, _ = self.req("GET", "/?t=" + self.token)
        self.assertEqual(code, 302)
        self.assertEqual(h["Location"], "/")
        cookie = h["Set-Cookie"]
        for part in ("spc_launch=" + self.token, "HttpOnly", "SameSite=Strict"):
            self.assertIn(part, cookie)
        ck = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(self.req("GET", "/api/data/list", headers=ck)[0], 200)
        self.assertEqual(self.req("POST", "/api/method/list", {}, headers=ck)[0], 200)
        code, _, raw = self.req("GET", "/", headers=ck)
        self.assertEqual(code, 200)
        self.assertNotIn("启动程序打开 SPC".encode(), raw)
        bad = {"Cookie": "spc_launch=nope"}
        self.assertEqual(self.req("GET", "/api/data/list", headers=bad)[0], 403)

    def test_token_helpers(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_NO_LAUNCH_TOKEN": "1"}):
            self.assertIsNone(server.new_launch_token())
        with mock.patch.dict(os.environ, {"SPC_LAB_LAUNCH_TOKEN": "given-token-1234567890"}):
            self.assertEqual(server.new_launch_token(), "given-token-1234567890")
        with mock.patch.dict(os.environ, {"SPC_LAB_LAUNCH_TOKEN": "bad token!"}):
            self.assertNotEqual(server.new_launch_token(), "bad token!")
        self.assertEqual(server.launch_url("http://127.0.0.1:1/", None), "http://127.0.0.1:1/")
        self.assertEqual(server.launch_url("http://127.0.0.1:1/", "abc"), "http://127.0.0.1:1/?t=abc")
        server.save_launch_token(4321, "abc123")
        f = Path(self.tmp) / "launch" / "4321.token"
        if os.name != "nt":   # Windows 不用 Unix 权限位
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertEqual(server.read_launch_token(4321), "abc123")
        server.clear_launch_token(4321, "other")
        self.assertTrue(f.exists())
        server.clear_launch_token(4321, "abc123")
        self.assertFalse(f.exists())

    def test_default_server_has_no_token(self):
        srv = server.make_server(0)
        try:
            self.assertIsNone(srv.launch_token)
        finally:
            srv.server_close()


# ====================================================================== 5/6. AI 助手：钥匙串、内网地址
class FakeKeyring:
    def __init__(self):
        self.store = {}

    def get_password(self, service, user):
        return self.store.get((service, user))

    def set_password(self, service, user, pw):
        self.store[(service, user)] = pw

    def delete_password(self, service, user):
        self.store.pop((service, user), None)


class AssistantBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != "SPC_LAB_MULTIUSER"}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()

    def file(self):
        return json.loads((Path(self.tmp.name) / "home" / "assistant.json").read_text())


class KeyringTests(AssistantBase):
    def test_remember_uses_keyring_and_forget_removes(self):
        kr = FakeKeyring()
        with mock.patch.object(A, "_keyring", return_value=kr):
            st = A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True})
            self.assertEqual(st["key_store"], "keyring")
            data = self.file()
            self.assertEqual(data["keys"], {})
            self.assertEqual(data["keyring"], ["openai"])
            self.assertNotIn(KEY, json.dumps(data))
            self.assertEqual(list(kr.store.values()), [KEY])
            (service, user), = kr.store
            self.assertEqual(service, "spc-lab")
            A.SETTINGS.__init__()                       # 重新打开控制台
            self.assertEqual(A.SETTINGS.key(), (KEY, "saved"))
            A.configure({"forget": True})
            self.assertEqual(kr.store, {})

    def test_plaintext_keys_migrated(self):
        home = Path(self.tmp.name) / "home"
        home.mkdir(parents=True)
        (home / "assistant.json").write_text(json.dumps({"provider": "anthropic", "model": "m", "keys": {"anthropic": KEY}}))
        kr = FakeKeyring()
        with mock.patch.object(A, "_keyring", return_value=kr):
            A.SETTINGS.__init__()
            self.assertEqual(A.SETTINGS.key(), (KEY, "saved"))
        self.assertNotIn(KEY, (home / "assistant.json").read_text())
        self.assertEqual(self.file()["keyring"], ["anthropic"])
        self.assertIn(KEY, kr.store.values())

    def test_without_keyring_file_fallback(self):
        with mock.patch.object(A, "_keyring", return_value=None):
            A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True, "allow_plaintext": True})
        self.assertEqual(self.file()["keys"], {"openai": KEY})
        self.assertNotIn("keyring", self.file())

    def test_keyring_never_used_on_multiuser_server(self):
        with mock.patch.object(resources, "multiuser", return_value=True):
            self.assertIsNone(A._keyring())


def fake_getaddrinfo(table):
    def gai(host, *a, **k):
        if host not in table:
            raise OSError("no such host")
        return [(2, 1, 6, "", (ip, 0)) for ip in table[host]]
    return gai


class SsrfTests(AssistantBase):
    TABLE = {"evil.example.com": ["93.184.216.34", "10.0.0.5"], "rebind.example.com": ["169.254.169.254"],
             "v6.example.com": ["::ffff:127.0.0.1"], "good.example.com": ["93.184.216.34"]}

    def setUp(self):
        super().setUp()
        self.mu = mock.patch.object(resources, "multiuser", return_value=True)
        self.mu.start()
        self.gai = mock.patch.object(A.socket, "getaddrinfo", fake_getaddrinfo(self.TABLE))
        self.gai.start()

    def tearDown(self):
        self.gai.stop()
        self.mu.stop()
        super().tearDown()

    def test_hostnames_resolving_to_private_rejected(self):
        for host in ("evil.example.com", "rebind.example.com", "v6.example.com"):
            with self.assertRaisesRegex(InputError, "内网"):
                A.configure({"provider": "custom", "base_url": f"https://{host}/v1", "model": "m"})
        st = A.configure({"provider": "custom", "base_url": "https://good.example.com/v1", "model": "m"})
        self.assertEqual(st["base_url"], "https://good.example.com/v1")
        st = A.configure({"provider": "custom", "base_url": "https://unresolvable.example.com/v1", "model": "m"})
        self.assertTrue(st["base_url"].startswith("https://unresolvable"))

    def test_request_time_check_and_no_redirects(self):
        with self.assertRaisesRegex(A.AssistantError, "内网"):
            A._urllib_post("https://evil.example.com/v1/chat", {}, {"x": 1}, 5)
        with self.assertRaisesRegex(A.AssistantError, "跳转"):
            A._NoRedirect().redirect_request(urllib.request.Request("https://good.example.com/"), None, 302,
                                             "Found", {}, "http://169.254.169.254/")

    def test_local_mode_unchanged(self):
        with mock.patch.object(resources, "multiuser", return_value=False):
            st = A.configure({"provider": "custom", "base_url": "https://evil.example.com/v1", "model": "m"})
            self.assertEqual(st["base_url"], "https://evil.example.com/v1")


class ResponseCapTests(AssistantBase):
    def test_big_response_rejected(self):
        class Resp:
            def __init__(self, n):
                self.data = b"x" * n

            def read(self, n=-1):
                return self.data if n is None or n < 0 else self.data[:n]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(A, "MAX_RESPONSE", 1000), \
                mock.patch("urllib.request.urlopen", lambda req, timeout=None: Resp(5000)):
            with self.assertRaisesRegex(A.AssistantError, "太大"):
                A._urllib_post("https://api.example.com/v1", {}, {}, 5)
        with mock.patch("urllib.request.urlopen", lambda req, timeout=None: Resp(0)):
            Resp.data = b'{"ok": 1}'
            r = Resp(0)
            r.data = b'{"ok": 1}'
            with mock.patch("urllib.request.urlopen", lambda req, timeout=None: r):
                self.assertEqual(A._urllib_get("https://api.example.com/v1/models", {}, 5), {"ok": 1})


# ====================================================================== 7. 数据导入
class ImporterTests(unittest.TestCase):
    def read(self, text, enc="utf-8"):
        out = importer.read_file(text.encode(enc) if isinstance(text, str) else text, "a.csv")
        return out, out["sheets"][0]["rows"]

    def test_quoted_multiline_and_comments(self):
        out, rows = self.read('# 说明 1\n# 说明 2\n\n名称,值\n"第一行\n第二行",1\n# 不是注释,2\n"a,b",3\n')
        self.assertEqual(rows[0], ["名称", "值"])
        self.assertEqual(rows[1], ["第一行\n第二行", "1"])
        self.assertEqual(rows[2], ["# 不是注释", "2"])
        self.assertEqual(rows[3], ["a,b", "3"])
        self.assertTrue(any("2 行" in w and "注释" in w for w in out["warnings"]), out["warnings"])
        self.assertTrue(any("数据中间" in w for w in out["warnings"]))
        self.assertIn("注释", out["note"])

    def test_thousands_decimal_comma_and_missing(self):
        _, rows = self.read('x,y\n"1,234",N.A.\n"12,345.5",n/a\n7,-\n')
        cols = importer.to_columns(rows)
        np.testing.assert_allclose(cols["columns"]["x"], [1234, 12345.5, 7])
        self.assertTrue(np.all(np.isnan(cols["columns"]["y"])))
        out, rows = self.read("温度;压力;批次\n1,5;2,25;A\n3,75;10;B\n-0,5;1.234,5;C\n")
        self.assertEqual(out["sheets"][0]["delimiter"], ";")
        cols = importer.to_columns(rows)
        np.testing.assert_allclose(cols["columns"]["温度"], [1.5, 3.75, -0.5])
        np.testing.assert_allclose(cols["columns"]["压力"], [2.25, 10, 1234.5])
        self.assertTrue(any("小数逗号" in w for w in out["warnings"]))
        _, rows = self.read("a\tb\n1,234\t2.5\n5,678\t3\n")   # 制表符 + 三位一组：千分位
        np.testing.assert_allclose(importer.to_columns(rows)["columns"]["a"], [1234, 5678])

    def test_text_fallback_warning(self):
        _, rows = self.read("直径,批次\n10.1,A\n10.2,B\n1O.3,C\n10.4,D\n10.5,E\n10.6,F\n")
        cols = importer.to_columns(rows)
        self.assertEqual(cols["kinds"]["直径"], "text")
        self.assertEqual(len(cols["warnings"]), 1)
        self.assertIn("直径", cols["warnings"][0])
        self.assertIn("1O.3", cols["warnings"][0])
        self.assertEqual(importer.to_columns([["a"], ["x"], ["y"]])["warnings"], [])   # 本来就是文字列：不提示

    def test_encodings(self):
        out, rows = self.read("Température;Durée\n1,5;2\n", "cp1252")
        self.assertEqual(out["encoding"], "cp1252")
        self.assertEqual(rows[0], ["Température", "Durée"])
        out, rows = self.read("温度,テスト,ロット\n1,2,あ\n", "shift_jis")
        self.assertEqual(out["encoding"], "shift_jis")
        self.assertEqual(rows[0], ["温度", "テスト", "ロット"])
        out, rows = self.read("直径,温度,批次\n10.1,20,甲\n", "gb18030")
        self.assertEqual(out["encoding"], "gb18030")
        self.assertEqual(rows[0], ["直径", "温度", "批次"])
        out, _ = self.read("x,y\n1,2\n", "utf-8")
        self.assertEqual(out["encoding"], "utf-8")

    def test_xlsx_entity_anywhere_and_caps(self):
        from tests.test_importer import M as NS_M, make_xlsx
        pad = "<!-- " + "x" * 10000 + " -->"
        late = (f'<?xml version="1.0"?>{pad}<!DOCTYPE x [<!ENTITY a "aaaa">]>'
                f'<worksheet xmlns="{NS_M}"><sheetData/></worksheet>')
        with self.assertRaisesRegex(importer.ImportError_, "XML"):
            importer.read_file(make_xlsx([("s", "")], raw=late), "late.xlsx")
        u16 = (f'<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "a">]>'
               f'<worksheet xmlns="{NS_M}"><sheetData/></worksheet>').encode("utf-16")
        with self.assertRaises(importer.ImportError_):
            importer.read_file(make_xlsx([("s", "")], raw=u16), "u16.xlsx")
        self.assertEqual(importer.MAX_XML_MEMBER, 50 * 1024 * 1024)
        self.assertEqual(importer.MAX_XML_TOTAL, 200 * 1024 * 1024)

    def test_xlsx_cell_refs(self):
        from tests.test_importer import make_xlsx
        ok = '<row r="1"><c r="a1"><v>1</v></c><c r="c1"><v>3</v></c></row>'
        rows = importer.read_file(make_xlsx([("s", ok)]), "x.xlsx")["sheets"][0]["rows"]
        self.assertEqual(rows[0], ["1", "", "3"])
        for bad in ('<row r="1"><c r="1A"><v>1</v></c></row>', '<row r="x"><c r="A1"><v>1</v></c></row>',
                    '<row r="1"><c r="A1" t="s"><v>abc</v></c></row>', '<row r="0"><c r="A1"><v>1</v></c></row>'):
            with self.assertRaises(importer.ImportError_, msg=bad):
                importer.read_file(make_xlsx([("s", bad)], shared=["a"]), "x.xlsx")


if __name__ == "__main__":
    unittest.main()
