"""feat1：真实案例（SKAB）重做时发现的界面缺口。

G1 一阶差分（可按组）；G2 慢漂移补偿写进结果和解读；G4/G5 用样本外参考数据校准、重抽样块长；
G10 误报按第一段故障前 / 后分开；监控从第一阶段之后重新开始；标准化空间直接算（不再白化后还原）；
因果数据设计的结构方程模型当作多图对比的模拟过程；一次超过 8 张图时加图那一刻就提示；AI 工具的参数。

期望值都按定义或公式自己算（χ² 分位数、非中心 χ² 尾概率、结构方程的协方差），不调被测函数。"""
import math
import os
import re
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from spc_lab.studio import api, compare
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(api.__file__).resolve().parent / "static"


def _add(name, cols, meta=None):
    return STORE.add(name, OrderedDict(cols), "imported", meta or {})


def _cleanup_feat1():
    """内存里最多放 30 份没保存的数据：每个用例结束删掉本文件建的（名字以 feat1- 开头，含整理出来的新数据）。"""
    for d in list(STORE.list()):
        if str(d.get("name", "")).startswith("feat1-"):
            STORE.remove(d["id"])


def setUpModule():
    _cleanup_feat1()


class _Clean(unittest.TestCase):
    def tearDown(self):
        _cleanup_feat1()


# ---------------------------------------------------------------- 独立的分布函数（不用 scipy、不用被测代码）
def _gamma_q(a, x):
    """正则化上不完全伽马函数 Q(a, x)，a 为整数或半整数（χ² 的自由度 / 2）。"""
    lx = math.log(x)
    if abs(a - round(a)) < 1e-12:
        n = int(round(a))
        return sum(math.exp(-x + i * lx - math.lgamma(i + 1)) for i in range(n))
    n = int(a - 0.5)                     # a = n + 1/2
    s = math.erfc(math.sqrt(x))
    for i in range(1, n + 1):
        s += math.exp(-x + (i - 0.5) * lx - math.lgamma(i + 0.5))
    return min(1.0, s)


def chi2_sf(h, k):
    return _gamma_q(k / 2.0, h / 2.0)


def ncx2_sf(h, k, lam):
    """非中心 χ²（自由度 k、非中心参数 λ）的尾概率：泊松混合 Σ e^{−λ/2}(λ/2)^j/j! · Q((k+2j)/2, h/2)。"""
    tot, w = 0.0, math.exp(-lam / 2)
    for j in range(120):
        tot += w * chi2_sf(h, k + 2 * j)
        w *= (lam / 2) / (j + 1)
    return tot


def chi2_ppf(p, k):
    lo, hi = 0.0, 200.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if 1 - chi2_sf(mid, k) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


class DistHelpers(_Clean):
    def test_helpers_against_closed_forms(self):
        # 自由度 2：P(χ² > h) = exp(−h/2)；自由度 1：2(1 − Φ(√h))
        self.assertAlmostEqual(chi2_sf(10.0, 2), math.exp(-5.0), places=12)
        self.assertAlmostEqual(chi2_sf(3.84145882, 1), 0.05, places=7)
        self.assertAlmostEqual(chi2_ppf(1 - 1 / 200, 3), 12.8381564, places=5)
        self.assertAlmostEqual(ncx2_sf(5.0, 3, 0.0), chi2_sf(5.0, 3), places=12)


