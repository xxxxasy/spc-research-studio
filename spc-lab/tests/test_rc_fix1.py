"""真实浏览器验收 F1–F4 的修复：英文界面不露中文、aria-label 翻译、图名用界面名（不把神经网络结构 JSON 当名字）。"""
import json
import re
import shutil
import subprocess
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.charts import REGISTRY, list_methods
from spc_lab.engine.charts import ChartSpec
from spc_lab.studio import api, compare, structures as S
from spc_lab.studio import nnarch
from spc_lab.studio.phase1_api import _display, display_names
from spc_lab.studio.store import STORE

from test_panels import FAKE_DOM, STATIC

CJK = re.compile(r"[\u4e00-\u9fff]")
HAVE_NODE = bool(shutil.which("node"))


def _nn_spec(arch=""):
    return ChartSpec.from_dict({"type": "library", "method": "nn_custom", "params": {"arch": arch, "epochs": 5}})


class ChartNameTests(unittest.TestCase):
    """F4：图名里不出现整段结构 JSON、也不出现空的“arch=”；英文界面有英文图名。"""

    def test_nn_custom_with_arch_json(self):
        arch = json.dumps(nnarch.template_arch("mlp_ae"))
        spec = _nn_spec(arch)
        zh, en = _display(spec), _display(spec, en=True)
        for s in (zh, en, _display(spec, True), _display(spec, True, en=True)):
            self.assertNotIn("{", s, s)
            self.assertNotIn("arch=", s, s)
        self.assertLess(len(zh), 60, zh)
        self.assertLess(len(en), 90, en)
        self.assertTrue(zh.startswith("自定义神经网络控制图（结构编辑器）"), zh)
        self.assertRegex(zh, r"结构 #[0-9a-f]{6}")
        self.assertTrue(en.startswith("Custom neural-network chart (structure editor)"), en)
        self.assertIsNone(CJK.search(en), en)

    def test_nn_custom_empty_arch_has_no_dangling_param(self):
        spec = _nn_spec("")
        for s in (_display(spec), _display(spec, True), _display(spec, en=True)):
            self.assertNotIn("arch=", s, s)
            self.assertNotIn("=,", s, s)
            self.assertNotIn("（）", s, s)

    def test_every_builtin_chart_has_english_name(self):
        for key, cls in REGISTRY.items():
            spec = ChartSpec.from_dict({"type": "library", "method": key, "params": {}})
            names = display_names(spec, full=True)
            self.assertIsNone(CJK.search(names["display_en"]), (key, names))
            self.assertIsNone(CJK.search(names["display_full_en"]), (key, names))
            self.assertTrue(names["display"])

    def test_builtin_types_english(self):
        for d in ({"type": "shewhart"}, {"type": "ewma", "lambda": 0.1, "limits": "time"}, {"type": "cusum", "k": 0.5, "headstart": 2}):
            spec = ChartSpec.from_dict(d)
            self.assertIsNone(CJK.search(_display(spec, en=True)), d)

    def test_methods_api_has_english_metadata(self):
        for m in list_methods():
            if m.get("origin", "builtin") != "builtin":
                continue
            for k in ("title", "detects", "note", "reference"):
                self.assertIn(k + "_en", m, (m["key"], k))
                self.assertIsNone(CJK.search(m[k + "_en"] or ""), (m["key"], k, m[k + "_en"]))
            for p in m["params"]:
                self.assertIsNone(CJK.search(p.get("label_en") or ""), (m["key"], p["name"], p.get("label_en")))
                self.assertIsNone(CJK.search(p.get("help_en") or ""), (m["key"], p["name"], p.get("help_en")))


class LabeledCompareNameTests(unittest.TestCase):
    """F4：带故障标签的多图对比里，神经网络图的名字在结果表和解读里都是简短的界面名。"""

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(3)
        n = 700
        X = rng.normal(size=(n, 2))
        lab = np.zeros(n)
        X[450:500, 1] += 2.5
        lab[450:500] = 1
        cls.ds = STORE.add("F4 带标签", OrderedDict(x1=X[:, 0], x2=X[:, 1], fault=lab), "simulated").id

    def test_names_in_table_and_interpretation(self):
        arch = json.dumps(nnarch.template_arch("mlp_ae"))
        r = compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x1", "x2"], "label": "fault",
                                 "charts": [{"type": "library", "method": "nn_custom", "params": {"arch": arch, "epochs": 5, "n_train": 300}},
                                            {"type": "library", "method": "mewma"}],
                                 "target_arl0": 100, "n_cal": 300, "phase1": 300})
        for x in r["results"]:
            self.assertNotIn("{", x["display"])
            self.assertNotIn("arch=", x["display"])
            self.assertIn("display_en", x)
            self.assertIsNone(CJK.search(x["display_en"]), x["display_en"])
        interp = r["interpretation"]
        zh_text = json.dumps(interp["zh"], ensure_ascii=False)
        en_text = json.dumps(interp["en"], ensure_ascii=False)
        self.assertNotIn('"layers"', zh_text)
        self.assertNotIn("arch=", zh_text)
        self.assertNotIn("自定义神经网络控制图", en_text)
        self.assertIn("Custom neural-network chart", en_text)


