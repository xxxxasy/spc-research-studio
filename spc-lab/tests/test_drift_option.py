"""慢漂移补偿（engine.drift，可选功能）与“像哪类旧故障”自检（stats.alarm.explain 的 similar_check / label_groups）。

默认行为不变：不传新参数时输出与以前完全相同。"""
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.charts import get_chart
from spc_lab.engine.drift import DriftCompensatedChart, SlowBaseline
from spc_lab.stats import alarm as A
from spc_lab.studio import compare
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE


class SlowBaselineTests(unittest.TestCase):
    def test_uncompensated_variables_unchanged_and_mask_all_false_is_identity(self):
        rng = np.random.default_rng(1)
        X = rng.standard_normal((500, 3)) + np.linspace(0, 5, 500)[:, None]
        b = SlowBaseline(np.zeros(3), np.ones(3), [True, False, False], time_constant=50, guard=10)
        out = b.apply(X)["corrected"]
        np.testing.assert_array_equal(out[:, 1:], X[:, 1:])
        b0 = SlowBaseline(np.zeros(3), np.ones(3), [False] * 3)
        np.testing.assert_array_equal(b0.apply(X)["corrected"], X)

    def test_guard_and_causality(self):
        # 保护期 G：第 t 行用的基线只依赖第 t−G−1 行以前的数据
        b = SlowBaseline([0.0], [1.0], [True], time_constant=10, guard=5, clip=np.inf)
        X = np.zeros((40, 1))
        X[20:] = 1.0                                   # 第 20 行起一个阶跃
        r = b.apply(X)
        base = r["baseline"][:, 0]
        self.assertTrue(np.all(base[:26] == 0.0))      # 第 20–25 行的基线还完全没动
        self.assertGreater(base[26], 0.0)              # 第 26 行起才开始吸收（用到了第 20 行）
        np.testing.assert_allclose(base[27], 0.1 + 0.9 * 0.0 + 0.1 * (1 - 0.1), rtol=0, atol=1e-12)
        # 改动未来的数据不影响过去的输出
        X2 = X.copy(); X2[30:] = 99.0
        np.testing.assert_array_equal(b.apply(X2)["corrected"][:30], r["corrected"][:30])

    def test_tracks_slow_drift_but_not_fast_step(self):
        n = 3000
        t = np.arange(n)
        rng = np.random.default_rng(7)
        drift = 0.004 * t                              # 3000 点漂移 12 个标准差
        X = (drift + rng.standard_normal(n))[:, None]
        b = SlowBaseline([0.0], [1.0], [True], time_constant=100, guard=20, clip=3)
        res = b.apply(X)["corrected"][:, 0]
        self.assertLess(abs(res[-500:].mean()), 0.8)   # 稳态滞后约 0.004·(100+20) ≈ 0.5
        # 一个 4σ 的阶跃：保护期内完全不被吸收；60 点后被吸收的比例小于 35%
        Y = rng.standard_normal((400, 1))
        Y[200:] += 4.0
        bl = b.apply(Y)["baseline"][:, 0]
        self.assertAlmostEqual(bl[220] - bl[199], 0.0, delta=0.3)
        self.assertLess(bl[260] - bl[199], 0.35 * 4.0)

    def test_clip_limits_absorption_of_large_shift(self):
        b1 = SlowBaseline([0.0], [1.0], [True], time_constant=20, guard=0, clip=3)
        b2 = SlowBaseline([0.0], [1.0], [True], time_constant=20, guard=0, clip=np.inf)
        X = np.full((10, 1), 50.0)
        self.assertLessEqual(b1.apply(X)["baseline"][-1, 0], 9 * 3.0 / 20 + 1e-12)
        self.assertGreater(b2.apply(X)["baseline"][-1, 0], 10.0)

    def test_vectorised_paths_match_single_series_and_select(self):
        rng = np.random.default_rng(3)
        X = rng.standard_normal((60, 4, 2))           # 60 步、4 条路径、2 个变量
        b = SlowBaseline([0.0, 0.0], [1.0, 2.0], [True, True], time_constant=[15, np.inf], guard=3)
        st = b.start(4)
        outs = np.stack([b.step(st, X[t]) for t in range(60)])
        for k in range(4):
            np.testing.assert_allclose(outs[:, k, :], b.apply(X[:, k, :])["corrected"], atol=1e-12)
        np.testing.assert_array_equal(outs[:, :, 1], X[:, :, 1])     # T = ∞ 的变量不补偿
        st = b.start(4)
        for t in range(10):
            b.step(st, X[t])
        st2 = b.select(st, np.array([True, False, True, False]))
        self.assertEqual(st2["b"].shape, (2, 2))
        self.assertEqual(st2["buf"].shape[0], 2)

    def test_frozen_baseline(self):
        b = SlowBaseline([0.0], [1.0], [True], time_constant=5, guard=0, clip=np.inf)
        X = np.ones((30, 1))
        r = b.apply(X, frozen_at=10)
        self.assertTrue(np.all(r["baseline"][10:, 0] == r["baseline"][10, 0]))

    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            SlowBaseline([0.0], [0.0], [True])
        with self.assertRaises(ValueError):
            SlowBaseline([0.0], [1.0], [True], time_constant=0)
        with self.assertRaises(ValueError):
            SlowBaseline([0.0], [1.0], [True], guard=-1)
        with self.assertRaises(ValueError):
            SlowBaseline([0.0, 1.0], [1.0], [True])

    def test_chart_wrapper_reduces_false_alarms_under_drift_and_keeps_step_detection(self):
        rng = np.random.default_rng(11)
        Y1 = rng.standard_normal((400, 2))
        ch = get_chart("mewma", {"lam": 0.1}).fit(Y1, cov="sample")
        n = 4000
        X = rng.standard_normal((n, 2))
        X[:, 0] += 0.0015 * np.arange(n)               # 慢漂移 6 个标准差
        base = SlowBaseline.from_phase1(Y1, [True, False], time_constant=300, guard=60, clip=3)
        w = DriftCompensatedChart(ch, base)
        h = 12.0
        st_fixed = ch.statistic(X)
        r = w.monitor_with_restarts(X, h)
        from spc_lab.charts.multivariate import MultivariateChart
        self.assertIsInstance(ch, MultivariateChart)
        # 固定中心：漂移后几乎一直报警；补偿后误报少得多
        fa_fixed = int((st_fixed > h).sum())
        self.assertGreater(fa_fixed, 5 * max(int(r["alarm"].sum()), 1))
        # 漂移中途插入的 3σ 阶跃仍能很快检出（保护期内基线完全不动）
        Xs = X.copy(); Xs[2000:2100, 1] += 3.0
        r2 = w.monitor_with_restarts(Xs, h)
        self.assertTrue(r2["alarm"][2000:2030].any())
        # statistic() 与 monitor 的第一段（第一次报警前）一致
        s = w.statistic(X[:50])
        k = int(np.argmax(r["alarm"])) if r["alarm"].any() else 50
        np.testing.assert_allclose(s[:min(k + 1, 50)], r["stat"][:min(k + 1, 50)], atol=1e-10)
        self.assertIn("漂移补偿", w.label())


class LabeledDriftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(5)
        n = 2400
        X = rng.standard_normal((n, 2))
        X[:, 0] += np.r_[np.zeros(500), 0.003 * np.arange(n - 500)]     # 第一阶段之后慢漂移（到最后约 5.7σ）
        lab = np.zeros(n, dtype=int)
        for a in (900, 1500, 2100):
            X[a:a + 60, 1] -= 3.0
            lab[a:a + 60] = 1
        cls.ds = STORE.add("带标签漂移", OrderedDict(x1=X[:, 0], x2=X[:, 1], y=lab), "simulated").id

    def req(self, **kw):
        r = {"mode": "labeled", "dataset": self.ds, "columns": ["x1", "x2"], "label": "y", "phase1": 500,
             "charts": [{"type": "library", "method": "mewma"}], "target_arl0": 200, "n_cal": 400, "seed": 3}
        r.update(kw)
        return compare.compare_api(r)

    def test_default_unchanged_and_drift_option_reduces_false_alarms(self):
        a = self.req()
        self.assertIsNone(a["drift"])
        self.assertNotIn("慢漂移", a["calibration_note"]["zh"])
        b = self.req(drift={"columns": ["x1"], "time_constant": 300, "guard": 60, "clip": 3})
        self.assertEqual(b["drift"]["columns"], ["x1"])
        self.assertIn("慢漂移补偿", b["calibration_note"]["zh"])
        fa, fb = a["results"][0]["false_alarms"], b["results"][0]["false_alarms"]
        self.assertGreater(fa, 3 * max(fb, 1))
        self.assertEqual(b["results"][0]["segments_detected"], 3)
        self.assertEqual(b["config"]["drift"]["time_constant"], 300)

    def test_drift_with_empirical_calibration_and_univariate(self):
        b = self.req(calibration="empirical", block=20, drift={"columns": ["x1"]})
        self.assertTrue(np.isfinite(b["results"][0]["h"]))
        c = self.req(columns=["x1"], charts=[{"type": "ewma", "lambda": 0.1}], drift={"columns": ["x1"]})
        self.assertEqual(c["drift"]["guard"], 60)

    def test_drift_errors(self):
        with self.assertRaises(InputError):
            self.req(drift={"columns": ["不存在"]})
        with self.assertRaises(InputError):
            self.req(drift={"columns": ["x1"], "time_constant": 0})
        with self.assertRaises(InputError):
            self.req(drift="x1")


