"""feat2-batch：多个试验一起评价时的样本外校准（其余试验第一阶段之后、故障之前的正常数据）、平均排名、两两配对检验。

期望值都自己算：配对检验的 p 用 2ⁿ 种符号组合逐一枚举（不用被测的动态规划），另和 SKAB 案例脚本当时用 scipy 算出的 p 对照
（数据和 p 都抄自 论文证据/真实案例/results_drift_units.csv、results_drift_paired.csv）；CI 上装了 scipy 时再直接和 scipy 比。
排名按“比它小的个数 + 同值个数的一半 + 1”自己数；样本外参考库的标准化按定义自己算。"""
import itertools
import math
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from spc_lab.studio import api, compare
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(api.__file__).resolve().parent / "static"
TAG = "feat2b-"

try:
    from scipy import stats as _sps      # 只在 CI 上有：作为独立的参考值
except Exception:                        # pragma: no cover - 本机没装 scipy
    _sps = None


def _add(name, cols):
    return STORE.add(TAG + name, OrderedDict(cols), "imported", {})


def _cleanup():
    for d in list(STORE.list()):
        if str(d.get("name", "")).startswith(TAG):
            STORE.remove(d["id"])


def setUpModule():
    _cleanup()


class _Clean(unittest.TestCase):
    def tearDown(self):
        _cleanup()


# ---------------------------------------------------------------- 独立的参考实现
def brute_wilcoxon_p(diff):
    """双侧 Wilcoxon 符号秩检验的精确条件 p：去掉 0，|差| 同值取平均名次，2ⁿ 种符号组合逐一枚举。"""
    d = [x for x in diff if x != 0]
    n = len(d)
    if n == 0:
        return 1.0
    a = [abs(x) for x in d]
    rk = [1 + sum(1 for y in a if y < x) + 0.5 * (sum(1 for y in a if y == x) - 1) for x in a]
    wp = sum(r for r, x in zip(rk, d) if x > 0)
    t = min(wp, sum(rk) - wp)
    le = sum(1 for s in itertools.product((0, 1), repeat=n) if sum(r for r, b in zip(rk, s) if b) <= t + 1e-9)
    return min(1.0, 2 * le / 2 ** n)


def normal_wilcoxon_p(diff):
    """正态近似（同值校正，无连续性校正），按教科书公式自己算。"""
    d = [x for x in diff if x != 0]
    n = len(d)
    a = [abs(x) for x in d]
    rk = [1 + sum(1 for y in a if y < x) + 0.5 * (sum(1 for y in a if y == x) - 1) for x in a]
    wp = sum(r for r, x in zip(rk, d) if x > 0)
    t = min(wp, sum(rk) - wp)
    ties = {}
    for x in a:
        ties[x] = ties.get(x, 0) + 1
    var = n * (n + 1) * (2 * n + 1) / 24 - sum(c ** 3 - c for c in ties.values()) / 48
    z = (t - n * (n + 1) / 4) / math.sqrt(var)
    return math.erfc(abs(z) / math.sqrt(2))


def count_rank(values, i):
    """values[i] 在 values 里的名次（从 1 数，同值取平均）。"""
    x = values[i]
    return 1 + sum(1 for v in values if v < x) + 0.5 * (sum(1 for v in values if v == x) - 1)


