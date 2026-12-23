"""上线前数值核对（num 组）的回归测试：每条都先复现问题，再验证修正后的数值。
全部用固定种子的模拟数据或手算参照，不联网。"""
import math
import os as _os
import shutil as _shutil
import tempfile as _tempfile
import unittest

import numpy as np

from spc_lab.stats import alarm as A

_HOME = {}


def setUpModule():
    _HOME["old"] = _os.environ.get("SPC_LAB_HOME")
    _HOME["tmp"] = _tempfile.mkdtemp()
    _os.environ["SPC_LAB_HOME"] = _HOME["tmp"]


def tearDownModule():
    if _HOME.get("old") is None:
        _os.environ.pop("SPC_LAB_HOME", None)
    else:
        _os.environ["SPC_LAB_HOME"] = _HOME["old"]
    _shutil.rmtree(_HOME.get("tmp", ""), ignore_errors=True)


class AlarmCalibrationTests(unittest.TestCase):
    """发现 2：变点是在窗口里挑出来的，只按 AIC 比会把在控数据也说成“有变化”。"""

    def _null_rate(self, p, m0, reps, seed):
        rng = np.random.default_rng(seed)
        new_bad = old_bad = 0
        for _ in range(reps):
            ref = rng.normal(size=(m0, p))
            S = np.atleast_2d(np.cov(ref, rowvar=False))
            W = rng.normal(size=(150, p)) - ref.mean(axis=0)
            f = A._fit_models(W, np.linalg.inv(S), m0)
            new_bad += f["models"][0]["model"] != "none"
            old_bad += min(f["models"], key=lambda m: m["aic"])["model"] != "none"   # 旧做法：只按 AIC
        return new_bad / reps, old_bad / reps

    def test_in_control_rarely_called_change(self):
        for p, m0 in ((1, 200), (3, 200), (2, 40)):
            new, old = self._null_rate(p, m0, 400, 11 + p)
            # 名义 5%；400 次的标准误约 1.1%
            self.assertLess(new, 0.085, (p, m0, new))
            self.assertGreater(new, 0.015, (p, m0, new))
            self.assertGreater(old, 0.5, (p, m0, old))       # 复现：旧做法一半以上判成有变化

    def test_vectorised_gains_match_loop(self):
        rng = np.random.default_rng(3)
        W = rng.normal(size=(40, 2))
        S = np.array([[1.0, 0.4], [0.4, 2.0]])
        Si = np.linalg.inv(S)
        pr = A._profiles(W, Si, 2)
        n, p = W.shape
        for idx, t in enumerate(range(0, n - 1)):
            seg = W[t:]
            m = seg.shape[0]
            d = seg.mean(axis=0)
            self.assertAlmostEqual(pr["gains"]["step"][idx], 0.5 * m * d @ Si @ d, places=9)
            u = np.arange(1, m + 1.0)
            sv = u @ seg
            self.assertAlmostEqual(pr["gains"]["drift"][idx], 0.5 * sv @ Si @ sv / (u @ u), places=9)

    def test_myt_false_flags_near_nominal(self):
        rng = np.random.default_rng(8)
        C = np.array([[1, 0.6], [0.6, 1.0]])
        L = np.linalg.cholesky(C)
        ref = rng.normal(size=(3000, 2)) @ L.T           # 参考数据很长：μ₀、Σ₀ 近似已知
        flags = naive = 0
        reps = 150
        for _ in range(reps):
            X = np.vstack([ref, rng.normal(size=(120, 2)) @ L.T])
            o = A.explain(X, ["a", "b"], ref_rows=3000, alarm=3100, window=100)
            flags += sum(m["uncond_sig"] or m["cond_sig"] for m in o["myt"])
            naive += sum(max(m["uncond"], m["cond"]) > o["myt_crit_naive"] for m in o["myt"])
        self.assertLess(flags / (2 * reps), 0.03)        # 名义每个变量 1%
        self.assertGreater(naive / (2 * reps), 0.05)     # 复现：χ²₁(0.99) 临界值下远超 1%
        self.assertGreater(o["myt_crit"], o["myt_crit_naive"])

    def test_real_step_still_found(self):
        rng = np.random.default_rng(21)
        found = 0
        for _ in range(30):
            X = rng.normal(size=(500, 1))
            X[300:, 0] += 1.5
            o = A.explain(X, ["x"], ref_rows=200, alarm=360, window=200)
            found += o["best"] in ("step", "step_variance")
            self.assertIn("p_any_change", o["selection"])
        self.assertGreaterEqual(found, 25)

    def test_few_after_flag_and_text(self):
        from spc_lab.studio import interpret
        rng = np.random.default_rng(2)
        X = rng.normal(size=(400, 1))
        X[396:, 0] += 4.0
        o = A.explain(X, ["x"], ref_rows=200, alarm=399, window=200)
        if o["best"] in ("step", "drift", "variance", "step_variance"):
            self.assertTrue(o["best_info"]["few_after"])
            txt = str(interpret.alarm(o))
            self.assertIn("类型待定", txt)


