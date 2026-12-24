"""“我的数据集”库：保存 / 列出 / 载入 / 改名 / 删除、重启后自动放回、文字列不丢、名称不会变成路径、大小上限、
按原参数重新生成、接口注册；以及“一键导出”用的 JS ZIP 写入器（用 node 生成 ZIP，再用 Python 的 zipfile 核对）。
每个测试用临时的 SPC_LAB_HOME，不碰你电脑上的真实数据集库。"""
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
import zipfile
from collections import OrderedDict
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.studio import library, server
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE, Store

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "spc_lab" / "studio" / "static"
CHAIN = "x1 = e1\nx2 = 0.8*x1 + e2\nx3 = 0.8*x2 + e3"


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        STORE.clear()

    def tearDown(self):
        STORE.clear()
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ds(self, name="测试数据", n=50):
        cols = OrderedDict(t=np.arange(1, n + 1, dtype=float),
                           x=np.array([0.1 * i + 1e-13 * i if i % 7 else np.nan for i in range(n)]),
                           label=[("故障, \"甲\"\n第二行" if i % 5 == 0 else ("" if i % 3 == 0 else f"类{i % 4}"))
                                  for i in range(n)])
        return STORE.add(name, cols, "simulated", {"seed": 42, "process": "AR(1)", "nested": {"a": [1, 2.5]}})

    def test_roundtrip_save_list_load_rename_delete(self):
        ds = self._ds()
        r = library.save_api({"dataset": ds.id, "tags": "论文, 第一章，论文", "note": "备注 A"})
        item = r["item"]
        self.assertRegex(item["id"], r"^lib_[0-9a-f]{12}$")
        self.assertEqual(item["tags"], ["论文", "第一章"])
        self.assertEqual((item["rows"], item["cols"], item["numeric"], item["text"]), (50, 3, 2, 1))
        self.assertEqual(item["meta"]["seed"], 42)
        self.assertNotIn("library_id", item["meta"])
        self.assertEqual(item["origin"], "模拟")
        self.assertEqual(STORE.get(ds.id).meta["library_id"], item["id"])
        lst = library.list_api({})
        self.assertEqual([i["id"] for i in lst["items"]], [item["id"]])
        self.assertEqual(lst["loaded"], {item["id"]: ds.id})
        self.assertGreater(lst["total_bytes"], 0)
        # 再存一次：覆盖原来那份，不重复
        library.save_api({"dataset": ds.id})
        self.assertEqual(len(library.list_api({})["items"]), 1)
        self.assertEqual(library.list_api({})["items"][0]["tags"], ["论文", "第一章"])  # 没给就保留原标签
        # 已在内存里：载入直接返回那份
        r = library.load_api({"id": item["id"]})
        self.assertTrue(r["already"])
        self.assertEqual(r["dataset"]["id"], ds.id)
        # 改名同步到内存
        library.rename_api({"id": item["id"], "name": "新名字/../x", "note": "备注 B", "tags": ["t1"]})
        it = library.list_api({})["items"][0]
        self.assertEqual((it["name"], it["note"], it["tags"]), ("新名字 .. x", "备注 B", ["t1"]))
        self.assertEqual(STORE.get(ds.id).name, "新名字 .. x")
        with self.assertRaises(InputError):
            library.rename_api({"id": item["id"], "name": "  "})
        # 导出 CSV
        ex = library.export_api({"id": item["id"]})
        self.assertTrue(ex["filename"].endswith(".csv"))
        self.assertTrue(ex["csv"].startswith("t,x,label\n"))
        # 删除：文件没了，内存那份不再算已保存
        library.delete_api({"id": item["id"]})
        self.assertEqual(library.list_api({})["items"], [])
        self.assertEqual(list(library.library_dir().iterdir()), [])
        self.assertNotIn("library_id", STORE.get(ds.id).meta)
        with self.assertRaises(InputError):
            library.load_api({"id": item["id"]})
        with self.assertRaises(InputError):
            library.delete_api({"id": item["id"]})

    def test_persists_across_restart_with_exact_values_and_text_columns(self):
        ds = self._ds()
        orig = {k: (v.copy() if isinstance(v, np.ndarray) else list(v)) for k, v in ds.columns.items()}
        lid = library.save_api({"dataset": ds.id, "note": "n"})["item"]["id"]
        # 模拟重启：新的内存仓库，第一次放示例数据时自动放回
        fresh = Store()
        with mock.patch.object(library, "STORE", fresh), mock.patch.object(library, "_AUTOLOADED", False):
            res = library.autoload_once()
            self.assertEqual(res["loaded"], ["测试数据"])
            self.assertEqual(library.autoload_once()["loaded"], [])    # 每个进程只做一次
            back = fresh.list()
            self.assertEqual(len(back), 1)
            d2 = fresh.get(back[0]["id"])
        self.assertEqual(d2.meta["library_id"], lid)
        self.assertEqual(d2.meta["nested"], {"a": [1, 2.5]})
        self.assertEqual(d2.source, "simulated")
        self.assertEqual(list(d2.columns), ["t", "x", "label"])
        np.testing.assert_array_equal(d2.columns["t"], orig["t"])
        np.testing.assert_array_equal(d2.columns["x"], orig["x"])   # NaN 位置和数值都精确还原
        self.assertFalse(d2.is_numeric("label"))
        self.assertEqual(d2.columns["label"], orig["label"])         # 含逗号、引号、换行和空白的文字

    def test_autoload_via_load_samples_and_budget(self):
        from spc_lab.studio import samples
        ds = self._ds("库里的数据")
        library.save_api({"dataset": ds.id})
        STORE.clear()
        with mock.patch.object(library, "_AUTOLOADED", False):
            samples.load_samples()
        names = [d["name"] for d in STORE.list()]
        self.assertIn("库里的数据", names)
        self.assertTrue(any("轴径" in n for n in names))   # 示例数据照常放入
        # 超过预算的不自动放回，仍在库里
        STORE.clear()
        with mock.patch.object(library, "AUTOLOAD_MAX", 0):
            r = library.autoload()
        self.assertEqual(r["loaded"], [])
        self.assertEqual(r["skipped"], ["库里的数据"])

    def test_name_sanitising_no_path_traversal(self):
        ds = self._ds("../../../etc/passwd\x00\n恶意")
        item = library.save_api({"dataset": ds.id, "name": "..\\..\\evil/../../x"})["item"]
        files = sorted(p.name for p in library.library_dir().iterdir())
        self.assertEqual(files, [f"{item['id']}.csv", f"{item['id']}.json"])
        self.assertNotIn("/", item["name"])
        self.assertNotIn("\\", item["name"])
        self.assertEqual(sorted(os.listdir(self.tmp)), ["datasets"])
        for bad in ["../x", "lib_../../etc", "lib_ABCDEF123456", "", None, "lib_0123456789ab/../x"]:
            with self.assertRaises(InputError):
                library.load_api({"id": bad})
        # 改过的说明文件（编号和文件名不一致）不会被读
        jf = library.library_dir() / f"{item['id']}.json"
        m = json.loads(jf.read_text("utf-8"))
        m["id"] = "lib_000000000000"
        jf.write_text(json.dumps(m), "utf-8")
        self.assertEqual(library.list_api({})["items"], [])

    def test_size_caps(self):
        ds = self._ds()
        with mock.patch.object(library, "MAX_DATASET_BYTES", 100):
            with self.assertRaisesRegex(InputError, "上限"):
                library.save_api({"dataset": ds.id})
        library.save_api({"dataset": ds.id})
        ds2 = self._ds("第二份")
        with mock.patch.object(library, "MAX_TOTAL_BYTES", library.list_api({})["total_bytes"] + 10):
            with self.assertRaisesRegex(InputError, "GB"):
                library.save_api({"dataset": ds2.id})
        self.assertEqual(len(library.list_api({})["items"]), 1)
        with self.assertRaises(InputError):
            library.save_api({"dataset": ds.id, "tags": [f"t{i}" for i in range(11)]})
        with self.assertRaises(InputError):
            library.save_api({"dataset": ds.id, "note": "长" * 3000})
        with self.assertRaises(InputError):
            library.save_api({"dataset": "d99999"})

    def test_load_after_removed_from_memory_and_corrupt_files(self):
        ds = self._ds()
        lid = library.save_api({"dataset": ds.id})["item"]["id"]
        STORE.remove(ds.id)
        r = library.load_api({"id": lid})
        self.assertFalse(r["already"])
        self.assertEqual(r["dataset"]["meta"]["library_id"], lid)
        self.assertEqual(r["dataset"]["rows"], 50)
        # 数据文件损坏：报错而不是崩溃；自动放回时跳过并记下原因
        STORE.clear()
        (library.library_dir() / f"{lid}.csv").write_text("t,x\n1,2\n", "utf-8")
        with self.assertRaises(InputError):
            library.load_api({"id": lid})
        r = library.autoload()
        self.assertEqual(r["loaded"], [])
        self.assertEqual(len(r["errors"]), 1)

    def test_regenerate_causal_dataset(self):
        from spc_lab.studio import causal_api
        r = causal_api.causal_simulate({"text": CHAIN, "n": 300, "seed": 5, "name": "因果",
                                        "fault": {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 150}})
        item = library.save_api({"dataset": r["dataset"]["id"]})["item"]
        self.assertTrue(item["regenerable"])
        self.assertEqual(item["origin"], "因果模拟")
        g = library.regenerate_api({"id": item["id"]})
        self.assertTrue(g["identical"])
        self.assertIn("重新生成", g["dataset"]["name"])
        plain = library.save_api({"dataset": self._ds().id})["item"]
        self.assertFalse(plain["regenerable"])
        with self.assertRaises(InputError):
            library.regenerate_api({"id": plain["id"]})

    def test_project_import_keeps_library_link_only_when_valid(self):
        from spc_lab.studio import report
        ds = self._ds()
        lid = library.save_api({"dataset": ds.id})["item"]["id"]
        k = [0]

        def imp(meta):
            # 每次用不同的名字：同名、内容相同的数据集已在内存里时项目打开会直接用它（g4-05），这里要测的是新放回的那份
            k[0] += 1
            req = {"format": report.PROJECT_FORMAT, "version": report.PROJECT_VERSION,
                   "datasets": [{"id": "d1", "name": f"p{k[0]}", "source": "imported", "meta": meta,
                                 "columns": [{"name": "x", "kind": "number", "values": [1, 2]}]}]}
            return report.project_import(req)["added"][0]["meta"]
        self.assertNotIn("library_id", imp({"library_id": "lib_ffffffffffff"}))   # 别的电脑上的编号
        self.assertNotIn("library_id", imp({"library_id": lid}))                  # 已经放回内存了
        STORE.remove(ds.id)
        self.assertEqual(imp({"library_id": lid})["library_id"], lid)

    def test_routes_registered(self):
        for path in ["/api/library/list", "/api/library/save", "/api/library/delete", "/api/library/rename",
                     "/api/library/load", "/api/library/export", "/api/library/regenerate"]:
            self.assertIn(path, server.ROUTES)
            self.assertIs(server.ROUTES[path], library.ROUTES[path])

    def test_static_files_exist(self):
        for f in ("library.js", "exportall.js"):
            self.assertTrue((STATIC / f).is_file())
        lib = (STATIC / "library.js").read_text("utf-8")
        for name in ("function libraryInit", "function saveToLibrary", "#libraryBox", "/api/library/save", "onDatasets"):
            self.assertIn(name.replace("#libraryBox", "libraryBox"), lib)
        ex = (STATIC / "exportall.js").read_text("utf-8")
        for name in ("function exportAll", "function enableFigureZoom", "function makeZip", "pageshown", "Escape",
                     "/api/report/figure_pdf", "PAGE_RESULTS"):
            self.assertIn(name, ex)

    def test_http_roundtrip(self):
        import http.client
        import threading
        httpd = server.make_server(0)
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            ds = self._ds()
            port = httpd.server_address[1]

            def call(path, body):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                c.request("POST", path, json.dumps(body), {"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"})
                r = c.getresponse()
                data = json.loads(r.read().decode("utf-8"))
                c.close()
                return r.status, data

            st, r = call("/api/library/save", {"dataset": ds.id, "tags": ["a"]})
            self.assertEqual(st, 200)
            st, r = call("/api/library/list", {})
            self.assertEqual((st, len(r["items"])), (200, 1))
            st, r = call("/api/library/load", {"id": "../../x"})
            self.assertEqual(st, 400)
        finally:
            httpd.shutdown()
            httpd.server_close()


