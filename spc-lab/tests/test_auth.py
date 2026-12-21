"""登录、账号隔离和加密（spc_lab/studio/auth.py、securestore.py）。

用本机 127.0.0.1 上随机端口的真实网页服务测试（不访问任何外部网络）；为了快，scrypt 参数在测试里调小。
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import auth, demo, resources, securestore, server
    from spc_lab.studio.store import STORE

try:
    import cryptography  # noqa: F401
    HAVE_CRYPTO = True
except ImportError:
    HAVE_CRYPTO = False

FAST_N = 2 ** 12
PLAIN_MARKERS = ("ZEBRA-SECRET-NOTE", "PROFILE-SCENARIO-SECRET", "CARD-SECRET-TITLE", "sk-test-SECRET-1234567890")


class Client:
    """最小的浏览器：记 Cookie，POST 时带 Origin 和（有的话）CSRF 头。"""

    def __init__(self, port, host=None):
        self.port = port
        self.host = host or f"127.0.0.1:{port}"
        self.cookies = {}
        self.csrf = ""
        self.last_headers = []

    def request(self, method, path, body=None, headers=None, csrf=True, origin=True):
        h = {"Host": self.host}
        if body is not None:
            h["Content-Type"] = "application/json"
            body = json.dumps(body).encode("utf-8") if not isinstance(body, bytes) else body
        if self.cookies:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if method == "POST" and origin:
            h["Origin"] = f"http://{self.host}"
        if method == "POST" and csrf and self.csrf:
            h["X-CSRF-Token"] = self.csrf
        h.update(headers or {})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
            self.last_headers = r.getheaders()
            for k, v in self.last_headers:
                if k.lower() == "set-cookie":
                    name, _, val = v.split(";", 1)[0].partition("=")
                    if val:
                        self.cookies[name] = val
                    else:
                        self.cookies.pop(name, None)
            try:
                j = json.loads(data.decode("utf-8")) if data else None
            except ValueError:
                j = data.decode("utf-8", "replace")
            return r.status, j
        finally:
            c.close()

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body if body is not None else {}, **kw)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def set_cookie_header(self):
        return [v for k, v in self.last_headers if k.lower() == "set-cookie"]

    def login(self, password, username=""):
        code, j = self.post("/api/auth/login", {"username": username, "password": password}, csrf=False)
        if code == 200:
            self.csrf = j["csrf"]
        return code, j


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class _ServerCase(unittest.TestCase):
    multi = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="spc-auth-")
        env = {"SPC_LAB_HOME": self.tmp, "SPC_LAB_MULTIUSER": "1" if self.multi else "0"}
        self.envp = mock.patch.dict(os.environ, env)
        self.envp.start()
        for k in ("SPC_LAB_INVITE", "SPC_LAB_REGISTRATION", "SPC_LAB_COOKIE_SECURE", "SPC_LAB_DEMO",
                  "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            os.environ.pop(k, None)
        self.np = mock.patch.object(auth, "SCRYPT_N", FAST_N)
        self.np.start()
        auth.clear_sessions()
        self.srv = server.make_server(0)
        self.port = self.srv.server_address[1]
        import threading
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        auth.clear_sessions()
        self.np.stop()
        self.envp.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def client(self, **kw):
        return Client(self.port, **kw)

    def disk_text(self, root=None):
        """数据目录里所有文件拼起来（检查有没有明文）。"""
        out = []
        for f in Path(root or self.tmp).rglob("*"):
            if f.is_file():
                out.append(f.read_bytes().decode("utf-8", "replace"))
        return "\n".join(out)


# ====================================================================== 纯函数
@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class PasswordTests(unittest.TestCase):
    def setUp(self):
        self.np = mock.patch.object(auth, "SCRYPT_N", FAST_N)
        self.np.start()
        auth.clear_sessions()

    def tearDown(self):
        self.np.stop()
        auth.clear_sessions()

    def test_scrypt_hash_and_verify(self):
        rec = auth.hash_password("correct horse 1")
        self.assertEqual(rec["kdf"]["alg"], "scrypt")
        self.assertEqual((rec["kdf"]["n"], rec["kdf"]["r"], rec["kdf"]["p"]), (FAST_N, 8, 1))
        self.assertIsNotNone(auth.verify_password(rec, "correct horse 1"))
        self.assertIsNone(auth.verify_password(rec, "correct horse 2"))
        rec2 = auth.hash_password("correct horse 1")
        self.assertNotEqual(rec["kdf"]["salt"], rec2["kdf"]["salt"])          # 每次随机盐
        self.assertNotEqual(rec["verifier"], rec2["verifier"])
        self.assertNotIn("correct horse", json.dumps({k: v for k, v in rec.items() if k != "_kek"}))
        # 默认参数足够强
        self.np.stop()
        try:
            self.assertGreaterEqual(auth.SCRYPT_N, 2 ** 15)
            self.assertEqual((auth.SCRYPT_R, auth.SCRYPT_P), (8, 1))
        finally:
            self.np.start()

    def test_password_policy(self):
        for bad in ("", "short", "aaaaaaaaaaaa", "x" * 300, None, 12345678):
            with self.assertRaises(auth.AuthError):
                auth.check_password_policy(bad)
        auth.check_password_policy("a-decent pass")

    def test_lockout(self):
        ip = "203.0.113.9"
        for _ in range(auth.MAX_FAILS_USER):
            auth.check_lockout(ip, "alice")
            auth.record_failure(ip, "alice")
        with self.assertRaises(auth.AuthError) as cm:
            auth.check_lockout(ip, "alice")
        self.assertEqual(cm.exception.code, 429)
        auth.check_lockout("198.51.100.1", "alice")    # 别的来源不受影响
        auth.check_lockout(ip, "bob")                   # 同一来源换用户名，还没到来源上限
        for i in range(auth.MAX_FAILS_IP):
            auth.record_failure(ip, f"u{i}")
        with self.assertRaises(auth.AuthError):
            auth.check_lockout(ip, "carol")              # 同一来源错太多次：整个来源锁住
        with mock.patch("time.time", return_value=time.time() + auth.LOCK_WINDOW + 5):
            auth.check_lockout(ip, "alice")              # 过了锁定时间自动解锁
        # 换来源地址也不能无限猜同一个用户名
        auth.clear_sessions()
        for i in range(auth.MAX_FAILS_ACCOUNT):
            auth.record_failure(f"192.0.2.{i}", "dora")
        with self.assertRaises(auth.AuthError):
            auth.check_lockout("192.0.2.250", "dora")

    def test_recovery_key_format(self):
        text, raw = auth.new_recovery_key()
        self.assertEqual(len(raw), 32)
        self.assertEqual(auth.parse_recovery_key(text.lower().replace("-", " ")), raw)
        with self.assertRaises(auth.AuthError):
            auth.parse_recovery_key("not-a-key")

    @unittest.skipUnless(HAVE_CRYPTO, "需要 cryptography")
    def test_seal_roundtrip(self):
        key = os.urandom(32)
        blob = securestore.seal(b"hello secret", key)
        self.assertTrue(securestore.is_sealed(blob))
        self.assertNotIn(b"hello secret", blob)
        self.assertEqual(securestore.unseal(blob, key), b"hello secret")
        with self.assertRaises(ValueError):
            securestore.unseal(blob, os.urandom(32))
        tampered = blob[:-1] + bytes([blob[-1] ^ 1])
        with self.assertRaises(ValueError):
            securestore.unseal(tampered, key)


# ====================================================================== 默认：本机、不登录（和以前一样）
class DefaultModeTests(_ServerCase):
    def test_no_login_needed_and_no_csrf_required(self):
        c = self.client()
        code, st = c.get("/api/auth/status")
        self.assertEqual(code, 200)
        self.assertEqual((st["mode"], st["login_required"], st["password_set"], st["encrypted"]), ("local", False, False, False))
        self.assertIn("未加密", st.get("crypto_note", ""))
        code, body = c.get("/")
        self.assertEqual(code, 200)
        self.assertIn("account.js", body)
        # 以前的调用方式（不带 CSRF 头）照常可用
        code, j = c.post("/api/data/simulate", {"process": {"model": "iid", "dim": 1}, "length": 50, "seed": 3})
        self.assertEqual(code, 200, j)
        self.assertEqual(c.post("/api/data/list")[0], 404)   # GET 路由不接受 POST（原行为）
        self.assertEqual(c.get("/api/data/list")[0], 200)
        # 跨站请求仍然拒绝
        self.assertEqual(c.post("/api/data/samples", {}, headers={"Origin": "http://evil.example"})[0], 403)
        self.assertFalse((Path(self.tmp) / "auth.json").exists())

    def test_login_page_says_no_password(self):
        code, body = self.client().get("/login")
        self.assertEqual(code, 200)
        self.assertIn("login.js", body)
        self.assertEqual(self.client().get("/static/login.js")[0], 200)
        self.assertEqual(self.client().get("/static/account.js")[0], 200)


# ====================================================================== 本机：设置密码 → 登录 → 加密
@unittest.skipUnless(HAVE_CRYPTO, "需要 cryptography")
class LocalPasswordTests(_ServerCase):
    PW = "local-pass-123"

    def _seed_plain_data(self):
        """还没设置密码时存一些个人数据（明文）。"""
        c = self.client()
        self.assertEqual(c.post("/api/notebook/save", {"entry": {"kind": "note", "title": "ZEBRA-SECRET-NOTE"}})[0], 200)
        self.assertEqual(c.post("/api/profile/save", {"section": "scenarios", "item": {"title": "PROFILE-SCENARIO-SECRET"}})[0], 200)
        code, j = c.post("/api/knowledge/save", {"card": {"id": "secret-card", "title": "CARD-SECRET-TITLE", "year": "2024"}})
        self.assertEqual(code, 200, j)
        code, j = c.post("/api/ai/config", {"provider": "openai", "model": "m-1", "api_key": "sk-test-SECRET-1234567890",
                                            "remember": True, "allow_plaintext": True})
        self.assertEqual(code, 200, j)
        code, j = c.post("/api/data/simulate", {"process": {"model": "iid", "dim": 1}, "length": 40, "seed": 5,
                                                "name": "LIB-DATA"})
        self.assertEqual(code, 200, j)
        did = j["dataset"]["id"]
        code, j = c.post("/api/library/save", {"dataset": did, "name": "LIB-DATA"})
        self.assertEqual(code, 200, j)
        text = self.disk_text()
        for m in PLAIN_MARKERS:
            self.assertIn(m, text)   # 现在是明文

    def _setup(self):
        c = self.client()
        code, j = c.post("/api/auth/setup", {"password": self.PW})
        self.assertEqual(code, 200, j)
        self.assertTrue(j["encrypted"])
        if (Path(self.tmp) / "notebook.json").exists():
            self.assertGreater(j["files_encrypted"], 4)
        c.csrf = j["csrf"]
        return c, j["recovery_key"]

    def test_setup_encrypts_and_requires_login(self):
        self._seed_plain_data()
        c, rk = self._setup()
        # 硬盘上不再有明文
        text = self.disk_text()
        for m in PLAIN_MARKERS:
            self.assertNotIn(m, text)
        self.assertFalse(list(Path(self.tmp).glob(".backup-*")))         # 备份已删除
        self.assertTrue((Path(self.tmp) / securestore.MARKER).is_file())
        rec = json.loads((Path(self.tmp) / "auth.json").read_text("utf-8"))
        self.assertNotIn(self.PW, json.dumps(rec))
        self.assertTrue(rec["encrypted"])
        if os.name == "posix":
            self.assertEqual((Path(self.tmp) / "auth.json").stat().st_mode & 0o777, 0o600)
        # Cookie 属性
        cookie = " ".join(c.set_cookie_header())
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(flag, cookie)
        self.assertNotIn("Secure", cookie)                                # 本机 http
        # 已登录的这个窗口照常能用，并能读回解密后的数据
        code, j = c.post("/api/notebook/list", {})
        self.assertEqual(code, 200, j)
        self.assertIn("ZEBRA-SECRET-NOTE", json.dumps(j, ensure_ascii=False))
        code, st = c.get("/api/ai/status")
        self.assertTrue(st["has_key"])
        # 新的浏览器没有登录：首页转到登录页，接口 401
        anon = self.client()
        code, _ = anon.get("/")
        self.assertEqual(code, 302)
        self.assertEqual(dict(anon.last_headers).get("Location"), "/login")
        self.assertEqual(anon.post("/api/notebook/list", {})[0], 401)
        self.assertEqual(anon.get("/api/data/list")[0], 401)
        self.assertEqual(anon.get("/static/console.css")[0], 200)        # 界面文件本身可以取
        st = anon.get("/api/auth/status")[1]
        self.assertTrue(st["login_required"] and st["password_set"] and st["encrypted"])
        self.assertFalse(st["logged_in"])
        # 再设置一次被拒绝
        self.assertEqual(anon.post("/api/auth/setup", {"password": "another-pass-1"})[0], 409)

    def test_wrong_password_correct_password_and_restart(self):
        self._seed_plain_data()
        self._setup()
        auth.clear_sessions()
        STORE.clear()
        c = self.client()
        code, j = c.login("wrong-password-1")
        self.assertEqual(code, 401)
        self.assertNotIn("wrong-password", json.dumps(j, ensure_ascii=False))
        code, j = c.login(self.PW)
        self.assertEqual(code, 200, j)
        code, j = c.post("/api/profile/get", {})
        self.assertIn("PROFILE-SCENARIO-SECRET", json.dumps(j, ensure_ascii=False))
        code, j = c.post("/api/knowledge/get", {"id": "secret-card"})
        self.assertEqual(code, 200, j)
        self.assertEqual(j["card"]["title"], "CARD-SECRET-TITLE")
        # 登录后“我的数据集”库自动放回内存
        code, j = c.get("/api/data/list")
        self.assertIn("LIB-DATA", [d["name"] for d in j["datasets"]])
        # 不经服务器、没有密钥时读不了
        with self.assertRaises(securestore.LockedError):
            securestore.read_text(Path(self.tmp) / "notebook.json")
        # 没有密钥时拒绝写明文
        with self.assertRaises(securestore.LockedError):
            securestore.write_text(Path(self.tmp) / "notebook.json", "{}")

    def test_csrf_and_origin(self):
        c, _ = self._setup()
        good = c.csrf
        c.csrf = ""
        code, j = c.post("/api/notebook/list", {})
        self.assertEqual(code, 403)
        self.assertTrue(j.get("csrf"))
        c.csrf = "x" * 43
        self.assertEqual(c.post("/api/notebook/list", {})[0], 403)
        c.csrf = good
        self.assertEqual(c.post("/api/notebook/list", {})[0], 200)
        # 来源不对：拒绝（即使带了正确的令牌）
        self.assertEqual(c.post("/api/notebook/list", {}, headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(c.post("/api/notebook/list", {}, origin=False,
                                headers={"Referer": "http://evil.example/page"})[0], 403)
        self.assertEqual(c.post("/api/notebook/list", {}, origin=False,
                                headers={"Referer": f"http://127.0.0.1:{self.port}/"})[0], 200)
        # csrf 路由：登录后给令牌，没登录时不给
        self.assertEqual(c.get("/api/auth/csrf")[1]["csrf"], good)
        self.assertEqual(self.client().get("/api/auth/csrf")[1]["csrf"], "")
        # 登录接口本身也拒绝跨站
        self.assertEqual(self.client().post("/api/auth/login", {"password": self.PW},
                                            headers={"Origin": "http://evil.example"})[0], 403)

    def test_lockout_over_http(self):
        self._setup()
        c = self.client()
        for _ in range(auth.MAX_FAILS_USER):
            self.assertEqual(c.login("not-the-password")[0], 401)
        code, j = c.login(self.PW)            # 锁住期间连正确密码也不行
        self.assertEqual(code, 429)
        self.assertIn("分钟", j["error"])

    def test_change_password_keeps_data_and_logs_out_others(self):
        self._seed_plain_data()
        c, _ = self._setup()
        other = self.client()
        self.assertEqual(other.login(self.PW)[0], 200)
        size_before = {f: f.read_bytes() for f in securestore.sensitive_files(Path(self.tmp))}
        code, j = c.post("/api/auth/change_password", {"old_password": "bad-old-pass", "new_password": "new-pass-456"})
        self.assertEqual(code, 403)
        code, j = c.post("/api/auth/change_password", {"old_password": self.PW, "new_password": "new-pass-456"})
        self.assertEqual(code, 200, j)
        # 数据文件没有重新加密（DEK 不变，只重新包一次）
        self.assertEqual({f: f.read_bytes() for f in securestore.sensitive_files(Path(self.tmp))}, size_before)
        self.assertEqual(other.post("/api/notebook/list", {})[0], 401)   # 其他会话被退出
        self.assertEqual(c.post("/api/notebook/list", {})[0], 200)       # 自己这个保留
        auth.clear_sessions()
        d = self.client()
        self.assertEqual(d.login(self.PW)[0], 401)
        self.assertEqual(d.login("new-pass-456")[0], 200)
        self.assertIn("ZEBRA-SECRET-NOTE", json.dumps(d.post("/api/notebook/list", {})[1], ensure_ascii=False))

    def test_recovery_key(self):
        self._seed_plain_data()
        _, rk = self._setup()
        auth.clear_sessions()
        c = self.client()
        code, _ = c.post("/api/auth/recover", {"recovery_key": "AAAA-BBBB", "new_password": "fresh-pass-789"}, csrf=False)
        self.assertEqual(code, 400)
        _, wrong = auth.new_recovery_key()
        code, _ = c.post("/api/auth/recover", {"recovery_key": auth.new_recovery_key()[0], "new_password": "fresh-pass-789"})
        self.assertEqual(code, 401)
        code, j = c.post("/api/auth/recover", {"recovery_key": rk, "new_password": "fresh-pass-789"})
        self.assertEqual(code, 200, j)
        c.csrf = j["csrf"]
        self.assertIn("ZEBRA-SECRET-NOTE", json.dumps(c.post("/api/notebook/list", {})[1], ensure_ascii=False))
        auth.clear_sessions()
        self.assertEqual(self.client().login(self.PW)[0], 401)
        self.assertEqual(self.client().login("fresh-pass-789")[0], 200)
        # 新的恢复密钥：旧的作废
        d = self.client()
        d.login("fresh-pass-789")
        code, j = d.post("/api/auth/recovery_key", {"password": "fresh-pass-789"})
        self.assertEqual(code, 200)
        self.assertNotEqual(j["recovery_key"], rk)
        self.assertEqual(self.client().post("/api/auth/recover", {"recovery_key": rk, "new_password": "x-pass-0001"})[0], 401)

    def test_disable_decrypts_back(self):
        self._seed_plain_data()
        c, _ = self._setup()
        self.assertEqual(c.post("/api/auth/disable", {"password": "wrong-pass-1"})[0], 403)
        code, j = c.post("/api/auth/disable", {"password": self.PW})
        self.assertEqual(code, 200, j)
        self.assertGreater(j["files_decrypted"], 4)
        text = self.disk_text()
        for m in PLAIN_MARKERS:
            self.assertIn(m, text)
        self.assertFalse((Path(self.tmp) / "auth.json").exists())
        self.assertFalse((Path(self.tmp) / securestore.MARKER).exists())
        anon = self.client()
        self.assertFalse(anon.get("/api/auth/status")[1]["login_required"])
        self.assertEqual(anon.post("/api/notebook/list", {})[0], 200)

    def test_interrupted_encryption_resumes(self):
        self._seed_plain_data()
        orig = securestore._convert
        calls = {"n": 0}

        def boom(files, fn):
            calls["n"] += 1
            raise OSError("disk full")

        with mock.patch.object(securestore, "_convert", boom):
            code, j = self.client().post("/api/auth/setup", {"password": self.PW})
        self.assertEqual(code, 500)
        self.assertNotIn(self.PW, json.dumps(j, ensure_ascii=False))
        # 失败时回滚：没有密码，数据还是明文，没有残留备份
        self.assertFalse((Path(self.tmp) / "auth.json").exists())
        self.assertFalse((Path(self.tmp) / securestore.MARKER).exists())
        self.assertFalse(list(Path(self.tmp).glob(".backup-*")))
        self.assertIn("ZEBRA-SECRET-NOTE", self.disk_text())
        self.assertEqual(calls["n"], 1)
        securestore._convert = orig
        self._setup()


# ====================================================================== 没有 cryptography：登录照常，但不声称加密
class NoCryptoTests(_ServerCase):
    def test_fallback(self):
        with mock.patch.object(securestore, "_AESGCM", None):
            self.assertFalse(securestore.available())
            c = self.client()
            self.assertEqual(c.post("/api/notebook/save", {"entry": {"kind": "note", "title": "ZEBRA-SECRET-NOTE"}})[0], 200)
            st = c.get("/api/auth/status")[1]
            self.assertFalse(st["crypto_available"])
            self.assertEqual(st["crypto_note"], "此环境缺少加密组件，数据未加密")
            code, j = c.post("/api/auth/setup", {"password": "plain-pass-123"})
            self.assertEqual(code, 200, j)
            self.assertFalse(j["encrypted"])
            self.assertTrue(j["recovery_key"])
            st = self.client().get("/api/auth/status")[1]
            self.assertTrue(st["login_required"])
            self.assertFalse(st["encrypted"])
            self.assertEqual(st["crypto_note"], "此环境缺少加密组件，数据未加密")
            self.assertIn("ZEBRA-SECRET-NOTE", self.disk_text())   # 没有假装加密
            self.assertFalse((Path(self.tmp) / securestore.MARKER).exists())
            auth.clear_sessions()
            d = self.client()
            self.assertEqual(d.login("wrong-pass-12")[0], 401)
            self.assertEqual(d.login("plain-pass-123")[0], 200)
            self.assertEqual(d.post("/api/notebook/list", {})[0], 200)
            with self.assertRaises(securestore.CryptoUnavailable):
                securestore.seal(b"x", os.urandom(32))

    def test_import_error_is_handled(self):
        import importlib
        import builtins
        real = builtins.__import__

        def fake(name, *a, **kw):
            if name.startswith("cryptography"):
                raise ImportError("simulated")
            return real(name, *a, **kw)

        with mock.patch("builtins.__import__", fake):
            mod = importlib.reload(securestore)
            self.assertFalse(mod.available())
        importlib.reload(securestore)
        self.assertEqual(securestore.available(), HAVE_CRYPTO)


# ====================================================================== 服务器多用户
@unittest.skipUnless(HAVE_CRYPTO, "需要 cryptography")
class MultiUserTests(_ServerCase):
    multi = True

    def register(self, name, pw="multi-pass-123", **kw):
        c = self.client(**kw)
        code, j = c.post("/api/auth/register", {"username": name, "password": pw}, csrf=False)
        self.assertEqual(code, 200, j)
        c.csrf = j["csrf"]
        self.assertTrue(j["recovery_key"])
        return c

    def test_login_required(self):
        anon = self.client()
        self.assertEqual(anon.get("/")[0], 302)
        self.assertEqual(anon.get("/api/data/list")[0], 401)
        self.assertEqual(anon.post("/api/data/simulate", {})[0], 401)
        self.assertEqual(anon.get("/api/methods")[0], 401)
        st = anon.get("/api/auth/status")[1]
        self.assertEqual((st["mode"], st["login_required"], st["registration"]), ("multiuser", True, "open"))
        self.assertEqual(anon.post("/api/auth/setup", {"password": "whatever-123"})[0], 400)   # 服务器模式不能“设置本机密码”

    def test_isolation_between_accounts(self):
        a = self.register("alice")
        b = self.register("Bob_2")
        # 用户名不分大小写，不能重复注册
        self.assertEqual(self.client().post("/api/auth/register", {"username": "ALICE", "password": "multi-pass-123"})[0], 400)
        # A 存各种数据
        code, j = a.post("/api/data/simulate", {"process": {"model": "iid", "dim": 1}, "length": 40, "seed": 1,
                                                "name": "ALICE-DATASET"})
        self.assertEqual(code, 200, j)
        self.assertEqual(a.post("/api/library/save", {"dataset": j["dataset"]["id"], "name": "ALICE-LIB"})[0], 200)
        self.assertEqual(a.post("/api/notebook/save", {"entry": {"kind": "note", "title": "ZEBRA-SECRET-NOTE"}})[0], 200)
        self.assertEqual(a.post("/api/profile/save", {"section": "scenarios", "item": {"title": "PROFILE-SCENARIO-SECRET"}})[0], 200)
        self.assertEqual(a.post("/api/knowledge/save", {"card": {"id": "alice-card", "title": "CARD-SECRET-TITLE"}})[0], 200)
        code, j = a.post("/api/ai/config", {"provider": "openai", "model": "m-1", "api_key": "sk-test-SECRET-1234567890",
                                            "remember": True})
        self.assertEqual(code, 200, j)
        self.assertTrue(a.get("/api/ai/status")[1]["has_key"])
        self.assertEqual(len(a.post("/api/library/list", {})[1]["items"]), 1)
        # B 什么都看不到
        names = [d["name"] for d in b.get("/api/data/list")[1]["datasets"]]
        self.assertFalse({"ALICE-DATASET", "ALICE-LIB"} & set(names))
        self.assertEqual(b.post("/api/library/list", {})[1].get("items", []), [])
        self.assertNotIn("ZEBRA", json.dumps(b.post("/api/notebook/list", {})[1], ensure_ascii=False))
        self.assertNotIn("PROFILE-SCENARIO-SECRET", json.dumps(b.post("/api/profile/get", {})[1], ensure_ascii=False))
        self.assertEqual(b.post("/api/knowledge/get", {"id": "alice-card"})[0], 400)
        st = b.get("/api/ai/status")[1]
        self.assertFalse(st["has_key"])
        self.assertEqual(st["model"], "")
        # A 自己看得到
        self.assertIn("ALICE-LIB", [d["name"] for d in a.get("/api/data/list")[1]["datasets"]])
        self.assertIn("ZEBRA-SECRET-NOTE", json.dumps(a.post("/api/notebook/list", {})[1], ensure_ascii=False))
        # 硬盘上：两个账号的目录分开，A 的数据是密文
        idx = json.loads((Path(self.tmp) / "accounts" / "index.json").read_text("utf-8"))
        self.assertEqual(set(idx["users"]), {"alice", "bob_2"})
        aid = idx["users"]["alice"]
        self.assertRegex(aid, r"^a[0-9a-f]{20}$")
        self.assertNotIn("alice", aid)
        text = self.disk_text()
        for m in PLAIN_MARKERS:
            self.assertNotIn(m, text)
        self.assertTrue((Path(self.tmp) / "accounts" / aid / "home" / "notebook.json").is_file())
        self.assertFalse((Path(self.tmp) / "notebook.json").exists())
        # B 不能用 A 的会话令牌之外的方式碰 A 的数据：换 Cookie 也不行
        b.cookies = {"spc_session": "forged-token"}
        self.assertEqual(b.post("/api/notebook/list", {})[0], 401)

    def test_logout_drops_memory_and_relogin(self):
        a = self.register("carol")
        a.post("/api/data/simulate", {"process": {"model": "iid", "dim": 1}, "length": 30, "seed": 2, "name": "CAROL-MEM"})
        self.assertEqual(a.post("/api/notebook/save", {"entry": {"kind": "note", "title": "ZEBRA-SECRET-NOTE"}})[0], 200)
        code, _ = a.post("/api/auth/logout", {})
        self.assertEqual(code, 200)
        self.assertIn("Max-Age=0", " ".join(a.set_cookie_header()))
        self.assertEqual(a.post("/api/notebook/list", {})[0], 401)
        c = self.client()
        self.assertEqual(c.login("multi-pass-123", "carol")[0], 200)
        names = [d["name"] for d in c.get("/api/data/list")[1]["datasets"]]
        self.assertNotIn("CAROL-MEM", names)                           # 内存里的数据随最后一个会话一起清掉
        self.assertIn("ZEBRA-SECRET-NOTE", json.dumps(c.post("/api/notebook/list", {})[1], ensure_ascii=False))
        self.assertEqual(self.client().login("multi-pass-123", "nobody")[0], 401)
        self.assertEqual(self.client().login("wrong-pass-123", "carol")[0], 401)

    def test_registration_rate_limit(self):
        for i in range(auth.MAX_REGISTER_IP):
            self.register(f"user{i}")
        code, j = self.client().post("/api/auth/register", {"username": "one-more", "password": "multi-pass-123"})
        self.assertEqual(code, 429)

    def test_secure_cookie_behind_https_proxy(self):
        c = self.client()
        code, j = c.post("/api/auth/register", {"username": "dave", "password": "multi-pass-123"},
                         headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(code, 200, j)
        self.assertIn("Secure", " ".join(c.set_cookie_header()))
        d = self.client()
        d.post("/api/auth/login", {"username": "dave", "password": "multi-pass-123"})
        self.assertNotIn("Secure", " ".join(d.set_cookie_header()))

    def test_invite_and_closed_registration(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_INVITE": "let-me-in"}):
            self.assertEqual(self.client().get("/api/auth/status")[1]["registration"], "invite")
            c = self.client()
            self.assertEqual(c.post("/api/auth/register", {"username": "erin", "password": "multi-pass-123",
                                                          "invite": "wrong"})[0], 403)
            self.assertEqual(c.post("/api/auth/register", {"username": "erin", "password": "multi-pass-123",
                                                          "invite": "let-me-in"})[0], 200)
        with mock.patch.dict(os.environ, {"SPC_LAB_REGISTRATION": "closed"}):
            self.assertEqual(self.client().post("/api/auth/register", {"username": "frank", "password": "multi-pass-123"})[0], 403)

    def test_server_mode_restrictions(self):
        a = self.register("gina")
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-operator-key-123456"}):
            st = a.get("/api/ai/status")[1]
            self.assertFalse(st["has_key"])                             # 不用服务器管理员的密钥
        code, j = a.post("/api/ai/config", {"provider": "openai", "model": "m", "base_url": "http://127.0.0.1:11434/v1"})
        self.assertEqual(code, 400)
        code, j = a.post("/api/ai/config", {"provider": "openai", "model": "m", "base_url": "https://10.0.0.5/v1"})
        self.assertEqual(code, 400)
        code, j = a.post("/api/notebook/obsidian", {"vault": self.tmp})
        self.assertEqual(code, 400)
        self.assertIn("服务器版", j["error"])
        code, j = a.post("/api/notebook/zotero", {})
        self.assertEqual(code, 400)
        self.assertEqual(a.post("/api/auth/disable", {"password": "multi-pass-123"})[0], 400)

    def test_account_change_password_and_recover(self):
        c = self.client()
        code, j = c.post("/api/auth/register", {"username": "hank", "password": "multi-pass-123"})
        rk = j["recovery_key"]
        c.csrf = j["csrf"]
        c.post("/api/notebook/save", {"entry": {"kind": "note", "title": "ZEBRA-SECRET-NOTE"}})
        self.assertEqual(c.post("/api/auth/change_password", {"old_password": "multi-pass-123",
                                                              "new_password": "multi-pass-456"})[0], 200)
        auth.clear_sessions()
        self.assertEqual(self.client().login("multi-pass-123", "hank")[0], 401)
        d = self.client()
        code, j = d.post("/api/auth/recover", {"username": "hank", "recovery_key": rk, "new_password": "multi-pass-789"})
        self.assertEqual(code, 200, j)
        d.csrf = j["csrf"]
        self.assertIn("ZEBRA-SECRET-NOTE", json.dumps(d.post("/api/notebook/list", {})[1], ensure_ascii=False))

    def test_custom_methods_not_shared(self):
        from spc_lab.studio import method_api
        a = self.register("ivan")
        b = self.register("judy")
        # 直接在 A 的账号下保存一个自定义统计量文件并登记
        acc_a = next(s.account for s in auth._SESSIONS.values() if s.account.username == "ivan")
        mid = "custom_0123456789"
        with resources.use_account(acc_a):
            securestore.write_json(method_api.methods_dir() / f"{mid}.json", {"id": mid})
        from spc_lab.charts import REGISTRY

        class Dummy:
            key = mid
            family = "univariate"

            def describe(self):
                return {"key": mid, "title": "x", "family": "univariate", "params": []}

        REGISTRY[mid] = Dummy
        try:
            keys_a = [m["key"] for m in a.get("/api/methods")[1]["methods"]]
            keys_b = [m["key"] for m in b.get("/api/methods")[1]["methods"]]
            self.assertIn(mid, keys_a)
            self.assertNotIn(mid, keys_b)
        finally:
            REGISTRY.pop(mid, None)


# ====================================================================== 演示模式不受影响
@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DemoModeTests(_ServerCase):
    def test_dispatch_still_works_without_login(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_DEMO": "1"}):
            code, text = demo.dispatch("POST", "/api/data/simulate",
                                       {"process": {"model": "iid", "dim": 1}, "length": 30, "seed": 1})
            self.assertEqual(code, 200, text)
            code, _ = demo.dispatch("GET", "/api/auth/status")
            self.assertEqual(code, 404)                         # 浏览器里的演示没有账号功能
            # 多人共用的演示站（不开多用户）不能设置密码，免得把所有访客锁在外面
            c = self.client()
            code, j = c.post("/api/auth/setup", {"password": "demo-pass-123"})
            self.assertEqual(code, 403)
            self.assertFalse((Path(self.tmp) / "auth.json").exists())
            self.assertTrue(c.get("/api/auth/status")[1]["demo"])

    def test_store_proxy_default_is_shared_instance(self):
        # 单用户默认：代理始终指向同一份，和以前一样
        a = STORE._pa_obj()
        with resources.use_account(None):
            self.assertIs(STORE._pa_obj(), a)
        acc = resources.Account(key="zzz", home=Path(self.tmp) / "z")
        with resources.use_account(acc):
            self.assertIsNot(STORE._pa_obj(), a)
            self.assertEqual(resources.user_home(), Path(self.tmp) / "z")
        resources.drop_account_state("zzz")
        self.assertEqual(resources.user_home(), Path(self.tmp))


# ====================================================================== 网页端：account.js 自动加 CSRF 头
FRONT_JS = r"""
const fs = require("fs");
const calls = [];
let csrfServed = "tok-123";
const resp = (status, obj) => ({ status, ok: status < 400, json: async () => obj, clone() { return resp(status, obj); } });
global.location = { href: "http://127.0.0.1:9/", origin: "http://127.0.0.1:9", hash: "", assign(u) { calls.push(["assign", u]); } };
global.navigator = {};
global.localStorage = { getItem: () => null };
global.document = { readyState: "complete", getElementById: () => null, querySelector: () => null,
                    addEventListener() {}, createElement: () => ({ setAttribute() {}, append() {} }) };