# ====================================================================== G1 一阶差分
class DiffTests(_Clean):
    def test_diff_without_groups_drops_first_row(self):
        x = np.array([1.0, 4.0, 9.0, 16.0, np.nan, 36.0])
        ds = _add("feat1-差分", [("t", np.arange(1.0, 7.0)), ("x", x), ("lab", ["a", "b", "c", "d", "e", "f"])])
        r = api.data_transform({"dataset": ds.id, "op": "diff", "columns": ["x"]})
        new = STORE.get(r["dataset"]["id"])
        self.assertEqual(new.rows, 5)
        np.testing.assert_array_equal(new.columns["t"], [2, 3, 4, 5, 6])
        np.testing.assert_array_equal(new.columns["x"][:3], [3.0, 5.0, 7.0])
        self.assertTrue(np.isnan(new.columns["x"][3]) and np.isnan(new.columns["x"][4]))   # 本行或前一行缺失
        self.assertEqual(new.columns["lab"], ["b", "c", "d", "e", "f"])
        self.assertIn("删去了第 1 行", r["note"])
        self.assertIn("row 1 was dropped", r["note_en"])
        self.assertIn("删去了第 1 行", new.meta["op_note"])
        self.assertEqual(new.meta["from"], "feat1-差分")
        self.assertEqual(STORE.get(ds.id).rows, 6)            # 原数据不变

    def test_diff_by_group_drops_first_row_of_each_group(self):
        g = ["A", "A", "B", "B", "A", "B", "C"]
        x = np.array([1.0, 3.0, 10.0, 13.0, 6.0, 20.0, 5.0])
        ds = _add("feat1-分组差分", [("g", g), ("x", x), ("y", x * 2)])
        r = api.data_transform({"dataset": ds.id, "op": "diff", "columns": ["x", "y"], "group": "g"})
        new = STORE.get(r["dataset"]["id"])
        # A: 1,3,6 → 2,3；B: 10,13,20 → 3,7；C 只有一行 → 全删
        self.assertEqual(new.columns["g"], ["A", "B", "A", "B"])
        np.testing.assert_array_equal(new.columns["x"], [2.0, 3.0, 3.0, 7.0])
        np.testing.assert_array_equal(new.columns["y"], [4.0, 6.0, 6.0, 14.0])
        self.assertIn("3 组各删去本组的第一行，共删去 3 行", r["note"])

    def test_keep_original_and_errors(self):
        ds = _add("feat1-保留原列", [("g", np.array([1.0, 1, 2, 2])), ("x", np.array([1.0, 2, 4, 8])), ("s", ["a", "b", "c", "d"])])
        r = api.data_transform({"dataset": ds.id, "op": "diff", "columns": ["x"], "group": "g", "keep": True})
        new = STORE.get(r["dataset"]["id"])
        np.testing.assert_array_equal(new.columns["x"], [2.0, 8.0])
        np.testing.assert_array_equal(new.columns["x_diff"], [1.0, 4.0])
        with self.assertRaises(InputError):
            api.data_transform({"dataset": ds.id, "op": "diff", "columns": ["s"]})          # 文字列
        with self.assertRaises(InputError) as e:
            api.data_transform({"dataset": ds.id, "op": "diff", "columns": ["x", "g"], "group": "g"})
        self.assertIn("分组列", str(e.exception))
        with self.assertRaises(InputError):
            api.data_transform({"dataset": ds.id, "op": "diff", "columns": ["x"], "group": "没有这列"})
        one = _add("feat1-一行", [("x", np.array([1.0]))])
        with self.assertRaises(InputError):
            api.data_transform({"dataset": one.id, "op": "diff", "columns": ["x"]})

    def test_ui_and_ai_tool(self):
        html = (STATIC / "index.html").read_text("utf-8")
        for i in ("tfDiff", "tfGroup", "tfKeep"):
            self.assertIn(f'id="{i}"', html)
        js = (STATIC / "data.js").read_text("utf-8")
        self.assertIn('transform("diff"', js)
        for zh in ("所选列做一阶差分", "一阶差分的分组列（可不选）", "保留原列（差分放进新列“列名_diff”）"):
            self.assertIn(f'"{zh}":', js)
        from spc_lab.studio import assistant
        spec = next(t for t in assistant.TOOLS if t[0] == "transform_dataset")
        self.assertIn("diff", spec[2]["properties"]["op"]["enum"])
        self.assertIn("group", spec[2]["properties"])
        ds = _add("feat1-AI差分", [("x", np.array([1.0, 2.0, 4.0]))])
        out = spec[3]({"dataset": ds.id, "op": "diff", "columns": ["x"]})
        self.assertEqual(out["dataset"]["rows"], 2)


# ====================================================================== 带标签对比
def _mv_dataset(name, n, rng, shift_rows=None, shift=0.0, p=2, label=True, mean=0.0, scale=1.0):
    X = rng.standard_normal((n, p)) * scale + mean
    lab = np.zeros(n)
    if shift_rows is not None:
        a, b = shift_rows
        X[a:b, 0] += shift
        lab[a:b] = 1
    cols = [(f"v{j + 1}", X[:, j]) for j in range(p)]
    if label:
        cols.append(("fault", lab))
    return _add(name, cols)


T2 = {"type": "library", "method": "hotelling_t2"}


