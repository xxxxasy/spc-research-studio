"""放宽“多图对比·带标签数据”和引擎的规模上限（feat3）：边界值、超限报错文字、结果抽稀、网页提示。"""
import json
import re
import shutil
import subprocess
import unittest
from collections import OrderedDict
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.engine import process as PR
from spc_lab.engine.process import ProcessSpec
from spc_lab.studio import compare
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
T2 = {"type": "library", "method": "hotelling_t2", "params": {}, "residual": False}


def _wide(p, n, seed=1, fault_every=None):
    """p 列独立正态 + 标签列 y：前 n//4 行正常，之后每段 50 行故障（第 1 列偏移 3）。"""
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, p))
    y = np.zeros(n)
    step = fault_every or max(200, n // 10)
    for a in range(n // 4, n - 50, step):
        X[a:a + 50, 0] += 3.0
        y[a:a + 50] = 1
    cols = OrderedDict((f"v{j + 1}", X[:, j].copy()) for j in range(p))
    cols["y"] = y
    return cols


class EngineLimitTests(unittest.TestCase):
    def test_process_dim_bounds(self):
        self.assertEqual(PR.MAX_DIM, 100)
        self.assertEqual(ProcessSpec(dim=52).dim, 52)          # 完整 TEP 的 52 个变量
        self.assertEqual(ProcessSpec(dim=PR.MAX_DIM).dim, PR.MAX_DIM)
        for bad in (0, PR.MAX_DIM + 1):
            with self.assertRaises(ValueError) as cm:
                ProcessSpec(dim=bad)
            self.assertEqual(str(cm.exception), "变量个数须为 1–100 的整数")

    def test_labeled_cols_not_above_engine(self):
        self.assertLessEqual(compare.MAX_COLS, PR.MAX_DIM)
        self.assertEqual((compare.MAX_ROWS, compare.MAX_COLS, compare.MAX_CELLS), (100000, 60, 5_000_000))


class LabeledLimitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds61 = STORE.add("61 列", _wide(61, 300), "simulated").id
        cls.ds60 = STORE.add("60 列", _wide(60, 600), "simulated").id

    @classmethod
    def tearDownClass(cls):
        for i in (cls.ds61, cls.ds60):
            try:
                STORE.remove(i)
            except Exception:
                pass

    def req(self, ds, p, **kw):
        r = {"mode": "labeled", "dataset": ds, "columns": [f"v{j + 1}" for j in range(p)], "label": "y",
             "charts": [T2], "target_arl0": 200, "n_cal": 200}
        r.update(kw)
        return r

    def test_too_many_columns_message(self):
        with self.assertRaises(InputError) as cm:
            compare.compare_api(self.req(self.ds61, 61))
        self.assertEqual(str(cm.exception), "最多监控 60 列，现在选了 61 列：请去掉一些列（例如恒定不变或重复的列）")
        self.assertEqual(cm.exception.field, "columns")

    def test_no_columns_message(self):
        with self.assertRaises(InputError) as cm:
            compare.compare_api(self.req(self.ds60, 0, columns=[]))
        self.assertEqual(str(cm.exception), "请选择 1–60 个数值列")

    def test_exactly_max_columns_runs(self):
        r = compare.compare_api(self.req(self.ds60, 60))
        self.assertEqual(len(r["columns"]), 60)
        x = r["results"][0]
        self.assertEqual(x["calibration_status"], "ok")
        # 60 个独立标准正态的 T²，ARL₀ = 200 时 h 为 χ²(60) 的 0.995 分位数 91.952（参数已知、正态时的精确值，文献表值）
        self.assertAlmostEqual(x["h"], 91.952, delta=0.6)
        self.assertGreaterEqual(x["segments_detected"], x["n_segments"] - 1)
        self.assertIn("scale", r)                      # 60 列 > 以前的 20 列：结果里有规模说明
        self.assertEqual(r["scale"]["cols"], 60)
        self.assertIn("数据较大（600 行 × 60 列）", r["scale"]["note"]["zh"])

    def test_cells_limit_message(self):
        with mock.patch.object(compare, "MAX_CELLS", 1000):
            with self.assertRaises(InputError) as cm:
                compare.compare_api(self.req(self.ds60, 2))
        self.assertEqual(str(cm.exception), "行数 × 列数最多 1,000 格，现在是 600 行 × 2 列 = 1,200 格（太大会占用过多内存）：请少选几列或只取需要的行")
        self.assertEqual(cm.exception.field, "columns")

    def test_small_data_has_no_scale_note(self):
        r = compare.compare_api(self.req(self.ds60, 3))
        self.assertNotIn("scale", r)
        self.assertEqual(r["stats"][0]["stride"], 1)
        self.assertEqual(len(r["stats"][0]["stat"]), 600)


class RowLimitTests(unittest.TestCase):
    """10 万行是上限：10 万行能算，10 万零 1 行报错；结果给网页的序列按间隔抽稀，报警点覆盖整段数据。"""

    @classmethod
    def setUpClass(cls):
        n = compare.MAX_ROWS
        rng = np.random.default_rng(5)
        x = rng.normal(size=n + 1)
        y = np.zeros(n + 1)
        for a in range(5000, n - 400, 4000):
            x[a:a + 300] += 4.0          # 每段 300 行，第一阶段 5000 行
            y[a:a + 300] = 1
        cls.big = STORE.add("10 万零 1 行", OrderedDict(x=x, y=y), "simulated").id
        cls.max = STORE.add("10 万行", OrderedDict(x=x[:n].copy(), y=y[:n].copy()), "simulated").id

    @classmethod
    def tearDownClass(cls):
        for i in (cls.big, cls.max):
            try:
                STORE.remove(i)
            except Exception:
                pass

    def test_too_many_rows_message(self):
        with self.assertRaises(InputError) as cm:
            compare.compare_api({"mode": "labeled", "dataset": self.big, "columns": ["x"], "label": "y",
                                 "charts": [{"type": "shewhart"}], "n_cal": 200})
        self.assertEqual(str(cm.exception), "数据最多 100,000 行，这份有 100,001 行：请只取需要的行（例如在数据中心筛选后另存），"
                                            "或把各次试验分成几份数据，用“多个试验一起评价”")
        self.assertEqual(cm.exception.field, "dataset")

    def test_max_rows_runs_and_is_thinned(self):
        r = compare.compare_api({"mode": "labeled", "dataset": self.max, "columns": ["x"], "label": "y",
                                 "charts": [{"type": "shewhart"}], "n_cal": 200, "target_arl0": 370})
        self.assertEqual(r["n_rows"], 100000)
        s = r["stats"][0]
        self.assertEqual(s["stride"], 50)
        self.assertEqual(len(s["stat"]), 2000)
        self.assertEqual(len(r["labels_stride"]), 2000)
        # 每段故障 300 行、偏移 4σ，几乎每点都报警：报警总数远多于 2000，网页只拿到抽稀后的，但要覆盖到最后一段
        self.assertGreater(s["n_alarms"], 2000)
        self.assertTrue(s["alarms_thinned"])
        self.assertLessEqual(len(s["alarms"]), compare.MAX_STAT_POINTS)
        self.assertGreater(max(s["alarms"]), 95000)
        self.assertEqual(s["alarms"], sorted(s["alarms"]))
        self.assertEqual(r["results"][0]["segments_detected"], r["results"][0]["n_segments"])
        self.assertIn("scale", r)
        self.assertIn("每 50 行取 1 点", r["scale"]["note"]["zh"])
        self.assertGreater(r["scale"]["seconds"], 0)


class ThinTests(unittest.TestCase):
    def test_keeps_few(self):
        a = np.array([3, 7, 9])
        self.assertEqual(compare._thin_alarms(a, 10).tolist(), [3, 7, 9])

    def test_one_per_bucket_then_even(self):
        a = np.arange(0, 100000, 2)                     # 5 万个报警
        t = compare._thin_alarms(a, 50)
        self.assertEqual(t.size, 2000)                  # 每 50 行一个
        self.assertEqual(t[0], 0)
        self.assertEqual(t[-1], 99950)
        b = np.arange(0, 1000000, 1)
        t2 = compare._thin_alarms(b, 10)                # 每间隔一个仍有 10 万个：再等间隔取 2000 个
        self.assertEqual(t2.size, compare.MAX_STAT_POINTS)
        self.assertEqual(t2[0], 0)
        self.assertEqual(t2[-1], 999990)

    def test_stride(self):
        self.assertEqual(compare._stat_stride(1999), 1)
        self.assertEqual(compare._stat_stride(20660), 10)
        self.assertEqual(compare._stat_stride(100000), 50)


class BatchCellsTests(unittest.TestCase):
    def test_batch_total_cells_message(self):
        a = STORE.add("试验甲", _wide(2, 400, seed=2), "simulated").id
        b = STORE.add("试验乙", _wide(2, 400, seed=3), "simulated").id
        try:
            with mock.patch.object(compare, "MAX_BATCH_CELLS", 1000):
                with self.assertRaises(InputError) as cm:
                    compare.compare_api({"mode": "labeled", "dataset": a, "batch": {"datasets": [b]},
                                         "columns": ["v1", "v2"], "label": "y", "charts": [T2], "n_cal": 200})
            self.assertEqual(str(cm.exception), "一起评价的数据太多：前 2 份的所选列合计已超过 1,000 格（行数 × 列数），"
                                                "会占用过多内存。请少选几个试验或几列，分几次评价")
            self.assertEqual(cm.exception.field, "batch")
        finally:
            for i in (a, b):
                STORE.remove(i)


@unittest.skipUnless(shutil.which("node"), "没有 node")
class ScaleNoteJsTests(unittest.TestCase):
    """cmpscale.js 的提示：常量与服务器一致；超过以前的规模给出用时估计，超过上限给出报错说明。"""

    def test_constants_match_server(self):
        js = (STATIC / "cmpscale.js").read_text("utf-8")
        m = re.search(r"const CMP_MAX_COLS = (\d+), CMP_MAX_ROWS = (\d+), CMP_MAX_CELLS = (\d+);", js)
        self.assertEqual(tuple(int(v) for v in m.groups()), (compare.MAX_COLS, compare.MAX_ROWS, compare.MAX_CELLS))
        m = re.search(r"const CMP_BIG_COLS = (\d+), CMP_BIG_ROWS = (\d+);", js)
        self.assertEqual(tuple(int(v) for v in m.groups()), (compare.BIG_COLS, compare.BIG_ROWS))
        html = (STATIC / "index.html").read_text("utf-8")
        self.assertLess(html.index("/static/cmp.js"), html.index("/static/cmpscale.js"))

    def run_js(self, calls):
        src = (STATIC / "cmpscale.js").read_text("utf-8")
        stub = ("const $ = () => null; const zhEn = (z, e) => z; let cmpDsCur = null;"
                "const METHODS = [{key: 'isolation_forest', family: 'ml', title: '孤立森林'}, {key: 'mewma', family: 'multivariate', title: 'MEWMA'}];"
                "const pickLang = (m, k) => m[k];")
        code = stub + src + f"\nconsole.log(JSON.stringify({calls}));"
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_levels_and_texts(self):
        ch = "[{type: 'library', method: 'mewma'}, {type: 'library', method: 'isolation_forest'}]"
        r = self.run_js(f"[cmpScaleInfo(5, 1000, {ch}), cmpScaleInfo(33, 20661, {ch}), cmpScaleInfo(61, 1000, {ch}),"
                        f" cmpScaleInfo(10, 100001, {ch}), cmpScaleInfo(60, 90000, {ch}), cmpScaleInfo(33, 20661, {ch}, 3)]")
        self.assertEqual([x["level"] for x in r], ["ok", "big", "over", "over", "over", "big"])
        self.assertEqual(r[0]["text"], "")
        self.assertIn("数据较大（20,661 行 × 33 列）：所选 2 张图大约要算", r[1]["text"])
        self.assertIn("其中最慢的是 孤立森林", r[1]["text"])
        self.assertIn("最多监控 60 列（现在选了 61 列）", r[2]["text"])
        self.assertIn("数据最多 100,000 行（这份有 100,001 行）", r[3]["text"])
        self.assertIn("行数 × 列数最多 5,000,000 格（现在 5,400,000 格）", r[4]["text"])
        self.assertIn("3 个试验一起评价", r[5]["text"])


if __name__ == "__main__":
    unittest.main()
