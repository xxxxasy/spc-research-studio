"""按时间合并几份数据（engine/timemerge.py、studio/timemerge_api.py、接口 /api/data/time_merge、AI 工具 merge_by_time）。

期望值都在测试里自己算：时间用 calendar.timegm 把手写的 UTC 时刻换成秒，区间用整数除法分，汇总用 numpy 的
mean / median / min / max 或直接写出数字，不调被测的函数两次来互相对照。"""
import calendar
import json
import math
import unittest
from unittest import mock

import numpy as np

from spc_lab.engine import timemerge as TM
from spc_lab.studio import ai_tools, assistant, server, timemerge_api
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

try:
    from zoneinfo import ZoneInfo
    ZoneInfo("America/New_York")
    HAVE_TZDATA = True
except Exception:   # noqa: BLE001
    HAVE_TZDATA = False

CJK = "\u4e00"


def utc(y, mo, d, h=0, mi=0, s=0.0):
    """手写的 UTC 时刻 → 秒（独立于被测代码）。"""
    return calendar.timegm((y, mo, d, h, mi, 0, 0, 0, 0)) + s


def merge(req):
    r = timemerge_api.time_merge(req)
    return r, STORE.get(r["dataset"]["id"])


class Base(unittest.TestCase):
    def setUp(self):
        STORE.clear()

    def tearDown(self):
        STORE.clear()

    def assertChinese(self, ctx):
        msg = str(ctx.exception)
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in msg), msg)
        return msg


