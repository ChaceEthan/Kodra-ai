import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.providers import GeminiProvider, ProviderError, ScriptedProvider, build_provider


class _FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestGeminiProvider(unittest.TestCase):
    def test_missing_key_raises_with_setup_instructions(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ProviderError) as ctx:
                GeminiProvider()
        self.assertIn("GEMINI_API_KEY", str(ctx.exception))

    def test_request_construction_and_response_parsing(self):
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.headers)
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _FakeResponse({"candidates": [{"content": {"parts": [
                {"text": '{"final": '}, {"text": '"done"}'}]}}]})

        provider = GeminiProvider(api_key="test-key-not-real", model="gemini-test")
        with mock.patch("agent.providers.urllib.request.urlopen", fake_urlopen):
            out = provider.complete("system prompt", [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "hello"},
            ])
        self.assertEqual(out, '{"final": "done"}')
        self.assertIn("gemini-test:generateContent", captured["url"])
        self.assertEqual(captured["headers"].get("X-goog-api-key"), "test-key-not-real")
        self.assertEqual(captured["body"]["systemInstruction"]["parts"][0]["text"], "system prompt")
        self.assertEqual([c["role"] for c in captured["body"]["contents"]], ["user", "model"])
        self.assertEqual(captured["body"]["generationConfig"]["temperature"], 0.2)
        self.assertEqual(captured["body"]["generationConfig"]["maxOutputTokens"], 8192)
        self.assertTrue(provider.is_external)

    def test_http_error_maps_without_key_or_body(self):
        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", hdrs=None,
                                         fp=io.BytesIO(b"secret-ish body"))

        provider = GeminiProvider(api_key="test-key-not-real")
        with mock.patch("agent.providers.urllib.request.urlopen", fake_urlopen):
            with self.assertRaises(ProviderError) as ctx:
                provider.complete("s", [{"role": "user", "content": "hi"}])
        message = str(ctx.exception)
        self.assertIn("403", message)
        self.assertNotIn("test-key-not-real", message)
        self.assertNotIn("secret-ish", message)

    def test_malformed_response_raises_after_retries(self):
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(json.loads(request.data.decode("utf-8")))
            return _FakeResponse({"nope": True})

        provider = GeminiProvider(api_key="test-key-not-real")
        with mock.patch("agent.providers.urllib.request.urlopen", fake_urlopen):
            with self.assertRaises(ProviderError) as ctx:
                provider.complete("s", [{"role": "user", "content": "hi"}])
        self.assertEqual(len(calls), 3)  # initial + 2 retries
        self.assertIn("Retried twice", str(ctx.exception))

    def test_empty_max_tokens_then_success_retries_low_thinking(self):
        bodies = []
        responses = [
            {"candidates": [{"finishReason": "MAX_TOKENS",
                             "content": {"parts": [{"text": "", "thought": True}]}}],
             "usageMetadata": {"thoughtsTokenCount": 8192, "candidatesTokenCount": 0}},
            {"candidates": [{"finishReason": "STOP",
                             "content": {"parts": [{"text": '{"final": "ok"}'}]}}]},
        ]

        def fake_urlopen(request, timeout=None):
            bodies.append(json.loads(request.data.decode("utf-8")))
            return _FakeResponse(responses.pop(0))

        provider = GeminiProvider(api_key="test-key-not-real")  # gemini-3.5-flash-lite
        with mock.patch("agent.providers.urllib.request.urlopen", fake_urlopen):
            out = provider.complete("s", [{"role": "user", "content": "review everything"}])
        self.assertEqual(out, '{"final": "ok"}')
        self.assertEqual(len(bodies), 2)
        self.assertNotIn("thinkingConfig", bodies[0]["generationConfig"])
        self.assertEqual(bodies[1]["generationConfig"]["thinkingConfig"],
                         {"thinkingLevel": "low"})
        self.assertIn("previous reply was empty",
                      bodies[1]["contents"][-1]["parts"][0]["text"])

    def test_empty_response_surfaces_finish_reason_and_usage(self):
        payload = {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}],
                   "usageMetadata": {"thoughtsTokenCount": 8000}}
        provider = GeminiProvider(api_key="test-key-not-real")
        with mock.patch("agent.providers.urllib.request.urlopen",
                        lambda request, timeout=None: _FakeResponse(payload)):
            with self.assertRaises(ProviderError) as ctx:
                provider.complete("s", [{"role": "user", "content": "hi"}])
        message = str(ctx.exception)
        self.assertIn("finishReason=MAX_TOKENS", message)
        self.assertIn("thoughtsTokenCount=8000", message)

    def test_safety_block_not_retried_and_reason_surfaced(self):
        calls = []
        payload = {"promptFeedback": {"blockReason": "SAFETY"}, "candidates": []}

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(payload)

        provider = GeminiProvider(api_key="test-key-not-real")
        with mock.patch("agent.providers.urllib.request.urlopen", fake_urlopen):
            with self.assertRaises(ProviderError) as ctx:
                provider.complete("s", [{"role": "user", "content": "hi"}])
        self.assertEqual(len(calls), 1)
        self.assertIn("blockReason=SAFETY", str(ctx.exception))

    def test_truncated_text_retried(self):
        responses = [
            {"candidates": [{"finishReason": "MAX_TOKENS",
                             "content": {"parts": [{"text": '{"tool": "read_fi'}]}}]},
            {"candidates": [{"finishReason": "STOP",
                             "content": {"parts": [{"text": '{"final": "ok"}'}]}}]},
        ]
        provider = GeminiProvider(api_key="test-key-not-real")
        with mock.patch("agent.providers.urllib.request.urlopen",
                        lambda request, timeout=None: _FakeResponse(responses.pop(0))):
            self.assertEqual(provider.complete("s", [{"role": "user", "content": "hi"}]),
                             '{"final": "ok"}')

    def test_malformed_function_call_embedded_json_recovered(self):
        payload = {"candidates": [{
            "finishReason": "MALFORMED_FUNCTION_CALL",
            "finishMessage": 'Malformed function call: call:'
                '{"tool":"list_directory","args":{},'
                '"rationale":"Explore the workspace."}',
            "content": {"parts": []}}],
            "usageMetadata": {"promptTokenCount": 800}}
        provider = GeminiProvider(api_key="<redacted>")
        with mock.patch("agent.providers.urllib.request.urlopen",
                        lambda request, timeout=None: _FakeResponse(payload)):
            out = provider.complete("s", [{"role": "user", "content": "hi"}])
        self.assertEqual(json.loads(out), {
            "tool": "list_directory", "args": {},
            "rationale": "Explore the workspace."})

    def test_context_trimmed_keeping_task_and_recent(self):
        messages = [{"role": "user", "content": "TASK " + "x" * 5000}]
        messages += [{"role": "user", "content": f"obs{i} " + "y" * 5000}
                     for i in range(20)]
        trimmed = GeminiProvider._trim_messages(messages, budget=15000)
        self.assertLessEqual(sum(len(m["content"]) for m in trimmed), 15000)
        self.assertTrue(trimmed[0]["content"].startswith("TASK"))
        self.assertTrue(trimmed[-1]["content"].startswith("obs19"))

    def test_model_env_override(self):
        with mock.patch.dict(os.environ, {"KODRA_AGENT_MODEL": "gemini-custom"}):
            provider = GeminiProvider(api_key="test-key-not-real")
        self.assertEqual(provider.model, "gemini-custom")


class TestScriptedAndFactory(unittest.TestCase):
    def test_scripted_pops_in_order_and_records_calls(self):
        provider = ScriptedProvider(["one", "two"])
        self.assertEqual(provider.complete("s", [{"role": "user", "content": "a"}]), "one")
        self.assertEqual(provider.complete("s", [{"role": "user", "content": "b"}]), "two")
        self.assertEqual(len(provider.calls), 2)
        self.assertTrue(provider.is_external)  # simulates external brain
        with self.assertRaises(ProviderError):
            provider.complete("s", [])

    def test_build_provider_unknown_and_missing_key(self):
        with self.assertRaises(ProviderError):
            build_provider("nope")
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ProviderError):
                build_provider("gemini")


if __name__ == "__main__":
    unittest.main()