FAKE_DOM = """
class FakeEl {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this._text = ""; this.className = ""; this.disabled = false; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); if (k === "class") this.className = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  append(...xs) { xs.forEach(x => { if (x !== null && x !== undefined) this.children.push(typeof x === "string" ? new FakeEl("#text") : x); }); }
  prepend(x) { this.children.unshift(x); }
  set innerHTML(v) { this.children = []; }
  get innerHTML() { return ""; }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(""); }
  all() { return [this, ...this.children.flatMap(c => c.all ? c.all() : [])]; }
  querySelector(sel) { return sel.startsWith("#") ? this.all().slice(1).find(e => e.id === sel.slice(1)) || null : null; }
  querySelectorAll() { return []; }
  addEventListener() {}
}
const box = new FakeEl("div"); box.id = "libraryBox";
const document = { readyState: "complete", createElement: t => new FakeEl(t), createTextNode: t => { const e = new FakeEl("#text"); e._text = t; return e; },
  getElementById: id => (id === "libraryBox" ? box : box.querySelector("#" + id)), addEventListener() {} };
const window = {};
function el(tag, attrs = {}, text) { const e = new FakeEl(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; }
const $ = id => document.getElementById(id);
function table(h, rows) { const t = new FakeEl("table"); rows.forEach(r => { const tr = new FakeEl("tr"); r.forEach(v => tr.append(typeof v === "object" ? v : el("td", {}, String(v)))); t.append(tr); }); return t; }
let DATASETS = [{ id: "d1", name: "未保存", source: "simulated", rows: 3, cols: 2, meta: {} },
                { id: "d2", name: "已保存", source: "imported", rows: 3, cols: 2, meta: { library_id: "lib_aaaaaaaaaaaa" } }];
const listeners = []; function onDatasets(f) { listeners.push(f); } function setDatasets(l) { DATASETS = l; listeners.forEach(f => f(l)); }
const calls = [];
async function post(url, body) {
  calls.push(url);
  if (url === "/api/library/list") return { items: [{ id: "lib_aaaaaaaaaaaa", name: "已保存", source: "imported", origin: "导入", rows: 3, cols: 2,
    numeric: 1, text: 1, columns: [], meta: { seed: 1 }, tags: ["x"], note: "n", saved: "2026-12-14T10:00:00", regenerable: true }],
    total_bytes: 100, max_bytes: 2147483648, max_dataset_bytes: 52428800, dir: "/tmp/datasets" };
  if (url === "/api/library/save") return { item: { name: "未保存" }, items: [], datasets: DATASETS.map(d => ({ ...d, meta: { library_id: "lib_bbbbbbbbbbbb" } })) };
  throw new Error(url);
}
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class JsZipTest(unittest.TestCase):
    def test_library_js_renders_with_minimal_dom(self):
        harness = textwrap.dedent("""
            const fs = require("fs"), vm = require("vm");
            const ctx = { console, setTimeout, Blob: class {} };
            vm.createContext(ctx);
            vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + fs.readFileSync(process.argv[3], "utf8") + `
              ;(async () => {
                await new Promise(r => setTimeout(r, 10));
                const before = box.textContent;
                await saveToLibrary("未保存");
                const after = box.textContent;
                console.log(JSON.stringify({ calls, hasSave: before.includes("保存到我的数据集"), saved: after.includes("已保存到"),
                  table: before.includes("已保存") && before.includes("2026-12-14 10:00"), init: typeof window.libraryInit }));
              })().catch(e => { console.error(e.stack); process.exit(1); });`, ctx);
        """)
        tmp = tempfile.mkdtemp()
        try:
            dom, hf = os.path.join(tmp, "dom.js"), os.path.join(tmp, "h.js")
            Path(dom).write_text(FAKE_DOM, "utf-8")
            Path(hf).write_text(harness, "utf-8")
            res = subprocess.run(["node", hf, dom, str(STATIC / "library.js")], capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr)
            r = json.loads(res.stdout.strip().splitlines()[-1])
            self.assertEqual(r["calls"][:2], ["/api/library/list", "/api/library/save"])
            self.assertTrue(r["hasSave"])
            self.assertTrue(r["saved"])
            self.assertTrue(r["table"])
            self.assertEqual(r["init"], "function")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_node_check(self):
        for f in ("library.js", "exportall.js"):
            res = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)

    def test_zip_writer_output_opens_with_zipfile(self):
        tmp = tempfile.mkdtemp()
        try:
            out = os.path.join(tmp, "t.zip")
            harness = textwrap.dedent("""
                const fs = require("fs"), vm = require("vm");
                const [src, out] = process.argv.slice(2);
                const ctx = { module: { exports: {} }, TextEncoder, console };
                vm.createContext(ctx);
                vm.runInContext(fs.readFileSync(src, "utf8"), ctx, { filename: "exportall.js" });
                const { makeZip, xaCrc32 } = ctx.module.exports;
                const bin = new Uint8Array(300); for (let i = 0; i < bin.length; i++) bin[i] = (i * 37) & 255;
                const zip = makeZip([
                  { name: "README.txt", data: "你好，ZIP\\n第二行" },
                  { name: "figures/01_图.svg", data: bin },
                  { name: "figures/01_图.svg", data: "dup" },
                  { name: "../../evil.txt", data: "x" },
                ], new Date(2026, 11, 14, 9, 30, 10));
                if (xaCrc32(new TextEncoder().encode("123456789")) !== 0xcbf43926) throw new Error("crc");
                fs.writeFileSync(out, Buffer.from(zip));
            """)
            hf = os.path.join(tmp, "h.js")
            Path(hf).write_text(harness, "utf-8")
            res = subprocess.run(["node", hf, str(STATIC / "exportall.js"), out], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            with zipfile.ZipFile(out) as z:
                self.assertIsNone(z.testzip())   # 逐个核对 CRC
                names = z.namelist()
                self.assertEqual(names, ["README.txt", "figures/01_图.svg", "figures/01_图_2.svg", "evil.txt"])
                self.assertEqual(z.read("README.txt").decode("utf-8"), "你好，ZIP\n第二行")
                self.assertEqual(z.read("figures/01_图.svg"), bytes((i * 37) & 255 for i in range(300)))
                self.assertEqual(z.read("figures/01_图_2.svg"), b"dup")
                info = z.getinfo("README.txt")
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(info.date_time, (2026, 12, 14, 9, 30, 10))
                self.assertTrue(info.flag_bits & 0x800)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_export_all_bundle_with_stubbed_page(self):
        stub = textwrap.dedent("""
            const fs = require("fs"), vm = require("vm");
            const [src, out] = process.argv.slice(2);
            const ctx = { console, TextEncoder, atob: s => Buffer.from(s, "base64").toString("binary"), module: { exports: {} } };
            vm.createContext(ctx);
            vm.runInContext(fs.readFileSync(src, "utf8") + `
              const PAGE_TITLES = { sweep: "ARL₀ 校准与偏移扫描" };
              const DOCK_PAGES = { sweep: { apis: [] } };
              let sweepLast = { rows: [1, 2] };
              function sweepRequest() { return { seed: 11, shifts: [0, 0.5] }; }
              const svgString = () => "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 760 300'/>";
              async function svgPng() { return new Uint8Array([137, 80, 78, 71]); }
              async function svgToCanvas() { return {}; }
              const exportPx = () => 100, repDpi = () => 600, repWidth = () => 12;
              async function canvasBytes() { return new Uint8Array([255, 216]); }
              const bytesToB64 = () => "";
              async function post(url) { if (url !== "/api/report/figure_pdf") throw new Error(url); return { base64: Buffer.from("%PDF-1.4").toString("base64") }; }
              class Blob { constructor(parts) { this.parts = parts; } }
              let DL = null; function downloadBlob(b, name) { DL = { b, name }; }
              const span = { textContent: "ARL 曲线（ARL 随偏移量变化）" };
              const fig = { closest: () => null, getClientRects: () => [1] };
              const svg = { closest: s => (s === ".figure" ? fig : null), getAttribute: () => "0 0 760 300", getClientRects: () => [1] };
              fig.querySelector = s => (s === ":scope > svg" ? svg : s === ".ftitle > span" ? span : null);
              const cell = t => ({ textContent: t, getAttribute: () => null });
              const row = cs => ({ querySelectorAll: () => cs.map(cell) });
              const tbl = { caption: null, getClientRects: () => [1], querySelector: () => true,
                closest: s => (s === ".panel" ? { querySelector: () => ({ textContent: "扫描结果" }) } : null),
                querySelectorAll: () => [row(["偏移", "ARL"]), row(["0.5", "38.2"])] };
              const root = { nodeType: 1, id: "tab-sweep",
                querySelectorAll: s => (s === ".figure" ? [fig] : s === "svg[viewBox]" ? [svg] : s === "table" ? [tbl] : []) };
              exportAll(root).then(r => {
                fs.writeFileSync(out, Buffer.from(DL.b.parts[0]));
                console.log(JSON.stringify({ name: DL.name, errors: r.errors, files: r.files }));
              }).catch(e => { console.error(e.stack); process.exit(1); });`, Object.assign(ctx, { fs, Buffer, out, process }));
        """)
        tmp = tempfile.mkdtemp()
        try:
            out, hf = os.path.join(tmp, "b.zip"), os.path.join(tmp, "h.js")
            Path(hf).write_text(stub, "utf-8")
            res = subprocess.run(["node", hf, str(STATIC / "exportall.js"), out], capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr)
            r = json.loads(res.stdout.strip().splitlines()[-1])
            self.assertEqual(r["errors"], [])
            self.assertTrue(r["name"].endswith(".zip"))
            with zipfile.ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                names = z.namelist()
                self.assertEqual(names, ["README.txt", "figures/01_ARL_曲线（ARL_随偏移量变化）.svg",
                                         "figures/01_ARL_曲线（ARL_随偏移量变化）_600dpi.png",
                                         "figures/01_ARL_曲线（ARL_随偏移量变化）.pdf", "tables/01_扫描结果.csv", "params.json"])
                readme = z.read("README.txt").decode("utf-8-sig")
                self.assertIn("last.request.seed = 11", readme)
                self.assertIn("600 dpi", readme)
                params = json.loads(z.read("params.json").decode("utf-8"))
                self.assertEqual(params["last"]["request"]["shifts"], [0, 0.5])
                self.assertEqual(params["figure_settings"], {"dpi": 600, "width_cm": 12})
                self.assertEqual(z.read("tables/01_扫描结果.csv").decode("utf-8-sig"), "偏移,ARL\r\n0.5,38.2\r\n")
                self.assertTrue(z.read(names[3]).startswith(b"%PDF"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_table_csv_and_seed_finder(self):
        harness = textwrap.dedent("""
            const fs = require("fs"), vm = require("vm");
            const ctx = { module: { exports: {} }, TextEncoder, console };
            vm.createContext(ctx);
            vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
            const { tableToCsv, xaFindSeeds, xaSafeName } = ctx.module.exports;
            const cell = (t, span) => ({ textContent: t, getAttribute: k => (k === "colspan" ? span : null) });
            const row = cells => ({ querySelectorAll: () => cells });
            const table = { querySelectorAll: () => [row([cell("方法"), cell("ARL, 均值", "2")]), row([cell("EWMA"), cell('1"2'), cell(" 3\\n ")])] };
            console.log(JSON.stringify({ csv: tableToCsv(table), seeds: xaFindSeeds({ a: { seed: 7 }, b: [{ seeds: [1, 2] }] }),
                                         name: xaSafeName("a/b: c?.svg") }));
        """)
        tmp = tempfile.mkdtemp()
        try:
            hf = os.path.join(tmp, "h.js")
            Path(hf).write_text(harness, "utf-8")
            res = subprocess.run(["node", hf, str(STATIC / "exportall.js")], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            r = json.loads(res.stdout)
            self.assertEqual(r["csv"], '﻿方法,"ARL, 均值",\r\nEWMA,"1""2",3\r\n')
            self.assertEqual(r["seeds"], ["a.seed = 7", "b.0.seeds = 1, 2"])
            self.assertEqual(r["name"], "a_b_c_.svg")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
