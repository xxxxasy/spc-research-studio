"""界面行为：换语言的登记表不越积越多；跟着按钮走的导出菜单；点首页卡片先打开收起的面板。"""
import json
import pathlib
import shutil
import subprocess
import unittest

S = pathlib.Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestLangHooks(unittest.TestCase):
    def test_removed_nodes_are_dropped(self):
        js = (S / "common.js").read_text(encoding="utf-8")
        i = js.index("function onLangWhileConnected(")
        part = js[i:js.index("\n}\n", i) + 3]
        out = subprocess.run(["node", "-e", """
let n = 0, cb = null; const document = { addEventListener: (k, f) => { n++; cb = f; } };
""" + part + """
let calls = 0, last = null; const f = () => calls++;
for (let i = 0; i < 6; i++) {          // 每次重画：先建两块，再一起放进页面
  if (last) last.forEach(x => { x.isConnected = false; });
  last = [{ isConnected: false }, { isConnected: false }]; last.forEach(x => onLangWhileConnected(x, f));
  last.forEach(x => { x.isConnected = true; });
}
cb(); console.log(JSON.stringify([n, calls]));
"""], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [1, 2])


class TestSources(unittest.TestCase):
    def test_no_per_result_document_listener(self):
        for f in ("common.js", "plates.js"):
            js = (S / f).read_text(encoding="utf-8")
            self.assertIn("onLangWhileConnected(", js, f)
        self.assertNotIn('document.addEventListener("langchange", () => { if (box.isConnected) draw(); })', (S / "common.js").read_text(encoding="utf-8"))

    def test_home_card_opens_collapsed_panels(self):
        js = (S / "home.js").read_text(encoding="utf-8")
        self.assertIn("revealTarget($(c.focus))", js)
        self.assertIn("n._pu.set(true, false)", js)


if __name__ == "__main__":
    unittest.main()
