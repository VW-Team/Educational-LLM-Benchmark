"""Prevent accidental test spend when any frozen prerequisite changes."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_common import PARSER_VERSION, PROTOCOL_VERSION, file_hash, hash_json, item_content_hash
from release_gate import EVIDENCE_KINDS, validate_release_manifest
from run_eval import check_release
import test_score_eval as score_fixtures


class ReleaseGateTests(unittest.TestCase):
    def setUp(self):
        self.fixture = score_fixtures.ScoreIntegrityTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        self.items = copy.deepcopy(f.items)
        self.items[0]["split"] = "dev"
        self.path = f.root / "release.json"
        evidence = f.root / "review.json"
        evidence.write_text('{"fixture": true}', encoding="utf-8")
        self.release = {
            "schema_version": 1, "status": "frozen", "content_version": "fixture-v1",
            "annotation_version": "fixture-label-v1", "split_version": "fixture-split-v1",
            "protocol_version": PROTOCOL_VERSION, "parser_version": PARSER_VERSION,
            "reviewed_by": "fixture", "reviewed_at": "2026-10-14",
            "approved_config_hashes": [hash_json(f.config)],
            "content_hashes": {it["id"]: item_content_hash(it, f.root) for it in self.items},
            "split_by_id": {it["id"]: it["split"] for it in self.items},
            "group_by_id": {it["id"]: it["id"] for it in self.items},
            "evidence": {kind: {"status": "passed", "reviewed_by": "fixture", "path": evidence.name,
                                "sha256": file_hash(evidence)} for kind in EVIDENCE_KINDS},
        }

    def validate(self):
        self.path.write_text(json.dumps(self.release), encoding="utf-8")
        return validate_release_manifest(self.path, self.items, self.fixture.root, self.fixture.config)

    def test_complete_reviewed_fixture_passes_and_hash_is_returned(self):
        self.assertEqual(self.validate()["sha256"], file_hash(self.path))

    def test_missing_manifest_rejected(self):
        with self.assertRaisesRegex(ValueError, "require --release-manifest"):
            validate_release_manifest(None, self.items, self.fixture.root, self.fixture.config)

    def test_candidate_stale_protocol_and_missing_reviewer_rejected(self):
        for key, value in (("status", "candidate_not_frozen"), ("protocol_version", "old"),
                           ("reviewed_by", ""), ("approved_config_hashes", [])):
            with self.subTest(key=key):
                original = copy.deepcopy(self.release)
                self.release[key] = value
                with self.assertRaises(ValueError):
                    self.validate()
                self.release = original

    def test_changed_content_split_or_group_rejected(self):
        for mode in ("content", "split", "group"):
            with self.subTest(mode=mode):
                original = copy.deepcopy(self.release)
                if mode == "content":
                    self.release["content_hashes"]["q1"] = "changed"
                elif mode == "split":
                    self.release["split_by_id"]["q1"] = "test"
                else:
                    self.release["group_by_id"]["q1"] = "q2"
                with self.assertRaises(ValueError):
                    self.validate()
                self.release = original

    def test_unpassed_or_changed_evidence_rejected(self):
        for key, value in (("status", "pending"), ("sha256", "changed"), ("reviewed_by", ""), ("path", "missing.json")):
            with self.subTest(key=key):
                original = copy.deepcopy(self.release)
                self.release["evidence"]["answer_review"][key] = value
                with self.assertRaises(ValueError):
                    self.validate()
                self.release = original

    def test_real_test_subset_blocked_even_with_manifest(self):
        plan = {"items": self.items[1:2], "meta": {"config": self.fixture.config}}
        with self.assertRaisesRegex(ValueError, "entire frozen test"):
            check_release(plan, self.path, self.items, self.fixture.root)

    def test_dev_and_mock_do_not_need_formal_gate(self):
        plan = {"items": self.items[:1], "meta": {"config": self.fixture.config}}
        self.assertIsNone(check_release(plan, None, self.items, self.fixture.root))
        plan["items"] = self.items[1:]
        plan["meta"]["config"] = {**self.fixture.config, "mock": True}
        self.assertIsNone(check_release(plan, None, self.items, self.fixture.root))

    def course_manifest(self):
        self.release.update(policy="course_final_answer_v1", score_target="final_answer",
                            question_modification="none", reasoning_scored=False, error_causes_scored=False,
                            evaluation_ids=[it["id"] for it in self.items if it["split"] != "dev"],
                            known_limitations=["Existing extraction defects retained under course scope"],
                            config_hashes=[hash_json(self.fixture.config)])
        self.release.pop("evidence")
        self.release.pop("reviewed_by")
        self.release.pop("reviewed_at")

    def test_course_policy_needs_no_human_review_but_preserves_content(self):
        self.course_manifest()
        gate = self.validate()
        self.assertFalse(gate["human_content_review_required"])
        self.assertEqual(gate["expected_ids"], ["q2", "q3", "q4"])
        self.items[1]["question"] = "edited"
        with self.assertRaisesRegex(ValueError, "content changed"):
            self.validate()

    def test_course_scope_cannot_drop_items_or_include_dev(self):
        self.course_manifest()
        for ids in (["q2", "q3"], ["q1", "q2", "q3", "q4"], ["q2", "q2", "q3", "q4"]):
            with self.subTest(ids=ids):
                self.release["evaluation_ids"] = ids
                with self.assertRaisesRegex(ValueError, "evaluation_ids"):
                    self.validate()

    def test_course_text_model_uses_only_original_no_image_subset(self):
        self.course_manifest()
        self.fixture.config["vision"] = False
        self.release["config_hashes"] = [hash_json(self.fixture.config)]
        image = self.fixture.root / "figure.bin"
        image.write_bytes(b"fixture image hash")
        self.items[1].update(figure_level="required", figure_path="figure.bin")
        self.release["content_hashes"]["q2"] = item_content_hash(self.items[1], self.fixture.root)
        gate = self.validate()
        self.assertEqual(gate["expected_ids"], ["q3", "q4"])
        self.assertEqual(gate["evaluation_role"], "text_subset_auxiliary")

    def test_course_refuses_reasoning_scoring_and_undeclared_config(self):
        self.course_manifest()
        self.release["reasoning_scored"] = True
        with self.assertRaisesRegex(ValueError, "must not score reasoning"):
            self.validate()
        self.release["reasoning_scored"] = False
        self.release["config_hashes"] = []
        with self.assertRaisesRegex(ValueError, "configuration"):
            self.validate()


if __name__ == "__main__":
    unittest.main()
