"""验收集成分支第三轮：Mac 安装包测试（安装包测试-mac.md 问题 1–4）和第二轮分拣里没修的 B 类的回归用例。"""
import importlib.util
import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fix2_js import HAVE_NODE, extract, run

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"


def _load_desktop():
    spec = importlib.util.spec_from_file_location("spc_desktop_app_int4", DESKTOP / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- Mac 问题 1：开网页服务时反查 127.0.0.1 的主机名（Mac 上要等 35 秒）
class ServerBindNoReverseLookup(unittest.TestCase):
    def _no_lookup(self):
        calls = []

        def boom(*a, **k):
            calls.append(a)
            raise AssertionError("不应反查主机名")
        return calls, boom

    def test_make_server_does_not_call_getfqdn(self):
        from spc_lab.studio import server
        calls, boom = self._no_lookup()
        with mock.patch.object(socket, "getfqdn", boom), mock.patch.object(socket, "gethostbyaddr", boom):
            httpd = server.make_server(0)
        try:
            self.assertEqual(calls, [])
            self.assertEqual(httpd.server_name, "127.0.0.1")
            self.assertEqual(httpd.server_port, httpd.server_address[1])
        finally:
            httpd.server_close()

    def test_desktop_start_server_does_not_call_getfqdn(self):
        app = _load_desktop()
        calls, boom = self._no_lookup()
        with mock.patch.object(socket, "getfqdn", boom), mock.patch.object(socket, "gethostbyaddr", boom):
            httpd, thread, url = app.start_server(port=0, load_samples=False)
            try:
                self.assertTrue(app.wait_until_ready(url, timeout=5))
                self.assertEqual(calls, [])
            finally:
                app.stop_server(httpd)
        thread.join(timeout=5)

    def test_desktop_local_checks_ignore_system_proxy(self):
        """桌面版探测本机控制台（127.0.0.1）不走系统代理：设了代理时也能马上认出、不去代理那边绕。"""
        app = _load_desktop()
        httpd, thread, url = app.start_server(port=0, load_samples=False)
        try:
            with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9",
                                              "no_proxy": "", "NO_PROXY": ""}):
                self.assertIsNotNone(app.console_build(url, timeout=2))
                self.assertTrue(app.wait_until_ready(url, timeout=3))
        finally:
            app.stop_server(httpd)
        thread.join(timeout=5)


