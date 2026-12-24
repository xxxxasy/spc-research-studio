"""g3-03：带标签多图对比选好数据集、程序自动选了两列监控列后，目标 ARL₀ 默认变成 200（多元）。"""
import json
import unittest

from tests.fix2_js import HAVE_NODE, extract, run

STUBS = r"""
const mkSel = () => ({ options: [], value: "", dataset: {}, get selectedOptions() { return this.options.filter(o => o.selected); } });
const els = { cmpCols: mkSel(), cmpLabel: mkSel(), cmpCause: mkSel(), cmpTarget: { value: "370", dataset: {} } };
const $ = (id) => els[id];
let cmpDsCur = null;
const ROLES = { t: "time", x1: "measure", x2: "measure", fault: "label" };
const colRole = (ds, c) => ROLES[c] || "measure";
function columnSelect(sel, ds, opt) {
  sel.options = (ds.columns || []).map(c => ({ value: c, selected: false }));
  if (opt.allowNone) sel.options.unshift({ value: "", selected: false });
  if (opt.role === "label") { const o = sel.options.find(o => ROLES[o.value] === "label"); if (o) sel.value = o.value; }
}
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class LabeledTarget(unittest.TestCase):
    def _go(self, cols, touched=False):
        js = STUBS + extract("cmp.js", "function cmpFillCols(") + "\n" + extract("cmp.js", "function cmpSyncTarget(") + f"""
if ({json.dumps(touched)}) {{ els.cmpTarget.dataset.touched = "1"; els.cmpTarget.value = "500"; }}
cmpFillCols({{ id: "d1", columns: {json.dumps(cols)} }});
console.log(JSON.stringify({{ target: String(els.cmpTarget.value), picked: els.cmpCols.selectedOptions.map(o => o.value) }}));
"""
        return run(js)

    def test_two_columns_auto_picked_give_200(self):
        r = self._go(["t", "x1", "x2", "fault"])
        self.assertEqual(r["picked"], ["x1", "x2"])
        self.assertEqual(r["target"], "200")

    def test_one_column_gives_370(self):
        r = self._go(["t", "x1", "fault"])
        self.assertEqual(r["target"], "370")

    def test_user_value_kept(self):
        self.assertEqual(self._go(["t", "x1", "x2", "fault"], touched=True)["target"], "500")


if __name__ == "__main__":
    unittest.main()
