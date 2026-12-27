"""示例数据：启动时不放，用户要用时才载入；可以移除单个或全部，也可以再载入；移除名单存在当前账号的数据目录里；
用户自己的数据集和“我的数据集”库里的副本不受影响；教程按需取用移除过的示例时照样能用。

每个测试用临时的 SPC_LAB_HOME，不碰你电脑上的真实数据。"""
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from collections import OrderedDict
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.studio import library, resources, samples, server
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(server.__file__).resolve().parent / "static"
HAVE_REPO = (samples.DATA_DIR / "nist_lithography" / "lithography.csv").is_file()
SHAFT = "示例（模拟）：轴径，25 组 × 5 件"
MONTHLY = "示例（模拟）：月度产量（趋势+季节）"
SIM_NAMES = [n for n, _ in samples._GENERATORS]


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = os.environ.get("SPC_LAB_HOME")
        os.environ["SPC_LAB_HOME"] = self.tmp
        STORE.clear()

    def tearDown(self):
        STORE.clear()
        if self.old is None:
            os.environ.pop("SPC_LAB_HOME", None)
        else:
            os.environ["SPC_LAB_HOME"] = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def names(self):
        return [d["name"] for d in STORE.list()]

    def restart(self):
        """模拟重启：内存里的数据集清空，再走一遍启动流程（只放回用户自己保存的东西，不放示例）。"""
        STORE.clear()
        with mock.patch.object(library, "_AUTOLOADED", False):
            return samples.load_samples()

    def own_dataset(self, name="我的测量数据"):
        return STORE.add(name, OrderedDict([("x", np.arange(5.0))]), "imported", {"file": "mine.csv"})


