"""控制图库（第 1 批，单变量）的测试。

1. 每个方法的统计量与一份独立的逐点纯 Python 实现一致；
2. 向量化（多路径并行、中途筛选）与逐条计算一致；
3. 与引擎内置图、以及参数极限情形（AEWMA→Shewhart/EWMA，GLR 窗口 1）一致；
4. 在控 ARL₀ 与文献值一致（固定种子的蒙特卡洛，容差 4 倍标准误）；
5. 每个方法都能用同一个 calibrate_h 校准到目标 ARL₀，并通过独立验证。
"""
import math
import unittest

import numpy as np

from spc_lab.charts import REGISTRY, get_chart, list_methods

UNI = [k for k, c in REGISTRY.items() if c.family == "univariate"]
from spc_lab.engine.charts import ChartSpec, ChartState
from spc_lab.engine.metrics import summarize
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import PURPOSE, calibrate_h, judge_ic, make_rng, simulate_run_lengths


# ---------------------------------------------------------------- 独立的逐点参考实现
def ref_shewhart(y, **_):
    return [abs(v) for v in y]


def ref_rules(y, rule2=True, rule3=True, run=0):
    out, runlen, side = [], 0, 0
    for t in range(len(y)):
        s = abs(y[t])
        last3, last5 = y[max(0, t - 2):t + 1], y[max(0, t - 4):t + 1]
        if rule2:
            for sign in (1, -1):
                v = sorted((sign * u for u in last3), reverse=True)
                if len(v) >= 2:
                    s = max(s, 1.5 * v[1])
        if rule3:
            for sign in (1, -1):
                v = sorted((sign * u for u in last5), reverse=True)
                if len(v) >= 4:
                    s = max(s, 3 * v[3])
        if run:
            sg = int(y[t] > 0) - int(y[t] < 0)
            runlen = runlen + 1 if (sg == side and sg != 0) else (1 if sg != 0 else 0)
            side = sg
            if runlen >= run:
                s = math.inf
        out.append(max(s, 0.0))
    return out


def ref_mr(y, **_):
    return [0.0] + [abs(y[t] - y[t - 1]) for t in range(1, len(y))]


def ref_ewma(y, lam=0.1, limits="steady"):
    z, out = 0.0, []
    for t, v in enumerate(y, 1):
        z = lam * v + (1 - lam) * z
        var = lam / (2 - lam) * ((1 - (1 - lam) ** (2 * t)) if limits == "time" else 1)
        out.append(abs(z) / math.sqrt(var))
    return out


def ref_cusum(y, k=0.5, headstart=0.0):
    cp = cm = headstart
    out = []
    for v in y:
        cp, cm = max(0, cp + v - k), max(0, cm - v - k)
        out.append(max(cp, cm))
    return out


def ref_aewma(y, lam=0.1, k=3.0):
    z, out = 0.0, []
    for v in y:
        e = v - z
        if e > k:
            z += e - (1 - lam) * k
        elif e < -k:
            z += e + (1 - lam) * k
        else:
            z += lam * e
        out.append(abs(z))
    return out


def ref_glr(y, window=50):
    out = []
    for t in range(len(y)):
        best = 0.0
        for j in range(1, min(t + 1, window) + 1):  # 变点后有 j 个观测
            s = sum(y[t - j + 1:t + 1])
            best = max(best, s * s / (2 * j))
        out.append(best)
    return out


def ref_ewms(y, lam=0.1, side="upper"):
    s2, out = 1.0, []
    for v in y:
        s2 = lam * v * v + (1 - lam) * s2
        ls = math.log(s2)
        out.append(max({"upper": ls, "lower": -ls, "two": abs(ls)}[side], 0.0))
    return out


def ref_cusum_scale(y, sigma1=1.5):
    s2 = sigma1 ** 2
    k = s2 * math.log(s2) / (s2 - 1)
    c, out = 0.0, []
    for v in y:
        inc = v * v - k if sigma1 > 1 else k - v * v
        c = max(0.0, c + inc)
        out.append(c)
    return out


REFS = {
    "shewhart": (ref_shewhart, [{}]),
    "shewhart_rules": (ref_rules, [{}, {"rule2": False}, {"rule3": False, "run": 8}, {"run": 3}]),
    "moving_range": (ref_mr, [{}]),
    "ewma": (ref_ewma, [{}, {"lam": 0.3, "limits": "time"}]),
    "cusum": (ref_cusum, [{}, {"k": 1.0, "headstart": 2.0}]),
    "adaptive_ewma": (ref_aewma, [{}, {"lam": 0.2, "k": 1.0}]),
    "glr_mean": (ref_glr, [{"window": 1}, {"window": 7}, {"window": 50}]),
    "ewma_variance": (ref_ewms, [{}, {"lam": 0.2, "side": "lower"}, {"side": "two"}]),
    "cusum_scale": (ref_cusum_scale, [{}, {"sigma1": 0.7}]),
}


