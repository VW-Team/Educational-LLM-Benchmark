"""Statistical and integrity faults that can change a paired comparison."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compare_eval import cluster_bootstrap, compare_files, load_groups
import test_score_eval as score_fixtures


class ClusterTests(unittest.TestCase):
    def test_identical_models_zero_interval_and_determinism(self):
        values = {"a": 1, "b": 0, "c": 1}
        result = cluster_bootstrap(values, values, {"a": "x", "b": "x", "c": "y"})
        self.assertEqual((result["difference"], result["ci_low"], result["ci_high"]), (0, 0, 0))
        self.assertEqual(result, cluster_bootstrap(values, values, {"a": "x", "b": "x", "c": "y"}))

    def test_unequal_groups_use_micro_average_and_sample_whole_group(self):
        left = {"a": 1, "b": 1, "c": 1, "d": 0}
        right = {"a": 0, "b": 0, "c": 0, "d": 1}
        groups = {"a": "large", "b": "large", "c": "large", "d": "small"}
        result = cluster_bootstrap(left, right, groups)
        self.assertEqual(result["difference"], .5)  # macro group averaging would give zero
        self.assertEqual((result["ci_low"], result["ci_high"]), (-1, 1))
        reverse = cluster_bootstrap(right, left, groups)
        self.assertEqual(reverse["difference"], -.5)

    def test_single_group_has_no_sampling_interval(self):
        result = cluster_bootstrap({"a": 1}, {"a": 0}, {"a": "g"})
        self.assertIsNone(result["ci_low"])

    def test_missing_pair_or_missing_group_rejected(self):
        for right, groups in (({"b": 1}, {"a": "g"}), ({"a": 1}, {})):
            with self.assertRaises(ValueError):
                cluster_bootstrap({"a": 1}, right, groups)


class PairIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.fixture = score_fixtures.ScoreIntegrityTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        f.write()
        self.other = f.root / "other.jsonl"
        meta = copy.deepcopy(f.meta)
        meta["run_id"] = "second-run"
        records = copy.deepcopy(f.recs)
        for row in records:
            row["run_id"] = meta["run_id"]
        self.other.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        self.other.with_suffix(".meta.json").write_text(json.dumps(meta), encoding="utf-8")
        self.group = f.root / "groups.json"
        self.manifest = {"schema_version": 1, "status": "frozen", "content_hashes": f.meta["content_hashes"],
                         "items": [{"item_id": it["id"], "group_id": "g" + str(i // 2)} for i, it in enumerate(f.items)]}
        self.group.write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_valid_pair_and_no_intersection_only_comparison(self):
        result = compare_files([self.fixture.run, self.other], self.group)
        self.assertEqual(result["comparisons"][0]["difference"], 0)
        self.other.write_text("\n".join(self.other.read_text().splitlines()[:-1]) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "missing=1"):
            compare_files([self.fixture.run, self.other], self.group)

    def test_candidate_groups_require_explicit_diagnostic_flag(self):
        self.manifest["status"] = "candidate_not_frozen"
        self.group.write_text(json.dumps(self.manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not frozen"):
            compare_files([self.fixture.run, self.other], self.group)
        result = compare_files([self.fixture.run, self.other], self.group, allow_candidate=True)
        self.assertEqual(result["status"], "diagnostic_candidate_groups")

    def test_changed_prompt_or_image_encoding_rejected(self):
        from eval_common import hash_json
        meta_path = self.other.with_suffix(".meta.json")
        original = json.loads(meta_path.read_text())
        for field, value in (("prompt", {"system": "different"}), ("image_encoding", {"quality": 20})):
            with self.subTest(field=field):
                meta = copy.deepcopy(original)
                meta["config"][field] = value
                meta["config_hash"] = hash_json(meta["config"])
                meta_path.write_text(json.dumps(meta), encoding="utf-8")
                records = [json.loads(line) for line in self.other.read_text().splitlines()]
                for record in records:
                    record["config_hash"] = meta["config_hash"]
                self.other.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "common input protocol"):
                    compare_files([self.fixture.run, self.other], self.group)

    def test_group_unknown_duplicate_and_cross_split_rejected(self):
        for change in ("unknown", "duplicate", "cross_split"):
            with self.subTest(change=change):
                m = copy.deepcopy(self.manifest)
                items = copy.deepcopy(self.fixture.items)
                if change == "unknown":
                    m["items"][0]["item_id"] = "unknown"
                elif change == "duplicate":
                    m["items"].append(m["items"][0])
                else:
                    items[0]["split"] = "dev"
                self.group.write_text(json.dumps(m), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_groups(self.group, items)


if __name__ == "__main__":
    unittest.main()
