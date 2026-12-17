"""数据中心的数据预览（datapreview.py / datapreview.js）：每列概况（整列计算的类型、缺失率、均值 / 标准差或不同取值数、
小直方图），以及只影响预览的临时排序和筛选。"""
import json
import math
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from spc_lab.studio import datapreview as DP
from spc_lab.studio import server
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(server.__file__).resolve().parent / "static"
JS = (STATIC / "datapreview.js").read_text(encoding="utf-8")
CSS = (STATIC / "uxextra.css").read_text(encoding="utf-8")


class DataPreviewApiTests(unittest.TestCase):
    def setUp(self):
        x = np.arange(1000, dtype=float)
        x[[3, 10, 500]] = np.nan
        lab = [("A" if i % 3 == 0 else "B" if i % 3 == 1 else "Cxy") for i in range(1000)]
        lab[7] = ""
        flag = np.array([i % 2 for i in range(1000)], dtype=float)
        self.ds = STORE.add("预览测试", OrderedDict([("x", x), ("lab", lab), ("flag", flag)]), "simulated", {})
        self.addCleanup(lambda: STORE.remove(self.ds.id))

    def test_routes_registered(self):
        self.assertIs(server.ROUTES["/api/data/profile"], DP.data_profile)
        self.assertIs(server.ROUTES["/api/data/explore"], DP.data_explore)

    def test_profile_full_column(self):
        r = DP.data_profile({"dataset": self.ds.id})
        self.assertEqual(r["rows"], 1000)
        x, lab, flag = r["columns"]
        self.assertEqual((x["name"], x["kind"], x["n"], x["missing"]), ("x", "number", 997, 3))
        self.assertAlmostEqual(x["missing_rate"], 0.003)
        ok = np.delete(np.arange(1000.0), [3, 10, 500])
        self.assertAlmostEqual(x["mean"], ok.mean())
        self.assertAlmostEqual(x["sd"], ok.std(ddof=1))
        self.assertEqual(sum(x["hist"]["counts"]), 997)                    # 直方图覆盖整列，不只是前 100 行
        self.assertEqual(len(x["hist"]["counts"]), DP.HIST_BINS)
        self.assertEqual(x["distinct"], 997)
        self.assertEqual((lab["kind"], lab["missing"], lab["distinct"]), ("text", 1, 3))
        self.assertEqual(sum(c for _, c in lab["bars"]) + lab.get("other", 0), 999)
        self.assertEqual(lab["bars"][0][1], max(c for _, c in lab["bars"]))
        # 只有两种取值的数值列按取值画条形
        self.assertNotIn("hist", flag)
        self.assertEqual(flag["bars"], [[0.0, 500], [1.0, 500]])
        json.dumps(r)   # 能原样返回给网页（没有 NaN、numpy 类型）

    def test_profile_constant_and_empty(self):
        ds = STORE.add("常数", OrderedDict([("c", np.full(5, 2.0)), ("e", np.full(5, np.nan))]), "simulated", {})
        self.addCleanup(lambda: STORE.remove(ds.id))
        c, e = DP.data_profile({"dataset": ds.id})["columns"]
        self.assertEqual(c["bars"], [[2.0, 5]])
        self.assertEqual((e["n"], e["missing"], e["missing_rate"]), (0, 5, 1.0))
        self.assertNotIn("mean", e)

    def test_explore_filter_and_sort(self):
        r = DP.data_explore({"dataset": self.ds.id, "filters": [{"column": "x", "op": ">=", "value": "990"}]})
        self.assertEqual(r["total"], 10)
        self.assertEqual(r["all"], 1000)
        self.assertEqual(r["index"][0], 991)                         # 原始行号（从 1 起）
        self.assertEqual(r["columns"], ["x", "lab", "flag"])
        r = DP.data_explore({"dataset": self.ds.id, "filters": [{"column": "x", "op": "missing"}]})
        self.assertEqual(r["index"], [4, 11, 501])
        self.assertIsNone(r["rows"][0][0])
        r = DP.data_explore({"dataset": self.ds.id, "filters": [{"column": "lab", "op": "contains", "value": "xy"},
                                                                {"column": "x", "op": "<", "value": 30}]})
        self.assertEqual(r["total"], 10)
        self.assertTrue(all(row[1] == "Cxy" for row in r["rows"]))
        r = DP.data_explore({"dataset": self.ds.id, "filters": [{"column": "lab", "op": "!=", "value": "A"}]})
        self.assertEqual(r["total"], 1000 - 334 - 1)                  # 缺失的不算“不等于”
        # 降序排序，缺失值排在最后；只返回 limit 行
        r = DP.data_explore({"dataset": self.ds.id, "sort": {"column": "x", "desc": True}, "limit": 5})
        self.assertEqual([row[0] for row in r["rows"]], [999.0, 998.0, 997.0, 996.0, 995.0])
        self.assertEqual(r["total"], 1000)
        r = DP.data_explore({"dataset": self.ds.id, "sort": {"column": "x"}, "limit": 500,
                             "filters": [{"column": "x", "op": "<", "value": 20}]})
        self.assertEqual([row[0] for row in r["rows"]][:3], [0.0, 1.0, 2.0])
        r = DP.data_explore({"dataset": self.ds.id, "sort": {"column": "x"}, "filters": [{"column": "flag", "op": "=", "value": 1}],
                             "limit": 500})
        self.assertEqual(r["total"], 500)
        r = DP.data_explore({"dataset": self.ds.id, "sort": {"column": "lab", "desc": True}, "limit": 2})
        self.assertEqual([row[1] for row in r["rows"]], ["Cxy", "Cxy"])
        r = DP.data_explore({"dataset": self.ds.id, "sort": {"column": "lab"}, "limit": 500,
                             "filters": [{"column": "x", "op": "<=", "value": 8}]})
        labs = [row[1] for row in r["rows"]]
        self.assertEqual(labs[-1], "")                                # 缺失的文字也排最后
        self.assertEqual(labs[:-1], sorted(labs[:-1]))

    def test_explore_leaves_dataset_unchanged(self):
        before = list(self.ds.columns["lab"])
        DP.data_explore({"dataset": self.ds.id, "sort": {"column": "lab", "desc": True}})
        self.assertEqual(self.ds.columns["lab"], before)
        self.assertTrue(math.isnan(self.ds.columns["x"][3]))

    def test_explore_errors(self):
        bad = [
            {"filters": [{"column": "nope", "op": "=", "value": 1}]},
            {"filters": [{"column": "x", "op": "contains", "value": 1}]},
            {"filters": [{"column": "lab", "op": ">", "value": "A"}]},
            {"filters": [{"column": "x", "op": ">", "value": "abc"}]},
            {"filters": [{"column": "x", "op": "present"}] * (DP.MAX_FILTERS + 1)},
            {"filters": "x>1"},
            {"filters": ["x"]},
            {"sort": {"column": "nope"}},
            {"limit": 0},
        ]
        for extra in bad:
            with self.assertRaises(InputError, msg=str(extra)):
                DP.data_explore({"dataset": self.ds.id, **extra})
        with self.assertRaises(InputError):
            DP.data_profile({"dataset": "nope"})