def lib(method, **p):
    return ChartSpec(type="library", method=method, params=p)


class RegistryTests(unittest.TestCase):
    def test_every_method_has_reference_and_schema(self):
        self.assertEqual(set(UNI), set(REFS))
        for m in list_methods():
            self.assertTrue(m["title"] and m["reference"] and m["detects"])
            for p in m["params"]:
                self.assertIn(p["kind"], ("float", "int", "bool", "choice", "text"))   # text：nn_custom 的网络结构 JSON

    def test_parameter_validation(self):
        with self.assertRaises(ValueError):
            get_chart("nope")
        with self.assertRaises(ValueError):
            get_chart("ewma", lam=0)          # λ 须 > 0
        with self.assertRaises(ValueError):
            get_chart("ewma", lam=1.5)
        with self.assertRaises(ValueError):
            get_chart("ewma", limits="weird")
        with self.assertRaises(ValueError):
            get_chart("ewma", typo=1)
        with self.assertRaises(ValueError):
            get_chart("glr_mean", window=2.5)
        with self.assertRaises(ValueError):
            get_chart("cusum_scale", sigma1=1.0)
        with self.assertRaises(ValueError):
            get_chart("shewhart_rules", run=1)
        with self.assertRaises(ValueError):
            ChartSpec(type="library", method="ewma", params={"lam": -1})
        self.assertIs(get_chart("shewhart_rules", rule2="false").rule2, False)

    def test_labels_distinguish_parameters(self):
        self.assertNotEqual(lib("ewma", lam=0.1).label(), lib("ewma", lam=0.2).label())
        self.assertEqual(lib("ewma").label(), "ewma(lam=0.1)")


class StatisticTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(42)
        self.y = rng.normal(size=120)
        self.y[60:] += 1.2  # 后半段有偏移，覆盖更多分支

    def test_matches_reference_implementation(self):
        for method, (ref, cases) in REFS.items():
            for p in cases:
                with self.subTest(method=method, params=p):
                    got = get_chart(method, p).statistic(self.y, standardized=True)
                    want = np.array(ref(list(self.y), **p))
                    np.testing.assert_allclose(got, want, rtol=1e-10, atol=1e-12)

    def test_vectorised_and_select_match_single_path(self):
        rng = np.random.default_rng(7)
        Y = rng.normal(size=(4, 40))
        for method, (_, cases) in REFS.items():
            p = cases[-1]
            with self.subTest(method=method):
                ch = get_chart(method, p)
                single = np.array([ch.statistic(Y[i], standardized=True) for i in range(4)])
                st = ch.start(4)
                idx = np.arange(4)
                for t in range(1, 41):
                    s = ch.step(st, Y[idx, t - 1], t)
                    np.testing.assert_allclose(s, single[idx, t - 1], atol=1e-12)
                    if t == 15:  # 中途去掉第 2 条路径
                        keep = idx != 1
                        st, idx = ch.select(st, keep), idx[keep]

    def test_same_as_engine_builtin_charts(self):
        pairs = [(lib("shewhart"), ChartSpec(type="shewhart")),
                 (lib("ewma", lam=0.2, limits="time"), ChartSpec(type="ewma", lam=0.2, limits="time")),
                 (lib("cusum", k=0.75, headstart=1.0), ChartSpec(type="cusum", k=0.75, headstart=1.0))]
        for a, b in pairs:
            sa, sb = ChartState(a, 1), ChartState(b, 1)
            for t, v in enumerate(self.y, 1):
                self.assertAlmostEqual(sa.update(np.array([v]), t)[0], sb.update(np.array([v]), t)[0], places=12)

    def test_parameter_limits(self):
        y = self.y
        np.testing.assert_allclose(get_chart("adaptive_ewma", k=0).statistic(y, True), np.abs(y))
        z = get_chart("adaptive_ewma", lam=0.2, k=50).statistic(y, True)
        np.testing.assert_allclose(z, np.array(ref_ewma(list(y), 0.2)) * math.sqrt(0.2 / 1.8))
        np.testing.assert_allclose(get_chart("glr_mean", window=1).statistic(y, True), y * y / 2)
        off = get_chart("shewhart_rules", rule2=False, rule3=False)
        np.testing.assert_allclose(off.statistic(y, True), np.abs(y))

    def test_residual_library_chart_on_ar1(self):
        spec = ChartSpec(type="library", method="cusum", residual=True, phi_model=0.5)
        cs = ChartState(spec, 1)
        x = self.y
        out = [cs.update(np.array([v]), t)[0] for t, v in enumerate(x, 1)]
        r = [x[0]] + [(x[t] - 0.5 * x[t - 1]) / math.sqrt(0.75) for t in range(1, len(x))]
        np.testing.assert_allclose(out, ref_cusum(r))
        self.assertTrue(spec.label().startswith("Res-"))


