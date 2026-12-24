"""g3-08：参数已知的 ARL 结果（ARL 实验、模拟对比、偏移扫描）提醒“实际中参数要估计”。"""
import unittest

from spc_lab.studio import interpret
from spc_lab.studio.sweep import interpret_sweep
from tests.test_interp_fixes import _sweep_res


def _has(it):
    zh = "\n".join(it["zh"]["cautions"])
    en = "\n".join(it["en"]["cautions"])
    return "估计参数" in zh and "第一阶段" in zh and "Estimated parameters" in en


class KnownParamsCaution(unittest.TestCase):
    def test_arl_study(self):
        r = {"target_arl0": 370, "tau": 1, "results": [
            {"name": "A", "status": "ok", "arl0": 370, "arl0_mcse": 5, "oc": [{"delta": 1.0, "arl": 5.0, "mcse": 0.1}]}]}
        self.assertTrue(_has(interpret.arl_study(r)))

    def test_compare_simulation(self):
        res = [{"name": n, "status": "ok", "arl0": 200, "arl0_mcse": 3, "arl0_ratio": 1.0,
                "oc": [{"delta": 1.0, "arl": 10.0}]} for n in ("A", "B")]
        it = interpret.compare({"mode": "simulation", "results": res, "target_arl0": 200, "window": 10,
                                "best": [{"delta": 1.0, "best": "A", "ties": []}]})
        self.assertTrue(_has(it))

    def test_sweep(self):
        self.assertTrue(_has(interpret_sweep(_sweep_res())))


if __name__ == "__main__":
    unittest.main()


class SweepExportSetup(unittest.TestCase):
    """g3-09：扫描导出的 CSV 带 τ、运行次数、种子；LaTeX 表题写 ARL 口径、τ、运行次数和种子。"""

    def test_csv_and_latex(self):
        import csv
        import io
        from spc_lab.studio.sweep import sweep_csv, sweep_latex
        r = _sweep_res()
        r["config"]["seed"] = 20261214
        rows = list(csv.DictReader(io.StringIO(sweep_csv(r))))
        self.assertEqual({x["seed"] for x in rows}, {"20261214"})
        self.assertEqual({x["tau"] for x in rows}, {"1"})
        self.assertEqual({x["runs_per_shift"] for x in rows}, {"500"})
        tex = sweep_latex(r)
        cap = tex[tex.index(r"\caption{"):tex.index(r"\label")]
        self.assertIn("Zero-state ARL", cap)
        self.assertIn(r"$\tau = 1$", cap)
        self.assertIn("500 runs per shift", cap)
        self.assertIn("random seed 20261214", cap)
        r2 = dict(r, tau=51, metric="ced")
        cap2 = sweep_latex(r2)
        self.assertIn(r"$\tau = 51$", cap2)
        self.assertIn("Conditional expected delay (fault starts", cap2)
