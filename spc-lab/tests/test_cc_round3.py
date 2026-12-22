"""质量控制图页第三轮：判异规则参数与 ARL、Minitab 加权 σ、第一阶段工作流（剔除、迭代、阶段、给定参数）、
不完整子组、新图种（EWMA、CUSUM、MA、I-MR-R/S、T²、|S|、G、T、符号图、Wilcoxon 图）、变换、标注，
以及界面接线（node 假 DOM）。数值尽量用手算公式或独立的模拟来对照。"""
import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from spc_lab.stats import control as C
from spc_lab.stats import control_ext as CX
from spc_lab.stats import runrules as RR
from spc_lab.stats import sigma as SG
from spc_lab.stats.capability import sigma_within
from spc_lab.studio import cc_api
from spc_lab.studio.analysis import control_chart
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(__file__).resolve().parent.parent / "spc_lab" / "studio" / "static"
HAVE_NODE = bool(shutil.which("node"))

# 手算用的常数表（Montgomery 附表 VI；AIAG SPC 手册）
D2 = {2: 2 / math.sqrt(math.pi), 3: 1.692569, 4: 2.058751, 5: 2.325929, 6: 2.534413}   # d₂(2) = 2/√π
D3 = {2: 0.853, 3: 0.888, 4: 0.880, 5: 0.864, 6: 0.848}


def c4(n):
    return math.sqrt(2.0 / (n - 1)) * math.exp(math.lgamma(n / 2) - math.lgamma((n - 1) / 2))


def make_ds(name="cc3", seed=3, n=123, **extra):
    rng = np.random.default_rng(seed)
    x = rng.normal(10, 1, n)
    x[40] += 6
    cols = OrderedDict(x=x, st=np.array([1.0] * 60 + [2.0] * (n - 60)))
    cols.update(extra)
    return STORE.add(name, cols, "simulated").id


# ---------------------------------------------------------------- 第 9 项：不等子组的 σ（Minitab 加权公式）
class SigmaTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(11)
        self.subs = [rng.normal(0, 2, n) for n in (3, 5, 5, 3, 4, 5, 2, 6)]

    def test_rbar_weighted_by_hand(self):
        f = [D2[s.size] ** 2 / D3[s.size] ** 2 for s in self.subs]
        est = [np.ptp(s) / D2[s.size] for s in self.subs]
        hand = sum(a * b for a, b in zip(f, est)) / sum(f)
        self.assertAlmostEqual(SG.sigma_rbar(self.subs), hand, delta=2e-3 * hand)

    def test_sbar_weighted_by_hand(self):
        h = [c4(s.size) ** 2 / (1 - c4(s.size) ** 2) for s in self.subs]
        est = [np.std(s, ddof=1) / c4(s.size) for s in self.subs]
        hand = sum(a * b for a, b in zip(h, est)) / sum(h)
        self.assertAlmostEqual(SG.sigma_sbar(self.subs), hand, places=10)

    def test_pooled_by_hand(self):
        dfs = sum(s.size - 1 for s in self.subs)
        sp = math.sqrt(sum(((s - s.mean()) ** 2).sum() for s in self.subs) / dfs)
        self.assertAlmostEqual(SG.sigma_pooled(self.subs), sp / c4(dfs + 1), places=10)
        self.assertAlmostEqual(SG.sigma_pooled(self.subs, unbias=False), sp, places=10)

    def test_equal_sizes_reduce_to_rbar_over_d2(self):
        subs = [np.array([1.0, 3, 2, 5, 4]), np.array([2.0, 2, 6, 3, 1])]
        self.assertAlmostEqual(SG.sigma_rbar(subs), (4 + 5) / 2 / D2[5], places=3)
        self.assertAlmostEqual(SG.sigma_sbar(subs), np.mean([np.std(s, ddof=1) for s in subs]) / c4(5), places=10)

    def test_d3_numeric_matches_table(self):
        for n, v in ((2, 0.853), (3, 0.888), (5, 0.864), (10, 0.797), (25, 0.709)):
            self.assertAlmostEqual(SG._d3_numeric(n), v, delta=0.002, msg=n)
        self.assertGreater(SG.d3(40), 0.6)          # 表以外用数值积分

    def test_capability_within_uses_same_functions(self):
        x = np.concatenate(self.subs)
        self.assertAlmostEqual(sigma_within(x, self.subs, "rbar")["sigma"], SG.sigma_rbar(self.subs), places=12)
        self.assertAlmostEqual(sigma_within(x, self.subs, "sbar")["sigma"], SG.sigma_sbar(self.subs), places=12)

    def test_xbar_chart_method_choice(self):
        x = np.concatenate(self.subs)
        g = np.concatenate([[i] * s.size for i, s in enumerate(self.subs)])
        for meth, fn in (("rbar", SG.sigma_rbar), ("sbar", SG.sigma_sbar), ("pooled", SG.sigma_pooled)):
            r = C.xbar_chart(x, groups=list(g), spread="s", method=meth)
            self.assertAlmostEqual(r["estimates"]["sigma"], fn(self.subs), places=5, msg=meth)
        self.assertAlmostEqual(C.xbar_chart(x, groups=list(g), spread="r")["estimates"]["sigma"], SG.sigma_rbar(self.subs), places=5)


