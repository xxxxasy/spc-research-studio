"""扩展故障库测试：新故障类型的效果、指定变量、参数校验、序列化与接口。"""
import json
import unittest

import numpy as np

from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.experiment import expand_faults
from spc_lab.engine.path import simulate_path
from spc_lab.engine.process import FAULT_TYPES, IC, MULTIVARIATE_ONLY, FaultSpec, ProcessSpec, ProcessState
from spc_lab.engine.simulate import make_rng, simulate_run_lengths
from spc_lab.studio import api

UNI = ProcessSpec()
MV = ProcessSpec(dim=4, corr=0.5)


def lag1(x):
    x = x - x.mean()
    return float(x[1:] @ x[:-1] / (x @ x))


def excess_kurtosis(x):
    z = (x - x.mean()) / x.std()
    return float(np.mean(z ** 4) - 3.0)


class BackwardCompat(unittest.TestCase):
    def test_old_to_dict_and_label_unchanged(self):
        for t in ("none", "mean_shift", "sd_scale", "variance_scale", "drift"):
            f = FaultSpec(t, 0.5, tau=3)
            self.assertEqual(set(f.to_dict()), {"type", "delta", "tau", "drift_period"})
        self.assertEqual(FaultSpec("mean_shift", 1.0, tau=5).label(), "mean_shift(delta=1),tau=5")

    def test_same_random_stream_as_ic(self):
        # 均值类确定性故障不额外消耗随机数：与在控路径只差偏移量
        for proc in (UNI, ProcessSpec("ar1", phi=0.5), MV):
            base = simulate_path(proc, 300, 7, IC)
            for f in (FaultSpec("mean_shift", 1.5, tau=100), FaultSpec("drift", 1.0, tau=50),
                      FaultSpec("cyclic", 1.0, tau=10), FaultSpec("sawtooth", 1.0, tau=10)):
                x = simulate_path(proc, 300, 7, f)
                np.testing.assert_allclose(x[:f.tau - 1], base[:f.tau - 1])
                self.assertFalse(np.allclose(x[f.tau - 1:], base[f.tau - 1:]))

    def test_old_scale_faults_unchanged(self):
        x = np.arange(6.0)
        np.testing.assert_allclose(FaultSpec("sd_scale", 1.0).apply(x, 1), x * 2)
        np.testing.assert_allclose(FaultSpec("sd_scale", -0.5).apply(x, 1), x * 0.5)  # 方差减小


class Deterministic(unittest.TestCase):
    def test_cyclic(self):
        f = FaultSpec("cyclic", 2.0, tau=5, period=8)
        z = np.zeros(3)
        np.testing.assert_allclose(f.apply(z, 4), 0)
        for t in range(5, 30):
            np.testing.assert_allclose(f.apply(z, t), 2.0 * np.sin(2 * np.pi * (t - 4) / 8))

    def test_sawtooth_alternates(self):
        f = FaultSpec("sawtooth", 1.5, tau=10)
        vals = [float(f.apply(np.zeros(1), t)[0]) for t in range(9, 16)]
        self.assertEqual(vals, [0.0, 1.5, -1.5, 1.5, -1.5, 1.5, -1.5])

    def test_quad_and_exp_drift(self):
        q = FaultSpec("quad_drift", 1.0, tau=1, drift_period=10)
        self.assertAlmostEqual(float(q.apply(np.zeros(1), 20)[0]), 4.0)
        e = FaultSpec("exp_drift", 1.0, tau=1, drift_period=10)
        self.assertAlmostEqual(float(e.apply(np.zeros(1), 10)[0]), np.e - 1)
        big = e.apply(np.zeros(1), 10 ** 6)[0]
        self.assertTrue(np.isfinite(big))
        self.assertAlmostEqual(big / np.expm1(50.0), 1.0)

    def test_sequential_timing(self):
        f = FaultSpec("sequential", 1.0, tau=10, vars=(2, 0, 3), seq_gap=5)
        d = f.direction_for(MV)
        z = np.zeros((1, 4))
        self.assertTrue(np.all(f.apply(z, 9, d) == 0))
        np.testing.assert_allclose(f.apply(z, 10, d)[0], [0, 0, d[2], 0])
        np.testing.assert_allclose(f.apply(z, 15, d)[0], [d[0], 0, d[2], 0])
        np.testing.assert_allclose(f.apply(z, 20, d)[0], d)
        # 全部加入后等于 sparse_shift
        s = FaultSpec("sparse_shift", 1.0, tau=10, vars=(2, 0, 3))
        np.testing.assert_allclose(f.apply(z, 40, d), s.apply(z, 40, s.direction_for(MV)))