def _ar1(rng, phi, n, burn=60):
    e = rng.normal(size=n + burn)
    x = np.zeros(n + burn)
    for t in range(1, n + burn):
        x[t] = phi * x[t - 1] + e[t]
    return x[burn:] + 10


class ArimaOrderTests(unittest.TestCase):
    """发现 1、6：不同 p 的 AIC 建立在不同长度的样本上，自动定阶几乎总选过高的 AR 阶；差分规则把平稳序列也差分。"""

    def test_auto_order_mostly_correct(self):
        from spc_lab.stats import forecast as F
        rng = np.random.default_rng(21)
        reps, new_ok, old_ok = 60, 0, 0
        for _ in range(reps):
            y = _ar1(rng, 0.6, 80)
            o = F.arima(y, h=1)
            new_ok += o["arima"]["order"] == [1, 0, 0]
            # 旧做法：每个候选在自己的样本上算 AIC，再取最小
            old = min((F._arima_fit(y, p, 0, q) for p in range(3) for q in range(3)), key=lambda c: c["aic"])
            old_ok += (old["p"], old["q"]) == (1, 0)
        self.assertGreaterEqual(new_ok / reps, 0.6, new_ok)     # 模拟 120 次约 75%
        self.assertLess(old_ok / reps, 0.2, old_ok)             # 复现：约 3%

    def test_common_sample(self):
        from spc_lab.stats import forecast as F
        y = _ar1(np.random.default_rng(1), 0.6, 80)
        o = F.arima(y, d=0, h=0)
        self.assertEqual(o["arima"]["ic"], "bic")
        a = F._arima_fit(y, 0, 0, 0, start=2)
        b = F._arima_fit(y, 2, 0, 0, start=2)
        self.assertEqual(a["n_eff"], b["n_eff"])
        o2 = F.arima(y, d=0, h=0, ic="aicc")
        self.assertEqual(o2["arima"]["ic"], "aicc")
        with self.assertRaises(Exception):
            F.arima(y, ic="xyz")

    def test_differencing_decision(self):
        from spc_lab.stats import forecast as F
        rng = np.random.default_rng(5)
        dif = lambda ys: np.mean([F._auto_d(v) > 0 for v in ys])
        old = lambda ys: np.mean([F.acf(v, 1)[1] > 0.8 for v in ys])
        ar6 = [_ar1(rng, 0.6, 80) for _ in range(150)]
        ar9 = [_ar1(rng, 0.9, 200) for _ in range(100)]
        rw = [np.cumsum(rng.normal(size=80)) for _ in range(100)]
        self.assertLess(dif(ar6), 0.06)
        self.assertLess(dif(ar9), 0.3)          # 模拟约 13%
        self.assertGreater(old(ar9), 0.85)      # 复现：旧规则约 97%
        self.assertGreater(dif(rw), 0.75)       # 随机游走仍能识别（约 87%）

    def test_adf_kpss_basic(self):
        from spc_lab.stats import forecast as F
        rng = np.random.default_rng(3)
        wn = rng.normal(size=200)
        rw = np.cumsum(rng.normal(size=200))
        a1, a2 = F.adf(wn), F.adf(rw)
        self.assertLess(a1["stat"], a1["crit5"])
        self.assertGreater(a2["stat"], a2["crit5"])
        self.assertAlmostEqual(a1["crit5"], -2.86154 - 2.8903 / 200 - 4.234 / 200 ** 2 - 40.04 / 200 ** 3, places=10)
        # 滞后 0 时 ADF 统计量就是 Δy 对 (1, y_{t−1}) 回归里 y_{t−1} 系数的 t 值
        for _ in range(20):
            y = rng.normal(size=40).cumsum()
            a = F.adf(y)
            if a["lag"] == 0:
                break
        self.assertEqual(a["lag"], 0)
        if a["lag"] == 0:
            n0 = int(4 * (40 / 100) ** 0.25) + 1
            dy = np.diff(y)[n0 - 1:]
            X = np.column_stack([np.ones(dy.size), y[n0 - 1:-1]])
            b, res, *_ = np.linalg.lstsq(X, dy, rcond=None)
            rr = dy - X @ b
            se = math.sqrt(rr @ rr / (dy.size - 2) * np.linalg.inv(X.T @ X)[1, 1])
            self.assertAlmostEqual(a["stat"], b[1] / se, places=8)
        self.assertGreater(F.kpss(rw)["stat"], 0.463)
        self.assertLess(F.kpss(wn)["stat"], 0.463)

    def test_notes_and_interpretation(self):
        from spc_lab.stats import forecast as F
        from spc_lab.studio import interpret
        y = _ar1(np.random.default_rng(4), 0.6, 80)
        o = F.arima(y, h=3)
        txt = " ".join(n["zh"] for n in o["notes"])
        self.assertIn("KPSS", txt)
        self.assertIn("ADF", txt)
        self.assertIn("按 BIC", txt)
        self.assertIn("按 BIC 自动选阶", str(interpret.forecast(o)))


