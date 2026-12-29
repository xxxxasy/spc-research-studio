"""检查更新默认不联网，第一次打开时先问；隐私页列出每一个联网的地方（全面检查报告 2.2 第 24 条、附录 E 第 9 条）。"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

from spc_lab.studio import privacy, server
from spc_lab.studio import update_api as U

PKG = Path(__file__).resolve().parents[1] / "spc_lab"
STATIC = PKG / "studio" / "static"


class UpdateFirstRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("SPC_LAB_HOME")
        os.environ["SPC_LAB_HOME"] = self.tmp.name
        self.old_open = U._urlopen
        self.calls = []

        def no_network(req, timeout=None):
            self.calls.append(req)
            raise AssertionError("不应联网")
        U._urlopen = no_network

    def tearDown(self):
        U._urlopen = self.old_open
        if self.old_home is None:
            os.environ.pop("SPC_LAB_HOME", None)
        else:
            os.environ["SPC_LAB_HOME"] = self.old_home
        self.tmp.cleanup()

    def test_off_until_user_answers(self):
        r = U.check_api({})
        self.assertEqual(r["status"], "ask")
        self.assertFalse(r["auto"])
        self.assertFalse(r["asked"])
        self.assertEqual(self.calls, [])
        st = U.settings_api({"auto": False})
        self.assertEqual((st["auto"], st["asked"]), (False, True))
        self.assertEqual(U.check_api({})["status"], "off")
        self.assertEqual(self.calls, [])
        saved = json.loads((Path(self.tmp.name) / "update_check.json").read_text())
        self.assertIs(saved["auto"], False)                    # 选择记在设置文件里
        st = U.settings_api({"auto": "yes"})                   # 只认真正的 true
        self.assertFalse(st["auto"])

    def test_page_asks_before_checking(self):
        js = (STATIC / "update.js").read_text("utf-8")
        self.assertIn('r.status === "ask"', js)
        self.assertIn("function updAsk", js)
        self.assertIn("updCheck(false, false), 4000", js)      # 打开后的自动检查不强制联网
        self.assertIn("cb.checked = !!(r && r.auto === true)", js)


class PrivacyPageTests(unittest.TestCase):
    def test_route_and_content(self):
        self.assertIs(server.GET_ROUTES["/api/privacy"], privacy.privacy_api)
        keys = {u["key"] for u in privacy.USES}
        self.assertEqual(keys, {"ai", "update", "litcheck", "datasets", "zotero"})
        for u in privacy.USES:
            for f in ("name", "sends", "when", "off"):
                self.assertEqual(len(u[f]), 2, (u["key"], f))   # 中英文
                self.assertTrue(all(u[f]))
            self.assertTrue(u["hosts"])
        hosts = json.dumps([u["hosts"] for u in privacy.USES], ensure_ascii=False)
        for h in ("api.github.com", "export.arxiv.org", "api.crossref.org", "api.openalex.org", "api.semanticscholar.org",
                  "api.zotero.org", "127.0.0.1:23119", "raw.githubusercontent.com"):
            self.assertIn(h, hosts)

    def test_every_network_module_is_listed(self):
        listed = {m for u in privacy.USES for m in u["modules"]}
        found = set()
        for f in (PKG / "studio").rglob("*.py"):
            if f.name == "netsafe.py":
                continue
            if re.search(r"urlopen\(|\.open\(req", f.read_text("utf-8")):
                found.add(f.stem)
        # 只连本机控制台（127.0.0.1）的模块：数据不离开这台电脑，不算联网功能，不写进隐私页；核对它确实只连 127.0.0.1
        local_only = {"mcp_server"}
        for m in local_only:
            src = (PKG / "studio" / f"{m}.py").read_text("utf-8")
            urls = set(re.findall(r"https?://[^\s\"'{]+", src))
            self.assertEqual(urls, {"http://127.0.0.1:"}, f"{m} 只能连本机控制台")
        self.assertEqual(found - listed - local_only, set(), "新的联网功能要写进 privacy.py")
        self.assertIn("datasets/download.py", listed)

    def test_menu_entry(self):
        html = (STATIC / "index.html").read_text("utf-8")
        scripts = re.findall(r'<script src="/static/([\w.]+)"></script>', html)
        self.assertLess(scripts.index("privacy.js"), scripts.index("update.js"))
        js = (STATIC / "privacy.js").read_text("utf-8")
        self.assertIn("/api/privacy", js)
        self.assertIn('"privacyMenuItem"', js)
        self.assertNotIn("innerHTML", js)
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for zh in ("隐私与联网", "要自动检查更新吗？", "不用，我自己检查"):
            self.assertIn(f'"{zh}"', i18n)


if __name__ == "__main__":
    unittest.main()
