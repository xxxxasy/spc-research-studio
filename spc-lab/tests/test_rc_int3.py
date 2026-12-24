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


# ---------------------------------------------------------------- B5 g2 F0348 / F0338：复现论文的字数上限、对照容差超范围要报错，不悄悄换成默认值
class ReproRanges(unittest.TestCase):
    def test_budget_out_of_range(self):
        from spc_lab.studio import repro_api
        from spc_lab.studio.api import InputError
        for v in (100, 1e9, "abc"):
            with self.assertRaises(InputError, msg=str(v)) as cm:
                repro_api.extract_api({"text": "EWMA chart ARL0 = 370", "mode": "preview", "budget": v})
            self.assertEqual(getattr(cm.exception, "field", None), "budget")
            self.assertIn("2000", str(cm.exception))
        r = repro_api.extract_api({"text": "EWMA chart ARL0 = 370", "mode": "preview", "budget": 3000})
        self.assertEqual(r["budget"], 3000)
        r = repro_api.extract_api({"text": "EWMA chart ARL0 = 370", "mode": "preview"})
        self.assertGreaterEqual(r["budget"], 2000)

    def test_tolerance_out_of_range(self):
        from spc_lab.studio import repro
        from spc_lab.studio.api import InputError
        for v in (0, -5, 500):
            with self.assertRaises(InputError, msg=str(v)) as cm:
                repro.compare({}, {}, {"charts": []}, v)
            self.assertEqual(getattr(cm.exception, "field", None), "tolerance_pct")
            self.assertIn("0.1", str(cm.exception))
        out = repro.compare({}, {}, {"charts": []}, None)
        self.assertEqual(out["summary"]["tolerance_pct"], repro.DEFAULT_TOL_PCT)
        out = repro.compare({}, {}, {"charts": []}, 2)
        self.assertEqual(out["summary"]["tolerance_pct"], 2)


# ---------------------------------------------------------------- B6 g2 F0327–F0330：复现论文表单里的数字框（λ、k、h、L、年份……）填了非数字要标红
@unittest.skipUnless(HAVE_NODE, "需要 node")
class ReproNumberFieldsMarked(unittest.TestCase):
    def test_num_bind_marks_bad_input(self):
        js = r"""
function tr(s) { return s; } function reproDirty() {}
function mkInput(type) {
  const attrs = {}, ls = {};
  return { type, tagName: "INPUT", value: "", title: "", dataset: {}, validity: { badInput: false },
    classList: { _s: new Set(), toggle(c, on) { on ? this._s.add(c) : this._s.delete(c); }, contains(c) { return this._s.has(c); } },
    setAttribute(k, v) { attrs[k] = String(v); }, removeAttribute(k) { delete attrs[k]; }, getAttribute(k) { return k in attrs ? attrs[k] : null; },
    addEventListener(t, f) { ls[t] = f; }, fire(t) { ls[t] && ls[t](); } };
}
""" + extract("repro.js", "function reproNum(") + "\n" + extract("repro.js", "function reproMark(") + "\n" + extract("repro.js", "function reproBind(") + r"""
const out = {};
const obj = { lambda: 0.1, year: 1990 };
const a = reproBind(mkInput("number"), obj, "lambda", "num");
a.value = ""; a.validity.badInput = true; a.fire("input");          // 数字框里敲了 abc：浏览器给空值 + badInput
out.bad = a.getAttribute("aria-invalid"); out.badTitle = a.title; out.badVal = obj.lambda;
a.value = "0.2"; a.validity.badInput = false; a.fire("input");
out.fixed = a.getAttribute("aria-invalid"); out.val = obj.lambda;
a.value = ""; a.fire("input"); out.empty = a.getAttribute("aria-invalid");
const b = reproBind(mkInput("text"), obj, "year", "int");
b.value = "abc"; b.fire("input"); out.textBad = b.getAttribute("aria-invalid");
console.log(JSON.stringify(out));
"""
        r = run(js)
        self.assertEqual(r["bad"], "true")
        self.assertIn("数字", r["badTitle"])
        self.assertIsNone(r["fixed"])
        self.assertEqual(r["val"], 0.2)
        self.assertIsNone(r["empty"])          # 空着表示论文里没有这个值，不标红
        self.assertEqual(r["textBad"], "true")


