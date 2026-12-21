"""分析页接口（正态性、过程能力、假设检验）与数据导出的测试。"""
import csv
import io
import unittest
from collections import OrderedDict

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab import stats
    from spc_lab.studio import analysis, api
    from spc_lab.studio.store import STORE


# 导入后会按设置自动存进“我的数据集”：用临时个人目录，不碰电脑上的真实数据集库
import os as _os
import shutil as _shutil
import tempfile as _tempfile
_HOME = {}


def setUpModule():
    _HOME["old"] = _os.environ.get("SPC_LAB_HOME")
    _HOME["tmp"] = _tempfile.mkdtemp()
    _os.environ["SPC_LAB_HOME"] = _HOME["tmp"]


def tearDownModule():
    if _HOME.get("old") is None:
        _os.environ.pop("SPC_LAB_HOME", None)
    else:
        _os.environ["SPC_LAB_HOME"] = _HOME["old"]
    _shutil.rmtree(_HOME.get("tmp", ""), ignore_errors=True)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class AnalysisApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(0)
        x = rng.normal(10, 0.5, 100)
        x[3] = np.nan
        cls.x = x
        cls.ds = STORE.add("分析测试", OrderedDict([
            ("d", x), ("y", x + rng.normal(0.2, 0.1, 100)),
            ("班次", ["白" if i < 50 else "夜" for i in range(100)]),
            ("子组", np.repeat(np.arange(1, 21), 5).astype(float)),
            ("合格", (np.nan_to_num(x, nan=10) < 10.6).astype(float))]), "imported", {})

    def call(self, fn, **req):
        return fn({"dataset": self.ds.id, **req})

    def test_normality_and_capability(self):
        r = self.call(analysis.normality, column="d")
        self.assertEqual(r["input"]["missing"], 1)
        self.assertEqual(r["describe"]["n"], 99)
        self.assertAlmostEqual(r["shapiro_wilk"]["p"], stats.shapiro_wilk(self.x)["p"], delta=1e-5)
        c = self.call(analysis.capability, column="d", lsl=8.5, usl=11.5, subgroup={"column": "子组"})
        self.assertEqual(c["subgroups"]["count"], 20)
        same = stats.capability(self.x, 8.5, 11.5, groups=list(self.ds.numeric("子组")))
        self.assertEqual(c["within"], same["within"])
        s = self.call(analysis.capability, column="d", usl=11.5, subgroup={"size": 5}, transform="boxcox")
        self.assertIn("boxcox", s)
        for bad in ({"column": "班次", "usl": 1}, {"column": "d"}, {"column": "d", "usl": 1, "within": "x"},
                    {"column": "d", "usl": 11, "lambda": 9}):
            with self.assertRaises(api.InputError, msg=bad):
                self.call(analysis.capability, **bad)

    def test_tests_both_layouts(self):
        by = self.call(analysis.hypothesis_test, test="t_two", column="d", by="班次")
        a = self.x[:50]
        b = self.x[50:]
        self.assertAlmostEqual(by["p"], stats.t_two(a, b)["p"], places=6)
        self.assertEqual(by["input"]["groups"], ["白", "夜"])
        cols = self.call(analysis.hypothesis_test, test="t_two", column="d", column2="y")
        self.assertLess(cols["p"], 0.05)
        many = self.call(analysis.hypothesis_test, test="anova", column="d", by="子组")
        self.assertEqual(len(many["input"]["groups"]), 20)
        lev = self.call(analysis.hypothesis_test, test="levene", columns=["d", "y"])
        self.assertIn("W", lev["statistic"]["name"])
        p1 = self.call(analysis.hypothesis_test, test="prop_one", column="合格", p0=0.8)
        self.assertEqual(p1["input"]["event"], "合格 = 1")
        p2 = self.call(analysis.hypothesis_test, test="prop_two", column="合格", by="班次")
        self.assertIn("fisher_p", p2)
        txt = self.call(analysis.hypothesis_test, test="prop_one", column="班次", event="夜", p0=0.5)
        self.assertEqual(txt["statistic"]["value"], 50)
        summ = analysis.hypothesis_test({"test": "prop_two", "summary": {"k1": 3, "n1": 4, "k2": 1, "n2": 4}})
        self.assertAlmostEqual(summ["fisher_p"], 0.4857, delta=1e-4)
        for t in ("t_one", "var_one", "sign", "wilcoxon"):
            self.assertIn("p", self.call(analysis.hypothesis_test, test=t, column="d", mu0=10, sigma0=0.5, m0=10))
        self.assertIn("配对", self.call(analysis.hypothesis_test, test="wilcoxon", column="d", column2="y")["name"])
        for bad in ({"test": "t_two", "column": "d", "by": "子组"}, {"test": "prop_one", "column": "班次"},
                    {"test": "nope"}, {"test": "t_one", "column": "d", "alternative": "up"},
                    {"test": "t_paired", "column": "d"}):
            with self.assertRaises(api.InputError, msg=bad):
                self.call(analysis.hypothesis_test, **bad)

    def test_export_roundtrip(self):
        out = api.data_export({"dataset": self.ds.id})
        self.assertEqual(out["filename"], "分析测试.csv")
        rows = list(csv.reader(io.StringIO(out["csv"])))
        self.assertEqual(rows[0], ["d", "y", "班次", "子组", "合格"])
        self.assertEqual(rows[4][0], "")  # 缺失值写成空白
        self.assertEqual(rows[1][3], "1")
        up = api.data_upload(("﻿" + out["csv"]).encode("utf-8"), out["filename"])
        back = STORE.get(api.data_import({"token": up["token"]})["dataset"]["id"])
        np.testing.assert_array_equal(back.numeric("d"), self.ds.numeric("d"))
        self.assertEqual(back.text("班次"), self.ds.text("班次"))


if __name__ == "__main__":
    unittest.main()
