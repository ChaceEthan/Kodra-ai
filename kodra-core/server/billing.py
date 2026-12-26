"""
Paddle billing / subscriptions for the Kodra public API (torch-free).

Paddle is the merchant of record: it runs checkout, charges the card,
and handles VAT/sales tax. Kodra never sees card details. Flow:

1. Dashboard asks POST /api/billing/checkout-session {email, plan}.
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

Storage is JSON files (keys + claims), same ephemeral-disk warning as
public_api.py: on Render free a restart wipes customer keys AND pending
claims. Move both stores to Postgres/Supabase before real launch.
See BILLING.md for setup. Stdlib only.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from typing import Any, Dict, List, Optional

from server.public_api import PLANS, ApiKeyStore, PublicApiError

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
    prices = {
        "pro": (env.get("PADDLE_PRICE_PRO") or "").strip(),
        "team": (env.get("PADDLE_PRICE_TEAM") or "").strip(),
    }
    client_token = (env.get("PADDLE_CLIENT_TOKEN") or "").strip()
    webhook_secret = (env.get("PADDLE_WEBHOOK_SECRET") or "").strip()
    return {
        "environment": environment,
        "client_token": client_token,
        "webhook_secret": webhook_secret,
        "prices": prices,
        "enabled": bool(client_token and webhook_secret
                        and any(prices.values())),
    }


def config_body(config: Dict[str, Any]) -> Dict[str, Any]:
    """Public config: no secrets. The client token is publishable by
    Paddle's design, but it is only handed out by checkout-session."""
    return {
        "enabled": config["enabled"],
        "environment": config["environment"],
        "plans": {
            plan: {
                "price_usd_month": PLANS[plan]["price_usd_month"],
                "monthly_quota": PLANS[plan]["monthly_quota"],
                "rate_limit_per_minute": PLANS[plan]["rate_limit_per_minute"],
                "available": bool(config["enabled"]
                                  and config["prices"].get(plan)),
            }
            for plan in PAID_PLANS
        },
    }


def _disabled() -> PublicApiError:
    return PublicApiError(
        503, "billing_not_configured",
        "Billing is not set up yet. Please try again later.")


def _hash_claim(claim_id: str) -> str:
    return hashlib.sha256(claim_id.encode("utf-8")).hexdigest()


