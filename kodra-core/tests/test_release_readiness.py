import json
import os
import sys
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from server.release_readiness import release_readiness, release_summary

# Shape of the real production config today (values are dummies):
# Postgres, Resend without custom domain, Paddle sandbox, free
# providers, admin email set, owner GitHub token, onrender domain.
PROD_LIKE = {
    "DATABASE_URL": "postgres://dummy",
    "RESEND_API_KEY": "dummy",
    "PADDLE_ENVIRONMENT": "sandbox",
    "PADDLE_CLIENT_TOKEN": "dummy",
    "PADDLE_WEBHOOK_SECRET": "dummy",
    "PADDLE_PRICE_PRO": "dummy",
    "PADDLE_PRICE_APP_PRO": "dummy",
    "GEMINI_API_KEY": "dummy",
    "OPENROUTER_API_KEY": "dummy",
    "KODRA_ADMIN_EMAILS": "owner@example.com",
    "GITHUB_TOKEN": "dummy",
    "RENDER_GIT_COMMIT": "abcdef1234567890",
}


class TestReleaseReadiness(unittest.TestCase):
    def test_production_like_config_is_private_beta_not_production(self):
        report = release_readiness(PROD_LIKE)
        self.assertEqual(report["release_status"], "PRIVATE BETA READY")
        self.assertFalse(report["production_approved"])
        self.assertEqual(report["storage"], "postgres")
        self.assertEqual(report["build_commit"], "abcdef123456")
        self.assertEqual(report["config"]["billing_environment"], "sandbox")
        for code in ("email_domain", "paddle_live", "paid_provider",
                     "per_user_github", "custom_domain", "legal_review"):
            self.assertIn(code, report["blocker_codes"])
        for code in ("database", "email_not_configured",
                     "billing_not_configured", "no_provider",
                     "admin_emails", "github_token"):
            self.assertNotIn(code, report["blocker_codes"])

    def test_no_secret_values_anywhere(self):
        blob = json.dumps(release_readiness(PROD_LIKE))
        self.assertNotIn("dummy", blob)
        self.assertNotIn("owner@example.com", blob)
        self.assertNotIn("postgres://", blob)

    def test_empty_config_is_internal_only(self):
        report = release_readiness({})
        self.assertEqual(report["release_status"], "INTERNAL TESTING ONLY")
        self.assertEqual(report["storage"], "file")
        self.assertIsNone(report["build_commit"])
        for code in ("database", "email_not_configured",
                     "billing_not_configured", "no_provider",
                     "admin_emails", "github_token"):
            self.assertIn(code, report["blocker_codes"])

    def test_resolving_config_blockers_still_never_auto_approves(self):
        env = dict(PROD_LIKE)
        env.update({
            "EMAIL_FROM": "Kodra <hello@kodra.example>",
            "PADDLE_ENVIRONMENT": "production",
            "KODRA_PAID_PROVIDER_CONFIRMED": "1",
            "APP_BASE_URL": "https://kodra.example",
        })
        report = release_readiness(env)
        for code in ("email_domain", "paddle_live", "paid_provider",
                     "custom_domain"):
            self.assertNotIn(code, report["blocker_codes"])
        # Per-user GitHub + legal review are product work, not config:
        # status stays capped and production is never auto-approved.
        self.assertEqual(report["release_status"], "PRIVATE BETA READY")
        self.assertFalse(report["production_approved"])

    def test_summary_shape_for_admin_catalog(self):
        summary = release_summary(PROD_LIKE)
        self.assertEqual(summary["release_status"], "PRIVATE BETA READY")
        self.assertEqual(summary["billing_environment"], "sandbox")
        self.assertTrue(summary["blockers"])
        self.assertNotIn("dummy", json.dumps(summary))


class TestAuthRateLimitExists(unittest.TestCase):
    """Phase 10 verification: signup/login brute-force cap exists."""

    def test_auth_rate_limiter_blocks_after_limit(self):
        from server.accounts import AuthRateLimiter
        from server.public_api import PublicApiError
        limiter = AuthRateLimiter(limit=3)
        for _ in range(3):
            limiter.check("1.2.3.4", "a@example.com", now=1000.0)
        with self.assertRaises(PublicApiError) as ctx:
            limiter.check("1.2.3.4", "a@example.com", now=1001.0)
        self.assertEqual(ctx.exception.status, 429)
        # A different account from the same IP is not blocked.
        limiter.check("1.2.3.4", "b@example.com", now=1001.0)


if __name__ == "__main__":
    unittest.main()
