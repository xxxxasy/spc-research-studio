"""阶段 6：我的偏好、流程图模板、各页说明、AI 测试连接、模块引导、中英文。"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from spc_lab.studio import assistant as A
from spc_lab.studio import diagram as D
from spc_lab.studio import profile as P
from spc_lab.studio import server
from spc_lab.studio.api import InputError

STATIC = Path(server.__file__).resolve().parent / "static"
HAVE_NODE = bool(shutil.which("node"))


class ProfileBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": os.path.join(self.tmp.name, "home")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class ProfileCrudTests(ProfileBase):
    def test_empty_profile(self):
        v = P.get_api({})
        self.assertFalse(v["exists"])
        self.assertFalse(v["profile"]["recording"])      # 默认不记
        for s in P.SECTIONS:
            self.assertEqual(v["profile"][s], [])
        self.assertEqual(v["next_pages"], {})
        self.assertIsInstance(v["custom_stats_available"], list)

    def test_save_get_edit_delete(self):
        P.save_api({"section": "params", "values": {"target_arl0_uni": 500, "tolerance": 2}})
        v = P.save_api({"section": "params", "values": {"target_arl0_uni": 400}})     # 同一键只留一条
        params = {it["key"]: it for it in v["profile"]["params"]}
        self.assertEqual(params["target_arl0_uni"]["value"], 400)
        self.assertEqual(params["tolerance"]["value"], 2)
        self.assertEqual(params["tolerance"]["source"], "我填写的")
        f = P.profile_file()
        self.assertTrue(f.exists())
        self.assertFalse(f.with_name(f.name + ".tmp").exists())
        if os.name == "posix":
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)

        v = P.save_api({"section": "scenarios", "item": {"title": "AR(1) 均值偏移", "note": "φ=0.5",
                                                         "settings": {"process": {"model": "ar1", "phi": 0.5}}}})
        sc = v["profile"]["scenarios"][0]
        v = P.save_api({"section": "scenarios", "id": sc["id"], "item": {"title": "改名", "note": ""}})
        self.assertEqual(len(v["profile"]["scenarios"]), 1)
        self.assertEqual(v["profile"]["scenarios"][0]["title"], "改名")
        self.assertEqual(v["profile"]["scenarios"][0]["id"], sc["id"])

        v = P.save_api({"section": "style", "item": {"kind": "term", "from": "失控信号", "to": "报警"}})
        v = P.save_api({"section": "style", "item": {"kind": "note", "text": "先结论后依据"}})
        self.assertEqual([it["kind"] for it in v["profile"]["style"]], ["term", "note"])
        v = P.save_api({"section": "edits", "auto": True, "item": {"original": "过程受控", "edited": "未见异常", "context": "cc"}})
        self.assertEqual(v["profile"]["edits"][0]["source"], "自动记录的")
        v = P.save_api({"section": "custom_stats", "item": {"method_id": "custom_0123456789", "name": "我的统计量"}})
        with self.assertRaises(InputError):
            P.save_api({"section": "custom_stats", "item": {"method_id": "custom_0123456789"}})
        with self.assertRaises(InputError):
            P.save_api({"section": "custom_stats", "item": {"method_id": "../evil"}})

        tid = v["profile"]["style"][0]["id"]
        v = P.delete_item_api({"section": "style", "id": tid})
        self.assertEqual(len(v["profile"]["style"]), 1)
        with self.assertRaises(InputError):
            P.delete_item_api({"section": "style", "id": tid})
        with self.assertRaises(InputError):
            P.save_api({"section": "style", "id": "i0000000000", "item": {"kind": "note", "text": "x"}})

    def test_bad_input_rejected(self):
        bad = [{"section": "nope", "item": {}},
               {"section": "params", "values": {"target_arl0_uni": -5}},
               {"section": "params", "values": {"what": 1}},
               {"section": "params", "values": {"shift_grid": {"start": 3, "stop": 1, "step": 0.5}}},
               {"section": "params", "values": {"shift_grid": {"start": 0, "stop": 10, "step": 0.01}}},
               {"section": "params", "values": {"seed_habit": {"mode": "sometimes"}}},
               {"section": "scenarios", "item": {"title": ""}},
               {"section": "style", "item": {"kind": "term", "from": "a"}},
               {"section": "edits", "item": {"original": "a"}}]
        for req in bad:
            with self.assertRaises(InputError, msg=req):
                P.save_api(req)
        self.assertFalse(P.profile_file().exists())

    def test_clear_needs_confirm(self):
        P.save_api({"section": "style", "item": {"kind": "note", "text": "x"}})
        P.save_api({"recording": False})
        with self.assertRaises(InputError):
            P.clear_api({})
        v = P.clear_api({"confirm": True, "section": "style"})
        self.assertEqual(v["profile"]["style"], [])
        v = P.clear_api({"confirm": True})
        self.assertFalse(P.profile_file().exists())
        self.assertFalse(v["profile"]["recording"])
        P.save_api({"recording": True})
        self.assertFalse(P.clear_api({"confirm": True})["profile"]["recording"])   # 全部清空：开关回到默认，重新读也一样
        self.assertFalse(P.get_api({})["profile"]["recording"])

    def test_export_import(self):
        P.save_api({"section": "params", "values": {"target_arl0_multi": 250}})
        P.save_api({"section": "edits", "item": {"original": "a", "edited": "b"}})
        P.save_api({"recording": True})
        P.record_visit_api({"visits": ["sim", "sweep"]})
        ex = P.export_api({})
        self.assertNotIn("record_pages", ex["profile"])      # 导出文件的格式不变
        self.assertEqual(ex["filename"], "spc-research-profile.json")
        self.assertEqual(json.loads(ex["text"])["kind"], "spc-lab-research-profile")
        P.clear_api({"confirm": True})
        r = P.import_api({"text": ex["text"]})
        self.assertEqual(r["imported"]["params"], 1)
        self.assertEqual(r["profile"]["sequences"][0]["count"], 1)
        r = P.import_api({"profile": ex["profile"], "mode": "merge"})      # 合并：次数相加，参数不重复
        self.assertEqual(len(r["profile"]["params"]), 1)
        self.assertEqual(r["profile"]["sequences"][0]["count"], 2)
        self.assertEqual(len(r["profile"]["edits"]), 2)
        for bad in ({"text": "not json"}, {"profile": []}, {"profile": {"x": 1}}, {"profile": ex["profile"], "mode": "zz"},
                    {"text": "x" * (P.MAX_IMPORT_BYTES + 10)}):
            with self.assertRaises(InputError):
                P.import_api(bad)

    def test_import_sanitizes(self):
        data = {"recording": True, "params": [{"key": "tolerance", "value": 1}, {"key": "evil", "value": 1}, "junk"],
                "edits": [{"original": "o", "edited": "e", "source": "something else", "extra": "drop"}],
                "sequences": [{"from": "sim", "to": "sim", "count": 3}, {"from": "a b", "to": "x", "count": 1}]}
        p = P.import_api({"profile": data})["profile"]
        self.assertEqual([it["key"] for it in p["params"]], ["tolerance"])
        self.assertEqual(p["edits"][0]["source"], "我填写的")
        self.assertNotIn("extra", p["edits"][0])
        self.assertEqual(p["sequences"], [])

    def test_corrupt_file_reads_as_empty(self):
        f = P.profile_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("{broken", "utf-8")
        self.assertEqual(P.get_api({})["profile"]["params"], [])


class RecordingDefaultTests(ProfileBase):
    """页面顺序默认不记；旧文件里的 "recording": true 不算用户的选择，但以前记下的次数不丢。"""
    OLD = {"version": 1, "recording": True, "updated": "2026-12-20 10:00:00",
           "params": [{"id": "i0000000001", "source": "我填写的", "updated": "2026-12-20 10:00:00", "key": "tolerance", "value": 2}],
           "scenarios": [], "custom_stats": [], "edits": [],
           "style": [{"id": "i0000000002", "source": "我填写的", "updated": "2026-12-20 10:00:00", "kind": "note", "text": "先结论"}],
           "sequences": [{"id": "i0000000003", "source": "自动记录的", "updated": "2026-12-20 10:00:00", "from": "data", "to": "cc", "count": 17}]}

    def setUp(self):
        super().setUp()
        self.file = P.profile_file()
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(self.OLD, ensure_ascii=False), "utf-8")

    def counts(self):
        return [(it["from"], it["to"], it["count"]) for it in P.get_api({})["profile"]["sequences"]]

    def test_old_file_reads_as_off_and_is_not_rewritten(self):
        before = self.file.read_bytes()
        self.assertFalse(P.get_api({})["profile"]["recording"])
        self.assertFalse(P.defaults_api({"page": "sweep"})["recording"])
        r = P.record_visit_api({"visits": ["sim", "sweep", "cmp"]})
        self.assertEqual((r["recorded"], r["recording"]), (0, False))
        P.export_api({})
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.counts(), [("data", "cc", 17)])

    def test_saving_something_else_keeps_counts(self):
        v = P.save_api({"section": "params", "values": {"target_arl0_uni": 500}})
        self.assertFalse(v["profile"]["recording"])
        self.assertEqual(self.counts(), [("data", "cc", 17)])
        saved = json.loads(self.file.read_text("utf-8"))
        self.assertEqual(saved["sequences"], self.OLD["sequences"])
        self.assertEqual(saved["style"], self.OLD["style"])
        self.assertEqual({it["key"] for it in saved["params"]}, {"tolerance", "target_arl0_uni"})
        self.assertNotIn("record_pages", saved)       # 没点过开关就不替用户记下选择

    def test_user_choice_survives_reload(self):
        self.assertTrue(P.save_api({"recording": True})["profile"]["recording"])
        self.assertTrue(P.get_api({})["profile"]["recording"])
        P.save_api({"section": "params", "values": {"tolerance": 3}})
        self.assertTrue(P.get_api({})["profile"]["recording"])
        self.assertEqual(P.record_visit_api({"visits": ["data", "cc"]})["recorded"], 1)
        self.assertEqual(self.counts(), [("data", "cc", 18)])      # 接着以前的次数记
        P.save_api({"recording": False})
        self.assertFalse(P.get_api({})["profile"]["recording"])
        self.assertEqual(self.counts(), [("data", "cc", 18)])

    def test_importing_old_export_keeps_the_switch(self):
        old = {**self.OLD, "kind": "spc-lab-research-profile", "exported": "2026-12-20 10:00:00"}
        for mode in ("replace", "merge"):
            r = P.import_api({"text": json.dumps(old), "mode": mode})
            self.assertEqual(r["imported"]["sequences"], 1)
            self.assertFalse(P.get_api({})["profile"]["recording"])
        P.save_api({"recording": True})
        P.import_api({"profile": {**old, "recording": False}})
        self.assertTrue(P.get_api({})["profile"]["recording"])


class ProfileVisitTests(ProfileBase):
    def setUp(self):
        super().setUp()
        P.save_api({"recording": True})

    def test_top_next_pages(self):
        seq = ["sim", "sweep", "cmp", "sim", "sweep", "report", "sim", "sweep", "sim", "cmp", "sim", "data"]
        r = P.record_visit_api({"visits": seq})
        self.assertEqual(r["recorded"], len(seq) - 1)
        top = r["next_pages"]["sim"]
        self.assertLessEqual(len(top), P.TOP_NEXT)
        self.assertEqual(top[0], {"page": "sweep", "count": 3})
        self.assertEqual([x["page"] for x in top], ["sweep", "cmp", "data"])
        self.assertEqual(P.get_api({})["profile"]["sequences"][0]["source"], "自动记录的")
        # 第二批：网页把上一批最后一页放在开头
        r = P.record_visit_api({"visits": ["data", "sim", "sim", {"page": "sweep"}, "BAD PAGE", "x/y"]})
        self.assertEqual(r["recorded"], 2)
        self.assertEqual(r["next_pages"]["sim"][0]["count"], 4)

    def test_recording_toggle(self):
        P.save_api({"recording": False})
        r = P.record_visit_api({"visits": ["sim", "sweep", "cmp"]})
        self.assertEqual(r["recorded"], 0)
        self.assertFalse(r["recording"])
        self.assertEqual(P.get_api({})["profile"]["sequences"], [])
        self.assertFalse(P.defaults_api({"page": "sweep"})["recording"])
        P.save_api({"recording": True})
        self.assertEqual(P.record_visit_api({"visits": ["sim", "sweep"]})["recorded"], 1)
        with self.assertRaises(InputError):
            P.record_visit_api({"visits": "sim"})

    def test_transition_cap(self):
        pages = [f"p{i}" for i in range(P.MAX_TRANSITIONS + 30)]
        for i in range(0, len(pages), 150):
            P.record_visit_api({"visits": pages[max(0, i - 1):i + 150]})
        self.assertLessEqual(len(P.get_api({})["profile"]["sequences"]), P.MAX_TRANSITIONS)


class ProfileDefaultsTests(ProfileBase):
    def test_no_defaults(self):
        d = P.defaults_for("sweep")
        self.assertFalse(d["has_defaults"])
        self.assertEqual(d["fields"], {})
        self.assertIsNone(d["target"])

    def test_defaults_for_pages(self):
        P.save_api({"section": "params", "values": {
            "target_arl0_uni": 500, "target_arl0_multi": 250, "tolerance": 2,
            "shift_grid": {"start": 0, "stop": 2, "step": 0.5}, "replications": 2000,
            "seed_habit": {"mode": "fixed", "seed": 7}}})
        d = P.defaults_for("sweep")
        self.assertEqual(d["fields"], {"swTol": 2, "swStart": 0, "swStop": 2, "swStep": 0.5, "swPrecision": "std"})
        self.assertEqual(d["target"], {"uni": 500, "multi": 250, "ids": ["swTarget"]})
        s = P.defaults_for("sim")
        self.assertEqual(s["fields"]["deltas"], "0.5, 1, 1.5, 2")
        self.assertEqual(s["fields"]["seed"], 7)
        self.assertEqual(s["target"]["ids"], ["target"])
        self.assertEqual(P.defaults_for("cmp")["fields"]["cmpDeltas"], "0.5, 1, 1.5, 2")
        self.assertEqual(P.defaults_for("opt")["fields"], {"optArl0": 500, "optSeed": 7})
        self.assertFalse(P.defaults_for("data")["has_defaults"])
        self.assertEqual(P.defaults_api({"page": "sweep"})["fields"]["swTol"], 2)
        with self.assertRaises(InputError):
            P.defaults_api({"page": "../x"})
        P.save_api({"section": "params", "values": {"seed_habit": {"mode": "random"}}})
        self.assertNotIn("seed", P.defaults_for("sim")["fields"])


class ProfileCapTests(ProfileBase):
    def test_edits_capped_fifo(self):
        for i in range(P.MAX_EDITS + 5):
            P.save_api({"section": "edits", "item": {"original": f"o{i}", "edited": f"e{i}"}})
        edits = P.get_api({})["profile"]["edits"]
        self.assertEqual(len(edits), P.MAX_EDITS)
        self.assertEqual(edits[0]["original"], "o5")
        self.assertEqual(edits[-1]["original"], f"o{P.MAX_EDITS + 4}")

    def test_text_truncated_and_file_cap(self):
        v = P.save_api({"section": "style", "item": {"kind": "note", "text": "字" * 5000}})
        self.assertEqual(len(v["profile"]["style"][0]["text"]), P.MAX_TEXT)
        with mock.patch.object(P, "MAX_FILE_BYTES", 2000):
            with self.assertRaises(InputError):
                P.save_api({"section": "style", "item": {"kind": "note", "text": "字" * 1500}})
        self.assertEqual(len(P.get_api({})["profile"]["style"]), 1)     # 超限时不写入
        with self.assertRaises(InputError):
            P.save_api({"section": "scenarios", "item": {"title": "t", "settings": {"x": "y" * (P.MAX_SETTINGS_CHARS + 1)}}})


class ProfileServerTests(ProfileBase):
    """把偏好接口临时并进 server.ROUTES，走一遍真正的 HTTP（含 sendBeacon 用的 JSON 请求）。"""

    def setUp(self):
        super().setUp()
        self.routes = mock.patch.dict(server.ROUTES, {**P.ROUTES, **A.EXTRA_ROUTES})
        self.routes.start()
        self.big = mock.patch.dict(server.BIG_BODY, P.BIG_BODY)
        self.big.start()
        self.httpd = server.make_server(0)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.routes.stop()
        self.big.stop()
        super().tearDown()

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())

    def test_routes_over_http(self):
        self.assertEqual(set(P.ROUTES), {f"/api/profile/{n}" for n in
                                         ("get", "save", "delete_item", "clear", "record_visit", "export", "import", "defaults")})
        self.post("/api/profile/save", {"section": "params", "values": {"tolerance": 3}})
        self.assertEqual(self.post("/api/profile/defaults", {"page": "sweep"})["fields"]["swTol"], 3)
        self.assertEqual(self.post("/api/profile/record_visit", {"visits": ["sim", "sweep"]})["recorded"], 0)
        self.assertTrue(self.post("/api/profile/save", {"recording": True})["profile"]["recording"])
        self.assertEqual(self.post("/api/profile/record_visit", {"visits": ["sim", "sweep"]})["recorded"], 1)
        big = {"profile": {"edits": [{"original": "o" * 1900, "edited": "e" * 1900} for _ in range(20)]}}
        r = self.post("/api/profile/import", big)       # 超过默认 64 KB 的请求体
        self.assertEqual(r["imported"]["edits"], 20)
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": ""}):
            A.SETTINGS.__init__()
            self.assertEqual(self.post("/api/ai/test", {})["status"], "not_configured")


class DiagramTemplateTests(unittest.TestCase):
    NEW = {"method_route", "sim_study", "empirical", "paper_structure", "causal_diag", "chart_design", "phase12", "lit_review"}

    def test_templates_added_and_render(self):
        keys = [t["key"] for t in D.TEMPLATES]
        self.assertTrue(self.NEW <= set(keys))
        self.assertGreaterEqual(len(keys), 14)
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys[0], "roadmap")
        self.assertEqual(keys[-1], "blank")
        for t in D.templates_api()["templates"]:
            self.assertTrue(t.get("hint"), t["key"])
            for field in ("text", "text_en"):
                L = D.diagram_api({"text": t[field]})
                self.assertGreater(len(L["nodes"]), 3, (t["key"], field))
                self.assertFalse(L["warnings"], (t["key"], field))
            if t["key"] in self.NEW:
                self.assertNotEqual(t["text"], t["text_en"])

    def test_hint_shown_in_page_script(self):
        js = (STATIC / "diagram.js").read_text("utf-8")
        self.assertIn("diagTplHint", js)
        self.assertIn("适合画：", js)


class FakeTransport:
    def __init__(self, reply=None, exc=None):
        self.reply, self.exc, self.calls = reply, exc, []

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, body, timeout))
        if self.exc:
            raise self.exc
        return self.reply


class AiTestConnectionTests(unittest.TestCase):
    KEY = "sk-test-0123456789abcdefABCDEF"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        self.orig = A._transport

    def tearDown(self):
        A._transport = self.orig
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()

    def test_not_configured(self):
        fake = FakeTransport({})
        A._transport = fake
        r = A.test_connection({})
        self.assertEqual(r["status"], "not_configured")
        self.assertIn("API 密钥", r["message"])
        A.configure({"provider": "anthropic", "api_key": self.KEY})
        r = A.test_connection({})
        self.assertEqual(r["status"], "not_configured")
        self.assertIn("模型名", r["message"])
        self.assertEqual(fake.calls, [])

    def test_ok_anthropic(self):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": self.KEY})
        fake = FakeTransport({"content": [{"type": "text", "text": "pong"}], "stop_reason": "max_tokens"})
        A._transport = fake
        r = A.test_connection({})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["provider"], "anthropic")
        self.assertIsInstance(r["latency_ms"], int)
        self.assertIn("已连接", r["message"])
        url, headers, body, timeout = fake.calls[0]
        self.assertTrue(url.endswith("/v1/messages"))
        self.assertEqual(body["model"], "test-model")
        self.assertLessEqual(body["max_tokens"], 16)
        self.assertLessEqual(timeout, 30)
        self.assertNotIn(self.KEY, json.dumps(r))

    def test_ok_openai_and_bad_shape(self):
        A.configure({"provider": "openai", "model": "test-model", "api_key": self.KEY})
        A._transport = FakeTransport({"choices": [{"message": {"content": "OK"}}]})
        self.assertEqual(A.test_connection({})["status"], "ok")
        A._transport = FakeTransport({"unexpected": True})
        r = A.test_connection({})
        self.assertEqual(r["status"], "error")
        self.assertIn("格式不对", r["message"])

    def test_http_error(self):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": self.KEY})
        A._transport = FakeTransport(exc=A._http_error(401, {"error": {"message": f"bad key {self.KEY}"}}))
        r = A.test_connection({})
        self.assertEqual(r["status"], "error")
        self.assertIn("401", r["message"])
        self.assertIn("密钥无效", r["message"])
        self.assertNotIn(self.KEY, json.dumps(r, ensure_ascii=False))
        A._transport = FakeTransport(exc=A.AssistantError("连不上 AI 服务（timed out）。请检查网络和接口地址。"))
        self.assertIn("连不上", A.test_connection({})["message"])

    def test_route_name(self):
        self.assertIs(A.EXTRA_ROUTES["/api/ai/test"], A.test_connection)


def node_eval(path, expr):
    script = ("const m=require(process.argv[1]);"
              f"process.stdout.write(JSON.stringify({expr}));")
    out = subprocess.run(["node", "-e", script, str(path)], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


RENDER_JS = r"""
const fs = require('fs'), vm = require('vm'), S = process.argv[1];
class N {
  constructor(t) { this.tagName = String(t).toUpperCase(); this.kids = []; this.attrs = {}; this.parent = null; this.style = {}; this.dataset = {}; this._v = ''; this.checked = false; const me = this;
    this.classList = { toggle(c, on) { const s = new Set((me.className || '').split(' ').filter(Boolean)); on ? s.add(c) : s.delete(c); me.className = [...s].join(' '); }, contains: c => (me.className || '').split(' ').includes(c) }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); else if (k === 'class') this.className = String(v); else if (k === 'value') this._v = String(v); else if (k === 'type') this.type = String(v); }
  get value() { return this._v; } set value(v) { this._v = String(v); }
  append(...a) { a.forEach(x => { if (x instanceof N) { if (x.parent) x.parent.kids = x.parent.kids.filter(k => k !== x); x.parent = this; } this.kids.push(x); }); }
  before(x) { if (x.parent) x.parent.kids = x.parent.kids.filter(k => k !== x); x.parent = this.parent; this.parent.kids.splice(this.parent.kids.indexOf(this), 0, x); }
  set innerHTML(v) { this.kids = []; } set textContent(v) { this.kids = [String(v)]; } get textContent() { return this.kids.map(k => k instanceof N ? k.textContent : String(k)).join(''); }
  all() { return this.kids.flatMap(k => k instanceof N ? [k, ...k.all()] : []); }
  querySelectorAll() { return this.all().filter(n => ['INPUT', 'SELECT', 'TEXTAREA'].includes(n.tagName)); }
  querySelector(q) { return this.all().find(n => n.classList.contains(q.slice(1))) || null; }
  closest(q) { let n = this; while (n) { if ('#' + n.id === q) return n; n = n.parent; } return null; }
  focus() {}
}
const root = new N('body'); ['profileBox', 'lockHost', 'profileMore'].forEach(i => { const d = new N('div'); d.setAttribute('id', i); root.append(d); });
const calls = [], P = { recording: false, params: [{ id: 'i0000000001', key: 'target_arl0_uni', value: 300, source: '我填写的' }], scenarios: [], custom_stats: [], style: [], edits: [], sequences: [{ id: 'i0000000003', from: 'data', to: 'cc', count: 17, source: '自动记录的' }] };
const view = () => ({ profile: JSON.parse(JSON.stringify(P)), next_pages: {}, custom_stats_available: [], file: '/x/profile.json' });
const c = vm.createContext({ console, module: undefined, LANG: 'zh', document: { createTextNode: t => String(t) }, $: id => root.all().find(n => n.id === id) || null,
  el: (t, a = {}, ...k) => { const e = new N(t); for (const x in a) e.setAttribute(x, a[x]); k.forEach(x => x !== undefined && e.append(x)); return e; },
  post: async (u, b) => { calls.push([u, JSON.parse(JSON.stringify(b))]); if (u.endsWith('delete_item')) P.params = P.params.filter(x => x.id !== b.id); if (b.values) P.params = P.params.concat(Object.keys(b.values).map(key => ({ id: 'i0000000009', key, value: b.values[key] }))); return view(); } });
