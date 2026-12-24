"""第二轮验收里界面分支修的几处：项目文件里的内置示例、统计量名称不能空。"""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

S = pathlib.Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


@unittest.skipUnless(shutil.which("node"), "需要 node")
class ProjectExamples(unittest.TestCase):
    def test_examples_only_as_needed_references(self):
        js = (S / "projectx.js").read_text(encoding="utf-8")
        part = js[js.index("function pxSplitExamples("):js.index("async function pxBuildProject")]
        out = json.loads(subprocess.run(["node", "-e", part + """
const proj = { datasets: [{ id: "d1", name: "示例（模拟）：轴径", example_ref: true }, { id: "d2", name: "示例：没用到", example_ref: true }, { id: "d3", name: "我的", columns: [] }],
  forms: { ccDs: "d1", anDs: "d3" }, calls: {} };
const r = pxSplitExamples(proj);
console.log(JSON.stringify({ own: r.datasets.map(d => d.id), refs: r.example_refs.map(d => d.id), all: pxAllDatasets(r).map(d => d.id), old: pxAllDatasets({ datasets: [1, 2] }) }));
"""], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {"own": ["d3"], "refs": ["d1"], "all": ["d3", "d1"], "old": [1, 2]})

    def test_both_save_buttons_use_it(self):
        self.assertIn("pxSplitExamples(raw)", (S / "report.js").read_text(encoding="utf-8"))
        self.assertIn("datasets: pxAllDatasets(proj)", (S / "projectx.js").read_text(encoding="utf-8"))


class MethodName(unittest.TestCase):
    def test_empty_name_is_refused_on_save(self):
        from spc_lab.studio import method_api
        from spc_lab.studio.api import InputError
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"SPC_LAB_HOME": d}):
            req = {"kind": "formula", "text": "stat = x[0]", "dim": 1, "name": "  "}
            with self.assertRaises(InputError) as cm:
                method_api.save_api(req)
            self.assertEqual(cm.exception.field, "name")
            self.assertIn("请填写名称", str(cm.exception))


class GeneratorWords(unittest.TestCase):
    def words(self, t, d):
        from spc_lab.studio import api
        r = api.data_simulate({"process": {"model": "iid"}, "fault": {"type": t, "delta": d, "tau": 101}, "length": 200, "dry_run": True})
        return r["settings"]["fault_zh"], r["settings"]["fault_en"]

    def test_scale_and_drift_say_what_happens_to_the_data(self):
        zh, en = self.words("sd_scale", 2)
        self.assertIn("标准差变成原来的 3 倍", zh)
        self.assertIn("3 times", en)
        self.assertIn("标准差变成原来的 2 倍", self.words("variance_scale", 3)[0])
        zh, en = self.words("drift", 2)
        self.assertIn("每行增加 0.04σ", zh)
        self.assertIn("50 行后偏移到 2σ", zh)
        self.assertIn("0.04σ per row", en)

    def test_words_match_generated_data(self):
        import numpy as np
        from spc_lab.studio import api
        from spc_lab.studio.store import STORE
        def col(fault):
            r = api.data_simulate({"process": {"model": "iid"}, "fault": fault, "length": 200, "seed": 3, "name": "核对"})
            ds = STORE.get(r["dataset"]["id"])
            return next(np.asarray(v, float) for v in ds.columns.values() if isinstance(v, np.ndarray) and len(set(v.tolist())) > 150 and not np.array_equal(v, np.arange(1, 201)))
        base = col({"type": "none"})
        d = col({"type": "drift", "delta": 2, "tau": 101}) - base
        self.assertTrue(np.allclose(d[:100], 0))
        self.assertTrue(np.allclose(np.diff(d[100:]), 0.04, atol=1e-6))
        self.assertAlmostEqual(d[149], 2.0, places=6)          # 第 150 行 = τ 起第 50 行


class PaperFillSays(unittest.TestCase):
    def test_every_fill_button_reports_saved(self):
        import re
        src = (S / "paper.js").read_text(encoding="utf-8")
        calls = re.findall(r"await insertFilled\((.*)\);", src)
        self.assertEqual(len(calls), 5)
        for c in calls:
            self.assertRegex(c, r", m(, skipNote)?(\); \}.*)?$|, m$", c)   # 都把提示框传进去：填完写“已保存”


@unittest.skipUnless(shutil.which("node"), "需要 node")
class ChosenDatasetStays(unittest.TestCase):
    """“用它分析”和打开项目指定的数据集，不能在那一页第一次打开时被换成示例数据。"""

    def test_use_dataset_marks_and_pages_respect_it(self):
        js = (S / "data.js").read_text(encoding="utf-8")
        part = js[js.index("function useDataset("):js.index("// 本页的“数据体检”：选中")]
        out = json.loads(subprocess.run(["node", "-e", """
class Event { constructor(t) { this.type = t; } }
const sel = { dataset: { ds: "1" }, options: [{ value: "d1" }, { value: "d8" }], value: "d1", dispatchEvent() {} };
const document = { getElementById: () => ({ querySelectorAll: () => [sel] }) };
let went = ""; const goPage = p => { went = p; };
""" + part + """
useDataset("d8", "msa"); console.log(JSON.stringify([sel.value, sel.dataset.picked, went]));
"""], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["d8", "1", "msa"])
        for f, i in (("msa.js", "msaDs"), ("alarm.js", "alDs"), ("forecast.js", "fcDs")):
            self.assertIn(f'|| $("{i}").dataset.picked) return;', (S / f).read_text(encoding="utf-8"))
        self.assertIn('if (s.ds) e.dataset.picked = "1";', (S / "report.js").read_text(encoding="utf-8"))


class AiStepTitlesInEnglish(unittest.TestCase):
    def test_every_tool_title_has_english(self):
        import re
        from spc_lab.studio import assistant
        texts = "".join((S / f).read_text(encoding="utf-8") for f in ("i18n.js", "i18n_more.js"))
        missing = [t for t in set(assistant.TOOL_TITLES.values()) if re.search(r"[\u4e00-\u9fff]", t)
                   and f'"{t}": "' not in texts and f'["{t}", "' not in texts]
        self.assertEqual(missing, [])


class ReproTablesShown(unittest.TestCase):
    def test_box_is_in_page_before_tables_are_drawn(self):
        """论文报告的表格：画表的函数按编号找框，框要先放进页面（以前没放进去就画，表格一直不显示）。"""
        src = (S / "repro.js").read_text(encoding="utf-8")
        body = src[src.index("function reproRenderForm("):src.index("function reproChartsTable(")]
        i = body.index('id: "reproTables"')
        self.assertLess(body.index("box.append(s)", i), body.index("reproTablesRender()", i))


class RetryOnlyWhenPossible(unittest.TestCase):
    def test_public_item_says_whether_retry_works(self):
        from spc_lab.studio.knowledge import ingest
        self.assertFalse(ingest._public_item({"id": "a", "status": "failed", "hash": "", "snippets": {}})["can_retry"])
        self.assertTrue(ingest._public_item({"id": "a", "status": "failed", "hash": "x", "snippets": {"t": "1"}})["can_retry"])


if __name__ == "__main__":
    unittest.main()