# ---------------------------------------------------------------- 第 1、19 项：判异规则参数与在控 ARL
class RulesArlTests(unittest.TestCase):
    def test_rule1_exact(self):
        a = RR.in_control_arl([1])
        self.assertEqual(a["method"], "exact")
        self.assertAlmostEqual(a["arl"], 1 / (2 * 0.5 * math.erfc(3 / math.sqrt(2))), places=6)
        self.assertAlmostEqual(a["arl"], 370.4, places=1)

    def test_we_and_nelson_presets_by_simulation(self):
        # 西方电气 4 条的规则 2 是 8 点：预设常数为 Champ & Woodall (1987) 的马尔可夫链精确值 91.75，与独立的 5 万次模拟一致
        self.assertAlmostEqual(RR.PRESET_ARL["we"]["arl"], 91.75, delta=0.01)
        s = RR.simulate_arl([1, 2, 5, 6], RR.normalize_params(None, preset="we"), reps=50000, seed=7)
        self.assertLess(abs(s["arl"] - 91.75), 4 * s["se"] + 0.2, s)
        # 规则 2 改成 9 点（Nelson 的写法）时约 109（旧版“西方电气 4 条”）
        s9 = RR.simulate_arl([1, 2, 5, 6], reps=50000, seed=7)
        self.assertLess(abs(s9["arl"] - 109.03), 4 * s9["se"] + 0.2, s9)
        n = RR.simulate_arl([1, 2, 3, 4, 5, 6, 7, 8], reps=50000, seed=8)
        self.assertLess(abs(n["arl"] - 73.46), 4 * n["se"] + 0.2, n)

    def test_simulator_matches_markov_values(self):
        # 只用规则 1：模拟与解析值一致
        s = RR.simulate_arl([1], reps=40000, seed=9)
        self.assertLess(abs(s["arl"] - 370.4), 4 * s["se"], s)
        # 规则 2（9 点同侧）单独：ARL = (1 − p⁹)/(p⁹(1 − p)) 的两侧版本，p = 1/2 时为 2·(2⁹ − 1) ≈ 1022 / 2 = 511
        s = RR.simulate_arl([2], reps=30000, seed=10)
        self.assertLess(abs(s["arl"] - 511), 4 * s["se"] + 1, s)

    def test_rule_params_change_detection(self):
        y = [0.5] * 7 + [-0.2]
        cl, sig = [0.0] * 8, [1.0] * 8
        self.assertFalse(C.run_rules(y, cl, sig, [2]).get(2))
        hit = C.run_rules(y, cl, sig, [2], params=RR.normalize_params({"2": {"n": 7}}, [2]))
        self.assertEqual(hit[2], [6])
        # 规则 1 的 k 改成 2.5：控制限跟着变
        r = C.individuals(np.r_[np.zeros(20), 2.8] + np.tile([0, 0.1], 11)[:21], rules={"tests": [1], "params": {"1": {"k": 2.5}}})
        p = r["panels"][0]
        sig_hat = (p["ucl"][0] - p["cl"][0]) / 2.5
        self.assertGreater(sig_hat, 0)

    def test_param_validation(self):
        with self.assertRaises(Exception):
            RR.normalize_params({"5": {"m": 4, "n": 3}}, [5])
        with self.assertRaises(Exception):
            RR.normalize_params({"1": {"k": 9}}, [1])

    def test_custom_arl_cached_and_route(self):
        req = {"rules": [1, 5], "rule_params": {"5": {"k": 1.8}}}
        a = cc_api.rules_arl(req)
        self.assertEqual(a["method"], "simulation")
        self.assertGreater(a["se"], 0)
        self.assertTrue(cc_api.rules_arl(req).get("cached"))
        from spc_lab.studio import server
        self.assertIn("/api/stats/rules_arl", server.ROUTES)

    def test_dispersion_and_attribute_panels_only_rules_1_to_4(self):
        ds = make_ds("cc3-rules", d=np.random.default_rng(5).binomial(80, .06, 123).astype(float))
        r = control_chart({"dataset": ds, "chart": "xbar_r", "column": "x", "size": 5, "rules": "nelson"})
        self.assertEqual(r["panels"][0]["tests"], [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(r["panels"][1]["tests"], [1, 2, 3, 4])
        r = control_chart({"dataset": ds, "chart": "p", "column": "d", "size": 80, "rules": "we"})
        self.assertEqual(r["panels"][0]["tests"], [1, 2])
        txt = json.dumps(r["interpretation"], ensure_ascii=False)
        self.assertIn("规则", txt)


# ---------------------------------------------------------------- 第 2 项：第一阶段工作流
class PhaseOneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = make_ds("cc3-phase")
        cls.x = STORE.get(cls.ds).columns["x"]

    def test_excluded_point_not_used(self):
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "exclude": "41"})
        x = self.x
        keep = np.ones(x.size, bool); keep[40] = False
        mr = np.abs(np.diff(x)); ok = keep[1:] & keep[:-1]
        self.assertAlmostEqual(r["estimates"]["mean"], x[keep].mean(), places=4)
        self.assertAlmostEqual(r["estimates"]["sigma"], mr[ok].mean() / D2[2], places=4)
        self.assertEqual(r["excluded_points"], [41])
        self.assertEqual(r["panels"][0]["excluded"], [40])
        self.assertEqual(r["estimates"]["n_excluded"], 1)

    def test_auto_exclude_rounds_logged(self):
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "auto_exclude": 5})
        self.assertEqual(r["rounds"][0]["round"], 0)
        self.assertIn("41", r["rounds"][1]["excluded_new"])
        self.assertIn(41, r["excluded_points"])
        self.assertNotEqual(r["rounds"][0]["limits"][0]["ucl"], r["rounds"][1]["limits"][0]["ucl"])
        self.assertTrue(any("剔除" in t for t in r["interpretation"]["zh"]["findings"]))

    def test_stages_have_separate_limits(self):
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "stage": "st"})
        st = r["panels"][0]["stages"]
        self.assertEqual([s["name"] for s in st], ["1", "2"] if st[0]["name"] == "1" else [st[0]["name"], st[1]["name"]])
        a = C.individuals(self.x[:60])["estimates"]["mean"]
        b = C.individuals(self.x[60:])["estimates"]["mean"]
        self.assertAlmostEqual(st[0]["cl"], a, places=4)
        self.assertAlmostEqual(st[1]["cl"], b, places=4)
        cl = r["panels"][0]["cl"]
        self.assertAlmostEqual(cl[0], a, places=4)
        self.assertAlmostEqual(cl[-1], b, places=4)       # 控制限按阶段画成台阶

    def test_known_parameters_whole_chart_phase2(self):
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "limits_from": "known", "mu": 10, "sigma": 1})
        self.assertEqual(r["limits_from"], "known")
        self.assertAlmostEqual(r["panels"][0]["ucl"][0], 13.0, places=6)
        self.assertTrue(any("第二阶段" in t for t in r["interpretation"]["zh"]["cautions"] + r["interpretation"]["zh"]["findings"]))
        with self.assertRaises(InputError):
            control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "limits_from": "known"})

    def test_phase1_counts_subgroups_for_subgroup_charts(self):
        r = control_chart({"dataset": self.ds, "chart": "xbar_r", "column": "x", "size": 5, "phase1": 10})
        self.assertEqual(r["panels"][0]["phase1"], 10)
        self.assertEqual(r["axis"]["unit"], "子组")
        self.assertEqual(r["axis"]["x"]["zh"], "子组序号")


