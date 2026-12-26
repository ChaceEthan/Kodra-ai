"""Email verification + password reset. Torch-free, email mocked;
run from kodra-core: python -m pytest tests/test_email_auth.py
"""
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
import urllib.error

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.accounts import AccountStore, is_email_verified  # noqa: E402
from server.billing import (  # noqa: E402
    CheckoutRateLimiter, ClaimStore, billing_config,
    create_checkout_session)
from server.emailer import EmailError, EmailSender  # noqa: E402
from server.public_api import ApiKeyStore, PublicApiError  # noqa: E402


class FakeEmailer:
    enabled = True

    def __init__(self):
        self.sent = []

    def send_verification(self, to, token):
        self.sent.append(("verify", to, token))

    def send_password_reset(self, to, token):
        self.sent.append(("reset", to, token))


class EmailAuthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = ApiKeyStore(os.path.join(self.tmp.name, "keys.json"))
        self.emailer = FakeEmailer()
        self.accounts = AccountStore(
            os.path.join(self.tmp.name, "users.json"),
            keys=self.keys, emailer=self.emailer)

    def tearDown(self):
        self.tmp.cleanup()

    def _signup(self, email="a@b.co"):
        return self.accounts.signup(email, "password123", ip="1.2.3.4")

    def test_signup_sends_verification_token_hashed_only(self):
        result = self._signup()
        self.assertFalse(result["user"]["email_verified"])
        self.assertEqual(len(self.emailer.sent), 1)
        kind, to, token = self.emailer.sent[0]
        self.assertEqual((kind, to), ("verify", "a@b.co"))
        with open(os.path.join(self.tmp.name, "users.json"),
                  encoding="utf-8") as f:
            stored = f.read()
        self.assertNotIn(token, stored)  # only the hash is stored

    def test_verify_flow_single_use_and_links_keys(self):
        self.keys.create_key("bought", plan="team",
                             owner_email="a@b.co",
                             subscription_status="active")
        result = self._signup()
        # Unverified: same-email key is NOT linked yet.
        self.assertEqual(result["user"]["api_plan"], "free")
        self.assertEqual(result["user"]["api_keys"], [])
        token = self.emailer.sent[0][2]
        verified = self.accounts.verify_email(token)
        self.assertTrue(verified["user"]["email_verified"])
        self.assertEqual(verified["user"]["api_plan"], "team")
        self.assertEqual(len(verified["user"]["api_keys"]), 1)
        # Single-use: second click fails.
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.verify_email(token)
        self.assertEqual(ctx.exception.code, "invalid_token")

    def test_verify_token_expiry(self):
        self._signup()
        token = self.emailer.sent[0][2]
        user = self.accounts.get_by_email("a@b.co")
        self.accounts._set_fields(
            user["id"], verify_token_expires_at=time.time() - 1)
        with self.assertRaises(PublicApiError):
            self.accounts.verify_email(token)

    def test_grandfathered_existing_user(self):
        # Pre-verification record: no email_verified field at all.
        self.assertTrue(is_email_verified({"id": "usr_old"}))
        self.assertFalse(is_email_verified({"email_verified": False}))

    def test_disabled_without_resend_key_no_lockout(self):
        accounts = AccountStore(
            os.path.join(self.tmp.name, "users2.json"),
            keys=self.keys,
            emailer=EmailSender(api_key=""))
        result = accounts.signup("new@b.co", "password123")
        self.assertTrue(result["user"]["email_verified"])
        self.assertFalse(result["user"]["email_verification_enabled"])
        # Forgot password still answers the same friendly way.
        resp = accounts.forgot_password("new@b.co")
        self.assertTrue(resp["success"])

    def test_forgot_password_enumeration_safe(self):
        self._signup()
        existing = self.accounts.forgot_password("a@b.co", ip="9.9.9.9")
        missing = self.accounts.forgot_password("ghost@b.co", ip="9.9.9.9")
        invalid = self.accounts.forgot_password("not-an-email", ip="9.9.9.9")
        self.assertEqual(existing, missing)
        self.assertEqual(existing, invalid)
        resets = [s for s in self.emailer.sent if s[0] == "reset"]
        self.assertEqual(len(resets), 1)
        self.assertEqual(resets[0][1], "a@b.co")

    def test_reset_password_invalidates_sessions_single_use(self):
        result = self._signup()
        session = result["token"]
        self.accounts.forgot_password("a@b.co")
        token = [s for s in self.emailer.sent if s[0] == "reset"][0][2]
        with open(os.path.join(self.tmp.name, "users.json"),
                  encoding="utf-8") as f:
            self.assertNotIn(token, f.read())
        self.accounts.reset_password(token, "new-password-456")
        # Old session dead, old password dead, new password works.
        self.assertIsNone(self.accounts.authenticate(session))
        with self.assertRaises(PublicApiError):
            self.accounts.login("a@b.co", "password123")
        logged = self.accounts.login("a@b.co", "new-password-456")
        self.assertTrue(logged["user"]["email_verified"])
        with self.assertRaises(PublicApiError):
            self.accounts.reset_password(token, "another-password")

    def test_reset_token_expiry(self):
        self._signup()
        self.accounts.forgot_password("a@b.co")
        token = [s for s in self.emailer.sent if s[0] == "reset"][0][2]
        user = self.accounts.get_by_email("a@b.co")
        self.accounts._set_fields(
            user["id"], reset_token_expires_at=time.time() - 1)
        with self.assertRaises(PublicApiError):
            self.accounts.reset_password(token, "new-password-456")

    def test_email_rate_limit(self):
        self._signup()
        for _ in range(5):
            self.accounts.forgot_password("a@b.co", ip="5.5.5.5")
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.forgot_password("a@b.co", ip="5.5.5.5")
        self.assertEqual(ctx.exception.status, 429)

    def test_checkout_blocked_until_verified(self):
        env = {
            "PADDLE_ENVIRONMENT": "sandbox",
            "PADDLE_CLIENT_TOKEN": "test_x",
            "PADDLE_WEBHOOK_SECRET": "pdl_x",
            "PADDLE_PRICE_PRO": "pri_api_pro",
            "PADDLE_PRICE_TEAM": "pri_api_team",
            "PADDLE_PRICE_APP_PRO": "pri_app_pro",
            "PADDLE_PRICE_APP_TEAM": "pri_app_team",
        }
        config = billing_config(env)
        claims = ClaimStore(os.path.join(self.tmp.name, "claims.json"))
        result = self._signup()
        user = self.accounts.get_by_id(result["user"]["id"])
        with self.assertRaises(PublicApiError) as ctx:
            create_checkout_session(
                config, claims, CheckoutRateLimiter(), "1.2.3.4",
                {"purpose": "app", "plan": "pro"}, user=user)
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(ctx.exception.code, "email_not_verified")
        self.accounts.verify_email(self.emailer.sent[0][2])
        user = self.accounts.get_by_id(result["user"]["id"])
        session = create_checkout_session(
            config, claims, CheckoutRateLimiter(), "1.2.3.4",
            {"purpose": "app", "plan": "pro"}, user=user)
        self.assertEqual(session["plan"], "pro")

    def test_resend_verification(self):
        result = self._signup()
        user = self.accounts.get_by_id(result["user"]["id"])
        resp = self.accounts.resend_verification(user, ip="1.2.3.4")
        self.assertTrue(resp["sent"])
        self.assertEqual(len(self.emailer.sent), 2)
        # New token replaces the old one.
        with self.assertRaises(PublicApiError):
            self.accounts.verify_email(self.emailer.sent[0][2])
        self.accounts.verify_email(self.emailer.sent[1][2])
        user = self.accounts.get_by_id(result["user"]["id"])
        resp = self.accounts.resend_verification(user, ip="1.2.3.4")
        self.assertTrue(resp["already_verified"])