class DataPreviewFrontendTests(unittest.TestCase):
    def test_wraps_preview_and_uses_apis(self):
        self.assertIn('typeof preview === "function"', JS)
        self.assertIn("preview = async function", JS)
        self.assertIn('"/api/data/profile"', JS)
        self.assertIn('"/api/data/explore"', JS)
        self.assertIn("只影响这里的预览，不改数据集", JS)
        self.assertIn("aria-sort", JS)

    def test_i18n_only_adds_missing_entries(self):
        self.assertIn("if (!(zh in I18N_DICT)) I18N_DICT[zh] = e", JS)
        self.assertNotIn("Object.assign(I18N_DICT", JS)

    def test_styles(self):
        for sel in (".dpx-strip", ".dpx-card", ".dpx-spark", ".dpx-fbar", ".dpx-chip", ".dpx-table th.dpx-sortable"):
            self.assertIn(sel, CSS)

    def test_data_js_untouched_hooks(self):
        data = (STATIC / "data.js").read_text(encoding="utf-8")
        self.assertIn("async function preview(id)", data)               # datapreview.js 包的是这个全局函数
        self.assertIn('out.append(el("h2", { style: "margin-top:10px" }, `前 ${r.rows.length} 行`));', data)


@unittest.skipUnless(shutil.which("node"), "需要 node")
class DataPreviewNodeTests(unittest.TestCase):
    def test_node_check(self):
        out = subprocess.run(["node", "--check", str(STATIC / "datapreview.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_wrap_and_helpers(self):
        harness = textwrap.dedent(r"""
            const fs = require("fs"), vm = require("vm");
            const ctx = { console, JSON, Promise, setTimeout };
            vm.createContext(ctx);
            vm.runInContext(`
              const I18N_DICT = { "数值": "Numeric (kept)" };
              let LANG = "zh"; let previewId = "d1";
              const document = { addEventListener() {}, createElementNS: (ns, t) => ({ t, kids: [], attrs: {},
                setAttribute(k, v) { this.attrs[k] = v; }, append(...x) { this.kids.push(...x); }, set textContent(v) { this.text = v; } }) };
              const $ = () => null; const el = () => ({}); const post = async () => ({});
              const seen = [];
              async function preview(id) { seen.push(id); return "orig"; }
            ` + fs.readFileSync(process.argv[2], "utf8") + `
              ;(async () => {
                const r = await preview("d1");
                const svg = DPX.sparkSvg({ hist: { lo: 0, hi: 4, counts: [1, 3, 0, 2] } });
                const cat = DPX.sparkSvg({ bars: [["A", 5], ["B", 1]], other: 2 });
                console.log(JSON.stringify({ r, seen, wrapped: preview.dpxWrapped === true,
                  keep: I18N_DICT["数值"], added: I18N_DICT["各列概况"],
                  nf: [DPX.nf(3), DPX.nf(1.23456789), DPX.nf(null), DPX.nf(0.00001234), DPX.nf(NaN)],
                  rects: svg.kids.filter(k => k.t === "rect").length, zero: svg.kids[2].attrs.height,
                  catRects: cat.kids.filter(k => k.t === "rect").map(k => k.attrs.class) }));
              })().catch(e => { console.error(e.stack); process.exit(1); });`, ctx);
        """)
        tmp = tempfile.mkdtemp()
        try:
            hf = Path(tmp) / "h.js"
            hf.write_text(harness, "utf-8")
            res = subprocess.run(["node", str(hf), str(STATIC / "datapreview.js")], capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr)
            o = json.loads(res.stdout.strip().splitlines()[-1])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(o["r"], "orig")                    # 原来的 preview 照常运行，返回值不变
        self.assertEqual(o["seen"], ["d1"])
        self.assertTrue(o["wrapped"])
        self.assertEqual(o["keep"], "Numeric (kept)")       # 已有译法不被覆盖
        self.assertEqual(o["added"], "Column overview")
        self.assertEqual(o["nf"], ["3", "1.235", "—", "1.23e-5", "—"])
        self.assertEqual(o["rects"], 4)
        self.assertEqual(o["zero"], "0.00")                 # 空的箱高度为 0
        self.assertEqual(o["catRects"], ["dpx-bar cat", "dpx-bar cat", "dpx-bar other"])


if __name__ == "__main__":
    unittest.main()
