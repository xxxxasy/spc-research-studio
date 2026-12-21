"""AI 助手的数据安全（全面检查报告第三章“安全与 AI”、附录 E）：
(b) 没有系统钥匙串时，不悄悄把密钥以明文写进 assistant.json：要用户明确同意（allow_plaintext），文件权限 600；
(c) 默认只把摘要统计交给模型，原始数据行要每次提问单独勾选（raw_rows）；网页发送前写明哪些内容会离开电脑；
(d) AI 回复缓存有保留期限，可以一键清除。全部用假的 AI 服务，不联网。"""
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.studio import ai_cache, repro, server
from spc_lab.studio import assistant as A
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

KEY = "sk-test-0123456789abcdef"
STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


class FakeKeyring:
    def __init__(self, fail=False):
        self.store, self.fail = {}, fail

    def get_password(self, s, u):
        return self.store.get((s, u))

    def set_password(self, s, u, pw):
        if self.fail:
            raise RuntimeError("钥匙串锁着")
        self.store[(s, u)] = pw

    def delete_password(self, s, u):
        self.store.pop((s, u), None)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != "SPC_LAB_MULTIUSER"}
        env["SPC_LAB_HOME"] = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        A.SETTINGS.__init__()
        A.CONV.reset()
        STORE.clear()
        self.orig = A._transport

    def tearDown(self):
        A._transport = self.orig
        self.env.stop()
        self.tmp.cleanup()
        A.SETTINGS.__init__()
        A.CONV.reset()

    def file(self):
        return Path(self.tmp.name) / "home" / "assistant.json"


class KeyStorageTests(Base):
    def test_no_keychain_requires_explicit_plaintext_consent(self):
        with mock.patch.object(A, "_keyring", return_value=None):
            self.assertFalse(A.status()["secure_key_store"])
            with self.assertRaises(InputError) as cm:
                A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True})
            msg = str(cm.exception)
            self.assertIn("明文", msg)
            self.assertIn(str(self.file()), msg)
            self.assertIn("允许明文保存", msg)
            self.assertFalse(self.file().exists())            # 什么都没写
            for v in ("yes", 1, "true"):
                with self.assertRaises(InputError):
                    A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True, "allow_plaintext": v})
            st = A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True, "allow_plaintext": True})
            self.assertTrue(st["key_plaintext"])
            self.assertEqual(st["key_store"], "file")
            self.assertNotIn(KEY, json.dumps(st))
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(self.file().stat().st_mode), 0o600)
            self.assertEqual(json.loads(self.file().read_text())["keys"], {"openai": KEY})

    def test_not_remembering_needs_no_consent(self):
        with mock.patch.object(A, "_keyring", return_value=None):
            st = A.configure({"provider": "openai", "model": "m1", "api_key": KEY})
        self.assertEqual(st["key_source"], "entered")
        self.assertFalse(self.file().exists())

    def test_keychain_needs_no_consent_and_keeps_file_clean(self):
        kr = FakeKeyring()
        with mock.patch.object(A, "_keyring", return_value=kr):
            st = A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True})
            self.assertTrue(st["secure_key_store"])
            self.assertFalse(st["key_plaintext"])
        self.assertNotIn(KEY, self.file().read_text())

    def test_failing_keychain_does_not_fall_back_to_plaintext_silently(self):
        kr = FakeKeyring(fail=True)
        with mock.patch.object(A, "_keyring", return_value=kr):
            A.configure({"provider": "openai", "model": "m1", "api_key": KEY, "remember": True})
        self.assertNotIn(KEY, self.file().read_text())
        self.assertEqual(A.SETTINGS.key(), (KEY, "entered"))   # 只在本次运行的内存里

    def test_page_asks_for_consent(self):
        html = (STATIC / "index.html").read_text("utf-8")
        js = (STATIC / "assistant.js").read_text("utf-8")
        self.assertIn('id="aiAllowPlain"', html)
        self.assertIn("allow_plaintext:", js)
        self.assertNotIn("只有你能读）", js)                  # 不再笼统地说“只有你能读”