global.Headers = class { constructor(h) { this.m = {}; if (h instanceof global.Headers) Object.assign(this.m, h.m); else Object.assign(this.m, h || {}); }
                         set(k, v) { this.m[k] = v; } get(k) { return this.m[k]; } };
global.URL = URL;
global.window = global;
global.fetch = async (url, init) => {
  const h = init && init.headers;
  calls.push([String((init && init.method) || "GET"), url, h && h.get ? h.get("X-CSRF-Token") || "" : ""]);
  if (url === "/api/auth/csrf") return resp(200, { csrf: csrfServed });
  if (url === "/api/auth/status") return resp(200, { mode: "local", login_required: true, logged_in: true, encrypted: true });
  if (url === "/api/expired") return resp(401, { error: "请先登录", login: true });
  return resp(200, {});
};
new Function(fs.readFileSync(process.argv[1] + "/account.js", "utf8"))();
(async () => {
  await window.fetch("/api/data/list");
  await window.fetch("/api/stats/chart", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  await window.fetch("https://other.example/api/x", { method: "POST", body: "{}" });
  await window.fetch("/api/expired");
  await new Promise((r) => setTimeout(r, 20));
  console.log(JSON.stringify(calls));
})();
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class AccountJsTests(unittest.TestCase):
    def test_fetch_wrapper_adds_csrf_only_to_same_origin_posts(self):
        import subprocess
        static = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
        r = subprocess.run(["node", "-", str(static)], input="process.argv.splice(1, 1);\n" + FRONT_JS, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = json.loads(r.stdout.strip().splitlines()[-1])
        get = [c for c in calls if c[1] == "/api/data/list"][0]
        self.assertEqual(get[2], "")                                  # GET 不加
        post = [c for c in calls if c[1] == "/api/stats/chart"][0]
        self.assertEqual(post[2], "tok-123")                          # 本站 POST 加上令牌
        other = [c for c in calls if c[1].startswith("https://other.example")][0]
        self.assertEqual(other[2], "")                                # 别的网站绝不发令牌
        self.assertIn(["assign", "/login"], calls)                    # 登录过期 → 登录页


if __name__ == "__main__":
    unittest.main()