# ---------------------------------------------------------------- 第 7 项：不完整的最后一个子组
class PartialSubgroupTests(unittest.TestCase):
    def test_single_value_last_subgroup_reported_and_includable(self):
        ds = STORE.add("cc3-partial", OrderedDict(x=np.random.default_rng(2).normal(size=21)), "simulated").id
        r = control_chart({"dataset": ds, "chart": "xbar_r", "column": "x", "size": 5})
        self.assertEqual(len(r["panels"][0]["y"]), 4)
        self.assertEqual(r["subgroups"]["dropped"], [{"label": "5", "n": 1}])
        self.assertTrue(any("1 个" in t or "丢" in t or "没有画" in t for t in
                            r["interpretation"]["zh"]["cautions"] + r["interpretation"]["zh"]["findings"]))
        r2 = control_chart({"dataset": ds, "chart": "xbar_r", "column": "x", "size": 5, "partial": "include"})
        self.assertEqual(len(r2["panels"][0]["y"]), 5)
        self.assertIsNone(r2["panels"][1]["y"][-1])        # 1 个值的子组没有极差
        # 1 个值的子组：均值的控制限按 n = 1 算（更宽）
        p = r2["panels"][0]
        self.assertGreater(p["ucl"][-1] - p["cl"][-1], p["ucl"][0] - p["cl"][0])

    def test_short_last_subgroup_kept_with_own_limits(self):
        ds = STORE.add("cc3-partial3", OrderedDict(x=np.random.default_rng(4).normal(size=23)), "simulated").id
        r = control_chart({"dataset": ds, "chart": "xbar_r", "column": "x", "size": 5})
        lp = r["subgroups"]["last_partial"]
        self.assertEqual((lp["n"], lp["size"], lp["kept"]), (3, 5, True))
        p = r["panels"][0]
        self.assertGreater(p["ucl"][-1] - p["cl"][-1], p["ucl"][0] - p["cl"][0])


