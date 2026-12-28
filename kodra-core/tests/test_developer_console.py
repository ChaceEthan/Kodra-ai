"""Developer Console PR #104: account-wide quota/rate, rotate,
request logs, entitlement consistency, project idempotency storage."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.developer import filter_logs, overview_body  # noqa: E402
from server.public_api import (  # noqa: E402
    ApiKeyStore, PublicApiError, chat_completion, usage_body)
from server.storage import JsonStorage  # noqa: E402


def completer(messages, max_tokens, temperature):
    return {"content": "hello", "brain": "kodra"}


class DeveloperConsoleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = os.path.join(self.tmp.name, "keys.json")
        self.storage = JsonStorage(keys_path=base,
                                   users_path=base + ".users")
        self.store = ApiKeyStore(backend=self.storage)

    def tearDown(self):
        self.tmp.cleanup()

    def key(self, name="k", **kw):
        kw.setdefault("user_id", "user-1")
        kw.setdefault("owner_email", "a@example.com")
        return self.store.create_key(name, **kw)

    def test_quota_account_wide_across_keys(self):
        # Two free keys share the 50-request account quota: exhaust
        # via key A usage, key B must then be blocked.
        rec_a, plain_a = self.key("a")
        rec_b, plain_b = self.key("b")
        for _ in range(50):
            self.store.record_usage(rec_a["id"], 10, 10)
        with self.assertRaises(PublicApiError) as ctx:
            chat_completion(self.store, plain_b,
                            {"messages": [{"role": "user",
                                           "content": "hi"}]},
                            completer)
        self.assertEqual(ctx.exception.status, 429)
        body = usage_body(self.store, self.store.authenticate(plain_b))
        self.assertEqual(body["requests_used"], 50)
        self.assertEqual(body["monthly_quota"], 50)
        self.assertEqual(body["scope"], "account")

    def test_rate_limit_account_wide(self):
        _, plain_a = self.key("a")
        rec_b, _ = self.key("b")
        record_a = self.store.authenticate(plain_a)
        for _ in range(5):
            self.store.check_rate_limit(record_a)
        with self.assertRaises(PublicApiError) as ctx:
            self.store.check_rate_limit(
                self.store.authenticate(
                    self.key("c")[1]))
        self.assertEqual(ctx.exception.code, "rate_limit_exceeded")
        self.assertTrue(rec_b)

    def test_entitlement_plans_display_equals_enforced(self):
        for plan, quota, tokens, rate in [
                ("free", 50, 100_000, 5), ("pro", 1000, 3_000_000, 30),
                ("team", 4000, 10_000_000, 120)]:
            rec, plain = self.store.create_key(
                plan, plan=plan, user_id=f"u-{plan}")
            ent = self.store.entitlement(self.store.authenticate(plain))
            self.assertEqual(
                (ent["monthly_quota"], ent["monthly_token_cap"],
                 ent["rate_limit_per_minute"]), (quota, tokens, rate))

    def test_rotate_and_revoke(self):
        rec, plain = self.key("rot", project_id="proj-1")
        new_rec, new_plain = self.store.rotate_own_key(
            rec["id"], "user-1", "a@example.com")
        self.assertEqual(new_rec["id"], rec["id"])
        self.assertEqual(new_rec["project_id"], "proj-1")
        with self.assertRaises(PublicApiError):
            self.store.authenticate(plain)
        self.assertEqual(
            self.store.authenticate(new_plain)["id"], rec["id"])
        with self.assertRaises(PublicApiError):
            self.store.rotate_own_key(rec["id"], "other", "x@y.z")
        self.store.revoke_own_key(rec["id"], "user-1", "a@example.com")
        with self.assertRaises(PublicApiError) as ctx:
            chat_completion(self.store, new_plain,
                            {"messages": [{"role": "user",
                                           "content": "hi"}]},
                            completer)
        self.assertEqual(ctx.exception.code, "revoked_api_key")

    def test_request_logs_metadata_only_and_filters(self):
        rec, plain = self.key("logged", project_id="proj-9")
        chat_completion(self.store, plain,
                        {"messages": [{"role": "user",
                                       "content": "secret prompt text"}]},
                        completer)
        with self.assertRaises(PublicApiError):
            chat_completion(self.store, plain,
                            {"model": "nope",
                             "messages": [{"role": "user",
                                           "content": "hi"}]},
                            completer)
        logs = self.storage.api_log_list("user-1")
        self.assertEqual(len(logs), 2)
        blob = str(logs)
        self.assertNotIn("secret prompt", blob)
        self.assertNotIn(plain, blob)
        ok = filter_logs(logs, status="success")
        self.assertEqual(ok["total"], 1)
        self.assertEqual(ok["logs"][0]["project_id"], "proj-9")
        self.assertEqual(filter_logs(logs, status="failed")["total"], 1)
        self.assertEqual(
            filter_logs(logs, key_id=rec["id"], page_size=1)["pages"], 2)

    def test_overview_real_counts(self):
        rec, plain = self.key("ov")
        chat_completion(self.store, plain,
                        {"messages": [{"role": "user", "content": "hi"}]},
                        completer)
        ent = self.store.entitlement(self.store.authenticate(plain))
        body = overview_body(
            user={"api_subscription_status": None}, entitlement=ent,
            projects=[{"id": "p1"}], keys=[rec],
            logs=self.storage.api_log_list("user-1"))
        self.assertEqual(body["successful_requests"], 1)
        self.assertEqual(body["active_projects"], 1)
        self.assertIsNotNone(body["average_latency_ms"])

    def test_project_storage_idempotency_record(self):
        # Endpoint dedupes on idempotency_key; storage round-trips it
        # and same-name projects are preserved (never auto-deleted).
        for i in range(2):
            self.storage.api_project_insert({
                "id": f"p{i}", "user_id": "user-1", "name": "Tigo",
                "description": "", "key_ids": [],
                "idempotency_key": "same-key" if i == 0 else "other",
                "created_at": i, "updated_at": i})
        projects = self.storage.api_project_list("user-1")
        self.assertEqual(len(projects), 2)
        self.assertEqual(
            sum(1 for p in projects
                if p.get("idempotency_key") == "same-key"), 1)


if __name__ == "__main__":
    unittest.main()