class HoltInitTests(unittest.TestCase):
    """发现 4：初值粗糙使 Holt / Holt-Winters 的 σ̂ 偏大 9–17%，区间偏宽。"""

    def test_sigma_unbiased(self):
        from spc_lab.stats import forecast as F
        rng = np.random.default_rng(9)
        sh, sw = [], []
        for _ in range(40):
            e = rng.normal(size=80)
            lv, bb, y = 10.0, 0.5, []
            for v in e:
                y.append(lv + bb + v)
                lv, bb = lv + bb + 0.3 * v, bb + 0.03 * v
            sh.append(F.holt_winters(np.array(y), trend=True, h=1)["holt_winters"]["sigma"])
            t = np.arange(80)
            ys = 20 + 0.1 * t + 3 * np.sin(2 * np.pi * t / 4) + rng.normal(0, 1, 80)
            sw.append(F.holt_winters(ys, trend=True, seasonal="add", period=4, h=1)["holt_winters"]["sigma"])
        self.assertLess(abs(np.mean(sh) - 1), 0.05, np.mean(sh))    # 旧：1.095
        self.assertLess(abs(np.mean(sw) - 1), 0.06, np.mean(sw))    # 旧：1.175

    def test_ses_unchanged_and_fixed_params(self):
        from spc_lab.stats import forecast as F
        y = np.array([3.0, 5, 4, 6, 5, 7, 6, 8, 7, 9, 8, 10])
        o = F.holt_winters(y, trend=False, alpha=0.5, h=1)
        lv = y[0]
        for v in y[1:]:
            lv = lv + 0.5 * (v - lv)
        self.assertAlmostEqual(o["forecast"]["mean"][0], lv, places=10)
        # 乘法季节仍可运行
        t = np.arange(48)
        ym = (50 + t) * (1 + 0.2 * np.sin(2 * np.pi * t / 4))
        o = F.holt_winters(ym, trend=True, seasonal="mul", period=4, h=4)
        self.assertEqual(len(o["forecast"]["mean"]), 4)