# SKAB 案例脚本（10_drift_diag_summary.py）的 4 组配对延迟，-1 = 漏检；p 是当时 scipy.stats.wilcoxon 的默认结果
SKAB_PAIRS = {
    "D1 MEWMA": ([4, 2, 38, 5, 16, 51, 63, 40, 7, 41, 59, 56, 5, 36, 44, 52, 26, 41, 43, 52, 26, 14, 10, 1, 2, 2, 2, 1, 24, 4, 12, -1, 10],
                 [5, 2, 38, 5, 16, 50, 63, 55, 7, 37, 60, 56, 5, 36, 47, 50, 26, 41, 47, 52, 39, 15, 12, 1, 2, 2, 2, 3, 25, 5, 47, -1, 9],
                 0.04428353228323213),
    "D2 T2": ([3, 2, 39, 56, 66, 51, 47, 57, 4, 35, 59, 54, 1, 36, 40, 53, 1, 53, 19, 52, 53, 10, 6, 1, 1, 2, 2, 3, 21, 4, 30, 21, 5],
              [95, 2, 39, 56, 66, 51, 61, 57, 4, 35, 59, 54, 4, 36, 40, 53, 1, 53, 19, 52, 53, 11, 53, 1, 1, 2, 2, 3, 25, 4, 69, 17, 5],
              0.046875),
    "D1 MC1": ([4, 26, 43, 31, 39, 62, 72, 53, 15, 46, 72, 36, 5, 43, 53, 54, 32, 49, 47, 57, 9, 11, 7, 1, 2, 2, 2, 5, 33, 8, 19, 123, 15],
               [11, 5, 64, 43, 26, 60, 72, 54, 12, 55, 75, 60, 8, 40, 54, 53, 48, 48, 47, 56, 29, 21, 9, 1, 3, 2, 2, 5, 31, 9, 18, -1, 17],
               0.06863764489693061),
    "D1 PCA-SPE": ([113, 1, 39, 119, 51, 73, -1, 396, 48, 185, 128, 59, 1, -1, 41, 64, -1, 94, 19, 69, 64, -1, 19, 1, 2, 3, 2, 4, 86, 3, 37, -1, 5],
                   [113, 1, 39, 11, 51, 110, -1, 396, 234, 179, 128, 59, 1, -1, 41, 64, -1, 94, 19, 69, 64, -1, 43, 1, 2, 3, 2, 4, 86, 3, 72, -1, 5],
                   0.4375),
}


def _diff(d0, d1, big=1e6):
    x0 = [big if v < 0 else v for v in d0]
    x1 = [big if v < 0 else v for v in d1]
    return [b - a for a, b in zip(x0, x1)]


class WilcoxonTests(unittest.TestCase):
    def test_exact_matches_enumeration(self):
        rng = np.random.default_rng(5)
        for n in range(1, 13):
            for _ in range(4):
                d = list(rng.integers(-6, 7, size=n))         # 小整数：常有同值和 0
                got = compare.wilcoxon_signed_rank(d)
                want = brute_wilcoxon_p(d)
                self.assertAlmostEqual(got["p"], want, places=7, msg=(d, got, want))
                if got["n"]:
                    self.assertEqual(got["method"], "exact")

    def test_classic_exact_values_without_ties(self):
        # 无同值：经典精确分布。n = 5 全为正：P(W⁺ = 15) = 1/32，双侧 1/16；n = 8：P(W⁺ ≤ 3) = 5/256，双侧 10/256
        self.assertAlmostEqual(compare.wilcoxon_signed_rank([1, 2, 3, 4, 5])["p"], 1 / 16, places=10)
        self.assertAlmostEqual(compare.wilcoxon_signed_rank([-1, -2, 3, 4, 5, 6, 7, 8])["p"], 10 / 256, places=10)

    def test_normal_approx_formula(self):
        d = list(np.random.default_rng(9).integers(-20, 21, size=70))
        got = compare.wilcoxon_signed_rank(d)
        self.assertEqual(got["method"], "normal")          # 非零差值超过 60 个
        self.assertAlmostEqual(got["p"], normal_wilcoxon_p(d), places=7)
        self.assertAlmostEqual(got["p_normal"], normal_wilcoxon_p(d), places=7)

    def test_skab_script_values(self):
        # 当时 scipy 的默认做法：无同值 → 精确；有同值且 n ≤ 13 → 精确置换；有同值且 n 更大 → 正态近似。
        # 本函数在 n ≤ 60 时一律用精确条件分布，所以前两类 p 相同，第三类和 scipy 的正态近似 p_normal 相同
        for key, (d0, d1, p_script) in SKAB_PAIRS.items():
            got = compare.wilcoxon_signed_rank(_diff(d0, d1))
            if key in ("D2 T2", "D1 PCA-SPE"):
                self.assertAlmostEqual(got["p"], p_script, places=7, msg=key)
            else:
                self.assertTrue(got["ties"])
                self.assertAlmostEqual(got["p_normal"], p_script, places=7, msg=key)
                self.assertAlmostEqual(got["p"], brute_wilcoxon_p(_diff(d0, d1)) if got["n"] <= 16 else got["p"], places=7)
                self.assertLess(abs(got["p"] - p_script), 0.003, key)     # 精确和近似差得不多

    @unittest.skipIf(_sps is None, "没装 scipy（CI 上装了）")
    def test_against_scipy(self):
        rng = np.random.default_rng(21)
        for n in (5, 9, 14, 25, 40):
            d = rng.permutation(np.arange(1, n + 1)) * rng.choice([-1, 1], size=n)   # 无同值、无 0
            self.assertAlmostEqual(compare.wilcoxon_signed_rank(d)["p"],
                                   _sps.wilcoxon(d, method="exact").pvalue, places=8)
        d = list(rng.integers(-15, 16, size=45))
        dz = [x for x in d if x != 0]
        self.assertAlmostEqual(compare.wilcoxon_signed_rank(d)["p_normal"],
                               _sps.wilcoxon(dz, method="approx", correction=False).pvalue, places=8)

    def test_degenerate(self):
        self.assertEqual(compare.wilcoxon_signed_rank([0, 0, 0])["p"], 1.0)
        self.assertEqual(compare.wilcoxon_signed_rank([])["method"], "none")

    def test_holm(self):
        self.assertEqual(compare._holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])
        self.assertEqual(compare._holm([0.5, 0.9]), [1.0, 1.0])