class RawRowsTests(Base):
    def setUp(self):
        super().setUp()
        rng = np.random.default_rng(1)
        self.ds = STORE.add("测试数据", {"x": rng.normal(size=80), "y": rng.normal(size=80)}, "imported", {})

    def test_preview_has_no_raw_rows_by_default(self):
        ok, out = A.run_tool("preview_dataset", {"dataset": self.ds.id, "limit": 50})
        d = json.loads(out)
        self.assertTrue(ok)
        self.assertEqual(d["rows"], [])
        self.assertIn("没有允许发送原始数据行", d["note"])
        self.assertTrue(d["summary"])
        ok, out = A.run_tool("preview_dataset", {"dataset": self.ds.id, "limit": 500}, raw_rows=True)
        d = json.loads(out)
        self.assertEqual(len(d["rows"]), 50)                   # 允许时最多 50 行
        ok, out = A.run_tool("preview_dataset", {"dataset": self.ds.id})
        self.assertEqual(json.loads(out)["rows"], [])          # 每次单独决定，不会沿用上一次

    def test_long_numeric_lists_are_summarised(self):
        out = A._strip_raw_values({"y": list(range(100)), "tbl": [[1, 2], [3, 4]], "few": [1.0, 2.0], "s": "x"})
        self.assertIn("100 个数值", out["y"])
        self.assertEqual(out["tbl"], [[1, 2], [3, 4]])
        self.assertEqual(out["few"], [1.0, 2.0])

    def test_chat_passes_the_per_request_flag(self):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})
        seen = []
        replies = [{"content": [{"type": "tool_use", "id": "t1", "name": "preview_dataset", "input": {"dataset": self.ds.id}}],
                    "stop_reason": "tool_use"},
                   {"content": [{"type": "text", "text": "好"}], "stop_reason": "end_turn"}] * 2

        def fake(url, headers, body, timeout):
            seen.append(body)
            return replies.pop(0)
        A._transport = fake
        r = A.chat({"message": "看看数据"})
        self.assertFalse(r["raw_rows"])
        self.assertEqual(json.loads(r["steps"][0]["result"])["rows"], [])
        A.CONV.reset()
        r = A.chat({"message": "看看数据", "raw_rows": True})
        self.assertTrue(r["raw_rows"])
        self.assertEqual(len(json.loads(r["steps"][0]["result"])["rows"]), 20)
        sent = json.dumps(seen[1], ensure_ascii=False)
        self.assertIn("没有允许发送原始数据行", sent)            # 模型收到的工具结果里没有原始行

    def test_page_shows_outgoing_data_and_toggle(self):
        html = (STATIC / "index.html").read_text("utf-8")
        js = (STATIC / "assistant.js").read_text("utf-8")
        self.assertIn('id="aiRawRows"', html)
        self.assertNotIn('id="aiRawRows" checked', html)
        self.assertIn('id="aiOutgoing"', html)
        self.assertIn("raw_rows: raw", js)
        self.assertIn('$("aiRawRows").checked = false', js)      # 发送后取消勾选
        self.assertIn("function aiOutgoingRender", js)


class AiCacheTests(Base):
    def _put(self, d: Path, name: str, age_days: float):
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{name}.json"
        f.write_text(json.dumps({"reply": name}))
        t = time.time() - age_days * 86400
        os.utime(f, (t, t))
        return f

    def test_expiry_and_clear(self):
        rd = repro.cache_dir()
        kd = dict(ai_cache.cache_dirs())["knowledge"]
        old_r, new_r = self._put(rd, "a" * 64, 40), self._put(rd, "b" * 64, 1)
        old_k, new_k = self._put(kd, "old", 31), self._put(kd, "new", 2)
        (kd / "keep.txt").write_text("不是缓存")
        ai_cache._LAST_PRUNE["t"] = time.time()                 # 先不让“每小时一次”的自动清理插手
        self.assertIsNone(repro._cache_get("a" * 64))            # 过期的当作没有
        self.assertEqual(repro._cache_get("b" * 64), "b" * 64)
        self.assertEqual(ai_cache.prune(), 2)
        self.assertFalse(old_r.exists() or old_k.exists())
        self.assertTrue(new_r.exists() and new_k.exists())
        st = ai_cache.cache_api({"action": "status"})
        self.assertEqual(st["files"], 2)
        self.assertEqual(st["max_age_days"], 30)
        with self.assertRaises(InputError):
            ai_cache.cache_api({"action": "clear"})
        r = ai_cache.cache_api({"action": "clear", "confirm": True})
        self.assertEqual(r["removed"], 2)
        self.assertEqual(r["files"], 0)
        self.assertTrue((kd / "keep.txt").exists())
        with mock.patch.dict(os.environ, {"SPC_LAB_AI_CACHE_DAYS": "7"}):
            self.assertEqual(ai_cache.max_age_days(), 7)
        self.assertIs(server.ROUTES["/api/ai/cache"], ai_cache.cache_api)
        old = self._put(rd, "c" * 64, 60)
        ai_cache._LAST_PRUNE["t"] = 0
        ai_cache.maybe_prune()                                  # 启动或调用 AI 时的自动清理
        self.assertFalse(old.exists())

    def test_page_has_clear_button(self):
        html = (STATIC / "index.html").read_text("utf-8")
        js = (STATIC / "assistant.js").read_text("utf-8")
        self.assertIn('id="aiClearCache"', html)
        self.assertIn('action: "clear", confirm: true', js)
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        self.assertIn('"清除 AI 缓存"', i18n)


if __name__ == "__main__":
    unittest.main()
