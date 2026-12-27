"""上线前安全审查（/tmp/rc-sec/findings.md）的修复。

S1 论文 SVG 清理改成解析器 + 白名单重建；打印预览 / 报告打印页自带严格 CSP。
S2 sanitize.js 不许 position:fixed 等覆盖层、链接一律新窗口；桌面窗口的桥只认本机页面、
   外部链接只许 http(s)、本机文件只开自己生成的预览页。
M4 CSP 补 form-action / frame-ancestors。M1 密钥与接口地址的主机绑定。M2 LaTeX 不依赖 -shell-escape、
   公式里的危险命令不写进 main.tex。L5 文件名去方向控制符、不收 .py。L6 预览文件放固定目录、600、一天后删。
全部不联网：AI 请求用假的传输函数。
"""
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import webbrowser  # noqa: F401  先装进来：否则在 sys.modules 被临时替换时才第一次导入，换回去后同名模块会有两份，下面的替换就落空了
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "spc_lab" / "studio" / "static"
REPO = ROOT.parent
HAVE_NODE = bool(shutil.which("node"))

from minidom_js import MINI_DOM  # noqa: E402


def run_node(script: str):
    src = MINI_DOM + "\n" + (STATIC / "sanitize.js").read_text("utf-8") + "\n" + script
    out = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr or out.stdout)
    return json.loads(out.stdout.strip().splitlines()[-1])


def nest(s: str, k: int) -> str:
    """审查报告里的套娃写法：o<s<set/>et/>nerror —— 正则删掉内层后又拼出外层。"""
    t = "<set/>"
    for _ in range(k - 1):
        t = "<s" + t + "et/>"
    return s[:1] + t + s[1:]


BYPASSES = [
    '<svg viewBox="0 0 10 10"><scr<foreignObject></foreignObject>ipt>document.title="PWNED1"</script><rect/></svg>'
    '<img src=x o<set/>nerror=alert(2)>',
    *[f'<svg viewBox="0 0 10 10"><rect/></svg><img src=x {nest("onerror", k)}=alert(document.domain)>' for k in (2, 3, 4)],
    '<svg><a xlink:href=javascript:alert(1)><text>x</text></a></svg>',
    '<svg><rect/></svg><a href=javascript:alert(1)>x</a><script>alert(1)</script>',
    '<svg><image/onerror=alert(1) href="x"/></svg>', '<svg><rect x="1"onload="a()"/></svg>',
    '<svg><a href="JaVa&#115;cript:alert(1)"><text>t</text></a></svg>', '<svg><iframe src="x"></iframe></svg>',
    '<svg><set attributeName="href" to="javascript:1"/></svg>', '<svg><script>alert(1)',
    '<svg><use href="http://evil.example/a.svg#x"/></svg>',
    '<svg><foreignObject><body onload="alert(1)"><img src=x onerror=1></body></foreignObject></svg>',
    '<svg><![CDATA[<script>alert(1)</script>]]><rect/></svg>',
    '<svg><style>@import url(http://evil.example/x.css);</style><rect/></svg>',
    '<svg><style>*{position:fixed;inset:0}</style><rect style="position:fixed;z-index:9" /></svg>',
    '<svg><rect fill="url(http://evil.example/#a)" style="background:u\\72l(http://e/x)"/></svg>',
    '<svg><a href="&#x6a;avascript:alert(1)"><text>t</text></a><animate onbegin="alert(1)"/></svg>',
    '<svg onload=alert(1)><title><script>alert(1)</script></title><desc></desc></svg>',
]
BAD_WORDS = ("onerror", "onload", "onbegin", "cript:", "<iframe", "<set", "<script", "evil", "<img", "<body",
             "foreignobject", "position", "z-index", "@import", "<animate")


class S1PaperSvgTests(unittest.TestCase):
    def test_bypasses_from_audit_are_gone(self):
        from spc_lab.studio.paper import clean_svg
        for evil in BYPASSES:
            out = clean_svg(evil)
            low = out.lower()
            for bad in BAD_WORDS:
                self.assertNotIn(bad, low, (evil, out))
            self.assertTrue(out.startswith("<svg"), out)
            self.assertTrue(out.endswith("</svg>"), out)        # 根元素之后的东西一律不要
            self.assertEqual(clean_svg(out), out)               # 再清理一次不再变化

    def test_keeps_figure_features(self):
        from spc_lab.studio.paper import clean_svg
        src = ('<?xml version="1.0"?><!-- c --><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50" width="100" '
               'preserveAspectRatio="xMidYMid meet"><defs><linearGradient id="g" gradientUnits="userSpaceOnUse">'
               '<stop offset="0" stop-color="#123"/></linearGradient><marker id="m" markerWidth="4" refX="2"><path d="M0 0L4 2"/>'
               '</marker><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
               '<g clip-path="url(#c)"><path d="M0 0 L10 10" marker-end="url(#m)" style="stroke:#333;fill:url(#g)"/></g>'
               '<use xlink:href="#m"/><text x="1" y="2" font-size="12">均值 &lt; 10 &amp; σ</text>'
               '<image href="data:image/png;base64,iVBORw0KGgo=" width="2" height="2"/>'
               '<style>.ax{stroke:#000}</style></svg>')
        out = clean_svg(src)
        for need in ('viewBox="0 0 100 50"', 'preserveAspectRatio="xMidYMid meet"', "<linearGradient", 'gradientUnits="userSpaceOnUse"',
                     'markerWidth="4"', 'refX="2"', "<clipPath", 'clip-path="url(#c)"', 'marker-end="url(#m)"',
                     'xlink:href="#m"', "均值 &lt; 10 &amp; σ", 'xlink:href="data:image/png;base64,iVBORw0KGgo="',
                     "<style>.ax{stroke:#000}</style>", 'style="stroke:#333;fill:url(#g)"'):
            self.assertIn(need, out)
        # 输出是合法的 XML：单独的 .svg 文件给 Inkscape 等软件也能读
        import xml.etree.ElementTree as ET
        ET.fromstring(out)

    def test_whitelist_matches_sanitize_js(self):
        from spc_lab.studio import svgsafe
        js = (STATIC / "sanitize.js").read_text("utf-8")

        def js_set(name):
            m = re.search(r"const " + name + r" = set\(`([^`]*)`\)", js)
            self.assertIsNotNone(m, name)
            return set(m.group(1).split())
        self.assertEqual(js_set("SVG_TAGS"), set(svgsafe.SVG_TAGS))
        self.assertEqual(js_set("SVG_ATTRS"), set(svgsafe.SVG_ATTRS))
        self.assertEqual(js_set("DROP"), svgsafe.DROP)
        self.assertEqual(js_set("GLOBAL_ATTRS"), svgsafe.GLOBAL_ATTRS)
        m = re.search(r"const CSS_OVERLAY = /(.*)/i;", js)
        self.assertEqual(m.group(1), svgsafe.CSS_OVERLAY.pattern)

    def test_exported_svg_files_are_clean(self):
        from spc_lab.studio import paper
        evil = BYPASSES[1]
        p = {"title": "t", "lang": "en", "chapters": [{"key": "method", "title": "M", "blocks": [
            {"type": "figure", "key": "fig:a", "caption": "c", "svg": evil}]}]}
        for fmt in ("latex", "markdown"):
            r = paper.export(p, fmt)
            import io
            import zipfile
            z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
            svgs = [n for n in z.namelist() if n.endswith(".svg")]
            self.assertTrue(svgs)
            for n in svgs:
                t = z.read(n).decode().lower()
                self.assertNotIn("onerror", t)
                self.assertNotIn("<img", t)


