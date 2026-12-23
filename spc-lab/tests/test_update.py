"""软件内更新提醒：不联网（替换 urlopen），覆盖没有发布、已是最新、有新版、出错、缓存和开关。"""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path

from spc_lab import __version__
from spc_lab.studio import update_api as U

STATIC = Path(U.__file__).resolve().parent / "static"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("SPC_LAB_HOME")
        os.environ["SPC_LAB_HOME"] = self.tmp.name
        self.calls = []
        self.reply = None
        self.old_open = U._urlopen

        def fake(req, timeout=None):
            self.calls.append(req)
            r = self.reply
            if isinstance(r, Exception):
                raise r
            return _Resp(json.dumps(r).encode())
        U._urlopen = fake

    def tearDown(self):
        U._urlopen = self.old_open
        if self.old_home is None:
            os.environ.pop("SPC_LAB_HOME", None)
        else:
            os.environ["SPC_LAB_HOME"] = self.old_home
        self.tmp.cleanup()

    def test_versions(self):
        self.assertTrue(U.is_newer("v1.0.0", "0.1.0"))
        self.assertTrue(U.is_newer("0.1.1", "0.1"))
        self.assertFalse(U.is_newer("v0.1.0", "0.1.0"))
        self.assertFalse(U.is_newer("garbage", "0.1.0"))
        self.assertEqual(U.parse_version("v2.3-beta")[:2], (2, 3))

    def test_no_release_404(self):
        self.reply = urllib.error.HTTPError(U.API_URL, 404, "Not Found", {}, None)
        r = U.check_api({"force": True})
        self.assertEqual(r["status"], "no_release")
        self.assertEqual(r["current"], __version__)
        self.assertIn("还没有发布版本", r["text"])
        req = self.calls[0]
        self.assertEqual(req.full_url, U.API_URL)
        self.assertNotIn("Authorization", req.headers)

    def test_update_and_cache(self):
        self.reply = {"tag_name": "v99.0.0", "html_url": "https://github.com/xxxxasy/spc-research-studio/releases/tag/v99.0.0",
                      "published_at": "2027-01-02T00:00:00Z", "body": "新功能\n\n修复"}
        U.settings_api({"auto": True})   # 用户在第一次打开时选了“自动检查”
        r = U.check_api({})
        self.assertEqual(r["status"], "update")
        self.assertEqual(r["latest"], "v99.0.0")
        self.assertTrue(r["url"].startswith("https://github.com/xxxxasy/spc-research-studio/releases"))
        self.assertEqual(r["published"], "2027-01-02")
        r2 = U.check_api({})            # 24 小时内不再联网
        self.assertTrue(r2.get("cached"))
        self.assertEqual(len(self.calls), 1)
        U.check_api({"force": True})     # 手动检查一定联网
        self.assertEqual(len(self.calls), 2)

    def test_latest_and_bad_url(self):
        self.reply = {"tag_name": __version__, "html_url": "https://evil.example/x"}
        r = U.check_api({"force": True})
        self.assertEqual(r["status"], "latest")
        self.assertEqual(r["url"], U.RELEASES_URL)

    def test_error_not_cached(self):
        self.reply = urllib.error.URLError("offline")
        U.settings_api({"auto": True})
        r = U.check_api({})
        self.assertEqual(r["status"], "error")
        self.reply = urllib.error.HTTPError(U.API_URL, 404, "x", {}, None)
        self.assertEqual(U.check_api({})["status"], "no_release")

    def test_auto_off(self):
        st = U.settings_api({})
        self.assertFalse(st["auto"])            # 没问过用户之前不自动检查
        self.assertFalse(st["asked"])
        self.assertEqual(U.check_api({})["status"], "ask")
        self.assertEqual(self.calls, [])
        self.assertFalse(U.settings_api({"auto": False})["auto"])
        self.assertTrue(U.settings_api({})["asked"])
        r = U.check_api({})
        self.assertEqual(r["status"], "off")
        self.assertEqual(self.calls, [])
        self.reply = urllib.error.HTTPError(U.API_URL, 404, "x", {}, None)
        self.assertEqual(U.check_api({"force": True})["status"], "no_release")

    def test_wiring(self):
        from spc_lab.studio import server
        self.assertIn("/api/update/check", server.ROUTES)
        self.assertIn("/api/update/settings", server.ROUTES)
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn("/static/update.js", html)
        js = (STATIC / "update.js").read_text(encoding="utf-8")
        self.assertIn("/api/update/check", js)
        self.assertIn("检查更新", (STATIC / "i18n.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
