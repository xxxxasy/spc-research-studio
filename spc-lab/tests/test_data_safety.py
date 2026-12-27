"""数据页：导入后说清楚存没存（可自动存进“我的数据集”，只新建不覆盖）、关窗口前提醒没保存的数据；
通用生成器有自己的过程和故障设置（默认无故障），生成前列出完整参数并记进数据集（检查报告第 16、31 条）。"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from spc_lab.studio import api, library
from spc_lab.studio.store import STORE

from test_stale_results import HAVE_NODE, run_ui

CSV = b"a,b\n1,2\n3,4\n5,6\n"


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        STORE.clear()

    def tearDown(self):
        STORE.clear()
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _import(self, name="测量"):
        up = api.data_upload(CSV, "m.csv")
        return api.data_import({"token": up["token"], "name": name})


class ImportSaveTests(HomeCase):
    def test_auto_save_on_by_default_and_never_overwrites(self):
        self.assertTrue(library.get_prefs()["auto_save_imports"])
        r1 = self._import("第一份")
        up = api.data_upload(CSV + b"7,8\n", "m.csv")      # 同名、内容不同
        r2 = api.data_import({"token": up["token"], "name": "第一份"})
        self.assertTrue(r1["library"]["auto"] and r1["library"]["saved"])
        ids = {r1["library"]["saved"]["id"], r2["library"]["saved"]["id"]}
        self.assertEqual(len(ids), 2)                       # 同名也新建一份，不覆盖
        self.assertEqual(len(library.list_api()["items"]), 2)
        r3 = self._import("第一份")                          # 同一个文件再导入一次：不重复保存（M21）
        self.assertTrue(r3["library"].get("duplicate"))
        self.assertEqual(r3["library"]["saved"]["id"], r1["library"]["saved"]["id"])
        self.assertEqual(len(library.list_api()["items"]), 2)
        self.assertEqual(library.unsaved_datasets(), [])
        self.assertEqual(STORE.get(r1["dataset"]["id"]).meta["library_id"], r1["library"]["saved"]["id"])

    def test_turned_off_reports_unsaved(self):
        self.assertFalse(library.prefs_api({"auto_save_imports": False})["auto_save_imports"])
        self.assertFalse(library.get_prefs()["auto_save_imports"])      # 写进了本机设置文件
        r = self._import()
        self.assertEqual(r["library"], {"auto": False, "saved": None, "error": None})
        self.assertEqual([d["id"] for d in library.unsaved_api({})["unsaved"]], [r["dataset"]["id"]])
        self.assertEqual(library.list_api()["items"], [])
        with self.assertRaises(api.InputError):
            library.prefs_api({"auto_save_imports": "yes"})

    def test_import_follows_checkbox_sent_with_request(self):
        # 刚取消勾选就点导入：设置的保存请求可能还没落地，导入请求里带的勾选状态为准
        self.assertTrue(library.get_prefs()["auto_save_imports"])
        up = api.data_upload(CSV, "m.csv")
        r = api.data_import({"token": up["token"], "name": "不存", "auto_save": False})
        self.assertEqual(r["library"], {"auto": False, "saved": None, "error": None})
        self.assertEqual(library.list_api()["items"], [])
        library.prefs_api({"auto_save_imports": False})
        up = api.data_upload(CSV + b"9,9\n", "m.csv")
        r = api.data_import({"token": up["token"], "name": "要存", "auto_save": True})
        self.assertTrue(r["library"]["auto"] and r["library"]["saved"])
        up = api.data_upload(CSV + b"8,8\n", "m.csv")
        r = api.data_import({"token": up["token"], "name": "照设置", "auto_save": "yes"})   # 不是真假值：照本机设置
        self.assertFalse(r["library"]["auto"])

    def test_save_failure_does_not_break_import(self):
        with mock.patch.object(library, "save_dataset", side_effect=api.InputError("库满了")):
            r = self._import()
        self.assertEqual(r["library"]["error"], "库满了")
        self.assertIsNone(r["library"]["saved"])
        self.assertEqual(STORE.get(r["dataset"]["id"]).rows, 3)

    def test_prefs_file_is_not_a_library_entry(self):
        library.prefs_api({"auto_save_imports": True})
        self.assertEqual(library.list_api()["items"], [])


class GeneratorTests(HomeCase):
    def test_default_is_fault_free_and_settings_recorded(self):
        r = api.data_simulate({"process": {}, "length": 50, "seed": 3, "name": "基线"})
        st = r["settings"]
        self.assertTrue(st["fault_free"])
        self.assertIn("无故障", st["fault_zh"])
        self.assertIn("独立同分布", st["process_zh"])
        meta = STORE.get(r["dataset"]["id"]).meta
        self.assertEqual(meta["generator_settings"], st)
        self.assertEqual(meta["fault"], "IC")

    def test_dry_run_lists_complete_parameters_without_creating(self):
        n = len(STORE.list())
        r = api.data_simulate({"process": {"model": "ar1", "phi": 0.5}, "fault": {"type": "mean_shift", "delta": 1.5, "tau": 30},
                               "length": 100, "seed": 1, "mean": 10, "sd": 0.05, "dry_run": True})
        self.assertEqual(len(STORE.list()), n)
        st = r["settings"]
        self.assertFalse(st["fault_free"])
        for needle in ("均值阶跃偏移", "δ = 1.5", "第 30 行"):
            self.assertIn(needle, st["fault_zh"])
        self.assertIn("φ = 0.5", st["process_zh"])
        self.assertIn("均值 10", st["other_zh"])
        late = api.data_simulate({"fault": {"type": "mean_shift", "delta": 1, "tau": 500}, "length": 100, "dry_run": True})
        self.assertTrue(late["settings"]["fault_free"])

    def test_saved_dataset_keeps_settings_and_regenerates(self):
        r = api.data_simulate({"fault": {"type": "drift", "delta": 1, "tau": 20}, "length": 60, "seed": 4})
        item = library.save_dataset(STORE.get(r["dataset"]["id"]))
        self.assertEqual(item["meta"]["generator_settings"]["fault_zh"], r["settings"]["fault_zh"])


@unittest.skipUnless(HAVE_NODE, "需要 node")
class DataPageUiTests(unittest.TestCase):
    def test_generator_does_not_inherit_sim_page_fault_and_import_notice(self):
        out = run_ui(r"""