class ReferenceCalibrationTests(_Clean):
    def test_t2_limit_from_out_of_sample_reference_matches_chi2(self):
        # 参考数据：另外 4 份独立正态的“试验”，工况不同（均值、尺度不同），各按自己的均值和协方差标准化后
        # 和本数据一样是 N(0, I)，所以 T² 的控制限应接近 χ²₂ 的 1 − 1/200 分位数 = −2 ln(1/200)
        rng = np.random.default_rng(11)
        d = _mv_dataset("feat1-评价", 900, rng, (700, 900), 3.0)
        refs = [_mv_dataset(f"feat1-参考{i}", 5000, rng, mean=5.0 * i, scale=1.0 + i, label=False).id for i in range(4)]
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["v1", "v2"], "label": "fault",
                                 "charts": [T2], "target_arl0": 200, "calibration": "reference", "n_cal": 2000,
                                 "reference": {"datasets": refs}})
        want = -2 * math.log(1 / 200)
        h = r["results"][0]["h"]
        self.assertLess(abs(h - want), 0.8, (h, want))
        self.assertEqual(r["calibration"], "reference")
        self.assertEqual(r["reference"]["rows"], 20000)
        self.assertEqual(r["reference"]["n_pieces"], 4)
        self.assertEqual(r["reference"]["overlap"], 0)
        self.assertIn("样本外参考数据", r["calibration_note"]["zh"])
        self.assertIn("out-of-sample reference", r["calibration_note"]["en"])
        chk = " ".join(t for _, t in r["interpretation"]["zh"]["checks"])
        self.assertIn("样本外参考数据", chk)
        self.assertEqual(r["config"]["reference"]["datasets"], refs)

    def test_normal_only_drops_labelled_fault_rows_of_reference(self):
        rng = np.random.default_rng(12)
        d = _mv_dataset("feat1-评价2", 600, rng, (400, 600), 3.0)
        ref = _mv_dataset("feat1-带故障的参考", 6000, rng, (3000, 3400), 40.0)     # 400 行巨大偏移，标为故障
        base = {"mode": "labeled", "dataset": d.id, "columns": ["v1", "v2"], "label": "fault", "charts": [T2],
                "target_arl0": 200, "calibration": "reference", "n_cal": 1000}
        on = compare.compare_api({**base, "reference": {"datasets": [ref.id]}})
        off = compare.compare_api({**base, "reference": {"datasets": [ref.id], "normal_only": False}})
        self.assertEqual(on["reference"]["rows"], 5600)
        self.assertEqual(off["reference"]["rows"], 6000)
        self.assertLess(abs(on["results"][0]["h"] - (-2 * math.log(1 / 200))), 1.0)
        self.assertGreater(off["results"][0]["h"], on["results"][0]["h"] + 3)   # 混进故障行，限被抬高

    def test_same_dataset_needs_rows_and_errors(self):
        rng = np.random.default_rng(13)
        d = _mv_dataset("feat1-同一份", 1500, rng, (1200, 1500), 3.0)
        base = {"mode": "labeled", "dataset": d.id, "columns": ["v1", "v2"], "label": "fault", "charts": [T2],
                "target_arl0": 200, "calibration": "reference", "n_cal": 500, "phase1": 400}
        with self.assertRaises(InputError) as e:
            compare.compare_api({**base, "reference": {"datasets": [d.id]}})
        self.assertIn("行范围", str(e.exception))
        r = compare.compare_api({**base, "reference": {"datasets": [d.id], "rows": "1-400"}})
        self.assertEqual(r["reference"]["rows"], 400)
        self.assertEqual(r["reference"]["overlap"], 0)
        r2 = compare.compare_api({**base, "reference": {"datasets": [d.id], "rows": "1-400, 401-600"}})
        self.assertEqual(r2["reference"]["overlap"], 200)                          # 401–600 也是评价用的行
        cz = " ".join(r2["interpretation"]["zh"]["cautions"])
        self.assertIn("不是样本外的", cz)
        other = _add("feat1-少一列", [("v1", rng.standard_normal(300))])
        with self.assertRaises(InputError) as e:
            compare.compare_api({**base, "reference": {"datasets": [other.id]}})
        self.assertIn("v2", str(e.exception))
        with self.assertRaises(InputError):
            compare.compare_api({**base, "reference": {"datasets": [d.id], "rows": "5-2"}})
        with self.assertRaises(InputError):
            compare.compare_api({**base, "reference": {"datasets": [d.id], "rows": "1-99999"}})
        with self.assertRaises(InputError):
            compare.compare_api({**base, "reference": {}})
        with self.assertRaises(InputError):
            compare.compare_api({**base, "reference": {"datasets": [d.id], "rows": "1-400"}, "block": 0})

    def test_block_bootstrap_stays_inside_segments(self):
        W = np.arange(10, dtype=float)[:, None]
        lo = np.array([0] * 4 + [4] * 6)
        hi = np.array([4] * 4 + [10] * 6)
        draw = compare._Draw(W, 1, 1e9, np.random.default_rng(1), lo, hi)    # 块长极大：几乎从不跳
        draw.start(50)
        prev = draw.pos.copy()
        for _ in range(30):
            draw(50)
            nxt = draw.pos
            same_seg = lo[prev] == lo[nxt]
            self.assertTrue(np.all(same_seg))
            self.assertTrue(np.all((nxt == prev + 1) | ((prev + 1 == hi[prev]) & (nxt == lo[prev]))))
            prev = nxt.copy()

    def test_block_length_used_and_reported(self):
        rng = np.random.default_rng(14)
        d = _mv_dataset("feat1-块长", 900, rng, (700, 900), 3.0)
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["v1", "v2"], "label": "fault",
                                 "charts": [T2], "target_arl0": 100, "calibration": "empirical", "block": 25,
                                 "n_cal": 300})
        self.assertEqual(r["block"], 25)
        self.assertIn("平均块长 25", r["calibration_note"]["zh"])
        self.assertIn("平均块长 25", " ".join(t for _, t in r["interpretation"]["zh"]["checks"]))


