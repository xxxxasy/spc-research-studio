import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from spc_lab.llm import (ChatMessage, ConfigError, FatalRequestError, LLMError, LLMRequest,
                         LLMResponse, LLMRouter, Provider, register_provider_type)

ROOT = Path(__file__).resolve().parents[1]


def mock_config(**over):
    cfg = {
        "schema": "spc-lab-models/1",
        "providers": {
            "a1": {"type": "mock", "family": "A"},
            "a2": {"type": "mock", "family": "A"},
            "b1": {"type": "mock", "family": "B"},
        },
        "models": {
            "A-main": {"provider": "a1", "model": "a-model"},
            "A-alt": {"provider": "a2", "model": "a-alt"},
            "B-main": {"provider": "b1", "model": "b-model"},
        },
        "roles": {
            "drafter": ["A-main", "A-alt", "B-main"],
            "reviewer": ["B-main", "A-main"],
        },
        "separation": [["drafter", "reviewer"]],
    }
    cfg.update(over)
    return cfg


def req(text="你好"):
    return LLMRequest(messages=[ChatMessage("user", text)], system="sys")


class RouterTests(unittest.TestCase):
    def test_example_config_loads_and_separates(self):
        cfg = json.loads((ROOT / "config" / "models.example.json").read_text(encoding="utf-8"))
        r = LLMRouter(cfg)
        for a, b in r.separation:
            self.assertNotEqual(r.primary_family(a), r.primary_family(b), (a, b))
            fam_b = r.primary_family(b)
            self.assertTrue(all(r.family_of(x) != fam_b for x in r.candidates(a)))
        self.assertEqual(r.primary_family("idea_coder"), "anthropic")
        self.assertEqual(r.primary_family("reviewer"), "openai")

    def test_separation_conflict_rejected(self):
        cfg = mock_config(roles={"drafter": ["A-main"], "reviewer": ["A-alt", "B-main"]})
        with self.assertRaises(ConfigError):
            LLMRouter(cfg)

    def test_reviewer_never_falls_back_to_drafter_family(self):
        r = LLMRouter(mock_config())
        self.assertEqual(r.candidates("reviewer"), ["B-main"])
        # drafter 的 B-main 候选也被剔除（reviewer 首选属于 B）
        self.assertEqual(r.candidates("drafter"), ["A-main", "A-alt"])

    def test_fallback_on_unavailable_and_refusal(self):
        r = LLMRouter(mock_config())
        r.providers["a1"].fail = "unavailable"
        resp = r.chat("drafter", req())
        self.assertEqual(resp.provider, "a2")
        r.providers["a2"].fail = "refusal"
        with self.assertRaises(LLMError):
            r.chat("drafter", req())

    def test_env_model_missing_is_skipped(self):
        cfg = mock_config()
        cfg["models"]["A-main"]["model"] = "env:SPC_TEST_UNSET_MODEL"
        os.environ.pop("SPC_TEST_UNSET_MODEL", None)
        r = LLMRouter(cfg)
        self.assertEqual(r.chat("drafter", req()).provider, "a2")
        os.environ["SPC_TEST_UNSET_MODEL"] = "a-from-env"
        try:
            self.assertEqual(r.chat("drafter", req()).model, "a-from-env")
        finally:
            os.environ.pop("SPC_TEST_UNSET_MODEL")

    def test_fatal_error_propagates(self):
        class Bad(Provider):
            type_name = "bad"

            def chat(self, model, req):
                raise FatalRequestError("400")

        register_provider_type("bad", Bad)
        cfg = mock_config()
        cfg["providers"]["a1"] = {"type": "bad", "family": "A"}
        r = LLMRouter(cfg)
        with self.assertRaises(FatalRequestError):
            r.chat("drafter", req())

    def test_disabled_provider_removed_from_chain(self):
        cfg = mock_config()
        cfg["providers"]["a1"]["enabled"] = False
        r = LLMRouter(cfg)
        self.assertEqual(r.candidates("drafter"), ["A-alt"])

    def test_log_has_hash_not_prompt_text(self):
        with tempfile.TemporaryDirectory() as d:
            r = LLMRouter(mock_config(log_path="calls.jsonl"), base_dir=Path(d))
            r.chat("reviewer", req("机密的研究想法"))
            line = (Path(d) / "calls.jsonl").read_text(encoding="utf-8").strip()
            rec = json.loads(line)
            self.assertEqual(rec["role"], "reviewer")
            self.assertTrue(rec["ok"])
            self.assertNotIn("机密的研究想法", line)
            self.assertEqual(len(rec["prompt_sha256"]), 64)

    def test_model_effort_default_applied(self):
        cfg = mock_config()
        cfg["models"]["B-main"]["effort"] = "high"
        r = LLMRouter(cfg)
        r.chat("reviewer", req())
        self.assertEqual(r.providers["b1"].calls[-1].effort, "high")

    def test_local_config_separation_and_same_model_check(self):
        cfg = json.loads((ROOT / "config" / "models.local.json").read_text(encoding="utf-8"))
        r = LLMRouter(cfg)
        self.assertTrue(r.is_local_only())
        for a, b in r.separation:
            self.assertNotEqual(r.primary_family(a), r.primary_family(b))
        os.environ["SPC_LOCAL_MODEL_A"] = "same-model"
        os.environ["SPC_LOCAL_MODEL_B"] = "same-model"
        try:
            self.assertTrue(r.same_model_violations())
            os.environ["SPC_LOCAL_MODEL_B"] = "other-model"
            self.assertEqual(r.same_model_violations(), [])
        finally:
            os.environ.pop("SPC_LOCAL_MODEL_A")
            os.environ.pop("SPC_LOCAL_MODEL_B")
        example = json.loads((ROOT / "config" / "models.example.json").read_text(encoding="utf-8"))
        self.assertFalse(LLMRouter(example).is_local_only())

    def test_claude_local_hybrid_config(self):
        cfg = json.loads((ROOT / "config" / "models.claude-local.json").read_text(encoding="utf-8"))
        r = LLMRouter(cfg)
        self.assertFalse(r.is_local_only())           # Claude 侧会消耗 API 额度
        self.assertEqual(r.primary_family("idea_coder"), "anthropic")
        self.assertEqual(r.primary_family("reviewer"), "local-B")
        for a, b in r.separation:
            self.assertNotEqual(r.primary_family(a), r.primary_family(b))

    def test_unknown_alias_rejected(self):
        cfg = mock_config(roles={"drafter": ["nope"], "reviewer": ["B-main"]}, separation=[])
        with self.assertRaises(ConfigError):
            LLMRouter(cfg)


if __name__ == "__main__":
    unittest.main()