# ====================================================================== 时区和读时间
class TimeZones(Base):
    def test_fixed_offsets_and_names(self):
        self.assertEqual(TM.parse_tz("UTC").utcoffset(None).total_seconds(), 0)
        self.assertEqual(TM.parse_tz("").utcoffset(None).total_seconds(), 0)
        for spec, sec in (("+08:00", 8 * 3600), ("UTC+8", 8 * 3600), ("GMT-05:30", -(5 * 3600 + 1800)), ("+0545", 5 * 3600 + 2700),
                          ("-03", -3 * 3600), ("北京时间", 8 * 3600)):
            self.assertEqual(TM.parse_tz(spec).utcoffset(None).total_seconds(), sec, spec)
        with self.assertRaises(TM.MergeError) as c:
            TM.parse_tz("Mars/Olympus")
        self.assertChinese(c)
        with self.assertRaises(TM.MergeError):
            TM.parse_tz("+15:00")

    def test_fixed_offsets_work_without_tz_database(self):
        """没有时区数据库（zoneinfo 认不出任何地区名）时：固定时差照样能用，地区名给出中文说明。"""
        import zoneinfo

        def no_db(name):
            raise zoneinfo.ZoneInfoNotFoundError(name)
        with mock.patch("zoneinfo.ZoneInfo", side_effect=no_db):
            tz = TM.parse_tz("+08:00")
            t, _own, _odd = TM.parse_text_time("2026-01-03 08:00:00", tz)
            self.assertEqual(t, utc(2026, 1, 3, 0, 0))
            with self.assertRaises(TM.MergeError) as c:
                TM.parse_tz("Asia/Shanghai")
            self.assertIn("固定时差", self.assertChinese(c))

    def test_text_formats(self):
        tz8 = TM.parse_tz("+08:00")
        cases = [
            ("2026-01-03 08:30", utc(2026, 1, 3, 0, 30)),
            ("2026-01-03 08:30:15", utc(2026, 1, 3, 0, 30, 15)),
            ("2026/1/3 8:30:15", utc(2026, 1, 3, 0, 30, 15)),
            ("2026-01-03T08:30:15.250", utc(2026, 1, 3, 0, 30, 15.25)),
            ("2026-01-03", utc(2026, 1, 2, 16, 0)),                      # 只有日期：当地零点
            ("2026-01-03T08:30:15Z", utc(2026, 1, 3, 8, 30, 15)),         # 自带时区的按自带的
            ("2026-01-03T08:30:15+0000", utc(2026, 1, 3, 8, 30, 15)),
            ("2026-01-03 10:30:15-02:00", utc(2026, 1, 3, 12, 30, 15)),
        ]
        p = TM.parse_time_column([c[0] for c in cases] + ["昨天", "", "2026-13-40 00:00"], "auto", tz8)
        for (txt, want), got in zip(cases, p.t):
            self.assertAlmostEqual(got, want, places=6, msg=txt)
        self.assertEqual(p.bad, 3)
        self.assertEqual(p.bad_rows, [9, 10, 11])
        self.assertEqual(p.own_zone, 3)
        self.assertTrue(np.isnan(p.t[-3:]).all())

    def test_numeric_units(self):
        p = TM.parse_time_column(np.array([1767225600.0, 1767225660.5, np.nan]), "epoch_s", numeric=True)
        self.assertEqual(p.t[0], utc(2026, 1, 1))
        self.assertEqual(p.t[1], utc(2026, 1, 1, 0, 1, 0.5))
        self.assertEqual(p.bad, 1)
        p = TM.parse_time_column(np.array([1767225600000.0]), "epoch_ms", numeric=True)
        self.assertEqual(p.t[0], utc(2026, 1, 1))
        # 从起点算的分钟，起点按这份数据的时区理解
        p = TM.parse_time_column(np.array([0.0, 1.5, 90.0]), "elapsed_min", TM.parse_tz("+08:00"), "2026-01-03 08:00:00", numeric=True)
        np.testing.assert_allclose(p.t, [utc(2026, 1, 3), utc(2026, 1, 3, 0, 1, 30), utc(2026, 1, 3, 1, 30)])
        self.assertFalse(p.relative)
        p = TM.parse_time_column(np.array([0.0, 2.0]), "elapsed_h", numeric=True)
        self.assertTrue(p.relative)
        np.testing.assert_allclose(p.t, [0.0, 7200.0])
        with self.assertRaises(TM.MergeError) as c:
            TM.parse_time_column(np.array([1.0, 2.0]), "auto", numeric=True)
        self.assertIn("单位", self.assertChinese(c))
        with self.assertRaises(TM.MergeError) as c:
            TM.parse_time_column(np.array([1767225600000.0]), "epoch_s", numeric=True)   # 其实是毫秒
        self.assertIn("毫秒", self.assertChinese(c))

    @unittest.skipUnless(HAVE_TZDATA, "这台机器没有时区数据库")
    def test_named_zone_with_daylight_saving(self):
        ny = TM.parse_tz("America/New_York")
        p = TM.parse_time_column(["2026-01-15 12:00", "2026-07-15 12:00", "2026-03-08 02:30", "2026-11-01 01:30"], "auto", ny)
        self.assertEqual(p.t[0], utc(2026, 1, 15, 17))     # 冬天 UTC−5
        self.assertEqual(p.t[1], utc(2026, 7, 15, 16))     # 夏天 UTC−4
        self.assertEqual(p.dst_ambiguous, 2)               # 3 月 8 日 2:30 不存在，11 月 1 日 1:30 出现两次
        self.assertEqual(p.t[3], utc(2026, 11, 1, 5, 30))  # 按切换前（夏令时，UTC−4）