class FalseAlarmSplitTests(_Clean):
    def _data(self):
        rng = np.random.default_rng(21)
        n = 500
        x = np.zeros(n)
        x[:100] = rng.standard_normal(100)          # 第一阶段
        x[[149, 249]] = 50.0                        # 故障前两个离群点（第 150、250 行）
        lab = np.zeros(n)
        lab[300:350] = 1
        x[300:350] = 50.0                           # 故障段 301–350
        x[[399, 419, 439]] = 50.0                   # 故障后三个离群点
        return _add("feat1-误报前后", [("x", x), ("fault", lab)])

    def test_split_counts_table_and_interpretation(self):
        d = self._data()
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["x"], "label": "fault",
                                 "charts": [{"type": "shewhart"}], "target_arl0": 370, "phase1": 100, "n_cal": 500})
        x = r["results"][0]
        self.assertEqual((x["false_alarms_pre"], x["n_ic_pre"]), (2, 200))
        self.assertEqual((x["false_alarms_post"], x["n_ic_post"]), (3, 150))
        self.assertEqual(x["false_alarms"], 5)
        self.assertAlmostEqual(x["false_alarm_rate_pre"], 0.01)
        self.assertAlmostEqual(x["false_alarm_rate_post"], 0.02)
        self.assertEqual(r["first_fault_row"], 301)
        self.assertEqual((r["n_ic_pre"], r["n_ic_post"]), (200, 150))
        lo, hi = x["false_alarm_ci_pre"]
        self.assertTrue(lo < 0.01 < hi)
        f = " ".join(r["interpretation"]["zh"]["findings"])
        self.assertIn("误报按故障前后分开", f)
        self.assertIn("故障前 2 次", f)
        self.assertIn("故障后 3 次", f)
        self.assertIn("2 before", " ".join(r["interpretation"]["en"]["findings"]))
        js = (STATIC / "cmpopts.js").read_text("utf-8")
        self.assertIn("function cmpFalseAlarmSplit", js)
        self.assertIn("cmpFalseAlarmSplit(r, out)", (STATIC / "cmp.js").read_text("utf-8"))
        self.assertIn("false_alarms_before_first_fault", (STATIC / "cmp.js").read_text("utf-8"))

    def test_no_prefault_points_hint(self):
        d = self._data()
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["x"], "label": "fault",
                                 "charts": [{"type": "shewhart"}], "target_arl0": 370, "n_cal": 300})
        self.assertEqual(r["n_ic_pre"], 0)
        self.assertIn("故障前没有留出评价用的正常点", " ".join(r["interpretation"]["zh"]["next"]))


class RestartAndStandardizeTests(_Clean):
    def test_restart_after_phase1(self):
        rng = np.random.default_rng(31)
        x = rng.standard_normal(400)
        x[90:100] += 2.5                     # 第一阶段末尾偏高：CUSUM 带着很大的状态进入监控段
        lab = np.zeros(400); lab[300:] = 1
        d = _add("feat1-重新开始", [("x", x), ("fault", lab)])
        req = {"mode": "labeled", "dataset": d.id, "columns": ["x"], "label": "fault",
               "charts": [{"type": "cusum", "k": 0.5}], "target_arl0": 370, "phase1": 100, "n_cal": 300}
        on = compare.compare_api({**req, "restart_phase2": True})
        off = compare.compare_api(req)
        mu, sd = x[:100].mean(), x[:100].std(ddof=1)
        z = (x[100] - mu) / sd
        want = max(0.0, z - 0.5, -z - 0.5)        # 新开始的 CUSUM 第一个点
        self.assertAlmostEqual(on["stats"][0]["stat"][100], want, places=4)
        self.assertNotAlmostEqual(off["stats"][0]["stat"][100], want, places=2)
        self.assertTrue(on["restart_phase2"])
        self.assertIn("重新开始", " ".join(t for _, t in on["interpretation"]["zh"]["checks"]))

    def test_standardized_input_is_exact(self):
        # PCA / 机器学习图的输入直接按 (X − μ)/σ 算：量化变量不会因为“白化再还原”多出 1e-13 量级的不同取值
        rng = np.random.default_rng(32)
        n = 600
        X = np.column_stack([np.round(rng.standard_normal(n) * 2) / 2, rng.standard_normal(n),
                             np.round(rng.standard_normal(n))])
        lab = np.zeros(n); lab[500:] = 1
        d = _add("feat1-量化", [("a", X[:, 0]), ("b", X[:, 1]), ("c", X[:, 2]), ("fault", lab)])
        seen = []
        orig = compare.run_with_restarts

        def spy(chart, x, h, process, restart_after=(), factory=None):
            seen.append(np.array(x, copy=True))
            return orig(chart, x, h, process, restart_after, factory)
        compare.run_with_restarts = spy
        try:
            compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["a", "b", "c"], "label": "fault",
                                 "charts": [{"type": "library", "method": "pca"}], "target_arl0": 200, "n_cal": 300})
        finally:
            compare.run_with_restarts = orig
        mu, sd = X[:500].mean(axis=0), X[:500].std(axis=0, ddof=1)
        np.testing.assert_allclose(seen[0], (X - mu) / sd, rtol=0, atol=1e-13)
        # 关键：量化变量的取值个数不变（以前白化再还原后，几个取值会变成上百个“不同”的值）
        for j in (0, 2):
            self.assertEqual(len(np.unique(seen[0][:, j])), len(np.unique(X[:, j])))


class DriftInterpretationTests(_Clean):
    def test_drift_written_into_checks(self):
        rng = np.random.default_rng(41)
        n = 1200
        X = rng.standard_normal((n, 2)) + np.linspace(0, 2, n)[:, None] * np.array([1.0, 0.0])
        lab = np.zeros(n); lab[1000:1100] = 1
        X[1000:1100, 1] += 4
        d = _add("feat1-漂移", [("v1", X[:, 0]), ("v2", X[:, 1]), ("fault", lab)])
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["v1", "v2"], "label": "fault",
                                 "charts": [T2], "target_arl0": 200, "phase1": 300, "n_cal": 300,
                                 "drift": {"columns": ["v1"], "time_constant": 200, "guard": 20, "clip": 3}})
        self.assertEqual(r["drift"]["columns"], ["v1"])
        chk = " ".join(t for _, t in r["interpretation"]["zh"]["checks"])
        self.assertIn("用了慢漂移补偿：v1（时间常数 200 点，保护期 20 点", chk)
        self.assertIn("Slow-drift compensation used on v1", " ".join(t for _, t in r["interpretation"]["en"]["checks"]))
        self.assertIn("慢漂移补偿", r["calibration_note"]["zh"])


