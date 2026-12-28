"""PR #108: Build Mode workflow + credit idempotency.

Plan First generates/charges nothing before approval; Auto Build
needs no approval. The same client request id submitted twice
(double tap, refresh resend, repeat) is never charged twice, and a
retry after a refunded failure charges exactly once.
Run from kodra-core: python -m pytest tests/test_build_idempotency.py
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.accounts import AccountStore  # noqa: E402
from server.public_api import ApiKeyStore, PublicApiError  # noqa: E402
from server.usage_meter import build_mode_error, usage_summary  # noqa: E402


class BuildModeTest(unittest.TestCase):
    def test_auto_needs_no_approval_plan_does(self):
        self.assertIsNone(build_mode_error("auto", False))
        self.assertIsNone(build_mode_error("auto", None))
        self.assertIsNone(build_mode_error("plan", True))
        error = build_mode_error("plan", False)
        self.assertIn("approve the plan", error)
        self.assertIn("No credits were charged", error)
        self.assertIsNotNone(build_mode_error("plan", None))
        self.assertIsNotNone(build_mode_error("bogus", True))
        self.assertIsNotNone(build_mode_error(None, True))


class BuildIdempotencyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        keys = ApiKeyStore(os.path.join(self.tmp.name, "keys.json"))
        self.accounts = AccountStore(
            os.path.join(self.tmp.name, "users.json"), keys=keys)
        result = self.accounts.signup("a@b.co", "password123")
        self.user = self.accounts.get_by_id(result["user"]["id"])

    def tearDown(self):
        self.tmp.cleanup()

    def credits_used(self):
        return usage_summary(
            self.accounts.get_by_id(self.user["id"]))["credits_used"]

    def test_duplicate_while_running_and_after_success_no_double_charge(self):
        self.accounts.reserve_app_action(
            self.user, "build", request_id="build-abc123")
        self.assertEqual(self.credits_used(), 5)
        with self.assertRaises(PublicApiError) as ctx:
            self.accounts.reserve_app_action(
                self.user, "build", request_id="build-abc123")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "duplicate_build")
        self.assertEqual(self.credits_used(), 5)
        self.accounts.settle_app_action(
            self.user["id"], "build", 0.1, request_id="build-abc123")
        with self.assertRaises(PublicApiError):
            self.accounts.reserve_app_action(
                self.user, "build", request_id="build-abc123")
        self.assertEqual(self.credits_used(), 5)

    def test_retry_after_refunded_failure_charges_once(self):
        self.accounts.reserve_app_action(
            self.user, "build", request_id="build-retry1")
        self.accounts.settle_app_action(
            self.user["id"], "build", 0.0, refund_credits=True,
            request_id="build-retry1")
        self.assertEqual(self.credits_used(), 0)
        self.accounts.reserve_app_action(
            self.user, "build", request_id="build-retry1")
        self.assertEqual(self.credits_used(), 5)
        self.accounts.settle_app_action(
            self.user["id"], "build", 0.1, request_id="build-retry1")
        self.assertEqual(self.credits_used(), 5)

    def test_distinct_attempts_charge_each_and_no_id_unchanged(self):
        self.accounts.reserve_app_action(
            self.user, "build", request_id="build-one001")
        self.accounts.settle_app_action(
            self.user["id"], "build", 0.1, request_id="build-one001")
        self.accounts.reserve_app_action(
            self.user, "build", request_id="build-two002")
        self.accounts.settle_app_action(
            self.user["id"], "build", 0.1, request_id="build-two002")
        self.accounts.reserve_app_action(self.user, "build")
        self.assertEqual(self.credits_used(), 15)


if __name__ == "__main__":
    unittest.main()