# ---------------------------------------------------------------- Mac 问题 2：导入时自动保存后，“我的数据集”列表不刷新
_NOTICE_STUBS = r"""
const made = [];
function el(tag, attrs, ...kids) { const n = { tag, attrs: attrs || {}, kids, className: (attrs || {}).class || "",
  append(...k) { this.kids.push(...k); }, remove() {}, set innerHTML(v) { this.kids = []; } }; made.push(n); return n; }
const impMsg = { parentNode: { insertBefore() {} }, nextSibling: null };
const $ = (id) => (id === "impMsg" ? impMsg : null);
const dpT = s => s;
function dpSaveNoteStyle() {}
let refreshed = 0;
async function libRefresh() { refreshed++; }
async function saveToLibrary() { return { name: "x" }; }
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class ImportAutoSaveRefreshesLibrary(unittest.TestCase):
    def _run(self, lib):
        js = _NOTICE_STUBS + extract("data.js", "function dpImportNotice(") + \
            "dpImportNotice({ id: 'd1', name: 'n' }, " + lib + ");\nconsole.log(JSON.stringify({ refreshed }));"
        return run(js)["refreshed"]

    def test_auto_saved_reloads_list(self):
        self.assertEqual(self._run("{ saved: { id: 'L1', name: 'n' } }"), 1)

    def test_not_saved_does_not_reload(self):
        self.assertEqual(self._run("{}"), 0)


# ---------------------------------------------------------------- Mac 问题 3、4：Command-Q 退出不收尾；--stop 在确认框开着时关不掉、没确认框也要 16 秒
def _child_env(home):
    env = dict(os.environ, SPC_LAB_HOME=str(Path(home) / "lab"), HOME=str(home), SPC_LAB_NO_UPDATE_CHECK="1",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    env.pop("SPC_LAB_LAUNCH_TOKEN", None)
    env.pop("SPC_LAB_NO_LAUNCH_TOKEN", None)
    return env


def _run_child(code, home, timeout):
    import subprocess
    import sys
    import time
    script = Path(home) / "child.py"
    script.write_text("import sys\nsys.path.insert(0, %r)\n" % str(DESKTOP) + code, encoding="utf-8")
    t0 = time.monotonic()
    p = subprocess.Popen([sys.executable, str(script)], env=_child_env(home), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    return p, t0


class DesktopShutdownCleansUp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = os.environ.get("SPC_LAB_HOME")
        os.environ["SPC_LAB_HOME"] = self.tmp

    def tearDown(self):
        if self.old is None:
            os.environ.pop("SPC_LAB_HOME", None)
        else:
            os.environ["SPC_LAB_HOME"] = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_shutdown_removes_token_and_state_once(self):
        import logging
        app = _load_desktop()
        from spc_lab.studio import server
        records = []

        class H(logging.Handler):
            def emit(self, rec):
                records.append(rec.getMessage())
        h = H()
        app.log.addHandler(h)
        app.log.setLevel(logging.INFO)
        try:
            token = server.new_launch_token()
            httpd, thread, url = app.start_server(port=0, load_samples=False, launch_token=token)
            port = httpd.server_address[1]
            app.write_state(port)
            server.save_launch_token(port, token)
            self.assertTrue(app.state_file().exists())
            self.assertEqual(server.read_launch_token(port), token)
            sd = app.Shutdown(httpd, token)
            sd.run()
            sd.run()   # 第二次（例如系统退出通知和 finally 都调了）不报错、不重复写
            self.assertTrue(sd.done.is_set())
            self.assertFalse(app.state_file().exists())
            self.assertIsNone(server.read_launch_token(port))
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(sum(1 for m in records if m.startswith("---- 已退出")), 1)
        finally:
            app.log.removeHandler(h)

    def test_on_app_terminate_registers_observer(self):
        """Mac：注册 NSApplicationWillTerminateNotification 的观察者，通知来时调用收尾（用假的 AppKit / Foundation）。"""
        import sys
        import types
        app = _load_desktop()
        added = []

        class NSObject:
            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

        class Center:
            def addObserver_selector_name_object_(self, obs, sel, name, obj):
                added.append((obs, sel, name, obj))
        Foundation = types.SimpleNamespace(NSObject=NSObject,
                                           NSNotificationCenter=types.SimpleNamespace(defaultCenter=lambda: Center()))
        AppKit = types.SimpleNamespace(NSApplicationWillTerminateNotification="NSApplicationWillTerminateNotification")
        called = []
        with mock.patch.dict(sys.modules, {"AppKit": AppKit, "Foundation": Foundation}), \
                mock.patch.object(app.sys, "platform", "darwin"):
            self.assertTrue(app.on_app_terminate(lambda: called.append(1)))
        self.assertEqual(len(added), 1)
        obs, sel, name, _ = added[0]
        self.assertEqual(name, "NSApplicationWillTerminateNotification")
        getattr(obs, sel.decode().replace(":", "_"))(None)
        self.assertEqual(called, [1])

    def test_main_cleans_up_when_system_ends_process(self):
        """模拟 Command-Q：窗口组件直接结束进程（不经过 main 的 finally），系统先发“将要退出”的通知。"""
        home = Path(self.tmp) / "q1"
        home.mkdir()
        code = r"""
import os
import app
app.webview_available = lambda: True
def fake_open_window(url, stop=None):
    for fn in list(app._TERM_CALLBACKS):   # 系统发出 NSApplicationWillTerminateNotification
        fn()
    os._exit(0)                            # 然后 Cocoa 直接 exit()，finally 不运行