class LabeledUiTests(_Clean):
    def test_controls_and_request_fields(self):
        html = (STATIC / "index.html").read_text("utf-8")
        for i in ("cmpRefDs", "cmpRefRows", "cmpRefStd", "cmpRefNormal", "cmpBlock", "cmpRestart", "cmpDriftOn",
                  "cmpDriftCols", "cmpDriftT", "cmpDriftG", "cmpDriftC"):
            self.assertIn(f'id="{i}"', html)
            self.assertTrue(re.search(rf'<label[^>]*for="{i}"|<label[^>]*>\s*<input id="{i}"', html), i)
        self.assertIn('<option value="reference">', html)
        self.assertIn('<script src="/static/cmpopts.js"></script>', html)
        self.assertLess(html.index("/static/cmp.js"), html.index("/static/cmpopts.js"))
        js = (STATIC / "cmpopts.js").read_text("utf-8")
        for k in ("req.block", "req.reference", "req.drift", "req.restart_phase2", "time_constant", "guard", "clip",
                  "standardize", "normal_only"):
            self.assertIn(k, js)
        cmp = (STATIC / "cmp.js").read_text("utf-8")
        self.assertIn("cmpLabeledOpts(req)", cmp)
        self.assertIn("cmpOptsSync(ds)", cmp)

    def test_every_new_label_has_english(self):
        html = (STATIC / "index.html").read_text("utf-8")
        js = (STATIC / "cmpopts.js").read_text("utf-8") + (STATIC / "data.js").read_text("utf-8") + \
            (STATIC / "i18n.js").read_text("utf-8")
        ids = ("cmpRefDs", "cmpRefRows", "cmpRefStd", "cmpBlock", "cmpDriftCols", "cmpDriftT", "cmpDriftG", "cmpDriftC",
               "cmpProc", "cmpCsModel", "cmpCsCols", "cmpCsRoot", "cmpCsType", "cmpCsMode", "cmpCsTau", "cmpCsPeriod",
               "tfGroup")
        for i in ids:
            m = re.search(rf'<label for="{i}">([^<]+)</label>', html)
            self.assertIsNotNone(m, i)
            self.assertIn(f'"{m.group(1)}"', js, f"{i} 的标签“{m.group(1)}”没有英文")
        for m in re.finditer(r'<option value="(?:reference|own|current|sim|causal|propagate|sensor)">([^<]+)</option>', html):
            self.assertIn(f'"{m.group(1)}"', js, m.group(1))

    def test_ai_tool_schema(self):
        from spc_lab.studio import assistant
        spec = next(t for t in assistant.TOOLS if t[0] == "compare_charts")
        props = spec[2]["properties"]
        self.assertIn("reference", props["calibration"]["enum"])
        for k in ("reference", "block", "drift", "restart_phase2", "causal", "batch"):
            self.assertIn(k, props)
        self.assertIn("causal", spec[1])


# ====================================================================== 因果模型作为过程
CHAIN = "x1 = e1\nx2 = 0.8*x1 + e2\nx3 = 0.5*x2 + e3"


class SemBatchTests(_Clean):
    def test_in_control_moments_match_structural_covariance(self):
        from spc_lab.engine import causal
        from spc_lab.engine.causal_batch import in_control_moments
        m = causal.parse_text(CHAIN)
        mom = in_control_moments(m, ["x1", "x2", "x3"], 5, chains=20, length=2500)
        # Σ = (I − B)⁻¹ (I − B)⁻ᵀ：var(x2) = 0.64 + 1，var(x3) = 0.25·1.64 + 1，cov(x1,x2) = 0.8，cov(x2,x3) = 0.82
        B = np.array([[0, 0, 0], [0.8, 0, 0], [0, 0.5, 0]])
        A = np.linalg.inv(np.eye(3) - B)
        np.testing.assert_allclose(mom["cov"], A @ A.T, atol=0.06)
        np.testing.assert_allclose(mom["mean"], 0, atol=0.03)

    def test_dynamic_model_variance(self):
        from spc_lab.engine import causal
        from spc_lab.engine.causal_batch import in_control_moments
        m = causal.parse_text("x1 = 0.6*x1[t-1] + e1\nx2 = x1 + e2")
        mom = in_control_moments(m, ["x1", "x2"], 3, chains=20, length=2500)
        v1 = 1 / (1 - 0.36)
        np.testing.assert_allclose(mom["cov"], [[v1, v1], [v1, v1 + 1]], rtol=0.06)

    def test_fault_terms_follow_definition(self):
        from spc_lab.engine import causal
        from spc_lab.engine.causal_batch import SemBatch
        m = causal.parse_text("x1 = e1\nx2 = x1 + e2")
        m.noise["x1"]["noise_sd"] = 0.0
        m.noise["x2"]["noise_sd"] = 0.0
        f = causal.parse_faults({"root": "x1", "type": "drift", "delta": 2.0, "tau": 3, "period": 4}, m, 100)
        sb = SemBatch(m, ["x1", "x2"], np.random.default_rng(1), f)
        sb.start(2)
        got = [sb()[0] for _ in range(6)]
        # 噪声标准差为 0 时 δ 按 1 个单位：t ≥ 3 时 x1 = 2·(t−3+1)/4，x2 = x1（沿方程传播）
        want = [0, 0, 0.5, 1.0, 1.5, 2.0]
        np.testing.assert_allclose([g[0] for g in got], want)
        np.testing.assert_allclose([g[1] for g in got], want)
        fs = causal.parse_faults({"root": "x1", "type": "mean_shift", "delta": 1.0, "tau": 1, "mode": "sensor"}, m, 100)
        sb = SemBatch(m, ["x1", "x2"], np.random.default_rng(1), fs)
        sb.start(1)
        np.testing.assert_allclose(sb()[0], [1.0, 0.0])     # 传感器故障不传到 x2


