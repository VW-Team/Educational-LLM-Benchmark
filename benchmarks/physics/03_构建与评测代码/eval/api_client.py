"""Validated, non-streaming OpenAI-compatible API adapter (no credentials in logs)."""
from __future__ import annotations

import copy
import json
import math
import re
import time
from urllib.parse import quote, urlsplit

import requests

_RUNTIME_DEFAULTS = {"timeout_s": 120, "retries": 3, "concurrency": 8, "max_image_side": 1024}
_GENERATION_DEFAULTS = {"temperature": 0, "max_tokens": 512}
_LEGACY_GENERATION = {
    "temperature", "max_tokens", "max_completion_tokens", "top_p", "top_k", "seed",
    "stop", "presence_penalty", "frequency_penalty", "enable_thinking", "thinking",
    "thinking_budget", "reasoning_effort", "do_sample", "n",
}
_PROTECTED = {"model", "messages", "stream", "api_key", "api_key_env", "base_url", "headers", "extra_body"}


def _number(name, value, lower, upper, *, integer=False, inclusive=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    if integer and not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not math.isfinite(value) or value > upper or (value < lower if inclusive else value <= lower):
        raise ValueError(f"{name} outside allowed range")


def _validate_generation(generation):
    if not isinstance(generation, dict):
        raise ValueError("generation must be an object")
    if _PROTECTED.intersection(generation):
        raise ValueError("generation cannot override model/messages/stream or transport/SDK fields")
    try:
        json.dumps(generation, allow_nan=False)
    except (ValueError, TypeError):
        raise ValueError("generation must contain finite JSON values") from None
    for name in ("temperature", "top_p", "presence_penalty", "frequency_penalty"):
        if name in generation:
            low, high = {"temperature": (0, 2), "top_p": (0, 1),
                         "presence_penalty": (-2, 2), "frequency_penalty": (-2, 2)}[name]
            _number(name, generation[name], low, high)
    for name in ("max_tokens", "max_completion_tokens", "top_k", "thinking_budget"):
        if name in generation:
            _number(name, generation[name], 1, 10_000_000, integer=True)
    if "max_tokens" in generation and "max_completion_tokens" in generation:
        raise ValueError("Set max_tokens or max_completion_tokens, not both (use null to remove inherited value)")
    if "seed" in generation:
        _number("seed", generation["seed"], -(2**63), 2**63 - 1, integer=True)
    for name in ("enable_thinking", "do_sample"):
        if name in generation and not isinstance(generation[name], bool):
            raise ValueError(f"{name} must be boolean")
    if "stop" in generation:
        stop = generation["stop"]
        if not (isinstance(stop, str) or isinstance(stop, list) and all(isinstance(x, str) for x in stop)):
            raise ValueError("stop must be a string or a list of strings")
    if "reasoning_effort" in generation and not isinstance(generation["reasoning_effort"], str):
        raise ValueError("reasoning_effort must be a string")
    if "thinking" in generation:
        value = generation["thinking"]
        if not isinstance(value, dict) or value.get("type") not in ("enabled", "disabled"):
            raise ValueError("thinking must contain type enabled or disabled")
    if "n" in generation and (type(generation["n"]) is not int or generation["n"] != 1):
        raise ValueError("Only n=1 is supported; every item must have one completion")


def effective_settings(defaults, provider_cfg, model_cfg):
    """Merge defaults < provider < model; nested generation overrides legacy fields.

    Each generation object is merged by parameter (a nested parameter such as
    thinking is replaced as a unit). A null generation value deletes inherited
    parameters, e.g. temperature=null omits it from the HTTP payload entirely.
    Runtime options cannot be null. Inputs are never mutated.
    """
    result = dict(_RUNTIME_DEFAULTS)
    generation = dict(_GENERATION_DEFAULTS)
    for label, layer in (("defaults", defaults), ("provider", provider_cfg), ("model", model_cfg)):
        if not isinstance(layer, dict):
            raise ValueError(f"{label} settings must be an object")
        for name in _RUNTIME_DEFAULTS:
            if name in layer:
                result[name] = layer[name]
        nested = layer.get("generation", {})
        if not isinstance(nested, dict):
            raise ValueError(f"{label}.generation must be an object")
        if _PROTECTED.intersection(nested):
            raise ValueError("generation cannot override model/messages/stream or transport/SDK fields")
        overrides = {name: layer[name] for name in _LEGACY_GENERATION if name in layer}
        overrides.update(nested)
        for name, value in overrides.items():
            if value is None:
                generation.pop(name, None)
            else:
                generation[name] = copy.deepcopy(value)
    _number("timeout_s", result["timeout_s"], 0, 3600, inclusive=False)
    _number("retries", result["retries"], 0, 10, integer=True)
    _number("concurrency", result["concurrency"], 1, 128, integer=True)
    _number("max_image_side", result["max_image_side"], 32, 8192, integer=True)
    _validate_generation(generation)
    result["generation"] = generation
    return result


def _safe_text(value, key, limit=None):
    text = str(value)
    if key:
        for secret in {key, quote(key, safe=""), json.dumps(key)[1:-1]}:
            text = text.replace(secret, "[REDACTED_KEY]")
    text = re.sub(r"data:[^\s\"'<>]*;base64,[A-Za-z0-9+/=_\-\s]+", "[REDACTED_IMAGE]", text, flags=re.I)
    text = re.sub(r"(?i)(bearer\s+)[^\s\"',}]+", r"\1[REDACTED_KEY]", text)
    text = re.sub(r"[A-Za-z0-9+/_=-]{120,}", "[REDACTED_LONG_TOKEN]", text)
    return text if limit is None else text[:limit]


def _safe_object(value, key):
    if isinstance(value, dict):
        return {str(k): ("[REDACTED]" if str(k).lower() in {"authorization", "api_key", "api-key", "headers"}
                         else _safe_object(v, key)) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe_object(v, key) for v in value]
    return _safe_text(value, key) if isinstance(value, str) else value


def _response_details(body, headers, key):
    body = body if isinstance(body, dict) else {}
    return {
        "usage": _safe_object(body.get("usage"), key),
        "returned_model": _safe_object(body.get("model"), key),
        "request_id": _safe_object(body.get("id") or body.get("request_id") or
                                    headers.get("x-request-id") or headers.get("request-id"), key),
        "system_fingerprint": _safe_object(body.get("system_fingerprint"), key),
    }


def _error_summary(body, status, key):
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict) and isinstance(body, dict):
        # Some gateways return code/message at the root. Select only scalar
        # error fields, never stringify arbitrary nested objects or the body.
        if isinstance(body.get("code"), (str, int)) and isinstance(body.get("message"), str):
            error = {name: body[name] for name in ("code", "message")}
    if isinstance(error, dict):
        parts = [str(error[x]) for x in ("code", "type", "message") if error.get(x) is not None]
        return _safe_text(f"HTTP {status}: " + " | ".join(parts), key, 1000)
    # Arbitrary HTML/body text can echo the entire prompt and image. Do not log it.
    return f"HTTP {status}: no structured error details"