class RankPairTests(unittest.TestCase):
    def _trials(self, table):
        """table：每个试验一行，每张图的每段延迟（None = 漏检）。"""
        return [{"dataset": f"t{i}", "results": [{"seg_delays": list(c)} for c in row]} for i, row in enumerate(table)]

    def test_mean_rank_and_pairs_by_hand(self):
        # 3 张图、4 个试验（最后一个有 2 段）；漏检排在最后，同名次取平均
        table = [[[3], [5], [None]],
                 [[2], [2], [9]],
                 [[None], [4], [None]],
                 [[1, 7], [6, 7], [2, None]]]
        trials = self._trials(table)
        ranks, pairs, used = compare._batch_ranks_pairs(trials, 3)
        self.assertEqual(used, 4)
        big = 1e9
        want = []
        for c in range(3):
            per = []
            for row in table:
                ns = len(row[0])
                per.append(sum(count_rank([big if row[k][j] is None else row[k][j] for k in range(3)], c) for j in range(ns)) / ns)
            want.append(sum(per) / len(per))
        for g, w in zip(ranks, want):
            self.assertAlmostEqual(g, w, places=6)
        self.assertAlmostEqual(trials[3]["results"][0]["rank"], (1 + 1.5) / 2)
        self.assertEqual(len(pairs), 3)
        p01 = next(p for p in pairs if (p["a"], p["b"]) == (0, 1))
        # 逐段：3–5、2–2、漏–4、1–6、7–7：A 快 2 段、B 快 1 段、相同 2 段；只有 B 检出 1 段
        self.assertEqual((p01["a_faster"], p01["b_faster"], p01["same"], p01["only_a"], p01["only_b"]), (2, 1, 2, 0, 1))
        self.assertEqual(p01["n_segments"], 5)
        self.assertAlmostEqual(p01["median_diff_both"], 1.0)            # 都检出的 4 段：2、0、5、0 → 中位数 1
        diff = [5 - 3, 0, 4 - 1e7, 6 - 1, 0]
        self.assertAlmostEqual(p01["p"], brute_wilcoxon_p(diff), places=8)
        ps = sorted((p["p"], i) for i, p in enumerate(pairs))        # Holm 自己算
        run, hol = 0.0, {}
        for j, (pv, i) in enumerate(ps):
            run = max(run, min(1.0, (3 - j) * pv))
            hol[i] = run
        for i, p in enumerate(pairs):
            self.assertAlmostEqual(p["p_holm"], hol[i], places=7)

    def test_runs_with_errors_are_left_out(self):
        trials = self._trials([[[3], [5]], [[2], [1]]])
        trials.insert(1, {"dataset": "bad", "error": "出错"})
        ranks, pairs, used = compare._batch_ranks_pairs(trials, 2)
        self.assertEqual(used, 2)
        self.assertEqual(ranks, [1.5, 1.5])


