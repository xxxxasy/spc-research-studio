"""独立安装包、在线演示站和演示模式的测试。

不运行 PyInstaller、Inno Setup、hdiutil，也不联网：只检查配置文件和脚本本身、资源路径的查找、
演示模式的拒绝提示、不开网页服务直接调用接口（浏览器里的 Pyodide 演示就是这样运行的），
以及在本机生成一次演示站并用普通 Python 模拟 Pyodide 加载演示包。
"""
import contextlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
LAB = TESTS.parent
REPO = LAB.parent
DESKTOP = REPO / "desktop"
DEPLOY = REPO / "deploy"
WORKFLOWS = REPO / ".github" / "workflows"

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def env(**kw):
    old = {k: os.environ.get(k) for k in kw}
    try:
        for k, v in kw.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _no_network(*a, **kw):
    raise AssertionError("测试里不应该联网")


class KeepStoreClean(unittest.TestCase):
    """测试里放进内存数据仓库的数据集在结束时删掉（别的测试假设示例数据还没放进去）。"""

    def setUp(self):
        super().setUp()
        if HAVE_NUMPY:
            from spc_lab.studio.store import STORE
            self._store_ids = {d["id"] for d in STORE.list()}

    def tearDown(self):
        if HAVE_NUMPY:
            from spc_lab.studio.store import STORE
            for d in STORE.list():
                if d["id"] not in self._store_ids:
                    STORE.remove(d["id"])
        super().tearDown()