# ---------------------------------------------------------------- 第 6 项：EWMA、CUSUM、MA、I-MR-R/S、T²、|S|
class TimeWeightedTests(unittest.TestCase):
    def setUp(self):
        self.x = np.random.default_rng(21).normal(5, 2, 60)

    def test_ewma_by_hand(self):
        lam, L = 0.2, 2.7
        r = CX.ewma_chart(self.x, lam=lam, L=L)
        sig = np.abs(np.diff(self.x)).mean() / D2[2]
        mu = self.x.mean()
        z, zs, ucl = mu, [], []
        for i, v in enumerate(self.x, 1):
            z = lam * v + (1 - lam) * z
            zs.append(z)
            ucl.append(mu + L * sig * math.sqrt(lam / (2 - lam) * (1 - (1 - lam) ** (2 * i))))
        p = r["panels"][0]
        np.testing.assert_allclose(p["y"], zs, rtol=1e-5)
        np.testing.assert_allclose(p["ucl"], ucl, rtol=1e-5)

    def test_ewma_arl_lucas_saccucci(self):
        self.assertAlmostEqual(CX.ewma_arl(0.1, 2.814), 500, delta=5)      # Lucas & Saccucci (1990) 表
        self.assertAlmostEqual(CX.ewma_arl(0.2, 3.0), 558, delta=5)

    def test_cusum_by_hand_with_fir(self):
        k, h, fir = 0.5, 4.0, 0.5
        r = CX.cusum_chart(self.x, k=k, h=h, fir=fir)
        sig = np.abs(np.diff(self.x)).mean() / D2[2]
        mu = self.x.mean()
        a = b = fir * h
        cp, cm = [], []
        for v in self.x:
            zz = (v - mu) / sig
            a = max(0.0, zz - k + a); b = max(0.0, -zz - k + b)
            cp.append(a * sig); cm.append(-b * sig)
        p = r["panels"][0]
        np.testing.assert_allclose(p["y"], cp, rtol=1e-5, atol=1e-6)
        np.testing.assert_allclose(p["y2"], cm, rtol=1e-5, atol=1e-6)
        self.assertAlmostEqual(p["ucl"][0], h * sig, places=4)

    def test_cusum_detects_shift_and_estimates_start(self):
        x = np.r_[np.random.default_rng(1).normal(0, 1, 30), np.random.default_rng(2).normal(1.5, 1, 20)]
        r = CX.cusum_chart(x, k=0.5, h=4, mu=0, sigma=1)
        sh = r["panels"][0]["shifts"]
        self.assertTrue(sh and sh[0]["side"] == "up")
        self.assertGreaterEqual(int(sh[0]["start"]), 25)
        # Siegmund 近似：单侧 938，双侧 ≈ 469（Montgomery 表 9.3 的双侧值为 465）
        self.assertAlmostEqual(CX.cusum_arl_siegmund(0.5, 5) / 2, 469, delta=5)

    def test_ma_by_hand(self):
        w = 4
        r = CX.ma_chart(self.x, span=w)
        sig = np.abs(np.diff(self.x)).mean() / D2[2]
        mu = self.x.mean()
        p = r["panels"][0]
        for i in (0, 2, 10, 59):
            lo = max(0, i - w + 1)
            self.assertAlmostEqual(p["y"][i], self.x[lo:i + 1].mean(), places=4)
            self.assertAlmostEqual(p["ucl"][i], mu + 3 * sig / math.sqrt(i - lo + 1), places=4)

    def test_between_within_by_hand(self):
        x = self.x
        r = CX.between_within(x, size=5, spread="r")
        subs = [x[i:i + 5] for i in range(0, 60, 5)]
        means = np.array([s.mean() for s in subs])
        s_bw = np.abs(np.diff(means)).mean() / D2[2]
        s_w = np.mean([np.ptp(s) for s in subs]) / D2[5]
        e = r["estimates"]
        self.assertAlmostEqual(e["sigma"], s_bw, places=4)
        self.assertAlmostEqual(e["sigma_within"], s_w, places=4)
        self.assertAlmostEqual(e["sigma_between"], math.sqrt(max(0.0, s_bw ** 2 - s_w ** 2 / 5)), places=4)
        self.assertEqual([p["key"] for p in r["panels"]], ["I", "MR", "R"])

    def test_t2_limits_match_f_quantile(self):
        rng = np.random.default_rng(31)
        p, m, n = 2, 20, 5
        X = rng.normal(size=(m * n, p))
        r = CX.multivariate_subgroups(X, ["a", "b"], size=n)
        d = m * n - m - p + 1
        # 独立的 F 分位数：大样本模拟
        f = (rng.chisquare(p, 800000) / p) / (rng.chisquare(d, 800000) / d)
        q = float(np.quantile(f, 1 - 0.0027))
        hand = p * (m - 1) * (n - 1) / d * q
        self.assertAlmostEqual(r["estimates"]["ucl_phase1"], hand, delta=0.04 * hand)
        self.assertAlmostEqual(r["estimates"]["ucl_phase2"] / r["estimates"]["ucl_phase1"], (m + 1) / (m - 1), places=3)

    def test_gv_constants_by_simulation(self):
        n, p = 5, 2
        b1, b2 = CX.gv_constants(n, p)
        rng = np.random.default_rng(41)
        dets = np.array([np.linalg.det(np.cov(rng.normal(size=(n, p)), rowvar=False)) for _ in range(40000)])
        self.assertAlmostEqual(dets.mean(), b1, delta=0.02 * b1)
        self.assertAlmostEqual(dets.var(), b2, delta=0.06 * b2)
        self.assertAlmostEqual(b1, (n - 1) * (n - 2) / (n - 1) ** 2, places=12)


# ---------------------------------------------------------------- 稀有事件、非参数
HALF_ALPHA = 0.5 * math.erfc(3 / math.sqrt(2))      # Φ(−3) = 0.0013499


class RareAndNonparametricTests(unittest.TestCase):
    def test_g_probability_limits(self):
        rng = np.random.default_rng(51)
        g = rng.geometric(0.02, 200) - 1.0
        r = CX.g_chart(g)
        p = 1 / (g.mean() + 1)
        cl, ucl = r["panels"][0]["cl"][0], r["panels"][0]["ucl"][0]
        self.assertAlmostEqual(cl, math.log(0.5) / math.log(1 - p) - 1, places=3)
        self.assertAlmostEqual(ucl, math.log(HALF_ALPHA) / math.log(1 - p) - 1, places=3)
        # 尾部概率：几何分布 P(G > UCL) ≈ 0.00135
        sim = rng.geometric(p, 2_000_000) - 1
        self.assertAlmostEqual(float(np.mean(sim > ucl)), 0.00135, delta=0.0002)
        self.assertEqual(r["panels"][0]["tests"], [1, 2])
        b = CX.g_chart(g, method="benneyan")
        mean = (1 - p) / p
        self.assertAlmostEqual(b["panels"][0]["ucl"][0], mean + 3 * math.sqrt(1 - p) / p, places=3)

    def test_t_chart_weibull_mle_and_limits(self):
        rng = np.random.default_rng(61)
        t = rng.weibull(2.0, 20000) * 3.0
        beta, eta = CX.weibull_mle(t)
        self.assertAlmostEqual(beta, 2.0, delta=0.05)
        self.assertAlmostEqual(eta, 3.0, delta=0.05)
        r = CX.t_chart(t[:100])
        b, e = CX.weibull_mle(t[:100])
        self.assertAlmostEqual(r["panels"][0]["ucl"][0], e * (-math.log(HALF_ALPHA)) ** (1 / b), places=3)
        ex = CX.t_chart(t[:100], dist="exponential")
        th = t[:100].mean()
        self.assertAlmostEqual(ex["panels"][0]["ucl"][0], -th * math.log(HALF_ALPHA), places=3)

    def test_sign_and_wilcoxon_exact_limits(self):
        x = np.random.default_rng(71).normal(size=200)
        s = CX.nonparametric_chart(x, size=10, kind="sign", theta0=0.0)
        self.assertEqual(s["panels"][0]["ucl"][0], 10)
        self.assertAlmostEqual(s["estimates"]["alpha_actual"], 2 / 1024, places=6)
        w = CX.nonparametric_chart(x, size=10, kind="wilcoxon", theta0=0.0)
        self.assertEqual(w["panels"][0]["ucl"][0], 55)
        vals, pr = CX.signrank_dist(10)
        self.assertAlmostEqual(sum(pr), 1.0, places=12)
        self.assertAlmostEqual(sum(q for v, q in zip(vals, pr) if abs(v) >= 55), 2 / 1024, places=12)
        self.assertAlmostEqual(sum(q for v, q in zip(vals, pr) if abs(v) >= 53), 4 / 1024, places=12)   # T⁺ = 0, 1 及对称


