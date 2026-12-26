"""Postgres storage tests with a fake DB-API double (no live Postgres,
no psycopg needed). The fake interprets exactly the SQL shapes
server/storage.py issues, keyed by table + WHERE column."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.accounts import AccountStore  # noqa: E402
from server.billing import ClaimStore  # noqa: E402
from server.public_api import ApiKeyStore, PublicApiError  # noqa: E402
from server.storage import (  # noqa: E402
    JsonStorage, PostgresStorage, StorageError, make_storage,
    normalize_database_url, redact_database_url, storage_kind)


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0
        self._rows = []

    def close(self):
        pass

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        self._rows = []
        self.rowcount = 0
        keys, claims = self.state["keys"], self.state["claims"]
        users = self.state.setdefault("users", {})
        sessions = self.state.setdefault("sessions", {})
        if sql.startswith("CREATE TABLE") or sql.startswith("CREATE INDEX"):
            return
        if sql == "SELECT COUNT(*) FROM kodra_api_keys":
            self._rows = [(len(keys),)]
        elif sql == "SELECT COUNT(*) FROM kodra_billing_claims":
            self._rows = [(len(claims),)]
        elif sql == "SELECT COUNT(*) FROM kodra_users":
            self._rows = [(len(users),)]
        elif sql == "SELECT COUNT(*) FROM kodra_sessions":
            self._rows = [(len(sessions),)]
        elif sql.startswith("INSERT INTO kodra_users"):
            record = json.loads(params[3])
            if "ON CONFLICT" in sql and (record["id"] in users or any(
                    r["email"] == record["email"] for r in users.values())):
                return
            users[record["id"]] = record
            self.rowcount = 1
        elif sql.startswith("INSERT INTO kodra_sessions"):
            record = json.loads(params[3])
            if "ON CONFLICT" in sql and record["token_hash"] in sessions:
                return
            sessions[record["token_hash"]] = record
            self.rowcount = 1
        elif sql.startswith("SELECT record FROM kodra_users"):
            rows = list(users.values())
            for column, field in (("id", "id"), ("email", "email"),
                                  ("app_paddle_subscription_id",
                                   "app_paddle_subscription_id")):
                if f"WHERE {column} = %s" in sql:
                    rows = [r for r in rows if r.get(field) == params[0]]
            self._rows = [(dict(r),) for r in rows]
        elif sql.startswith("UPDATE kodra_users"):
            record = json.loads(params[2])
            if params[3] in users:
                users[params[3]] = record
                self.rowcount = 1
        elif sql.startswith("SELECT record FROM kodra_sessions"):
            record = sessions.get(params[0])
            self._rows = [(dict(record),)] if record else []
        elif sql.startswith("DELETE FROM kodra_sessions WHERE token_hash"):
            if sessions.pop(params[0], None) is not None:
                self.rowcount = 1
        elif sql.startswith("DELETE FROM kodra_sessions"):
            now = params[0]
            doomed = [h for h, r in sessions.items()
                      if float(r.get("expires_at") or 0) <= now]
            for h in doomed:
                del sessions[h]
            self.rowcount = len(doomed)
        elif sql.startswith("INSERT INTO kodra_api_keys"):
            record = json.loads(params[6])
            if "ON CONFLICT" in sql and (record["id"] in keys or any(
                    r["key_hash"] == record["key_hash"]
                    for r in keys.values())):
                return
            keys[record["id"]] = record
            self.rowcount = 1
        elif sql.startswith("INSERT INTO kodra_billing_claims"):
            record = json.loads(params[3])
            if "ON CONFLICT" in sql and record["claim_hash"] in claims:
                return
            claims[record["claim_hash"]] = record
            self.rowcount = 1
        elif sql.startswith("SELECT record FROM kodra_api_keys"):
            rows = list(keys.values())
            if "WHERE id = %s" in sql:
                rows = [r for r in rows if r["id"] == params[0]]
            elif "WHERE key_hash = %s" in sql:
                rows = [r for r in rows if r["key_hash"] == params[0]]
            elif "WHERE paddle_subscription_id = %s" in sql:
                rows = [r for r in rows
                        if r.get("paddle_subscription_id") == params[0]]
            self._rows = [(dict(r),) for r in rows]
        elif sql.startswith("UPDATE kodra_api_keys"):
            record = json.loads(params[5])
            if params[6] in keys:
                keys[params[6]] = record
                self.rowcount = 1
        elif sql.startswith("SELECT record FROM kodra_billing_claims"):
            claim = claims.get(params[0])
            self._rows = [(dict(claim),)] if claim else []
        elif sql.startswith("UPDATE kodra_billing_claims"):
            record = json.loads(params[2])
            if params[3] in claims:
                claims[params[3]] = record
                self.rowcount = 1
        elif sql.startswith("DELETE FROM kodra_billing_claims"):
            now = params[0]
            doomed = [h for h, c in claims.items()
                      if float(c.get("expires_at") or 0) <= now
                      and c.get("status") != "claimed"]
            for h in doomed:
                del claims[h]
            self.rowcount = len(doomed)
        else:  # pragma: no cover - guards against SQL drift
            raise AssertionError(f"unexpected SQL: {sql}")


class FakeConnection:
    def __init__(self, state):
        self.state = state

    def cursor(self):
        return FakeCursor(self.state)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def fake_factory(state):
    return lambda url: FakeConnection(state)


class UrlHelpersTest(unittest.TestCase):
    def test_redact_strips_credentials(self):
        url = "postgresql://user:s3cret@db.example.com:6543/postgres"
        redacted = redact_database_url(url)
        self.assertNotIn("s3cret", redacted)
        self.assertNotIn("user", redacted)
        self.assertIn("db.example.com:6543", redacted)

    def test_normalize_scheme_and_ssl(self):
        url = normalize_database_url(
            "postgres://u:p@aws-0.pooler.supabase.com:6543/postgres")
        self.assertTrue(url.startswith("postgresql://"))
        self.assertIn("sslmode=require", url)
        local = normalize_database_url("postgresql://u:p@localhost:5432/k")
        self.assertNotIn("sslmode", local)
        explicit = normalize_database_url(
            "postgresql://u:p@db.example.com/k?sslmode=disable")
        self.assertIn("sslmode=disable", explicit)
        self.assertNotIn("sslmode=require", explicit)

    def test_fallback_selection(self):
        self.assertEqual(storage_kind({}), "file")
        self.assertEqual(storage_kind({"DATABASE_URL": "  "}), "file")
        self.assertEqual(
            storage_kind({"DATABASE_URL": "postgresql://u:p@h/db"}),
            "postgres")
        self.assertIsInstance(make_storage(env={}), JsonStorage)
        pg = make_storage(env={"DATABASE_URL": "postgresql://u:p@h/db"})
        self.assertIsInstance(pg, PostgresStorage)  # no connect yet


class PostgresStoreTest(unittest.TestCase):
    def setUp(self):
        self.state = {"keys": {}, "claims": {}}
        self.backend = PostgresStorage(
            "postgresql://u:p@db.example.com:6543/postgres",
            connect_factory=fake_factory(self.state))
        self.keys = ApiKeyStore(backend=self.backend)
        self.claims = ClaimStore(backend=self.backend)

    def test_key_lifecycle(self):
        record, plaintext = self.keys.create_key(
            "cust", plan="pro", owner_email="A@B.com",
            paddle_subscription_id="sub_1", subscription_status="active")
        self.assertEqual(record["plan"], "pro")
        auth = self.keys.authenticate(plaintext)
        self.assertEqual(auth["id"], record["id"])
        self.assertEqual(
            self.keys.find_by_subscription("sub_1")["id"], record["id"])
        self.assertEqual(len(self.keys.list_keys()), 1)
        # Usage increments accumulate (atomic mutate path).
        self.keys.record_usage(record["id"], 10, 5)
        usage = self.keys.record_usage(record["id"], 3, 2)
        self.assertEqual(usage["requests"], 2)
        self.assertEqual(usage["total_tokens"], 20)
        # Billing update: downgrade resets quota.
        updated = self.keys.update_key(
            record["id"], plan="free", subscription_status="canceled")
        self.assertEqual(updated["monthly_quota"], 100)
        # Revoke, then auth fails as revoked.
        self.keys.revoke_key(record["id"])
        with self.assertRaises(PublicApiError) as ctx:
            self.keys.authenticate(plaintext)
        self.assertEqual(ctx.exception.code, "revoked_api_key")

    def test_claim_once_wipes_plaintext(self):
        claim_id = self.claims.create("a@b.com", "pro")
        self.assertEqual(self.claims.claim_once(claim_id),
                         {"status": "pending"})
        claim = self.claims.find(claim_id)
        self.claims.update(claim["claim_hash"], status="paid",
                           api_key="kodra_live_secret", key_id="key_1")
        ready = self.claims.claim_once(claim_id)
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["api_key"], "kodra_live_secret")
        stored = list(self.state["claims"].values())[0]
        self.assertIsNone(stored["api_key"])  # wiped in Postgres record
        self.assertEqual(self.claims.claim_once(claim_id),
                         {"status": "claimed", "purpose": "api", "plan": "pro"})

    def test_claim_expiry(self):
        claim_id = self.claims.create("a@b.com", "pro", now=1000.0)
        with self.assertRaises(PublicApiError) as ctx:
            self.claims.claim_once(claim_id, now=1000.0 + 3 * 3600)
        self.assertEqual(ctx.exception.status, 410)

    def test_import_json_once_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            keys_path = os.path.join(tmp, "api_keys.json")
            claims_path = os.path.join(tmp, "billing_claims.json")
            json_keys = ApiKeyStore(keys_path)
            _, plaintext = json_keys.create_key("legacy", plan="team")
            json_claims = ClaimStore(claims_path)
            json_claims.create("a@b.com", "pro")

            state = {"keys": {}, "claims": {}}
            backend = PostgresStorage(
                "postgresql://u:p@db.example.com/postgres",
                connect_factory=fake_factory(state),
                json_keys_path=keys_path, json_claims_path=claims_path)
            imported = ApiKeyStore(backend=backend)
            self.assertEqual(len(imported.list_keys()), 1)
            self.assertEqual(imported.authenticate(plaintext)["plan"],
                             "team")
            self.assertEqual(len(state["claims"]), 1)
            # Second process/instance: tables non-empty, no re-import.
            backend2 = PostgresStorage(
                "postgresql://u:p@db.example.com/postgres",
                connect_factory=fake_factory(state),
                json_keys_path=keys_path, json_claims_path=claims_path)
            self.assertEqual(len(ApiKeyStore(backend=backend2).list_keys()),
                             1)
            self.assertEqual(len(state["claims"]), 1)

    def test_user_session_lifecycle_postgres(self):
        accounts = AccountStore(backend=self.backend, keys=self.keys)
        result = accounts.signup("pg@example.com", "password123")
        self.assertEqual(
            accounts.authenticate(result["token"])["email"],
            "pg@example.com")
        with self.assertRaises(PublicApiError):
            accounts.signup("pg@example.com", "password123")
        updated = accounts.update_user(
            result["user"]["id"], app_plan="pro",
            app_subscription_status="active",
            app_paddle_subscription_id="sub_app_pg")
        self.assertEqual(updated["app_plan"], "pro")
        self.assertEqual(
            accounts.find_by_app_subscription("sub_app_pg")["email"],
            "pg@example.com")
        accounts.logout(result["token"])
        self.assertIsNone(accounts.authenticate(result["token"]))

    def test_unreachable_postgres_fails_loudly_without_secret(self):
        def boom(url):
            raise ConnectionError("could not connect, password=hunter2")
        backend = PostgresStorage(
            "postgresql://user:hunter2@db.example.com/postgres",
            connect_factory=boom)
        keys = ApiKeyStore(backend=backend)
        with self.assertRaises(PublicApiError) as ctx:
            keys.list_keys()
        self.assertEqual(ctx.exception.status, 503)
        self.assertEqual(ctx.exception.code, "storage_unavailable")
        self.assertNotIn("hunter2", str(ctx.exception))
        # And the raw storage error is equally clean.
        with self.assertRaises(StorageError) as ctx2:
            backend.key_all()
        self.assertNotIn("hunter2", str(ctx2.exception))


if __name__ == "__main__":
    unittest.main()
