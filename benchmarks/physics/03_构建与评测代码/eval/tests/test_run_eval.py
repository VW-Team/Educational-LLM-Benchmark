"""Offline regression tests for evaluation startup, resumption, and API failures.

Run from the physics directory:
    python -m unittest discover -s eval/tests -p test_run_eval.py -v

Every fixture is temporary. The subprocess harness disables HTTP even if a
regression accidentally bypasses --mock or preflight validation.
"""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from PIL import Image


EVAL_DIR = Path(__file__).resolve().parents[1]
RUNNER = EVAL_DIR / "run_eval.py"
SENTINEL_KEY = "offline-fixture-secret-key-never-print"
NETWORK_MARKER = "OFFLINE_TEST_BLOCKED_NETWORK"
OFFLINE_HARNESS = """
import runpy, sys, requests
def blocked(*args, **kwargs):
    print('OFFLINE_TEST_BLOCKED_NETWORK', file=sys.stderr)
    raise RuntimeError('HTTP is disabled by the offline test harness')
requests.sessions.Session.request = blocked
requests.post = blocked
path = sys.argv.pop(1)
sys.argv[0] = path
sys.path.insert(0, __import__('os').path.dirname(path))
runpy.run_path(path, run_name='__main__')
"""


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


class RunnerFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="physics-runner-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "data").mkdir()
        (self.root / "assets").mkdir()
        self.out = self.root / "runs"
        self.data = self.root / "data" / "physics_mcq.jsonl"
        self.providers = self.root / "providers.json"
        self.picture = self.root / "assets" / "diagram.png"
        Image.new("RGB", (12, 10), "white").save(self.picture)
        self.items = [self.item(i) for i in range(1, 6)]
        self.items[1].update(figure_level="required", figure_path="assets/diagram.png")
        self.items[2].update(figure_level="auxiliary", figure_path="assets/diagram.png")
        self.items[3].update(figure_level="required", options_image="assets/diagram.png",
                             **{letter: "" for letter in "ABCD"})
        self.items[4]["split"] = "test"
        self.config = {
            "defaults": {
                "temperature": 0, "max_tokens": 128, "timeout_s": 2,
                "retries": 0, "concurrency": 1, "max_image_side": 1024,
            },
            "providers": {
                "local": {
                    "base_url": "https://fixture.invalid/v1",
                    "api_key": SENTINEL_KEY,
                    "models": [
                        {"name": "vision-model", "vision": True},
                        {"name": "text-model", "vision": False},
                    ],
                },
            },
        }
        self.write_data()
        self.write_config()

    @staticmethod
    def item(number):
        return {
            "id": f"phy-{9000 + number:04d}",
            "question": f"第 {number} 道物理题：下列说法正确的是？",
            "A": "选项甲", "B": "选项乙", "C": "选项丙", "D": "选项丁",
            "answer": "A", "answer_index": 0, "split": "dev",
            "figure_level": "none", "figure_path": "", "options_image": "",
            "cognitive": "应用推理", "topic": "机械运动", "domain": "运动和力",
            "knowledge_points": ["PHY-8A-01-01"], "grade": "八年级",
            "year": 2022, "source_type": "教辅", "paper": "离线测试卷",
        }

    def write_data(self):
        self.data.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in self.items), encoding="utf-8")

    def write_config(self):
        self.providers.write_text(json.dumps(self.config, ensure_ascii=False), encoding="utf-8")

    def args(self, *, use_mock=True, models="local:vision-model"):
        args = ["--data", str(self.data), "--providers", str(self.providers),
                "--out-dir", str(self.out)]
        if use_mock:
            args.append("--mock")
        if models is not None:
            args += ["--models", models]
        return args

    def cli(self, args, expect=0):
        result = subprocess.run(
            [sys.executable, "-c", OFFLINE_HARNESS, str(RUNNER), *args],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8",
            timeout=25,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        output = result.stdout + result.stderr
        self.assertNotIn(NETWORK_MARKER, output, "unexpected real HTTP attempt: " + output)
        self.assertNotIn(SENTINEL_KEY, output)
        if expect == 0:
            self.assertEqual(result.returncode, 0, output)
        elif expect is not None:
            self.assertNotEqual(result.returncode, 0, output)
        return result

    def new_run(self, extra=(), **kwargs):
        before = set(self.out.glob("*.jsonl")) if self.out.exists() else set()
        self.cli(self.args(**kwargs) + list(extra))
        created = set(self.out.glob("*.jsonl")) - before
        self.assertEqual(len(created), 1)
        return created.pop()

    @staticmethod
    def meta_path(run):
        return run.with_suffix(".meta.json")

    def read_meta(self, run):
        return json.loads(self.meta_path(run).read_text(encoding="utf-8"))

    def assert_no_runs(self):
        self.assertEqual(list(self.out.glob("*.jsonl")), [])
        self.assertEqual(list(self.out.glob("*.meta.json")), [])

    def load_runner(self):
        # Each in-process test receives a fresh module and no persistent patches.
        sys.path.insert(0, str(EVAL_DIR))
        self.addCleanup(lambda: sys.path.remove(str(EVAL_DIR)))
        spec = importlib.util.spec_from_file_location("offline_runner_under_test", RUNNER)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        self.addCleanup(lambda: sys.modules.pop(spec.name, None))
        spec.loader.exec_module(module)
        return module

    def invoke_main(self, runner, args, response):
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(runner, "call_api", side_effect=response) as call:
            with mock.patch("requests.post", side_effect=AssertionError("real network forbidden")):
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    try:
                        rc = runner.main(args)
                    except SystemExit as exc:
                        rc = exc.code
        output = stdout.getvalue() + stderr.getvalue()
        self.assertNotIn(SENTINEL_KEY, output)
        return rc or 0, call, output


class RunnerCLITests(RunnerFixture):
    def test_complete_run_default_dev_and_idempotent_resume(self):
        run = self.new_run()
        records = read_jsonl(run)
        expected = [item["id"] for item in self.items if item["split"] == "dev"]
        self.assertCountEqual([r["item_id"] for r in records], expected)
        meta = self.read_meta(run)
        self.assertEqual(meta["schema_version"], 2)
        self.assertCountEqual(meta["expected_ids"], expected)
        self.assertEqual(set(meta["content_hashes"]), set(expected))
        self.assertEqual(set(meta["input_hashes"]), set(expected))
        self.assertEqual(meta["split_by_id"], {item_id: "dev" for item_id in expected})
        self.assertTrue(meta["config_hash"])
        before = run.read_bytes()
        self.cli(["--resume", str(run)])
        self.assertEqual(before, run.read_bytes(), "resuming a complete run must not add draws")

    def test_successive_runs_never_overwrite(self):
        first = self.new_run(["--limit", "1"])
        before = first.read_bytes()
        second = self.new_run(["--limit", "1"])
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), before)
        self.assertTrue(self.meta_path(first).exists())
        self.assertTrue(self.meta_path(second).exists())

    def test_incomplete_run_resumes_only_missing_ids(self):
        run = self.new_run()
        lines = run.read_bytes().splitlines(keepends=True)
        kept = b"".join(lines[:-1])
        missing = json.loads(lines[-1])["item_id"]
        run.write_bytes(kept)
        self.cli(["--resume", str(run)])
        self.assertTrue(run.read_bytes().startswith(kept))
        rows = read_jsonl(run)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[-1]["item_id"], missing)
        self.assertEqual(len({r["item_id"] for r in rows}), 4)

    def test_annotation_only_changes_allow_resume(self):
        run = self.new_run()
        before = run.read_bytes()
        self.items[0].update(topic="人工修订主题", knowledge_points=["reviewed-point"],
                             cognitive="基础记忆", grade="九年级", domain="人工修订领域")
        self.write_data()
        self.cli(["--resume", str(run)])
        self.assertEqual(run.read_bytes(), before)

    def test_question_option_and_answer_changes_refuse_resume(self):
        for field, value in [("question", "被改变的题目"), ("A", "被改变的选项"), ("answer", "B")]:
            with self.subTest(field=field):
                run = self.new_run(["--limit", "1"])
                original = copy.deepcopy(self.items[0])
                before = run.read_bytes()
                self.items[0][field] = value
                if field == "answer":
                    self.items[0]["answer_index"] = 1
                self.write_data()
                self.cli(["--resume", str(run)], expect=1)
                self.assertEqual(run.read_bytes(), before)
                self.items[0] = original
                self.write_data()

    def test_image_content_change_refuses_resume(self):
        run = self.new_run(["--ids", self.items[1]["id"]])
        before = run.read_bytes()
        Image.new("RGB", (12, 10), "black").save(self.picture)
        self.cli(["--resume", str(run)], expect=1)
        self.assertEqual(run.read_bytes(), before)

    def test_split_change_refuses_resume(self):
        run = self.new_run(["--limit", "1"])
        self.items[0]["split"] = "test"
        self.write_data()
        self.cli(["--resume", str(run)], expect=1)

    def test_effective_config_change_refuses_resume(self):
        run = self.new_run(["--limit", "1"])
        self.config["defaults"]["temperature"] = 0.5
        self.write_config()
        self.cli(["--resume", str(run)], expect=1)

    def test_credential_rotation_allows_resume_without_exposing_new_key(self):
        run = self.new_run(["--limit", "1"])
        original = run.read_bytes()
        replacement_key = "offline-rotated-credential-never-print"
        self.config["providers"]["local"]["api_key"] = replacement_key
        self.write_config()
        result = self.cli(["--resume", str(run)])
        self.assertEqual(run.read_bytes(), original)
        self.assertNotIn(replacement_key, result.stdout + result.stderr)
        self.assertNotIn(replacement_key, self.meta_path(run).read_text(encoding="utf-8"))

    def test_endpoint_or_model_generation_change_refuses_resume(self):
        original = copy.deepcopy(self.config)
        for change in ["endpoint", "generation"]:
            with self.subTest(change=change):
                run = self.new_run(["--limit", "1"])
                before = run.read_bytes()
                provider = self.config["providers"]["local"]
                if change == "endpoint":
                    provider["base_url"] = "https://other-fixture.invalid/v2"
                else:
                    provider["models"][0]["generation"] = {"enable_thinking": True}
                self.write_config()
                self.cli(["--resume", str(run)], expect=1)
                self.assertEqual(run.read_bytes(), before)
                self.config = copy.deepcopy(original)
                self.write_config()

    def test_explicit_resume_condition_conflicts_refused(self):
        run = self.new_run(["--limit", "1"])
        for extra in [["--styles", "cot"], ["--split", "test"], ["--models", "local:text-model"]]:
            with self.subTest(extra=extra):
                self.cli(["--resume", str(run), *extra], expect=1)

    def test_corrupt_trailing_line_is_preserved(self):
        run = self.new_run(["--limit", "1"])
        damaged = run.read_bytes() + b'{"item_id":"broken"'
        run.write_bytes(damaged)
        self.cli(["--resume", str(run)], expect=1)
        self.assertEqual(run.read_bytes(), damaged)

    def test_duplicate_answer_record_is_rejected(self):
        run = self.new_run(["--limit", "1"])
        damaged = run.read_bytes() * 2
        run.write_bytes(damaged)
        self.cli(["--resume", str(run)], expect=1)
        self.assertEqual(run.read_bytes(), damaged)

    def test_missing_image_fails_before_any_run(self):
        self.picture.unlink()
        self.cli(self.args(), expect=1)
        self.assert_no_runs()

    def test_corrupt_image_fails_before_any_run(self):
        self.picture.write_bytes(b"this is not an image")
        self.cli(self.args(), expect=1)
        self.assert_no_runs()

    def test_image_required_without_any_image_reference_fails(self):
        self.items[1]["figure_path"] = ""
        self.write_data()
        self.cli(self.args(), expect=1)
        self.assert_no_runs()

    def test_incomplete_options_and_duplicate_ids_fail_preflight(self):
        original = copy.deepcopy(self.items)
        for problem in ["options", "duplicate"]:
            with self.subTest(problem=problem):
                self.items = copy.deepcopy(original)
                if problem == "options":
                    self.items[0]["C"] = ""
                else:
                    self.items[1]["id"] = self.items[0]["id"]
                self.write_data()
                self.cli(self.args(), expect=1)
                self.assert_no_runs()

    def test_invalid_requested_style_model_or_id_fails_preflight(self):
        for extra in [["--styles", "few"], ["--styles", "zero,typo"],
                      ["--models", "local:vision-model,local:typo"], ["--ids", "phy-missing"]]:
            with self.subTest(extra=extra):
                self.cli(self.args() + extra, expect=1)
                self.assert_no_runs()

    def test_all_selected_model_configs_validate_before_first_run(self):
        self.config["providers"]["local"]["models"][1]["vision"] = "false"
        self.write_config()
        self.cli(self.args(models="local:vision-model,local:text-model"), expect=1)
        self.assert_no_runs()

    def test_all_selected_provider_endpoints_validate_before_first_run(self):
        bad_provider = copy.deepcopy(self.config["providers"]["local"])
        bad_provider["base_url"] = "https://fixture.invalid/v1?unsupported_query=1"
        self.config["providers"]["bad"] = bad_provider
        self.write_config()
        self.cli(self.args(models="local:vision-model,bad:vision-model"), expect=1)
        self.assert_no_runs()

    def test_real_run_requires_explicit_model_selection(self):
        self.cli(self.args(use_mock=False, models=None) + ["--limit", "1"], expect=1)
        self.assert_no_runs()

    def test_retry_errors_requires_resume(self):
        self.cli(self.args() + ["--retry-errors"], expect=1)
        self.assert_no_runs()

    def test_text_model_automatically_selects_only_none(self):
        run = self.new_run(models="local:text-model")
        self.assertEqual([r["item_id"] for r in read_jsonl(run)], [self.items[0]["id"]])

    def test_text_model_explicit_image_id_refused(self):
        self.cli(self.args(models="local:text-model") + ["--ids", self.items[1]["id"]], expect=1)
        self.assert_no_runs()

    def test_figure_level_filter(self):
        run = self.new_run(["--figure-level", "required,auxiliary"])
        self.assertCountEqual([r["item_id"] for r in read_jsonl(run)], [r["id"] for r in self.items[1:4]])

    def test_explicit_asset_root_works_with_external_data_location(self):
        moved = self.root / "other" / "nested" / self.data.name
        moved.parent.mkdir(parents=True)
        moved.write_bytes(self.data.read_bytes())
        self.data = moved
        run = self.new_run(["--asset-root", str(self.root), "--ids", self.items[1]["id"]])
        self.assertTrue(read_jsonl(run)[0]["image_used"])

    def test_dry_run_redacts_secrets_images_and_shows_each_model(self):
        result = self.cli(self.args(use_mock=False, models="local:vision-model,local:text-model") + ["--dry-run"])
        self.assertIn("vision-model", result.stdout)
        self.assertIn("text-model", result.stdout)
        self.assertNotIn("base64,", result.stdout + result.stderr)
        self.assertNotIn(SENTINEL_KEY, result.stdout + result.stderr)
        self.assert_no_runs()