c.document.addEventListener = undefined; const src = fs.readFileSync(S + '/profile.js', 'utf8').replace(/if \(typeof document !== "undefined" && typeof module === "undefined"\) \{/, 'if (false) {');
vm.runInContext(src + ';globalThis.T = { PF, pfSetView, pfSaveParams };', c);
const $ = c.$, T = c.T, secs = h => $(h).all().map(n => n.id).filter(i => /^pfSec-/.test(i || '')), press = (sec, t) => $(sec).all().find(n => n.tagName === 'BUTTON' && n.textContent === t).onclick();
(async () => {
  T.pfSetView(view());
  const out = { first: secs('profileBox'), more: secs('profileMore'), open: $('pfMore').open, rec: $('pfRecording').checked, uni: $('pfUni').value, seedHidden: $('pfSeedBox').classList.contains('hidden') };
  $('pfMore').open = true;
  $('pfTermFrom').value = '没存的术语'; $('pfStyleNote').value = '先结论'; press('pfSec-style', '加入风格说明'); await new Promise(r => setTimeout(r, 5));
  out.draft = [$('pfTermFrom').value, $('pfStyleNote').value]; out.openKept = $('pfMore').open;
  $('pfUni').value = ''; $('pfTol').value = '2'; await T.pfSaveParams();
  const m = $('pfMsg'); out.msg = [m.textContent, m.parent.id]; out.calls = calls;
  console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FrontendStageSixTests(unittest.TestCase):
    PAGES = ["opt", "forecast", "msa", "alarm", "sweep", "causal", "method", "cmp", "analysis", "cc"]

    def test_node_check(self):
        for name in ("profile.js", "explainers.js", "help.js", "i18n.js", "diagram.js"):
            out = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, name + out.stderr)

    def test_explainers_cover_pages(self):
        ex = node_eval(STATIC / "explainers.js", "m.EXPLAINERS")
        self.assertTrue(set(self.PAGES) <= set(ex))
        all_js = "".join(f.read_text("utf-8") for f in STATIC.glob("*.js")) + (STATIC / "index.html").read_text("utf-8")
        for page in self.PAGES:
            cfg = ex[page]
            self.assertEqual(len(cfg["zh"]), 3, page)
            self.assertEqual(len(cfg["en"]), 3, page)
            self.assertTrue(cfg["zh"][0].startswith("这是做什么的"), page)
            self.assertTrue(cfg["en"][0].startswith("What it does"), page)
            for exm in cfg.get("examples", []):
                self.assertTrue(exm["zh"] and exm["en"])
                self.assertEqual(exm["steps"][-1][0], "click", page)
                for kind, el_id, *_ in exm["steps"]:
                    self.assertIn(kind, ("set", "ds", "multi", "click"))
                    self.assertTrue(f'id="{el_id}"' in all_js or f'"{el_id}"' in all_js, (page, el_id))
        self.assertGreaterEqual(len(ex["opt"]["examples"]), 2)     # 统计设计和经济设计各一个
        at = node_eval(STATIC / "explainers.js", "m.AITEST_TEXT")
        self.assertEqual(at["ok"][0], "已连接")
        self.assertEqual(at["not_configured"][0], "未配置")
        js = (STATIC / "explainers.js").read_text("utf-8")
        self.assertIn("/api/ai/test", js)
        self.assertIn(".dockhead", js)
        self.assertNotIn("#tab-ai .pagehead", js)      # 页里已有“测试连接”，页头不再放第二个同名按钮

    def test_module_guides(self):
        g = node_eval(STATIC / "help.js", "m.MODULE_GUIDES")
        mods = {"data", "method", "sim", "empirical", "export"}
        for lang in ("zh", "en"):
            self.assertEqual(set(g[lang]), mods)
            for mid, guide in g[lang].items():
                self.assertTrue(3 <= len(guide["steps"]) <= 5, (lang, mid))
                self.assertEqual(len(guide["steps"]), len(g["zh"][mid]["steps"]))
        js = (STATIC / "help.js").read_text("utf-8")
        for needle in ("spc-guide-seen", "spc-guide-off", "不再提示", "guideHelpCard", "pageshown"):
            self.assertIn(needle, js)

    def test_profile_js(self):
        js = (STATIC / "profile.js").read_text("utf-8")
        for needle in ("profileBox", "function profileInit", "sendBeacon", "pageshown", "dataset.touched",
                       "/api/profile/record_visit", "/api/profile/defaults", "pfRecording", "confirm("):
            self.assertIn(needle, js)
        py = Path(P.__file__).read_text("utf-8")
        page_js = "".join((STATIC / f).read_text("utf-8") for f in ("sweep.js", "index.html", "opt.js"))
        for fid in ("swTarget", "swTol", "swStart", "swStop", "swStep", "deltas", "cmpDeltas", "cmpTarget", "optArl0", "seed"):
            self.assertTrue(re.search(rf'\b{fid}\b', py), fid)       # defaults_for 用到的元素 id
            self.assertTrue(f'"{fid}"' in page_js, fid)               # 页面里确实有这个元素
        self.assertEqual(node_eval(STATIC / "profile.js", "m.PF_BATCH"), 10)

    def test_preferences_page_layout(self):
        html = (STATIC / "index.html").read_text("utf-8")
        page = html[html.index('id="tab-profile"'):]
        page = page[:page.index("</section>")]
        self.assertIn("<h1>我的偏好</h1>", page)
        at = [page.index(f'id="{i}"') for i in ("profileBox", "lockHost", "profileMore")]
        self.assertEqual(at, sorted(at))              # 参数和写作偏好 → 密码锁 → 更多
        js = (STATIC / "profile.js").read_text("utf-8")
        self.assertIn("pfRenderParams(box); pfRenderStyle(box);", js)
        self.assertIn("pfRenderScenarios(det); pfRenderStats(det); pfRenderEdits(det); pfRenderSequences(det); pfRenderTools(det);", js)
        self.assertNotIn("PagePlates", js)
        plates = (STATIC / "pageplates.js").read_text("utf-8")
        for gone in ("你最常从", "还没有存过参数或场景", "档案"):
            self.assertNotIn(gone, plates)

    def test_render_in_fake_dom(self):
        """在假 DOM 里真的画一遍：第一屏两段、“更多”默认收着；没存的字重画后还在；清空一格再保存会删掉那一条。"""
        out = subprocess.run(["node", "-e", RENDER_JS, str(STATIC)], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr[-1500:])
        r = json.loads(out.stdout)
        self.assertEqual(r["first"], ["pfSec-params", "pfSec-style"])
        self.assertEqual(r["more"], ["pfSec-scenarios", "pfSec-custom_stats", "pfSec-edits", "pfSec-sequences", "pfSec-tools"])
        self.assertEqual((r["open"], r["rec"], r["seedHidden"]), (False, False, True))
        self.assertEqual(r["uni"], "300")
        self.assertEqual(r["draft"], ["没存的术语", ""])
        self.assertTrue(r["openKept"])
        self.assertEqual(r["calls"], [["/api/profile/save", {"section": "style", "item": {"kind": "note", "text": "先结论"}}],
                                      ["/api/profile/save", {"section": "params", "values": {"tolerance": 2}}],
                                      ["/api/profile/delete_item", {"section": "params", "id": "i0000000001"}]])
        self.assertEqual(r["msg"], ["已保存常用参数", "pfSec-params"])

    def test_i18n_round_trip_new_string(self):
        script = r"""
const fs=require('fs'),vm=require('vm');
global.MutationObserver=class{observe(){}};
global.document={addEventListener(){},documentElement:{},getElementById(){return null},dispatchEvent(){},body:null};
global.CustomEvent=class{};global.localStorage={setItem(){},getItem(){return "zh"}};
vm.runInThisContext(fs.readFileSync(process.argv[1],'utf8')+`
const out=[];
for (const text of ["我的偏好", "自动记录的", "文献综述框架"]) {
  const node={nodeType:3,nodeValue:text,parentElement:{closest:()=>null}};
  const body={nodeType:1,matches:()=>false,hasAttribute:()=>false,childNodes:[node]};
  for (const l of ["en","zh","en","zh"]) { LANG=l; i18nNode(body); out.push(node.nodeValue); }
}
console.log(out.join("|"));`);
"""
        out = subprocess.run(["node", "-e", script, str(STATIC / "i18n.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(),
                         "My preferences|我的偏好|My preferences|我的偏好|"
                         "Recorded automatically|自动记录的|Recorded automatically|自动记录的|"
                         "Literature review framework|文献综述框架|Literature review framework|文献综述框架", out.stderr)

    def test_new_template_titles_translated(self):
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        for t in D.TEMPLATES:
            self.assertIn(f'"{t["title"]}"', i18n, t["title"])
            self.assertIn(f'"{t["hint"]}"', i18n, t["hint"])

    def test_no_model_names_in_new_files(self):
        pat = re.compile(r"(claude-[0-9a-z]|gpt-[0-9]|opus|sonnet|haiku|o[13]-mini)", re.I)
        for f in (STATIC / "profile.js", STATIC / "explainers.js", Path(P.__file__)):
            self.assertIsNone(pat.search(f.read_text("utf-8")), f.name)


if __name__ == "__main__":
    unittest.main()
