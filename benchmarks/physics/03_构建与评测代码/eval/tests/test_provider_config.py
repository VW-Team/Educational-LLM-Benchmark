"""Private configuration loading must fail closed without echoing credentials."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from provider_config import default_providers_path, load_provider_config
from run_eval import credentials, main


class ProviderConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = {"defaults": {}, "providers": {"test": {
            "base_url": "https://example.invalid/v1", "api_key": "secret-sentinel",
            "api_key_env": "PHYSICS_YAML_TEST_KEY",
            "models": [{"name": "model", "vision": True}]}}}

    def write(self, text, suffix=".yaml"):
        path = self.root / ("providers" + suffix)
        path.write_text(text, encoding="utf-8-sig")
        return path

    def test_yaml_json_compatible_and_environment_priority(self):
        import yaml
        for suffix, text in ((".yaml", yaml.safe_dump(self.config)), (".json", json.dumps(self.config))):
            loaded = load_provider_config(self.write(text, suffix))
            self.assertEqual(loaded, self.config)
            with patch.dict("os.environ", {"PHYSICS_YAML_TEST_KEY": "environment-sentinel"}):
                self.assertEqual(credentials(loaded["providers"]["test"]), "environment-sentinel")

    def test_default_prefers_yaml_and_falls_back_json(self):
        path = self.write("{}", ".json")
        self.assertEqual(default_providers_path(self.root), path)
        path = self.write("{}")
        self.assertEqual(default_providers_path(self.root), path)

    def test_duplicate_keys_tags_recursion_and_malformed_never_echo(self):
        cases = [("api_key: secret-sentinel\napi_key: replacement", ".yaml"),
                 ('{"api_key":"secret-sentinel","api_key":"replacement"}', ".json"),
                 ('defaults: {api_key: secret-sentinel, api_key: replacement}', ".yaml"),
                 ('api_key: [secret-sentinel', ".yaml"),
                 ('!!python/object/apply:os.system [secret-sentinel]', ".yaml"),
                 ('defaults: &x {child: *x, api_key: secret-sentinel}', ".yaml")]
        for text, suffix in cases:
            with self.subTest(text=text):
                with self.assertRaises(ValueError) as ctx:
                    load_provider_config(self.write(text, suffix))
                self.assertNotIn("secret-sentinel", str(ctx.exception))

    def test_nonstring_key_secret_and_wrong_structure_rejected(self):
        import yaml
        for bad in ([], {"defaults": {}, "providers": []},
                    {"defaults": {}, "providers": {"test": {**self.config["providers"]["test"], "api_key": 123}}}):
            with self.assertRaises(ValueError):
                load_provider_config(self.write(yaml.safe_dump(bad)))

    def test_dry_run_yaml_never_calls_network_or_prints_key(self):
        import yaml
        data = self.root / "data.jsonl"
        data.write_text(json.dumps({"id": "q1", "question": "test", "A": "a", "B": "b",
            "C": "c", "D": "d", "answer": "A", "answer_index": 0,
            "figure_level": "none", "split": "dev"}) + "\n", encoding="utf-8")
        path = self.write(yaml.safe_dump(self.config))
        output = io.StringIO()
        with patch("requests.post", side_effect=AssertionError("network forbidden")), redirect_stdout(output), redirect_stderr(output):
            result = main(["--dry-run", "--data", str(data), "--providers", str(path)])
        self.assertEqual(result, 0, output.getvalue())
        self.assertNotIn("secret-sentinel", output.getvalue())


if __name__ == "__main__":
    unittest.main()