class GlmTukeyTests(unittest.TestCase):
    """发现 3、7：不平衡设计的 Tukey 用原始均值，与 III 型检验矛盾；df=1 时学生化极差分位数偏 0.4%。"""

    def _data(self):
        from collections import OrderedDict
        rng = np.random.default_rng(3)
        A, B, y = [], [], []
        ns = {(0, 0): 2, (0, 1): 5, (0, 2): 3, (1, 0): 4, (1, 1): 1, (1, 2): 6}
        for (a, b), n in ns.items():
            for _ in range(n):
                A.append("a%d" % a)
                B.append("b%d" % b)
                y.append(5 + a * 1.5 + b * 0.7 + (a * b == 2) * 1.0 + rng.normal())
        return np.array(y), OrderedDict([("A", A), ("B", B)]), A, B, ns

    def test_ls_means_unbalanced(self):
        from spc_lab.stats import glm
        y, fac, A, B, ns = self._data()
        o = glm.anova_glm(y, fac, interactions="two")
        cells = sorted(ns)
        mu = {c: y[[i for i in range(len(y)) if (A[i], B[i]) == ("a%d" % c[0], "b%d" % c[1])]].mean() for c in cells}
        ls_a = [np.mean([mu[(a, b)] for b in range(3)]) for a in range(2)]
        ea = o["effects"][0]
        for i in range(2):
            self.assertAlmostEqual(ea["levels"][i]["ls_mean"], ls_a[i], places=6)
        pr = ea["tukey"]["pairs"][0]
        self.assertAlmostEqual(pr["diff"], ls_a[1] - ls_a[0], places=6)      # 1.455，旧为原始均值之差 2.079
        self.assertAlmostEqual(pr["diff"], 1.45487, places=4)
        fa = next(t for t in o["table"] if t["source"] == "A")
        self.assertAlmostEqual(pr["p"], fa["p"], places=3)                  # 两个水平时 Tukey 与 F 检验应一致
        # 标准误：√(MSE · Σ 1/(9 n_ab) ) 对 A 的边际均值
        mse = o["mse"]
        se_a0 = math.sqrt(mse * sum(1 / ns[(0, b)] for b in range(3)) / 9)
        self.assertAlmostEqual(ea["levels"][0]["ls_se"], se_a0, places=6)
        self.assertEqual(ea["tukey"]["basis"], "ls_means")

    def test_balanced_and_oneway_unchanged(self):
        from collections import OrderedDict
        from spc_lab.stats import glm
        rng = np.random.default_rng(5)
        g = np.concatenate([rng.normal(m, 1, 6) for m in (0, 0.8, 1.5)])
        lab = sum([[str(i)] * 6 for i in range(3)], [])
        o = glm.anova_glm(g, OrderedDict([("G", lab)]))
        for lvl in o["effects"][0]["levels"]:
            self.assertAlmostEqual(lvl["ls_mean"], lvl["mean"], places=8)
        # 平衡两因子：LS 均值 = 原始均值，差值与标准误与旧公式一致
        A = sum([["x", "y"] * 6], [])
        B = sum([["u"] * 2 + ["v"] * 2 + ["w"] * 2] * 2, [])
        yy = rng.normal(size=12)
        o2 = glm.anova_glm(yy, OrderedDict([("A", A), ("B", B)]), interactions="two")
        for e in o2["effects"]:
            for lvl in e["levels"]:
                self.assertAlmostEqual(lvl["ls_mean"], lvl["mean"], places=8)

    def test_qtukey_df1(self):
        from spc_lab.stats import glm
        self.assertAlmostEqual(glm.qtukey(0.95, 2, 1), math.sqrt(2) * 12.7062047362, places=3)   # 旧 18.047
        for k, df, q in [(3, 2, 8.331), (3, 10, 3.877), (4, 20, 3.958), (10, 30, 4.824), (20, 10, 6.47), (3, 5, 4.602)]:
            self.assertAlmostEqual(glm.qtukey(0.95, k, df), q, delta=0.002 * q)
        self.assertAlmostEqual(glm.qtukey(0.99, 2, 2), 14.04, delta=0.02)

    def test_interpretation_mentions_ls(self):
        from spc_lab.studio import interpret
        from spc_lab.stats import glm
        y, fac, *_ = self._data()
        o = glm.anova_glm(y, fac, interactions="two")
        txt = str(interpret.glm(o))
        self.assertIn("最小二乘均值", txt)
        self.assertNotIn("只是近似", txt)