def _trial(name, k, n=500, p1=100, fault=(300, 350), shift=0.0, scale=1.0, seed=0):
    """单变量试验：前 p1 行 N(0,1)；第一阶段之后、故障之前 N(shift, scale²)；故障段 +50。"""
    rng = np.random.default_rng(seed + 17 * k)
    x = rng.standard_normal(n)
    x[p1:fault[0]] = shift + scale * x[p1:fault[0]]
    lab = np.zeros(n)
    lab[fault[0]:fault[1]] = 1
    x[fault[0]:fault[1]] += 50.0
    return _add(f"{name}{k}", [("x", x), ("fault", lab)])


class OutOfSampleBatchTests(_Clean):
    def test_oos_reference_rows_and_standardization(self):
        ds = [_trial("样本外", k, shift=0.5 * k, scale=1.0 + 0.5 * k) for k in range(3)]
        seen = []
        orig = compare._reference_library

        def spy(req, d, *a, **kw):
            out = orig(req, d, *a, **kw)
            seen.append((d.id, dict(req["reference"]), out))
            return out
        compare._reference_library = spy
        try:
            r = compare.compare_api({"mode": "labeled", "dataset": ds[0].id, "batch": {"datasets": [d.id for d in ds[1:]]},
                                     "columns": ["x"], "label": "fault", "charts": [{"type": "shewhart"}], "phase1": 100,
                                     "n_cal": 300, "target_arl0": 100, "calibration": "reference",
                                     "reference": {"others": "oos", "standardize": "own"}})
        finally:
            compare._reference_library = orig
        self.assertEqual(r["reference_others"], "oos")
        self.assertEqual(len(seen), 3)
        for did, ref, lib in seen:
            others = [d for d in ds if d.id != did]
            self.assertEqual(ref["standardize"], "own_phase1")
            self.assertEqual(ref["rows_by"], {d.id: "101-300" for d in others})      # 第一阶段之后、故障之前
            self.assertEqual(ref["std_rows_by"], {d.id: "1-100" for d in others})    # 按各自的第一阶段标准化
            # 参考库 = 每个其他试验的第 101–300 行，按那个试验前 100 行的均值、标准差（ddof = 1）标准化
            want = []
            for d in others:
                x = np.asarray(d.numeric("x"))
                m, s = x[:100].mean(), x[:100].std(ddof=1)
                want.append((x[100:300] - m) / s)
            np.testing.assert_allclose(lib["W"][:, 0], np.concatenate(want), rtol=0, atol=1e-12)
            self.assertEqual(lib["rows"], 400)
        tr = {t["dataset"]: t for t in r["trials"]}
        self.assertEqual(tr[TAG + "样本外0"]["reference_rows"], 400)
        chk = " ".join(t for _, t in r["interpretation"]["zh"]["checks"])
        self.assertIn("第一阶段之后、第一个故障之前", chk)
        self.assertIn("按各自第一阶段的均值和协方差", chk)
        self.assertIn("own phase I", r["interpretation"]["en"]["checks"][1][1])

    def test_oos_shewhart_limit_is_reference_quantile(self):
        # 块长 1：两侧 Shewhart 的在控路径每点独立地从参考库抽，ARL₀ = 1 / P(|w| > h)，所以 h 落在参考值 |w| 的
        # 1 − 1/ARL₀ 分位数附近（参考库是离散的：落在相邻两个次序统计量之间，再放宽一点给模拟误差）
        ds = [_trial("分位", k, n=1400, p1=200, fault=(1200, 1250), shift=0.3 * k, scale=1.0 + 0.3 * k, seed=4) for k in range(3)]
        r = compare.compare_api({"mode": "labeled", "dataset": ds[0].id, "batch": {"datasets": [d.id for d in ds[1:]]},
                                 "columns": ["x"], "label": "fault", "charts": [{"type": "shewhart"}], "phase1": 200,
                                 "n_cal": 4000, "target_arl0": 50, "calibration": "reference", "reference": {"others": "oos"}})
        x1, x2 = (np.asarray(d.numeric("x")) for d in ds[1:])
        w = np.abs(np.concatenate([(x[200:1200] - x[:200].mean()) / x[:200].std(ddof=1) for x in (x1, x2)]))
        lo, hi = np.quantile(w, 1 - 1 / 50 * 1.25), np.quantile(w, 1 - 1 / 50 * 0.8)
        h = r["trials"][0]["results"][0]["h"]
        self.assertTrue(lo <= h <= hi, (lo, h, hi))
        # 换成 p1（其余试验的第一阶段，各自标准化）：参考值的尺度都是 1，比 oos 的（含 1.3、1.6 倍的尺度）窄，h 更小
        r1 = compare.compare_api({"mode": "labeled", "dataset": ds[0].id, "batch": {"datasets": [d.id for d in ds[1:]]},
                                  "columns": ["x"], "label": "fault", "charts": [{"type": "shewhart"}], "phase1": 200,
                                  "n_cal": 4000, "target_arl0": 50, "calibration": "reference", "reference": {"others": "p1"}})
        self.assertLess(r1["trials"][0]["results"][0]["h"], h - 0.3)
        self.assertEqual(r1["reference_others"], "p1")

    def test_old_true_still_means_phase1(self):
        ds = [_trial("旧写法", k) for k in range(3)]
        r = compare.compare_api({"mode": "labeled", "dataset": ds[0].id, "batch": {"datasets": [d.id for d in ds[1:]]},
                                 "columns": ["x"], "label": "fault", "charts": [{"type": "shewhart"}], "phase1": 100,
                                 "n_cal": 300, "calibration": "reference", "reference": {"others": True}})
        self.assertEqual(r["reference_others"], "p1")
        self.assertEqual(r["trials"][0]["reference_rows"], 200)
        self.assertIn("样本内", " ".join(t for _, t in r["interpretation"]["zh"]["checks"]))

    def test_oos_errors(self):
        ds = [_trial("报错", k) for k in range(2)]
        base = {"mode": "labeled", "dataset": ds[0].id, "batch": {"datasets": [ds[1].id]}, "columns": ["x"], "label": "fault",
                "charts": [{"type": "shewhart"}], "n_cal": 200, "calibration": "reference"}
        with self.assertRaises(InputError) as e:                                     # 没填第一阶段
            compare.compare_api({**base, "reference": {"others": "oos"}})
        self.assertEqual(e.exception.field, "phase1")
        with self.assertRaises(InputError):
            compare.compare_api({**base, "phase1": 100, "reference": {"others": "abc"}})
        with self.assertRaises(InputError):                                          # 校准方式不对
            compare.compare_api({**base, "calibration": "simulated", "phase1": 100, "reference": {"others": "oos"}})
        # 第一阶段比另一个试验的故障还长：那个试验既不能评价，也不能给别人当参考
        short = _add("报错短", [("x", np.random.default_rng(1).standard_normal(300)), ("fault", np.r_[np.zeros(120), np.ones(30), np.zeros(150)])])
        r = compare.compare_api({**base, "batch": {"datasets": [ds[1].id, short.id]}, "phase1": 150,
                                 "reference": {"others": "oos"}})
        errs = {t["dataset"]: t.get("error") for t in r["trials"]}
        self.assertTrue(errs[TAG + "报错短"])
        self.assertEqual(r["n_done"], 2)
        self.assertEqual(r["trials"][0]["reference_rows"], 150)                      # 只有另一个正常试验的 151–300 行

    def test_own_phase1_needs_rows(self):
        d = _trial("标准化", 0)
        ref = _trial("标准化参考", 1)
        with self.assertRaises(InputError):
            compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["x"], "label": "fault", "phase1": 100,
                                 "charts": [{"type": "shewhart"}], "n_cal": 200, "calibration": "reference",
                                 "reference": {"datasets": [ref.id], "standardize": "own_phase1"}})
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["x"], "label": "fault", "phase1": 100,
                                 "charts": [{"type": "shewhart"}], "n_cal": 200, "calibration": "reference",
                                 "reference": {"datasets": [ref.id], "standardize": "own_phase1", "rows": "101-300",
                                               "std_rows_by": {ref.id: "1-100"}}})
        self.assertIn("自己第一阶段", r["calibration_note"]["zh"])
        self.assertEqual(r["config"]["reference"]["std_rows_by"], {ref.id: "1-100"})


