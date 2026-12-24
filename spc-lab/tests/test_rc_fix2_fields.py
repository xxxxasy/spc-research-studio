"""g2-05：后端报错带的字段名能找到出错的框；g2-06：数字框填了读不成数字要报错；g2-07：填 0 不当成没填。"""
import json
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.studio import cc_api
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE
from tests.fix2_js import HAVE_NODE, STATIC, extract, run

# 质量控制图页可见的框（按页面先后，只取和这些报错有关的一部分）
CC_IDS = ["ccDs", "ccChart", "ccCol", "ccPhase1", "ccExclude", "ccAutoRounds", "ccRowFrom", "ccRowTo", "ccMu", "ccSigma",
          "ccP0", "ccSize", "ccN", "ccTransform", "ccLambda", "ccLam", "ccLw", "ccK", "ccH", "ccFir", "ccSpan", "ccAlpha",
          "ccR1_k", "ccR2_n", "ccR5_m", "ccR5_n", "ccR5_k"]


def _err(**req):
    ds = STORE.add("fields", OrderedDict(x=np.random.default_rng(1).normal(30, 1, 100),
                                         d=np.random.default_rng(2).binomial(50, .1, 100).astype(float)), "imported").id
    try:
        cc_api.control_chart(dict(dataset=ds, **req))
    except InputError as e:
        return e
    raise AssertionError(f"没有报错：{req}")


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FieldMatch(unittest.TestCase):
    def match(self, pairs, ids):
        tab = (STATIC / "resultstate.js").read_text("utf-8")
        tab = tab[tab.index("const RS_FIELD_IDS"):tab.index("function rsFieldMatch(")]
        js = tab + extract("resultstate.js", "function rsFieldMatch(") + f"""
console.log(JSON.stringify({json.dumps(pairs)}.map(f => rsFieldMatch(f, {json.dumps(ids)}))));
"""
        return run(js)

    def test_cc_backend_errors_reach_their_boxes(self):
        cases = {"L": "ccLw", "lambda": "ccLambda", "lam": "ccLam", "exclude": "ccExclude", "auto_exclude": "ccAutoRounds",
                 "p0": "ccP0", "phase1": "ccPhase1", "row_from": "ccRowFrom", "R1_k": "ccR1_k", "R2_n": "ccR2_n",
                 "R5_m": "ccR5_m", "k": "ccK", "span": "ccSpan", "sigma": "ccSigma", "col": "ccCol", "ccLw": "ccLw"}
        self.assertEqual(self.match(list(cases), CC_IDS), list(cases.values()))

    def test_size_goes_to_the_visible_box(self):
        self.assertEqual(self.match(["size"], [i for i in CC_IDS if i != "ccSize"]), ["ccN"])   # P 图：子组大小框藏着
        self.assertEqual(self.match(["size"], [i for i in CC_IDS if i != "ccN"]), ["ccSize"])

    def test_other_pages(self):
        self.assertEqual(self.match(["length", "train_frac", "target_arl0"], ["nnSource", "nnLen", "nnFrac", "nnTarget"]),
                         ["nnLen", "nnFrac", "nnTarget"])
        self.assertEqual(self.match(["holdout", "n_paths", "phase1"], ["mlccDs", "mlccHold", "mlccPaths", "mlccPhase1"]),
                         ["mlccHold", "mlccPaths", "mlccPhase1"])
        self.assertEqual(self.match(["ref_rows", "max_order", "rel_tol", "nothing"], ["alRef", "fcMax", "swTol", "zzOther"]),
                         ["alRef", "fcMax", "swTol", None])


class BackendFields(unittest.TestCase):
    def test_fields(self):
        cases = [(dict(chart="ewma", column="x", lam=0.2, L=0), "L"),
                 (dict(chart="imr", column="x", transform="boxcox", **{"lambda": 9}), "lambda"),
                 (dict(chart="imr", column="x", exclude="abc"), "exclude"),
                 (dict(chart="imr", column="x", auto_exclude=99), "auto_exclude"),
                 (dict(chart="p", column="d", size=0), "size"),
                 (dict(chart="p", column="d", size=2.5), "size"),
                 (dict(chart="p", column="d", size=50, limits_from="known", p0=0), "p0"),
                 (dict(chart="p", column="d", size=50, limits_from="known", p0=1.5), "p0"),
                 (dict(chart="p", column="d", size=50, limits_from="known", p0=-0.1), "p0"),
                 (dict(chart="imr", column="x", rules=[1], rule_params={"1": {"k": 0}}), "R1_k"),
                 (dict(chart="imr", column="x", rules=[2], rule_params={"2": {"n": 0}}), "R2_n"),
                 (dict(chart="imr", column="x", phase1=0), "phase1")]
        for req, field in cases:
            e = _err(**req)
            self.assertEqual(e.field, field, (req, str(e)))
        self.assertIn("整数", str(_err(chart="p", column="d", size=2.5)))
        self.assertIn("0 和 1 之间", str(_err(chart="p", column="d", size=50, limits_from="known", p0=1.5)))


