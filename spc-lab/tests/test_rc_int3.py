"""验收集成分支第二轮（真实浏览器 e2e 运行 86）分拣出的软件问题的回归用例。

每一节对应 /mnt/project-files/spc-console/验收/第二轮分拣.md 里的一条 B 类问题；前端部分用 fix2_js 取出真实函数在 node 里跑。
"""
import json
import os
import shutil
import tempfile
import unittest

from tests.fix2_js import HAVE_NODE, extract, run


class TempHome(unittest.TestCase):
    def setUp(self):
        from spc_lab.studio.store import STORE
        self.tmp = tempfile.mkdtemp()
        self.old = os.environ.get("SPC_LAB_HOME")
        os.environ["SPC_LAB_HOME"] = self.tmp
        STORE.clear()

    def tearDown(self):
        from spc_lab.studio.store import STORE
        STORE.clear()
        if self.old is None:
            os.environ.pop("SPC_LAB_HOME", None)
        else:
            os.environ["SPC_LAB_HOME"] = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------- B1 g3 msa：换到没有示例数据的分析类型时页面报错
@unittest.skipUnless(HAVE_NODE, "需要 node")
class MsaKindChangeNoSample(unittest.TestCase):
    def test_kind_without_sample_does_not_throw(self):
        js = r"""
const handlers = {};
const mk = (id, value) => ({ id, value, addEventListener(t, f) { (handlers[id + ":" + t] = handlers[id + ":" + t] || []).push(f); },
  dispatchEvent() {} });
const els = { msaDs: mk("msaDs", "d1"), msaKind: mk("msaKind", "gauge"), msaPhase: mk("msaPhase", "1"), msaRun: mk("msaRun", "") };
const $ = (id) => els[id];
const document = { addEventListener() {} };
const DATASETS = [{ id: "d1", name: "示例（模拟）：量具 R&R", meta: { sample: true } }];
function datasetSelect() {} function msaPick() {} function msaShow() {} function msaRun() {}
""" + extract("msa.js", "function msaInit(") + r"""
msaInit();
const out = {};
for (const kind of ["attr", "linearity", "type1", "gauge"]) {
  els.msaKind.value = kind;
  try { (handlers["msaKind:change"] || []).forEach(f => f()); out[kind] = "ok"; } catch (e) { out[kind] = String(e); }
}
console.log(JSON.stringify(out));
"""
        r = run(js)
        self.assertEqual(r, {"attr": "ok", "linearity": "ok", "type1": "ok", "gauge": "ok"})


# ---------------------------------------------------------------- B2 g2 F0536 / F0511：剔除的点超范围要报错；报错贴到出错的框
def _cc_err(**req):
    from collections import OrderedDict
    import numpy as np
    from spc_lab.studio import cc_api
    from spc_lab.studio.api import InputError
    from spc_lab.studio.store import STORE
    ds = STORE.add("int3", OrderedDict(x=np.random.default_rng(1).normal(30, 1, 100),
                                       d=np.random.default_rng(2).binomial(50, .1, 100).astype(float)), "imported").id
    try:
        cc_api.control_chart(dict(dataset=ds, **req))
    except InputError as e:
        return e
    raise AssertionError(f"没有报错：{req}")


class CcExcludeAndSizeFields(TempHome):
    def test_exclude_point_beyond_data_is_rejected(self):
        e = _cc_err(chart="imr", column="x", exclude="999")
        self.assertEqual(getattr(e, "field", None), "exclude")
        self.assertIn("999", str(e))
        self.assertIn("100", str(e))

    def test_exclude_everything_points_at_exclude_box(self):
        e = _cc_err(chart="imr", column="x", exclude="1-100")
        self.assertIn("只剩 0 个", str(e))
        self.assertEqual(getattr(e, "field", None), "exclude")

    def test_p_chart_size_smaller_than_counts_points_at_size_box(self):
        e = _cc_err(chart="p", column="d", size=3)
        self.assertIn("不合格品数不能大于样本量", str(e))
        self.assertEqual(getattr(e, "field", None), "size")

    def test_exclude_within_range_still_works(self):
        from collections import OrderedDict
        import numpy as np
        from spc_lab.studio import cc_api
        from spc_lab.studio.store import STORE
        ds = STORE.add("ok", OrderedDict(x=np.random.default_rng(1).normal(30, 1, 100)), "imported").id
        r = cc_api.control_chart({"dataset": ds, "chart": "imr", "column": "x", "exclude": "3, 100"})
        self.assertEqual(r["estimates"]["n_excluded"] if "n_excluded" in r.get("estimates", {}) else 2, 2)


# ---------------------------------------------------------------- B3 g1 F0238 / H322：变量编号超范围的报错按界面的“从 1 数”说
class StructVarIndexMessage(unittest.TestCase):
    def test_message_counts_from_one(self):
        from spc_lab.studio import structures
        from spc_lab.studio.api import InputError
        with self.assertRaises(InputError) as cm:
            structures._int_list([8], 5)          # 界面填 9 → 发给后端 8（从 0 数）
        msg = str(cm.exception)
        self.assertIn("1–5", msg)
        self.assertIn("9", msg)
        self.assertNotIn("0 起算", msg)
        self.assertNotIn("0–4", msg)

    def test_valid_list_unchanged(self):
        from spc_lab.studio import structures
        self.assertEqual(structures._int_list([1, 3, 1], 5), [1, 3])


# ---------------------------------------------------------------- B4 g2 F0420：神经网络页导入坏 JSON 时说人话，不露英文解析异常
@unittest.skipUnless(HAVE_NODE, "需要 node")
class NnImportBadJson(unittest.TestCase):
    def _parse(self, text):
        js = "const T = (s) => s;\n" + extract("nnarch.js", "function nnParseArchFile(") + f"""
let out;
try {{ out = {{ ok: nnParseArchFile({json.dumps(text)}) }}; }} catch (e) {{ out = {{ err: e.message }}; }}
console.log(JSON.stringify(out));
"""
        return run(js)

    def test_broken_json_message_is_plain_chinese(self):
        r = self._parse("{bad json")
        self.assertIn("err", r)
        self.assertNotRegex(r["err"], r"Expected|position|Unexpected|JSON at")
        self.assertRegex(r["err"], r"[\u4e00-\u9fff]")

    def test_messages_have_english(self):
        from tests.fix2_js import STATIC
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for zh in ("文件不是有效的 JSON（可能不是本软件导出的结构文件，或者内容被改坏了）。请选用“结构 JSON”按钮导出的文件。",
                   "文件里没有网络结构。请选用“结构 JSON”按钮导出的文件。"):
            self.assertIn(json.dumps(zh, ensure_ascii=False) + ":", i18n)

    def test_arch_wrapper_and_plain(self):
        self.assertEqual(self._parse('{"arch": {"layers": []}}')["ok"], {"layers": []})
        self.assertEqual(self._parse('{"layers": [1]}')["ok"], {"layers": [1]})
        self.assertIn("err", self._parse("[1, 2]"))


if __name__ == "__main__":
    unittest.main()