class CausalProcessCompareTests(_Clean):
    BASE = {"mode": "simulation", "causal": {"text": CHAIN},
            "charts": [T2, {"type": "library", "method": "mewma", "params": {"lam": 0.2}}],
            "target_arl0": 200, "n_cal": 2000, "n_val": 2000, "n_oc": 2000, "n_loc": 60, "seed": 3}

    def test_t2_limit_and_arl1_match_noncentral_chi2(self):
        r = compare.compare_api({**self.BASE, "fault": {"type": "mean_shift", "root": "x2", "deltas": [1.0, 1.5]}})
        t2 = r["results"][0]
        h = t2["h"]
        self.assertLess(abs(h - chi2_ppf(1 - 1 / 200, 3)), 0.5, h)
        self.assertLess(abs(t2["arl0"] - 200) / 200, 0.12, t2["arl0"])
        # 过程故障加在 x2 的方程里：创新只在 x2 上多了 δ，非中心参数 λ = δ²（Σ⁻¹ = (I−B)ᵀ(I−B)）
        for o in t2["oc"]:
            want = 1 / ncx2_sf(h, 3, o["delta"] ** 2)
            self.assertLess(abs(o["arl"] - want), 4 * o["mcse"] + 0.02 * want, (o["delta"], o["arl"], want))
        self.assertEqual(r["causal"]["root"], "x2")
        self.assertEqual(r["causal"]["descendants"], ["x2", "x3"])
        self.assertIn("因果模型", r["process"])
        chk = r["interpretation"]["zh"]["checks"][0][1]
        self.assertIn("故障「均值偏移」加在 x2 上，沿方程传播到下游变量", chk)
        self.assertIn("applied to x2", r["interpretation"]["en"]["checks"][0][1])
        # 定位：判到根因 x2 算对
        loc = r["localization"]
        self.assertEqual(loc["true_names"], ["x2"])
        acc = loc["by_delta"][1]["charts"][0]["accuracy"]
        self.assertGreater(acc, 0.6)
        self.assertEqual(r["config"]["fault"]["root"], "x2")

    def test_sensor_fault_noncentrality(self):
        r = compare.compare_api({**self.BASE, "charts": [T2], "n_loc": 0,
                                 "fault": {"type": "mean_shift", "root": "x2", "mode": "sensor", "deltas": [1.0]}})
        t2 = r["results"][0]
        # 只改 x2 的观测：d = (0, δ, 0)，λ = δ²·(Σ⁻¹)₂₂ = δ²·(1 + 0.5²)
        want = 1 / ncx2_sf(t2["h"], 3, 1.25)
        o = t2["oc"][0]
        self.assertLess(abs(o["arl"] - want), 4 * o["mcse"] + 0.02 * want, (o["arl"], want))
        self.assertIn("传感器故障", r["interpretation"]["zh"]["checks"][0][1])

    def test_root_not_monitored_and_tau(self):
        r = compare.compare_api({**self.BASE, "causal": {"text": CHAIN, "columns": ["x2", "x3"]}, "n_oc": 300,
                                 "n_cal": 500, "n_val": 500, "n_loc": 20,
                                 "fault": {"type": "mean_shift", "root": "x1", "tau": 30, "deltas": [2.0]}})
        self.assertEqual(r["metric"], "ced")
        self.assertEqual(r["tau"], 30)
        self.assertFalse(r["causal"]["root_monitored"])
        self.assertIsNone(r["localization"]["by_delta"][0]["charts"][0]["accuracy"])
        self.assertIn("没有被监控", " ".join(r["interpretation"]["zh"]["cautions"]))

    def test_dynamic_nonlinear_model_runs(self):
        txt = "x1 = 0.5*x1[t-1] + e1\nx2 = 0.4*x2[t-1] + tanh(x1) + e2"
        r = compare.compare_api({**self.BASE, "causal": {"text": txt}, "n_cal": 500, "n_val": 500, "n_oc": 300,
                                 "n_loc": 0, "fault": {"type": "drift", "root": "x1", "deltas": [1.0], "period": 20}})
        for x in r["results"]:
            self.assertLess(abs(x["arl0"] - 200) / 200, 0.25, x)
            self.assertIsNotNone(x["oc"][0]["arl"])

    def test_errors(self):
        for bad, word in ((({"type": "mean_shift", "root": "x9", "deltas": [1]}), "根因"),
                          (({"type": "sd_scale", "root": "x1", "deltas": [1]}), "故障类型"),
                          (({"type": "mean_shift", "root": "x1", "deltas": []}), "偏移量")):
            with self.assertRaises(InputError) as e:
                compare.compare_api({**self.BASE, "fault": bad})
            self.assertIn(word, str(e.exception))
        with self.assertRaises(InputError) as e:
            compare.compare_api({**self.BASE, "causal": {"text": CHAIN, "columns": ["x7"]},
                                 "fault": {"type": "mean_shift", "root": "x1", "deltas": [1]}})
        self.assertIn("x7", str(e.exception))
        with self.assertRaises(InputError):
            compare.compare_api({**self.BASE, "causal": {"text": "x1 = import(1)"},
                                 "fault": {"type": "mean_shift", "root": "x1", "deltas": [1]}})
        with self.assertRaises(InputError) as e:       # 3 个变量配单变量图
            compare.compare_api({**self.BASE, "charts": [{"type": "ewma", "lam": 0.1}],
                                 "fault": {"type": "mean_shift", "root": "x1", "deltas": [1]}})
        self.assertIn("多元", str(e.exception))

    def test_ui_wiring(self):
        html = (STATIC / "index.html").read_text("utf-8")
        for i in ("cmpProc", "cmpCausalBox", "cmpCsModel", "cmpCsCols", "cmpCsRoot", "cmpCsType", "cmpCsMode", "cmpCsTau",
                  "cmpCsPeriod"):
            self.assertIn(f'id="{i}"', html)
        cmp = (STATIC / "cmp.js").read_text("utf-8")
        self.assertIn("cmpCausalRequest(deltas)", cmp)
        js = (STATIC / "cmpopts.js").read_text("utf-8")
        self.assertIn("delete b.process", js)       # 没有 process 字段：界面线程的“单条路径”小图不会拿错过程去算
        self.assertIn('"/api/causal/parse"', js)
        from spc_lab.engine import causal
        opts = re.findall(r'<option value="(\w+)">', html[html.index('id="cmpCsType"'):html.index("</select>", html.index('id="cmpCsType"'))])
        self.assertEqual(tuple(opts), causal.FAULT_TYPES)