# ====================================================================== 钟差和检查
class ClockAndChecks(Base):
    def test_clock_offset_and_piecewise(self):
        t = np.array([100.0, 200.0, 300.0, 400.0, np.nan])
        out, segs = TM.apply_clock(t, 40.0)
        np.testing.assert_allclose(out[:4], [60, 160, 260, 360])
        out, segs = TM.apply_clock(t, 40.0, [{"from_row": 3, "fast_by": -10}])
        np.testing.assert_allclose(out[:4], [60, 160, 310, 410])
        self.assertEqual(segs, [{"from_row": 3, "fast_by": -10.0}])
        base = utc(2026, 1, 3)
        t2 = base + np.array([0.0, 60, 120, 180])
        out, segs = TM.apply_clock(t2, 0.0, [{"from_time": "2026-01-03 00:02:00", "fast_by": 30}])
        np.testing.assert_allclose(out, base + np.array([0.0, 60, 90, 150]))
        self.assertEqual(segs[0]["rows"], 2)
        for bad in ([{"from_row": 9, "fast_by": 1}], [{"fast_by": 1}], [{"from_row": 1}], ["x"]):
            with self.assertRaises(TM.MergeError) as c:
                TM.apply_clock(t, 0.0, bad)
            self.assertChinese(c)

    def test_clock_jump_duplicates_and_gaps_are_reported(self):
        # 行号从 1 数：第 4 行比第 3 行早（钟被往回拨），第 6、7 行时间相同，第 9–10 行之间空了很久；第 5 行读不出
        t = np.array([0, 10, 20, 5, np.nan, 30, 30, 40, 50, 5000, 5010, 5020], dtype=float)
        s = TM.scan_times(t)
        self.assertEqual(s["n_backwards"], 1)
        self.assertEqual(s["backwards"][0]["rows"], [3, 4])
        self.assertEqual(s["backwards"][0]["seconds"], 15.0)
        self.assertIn("倒退", s["backwards"][0]["text"])
        self.assertEqual([d["rows"] for d in s["duplicates"]], [[6, 7]])
        # 5 出现两次（第 4 行与第 …）不相邻的不算相邻重复，但算进重复时间戳的总数：30 两次、5 一次也没有重复 → 1 个
        self.assertEqual(s["n_duplicate"], 1)
        self.assertEqual(s["n_gaps"], 1)
        self.assertEqual(s["gaps"][0]["rows"], [9, 10])
        self.assertFalse(s["sorted"])

    def test_stuck_sensor(self):
        v = np.array([1, 2, 3, 3, 3, 3, 3, 4, 5, 5, np.nan, 5, 5, 5, 7], dtype=float)
        w, n = TM.scan_stuck("温度", v, 5)
        self.assertEqual(n, 1)
        self.assertEqual(w[0]["rows"], [3, 7])
        self.assertEqual(w[0]["length"], 5)
        self.assertEqual(w[0]["value"], 3.0)
        w, n = TM.scan_stuck("温度", v, 3)      # 缺失值打断连续：第 9–10 行两个、第 12–14 行三个
        self.assertEqual([x["rows"] for x in w], [[3, 7], [12, 14]])
        self.assertEqual(TM.scan_stuck("温度", v, 0), ([], 0))