class HideTests(TempHome):
    def test_routes_registered(self):
        for path in ("/api/data/examples/status", "/api/data/examples/hide", "/api/data/examples/hide_all",
                     "/api/data/examples/restore", "/api/data/samples"):
            self.assertIn(path, server.ROUTES)
        self.assertIs(server.ROUTES["/api/data/examples/hide"], library.ROUTES["/api/data/examples/hide"])

    def test_every_auto_example_is_known_and_marked(self):
        samples.load_examples()
        for name in SIM_NAMES:
            d = next(x for x in STORE.list() if x["name"] == name)
            self.assertTrue(samples.is_example(d), name)
            self.assertTrue(d["meta"].get("sample"), name)    # 均值偏移那份也标成示例
        self.assertEqual(set(samples.AUTO_NAMES) - samples.EXAMPLE_NAMES, set())

    def test_remove_one_example(self):
        samples.load_examples()
        shaft = next(d for d in STORE.list() if d["name"] == SHAFT)
        r = server.ROUTES["/api/data/examples/hide"]({"dataset": shaft["id"]})
        self.assertNotIn(SHAFT, [d["name"] for d in r["datasets"]])
        self.assertIn(SHAFT, r["hidden"])
        f = Path(self.tmp) / samples.HIDDEN_FILE
        self.assertTrue(f.is_file())
        self.assertEqual(json.loads(f.read_text("utf-8"))["hidden"], [SHAFT])
        STORE.clear()
        added = samples.load_examples()                        # 在线演示和自检用的默认方式：跳过移除过的
        self.assertNotIn(SHAFT, added)
        self.assertIn(MONTHLY, added)
        self.assertIn(SHAFT, server.ROUTES["/api/data/samples"]({})["added"])   # 用户点“载入示例数据”：全部都放

    def test_hide_refuses_user_data(self):
        mine = self.own_dataset()
        with self.assertRaises(InputError):
            samples.hide_example_api({"dataset": mine.id})
        with self.assertRaises(InputError):
            samples.hide_example_api({"name": "我的测量数据"})
        self.assertIn("我的测量数据", self.names())
        self.assertFalse((Path(self.tmp) / samples.HIDDEN_FILE).exists())

    def test_hide_all_keeps_user_data_and_library_copies(self):
        samples.load_examples()
        mine = self.own_dataset()
        # 用户把轴径示例存进了“我的数据集”：库里那份是用户自己的，不能被隐藏
        shaft = next(d for d in STORE.list() if d["name"] == SHAFT)
        item = library.save_api({"dataset": shaft["id"]})["item"]
        copy = library.load_entry(item["id"])
        lib_files_before = sorted(p.name for p in library.library_dir().iterdir())
        r = server.ROUTES["/api/data/examples/hide_all"]({})
        left = {d["id"] for d in r["datasets"]}
        self.assertIn(mine.id, left)
        self.assertTrue(any(STORE.get(i).meta.get("library_id") == item["id"] for i in left) or copy.id in left)
        self.assertFalse(any(samples.is_example(d) for d in r["datasets"]))
        self.assertEqual(set(r["hidden"]), set(samples.AUTO_NAMES) | set(r["removed"]))
        self.assertEqual(sorted(p.name for p in library.library_dir().iterdir()), lib_files_before)
        # 重启后只剩库里保存的那份，没有示例
        self.assertEqual(self.restart(), [])
        self.assertEqual(self.names(), [item["name"]])
        self.assertFalse(any(samples.is_example(d) for d in STORE.list()))

    def test_restore_brings_examples_back(self):
        samples.load_examples()
        samples.hide_all_examples_api({})
        self.assertEqual(self.restart(), [])
        r = server.ROUTES["/api/data/examples/restore"]({})
        self.assertEqual(r["hidden"], [])
        self.assertFalse((Path(self.tmp) / samples.HIDDEN_FILE).exists())
        for name in SIM_NAMES:
            self.assertIn(name, r["added"])
        self.assertEqual(self.restart(), [])                   # 放回来也只管这一次，下次启动仍然是空的
        self.assertEqual(self.names(), [])

    def test_load_sample_data_without_match_loads_all(self):
        samples.load_examples()
        samples.hide_all_examples_api({})
        r = server.ROUTES["/api/data/samples"]({})
        self.assertEqual(set(SIM_NAMES) - set(r["added"]), set())
        self.assertEqual(set(r["added"]), {d["name"] for d in r["datasets"]})
        self.assertIn(SHAFT, samples.hidden_examples())        # 不改用户的移除名单文件

    def test_tutorial_can_load_hidden_example_on_demand(self):
        samples.load_examples()
        samples.hide_all_examples_api({})
        r = server.ROUTES["/api/data/samples"]({"match": "月度产量"})
        self.assertEqual(r["added"], [MONTHLY])
        self.assertEqual([d["name"] for d in r["datasets"]], [MONTHLY])   # 只放这一份
        self.assertIn(MONTHLY, samples.hidden_examples())                  # 隐藏名单不变
        self.assertEqual(server.ROUTES["/api/data/samples"]({"match": "月度产量"})["added"], [])

    def test_hide_by_name_and_status(self):
        r = samples.hide_example_api({"name": MONTHLY})
        self.assertEqual(r["hidden"], [MONTHLY])
        self.assertEqual(server.ROUTES["/api/data/examples/status"]({})["hidden"], [MONTHLY])
        self.assertNotIn(MONTHLY, samples.load_examples())

    def test_bad_hidden_file_is_ignored(self):
        f = Path(self.tmp) / samples.HIDDEN_FILE
        f.write_text("{坏", "utf-8")
        self.assertEqual(samples.hidden_examples(), [])
        f.write_text(json.dumps({"hidden": ["不存在的名字", SHAFT, SHAFT, 3]}), "utf-8")
        self.assertEqual(samples.hidden_examples(), [SHAFT])
        self.assertIn(MONTHLY, samples.load_examples())
        self.assertNotIn(SHAFT, self.names())

    def test_plain_delete_unchanged(self):
        """数据集列表里普通的“删除”（/api/data/delete）不写隐藏名单（示例在网页上走隐藏接口）。"""
        samples.load_examples()
        shaft = next(d for d in STORE.list() if d["name"] == SHAFT)
        server.ROUTES["/api/data/delete"]({"dataset": shaft["id"]})
        self.assertEqual(samples.hidden_examples(), [])

    def test_per_account_isolation(self):
        homes = [Path(self.tmp) / "accounts" / k / "home" for k in ("a1", "a2")]
        accs = [resources.Account(key=k, home=h) for k, h in zip(("a1", "a2"), homes)]
        try:
            for acc in accs:
                with resources.use_account(acc):
                    samples.load_examples()
            with resources.use_account(accs[0]):
                samples.hide_all_examples_api({})
                self.assertFalse(any(samples.is_example(d) for d in STORE.list()))
            with resources.use_account(accs[1]):
                self.assertEqual(samples.hidden_examples(), [])
                self.assertIn(SHAFT, [d["name"] for d in STORE.list()])
            self.assertTrue((homes[0] / samples.HIDDEN_FILE).is_file())
            self.assertFalse((homes[1] / samples.HIDDEN_FILE).exists())
            self.assertFalse((Path(self.tmp) / samples.HIDDEN_FILE).exists())
        finally:
            for acc in accs:
                with resources.use_account(acc):
                    STORE.clear()

    @unittest.skipUnless(HAVE_REPO, "没有仓库的 datasets 目录")
    def test_builtins_hidden_and_catalog_flags(self):
        samples.load_examples()
        lith = next(b for b in samples.BUILTINS if b["key"] == "nist_lithography")
        d = next(x for x in STORE.list() if x["name"] == lith["name"])
        samples.hide_example_api({"dataset": d["id"]})
        cat = samples.catalog_api()
        self.assertIn(lith["name"], cat["hidden_examples"])
        self.assertTrue(next(b for b in cat["builtin"] if b["key"] == "nist_lithography")["hidden"])
        self.assertFalse(next(e for e in cat["examples"] if e["name"] == SHAFT)["hidden"])
        STORE.clear()
        self.assertNotIn(lith["name"], samples.load_examples())
        # 在“内置数据集”里手动点“载入”照样能用
        self.assertEqual(samples.load_public_api({"name": "nist_lithography"})["added"], [lith["name"]])