# ---------------------------------------------------------------- API：变换、解读、标注、整体
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(81)
        cls.ds = make_ds("cc3-api", tt=rng.lognormal(1, 0.6, 123), ar=np.cumsum(rng.normal(size=123)) * 0.3 + 10)

    def test_boxcox_and_johnson(self):
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "tt", "transform": "boxcox"})
        self.assertLess(abs(r["transform"]["lambda_mle"]), 0.5)
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "tt", "transform": "boxcox", "lambda": 0})
        x = STORE.get(self.ds).columns["tt"]
        self.assertAlmostEqual(r["panels"][0]["y"][0], math.log(x[0]), places=4)
        j = control_chart({"dataset": self.ds, "chart": "imr", "column": "tt", "transform": "johnson"})
        self.assertEqual(j["transform"]["kind"], "johnson")
        self.assertIn(j["transform"]["family"], ("SB", "SL", "SU"))
        self.assertTrue(any("Johnson" in t for t in j["interpretation"]["zh"]["findings"]))

    def test_interpretation_we_arl_not_92_and_arima_pointer(self):
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "ar", "rules": "we"})
        txt = json.dumps(r["interpretation"], ensure_ascii=False)
        self.assertNotIn("每 92", txt)
        self.assertNotIn("every 92", txt)
        self.assertIn("91.8", txt)                          # 西方电气 4 条（规则 2 为 8 点）：91.75
        self.assertIn("连续 8 点", txt)
        self.assertIn("预测", txt)
        self.assertIn("ARIMA", txt)
        self.assertNotIn("模拟”页", txt)
        self.assertAlmostEqual(r["arl0"]["arl"], 91.75, delta=0.01)
        self.assertNotIn("rule_params", r["panels"][0])        # 规则 2 的 8 点是西方电气预设自己的默认值，不算“改过”

    def test_annotations_round_trip_and_validation(self):
        ann = [{"panel": "I", "i": 40, "text": "换料"}, {"panel": "I", "i": 10, "i2": 20, "text": "新操作员"}]
        r = control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "annotations": ann})
        self.assertEqual(r["annotations"], ann)
        self.assertEqual(r["input"].get("dataset"), "cc3-api")
        with self.assertRaises(InputError):
            control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "annotations": [{"i": 1, "text": "x" * 201}]})
        with self.assertRaises(InputError):
            control_chart({"dataset": self.ds, "chart": "imr", "column": "x", "annotations": [{"i": 5, "i2": 2, "text": "a"}]})

    def test_every_new_chart_runs(self):
        rng = np.random.default_rng(91)
        X = rng.normal(size=(120, 3))
        ds = STORE.add("cc3-all", OrderedDict(x=rng.normal(10, 1, 120), a=X[:, 0], b=X[:, 1], c=X[:, 2],
                                              gg=rng.geometric(0.02, 120) - 1.0, tt=rng.weibull(1.3, 120) * 5), "simulated").id
        cases = [dict(chart="ewma", column="x", size=5), dict(chart="cusum", column="x", fir=0.5), dict(chart="ma", column="x", span=5),
                 dict(chart="imr_r", column="x", size=5), dict(chart="imr_s", column="x", size=5),
                 dict(chart="t2", columns=["a", "b", "c"], size=5, both=True), dict(chart="gv", columns=["a", "b", "c"], size=5),
                 dict(chart="g", column="gg"), dict(chart="t", column="tt"), dict(chart="np_sign", column="x", size=10),
                 dict(chart="np_wilcoxon", column="x", size=10)]
        for c in cases:
            r = control_chart({"dataset": ds, **c})
            self.assertTrue(r["panels"], c)
            self.assertTrue(r["interpretation"]["zh"]["headline"], c)
            self.assertTrue(r["axis"]["x"]["zh"], c)
        r = control_chart({"dataset": ds, "chart": "t2", "columns": ["a", "b", "c"], "size": 5, "both": True})
        self.assertEqual([p["key"] for p in r["panels"]], ["T2", "GV"])


# ---------------------------------------------------------------- 界面接线（node 假 DOM）
def _cc_dom_builder():
    """把 index.html 里质量控制图页那一节转成 node 里建 DOM 的脚本。"""
    from html.parser import HTMLParser
    src = (STATIC / "index.html").read_text(encoding="utf-8")
    a = src.index('<section class="tab hidden" id="tab-cc">')
    b = src.index("</section>", a) + len("</section>")
    lines = ["const __stack = [document.body];"]

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            d = {k: (v if v is not None else "") for k, v in attrs}
            lines.append(f"{{ const e = document.createElement({json.dumps(tag)}); "
                         f"for (const [k, v] of Object.entries({json.dumps(d, ensure_ascii=False)})) e.setAttribute(k, v); "
                         + ("if (e.tagName === 'OPTION') { e.value = e.getAttribute('value') || ''; e.selected = e.hasAttribute('selected'); } " if tag == "option" else "")
                         + "__stack[__stack.length - 1].append(e); "
                         + ("" if tag in ("input", "br", "img") else "__stack.push(e); ") + "}")

        def handle_endtag(self, tag):
            if tag not in ("input", "br", "img"):
                lines.append("__stack.pop();")

        def handle_data(self, data):
            if data.strip():
                lines.append(f"__stack[__stack.length - 1].append({json.dumps(data, ensure_ascii=False)});")
    P().feed(src[a:b])
    return "\n".join(lines)