class RunnerResponseTests(RunnerFixture):
    def test_real_test_requires_release_before_requests_or_files(self):
        runner = self.load_runner()
        rc, call, output = self.invoke_main(
            runner, self.args(use_mock=False) + ["--split", "test"],
            lambda *a, **kw: self.fail("non-dev request escaped release gate"))
        self.assertEqual(rc, 2, output)
        self.assertIn("--release-manifest", output)
        self.assertEqual(call.call_count, 0)
        self.assert_no_runs()

    def test_release_gate_validation_and_resume_digest_are_enforced(self):
        runner = self.load_runner()
        gate = {"path": "fixture-release.json", "sha256": "first"}
        with mock.patch.object(runner, "check_release", return_value=gate) as check:
            rc, call, output = self.invoke_main(
                runner, self.args(use_mock=False) + ["--split", "test", "--release-manifest", "fixture-release.json"],
                lambda *a, **kw: {"ok": True, "content": "A", "finish": "stop", "usage": {}})
        self.assertEqual(rc, 0, output)
        self.assertEqual(check.call_args.args[1], "fixture-release.json")
        run = next(self.out.glob("*.jsonl"))
        self.assertEqual(self.read_meta(run)["release_gate"], gate)
        before = run.read_bytes()
        with mock.patch.object(runner, "check_release", return_value={**gate, "sha256": "changed"}):
            rc, call, output = self.invoke_main(
                runner, ["--resume", str(run)], lambda *a, **kw: self.fail("changed release resumed"))
        self.assertEqual(rc, 2, output)
        self.assertEqual(call.call_count, 0)
        self.assertEqual(run.read_bytes(), before)

    def test_only_explicit_final_choice_is_parsed(self):
        runner = self.load_runner()
        for text, style, expected in [
            ("A", "zero", "A"), (" \nD\n ", "zero", "D"),
            ("A 或 B", "zero", ""), ("答案：A 或 B", "zero", ""),
            ("分析中提到 A，最终选 B。", "zero", ""),
            ("先排除 A、C。\n答案：B", "cot", "B"),
            ("答案：A 或 B", "cot", ""),
            ("答案：A\n但也可能选 B", "cot", ""),
            ("分析得出 B", "cot", ""), ("", "cot", ""),
        ]:
            with self.subTest(text=text, style=style):
                self.assertEqual(runner.parse_pred(text, style), expected)

    def test_full_output_is_saved_and_reasoning_is_not_used_as_final_answer(self):
        runner = self.load_runner()
        long_final = "完整推理文本。" * 600 + "\n答案：A"
        replies = iter([
            {"ok": True, "content": long_final, "finish": "stop", "usage": {}},
            {"ok": True, "content": "", "reasoning_content": "答案：A", "finish": "stop", "usage": {}},
        ])
        rc, call, output = self.invoke_main(
            runner, self.args(use_mock=False) + ["--limit", "2", "--styles", "cot"],
            lambda *a, **kw: next(replies),
        )
        self.assertEqual(call.call_count, 2)
        rows = read_jsonl(next(self.out.glob("*.jsonl")))
        self.assertCountEqual([row["raw"] for row in rows], [long_final, ""])
        answered = next(row for row in rows if row["raw"])
        empty_final = next(row for row in rows if not row["raw"])
        self.assertEqual(answered["pred"], "A")
        self.assertEqual(empty_final["status"], "unparseable")
        self.assertEqual(empty_final["pred"], "")

    def test_metadata_exists_before_api_and_requests_exclude_labels(self):
        runner = self.load_runner()
        seen = []

        def response(*args, **kwargs):
            metas = list(self.out.glob("*.meta.json"))
            self.assertEqual(len(metas), 1)
            meta = json.loads(metas[0].read_text(encoding="utf-8"))
            self.assertEqual(meta["schema_version"], 2)
            self.assertEqual(meta["expected_ids"], [self.items[0]["id"]])
            self.assertTrue(meta["content_hashes"])
            self.assertTrue(meta["config_hash"])
            self.assertTrue(meta["input_hashes"])
            serialized = json.dumps(meta, ensure_ascii=False)
            self.assertNotIn(SENTINEL_KEY, serialized)
            messages = kwargs.get("messages", args[4] if len(args) > 4 else None)
            self.assertIsInstance(messages, list)
            request_text = json.dumps(messages, ensure_ascii=False)
            for label in ("应用推理", "机械运动", "运动和力", "离线测试卷", "PHY-8A-01-01"):
                self.assertNotIn(label, request_text)
            self.assertNotIn('"answer"', request_text)
            self.assertNotIn('"gold"', request_text)
            seen.append(meta)
            return {"ok": True, "content": "A", "finish": "stop", "usage": {}}

        rc, call, output = self.invoke_main(runner, self.args(use_mock=False) + ["--limit", "1"], response)
        self.assertEqual(rc, 0, output)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(len(seen), 1)

    def test_api_error_retried_only_with_explicit_flag(self):
        runner = self.load_runner()
        replies = iter([
            {"ok": True, "content": "A", "finish": "stop", "usage": {}},
            {"ok": False, "error": "HTTP 503: offline simulated failure"},
        ])
        rc, call, output = self.invoke_main(runner, self.args(use_mock=False) + ["--limit", "2"], lambda *a, **kw: next(replies))
        self.assertNotEqual(rc, 0, output)
        self.assertEqual(call.call_count, 2)
        run = next(self.out.glob("*.jsonl"))
        original = run.read_bytes()
        rc, call, output = self.invoke_main(runner, ["--resume", str(run)], lambda *a, **kw: self.fail("unexpected retry"))
        self.assertNotEqual(rc, 0, output)
        self.assertEqual(call.call_count, 0)
        self.assertEqual(run.read_bytes(), original)
        rc, call, output = self.invoke_main(
            runner, ["--resume", str(run), "--retry-errors"],
            lambda *a, **kw: {"ok": True, "content": "A", "finish": "stop", "usage": {}},
        )
        self.assertEqual(rc, 0, output)
        self.assertEqual(call.call_count, 1)
        self.assertTrue(run.read_bytes().startswith(original))
        rows = read_jsonl(run)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1]["attempt"], 2)
        self.assertEqual(rows[-1]["item_id"], next(r["item_id"] for r in rows if r["status"] == "api_error"))

    def test_unparseable_and_truncated_results_are_not_resampled(self):
        runner = self.load_runner()
        replies = iter([
            {"ok": True, "content": "A 或 B", "finish": "stop", "usage": {}},
            {"ok": True, "content": "A", "finish": "length", "usage": {}},
        ])
        rc, call, output = self.invoke_main(runner, self.args(use_mock=False) + ["--limit", "2"], lambda *a, **kw: next(replies))
        self.assertEqual(call.call_count, 2)
        run = next(self.out.glob("*.jsonl"))
        rows = read_jsonl(run)
        self.assertCountEqual([r["status"] for r in rows], ["unparseable", "truncated"])
        self.assertTrue(all(not r.get("pred") for r in rows))
        original = run.read_bytes()
        rc, call, output = self.invoke_main(runner, ["--resume", str(run), "--retry-errors"], lambda *a, **kw: self.fail("terminal response was re-sampled"))
        self.assertEqual(call.call_count, 0)
        self.assertEqual(run.read_bytes(), original)

    def test_malformed_successful_response_is_terminal_and_preserved(self):
        runner = self.load_runner()
        raw_response = {"choices": [{"message": {"content": [{"type": "text", "text": "A"}]},
                                     "finish_reason": "stop"}]}
        malformed = {
            "ok": False, "error_type": "response_format",
            "error": "message.content must be a string or null",
            "content": [{"type": "text", "text": "A"}], "finish": "stop",
            "reasoning_content": "答案：A", "response_json": raw_response,
        }
        rc, call, output = self.invoke_main(
            runner, self.args(use_mock=False) + ["--limit", "1"], lambda *a, **kw: malformed,
        )
        self.assertEqual(call.call_count, 1)
        run = next(self.out.glob("*.jsonl"))
        saved = read_jsonl(run)[0]
        self.assertEqual(saved["status"], "unparseable")
        self.assertEqual(saved["pred"], "")
        self.assertEqual(saved["error_type"], "response_format")
        self.assertEqual(saved["response_json"], raw_response)
        original = run.read_bytes()
        rc, call, output = self.invoke_main(
            runner, ["--resume", str(run), "--retry-errors"],
            lambda *a, **kw: self.fail("malformed successful response was re-sampled"),
        )
        self.assertEqual(call.call_count, 0)
        self.assertEqual(run.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
