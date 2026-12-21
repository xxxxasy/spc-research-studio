"""导入 / 重新读取本机插件前必须确认（全面检查报告第三章“安全与 AI”：导入插件 zip 没有确认就立刻运行、默认覆盖同名插件）。

- /api/plugins/inspect 只读 zip 目录，不解压、不运行；
- /api/plugins/import 和 /api/plugins/reload 没有 confirm:true 一律拒绝；导入默认不覆盖同名插件；
- 方法设计页：先预览、列出插件名和文件并写明“插件会在你的电脑上运行代码，只导入你信任的来源”，用户确认后才导入。
"""
import base64
import io
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from spc_lab.studio import local_plugins as lp
from spc_lab.studio import plugin_guard as G
from spc_lab.studio import server
from spc_lab.studio.api import InputError

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def plugin_zip(marker: Path, name: str = "guarded_demo", text: str = "v1") -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{name}/__init__.py", f"with open({str(marker)!r}, 'a') as f:\n    f.write({text!r})\nCHARTS = []\n")
        z.writestr(f"{name}/README.txt", "说明")
    return base64.b64encode(buf.getvalue()).decode()


class PluginGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dir = self.tmp / "plugins"
        self.marker = self.tmp / "ran.txt"
        self._old = os.environ.get("SPC_LAB_PLUGINS_DIR")
        os.environ["SPC_LAB_PLUGINS_DIR"] = str(self.dir)
        lp.reset_for_tests()

    def tearDown(self):
        lp.reset_for_tests()
        if self._old is None:
            os.environ.pop("SPC_LAB_PLUGINS_DIR", None)
        else:
            os.environ["SPC_LAB_PLUGINS_DIR"] = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_routes_are_guarded(self):
        self.assertIs(server.ROUTES["/api/plugins/import"], G.import_api)
        self.assertIs(server.ROUTES["/api/plugins/reload"], G.reload_api)
        self.assertIs(server.ROUTES["/api/plugins/inspect"], G.inspect_api)
        self.assertIn("/api/plugins/inspect", server.BIG_BODY)

    def test_inspect_lists_files_without_running(self):
        info = G.inspect_api({"filename": "guarded_demo.zip", "data": plugin_zip(self.marker)})
        self.assertEqual(info["name"], "guarded_demo")
        self.assertTrue(info["has_init"] and info["valid_name"])
        self.assertEqual(sorted(info["files"]), ["guarded_demo/README.txt", "guarded_demo/__init__.py"])
        self.assertEqual(info["n_python"], 1)
        self.assertFalse(info["exists"])
        self.assertIn("只导入你信任的来源", info["warning"])
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.dir / "guarded_demo").exists())
        with self.assertRaises(InputError):
            G.inspect_api({"filename": "x.zip", "data": base64.b64encode(b"not a zip").decode()})

    def test_import_and_reload_need_confirm(self):
        data = plugin_zip(self.marker)
        for req in ({"filename": "guarded_demo.zip", "data": data}, {"filename": "guarded_demo.zip", "data": data, "confirm": "yes"},
                    {"filename": "guarded_demo.zip", "data": data, "confirm": 1}):
            with self.assertRaises(InputError) as cm:
                server.ROUTES["/api/plugins/import"](req)
            self.assertIn("只导入你信任的来源", str(cm.exception))
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.dir / "guarded_demo").exists())
        with self.assertRaises(InputError):
            server.ROUTES["/api/plugins/reload"]({})
        r = server.ROUTES["/api/plugins/import"]({"filename": "guarded_demo.zip", "data": data, "confirm": True})
        self.assertEqual(r["imported"], "guarded_demo")
        self.assertTrue(self.marker.exists())                  # 确认后才运行
        self.assertTrue(G.inspect_api({"filename": "guarded_demo.zip", "data": data})["exists"])
        server.ROUTES["/api/plugins/reload"]({"confirm": True})

    def test_import_does_not_overwrite_by_default(self):
        server.ROUTES["/api/plugins/import"]({"filename": "g.zip", "data": plugin_zip(self.marker, text="v1"), "confirm": True})
        init = self.dir / "guarded_demo" / "__init__.py"
        first = init.read_text()
        server.ROUTES["/api/plugins/import"]({"filename": "g.zip", "data": plugin_zip(self.marker, text="v2"), "confirm": True,
                                              "replace": "true"})
        self.assertEqual(init.read_text(), first)                # 只有 replace 为真正的 true 才覆盖
        server.ROUTES["/api/plugins/import"]({"filename": "g.zip", "data": plugin_zip(self.marker, text="v2"), "confirm": True,
                                              "replace": True})
        self.assertIn("v2", init.read_text())

    def test_method_page_confirms_first(self):
        js = (STATIC / "method.js").read_text("utf-8")
        i = js.index("function methodPluginImport(")
        body = js[i:js.index("\n}\n", i)]
        self.assertLess(body.index("/api/plugins/inspect"), body.index("/api/plugins/import"))
        self.assertIn("methodPluginConfirm(info", body)
        self.assertIn("confirm: true", body)
        self.assertNotIn("replace: true", body)
        self.assertIn("插件会在你的电脑上运行代码，只导入你信任的来源。", js)
        self.assertIn('force ? { confirm: true } : {}', js)
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for zh in ("插件会在你的电脑上运行代码，只导入你信任的来源。", "确定要导入并运行这个插件吗？", "已取消导入，没有复制或运行任何文件。"):
            self.assertIn(f'"{zh}"', i18n)


if __name__ == "__main__":
    unittest.main()