class ChartLimitHintTests(_Clean):
    def test_hint_constant_matches_backend_and_observer(self):
        js = (STATIC / "cmpopts.js").read_text("utf-8")
        m = re.search(r"const CMP_MAX_CHARTS = (\d+);", js)
        self.assertEqual(int(m.group(1)), api.LIMITS["charts"])
        self.assertIn('new MutationObserver(chartLimitHint).observe(charts, { childList: true })', js)
        self.assertIn("一次最多比较 ${CMP_MAX_CHARTS} 张", js)


# ====================================================================== 其余缺口
class OtherGapTests(_Clean):
    def test_g11_phase1_only_first_rows(self):
        from spc_lab.studio import analysis
        rng = np.random.default_rng(51)
        X = rng.standard_normal((600, 3)); X[400:, 0] += 3
        ds = _add("feat1-第一阶段前几行", [("a", X[:, 0]), ("b", X[:, 1]), ("c", X[:, 2])])
        cut = _add("feat1-截出前399行", [("a", X[:399, 0]), ("b", X[:399, 1]), ("c", X[:399, 2])])
        base = {"columns": ["a", "b", "c"], "method": "hotelling", "phase": "phase1"}
        r = analysis.multivariate({**base, "dataset": ds.id, "phase1_rows": 399})
        ref = analysis.multivariate({**base, "dataset": cut.id})
        self.assertEqual(len(r["t2"]), 399)
        np.testing.assert_allclose(r["t2"], ref["t2"])
        self.assertEqual(r["ucl"], ref["ucl"])
        self.assertEqual(r["input"]["phase1_rows"], 399)
        with self.assertRaises(InputError):
            analysis.multivariate({**base, "dataset": ds.id, "phase1_rows": 2})
        html = (STATIC / "index.html").read_text("utf-8")
        self.assertIn('id="msaP1Rows"', html)
        self.assertIn("req.phase1_rows", (STATIC / "msa.js").read_text("utf-8"))

    def test_g3_selfcheck_controls(self):
        html = (STATIC / "index.html").read_text("utf-8")
        for i in ("alSimCheck", "alGroups"):
            self.assertIn(f'id="{i}"', html)
        js = (STATIC / "alarm.js").read_text("utf-8")
        self.assertIn("req.similar_check = true", js)
        self.assertIn("req.label_groups = groups", js)
        self.assertIn("alSelfCheckTable", js)
        from spc_lab.studio import assistant
        props = next(t for t in assistant.TOOLS if t[0] == "explain_alarm")[2]["properties"]
        self.assertIn("similar_check", props)
        self.assertIn("label_groups", props)

    def test_alarm_plot_axis_capped(self):
        js = (STATIC / "alarm.js").read_text("utf-8")
        self.assertIn("4 * r.limit", js)
        self.assertIn("纵轴截在 4 倍控制限", js)

    def test_single_segment_headline_does_not_rank(self):
        rng = np.random.default_rng(52)
        x = rng.standard_normal(500); lab = np.zeros(500); lab[400:450] = 1; x[400:450] += 2.5
        d = _add("feat1-一段故障", [("x", x), ("fault", lab)])
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["x"], "label": "fault",
                                 "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}], "n_cal": 300})
        h = r["interpretation"]["zh"]["headline"]
        self.assertIn("只有 1 段故障", h)
        self.assertNotIn("排在第一", h)
        self.assertIn("Only one fault segment", r["interpretation"]["en"]["headline"])