NODE_PRELUDE = r"""
for (const fn of ["createElement", "createElementNS"]) {
  const orig = document[fn].bind(document);
  document[fn] = (...a) => { const e = orig(...a); e.style.setProperty = (k, v) => { e.style[k] = v; }; return e; };
}
// select 的 value：跟着选中的 option 走
Object.defineProperty(Object.getPrototypeOf(document.createElement("select")), "value", {
  get() { if (this.tagName === "SELECT") { const o = this.options.find(o => o.selected) || this.options.find(o => !o.disabled) ; return o ? o.value : ""; } return this._v === undefined ? (this.attrs.value || "") : this._v; },
  set(v) { if (this.tagName === "SELECT") { this.options.forEach(o => { o.selected = o.value === String(v); }); } else this._v = String(v); },
  configurable: true });
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CcUiNodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_panels import FAKE_DOM
        cls.FAKE_DOM = FAKE_DOM
        ds = make_ds("cc3-ui")
        ann = [{"panel": "I", "i": 5, "text": "换料批次"}, {"panel": "I", "i": 10, "i2": 14, "text": "新操作员"}]
        cls.res = control_chart({"dataset": ds, "chart": "imr", "column": "x", "exclude": "3", "stage": "st", "annotations": ann})
        cls.res_auto = control_chart({"dataset": ds, "chart": "imr", "column": "x"})
        cls.res_auto["estimates"]["lag1"] = 0.62
        dsp = STORE.add("cc3-ui-p", OrderedDict(x=np.random.default_rng(2).normal(size=21)), "simulated").id
        cls.res_drop = control_chart({"dataset": dsp, "chart": "xbar_r", "column": "x", "size": 5})
        cls.ds = ds

    def run_cc(self, scenario):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump({"res": self.res, "auto": self.res_auto, "drop": self.res_drop}, tmp, ensure_ascii=False)
        tmp.close()
        try:
            pre = NODE_PRELUDE + _cc_dom_builder() + r"""
const DATA = JSON.parse(fs.readFileSync(process.env.CC_JSON, "utf8"));
global.LANG = "zh"; global.trEn = t => t;
global.numOrNull = (id) => { const v = String($(id).value || "").trim(); return v === "" ? null : Number(v); };
setDatasets([{ id: "cc3-ui", name: "cc3-ui", rows: 123, columns: ["x", "st"], numeric: ["x", "st"] }]);
const pages = []; global.goPage = (p) => pages.push(p);
const registered = []; global.registerPageResult = (p, q, r) => registered.push({ p, q, r });
const calls = []; global.recordCall = (u, b) => calls.push({ u, b });
// 预测页的几个控件
for (const [tag, id] of [["select", "fcDs"], ["select", "fcCol"], ["select", "fcModel"], ["button", "fcRun"]]) {
  const e = document.createElement(tag); e.setAttribute("id", id); document.body.append(e);
}
for (const [id, vals] of [["fcDs", ["cc3-ui"]], ["fcCol", ["x"]], ["fcModel", ["ets", "arima"]]])
  vals.forEach(v => { const o = document.createElement("option"); o.setAttribute("value", v); o.value = v; $(id).append(o); });
