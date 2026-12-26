"""Public API v1 tests: keys, auth, scopes, quota, rate limit, chat mock.
Torch-free; run from kodra-core: python -m pytest tests/test_public_api.py
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.public_api import (  # noqa: E402
    ApiKeyStore,
    PublicApiError,
    chat_completion,
    extract_api_key,
    hash_key,
    models_body,
    usage_body,
)


def mock_completer(messages, max_tokens, temperature):
    return {"content": "def add(a, b):\n    return a + b",
            "brain": "kodra", "provider_mode": "hybrid"}


class PublicApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "api_keys.json")
        self.store = ApiKeyStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def make_key(self, **kw):
        return self.store.create_key(kw.pop("name", "test"), **kw)

    def test_create_shows_once_and_stores_only_hash(self):
        record, plaintext = self.make_key(owner="isaac@example.com")
        self.assertTrue(plaintext.startswith("kodra_live_"))
        self.assertNotIn("key_hash", record)
        with open(self.path, encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn(plaintext, raw)
        self.assertIn(hash_key(plaintext), raw)
        listed = self.store.list_keys()
        self.assertEqual(len(listed), 1)
        self.assertNotIn("key_hash", listed[0])
        self.assertTrue(listed[0]["key_prefix"].startswith("kodra_live_"))

    def test_auth_missing_invalid_and_bearer_precedence(self):
        _, plaintext = self.make_key()
        self.assertEqual(extract_api_key(f"Bearer {plaintext}", "admin"), plaintext)
        self.assertEqual(extract_api_key(None, plaintext), plaintext)
        for bad in (None, "", "kodra_live_nope"):
            with self.assertRaises(PublicApiError) as ctx:
                self.store.authenticate(bad)
            self.assertEqual(ctx.exception.status, 401)

    def test_revoke_blocks_auth_and_is_idempotent(self):
        record, plaintext = self.make_key()
        revoked = self.store.revoke_key(record["id"])
        self.assertIsNotNone(revoked["revoked_at"])
        self.store.revoke_key(record["id"])  # again: no error
        with self.assertRaises(PublicApiError) as ctx:
            chat_completion(self.store, plaintext,
                            {"messages": [{"role": "user", "content": "hi"}]},
                            mock_completer)
        self.assertEqual(ctx.exception.code, "revoked_api_key")
        with self.assertRaises(PublicApiError) as ctx:
            self.store.revoke_key("key_missing")
        self.assertEqual(ctx.exception.status, 404)

    def test_chat_completion_openai_shape_and_usage_counted(self):
        _, plaintext = self.make_key()
        body = chat_completion(
            self.store, plaintext,
            {"model": "kodra-1",
             "messages": [{"role": "system", "content": "Be brief."},
                          {"role": "user", "content": "Write add(a, b)"}],
             "max_tokens": 128, "temperature": 0.2},
            mock_completer)
        self.assertEqual(body["object"], "chat.completion")
        self.assertEqual(body["model"], "kodra-1")
        self.assertIn("return a + b", body["choices"][0]["message"]["content"])
        self.assertEqual(body["x_kodra"]["brain"], "kodra")
        self.assertGreater(body["usage"]["total_tokens"], 0)
        usage = usage_body(self.store, self.store.authenticate(plaintext))
        self.assertEqual(usage["requests_used"], 1)
        self.assertEqual(usage["requests_remaining"], usage["monthly_quota"] - 1)

    def test_scope_enforced(self):
        _, plaintext = self.make_key(scopes=["models", "usage"])
        with self.assertRaises(PublicApiError) as ctx:
            chat_completion(self.store, plaintext,
                            {"messages": [{"role": "user", "content": "hi"}]},
                            mock_completer)
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(models_body()["data"][0]["id"], "kodra-1")

    def test_monthly_quota_exceeded(self):
        _, plaintext = self.make_key(monthly_quota=1)
        payload = {"messages": [{"role": "user", "content": "hi"}]}
        chat_completion(self.store, plaintext, payload, mock_completer)
        with self.assertRaises(PublicApiError) as ctx:
            chat_completion(self.store, plaintext, payload, mock_completer)
        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(ctx.exception.code, "quota_exceeded")

    def test_rate_limit_per_minute(self):
        _, plaintext = self.make_key(rate_limit_per_minute=2)
        payload = {"messages": [{"role": "user", "content": "hi"}]}
        chat_completion(self.store, plaintext, payload, mock_completer)
        chat_completion(self.store, plaintext, payload, mock_completer)
        with self.assertRaises(PublicApiError) as ctx:
            chat_completion(self.store, plaintext, payload, mock_completer)
        self.assertEqual(ctx.exception.code, "rate_limit_exceeded")
        self.assertIsNotNone(ctx.exception.retry_after)

    def test_validation_errors(self):
        _, plaintext = self.make_key()
        cases = [
            ({"model": "gpt-9", "messages": [{"role": "user", "content": "hi"}]},
             "model_not_found"),
            ({"messages": []}, "invalid_messages"),
            ({"messages": [{"role": "user", "content": "hi"}], "stream": True},
             "streaming_not_supported"),
            ({"messages": [{"role": "user", "content": "hi"}], "max_tokens": 0},
             "invalid_max_tokens"),
            ({"messages": [{"role": "user", "content": "hi"}], "temperature": 3},
             "invalid_temperature"),
        ]
        for payload, code in cases:
            with self.assertRaises(PublicApiError) as ctx:
                chat_completion(self.store, plaintext, payload, mock_completer)
            self.assertEqual(ctx.exception.code, code, payload)
            self.assertIn("error", ctx.exception.body())

    def test_plan_defaults_and_bad_plan(self):
        record, _ = self.make_key(plan="pro")
        self.assertEqual(record["monthly_quota"], 5000)
        with self.assertRaises(PublicApiError):
            self.make_key(plan="enterprise")

    def test_store_survives_reload(self):
        _, plaintext = self.make_key()
        reloaded = ApiKeyStore(self.path)
        self.assertEqual(reloaded.authenticate(plaintext)["name"], "test")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["keys"]), 1)


if __name__ == "__main__":
    unittest.main()