# ====================================================================== 资源路径与配置文件
class ResourceTests(unittest.TestCase):
    def setUp(self):
        from spc_lab.studio import resources
        self.r = resources

    def test_source_checkout_paths(self):
        with env(SPC_LAB_RESOURCES=None):
            self.assertEqual(self.r.resource_root(), REPO)
            self.assertTrue(self.r.sample_data_dir().is_dir())
            self.assertTrue((self.r.datasets_dir() / "download.py").is_file())
            self.assertTrue(self.r.knowledge_papers_dir().is_dir())
            self.assertTrue((self.r.static_dir() / "index.html").is_file())

    def test_override_and_frozen(self):
        with tempfile.TemporaryDirectory() as d:
            with env(SPC_LAB_RESOURCES=d):
                self.assertEqual(self.r.sample_data_dir(), Path(d) / "datasets" / "data")
            with env(SPC_LAB_RESOURCES=None), mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", d, create=True):
                self.assertTrue(self.r.frozen())
                self.assertEqual(self.r.resource_root(), Path(d))
                self.assertEqual(self.r.knowledge_papers_dir(), Path(d) / "docs" / "knowledge" / "papers")

    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_samples_use_helper(self):
        from spc_lab.studio import samples
        self.assertEqual(samples.DATA_DIR, self.r.sample_data_dir())
        self.assertEqual(samples.REPO_DATASETS, self.r.datasets_dir())
        with tempfile.TemporaryDirectory() as d, env(SPC_LAB_RESOURCES=d):
            self.assertEqual(samples._datasets_root(), Path(d) / "datasets")

    def test_config_defaults_create_and_validate(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "sub" / "config.json"
            cfg = self.r.load_config(f, create=True)
            self.assertEqual(cfg["port"], 8765)
            self.assertTrue(cfg["open_browser"])
            self.assertTrue(f.is_file())
            written = json.loads(f.read_text(encoding="utf-8"))
            self.assertIn("_说明", written)
            self.assertNotIn("key", json.dumps(written["ai"]))
            f.write_text(json.dumps({"port": 0, "open_browser": False, "language": "en", "data_dir": " ~/x ",
                                     "ai": {"provider": "openai", "api_key": "secret"}, "junk": 1}), encoding="utf-8")
            cfg = self.r.load_config(f)
            self.assertEqual((cfg["port"], cfg["open_browser"], cfg["language"], cfg["data_dir"]), (0, False, "en", "~/x"))
            self.assertEqual(cfg["ai"], {"provider": "openai", "model": "", "base_url": ""})
            self.assertNotIn("junk", cfg)
            f.write_text(json.dumps({"port": 70000, "open_browser": "yes", "language": "fr"}), encoding="utf-8")
            cfg = self.r.load_config(f)
            self.assertEqual((cfg["port"], cfg["open_browser"], cfg["language"]), (8765, True, "zh"))
            f.write_text("{坏的 json", encoding="utf-8")
            cfg = self.r.load_config(f)
            self.assertIn("_problem", cfg)
            self.assertEqual(cfg["port"], 8765)

    def test_apply_config_sets_home(self):
        with tempfile.TemporaryDirectory() as d, env(SPC_LAB_HOME=None):
            self.r.apply_config({"data_dir": d})
            self.assertEqual(os.environ["SPC_LAB_HOME"], d)
        with env(SPC_LAB_HOME="/already/set"):
            self.r.apply_config({"data_dir": "/elsewhere"})
            self.assertEqual(os.environ["SPC_LAB_HOME"], "/already/set")

    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_ai_defaults_only_in_memory(self):
        from spc_lab.studio import assistant
        with tempfile.TemporaryDirectory() as d, env(SPC_LAB_HOME=d):
            old = (assistant.SETTINGS.provider, assistant.SETTINGS.model, assistant.SETTINGS.base_url)
            try:
                self.assertTrue(self.r.apply_ai_defaults({"ai": {"provider": "openai", "model": "m-1"}}))
                self.assertEqual((assistant.SETTINGS.provider, assistant.SETTINGS.model), ("openai", "m-1"))
                self.assertFalse((Path(d) / "assistant.json").exists())
                self.assertFalse(self.r.apply_ai_defaults({"ai": {}}))
            finally:
                assistant.SETTINGS.provider, assistant.SETTINGS.model, assistant.SETTINGS.base_url = old


# ====================================================================== 演示模式
@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DemoModeTests(KeepStoreClean):
    def setUp(self):
        super().setUp()
        from spc_lab.studio import api, demo, importer
        self.demo, self.api, self.importer = demo, api, importer
        self._limits = dict(api.LIMITS)
        self._upload = importer.MAX_UPLOAD

    def tearDown(self):
        self.api.LIMITS.clear()
        self.api.LIMITS.update(self._limits)
        self.importer.MAX_UPLOAD = self._upload
        super().tearDown()

    def test_off_by_default(self):
        with env(SPC_LAB_DEMO=None):
            self.assertFalse(self.demo.enabled())
            self.demo.guard("ai")   # 不抛错
            self.assertFalse(self.demo.apply_caps())
            self.assertEqual(self.demo.status()["demo"], False)

    def test_status_and_caps(self):
        with env(SPC_LAB_DEMO="1", SPC_LAB_DEMO_SHARED=None):
            st = self.demo.status()
            self.assertTrue(st["demo"])
            self.assertIn("刷新即清空", st["banner"]["zh"])
            self.assertIn("ai", st["disabled"])
            self.assertTrue(self.demo.apply_caps())
            self.assertLessEqual(self.api.LIMITS["n_cal"], self.demo.DEMO_LIMITS["n_cal"])
            self.assertEqual(self.importer.MAX_UPLOAD, self.demo.DEMO_MAX_UPLOAD)
        with env(SPC_LAB_DEMO="1", SPC_LAB_DEMO_SHARED="1"):
            self.assertIn("共用", self.demo.status()["banner"]["zh"])

    def test_refusals_never_touch_network(self):
        from spc_lab.studio import assistant, intro, litcheck, notebook
        with env(SPC_LAB_DEMO="1"), mock.patch("urllib.request.urlopen", _no_network), \
                mock.patch.object(assistant, "_transport", _no_network):
            with self.assertRaisesRegex(assistant.AssistantError, "在线演示不提供 AI"):
                assistant._post("https://example.invalid/v1", {}, {}, "k")
            with self.assertRaisesRegex(assistant.AssistantError, "在线演示"):
                assistant.configure({"provider": "openai", "api_key": "sk-test-1234567890"})
            self.assertTrue(assistant.status().get("demo"))
            with self.assertRaisesRegex(self.api.InputError, "联网查文献"):
                litcheck.litcheck({"enabled": True, "description": "EWMA chart"})
            with self.assertRaisesRegex(self.api.InputError, "联网查文献"):
                litcheck._fetch("https://api.crossref.org/works")
            with self.assertRaisesRegex(self.api.InputError, "Zotero"):
                notebook._zotero_get("collections")
            with self.assertRaisesRegex(self.api.InputError, "Obsidian"):
                intro._vault_root(str(REPO))
            from spc_lab.studio import samples
            downloadable = [d["name"] for d in samples.catalog_api()["datasets"]
                            if d.get("app_download") and not d.get("available")]
            if downloadable:
                with self.assertRaisesRegex(self.api.InputError, "不能替你下载"):
                    samples.load_public_api({"name": downloadable[0], "download": True})

    def test_dispatch_matches_server_codes(self):
        d = self.demo
        code, text = d.dispatch("GET", "/api/presets")
        self.assertEqual(code, 200)
        self.assertIn("presets", json.loads(text))
        self.assertEqual(d.dispatch("GET", "/api/nope")[0], 404)
        self.assertEqual(d.dispatch("POST", "/api/nope", "{}")[0], 404)
        self.assertEqual(d.dispatch("POST", "/api/data/preview", "[1, 2]")[0], 400)
        self.assertEqual(d.dispatch("POST", "/api/data/preview", "{坏")[0], 400)
        self.assertEqual(d.dispatch("POST", "/api/data/preview", "")[0], 413)
        self.assertEqual(d.dispatch("PUT", "/api/presets")[0], 405)
        code, text = d.dispatch("POST", "/api/data/upload", b"a,b\n1,2\n3,4\n", "x.csv")
        self.assertEqual(code, 200, text)
        tok = json.loads(text)["token"]
        import os as _os
        import tempfile as _tf
        from unittest import mock as _mock
        with _tf.TemporaryDirectory() as home, _mock.patch.dict(_os.environ, {"SPC_LAB_HOME": home}):
            # 导入后会按设置自动存进“我的数据集”：用临时个人目录，不碰电脑上的真实数据集库
            code, text = d.dispatch("POST", "/api/data/import", json.dumps({"token": tok, "name": "打包测试导入"}))
        self.assertEqual(code, 200, text)
        ds = json.loads(text)["dataset"]["id"]
        self.assertEqual(d.dispatch("POST", "/api/data/delete", {"dataset": ds})[0], 200)
        self.assertEqual(d.dispatch("POST", "/api/data/upload", b"", "x.csv")[0], 413)
        code, text = d.dispatch("GET", "/api/demo/status?x=1")
        self.assertEqual(code, 200)
        self.assertIn("demo", json.loads(text))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DirectRouteTests(KeepStoreClean):
    """Pyodide 里不开网页服务：导入 server 后直接调用 ROUTES / GET_ROUTES。"""

    def test_routes_callable_without_http(self):
        from spc_lab.studio import samples, server
        from spc_lab.studio.store import STORE
        samples.load_examples()
        self.assertIn("/api/demo/status", server.GET_ROUTES)
        for path in ("/api/presets", "/api/methods", "/api/data/list", "/api/faults", "/api/demo/status"):
            self.assertIsInstance(server.GET_ROUTES[path](), dict, path)
        shaft = next(d["id"] for d in STORE.list() if "轴径" in d["name"])
        r = server.ROUTES["/api/stats/chart"]({"dataset": shaft, "chart": "xbar_r", "column": "diameter",
                                               "by": "subgroup", "rules": "we"})
        self.assertIn("interpretation", r)
        r = server.ROUTES["/api/stats/capability"]({"dataset": shaft, "column": "diameter", "lsl": 9.95, "usl": 10.05,
                                                    "subgroup": {"column": "subgroup"}})
        self.assertIn("interpretation", r)
        r = server.ROUTES["/api/data/catalog"]({})
        self.assertTrue(r["datasets"])


# ====================================================================== 在线演示站（静态）
class DemoSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = _load(DEPLOY / "demo" / "build_demo.py", "spc_build_demo")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "site"
        cls.info = cls.build.build(cls.out, with_routes=HAVE_NUMPY)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_index_rewritten(self):
        html = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('"/static/', html)
        first_script = re.search(r'<script src="([^"]+)"', html).group(1)
        self.assertEqual(first_script, "static/demo-config.js")
        self.assertLess(html.index("static/demo-shim.js"), html.index("static/common.js"))
        self.assertLess(html.index("<meta charset"), html.index("demo-shim.js"))
        self.assertIn('<option value="fast" selected', html)
        self.assertNotRegex(re.search(r'<select id="precision">.*?</select>', html, re.S).group(0), r'value="std" selected')
        for name in ("demo-shim.js", "demo-worker.js", "demo-config.js", "common.js", "console.css"):
            self.assertTrue((self.out / "static" / name).is_file(), name)
        self.assertTrue((self.out / ".nojekyll").is_file())

    def test_bundle_contents(self):
        with zipfile.ZipFile(self.out / "static" / self.build.BUNDLE) as z:
            names = set(z.namelist())
        for must in ("spc-lab/spc_lab/__init__.py", "spc-lab/spc_lab/studio/server.py",
                     "spc-lab/spc_lab/studio/demo.py", "spc-lab/spc_lab/studio/resources.py",
                     "spc-lab/spc_lab/studio/static/README.txt", "datasets/download.py",
                     "datasets/data/nist_lithography/lithography.csv"):
            self.assertIn(must, names)
        self.assertTrue(any(n.startswith("docs/knowledge/papers/") and n.endswith(".md") for n in names))
        self.assertFalse([n for n in names if "__pycache__" in n or n.endswith(".pyc") or "/tests/" in n])
        self.assertFalse([n for n in names if n.startswith("spc-lab/spc_lab/studio/static/") and n.endswith(".js")])

    def _config(self):
        text = (self.out / "static" / "demo-config.js").read_text(encoding="utf-8")
        m = re.search(r"window\.SPC_DEMO_CONFIG = (\{.*\});\s*$", text, re.S)
        return json.loads(m.group(1))

    def test_config(self):
        cfg = self._config()
        self.assertRegex(cfg["pyodide"], r"^https://cdn\.jsdelivr\.net/pyodide/v[\d.]+/full/$")
        self.assertTrue(cfg["repo"].startswith("https://github.com/"))
        with self.assertRaises(SystemExit):
            self.build.build(Path(self.tmp.name) / "bad", pyodide_version="../evil")

    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_route_table_covers_server(self):
        from spc_lab.studio import server
        cfg = self._config()
        self.assertEqual(set(cfg["routes"]["post"]), set(server.ROUTES) | {"/api/data/upload"})
        self.assertEqual(set(cfg["routes"]["get"]), set(server.GET_ROUTES))

    def test_shim_handles_all_fetch_styles(self):
        shim = (DEPLOY / "demo" / "demo-shim.js").read_text(encoding="utf-8")
        for needle in ("window.fetch = ", "navigator.sendBeacon", "X-Filename", "/api/data/upload", "demo-worker.js",
                       "spc_demo_bundle.zip", "刷新即清空"):
            self.assertIn(needle, shim)
        worker = (DEPLOY / "demo" / "demo-worker.js").read_text(encoding="utf-8")
        for needle in ("pyodide.mjs", 'loadPackage("numpy")', "unpackArchive", "SPC_LAB_DEMO", "dispatch", "boot()"):
            self.assertIn(needle, worker)
        # 页面脚本里所有 /api 调用都走 fetch / post / getJSON / sendBeacon（垫片只拦这些）
        static = LAB / "spc_lab" / "studio" / "static"
        for f in static.glob("*.js"):
            text = f.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"XMLHttpRequest|new EventSource|new WebSocket", f.name)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        for f in (DEPLOY / "demo" / "demo-shim.js", DEPLOY / "demo" / "demo-worker.js",
                  self.out / "static" / "demo-config.js"):
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{f.name}: {r.stderr}")

    @unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
    def test_bundle_runs_standalone_like_pyodide(self):
        """把演示包解压到一个与仓库无关的文件夹，用隔离模式的 Python 照 Worker 的方式启动并调用接口。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "spc"
            with zipfile.ZipFile(self.out / "static" / self.build.BUNDLE) as z:
                z.extractall(root)
            code = (
                "import sys, json\n"
                f"sys.path.insert(0, {str(root / 'spc-lab')!r})\n"
                "from spc_lab.studio import demo\n"
                "import spc_lab\n"
                f"assert spc_lab.__file__.startswith({str(root)!r}), spc_lab.__file__\n"
                "b = demo.boot()\n"
                "assert b['added'] >= 5, b\n"
                "c, t = demo.dispatch('GET', '/api/data/list')\n"
                "names = [x['name'] for x in json.loads(t)['datasets']]\n"
                "assert any('NIST' in n for n in names), names\n"
                "c, t = demo.dispatch('POST', '/api/data/catalog', '{}')\n"
                "assert any(x['available'] for x in json.loads(t)['datasets']), t[:300]\n"
                "c, t = demo.dispatch('POST', '/api/ai/chat', json.dumps({'message': 'hi'}))\n"
                "assert c == 400 and '在线演示' in t, (c, t)\n"
                "print('OK', b['added'])\n")
            e = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "LANG")}
            e.update(SPC_LAB_DEMO="1", SPC_LAB_HOME=str(Path(d) / "home"), SPC_LAB_RESOURCES=str(root),
                     HOME=str(Path(d) / "home"), PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, "-I", "-c", code], cwd=d, env=e, capture_output=True, text=True,
                               timeout=180, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("OK", r.stdout)


# ====================================================================== 服务器版演示站（Hugging Face Spaces）
@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class HostedDemoTests(unittest.TestCase):
    def test_prepare_space_and_serve(self):
        prep = _load(DEPLOY / "huggingface" / "prepare_space.py", "spc_prepare_space")
        with tempfile.TemporaryDirectory() as d:
            out = prep.prepare(Path(d) / "space")
            readme = (out / "README.md").read_text(encoding="utf-8")
            self.assertRegex(readme, r"(?s)^---\n.*sdk: docker\n.*app_port: 7860\n.*---")
            docker = (out / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("SPC_LAB_DEMO=1", docker)
            for rel in ("run_demo.py", "spc-lab/spc_lab/studio/server.py", "datasets/data", "docs/knowledge/papers"):
                self.assertTrue((out / rel).exists(), rel)
            self.assertFalse(list(out.rglob("__pycache__")))
            e = dict(os.environ, PORT="0", SPC_LAB_HOME=str(Path(d) / "h"), SPC_LAB_DEMO="1",
                     PYTHONIOENCODING="utf-8", SPC_LAB_DEMO_HOSTS="demo.example:1")
            p = subprocess.Popen([sys.executable, "-u", "run_demo.py"], cwd=out, env=e, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8")
            try:
                line = p.stdout.readline()
                port = int(re.search(r":(\d+)/", line).group(1))

                jar = {}

                def req(path, host, data=None, origin=None, csrf=None):
                    h = {"Host": host, "Content-Type": "application/json"}
                    if origin:
                        h["Origin"] = origin
                    if jar:
                        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
                    if csrf:
                        h["X-CSRF-Token"] = csrf
                    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=h)
                    try:
                        with urllib.request.urlopen(r, timeout=30) as resp:
                            for c in resp.headers.get_all("Set-Cookie") or []:
                                k, _, v = c.split(";", 1)[0].partition("=")
                                jar[k] = v
                            return resp.status, resp.read().decode("utf-8")
                    except urllib.error.HTTPError as err:
                        return err.code, err.read().decode("utf-8")

                # 多用户（Dockerfile 默认打开）：没登录时首页转到登录页，接口要求登录
                self.assertIn("SPC_LAB_MULTIUSER=1", docker)
                code, body = req("/", "demo.example:1")
                self.assertEqual(code, 200)
                self.assertIn("login.js", body)
                self.assertEqual(req("/api/data/samples", "demo.example:1", b"{}", origin="https://demo.example:1")[0], 401)
                self.assertEqual(req("/", "other.example")[0], 403)
                code, body = req("/api/auth/register", "demo.example:1",
                                 json.dumps({"username": "visitor1", "password": "demo-pass-123"}).encode(),
                                 origin="https://demo.example:1")
                self.assertEqual(code, 200, body)
                token = json.loads(body)["csrf"]
                code, body = req("/", "demo.example:1")
                self.assertEqual(code, 200)
                self.assertIn("spcDemoBanner", body)
                code, body = req("/api/ai/config", "demo.example:1", b'{"api_key":"sk-1234567890"}', csrf=token)
                self.assertEqual(code, 400)
                self.assertIn("在线演示", body)
                self.assertEqual(req("/api/data/samples", "demo.example:1", b"{}", origin="https://evil.example",
                                     csrf=token)[0], 403)
                self.assertEqual(req("/api/data/samples", "demo.example:1", b"{}", origin="https://demo.example:1")[0], 403)
                self.assertEqual(req("/api/data/samples", "demo.example:1", b"{}", origin="https://demo.example:1",
                                     csrf=token)[0], 200)
            finally:
                p.terminate()
                p.wait(timeout=10)
                p.stdout.close()


# ====================================================================== 桌面安装包的配置与脚本
class DesktopPackagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bi = _load(DESKTOP / "build_installer.py", "spc_build_installer")

    def test_python_files_compile(self):
        for f in (DESKTOP / "pyinstaller.spec", DESKTOP / "build_installer.py", DESKTOP / "app.py",
                  DEPLOY / "demo" / "build_demo.py", DEPLOY / "huggingface" / "run_demo.py",
                  DEPLOY / "huggingface" / "prepare_space.py"):
            compile(f.read_text(encoding="utf-8"), str(f), "exec")

    def test_spec_bundles_resources(self):
        spec = (DESKTOP / "pyinstaller.spec").read_text(encoding="utf-8")
        for needle in ('"spc_lab/studio/static"', '"datasets/data"', '"docs/knowledge/papers"', "collect_submodules",
                       "spc_lab.studio.__main__", "console=False", "BUNDLE(", 'name=f"{NAME}.app"'):
            self.assertIn(needle, spec)
        self.assertNotIn('"tkinter"', spec)        # 小窗口要用 tkinter，不能排除
        # numpy 2.5.x 的 Mac 轮子要求 macOS 14：Info.plist 的最低系统必须写 14.0，说明里也要写
        self.assertRegex(spec, r'"LSMinimumSystemVersion":\s*"14\.0"')
        self.assertNotIn('"LSMinimumSystemVersion": "11.0"', spec)
        self.assertIn("macOS 14", self.bi.README_MAC)
        for doc in (REPO / "README.md", DESKTOP / "README.md", DESKTOP / "BUILD.md", REPO / "docs" / "使用手册.md"):
            self.assertIn("macOS 14", doc.read_text(encoding="utf-8"), doc.name)
        self.assertIn('"scipy"', spec)             # scipy 可选，不打进去

    def test_names_and_version(self):
        v = self.bi.read_version()
        self.assertRegex(v, r"^\d+\.\d+")
        self.assertEqual(self.bi.artifact_names("1.0", "mac", "arm64"), {"dmg": "SPC-Console-1.0-macOS-arm64.dmg"})
        self.assertEqual(self.bi.artifact_names("1.0", "windows", "x64"),
                         {"setup": "SPC-Console-1.0-Windows-x64-Setup.exe",
                          "portable": "SPC-Console-1.0-Windows-x64-portable.zip"})
        self.assertEqual(self.bi.arch_label("mac", "arm64"), "arm64")
        self.assertEqual(self.bi.arch_label("windows", "AMD64"), "x64")
        # 版本号只认 __version__：标签必须正好是 v + __version__，对不上就停下（安装包和程序里的版本不会不一致）
        with env(SPC_VERSION=None, GITHUB_REF_TYPE="tag", GITHUB_REF_NAME="v" + v):
            self.assertEqual(self.bi.read_version(), v)
        with env(SPC_VERSION=None, GITHUB_REF_TYPE="tag", GITHUB_REF_NAME="v9.8.7"):
            with self.assertRaises(SystemExit):
                self.bi.read_version()
        self.assertTrue(self.bi.built_exe(Path("d"), "mac").as_posix().endswith("Contents/MacOS/spc-console"))
        self.assertEqual(self.bi.built_exe(Path("d"), "windows").name, "spc-console.exe")

    def test_dry_run_each_platform(self):
        for plat, must in (("mac", ["PyInstaller", "--self-test", "hdiutil create", "ditto"]),
                           ("windows", ["PyInstaller", "--self-test", "ISCC", "/DSourceDir="])):
            r = subprocess.run([sys.executable, str(DESKTOP / "build_installer.py"), "--dry-run", "--platform", plat],
                               capture_output=True, text=True, timeout=60, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for m in must:   # Windows 上找到的可能是小写的 iscc.EXE，所以不分大小写
                self.assertIn(m.lower(), r.stdout.lower(), plat)

    def test_portable_zip_utf8_and_readmes(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "SPC-Console"
            (src / "_internal").mkdir(parents=True)
            (src / "spc-console.exe").write_bytes(b"MZ")
            (src / "_internal" / "数据.txt").write_text("x", encoding="utf-8")
            z = self.bi.zip_folder(src, Path(d) / "out.zip", "SPC-Console", {"使用说明.txt": self.bi.README_WIN})
            with zipfile.ZipFile(z) as zf:
                names = zf.namelist()
                self.assertIn("SPC-Console/_internal/数据.txt", names)
                info = zf.getinfo("SPC-Console/使用说明.txt")
                self.assertTrue(info.flag_bits & 0x800)   # 文件名按 UTF-8 记录
                self.assertIn("仍要运行", zf.read(info).decode("utf-8-sig"))
        self.assertIn("仍要打开", self.bi.README_MAC)
        self.assertIn("隐私与安全性", self.bi.README_MAC)

    def test_inno_setup_script(self):
        raw = (DESKTOP / "installer_windows.iss").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "须为带 BOM 的 UTF-8")
        text = raw.decode("utf-8-sig")
        for needle in ("[Setup]", "[Files]", "[Icons]", "[Run]", "AppId={{", "PrivilegesRequired=lowest",
                       'Source: "{#SourceDir}\\*"', "OutputBaseFilename={#OutputName}", "spc-console.exe",
                       "compiler:Default.isl", "x64compatible"):
            self.assertIn(needle, text)
        sections = re.findall(r"^\[(\w+)\]", text, re.M)
        self.assertEqual(sections, ["Setup", "Languages", "Tasks", "Files", "Icons", "Run"])
        # 预处理指令成对出现
        self.assertEqual(len(re.findall(r"^\s*#if", text, re.M)), len(re.findall(r"^\s*#endif", text, re.M)))

    def test_find_iscc_env(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "ISCC.exe"
            fake.write_bytes(b"")
            with env(ISCC=str(fake)):
                self.assertEqual(self.bi.find_iscc(), str(fake))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class LauncherPackagingTests(KeepStoreClean):
    @classmethod
    def setUpClass(cls):
        cls.app = _load(DESKTOP / "app.py", "spc_desktop_app_pkg")

    def test_self_test_report(self):
        with tempfile.TemporaryDirectory() as d:
            report = Path(d) / "r.json"
            with env(SPC_LAB_HOME=d):
                self.assertEqual(self.app.self_test(str(report)), 0)
                self.assertEqual(os.environ["SPC_LAB_HOME"], d)   # 自检用临时目录，结束后还原
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertTrue(data["ok"], data)
            names = [s["name"] for s in data["steps"]]
            self.assertTrue(any("/api/presets" in n for n in names))

    def test_config_port_zero_means_random(self):
        with tempfile.TemporaryDirectory() as d, env(SPC_LAB_HOME=d):
            httpd, thread, url = self.app.start_server(None, load_samples=False, preferred=0)
            try:
                self.assertNotEqual(httpd.server_address[1], self.app.DEFAULT_PORT)
            finally:
                self.app.stop_server(httpd)

    def test_build_id_and_old_version_not_reused(self):
        """后台还开着另一个版本时不复用它（否则新装的程序会打开旧界面）。"""
        from spc_lab.studio import server as studio_server
        with tempfile.TemporaryDirectory() as d, env(SPC_LAB_HOME=d):
            httpd, thread, url = self.app.start_server(0, load_samples=False)
            try:
                self.assertEqual(self.app.console_build(url), studio_server.BUILD_ID)
                port = httpd.server_address[1]
                self.assertEqual(self.app.find_running(port), url)
                old = self.app.own_build
                self.app.own_build = lambda: "another-build"
                try:
                    self.assertIsNone(self.app.find_running(port))
                finally:
                    self.app.own_build = old
            finally:
                self.app.stop_server(httpd)

    def test_window_api_save_file(self):
        """独立窗口里的“存储为”：把网页给的 base64 内容写到用户选的位置；取消时什么也不写。"""
        import base64
        import types
        fake = types.ModuleType("webview")
        fake.SAVE_DIALOG = 30
        api = self.app.WindowApi("http://127.0.0.1:8765/")   # 桥只认本机控制台页面（见 test_rc_sec）
        here = lambda: "http://127.0.0.1:8765/#data"
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "out.csv"
            api._window = types.SimpleNamespace(create_file_dialog=lambda *a, **k: (str(target),), get_current_url=here)
            old = sys.modules.get("webview")
            sys.modules["webview"] = fake
            try:
                r = api.save_file("../../x.csv", base64.b64encode("a,b\n1,2\n".encode()).decode())
                self.assertTrue(r["ok"], r)
                self.assertEqual(target.read_text(), "a,b\n1,2\n")
                api._window = types.SimpleNamespace(create_file_dialog=lambda *a, **k: None, get_current_url=here)
                self.assertTrue(api.save_file("y.csv", "")["cancelled"])
            finally:
                if old is None:
                    sys.modules.pop("webview", None)
                else:
                    sys.modules["webview"] = old

    def test_control_window_degrades_without_display(self):
        stop = threading.Event()
        stop.set()   # 万一有图形界面，小窗口也会立即关闭
        with env(DISPLAY=None):
            result = self.app.run_control_window("http://127.0.0.1:1/", stop, "zh")
        import gc
        gc.collect()   # 在主线程里回收 Tk 对象，别留给后面测试里网页服务的线程（Windows 上会崩溃）
        self.assertIsInstance(result, bool)
        self.assertTrue(stop.is_set())

    def test_load_config_creates_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "config.json"
            with env(SPC_LAB_CONFIG=str(f)):
                cfg = self.app.load_config()
            self.assertTrue(f.is_file())
            self.assertEqual(cfg["port"], 8765)


# ====================================================================== GitHub Actions 工作流
class WorkflowTests(unittest.TestCase):
    def _load(self, name):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        self.assertNotIn("\t", text, "YAML 里不能有制表符")
        try:
            import yaml
        except ImportError:
            return text, None
        data = yaml.safe_load(text)
        return text, data

    def test_build_desktop(self):
        text, data = self._load("build-desktop.yml")
        for needle in ("macos-15", "macos-15-intel", "windows-latest", "workflow_dispatch", '"claude/**"',
                       '"v*"', "-c spc-lab/constraints.txt", "build_installer.py", "/api/presets",
                       "upload-artifact", "spc_lab.studio --check", "choco install innosetup"):
            self.assertIn(needle, text)
        pins = (REPO / "spc-lab" / "constraints.txt").read_text(encoding="utf-8")   # 版本统一写在约束文件里
        for needle in ("pywebview==", "pyinstaller==", "numpy==2.5.5", "cryptography=="):
            self.assertIn(needle, pins)
        active = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
        self.assertNotIn("secrets.", active)   # 不含任何签名密钥
        if data is not None:
            on = data.get("on", data.get(True))
            self.assertIn("workflow_dispatch", on)
            self.assertIn("v*", on["push"]["tags"])
            oses = [m["os"] for m in data["jobs"]["build"]["strategy"]["matrix"]["include"]]
            self.assertEqual(oses, ["macos-15", "macos-15-intel", "windows-latest"])
            self.assertEqual(data["permissions"], {"contents": "read"})

    def test_release_on_tag(self):
        """推送 v 标签：三个平台打包后创建 Release 草稿，附安装包、SHA256SUMS.txt 和 CHANGELOG 里的说明。"""
        text, data = self._load("build-desktop.yml")
        for needle in ("release_tools.py check-tag", "release_tools.py notes", "release_tools.py collect",
                       "download-artifact", "gh release create", "--notes-file release-notes.md", "--verify-tag",
                       "--draft", "SHA256SUMS.txt", "startsWith(github.ref, 'refs/tags/v')", "github.token"):
            self.assertIn(needle, text, needle)
        active = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
        self.assertNotIn("secrets.", active)
        self.assertNotIn("${{ github.ref_name }}\"", active)   # 标签名经环境变量传入，不直接拼进命令
        if data is not None:
            jobs = data["jobs"]
            self.assertIn("release", jobs)
            rel = jobs["release"]
            self.assertEqual(rel["needs"], "build")
            self.assertIn("refs/tags/v", rel["if"])
            self.assertEqual(rel["permissions"], {"contents": "write"})   # 只有发布任务能写
            self.assertNotIn("permissions", jobs["build"])                  # 打包任务沿用全局只读
            runs = "\n".join(st.get("run", "") for st in rel["steps"])
            self.assertLess(runs.index("check-tag"), runs.index("collect"))
            self.assertLess(runs.index("collect"), runs.index("gh release create"))
            dl = [st for st in rel["steps"] if str(st.get("uses", "")).startswith("actions/download-artifact")]
            self.assertEqual(dl[0]["with"]["pattern"], "SPC-Console-*")
            # 打包任务在标签推送时先核对版本号
            pre = [st for st in jobs["build"]["steps"] if "check-tag" in st.get("run", "")]
            self.assertTrue(pre and "refs/tags/v" in pre[0]["if"])

    def test_pages_manual_only(self):
        text, data = self._load("pages-demo.yml")
        self.assertIn("deploy-pages", text)
        self.assertIn("build_demo.py", text)
        self.assertNotIn("${{ inputs.pyodide_version }}\"", text.split("run:")[-1])   # 输入经环境变量传入
        if data is not None:
            on = data.get("on", data.get(True))
            self.assertEqual(list(on), ["workflow_dispatch"])   # 只能手动运行，不会自动发布
            self.assertEqual(data["permissions"]["pages"], "write")
        else:
            self.assertNotRegex(text, r"(?m)^\s+push:")


if __name__ == "__main__":
    unittest.main()