(async () => {
const out = {};
const mk = (tag, id, opts, val) => { const e = el(tag, { id }); (opts || []).forEach(o => e.append(el("option", { value: o }, o))); if (val !== undefined) e.value = val; document.body.append(e); return e; };
mk("select", "simProc", ["own", "simpage"], "own"); mk("select", "simFault", ["none", "mean_shift", "sd_scale", "drift", "simpage"], "none");
[["simDelta", 1], ["simTau", 101], ["simLen", 200], ["simMean", 0], ["simSd", 1], ["simSeed", 1], ["simName", "基线"], ["delta", 2]].forEach(([i, v]) => mk("input", i, null, v));
["simFaultBox", "simTauBox", "simDsSettings", "simDsMsg", "dsPreview", "tfPanel", "tfCols"].forEach(i => mk("div", i));
mk("button", "simDs"); const im = mk("div", "impMsg"); const wrap = el("div"); wrap.append(im); document.body.append(wrap);
global.base = () => ({ process: { model: "ar1", phi: 0.7, dim: 1 } });
global.faultBase = () => ({ type: "mean_shift", tau: 50 });            // “单条路径与 ARL”页设了故障
const sent = [];
reply({ "/api/data/simulate": (b) => { sent.push(b); return { settings: { fault_free: b.fault.type === "none", process_zh: "P", fault_zh: b.fault.type === "none" ? "无故障（全程在控）" : "均值阶跃偏移", other_zh: "O" },
          dataset: { id: "d9", name: b.name || "x" }, datasets: [] }; },
        "/api/library/prefs": () => ({ auto_save_imports: true }), "/api/data/preview": () => ({ status: 500, json: { error: "x" } }),
        "/api/library/save": (b) => ({ item: { name: "测量" }, datasets: [], items: [] }) });
loadLoose(["data.js", "library.js"]);
await settle(); await new Promise(r => setTimeout(r, 200)); await settle();
out.dry = sent.filter(b => b.dry_run).map(b => b.fault.type);
out.boxText = $("simDsSettings").textContent;
$("simDs").click(); await settle();
const real = sent.filter(b => !b.dry_run);
out.sentFault = real[0].fault; out.sentProc = real[0].process;
$("simFault").value = "simpage"; $("simDs").click(); await settle();
out.inherit = sent.filter(b => !b.dry_run)[1].fault.type;
$("simFault").value = "mean_shift"; $("simDs").click(); await settle();
out.warnName = $("simDsSettings").textContent.includes("名称里写着");
// 导入提示
dpImportNotice({ id: "d1", name: "测量" }, { auto: false, saved: null, error: null });
const note = $("impSaveNote");
out.unsaved = note.textContent; out.hasBtn = note.querySelectorAll("button").length;
note.querySelector("button").click(); await settle();
out.afterSave = $("impSaveNote").textContent;
dpImportNotice({ id: "d2", name: "测量2" }, { auto: true, saved: { name: "测量2" } });
out.auto = $("impSaveNote").textContent;
// 关窗口提醒
setDatasets([{ id: "d1", name: "测量", source: "imported", meta: {} }, { id: "d3", name: "示例", source: "imported", meta: { sample: true } }]);
const ev = { preventDefault() { this.p = true; } };
out.unload = libBeforeUnload(ev); out.prevented = !!ev.p;
setDatasets([{ id: "d1", name: "测量", source: "imported", meta: { library_id: "lib_000000000001" } }]);
out.unloadSaved = libBeforeUnload({ preventDefault() {} }) === undefined;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertIn("none", out["dry"])
        self.assertIn("无故障", out["boxText"])
        self.assertEqual(out["sentFault"], {"type": "none"})
        self.assertEqual(out["sentProc"], {"model": "iid", "noise": "normal", "dim": 1})
        self.assertEqual(out["inherit"], "mean_shift")           # 只有明确选“沿用”才沿用
        self.assertTrue(out["warnName"])
        self.assertIn("已导入，但还没保存：关掉控制台会丢失", out["unsaved"])
        self.assertEqual(out["hasBtn"], 1)
        self.assertIn("已保存到“我的数据集”", out["afterSave"])
        self.assertIn("已自动保存", out["auto"])
        self.assertIn("1 份数据集还没保存", out["unload"])
        self.assertTrue(out["prevented"])
        self.assertTrue(out["unloadSaved"])


if __name__ == "__main__":
    unittest.main()