class PreviewCspTests(unittest.TestCase):
    def test_paper_preview_has_strict_csp(self):
        from spc_lab.studio import paper, svgsafe
        p = {"title": "t", "lang": "zh", "chapters": [{"key": "simulation", "title": "数值模拟", "blocks": [
            {"type": "figure", "key": "fig:a", "caption": "c", "svg": BYPASSES[2]}]}]}
        h = paper.export(p, "preview")["html"]
        self.assertIn(svgsafe.PREVIEW_CSP_META, h[:400])
        self.assertLess(h.index("Content-Security-Policy"), h.index("<style>"))
        self.assertNotIn("onerror", h)
        self.assertIn("script-src 'sha256-", svgsafe.PREVIEW_CSP)
        self.assertNotIn("unsafe-inline' 'unsafe-eval", svgsafe.PREVIEW_CSP)
        for d in ("default-src 'none'", "form-action 'none'", "img-src data:"):
            self.assertIn(d, svgsafe.PREVIEW_CSP)

    def test_print_script_hash_and_js_copy_match(self):
        from spc_lab.studio import svgsafe
        h = base64.b64encode(hashlib.sha256(svgsafe.PRINT_SCRIPT.encode()).digest()).decode()
        self.assertEqual(h, svgsafe.PRINT_SCRIPT_SHA256)
        js = (STATIC / "common.js").read_text("utf-8")
        m = re.search(r'const PRINT_SCRIPT = "([^"]*)";', js)
        self.assertEqual(m.group(1), svgsafe.PRINT_SCRIPT)
        m = re.search(r'const PREVIEW_CSP = "([^"]*)" \+\s*"([^"]*)";', js)
        self.assertEqual(m.group(1) + m.group(2), svgsafe.PREVIEW_CSP)
        self.assertIn("PREVIEW_CSP_META", (STATIC / "report.js").read_text("utf-8"))
        self.assertIn("html = withPreviewCsp(html);", js)

    def test_with_preview_csp_goes_first(self):
        from spc_lab.studio import svgsafe
        out = svgsafe.with_preview_csp("<!DOCTYPE html><html><head><script>x</script></head></html>")
        self.assertTrue(out.startswith("<!DOCTYPE html>" + svgsafe.PREVIEW_CSP_META))
        self.assertTrue(svgsafe.with_preview_csp("<p>x</p>").startswith(svgsafe.PREVIEW_CSP_META))


@unittest.skipUnless(HAVE_NODE, "需要 node")
class S2SanitizerTests(unittest.TestCase):
    def test_overlay_styles_and_links(self):
        r = run_node(r"""
const out = {};
out.fixed = SafeHTML.html('<a href="https://attacker.example/" style="position:fixed;inset:0;z-index:99999;opacity:0">x</a>');
out.abs = SafeHTML.html('<div style="position : absolute;top:0">a</div><div style="z-index:5">b</div><div style="position:sticky">c</div>');
out.ok = SafeHTML.html('<div style="color:red;text-align:center">d</div><span style="position:relative">e</span>');
out.svgstyle = SafeHTML.svgString('<svg><style>a{position:fixed}</style><style>.k{fill:red}</style><rect/></svg>');
console.log(JSON.stringify(out));
""")
        self.assertNotIn("style=", r["fixed"])
        self.assertIn('target="_blank"', r["fixed"])
        self.assertIn('rel="noopener noreferrer"', r["fixed"])
        self.assertNotIn("position", r["abs"])
        self.assertNotIn("z-index", r["abs"])
        self.assertIn('style="color:red;text-align:center"', r["ok"])
        self.assertIn("position:relative", r["ok"])
        self.assertNotIn("position", r["svgstyle"])
        self.assertIn(".k{fill:red}", r["svgstyle"])


class FakeWindow:
    def __init__(self, url):
        self.url, self.loaded, self.dialogs = url, [], []

    def get_current_url(self):
        return self.url

    def load_url(self, u):
        self.loaded.append(u)
        self.url = u

    def create_file_dialog(self, *a, **k):
        self.dialogs.append(k)
        return None