class SimilarCheckTests(unittest.TestCase):
    NAMES = ["a", "b", "c"]

    def data(self, kinds, seed=0):
        """kinds：[(标签, 偏移向量)]，依次放成历史故障段，最后再放一段要解释的故障。"""
        rng = np.random.default_rng(seed)
        rows, lab = [rng.standard_normal((300, 3))], [""] * 300
        for name, d in kinds:
            rows.append(rng.standard_normal((40, 3)) + d); lab += [name] * 40
            rows.append(rng.standard_normal((40, 3))); lab += [""] * 40
        rows.append(rng.standard_normal((30, 3)) + np.array([0, 0, 4.0])); lab += [""] * 30
        return np.vstack(rows), lab

    def test_default_output_unchanged(self):
        X, lab = self.data([("x", [3, 0, 0]), ("y", [0, 3, 0]), ("x", [3, 0, 0])])
        a = A.explain(X, self.NAMES, 300, labels=lab, alarm=len(lab) - 1)
        self.assertNotIn("similar_check", a)
        self.assertNotIn("similar_groups", a)

    def test_separable_labels_pass_and_inseparable_fail(self):
        good = [("x", [4, 0, 0]), ("y", [0, 4, 0])] * 8
        X, lab = self.data(good)
        r = A.explain(X, self.NAMES, 300, labels=lab, alarm=len(lab) - 1, similar_check=True)
        c = r["similar_check"]
        self.assertTrue(c["checked"])
        self.assertEqual(c["correct"], 16)
        self.assertEqual(c["majority_correct"], 8)
        self.assertEqual(c["verdict"], "better")
        # 段数少时即使全对也只是“差别不显著”（8 对 4：精确符号检验 p = 0.125）
        X, lab = self.data(good[:8])
        c = A.explain(X, self.NAMES, 300, labels=lab, alarm=len(lab) - 1, similar_check=True)["similar_check"]
        self.assertEqual((c["correct"], c["verdict"]), (8, "unclear"))
        # 两个标签的偏移方向完全相同（就像入口阀和出口阀都只让流量下降）：自检不可能好过总猜多数类
        bad = [("入口阀", [-4, 0, 0])] * 6 + [("出口阀", [-4, 0, 0])] * 2
        X, lab = self.data(bad, seed=2)
        r = A.explain(X, self.NAMES, 300, labels=lab, alarm=len(lab) - 1, similar_check=True)
        c = r["similar_check"]
        self.assertEqual(c["majority_label"], "入口阀")
        self.assertEqual(c["majority_correct"], 6)
        self.assertIn(c["verdict"], ("not_better", "unclear"))
        self.assertIn("出口阀", c["small_labels"])
        from spc_lab.studio import interpret
        txt = " ".join(t for ok, t in interpret.alarm(r)["zh"]["checks"])
        self.assertIn("只能作参考", txt)

    def test_label_groups(self):
        hist = [("入口阀", [-4, 0, 0]), ("出口阀", [-4, 0.2, 0]), ("不平衡", [0, 5, 0]), ("入口阀", [-4, 0, 0]),
                ("不平衡", [0, 5, 0]), ("出口阀", [-4, 0, 0])]
        X, lab = self.data(hist, seed=4)
        groups = {"入口阀": "流量下降", "出口阀": "流量下降", "不平衡": "振动"}
        r = A.explain(X, self.NAMES, 300, labels=lab, alarm=len(lab) - 1, similar_check=True, label_groups=groups)
        self.assertEqual(r["similar_check_groups"]["level"], "group")
        self.assertEqual(r["similar_check_groups"]["correct"], 6)        # 大类层面全对
        self.assertLess(r["similar_check"]["correct"], 6)                 # 细类层面阀门分不开
        self.assertEqual({g["group"] for g in r["similar_groups"]}, {"流量下降", "振动"})
        # 只给对照表、不要自检：只多出大类排名
        r2 = A.explain(X, self.NAMES, 300, labels=lab, alarm=len(lab) - 1, label_groups=groups)
        self.assertIn("similar_groups", r2)
        self.assertNotIn("similar_check", r2)

    def test_too_few_segments(self):
        X, lab = self.data([("x", [3, 0, 0])])
        r = A.explain(X, self.NAMES, 300, labels=lab, alarm=len(lab) - 1, similar_check=True)
        self.assertFalse(r["similar_check"]["checked"])

    def test_api_options(self):
        from spc_lab.studio import analysis
        X, lab = self.data([("x", [4, 0, 0]), ("y", [0, 4, 0])] * 3)
        ds = STORE.add("自检", OrderedDict(a=X[:, 0], b=X[:, 1], c=X[:, 2], f=lab), "simulated").id
        fn = analysis.explain_alarm
        base = {"dataset": ds, "columns": ["a", "b", "c"], "ref_rows": 300, "label": "f", "alarm": len(lab)}
        r = fn({**base, "similar_check": True, "label_groups": {"x": "甲", "y": "乙"}})
        self.assertTrue(r["similar_check"]["checked"])
        self.assertIn("similar_groups", r)
        with self.assertRaises(InputError):
            fn({**base, "similar_check": "也许"})
        with self.assertRaises(InputError):
            fn({**base, "label_groups": ["x"]})


if __name__ == "__main__":
    unittest.main()
