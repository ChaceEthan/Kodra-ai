"""Phase 10 release-readiness report (torch-free, presence only).

Reports whether launch-critical configuration is present without ever
exposing a secret value: every field is a boolean, a count, a storage
kind, or a non-secret label (sandbox/production, build commit prefix).

The status is deliberately capped: known product blockers (verified
email domain, Paddle Live, paid provider capacity, per-user GitHub
access, custom domain, non-sleeping hosting, legal review) keep Kodra
at PRIVATE BETA READY until each is actually resolved.  Nothing here
declares production approval - that stays an owner decision.
"""
import os
from typing import Any, Dict, List, Mapping, Optional


def _present(env: Mapping[str, str], name: str) -> bool:
    return bool((env.get(name) or "").strip())


def _truthy(env: Mapping[str, str], name: str) -> bool:
    return (env.get(name) or "").strip().lower() in ("1", "true", "yes")


def release_readiness(
        env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    env = os.environ if env is None else env

    database_configured = _present(env, "DATABASE_URL")
    storage = "postgres" if database_configured else "file"

    email_configured = _present(env, "RESEND_API_KEY")
    email_from = (env.get("EMAIL_FROM") or "").strip()
    # onboarding@resend.dev (the default) only delivers to the Resend
    # account owner; a custom EMAIL_FROM means a domain was set up.
    email_custom_domain = bool(email_from) and "resend.dev" not in email_from

    paddle_env = (env.get("PADDLE_ENVIRONMENT") or "sandbox").strip().lower()
    if paddle_env not in ("sandbox", "production"):
        paddle_env = "sandbox"
    billing_configured = bool(
        _present(env, "PADDLE_CLIENT_TOKEN")
        and _present(env, "PADDLE_WEBHOOK_SECRET")
        and (_present(env, "PADDLE_PRICE_PRO")
             or _present(env, "PADDLE_PRICE_TEAM")
             or _present(env, "PADDLE_PRICE_APP_PRO")
             or _present(env, "PADDLE_PRICE_APP_TEAM")))

    providers = {
        "gemini": _present(env, "GEMINI_API_KEY"),
        "openrouter": _present(env, "OPENROUTER_API_KEY"),
        "groq": _present(env, "GROQ_API_KEY"),
    }
    any_provider = any(providers.values())
    # A key's presence cannot prove a paid tier; the owner attests via
    # KODRA_PAID_PROVIDER_CONFIRMED once paid capacity is in place.
    paid_provider = _truthy(env, "KODRA_PAID_PROVIDER_CONFIRMED")

    admin_emails = [e for e in (env.get("KODRA_ADMIN_EMAILS") or "")
                    .split(",") if e.strip()]
    github_token = _present(env, "GITHUB_TOKEN")

    base_url = (env.get("APP_BASE_URL") or "").strip()
    custom_domain = bool(base_url) and "onrender.com" not in base_url

    blockers: List[Dict[str, str]] = []

    def block(code: str, detail: str) -> None:
        blockers.append({"code": code, "detail": detail})

    if not database_configured:
        block("database",
              "DATABASE_URL is not set: storage is ephemeral JSON files "
              "that vanish on restart.")
    if not email_configured:
        block("email_not_configured",
              "RESEND_API_KEY is not set: verification and password "
              "reset email cannot be sent.")
    elif not email_custom_domain:
        block("email_domain",
              "No verified custom email sending domain (EMAIL_FROM is "
              "unset or resend.dev): mail only reaches the Resend "
              "account owner, not all users.")
    if not billing_configured:
        block("billing_not_configured",
              "Paddle token/webhook/prices are incomplete: checkout "
              "cannot run.")
    elif paddle_env != "production":
        block("paddle_live",
              "Paddle is in sandbox: no real payments. Live needs a "
              "separate live account, verification, production "
              "products/prices/token/webhook and payout/tax details.")
    if not any_provider:
        block("no_provider",
              "No external AI provider key is configured: Ask/Build/"
              "GitHub Fix depend on the small local KodraGPT only.")
    elif not paid_provider:
        block("paid_provider",
              "Paid AI provider capacity is not confirmed "
              "(KODRA_PAID_PROVIDER_CONFIRMED unset): free quotas "
              "cause busy/truncated generations under real load.")
    if not admin_emails:
        block("admin_emails",
              "KODRA_ADMIN_EMAILS is not set: no account is recognised "
              "as admin for Developer mode by email.")
    if not github_token:
        block("github_token",
              "GITHUB_TOKEN is not set: GitHub Fix cannot push "
              "branches or open pull requests.")
    block("per_user_github",
          "GitHub Fix uses the owner's server token and repositories; "
          "per-user GitHub App/OAuth access is not implemented, so "
          "customers cannot safely fix their own repos yet.")
    if not custom_domain:
        block("custom_domain",
              "No custom domain (APP_BASE_URL unset or *.onrender.com) "
              "and hosting is the free sleeping plan: slow cold starts "
              "and no branded domain for email/Paddle Live.")
    block("legal_review",
          "Terms/Privacy/Refund pages are launch-ready drafts, not "
          "lawyer-reviewed for the seller's situation.")

    core_ready = database_configured and any_provider
    if not core_ready:
        status = "INTERNAL TESTING ONLY"
    elif blockers:
        status = "PRIVATE BETA READY"
    else:
        # Even with every blocker cleared, production approval is an
        # explicit owner decision, never automatic.
        status = "PRODUCTION RELEASE CANDIDATE"

    return {
        "success": True,
        "release_status": status,
        "production_approved": False,
        "storage": storage,
        "build_commit": (env.get("RENDER_GIT_COMMIT") or "")[:12] or None,
        "config": {
            "database_configured": database_configured,
            "email_configured": email_configured,
            "email_custom_domain": email_custom_domain,
            "billing_configured": billing_configured,
            "billing_environment": paddle_env,
            "providers_configured": providers,
            "paid_provider_confirmed": paid_provider,
            "admin_emails_configured": bool(admin_emails),
            "admin_email_count": len(admin_emails),
            "github_token_configured": github_token,
            "custom_domain_configured": custom_domain,
        },
        "blockers": blockers,
        "blocker_codes": [b["code"] for b in blockers],
        "note": ("Presence-only report: no secret values. Status is "
                 "capped by unresolved blockers; production approval "
                 "requires the owner."),
    }


def release_summary(env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """Compact form for the admin catalog."""
    report = release_readiness(env)
    return {
        "release_status": report["release_status"],
        "production_approved": False,
        "storage": report["storage"],
        "build_commit": report["build_commit"],
        "billing_environment": report["config"]["billing_environment"],
        "blocker_codes": report["blocker_codes"],
        "blockers": report["blockers"],
    }
