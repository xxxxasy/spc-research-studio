"""g3-02：量具线性与偏倚默认列：参考值只有几档、被判成分组列时，参考值列仍选“参考值”，测量值列选“测量值”。"""
import json
import unittest

from tests.fix2_js import HAVE_NODE, extract, run

STUBS = r"""
const mkSel = (id) => ({ id, options: [], value: "", get selectedOptions() { return this.options.filter(o => o.selected); },
  prepend(o) { this.options.unshift(o); } });
const IDS = ["msaCols", "msaLabel", "msaGy", "msaGpart", "msaGop", "msaAy", "msaAf", "msaTy", "msaTs", "msaTa", "msaTstd", "msaLy", "msaLref", "msaLpart", "msaOy", "msaGtol"];
const els = Object.fromEntries(IDS.map(i => [i, mkSel(i)]));
const $ = (id) => els[id];
const el = (tag, attrs) => ({ value: attrs.value, selected: false });
const colRole = (ds, c) => ds.roles[c] || "measure";
function columnSelect(sel, ds, opt = {}) {
  const cols = opt.kind === "all" ? ds.columns : ds.numeric;
  sel.options = cols.map(c => ({ value: c, selected: false }));
  if (opt.allowNone) sel.options.unshift({ value: "", selected: false });
  const r = opt.role === "group" ? ["group", "label"] : opt.role === "measure" ? ["measure", "count"] : null;
  const o = r && sel.options.find(o => o.value && r.includes(colRole(ds, o.value)));
  sel.value = o ? o.value : (sel.options[0] || {}).value || "";
}
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class LinearityDefaults(unittest.TestCase):
    def _pick(self, ds):
        js = STUBS + extract("msa.js", "function msaGuess(") + "\n" + extract("msa.js", "function msaPick(") + f"""
msaPick({json.dumps(ds, ensure_ascii=False)});
console.log(JSON.stringify({{ ref: els.msaLref.value, y: els.msaLy.value, gy: els.msaGy.value }}));
"""
        return run(js)

    def test_reference_levels_judged_as_group(self):
        ds = {"name": "导入", "columns": ["零件", "参考值", "测量值"], "numeric": ["零件", "参考值", "测量值"],
              "roles": {"零件": "group", "参考值": "group", "测量值": "measure"}}
        r = self._pick(ds)
        self.assertEqual(r["ref"], "参考值")
        self.assertEqual(r["y"], "测量值")

    def test_english_names(self):
        ds = {"name": "x", "columns": ["part", "reference", "measurement"], "numeric": ["part", "reference", "measurement"],
              "roles": {"part": "group", "reference": "id", "measurement": "measure"}}
        r = self._pick(ds)
        self.assertEqual((r["ref"], r["y"]), ("reference", "measurement"))

    def test_no_reference_named_column_falls_back(self):
        ds = {"name": "x", "columns": ["a", "b"], "numeric": ["a", "b"], "roles": {"a": "measure", "b": "measure"}}
        r = self._pick(ds)
        self.assertNotEqual(r["ref"], r["y"])


if __name__ == "__main__":
    unittest.main()
