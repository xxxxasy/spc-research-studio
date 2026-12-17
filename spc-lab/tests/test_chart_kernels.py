"""引擎的 Shewhart / EWMA / CUSUM（engine/charts.py）与控制图库的同名方法（charts/univariate.py）共用
charts/_kernels.py：同一输入流下统计量逐位相同；固定种子的校准结果与整理前（提交 0a5314f）逐位相同。"""
import unittest

import numpy as np

from spc_lab.charts import get_chart
from spc_lab.engine import ChartSpec, ProcessSpec, calibrate_h
from spc_lab.engine.charts import make_chart_state

CASES = [
    (ChartSpec("shewhart"), ("shewhart", {})),
    (ChartSpec("ewma", lam=0.1), ("ewma", {"lam": 0.1})),
    (ChartSpec("ewma", lam=0.25, limits="time"), ("ewma", {"lam": 0.25, "limits": "time"})),
    (ChartSpec("cusum", k=0.5), ("cusum", {"k": 0.5})),
    (ChartSpec("cusum", k=0.25, headstart=2.0), ("cusum", {"k": 0.25, "headstart": 2.0})),
]

# 在整理前的提交 0a5314f 上记录的控制限（calibrate_h，目标 ARL₀ = 370，300 条路径，horizon 4000，种子 12345）
BASE_H = {
    "ewma": 2.7176547199487686,
    "ewma_time": 2.848037950694561,
    "cusum": 4.772980839014053,
    "shewhart": 2.99334929138422,
    "ar1_res_ewma": 2.6697291508316994,
}


class KernelEquivalenceTests(unittest.TestCase):
    def test_same_statistics_engine_vs_library(self):
        rng = np.random.default_rng(7)
        n, T = 64, 120
        x0 = rng.standard_normal((T, n)) + np.linspace(0, 1.5, T)[:, None]
        for spec, (method, params) in CASES:
            x = x0
            eng = make_chart_state(spec, n)
            lib = get_chart(method, params)
            st = lib.start(n)
            mask = np.ones(n, bool)
            mask[::5] = False
            for t in range(1, T + 1):
                a = eng.update(x[t - 1], t)
                b = lib.step(st, x[t - 1], t)
                self.assertTrue(np.array_equal(a, b), f"{spec.label()} t={t}")
                if t == 40:                       # 中途删去一部分路径，两边仍一致
                    eng.keep(mask)
                    st = lib.select(st, mask)
                    x = x[:, mask]

    def test_library_chart_spec_matches_builtin(self):
        rng = np.random.default_rng(3)
        x = rng.standard_normal((80, 16))
        for spec, (method, params) in CASES:
            a = make_chart_state(spec, 16)
            b = make_chart_state(ChartSpec("library", method=method, params=params), 16)
            for t in range(1, 81):
                self.assertTrue(np.array_equal(a.update(x[t - 1], t), b.update(x[t - 1], t)))

    def test_steady_state_reset_attributes_kept(self):
        # engine/steady.py 直接改 cs.z、cs.cp、cs.cm，属性名必须保留
        e = make_chart_state(ChartSpec("ewma", lam=0.2), 4)
        c = make_chart_state(ChartSpec("cusum", k=0.5, headstart=1.0), 4)
        e.update(np.ones(4), 1)
        c.update(np.ones(4), 1)
        self.assertEqual(e.z.shape, (4,))
        self.assertTrue(np.allclose(c.cp, 1.5) and np.allclose(c.cm, 0.0))


class CalibrationBitIdenticalTests(unittest.TestCase):
    def test_calibrated_h_unchanged(self):
        p = ProcessSpec()
        charts = {"ewma": (p, ChartSpec("ewma", lam=0.1)),
                  "ewma_time": (p, ChartSpec("ewma", lam=0.2, limits="time")),
                  "cusum": (p, ChartSpec("cusum", k=0.5, headstart=1.0)),
                  "shewhart": (p, ChartSpec("shewhart")),
                  "ar1_res_ewma": (ProcessSpec(model="ar1", phi=0.5),
                                   ChartSpec("ewma", lam=0.1, residual=True, phi_model=0.5))}
        for key, (proc, ch) in charts.items():
            h = float(calibrate_h(proc, ch, 370.0, 300, 4000, 12345)["h"])
            self.assertEqual(h, BASE_H[key], key)


if __name__ == "__main__":
    unittest.main()