class Random(unittest.TestCase):
    def test_spike_frequency_and_sign(self):
        f = FaultSpec("spike", 3.0, tau=1, spike_prob=0.1)
        y = f.apply(np.zeros(100000), 5, rng=np.random.default_rng(1))
        hit = y != 0
        self.assertAlmostEqual(hit.mean(), 0.1, delta=0.005)
        self.assertTrue(np.all(np.abs(y[hit]) == 3.0))
        self.assertAlmostEqual(float(np.mean(y[hit] > 0)), 0.5, delta=0.02)
        self.assertTrue(np.all(f.apply(np.zeros(10), 0, rng=np.random.default_rng(1)) == 0))  # t<τ

    def test_mixture(self):
        f = FaultSpec("mixture", 2.0, mix_prob=0.3)
        y = f.apply(np.zeros(100000), 1, rng=np.random.default_rng(2))
        self.assertAlmostEqual(float(np.mean(y == 2.0)), 0.3, delta=0.01)
        self.assertTrue(set(np.unique(y)) <= {0.0, 2.0})

    def test_random_faults_need_rng(self):
        for t in ("spike", "mixture", "meas_error"):
            with self.assertRaises(ValueError):
                FaultSpec(t, 1.0).apply(np.zeros(3), 1)

    def test_meas_error_variance(self):
        x = simulate_path(UNI, 20000, 3, FaultSpec("meas_error", 1.0, tau=10001))
        self.assertAlmostEqual(float(x[:10000].var()), 1.0, delta=0.06)
        self.assertAlmostEqual(float(x[10000:].var()), 2.0, delta=0.12)

    def test_spike_path_reproducible(self):
        f = FaultSpec("spike", 4.0, tau=50, spike_prob=0.2)
        np.testing.assert_array_equal(simulate_path(UNI, 300, 5, f), simulate_path(UNI, 300, 5, f))


