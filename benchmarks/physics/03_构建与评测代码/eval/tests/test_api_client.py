import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api_client import call_api, effective_settings
import requests


def response(status=200, content="B", *, body=None, finish="stop", headers=None):
    result = Mock(status_code=status, headers=headers or {})
    result.json.return_value = body if body is not None else {
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 1},
        "model": "model-snapshot", "id": "request-1", "system_fingerprint": "fp-1",
    }
    return result


class SettingsTests(unittest.TestCase):
    def test_layering_and_null_deletion_do_not_mutate_inputs(self):
        defaults = {"temperature": 0, "max_tokens": 512, "concurrency": 8}
        provider = {"generation": {"max_tokens": 600, "thinking": {"type": "disabled"}}}
        model = {"temperature": 1, "generation": {"temperature": None, "max_tokens": 800}, "concurrency": 2}
        original = copy.deepcopy([defaults, provider, model])
        result = effective_settings(defaults, provider, model)
        self.assertEqual(result["generation"], {"max_tokens": 800, "thinking": {"type": "disabled"}})
        self.assertEqual(result["concurrency"], 2)
        self.assertEqual(original, [defaults, provider, model])

    def test_protected_fields_rejected_even_null(self):
        for name in ("model", "messages", "stream", "headers", "api_key", "extra_body"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                effective_settings({}, {}, {"generation": {name: None}})

    def test_invalid_types_ranges_and_nonfinite_values(self):
        for layer in ({"retries": -1}, {"timeout_s": 0}, {"concurrency": True},
                      {"max_image_side": "1024"}, {"temperature": float("nan")},
                      {"max_tokens": 0}, {"temperature": "0"}, {"generation": []},
                      {"generation": {"enable_thinking": "false"}},
                      {"generation": {"thinking": {"type": "no"}}}, {"generation": {"n": 2}}):
            with self.subTest(layer=layer), self.assertRaises(ValueError):
                effective_settings({}, {}, layer)

    def test_example_config_is_valid_with_no_credentials(self):
        path = Path(__file__).resolve().parents[1] / "providers.example.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(config["providers"]), 3)
        for p in config["providers"].values():
            self.assertEqual(p["api_key"], "")
            self.assertTrue(p["api_key_env"])
            for m in p["models"]:
                effective_settings(config["defaults"], p, m)
                self.assertTrue(m["vision"])


class ApiTests(unittest.TestCase):
    def invoke(self, retries=3, cfg=None):
        return call_api("test", "https://provider.example/v1", "secret-credential",
                        "requested-model", [{"role": "user", "content": "题目"}],
                        cfg or effective_settings({}, {}, {}), retries)

    @patch("api_client.requests.post")
    def test_reasoning_is_never_used_as_answer(self, post):
        post.return_value = response(body={"choices": [{"message": {"content": None, "reasoning_content": "答案 B"},
                                                       "finish_reason": "stop"}]})
        actual = self.invoke()
        self.assertTrue(actual["ok"])
        self.assertEqual(actual["content"], "")
        self.assertEqual(actual["reasoning_content"], "答案 B")
        self.assertEqual(actual["attempts"], 1)

    @patch("api_client.requests.post")
    def test_long_content_and_truncation_are_preserved_without_retry(self, post):
        content = "这是一段很长的最终输出。" * 500 + "\n答案：C"
        post.return_value = response(content=content, finish="length")
        actual = self.invoke()
        self.assertEqual(actual["content"], content)
        self.assertEqual(actual["finish"], "length")
        self.assertEqual(actual["returned_model"], "model-snapshot")
        self.assertEqual(actual["request_id"], "request-1")
        self.assertEqual(actual["system_fingerprint"], "fp-1")
        self.assertEqual(actual["attempt_history"][0]["usage"]["prompt_tokens"], 40)
        self.assertEqual(post.call_count, 1)
        payload = post.call_args.kwargs["json"]
        self.assertFalse(payload["stream"])
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    @patch("api_client.time.sleep")
    @patch("api_client.requests.post")
    def test_transient_http_retries_are_audited_and_last_attempt_does_not_sleep(self, post, sleep):
        post.side_effect = [response(429, body={"error": {"code": "rate_limit"}}, headers={"Retry-After": "2"}),
                            response(503, body={"error": {"code": "busy"}}), response()]
        actual = self.invoke(retries=2)
        self.assertTrue(actual["ok"])
        self.assertEqual(actual["attempts"], 3)
        self.assertEqual(len(actual["errors"]), 2)
        self.assertEqual(len(actual["attempt_history"]), 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(sleep.call_args_list[0].args, (2.0,))

    @patch("api_client.time.sleep")
    @patch("api_client.requests.post")
    def test_exhausted_retry_and_permanent_http_failures(self, post, sleep):
        post.return_value = response(500)
        actual = self.invoke(retries=1)
        self.assertFalse(actual["ok"])
        self.assertEqual(actual["attempts"], 2)
        self.assertEqual(sleep.call_count, 1)
        for status in (301, 400, 401, 403, 404, 413, 422):
            post.reset_mock(); sleep.reset_mock()
            post.return_value = response(status)
            actual = self.invoke()
            self.assertEqual(actual["attempts"], 1)
            sleep.assert_not_called()

    @patch("api_client.time.sleep")
    @patch("api_client.requests.post")
    def test_network_retry_and_ssl_permanent(self, post, sleep):
        post.side_effect = [requests.Timeout("timeout"), response()]
        self.assertTrue(self.invoke()["ok"])
        self.assertEqual(sleep.call_count, 1)
        post.side_effect = requests.exceptions.SSLError("certificate failed")
        sleep.reset_mock()
        actual = self.invoke()
        self.assertEqual(actual["attempts"], 1)
        sleep.assert_not_called()

    @patch("api_client.requests.post")
    def test_malformed_json_or_shape_do_not_retry(self, post):
        post.return_value = response(body={"choices": []})
        actual = self.invoke()
        self.assertEqual(actual["error_type"], "response_format")
        self.assertEqual(actual["attempts"], 1)
        post.return_value.json.side_effect = ValueError("bad JSON")
        self.assertEqual(self.invoke()["error_type"], "response_format")

    @patch("api_client.requests.post")
    def test_invalid_content_is_preserved_as_diagnostic_not_coerced(self, post):
        value = [{"type": "text", "text": "B"}]
        post.return_value = response(content=value)
        actual = self.invoke()
        self.assertFalse(actual["ok"])
        self.assertEqual(actual["content"], value)
        self.assertEqual(actual["error_type"], "response_format")

    @patch("api_client.requests.post")
    def test_errors_redact_credentials_and_image_payload(self, post):
        image = "data:image/png;base64," + "a" * 300
        post.return_value = response(401, body={"error": {"code": "auth", "message": "secret-credential " + image}})
        dumped = json.dumps(self.invoke())
        self.assertNotIn("secret-credential", dumped)
        self.assertNotIn("a" * 100, dumped)
        self.assertIn("REDACTED", dumped)
        post.side_effect = requests.exceptions.InvalidHeader("Bearer secret-credential")
        self.assertNotIn("secret-credential", json.dumps(self.invoke()))

    @patch("api_client.requests.post")
    @patch("api_client.time.sleep")
    def test_root_gateway_error_is_reported_without_retry(self, sleep, post):
        message = ("The product is not activated, please confirm that you have "
                   "activated products and try again after activation.")
        post.return_value = response(400, body={"code": "InvalidParameter", "message": message,
                                              "request_id": "gateway-request-1"})
        actual = self.invoke()
        self.assertFalse(actual["ok"])
        self.assertEqual(actual["error_type"], "http_error")
        self.assertEqual(actual["error"], "HTTP 400: InvalidParameter | " + message)
        self.assertEqual(actual["request_id"], "gateway-request-1")
        self.assertEqual(actual["attempts"], 1)
        self.assertFalse(actual["attempt_history"][0]["retryable"])
        post.assert_called_once()
        sleep.assert_not_called()

    @patch("api_client.requests.post")
    def test_root_error_redacts_secrets_and_ignores_other_body_fields(self, post):
        image = "data:image/png;base64," + "a" * 300
        post.return_value = response(400, body={
            "code": "InvalidParameter", "message": "secret-credential " + image,
            "request_body": "private-prompt-marker", "html": "<html>private-html-marker</html>",
        })
        dumped = json.dumps(self.invoke())
        for private in ("secret-credential", "a" * 100, "private-prompt-marker", "private-html-marker"):
            self.assertNotIn(private, dumped)
        self.assertIn("REDACTED_KEY", dumped)
        self.assertIn("REDACTED_IMAGE", dumped)

    @patch("api_client.requests.post")
    def test_unstructured_gateway_errors_do_not_leak_body(self, post):
        for body in ("<html>private-body-marker</html>",
                     {"code": "BadRequest", "message": {"prompt": "private-body-marker"}},
                     {"code": {"prompt": "private-body-marker"}, "message": "Bad request"},
                     {"body": "private-body-marker"}):
            with self.subTest(body=body):
                post.return_value = response(400, body=body)
                actual = self.invoke()
                self.assertEqual(actual["error"], "HTTP 400: no structured error details")
                self.assertNotIn("private-body-marker", json.dumps(actual))
        post.return_value = response(400)
        post.return_value.json.side_effect = ValueError("private-body-marker")
        post.return_value.text = "<html>private-body-marker</html>"
        self.assertNotIn("private-body-marker", json.dumps(self.invoke()))

    @patch("api_client.requests.post")
    def test_payload_protected_on_direct_calls_and_invalid_url(self, post):
        cfg = effective_settings({}, {}, {})
        cfg["generation"]["stream"] = True
        with self.assertRaises(ValueError):
            self.invoke(cfg=cfg)
        with self.assertRaises(ValueError):
            call_api("x", "https://key@provider.example/v1", "k", "m", [], effective_settings({}, {}, {}), 0)
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
