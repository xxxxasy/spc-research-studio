"""启动时后台载入：服务先开始应答，保存过的数据集等在后台放回；某一项出错不影响其他项；进度和计时可查。"""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


class StartupTests(unittest.TestCase):
    def setUp(self):
        from spc_lab.studio import startup
        startup.reset_for_tests()
        self.addCleanup(startup.reset_for_tests)

    def test_one_failing_step_does_not_stop_the_others(self):
        from spc_lab.studio import library, local_plugins, method_api, samples, startup
        with mock.patch.object(library, "autoload_once", side_effect=RuntimeError("坏文件")), \
             mock.patch.object(method_api, "autoload_once", return_value={"loaded": ["a"], "errors": []}), \
             mock.patch.object(local_plugins, "load_once", return_value={"plugins": []}), \
             mock.patch.object(samples, "load_samples", return_value=["示例"]) as ls:
            startup.run(background=False)
        st = startup.status_api()
        self.assertFalse(st["loading"])
        self.assertEqual([s["name"] for s in st["steps"]], ["我的数据集", "自定义统计量", "本机插件"])
        self.assertFalse(st["steps"][0]["ok"])
        self.assertTrue(all(s["ok"] for s in st["steps"][1:]))
        self.assertTrue(any("坏文件" in e for e in st["errors"]))
        ls.assert_not_called()      # 示例不在启动时放

    def test_background_returns_at_once_and_reports_progress(self):
        from spc_lab.studio import library, local_plugins, method_api, samples, startup
        gate = threading.Event()
        def slow():
            gate.wait(5)
            return {"loaded": ["x"], "skipped": [], "errors": ["某一份：读不了"]}
        with mock.patch.object(library, "autoload_once", side_effect=slow), \
             mock.patch.object(method_api, "autoload_once", return_value={"loaded": []}), \
             mock.patch.object(local_plugins, "load_once", return_value={"plugins": []}), \
             mock.patch.object(samples, "load_samples", return_value=[]):
            t = time.perf_counter()
            startup.run(background=True)
            self.assertLess(time.perf_counter() - t, 0.5)
            st = startup.status_api()
            self.assertTrue(st["loading"])
            self.assertEqual(st["current"], "我的数据集")
            startup.run(background=True)          # 第二次调用不会再开一份
            gate.set()
            self.assertTrue(startup.wait(5))
        st = startup.status_api()
        self.assertFalse(st["loading"])
        self.assertIn("某一份", " ".join(st["errors"]))     # 单个数据集读不了：报出来，其余照常
        self.assertIn("放回 1 份", st["steps"][0]["detail"])

    def test_page_timing_is_logged_without_data(self):
        from spc_lab.studio import startup
        with self.assertLogs("spc_lab.startup", "INFO") as cm:
            startup.page_timing_api({"phase": "scripts", "first_byte": 0.12, "dom_ready": 0.5, "scripts_done": 0.9,
                                     "n_resources": 72, "slowest": [{"name": "i18n.js", "ms": 33}], "evil": "x" * 9999})
        out = "\n".join(cm.output)
        self.assertIn("启动计时 网页", out)
        self.assertIn("首字节 0.12 秒", out)
        self.assertIn("i18n.js 33 毫秒", out)
        self.assertNotIn("xxxx", out)

    def test_saved_datasets_come_back_after_start(self):
        """真实的“我的数据集”库：保存一份，模拟重启（清空内存仓库），后台载入后回到列表里。"""
        import numpy as np
        from collections import OrderedDict
        from spc_lab.studio import library, startup
        from spc_lab.studio.store import STORE
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"SPC_LAB_HOME": d}):
            ds = STORE.add("启动测试数据", OrderedDict(x=np.arange(50.0)), "imported", {})
            library.save_dataset(ds)
            STORE.remove(ds.id)
            with mock.patch.object(library, "_AUTOLOADED", False):
                startup.run(background=True)
                self.assertTrue(startup.wait(30))
            names = [x["name"] for x in STORE.list()]
            self.assertIn("启动测试数据", names)
            for x in STORE.list():
                if x["name"] == "启动测试数据":
                    STORE.remove(x["id"])


class DesktopStartTests(unittest.TestCase):
    def test_server_answers_before_saved_data_finish_loading(self):
        sys.path.insert(0, str(ROOT / "desktop"))
        import app
        from spc_lab.studio import library, startup
        startup.reset_for_tests()
        self.addCleanup(startup.reset_for_tests)
        gate = threading.Event()
        with mock.patch.object(library, "autoload_once", side_effect=lambda: (gate.wait(10), {"loaded": []})[1]):
            t = time.perf_counter()
            httpd, thread, url = app.start_server(port=0)
            try:
                self.assertLess(time.perf_counter() - t, 2.0)
                self.assertTrue(app.wait_until_ready(url, timeout=5))
                self.assertTrue(startup.loading())
            finally:
                gate.set()
                startup.wait(10)
                app.stop_server(httpd)


class WindowEventTests(unittest.TestCase):
    def test_url_check_is_not_run_in_before_load(self):
        """pywebview 在界面主线程里同步调用 before_load 的处理函数；网址检查要用 get_current_url（等 loaded 事件），
        挂在 before_load 上会互相等到 20 秒超时，窗口一直空白（12 月 27 日用户报的“每次打开都空白很久”）。"""
        src = (ROOT / "desktop" / "app.py").read_text(encoding="utf-8")
        code = "\n".join(l.split("#", 1)[0] for l in src.splitlines())
        self.assertNotIn('"before_load"', code)
        self.assertIn('getattr(ev, "loaded", None)', code)


if __name__ == "__main__":
    unittest.main()