def tree(root):
    """文件夹里每个文件的内容（检查启动时一个字节也没改）。"""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class EmptyStartTests(TempHome):
    """第一次打开时数据集列表是空的；以前用过的文件夹只放回用户自己保存的数据集。"""

    def test_new_home_starts_empty(self):
        self.assertEqual(self.restart(), [])
        self.assertEqual(STORE.list(), [])
        self.assertFalse((Path(self.tmp) / samples.HIDDEN_FILE).exists())
        self.assertEqual(server.GET_ROUTES["/api/data/list"]()["datasets"], [])

    def test_old_home_brings_back_only_saved_dataset(self):
        library.save_api({"dataset": self.own_dataset("产线直径").id})
        (Path(self.tmp) / samples.HIDDEN_FILE).write_text(json.dumps({"version": 1, "hidden": [SHAFT]}, ensure_ascii=False), "utf-8")
        (Path(self.tmp) / "profile.json").write_text('{"name": "测试"}', "utf-8")
        before = tree(self.tmp)
        self.assertEqual(self.restart(), [])
        self.assertEqual(self.names(), ["产线直径"])
        self.assertEqual(tree(self.tmp), before)
        # 之后载入全部示例，也不改这些文件
        server.ROUTES["/api/data/samples"]({})
        self.assertIn("产线直径", self.names())
        self.assertIn(SHAFT, self.names())
        self.assertEqual(tree(self.tmp), before)

    def test_samples_api_match(self):
        r = server.ROUTES["/api/data/samples"]({"match": "轴径"})
        self.assertEqual(r["added"], [SHAFT])
        self.assertEqual(self.names(), [SHAFT])
        r = server.ROUTES["/api/data/samples"]({"match": "没有这样的示例"})
        self.assertEqual(r["added"], [])
        self.assertEqual(self.names(), [SHAFT])
        r = server.ROUTES["/api/data/samples"]({})
        self.assertNotIn(SHAFT, r["added"])                    # 已经有的不重复放
        self.assertEqual(self.names().count(SHAFT), 1)
        want = set(samples.AUTO_NAMES) if HAVE_REPO else set(SIM_NAMES)
        self.assertEqual(set(self.names()), want)

    def test_ai_list_datasets_says_what_to_do(self):
        from spc_lab.studio import assistant
        r = assistant._t_list_datasets({})
        self.assertEqual(r["datasets"], [])
        self.assertIn("open_real_dataset", r["note"])
        self.assertIn("导入", r["note"])
        self.own_dataset()
        self.assertNotIn("note", assistant._t_list_datasets({}))

    def test_online_demo_keeps_examples(self):
        from spc_lab.studio import demo
        with mock.patch.object(demo, "apply_caps"):
            self.assertGreaterEqual(demo.boot()["added"], len(SIM_NAMES))
        self.assertIn(SHAFT, self.names())


