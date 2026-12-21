"""桌面版的保存、下载和预览（用户 2026-12-21 实测：导出项目直接显示乱码 JSON 却提示“已保存”、
CSV 导出直接显示文本、论文 PDF 预览报“浏览器拦截了新窗口”）。

- 后端兜底 desktop_io：只在桌面程序里打开、文件名安全、不覆盖同名文件、在线演示关闭；
- 网页 common.js：saveFile 先走桌面桥，桥没接上时走本机服务器，浏览器里才交给浏览器下载；
  项目导出页只有真正写进文件才说“已保存”，并写明路径；预览在桌面里不再叫用户“允许弹窗”；
- desktop/app.py：窗口对象不作为公开属性交给网页（否则 pywebview 的桥可能接不上）。
"""
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_panels import FAKE_DOM, STATIC

from spc_lab.studio import desktop_io

HAVE_NODE = bool(shutil.which("node"))
DESKTOP = Path(__file__).resolve().parents[2] / "desktop"


class DesktopIOTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_DESKTOP": "1", "SPC_LAB_DOWNLOADS": self.tmp.name}, clear=False)
        self.env.start()
        os.environ.pop("SPC_LAB_DEMO", None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _save(self, name, data):
        return desktop_io.save({"filename": name, "data_b64": base64.b64encode(data).decode()})

    def test_saves_utf8_json_exactly(self):
        payload = json.dumps({"名称": "测试A", "μ": 0.5}, ensure_ascii=False).encode("utf-8")
        r = self._save("SPC项目_2026.spcproj.json", payload)
        self.assertTrue(r["ok"])
        p = Path(r["path"])
        self.assertEqual(p.parent, Path(self.tmp.name))
        self.assertEqual(p.read_bytes(), payload)   # 字节原样写入，中文不会变成乱码
        self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["名称"], "测试A")

    def test_never_overwrites_existing_files(self):
        first = self._save("data.csv", b"a\n1\n")
        second = self._save("data.csv", b"a\n2\n")
        third = self._save("proj.spcproj.json", b"{}")
        fourth = self._save("proj.spcproj.json", b"{}")
        self.assertNotEqual(first["path"], second["path"])
        self.assertTrue(second["path"].endswith("data (1).csv"))
        self.assertTrue(fourth["path"].endswith("proj (1).spcproj.json"))
        self.assertEqual(Path(first["path"]).read_bytes(), b"a\n1\n")   # 原文件没被覆盖
        self.assertFalse(any(n.startswith(".spc-save-") for n in os.listdir(self.tmp.name)))   # 不留临时文件
        self.assertTrue(third["ok"])

    def test_filename_is_reduced_to_last_part(self):
        r = self._save("../../etc/evil.csv", b"x")
        self.assertEqual(Path(r["path"]).parent, Path(self.tmp.name))
        self.assertEqual(Path(r["path"]).name, "evil.csv")
        r = self._save("..\\..\\x.json", b"{}")
        self.assertEqual(Path(r["path"]).name, "x.json")

    def test_rejects_executable_or_unknown_types(self):
        for bad in ("run.command", "a.sh", "x.app", "tool.exe", "noext", ".hidden"):
            with self.assertRaises(desktop_io.DesktopIOError, msg=bad):
                self._save(bad, b"x")
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_rejects_bad_base64(self):
        with self.assertRaises(desktop_io.DesktopIOError):
            desktop_io.save({"filename": "a.csv", "data_b64": "@@@not-base64@@@"})

    def test_disabled_outside_desktop_and_in_demo(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_DESKTOP": ""}):
            self.assertFalse(desktop_io.status()["desktop"])
            with self.assertRaises(desktop_io.DesktopIOError):
                self._save("a.csv", b"x")
        with mock.patch.dict(os.environ, {"SPC_LAB_DEMO": "1"}):
            self.assertFalse(desktop_io.status()["desktop"])
            with self.assertRaises(desktop_io.DesktopIOError):
                desktop_io.open_html({"html": "<p>x</p>"})
        self.assertTrue(desktop_io.status()["desktop"])
        self.assertEqual(desktop_io.status()["downloads"], self.tmp.name)

    def test_open_html_writes_temp_file_and_opens_browser(self):
        with mock.patch.object(desktop_io.webbrowser, "open", return_value=True) as op:
            r = desktop_io.open_html({"html": "<html><body>论文预览 μ σ</body></html>", "filename": "../paper_preview.html"})
        self.assertTrue(r["ok"])
        f = Path(r["path"])
        self.assertEqual(f.name, "paper_preview.html")
        self.assertIn("论文预览", f.read_text(encoding="utf-8"))
        op.assert_called_once()
        self.assertTrue(op.call_args[0][0].startswith("file://"))
        shutil.rmtree(f.parent, ignore_errors=True)
        with mock.patch.object(desktop_io.webbrowser, "open", return_value=False):
            r = desktop_io.open_html({"html": "<p>x</p>"})
        self.assertFalse(r["ok"])
        self.assertIn("浏览器", r["error"])
        shutil.rmtree(Path(r["path"]).parent, ignore_errors=True)

    def test_routes_registered_with_body_limits(self):
        from spc_lab.studio import server
        self.assertIs(server.ROUTES["/api/desktop/save"], desktop_io.save)
        self.assertIs(server.ROUTES["/api/desktop/open_html"], desktop_io.open_html)
        self.assertIn("/api/desktop/status", server.GET_ROUTES)
        self.assertGreaterEqual(server.BIG_BODY["/api/desktop/save"], 130 * 1024 * 1024)


class WindowApiTests(unittest.TestCase):
    def test_window_object_is_not_public(self):
        src = (DESKTOP / "app.py").read_text(encoding="utf-8")
        cls = src[src.index("class WindowApi"):src.index("def open_window")]
        self.assertNotRegex(cls, r"self\.window\b")       # 公开属性会被 pywebview 交给网页，桥可能接不上
        self.assertIn("self._window", cls)
        self.assertIn("api._window = window", src)
        self.assertIn('os.environ["SPC_LAB_DESKTOP"] = "1"', src)


PRE = r"""
global.btoa = s => Buffer.from(s, "binary").toString("base64");
class FakeBlob { constructor(parts, o) { this.parts = parts; this.type = (o && o.type) || "";
    this._b = Buffer.concat(parts.map(p => p instanceof FakeBlob ? p._b : Buffer.from(String(p), "utf8"))); }
  arrayBuffer() { return Promise.resolve(this._b.buffer.slice(this._b.byteOffset, this._b.byteOffset + this._b.length)); } get size() { return this._b.length; } }
global.Blob = FakeBlob;
const blobs = {}; let nb = 0;
global.URL = { createObjectURL: b => { const u = "blob:x/" + (++nb); blobs[u] = b; return u; }, revokeObjectURL: () => {} };
const clicks = [];
global.HTMLAnchorElement = function () {};
HTMLAnchorElement.prototype.click = function () { clicks.push({ href: this.href, download: this.getAttribute("download") }); };
"""

PRELUDE = r"""
global.LANG = "zh"; global.tr = s => s; global.alert = () => { throw new Error("不应弹 alert"); };
Element.prototype.click = HTMLAnchorElement.prototype.click;   // 假 DOM 里的 <a> 也走 common.js 装的下载拦截
const posts = [];
let serverDesktop = false, saveReply = null;
global.fetch = (url, opt) => {
  if (url === "/api/desktop/status") return Promise.resolve({ ok: true, json: () => Promise.resolve({ desktop: serverDesktop, downloads: "/Users/u/Downloads" }) });
  if (String(url).startsWith("blob:")) return Promise.resolve({ blob: () => Promise.resolve(blobs[url]) });
  const body = opt && opt.body ? JSON.parse(opt.body) : {}; posts.push([url, body]);
  let r = { error: "离线测试" }, st = 500;
  if (url === "/api/desktop/save") { r = saveReply || { ok: true, path: "/Users/u/Downloads/" + body.filename, mode: "desktop-server" }; st = r.error ? 400 : 200; }
  if (url === "/api/desktop/open_html") { r = { ok: true, path: "/tmp/x.html" }; st = 200; }
  if (url === "/api/project/export") { r = { datasets: [{ id: "a" }, { id: "b" }] }; st = 200; }
  return Promise.resolve({ ok: st < 400, status: st, json: () => Promise.resolve(r) });
};
window.addEventListener = window.addEventListener || (() => {});
const realGet = document.getElementById.bind(document);
const loadLoose = (files) => { document.getElementById = (id) => realGet(id) || new Element("div");
  try { for (const f of files) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f }); } finally { document.getElementById = realGet; } };
loadLoose(["report.js"]);
const reset = async () => { await tick(); DESKTOP.checked = false; DESKTOP.shell = false; delete window.pywebview; clicks.length = 0; posts.length = 0; saveReply = null; };
const notice = () => { const b = document.getElementById("saveNotice"); return b ? b.textContent : ""; };
"""


def run_js(scenario):
    src = "process.argv.splice(1, 1);\n" + PRE + FAKE_DOM + PRELUDE + "(async () => {\n" + scenario + "\n})().catch(e => { console.log('ERR ' + e.stack); process.exit(1); });"
    out = subprocess.run(["node", "-", str(STATIC)], input=src, capture_output=True, text=True, timeout=90)
    if out.returncode != 0:
        raise AssertionError(out.stdout + out.stderr)
    lines = [l for l in out.stdout.splitlines() if l.startswith("{")]
    return json.loads(lines[-1]) if lines else {}


@unittest.skipUnless(HAVE_NODE, "需要 node")
class SaveFileUiTests(unittest.TestCase):
    def test_browser_mode_uses_browser_download_with_utf8(self):
        r = run_js("""
await reset(); serverDesktop = false;
const r = await saveFile(new Blob(['{"名称":"测试"}'], { type: "application/json" }), "p.spcproj.json");
console.log(JSON.stringify({ r, clicks, posts: posts.length, type: blobs[clicks[0].href].type, notice: notice() }));
""")
        self.assertTrue(r["r"]["ok"])
        self.assertEqual(r["r"]["mode"], "browser")
        self.assertEqual(r["clicks"][0]["download"], "p.spcproj.json")
        self.assertEqual(r["type"], "application/json;charset=utf-8")   # 浏览器打开时按 UTF-8 解码
        self.assertEqual(r["posts"], 0)
        self.assertIn("已交给浏览器下载", r["notice"])

    def test_desktop_without_bridge_saves_through_server(self):
        # 用户遇到的情况：桌面窗口里桥没接上。以前会把 JSON 直接显示在窗口里；现在由服务器存进“下载”文件夹
        r = run_js("""
await reset(); serverDesktop = true;
const r = await saveFile(new Blob(['{"名称":"测试"}'], { type: "application/json" }), "p.spcproj.json");
const sent = posts.find(p => p[0] === "/api/desktop/save")[1];
console.log(JSON.stringify({ r, clicks: clicks.length, name: sent.filename, data: Buffer.from(sent.data_b64, "base64").toString("utf8"), notice: notice() }));
""")
        self.assertTrue(r["r"]["ok"])
        self.assertEqual(r["r"]["mode"], "desktop-server")
        self.assertEqual(r["clicks"], 0)                     # 没有把文件交给 WebKit 去显示
        self.assertEqual(r["data"], '{"名称":"测试"}')        # 中文字节原样到达服务器
        self.assertIn("已保存到：/Users/u/Downloads/p.spcproj.json", r["notice"])

    def test_desktop_bridge_dialog_cancel_and_error_fallback(self):
        r = run_js("""
await reset(); serverDesktop = true;
const calls = [];
window.pywebview = { api: { save_file: (n, b) => { calls.push(n); return Promise.resolve({ ok: true, path: "/Users/u/Desktop/" + n }); } } };
const a = await saveFile(new Blob(["x,y\\n1,2"], { type: "text/csv" }), "d.csv");
window.pywebview.api.save_file = () => Promise.resolve({ ok: false, cancelled: true });
const b = await saveFile(new Blob(["x"], { type: "text/csv" }), "d.csv");
const nb = notice();
window.pywebview.api.save_file = () => Promise.resolve({ ok: false, error: "对话框打不开" });
const c = await saveFile(new Blob(["x"], { type: "text/csv" }), "d.csv");
console.log(JSON.stringify({ a, b, c, calls, nb, posts: posts.map(p => p[0]) }));
""")
        self.assertEqual(r["a"]["mode"], "dialog")
        self.assertEqual(r["a"]["path"], "/Users/u/Desktop/d.csv")
        self.assertTrue(r["b"]["cancelled"])
        self.assertIn("已取消保存", r["nb"])
        self.assertEqual(r["c"]["mode"], "desktop-server")   # 对话框出错时改由服务器保存
        self.assertEqual(r["posts"], ["/api/desktop/save"])

    def test_bridge_that_becomes_ready_later_is_used(self):
        r = run_js("""
await reset(); serverDesktop = true;
window.pywebview = {};   // 窗口刚打开：pywebview 对象在，但 api 还没接上
setTimeout(() => { window.pywebview.api = { save_file: (n) => Promise.resolve({ ok: true, path: "/picked/" + n }) }; }, 100);
const r = await saveFile(new Blob(["x"], { type: "text/plain" }), "a.txt");
console.log(JSON.stringify({ r, posts: posts.length }));
""")
        self.assertEqual(r["r"]["mode"], "dialog")
        self.assertEqual(r["posts"], 0)

    def test_anchor_downloads_are_intercepted_in_desktop(self):
        # 数据集“导出 CSV”等约 38 处直接用 <a download> 的地方：桌面里都改走 saveFile
        r = run_js("""
await reset(); serverDesktop = true; await desktopStatus();
const a = el("a", { href: URL.createObjectURL(new Blob(["\\ufeff名称,x\\n测试,1"], { type: "text/csv" })), download: "B.csv" });
a.click();
await tick(); await tick(); await tick();
console.log(JSON.stringify({ clicks: clicks.length, posts: posts.map(p => [p[0], p[1].filename]), notice: notice() }));
""")
        self.assertEqual(r["clicks"], 0)
        self.assertEqual(r["posts"], [["/api/desktop/save", "B.csv"]])
        self.assertIn("已保存到", r["notice"])

    def test_save_error_is_reported_not_hidden(self):
        r = run_js("""
await reset(); serverDesktop = true;
saveReply = { error: "不能保存这种类型的文件（.exe）" };
const r = await saveFile(new Blob(["x"]), "a.exe");
console.log(JSON.stringify({ r, notice: notice(), cls: document.getElementById("saveNotice").className }));
""")
        self.assertFalse(r["r"]["ok"])
        self.assertIn("文件没有存成", r["notice"])
        self.assertIn("err", r["cls"])

    def _project_page(self):
        return """
const sec = el("section", { class: "tab", id: "tab-report" }); document.body.append(sec);
sec.append(el("button", { id: "projSave" }, "保存项目文件"), el("div", { id: "projMsg", class: "msg" }));
"""

    def test_project_save_message_only_says_saved_with_real_path(self):
        r = run_js(self._project_page() + """
await reset(); serverDesktop = true;
await projectSave();
const ok = $("projMsg").textContent, okCls = $("projMsg").className;
window.pywebview = { api: { save_file: () => Promise.resolve({ ok: false, cancelled: true }) } };
await projectSave();
const cancel = $("projMsg").textContent;
delete window.pywebview; saveReply = { error: "磁盘已满" };
await projectSave();
const bad = $("projMsg").textContent, badCls = $("projMsg").className;
console.log(JSON.stringify({ ok, okCls, cancel, bad, badCls }));
""")
        self.assertRegex(r["ok"], r"已保存项目到：/Users/u/Downloads/SPC项目_.*\.spcproj\.json")
        self.assertIn("2 份数据集", r["ok"])
        self.assertIn("ok", r["okCls"])
        self.assertIn("已取消保存", r["cancel"])
        self.assertNotIn("已保存项目", r["cancel"])
        self.assertIn("项目文件没有存成", r["bad"])
        self.assertIn("磁盘已满", r["bad"])
        self.assertIn("err", r["badCls"])

    def test_preview_in_desktop_never_asks_to_allow_popups(self):
        r = run_js("""
await reset(); serverDesktop = true;
let opened = 0; window.open = () => { opened++; return null; };
const a = await openHtmlPage("<html><body>预览</body></html>", "paper_preview.html", { print: true });
const sent = posts.find(p => p[0] === "/api/desktop/open_html")[1];
window.pywebview = { api: { open_in_browser: () => Promise.resolve({ ok: true }) } };
const b = await openHtmlPage("<html><body>预览</body></html>", "report.html", { print: true });
await reset(); serverDesktop = false;
const c = await openHtmlPage("<html><body>x</body></html>", "r.html", {});
console.log(JSON.stringify({ a, b, c, opened, hasPrint: sent.html.includes("window.print") }));
""")
        self.assertTrue(r["a"]["ok"])
        self.assertEqual(r["a"]["mode"], "desktop-server")
        self.assertTrue(r["hasPrint"])
        self.assertEqual(r["b"]["mode"], "dialog")
        self.assertEqual(r["opened"], 1)            # 只有普通浏览器才会尝试 window.open
        self.assertTrue(r["c"]["blocked"])

    def test_inline_preview_runs_no_scripts(self):
        r = run_js("""
showInlinePreview("<html><body><script>alert(1)</script><p>正文</p></body></html>", "论文预览");
const fr = document.getElementById("inlinePreview").querySelector("iframe");
console.log(JSON.stringify({ sandbox: fr.getAttribute("sandbox"), doc: fr.srcdoc }));
""")
        self.assertEqual(r["sandbox"], "")
        self.assertNotIn("<script", r["doc"])
        self.assertIn("正文", r["doc"])

    def test_no_page_tells_desktop_users_to_allow_popups(self):
        for f in ("report.js", "paper.js"):
            src = (STATIC / f).read_text(encoding="utf-8")
            self.assertNotIn("请允许本页弹出窗口后再试", src, f)
            self.assertIn("openHtmlPage(", src, f)
            self.assertNotRegex(src, r"window\.open\(", f)   # 新窗口只在 common.js 的 openHtmlPage 里、且只在普通浏览器里尝试


if __name__ == "__main__":
    unittest.main()