class FailingEmailer:
    enabled = True

    def send_verification(self, to, token):
        raise EmailError("resend_http_403")

    def send_password_reset(self, to, token):
        raise EmailError("resend_http_403")


class EmailDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = ApiKeyStore(os.path.join(self.tmp.name, "keys.json"))
        self.accounts = AccountStore(
            os.path.join(self.tmp.name, "users.json"),
            keys=self.keys, emailer=FailingEmailer())

    def tearDown(self):
        self.tmp.cleanup()

    def test_signup_failure_logged_without_secrets(self):
        with self.assertLogs("kodra.accounts", level="WARNING") as logs:
            self.accounts.signup("a@b.co", "password123", ip="1.2.3.4")
        joined = "\n".join(logs.output)
        self.assertIn("signup", joined)
        self.assertIn("resend_http_403", joined)
        self.assertNotIn("a@b.co", joined)

    def test_forgot_failure_logged_same_response(self):
        self.accounts.signup("a@b.co", "password123", ip="1.2.3.4")
        with self.assertLogs("kodra.accounts", level="WARNING") as logs:
            resp = self.accounts.forgot_password("a@b.co", ip="1.2.3.4")
        self.assertTrue(resp["success"])  # enumeration-safe
        joined = "\n".join(logs.output)
        self.assertIn("forgot_password", joined)
        self.assertIn("resend_http_403", joined)
        self.assertNotIn("a@b.co", joined)

    def test_forgot_not_configured_logged(self):
        accounts = AccountStore(
            os.path.join(self.tmp.name, "users2.json"),
            keys=self.keys, emailer=EmailSender(api_key=""))
        with self.assertLogs("kodra.accounts", level="WARNING") as logs:
            resp = accounts.forgot_password("a@b.co", ip="1.2.3.4")
        self.assertTrue(resp["success"])
        self.assertIn("email_not_configured", "\n".join(logs.output))

    def test_resend_failure_logged(self):
        result = self.accounts.signup("a@b.co", "password123",
                                      ip="1.2.3.4")
        user = self.accounts.get_by_id(result["user"]["id"])
        with self.assertLogs("kodra.accounts", level="WARNING") as logs:
            with self.assertRaises(PublicApiError):
                self.accounts.resend_verification(user, ip="1.2.3.4")
        self.assertIn("resend_http_403", "\n".join(logs.output))

    def test_api_key_whitespace_and_quotes_stripped(self):
        self.assertTrue(EmailSender(api_key='  "re_test"  ').configured)
        self.assertEqual(EmailSender(api_key=" 're_test'\n").api_key,
                         "re_test")
        self.assertFalse(EmailSender(api_key="   ").configured)
        self.assertFalse(EmailSender(api_key="").configured)

    def test_resend_error_message_surfaced_key_not_leaked(self):
        body = json.dumps({
            "statusCode": 403,
            "name": "validation_error",
            "message": "You can only send testing emails to your own "
                       "email address. key re_secretsecret123",
        }).encode()

        def opener(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 403, "Forbidden",
                hdrs=None, fp=io.BytesIO(body))

        sender = EmailSender(api_key="re_secretsecret123",
                             opener=opener)
        with self.assertRaises(EmailError) as ctx:
            sender.send("a@b.co", "Subject", "hello")
        message = str(ctx.exception)
        self.assertIn("resend_http_403", message)
        self.assertIn("validation_error", message)
        self.assertIn("only send testing emails", message)
        self.assertNotIn("re_secretsecret123", message)

    def test_request_headers_present(self):
        seen = {}

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def opener(request, timeout=None):
            seen.update(request.headers)
            return Response()

        EmailSender(api_key="re_test", opener=opener).send(
            "a@b.co", "Subject", "hello")
        headers = {k.lower(): v for k, v in seen.items()}
        self.assertTrue(headers["user-agent"].startswith("Kodra/"))
        self.assertEqual(headers["accept"], "application/json")


if __name__ == "__main__":
    unittest.main()