let fcClicked = 0; $("fcRun").addEventListener("click", () => fcClicked++);
let reply = DATA.res;
global.fetch = (url, opt) => {
  const body = opt && opt.body ? JSON.parse(opt.body) : {};
  posted.push({ url, body });
  let res = null;
  if (url === "/api/stats/rules_arl") res = { arl: 109.0, se: 0.075, method: "simulation", reps: 2000000 };
  else if (url === "/api/stats/chart") res = JSON.parse(JSON.stringify(reply));
  if (!res) return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ error: "离线测试" }) });
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(res) });
};
for (const f of ["cc.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
fillCcColumns({ id: "cc3-ui", columns: ["x", "st"], numeric: ["x", "st"] });
const svgTexts = (root) => root.querySelectorAll("text").map(t => t.textContent).join("|");
(async () => { try {
"""
            post_ = r"""
} catch (e) { console.log(JSON.stringify({ error: String(e && e.stack || e) })); } })();
"""
            out = subprocess.run(["node", "-", str(STATIC)], input="process.argv.splice(1, 1);\n" + self.FAKE_DOM + pre + scenario + post_, capture_output=True,
                                 text=True, timeout=60, env={**os.environ, "CC_JSON": tmp.name})
        finally:
            os.unlink(tmp.name)
        if out.returncode:
            raise AssertionError(out.stderr or out.stdout)
        res = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertNotIn("error", res, res.get("error"))
        return res

    def test_node_check(self):
        for name in ("cc.js", "i18n.js"):
            r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, name + r.stderr)

    def test_rule_list_presets_custom_and_params(self):
        r = self.run_cc(r"""
const out = {};
out.boxes = $("ccRuleList").querySelectorAll("input").filter(i => i.getAttribute("type") === "checkbox").length;
out.weTicked = [1,2,3,4,5,6,7,8].filter(t => $("ccR" + t).checked);
$("ccRules").value = "nelson"; $("ccRules").dispatchEvent(new Event("change", { bubbles: true }));
out.nelsonTicked = [1,2,3,4,5,6,7,8].filter(t => $("ccR" + t).checked).length;
$("ccR3").checked = false; $("ccR3").dispatchEvent(new Event("change", { bubbles: true }));
out.custom = $("ccRules").value;
$("ccR2_n").value = "7";
out.req = rulesRequest();
await new Promise(r => setTimeout(r, 450));
out.arlPosted = posted.filter(p => p.url === "/api/stats/rules_arl").map(p => p.body);
out.arlText = $("ccArl").textContent;
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["boxes"], 8)
        self.assertEqual(r["weTicked"], [1, 2, 5, 6])
        self.assertEqual(r["nelsonTicked"], 8)
        self.assertEqual(r["custom"], "custom")
        self.assertEqual(r["req"], {"rules": [1, 2, 4, 5, 6, 7, 8], "rule_params": {"2": {"n": 7}}})
        self.assertTrue(r["arlPosted"] and r["arlPosted"][-1]["rule_params"] == {"2": {"n": 7}}, r["arlPosted"])
        self.assertIn("109", r["arlText"])
        self.assertIn("标准误", r["arlText"])

    def test_form_sync_and_request(self):
        r = self.run_cc(r"""
const out = {};
const vis = id => !$(id).classList.contains("hidden");
$("ccChart").value = "xbar_r"; syncCcForm(); out.subLabel = $("ccPhase1Label").textContent;
$("ccChart").value = "imr"; syncCcForm(); out.ptLabel = $("ccPhase1Label").textContent;
$("ccChart").value = "ewma"; syncCcForm(); out.ewma = vis("ccEwmaBox") && vis("ccSubBox") && !vis("ccCusumBox");
$("ccSubMode").value = "none"; syncCcForm(); out.noneOk = $("ccSubMode").value === "none" && !vis("ccMethodBox");
$("ccChart").value = "t2"; syncCcForm(); out.t2 = vis("ccColsBox") && !vis("ccColBox") && $("ccSubMode").value !== "none";
$("ccChart").value = "pareto"; syncCcForm(); out.pareto = !vis("ccRulesPanel") && !vis("ccLimWrap");
$("ccChart").value = "imr"; $("ccLimSrc").value = "known"; syncCcForm(); out.known = vis("ccKnownBox");
$("ccMu").value = "10"; $("ccSigma").value = "1";
$("ccExclude").value = "3, 7-9"; $("ccStage").value = "st"; $("ccAutoRounds").value = "2";
out.req = ccRequest();
$("ccChart").value = "cusum"; $("ccLimSrc").value = "estimate"; syncCcForm(); $("ccSubMode").value = "none"; syncCcForm();
$("ccFir").value = "0.5";
out.cusum = ccRequest();
out.parse = parseExcl("3, 7-9；12"); out.fmt = formatExcl([1,2,3,5,7,8]);
console.log(JSON.stringify(out));
""")
        self.assertIn("子组", r["subLabel"])
        self.assertIn("点", r["ptLabel"])
        self.assertTrue(r["ewma"] and r["noneOk"] and r["t2"] and r["pareto"] and r["known"], r)
        q = r["req"]
        self.assertEqual((q["limits_from"], q["mu"], q["sigma"], q["exclude"], q["stage"], q["auto_exclude"]),
                         ("known", 10, 1, "3, 7-9", "st", 2))
        self.assertEqual((r["cusum"]["fir"], r["cusum"].get("by"), r["cusum"].get("size")), (0.5, None, None))
        self.assertEqual(r["parse"], [3, 7, 8, 9, 12])
        self.assertEqual(r["fmt"], "1-3, 5, 7, 8")

    def test_render_phase_labels_axis_titles_excluded_annotations_stages(self):
        r = self.run_cc(r"""
const out = {};
const box = document.createElement("div");
renderCc(DATA.res, box);          // 与“一键流程”相同的调用方式（不带交互）
const svgs = box.querySelectorAll("svg");
out.n = svgs.length;
out.t = svgTexts(svgs[0]);
out.hollow = svgs[0].querySelectorAll("circle").filter(c => c.getAttribute("class") === "ccex").length;
out.annRect = svgs[0].querySelectorAll("rect").filter(c => c.getAttribute("class") === "ccann").length;
out.hot = svgs[0].querySelectorAll("circle").filter(c => c.getAttribute("class") === "ccpt").length;
out.rules = box.querySelectorAll("p").map(p => p.textContent).filter(t => t.startsWith("本图套用的判异规则"));
out.tables = box.querySelectorAll("h3").map(h => h.textContent);
const k = document.createElement("div");
const known = JSON.parse(JSON.stringify(DATA.res)); known.limits_from = "known"; known.params_given = "all"; known.panels.forEach(p => { p.phase1 = null; p.stages = null; });
renderCc(known, k); out.known = svgTexts(k.querySelectorAll("svg")[0]);
const f = document.createElement("div");
const p1 = JSON.parse(JSON.stringify(DATA.auto)); p1.estimates.phase1 = 50; p1.panels.forEach(p => { p.phase1 = 50; });
renderCc(p1, f); out.p1 = svgTexts(f.querySelectorAll("svg")[0]);
// 预测页用的老调用方式
out.legacy = svgTexts(ccPlot(DATA.auto.panels[0], { height: 210 }));
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["n"], 2)
        for s in ("换料批次", "新操作员", "观测序号", "单值", "第一阶段（全部数据用来估计控制限）"):
            self.assertIn(s, r["t"], s)
        self.assertEqual(r["hollow"], 1)
        self.assertEqual(r["annRect"], 1)
        self.assertEqual(r["hot"], 0)                       # 不带交互时没有热区
        self.assertEqual(len(r["rules"]), 2)
        self.assertIn("1–4", r["rules"][1])                  # 移动极差图只做 1–4
        self.assertIn("各阶段的控制限", r["tables"])
        self.assertIn("图上的标注", r["tables"])
        self.assertIn("第二阶段（控制限来自给定参数）", r["known"])
        self.assertIn("第一阶段（估计控制限）", r["p1"])
        self.assertIn("第二阶段（监控）", r["p1"])
        self.assertIn("观测序号", r["legacy"])

    def test_click_point_annotate_and_exclude(self):
        r = self.run_cc(r"""
const out = {};
reply = DATA.auto;
$("ccChart").value = "imr"; syncCcForm(); $("ccCol").value = "x";
await ccRunNow(); await tick();
out.iterEnabled = !$("ccIterate").disabled;
const hot = $("ccOut").querySelectorAll("circle").filter(c => c.getAttribute("class") === "ccpt");
out.hot = hot.length;
hot[7].dispatchEvent(new Event("click", { bubbles: true }));
out.menu = !!$("ccPointBox");
$("ccAnnText").value = "换刀"; $("ccAnnAdd").click(); await tick();
out.anns = CC.annotations;
out.svgHasNote = svgTexts($("ccOut")).includes("换刀");
out.lastCall = calls.filter(c => c.u === "/api/stats/chart").pop().b.annotations;
out.registered = registered.length && registered[registered.length - 1].r.annotations;
// 剔除第 41 点（离群点）
const hot2 = $("ccOut").querySelectorAll("circle").filter(c => c.getAttribute("class") === "ccpt");
hot2[40].dispatchEvent(new Event("click", { bubbles: true }));
$("ccPointEx").click(); await tick(); await tick();
const last = posted.filter(p => p.url === "/api/stats/chart").pop().body;
out.exclude = last.exclude; out.annSent = last.annotations;
out.log = CC.log.map(x => x.excluded_new);
console.log(JSON.stringify(out));
""")
        self.assertTrue(r["iterEnabled"])
        self.assertEqual(r["hot"], 123 * 2 - 1)               # 单值 123 个 + 移动极差 122 个
        self.assertTrue(r["menu"])
        self.assertEqual(r["anns"], [{"panel": "I", "i": 7, "text": "换刀"}])
        self.assertTrue(r["svgHasNote"])
        self.assertEqual(r["lastCall"], [{"panel": "I", "i": 7, "text": "换刀"}])
        self.assertEqual(r["registered"], [{"panel": "I", "i": 7, "text": "换刀"}])
        self.assertEqual(r["exclude"], "41")
        self.assertEqual(r["annSent"], [{"panel": "I", "i": 7, "text": "换刀"}])
        self.assertEqual(r["log"], [[], ["41"]])

    def test_iterate_button_adds_phase1_signals(self):
        r = self.run_cc(r"""
const out = {};
reply = DATA.auto;
$("ccChart").value = "imr"; syncCcForm(); $("ccCol").value = "x";
await ccRunNow(); await tick();
const flagged = DATA.auto.panels[0].flagged.filter(f => f.tests.includes(1)).map(f => f.i + 1);
out.expected = formatExcl(flagged.concat(DATA.auto.panels[1].flagged.filter(f => f.tests.includes(1)).map(f => f.i + 1)));
$("ccIterate").click(); await tick(); await tick();
out.exclude = posted.filter(p => p.url === "/api/stats/chart").pop().body.exclude;
out.logLen = CC.log.length;
out.logTable = $("ccOut").querySelectorAll("h3").map(h => h.textContent).includes("剔除失控点、重算控制限的记录");
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["exclude"], r["expected"])
        self.assertEqual(r["logLen"], 2)
        self.assertTrue(r["logTable"])

    def test_autocorr_button_and_partial_notice(self):
        r = self.run_cc(r"""
const out = {};
reply = DATA.auto;
$("ccChart").value = "imr"; syncCcForm(); $("ccCol").value = "x";
await ccRunNow(); await tick();
$("ccToForecast").click(); await new Promise(r => setTimeout(r, 80));
out.pages = pages; out.model = $("fcModel").value; out.col = $("fcCol").value; out.ran = fcClicked;
reply = DATA.drop;
$("ccChart").value = "xbar_r"; syncCcForm(); $("ccSubMode").value = "size"; syncCcForm();
await ccRunNow(); await tick();
out.keep = !!$("ccKeepPartial");
$("ccKeepPartial").click(); await tick();
out.partial = posted.filter(p => p.url === "/api/stats/chart").pop().body.partial;
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["pages"], ["forecast"])
        self.assertEqual((r["model"], r["col"], r["ran"]), ("arima", "x", 1))
        self.assertTrue(r["keep"])
        self.assertEqual(r["partial"], "include")


class StaticTextTests(unittest.TestCase):
    def test_html_ids_and_i18n(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for i in ("ccRulesPanel", "ccRuleList", "ccArl", "ccPhasePanel", "ccLimSrc", "ccExclude", "ccStage", "ccIterate",
                  "ccAutoRounds", "ccPartial", "ccEwmaBox", "ccCusumBox", "ccMaBox", "ccRareBox", "ccNpBox", "ccTransBox", "ccCols"):
            self.assertIn(f'id="{i}"', html, i)
        self.assertNotIn("用前几个点估计控制限</label>", html.replace('id="ccPhase1Label">用前几个点估计控制限', ""))
        i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
        for k in ("第一阶段与控制限", "剔除失控点后重算", "EWMA 图（指数加权移动平均）", "第二阶段（监控）"):
            self.assertIn(f'"{k}"', i18n, k)
        for f in (STATIC.parent / "interpret").glob("*.py"):
            self.assertNotIn('"we": 92', f.read_text(encoding="utf-8"), f.name)


if __name__ == "__main__":
    unittest.main()