class RealCaseTests(unittest.TestCase):
    """发现 5、9、10：约瑟夫森读数被当计数画 C 图；EWMA 诊断的 ARL₀ 与图上不一致；C 图 ARL₀ 用正态近似、离散度口径不一。"""

    def _run(self, key):
        from spc_lab.studio import realcases
        o = realcases.open_api({"kind": "builtin", "key": key})
        return realcases.run_api({"dataset": o["dataset"]["id"]})

    def test_josephson_not_c_chart(self):
        o = self._run("nist_josephson_cryothermometry")
        self.assertEqual(o["plan"]["chart"], "imr")
        sig = o["result"]["estimates"]["sigma"]
        self.assertLess(sig, 2.0)            # 数据本身的 σ 约 1；C 图时 σ = √2898 ≈ 54

    def test_underdispersed_counts_auto_imr(self):
        from spc_lab.studio import realcases
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(1)
        x = np.round(1000 + rng.normal(0, 1.5, 120))          # 整数“计数”列，但方差远小于均值
        from collections import OrderedDict
        ds = STORE.add("rc_num_counts", OrderedDict([("defect_count", x)]), "imported", {})
        plan = realcases.plan_case(ds, {})
        self.assertEqual(plan["chart"], "imr")
        self.assertTrue(any("泊松" in t for t in plan["reasons"]))

    def test_ewma_arl0_from_chart(self):
        o = self._run("nab_machine_temperature")
        self.assertAlmostEqual(o["arl0"]["arl"], o["result"]["estimates"]["arl0"], places=6)
        self.assertTrue(any("494" in t for t in o["diagnosis"]["zh"]))

    def test_c_chart_poisson_arl0_and_dispersion(self):
        from spc_lab.studio import realcases as RC
        c = 15.7333333333333
        self.assertAlmostEqual(RC.poisson_c_arl0(c, [1])["arl"], 293.6953, places=3)     # 审查里的精确值
        a = RC.poisson_c_arl0(c, [1, 2], {1: {"k": 3.0}, 2: {"n": 8}})
        self.assertLess(abs(a["arl"] - 138.10), 4 * a["se"] + 0.5)   # 自写马尔可夫链 138.10
        o = self._run("nist_wafer_defects")
        self.assertEqual(o["arl0"]["source"], "poisson")
        txt = " ".join(o["diagnosis"]["zh"])
        self.assertIn("第一阶段方差 / 均值 = 1.28", txt)
        self.assertIn("全部 25 个点的方差 / 均值 = 1.58", txt)     # 两种口径都写明是哪一段

    def test_runrules_normal_unchanged(self):
        from spc_lab.stats import runrules as RR
        a = RR.simulate_arl([1, 2], RR.normalize_params(None, [1, 2], preset="we"), reps=4000, seed=1)
        b = RR.simulate_arl([1, 2], RR.normalize_params(None, [1, 2], preset="we"), reps=4000, seed=1,
                            sampler=lambda rng, n: rng.standard_normal(n))
        self.assertEqual(a["arl"], b["arl"])


class NestedRRTests(unittest.TestCase):
    """发现 8：嵌套数据每人都从 0 开始编号也会被提示“像交叉设计”。"""

    def _gen(self, rng, crossed):
        y, pt, op = [], [], []
        parts = rng.normal(0, 2, 5)
        for i in range(3):
            oi = rng.normal(0, 0.5)
            own = parts if crossed else rng.normal(0, 2, 5)
            for j in range(5):
                for _ in range(3):
                    y.append(10 + oi + own[j] + rng.normal(0, 0.3))
                    pt.append(j)
                    op.append("O%d" % i)
        return y, pt, op

    def test_flag_only_when_same_parts(self):
        from spc_lab.stats import msa
        rng = np.random.default_rng(4)
        nested = sum(msa.gauge_rr_nested(*self._gen(rng, False))["crossed_like"] for _ in range(200))
        crossed = sum(msa.gauge_rr_nested(*self._gen(rng, True))["crossed_like"] for _ in range(50))
        self.assertLess(nested / 200, 0.04)          # 旧：100%
        self.assertGreater(crossed / 50, 0.9)
        o = msa.gauge_rr_nested(*self._gen(rng, False))
        self.assertTrue(o["labels_reused"])

    def test_nested_text_neutral(self):
        from spc_lab.stats import msa
        from spc_lab.studio import quality_interpret as QI
        rng = np.random.default_rng(7)
        for _ in range(10):
            o = msa.gauge_rr_nested(*self._gen(rng, False))
            if not o["crossed_like"]:
                break
        txt = str(QI.gage_nested(o))
        self.assertNotIn("交叉型量具 R&R", txt)
        self.assertIn("嵌套设计", txt)