app.open_window = fake_open_window
app.main(["--new", "--port", "0"])
"""
        p, _ = _run_child(code, home, 60)
        out, _ = p.communicate(timeout=90)
        lab = home / "lab"
        self.assertEqual(p.returncode, 0, out)
        self.assertFalse((lab / "desktop.json").exists(), out)
        tokens = list((lab / "launch").glob("*.token")) if (lab / "launch").exists() else []
        self.assertEqual(tokens, [], out)
        self.assertIn("---- 已退出", (lab / "desktop.log").read_text(encoding="utf-8"))


@unittest.skipUnless(os.name == "posix", "只在 Mac / Linux 上用 SIGTERM")
class DesktopStopSignal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sigterm_while_main_thread_is_stuck(self):
        """主线程卡在界面循环里（例如“还有没保存的内容”确认框开着）时，--stop 也要在几秒内结束并收尾。"""
        import signal
        import time
        code = r"""
import os, signal, threading, time
import app
stop = threading.Event()
marker = os.path.join(os.environ["HOME"], "cleaned")
def cleanup(note=""):
    open(marker, "w").write("ok" + note)
done = threading.Event()
app.watch_stop_signals(stop, cleanup, done, grace=1.0)
signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})   # 主线程不处理信号，也不回到 Python（像在系统界面循环里）
print("ready", flush=True)
threading.Event().wait(30)
print("main resumed", flush=True)
"""
        p, _ = _run_child(code, self.tmp, 60)
        line = p.stdout.readline()
        self.assertEqual(line.strip(), "ready")
        t0 = time.monotonic()
        os.kill(p.pid, signal.SIGTERM)
        try:
            out, _ = p.communicate(timeout=15)
        except Exception:
            p.kill()
            p.communicate()
            raise AssertionError("SIGTERM 后 15 秒进程还在")
        took = time.monotonic() - t0
        self.assertLess(took, 6, out)
        self.assertNotIn("main resumed", out)
        self.assertTrue((Path(self.tmp) / "cleaned").exists(), out)

    def test_server_only_stop_is_quick_and_cleans_up(self):
        import signal
        import time
        home = Path(self.tmp)
        code = r"""