class FrontendTests(unittest.TestCase):
    def test_static_wiring(self):
        js = (STATIC / "data.js").read_text(encoding="utf-8")
        for s in ("/api/data/examples/hide", "/api/data/examples/hide_all", "loadSampleData()",
                  "移除全部示例", "载入示例数据", "dp-exgroup", "{ match: e.name }"):
            self.assertIn(s, js)
        self.assertIn("loadSampleData({ match: value })", (STATIC / "explainers.js").read_text(encoding="utf-8"))
        self.assertIn("loadSampleData({ match: tpl.sample })", (STATIC / "flow.js").read_text(encoding="utf-8"))
        for s in ("移除全部示例", "移除", "示例数据", "用来练习的数据，不需要时可以移除"):
            self.assertIn(f'"{s}":', js)                       # 数据页自己的英文对照表
        for s in ("启动时自动", "下次打开也不再", "隐藏全部示例", "恢复内置示例"):
            self.assertNotIn(s, js)
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        # 内置真实数据集搬到“案例应用 → 真实数据集”（realcases.py / cases.js）；数据页只留一个指过去的提示
        self.assertNotIn('id="dpBuiltin"', html)
        self.assertIn('id="dpRealPointer"', html)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_node_check(self):
        for f in ("data.js", "common.js", "explainers.js", "flow.js", "i18n.js"):
            out = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, f + out.stderr)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_dataset_list_groups_examples(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_data_page import DATA_FAKE_DOM
        harness = textwrap.dedent("""
            const fs = require("fs"), vm = require("vm");
            const ctx = { console, setTimeout, JSON, Promise };
            vm.createContext(ctx);
            vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + "\\n" + fs.readFileSync(process.argv[3], "utf8") + `
              ;(async () => {
                const out = {};
                globalThis.confirm = () => true;
                setDatasets([{ id: "d1", name: "我的数据", source: "imported", rows: 3, cols: 1, meta: {} },
                             { id: "d2", name: "示例（模拟）：轴径，25 组 × 5 件", source: "simulated", rows: 125, cols: 2, meta: { sample: true } },
                             { id: "d3", name: "内置：光刻线宽（NIST 实测）", source: "imported", rows: 450, cols: 6, meta: { builtin: "nist_lithography" } },
                             { id: "d4", name: "示例（模拟）：月度产量（趋势+季节）", source: "simulated", rows: 96, cols: 2, meta: { sample: true, library_id: "lib_0123456789ab" } }]);
                const box = $("dsList");
                const group = box.children.find(c => c.id === "dsExamples");
                out.group = !!group; out.groupOpen = group && group.open;
                out.groupText = group ? group.textContent : "";
                out.ownText = box.children.filter(c => c !== group).map(c => c.textContent).join(" ");
                out.sum = $("dpListSum").textContent;
                const hideAll = group.all().find(e => e.tagName === "BUTTON" && e.textContent === "移除全部示例");
                await hideAll.onclick();
                console.log(JSON.stringify({ out, calls }));
              })().catch(e => { console.error(e.stack); process.exit(1); });`, ctx);
        """)
        tmp = tempfile.mkdtemp()
        try:
            dom, hf = os.path.join(tmp, "dom.js"), os.path.join(tmp, "h.js")
            Path(dom).write_text(DATA_FAKE_DOM, "utf-8")
            Path(hf).write_text(harness, "utf-8")
            res = subprocess.run(["node", hf, dom, str(STATIC / "data.js")], capture_output=True, text=True, timeout=30,
                                 cwd=tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            r = json.loads(res.stdout.strip().splitlines()[-1])
            o = r["out"]
            self.assertTrue(o["group"])
            self.assertFalse(o["groupOpen"])                    # 默认收起
            self.assertIn("轴径", o["groupText"])
            self.assertIn("光刻线宽", o["groupText"])
            self.assertNotIn("轴径", o["ownText"])
            self.assertIn("我的数据", o["ownText"])
            self.assertIn("月度产量", o["ownText"])             # 存进“我的数据集”的副本算自己的数据
            self.assertIn("2 份自己的数据", o["sum"])
            self.assertIn("/api/data/examples/hide_all {}", r["calls"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
