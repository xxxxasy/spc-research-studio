"""验收集成分支第三轮：Mac 安装包测试（安装包测试-mac.md 问题 1–4）和第二轮分拣里没修的 B 类的回归用例。"""
import importlib.util
import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fix2_js import HAVE_NODE, extract, run

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"


def _load_desktop():
    spec = importlib.util.spec_from_file_location("spc_desktop_app_int4", DESKTOP / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- Mac 问题 1：开网页服务时反查 127.0.0.1 的主机名（Mac 上要等 35 秒）
class ServerBindNoReverseLookup(unittest.TestCase):
    def _no_lookup(self):
        calls = []

        def boom(*a, **k):
            calls.append(a)
            raise AssertionError("不应反查主机名")
        return calls, boom

    def test_make_server_does_not_call_getfqdn(self):
        from spc_lab.studio import server
        calls, boom = self._no_lookup()
        with mock.patch.object(socket, "getfqdn", boom), mock.patch.object(socket, "gethostbyaddr", boom):
            httpd = server.make_server(0)
        try:
            self.assertEqual(calls, [])
            self.assertEqual(httpd.server_name, "127.0.0.1")
            self.assertEqual(httpd.server_port, httpd.server_address[1])
        finally:
            httpd.server_close()

    def test_desktop_start_server_does_not_call_getfqdn(self):
        app = _load_desktop()
        calls, boom = self._no_lookup()
        with mock.patch.object(socket, "getfqdn", boom), mock.patch.object(socket, "gethostbyaddr", boom):
            httpd, thread, url = app.start_server(port=0, load_samples=False)
            try:
                self.assertTrue(app.wait_until_ready(url, timeout=5))
                self.assertEqual(calls, [])
            finally:
                app.stop_server(httpd)
        thread.join(timeout=5)

    def test_desktop_local_checks_ignore_system_proxy(self):
        """桌面版探测本机控制台（127.0.0.1）不走系统代理：设了代理时也能马上认出、不去代理那边绕。"""
        app = _load_desktop()
        httpd, thread, url = app.start_server(port=0, load_samples=False)
        try:
            with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9",
                                              "no_proxy": "", "NO_PROXY": ""}):
                self.assertIsNotNone(app.console_build(url, timeout=2))
                self.assertTrue(app.wait_until_ready(url, timeout=3))
        finally:
            app.stop_server(httpd)
        thread.join(timeout=5)


# ---------------------------------------------------------------- Mac 问题 2：导入时自动保存后，“我的数据集”列表不刷新
_NOTICE_STUBS = r"""
const made = [];
function el(tag, attrs, ...kids) { const n = { tag, attrs: attrs || {}, kids, className: (attrs || {}).class || "",
  append(...k) { this.kids.push(...k); }, remove() {}, set innerHTML(v) { this.kids = []; } }; made.push(n); return n; }
const impMsg = { parentNode: { insertBefore() {} }, nextSibling: null };
const $ = (id) => (id === "impMsg" ? impMsg : null);
const dpT = s => s;
function dpSaveNoteStyle() {}
let refreshed = 0;
async function libRefresh() { refreshed++; }
async function saveToLibrary() { return { name: "x" }; }
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class ImportAutoSaveRefreshesLibrary(unittest.TestCase):
    def _run(self, lib):
        js = _NOTICE_STUBS + extract("data.js", "function dpImportNotice(") + \
            "dpImportNotice({ id: 'd1', name: 'n' }, " + lib + ");\nconsole.log(JSON.stringify({ refreshed }));"
        return run(js)["refreshed"]

    def test_auto_saved_reloads_list(self):
        self.assertEqual(self._run("{ saved: { id: 'L1', name: 'n' } }"), 1)

    def test_not_saved_does_not_reload(self):
        self.assertEqual(self._run("{}"), 0)
