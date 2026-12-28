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

from agent.providers import (
    FallbackChainProvider,
    GroqProvider,
    HybridProvider,
    OpenRouterProvider,
    ProviderError,
    build_provider,
    clear_provider_cooldowns,
    configured_fallback_providers,
    last_brain_used,
)

TASK = [{"role": "user", "content": "fix the bug"}]


class _FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _chat_payload(text):
    return {"choices": [{"message": {"role": "assistant", "content": text},
                         "finish_reason": "stop"}]}


def _http_error(url, code, message):
    body = json.dumps({"error": {"message": message}}).encode("utf-8")
    return urllib.error.HTTPError(url, code, "Error", hdrs=None,
                                  fp=io.BytesIO(body))


class TestOpenAICompatible(unittest.TestCase):
    def test_groq_request_construction_and_parsing(self):
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.headers)
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _FakeResponse(_chat_payload('{"final": "done"}'))

        provider = GroqProvider(api_key="groq-test-key")
        with mock.patch("agent.providers.urllib.request.urlopen", fake_urlopen):
            out = provider.complete("system prompt", TASK)
        self.assertEqual(out, '{"final": "done"}')
        self.assertEqual(captured["url"],
                         "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(captured["headers"].get("Authorization"),
                         "Bearer groq-test-key")
        self.assertEqual(captured["body"]["model"], "llama-3.3-70b-versatile")
        self.assertEqual(captured["body"]["messages"][0],
                         {"role": "system", "content": "system prompt"})
        self.assertEqual(captured["body"]["temperature"], 0.2)
        self.assertEqual(provider.last_brain, "groq")
        self.assertEqual(last_brain_used(), "groq")

    def test_openrouter_defaults_and_model_env_override(self):
        with mock.patch.dict(os.environ,
                             {"OPENROUTER_MODEL": "some/model:free"}):
            provider = OpenRouterProvider(api_key="or-test-key")
        self.assertEqual(provider.model, "some/model:free")
        self.assertEqual(provider.endpoint,
                         "https://openrouter.ai/api/v1/chat/completions")
        default = OpenRouterProvider(api_key="or-test-key")
        self.assertEqual(default.model,
                         "openrouter/free")

    def test_missing_key_names_env_and_signup(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ProviderError) as ctx:
                GroqProvider()
        self.assertIn("GROQ_API_KEY", str(ctx.exception))
        self.assertIn("console.groq.com", str(ctx.exception))

    def test_429_surfaces_without_key(self):
        def fake_urlopen(request, timeout=None):
            raise _http_error(request.full_url, 429,
                              "Rate limit reached for groq-test-key")

        provider = GroqProvider(api_key="groq-test-key")
        with mock.patch("agent.providers.urllib.request.urlopen", fake_urlopen):
            with self.assertRaises(ProviderError) as ctx:
                provider.complete("s", TASK)
        message = str(ctx.exception)
        self.assertIn("429", message)
        self.assertNotIn("groq-test-key", message)
        self.assertIn("[redacted]", message)

    def test_empty_then_success_retries(self):
        responses = [
            {"choices": [{"message": {"content": ""},
                          "finish_reason": "stop"}]},
            _chat_payload('{"final": "ok"}'),
        ]
        provider = GroqProvider(api_key="groq-test-key")
        with mock.patch("agent.providers.urllib.request.urlopen",
                        lambda request, timeout=None:
                        _FakeResponse(responses.pop(0))):
            self.assertEqual(provider.complete("s", TASK), '{"final": "ok"}')

    def test_openrouter_200_error_object_surfaces(self):
        payload = {"error": {"code": 429, "message": "free quota exhausted"}}
        provider = OpenRouterProvider(api_key="or-test-key")
        with mock.patch("agent.providers.urllib.request.urlopen",
                        lambda request, timeout=None: _FakeResponse(payload)):
            with self.assertRaises(ProviderError) as ctx:
                provider.complete("s", TASK)
        self.assertIn("429", str(ctx.exception))