class PhaseOneTests(unittest.TestCase):
    def test_fit_and_monitor_real_scale(self):
        rng = np.random.default_rng(3)
        phase1 = 50 + 2 * rng.normal(size=500)
        ch = get_chart("ewma", lam=0.2).fit(phase1)
        self.assertAlmostEqual(ch.center, 50, delta=0.3)
        self.assertAlmostEqual(ch.scale, 2, delta=0.2)
        self.assertAlmostEqual(get_chart("ewma").fit(phase1, scale="sd").scale, np.std(phase1, ddof=1))
        phase2 = np.r_[50 + 2 * rng.normal(size=100), 53 + 2 * rng.normal(size=100)]
        res = ch.monitor(phase2, h=3.0)
        self.assertIsNotNone(res["first_alarm"])
        self.assertGreater(res["first_alarm"], 100)  # 偏移从第 101 点开始（报警前无误报，种子固定）
        with self.assertRaises(ValueError):
            ch.fit([1.0, 1.0, 1.0])
        with self.assertRaises(ValueError):
            ch.monitor(phase2, h=0)


class ARLTests(unittest.TestCase):
    """在控 ARL₀ 与文献值对照（正态、参数已知）。"""

    def arl(self, spec, h, n=20000, seed=11):
        s = summarize(simulate_run_lengths(ProcessSpec(), spec, h, n, 6000, make_rng(seed, 77)))
        return s["restricted_mean"], s["mcse"]

    def check(self, spec, h, ref):
        a, se = self.arl(spec, h)
        self.assertLess(abs(a - ref), 4 * se, f"{spec.label()} ARL0={a:.2f}±{se:.2f}，文献值 {ref}")

    def test_shewhart_370(self):
        self.check(lib("shewhart"), 3.0, 1 / (2 * (1 - 0.5 * (1 + math.erf(3 / math.sqrt(2))))))

    def test_western_electric_rules_champ_woodall(self):
        self.check(lib("shewhart_rules", run=8), 3.0, 91.75)            # 四条规则
        self.check(lib("shewhart_rules", rule3=False), 3.0, 225.44)    # 规则 1、2

    def test_ewma_lucas_saccucci(self):
        self.check(lib("ewma", lam=0.1), 2.814, 500.0)  # λ=0.1, L=2.814 → ARL₀≈500

    def test_cusum_two_sided(self):
        self.check(lib("cusum"), 4.0, 168.0)  # k=0.5, h=4：单侧 336，双侧约 168

    def test_variance_charts_react_to_larger_sd(self):
        for spec, h in [(lib("cusum_scale"), 5.0), (lib("ewma_variance"), 0.8), (lib("moving_range"), 3.686)]:
            ic = summarize(simulate_run_lengths(ProcessSpec(), spec, h, 3000, 4000, make_rng(1, 1)))
            oc = summarize(simulate_run_lengths(ProcessSpec(), spec, h, 3000, 4000, make_rng(1, 2),
                                                FaultSpec(type="sd_scale", delta=0.5)))
            self.assertLess(oc["restricted_mean"], ic["restricted_mean"] / 3, spec.label())


class CalibrationTests(unittest.TestCase):
    def test_every_method_calibrates_to_common_target(self):
        target, proc = 200.0, ProcessSpec()
        for i, method in enumerate(UNI):
            spec = lib(method, window=20) if method == "glr_mean" else lib(method)
            with self.subTest(method=method):
                cal = calibrate_h(proc, spec, target, 3000, 4000, 5, i)
                val = summarize(simulate_run_lengths(proc, spec, cal["h"], 3000, 4000,
                                                     make_rng(5, i, PURPOSE["validation"])))
                status = judge_ic(val["restricted_mean"], val["mcse"], target, 0.05, 0.2,
                                  cal["calibration_mcse"])
                self.assertNotEqual(status, "off_target", f"{method}: h={cal['h']:.3f}, ARL0={val['restricted_mean']:.1f}")


if __name__ == "__main__":
    unittest.main()