class S2DesktopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp.name, "SPC_LAB_DESKTOP": "1"})
        self.env.start()
        sys.path.insert(0, str(REPO / "desktop"))
        import types
        fake = types.ModuleType("webview")
        fake.FileDialog = types.SimpleNamespace(SAVE=30)
        self.wv = mock.patch.dict(sys.modules, {"webview": fake})
        self.wv.start()
        import app
        self.app = app

    def tearDown(self):
        self.wv.stop()
        self.env.stop()
        sys.path.remove(str(REPO / "desktop"))
        self.tmp.cleanup()

    def test_bridge_only_for_console_pages(self):
        api = self.app.WindowApi("http://127.0.0.1:18765/?t=abc")
        opened = []
        with mock.patch("webbrowser.open", lambda u: opened.append(u) or True):
            api._window = FakeWindow("https://attacker.example/")
            self.assertFalse(api.open_in_browser("<p>x</p>", "x.terminal")["ok"])
            self.assertFalse(api.save_file("a.csv", "")["ok"])
            api._window = FakeWindow("http://127.0.0.1:18766/")          # 别的端口也不行
            self.assertFalse(api.open_in_browser("<p>x</p>", "a.html")["ok"])
            self.assertEqual(opened, [])
            api._window = FakeWindow("http://127.0.0.1:18765/#sim")
            r = api.open_in_browser("<p>x</p>", "x.terminal")
            self.assertTrue(r["ok"], r)
            self.assertFalse(api.save_file("a.csv", "")["ok"])          # 对话框取消（假窗口返回 None）
            self.assertTrue(api.save_file("a.csv", "").get("cancelled"))
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0].startswith("file://"))
        self.assertTrue(opened[0].endswith(".html"), opened[0])         # 扩展名一律 .html
        from urllib.parse import urlparse
        from urllib.request import url2pathname
        f = Path(url2pathname(urlparse(opened[0]).path))   # Windows 上是 file:///C:/...
        self.assertTrue(f.read_text("utf-8").startswith('<meta http-equiv="Content-Security-Policy"'))
        # save_file：不许的扩展名不弹对话框
        w = FakeWindow("http://localhost:18765/")
        api._window = w
        self.assertFalse(api.save_file("run.py", "")["ok"])
        self.assertEqual(w.dialogs, [])

    def test_navigation_guard(self):
        w = FakeWindow("http://127.0.0.1:18765/")
        origins = self.app.WindowApi("http://127.0.0.1:18765/")._origins
        nav = self.app.guard_navigation(w, "http://127.0.0.1:18765/", origins)
        opened = []
        with mock.patch("webbrowser.open", lambda u: opened.append(u) or True):
            nav()
            self.assertEqual(w.loaded, [])
            w.url = "https://attacker.example/phish"
            nav()
            self.assertEqual(w.loaded, ["http://127.0.0.1:18765/"])
            self.assertEqual(opened, ["https://attacker.example/phish"])   # 外链交给系统浏览器
            w.url = "file:///etc/passwd"
            nav()
            self.assertEqual(len(opened), 1)                                 # 不是 http(s) 的不交出去
            self.assertEqual(w.loaded[-1], "http://127.0.0.1:18765/")

    def test_external_and_local_open_checks(self):
        from spc_lab.studio import desktop_io as D
        for bad in ("javascript:alert(1)", "file:///etc/passwd", "x-terminal:foo", "https://user:pw@h.example/",
                    "https://", "http://exa\u202emple.com", "smb://h/x", ""):
            with self.assertRaises(D.DesktopIOError, msg=bad):
                D.safe_external_url(bad)
        self.assertEqual(D.safe_external_url("https://doi.org/10.1/x"), "https://doi.org/10.1/x")
        other = Path(self.tmp.name) / "a.html"
        other.write_text("x")
        with self.assertRaises(D.DesktopIOError):
            D.open_local(other)
        f = D.write_preview("<p>x</p>", "../../evil.command")
        self.assertTrue(D.is_own_preview(f))
        self.assertEqual(f.suffix, ".html")
        if sys.platform != "win32":   # Windows 没有 Unix 权限位（文件夹的权限位也一样）
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(f.parent.stat().st_mode), 0o700)
        self.assertTrue(str(f).startswith(str(Path(self.tmp.name) / "previews")))
        # 一天前的预览自动删掉
        old = f.parent
        t = time.time() - 2 * 86400
        os.utime(old, (t, t))
        D.write_preview("<p>y</p>", "b.html")
        self.assertFalse(old.exists())

    def test_safe_name_bidi_and_scripts(self):
        from spc_lab.studio import desktop_io as D
        self.assertNotIn("\u202e", D.safe_name("报告\u202evsc.csv"))
        with self.assertRaises(D.DesktopIOError):
            D.safe_name("报告\u202evsc.py")
        for ext in ("py", "r", "sh", "command", "exe", "terminal"):
            with self.assertRaises(D.DesktopIOError):
                D.safe_name("x." + ext)


class M4HeaderTests(unittest.TestCase):
    def test_csp_and_server_header(self):
        from spc_lab.studio import server
        self.assertIn("form-action 'none'", server.CSP)
        self.assertIn("frame-ancestors 'none'", server.CSP)
        self.assertNotIn("Python", server.Handler.version_string(object.__new__(server.Handler)))


class M1KeyHostTests(unittest.TestCase):
    KEY = "sk-ant-SECRETKEY1234567890"

    def setUp(self):
        from spc_lab.studio import assistant as A
        self.A = A
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != "SPC_LAB_MULTIUSER"}
        env["SPC_LAB_HOME"] = self.tmp.name
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        self.sent = []
        self.orig = (A._transport, A._get_transport)
        A._transport = lambda url, headers, body, timeout: self.sent.append((url, headers)) or {
            "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn"}
        A._get_transport = lambda url, headers, timeout: self.sent.append((url, headers)) or {"data": []}
        self.kr = mock.patch.object(A, "_keyring", lambda: None)
        self.kr.start()

    def tearDown(self):
        self.A._transport, self.A._get_transport = self.orig
        self.kr.stop()
        self.env.stop()
        self.tmp.cleanup()
        self.A.SETTINGS.__init__()

    def keys_sent(self):
        return [v for _, h in self.sent for k, v in h.items() if k.lower() in ("x-api-key", "authorization")]

    def test_saved_key_not_sent_to_new_host(self):
        A, S = self.A, self.A.SETTINGS
        S.update({"provider": "anthropic", "model": "m", "api_key": self.KEY, "remember": True, "allow_plaintext": True})
        S.update({"provider": "anthropic", "base_url": "http://127.0.0.1:19999"})
        self.assertEqual(S.key(), (None, "none"))
        st = S.status()
        self.assertTrue(st["key_host_mismatch"])
        self.assertIn("127.0.0.1:19999", st["key_host_message"])
        self.assertIn("API 密钥", st["missing"])
        r = A.test_connection({})
        self.assertNotEqual(r["status"], "ok")
        r = A.list_models({"provider": "anthropic", "base_url": "http://127.0.0.1:19999/v2"})
        self.assertEqual(r["status"], "error")
        self.assertIn("不会自动", r["message"])
        self.assertEqual(self.keys_sent(), [])                         # 一次也没有把密钥发出去
        # 连同新地址一起“记住”：已存的密钥不改绑；下次启动（重新读文件）也一样
        S.update({"provider": "anthropic", "base_url": "http://127.0.0.1:19999", "remember": True, "allow_plaintext": True})
        S.__init__()
        self.assertEqual(S.endpoint(), "http://127.0.0.1:19999")
        self.assertEqual(S.key(), (None, "none"))
        self.assertTrue(S.status()["key_host_mismatch"])
        # 同一主机换路径照常可用
        S.update({"provider": "anthropic", "base_url": ""})
        self.assertEqual(S.key(), (self.KEY, "saved"))
        A.list_models({"provider": "anthropic", "base_url": "https://api.anthropic.com/v2"})
        self.assertEqual(self.keys_sent(), [self.KEY])

    def test_user_can_confirm_or_reenter(self):
        S = self.A.SETTINGS
        S.update({"provider": "anthropic", "model": "m", "api_key": self.KEY})
        S.update({"provider": "anthropic", "base_url": "https://relay.example.com"})
        self.assertEqual(S.key(), (None, "none"))
        S.update({"provider": "anthropic", "base_url": "https://relay.example.com", "confirm_key_host": True})
        self.assertEqual(S.key(), (self.KEY, "entered"))
        S.update({"provider": "anthropic", "base_url": "https://other.example.com"})
        self.assertEqual(S.key()[0], None)
        S.update({"provider": "anthropic", "base_url": "https://other.example.com", "api_key": "sk-ant-NEWKEY0987654321"})
        self.assertEqual(S.key(), ("sk-ant-NEWKEY0987654321", "entered"))

    def test_env_key_only_for_official_host(self):
        S = self.A.SETTINGS
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-ENVKEY1234567890"}):
            S.update({"provider": "anthropic", "model": "m"})
            self.assertEqual(S.key()[1], "env")
            S.update({"provider": "anthropic", "base_url": "https://relay.example.com"})
            self.assertEqual(S.key(), (None, "none"))

    def test_old_settings_file_is_bound_to_its_address(self):
        f = Path(self.tmp.name) / "assistant.json"
        f.write_text(json.dumps({"provider": "anthropic", "model": "m", "base_url": "", "keys": {"anthropic": self.KEY}}))
        S = self.A.SETTINGS
        S.__init__()
        self.assertEqual(S.key(), (self.KEY, "saved"))
        S.update({"provider": "anthropic", "base_url": "https://relay.example.com"})
        self.assertEqual(S.key(), (None, "none"))