@unittest.skipUnless(HAVE_NODE, "需要 node")
class BadNumbers(unittest.TestCase):
    """g2-06：共用的数字读取函数对“1e”（浏览器 badInput、value 为空）和 abc 报错；空着才用默认；框藏着不检查。"""

    def test_common_readers(self):
        js = r"""
const document = { querySelector: () => null };
const els = {
  bad: { id: "bad", value: "", validity: { badInput: true }, getAttribute: () => null, parentNode: null },
  txt: { id: "txt", value: "abc", validity: { badInput: false }, getAttribute: () => null, parentNode: null },
  empty: { id: "empty", value: "", validity: { badInput: false }, getAttribute: () => null, parentNode: null },
  zero: { id: "zero", value: "0", validity: { badInput: false }, getAttribute: () => null, parentNode: null },
  hid: { id: "hid", value: "", validity: { badInput: true }, getAttribute: () => null,
         parentNode: { nodeType: 1, classList: { contains: (c) => c === "hidden" }, parentNode: null } },
};
Object.values(els).forEach(e => { e.nodeType = 1; e.classList = { contains: () => false }; e.closest = () => null; });
const $ = (id) => els[id];
""" + extract("common.js", "function fieldHidden(") + extract("common.js", "function fieldLabel(") + \
            extract("common.js", "function numBad(") + extract("common.js", "function numBadError(") + \
            extract("common.js", "function numOpt(") + extract("common.js", "function numReq(") + r"""
const tryIt = (f) => { try { return ["ok", f()]; } catch (e) { return ["err", e.message, e.input && e.input.id]; } };
console.log(JSON.stringify([tryIt(() => numOpt("bad", 5)), tryIt(() => numOpt("txt", 5)), tryIt(() => numOpt("empty", 5)),
  tryIt(() => numOpt("zero", 5)), tryIt(() => numOpt("hid", 5)), tryIt(() => numReq("bad")), tryIt(() => numReq("zero"))]));
"""
        r = run(js)
        self.assertEqual(r[0][0], "err")
        self.assertIn("须填数字", r[0][1])
        self.assertEqual(r[0][2], "bad")
        self.assertEqual(r[1][0], "err")
        self.assertEqual(r[2], ["ok", 5])
        self.assertEqual(r[3], ["ok", 0])
        self.assertEqual(r[4], ["ok", 5])
        self.assertEqual(r[5][0], "err")
        self.assertEqual(r[6], ["ok", 0])

    def test_pages_use_strict_readers(self):
        src = {f: (STATIC / f).read_text("utf-8") for f in ("analysis.js", "mlcc.js", "nnarch.js", "opt.js", "method.js", "repro.js", "msa.js", "cmp.js", "forecast.js", "alarm.js")}
        self.assertIn("const numOrNull = (id) => { const v = numOpt(id, null);", src["analysis.js"])     # 控制图页也用它
        for f in ("mlcc.js", "opt.js", "cmp.js", "forecast.js", "alarm.js"):
            self.assertNotRegex(src[f], r"\bnumIn\(\"", f)
        self.assertIn('req.length = numOpt("nnLen", 300);', src["nnarch.js"])
        self.assertIn('dim: numOpt("methodDim", 1)', src["method.js"])
        self.assertNotIn('reproNum($("reproTol").value) ?? 5', src["repro.js"])
        self.assertNotIn('$(id).value.trim(); return v === "" ? null : +v;', src["msa.js"])

    def test_zero_is_sent(self):
        cc = (STATIC / "cc.js").read_text("utf-8")
        self.assertIn('if (m !== null) req.phase1 = m;', cc)
        self.assertIn('if (rounds !== null) { req.auto_exclude = rounds;', cc)
        self.assertIn('if (rf !== null) req.row_from = rf;', cc)


if __name__ == "__main__":
    unittest.main()