class ProcessFaults(unittest.TestCase):
    def test_ar_change_iid(self):
        x = simulate_path(UNI, 30000, 4, FaultSpec("ar_change", tau=10001, phi_new=0.6))
        self.assertAlmostEqual(lag1(x[:10000]), 0.0, delta=0.04)
        self.assertAlmostEqual(lag1(x[10000:]), 0.6, delta=0.03)
        self.assertAlmostEqual(float(x[10000:].var()), 1.0, delta=0.08)

    def test_ar_change_ar1(self):
        x = simulate_path(ProcessSpec("ar1", phi=0.3), 30000, 5, FaultSpec("ar_change", tau=10001, phi_new=-0.5))
        self.assertAlmostEqual(lag1(x[:10000]), 0.3, delta=0.04)
        self.assertAlmostEqual(lag1(x[10000:]), -0.5, delta=0.03)

    def test_shape_change_kurtosis(self):
        x = simulate_path(UNI, 40000, 6, FaultSpec("shape_change", tau=20001, shape_df=5))
        self.assertLess(abs(excess_kurtosis(x[:20000])), 0.3)
        self.assertGreater(excess_kurtosis(x[20000:]), 2.0)
        self.assertAlmostEqual(float(x[20000:].var()), 1.0, delta=0.1)

    def test_shape_change_multivariate(self):
        x = simulate_path(MV, 20000, 6, FaultSpec("shape_change", tau=1, shape_df=5))
        self.assertGreater(excess_kurtosis(x[:, 0]), 1.5)
        self.assertAlmostEqual(float(np.corrcoef(x.T)[0, 1]), 0.5, delta=0.05)

    def test_corr_change(self):
        x = simulate_path(MV, 20000, 7, FaultSpec("corr_change", tau=10001, corr_new=-0.2))
        c0, c1 = np.corrcoef(x[:10000].T), np.corrcoef(x[10000:].T)
        self.assertAlmostEqual(float(c0[0, 2]), 0.5, delta=0.04)
        self.assertAlmostEqual(float(c1[0, 2]), -0.2, delta=0.04)
        self.assertAlmostEqual(float(x[10000:, 1].var()), 1.0, delta=0.06)

    def test_corr_change_vectorized(self):
        ps = ProcessState(ProcessSpec(dim=2, corr=0.0), 20000, np.random.default_rng(3),
                          FaultSpec("corr_change", tau=2, corr_new=0.8))
        a, b = ps.step(1), ps.step(2)
        self.assertAlmostEqual(float(np.corrcoef(a.T)[0, 1]), 0.0, delta=0.04)
        self.assertAlmostEqual(float(np.corrcoef(b.T)[0, 1]), 0.8, delta=0.02)

    def test_corr_change_not_pd(self):
        with self.assertRaises(ValueError):
            ProcessState(MV, 5, np.random.default_rng(0), FaultSpec("corr_change", corr_new=-0.5))


class ChosenVariables(unittest.TestCase):
    def test_direction_normalised(self):
        S = MV.covariance()
        f = FaultSpec("mean_shift", 2.0, tau=1, vars=(1, 3))
        d = f.direction_for(MV)
        self.assertTrue(d[0] == 0 and d[2] == 0 and d[1] > 0)
        self.assertAlmostEqual(float(d[1]), float(d[3]))
        self.assertAlmostEqual(float(d @ np.linalg.solve(S, d)), 1.0)
        g = FaultSpec("mean_shift", 2.0, vars=(1, 3), var_deltas=(1.0, -2.0))
        dg = g.direction_for(MV)
        self.assertAlmostEqual(float(dg[3] / dg[1]), -2.0)
        self.assertAlmostEqual(float(dg @ np.linalg.solve(S, dg)), 1.0)

    def test_only_chosen_columns_move(self):
        f = FaultSpec("mean_shift", 2.0, tau=101, vars=(1, 3))
        base, x = simulate_path(MV, 200, 9, IC), simulate_path(MV, 200, 9, f)
        diff = x - base
        np.testing.assert_allclose(diff[:100], 0)
        np.testing.assert_allclose(diff[100:], np.tile(2.0 * f.direction_for(MV), (100, 1)))
        self.assertTrue(np.all(diff[:, [0, 2]] == 0))

    def test_scale_on_chosen_vars(self):
        x = np.ones((3, 4))
        y = FaultSpec("sd_scale", 1.0, vars=(0, 2)).apply(x, 1)
        np.testing.assert_allclose(y, [[2, 1, 2, 1]] * 3)
        y = FaultSpec("variance_scale", 3.0, vars=(1,)).apply(x, 1)
        np.testing.assert_allclose(y, [[1, 2, 1, 1]] * 3)

    def test_meas_error_on_chosen_vars(self):
        y = FaultSpec("meas_error", 1.0, vars=(2,)).apply(np.zeros((1000, 4)), 1, rng=np.random.default_rng(1))
        self.assertTrue(np.all(y[:, [0, 1, 3]] == 0))
        self.assertGreater(float(y[:, 2].std()), 0.9)

    def test_univariate_negative_var_delta(self):
        f = FaultSpec("mean_shift", 1.0, vars=(0,), var_deltas=(-1.0,))
        np.testing.assert_allclose(f.apply(np.zeros(2), 1, f.direction_for(UNI)), [-1, -1])


