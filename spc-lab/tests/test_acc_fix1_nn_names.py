"""验收 F4 复核：神经网络控制图的名字在所有给人看的地方都不能是整段结构 JSON，也不能是空的“arch=,”。

查过的地方：模拟对比、带标签对比（两种校准）、ARL 实验的结果表（display / display_en）、统计量图标题（stats 的 display）、
智能解读（中英文的标题、发现、判断依据、注意事项）、校准说明、ARL 实验的提示（warnings）。
内部名 name 只作表格对齐的键（已是短编号 nn_custom(arch=9b061d,…)，不含 JSON），不在检查之列。
"""
import json
import re
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.studio import api, compare, nnarch
from spc_lab.studio.store import STORE

BAD = re.compile(r'"layers"|\{"|arch=|nn_custom\(|，\s*）|,\s*\)|（）|\(\)')


def _user_texts(r):
    """结果里给用户看的文字。"""
    out = []
    for x in r.get("results") or []:
        out += [x.get("display") or "", x.get("display_en") or ""]
    for s in r.get("stats") or []:
        out += [s.get("display") or "", s.get("display_en") or ""]
    it = r.get("interpretation") or {}
    for lang in ("zh", "en"):
        d = it.get(lang) or {}
        out.append(d.get("headline") or "")
        for k in ("findings", "cautions", "next"):
            out += [t for t in d.get(k) or [] if isinstance(t, str)]
        out += [c[1] for c in d.get("checks") or []]
    note = r.get("calibration_note") or {}
    out += [note.get("zh") or "", note.get("en") or ""]
    out += [w for w in r.get("warnings") or [] if isinstance(w, str)]
    return out


class NnNamesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        arch = nnarch.template_arch("mlp_ae")
        cls.charts = [{"type": "ewma"},
                      {"type": "library", "method": "nn_custom", "params": {"arch": arch, "n_train": 200, "epochs": 2}},
                      {"type": "library", "method": "nn_custom", "params": {"arch": "", "n_train": 200, "epochs": 2}}]
        rng = np.random.default_rng(1)
        x = rng.standard_normal(900)
        x[600:] += 2.0
        lab = np.r_[np.zeros(600), np.ones(300)].astype(int)
        cls.ds = STORE.add("神经网络图名", OrderedDict(x2=x, fault=lab), "simulated").id

    def check(self, r, tag):
        bad = [t for t in _user_texts(r) if BAD.search(t)]
        self.assertEqual(bad, [], tag)
        nn = [x for x in r["results"] if "nn_custom" in x["name"]]
        self.assertTrue(nn)
        for x in nn:
            self.assertTrue(x["display"].startswith("自定义神经网络控制图"), x["display"])
            self.assertLess(len(x["display"]), 60, x["display"])

    def test_simulation_compare(self):
        r = compare.compare_api({"mode": "simulation", "charts": self.charts, "target_arl0": 50,
                                 "fault": {"type": "mean_shift", "deltas": [2]}, "n_cal": 300, "n_val": 300, "n_oc": 200})
        self.check(r, "模拟对比")

    def test_labeled_compare(self):
        for cal in ("simulated", "empirical"):
            r = compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x2"], "label": "fault",
                                     "charts": self.charts, "target_arl0": 50, "calibration": cal, "n_cal": 300})
            self.check(r, f"带标签对比 {cal}")

    def test_arl_study(self):
        r = api.arl_study({"charts": self.charts, "target_arl0": 50, "fault": {"type": "mean_shift", "deltas": [2]},
                           "n_cal": 500, "n_val": 500, "n_oc": 200})
        self.check(r, "ARL 实验")


if __name__ == "__main__":
    unittest.main()