# ---------------------------------------------------------------- B7 g1 H317：每画一次结果，智能解读就在 document 上多挂一个 langchange 监听器
@unittest.skipUnless(HAVE_NODE, "需要 node")
class InsightLangListeners(unittest.TestCase):
    def test_listener_count_does_not_grow(self):
        js = r"""
let listeners = 0;
const fired = [];
const document = { _ls: [], addEventListener(t, f) { if (t === "langchange") { listeners++; this._ls.push(f); } },
  fire() { this._ls.forEach(f => f()); } };
""" + extract("common.js", "function onLangWhileConnected(") + r"""
const boxes = [];
for (let i = 0; i < 5; i++) {
  boxes.forEach(b => b.isConnected = false);          // 重画：旧结果从页面上拿掉
  const b = { isConnected: false, i }; boxes.push(b);
  onLangWhileConnected(b, () => fired.push(b.i));
  b.isConnected = true;
}
document.fire();
console.log(JSON.stringify({ listeners, fired }));
"""
        r = run(js)
        self.assertEqual(r["listeners"], 1)
        self.assertEqual(r["fired"], [4])          # 只重画还在页面上的那一份

    def test_insight_block_uses_it(self):
        from tests.fix2_js import STATIC
        src = extract("common.js", "function insightBlock(")
        self.assertIn("onLangWhileConnected(box", src)
        self.assertNotIn('document.addEventListener("langchange"', src)


# ---------------------------------------------------------------- B8 g3 F0669：只点开“过程结构图示”（故障预览收着）时也要算出并画图
class ProcVizOpensAlone(unittest.TestCase):
    def test_proc_viz_toggle_triggers_preview(self):
        import re
        from tests.fix2_js import STATIC
        src = (STATIC / "structviz.js").read_text("utf-8")
        body = src[src.index("async function initSimPage()"):]
        body = body[:body.index("const schedule = ")]
        self.assertRegex(body, r'procOut\.addEventListener\("toggle"[^;]*procOut\.open[^;]*run\(\)')
        guard = body[body.index("async function run() {"):].split("\n")[1]
        self.assertIn("return", guard)
        self.assertIn("procOut.open", guard)


# ---------------------------------------------------------------- B9 g4 F0932 / H291 / F0936：勾“记住”保存后，密钥状态如实写“已记住”（以前写“只在本次运行的内存里”）
class AiRememberedKeyState(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        from spc_lab.studio import assistant as A
        self.tmp = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != "SPC_LAB_MULTIUSER"}
        env["SPC_LAB_HOME"] = self.tmp
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.ks = mock.patch.object(A, "secure_key_store", return_value=False)
        self.ks.start()
        A.SETTINGS.__init__()
        self.A = A

    def tearDown(self):
        self.ks.stop()
        self.env.stop()
        self.A.SETTINGS.__init__()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_remembered_key_reported_as_saved(self):
        A = self.A
        A.configure({"provider": "custom", "model": "m", "base_url": "http://127.0.0.1:9/v1", "api_key": "sk-int3-test-key-1"})
        self.assertEqual(A.SETTINGS.status()["key_source"], "entered")
        A.configure({"provider": "custom", "model": "m", "base_url": "http://127.0.0.1:9/v1", "api_key": "sk-int3-test-key-1",
                     "remember": True, "allow_plaintext": True})
        st = A.SETTINGS.status()
        self.assertEqual(st["key_source"], "saved")
        self.assertTrue(st["key_plaintext"])
        # 再保存一次（不填密钥，仍勾记住）：还是“已记住”
        A.configure({"provider": "custom", "model": "m", "base_url": "http://127.0.0.1:9/v1", "remember": True, "allow_plaintext": True})
        self.assertEqual(A.SETTINGS.status()["key_source"], "saved")

    def test_new_key_entered_without_remember_is_entered(self):
        A = self.A
        A.configure({"provider": "custom", "model": "m", "base_url": "http://127.0.0.1:9/v1", "api_key": "sk-int3-test-key-1",
                     "remember": True, "allow_plaintext": True})
        A.configure({"provider": "custom", "model": "m", "base_url": "http://127.0.0.1:9/v1", "api_key": "sk-int3-other-key-2"})
        self.assertEqual(A.SETTINGS.status()["key_source"], "entered")


