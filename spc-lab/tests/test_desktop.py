"""桌面版（desktop/）的测试：后台启动服务、图标编码、Mac 制作脚本语法。不打开窗口或浏览器。"""
import http.client
import importlib.util
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False


def _load(name):
    spec = importlib.util.spec_from_file_location(f"spc_desktop_{name}", DESKTOP / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class LauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _load("app")

    def test_start_server_serves_index(self):
        httpd, thread, url = self.app.start_server(port=0, load_samples=False)
        try:
            port = httpd.server_address[1]
            self.assertEqual(url, f"http://127.0.0.1:{port}/")
            self.assertTrue(thread.is_alive())
            self.assertTrue(self.app.wait_until_ready(url, timeout=5))
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/")
            r = conn.getresponse()
            body = r.read()
            conn.close()
            self.assertEqual(r.status, 200)
            self.assertIn("text/html", r.getheader("Content-Type"))
            self.assertIn(b"<html", body.lower())
        finally:
            self.app.stop_server(httpd)
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(self.app.is_console(url, timeout=0.3))

    def test_state_file_and_find_running(self):
        with tempfile.TemporaryDirectory() as home:
            old = os.environ.get("SPC_LAB_HOME")
            os.environ["SPC_LAB_HOME"] = home
            httpd = None
            try:
                httpd, thread, url = self.app.start_server(port=0, load_samples=False)
                self.app.write_state(httpd.server_address[1])
                self.assertEqual(self.app.read_state()["pid"], os.getpid())
                if not self.app.is_console(self.app.url_for(self.app.DEFAULT_PORT), timeout=0.3):
                    self.assertEqual(self.app.find_running(), url)
                self.app.clear_state()
                self.assertEqual(self.app.read_state(), {})
            finally:
                if httpd is not None:
                    self.app.stop_server(httpd)
                if old is None:
                    os.environ.pop("SPC_LAB_HOME", None)
                else:
                    os.environ["SPC_LAB_HOME"] = old


class IconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.icon = _load("make_icon")

    def test_png_writer(self):
        data = self.icon.png_bytes(2, 1, bytes([255, 0, 0, 255, 0, 255, 0, 128]))
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(data[12:16], b"IHDR")
        self.assertEqual(struct.unpack(">II", data[16:24]), (2, 1))
        idat = data.index(b"IDAT")
        n = struct.unpack(">I", data[idat - 4:idat])[0]
        self.assertEqual(zlib.decompress(data[idat + 4:idat + 4 + n]), b"\x00" + bytes([255, 0, 0, 255, 0, 255, 0, 128]))
        self.assertTrue(data.endswith(b"IEND\xaeB`\x82"))
        with self.assertRaises(ValueError):
            self.icon.png_bytes(2, 2, b"\x00" * 4)

    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_render_and_ico(self):
        rgba = self.icon.render_icon(32)
        self.assertEqual(len(rgba), 32 * 32 * 4)
        self.assertEqual(rgba[3], 0)                      # 角上透明
        mid = (16 * 32 + 16) * 4
        self.assertEqual(rgba[mid + 3], 255)              # 中间不透明
        ico = self.icon.ico_bytes([(16, self.icon.icon_png(16)), (32, self.icon.icon_png(32))])
        self.assertEqual(struct.unpack("<HHH", ico[:6]), (0, 1, 2))
        offset = struct.unpack("<I", ico[6 + 12:6 + 16])[0]
        self.assertTrue(ico[offset:].startswith(b"\x89PNG"))


@unittest.skipUnless(shutil.which("bash") and os.name != "nt", "需要 bash（Windows 上跳过）")
class ScriptTests(unittest.TestCase):
    def test_shell_scripts_parse(self):
        for name in ("build_mac_app.sh", "mac_launcher.sh", "制作桌面图标.command", "停止后台控制台.command"):
            r = subprocess.run(["bash", "-n", str(DESKTOP / name)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")

    def test_build_app_bundle_layout(self):
        """在临时目录里制作 .app（非 macOS 上会跳过 iconutil 等工具），检查结构。"""
        with tempfile.TemporaryDirectory() as out:
            env = dict(os.environ, SPC_APP_OUT=out)
            r = subprocess.run(["bash", str(DESKTOP / "build_mac_app.sh")], env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            app = Path(out) / "SPC 科研控制台.app" / "Contents"
            exe = app / "MacOS" / "spc-console"
            self.assertTrue(exe.is_file() and os.access(exe, os.X_OK))
            self.assertEqual((app / "Resources" / "repo_path.txt").read_text().strip(), str(DESKTOP.parent))
            import plistlib
            info = plistlib.loads((app / "Info.plist").read_bytes())
            self.assertEqual(info["CFBundleExecutable"], "spc-console")
            self.assertEqual(info["CFBundleIdentifier"], "local.spc-lab.console")
            self.assertIn("LSMinimumSystemVersion", info)


if __name__ == "__main__":
    unittest.main()