class ClaimStore:
    """JSON-file store for checkout claims. Claim ids are stored hashed;
    the plaintext API key lives here only between webhook activation and
    the customer's single claim, then it is wiped. File is chmod 600."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def _load(self) -> List[Dict[str, Any]]:
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        claims = data.get("claims") if isinstance(data, dict) else None
        return claims if isinstance(claims, list) else []

    def _save(self, claims: List[Dict[str, Any]]) -> None:
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"claims": claims}, f, indent=2)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def create(self, email: str, plan: str,
               now: Optional[float] = None) -> str:
        now = time.time() if now is None else now
        claim_id = secrets.token_urlsafe(32)
        with self._lock:
            claims = [c for c in self._load()
                      if float(c.get("expires_at") or 0) > now
                      or c.get("status") == "claimed"]
            claims.append({
                "claim_hash": _hash_claim(claim_id),
                "email": email,
                "plan": plan,
                "status": "pending",
                "api_key": None,
                "key_id": None,
                "created_at": now,
                "expires_at": now + CLAIM_TTL_SECONDS,
            })
            self._save(claims)
        return claim_id

    def find(self, claim_id: str) -> Optional[Dict[str, Any]]:
        digest = _hash_claim(claim_id or "")
        with self._lock:
            for claim in self._load():
                if hmac.compare_digest(str(claim.get("claim_hash", "")),
                                       digest):
                    return dict(claim)
        return None

    def update(self, claim_hash: str, **fields: Any) -> None:
        with self._lock:
            claims = self._load()
            for claim in claims:
                if claim.get("claim_hash") == claim_hash:
                    claim.update(fields)
                    self._save(claims)
                    return

    def claim_once(self, claim_id: str,
                   now: Optional[float] = None) -> Dict[str, Any]:
        """Return the API key exactly once, then wipe the plaintext."""
        now = time.time() if now is None else now
        digest = _hash_claim(claim_id or "")
        with self._lock:
            claims = self._load()
            for claim in claims:
                if not hmac.compare_digest(
                        str(claim.get("claim_hash", "")), digest):
                    continue
                if claim.get("status") == "claimed":
                    return {"status": "claimed"}
                if float(claim.get("expires_at") or 0) <= now:
                    claim["api_key"] = None  # never leave plaintext lying
                    claim["status"] = "expired"
                    self._save(claims)
                    raise PublicApiError(
                        410, "claim_expired",
                        "This checkout link has expired. If you paid, "
                        "contact support and we will issue your key.")
                if claim.get("status") == "paid" and claim.get("api_key"):
                    api_key = claim["api_key"]
                    plan = claim.get("plan")
                    claim["api_key"] = None
                    claim["status"] = "claimed"
                    self._save(claims)
                    return {"status": "ready", "api_key": api_key,
                            "plan": plan,
                            "warning": "Copy this key now - it is shown "
                                       "once and stored only as a hash."}
                return {"status": "pending"}
        raise PublicApiError(404, "claim_not_found",
                             "Unknown checkout claim.")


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
                            payload: Any) -> Dict[str, Any]:
    if not config["enabled"]:
        raise _disabled()
    if not isinstance(payload, dict):
        raise PublicApiError(400, "invalid_body",
                             "Request body must be a JSON object.")
    email = str(payload.get("email") or "").strip().lower()
    plan = str(payload.get("plan") or "").strip().lower()
    if not _EMAIL_RE.match(email) or len(email) > 254:
        raise PublicApiError(422, "invalid_email",
                             "A valid email address is required.")
    if plan not in PAID_PLANS:
        raise PublicApiError(
            422, "invalid_plan",
            f"Plan must be one of: {', '.join(PAID_PLANS)}.")
    price_id = config["prices"].get(plan) or ""
    if not price_id:
        raise _disabled()
    limiter.check(ip or "unknown")
    claim_id = claims.create(email, plan)
    return {
        "claim_id": claim_id,
        "price_id": price_id,
        "client_token": config["client_token"],
        "environment": config["environment"],
        "plan": plan,
        "email": email,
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


def _plan_for_price(config: Dict[str, Any],
                    price_id: Optional[str]) -> Optional[str]:
    for plan, configured in config["prices"].items():
        if configured and price_id and hmac.compare_digest(
                configured, str(price_id)):
            return plan
    return None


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
        "current_period_end": period.get("ends_at") if isinstance(
            period, dict) else None,
    }


def handle_webhook(config: Dict[str, Any], keys: ApiKeyStore,
                   claims: ClaimStore, raw_body: bytes,
                   signature_header: Optional[str],
                   now: Optional[float] = None) -> Dict[str, Any]:
    """Verify + apply one Paddle webhook. Raises PublicApiError(401) on a
    bad/stale signature. Unknown prices/events are acknowledged (200) so
    Paddle does not retry forever, but change nothing. Idempotent: a
    subscription that already has a key never gets a second one."""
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

    plan = _plan_for_price(config, fields["price_id"])
    if plan is None:
        # Not one of our configured prices (or prices not set yet):
        # acknowledge so Paddle stops retrying, change nothing.
        return {"received": True, "ignored": "unknown_price"}

    status = fields["status"]
    if event_type == "transaction.completed":
        status = status or "active"
    existing = keys.find_by_subscription(fields["subscription_id"])

    if status in _DOWNGRADE_STATUSES or \
            event_type in ("subscription.canceled", "subscription.paused"):
        # Cancellation takes effect immediately in v1 (key drops to the
        # free quota but keeps working). Honoring "until period end"
        # needs a scheduler; documented in BILLING.md.
        if existing:
            keys.update_key(
                existing["id"], plan="free",
                subscription_status=status or "canceled",
                current_period_end=fields["current_period_end"])
        return {"received": True, "action": "downgraded"}

    if status in _GRACE_STATUSES or event_type == "subscription.past_due":
        if existing:
            keys.update_key(existing["id"], subscription_status="past_due",
                            current_period_end=fields["current_period_end"])
        return {"received": True, "action": "past_due_grace"}

    if status in _ACTIVE_STATUSES or event_type in (
            "subscription.created", "subscription.activated",
            "transaction.completed"):
        if existing:
            keys.update_key(
                existing["id"], plan=plan, subscription_status="active",
                paddle_customer_id=fields["customer_id"],
                current_period_end=fields["current_period_end"])
            return {"received": True, "action": "updated"}
        # First activation: create the customer's key exactly once.
        claim = claims.find(fields["claim_id"]) if fields["claim_id"] else None
        if claim and claim.get("key_id"):
            return {"received": True, "action": "already_issued"}
        email = fields["email"] or (claim or {}).get("email") or ""
        record, plaintext = keys.create_key(
            name=f"{email or 'Paddle customer'} ({plan})",
            owner=email, plan=plan, owner_email=email,
            paddle_customer_id=fields["customer_id"],
            paddle_subscription_id=fields["subscription_id"],
            subscription_status="active",
            current_period_end=fields["current_period_end"])
        if claim:
            claims.update(claim["claim_hash"], status="paid",
                          api_key=plaintext, key_id=record["id"],
                          plan=plan)
            return {"received": True, "action": "key_created"}
        # Paid without a claim (e.g. checkout from a Paddle payment link):
        # key exists but nobody can claim the plaintext; admin can see it
        # in the key list and reissue. Logged by caller via action name.
        return {"received": True, "action": "key_created_no_claim"}

    # subscription.updated with some other status: record it, keep plan.
    if existing:
        keys.update_key(existing["id"],
                        subscription_status=status or existing.get(
                            "subscription_status"),
                        current_period_end=fields["current_period_end"])
    return {"received": True, "action": "recorded"}
