"""User accounts + separate app/api entitlements. Torch-free;
run from kodra-core: python -m pytest tests/test_accounts.py
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.accounts import (  # noqa: E402
    MAX_ACTIVE_API_KEYS_PER_ACCOUNT, AccountStore, admin_emails,
    has_paid_app, is_admin_user,
    require_paid_app, verify_password)
from server.public_api import ApiKeyStore, PublicApiError  # noqa: E402


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = ApiKeyStore(os.path.join(self.tmp.name, "keys.json"))
        self.accounts = AccountStore(
            os.path.join(self.tmp.name, "users.json"), keys=self.keys)

    def tearDown(self):
        self.tmp.cleanup()

    def test_signup_login_logout_session(self):
        result = self.accounts.signup("Isaac@Example.com", "password123",
                                      ip="1.2.3.4")
        user = result["user"]
        self.assertEqual(user["email"], "isaac@example.com")
        self.assertEqual(user["app_plan"], "free")
        self.assertEqual(user["api_plan"], "free")
        self.assertFalse(user["has_paid_app"])
        # Session token authenticates; only its hash is stored.
        authed = self.accounts.authenticate(result["token"])
        self.assertEqual(authed["id"], user["id"])
        with open(os.path.join(self.tmp.name, "users.json.sessions.json"),
                  encoding="utf-8") as f:
            self.assertNotIn(result["token"], f.read())
        # Password stored hashed (scrypt), never plaintext.
        with open(os.path.join(self.tmp.name, "users.json"),
                  encoding="utf-8") as f:
            stored = f.read()
        self.assertNotIn("password123", stored)
        self.assertIn("scrypt$", stored)
        self.accounts.logout(result["token"])
        self.assertIsNone(self.accounts.authenticate(result["token"]))

        logged = self.accounts.login("isaac@example.com", "password123",
                                     ip="1.2.3.4")
        self.assertEqual(logged["user"]["id"], user["id"])

    def test_admin_emails_env_gates_is_admin(self):
        import unittest.mock as mock
        with mock.patch.dict(os.environ,
                             {"KODRA_ADMIN_EMAILS": " Owner@Example.com , other@x.co "}):
            self.assertEqual(admin_emails(),
                             {"owner@example.com", "other@x.co"})
            self.assertTrue(is_admin_user({"email": "owner@example.com"}))
            self.assertFalse(is_admin_user({"email": "free@example.com"}))
            self.assertFalse(is_admin_user(None))
            result = self.accounts.signup("owner@example.com", "password123")
            self.assertTrue(result["user"]["is_admin"])
            result = self.accounts.signup("free@example.com", "password123")
            self.assertFalse(result["user"]["is_admin"])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KODRA_ADMIN_EMAILS", None)
            self.assertEqual(admin_emails(), set())
            self.assertFalse(is_admin_user({"email": "owner@example.com"}))

    def test_signup_validation_and_duplicate(self):
        with self.assertRaises(PublicApiError):
            self.accounts.signup("nope", "password123")
        with self.assertRaises(PublicApiError):
            self.accounts.signup("a@b.co", "short")
        self.accounts.signup("a@b.co", "password123")
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.signup("A@b.co", "password123")
        self.assertEqual(ctx.exception.status, 409)

    def test_login_wrong_password_and_unknown_email(self):
        self.accounts.signup("a@b.co", "password123")
        for email, password in (("a@b.co", "wrong-password"),
                                ("ghost@b.co", "password123")):
            with self.assertRaises(PublicApiError) as ctx:
                self.accounts.login(email, password)
            self.assertEqual(ctx.exception.status, 401)
            self.assertEqual(ctx.exception.code, "invalid_credentials")

    def test_password_hash_roundtrip(self):
        from server.accounts import hash_password
        stored = hash_password("correct horse battery")
        self.assertTrue(verify_password("correct horse battery", stored))
        self.assertFalse(verify_password("wrong", stored))
        self.assertFalse(verify_password("correct horse battery", "junk"))

    def test_existing_api_key_linked_by_email_not_app_access(self):
        # Sandbox Team API key bought before accounts existed.
        record, _ = self.keys.create_key(
            "digimboni@gmail.com (team)", plan="team",
            owner_email="digimboni@gmail.com",
            paddle_subscription_id="sub_api_team",
            subscription_status="active")
        result = self.accounts.signup("digimboni@gmail.com",
                                      "password123")
        user = result["user"]
        # API entitlement surfaces; app entitlement does NOT.
        self.assertEqual(user["api_plan"], "team")
        self.assertEqual(user["app_plan"], "free")
        self.assertFalse(user["has_paid_app"])
        # Signup response itself carries the linked key, so the UI
        # shows it immediately (regression: it used to say no key).
        self.assertEqual([k["id"] for k in user["api_keys"]],
                         [record["id"]])
        linked = self.keys.list_keys()[0]
        self.assertEqual(linked["id"], record["id"])
        self.assertEqual(linked["user_id"], user["id"])
        self.assertEqual(len(self.accounts.api_keys_for(
            self.accounts.get_by_id(user["id"]))), 1)
        with self.assertRaises(PublicApiError) as ctx:
            require_paid_app(self.accounts.get_by_id(user["id"]))
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(ctx.exception.code, "upgrade_required")

    def test_paid_app_entitlement_and_grace(self):
        result = self.accounts.signup("a@b.co", "password123")
        uid = result["user"]["id"]
        user = self.accounts.update_user(
            uid, app_plan="pro", app_subscription_status="active")
        self.assertTrue(has_paid_app(user))
        require_paid_app(user)  # no raise
        # API plan alone never grants app access.
        user = self.accounts.update_user(
            uid, app_plan="free", app_subscription_status="canceled",
            api_plan="team", api_subscription_status="active")
        self.assertFalse(has_paid_app(user))
        # past_due grace keeps app access.
        user = self.accounts.update_user(
            uid, app_plan="pro", app_subscription_status="past_due")
        self.assertTrue(has_paid_app(user))
        with self.assertRaises(PublicApiError) as ctx:
            require_paid_app(None)
        self.assertEqual(ctx.exception.status, 401)

    def test_revoke_own_key_only(self):
        record, _ = self.keys.create_key(
            "mine", plan="pro", owner_email="a@b.co")
        other, _ = self.keys.create_key(
            "theirs", plan="pro", owner_email="c@d.co")
        result = self.accounts.signup("a@b.co", "password123")
        uid = result["user"]["id"]
        self.keys.revoke_own_key(record["id"], uid, "a@b.co")
        with self.assertRaises(PublicApiError):
            self.keys.revoke_own_key(other["id"], uid, "a@b.co")

    def test_login_returns_linked_keys_and_blank_owner_not_linked(self):
        team, _ = self.keys.create_key(
            "team", plan="team", owner_email="a@b.co",
            subscription_status="active")
        # Old admin-created key with no owner_email must NOT auto-link
        # to whoever signs up (unsafe); admin list still sees it.
        orphan, _ = self.keys.create_key("Kodra", plan="free")
        self.accounts.signup("a@b.co", "password123")
        logged = self.accounts.login("a@b.co", "password123")
        self.assertEqual([k["id"] for k in logged["user"]["api_keys"]],
                         [team["id"]])
        self.assertEqual(len(self.keys.list_keys()), 2)
        self.assertIsNone(
            [k for k in self.keys.list_keys()
             if k["id"] == orphan["id"]][0]["user_id"])

    def test_create_own_api_key_plan_link_cap_and_revoke(self):
        # Anonymous cannot create.
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.create_own_api_key(None, "mine")
        self.assertEqual(ctx.exception.status, 401)
        result = self.accounts.signup("a@b.co", "password123")
        uid = result["user"]["id"]
        user = self.accounts.get_by_id(uid)
        # Free account -> free key, linked by user_id + owner_email.
        record, plaintext = self.accounts.create_own_api_key(user, "app")
        self.assertTrue(plaintext.startswith("kodra_live_"))
        self.assertEqual(record["plan"], "free")
        self.assertEqual(record["monthly_quota"], 50)
        self.assertEqual(record["user_id"], uid)
        self.assertEqual(record["owner_email"], "a@b.co")
        # Paid api_plan -> new keys follow it (client cannot pick plan).
        self.accounts.update_user(uid, api_plan="team",
                                  api_subscription_status="active")
        record2, _ = self.accounts.create_own_api_key(
            self.accounts.get_by_id(uid), "team app")
        self.assertEqual(record2["plan"], "team")
        self.assertEqual(record2["monthly_quota"], 4000)
        # Cap active keys; revoked keys free a slot.
        for i in range(MAX_ACTIVE_API_KEYS_PER_ACCOUNT - 2):
            self.accounts.create_own_api_key(
                self.accounts.get_by_id(uid), f"extra {i}")
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.create_own_api_key(
                self.accounts.get_by_id(uid), "one too many")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "key_limit_reached")
        self.keys.revoke_own_key(record["id"], uid, "a@b.co")
        self.accounts.create_own_api_key(
            self.accounts.get_by_id(uid), "replacement")
        with self.assertRaises(PublicApiError):
            self.accounts.create_own_api_key(
                self.accounts.get_by_id(uid), "  ")


if __name__ == "__main__":
    unittest.main()