class M2LatexTests(unittest.TestCase):
    def test_dangerous_tex_not_written(self):
        from spc_lab.studio import paper
        p = {"title": "t", "lang": "en", "chapters": [{"key": "method", "title": "M", "blocks": [
            {"type": "equation", "key": "eq:a", "latex": r"x \immediate\write18{touch /tmp/pwned} \input{/etc/hostname} = 1"},
            {"type": "paragraph", "text": r"see $\input{/etc/passwd}$ and $a^^5cinput$ and $\left(x\right) \leq 1$"},
            {"type": "figure", "key": "fig:b", "caption": "c", "svg": '<svg viewBox="0 0 1 1"><rect/></svg>'}]}]}
        r = paper.export(p, "latex")
        import io
        import zipfile
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        tex = z.read("main.tex").decode()
        self.assertNotIn("write18", tex)
        self.assertNotIn(r"\input{/etc", tex)
        self.assertNotIn("^^5c", tex)
        self.assertIn(r"$\left(x\right) \leq 1$", tex)                 # 普通公式照常
        self.assertNotIn(r"\usepackage{svg}", tex)
        self.assertNotIn(r"\includesvg", tex)
        self.assertIn(r"\IfFileExists{figures/fig-b.pdf}", tex)
        readme = z.read("README.md").decode()
        self.assertNotIn("加 `-shell-escape`", readme)
        self.assertTrue(any("不允许的命令" in w for w in r["warnings"]))
        for lang in ("zh", "en"):
            txt = paper._latex_readme(lang, lang == "zh", 0, 0, 1, 0)
            self.assertNotRegex(txt, r"(need|需要)[^.。]*-shell-escape")

    def test_bib_fields_cannot_carry_commands(self):
        from spc_lab.studio import notebook
        e = notebook.bibtex_entry({"title": r"A \immediate\write18{rm x} ^^5c input", "author": "Doe, J", "year": 2020}, "doe2020")
        self.assertNotIn("\\", e)
        self.assertNotIn("^^", e)


if __name__ == "__main__":
    unittest.main()


# ====================================================================== M3 代码写法：子进程试运行（安装包、Windows 也用），起不来时不退回本进程
QUANTILE = ("def statistic(x, state, params):\n    a = np.ones(9000000)\n    b = np.quantile(a, np.ones(9000000)*0.5)\n"
            "    return 1.0, state\n")
EWMA = ("def init(n, p, params):\n    return {'z': np.zeros(n)}\n"
        "def statistic(x, state, params):\n    z = 0.1 * x + 0.9 * state['z']\n    return np.abs(z), {'z': z}\n")


