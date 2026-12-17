"""拆分后的模块结构：studio/knowledge 是包，旧的导入方式和测试替换点仍然有效，打包时能找到子模块。"""
import unittest
from pathlib import Path
from unittest import mock

from spc_lab.studio import knowledge as K

ROOT = Path(__file__).resolve().parent.parent


class KnowledgePackageTests(unittest.TestCase):
    def test_is_package_with_submodules(self):
        self.assertTrue(hasattr(K, "__path__"))
        for sub in ("_base", "features", "cards", "ingest", "distill", "ask", "export"):
            self.assertTrue((Path(K.__file__).parent / f"{sub}.py").exists(), sub)

    def test_old_names_reexported(self):
        for name in ("all_cards", "save_card", "queue_add", "queue_run", "distill", "ask", "export_zip",
                     "_ai_ready", "_public_item", "_make_item", "_LOCK", "CHARTS", "SOURCES", "PENDING"):
            self.assertTrue(hasattr(K, name), name)

    def test_ai_ready_patch_reaches_submodules(self):
        # 测试与旧代码都用 mock.patch.object(knowledge, "_ai_ready") 关掉 AI；拆分后各子模块经由包调用它
        from spc_lab.studio.knowledge import ingest
        with mock.patch.object(K, "_ai_ready", return_value=True):
            self.assertTrue(ingest._pkg()._ai_ready())
        with mock.patch.object(K, "_ai_ready", return_value=False):
            self.assertFalse(ingest._pkg()._ai_ready())

    def test_setuptools_finds_subpackage(self):
        from setuptools import find_packages
        pkgs = find_packages(where=str(ROOT), include=["spc_lab*"])
        self.assertIn("spc_lab.studio.knowledge", pkgs)


if __name__ == "__main__":
    unittest.main()