import app
app.main(["--server-only", "--port", "0", "--new"])
"""
        p, _ = _run_child(code, home, 60)
        lab = home / "lab"
        end = time.monotonic() + 60
        while time.monotonic() < end and not (lab / "desktop.json").exists():
            time.sleep(0.1)
        self.assertTrue((lab / "desktop.json").exists())
        t0 = time.monotonic()
        os.kill(p.pid, signal.SIGTERM)
        out, _ = p.communicate(timeout=20)
        self.assertLess(time.monotonic() - t0, 6, out)
        self.assertFalse((lab / "desktop.json").exists(), out)
        self.assertEqual(list((lab / "launch").glob("*.token")), [], out)
        self.assertIn("---- 已退出", (lab / "desktop.log").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- g1 F0082：控制图卡片选择器再打开时还留着上次的搜索词，点“全部”只列出和旧词匹配的 2 组
_PICK_DOM = r"""
function mkEl(tag, attrs) {
  const n = { tagName: tag.toUpperCase(), children: [], attrs: Object.assign({}, attrs || {}), dataset: {}, value: "", style: {}, listeners: {},
    textContent: "", parentNode: null, parentElement: null,
    classList: { set: new Set(), add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); }, contains(c) { return this.set.has(c); },
                 toggle(c, on) { if (on === undefined ? !this.set.has(c) : on) this.set.add(c); else this.set.delete(c); } },
    append(...k) { k.forEach(x => { if (typeof x === "object") { x.parentNode = this; x.parentElement = this; this.children.push(x); } else this.textContent += x; }); },
    set innerHTML(v) { this.children = []; this.textContent = ""; },
    get innerHTML() { return ""; },
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
    dispatchEvent(e) { (this.listeners[e.type] || []).forEach(f => f(e)); },
    insertBefore(x) { this.append(x); }, contains() { return true; }, focus() {},
    querySelectorAll(s) { const out = []; const walk = n => n.children.forEach(c => { if (c.tagName === s.toUpperCase() || (s[0] === "." && c.classList.contains(s.slice(1)))) out.push(c); walk(c); }); walk(this); return out; },
    querySelector(s) { return this.querySelectorAll(s)[0] || null; },
  };
  (String((attrs || {}).class || "")).split(/\s+/).filter(Boolean).forEach(c => n.classList.add(c));
  Object.defineProperty(n, "className", { set(v) { n.classList.set = new Set(String(v).split(/\s+/).filter(Boolean)); }, get() { return [...n.classList.set].join(" "); } });
  return n;
}
function el(tag, attrs, ...kids) { const n = mkEl(tag, attrs); kids.forEach(k => n.append(k)); return n; }
const document = { addEventListener() {} };
function Event(type) { this.type = type; }
const icon = () => mkEl("i"); const UX_GROUP_ICON = () => ""; const uxT = s => s;
function uxFitPane() {}
const host = mkEl("div");
const sel = mkEl("select"); host.append(sel);
const groups = { "计量型（单值）": [["imr", "I-MR 图（单值-移动极差）"]], "计量型（子组）": [["xbar_r", "X̄-R 图（均值-极差）"], ["imr_r", "I-MR-R 图（组间/组内）"]],
                 "时间加权（小偏移）": [["ewma", "EWMA 图（指数加权）"]], "计数型": [["p", "P 图（不合格品率）"]] };
for (const [g, opts] of Object.entries(groups)) {
  const og = mkEl("optgroup"); og.label = g; sel.append(og);
  opts.forEach(([v, t]) => { const o = mkEl("option"); o.value = v; o.textContent = t; og.append(o); });
}
sel.options = sel.querySelectorAll("option"); sel.selectedIndex = 0; sel.value = "imr";
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CardPickerReopenClearsSearch(unittest.TestCase):
    def test_all_chip_lists_every_group_after_reopen(self):
        js = _PICK_DOM + extract("ux.js", "function uxCardPick(") + r"""
uxCardPick(sel);
const wrap = host.children[1], cur = wrap.children[0], pane = wrap.children[1];
const q = pane.children[0], chips = pane.children[1], grid = pane.children[2];
const grpNames = () => grid.querySelectorAll(".uxcardgrp").map(g => g.textContent);
cur.onclick();                       // 打开
q.value = "I-MR"; q.listeners.input.forEach(f => f());
grid.querySelectorAll(".uxcard")[0].onclick();   // 搜“I-MR”后选中卡片，选择器关掉
cur.onclick();                       // 再打开
const afterReopen = { q: q.value, groups: grpNames() };
chips.children[2].onclick();         // 点一个分组
chips.children[0].onclick();         // 再点“全部”
console.log(JSON.stringify({ afterReopen, all: grpNames() }));
"""
        r = run(js)
        self.assertEqual(r["afterReopen"]["q"], "")
        self.assertEqual(len(r["all"]), 4, r)


