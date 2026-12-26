"""
Paddle billing / subscriptions for Kodra (torch-free).

TWO separate products, never conflated:
- purpose="app": the Kodra subscription — monthly access to use
  Kodra itself (chat, Run mode, GitHub Fix). Prices from
  PADDLE_PRICE_APP_PRO / PADDLE_PRICE_APP_TEAM. Grants app_plan on
  the logged-in account; issues NO API key.
- purpose="api": the Kodra API subscription for developers — an
  API key + quota only. Prices from PADDLE_PRICE_PRO /
  PADDLE_PRICE_TEAM. Does NOT unlock Run mode / GitHub Fix.

Checkout requires a logged-in account; the account email is used
(no billing-email field). Webhook custom_data carries
{claim_id, purpose, plan, user_id, email}; the price id is
authoritative for purpose, so old API checkouts (no purpose in
custom_data) keep working as API purchases.

Paddle is the merchant of record: it runs checkout, charges the card,
and handles VAT/sales tax. Kodra never sees card details. Flow:

1. Dashboard asks POST /api/billing/checkout-session {purpose, plan}
   with the user's session token.
   We create a short-lived *claim* record and return the Paddle price id
   + publishable client token + a random claim_id.
2. Browser opens Paddle.js checkout with customData {claim_id, plan,
   email}. Paddle charges the customer.
3. Paddle calls POST /api/billing/paddle/webhook (signature-verified).
   On subscription activation we create a kodra_live_ API key with the
   plan's quota and stash the plaintext ONLY in the claim record.
4. Browser polls GET /api/billing/claim/{claim_id}; the key is returned
   exactly once, then wiped from disk. Later polls say "claimed".
5. Renewals/updates adjust plan/status; cancellation downgrades the key
   to the free quota (the key keeps working); past_due keeps access
   (grace period) and only marks the status.

Storage: Postgres when DATABASE_URL is set (production), else JSON
files for local dev — only the JSON fallback is ephemeral on Render
free (a restart wipes keys and pending claims). See DATABASE.md and
BILLING.md. Stdlib only.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from typing import Any, Dict, List, Optional

from server.accounts import APP_PLANS
from server.public_api import PLANS, ApiKeyStore, PublicApiError

logger = logging.getLogger(__name__)

PURPOSES = ("app", "api")

PAID_PLANS = ("pro", "team")
CLAIM_TTL_SECONDS = 2 * 60 * 60
SIGNATURE_TOLERANCE_SECONDS = 300
CHECKOUT_RATE_LIMIT_PER_HOUR = 10
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Subscription statuses that grant the paid plan. past_due is a grace
# period (Paddle retries the card); canceled/paused downgrade to free.
_ACTIVE_STATUSES = {"active", "trialing"}
_GRACE_STATUSES = {"past_due"}
_DOWNGRADE_STATUSES = {"canceled", "cancelled", "paused"}


def billing_config(env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    env = os.environ if env is None else env
    environment = (env.get("PADDLE_ENVIRONMENT") or "sandbox").strip().lower()
    if environment not in ("sandbox", "production"):
        environment = "sandbox"
    # API product prices (existing env names, unchanged).
    prices = {
        "pro": (env.get("PADDLE_PRICE_PRO") or "").strip(),
        "team": (env.get("PADDLE_PRICE_TEAM") or "").strip(),
    }
    # Kodra app subscription product prices (separate Paddle product).
    app_prices = {
        "pro": (env.get("PADDLE_PRICE_APP_PRO") or "").strip(),
        "team": (env.get("PADDLE_PRICE_APP_TEAM") or "").strip(),
    }
    client_token = (env.get("PADDLE_CLIENT_TOKEN") or "").strip()
    webhook_secret = (env.get("PADDLE_WEBHOOK_SECRET") or "").strip()
    return {
        "environment": environment,
        "client_token": client_token,
        "webhook_secret": webhook_secret,
        "prices": prices,
        "app_prices": app_prices,
        "enabled": bool(client_token and webhook_secret
                        and (any(prices.values())
                             or any(app_prices.values()))),
    }


_PRICE_ENV_NAMES = {
    ("api", "pro"): "PADDLE_PRICE_PRO",
    ("api", "team"): "PADDLE_PRICE_TEAM",
    ("app", "pro"): "PADDLE_PRICE_APP_PRO",
    ("app", "team"): "PADDLE_PRICE_APP_TEAM",
}


def _price_slots(config):
    """All configured (purpose, plan, price_id) slots."""
    slots = []
    for purpose, price_map in (("app", config.get("app_prices", {})),
                               ("api", config.get("prices", {}))):
        for plan in PAID_PLANS:
            price_id = (price_map.get(plan) or "").strip()
            if price_id:
                slots.append((purpose, plan, price_id))
    return slots


def price_conflicts(config):
    """Slots sharing one price id. A duplicated id (e.g. the Kodra API
    Pro pri_... copied into PADDLE_PRICE_APP_PRO) is ambiguous: the
    price alone cannot tell app access from API quota, so those
    plans must not be sold or granted until env is fixed."""
    by_price = {}
    for purpose, plan, price_id in _price_slots(config):
        by_price.setdefault(price_id, []).append((purpose, plan))
    conflicted = set()
    for slots in by_price.values():
        if len(slots) > 1:
            conflicted.update(slots)
    return conflicted


def _conflict_env_names(config, price_id=None):
    names = []
    for purpose, plan, configured in _price_slots(config):
        if (purpose, plan) in price_conflicts(config) and (
                price_id is None or configured == price_id):
            names.append(_PRICE_ENV_NAMES[(purpose, plan)])
    return sorted(names)


def config_body(config: Dict[str, Any], storage: str = "file") -> Dict[str, Any]:
    """Public config: no secrets. The client token is publishable by
    Paddle's design, but it is only handed out by checkout-session.
    ``plans`` is the legacy API-plans shape; ``products`` separates
    the Kodra app subscription from the Kodra API subscription."""
    conflicts = price_conflicts(config)

    def api_plan(plan):
        return {
            "price_usd_month": PLANS[plan]["price_usd_month"],
            "monthly_quota": PLANS[plan]["monthly_quota"],
            "monthly_token_cap": PLANS[plan]["monthly_token_cap"],
            "rate_limit_per_minute": PLANS[plan]["rate_limit_per_minute"],
            "available": bool(config["enabled"]
                              and config["prices"].get(plan)
                              and ("api", plan) not in conflicts),
            "configuration_error": ("api", plan) in conflicts,
        }

    def app_plan(plan):
        return {
            "price_usd_month": APP_PLANS[plan]["price_usd_month"],
            "features": APP_PLANS[plan]["features"],
            "credits_per_month": APP_PLANS[plan]["credits_per_month"],
            "available": bool(config["enabled"]
                              and config.get("app_prices", {}).get(plan)
                              and ("app", plan) not in conflicts),
            "configuration_error": ("app", plan) in conflicts,
        }

    return {
        "enabled": config["enabled"],
        # "postgres" (persistent) or "file" (ephemeral JSON fallback).
        "storage": storage,
        "environment": config["environment"],
        # True when one price id is configured for 2+ plans/products;
        # affected plans report available=false above.
        "configuration_error": bool(conflicts),
        "plans": {plan: api_plan(plan) for plan in PAID_PLANS},
        "products": {
            "app": {"label": "Billing — Kodra app",
                    "plans": {plan: app_plan(plan) for plan in PAID_PLANS}},
            "api": {"label": "API billing — Kodra API",
                    "plans": {plan: api_plan(plan) for plan in PAID_PLANS}},
        },
    }


def _disabled() -> PublicApiError:
    return PublicApiError(
        503, "billing_not_configured",
        "Billing is not set up yet. Please try again later.")


def _hash_claim(claim_id: str) -> str:
    return hashlib.sha256(claim_id.encode("utf-8")).hexdigest()


class ClaimStore:
    """Checkout claims over server/storage.py (Postgres when
    DATABASE_URL is set, else JSON file). Claim ids are stored hashed;
    the plaintext API key lives here only between webhook activation
    and the customer's single claim, then it is wiped."""

    def __init__(self, path: Optional[str] = None, backend: Any = None):
        if backend is None:
            from server.storage import JsonStorage
            backend = JsonStorage(claims_path=path)
        self.path = path
        self.backend = backend
        self.storage_kind = getattr(backend, "kind", "file")

    def _call(self, fn, *args):
        from server.storage import StorageError
        try:
            return fn(*args)
        except StorageError:
            raise PublicApiError(
                503, "storage_unavailable",
                "Kodra storage is unavailable right now. "
                "Try again in a minute.") from None

    def create(self, email: str, plan: str,
               now: Optional[float] = None, purpose: str = "api",
               user_id: Optional[str] = None) -> str:
        now = time.time() if now is None else now
        claim_id = secrets.token_urlsafe(32)
        self._call(self.backend.claim_prune, now)
        self._call(self.backend.claim_insert, {
            "claim_hash": _hash_claim(claim_id),
            "email": email,
            "plan": plan,
            "purpose": purpose,
            "user_id": user_id,
            "status": "pending",
            "api_key": None,
            "key_id": None,
            "created_at": now,
            "expires_at": now + CLAIM_TTL_SECONDS,
        })
        return claim_id

    def find(self, claim_id: str) -> Optional[Dict[str, Any]]:
        digest = _hash_claim(claim_id or "")
        claim = self._call(self.backend.claim_get_by_hash, digest)
        if claim and hmac.compare_digest(
                str(claim.get("claim_hash", "")), digest):
            return dict(claim)
        return None

    def update(self, claim_hash: str, **fields: Any) -> None:
        def transition(claim):
            if claim is None:
                return None, False, None
            claim.update(fields)
            return None, True, None
        self._call(self.backend.mutate_claim, claim_hash, transition)

    def claim_once(self, claim_id: str,
                   now: Optional[float] = None) -> Dict[str, Any]:
        """Return the API key exactly once, then wipe the plaintext.
        Atomic on both backends (lock / SELECT ... FOR UPDATE), so two
        concurrent polls can never both receive the key."""
        now = time.time() if now is None else now
        digest = _hash_claim(claim_id or "")

        def transition(claim):
            if claim is None or not hmac.compare_digest(
                    str(claim.get("claim_hash", "")), digest):
                return None, False, PublicApiError(
                    404, "claim_not_found", "Unknown checkout claim.")
            if claim.get("status") == "claimed":
                purpose = claim.get("purpose") or "api"
                result = {"status": "claimed", "purpose": purpose,
                          "plan": claim.get("plan")}
                if purpose == "app":
                    result["app_plan"] = claim.get("plan")
                return result, False, None
            if float(claim.get("expires_at") or 0) <= now:
                claim["api_key"] = None  # never leave plaintext lying
                claim["status"] = "expired"
                return None, True, PublicApiError(
                    410, "claim_expired",
                    "This checkout link has expired. If you paid, "
                    "contact support and we will issue your key.")
            if claim.get("status") == "paid" and \
                    claim.get("purpose") == "app":
                plan = claim.get("plan")
                claim["status"] = "claimed"
                return {"status": "ready", "purpose": "app",
                        "plan": plan, "app_plan": plan}, True, None
            if claim.get("status") == "paid" and claim.get("api_key"):
                api_key = claim["api_key"]
                plan = claim.get("plan")
                claim["api_key"] = None
                claim["status"] = "claimed"
                return {"status": "ready", "purpose": "api",
                        "api_key": api_key,
                        "plan": plan,
                        "warning": "Copy this key now - it is shown "
                                   "once and stored only as a hash."}, True, None
            return {"status": "pending"}, False, None
        result, error = self._call(self.backend.mutate_claim, digest,
                                   transition)
        if error is not None:
            raise error
        return result