# ====================================================================== 合并（接口层，含新数据集）
class MergeTests(Base):
    def setUp(self):
        super().setUp()
        # 甲：本地时间 +08:00，钟准；两列（乙列有一个缺失）
        self.a_times = ["2026-01-03 08:00:00", "2026-01-03 08:00:20", "2026-01-03 08:00:40", "2026-01-03 08:01:00",
                        "2026-01-03 08:01:30", "2026-01-03 08:02:10", "坏时间"]
        self.a_true = [utc(2026, 1, 3, 0, 0, s) for s in (0, 20, 40, 60, 90, 130)]
        self.a_x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 99.0])
        self.a_y = np.array([10.0, np.nan, 14.0, 16.0, 18.0, 20.0, 99.0])
        self.A = STORE.add("甲记录仪", {"time": self.a_times, "x": self.a_x.copy(), "y": self.a_y.copy()}, "imported")
        # 乙：写的是 UTC，但钟快了 40 分钟；列名 x 和甲重名
        self.b_times = ["2026-01-03T00:40:05Z", "2026-01-03T00:40:50Z", "2026-01-03T00:41:10Z", "2026-01-03T00:42:30Z"]
        self.b_true = [utc(2026, 1, 3, 0, 0, s) for s in (5, 50, 70, 150)]
        self.b_x = np.array([100.0, 200.0, 300.0, 400.0])
        self.B = STORE.add("乙记录仪", {"ts": list(self.b_times), "x": self.b_x.copy()}, "imported")
        self.inputs = [{"dataset": self.A.id, "time_column": "time", "tz": "+08:00"},
                       {"dataset": self.B.id, "time_column": "ts", "tz": "UTC", "fast_by": 40, "fast_unit": "min",
                        "prefix": "乙_"}]

    def expected_bins(self, times, vals, lo, b, nb, how):
        out = np.full(nb, np.nan)
        cnt = np.zeros(nb)
        groups = {}
        for t, v in zip(times, vals):
            k = int((t - lo) // b)
            if math.isfinite(v):
                groups.setdefault(k, []).append(v)
                cnt[k] += 1
        f = {"mean": np.mean, "median": np.median, "min": np.min, "max": np.max, "first": lambda g: g[0], "last": lambda g: g[-1]}[how]
        for k, g in groups.items():
            out[k] = f(np.array(g))
        return out, cnt

    def test_bins_each_aggregation_and_counts(self):
        lo = utc(2026, 1, 3)
        for how in TM.AGGS:
            r, d = merge({"inputs": self.inputs, "mode": "bin", "bin": 1, "bin_unit": "min", "agg": how})
            self.assertEqual(d.columns["时间"], ["2026-01-03T00:00:00Z", "2026-01-03T00:01:00Z", "2026-01-03T00:02:00Z"], how)
            ex, _ = self.expected_bins(self.a_true, self.a_x[:6], lo, 60, 3, how)
            np.testing.assert_allclose(d.columns["x"], ex, err_msg=how)
            ey, _ = self.expected_bins(self.a_true, self.a_y[:6], lo, 60, 3, how)
            np.testing.assert_allclose(d.columns["y"], ey, err_msg=how)
            eb, cb = self.expected_bins(self.b_true, self.b_x, lo, 60, 3, how)
            np.testing.assert_allclose(d.columns["乙_x"], eb, err_msg=how)
        # 手算核对一遍平均值：第一分钟甲 x = (1+2+3)/3，乙 = (100+200)/2
        r, d = merge({"inputs": self.inputs, "bin": 1, "bin_unit": "min"})
        np.testing.assert_allclose(d.columns["x"], [2.0, 4.5, 6.0])
        np.testing.assert_allclose(d.columns["y"], [12.0, 17.0, 20.0])      # 缺失的不算
        np.testing.assert_allclose(d.columns["乙_x"], [150.0, 300.0, 400.0])
        # 有效读数个数：甲是“至少一列有值”的行数
        np.testing.assert_allclose(d.columns["甲记录仪有效读数个数"], [3, 2, 1])
        np.testing.assert_allclose(d.columns["乙记录仪有效读数个数"], [2, 1, 1])
        rep = r["report"]
        self.assertEqual(rep["rows_out"], 3)
        self.assertIn("起点", rep["bin_label"])
        a, b = rep["inputs"]
        self.assertEqual((a["rows_read"], a["rows_unparseable"], a["rows_used"]), (7, 1, 6))
        self.assertEqual(a["bad_rows"], [7])
        self.assertEqual(b["fast_by_s"], 2400.0)
        self.assertEqual(rep["missing_rate"], {"x": 0.0, "y": 0.0, "乙_x": 0.0})

    def test_bins_local_alignment_and_output_zone(self):
        r, d = merge({"inputs": self.inputs, "bin": 1, "bin_unit": "h", "tz_out": "+05:30"})
        # +05:30 的整点：本地 05:00 = UTC 23:30（前一天），第一批读数在 UTC 00:00 → 落在本地 05:00–06:00
        self.assertEqual(d.columns["时间"], ["2026-01-03T05:00:00+05:30"])
        self.assertEqual(float(d.columns["甲记录仪有效读数个数"][0]), 6)

    def test_min_readings_rule(self):
        r, d = merge({"inputs": self.inputs, "bin": 1, "bin_unit": "min", "min_count": 2})
        np.testing.assert_allclose(d.columns["x"], [2.0, 4.5, np.nan])
        np.testing.assert_allclose(d.columns["乙_x"], [150.0, np.nan, np.nan])
        np.testing.assert_allclose(d.columns["甲记录仪有效读数个数"], [3, 2, 1])   # 计数照实写
        a, b = r["report"]["inputs"]
        self.assertEqual((a["bins_below_min"], b["bins_below_min"]), (1, 2))
        self.assertAlmostEqual(r["report"]["missing_rate"]["乙_x"], 2 / 3)

    def test_asof_tolerance_and_direction(self):
        # 甲的 6 个时间：0、20、40、60、90、130 秒；乙校正后：5、50、70、150 秒
        r, d = merge({"inputs": self.inputs, "mode": "asof", "tolerance": 15, "tolerance_unit": "s"})
        self.assertEqual(len(d.columns["时间"]), 6)
        np.testing.assert_allclose(d.columns["x"], [1, 2, 3, 4, 5, 6])
        # 最近：0→5（5 秒）、20→5（15 秒，刚好在容许内）、40→50（10）、60→50 与 70 一样近取早的 50、90→无（20 秒）、130→无（20）
        np.testing.assert_allclose(d.columns["乙_x"], [100, 100, 200, 200, np.nan, np.nan])
        np.testing.assert_allclose(d.columns["乙记录仪时差（秒）"], [5, -15, 10, -10, np.nan, np.nan])
        self.assertEqual(r["report"]["inputs"][1]["unmatched"], 2)
        r, d = merge({"inputs": self.inputs, "mode": "asof", "tolerance": 1, "tolerance_unit": "min", "direction": "backward"})
        # 不晚于：0→无、20→5、40→5、60→50、90→70、130→70
        np.testing.assert_allclose(d.columns["乙_x"], [np.nan, 100, 100, 200, 300, 300])
        r, d = merge({"inputs": self.inputs, "mode": "asof", "tolerance": 1, "tolerance_unit": "min", "direction": "forward"})
        # 不早于：0→5、20→50、40→50、60→70、90→150、130→150
        np.testing.assert_allclose(d.columns["乙_x"], [100, 200, 200, 300, 400, 400])

    def test_exact_outer_join_and_duplicates(self):
        C = STORE.add("丙", {"t": ["2026-01-03 00:00:20", "2026-01-03 00:00:20", "2026-01-03 00:05:00"], "z": np.array([7.0, 8.0, 9.0])},
                      "imported")
        r, d = merge({"inputs": [self.inputs[0], {"dataset": C.id, "time_column": "t"}], "mode": "exact", "tz_out": "+08:00"})
        want_t = sorted(set(self.a_true) | {utc(2026, 1, 3, 0, 0, 20), utc(2026, 1, 3, 0, 5)})
        self.assertEqual(len(d.columns["时间"]), len(want_t))
        self.assertEqual(d.columns["时间"][0], "2026-01-03T08:00:00+08:00")
        self.assertEqual(d.columns["时间"][-1], "2026-01-03T08:05:00+08:00")
        z = d.columns["z"]
        self.assertEqual(float(z[want_t.index(utc(2026, 1, 3, 0, 0, 20))]), 8.0)   # 同一时刻两行：取最后一行
        self.assertEqual(int(np.isfinite(z).sum()), 2)
        rep = r["report"]["inputs"][1]
        self.assertEqual(rep["same_time_rows"], 1)
        self.assertEqual(rep["n_duplicate"], 1)
        self.assertEqual(rep["warnings"][0]["kind"], "duplicate")

    def test_missing_options(self):
        base = {"inputs": self.inputs, "bin": 30, "bin_unit": "s"}
        # 30 秒一个区间：0–30、30–60、60–90、90–120、120–150、150–180 共 6 个（乙最晚 150 秒，落在最后一个）
        r, d = merge(base)
        np.testing.assert_allclose(d.columns["x"], [1.5, 3, 4, 5, 6, np.nan])
        np.testing.assert_allclose(d.columns["y"], [10, 14, 16, 18, 20, np.nan])
        np.testing.assert_allclose(d.columns["乙_x"], [100, 200, 300, np.nan, np.nan, 400])
        self.assertAlmostEqual(r["report"]["missing_rate"]["乙_x"], 2 / 6)
        self.assertAlmostEqual(r["report"]["missing_rate"]["x"], 1 / 6)
        r, d = merge({**base, "missing": "drop"})
        self.assertEqual(d.columns["时间"], ["2026-01-03T00:00:00Z", "2026-01-03T00:00:30Z", "2026-01-03T00:01:00Z"])
        self.assertEqual(r["report"]["dropped_rows"], 3)
        self.assertEqual(r["report"]["missing_rate"], {"x": 0.0, "y": 0.0, "乙_x": 0.0})
        r, d = merge({**base, "missing": "ffill", "ffill_limit": 1})
        np.testing.assert_allclose(d.columns["乙_x"], [100, 200, 300, 300, np.nan, 400])      # 连续缺两个只填一个
        np.testing.assert_allclose(d.columns["x"], [1.5, 3, 4, 5, 6, 6])
        np.testing.assert_allclose(d.columns["甲记录仪有效读数个数"], [2, 1, 1, 1, 1, 0])   # 计数列不填补
        self.assertEqual(r["report"]["filled"], 3)
        r, d = merge({**base, "missing": "ffill", "ffill_limit": 5})
        np.testing.assert_allclose(d.columns["乙_x"], [100, 200, 300, 300, 300, 400])

    def test_overlap_range_and_rows_outside(self):
        r, d = merge({"inputs": self.inputs, "bin": 30, "bin_unit": "s", "range": "overlap"})
        # 共同时段：乙最早 5 秒到甲最晚 130 秒 → 甲第 1 行（0 秒）在范围外
        self.assertEqual(r["report"]["inputs"][0]["rows_outside"], 1)
        self.assertEqual(r["report"]["inputs"][1]["rows_outside"], 1)      # 乙 150 秒 > 130
        self.assertEqual(d.columns["时间"][0], "2026-01-03T00:00:00Z")
        r, d = merge({"inputs": self.inputs, "bin": 1, "bin_unit": "min", "from": "2026-01-03 00:01:00", "to": "2026-01-03 00:01:59"})
        self.assertEqual(d.columns["时间"], ["2026-01-03T00:01:00Z"])
        np.testing.assert_allclose(d.columns["x"], [4.5])

    def test_clock_jump_reported_not_fixed_then_piecewise_fix(self):
        D = STORE.add("跳钟", {"t": ["2026-01-03 00:00:00", "2026-01-03 00:01:00", "2026-01-03 00:02:00",
                                   "2026-01-03 00:00:30", "2026-01-03 00:01:30"], "v": np.array([1.0, 2, 3, 4, 5])}, "imported")
        inp = [self.inputs[0], {"dataset": D.id, "time_column": "t"}]
        r, d = merge({"inputs": inp, "mode": "asof", "tolerance": 0})
        info = r["report"]["inputs"][1]
        self.assertEqual(info["n_backwards"], 1)
        self.assertEqual(info["warnings"][0]["rows"], [3, 4])
        self.assertIn("分段钟差", info["warnings"][0]["text"])
        self.assertTrue(info["warnings"][0]["text_en"].startswith("Rows 3–4"))
        self.assertEqual(self.store_values(D), [1, 2, 3, 4, 5])     # 没有悄悄改
        # 钟在第 4 行被往回拨了 2 分钟：从第 4 行起钟慢 2 分钟（fast_by = −2）
        inp[1] = {**inp[1], "changes": [{"from_row": 4, "fast_by": -2}], "fast_unit": "min"}
        r, d = merge({"inputs": inp, "mode": "asof", "tolerance": 0})
        self.assertEqual(r["report"]["inputs"][1]["n_backwards"], 0)
        # 甲在 0、60、90 秒有读数 → 跳钟这份在 0 秒（1）、60 秒（2）、90 秒（无：第 5 行校正后是 210 秒）
        np.testing.assert_allclose(d.columns["v"], [1, np.nan, np.nan, 2, np.nan, np.nan])

    def store_values(self, ds):
        return [float(x) for x in STORE.get(ds.id).columns["v"]]

    def test_stuck_sensor_in_report(self):
        E = STORE.add("卡住", {"t": [f"2026-01-03 00:00:{i:02d}" for i in range(20)],
                               "v": np.array([1.0, 2.0] + [5.0] * 12 + [3.0] * 6)}, "imported")
        r, d = merge({"inputs": [self.inputs[0], {"dataset": E.id, "time_column": "t"}], "stuck_run": 10})
        info = r["report"]["inputs"][1]
        self.assertEqual(info["n_stuck"], 1)
        self.assertEqual(info["warnings"][0]["rows"], [3, 14])
        self.assertIn("卡住", info["warnings"][0]["text"])
        r, _ = merge({"inputs": [self.inputs[0], {"dataset": E.id, "time_column": "t"}], "stuck_run": 0})
        self.assertEqual(r["report"]["inputs"][1]["n_stuck"], 0)

    def test_originals_unchanged_and_new_dataset(self):
        before = {d["id"]: (d["name"], d["rows"], d["columns"]) for d in STORE.list()}
        r, d = merge({"inputs": self.inputs, "new_name": "对齐后的数据"})
        self.assertEqual(d.name, "对齐后的数据")
        for k, v in before.items():
            now = next(x for x in STORE.list() if x["id"] == k)
            self.assertEqual((now["name"], now["rows"], now["columns"]), v)
        self.assertEqual(STORE.get(self.A.id).columns["time"], self.a_times)
        np.testing.assert_array_equal(STORE.get(self.A.id).columns["x"], self.a_x)
        np.testing.assert_array_equal(STORE.get(self.A.id).columns["y"], self.a_y)
        self.assertEqual(STORE.get(self.B.id).columns["ts"], self.b_times)
        self.assertEqual(len(STORE.list()), 3)
        r, d = merge({"inputs": self.inputs})
        self.assertEqual(d.name, "合并：甲记录仪 + 乙记录仪")
        self.assertEqual(d.meta["op"], "按时间合并")

    def test_english_interface_names_new_columns_in_english(self):
        r, d = merge({"inputs": self.inputs, "lang": "en"})
        self.assertEqual(list(d.columns)[0], "time")
        self.assertIn("甲记录仪 valid readings", d.columns)
        r, d = merge({"inputs": self.inputs, "lang": "en", "mode": "asof"})
        self.assertIn("乙记录仪 lag (s)", d.columns)

    def test_name_clash_is_renamed_and_reported(self):
        inp = [self.inputs[0], {**self.inputs[1], "prefix": ""}]
        r, d = merge({"inputs": inp})
        self.assertIn("x_2", d.columns)
        self.assertEqual(r["report"]["renamed"], [{"from": "x", "to": "x_2", "k": 2}])

    def test_relative_times(self):
        F = STORE.add("相对一", {"h": np.array([0.0, 0.5, 1.0]), "a": np.array([1.0, 2.0, 3.0])}, "imported")
        G = STORE.add("相对二", {"m": np.array([10.0, 40.0, 70.0]), "b": np.array([4.0, 5.0, 6.0])}, "imported")
        r, d = merge({"inputs": [{"dataset": F.id, "time_column": "h", "time_unit": "elapsed_h"},
                                 {"dataset": G.id, "time_column": "m", "time_unit": "elapsed_min"}], "bin": 30, "bin_unit": "min"})
        np.testing.assert_allclose(d.columns["时间（小时）"], [0.0, 0.5, 1.0])
        np.testing.assert_allclose(d.columns["a"], [1, 2, 3])
        np.testing.assert_allclose(d.columns["b"], [4, 5, 6])
        with self.assertRaises(InputError) as c:
            merge({"inputs": [self.inputs[0], {"dataset": G.id, "time_column": "m", "time_unit": "elapsed_min"}]})
        self.assertIn("起点时间", self.assertChinese(c))

    def test_bad_inputs_give_chinese_input_errors(self):
        N = STORE.add("数字时间", {"t": np.array([1.0, 2.0]), "v": np.array([1.0, 2.0])}, "imported")
        T = STORE.add("只有文字", {"t": ["2026-01-03 00:00:00"], "name": ["a"]}, "imported")
        cases = [
            ({"inputs": [self.inputs[0]]}, "2–8"),
            ({"inputs": [self.inputs[0]] * 9}, "2–8"),
            ({"inputs": [self.inputs[0], {"dataset": "d999", "time_column": "t"}]}, "第 2 份"),
            ({"inputs": [self.inputs[0], {"dataset": self.B.id, "time_column": "没有这列"}]}, "没有列"),
            ({"inputs": [self.inputs[0], {"dataset": self.B.id, "time_column": "ts", "columns": ["ts"]}]}, "不是数值列"),
            ({"inputs": [self.inputs[0], {"dataset": N.id, "time_column": "t"}]}, "单位"),
            ({"inputs": [self.inputs[0], {"dataset": T.id, "time_column": "t"}]}, "没有数值列"),
            ({"inputs": [self.inputs[0], {**self.inputs[1], "tz": "火星"}]}, "时区"),
            ({"inputs": self.inputs, "tz_out": "Nowhere/City"}, "输出时区"),
            ({"inputs": self.inputs, "agg": "sum"}, "汇总方式"),
            ({"inputs": self.inputs, "mode": "zip"}, "合并方式"),
            ({"inputs": self.inputs, "bin": 0}, "区间长度"),
            ({"inputs": self.inputs, "bin": 1, "bin_unit": "s", "from": "2000-01-01 00:00:00"}, "区间放大"),
            ({"inputs": self.inputs, "bin_unit": "年"}, "单位"),
            ({"inputs": self.inputs, "min_count": 1.5}, "整数"),
            ({"inputs": self.inputs, "missing": "drop", "mode": "asof", "tolerance": 0}, "一行也不剩"),
            ({"inputs": self.inputs, "from": "明天"}, "读不出来"),
            ({"inputs": [self.inputs[0], {**self.inputs[1], "fast_by": "快"}]}, "钟差"),
            ({"inputs": [self.inputs[0], {**self.inputs[1], "fast_by": 0, "tz": "-12:00"}], "range": "overlap"}, "没有重叠"),
        ]
        for req, word in cases:
            with self.subTest(word=word, req=json.dumps(req, ensure_ascii=False)[:120]):
                with self.assertRaises(InputError) as c:
                    merge(req)
                self.assertIn(word, self.assertChinese(c))
        self.assertEqual(len(STORE.list()), 4)       # 出错时不生成任何新数据集


class Wiring(Base):
    def test_route_and_ai_tool(self):
        self.assertIs(server.ROUTES["/api/data/time_merge"], timemerge_api.time_merge)
        self.assertEqual(ai_tools.ROUTE_TOOLS["/api/data/time_merge"], "merge_by_time")
        self.assertIn("merge_by_time", ai_tools.GROUPS["data"]["tools"])
        self.assertIn("merge_by_time", assistant.TOOL_INDEX)
        self.assertEqual(assistant.TOOL_TITLES["merge_by_time"], "按时间合并")
        a = STORE.add("甲", {"time": ["2026-01-03 08:00:00", "bad", "2026-01-03 08:00:30"], "x": np.array([1.0, 2.0, 3.0])}, "imported")
        b = STORE.add("乙", {"time": ["2026-01-03 00:00:10Z"], "x": np.array([5.0])}, "imported")
        ok, out = assistant.run_tool("merge_by_time", {"inputs": [{"dataset": a.id, "time_column": "time", "tz": "+08:00"},
                                                                  {"dataset": b.id, "time_column": "time"}], "bin": 1, "bin_unit": "min"})
        self.assertTrue(ok, out)
        res = json.loads(out)
        self.assertEqual(res["report"]["rows_out"], 1)
        self.assertNotIn("bad_examples", json.dumps(res, ensure_ascii=False))
        self.assertNotIn("_en", json.dumps(list(res["report"]), ensure_ascii=False))
        ok, out = assistant.run_tool("merge_by_time", {"inputs": [{"dataset": a.id}]})
        self.assertFalse(ok)
        self.assertIn("2–8", out)

    def test_page_has_the_tool(self):
        from pathlib import Path
        static = Path(server.__file__).resolve().parent / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        a = html.index('id="tab-data"')
        sec = html[a:html.index("</section>", a)]
        for i in ("tmPanel", "tmInputs", "tmAdd", "tmMode", "tmRun", "tmMsg", "tmReport"):
            self.assertIn(f'id="{i}"', sec, i)
        self.assertIn('src="/static/timemerge.js"', html)
        js = (static / "timemerge.js").read_text(encoding="utf-8")
        self.assertIn("/api/data/time_merge", js)


if __name__ == "__main__":
    unittest.main()