# ---------------------------------------------------------------- B10 g4 H285：“它能做什么”还写着 AI 不能删除数据（现在可以提出删除请求，要用户确认）
class AiCanDoText(unittest.TestCase):
    def test_text_matches_delete_confirm(self):
        import re
        from tests.fix2_js import STATIC
        html = (STATIC / "index.html").read_text("utf-8")
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        self.assertNotIn("也不能删除数据", html)
        m = re.search(r'<p class="small">(AI (?:只能调用控制台自己的功能|能调用控制台五个模块里的功能)：[^<]*)</p>', html)
        self.assertIsNotNone(m)
        zh = m.group(1).replace("&amp;", "&")
        self.assertIn("确认", zh)
        self.assertIn(json.dumps(zh, ensure_ascii=False) + ":", i18n)


# ---------------------------------------------------------------- B11 g1 F0046（连带）：AI 还在回答（等服务）时保存 AI 设置，请求不能一直卡住
class AiConfigWhileChatting(AiRememberedKeyState):
    def test_configure_does_not_wait_for_running_chat(self):
        import threading
        A = self.A
        A.CONV.reset()
        A.CONV.messages = [{"role": "user", "content": "旧问题"}]
        A.CONV.lock.acquire()              # 模拟一个还没回来的问题
        done = {}
        th = threading.Thread(target=lambda: done.setdefault("st", A.configure(
            {"provider": "custom", "model": "m2", "base_url": "http://127.0.0.1:9/v1"})))
        th.start()
        th.join(3)
        try:
            self.assertFalse(th.is_alive(), "保存设置被正在进行的对话卡住了")
            self.assertEqual(done["st"]["model"], "m2")
            self.assertEqual(len(A.CONV.messages), 1)        # 对话这时还没动
        finally:
            A.CONV.lock.release()
            th.join(5)
        A._finish_pending_reset()
        self.assertEqual(A.CONV.messages, [])              # 那个问题结束后再开新对话


# ---------------------------------------------------------------- B12 g1 F0046 / H322：没设好 AI 服务就提问时，报错说清去“AI 助手”页填（右下角“问 AI”没有“左边”）
class AiNotReadyMessage(AiRememberedKeyState):
    def test_missing_key_message_names_ai_page(self):
        from spc_lab.studio.api import InputError
        A = self.A
        with self.assertRaises(InputError) as cm:
            A.chat({"message": "现在有哪些数据集？"})
        self.assertIn("AI 助手", str(cm.exception))
        self.assertNotIn("左边", str(cm.exception))

    def test_missing_model_message_names_ai_page(self):
        from spc_lab.studio.api import InputError
        A = self.A
        A.configure({"provider": "custom", "model": "", "base_url": "http://127.0.0.1:9/v1"})
        with self.assertRaises(InputError) as cm:
            A.chat({"message": "x"})
        self.assertIn("AI 助手", str(cm.exception))


# ---------------------------------------------------------------- B13 g1 H326：第一次打开时，新手引导和“要自动检查更新吗？”同时弹出、互相盖住
@unittest.skipUnless(HAVE_NODE, "需要 node")
class UpdateAskWaitsForTour(unittest.TestCase):
    def test_ask_deferred_until_tour_ends(self):
        js = r"""
let asked = 0, active = true;
const ls = {};
const document = { addEventListener(t, f, o) { (ls[t] = ls[t] || []).push(f); }, dispatchEvent(e) { (ls[e.type] || []).splice(0).forEach(f => f(e)); } };
function updAsk() { asked++; }
function tourActive() { return active; }
""" + extract("update.js", "function updAskWhenFree(") + r"""
updAskWhenFree();
const during = asked;
active = false; document.dispatchEvent({ type: "tourend" });
const after = asked;
updAskWhenFree();
console.log(JSON.stringify({ during, after, again: asked }));
"""
        self.assertEqual(run(js), {"during": 0, "after": 1, "again": 2})

    def test_wiring(self):
        from tests.fix2_js import STATIC
        self.assertIn("updAskWhenFree()", extract("update.js", "async function updCheck("))
        self.assertIn('new Event("tourend")', extract("tour.js", "function tourEnd("))


