"""版本号只有一个来源：spc_lab/__init__.py 的 __version__；pyproject、桌面安装包、更新提醒都要与它一致。"""
import importlib.util
import os
import re
import unittest
from pathlib import Path

import spc_lab
from spc_lab.studio import update_api as U

LAB = Path(__file__).resolve().parents[1]
REPO = LAB.parent


class VersionTests(unittest.TestCase):
    def test_init_is_the_single_source(self):
        self.assertRegex(spc_lab.__version__, r"^\d+\.\d+\.\d+")
        py = (LAB / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'(?m)^version\s*=\s*"', py), "pyproject 不应再写死版本号")
        self.assertRegex(py, r'dynamic\s*=\s*\[\s*"version"\s*\]')
        self.assertRegex(py, r'version\s*=\s*\{\s*attr\s*=\s*"spc_lab\.__version__"\s*\}')
        try:
            from setuptools.config.pyprojecttoml import read_configuration
        except ImportError:
            return
        cwd = os.getcwd()
        os.chdir(LAB)   # attr 按 pyproject 所在目录找 spc_lab
        try:
            conf = read_configuration(str(LAB / "pyproject.toml"), expand=True)
        finally:
            os.chdir(cwd)
        self.assertEqual(conf["project"]["version"], spc_lab.__version__)

    def test_desktop_build_reads_same_version(self):
        spec = (REPO / "desktop" / "pyinstaller.spec").read_text(encoding="utf-8")
        self.assertNotRegex(spec, r'SPC_VERSION",\s*"\d', "pyinstaller.spec 不应写死默认版本号")
        self.assertIn('"__init__.py"', spec)
        path = REPO / "desktop" / "build_installer.py"
        mod_spec = importlib.util.spec_from_file_location("_bi_version_test", path)
        bi = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(bi)
        saved = {k: os.environ.pop(k, None) for k in ("SPC_VERSION", "GITHUB_REF_TYPE", "GITHUB_REF_NAME")}
        try:
            self.assertEqual(bi.read_version(), spc_lab.__version__)
        finally:
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v

    def test_update_check_compares_semantic_versions(self):
        self.assertTrue(U.is_newer("v0.10.0", "0.9.9"))          # 按数字而不是字符串比较
        self.assertTrue(U.is_newer("V1.0", "0.2.0"))
        self.assertFalse(U.is_newer("v" + spc_lab.__version__, spc_lab.__version__))
        self.assertTrue(U.is_newer("v1.2.0", "1.2.0-beta"))      # 正式版比同号预发布版新
        self.assertTrue(U.is_newer("1.2.0", "1.2.0rc1"))
        self.assertFalse(U.is_newer("1.2.0-beta", "1.2.0"))
        self.assertFalse(U.is_newer("1.2.0+build7", "1.2.0"))    # 构建号不算新版本
        self.assertFalse(U.is_newer("1.1.9", "1.2.0"))


if __name__ == "__main__":
    unittest.main()