# ---------------------------------------------------------------- g4 F0914：图的“导出 ▾”菜单遇到任何滚动就关，第一次常点不到菜单项
def _figstyle_pop_src():
    from tests.fix2_js import STATIC
    src = (STATIC / "figstyle.js").read_text(encoding="utf-8")
    i = src.index("let pop = null, popFor = null;")
    j = src.index("function h(tag, attrs = {}, text)", i)
    return src[i:j]


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FigExportMenuSurvivesScroll(unittest.TestCase):
    def test_scroll_keeps_menu_while_button_visible(self):
        js = r"""
const L = {};
const document = { addEventListener(t, f) { (L[t] = L[t] || []).push(f); },
  body: { kids: [], append(x) { this.kids.push(x); x.isConnected = true; } },
  createElement(tag) { return { tag, style: {}, attrs: {}, offsetWidth: 200, offsetHeight: 150, isConnected: false,
    setAttribute(k, v) { this.attrs[k] = v; }, remove() { this.isConnected = false; }, contains(x) { return x === this; } }; } };
const window = { innerHeight: 800, innerWidth: 1200, addEventListener() {} };
let top = 300;
const anchor = { attrs: {}, isConnected: true, setAttribute(k, v) { this.attrs[k] = v; }, contains(x) { return x === this; },
  getBoundingClientRect() { return { top, bottom: top + 24, left: 900, right: 960, width: 60, height: 24 }; } };
""" + _figstyle_pop_src() + r"""
openPop(anchor, p => {});
const out = { open1: !!pop, top1: pop.style.top };
top = 200;                                  // 页面往上滚了 100 px（例如浏览器把菜单项滚进视野）
L.scroll.forEach(f => f({ target: document }));
out.open2 = !!pop; out.top2 = pop && pop.style.top;
top = -100;                                 // 按钮滚出窗口
L.scroll.forEach(f => f({ target: document }));
out.open3 = !!pop;
console.log(JSON.stringify(out));
"""
        r = run(js)
        self.assertTrue(r["open1"])
        self.assertTrue(r["open2"], r)
        self.assertEqual(r["top1"], "328px")
        self.assertEqual(r["top2"], "228px")
        self.assertFalse(r["open3"], r)


# ---------------------------------------------------------------- g2 H065 / H072：神经网络、可解释性分解结果上方“本结果：”缺结构、训练数据、统计量和分解方法
@unittest.skipUnless(HAVE_NODE, "需要 node")
class ResultHeadNnAndExplain(unittest.TestCase):
    def _units(self):
        from tests.fix2_js import STATIC
        src = (STATIC / "resultstate.js").read_text(encoding="utf-8")
        return src

    def test_nn_head_names_structure_and_training_data(self):
        js = r"""
const LANG = "zh";
const NN = { templates: [{ key: "mlp_ae", name: "全连接自编码器（MLP-AE）", arch: { task: "autoencoder", window: 8, layers: [{ id: "L1" }, { id: "L2" }] } }],
             arch: { task: "autoencoder", window: 8, layers: [{ id: "L1" }, { id: "L2" }] } };
const vals = { nnSource: "simulate" };
const $ = (id) => (id in vals ? { value: vals[id], selectedOptions: [{ textContent: "数据 A（100 行）" }] } : null);
const nnVal = (id) => vals[id] || "";
const nnLang = () => "zh";
const T = s => s;
const nnFill = (t, v) => t.replace(/\{(\w+)\}/g, (m, k) => (k in v ? String(v[k]) : m));
""" + extract("nnarch.js", "function nnResultHead(") + r"""
const a = nnResultHead();
NN.arch = { task: "predictor", window: 10, layers: [{ id: "L1" }, { id: "L2" }, { id: "L3" }] };
vals.nnSource = "dataset"; vals.nnDs = "d1";
const b = nnResultHead();
console.log(JSON.stringify({ a, b }));
"""
        r = run(js)
        self.assertIn("MLP-AE", r["a"])
        self.assertIn("2 层", r["a"])
        self.assertIn("模拟", r["a"])
        self.assertIn("自定义", r["b"])
        self.assertIn("3 层", r["b"])
        self.assertIn("数据 A", r["b"])

    def test_resultstate_nn_and_xpldec_have_heads(self):
        src = self._units()
        nn = next(l for l in src.splitlines() if 'key: "nn"' in l)
        self.assertIn("nnResultHead", nn)
        dec = next(l for l in src.splitlines() if 'key: "xplDec"' in l)
        self.assertIn('opt("xplSource")', dec)
        self.assertIn('opt("xplMethod")', dec)