class TestFallbackChain(unittest.TestCase):
    def setUp(self):
        clear_provider_cooldowns()

    def tearDown(self):
        clear_provider_cooldowns()

    def _router(self, gemini_code=429):
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request.full_url)
            if "generativelanguage.googleapis.com" in request.full_url:
                body = json.dumps({"error": {"message": "quota exceeded"}})
                raise urllib.error.HTTPError(
                    request.full_url, gemini_code, "Too Many Requests",
                    hdrs=None, fp=io.BytesIO(body.encode("utf-8")))
            if "api.groq.com" in request.full_url:
                return _FakeResponse(_chat_payload('{"final": "groq answer"}'))
            return _FakeResponse(_chat_payload('{"final": "or answer"}'))

        return calls, fake_urlopen

    def test_gemini_429_moves_to_groq(self):
        calls, fake = self._router()
        env = {"GEMINI_API_KEY": "gemini-test", "GROQ_API_KEY": "groq-test",
               "OPENROUTER_API_KEY": "or-test"}
        with mock.patch.dict(os.environ, env, clear=True):
            provider = build_provider("gemini")
            self.assertIsInstance(provider, FallbackChainProvider)
            self.assertEqual(provider.chain, ["gemini", "groq", "openrouter"])
            with mock.patch("agent.providers.urllib.request.urlopen", fake):
                out = provider.complete("s", TASK)
        self.assertEqual(json.loads(out), {"final": "groq answer"})
        self.assertEqual(provider.last_brain, "groq")
        self.assertEqual(provider.fallback_count, 1)
        self.assertEqual(len(calls), 2)  # OpenRouter never reached

    def test_only_configured_providers_join(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "groq-test"},
                             clear=True):
            self.assertEqual(configured_fallback_providers(), ["groq"])
            provider = build_provider("gemini")
            self.assertEqual(provider.chain, ["groq"])
            _, fake = self._router()
            with mock.patch("agent.providers.urllib.request.urlopen", fake):
                out = provider.complete("s", TASK)
            self.assertEqual(json.loads(out), {"final": "groq answer"})

    def test_gemini_only_stays_plain_gemini(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "gemini-test"},
                             clear=True):
            provider = build_provider("gemini")
            self.assertEqual(provider.name, "gemini")
            self.assertNotIsInstance(provider, FallbackChainProvider)

    def test_hybrid_chain_local_gemini_groq_openrouter(self):
        env = {"GEMINI_API_KEY": "gemini-test", "GROQ_API_KEY": "groq-test",
               "OPENROUTER_API_KEY": "or-test"}

        class _Local:
            name = "kodra"
            last_brain = None

            def complete(self, system_prompt, messages):
                raise ProviderError("context exceeds 256-token window")

            def has_trained_checkpoint(self):
                return True

        calls, fake = self._router()
        with mock.patch.dict(os.environ, env, clear=True):
            provider = build_provider("hybrid", local_factory=lambda: _Local())
            self.assertIsInstance(provider, HybridProvider)
            self.assertEqual(provider.chain,
                             ["kodra", "gemini", "groq", "openrouter"])
            with mock.patch("agent.providers.urllib.request.urlopen", fake):
                out = provider.complete("s", TASK)
        self.assertEqual(json.loads(out), {"final": "groq answer"})
        self.assertEqual(provider.last_brain, "groq")
        self.assertEqual(provider.fallback_count, 2)

    def test_read_only_ask_tries_external_before_kodra(self):
        calls = []

        def make(name, text):
            def factory():
                class P:
                    last_brain = name

                    def complete(self, system_prompt, messages):
                        calls.append(name)
                        return text
                return P()
            return factory

        chain = FallbackChainProvider(
            [("kodra", make("kodra", '{"tool": "read_file", "args": {}}')),
             ("gemini", make("gemini", '{"final": "external answer"}'))],
            mode_name="hybrid")
        out = chain.complete("READ-ONLY MODE", TASK)
        self.assertEqual(calls, ["gemini"])
        self.assertIn("external answer", out)
        # Run mode keeps KodraGPT first.
        calls.clear()
        chain.complete("normal prompt", TASK)
        self.assertEqual(calls, ["kodra"])

    def test_build_mode_external_first_skips_kodra(self):
        calls = []
        def make(name, text):
            def factory():
                class P:
                    last_brain = name
                    def complete(self, system_prompt, messages):
                        calls.append(name)
                        return text
                return P()
            return factory
        chain = FallbackChainProvider(
            [("kodra", make("kodra", "local")),
             ("gemini", make("gemini", "gemini html")),
             ("openrouter", make("openrouter", "or html"))],
            mode_name="hybrid")
        out = chain.complete("BUILD MODE. build a site", TASK)
        self.assertEqual(calls, ["gemini"])
        self.assertEqual(out, "gemini html")

    def test_all_fail_reports_each_brain(self):
        def fail(name):
            def factory():
                raise ProviderError(f"{name} quota 429")
            return factory

        chain = FallbackChainProvider(
            [("gemini", fail("gemini")), ("groq", fail("groq")),
             ("openrouter", fail("openrouter"))], mode_name="gemini")
        with self.assertRaises(ProviderError) as ctx:
            chain.complete("s", TASK)
        message = str(ctx.exception)
        self.assertIn("Gemini step failed", message)
        self.assertIn("Groq fallback also failed", message)
        self.assertIn("OpenRouter fallback also failed", message)
        # PR #102: per-brain failures attached server-side so Build
        # can classify capacity vs timeout instead of one "busy".
        self.assertEqual(
            [name for name, _ in ctx.exception.failures],
            ["gemini", "groq", "openrouter"])

    def test_ask_gemini_503_moves_to_openrouter(self):
        # Live 2026-12-26: Gemini 503 high demand in Ask must reach
        # OpenRouter next (external-first), not generic-fail.
        calls, fake = self._router(gemini_code=503)
        env = {"GEMINI_API_KEY": "gemini-test",
               "OPENROUTER_API_KEY": "or-test"}
        with mock.patch.dict(os.environ, env, clear=True):
            provider = build_provider("hybrid", local_factory=lambda: (_ for _ in ()).throw(AssertionError("kodra must be skipped in Ask")))
            with mock.patch("agent.providers.urllib.request.urlopen", fake):
                out = provider.complete("READ-ONLY MODE", TASK)
                # Second step: Gemini is in cooldown, skipped entirely.
                out2 = provider.complete("READ-ONLY MODE", TASK)
        self.assertEqual(json.loads(out), {"final": "or answer"})
        self.assertEqual(json.loads(out2), {"final": "or answer"})
        self.assertEqual(provider.last_brain, "openrouter")
        gemini_calls = [c for c in calls if "generativelanguage" in c]
        self.assertEqual(len(gemini_calls), 1)

    def test_build_gemini_capacity_falls_through_to_openrouter(self):
        # PR #102: Build must actually try OpenRouter free when the
        # first brain is at capacity, not stop at "busy".
        calls = []

        def make(name, fail=False):
            def factory():
                class P:
                    last_brain = name
                    timeout = 60
                    def complete(self, system_prompt, messages):
                        calls.append(name)
                        if fail:
                            raise ProviderError("HTTP 503 overloaded")
                        return "<html>site</html>"
                return P()
            return factory

        chain = FallbackChainProvider(
            [("kodra", make("kodra")),
             ("gemini", make("gemini", fail=True)),
             ("openrouter", make("openrouter"))],
            mode_name="hybrid")
        out = chain.complete("BUILD MODE. build a site", TASK)
        self.assertEqual(calls, ["gemini", "openrouter"])
        self.assertEqual(out, "<html>site</html>")

    def test_factory_surprise_still_falls_through(self):
        def boom():
            raise RuntimeError("factory exploded")

        def ok():
            class P:
                last_brain = "openrouter"
                def complete(self, system_prompt, messages):
                    return '{"final": "ok"}'
            return P()

        chain = FallbackChainProvider(
            [("gemini", boom), ("openrouter", ok)], mode_name="gemini")
        self.assertIn("ok", chain.complete("READ-ONLY", TASK))


if __name__ == "__main__":
    unittest.main()