class Validation(unittest.TestCase):
    def test_faultspec_errors(self):
        bad = [dict(type="cyclic", period=2), dict(type="spike", spike_prob=0), dict(type="mixture", mix_prob=1.5),
               dict(type="ar_change", phi_new=1.0), dict(type="shape_change", shape_df=2),
               dict(type="corr_change", corr_new=1.0), dict(type="meas_error", delta=-0.1),
               dict(type="sparse_shift"), dict(type="sequential"), dict(type="sequential", vars=(0,), seq_gap=0),
               dict(type="ar_change", vars=(0,)), dict(type="mean_shift", vars=(0, 0)),
               dict(type="mean_shift", vars=(-1,)), dict(type="mean_shift", var_deltas=(1.0,)),
               dict(type="mean_shift", vars=(0, 1), var_deltas=(1.0,)),
               dict(type="mean_shift", vars=(0,), var_deltas=(0.0,)), dict(type="quad_drift", drift_period=0)]
        for kw in bad:
            with self.assertRaises(ValueError, msg=kw):
                FaultSpec(**kw)

    def test_check_process(self):
        with self.assertRaises(ValueError):
            FaultSpec("sparse_shift", 1.0, vars=(0,)).check_process(UNI)
        with self.assertRaises(ValueError):
            FaultSpec("mean_shift", 1.0, vars=(4,)).check_process(MV)

    def test_parse_fault_errors(self):
        cases = [({"type": "mean_shift", "vars": [0, 5]}, dict(dim=4)),
                 ({"type": "mean_shift", "vars": [0.5]}, {}),
                 ({"type": "mean_shift", "vars": "0"}, {}),
                 ({"type": "mean_shift", "var_deltas": [1]}, {}),
                 ({"type": "sparse_shift"}, {}),
                 ({"type": "corr_change"}, dict(dim=1)),
                 ({"type": "corr_change", "corr_new": -0.5}, dict(process=MV)),
                 ({"type": "spike", "spike_prob": 0}, {}),
                 ({"type": "cyclic", "period": "abc"}, {}),
                 ({"type": "ar_change", "vars": [0]}, {})]
        for d, kw in cases:
            with self.assertRaises(api.InputError, msg=d):
                api.parse_fault(d, **kw)

    def test_parse_fault_ok(self):
        f = api.parse_fault({"type": "sequential", "delta": 1.5, "tau": 30, "vars": [1, 0], "var_deltas": [1, 2],
                             "seq_gap": 10}, process=MV)
        self.assertEqual((f.vars, f.var_deltas, f.seq_gap), ((1, 0), (1.0, 2.0), 10))
        self.assertEqual(api.parse_fault({"type": "mean_shift", "vars": []}).vars, None)
        self.assertEqual(api.parse_fault({"type": "cyclic"}, 0.7).delta, 0.7)


class Serialisation(unittest.TestCase):
    def sample(self):
        return [FaultSpec("cyclic", 1.0, tau=3, period=12), FaultSpec("spike", 3.0, spike_prob=0.1),
                FaultSpec("mixture", 2.0, mix_prob=0.2), FaultSpec("sawtooth", 1.0),
                FaultSpec("quad_drift", 1.0, drift_period=30), FaultSpec("exp_drift", 0.5),
                FaultSpec("ar_change", phi_new=0.7), FaultSpec("shape_change", shape_df=4),
                FaultSpec("meas_error", 0.5, vars=[1]), FaultSpec("corr_change", corr_new=0.1),
                FaultSpec("sparse_shift", 1.0, vars=[0, 2], var_deltas=[1, 0.5]),
                FaultSpec("sequential", 1.0, vars=(1, 2), seq_gap=7), FaultSpec("sd_scale", 0.5, vars=(0,))]

    def test_round_trip_and_hashable(self):
        for f in self.sample():
            d = json.loads(json.dumps(f.to_dict()))
            self.assertEqual(FaultSpec.from_dict(d), f)
            self.assertEqual(FaultSpec(**d), f)
            hash(f)
            self.assertTrue(f.label())
        self.assertIsInstance(self.sample()[10].vars, tuple)

    def test_expand_faults_keeps_extras(self):
        f = FaultSpec("cyclic", 1.0, tau=3, period=12, vars=(1,))
        cfg = {"faults": [{**f.to_dict(), "deltas": [1.0]}]}
        self.assertEqual(expand_faults(cfg), [f])