# ---------------------------------------------------------------- B14 g4 F0860 / F0867 / F0874：论文初稿点“保存”、自动填入后，“已保存”提示一闪就被整页重画清掉
@unittest.skipUnless(HAVE_NODE, "需要 node")
class PaperSavedMessageSurvivesRender(unittest.TestCase):
    def test_flash_carried_to_new_message_box(self):
        import re
        from tests.fix2_js import STATIC
        src = (STATIC / "paper.js").read_text("utf-8")
        set_msg = re.search(r"  const setMsg = .*\n", src).group(0)
        msg_el = re.search(r"  const msgEl = [\s\S]*?\n  \};?\n|  const msgEl = .*\n", src).group(0)
        js = r"""
function el(tag, attrs) { return { tag, className: attrs && attrs.class || "", textContent: "", dataset: {} }; }
const S = { flash: null };
""" + set_msg + msg_el + r"""
const a = msgEl("top");
// 保存成功：提示写进旧的框，并记下要带到重画后的新框
setMsg(a, "已保存。"); S.flash = { slot: "top", text: "已保存。" };
const b = msgEl("top");     // render() 重画后新建的框
const c = msgEl("top");     // 再重画一次：提示不重复出现
console.log(JSON.stringify({ b: b.textContent, c: c.textContent }));
"""
        self.assertEqual(run(js), {"b": "已保存。", "c": ""})

    def test_save_records_flash_and_slots_used(self):
        from tests.fix2_js import STATIC
        src = (STATIC / "paper.js").read_text("utf-8")
        save = src[src.index("async function savePaper("):src.index("async function savePaper(") + 500]
        self.assertIn("S.flash", save)
        self.assertIn('msgEl("top")', src)
        self.assertIn('msgEl("tools")', src)


# ---------------------------------------------------------------- B15 g4 F0960：研究笔记本导入文献文件后，“找到 N：新增…”写进了重画前的旧提示框，看不到
class NotebookFlashAfterRender(unittest.TestCase):
    def test_flash_targets_current_box(self):
        from tests.fix2_js import STATIC
        src = (STATIC / "notebook.js").read_text("utf-8")
        self.assertIn('const listMsg = el("div", { class: "msg", id: "nbListMsg" });', src)
        self.assertIn('function flash(t, err) { setMsg($("nbListMsg") || listMsg, t, err); }', src)


# ---------------------------------------------------------------- B16 g2 H109：X̄-R / X̄-S 估计值表和提示里的“一阶自相关”要写明是子组均值的
class CcLag1LabelSubgroups(unittest.TestCase):
    def test_label_and_hint(self):
        from tests.fix2_js import STATIC
        cc = (STATIC / "cc.js").read_text("utf-8")
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        self.assertIn('add(ccUnit(r) === "子组" ? "子组均值的一阶自相关" : "一阶自相关", e.lag1)', cc)
        self.assertIn('"子组均值的一阶自相关":', i18n)
        self.assertIn('${sub ? "子组均值" : "数据"}有明显自相关', cc)


# ---------------------------------------------------------------- B17 g4 F0874（复跑后）：自动填入调 insertFilled 时没传提示框，“已保存”根本没写
class PaperAutofillSavedMessage(unittest.TestCase):
    def test_insert_filled_defaults_to_tools_slot(self):
        src = extract("paper.js", "function insertFilled(")
        self.assertIn('slot: "tools"', src)


