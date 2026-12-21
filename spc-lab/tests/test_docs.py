"""文档和教程的检查：提到的文件、页面、按钮确实存在；安装后的自检能跑通。"""
import io
import os
import re
import unittest
from contextlib import redirect_stdout
from urllib.parse import unquote

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.dirname(HERE)
ROOT = os.path.dirname(LAB)
STATIC = os.path.join(LAB, "spc_lab", "studio", "static")
DOCS = ["使用手册.md", "quickstart-en.md", "开发者说明.md", "更新记录.md", "功能一览.md"]


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


class DocsTests(unittest.TestCase):
    def test_local_links_resolve(self):
        files = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "CHANGELOG.md")] + [os.path.join(ROOT, "docs", d) for d in DOCS]
        for path in files:
            self.assertTrue(os.path.isfile(path), path)
            text = read(path)
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                if re.match(r"^[a-z]+://|^#|^mailto:", target):
                    continue
                full = os.path.normpath(os.path.join(os.path.dirname(path), unquote(target.split("#")[0])))
                self.assertTrue(os.path.exists(full), f"{os.path.basename(path)} → {target}")

    def test_launchers_present(self):
        for rel in ("安装 SPC 科研控制台.command", "spc-lab/启动控制台.command", "spc-lab/一键自检.command",
                    "spc-lab/启动控制台-Windows.bat", "spc-lab/_mac_python.sh"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), rel)
        inst = read(ROOT, "安装 SPC 科研控制台.command")
        self.assertIn("SPC_DEPS=console", inst)
        self.assertIn("--check", inst)
        self.assertIn('DEPS_PIP=("numpy>=1.26")', read(LAB, "_mac_python.sh"))

    def test_tutorials_match_the_page(self):
        js = read(STATIC, "help.js")
        html = read(STATIC, "index.html")
        zh, en = js.split("\n  en: [", 1)
        en = en.split("\nconst HELP_FAQ", 1)[0]
        pages_zh = re.findall(r'page: "([a-z]+)"', zh)
        pages_en = re.findall(r'page: "([a-z]+)"', en)
        self.assertEqual(pages_zh, pages_en)
        self.assertGreaterEqual(len(pages_zh), 8)
        for p in pages_zh:
            self.assertIn(f'id="tab-{p}"', html, p)
        for part in (zh, en):
            counts = [len(re.findall(r'^      "', block, re.M)) for block in part.split("steps: [")[1:]]
            self.assertTrue(all(c >= 4 for c in counts), counts)
        # 中文教程里加了引号的按钮名、选项名都要在页面或示例数据里找得到
        corpus = html + "".join(read(STATIC, f) for f in os.listdir(STATIC) if f.endswith(".js") and f != "help.js")
        corpus += read(LAB, "spc_lab", "studio", "samples.py")
        quoted = set(re.findall(r"“([^”]{2,40})”", zh))
        missing = sorted(q for q in quoted if q not in corpus)
        self.assertEqual(missing, [], missing)
        self.assertIn('data-tab="help"', html)
        self.assertIn('id="helpBody" data-noi18n', html)
        self.assertIn("\"helpInit\"", read(STATIC, "boot.js"))

    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_self_check(self):
        from spc_lab.studio.__main__ import self_check
        from spc_lab.studio.store import STORE
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                code = self_check()
        finally:
            STORE.clear()
        self.assertEqual(code, 0, buf.getvalue())
        self.assertIn("自检通过", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
