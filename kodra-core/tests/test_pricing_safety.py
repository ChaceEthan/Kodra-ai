"""Pricing safety: app credits + hard spend cap, API request/token
caps. Torch-free; run from kodra-core:
python -m pytest tests/test_pricing_safety.py
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.accounts import AccountStore  # noqa: E402
from server.public_api import (  # noqa: E402
    PLANS, ApiKeyStore, PublicApiError, chat_completion, usage_body)
from server.usage_meter import (  # noqa: E402
    MeteringProvider, estimate_cost_usd, month_usage, reserve_transition,
    settle_transition, usage_summary)


class PricingSafetyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = ApiKeyStore(os.path.join(self.tmp.name, "keys.json"))
        self.accounts = AccountStore(
            os.path.join(self.tmp.name, "users.json"), keys=self.keys)

    def tearDown(self):
        self.tmp.cleanup()

    def make_user(self, app_plan="pro"):
        result = self.accounts.signup("a@b.co", "password123")
        user = self.accounts.get_by_id(result["user"]["id"])
        if app_plan != "free":
            user = self.accounts.update_user(
                user["id"], app_plan=app_plan,
                app_subscription_status="active")
        return user

    def test_plan_numbers(self):
        self.assertEqual(PLANS["free"]["monthly_quota"], 50)
        self.assertEqual(PLANS["free"]["monthly_token_cap"], 100_000)
        self.assertEqual(PLANS["pro"]["monthly_quota"], 1000)
        self.assertEqual(PLANS["pro"]["monthly_token_cap"], 3_000_000)
        self.assertEqual(PLANS["team"]["monthly_quota"], 4000)
        self.assertEqual(PLANS["team"]["monthly_token_cap"], 10_000_000)
        # Worst case all-output tokens still leaves margin after
        # Paddle 5% + $0.50 (Pro nets $17.55, Team $46.05).
        self.assertLess(3_000_000 * 2.50 / 1e6, 17.55)
        self.assertLess(10_000_000 * 2.50 / 1e6, 46.05)

    def test_credit_deduction_and_summary(self):
        user = self.make_user("pro")
        summary = self.accounts.reserve_app_action(user, "github_fix")
        self.assertEqual(summary["credits_total"], 400)
        self.assertEqual(summary["credits_used"], 10)
        self.assertEqual(summary["credits_remaining"], 390)
        summary = self.accounts.settle_app_action(
            user["id"], "github_fix", 0.22)
        self.assertEqual(summary["credits_remaining"], 390)
        stored = self.accounts.get_by_id(user["id"])
        self.assertAlmostEqual(month_usage(stored)["spend_usd"], 0.22)
        # Public summary never exposes spend dollars.
        self.assertNotIn("spend_usd", usage_summary(stored))
        self.assertEqual(
            self.accounts.public_user(stored)["credits"]
            ["credits_remaining"], 390)

    def test_credits_exhausted_blocks_before_work(self):
        user = self.make_user("free")  # 50 credits, Ask = 1
        for _ in range(50):
            self.accounts.reserve_app_action(user, "ask")
            self.accounts.settle_app_action(user["id"], "ask", 0.0)
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.reserve_app_action(user, "ask")
        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(ctx.exception.code, "credits_exhausted")
        self.assertNotIn("gemini", ctx.exception.message.lower())

    def test_spend_cap_blocks_even_with_credits_left(self):
        # Pro: 400 credits but $7 hard cap. 8 GitHub Fix reservations
        # at $0.90 worst case = $7.20 > cap, so the 8th is refused
        # while credits remain.
        user = self.make_user("pro")
        for _ in range(7):
            self.accounts.reserve_app_action(user, "github_fix")
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.reserve_app_action(user, "github_fix")
        self.assertEqual(ctx.exception.code, "credits_exhausted")
        stored = self.accounts.get_by_id(user["id"])
        self.assertEqual(usage_summary(stored)["credits_remaining"], 330)

    def test_settle_never_exceeds_reservation_and_refund(self):
        user = self.make_user("pro")
        self.accounts.reserve_app_action(user, "run")  # reserve $0.30
        self.accounts.settle_app_action(user["id"], "run", 99.0)
        stored = self.accounts.get_by_id(user["id"])
        self.assertAlmostEqual(month_usage(stored)["spend_usd"], 0.30)
        # Work that never started refunds credits and spend.
        self.accounts.reserve_app_action(user, "ask")
        summary = self.accounts.settle_app_action(
            user["id"], "ask", 0.0, refund_credits=True)
        self.assertEqual(summary["credits_used"], 5)

    def test_month_reset(self):
        record = {"app_plan": "pro", "app_usage": {
            "2026-12": {"credits_used": 400, "spend_usd": 7.0,
                        "actions": {"ask": 400}}}}
        jan = datetime(2027, 1, 1, tzinfo=timezone.utc)
        summary = usage_summary(record, month="2027-01")
        self.assertEqual(summary["credits_remaining"], 400)
        transition = reserve_transition("ask", month="2027-01")
        result, changed, error = transition(record)
        self.assertTrue(changed)
        self.assertIsNone(error)
        self.assertEqual(result["credits_used"], 1)
        self.assertNotIn("2026-12", record["app_usage"])  # pruned
        self.assertEqual(jan.strftime("%Y-%m"), "2027-01")

    def test_metering_provider_counts_every_step(self):
        class Inner:
            is_external = True

            def complete(self, system_prompt, messages):
                return "x" * 400

        metered = MeteringProvider(Inner())
        metered.complete("s" * 400, [{"role": "user", "content": "y" * 400}])
        metered.complete("s" * 400, [{"role": "user", "content": "y" * 400}])
        self.assertEqual(metered.calls, 2)
        self.assertEqual(metered.input_tokens, 400)
        self.assertEqual(metered.output_tokens, 200)
        self.assertAlmostEqual(
            metered.cost_usd, estimate_cost_usd(400, 200))

    def test_api_token_cap_whichever_first(self):
        record, plaintext = self.keys.create_key("k", plan="free")
        payload = {"model": "kodra-1", "max_tokens": 256, "messages": [
            {"role": "user", "content": "hello"}]}

        def completer(messages, max_tokens, temperature):
            return {"content": "hi", "metered_input_tokens": 65_000,
                    "metered_output_tokens": 30_000}

        body = chat_completion(self.keys, plaintext, payload, completer)
        self.assertEqual(body["usage"]["total_tokens"], 95_000)
        # Next request would cross the 100k token cap: refused before
        # the completer runs, even though requests remain.
        called = []
        with self.assertRaises(PublicApiError) as ctx:
            chat_completion(self.keys, plaintext, payload,
                            lambda *a: called.append(1) or "hi")
        self.assertEqual(ctx.exception.code, "quota_exceeded")
        self.assertEqual(called, [])
        usage = usage_body(self.keys, self.keys.authenticate(plaintext))
        self.assertEqual(usage["monthly_token_cap"], 100_000)
        self.assertEqual(usage["tokens_remaining"], 5_000)

    def test_old_keys_clamped_to_new_caps(self):
        record, plaintext = self.keys.create_key("old", plan="team")
        # Simulate a key issued under the old 25,000 quota.
        def transition(rec):
            rec["monthly_quota"] = 25000
            rec.pop("monthly_token_cap", None)
            return rec, True, None
        self.keys.backend.mutate_key(record["id"], transition)
        stored = self.keys.authenticate(plaintext)
        self.assertEqual(self.keys.effective_quota(stored), 4000)
        self.assertEqual(self.keys.effective_token_cap(stored), 10_000_000)


if __name__ == "__main__":
    unittest.main()