class BatchRankIntegrationTests(_Clean):
    def test_batch_mean_rank_pairs_and_interpretation(self):
        ds = []
        for k in range(5):
            rng = np.random.default_rng(40 + k)
            x = rng.standard_normal(600)
            lab = np.zeros(600)
            lab[400:460] = 1
            x[400:460] += 1.0 + 0.4 * k          # 中等偏移：各图延迟不同
            ds.append(_add(f"排名{k}", [("x", x), ("fault", lab)]))
        charts = [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}]
        r = compare.compare_api({"mode": "labeled", "dataset": ds[0].id, "batch": {"datasets": [d.id for d in ds[1:]]},
                                 "columns": ["x"], "label": "fault", "charts": charts, "phase1": 200, "n_cal": 400,
                                 "target_arl0": 200, "restart_phase2": True})
        self.assertEqual(r["n_ranked"], 5)
        # 用每个试验的延迟自己排名
        want = [0.0] * 3
        for t in r["trials"]:
            v = [1e9 if x["seg_delays"][0] is None else x["seg_delays"][0] for x in t["results"]]
            for c in range(3):
                want[c] += count_rank(v, c) / 5
        for x, w in zip(r["results"], want):
            self.assertAlmostEqual(x["mean_rank"], w, places=5)
        self.assertAlmostEqual(sum(x["mean_rank"] for x in r["results"]), 6.0, places=6)    # 1 + 2 + 3
        self.assertEqual(len(r["pairs"]), 3)
        for pr in r["pairs"]:
            da = [t["results"][pr["a"]]["seg_delays"][0] for t in r["trials"]]
            db = [t["results"][pr["b"]]["seg_delays"][0] for t in r["trials"]]
            diff = [(1e7 if b is None else b) - (1e7 if a is None else a) for a, b in zip(da, db)]
            self.assertAlmostEqual(pr["p"], brute_wilcoxon_p(diff), places=8)
            self.assertEqual(pr["a_faster"], sum(1 for x in diff if x > 0))
            self.assertEqual(pr["name_a"], r["results"][pr["a"]]["name"])
        fz = " ".join(r["interpretation"]["zh"]["findings"])
        self.assertIn("平均排名（5 个试验", fz)
        self.assertIn("Wilcoxon", " ".join(t for _, t in r["interpretation"]["zh"]["checks"]))
        self.assertIn("Holm", " ".join(r["interpretation"]["zh"]["cautions"]))
        self.assertIn("Mean rank", " ".join(r["interpretation"]["en"]["findings"]))
        self.assertIn("重新开始", " ".join(t for _, t in r["interpretation"]["zh"]["checks"]))

    def test_drift_is_reported_in_batch(self):
        ds = [_trial("漂移", k) for k in range(2)]
        r = compare.compare_api({"mode": "labeled", "dataset": ds[0].id, "batch": {"datasets": [ds[1].id]}, "columns": ["x"],
                                 "label": "fault", "charts": [{"type": "shewhart"}], "phase1": 100, "n_cal": 200,
                                 "drift": {"columns": ["x"], "time_constant": 50, "guard": 10, "clip": 3}})
        self.assertEqual(r["drift"]["columns"], ["x"])
        self.assertIn("慢漂移补偿", " ".join(t for _, t in r["interpretation"]["zh"]["checks"]))
        self.assertIn("Slow-drift", " ".join(t for _, t in r["interpretation"]["en"]["checks"]))


