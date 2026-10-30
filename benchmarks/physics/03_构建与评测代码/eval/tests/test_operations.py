"""Operational accounting tests; all responses are fabricated offline fixtures."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_common import PARSER_VERSION, PROTOCOL_VERSION, hash_json, item_content_hash
from summarize_operations import main, summarize_file, summarize_run


class OperationsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "data.jsonl"
        self.path = self.root / "run.jsonl"
        self.items = [{"id": "q1", "question": "测试", "A": "甲", "B": "乙",
                       "C": "丙", "D": "丁", "answer": "A", "split": "dev", "figure_level": "none"}]
        config = {"provider": "fixture", "model": "fixture", "style": "zero", "mock": False,
                  "protocol_version": PROTOCOL_VERSION, "parser_version": PARSER_VERSION}
        self.meta = {"schema_version": 2, "run_id": "fixture-run", "config": config,
                     "config_hash": hash_json(config), "expected_ids": ["q1"], "expected_n": 1,
                     "protocol_version": PROTOCOL_VERSION, "content_hashes": {
                         "q1": item_content_hash(self.items[0], self.root)},
                     "input_hashes": {"q1": "fixture-input"}, "split_by_id": {"q1": "dev"},
                     "dataset_path": str(self.data), "asset_root": str(self.root)}
        self.recs = [{"run_id": "fixture-run", "item_id": "q1", "attempt": 1,
                      "status": "ok", "pred": "A", "raw": "A", "gold": "A", "finish": "stop",
                      "mock": False, "config_hash": self.meta["config_hash"],
                      "content_hash": self.meta["content_hashes"]["q1"],
                      "input_hash": "fixture-input", "latency_ms": 100,
                      "api_attempts": 1, "attempt_history": [self.event()],
                      "usage": {"prompt_tokens": 900000, "completion_tokens": 900000},
                      "returned_model": "fixture-snapshot", "reasoning_content": "SECRET_REASONING"}]

    def event(self, attempt=1, outcome="success", usage=None, latency=100):
        return {"attempt": attempt, "outcome": outcome, "latency_ms": latency,
                "http_status": 200 if outcome == "success" else 429,
                "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                          "completion_tokens_details": {"reasoning_tokens": 12},
                          "prompt_tokens_details": {"cached_tokens": 40},
                          "total_tokens": 120} if usage is None else usage,
                "error": "SECRET_ERROR", "response_json": {"secret": "SECRET_BODY"}}

    def summary(self, **kwargs):
        return summarize_run("fixture", self.recs, self.items, self.meta, **kwargs)

    def write(self):
        for path, records in ((self.data, self.items), (self.path, self.recs)):
            path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        self.path.with_suffix(".meta.json").write_text(json.dumps(self.meta), encoding="utf-8")

    def test_usage_from_attempt_history_only_and_reasoning_not_added_twice(self):
        result = self.summary()
        tokens = result["usage"]["tokens"]
        self.assertEqual(tokens["input_tokens"]["known_sum"], 100)
        self.assertEqual(tokens["output_tokens"]["known_sum"], 20)
        self.assertEqual(tokens["reasoning_tokens"]["known_sum"], 12)
        self.assertEqual(tokens["reported_total_tokens"]["known_sum"], 120)
        self.assertEqual(tokens["cached_input_tokens"]["known_sum"], 40)
        self.assertIsNone(result["cost"]["amount"])

    def test_internal_and_resume_retries_all_counted_once(self):
        failed = copy.deepcopy(self.recs[0])
        failed.update(status="api_error", raw="", pred="", finish=None, error="offline failure", api_attempts=2,
                      attempt_history=[self.event(1, "error"), self.event(2, "error")])
        self.recs[0].update(attempt=2, api_attempts=2,
                            attempt_history=[self.event(1, "error"), self.event(2)])
        self.recs.insert(0, failed)
        result = self.summary()
        self.assertEqual(result["requests"]["network_attempts_observed"], 4)
        self.assertEqual(result["requests"]["network_failures"], 3)
        self.assertEqual(result["requests"]["network_successes"], 1)
        self.assertEqual(result["requests"]["journal_resume_retries"], 1)
        self.assertEqual(result["requests"]["internal_retries_observed"], 2)
        self.assertEqual(result["usage"]["tokens"]["input_tokens"]["known_sum"], 400)
        self.assertEqual(result["score"]["api_error"], 0)

    def test_missing_usage_and_breakdowns_remain_unknown(self):
        self.recs[0]["attempt_history"][0]["usage"] = None
        result = self.summary()
        self.assertEqual(result["usage"]["attempts_without_recognized_usage"], 1)
        for metric in result["usage"]["tokens"].values():
            self.assertIsNone(metric["known_sum"])
            self.assertEqual(metric["unknown_attempts"], 1)
            self.assertFalse(metric["complete"])

    def test_partial_usage_preserves_known_sum_and_coverage(self):
        self.recs[0].update(api_attempts=2, attempt_history=[
            self.event(1, "error", usage={}), self.event(2)])
        metric = self.summary()["usage"]["tokens"]["input_tokens"]
        self.assertEqual((metric["known_sum"], metric["known_attempts"], metric["unknown_attempts"]), (100, 1, 1))
        self.assertFalse(metric["complete"])

    def test_missing_history_is_not_replaced_by_final_usage(self):
        self.recs[0].pop("attempt_history")
        result = self.summary()
        self.assertEqual(result["requests"]["records_without_network_history"], 1)
        self.assertFalse(result["requests"]["network_totals_complete"])
        self.assertIsNone(result["usage"]["tokens"]["input_tokens"]["known_sum"])

    def test_missing_items_require_explicit_diagnostic_flag(self):
        self.recs = []
        with self.assertRaises(ValueError):
            self.summary()
        result = self.summary(allow_incomplete=True)
        self.assertEqual(result["score_status"], "diagnostic_lower_bound")
        self.assertEqual(result["score"]["missing"], 1)
        self.assertIsNone(result["score"]["acc"])

    def test_api_failure_is_diagnostic_even_with_usage(self):
        self.recs[0].update(status="api_error", raw="", pred="", finish=None, error="offline failure",
                            attempt_history=[self.event(1, "error")])
        with self.assertRaises(ValueError):
            self.summary()
        result = self.summary(allow_incomplete=True)
        self.assertEqual(result["requests"]["network_failures"], 1)
        self.assertEqual(result["usage"]["tokens"]["output_tokens"]["known_sum"], 20)

    def test_mock_requires_opt_in_and_is_explicitly_labelled(self):
        self.meta["config"]["mock"] = True
        self.meta["config_hash"] = hash_json(self.meta["config"])
        self.recs[0].update(mock=True, config_hash=self.meta["config_hash"],
                            api_attempts=0, attempt_history=[])
        with self.assertRaises(ValueError):
            self.summary()
        result = self.summary(include_mock=True)
        self.assertIn("OFFLINE MOCK", result["label"])
        self.assertEqual(result["requests"]["network_attempts_observed"], 0)
        self.assertTrue(result["latency"]["mock_values_are_not_api_latency"])
        self.assertIsNone(result["usage"]["tokens"]["input_tokens"]["known_sum"])

    def test_sensitive_text_never_exported(self):
        serialized = json.dumps(self.summary())
        self.assertNotIn("SECRET", serialized)
        self.assertNotIn("response_json", serialized)
        self.assertNotIn("reasoning_content", serialized)
        self.assertNotIn('"raw"', serialized)

    def test_latency_quantiles_include_all_network_attempts(self):
        self.recs[0].update(api_attempts=3, attempt_history=[self.event(1, "error", latency=10),
                            self.event(2, "error", latency=20), self.event(3, latency=100)])
        result = self.summary()["latency"]["network_attempt"]
        self.assertEqual((result["n"], result["p50"], result["p90"]), (3, 20, 84))

    def test_conflicting_aliases_invalid_tokens_and_attempt_mismatch_rejected(self):
        for usage in ({"prompt_tokens": 100, "input_tokens": 120}, {"prompt_tokens": -1},
                      {"prompt_tokens": True}, {"prompt_tokens": float("nan")}):
            with self.subTest(usage=usage):
                self.recs[0]["attempt_history"][0]["usage"] = usage
                with self.assertRaises(ValueError):
                    self.summary()
        self.recs[0]["attempt_history"][0]["usage"] = {}
        self.recs[0]["api_attempts"] = 2
        with self.assertRaises(ValueError):
            self.summary()

    def test_deepseek_cache_aliases_are_breakdowns_not_extra_input(self):
        self.recs[0]["attempt_history"][0]["usage"] = {
            "prompt_tokens": 100, "completion_tokens": 20, "prompt_cache_hit_tokens": 30,
            "prompt_cache_miss_tokens": 70, "cache_creation_input_tokens": 10}
        metrics = self.summary()["usage"]["tokens"]
        self.assertEqual(metrics["input_tokens"]["known_sum"], 100)
        self.assertEqual(metrics["cached_input_tokens"]["known_sum"], 30)
        self.assertEqual(metrics["uncached_input_tokens"]["known_sum"], 70)
        self.assertEqual(metrics["cache_write_input_tokens"]["known_sum"], 10)

    def test_content_validation_cannot_be_bypassed(self):
        self.items[0]["question"] = "changed"
        with self.assertRaises(ValueError):
            self.summary(allow_incomplete=True)

    def test_success_then_retry_and_outcome_contradiction_rejected(self):
        self.recs[0].update(api_attempts=2, attempt_history=[self.event(1), self.event(2)])
        with self.assertRaisesRegex(ValueError, "success cannot"):
            self.summary()
        self.recs[0].update(api_attempts=1, attempt_history=[self.event(1, "error")])
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.summary()

    def test_cli_json_and_overwrite_protection(self):
        self.write()
        self.assertEqual(summarize_file(self.path)["score"]["correct"], 1)
        output = self.root / "ops.json"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--run", str(self.path), "--out", str(output)]), 0)
        self.assertEqual(json.loads(output.read_text())["runs"][0]["returned_models_latest_records"],
                         {"fixture-snapshot": 1})
        for protected in (self.path, self.data, self.path.with_suffix(".meta.json")):
            before = protected.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--run", str(self.path), "--out", str(protected)]), 2)
            self.assertEqual(before, protected.read_bytes())


if __name__ == "__main__":
    unittest.main()