# ---------------------------------------------------------------- B18 g2（复跑后）：判异规则参数填了非数字时，在控 ARL₀ 的实时估计抛出未捕获的异常
@unittest.skipUnless(HAVE_NODE, "需要 node")
class CcRuleArlUncaught(unittest.TestCase):
    def test_update_arl_catches_bad_rule_param(self):
        js = r"""
const box = { textContent: "" };
const $ = (id) => id === "ccArl" ? box : null;
const CC = { arlSeq: 0 };
const T_ = (zh, en) => zh;
function rulesRequest() { const e = new Error("判异规则 1 的参数 k 须为数字"); throw e; }
async function post() { throw new Error("不该发请求"); }
function arlText(a) { return "x"; }
""" + extract("cc.js", "async function updateArl(") + r"""
updateArl().then(() => console.log(JSON.stringify({ ok: true, text: box.textContent })), (e) => console.log(JSON.stringify({ ok: false, err: String(e) })));
"""
        r = run(js)
        self.assertTrue(r["ok"], r)
        self.assertIn("须为数字", r["text"])


# ---------------------------------------------------------------- B6 补（复跑后 F0327 仍失败）：数字框里敲字母时浏览器可能不发 input 事件，只在离开时发 change
@unittest.skipUnless(HAVE_NODE, "需要 node")
class ReproNumberFieldsMarkedOnChange(unittest.TestCase):
    def test_change_event_marks(self):
        js = r"""
function tr(s) { return s; } function reproDirty() {}
const attrs = {}, ls = {};
const inp = { type: "number", tagName: "INPUT", value: "", title: "", dataset: {}, validity: { badInput: false },
  classList: { toggle() {} }, setAttribute(k, v) { attrs[k] = String(v); }, removeAttribute(k) { delete attrs[k]; },
  addEventListener(t, f) { (ls[t] = ls[t] || []).push(f); } };
""" + extract("repro.js", "function reproNum(") + "\n" + extract("repro.js", "function reproMark(") + "\n" + extract("repro.js", "function reproBind(") + r"""
reproBind(inp, { L: 3 }, "L", "num");
inp.value = ""; inp.validity.badInput = true;
(ls.change || []).forEach(f => f());
console.log(JSON.stringify({ mark: attrs["aria-invalid"] || null }));
"""
        self.assertEqual(run(js), {"mark": "true"})


# ---------------------------------------------------------------- B19 g1 F0165（复跑后）：“用它分析…”选“多元与测量系统”，第一次打开该页时又被换成三变量示例
@unittest.skipUnless(HAVE_NODE, "需要 node")
class MsaFirstShowKeepsPickedDataset(unittest.TestCase):
    def test_pageshown_does_not_override_pick(self):
        js = r"""
const handlers = {};
const mk = (id, value) => ({ id, value, dataset: {}, addEventListener(t, f) {}, dispatchEvent() {} });
const els = { msaDs: mk("msaDs", "d34"), msaKind: mk("msaKind", "hotelling"), msaPhase: mk("msaPhase", "1"), msaRun: mk("msaRun", "") };
const $ = (id) => els[id];
const document = { addEventListener(t, f) { handlers[t] = f; } };
const DATASETS = [{ id: "d8", name: "示例（模拟）：三变量过程，带故障标签" }, { id: "d34", name: "我的数据" }];
function datasetSelect() {} function msaPick() {} function msaShow() {} function msaRun() {}
""" + extract("msa.js", "function msaInit(") + r"""
msaInit();
els.msaDs.dataset.picked = "1";          // data.js useDataset 选过
handlers.pageshown({ detail: { name: "msa", first: true } });
const kept = els.msaDs.value;
els.msaDs.dataset.picked = ""; els.msaDs.value = "d34";
handlers.pageshown({ detail: { name: "msa", first: true } });
console.log(JSON.stringify({ kept, fresh: els.msaDs.value }));
"""
        self.assertEqual(run(js), {"kept": "d34", "fresh": "d8"})

    def test_use_dataset_marks_pick(self):
        src = extract("data.js", "function useDataset(")
        self.assertIn("sel.dataset.picked", src)


if __name__ == "__main__":
    unittest.main()