class CheckoutRateLimiter:
    def __init__(self, limit: int = CHECKOUT_RATE_LIMIT_PER_HOUR):
        self.limit = limit
        self._lock = threading.Lock()
        self._windows: Dict[str, List[float]] = {}

    def check(self, ip: str, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            window = [t for t in self._windows.get(ip, [])
                      if now - t < 3600.0]
            if len(window) >= self.limit:
                retry = max(1, int(3600 - (now - window[0])) + 1)
                self._windows[ip] = window
                raise PublicApiError(
                    429, "rate_limit_exceeded",
                    "Too many checkout attempts. Try again later.",
                    retry_after=retry)
            window.append(now)
            self._windows[ip] = window


def create_checkout_session(config: Dict[str, Any], claims: ClaimStore,
                            limiter: CheckoutRateLimiter, ip: str,
                            payload: Any,
                            user: Optional[Dict[str, Any]] = None,
                            ) -> Dict[str, Any]:
    """Start a Paddle checkout for a logged-in account.

    purpose="app" buys Kodra app access; purpose="api" buys an API
    key/quota. They are separate Paddle products with separate price
    env vars. The account email is used — there is no billing-email
    field anymore."""
    if not config["enabled"]:
        raise _disabled()
    if not user:
        raise PublicApiError(
            401, "login_required",
            "Log in to Kodra first, then subscribe.")
    if user.get("email_verified") is False:
        raise PublicApiError(
            403, "email_not_verified",
            "Verify your email first, then subscribe. "
            "Tap Resend verification email in Kodra and click "
            "the link we send you.")
    if not isinstance(payload, dict):
        raise PublicApiError(400, "invalid_body",
                             "Request body must be a JSON object.")
    purpose = str(payload.get("purpose") or "api").strip().lower()
    if purpose not in PURPOSES:
        raise PublicApiError(
            422, "invalid_purpose",
            "Purpose must be 'app' (Kodra subscription) or "
            "'api' (Kodra API).")
    plan = str(payload.get("plan") or "").strip().lower()
    if plan not in PAID_PLANS:
        raise PublicApiError(
            422, "invalid_plan",
            f"Plan must be one of: {', '.join(PAID_PLANS)}.")
    price_map = config["app_prices"] if purpose == "app" else config["prices"]
    price_id = price_map.get(plan) or ""
    if not price_id:
        raise PublicApiError(
            503, "billing_not_configured",
            "That subscription is not set up yet. "
            "Please try again later.")
    if (purpose, plan) in price_conflicts(config):
        logger.error(
            "billing checkout refused: duplicate Paddle price id in %s",
            ", ".join(_conflict_env_names(config, price_id)))
        raise PublicApiError(
            503, "billing_misconfigured",
            "Billing setup needs attention before this subscription "
            "can be sold. Please try again later.")
    email = str(user.get("email") or "").strip().lower()
    limiter.check(ip or "unknown")
    claim_id = claims.create(email, plan, purpose=purpose,
                             user_id=user.get("id"))
    return {
        "claim_id": claim_id,
        "price_id": price_id,
        "client_token": config["client_token"],
        "environment": config["environment"],
        "purpose": purpose,
        "plan": plan,
        "email": email,
        "user_id": user.get("id"),
        "custom_data": {"claim_id": claim_id, "purpose": purpose,
                        "plan": plan, "user_id": user.get("id"),
                        "email": email},
    }


def verify_paddle_signature(secret: str, header: Optional[str],
                            raw_body: bytes,
                            now: Optional[float] = None) -> bool:
    """Paddle Billing: `Paddle-Signature: ts=<unix>;h1=<hex>` where h1 is
    HMAC-SHA256(secret, "<ts>:<raw_body>"). Constant-time compare, and
    reject timestamps older than 5 minutes (replay guard)."""
    if not secret or not header:
        return False
    parts: Dict[str, str] = {}
    for piece in header.split(";"):
        if "=" in piece:
            key, value = piece.split("=", 1)
            parts[key.strip()] = value.strip()
    ts_raw, signature = parts.get("ts", ""), parts.get("h1", "")
    if not ts_raw or not signature:
        return False
    try:
        ts = int(ts_raw)
    except ValueError:
        return False
    now = time.time() if now is None else now
    if abs(now - ts) > SIGNATURE_TOLERANCE_SECONDS:
        return False
    expected = hmac.new(secret.encode("utf-8"),
                        ts_raw.encode("utf-8") + b":" + raw_body,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.lower())


def _purpose_plan_for_price(config: Dict[str, Any],
                            price_id: Optional[str]):
    """(purpose, plan) for a price id, or (None, None). The price id
    is authoritative: an app price can never issue an API key and an
    API price can never grant app access, whatever custom_data says.
    A price id configured for multiple slots is ambiguous and maps
    to nothing — granting either product would be a guess."""
    matches = [(purpose, plan)
               for purpose, plan, configured in _price_slots(config)
               if price_id and hmac.compare_digest(
                   configured, str(price_id))]
    if len(matches) == 1:
        return matches[0]
    return None, None


def _plan_for_price(config: Dict[str, Any],
                    price_id: Optional[str]) -> Optional[str]:
    return _purpose_plan_for_price(config, price_id)[1]


def _event_fields(event: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize subscription.* and transaction.completed payloads."""
    data = event.get("data") or {}
    custom = data.get("custom_data") or {}
    price_id = None
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        price = item.get("price")
        if isinstance(price, dict) and price.get("id"):
            price_id = price["id"]
            break
        if item.get("price_id"):
            price_id = item["price_id"]
            break
    period = data.get("current_billing_period") or data.get("billing_period") or {}
    return {
        "event_type": str(event.get("event_type") or ""),
        "subscription_id": data.get("id") if str(
            event.get("event_type") or "").startswith("subscription.")
            else data.get("subscription_id"),
        "customer_id": data.get("customer_id"),
        "status": str(data.get("status") or "").strip().lower() or None,
        "price_id": price_id,
        "claim_id": custom.get("claim_id"),
        "email": (str(custom.get("email") or "").strip().lower() or None),
        "plan_hint": (str(custom.get("plan") or "").strip().lower() or None),
        "purpose_hint": (str(custom.get("purpose") or "").strip().lower()
                         or None),
        "user_id": custom.get("user_id"),
        "current_period_end": period.get("ends_at") if isinstance(
            period, dict) else None,
    }


def _resolve_user(accounts, fields, claim):
    """Account for a webhook: by app subscription id, then the
    user_id in custom_data/claim, then the checkout email."""
    if accounts is None:
        return None
    user = accounts.find_by_app_subscription(fields["subscription_id"])
    if user:
        return user
    user_id = fields.get("user_id") or (claim or {}).get("user_id")
    if user_id:
        user = accounts.get_by_id(user_id)
        if user:
            return user
    email = fields.get("email") or (claim or {}).get("email")
    return accounts.get_by_email(email) if email else None


def handle_webhook(config: Dict[str, Any], keys: ApiKeyStore,
                   claims: ClaimStore, raw_body: bytes,
                   signature_header: Optional[str],
                   now: Optional[float] = None,
                   accounts: Any = None) -> Dict[str, Any]:
    """Verify + apply one Paddle webhook. Raises PublicApiError(401) on a
    bad/stale signature. Unknown prices/events are acknowledged (200) so
    Paddle does not retry forever, but change nothing. Idempotent.

    purpose="app" (Kodra subscription price): grants/updates app_plan
    on the account, issues NO API key. purpose="api" (Kodra API
    price): issues/updates the API key + api_plan, grants NO app
    access. The price id decides the purpose."""
    if not config["webhook_secret"]:
        raise _disabled()
    if not verify_paddle_signature(config["webhook_secret"],
                                   signature_header, raw_body, now=now):
        raise PublicApiError(401, "invalid_signature",
                             "Invalid webhook signature.")
    try:
        event = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise PublicApiError(400, "invalid_body",
                             "Webhook body must be JSON.")
    if not isinstance(event, dict):
        raise PublicApiError(400, "invalid_body",
                             "Webhook body must be a JSON object.")

    fields = _event_fields(event)
    event_type = fields["event_type"]
    handled = event_type.startswith("subscription.") or \
        event_type == "transaction.completed"
    if not handled or not fields["subscription_id"]:
        return {"received": True, "ignored": event_type or "unknown"}

    purpose, plan = _purpose_plan_for_price(config, fields["price_id"])
    if plan is None:
        # Not one of our configured prices (or prices not set yet):
        # acknowledge so Paddle stops retrying, change nothing.
        if fields["price_id"] and any(
                configured == fields["price_id"]
                for _, _, configured in _price_slots(config)):
            logger.error(
                "billing webhook ignored: duplicate Paddle price id "
                "in %s (event=%s); fix Render env so app and API "
                "price ids differ",
                ", ".join(_conflict_env_names(config, fields["price_id"])),
                event_type)
            return {"received": True,
                    "ignored": "duplicate_price_configuration"}
        logger.warning(
            "billing webhook ignored: unknown price (event=%s, "
            "purpose_hint=%s)", event_type, fields.get("purpose_hint"))
        return {"received": True, "ignored": "unknown_price"}

    status = fields["status"]
    if event_type == "transaction.completed":
        status = status or "active"
    claim = claims.find(fields["claim_id"]) if fields["claim_id"] else None
    claim_purpose = (claim or {}).get("purpose")
    if (fields.get("purpose_hint") not in (None, purpose)
            or claim_purpose not in (None, purpose)):
        # Price stays authoritative; log only, no ids/secrets.
        logger.warning(
            "billing webhook purpose mismatch: price purpose=%s "
            "custom_data purpose=%s claim purpose=%s event=%s",
            purpose, fields.get("purpose_hint"), claim_purpose,
            event_type)
    user = _resolve_user(accounts, fields, claim)
    downgrade = status in _DOWNGRADE_STATUSES or event_type in (
        "subscription.canceled", "subscription.paused")
    grace = status in _GRACE_STATUSES or event_type == "subscription.past_due"
    activate = status in _ACTIVE_STATUSES or event_type in (
        "subscription.created", "subscription.activated",
        "transaction.completed")

    # ---- Kodra app subscription: account access, no API key ----
    if purpose == "app":
        if user is None:
            logger.warning(
                "billing webhook ignored: app subscription with no "
                "matching account (event=%s)", event_type)
            return {"received": True, "ignored": "app_user_not_found"}
        if downgrade:
            # Immediate downgrade in v1 (documented in BILLING.md).
            accounts.update_user(
                user["id"], app_plan="free",
                app_subscription_status=status or "canceled",
                app_current_period_end=fields["current_period_end"],
                app_paddle_subscription_id=fields["subscription_id"])
            return {"received": True, "action": "app_downgraded"}
        if grace:
            accounts.update_user(
                user["id"], app_subscription_status="past_due",
                app_current_period_end=fields["current_period_end"],
                app_paddle_subscription_id=fields["subscription_id"])
            return {"received": True, "action": "app_past_due_grace"}
        if activate:
            accounts.update_user(
                user["id"], app_plan=plan,
                app_subscription_status="active",
                app_current_period_end=fields["current_period_end"],
                app_paddle_customer_id=fields["customer_id"],
                app_paddle_subscription_id=fields["subscription_id"])
            if claim and claim.get("status") != "claimed":
                claims.update(claim["claim_hash"], status="paid",
                              plan=plan, purpose="app",
                              user_id=user["id"])
            return {"received": True, "action": "app_activated"}
        accounts.update_user(
            user["id"],
            app_subscription_status=status or user.get(
                "app_subscription_status"),
            app_current_period_end=fields["current_period_end"],
            app_paddle_subscription_id=fields["subscription_id"])
        return {"received": True, "action": "app_recorded"}

    # ---- Kodra API subscription: API key/quota, no app access ----
    existing = keys.find_by_subscription(fields["subscription_id"])

    if downgrade:
        if existing:
            keys.update_key(
                existing["id"], plan="free",
                subscription_status=status or "canceled",
                current_period_end=fields["current_period_end"])
        if user is not None:
            accounts.link_existing_keys(user)
        return {"received": True, "action": "downgraded"}

    if grace:
        if existing:
            keys.update_key(existing["id"], subscription_status="past_due",
                            current_period_end=fields["current_period_end"])
        if user is not None:
            accounts.update_user(user["id"],
                                 api_subscription_status="past_due")
        return {"received": True, "action": "past_due_grace"}

    if activate:
        if existing:
            keys.update_key(
                existing["id"], plan=plan, subscription_status="active",
                paddle_customer_id=fields["customer_id"],
                current_period_end=fields["current_period_end"],
                user_id=(user or {}).get("id"))
            if user is not None:
                accounts.link_existing_keys(user)
            return {"received": True, "action": "updated"}
        if claim and claim.get("key_id"):
            return {"received": True, "action": "already_issued"}
        email = fields["email"] or (claim or {}).get("email") or \
            (user or {}).get("email") or ""
        record, plaintext = keys.create_key(
            name=f"{email or 'Paddle customer'} ({plan})",
            owner=email, plan=plan, owner_email=email,
            user_id=(user or {}).get("id"),
            paddle_customer_id=fields["customer_id"],
            paddle_subscription_id=fields["subscription_id"],
            subscription_status="active",
            current_period_end=fields["current_period_end"])
        if user is not None:
            accounts.link_existing_keys(user)
        if claim:
            claims.update(claim["claim_hash"], status="paid",
                          api_key=plaintext, key_id=record["id"],
                          plan=plan, purpose="api",
                          user_id=(user or {}).get("id"))
            return {"received": True, "action": "key_created"}
        # Paid without a claim (e.g. checkout from a Paddle payment
        # link): key exists but nobody can claim the plaintext; it is
        # linked to the account by email if one exists, else an admin
        # can see it in the key list and reissue.
        return {"received": True, "action": "key_created_no_claim"}

    if existing:
        keys.update_key(existing["id"],
                        subscription_status=status or existing.get(
                            "subscription_status"),
                        current_period_end=fields["current_period_end"])
    return {"received": True, "action": "recorded"}