# ---------------------------------------------------------------- g2 H058：AI 草稿生成后改“一句话说明”，草稿不标旧（结果区里没有 resultstate 认得的结果元素）
@unittest.skipUnless(HAVE_NODE, "需要 node")
class MethodAiDraftCountsAsResult(unittest.TestCase):
    def test_generated_draft_has_result_marker(self):
        js = _PICK_DOM + r"""
const ids = {};
["methodAiMsg", "methodAiOut", "methodName", "methodDesc", "methodDir", "methodDim", "methodEditor", "methodValOut", "methodAiSetup"].forEach(i => { ids[i] = mkEl("div"); ids[i].scrollIntoView = () => {}; });
const $ = (id) => ids[id];
let METHOD_EDIT_ID = null, METHOD_AI = null;
function methodSwitch() {} function methodSetCode() {} function methodSetTex() {} function methodSetParams() {}
function methodRenderSuggestions() {} function methodRenderValidation() {} function methodRenderAiState() {}
function methodSave() {} function methodSaveAndSweep() {} function methodAiGenerate() {}
""" + extract("method.js", "function methodShowGenerated(") + r"""
methodShowGenerated({ status: "ok", draft: { text: "def statistic(x): return x", name: "n", direction: "upper", params: [] },
                      attempts: [{ round: 1, ok: true }], explanation: "说明" });
console.log(JSON.stringify({ n: ids.methodAiOut.querySelectorAll(".rs-result").length }));
"""
        self.assertGreaterEqual(run(js)["n"], 1)


# ---------------------------------------------------------------- g2 F0289：文件较短整份发给 AI 时，上传结果里没有“发送了哪些部分”折叠区
@unittest.skipUnless(HAVE_NODE, "需要 node")
class MethodUploadSentPartsAlways(unittest.TestCase):
    def test_whole_file_still_lists_sent_parts(self):
        js = _PICK_DOM + r"""
const out = mkEl("div");
const $ = () => null;
let METHOD_PLAN = null;
function table() { return mkEl("table"); }
function methodApplyDesign() {}
""" + extract("method.js", "function methodRenderUploadResult(") + r"""
methodRenderUploadResult({ sent: { whole: true, chars: 900, est_tokens: 300, total_chars: 900, sections: [{ title: "方法", page: 1, chars: 900, sent_chars: 900 }] },
                           table: [], notes: [] }, out);
const sums = out.querySelectorAll("summary").map(s => s.children.length ? "" : s.textContent);
console.log(JSON.stringify({ sums }));
"""
        self.assertIn("发送了哪些部分", run(js)["sums"])


# ---------------------------------------------------------------- g2 F0352：③ 里“论文报告的表格”第一次画表单时画不出来（容器还没挂到页面上，按 id 找不到）
@unittest.skipUnless(HAVE_NODE, "需要 node")
class ReproTablesRenderDetached(unittest.TestCase):
    def test_tables_render_into_given_box(self):
        js = _PICK_DOM + r"""
const $ = () => null;   // 表单还在拼，容器没挂到页面上
const REPRO = { extraction: { reported_tables: [{ id: "T1", caption: "c", measure: "ARL", charts: ["EWMA"], deltas: [0, 0.25], values: [[500], [106]], ref: "" }] } };
function reproField(l, n) { const d = mkEl("label"); d.append(n); return d; }
function reproBind(n) { return n; }
function reproSelect() { return mkEl("select"); }
function reproNum(v) { return Number(v); } function reproMark() {} function reproDirty() {} function reproMsg() {}
""" + extract("repro.js", "function reproTablesRender(") + r"""
const box = mkEl("div");
reproTablesRender(box);
const vals = box.querySelectorAll("input").map(i => String(i.value));
console.log(JSON.stringify({ vals }));
"""
        vals = run(js)["vals"]
        self.assertIn("106", vals)
        self.assertIn("500", vals)
