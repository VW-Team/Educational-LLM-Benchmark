"""Fault-injection checks for frozen-run scoring, entirely offline."""

import contextlib
import copy
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_common import (PARSER_VERSION, PROTOCOL_VERSION, hash_json,
                         item_content_hash, validate_journal)
from score_eval import main, score_file, score_run, wilson


class ScoreIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.items = [
            {"id": f"q{i}", "question": f"测试题 {i}", "A": "甲", "B": "乙",
             "C": "丙", "D": "丁", "answer": "ABCD"[i - 1], "answer_index": i - 1,
             "split": "test", "figure_path": None, "options_image": None,
             "figure_level": "none", "topic": f"主题{i}", "domain": "小领域",
             "cognitive": "应用推理", "grade": "八年级", "kind": "教辅", "year": "2022"}
            for i in range(1, 5)
        ]
        self.data = self.root / "dataset.jsonl"
        self.run = self.root / "run.jsonl"
        self.config = {
            "provider": "offline_fixture", "model": "fixture_model", "style": "zero",
            "mock": False, "vision": True, "generation": {"temperature": 0, "max_tokens": 100},
            "transport": {"timeout_s": 20, "retries": 1}, "max_image_side": 1024,
            "protocol_version": PROTOCOL_VERSION, "parser_version": PARSER_VERSION,
        }
        self.freeze()
        self.recs = [self.record(it) for it in self.items]

    def freeze(self):
        self.meta = {
            "schema_version": 2, "run_id": "fixture-unique-run",
            "protocol_version": PROTOCOL_VERSION, "expected_n": len(self.items),
            "config": copy.deepcopy(self.config), "config_hash": hash_json(self.config),
            "expected_ids": [it["id"] for it in self.items],
            "content_hashes": {it["id"]: item_content_hash(it, self.root) for it in self.items},
            "split_by_id": {it["id"]: it["split"] for it in self.items},
            "input_hashes": {it["id"]: hash_json({"fixture_input": it["id"]}) for it in self.items},
            "dataset_path": str(self.data), "asset_root": str(self.root),
        }

    def record(self, item, *, status="ok", attempt=1, raw=None, finish=None):
        if raw is None:
            raw = item["answer"] if status in ("ok", "truncated") else ""
        if finish is None:
            finish = "length" if status == "truncated" else (None if status == "api_error" else "stop")
        return {
            "run_id": self.meta["run_id"], "item_id": item["id"], "attempt": attempt,
            "status": status, "pred": raw if status == "ok" else "", "gold": item["answer"],
            "raw": raw, "reasoning_content": "", "finish": finish, "usage": {},
            "latency_ms": 1, "image_used": bool(item.get("figure_path")),
            "content_hash": self.meta["content_hashes"][item["id"]],
            "input_hash": self.meta["input_hashes"][item["id"]],
            "config_hash": self.meta["config_hash"], "mock": self.config["mock"],
            "returned_model": "fixture_model", "correct": False,
            "error": "fixture transport failure" if status == "api_error" else "",
        }

    def score(self, **kwargs):
        return score_run(self.run.name, self.recs, self.items, self.meta, **kwargs)

    def write(self):
        for path, records in ((self.data, self.items), (self.run, self.recs)):
            path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        self.run.with_suffix(".meta.json").write_text(json.dumps(self.meta), encoding="utf-8")

    def test_recomputes_correct_and_keeps_singleton_topic_year_groups(self):
        rows, dist, n = self.score()
        self.assertEqual((n, rows[0]["correct"], rows[0]["acc"]), (4, 4, 1.0))
        self.assertEqual(sum(dist.values()), 4)
        self.assertEqual(len([r for r in rows if r["group"] == "topic"]), 4)
        self.assertTrue(any(r["group"] == "year" for r in rows))
        self.assertTrue(any(r["group"] == "domain" and r["n"] == 4 for r in rows))

    def test_missing_rows_block_formal_score_and_keep_expected_denominator(self):
        self.recs.pop()
        with self.assertRaisesRegex(ValueError, "missing=1"):
            self.score()
        row = self.score(allow_incomplete=True)[0][0]
        self.assertEqual((row["n"], row["missing"], row["acc_lower_bound"]), (4, 1, 0.75))
        self.assertIsNone(row["acc"])
        self.assertIsNone(row["ci_low"])
        self.assertEqual(row["score_status"], "diagnostic_lower_bound")

    def test_api_failure_is_separate_from_unparseable_and_truncated(self):
        self.recs[1] = self.record(self.items[1], status="api_error")
        self.recs[2] = self.record(self.items[2], status="unparseable", raw="A 或 B")
        self.recs[3] = self.record(self.items[3], status="truncated")
        with self.assertRaisesRegex(ValueError, "api_error=1"):
            self.score()
        row = self.score(allow_incomplete=True)[0][0]
        self.assertEqual((row["api_error"], row["unparseable"], row["truncated"]), (1, 1, 1))
        self.assertEqual((row["correct"], row["responded"], row["parsed"]), (1, 3, 1))
        self.assertEqual(row["acc_lower_bound"], 0.25)

    def test_model_invalid_output_is_final_and_counts_wrong(self):
        self.recs[1] = self.record(self.items[1], status="unparseable", raw="A 或 B")
        self.recs[2] = self.record(self.items[2], status="truncated")
        row = self.score()[0][0]
        self.assertEqual((row["acc"], row["unparseable"], row["truncated"]), (0.5, 1, 1))
        self.recs.append(self.record(self.items[1], attempt=2))
        with self.assertRaises(ValueError):
            self.score()

    def test_refusal_is_separate_and_scores_zero(self):
        rec = self.record(self.items[0], status="refusal", raw="")
        rec["refusal"] = "Policy refusal"
        self.recs[0] = rec
        overall = self.score()[0][0]
        self.assertEqual((overall["refusal"], overall["unparseable"], overall["acc"]), (1, 0, .75))
        self.assertEqual(overall["responded"], 4)
        rec["status"] = "unparseable"
        with self.assertRaises(ValueError):
            self.score()

    def test_retry_after_api_error_scores_only_final_outcome(self):
        failure = self.record(self.items[0], status="api_error")
        self.recs[0]["attempt"] = 2
        self.recs.insert(0, failure)
        row = self.score()[0][0]
        self.assertEqual((row["n"], row["received"], row["api_error"], row["correct"]), (4, 4, 0, 4))

    def test_unknown_journal_id_rejected(self):
        self.recs[0]["item_id"] = "unknown"
        with self.assertRaises(ValueError):
            self.score()

    def test_duplicate_journal_line_rejected(self):
        self.recs.append(copy.deepcopy(self.recs[0]))
        with self.assertRaises(ValueError):
            self.score()

    def test_duplicate_expected_id_rejected(self):
        self.meta["expected_ids"].append(self.items[0]["id"])
        with self.assertRaisesRegex(ValueError, "重复"):
            self.score()

    def test_expected_count_is_required_and_must_match_frozen_ids(self):
        for expected_n in (None, 3, 5, True, "4"):
            with self.subTest(expected_n=expected_n):
                modified = copy.deepcopy(self.meta)
                if expected_n is None:
                    modified.pop("expected_n")
                else:
                    modified["expected_n"] = expected_n
                with self.assertRaisesRegex(ValueError, "expected_n"):
                    validate_journal(modified, [])

    def test_protocol_and_parser_versions_are_mandatory(self):
        for where, field in (("meta", "protocol_version"),
                             ("config", "protocol_version"), ("config", "parser_version")):
            for value in (None, "different-version"):
                with self.subTest(where=where, field=field, value=value):
                    modified = copy.deepcopy(self.meta)
                    target = modified if where == "meta" else modified["config"]
                    if value is None:
                        target.pop(field)
                    else:
                        target[field] = value
                    modified["config_hash"] = hash_json(modified["config"])
                    with self.assertRaisesRegex(ValueError, field):
                        validate_journal(modified, [])

    def test_manifest_mock_must_be_boolean_and_run_id_nonempty(self):
        for value in (None, "false", 0, 1):
            with self.subTest(mock=value):
                modified = copy.deepcopy(self.meta)
                modified["config"]["mock"] = value
                modified["config_hash"] = hash_json(modified["config"])
                with self.assertRaisesRegex(ValueError, "mock"):
                    validate_journal(modified, [])
        for value in (None, "", " ", 12):
            with self.subTest(run_id=value):
                modified = copy.deepcopy(self.meta)
                modified["run_id"] = value
                with self.assertRaisesRegex(ValueError, "run_id"):
                    validate_journal(modified, [])

    def test_duplicate_dataset_id_rejected(self):
        self.items.append(copy.deepcopy(self.items[0]))
        with self.assertRaisesRegex(ValueError, "重复"):
            self.score()

    def test_changed_answer_rejected(self):
        self.items[0]["answer"] = "B"
        self.items[0]["answer_index"] = 1
        with self.assertRaisesRegex(ValueError, "指纹"):
            self.score()

    def test_changed_image_rejected(self):
        image = self.root / "figure.png"
        # Only the bytes are hashed; the scorer never needs to decode this fixture.
        image.write_bytes(b"original-image")
        self.items[0]["figure_path"] = "figure.png"
        self.freeze()
        self.recs = [self.record(it) for it in self.items]
        image.write_bytes(b"changed-image")
        with self.assertRaisesRegex(ValueError, "指纹"):
            self.score()

    def test_changed_split_rejected(self):
        self.items[0]["split"] = "dev"
        with self.assertRaisesRegex(ValueError, "split"):
            self.score()

    def test_labels_can_change_without_resampling(self):
        before = self.score()[0][0]
        self.items[0]["topic"] = "人工修正主题"
        self.items[0]["cognitive"] = "基础记忆"
        self.items[0]["knowledge_points"] = ["人工修正知识点"]
        rows = self.score()[0]
        self.assertEqual(rows[0]["acc"], before["acc"])
        self.assertNotEqual(rows[0]["annotation_hash"], before["annotation_hash"])
        self.assertTrue(any(r["group"] == "topic" and r["value"] == "人工修正主题" for r in rows))

    def test_mock_rejected_by_default_and_labelled_when_included(self):
        self.config["mock"] = True
        self.freeze()
        self.recs = [self.record(it) for it in self.items]
        with self.assertRaisesRegex(ValueError, "include-mock"):
            self.score()
        row = self.score(include_mock=True)[0][0]
        self.assertTrue(row["mock"])
        self.assertEqual(row["score_status"], "mock_complete")

    def test_tampered_pred_does_not_override_raw(self):
        self.recs[0]["raw"] = "A 或 B"
        with self.assertRaises(ValueError):
            self.score()

    def test_reasoning_is_not_a_final_answer(self):
        self.recs[0] = self.record(self.items[0], status="unparseable", raw="")
        self.recs[0]["reasoning_content"] = "A"
        self.assertEqual(self.score()[0][0]["correct"], 3)

    def test_non_stop_finish_cannot_be_accepted(self):
        self.recs[0] = self.record(self.items[0], status="unparseable", raw="A", finish="content_filter")
        self.assertEqual(self.score()[0][0]["correct"], 3)
        self.recs[0]["status"] = "ok"
        self.recs[0]["pred"] = "A"
        with self.assertRaises(ValueError):
            self.score()

    def test_meta_is_required(self):
        self.write()
        self.run.with_suffix(".meta.json").unlink()
        with self.assertRaisesRegex(ValueError, "元数据"):
            score_file(self.run)

    def test_file_api_uses_current_labels_and_retains_csv_counts(self):
        self.write()
        self.assertEqual(score_file(self.run)[0][0]["acc"], 1)
        output = self.root / "summary.csv"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = main(["--run", str(self.run), "--out", str(output)])
        self.assertEqual(status, 0)
        with output.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(rows[0]["n"], "4")
        self.assertEqual(rows[0]["score_status"], "complete")

    def test_bad_input_never_replaces_existing_summary(self):
        self.recs.pop()
        self.write()
        output = self.root / "summary.csv"
        output.write_text("previous summary", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = main(["--run", str(self.run), "--out", str(output)])
        self.assertEqual(status, 2)
        self.assertEqual(output.read_text(encoding="utf-8"), "previous summary")

    def test_output_cannot_overwrite_input(self):
        self.write()
        original = self.run.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = main(["--run", str(self.run), "--out", str(self.run)])
        self.assertEqual(status, 2)
        self.assertEqual(self.run.read_bytes(), original)

    def test_duplicate_selection_rejected(self):
        self.write()
        output = self.root / "summary.csv"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = main(["--run", str(self.run), str(self.run), "--out", str(output)])
        self.assertEqual(status, 2)
        self.assertFalse(output.exists())

    def test_wilson_known_boundary(self):
        low, high = wilson(0, 10)
        self.assertAlmostEqual(low, 0)
        self.assertAlmostEqual(high, 0.277540, places=5)


if __name__ == "__main__":
    unittest.main()