class BackendEnglishFieldTests(unittest.TestCase):
    """F1、F2：后端返回给界面的说明文字都有英文版。"""

    def test_structures_catalog(self):
        c = S.catalog_api()
        for s in c["structures"]:
            self.assertIsNone(CJK.search(s["group_en"]), s["key"])
            if s.get("charts_zh"):
                self.assertIsNone(CJK.search(s["charts_en"]), s["key"])
            for r in s["refs"]:
                self.assertIsNone(CJK.search(r["text"]), r)
            for p in s["params"]:
                self.assertIsNone(CJK.search(p["label_en"]), p)
        for t, f in c["faults"].items():
            self.assertIsNone(CJK.search(f["hint_en"]), t)
            self.assertTrue(f["hint_en"] or not f["hint_zh"], t)

    def test_fault_desc_english(self):
        for s in S.STRUCTURES:
            r = S.preview_api({"structure": s["key"], "fault": s["default_fault"], "n": 120, "seed": 1})
            self.assertIsNone(CJK.search(r["fault_desc_en"]), (s["key"], r["fault_desc_en"]))
            viz = r["viz"] or {}
            for k in ("note", "oc_label", "label"):
                if viz.get(k + "_zh"):
                    self.assertIsNone(CJK.search(viz.get(k + "_en") or "中"), (s["key"], k))
        fp = S.fault_preview_api({"process": {"dim": 3, "corr": 0.4}, "fault": {"type": "mean_shift", "delta": 1, "tau": 100}})
        self.assertIsNone(CJK.search(fp["fault_desc_en"]), fp["fault_desc_en"])

    def test_dataset_view_fault_english(self):
        sim = S.simulate_api({"structure": "mvn_cs", "n": 200, "fault": {"type": "mean_shift", "tau": 100, "vars": [0]}})
        v = S.dataset_view_api({"dataset": sim["dataset"]["id"]})
        self.assertTrue(v["fault"])
        self.assertIsNone(CJK.search(v["fault_en"]), v["fault_en"])

    def test_cusum_arl0_method_used_in_english(self):
        src = (STATIC / "cc.js").read_text(encoding="utf-8")
        line = next(ln for ln in src.splitlines() if "本图的在控 ARL₀" in ln)
        self.assertIn("arl0_method_en", line)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FrontendNodeTests(unittest.TestCase):
    def _run(self, scen):
        src = "process.argv.splice(1, 1);\n" + FAKE_DOM + scen
        r = subprocess.run(["node", "-", str(STATIC)], input=src, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_aria_label_translated(self):
        """F3：英文界面里按钮、搜索框的 aria-label 也翻译；切回中文还原。"""
        out = self._run(r"""
vm.runInThisContext(fs.readFileSync(dir + '/i18n.js', 'utf8'), { filename: 'i18n.js' });
const b = el("button", { "aria-label": "关闭" }, "×"); const s = el("input", { "aria-label": "选择控制图" });
document.body.append(b, s);
setLang("en"); const en = [b.getAttribute("aria-label"), s.getAttribute("aria-label")];
setLang("zh"); const zh = [b.getAttribute("aria-label"), s.getAttribute("aria-label")];
console.log(JSON.stringify({ en, zh }));
""")
        self.assertEqual(out["en"], ["Close", "Choose a chart"])
        self.assertEqual(out["zh"], ["关闭", "选择控制图"])

    def test_chart_name_helper(self):
        out = self._run(r"""
global.LANG = "en";
const a = chartName({ name: "nn_custom(arch=1)", display: "中文名", display_en: "English name" });
const b = chartName({ name: "x", display: "中文名" });
global.LANG = "zh";
const c = chartName({ name: "x", display: "中文名", display_en: "English name" });
console.log(JSON.stringify([a, b, c, pickLang({ hint_zh: "中", hint_en: "E" }, "hint_zh"), zhEnObj({ zh: "中", en: "E" })]));
""")
        self.assertEqual(out, ["English name", "中文名", "中文名", "中", "中"])


if __name__ == "__main__":
    unittest.main()
