"""g3-04：估计参数 AARL 调整限的备注和表中数字要对得上。

Shewhart 精确途径的调整限另用 20000 份第一阶段样本求出，表里的 AARL₀ 是另外 B 份评价样本上的值，
既不是“求控制限所用样本上的值”，也不“按构造等于目标”。
"""
import unittest

from spc_lab.engine import estimated
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec


class AarlNote(unittest.TestCase):
    def test_shewhart_fit_reps_note_matches_table(self):
        st = estimated.parse_settings({"m": 50, "n": 1, "sigma_est": "sd", "limits": "aarl"}, 1)
        st.update(reps=60)
        out = estimated.evaluate(ProcessSpec(), [ChartSpec(type="shewhart")], [1.0], 370.0, st, 3, "fast")
        r = out["results"][0]
        self.assertEqual(r.get("fit_reps"), 20000)
        txt = "\n".join(r["notes"])
        self.assertNotIn("按构造等于目标", txt)
        self.assertNotIn("求控制限所用样本上的值", txt)
        self.assertIn("60 份评价样本", txt)
        self.assertIn("20,000", txt)

    def test_same_sample_route_keeps_by_construction_wording(self):
        # EWMA 精确途径：调整限就在表里那 B 份样本上求出，表中 AARL₀ 按构造等于目标
        st = estimated.parse_settings({"m": 50, "n": 1, "sigma_est": "sd", "limits": "aarl"}, 1)
        st.update(reps=30)
        out = estimated.evaluate(ProcessSpec(), [ChartSpec(type="ewma", lam=0.2)], [1.0], 370.0, st, 3, "fast")
        r = out["results"][0]
        self.assertFalse(r.get("fit_reps"))
        self.assertAlmostEqual(r["ic"]["aarl"], 370.0, delta=2.0)
        self.assertIn("按构造等于目标", "\n".join(r["notes"]))


if __name__ == "__main__":
    unittest.main()