class RunLengths(unittest.TestCase):
    def test_simulate_run_lengths_every_fault(self):
        uni_chart = ChartSpec("ewma", lam=0.1)
        mv_chart = ChartSpec(type="library", method="hotelling_t2", params={})
        for t in FAULT_TYPES:
            if t == "none":
                continue
            kw = {"vars": (0, 2)} if t in ("sparse_shift", "sequential") else {}
            f = FaultSpec(t, 0.0 if t in ("ar_change", "shape_change", "corr_change") else 1.0, tau=5, **kw)
            procs = [(MV, mv_chart)] if t in MULTIVARIATE_ONLY else [(UNI, uni_chart), (MV, mv_chart)]
            for proc, chart in procs:
                h = 0.5 if proc.dim == 1 else 12.0
                for paired in (False, True):
                    r = simulate_run_lengths(proc, chart, h, 200, 150, make_rng(1, 3), f, paired=paired)
                    self.assertEqual(r.run_length.shape, (200,), msg=(t, proc.dim))
                    self.assertEqual(r.tau, 5)

    def test_spike_raises_alarms(self):
        chart = ChartSpec("shewhart")
        ic = simulate_run_lengths(UNI, chart, 3.0, 2000, 100, make_rng(2, 3), IC)
        oc = simulate_run_lengths(UNI, chart, 3.0, 2000, 100, make_rng(2, 3), FaultSpec("spike", 6.0, spike_prob=0.2))
        self.assertLess(oc.run_length.mean(), ic.run_length.mean() / 3)


class Catalog(unittest.TestCase):
    def test_fault_catalog(self):
        cat = api.fault_catalog()
        json.dumps(cat, ensure_ascii=False)
        self.assertEqual({c["type"] for c in cat}, set(FAULT_TYPES))
        for c in cat:
            self.assertTrue(set(c) >= {"type", "name_zh", "name_en", "params", "multivariate_only",
                                       "desc_zh", "desc_en"})
            self.assertEqual(c["multivariate_only"], c["type"] in MULTIVARIATE_ONLY)
            for p in c["params"]:
                self.assertEqual(set(p), {"key", "label_zh", "label_en", "default"})
                if p["key"] not in ("delta", "tau") and p["default"] is not None:
                    self.assertEqual(getattr(FaultSpec(), p["key"]), p["default"], msg=(c["type"], p["key"]))

    def test_arl_study_with_new_fault(self):
        r = api.arl_study({"process": {"dim": 3, "corr": 0.3},
                           "charts": [{"type": "library", "method": "hotelling_t2", "params": {}}],
                           "fault": {"type": "sequential", "deltas": [1.0, 2.0], "vars": [0, 2], "seq_gap": 5},
                           "target_arl0": 20, "n_cal": 500, "n_val": 500, "n_oc": 200})
        self.assertEqual(r["config"]["faults"][0]["vars"], [0, 2])
        self.assertEqual(r["config"]["faults"][0]["seq_gap"], 5)
        oc = [o["arl"] for o in r["results"][0]["oc"]]
        self.assertLess(oc[1], oc[0])
        with self.assertRaises(api.InputError):
            api.path_demo({"process": {}, "charts": [{"type": "ewma"}], "fault": {"type": "sparse_shift", "vars": [0]}})

    def test_arl_study_config_unchanged_for_old_types(self):
        f = api.parse_fault({"type": "mean_shift", "delta": 1.0})
        self.assertFalse(set(f.to_dict()) - {"type", "delta", "tau", "drift_period"})


if __name__ == "__main__":
    unittest.main()
