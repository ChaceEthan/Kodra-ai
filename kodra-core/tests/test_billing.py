"""Paddle billing tests: signature, checkout, webhook, claim. Torch-free;
run from kodra-core: python -m pytest tests/test_billing.py
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.billing import (  # noqa: E402
    CheckoutRateLimiter,
    ClaimStore,
    billing_config,
    config_body,
    create_checkout_session,
    handle_webhook,
    verify_paddle_signature,
)
from server.accounts import AccountStore  # noqa: E402
from server.public_api import ApiKeyStore, PublicApiError  # noqa: E402

USER = {"id": "usr_buyer", "email": "buyer@example.com"}

ENV = {
    "PADDLE_ENVIRONMENT": "sandbox",
    "PADDLE_CLIENT_TOKEN": "test_client_token",
    "PADDLE_WEBHOOK_SECRET": "whsec_test",
    "PADDLE_PRICE_PRO": "pri_pro",
    "PADDLE_PRICE_TEAM": "pri_team",
    "PADDLE_PRICE_APP_PRO": "pri_app_pro",
    "PADDLE_PRICE_APP_TEAM": "pri_app_team",
}


def signed(body: bytes, secret="whsec_test", ts=None):
    ts = int(time.time()) if ts is None else ts
    digest = hmac.new(secret.encode(), f"{ts}:".encode() + body,
                      hashlib.sha256).hexdigest()
    return f"ts={ts};h1={digest}"


def subscription_event(event_type="subscription.activated", claim_id=None,
                       price_id="pri_pro", status="active",
                       sub_id="sub_1", email="buyer@example.com",
                       purpose=None, user_id=None):
    return json.dumps({
        "event_type": event_type,
        "data": {
            "id": sub_id,
            "customer_id": "ctm_1",
            "status": status,
            "items": [{"price": {"id": price_id}}],
            "custom_data": {"claim_id": claim_id, "plan": "pro",
                            "email": email, "purpose": purpose,
                            "user_id": user_id},
            "current_billing_period": {"ends_at": "2027-01-26T00:00:00Z"},
        },
    }).encode()


class BillingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = ApiKeyStore(os.path.join(self.tmp.name, "keys.json"))
        self.claims = ClaimStore(os.path.join(self.tmp.name, "claims.json"))
        self.accounts = AccountStore(
            os.path.join(self.tmp.name, "users.json"), keys=self.keys)
        self.user = self.accounts.signup(
            "buyer@example.com", "password123")["user"]
        self.config = billing_config(ENV)
        self.limiter = CheckoutRateLimiter()

    def tearDown(self):
        self.tmp.cleanup()

    def checkout(self, email="buyer@example.com", plan="pro",
                 purpose="api", user=None):
        return create_checkout_session(
            self.config, self.claims, self.limiter, "1.2.3.4",
            {"email": email, "plan": plan, "purpose": purpose},
            user=self.user if user is None else user)

    def webhook(self, body):
        return handle_webhook(self.config, self.keys, self.claims, body,
                              signed(body), accounts=self.accounts)

    def test_config_disabled_without_env(self):
        config = billing_config({})
        self.assertFalse(config["enabled"])
        self.assertEqual(config["environment"], "sandbox")
        body = config_body(config)
        self.assertFalse(body["plans"]["pro"]["available"])
        with self.assertRaises(PublicApiError) as ctx:
            create_checkout_session(config, self.claims, self.limiter,
                                    "1.2.3.4",
                                    {"email": "a@b.co", "plan": "pro"},
                                    user=USER)
        self.assertEqual(ctx.exception.status, 503)

    def test_checkout_validation(self):
        for payload in ({"email": "nope", "plan": "pro"},
                        {"email": "a@b.co", "plan": "free"},
                        {"email": "a@b.co", "plan": "enterprise"}):
            with self.assertRaises(PublicApiError):
                create_checkout_session(self.config, self.claims,
                                        self.limiter, "1.2.3.4", payload)
        session = self.checkout()
        self.assertEqual(session["price_id"], "pri_pro")
        self.assertEqual(session["environment"], "sandbox")
        self.assertTrue(session["claim_id"])

    def test_signature_valid_invalid_stale(self):
        body = b'{"event_type":"subscription.activated"}'
        self.assertTrue(verify_paddle_signature(
            "whsec_test", signed(body), body))
        self.assertFalse(verify_paddle_signature(
            "whsec_test", signed(body, secret="wrong"), body))
        self.assertFalse(verify_paddle_signature(
            "whsec_test", signed(body + b"x"), body))
        stale = int(time.time()) - 3600
        self.assertFalse(verify_paddle_signature(
            "whsec_test", signed(body, ts=stale), body))
        self.assertFalse(verify_paddle_signature("whsec_test", None, body))
        self.assertFalse(verify_paddle_signature(
            "whsec_test", "garbage", body))

    def test_webhook_bad_signature_401(self):
        body = subscription_event()
        with self.assertRaises(PublicApiError) as ctx:
            handle_webhook(self.config, self.keys, self.claims, body,
                           signed(body, secret="wrong"))
        self.assertEqual(ctx.exception.status, 401)
        self.assertEqual(self.keys.list_keys(), [])

    def test_activation_creates_key_claim_once_then_wiped(self):
        session = self.checkout()
        self.assertEqual(
            self.claims.claim_once(session["claim_id"])["status"], "pending")
        result = self.webhook(subscription_event(
            claim_id=session["claim_id"]))
        self.assertEqual(result["action"], "key_created")
        keys = self.keys.list_keys()
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0]["plan"], "pro")
        self.assertEqual(keys[0]["monthly_quota"], 5000)
        self.assertEqual(keys[0]["owner_email"], "buyer@example.com")
        self.assertEqual(keys[0]["paddle_subscription_id"], "sub_1")
        self.assertEqual(keys[0]["subscription_status"], "active")

        claimed = self.claims.claim_once(session["claim_id"])
        self.assertEqual(claimed["status"], "ready")
        self.assertTrue(claimed["api_key"].startswith("kodra_live_"))
        # The issued key authenticates; plaintext is gone from disk.
        record = self.keys.authenticate(claimed["api_key"])
        self.assertEqual(record["plan"], "pro")
        with open(self.claims.path, encoding="utf-8") as f:
            self.assertNotIn(claimed["api_key"], f.read())
        again = self.claims.claim_once(session["claim_id"])
        self.assertEqual(again["status"], "claimed")
        self.assertEqual(again["purpose"], "api")

    def test_duplicate_webhook_idempotent(self):
        session = self.checkout()
        body = subscription_event(claim_id=session["claim_id"])
        self.webhook(body)
        result = self.webhook(body)  # Paddle retry
        self.assertEqual(result["action"], "updated")
        self.assertEqual(len(self.keys.list_keys()), 1)

    def test_cancel_downgrades_past_due_grace(self):
        session = self.checkout()
        self.webhook(subscription_event(claim_id=session["claim_id"]))
        result = self.webhook(subscription_event(
            event_type="subscription.past_due", status="past_due"))
        self.assertEqual(result["action"], "past_due_grace")
        key = self.keys.list_keys()[0]
        self.assertEqual(key["plan"], "pro")  # grace: access kept
        self.assertEqual(key["subscription_status"], "past_due")

        result = self.webhook(subscription_event(
            event_type="subscription.canceled", status="canceled"))
        self.assertEqual(result["action"], "downgraded")
        key = self.keys.list_keys()[0]
        self.assertEqual(key["plan"], "free")
        self.assertEqual(key["monthly_quota"], 100)
        self.assertEqual(key["subscription_status"], "canceled")

    def test_unknown_price_ignored_safely(self):
        session = self.checkout()
        result = self.webhook(subscription_event(
            claim_id=session["claim_id"], price_id="pri_other"))
        self.assertEqual(result["ignored"], "unknown_price")
        self.assertEqual(self.keys.list_keys(), [])
        self.assertEqual(
            self.claims.claim_once(session["claim_id"])["status"], "pending")


    def test_checkout_requires_login_and_purpose_prices(self):
        with self.assertRaises(PublicApiError) as ctx:
            create_checkout_session(self.config, self.claims, self.limiter,
                                    "1.2.3.4", {"plan": "pro"}, user=None)
        self.assertEqual(ctx.exception.status, 401)
        api = self.checkout(purpose="api")
        self.assertEqual(api["price_id"], "pri_pro")
        self.assertEqual(api["custom_data"]["purpose"], "api")
        app = self.checkout(purpose="app")
        self.assertEqual(app["price_id"], "pri_app_pro")
        self.assertEqual(app["custom_data"]["purpose"], "app")
        self.assertEqual(app["custom_data"]["user_id"], self.user["id"])
        # Account email wins over any payload email.
        self.assertEqual(app["email"], "buyer@example.com")
        with self.assertRaises(PublicApiError):
            self.checkout(purpose="everything")

    def test_app_webhook_grants_app_access_no_api_key(self):
        session = self.checkout(purpose="app")
        result = self.webhook(subscription_event(
            claim_id=session["claim_id"], price_id="pri_app_pro",
            sub_id="sub_app_1", purpose="app",
            user_id=self.user["id"]))
        self.assertEqual(result["action"], "app_activated")
        user = self.accounts.get_by_id(self.user["id"])
        self.assertEqual(user["app_plan"], "pro")
        self.assertEqual(user["app_subscription_status"], "active")
        self.assertEqual(user["api_plan"], "free")
        self.assertEqual(self.keys.list_keys(), [])  # NO API key issued
        claimed = self.claims.claim_once(session["claim_id"])
        self.assertEqual(claimed["status"], "ready")
        self.assertEqual(claimed["purpose"], "app")
        self.assertNotIn("api_key", claimed)
        # Cancel downgrades app only.
        result = self.webhook(subscription_event(
            event_type="subscription.canceled", status="canceled",
            price_id="pri_app_pro", sub_id="sub_app_1", purpose="app",
            user_id=self.user["id"]))
        self.assertEqual(result["action"], "app_downgraded")
        user = self.accounts.get_by_id(self.user["id"])
        self.assertEqual(user["app_plan"], "free")

    def test_api_webhook_grants_key_no_app_access(self):
        session = self.checkout(purpose="api")
        result = self.webhook(subscription_event(
            claim_id=session["claim_id"], price_id="pri_pro",
            sub_id="sub_api_1", purpose="api",
            user_id=self.user["id"]))
        self.assertEqual(result["action"], "key_created")
        user = self.accounts.get_by_id(self.user["id"])
        self.assertEqual(user["api_plan"], "pro")
        self.assertEqual(user["app_plan"], "free")  # no app access
        key = self.keys.list_keys()[0]
        self.assertEqual(key["user_id"], self.user["id"])

    def test_price_purpose_beats_custom_data(self):
        # App price with lying custom_data purpose=api still grants
        # app access only, never an API key.
        session = self.checkout(purpose="app")
        result = self.webhook(subscription_event(
            claim_id=session["claim_id"], price_id="pri_app_team",
            sub_id="sub_app_2", purpose="api",
            user_id=self.user["id"]))
        self.assertEqual(result["action"], "app_activated")
        self.assertEqual(self.keys.list_keys(), [])
        self.assertEqual(
            self.accounts.get_by_id(self.user["id"])["app_plan"], "team")

    def test_config_body_separates_products(self):
        body = config_body(self.config)
        self.assertTrue(body["products"]["app"]["plans"]["pro"]["available"])
        self.assertTrue(body["products"]["api"]["plans"]["pro"]["available"])
        self.assertEqual(body["plans"]["pro"]["monthly_quota"], 5000)

    def test_duplicate_price_id_blocks_sale_and_grant(self):
        # API Pro pri_ copied into the app slot: ambiguous, must not
        # sell or grant either product.
        env = dict(ENV, PADDLE_PRICE_APP_PRO=ENV["PADDLE_PRICE_PRO"])
        config = billing_config(env)
        body = config_body(config)
        self.assertTrue(body["configuration_error"])
        self.assertFalse(body["products"]["app"]["plans"]["pro"]["available"])
        self.assertFalse(body["products"]["api"]["plans"]["pro"]["available"])
        self.assertTrue(body["products"]["app"]["plans"]["team"]["available"])
        self.assertEqual(body["products"]["app"]["label"],
                         "Billing — Kodra app")
        self.assertEqual(body["products"]["api"]["label"],
                         "API billing — Kodra API")
        for purpose in ("app", "api"):
            with self.assertRaises(PublicApiError) as ctx:
                create_checkout_session(
                    config, self.claims, self.limiter, "1.2.3.4",
                    {"plan": "pro", "purpose": purpose}, user=self.user)
            self.assertEqual(ctx.exception.status, 503)
            self.assertEqual(ctx.exception.code, "billing_misconfigured")
        body_bytes = subscription_event(
            price_id=ENV["PADDLE_PRICE_PRO"], purpose="app",
            user_id=self.user["id"])
        with self.assertLogs("server.billing", level="ERROR"):
            result = handle_webhook(config, self.keys, self.claims,
                                    body_bytes, signed(body_bytes),
                                    accounts=self.accounts)
        self.assertEqual(result["ignored"],
                         "duplicate_price_configuration")
        user = self.accounts.get_by_id(self.user["id"])
        self.assertEqual(user["app_plan"], "free")
        self.assertEqual(self.keys.list_keys(), [])

    def test_purpose_mismatch_logged_price_still_wins(self):
        session = self.checkout(purpose="app")
        body = subscription_event(
            claim_id=session["claim_id"], price_id="pri_app_pro",
            sub_id="sub_app_mismatch", purpose="api",
            user_id=self.user["id"])
        with self.assertLogs("server.billing", level="WARNING") as logs:
            result = self.webhook(body)
        self.assertEqual(result["action"], "app_activated")
        self.assertTrue(any("purpose mismatch" in line
                            for line in logs.output))
        # Re-polling a claimed app checkout still reports activation.
        first = self.claims.claim_once(session["claim_id"])
        again = self.claims.claim_once(session["claim_id"])
        self.assertEqual(first["app_plan"], "pro")
        self.assertEqual(again["status"], "claimed")
        self.assertEqual(again["purpose"], "app")
        self.assertEqual(again["app_plan"], "pro")


    def test_claim_expiry_and_unknown(self):
        claim_id = self.claims.create("a@b.co", "pro", now=1000.0)
        with self.assertRaises(PublicApiError) as ctx:
            self.claims.claim_once(claim_id, now=1000.0 + 3 * 3600)
        self.assertEqual(ctx.exception.status, 410)
        with self.assertRaises(PublicApiError) as ctx:
            self.claims.claim_once("no-such-claim")
        self.assertEqual(ctx.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
