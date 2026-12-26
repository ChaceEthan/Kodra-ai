"""
Kodra user accounts + separate entitlements (torch-free).

Two different products, two different plans on one account:

- ``app_plan`` (free/pro/team): using Kodra itself — chat, Run mode,
  GitHub Fix. Sold as the "Kodra subscription" Paddle product
  (PADDLE_PRICE_APP_PRO / PADDLE_PRICE_APP_TEAM).
- ``api_plan`` (free/pro/team): the developer API key + quota only.
  Sold as the separate "Kodra API" Paddle product
  (PADDLE_PRICE_PRO / PADDLE_PRICE_TEAM). Buying API does NOT unlock
  Run/GitHub Fix, and buying the app subscription does NOT issue an
  API key.

Passwords are hashed with scrypt (stdlib, per-user salt). Session
tokens are random, shown to the browser once at login, and stored
only as SHA-256 hashes with an expiry. Storage is Postgres when
DATABASE_URL is set, else JSON files (local dev; see DATABASE.md).

Known v1 limitations (documented, not faked): no email verification
and no password-reset email yet, so signup proves only that the
person chose that email + password. Existing API keys bought with
the same email are linked to the account on signup/login by
owner_email; before public launch add email verification so that
linking is proof-based.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from server.public_api import PLANS, PublicApiError, public_record

# Credits/spend caps: server/usage_meter.py (pricing safety).
APP_PLANS: Dict[str, Dict[str, Any]] = {
    "free": {"price_usd_month": 0, "credits_per_month": 50,
             "features": "Ask chat (read-only), 50 credits/mo"},
    "pro": {"price_usd_month": 19, "credits_per_month": 400,
            "features": "Ask + Run mode + GitHub Fix, 400 credits/mo"},
    "team": {"price_usd_month": 49, "credits_per_month": 1200,
             "features": "Ask + Run mode + GitHub Fix, 1,200 credits/mo"},
}
PAID_APP_PLANS = ("pro", "team")
PLAN_RANK = {"free": 0, "pro": 1, "team": 2}
SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
SESSION_PREFIX = "kodra_sess_"
AUTH_RATE_LIMIT_PER_HOUR = 20
MAX_ACTIVE_API_KEYS_PER_ACCOUNT = 5
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# scrypt work factors (OWASP-recommended interactive-login range).
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SCRYPT_DKLEN = 16384, 8, 1, 32


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_email(email: Any) -> str:
    email = str(email or "").strip().lower()
    if not _EMAIL_RE.match(email) or len(email) > 254:
        raise PublicApiError(422, "invalid_email",
                             "Enter a valid email address.")
    return email


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt,
                            n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
                            dklen=_SCRYPT_DKLEN)
    return "scrypt${}${}${}${}${}".format(
        _SCRYPT_N, _SCRYPT_R, _SCRYPT_P,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        digest = hashlib.scrypt(
            password.encode("utf-8"), salt=base64.b64decode(salt_b64),
            n=int(n), r=int(r), p=int(p), dklen=len(expected))
    except Exception:
        return False
    return hmac.compare_digest(digest, expected)


# Verified against when the email is unknown, so login timing does
# not reveal whether an account exists.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthRateLimiter:
    """Per (ip, email) cap on signup/login attempts."""

    def __init__(self, limit: int = AUTH_RATE_LIMIT_PER_HOUR):
        self.limit = limit
        self._lock = threading.Lock()
        self._windows: Dict[str, List[float]] = {}

    def check(self, ip: str, email: str,
              now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        key = f"{ip or 'unknown'}|{email}"
        with self._lock:
            window = [t for t in self._windows.get(key, [])
                      if now - t < 3600.0]
            if len(window) >= self.limit:
                retry = max(1, int(3600 - (now - window[0])) + 1)
                self._windows[key] = window
                raise PublicApiError(
                    429, "rate_limit_exceeded",
                    "Too many attempts. Try again later.",
                    retry_after=retry)
            window.append(now)
            self._windows[key] = window


def has_paid_app(user: Optional[Dict[str, Any]]) -> bool:
    """Paid Kodra app subscription currently granting access.
    past_due keeps access (grace while Paddle retries the card)."""
    if not user:
        return False
    return (user.get("app_plan") in PAID_APP_PLANS
            and user.get("app_subscription_status")
            in ("active", "trialing", "past_due"))


def require_paid_app(user: Optional[Dict[str, Any]]) -> None:
    if has_paid_app(user):
        return
    if user:
        raise PublicApiError(
            403, "upgrade_required",
            "This needs a Kodra Pro or Team subscription. "
            "Open Plans to upgrade — the API plan is separate and "
            "does not unlock Run mode or GitHub Fix.")
    raise PublicApiError(
        401, "login_required",
        "Log in to Kodra first. Run mode and GitHub Fix need a "
        "Kodra Pro or Team subscription.")


class AccountStore:
    """Users + sessions over server/storage.py. ``keys`` is the
    ApiKeyStore used to link/surface pre-existing API keys bought
    with the same email (owner_email)."""

    def __init__(self, path: Optional[str] = None, backend: Any = None,
                 keys: Any = None):
        if backend is None:
            from server.storage import JsonStorage
            backend = JsonStorage(users_path=path)
        self.path = path
        self.backend = backend
        self.keys = keys
        self.storage_kind = getattr(backend, "kind", "file")
        self.limiter = AuthRateLimiter()

    def _call(self, fn, *args):
        from server.storage import StorageError
        try:
            return fn(*args)
        except StorageError:
            raise PublicApiError(
                503, "storage_unavailable",
                "Kodra storage is unavailable right now. "
                "Try again in a minute.") from None

    # -- signup / login / logout ---------------------------------------
    def signup(self, email: Any, password: Any, ip: str = "") -> Dict[str, Any]:
        email = normalize_email(email)
        password = str(password or "")
        if len(password) < 8:
            raise PublicApiError(
                422, "weak_password",
                "Use a password of at least 8 characters.")
        if len(password) > 256:
            raise PublicApiError(422, "weak_password",
                                 "That password is too long.")
        self.limiter.check(ip, email)
        record = {
            "id": "usr_" + secrets.token_hex(10),
            "email": email,
            "password_hash": hash_password(password),
            "app_plan": "free",
            "app_subscription_status": None,
            "app_current_period_end": None,
            "app_paddle_customer_id": None,
            "app_paddle_subscription_id": None,
            "api_plan": "free",
            "api_subscription_status": None,
            "created_at": _now_iso(),
        }
        if not self._call(self.backend.user_insert, record):
            raise PublicApiError(
                409, "email_taken",
                "An account with this email already exists. Log in.")
        user = self.link_existing_keys(record)
        return self._start_session(user)

    def login(self, email: Any, password: Any, ip: str = "") -> Dict[str, Any]:
        email = normalize_email(email)
        password = str(password or "")
        self.limiter.check(ip, email)
        user = self._call(self.backend.user_get_by_email, email)
        stored = (user or {}).get("password_hash") or _DUMMY_HASH
        if not user or not verify_password(password, stored):
            raise PublicApiError(
                401, "invalid_credentials",
                "Email or password is incorrect.")
        user = self.link_existing_keys(user)
        return self._start_session(user)

    def _start_session(self, user: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        self._call(self.backend.session_prune, now)
        token = SESSION_PREFIX + secrets.token_urlsafe(32)
        self._call(self.backend.session_insert, {
            "token_hash": _hash_token(token),
            "user_id": user["id"],
            "created_at": now,
            "expires_at": now + SESSION_TTL_SECONDS,
        })
        return {"token": token,
                "user": self.public_user(user, include_keys=True)}

    def authenticate(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        digest = _hash_token(token.strip())
        session = self._call(self.backend.session_get_by_hash, digest)
        if not session or not hmac.compare_digest(
                str(session.get("token_hash", "")), digest):
            return None
        if float(session.get("expires_at") or 0) <= time.time():
            self._call(self.backend.session_delete, digest)
            return None
        return self._call(self.backend.user_get_by_id,
                          session.get("user_id") or "")

    def logout(self, token: Optional[str]) -> None:
        if token:
            self._call(self.backend.session_delete,
                       _hash_token(token.strip()))

    # -- linking pre-existing API keys ----------------------------------
    def link_existing_keys(self, user: Dict[str, Any]) -> Dict[str, Any]:
        """Attach API keys bought before accounts existed (same
        owner_email, e.g. a sandbox Team key) and refresh api_plan.
        Never touches app_plan: an API purchase is not app access."""
        if self.keys is None:
            return user
        best_plan, best_status = "free", None
        for key in self.keys.list_keys():
            if (key.get("owner_email") or "").lower() != user["email"]:
                continue
            if key.get("revoked_at"):
                continue
            if not key.get("user_id"):
                self.keys.update_key(key["id"], user_id=user["id"])
            if PLAN_RANK.get(key.get("plan"), 0) >= PLAN_RANK[best_plan]:
                best_plan = key.get("plan") or "free"
                best_status = key.get("subscription_status")
        if (user.get("api_plan") != best_plan
                or user.get("api_subscription_status") != best_status):
            user = self.update_user(
                user["id"], api_plan=best_plan,
                api_subscription_status=best_status) or user
        return user

    def api_keys_for(self, user: Dict[str, Any]) -> List[Dict[str, Any]]:
        if self.keys is None:
            return []
        return [k for k in self.keys.list_keys()
                if k.get("user_id") == user["id"]
                or (not k.get("user_id")
                    and (k.get("owner_email") or "").lower()
                    == user["email"])]

    def create_own_api_key(self, user: Optional[Dict[str, Any]],
                           name: Any):
        """Create a key for a logged-in account. Plan/quota follow the
        account's current api_plan (never client input). At most
        MAX_ACTIVE_API_KEYS_PER_ACCOUNT active keys per account, so
        creating keys cannot multiply quota without bound; revoke an
        old key to make room. Returns (public record, plaintext once).
        """
        if not user:
            raise PublicApiError(
                401, "login_required",
                "Log in to Kodra first to create an API key.")
        name = str(name or "").strip()
        if not name:
            raise PublicApiError(
                422, "invalid_name",
                "Give the key a name you will recognize.")
        if len(name) > 80:
            raise PublicApiError(
                422, "invalid_name",
                "That key name is too long (80 characters max).")
        if self.keys is None:
            raise PublicApiError(
                503, "storage_unavailable",
                "Kodra storage is unavailable right now. "
                "Try again in a minute.")
        # Preserve an active paid api_plan even if its original key
        # was revoked/lost: link_existing_keys derives plan from
        # surviving keys, which would downgrade a paying user who is
        # creating a replacement key.
        prior_plan = user.get("api_plan") or "free"
        prior_active = user.get("api_subscription_status") in (
            "active", "trialing", "past_due")
        user = self.link_existing_keys(user)
        active = [k for k in self.api_keys_for(user)
                  if not k.get("revoked_at")]
        if len(active) >= MAX_ACTIVE_API_KEYS_PER_ACCOUNT:
            raise PublicApiError(
                409, "key_limit_reached",
                f"You already have {MAX_ACTIVE_API_KEYS_PER_ACCOUNT} "
                "active API keys. Revoke one you no longer use, "
                "then create a new key.")
        plan = user.get("api_plan") or "free"
        if prior_active and PLAN_RANK.get(prior_plan, 0) > \
                PLAN_RANK.get(plan, 0):
            plan = prior_plan
        if plan not in PLANS:
            plan = "free"
        return self.keys.create_key(
            name, plan=plan, owner_email=user["email"],
            user_id=user["id"])

    # -- updates (billing webhook) --------------------------------------
    def get_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        return self._call(self.backend.user_get_by_email,
                          (email or "").strip().lower())

    def get_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        return self._call(self.backend.user_get_by_id, user_id or "")

    def find_by_app_subscription(
            self, subscription_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not subscription_id:
            return None
        return self._call(self.backend.user_get_by_app_subscription,
                          subscription_id)

    def update_user(self, user_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {"app_plan", "app_subscription_status",
                   "app_current_period_end", "app_paddle_customer_id",
                   "app_paddle_subscription_id", "api_plan",
                   "api_subscription_status"}

        def transition(record):
            if record is None:
                return None, False, None
            for field, value in fields.items():
                if field in allowed and value is not None:
                    record[field] = value
            return dict(record), True, None
        result, _ = self._call(self.backend.mutate_user, user_id, transition)
        return result

    # -- app credits + spend cap (server/usage_meter.py) ----------------
    def reserve_app_action(self, user: Dict[str, Any], action: str):
        """Check credits + hard spend cap and deduct/reserve BEFORE
        paid work starts. Raises PublicApiError(429) when exhausted.
        Returns the public credits summary."""
        from server.usage_meter import reserve_transition
        result, error = self._call(
            self.backend.mutate_user, user["id"],
            reserve_transition(action))
        if error is not None:
            raise error
        return result

    def settle_app_action(self, user_id: str, action: str,
                          actual_cost_usd: float,
                          refund_credits: bool = False):
        """Settle a reservation to the metered estimate. Best-effort:
        metering must never break a completed answer."""
        from server.usage_meter import settle_transition
        try:
            result, _ = self._call(
                self.backend.mutate_user, user_id,
                settle_transition(action, actual_cost_usd,
                                  refund_credits=refund_credits))
            return result
        except Exception:
            return None

    def public_user(self, user: Dict[str, Any],
                    include_keys: bool = False) -> Dict[str, Any]:
        body = {
            "id": user.get("id"),
            "email": user.get("email"),
            "app_plan": user.get("app_plan") or "free",
            "app_subscription_status": user.get("app_subscription_status"),
            "app_current_period_end": user.get("app_current_period_end"),
            "api_plan": user.get("api_plan") or "free",
            "api_subscription_status": user.get("api_subscription_status"),
            "has_paid_app": has_paid_app(user),
            "created_at": user.get("created_at"),
            "credits": _credits_summary(user),
        }
        if include_keys:
            body["api_keys"] = self.api_keys_for(user)
        return body


def _credits_summary(user: Dict[str, Any]) -> Dict[str, Any]:
    from server.usage_meter import usage_summary
    return usage_summary(user)


def default_users_path() -> str:
    return os.environ.get("KODRA_USERS_FILE") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "users.json")
