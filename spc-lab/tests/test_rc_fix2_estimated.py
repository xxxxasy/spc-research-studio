"""g3-04：估计参数 AARL 调整限的备注和表中数字要对得上。

以前 Shewhart 与 EWMA 的口径不同，备注和表中数字对不上；现在求限和评价一律用两批独立样本。
"""
import unittest

from spc_lab.engine import estimated
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec


class AarlNote(unittest.TestCase):
    def test_note_matches_table(self):
        """12-24 起三种图都用另外的大样本求控制限，在控结果来自第三批样本：备注里的份数和数字要和表里一致，不再有“按构造等于目标”。"""
        for ch in (ChartSpec(type="shewhart"), ChartSpec(type="ewma", lam=0.2)):
            st = estimated.parse_settings({"m": 50, "n": 1, "sigma_est": "sd", "limits": "aarl"}, 1)
            r = estimated.evaluate(ProcessSpec(), [ch], [1.0], 370.0, st, 3, "fast")["results"][0]
            txt = "\n".join(r["notes"])
            self.assertNotIn("按构造等于目标", txt)
            self.assertIn(f"调整限用 {r['fit_reps']:,} 份第一阶段样本求出", txt)
            self.assertIn(f"独立验证（{r['ic']['n_reps']:,} 份全新第一阶段样本，同一个 h）：AARL₀ = {r['ic']['aarl']:.1f}", txt)
            self.assertEqual(r["validation"]["aarl"], r["ic"]["aarl"])


if __name__ == "__main__":
    unittest.main()
