"""g1-01：本机 AI 服务（不要密钥）“问 AI”能发；g1-24：AI 确认删除数据集后，页面不再请求已删的数据集。"""
import json
import unittest

from tests.fix2_js import HAVE_NODE, STATIC, extract, run


@unittest.skipUnless(HAVE_NODE, "需要 node")
class DockReady(unittest.TestCase):
    def _why(self, st, lang="zh"):
        js = f"const LANG = {json.dumps(lang)}; const tr = (s) => s;\n" + extract("aidock.js", "function dockNotReady(") + f"""
console.log(JSON.stringify(dockNotReady({json.dumps(st, ensure_ascii=False)})));
"""
        return run(js)

    def test_local_service_without_key_can_send(self):
        st = {"provider": "lmstudio", "has_key": False, "key_required": False, "ready": True, "missing": []}
        self.assertEqual(self._why(st), "")

    def test_missing_items_listed(self):
        st = {"has_key": False, "key_required": True, "ready": False, "missing": ["API 密钥", "模型名"]}
        self.assertEqual(self._why(st), "请先在“AI 助手”页填写：API 密钥、模型名。")
        self.assertIn("API key, model name", self._why(st, "en"))

    def test_old_status_without_ready(self):
        self.assertEqual(self._why({"has_key": False, "key_required": False}), "")
        self.assertTrue(self._why({"has_key": False, "key_required": True}))

    def test_dock_send_uses_it(self):
        src = (STATIC / "aidock.js").read_text("utf-8")
        body = extract("aidock.js", "async function dockSend(")
        self.assertIn("dockNotReady(", body)
        self.assertNotIn("!AI_STATUS.has_key", src)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class DeletedPreview(unittest.TestCase):
    def test_no_request_for_deleted_dataset(self):
        js = r"""
const posted = [];
let DATASETS = [{ id: "d2" }]; let previewId = "d1"; let LANG = "zh";
const I18N_DICT = {};
const handlers = {};
const document = { addEventListener(t, f) { handlers[t] = f; }, createElementNS: () => ({ setAttribute() {}, append() {} }) };
const scroll = { classList: { contains: () => true }, previousElementSibling: null, parentNode: null };
const $ = (id) => (id === "dsPreview" ? { lastElementChild: scroll, querySelector: () => null } : null);
const el = () => ({ append() {}, classList: { add() {} } });
const post = async (u, b) => { posted.push(u); return {}; };
async function preview(id) { return null; }
""" + (STATIC / "datapreview.js").read_text("utf-8") + r"""
(async () => {
  await DPX.enhance("d1");
  console.log(JSON.stringify(posted));
})();
"""
        self.assertEqual(run(js), [])

    def test_data_page_clears_preview_when_dataset_gone(self):
        src = (STATIC / "data.js").read_text("utf-8")
        self.assertIn("if (previewId && !list.some(d => d.id === previewId))", src)


if __name__ == "__main__":
    unittest.main()