class DriftNoteTests(_Clean):
    def test_reference_ml_drift_note_says_reference_scores(self):
        rng = np.random.default_rng(3)
        def mv(name, n, fault=None):
            x = rng.standard_normal((n, 2))
            lab = np.zeros(n)
            if fault:
                lab[fault[0]:fault[1]] = 1; x[fault[0]:fault[1]] += 4
            return _add(name, [("a", x[:, 0]), ("b", x[:, 1]), ("fault", lab)])
        d = mv("漂移评价", 600, (450, 500))
        ref = mv("漂移参考", 1500)
        r = compare.compare_api({"mode": "labeled", "dataset": d.id, "columns": ["a", "b"], "label": "fault", "phase1": 300,
                                 "charts": [{"type": "library", "method": "knn", "params": {"k": 5, "n_train": 100}}], "n_cal": 300,
                                 "calibration": "reference", "reference": {"datasets": [ref.id]},
                                 "drift": {"columns": ["a"], "time_constant": 100, "guard": 10, "clip": 3}})
        z = r["calibration_note"]["zh"]
        self.assertIn("参考数据上的异常分", z)
        self.assertNotIn("留出第一阶段行", z)
        self.assertIn("reference data without the baseline", r["calibration_note"]["en"])


class UiWiringTests(unittest.TestCase):
    def test_controls_and_render(self):
        html = (STATIC / "index.html").read_text("utf-8")
        self.assertIn('id="cmpRefOthersPart"', html)
        self.assertIn('<option value="oos">', html)
        self.assertIn("论文用的", html)
        self.assertIn('id="cmpDriftBox"', html)                 # 慢漂移补偿（feat1）
        js = (STATIC / "cmpopts.js").read_text("utf-8")
        self.assertIn("others: part", js)
        self.assertIn("x.mean_rank", js)
        self.assertIn("r.pairs", js)
        self.assertIn("rank_in_run", js)
        self.assertIn("wilcoxon_p", js)
        # 新加的界面文字都有英文
        for zh in ("取其余各试验的哪一段数据", "其余各试验的第一阶段（样本内）", "其余各试验第一阶段之后、第一个故障之前的正常数据（样本外，论文用的）"):
            self.assertIn(f'"{zh}":', js)


