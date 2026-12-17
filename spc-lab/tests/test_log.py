"""日志：spc_lab.log.get_logger 的记录器层级；桌面程序的日志按大小轮换。"""
import importlib.util
import logging
import logging.handlers
import os
import sys
import tempfile
import unittest
from pathlib import Path

from spc_lab.log import get_logger

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"


class GetLoggerTests(unittest.TestCase):
    def test_hierarchy(self):
        self.assertEqual(get_logger().name, "spc_lab")
        self.assertEqual(get_logger("spc_lab.studio.update_api").name, "spc_lab.studio.update_api")
        self.assertEqual(get_logger("refsync").name, "spc_lab.refsync")
        self.assertIs(get_logger("spc_lab.x").parent, get_logger())
        # 库本身只挂 NullHandler，不会往终端打印
        self.assertTrue(any(isinstance(h, logging.NullHandler) for h in get_logger().handlers))


class DesktopLoggingTests(unittest.TestCase):
    def test_rotating_handler_and_stream_capture(self):
        spec = importlib.util.spec_from_file_location("spc_desktop_app_log_test", DESKTOP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        lab = logging.getLogger("spc_lab")
        old_env, old_out, old_err = os.environ.get("SPC_LAB_HOME"), sys.stdout, sys.stderr
        before_app, before_lab, lab_level = list(app.log.handlers), list(lab.handlers), lab.level
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["SPC_LAB_HOME"] = tmp
            try:
                sys.stdout = None   # 模拟 pythonw / .app：没有终端
                path = app.setup_logging()
                new = [h for h in app.log.handlers if h not in before_app]
                self.assertEqual(len(new), 1)
                h = new[0]
                self.assertIsInstance(h, logging.handlers.RotatingFileHandler)
                self.assertEqual((h.maxBytes, h.backupCount), (2_000_000, 3))
                self.assertIn(h, lab.handlers)
                print("来自 print 的一行")
                get_logger("spc_lab.test").info("来自库的诊断")
                h.flush()
                text = path.read_text(encoding="utf-8")
                self.assertIn("来自 print 的一行", text)
                self.assertIn("来自库的诊断", text)
            finally:
                sys.stdout, sys.stderr = old_out, old_err
                for hh in [x for x in app.log.handlers if x not in before_app]:
                    app.log.removeHandler(hh)
                    hh.close()
                for hh in [x for x in lab.handlers if x not in before_lab]:
                    lab.removeHandler(hh)
                lab.setLevel(lab_level)
                if old_env is None:
                    os.environ.pop("SPC_LAB_HOME", None)
                else:
                    os.environ["SPC_LAB_HOME"] = old_env


if __name__ == "__main__":
    unittest.main()
