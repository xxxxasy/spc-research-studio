"""g4-05：在同一个控制台（新窗口）打开刚保存的项目文件，数据集不再重复；项目文件里的内置示例只写引用。"""
import json
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.studio import report, samples
from spc_lab.studio.store import STORE

EX = "示例（模拟）：三变量过程，带故障标签"


def _names():
    return [d["name"] for d in STORE.list()]


class ProjectReopen(unittest.TestCase):
    def setUp(self):
        for d in list(STORE.list()):
            STORE.remove(d["id"])
        samples.load_examples(include_hidden=True, only=[EX])
        self.mine = STORE.add("G4-导出项目-厚度", OrderedDict(t=np.arange(1, 31, dtype=float),
                                                         thick=np.round(np.random.default_rng(1).normal(5, 0.1, 30), 4),
                                                         note=["a"] * 30), "imported").id

    def _save(self):
        # 网页保存项目文件时的请求；经过 JSON 来回一遍，和真文件一样
        return json.loads(json.dumps(report.project_export({"examples": "ref"})))

    def test_example_written_as_reference(self):
        p = self._save()
        ex = [d for d in p["datasets"] if d["name"] == EX][0]
        self.assertTrue(ex["example_ref"])
        self.assertTrue(all("values" not in c for c in ex["columns"]))
        mine = [d for d in p["datasets"] if d["name"] == "G4-导出项目-厚度"][0]
        self.assertEqual(len(mine["columns"][1]["values"]), 30)
        # 默认（项目 ZIP、AI 调用）照旧写全
        full = report.project_export({})
        self.assertTrue(all("values" in c for d in full["datasets"] for c in d["columns"]))

    def test_reopen_in_same_console_no_duplicates(self):
        p = self._save()
        before = sorted(_names())
        r = report.project_import({"format": p["format"], "version": p["version"], "datasets": p["datasets"]})
        self.assertEqual(sorted(_names()), before)
        self.assertEqual(r["added"], [])
        self.assertEqual(r["same_data"], ["G4-导出项目-厚度"])
        self.assertEqual(r["reused"], [EX])
        self.assertEqual(r["mapping"][self.mine], self.mine)
        self.assertFalse(r["errors"])

    def test_same_name_different_data_is_renamed(self):
        p = self._save()
        d = [x for x in p["datasets"] if x["name"] == "G4-导出项目-厚度"][0]
        d["columns"][1]["values"][0] = 99.0
        r = report.project_import({"format": p["format"], "version": p["version"], "datasets": [d]})
        self.assertEqual(r["renamed"], [{"from": "G4-导出项目-厚度", "to": "G4-导出项目-厚度（项目文件）"}])
        self.assertEqual(_names().count("G4-导出项目-厚度"), 1)
        self.assertIn("G4-导出项目-厚度（项目文件）", _names())

    def test_open_on_another_machine(self):
        p = self._save()
        for x in list(STORE.list()):
            STORE.remove(x["id"])
        r = report.project_import({"format": p["format"], "version": p["version"], "datasets": p["datasets"]})
        self.assertIn(EX, _names())
        self.assertIn("G4-导出项目-厚度", _names())
        self.assertEqual(len(_names()), 2)
        self.assertFalse(r["warnings"])
        self.assertFalse(r["errors"])
        # 示例内容和保存时不同：用本机那份，并提醒
        p2 = self._save()
        ex = [x for x in p2["datasets"] if x["name"] == EX][0]
        ex["content_sha"] = "0" * 64
        r2 = report.project_import({"format": p2["format"], "version": p2["version"], "datasets": [ex]})
        self.assertTrue(r2["warnings"])

    def test_old_full_project_files_still_open(self):
        full = json.loads(json.dumps(report.project_export({})))
        before = sorted(_names())
        r = report.project_import({"format": full["format"], "version": full["version"], "datasets": full["datasets"]})
        self.assertEqual(sorted(_names()), before)
        self.assertFalse(r["added"])


if __name__ == "__main__":
    unittest.main()
