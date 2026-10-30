"""Offline handoff must never transmit requests or reveal credentials."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_common import file_hash
from preflight import inspect


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data.jsonl"
        self.items = [{"id": f"q{i}", "question": "测试", "A": "甲", "B": "乙", "C": "丙", "D": "丁",
                       "answer": "A", "answer_index": 0, "figure_level": "none", "split": "dev"} for i in range(12)]
        self.data.write_text("".join(json.dumps(x) + "\n" for x in self.items), encoding="utf-8")
        self.providers = self.root / "providers.json"
        self.providers.write_text(json.dumps({"defaults": {}, "providers": {"fixture": {
            "base_url": "https://example.invalid/v1", "api_key": "secret-sentinel-never-log",
            "api_key_env": "PHYSICS_TEST_KEY", "models": [{"name": "fixture", "vision": True}]}}}), encoding="utf-8")
        self.smoke = self.root / "smoke.json"
        self.selection = {"dataset_sha256": file_hash(self.data), "items": [{"item_id": x["id"]} for x in self.items]}
        self.smoke.write_text(json.dumps(self.selection), encoding="utf-8")

    def inspect(self):
        return inspect(self.providers, self.data, self.root, self.smoke)

    def test_only_presence_saved_and_no_network(self):
        with patch("requests.post", side_effect=AssertionError("network forbidden")):
            report = self.inspect()
        self.assertTrue(report["providers"][0]["key_present"])
        self.assertNotIn("secret-sentinel", json.dumps(report))
        self.assertEqual(report["network_calls"], 0)
        self.assertFalse(report["formal_test_ready"])

    def test_text_model_uses_original_text_items_and_marks_incomparability(self):
        import yaml
        config = json.loads(self.providers.read_text(encoding="utf-8"))
        config["providers"]["fixture"]["models"][0]["vision"] = False
        self.providers = self.root / "providers.yaml"
        self.providers.write_text(yaml.safe_dump(config), encoding="utf-8")
        self.items[0]["figure_level"] = "required"
        self.data.write_text("".join(json.dumps(x) + "\n" for x in self.items), encoding="utf-8")
        self.selection["dataset_sha256"] = file_hash(self.data)
        self.smoke.write_text(json.dumps(self.selection), encoding="utf-8")
        with patch("requests.post", side_effect=AssertionError("network forbidden")):
            report = self.inspect()
        provider = report["providers"][0]
        self.assertEqual(provider["expected_n"], 11)
        self.assertNotIn("q0", provider["selected_ids"])
        self.assertFalse(provider["full_smoke_scope"])
        self.assertFalse(provider["comparable_full_denominator"])
        self.assertEqual(provider["scope"], "original_text_only_interface_smoke")

    def test_stale_selection_unknown_or_test_id_rejected(self):
        self.selection["dataset_sha256"] = "old"
        self.smoke.write_text(json.dumps(self.selection), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.inspect()
        self.selection["dataset_sha256"] = file_hash(self.data)
        self.selection["items"][0]["item_id"] = "unknown"
        self.smoke.write_text(json.dumps(self.selection), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "current dev"):
            self.inspect()


if __name__ == "__main__":
    unittest.main()