def _delay(attempt, response=None):
    seconds = min(1.5 * (2 ** (attempt - 1)), 30.0)
    if response is not None:
        try:
            retry_after = float(response.headers.get("Retry-After", 0))
            if math.isfinite(retry_after):
                seconds = max(seconds, min(max(retry_after, 0), 60.0))
        except (TypeError, ValueError):
            pass
    time.sleep(seconds)


def call_api(provider, base_url, key, model, messages, cfg, retries):
    """Return final content separately from reasoning and audited request attempts.

    retries means additional attempts after the first request. Only 408, 429,
    5xx, timeouts and transient connection failures retry. Truncation, refusal,
    malformed successful responses and permanent HTTP failures do not retry.
    No content-based retries are made, avoiding a second chance at an answer.
    """
    del provider  # Provider-specific settings are resolved before dispatch.
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("base_url must be an HTTP(S) API URL without credentials/query/fragment")
    _number("retries", retries, 0, 10, integer=True)
    _number("timeout_s", cfg["timeout_s"], 0, 3600, inclusive=False)
    generation = copy.deepcopy(cfg["generation"])
    _validate_generation(generation)
    payload = {"model": model, "messages": messages, "stream": False, **generation}
    url = base_url.rstrip("/") + "/chat/completions"
    result = {"ok": False, "content": "", "reasoning_content": "", "finish": None,
              "usage": None, "returned_model": None, "request_id": None,
              "system_fingerprint": None, "attempts": 0, "errors": [], "attempt_history": []}
    for attempt in range(1, retries + 2):
        started = time.monotonic()
        response = None
        result["attempts"] = attempt
        # These are fields of the current HTTP response; previous-attempt usage
        # remains in attempt_history and must not masquerade as current usage.
        result.update({"usage": None, "returned_model": None, "request_id": None,
                       "system_fingerprint": None})
        event = {"attempt": attempt}
        retryable = False
        try:
            response = requests.post(url, json=payload, timeout=cfg["timeout_s"],
                                     headers={"Authorization": "Bearer " + key,
                                              "Content-Type": "application/json"},
                                     allow_redirects=False)
            event["http_status"] = response.status_code
            try:
                body = response.json()
            except ValueError:
                body = None
            details = _response_details(body, response.headers, key)
            result.update(details)
            event.update(details)
            if not 200 <= response.status_code < 300:
                retryable = response.status_code in {408, 429} or 500 <= response.status_code < 600
                error = _error_summary(body, response.status_code, key)
                result["error_type"] = "http_error"
            else:
                result["response_json"] = _safe_object(body, key)
                try:
                    if not isinstance(body, dict) or not isinstance(body.get("choices"), list) or len(body["choices"]) != 1:
                        raise ValueError("Expected exactly one choice")
                    choice = body["choices"][0]
                    if not isinstance(choice, dict) or not isinstance(choice.get("message"), dict):
                        raise ValueError("Expected a choice.message object")
                    message = choice["message"]
                    content = message.get("content")
                    reasoning = message.get("reasoning_content")
                    # Preserve structured/malformed fields for diagnosis; do not coerce
                    # them into an answer or substitute reasoning for empty content.
                    result["content"] = "" if content is None else content
                    result["reasoning_content"] = "" if reasoning is None else reasoning
                    result["finish"] = choice.get("finish_reason")
                    if not isinstance(result["content"], str):
                        raise ValueError("message.content must be a string or null")
                    result["refusal"] = _safe_object(message.get("refusal"), key)
                    result["ok"] = True
                    if result["finish"] is None:
                        result["format_warnings"] = ["missing_finish_reason"]
                    result.pop("error", None)
                    result.pop("error_type", None)
                    event["outcome"] = "success"
                    event["finish"] = result["finish"]
                except ValueError as exc:
                    error = str(exc)
                    result["error_type"] = "response_format"
            if not result["ok"]:
                result["error"] = error
        except requests.RequestException as exc:
            # Certificate/configuration failures are not transient connection failures.
            permanent = isinstance(exc, (requests.exceptions.SSLError, requests.exceptions.InvalidURL,
                                        requests.exceptions.InvalidSchema, requests.exceptions.MissingSchema,
                                        requests.exceptions.InvalidHeader))
            retryable = not permanent and isinstance(exc, (requests.Timeout, requests.ConnectionError,
                                                          requests.exceptions.ChunkedEncodingError))
            result["error"] = _safe_text(f"{type(exc).__name__}: {exc}", key, 1000)
            result["error_type"] = "network_error"
        finally:
            event["latency_ms"] = round((time.monotonic() - started) * 1000)
        if result["ok"]:
            result["attempt_history"].append(event)
            return result
        event.update({"outcome": "error", "error_type": result["error_type"],
                      "error": result["error"], "retryable": retryable})
        result["errors"].append(copy.deepcopy(event))
        result["attempt_history"].append(event)
        if not retryable or attempt == retries + 1:
            return result
        _delay(attempt, response)
    return result
