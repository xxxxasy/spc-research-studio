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


if __name__ == "__main__":
    unittest.main()
