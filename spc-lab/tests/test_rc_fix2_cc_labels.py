"""g2-02：MR 单图、CUSUM 的估计值表不把数据均值写成“中心线（均值）”；论文表格同。"""
import json
import unittest

from tests.fix2_js import HAVE_NODE, extract, run

STUBS = r"""
const LANG = { v: "zh" }; const isEn = () => LANG.v === "en"; const T_ = (zh, en) => (isEn() ? en : zh);
const fmt = (v) => String(v); const fmtRes = (v) => String(v); const pickLang = (o, k) => o[k];
const phaseMode = () => "all"; const ccUnit = () => "点"; const el = () => ({}); const mathInto = (x) => x;
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class MeanLabel(unittest.TestCase):
    def _rows(self, chart, lang="zh"):
        js = STUBS + extract("cc.js", "function estRows(") + f"""
LANG.v = {json.dumps(lang)};
console.log(JSON.stringify(estRows({{ chart: {json.dumps(chart)}, estimates: {{ mean: 10.00038, sigma: 1 }} }}).map(r => r[0])));
"""
        return run(js)

    def test_mr_and_cusum(self):
        self.assertNotIn("中心线（均值）", self._rows("mr"))
        self.assertIn("过程均值（不画在 MR 图上）", self._rows("mr"))
        self.assertNotIn("中心线（均值）", self._rows("cusum"))
        self.assertTrue(any(k.startswith("目标值 μ₀") for k in self._rows("cusum")))
        self.assertIn("Process mean (not plotted on the MR chart)", self._rows("mr", "en"))

    def test_mean_based_charts_keep_centre_label(self):
        for ch in ("imr", "xbar_r", "ewma", "ma"):
            self.assertIn("中心线（均值）", self._rows(ch), ch)

    def test_paper_table(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "spc_lab/studio/static/paper.js").read_text("utf-8")
        i = src.index('if (api === "/api/stats/chart")')
        block = src[i:i + 900]
        self.assertIn('r.chart === "mr" ? "过程均值（不画在 MR 图上）"', block)
        self.assertIn('["p", "np", "u", "c", "laney_p", "laney_u"].includes(r.chart)', block)


if __name__ == "__main__":
    unittest.main()