class AlarmShortReferenceTests(unittest.TestCase):
    """发现 12：参考段很短时，“参数已知”的 ARL₀ 校准不再准确，需要提示。"""

    def test_short_reference_warns(self):
        from spc_lab.studio import interpret
        rng = np.random.default_rng(3)
        X = rng.normal(size=(200, 2))
        o = A.explain(X, ["a", "b"], ref_rows=40, alarm=150, window=60)
        txt = str(interpret.alarm(o))
        self.assertIn("参考数据只有 40 行", txt)


class WelchAnovaTests(unittest.TestCase):
    """发现 11：方差不等时没有 Welch 方差分析和 Games–Howell 比较。"""

    def test_two_groups_equal_welch_t(self):
        from spc_lab.stats import hypothesis as H
        rng = np.random.default_rng(2)
        x, y = rng.normal(0, 1, 8), rng.normal(0.8, 3, 15)
        w = H.welch_anova(x, y)
        t = H.t_two(x, y, equal_var=False)
        self.assertAlmostEqual(w["statistic"]["value"], t["statistic"]["value"] ** 2, places=6)
        self.assertAlmostEqual(w["df"][1], t["df"], places=6)
        self.assertAlmostEqual(w["p"], t["p"], places=6)
        gh = w["games_howell"][0]
        self.assertAlmostEqual(gh["p"], t["p"], places=3)      # k=2 时 Games–Howell 就是 Welch t
        self.assertAlmostEqual(gh["diff"], float(y.mean() - x.mean()), places=6)

    def test_size_under_unequal_variances(self):
        from spc_lab.stats import hypothesis as H
        rng = np.random.default_rng(11)
        rej_w = rej_f = 0
        R = 600
        for _ in range(R):
            g = [rng.normal(0, 4, 5), rng.normal(0, 2, 10), rng.normal(0, 1, 20)]
            rej_w += H.welch_anova(*g, pairwise=False)["p"] < 0.05
            rej_f += H.anova_oneway(*g)["p"] < 0.05
        self.assertLess(abs(rej_w / R - 0.05), 0.025, rej_w / R)
        self.assertGreater(rej_f / R, 0.12)          # 复现：经典 F 在小组方差大时明显过多拒绝

    def test_formula_hand_check(self):
        from spc_lab.stats import hypothesis as H
        g = [np.array([1.0, 2, 3, 4]), np.array([2.0, 4, 6, 8, 10]), np.array([5.0, 5.5, 6, 6.5, 7, 7.5])]
        n = np.array([4, 5, 6.0])
        m = np.array([a.mean() for a in g])
        v = np.array([a.var(ddof=1) for a in g])
        w = n / v
        W = w.sum()
        mw = (w * m).sum() / W
        tmp = ((1 - w / W) ** 2 / (n - 1)).sum()
        F = ((w * (m - mw) ** 2).sum() / 2) / (1 + 2 * 1 / 8 * tmp)
        o = H.welch_anova(*g)
        self.assertAlmostEqual(o["statistic"]["value"], F, places=8)
        self.assertAlmostEqual(o["df"][1], 8 / (3 * tmp), places=8)
        with self.assertRaises(Exception):
            H.welch_anova(np.array([1.0, 1, 1]), np.array([1.0, 2, 3]))

    def test_api_and_interpretation(self):
        from collections import OrderedDict
        from spc_lab.studio import analysis
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(5)
        y = np.concatenate([rng.normal(0, 5, 8), rng.normal(1, 0.5, 30), rng.normal(3, 0.5, 30)])
        gcol = ["a"] * 8 + ["b"] * 30 + ["c"] * 30
        ds = STORE.add("rc_num_welch", OrderedDict([("y", y), ("g", gcol)]), "imported", {})
        o = analysis.hypothesis_test({"dataset": ds.id, "test": "welch_anova", "column": "y", "by": "g"})
        self.assertEqual(len(o["games_howell"]), 3)
        txt = str(o["interpretation"])
        self.assertIn("Games–Howell", txt)
        a = analysis.hypothesis_test({"dataset": ds.id, "test": "anova", "column": "y", "by": "g"})
        self.assertLess(a["levene"]["p"], 0.05)
        self.assertIn("p", a["welch"])
        self.assertIn("Welch 方差分析", str(a["interpretation"]))


if __name__ == "__main__":
    unittest.main()