class M3CodeStatTests(unittest.TestCase):
    def setUp(self):
        from spc_lab.sandbox import codestat
        self.cx = codestat
        self.saved = dict(codestat.ISOLATION)
        self.env = mock.patch.dict(os.environ, {codestat.INPROCESS_ENV: "", codestat.CHILD_ENV: ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.cx.ISOLATION.clear()
        self.cx.ISOLATION.update(self.saved)

    def test_pathological_numpy_call_is_cut_off_in_child(self):
        from spc_lab.engine import custom_stat as cs
        self.cx.ISOLATION.update(cpu_seconds=2, wall_seconds=4)
        t0 = time.perf_counter()
        r = cs.validate({"kind": "code", "text": QUANTILE, "params": [], "direction": "upper"}, n=20, T=20)
        self.assertLess(time.perf_counter() - t0, 10)
        self.assertFalse(r["ok"])
        self.assertTrue(r["isolated"])

    def test_child_cannot_start_means_refuse_not_inprocess(self):
        from spc_lab.engine import custom_stat as cs
        with mock.patch.object(self.cx.sys, "executable", "/nonexistent/python"):
            with mock.patch.object(cs, "_validate", side_effect=AssertionError("不应在本进程里运行")):
                r = cs.validate({"kind": "code", "text": EWMA, "params": []})
        self.assertFalse(r["ok"])
        self.assertTrue(r["isolation_unavailable"])
        self.assertIn("单独的进程", r["errors"][0])
        self.assertNotRegex(r["errors"][0], r"[A-Za-z]{2,}Error")

    def test_frozen_app_uses_itself_as_child(self):
        with mock.patch.object(self.cx.sys, "frozen", True, create=True):
            cmd = self.cx._command("/tmp/x")
            self.assertTrue(self.cx.available())
        self.assertEqual(cmd[1:], ["--codestat-child", "/tmp/x"])

    def test_desktop_entry_runs_child(self):
        work = tempfile.mkdtemp()
        try:
            task = {"defn": {"kind": "code", "text": EWMA, "params": []}, "kwargs": {"n": 20, "T": 20},
                    "limits": dict(self.cx.ISOLATION)}
            Path(work, "task.json").write_text(json.dumps(task), "utf-8")
            from spc_lab.sandbox import child_env
            env = child_env()   # 与真实子进程同样的精简环境（Windows 上要带 SYSTEMROOT 等，否则 Python 起不来）
            env.update({"PYTHONPATH": str(ROOT), "SPC_LAB_HOME": work, "OMP_NUM_THREADS": "1"})
            p = subprocess.run([sys.executable, str(REPO / "desktop" / "app.py"), "--codestat-child", work],
                               env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(Path(work, "out.json").read_text("utf-8"))
            self.assertTrue(out["ok"], out)
            self.assertFalse(Path(work, "desktop.log").exists())
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_windows_child_without_resource_module(self):
        real = __import__

        def fake_import(name, *a, **k):
            if name == "resource":
                raise ImportError("no resource")
            return real(name, *a, **k)
        with mock.patch("builtins.__import__", fake_import):
            self.cx._set_limits({"cpu_seconds": 1})     # 不报错，只靠父进程的总时间上限


# ====================================================================== M5 第三方组件声明（项目自己的 LICENSE 按用户决定先不加）
class M5NoticesTests(unittest.TestCase):
    def test_generator_reads_installed_packages(self):
        sys.path.insert(0, str(REPO / "desktop"))
        try:
            import third_party
        finally:
            sys.path.remove(str(REPO / "desktop"))
        text = third_party.render(["numpy"])
        self.assertRegex(text, r"numpy \d+\.\d+")
        self.assertIn("BSD", text)
        self.assertIn("Copyright", text)                        # 附了许可原文，不只是名字
        self.assertIn("Python " + sys.version.split()[0], text)

    def test_packaging_ships_notices(self):
        spec = (REPO / "desktop" / "pyinstaller.spec").read_text("utf-8")
        self.assertIn("third_party.write", spec)
        self.assertIn("THIRD_PARTY_NOTICES.md", spec)
        bi = (REPO / "desktop" / "build_installer.py").read_text("utf-8")
        self.assertIn("copy_notices(stage)", bi)
        self.assertIn("**notice_texts()", bi)
        notes = (REPO / "THIRD_PARTY_NOTICES.md").read_text("utf-8")
        for name in ("numpy", "cryptography", "pywebview", "PSF", "PyObjC", "pythonnet", "WebView2", "PyInstaller"):
            self.assertIn(name, notes)
        self.assertFalse((REPO / "LICENSE").exists())          # 用户 12-21 决定项目许可证先不加


# ====================================================================== 三个 ARL 页：侧栏“仿真实验”下面三项，一点就到
ARL_NAV_HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const dir = process.argv[1];
const byId = {}, handlers = {}, store = {};
class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.attrs = {}; this.dataset = {}; this._text = "";
    const cls = new Set(); this._cls = cls;
    this.classList = { add: (...c) => c.forEach(x => cls.add(x)), remove: (...c) => c.forEach(x => cls.delete(x)),
      contains: c => cls.has(c), toggle: (c, on) => { const v = on === undefined ? !cls.has(c) : !!on; v ? cls.add(c) : cls.delete(c); return v; } }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") { this.id = v; byId[v] = this; } if (k.startsWith("data-")) this.dataset[k.slice(5)] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  getAttribute(k) { return this.attrs[k]; }
  append(...ns) { ns.forEach(n => this.children.push(n)); } appendChild(n) { this.append(n); return n; }
  set textContent(t) { this._text = t; } get textContent() { return this._text; }
  querySelector() { return null; } querySelectorAll() { return []; } addEventListener() {}
}
const navBtns = ["home", "data", "sim", "sweep", "cmp", "cases"].map(t => { const b = new El("button"); b.setAttribute("data-tab", t); return b; });
const sections = ["home", "data", "sim", "sweep", "cmp", "cases"].map(t => { const s = new El("section"); s.setAttribute("id", "tab-" + t); return s; });
const crumb = new El("div"); crumb.setAttribute("id", "crumb");
global.window = global;
global.document = { createElement: t => new El(t), getElementById: id => byId[id] || null,
  querySelectorAll: sel => sel.includes("button[data-tab]") ? navBtns : sel === "section.tab" ? sections : [],
  querySelector: () => null,
  addEventListener: (n, f) => (handlers[n] = handlers[n] || []).push(f),
  dispatchEvent: ev => (handlers[ev.type] || []).forEach(f => f(ev)), body: new El("body"), documentElement: new El("html") };
global.CustomEvent = class { constructor(type, o) { this.type = type; this.detail = o && o.detail; } };
global.MutationObserver = class { observe() {} };
global.localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
global.matchMedia = () => ({ matches: false });
global.history = { replaceState(_, __, h) { global.location.hash = h; } };
global.scrollTo = () => {};
global.location = { hash: "#cmp" };
global.fetch = () => Promise.reject(new Error("offline"));
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
for (const f of ["i18n.js", "common.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
vm.runInThisContext(`
  const shown = () => sections.filter(s => !s.classList.contains("hidden")).map(s => s.id);
  const onNav = () => navBtns.filter(b => b.classList.contains("on")).map(b => b.dataset.tab);
  const out = {};
  initTabs();                                   // 旧网址 #cmp 照常打开多图对比
  out.oldHash = [shown(), onNav(), crumb.textContent];
  goPage("sweep"); out.sweep = [shown(), onNav()];
  goPage("data");
  out.click = [2, 3, 4].map(i => { navBtns[i].onclick(); return [shown(), onNav(), location.hash, crumb.textContent]; });
  location.hash = "#arl"; initTabs(); out.arl = shown();
  console.log(JSON.stringify(out));
`);
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class ArlPagesTests(unittest.TestCase):
    def test_each_page_has_its_own_entry_and_old_links_work(self):
        out = subprocess.run(["node", "-e", ARL_NAV_HARNESS, str(STATIC)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(r["oldHash"][0], ["tab-cmp"])
        self.assertEqual(r["oldHash"][1], ["cmp"])                 # 侧栏亮的就是这一页自己
        self.assertEqual(r["oldHash"][2], "多图对比与故障定位")
        self.assertEqual(r["sweep"], [["tab-sweep"], ["sweep"]])
        self.assertEqual(r["click"], [[["tab-sim"], ["sim"], "#sim", "单条路径与 ARL"],
                                      [["tab-sweep"], ["sweep"], "#sweep", "校准与偏移扫描"],
                                      [["tab-cmp"], ["cmp"], "#cmp", "多图对比与故障定位"]])
        self.assertEqual(r["arl"], ["tab-sim"])

    def test_sidebar_has_three_entries_and_no_tab_strip(self):
        html = (STATIC / "index.html").read_text("utf-8")
        nav = html[html.index('id="mainNav"'):html.index("</nav>")]
        self.assertNotIn("ARL 实验", nav)
        titles = (STATIC / "common.js").read_text("utf-8")
        help_js = (STATIC / "help.js").read_text("utf-8")
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for p, zh, en in (("sim", "单条路径与 ARL", "Single path & ARL"), ("sweep", "校准与偏移扫描", "Calibration & shift sweep"),
                          ("cmp", "多图对比与故障定位", "Multi-chart comparison & fault localization")):
            self.assertRegex(nav, rf'<button data-tab="{p}">.*?</span>{zh}</button>')       # 菜单、页标题、顶栏同一个名字
            sec = html[html.index(f'id="tab-{p}"'):]
            head = sec[:sec.index("</div>")]
            self.assertIn(f"<h1>{zh}</h1>", head)
            self.assertIn("三个仿真页共用", head)
            self.assertIn(f'{p}: "{zh}"', titles)
            self.assertIn(f'{p}: "{en}"', help_js)
            self.assertIn(f'"{zh}": "{en}"', i18n)
        for f in ("help.js", "plates.css", "console.css"):
            self.assertNotIn("arltabs", (STATIC / f).read_text("utf-8"), f)


# ====================================================================== 功能缺口 8b：AI 对话记录存本机（可关、可清空）
class AiHistoryTests(unittest.TestCase):
    KEY = "sk-ant-SECRETKEY1234567890"

    def setUp(self):
        from spc_lab.studio import ai_history as H, assistant as A
        self.A, self.H = A, H
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k not in ("SPC_LAB_MULTIUSER", "SPC_LAB_DEMO")}
        env["SPC_LAB_HOME"] = self.tmp.name
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.kr = mock.patch.object(A, "_keyring", lambda: None)
        self.kr.start()
        A.SETTINGS.__init__()
        A.CONV.__init__()
        self.bodies = []
        self.orig = A._transport
        A._transport = lambda url, headers, body, timeout: self.bodies.append(json.loads(json.dumps(body))) or {
            "content": [{"type": "text", "text": f"回答{len(self.bodies)}"}], "stop_reason": "end_turn"}
        A.SETTINGS.update({"provider": "anthropic", "model": "m", "api_key": self.KEY})

    def tearDown(self):
        self.A._transport = self.orig
        self.kr.stop()
        self.env.stop()
        self.tmp.cleanup()
        self.A.SETTINGS.__init__()
        self.A.CONV.__init__()

    def restart(self):
        """模拟关掉控制台再打开：内存里的对话没了，密钥重新填（没“记住”）。"""
        self.A.CONV.__init__()
        self.A.SETTINGS.__init__()
        self.A.SETTINGS.update({"provider": "anthropic", "model": "m", "api_key": self.KEY})

    def test_saved_locally_and_resumed_after_restart(self):
        A, H = self.A, self.H
        r = A.chat({"message": "第一问", "context": {"page_title": "质量控制图"}})
        self.assertTrue(r["saved"])
        A.chat({"message": "第二问"})
        f = Path(self.tmp.name) / "ai_history.json"
        self.assertTrue(f.exists())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        text = f.read_text("utf-8")
        self.assertNotIn(self.KEY, text)                       # 密钥不进记录
        self.restart()
        cur = H.history_api({"action": "current"})
        self.assertTrue(cur["resumable"])
        self.assertEqual([t["q"] for t in cur["turns"]], ["第一问", "第二问"])
        self.assertEqual(cur["turns"][0]["page"], "质量控制图")
        self.assertEqual(cur["turns"][1]["reply"], "回答2")
        self.assertEqual(A.status()["history"], 4)
        A.chat({"message": "第三问"})                          # 接着问：模型能看到前两问
        sent = [m["content"] for m in self.bodies[-1]["messages"] if m["role"] == "user"]
        self.assertEqual(sent[:2], ["第一问" + sent[0][3:], "第二问"])
        self.assertIn("第三问", sent[2])

    def test_new_chat_archives_and_past_can_be_viewed_or_deleted(self):
        A, H = self.A, self.H
        A.chat({"message": "旧问题"})
        A.reset({})
        st = H.history_api({"action": "status"})
        self.assertEqual(st["current_turns"], 0)
        self.assertEqual(len(st["past"]), 1)
        pid = st["past"][0]["id"]
        self.assertEqual(st["past"][0]["title"], "旧问题")
        got = H.history_api({"action": "get", "id": pid})
        self.assertEqual(got["turns"][0]["reply"], "回答1")
        self.restart()
        self.assertEqual(A.status()["history"], 0)             # 新对话不会接回旧的
        self.assertEqual(H.history_api({"action": "delete", "id": pid})["past"], [])
        with self.assertRaises(A.InputError):
            H.history_api({"action": "get", "id": pid})

    def test_clear_needs_confirm_and_resets_conversation(self):
        A, H = self.A, self.H
        A.chat({"message": "要清掉的"})
        A.reset({})
        A.chat({"message": "现在这段"})
        with self.assertRaises(A.InputError):
            H.history_api({"action": "clear"})
        st = H.history_api({"action": "clear", "confirm": True})
        self.assertEqual((st["current_turns"], st["past"]), (0, []))
        self.assertEqual(A.CONV.messages, [])
        self.assertTrue(st["enabled"])
        self.assertNotIn("要清掉的", (Path(self.tmp.name) / "ai_history.json").read_text("utf-8"))

    def test_turn_off_deletes_and_stops_saving(self):
        A, H = self.A, self.H
        A.chat({"message": "私密问题"})
        with self.assertRaises(A.InputError):
            H.history_api({"action": "set", "enabled": False})
        st = H.history_api({"action": "set", "enabled": False, "confirm": True})
        self.assertFalse(st["enabled"])
        A.chat({"message": "又一个私密问题"})
        text = (Path(self.tmp.name) / "ai_history.json").read_text("utf-8")
        self.assertNotIn("私密问题", text)
        self.assertEqual(json.loads(text)["enabled"], False)
        self.restart()
        self.assertEqual(A.status()["history"], 0)
        self.assertEqual(H.history_api({"action": "current"})["turns"], [])
        H.history_api({"action": "set", "enabled": True})
        A.chat({"message": "第四问"})
        self.assertEqual([t["q"] for t in H.history_api({"action": "current"})["turns"]], ["第四问"])

    def test_demo_writes_nothing_and_errors_do_not_break_chat(self):
        A, H = self.A, self.H
        with mock.patch.object(H.securestore, "write_text", side_effect=OSError("disk full")):
            r = A.chat({"message": "磁盘满了"})
        self.assertEqual((r["reply"], r["saved"]), ("回答1", False))
        with mock.patch.object(H.demo, "enabled", lambda: True):
            self.assertFalse(H.record_turn(A.CONV, "q", "", "a", None, []))
            self.assertFalse(H.history_api({"action": "status"})["enabled"])
        self.assertFalse((Path(self.tmp.name) / "ai_history.json").exists())

    def test_big_history_is_trimmed_and_file_is_personal_data(self):
        from spc_lab.studio import securestore
        self.assertIn("ai_history.json", securestore.SENSITIVE)
        H = self.H
        with mock.patch.object(H, "MAX_FILE_BYTES", 20000):
            for i in range(12):
                self.A.chat({"message": f"问题{i} " + "x" * 3000})
            self.assertLessEqual((Path(self.tmp.name) / "ai_history.json").stat().st_size, 20000 + 4000)
        self.assertGreater(H.history_api({"action": "status"})["current_turns"], 0)

    def test_page_has_switch_and_clear(self):
        html = (STATIC / "index.html").read_text("utf-8")
        for need in ('id="aiKeepHistory"', 'id="aiClearHistory"', 'id="aiPastList"', 'id="aiPastView"'):
            self.assertIn(need, html)
        js = (STATIC / "assistant.js").read_text("utf-8")
        self.assertIn('post("/api/ai/history", { action: "current" })', js)
        self.assertIn('{ action: "clear", confirm: true }', js)
        from spc_lab.studio import server
        self.assertIn("/api/ai/history", server.ROUTES)


# ====================================================================== 第 9 项：其余中 / 轻级问题
def _plugin_zip(files):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


PLUG_INIT = """
from spc_lab.charts.univariate import Shewhart

class RcSecChart(Shewhart):
    key = "rc_sec_chart"
    title = "测试插件图"

CHARTS = [RcSecChart]
"""


class PluginTests(unittest.TestCase):
    def setUp(self):
        from spc_lab.studio import local_plugins as lp, plugin_guard as pg
        self.lp, self.pg = lp, pg
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "plugins"
        self.dir.mkdir()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_PLUGINS_DIR": str(self.dir)})
        self.env.start()
        lp.reset_for_tests()

    def tearDown(self):
        self.lp.reset_for_tests()
        self.env.stop()
        self.tmp.cleanup()

    def b64(self, raw):
        return base64.b64encode(raw).decode()

    def test_L1_zip_bomb_rejected_before_unpacking(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("p/__init__.py", "CHARTS=[]\n")
            with z.open("p/big.bin", "w") as f:
                for _ in range(40):
                    f.write(b"\0" * (1 << 20))             # 40 MB 的零：压缩后不到 50 KB
        raw = buf.getvalue()
        t = time.time()
        with self.assertRaises(Exception) as cm:
            self.pg.inspect_api({"filename": "p.zip", "data": self.b64(raw)})
        self.assertIn("压缩比", str(cm.exception))
        with self.assertRaises(Exception) as cm:
            self.pg.import_api({"filename": "p.zip", "data": self.b64(raw), "confirm": True})
        self.assertIn("压缩比", str(cm.exception))
        self.assertLess(time.time() - t, 2.0)                # 不先整包解压
        self.assertEqual([p.name for p in self.dir.iterdir() if p.is_dir()], [])

    def test_L1_lying_header_cannot_write_past_limit(self):
        import io
        import zipfile
        with mock.patch.object(self.lp, "MAX_ZIP_BYTES", 1000):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                z.writestr("p/__init__.py", "x" * 3000)
            dest = Path(self.tmp.name) / "out"
            dest.mkdir()
            with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf, self.assertRaises(ValueError):
                self.lp.safe_extract(zf, dest)

    def test_L2_same_name_not_overwritten_is_not_reported_imported(self):
        raw = _plugin_zip({"rcsec/__init__.py": PLUG_INIT})
        r = self.pg.import_api({"filename": "rcsec.zip", "data": self.b64(raw), "confirm": True})
        self.assertEqual(r["imported"], "rcsec")
        raw2 = _plugin_zip({"rcsec/__init__.py": PLUG_INIT + "\n# 新版本\n"})
        r = self.pg.import_api({"filename": "rcsec.zip", "data": self.b64(raw2), "confirm": True})
        self.assertIsNone(r["imported"])
        self.assertEqual(r["exists"], "rcsec")
        self.assertIn("没有覆盖", r["message"])
        self.assertNotIn("新版本", (self.dir / "rcsec" / "__init__.py").read_text("utf-8"))
        r = self.pg.import_api({"filename": "rcsec.zip", "data": self.b64(raw2), "confirm": True, "replace": True})
        self.assertEqual(r["imported"], "rcsec")
        js = (STATIC / "method.js").read_text("utf-8")
        self.assertIn("if (!r.imported) { msg.textContent = r.message", js)

    def test_L11_new_or_changed_plugins_wait_for_confirmation(self):
        lp = self.lp
        old = self.dir / "mine"
        old.mkdir()
        (old / "__init__.py").write_text(PLUG_INIT, "utf-8")
        st = lp.load_once()                                  # 第一次用这个版本：已有插件照常运行
        self.assertEqual(st["keys"], ["rc_sec_chart"])
        self.assertEqual(st["pending"], [])
        # 别的程序悄悄放进来一个插件、又改了原来的插件
        sneaky = self.dir / "sneaky"
        sneaky.mkdir()
        flag = Path(self.tmp.name) / "ran.txt"
        (sneaky / "__init__.py").write_text(f"open({str(flag)!r}, 'w').write('x')\nCHARTS = []\n", "utf-8")
        (old / "__init__.py").write_text(PLUG_INIT + "\n# 改过\n", "utf-8")
        lp.reset_for_tests()                                 # 相当于重启控制台
        st = lp.load_once()
        self.assertFalse(flag.exists())                      # 没有运行
        self.assertEqual(st["keys"], [])
        self.assertEqual({p["name"]: p["reason"] for p in st["pending"]}, {"mine": "changed", "sneaky": "new"})
        self.assertIn("重新读取插件", st["pending_message"])
        st = self.pg.reload_api({"confirm": True})           # 用户确认
        self.assertTrue(flag.exists())
        self.assertEqual(st["pending"], [])
        lp.reset_for_tests()
        self.assertEqual(lp.load_once()["pending"], [])      # 确认过的下次照常运行
        js = (STATIC / "method.js").read_text("utf-8")
        self.assertIn("r.pending_message", js)


class ServerHeaderTests(unittest.TestCase):
    def test_L4_content_type_exact(self):
        from spc_lab.studio import auth
        for ok in ("application/json", "application/json; charset=utf-8", "Application/JSON ;charset=UTF-8"):
            self.assertTrue(auth.is_json_type(ok), ok)
        for bad in ("application/jsonx", "application/json-patch+json", "text/plain", "", None, "application/x-json"):
            self.assertFalse(auth.is_json_type(bad), bad)

    def test_L3_L4_live_server(self):
        import http.client
        import threading
        from spc_lab.studio import server
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) if hasattr(server, "ThreadingHTTPServer") else None
        if httpd is None:
            from http.server import ThreadingHTTPServer
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            def req(method, path, headers=None, body=None):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                h = {"Host": f"127.0.0.1:{port}"}
                h.update(headers or {})
                c.request(method, path, body, h)
                r = c.getresponse()
                return r.status, dict(r.getheaders()), r.read()
            s, h, d = req("OPTIONS", "/")
            self.assertIn(s, (405, 501))                     # 不支持的请求方式（接口组改成 405 + Allow 头）
            self.assertIn("frame-ancestors 'none'", h.get("Content-Security-Policy", ""))
            self.assertEqual(h.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(h.get("Cache-Control"), "no-store")
            self.assertIn("不支持这种请求方式", d.decode("utf-8"))
            self.assertNotIn("Python", h.get("Server", ""))
            s, h, d = req("POST", "/api/ai/history", {"Content-Type": "application/jsonx"}, "{}")
            self.assertEqual(s, 415)                         # 不当 JSON 处理
            s, h, d = req("POST", "/api/ai/history", {"Content-Type": "application/json; charset=utf-8"}, '{"action": "status"}')
            self.assertEqual(s, 200)
        finally:
            httpd.shutdown()
            httpd.server_close()


class PackagingRestTests(unittest.TestCase):
    def test_L9_unused_subpackages_not_bundled(self):
        spec = (REPO / "desktop" / "pyinstaller.spec").read_text("utf-8")
        self.assertIn('UNUSED_IN_APP = ("spc_lab.orchestrator", "spc_lab.llm", "spc_lab.sandbox.run")', spec)
        self.assertIn("excludes=[*UNUSED_IN_APP", spec)
        self.assertNotIn("models.example.json", spec)
        # 控制台自己的代码不 import 这些包，排除以后照常能用
        bad = []
        for f in (ROOT / "spc_lab").rglob("*.py"):
            rel = f.relative_to(ROOT / "spc_lab").parts
            if rel[0] in ("orchestrator", "llm") or rel[-1] == "run.py" and rel[0] == "sandbox":
                continue
            t = f.read_text("utf-8")
            if re.search(r"(from|import)\s+(spc_lab\.|\.\.?)(orchestrator|llm)\b|sandbox\.run\b|from \.run import", t):
                bad.append(str(f))
        self.assertEqual(bad, [])

    def test_M6_no_quarantine_removal_advice(self):
        for f in (REPO / "desktop" / "build_installer.py", REPO / "desktop" / "README.md", REPO / "README.md"):
            self.assertNotIn("xattr", f.read_text("utf-8"), f)

    def test_L12_unchecked_download_is_said(self):
        src = (ROOT / "spc_lab" / "studio" / "samples.py").read_text("utf-8")
        self.assertIn("没有事先记录的校验值（SHA-256）", src)

    def test_L8_download_script_uses_console_cert_rules(self):
        sys.path.insert(0, str(REPO / "datasets"))
        try:
            import importlib
            dl = importlib.import_module("download")
        finally:
            sys.path.remove(str(REPO / "datasets"))
        from spc_lab.studio import netsafe
        with mock.patch.object(netsafe, "urlopen", side_effect=RuntimeError("用了 netsafe")):
            with tempfile.TemporaryDirectory() as d, self.assertRaises(RuntimeError) as cm:
                dl.fetch("https://example.invalid/x.csv", os.path.join(d, "x.csv"), 100)
        self.assertIn("netsafe", str(cm.exception))


@unittest.skipUnless(HAVE_NODE, "需要 node")
class L10SvgIdTests(unittest.TestCase):
    def test_svg_ids_do_not_clobber_page_elements(self):
        r = run_node(r"""
const page = { aiSend: true, swRun: true };
mdoc.getElementById = id => page[id] ? { id } : null;
const box = mdoc.createElement("div");
SafeHTML.setSvg(box, '<svg><defs><marker id="aiSend"><path d="M0 0"/></marker><linearGradient id="g1"/></defs>' +
  '<style>#aiSend{fill:red}</style><path marker-end="url(#aiSend)" fill="url(#g1)"/><use href="#aiSend"/></svg>');
console.log(JSON.stringify({ html: outer(box), str: SafeHTML.svgString('<svg><g id="aiSend"/></svg>') }));
""")
        h = r["html"]
        self.assertNotIn('id="aiSend"', h)
        m = re.search(r'id="(svg\d+-aiSend)"', h)
        self.assertTrue(m, h)
        new = m.group(1)
        self.assertIn(f"url(#{new})", h)
        self.assertIn(f'href="#{new}"', h)
        self.assertIn(f"#{new}{{fill:red}}", h)
        self.assertIn('id="g1"', h)                           # 不重名的 id 不动
        self.assertIn("url(#g1)", h)
        self.assertIn('id="aiSend"', r["str"])               # 只改放进页面的那份；导出的 SVG 文字不变