class BatchTests(_Clean):
    """G6：多个试验一起做（带标签对比），可选留一法参考数据（其余各试验的第一阶段）。"""

    def _trials(self, tag):
        ids = []
        for k in range(3):
            rng = np.random.default_rng(300 + k)
            n = 500
            x = np.zeros(n); x[:100] = rng.standard_normal(100)
            lab = np.zeros(n); lab[300:350] = 1; x[300:350] = 50.0
            x[[150 + 40 * j for j in range(k + 1)]] = 50.0
            x[420] = 50.0
            ids.append(_add(f"feat1-{tag}-试验{k}", [("x", x), ("fault", lab)]).id)
        return ids

    def test_totals_match_sum_of_runs(self):
        ids = self._trials("合计")
        ch = [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}]
        r = compare.compare_api({"mode": "labeled", "dataset": ids[0], "batch": {"datasets": ids[1:] + [ids[0]]},
                                 "columns": ["x"], "label": "fault", "charts": ch, "phase1": 100, "n_cal": 300})
        self.assertEqual(r["mode"], "labeled_batch")
        self.assertEqual(r["n_trials"], 3)                  # 当前数据在列表里重复出现只算一次
        for x in r["results"]:
            self.assertEqual((x["segments_detected"], x["n_segments"]), (3, 3))
            self.assertEqual((x["false_alarms_pre"], x["n_ic_pre"]), (6, 600))
            self.assertEqual((x["false_alarms_post"], x["n_ic_post"]), (3, 450))
            self.assertEqual(x["trials"], 3)
        per = {t["dataset"]: t for t in r["trials"]}
        for k in range(3):
            t = per[f"feat1-合计-试验{k}"]
            self.assertTrue(all(x["false_alarms_pre"] == k + 1 for x in t["results"]))
        self.assertIn("3/3 个试验完成", r["interpretation"]["zh"]["checks"][0][1])
        self.assertIn("故障前误报 6 次", " ".join(r["interpretation"]["zh"]["findings"]))

    def test_leave_one_out_reference_uses_other_runs_phase1(self):
        ids = self._trials("留一")
        seen = []
        orig = compare._reference_library

        def spy(req, ds, *a, **k):
            seen.append((ds.id, dict(req["reference"]["rows_by"])))
            return orig(req, ds, *a, **k)
        compare._reference_library = spy
        try:
            r = compare.compare_api({"mode": "labeled", "dataset": ids[0], "batch": {"datasets": ids[1:]}, "columns": ["x"],
                                     "label": "fault", "charts": [{"type": "shewhart"}], "n_cal": 300,
                                     "calibration": "reference", "reference": {"others": True}})
        finally:
            compare._reference_library = orig
        self.assertEqual(len(seen), 3)
        for did, rows_by in seen:
            self.assertNotIn(did, rows_by)                        # 自己不进自己的校准
            self.assertEqual(set(rows_by), set(ids) - {did})
            self.assertTrue(all(v == "1-300" for v in rows_by.values()))   # 第一阶段 = 第一个故障之前（300 行）
        self.assertTrue(r["reference_others"])
        self.assertIn("其余各试验的第一阶段", r["interpretation"]["zh"]["checks"][1][1])

    def test_errors(self):
        ids = self._trials("报错")
        base = {"mode": "labeled", "dataset": ids[0], "columns": ["x"], "label": "fault", "charts": [{"type": "shewhart"}]}
        with self.assertRaises(InputError):
            compare.compare_api({**base, "batch": {"datasets": [ids[0]]}})       # 只有一份数据：至少要两份
        with self.assertRaises(InputError):
            compare.compare_api({**base, "batch": {"datasets": ids[1:]}, "reference": {"others": True}})   # 校准方式不对
        bad = _add("feat1-报错-没有x", [("y", np.zeros(50)), ("fault", np.zeros(50))])
        r = compare.compare_api({**base, "batch": {"datasets": [ids[1], bad.id]}, "phase1": 100, "n_cal": 200})
        self.assertEqual(r["n_done"], 2)
        self.assertIn("error", next(t for t in r["trials"] if t["dataset"] == "feat1-报错-没有x"))
        self.assertIn("没有完成", " ".join(r["interpretation"]["zh"]["cautions"]))

    def test_ui_wiring(self):
        html = (STATIC / "index.html").read_text("utf-8")
        for i in ("cmpBatchDs", "cmpRefOthers"):
            self.assertIn(f'id="{i}"', html)
        js = (STATIC / "cmpopts.js").read_text("utf-8")
        self.assertIn("req.batch = { datasets: batch }", js)
        self.assertIn("others: part", js)          # feat2：p1（第一阶段）或 oos（故障前的样本外数据）
        cmp = (STATIC / "cmp.js").read_text("utf-8")
        self.assertIn('r.mode === "labeled_batch" && typeof cmpRenderBatch === "function"', cmp)
        self.assertIn('r.mode === "labeled_batch" && typeof cmpBatchCsv === "function"', cmp)


if __name__ == "__main__":
    unittest.main()