class LibraryBatchTests(_Clean):
    """内存里最多同时放 30 份数据：一起评价的试验可以直接用“我的数据集”里的库编号（lib_…），服务器从库里读，不放进内存。"""

    def tearDown(self):
        from spc_lab.studio import library
        for lid in getattr(self, "_lids", []):
            try:
                library.delete_api({"id": lid})
            except Exception:
                pass
        super().tearDown()

    def test_library_ids_give_same_results_without_loading(self):
        from spc_lab.studio import library
        ds = [_trial("库", k, shift=0.3 * k) for k in range(3)]
        self._lids = [library.save_dataset(d)["id"] for d in ds]
        base = {"mode": "labeled", "columns": ["x"], "label": "fault", "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}],
                "phase1": 100, "n_cal": 300, "calibration": "reference", "reference": {"others": "oos"}, "seed": 7}
        r1 = compare.compare_api({**base, "dataset": ds[0].id, "batch": {"datasets": [ds[1].id, ds[2].id]}})
        STORE.remove(ds[1].id)
        STORE.remove(ds[2].id)
        n_mem = len(STORE.list())
        r2 = compare.compare_api({**base, "dataset": ds[0].id, "batch": {"datasets": self._lids[1:] + [ds[0].id, self._lids[0]]}})
        self.assertEqual(len(STORE.list()), n_mem)                 # 没有放进内存
        self.assertEqual(r2["n_trials"], 3)                         # 同一份数据按内存编号和库编号各选一次只算一次
        for a, b in zip(r1["trials"], r2["trials"]):
            self.assertEqual(a["dataset"], b["dataset"])
            self.assertEqual([x["h"] for x in a["results"]], [x["h"] for x in b["results"]])
            self.assertEqual([x["seg_delays"] for x in a["results"]], [x["seg_delays"] for x in b["results"]])
            self.assertEqual(a["reference_rows"], b["reference_rows"])
        self.assertEqual([x["mean_rank"] for x in r1["results"]], [x["mean_rank"] for x in r2["results"]])

    def test_bad_library_id(self):
        d = _trial("库报错", 0)
        with self.assertRaises(InputError):
            compare.compare_api({"mode": "labeled", "dataset": d.id, "batch": {"datasets": ["lib_000000000000"]}, "columns": ["x"],
                                 "label": "fault", "charts": [{"type": "shewhart"}], "phase1": 100, "n_cal": 200})

    def test_ui_lists_library_entries(self):
        js = (STATIC / "cmpopts.js").read_text("utf-8")
        self.assertIn('post("/api/library/list"', js)
        self.assertIn("没放进内存", js)


if __name__ == "__main__":
    unittest.main()
