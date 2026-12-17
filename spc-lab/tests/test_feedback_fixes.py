"""试用反馈后的小修复：公开数据集目录、静态文件现查、中英切换、标题回首页。"""
import shutil
import subprocess
import unittest
from pathlib import Path

from spc_lab.studio import samples, server
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(server.__file__).resolve().parent / "static"


class CatalogTests(unittest.TestCase):
    def tearDown(self):
        STORE.clear()

    def test_catalog_lists_repo_datasets(self):
        items = samples.catalog_api()["datasets"]
        if not items:
            self.skipTest("没有仓库的 datasets 目录")
        names = {d["name"] for d in items}
        self.assertIn("nist_gas_furnace", names)
        self.assertTrue(all("command" in d and "license" in d for d in items))
        self.assertTrue(next(d for d in items if d["name"] == "nist_gas_furnace")["available"])

    def test_load_public(self):
        if not samples.catalog_api()["datasets"]:
            self.skipTest("没有仓库的 datasets 目录")
        r = samples.load_public_api({"name": "nist_gas_furnace"})
        self.assertEqual(len(r["added"]), 1)
        self.assertEqual(samples.load_public_api({"name": "nist_gas_furnace"})["added"], [])   # 不重复载入
        loaded = next(d for d in samples.catalog_api()["datasets"] if d["name"] == "nist_gas_furnace")
        self.assertTrue(loaded["loaded"])

    def test_load_public_rejects_unknown(self):
        for name in ("../etc", "no_such_set", ""):
            with self.assertRaises(InputError):
                samples.load_public_api({"name": name})

    def test_routes_registered(self):
        self.assertIn("/api/data/catalog", server.ROUTES)
        self.assertIn("/api/data/load_public", server.ROUTES)


class StaticLookupTests(unittest.TestCase):
    def test_lookup(self):
        self.assertIsNotNone(server._static_file("/static/help.js"))
        for bad in ("/static/../server.py", "/static/", "/static/.hidden.js", "/static/a/b.js",
                    "/static/index.html", "/server.py", "/static/..%2fserver.py"):
            self.assertIsNone(server._static_file(bad), bad)


@unittest.skipUnless(shutil.which("node"), "需要 node")
class FrontendTests(unittest.TestCase):
    def test_language_toggle_round_trip(self):
        script = r"""
const fs=require('fs'),vm=require('vm');
global.MutationObserver=class{observe(){}};
global.document={addEventListener(){},documentElement:{},getElementById(){return null},dispatchEvent(){},body:null};
global.CustomEvent=class{};global.localStorage={setItem(){},getItem(){return "zh"}};
vm.runInThisContext(fs.readFileSync(process.argv[1],'utf8')+`
const node={nodeType:3,nodeValue:"教程",parentElement:{closest:()=>null}};
const body={nodeType:1,matches:()=>false,hasAttribute:()=>false,childNodes:[node]};
const out=[]; for (const l of ["en","zh","en","zh"]) { LANG=l; i18nNode(body); out.push(node.nodeValue); }
console.log(out.join("|"));`);
"""
        out = subprocess.run(["node", "-", str(STATIC / "i18n.js")], input="process.argv.splice(1, 1);\n" + script, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "Tutorials|教程|Tutorials|教程", out.stderr)

    def test_brand_goes_home(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="brandHome"', html)
        self.assertIn('id="crumbHome"', html)
        self.assertIn("brandHome", (STATIC / "common.js").read_text(encoding="utf-8"))
        self.assertIn('id="dsCatalog"', html)
        self.assertIn('id="cmpStep25"', html)


if __name__ == "__main__":
    unittest.main()
