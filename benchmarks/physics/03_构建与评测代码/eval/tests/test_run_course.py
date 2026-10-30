"""The course launcher validates every full scope before any paid work."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api_client import effective_settings
from eval_common import PARSER_VERSION, PROTOCOL_VERSION, hash_json, item_content_hash
from run_course import main
from run_eval import model_config


class CourseLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data.jsonl"
        self.providers = self.root / "providers.json"
        self.manifest = self.root / "release.json"
        self.items = [{"id": f"q{i}", "question": "question", "A": "a", "B": "b", "C": "c", "D": "d",
                       "answer": "A", "split": split, "figure_level": "none"}
                      for i, split in enumerate(("dev", "test", "recent"))]
        Image.new("RGB", (20, 20), "white").save(self.root / "image.png")
        self.items[1].update(figure_level="required", figure_path="image.png")
        self.data.write_text("".join(json.dumps(it) + "\n" for it in self.items), encoding="utf-8")
        self.config = {"defaults": {}, "providers": {"fixture": {
            "base_url": "https://example.invalid/v1", "api_key": "private-sentinel",
            "models": [{"name": "vision", "vision": True}, {"name": "text", "vision": False}]}}}
        self.providers.write_text(json.dumps(self.config), encoding="utf-8")
        scopes = []
        for model in self.config["providers"]["fixture"]["models"]:
            provider = self.config["providers"]["fixture"]
            settings = effective_settings({}, provider, model)
            settings["concurrency"] = 1
            cfg = model_config("fixture", provider, model, settings, "zero", False)
            ids = ["q1", "q2"] if model["vision"] else ["q2"]
            scopes.append({"selector": "fixture:" + model["name"], "config_hash": hash_json(cfg),
                           "expected_ids": ids, "expected_n": len(ids), "evaluation_role": cfg["evaluation_role"]})
        self.release = {"schema_version": 1, "status": "frozen", "policy": "course_final_answer_v1",
                        "content_version": "fixture", "annotation_version": "fixture", "split_version": "fixture",
                        "protocol_version": PROTOCOL_VERSION, "parser_version": PARSER_VERSION,
                        "score_target": "final_answer", "question_modification": "none", "reasoning_scored": False,
                        "error_causes_scored": False, "known_limitations": [], "evaluation_ids": ["q1", "q2"],
                        "config_hashes": [s["config_hash"] for s in scopes], "model_scopes": scopes,
                        "content_hashes": {it["id"]: item_content_hash(it, self.root) for it in self.items},
                        "split_by_id": {it["id"]: it["split"] for it in self.items}}
        self.save()
        self.args = ["--models", "fixture:vision,fixture:text", "--providers", str(self.providers),
                     "--release-manifest", str(self.manifest), "--data", str(self.data), "--asset-root", str(self.root),
                     "--out-dir", str(self.root / "runs")]

    def save(self):
        self.manifest.write_text(json.dumps(self.release), encoding="utf-8")

    def call(self, extra=()):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = main(self.args + list(extra))
        self.assertNotIn("private-sentinel", output.getvalue())
        return result, output.getvalue()

    def test_default_is_offline_and_covers_both_full_scopes(self):
        with patch("requests.post", side_effect=AssertionError("network forbidden")), patch("run_course.run_eval.main") as runner:
            code, output = self.call()
        self.assertEqual(code, 0, output)
        runner.assert_not_called()
        self.assertFalse((self.root / "runs").exists())
        self.assertIn('"expected_n": 2', output)
        self.assertIn('"expected_n": 1', output)
        self.assertIn('"image_items": 1', output)

    def test_bad_second_scope_prevents_first_execution(self):
        self.release["model_scopes"][1]["expected_ids"] = ["q1", "q2"]
        self.save()
        with patch("run_course.run_eval.main") as runner:
            code, _ = self.call(["--execute"])
        self.assertEqual(code, 2)
        runner.assert_not_called()

    def test_execute_hands_distinct_scopes_to_existing_runner(self):
        with patch("run_course.run_eval.main", return_value=0) as runner:
            code, output = self.call(["--execute"])
        self.assertEqual(code, 0, output)
        self.assertEqual(runner.call_count, 2)
        calls = [call.args[0] for call in runner.call_args_list]
        self.assertEqual([c[c.index("--ids") + 1] for c in calls], ["q1,q2", "q2"])
        self.assertTrue(all(c[c.index("--concurrency") + 1] == "1" for c in calls))
        self.assertTrue(all(c[c.index("--split") + 1] == "all" for c in calls))

    def test_content_drift_and_duplicate_scopes_block_execution(self):
        self.release["content_hashes"]["q1"] = "changed"
        self.save()
        with patch("run_course.run_eval.main") as runner:
            self.assertEqual(self.call(["--execute"])[0], 2)
        runner.assert_not_called()
        self.release["model_scopes"].append(self.release["model_scopes"][0])
        self.save()
        self.assertEqual(self.call()[0], 2)

    def test_failure_stops_without_automatic_rerun(self):
        with patch("run_course.run_eval.main", return_value=3) as runner:
            self.assertEqual(self.call(["--execute"])[0], 3)
        self.assertEqual(runner.call_count, 1)


if __name__ == "__main__":
    unittest.main()
