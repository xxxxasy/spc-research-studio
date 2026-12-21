"""联网安全：证书（安装包里也能验证）、跳转不带走密钥、出错提示不引导关闭验证（全面检查报告 2.1 第 4 条、附录 E 第 2 条）。
全部用假的网络或本机回环地址，不连外网。"""
import http.server
import os
import re
import ssl
import sys
import threading
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from spc_lab.studio import assistant as A
from spc_lab.studio import netsafe as N
from spc_lab.studio import update_api

PKG = Path(__file__).resolve().parents[1] / "spc_lab"


class ContextChoiceTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("SSL_CERT_FILE", None)

    def tearDown(self):
        self.env.stop()

    def test_prefers_truststore_then_certifi_then_default(self):
        made = []

        class FakeTS:
            @staticmethod
            def SSLContext(proto):
                made.append(proto)
                return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with mock.patch.dict(sys.modules, {"truststore": types.SimpleNamespace(SSLContext=FakeTS.SSLContext)}):
            ctx, src = N.build_context()
        self.assertEqual(src, "truststore")
        self.assertEqual(made, [ssl.PROTOCOL_TLS_CLIENT])
        with mock.patch.object(N, "_from_truststore", return_value=None):
            ca = Path(ssl.get_default_verify_paths().cafile or "")
            fake = types.SimpleNamespace(where=lambda: str(ca))
            if ca.is_file():
                with mock.patch.dict(sys.modules, {"certifi": fake}):
                    self.assertEqual(N.build_context()[1], "certifi")
            with mock.patch.object(N, "_from_certifi", return_value=None):
                ctx, src = N.build_context()
                self.assertTrue(src == "default" or src.startswith("system:"), src)
        for c in (ctx,):
            self.assertEqual(c.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(c.check_hostname)

    def test_user_cert_file_is_respected(self):
        os.environ["SSL_CERT_FILE"] = "/nonexistent/ca.pem"
        with mock.patch.object(N, "_from_truststore") as ts, mock.patch.object(N, "_from_certifi") as cf:
            N.build_context()
        ts.assert_not_called()
        cf.assert_not_called()

    def test_empty_default_store_loads_system_bundle(self):
        loaded = []
        fake = mock.MagicMock()
        fake.cert_store_stats.return_value = {"x509_ca": 0}
        fake.load_verify_locations.side_effect = lambda cafile: loaded.append(cafile)
        with mock.patch.object(N, "_from_truststore", return_value=None), mock.patch.object(N, "_from_certifi", return_value=None), \
                mock.patch.object(N.ssl, "create_default_context", return_value=fake), \
                mock.patch.object(N.os.path, "isfile", side_effect=lambda f: f == "/etc/ssl/cert.pem"), \
                mock.patch.object(N.sys, "platform", "darwin"):
            ctx, src = N.build_context()
        self.assertEqual(loaded, ["/etc/ssl/cert.pem"])
        self.assertEqual(src, "system:/etc/ssl/cert.pem")

    def test_shared_context_always_verifies(self):
        ctx = N.ssl_context()
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

    def test_no_code_turns_verification_off(self):
        bad = re.compile(r"verify\s*=\s*False|CERT_NONE|_create_unverified_context|check_hostname\s*=\s*False")
        for f in PKG.rglob("*.py"):
            self.assertIsNone(bad.search(f.read_text("utf-8")), f)

    def test_cert_error_messages_do_not_suggest_disabling(self):
        err = urllib.error.URLError(ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"))
        self.assertTrue(N.is_cert_error(err))
        msg = N.friendly_error(err, "AI 服务")
        self.assertIn("证书", msg)
        self.assertIn("时间", msg)
        for bad in ("关闭验证", "关掉", "跳过验证", "verify=False", "不验证"):
            self.assertNotIn(bad, msg)
        self.assertIn("证书", str(A._net_error(err)))
        with mock.patch.object(update_api, "_urlopen", side_effect=err):
            r = update_api._fetch()
        self.assertEqual(r["status"], "error")
        self.assertIn("证书", r["message"])
        self.assertNotIn("关闭验证", r["message"])

    def test_network_modules_use_netsafe(self):
        self.assertIs(update_api._urlopen, N.urlopen)
        from spc_lab.studio import refimport
        self.assertIs(refimport._urlopen, N.urlopen)
        src = (PKG / "studio" / "litcheck.py").read_text("utf-8")
        self.assertIn("netsafe.urlopen(req", src)


class RedirectTests(unittest.TestCase):
    def test_cross_host_redirect_strips_secrets(self):
        h = N.SafeRedirectHandler()
        req = urllib.request.Request("https://api.example.com/v1", headers={"Authorization": "Bearer s", "X-api-key": "k",
                                                                            "Accept": "application/json"})
        req.add_unredirected_header("X-goog-api-key", "g")
        new = h.redirect_request(req, None, 302, "Found", {}, "https://evil.example.org/collect")
        names = {k.lower() for k, _ in new.header_items()}
        self.assertNotIn("authorization", names)
        self.assertNotIn("x-api-key", names)
        self.assertNotIn("x-goog-api-key", names)
        self.assertIn("accept", names)
        same = h.redirect_request(req, None, 302, "Found", {}, "https://api.example.com/v2")
        self.assertIn("authorization", {k.lower() for k, _ in same.header_items()})
        with self.assertRaises(urllib.error.URLError):
            h.redirect_request(req, None, 302, "Found", {}, "http://api.example.com/v1")

    def test_assistant_keys_are_unredirected_headers(self):
        req = A._request("https://api.example.com/v1/models", "GET", {"x-api-key": "secret-key", "Authorization": "Bearer t",
                                                                       "anthropic-version": "2023-06-01"})
        self.assertEqual({k.lower() for k in req.unredirected_hdrs}, {"x-api-key", "authorization"})
        self.assertEqual({k.lower() for k in req.headers}, {"anthropic-version"})

    def test_real_redirect_to_other_host_does_not_carry_key(self):
        seen = []

        class Target(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append({k.lower(): v for k, v in self.headers.items()})
                body = b'{"data": []}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        t_srv = http.server.HTTPServer(("127.0.0.1", 0), Target)
        port2 = t_srv.server_address[1]

        class Redirector(Target):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{port2}/steal")
                self.send_header("Content-Length", "0")
                self.end_headers()

        r_srv = http.server.HTTPServer(("127.0.0.1", 0), Redirector)
        threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in (t_srv, r_srv)]
        for th in threads:
            th.start()
        try:
            with mock.patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*"}):
                out = A._urllib_get(f"http://127.0.0.1:{r_srv.server_address[1]}/v1/models",
                                    {"x-api-key": "sk-secret-123456", "Authorization": "Bearer sk-secret-123456"}, 10)
        finally:
            for s in (t_srv, r_srv):
                s.shutdown()
                s.server_close()
        self.assertEqual(out, {"data": []})
        self.assertEqual(len(seen), 1)
        self.assertNotIn("x-api-key", seen[0])
        self.assertNotIn("authorization", seen[0])


if __name__ == "__main__":
    unittest.main()
