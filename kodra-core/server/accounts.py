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

Email verification + password reset (server/emailer.py, Resend):
new signups get a verification link (24h, single-use, hashed at
rest) when RESEND_API_KEY is set; unverified users can log in and
use Ask chat, but Paddle checkout and same-email API-key linking
require a verified email. Accounts created before verification
existed (no email_verified field) are grandfathered as verified,
and when email is not configured new accounts are marked verified
so nobody is locked out. Password reset links expire in 1h, are
single-use, and invalidate all sessions.
"""
import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from server.emailer import EmailError
from server.public_api import PLANS, PublicApiError, public_record

logger = logging.getLogger("kodra.accounts")


def _log_email_failure(context: str, exc: Exception) -> None:
    """Server-side diagnostic only: error type/code, never the API
    key, token, recipient, or email body. EmailError messages are
    safe codes (e.g. resend_http_403, email_not_configured)."""
    code = str(exc) if isinstance(exc, EmailError) else ""
    logger.warning("email send failed (%s): %s %s",
                   context, type(exc).__name__, code)

# Credits/spend caps: server/usage_meter.py (pricing safety).
APP_PLANS: Dict[str, Dict[str, Any]] = {
    "free": {"price_usd_month": 0, "credits_per_month": 50,
             "features": "Ask chat (read-only), 50 credits/mo"},
    "pro": {"price_usd_month": 19, "credits_per_month": 400,
            "features": "Ask + Build + GitHub Fix, 400 credits/mo"},
    "team": {"price_usd_month": 49, "credits_per_month": 1200,
             "features": "Ask + Build + GitHub Fix, 1,200 credits/mo"},
}
PAID_APP_PLANS = ("pro", "team")
PLAN_RANK = {"free": 0, "pro": 1, "team": 2}
SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
VERIFY_TOKEN_TTL_SECONDS = 24 * 60 * 60
RESET_TOKEN_TTL_SECONDS = 60 * 60


def admin_emails() -> set:
    """Owner/admin account emails from KODRA_ADMIN_EMAILS (comma list).

    Server-side only: the frontend never decides admin status from an
    email it typed; /api/auth/me reports is_admin from this list (or a
    separately validated admin KODRA_API_KEY in the dashboard).
    """
    raw = os.environ.get("KODRA_ADMIN_EMAILS") or ""
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def is_admin_user(user: Optional[Dict[str, Any]]) -> bool:
    if not user:
        return False
    email = str(user.get("email") or "").strip().lower()
    return bool(email) and email in admin_emails()


def is_email_verified(user: Optional[Dict[str, Any]]) -> bool:
    """Missing field = account predates verification (grandfathered)."""
    if not user:
        return False
    return user.get("email_verified", True) is not False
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
            "does not unlock GitHub Fix.")
    raise PublicApiError(
        401, "login_required",
        "Log in to Kodra first. GitHub Fix needs a "
        "Kodra Pro or Team subscription.")


class AccountStore:
    """Users + sessions over server/storage.py. ``keys`` is the
    ApiKeyStore used to link/surface pre-existing API keys bought
    with the same email (owner_email)."""

    def __init__(self, path: Optional[str] = None, backend: Any = None,
                 keys: Any = None, emailer: Any = None):
        if backend is None:
            from server.storage import JsonStorage
            backend = JsonStorage(users_path=path)
        self.path = path
        self.backend = backend
        self.keys = keys
        self.storage_kind = getattr(backend, "kind", "file")
        self.limiter = AuthRateLimiter()
        if emailer is None:
            from server.emailer import EmailSender
            emailer = EmailSender()
        self.emailer = emailer
        # Verification resends / reset requests: tighter than login.
        self.email_limiter = AuthRateLimiter(limit=5)
        # Profile-picture uploads: 20/hour per account (abuse cap).
        self.avatar_limiter = AuthRateLimiter(limit=20)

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
            # Grandfathered/no-email-configured accounts count as
            # verified; with Resend configured, new signups must
            # click the emailed link before checkout/key linking.
            "email_verified": not self.emailer.enabled,
            "verify_token_hash": None,
            "verify_token_expires_at": None,
            "reset_token_hash": None,
            "reset_token_expires_at": None,
            "created_at": _now_iso(),
        }
        if not self._call(self.backend.user_insert, record):
            raise PublicApiError(
                409, "email_taken",
                "An account with this email already exists. Log in.")
        user = self.link_existing_keys(record)
        if self.emailer.enabled and not is_email_verified(user):
            # Best-effort, no lockout; failures are logged.
            self._send_verification(user, context="signup")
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
        Never touches app_plan: an API purchase is not app access.
        Requires a verified email, so claiming someone else's key
        by signing up with their email no longer works."""
        if self.keys is None or not is_email_verified(user):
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
        verified = is_email_verified(user)
        return [k for k in self.keys.list_keys()
                if k.get("user_id") == user["id"]
                or (verified and not k.get("user_id")
                    and (k.get("owner_email") or "").lower()
                    == user["email"])]

    def create_own_api_key(self, user: Optional[Dict[str, Any]],
                           name: Any, project_id: Any = None):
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
            user_id=user["id"],
            project_id=(str(project_id)[:64] if project_id else None))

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
    def reserve_app_action(self, user: Dict[str, Any], action: str,
                           request_id=None):
        """Check credits + hard spend cap and deduct/reserve BEFORE
        paid work starts. Raises PublicApiError(429) when exhausted.
        Returns the public credits summary."""
        from server.usage_meter import reserve_transition
        result, error = self._call(
            self.backend.mutate_user, user["id"],
            reserve_transition(action, request_id=request_id))
        if error is not None:
            raise error
        return result

    def settle_app_action(self, user_id: str, action: str,
                          actual_cost_usd: float,
                          refund_credits: bool = False,
                          request_id=None):
        """Settle a reservation to the metered estimate. Best-effort:
        metering must never break a completed answer."""
        from server.usage_meter import settle_transition
        try:
            result, _ = self._call(
                self.backend.mutate_user, user_id,
                settle_transition(action, actual_cost_usd,
                                  refund_credits=refund_credits,
                                  request_id=request_id))
            return result
        except Exception:
            return None


    # -- email verification + password reset ---------------------------
    def _set_fields(self, user_id: str, **fields: Any):
        def transition(record):
            if record is None:
                return None, False, None
            record.update(fields)
            return dict(record), True, None
        result, _ = self._call(self.backend.mutate_user, user_id,
                               transition)
        return result

    def _issue_token(self, user: Dict[str, Any], kind: str) -> str:
        token = secrets.token_urlsafe(32)
        ttl = VERIFY_TOKEN_TTL_SECONDS if kind == "verify" \
            else RESET_TOKEN_TTL_SECONDS
        self._set_fields(
            user["id"],
            **{f"{kind}_token_hash": _hash_token(token),
               f"{kind}_token_expires_at": time.time() + ttl})
        return token

    def _send_verification(self, user: Dict[str, Any],
                           context: str = "resend") -> bool:
        try:
            token = self._issue_token(user, "verify")
            self.emailer.send_verification(user["email"], token)
            return True
        except Exception as e:
            _log_email_failure(context, e)
            return False

    def resend_verification(self, user: Optional[Dict[str, Any]],
                            ip: str = "") -> Dict[str, Any]:
        if not user:
            raise PublicApiError(401, "login_required",
                                 "Log in to Kodra first.")
        if is_email_verified(user):
            return {"success": True, "already_verified": True}
        if not self.emailer.enabled:
            raise PublicApiError(
                503, "email_not_configured",
                "Email is not set up on Kodra yet. "
                "Please try again later.")
        self.email_limiter.check(ip, user["email"])
        if not self._send_verification(user):
            raise PublicApiError(
                502, "email_send_failed",
                "Kodra could not send the verification email. "
                "Try again in a minute.")
        return {"success": True, "sent": True}

    def _user_for_token(self, kind: str, token: Any):
        token = str(token or "").strip()
        if not token:
            return None
        digest = _hash_token(token)
        user = self._call(self.backend.user_get_by_record_field,
                          f"{kind}_token_hash", digest)
        if not user or not hmac.compare_digest(
                str(user.get(f"{kind}_token_hash") or ""), digest):
            return None
        if float(user.get(f"{kind}_token_expires_at") or 0) \
                <= time.time():
            return None
        return user

    def verify_email(self, token: Any) -> Dict[str, Any]:
        user = self._user_for_token("verify", token)
        if user is None:
            raise PublicApiError(
                400, "invalid_token",
                "This verification link is invalid or has expired. "
                "Log in and tap Resend verification email.")
        user = self._set_fields(
            user["id"], email_verified=True,
            verify_token_hash=None, verify_token_expires_at=None) or user
        user = self.link_existing_keys(user)
        return {"success": True, "verified": True,
                "user": self.public_user(user, include_keys=True)}

    def forgot_password(self, email: Any,
                        ip: str = "") -> Dict[str, Any]:
        """Enumeration-safe: same response whether or not the
        account exists; a reset email is sent only if it does."""
        response = {"success": True, "message":
                    "If an account exists for that email, a password "
                    "reset link is on its way."}
        try:
            email = normalize_email(email)
        except PublicApiError:
            return response
        self.email_limiter.check(ip, email)
        if not self.emailer.enabled:
            # Same response either way; log so a missing
            # RESEND_API_KEY is visible in server logs.
            logger.warning("email send skipped (forgot_password): "
                           "email_not_configured")
            return response
        user = self._call(self.backend.user_get_by_email, email)
        if user:
            try:
                token = self._issue_token(user, "reset")
                self.emailer.send_password_reset(email, token)
            except Exception as e:
                # Same response either way; failure logged server-side.
                _log_email_failure("forgot_password", e)
        return response

    def reset_password(self, token: Any,
                       password: Any) -> Dict[str, Any]:
        password = str(password or "")
        if len(password) < 8:
            raise PublicApiError(
                422, "weak_password",
                "Use a password of at least 8 characters.")
        if len(password) > 256:
            raise PublicApiError(422, "weak_password",
                                 "That password is too long.")
        user = self._user_for_token("reset", token)
        if user is None:
            raise PublicApiError(
                400, "invalid_token",
                "This reset link is invalid or has expired. "
                "Request a new one from Forgot password.")
        self._set_fields(
            user["id"], password_hash=hash_password(password),
            reset_token_hash=None, reset_token_expires_at=None,
            # Clicking the emailed link also proves the email.
            email_verified=True,
            verify_token_hash=None, verify_token_expires_at=None)
        # Sign out everywhere: old sessions must not survive a reset.
        self._call(self.backend.session_delete_all, user["id"])
        return {"success": True, "reset": True}

    def get_preferences(self, user):
        from server.preferences import sanitize_preferences
        return sanitize_preferences((user or {}).get("preferences"))

    def update_preferences(self, user, raw):
        from server.preferences import sanitize_preferences
        merged = dict(self.get_preferences(user))
        if isinstance(raw, dict):
            merged.update(raw)
        prefs = sanitize_preferences(merged)
        def transition(record):
            if record is None:
                return None, False, None
            record["preferences"] = prefs
            return prefs, True, None
        result, _ = self._call(self.backend.mutate_user, user["id"], transition)
        return result or prefs

    # -- profile picture (PR #107) -------------------------------------
    # Stored on the user record (Postgres in production): survives
    # refresh/logout/redeploy/other devices, no external storage keys.
    def set_profile_picture(self, user, payload):
        from server.profile_picture import (ProfilePictureError,
                                            avatar_fields, decode_upload,
                                            optimize_avatar)
        self.avatar_limiter.check("", f"avatar:{user['id']}")
        try:
            jpeg, meta = optimize_avatar(decode_upload(payload))
        except ProfilePictureError as e:
            raise PublicApiError(e.status, "invalid_profile_picture",
                                 str(e)) from None
        updated = _now_iso()
        self._set_fields(user["id"], **avatar_fields(jpeg, updated))
        return {"success": True, "has_avatar": True,
                "avatar_updated_at": updated, **meta}

    def remove_profile_picture(self, user):
        self._set_fields(user["id"], avatar_data=None,
                         avatar_content_type=None, avatar_updated_at=None)
        return {"success": True, "has_avatar": False,
                "avatar_updated_at": None}

    def get_profile_picture(self, user):
        """Owner-only bytes (session user is the owner by construction;
        there is no user-id parameter to tamper with)."""
        fresh = self._call(self.backend.user_get_by_id, user["id"]) or user
        data = fresh.get("avatar_data")
        if not data:
            return {"has_avatar": False, "image_data_uri": None,
                    "avatar_updated_at": None}
        return {"has_avatar": True,
                "image_data_uri": "data:image/jpeg;base64," + data,
                "avatar_updated_at": fresh.get("avatar_updated_at")}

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
            "is_admin": is_admin_user(user),
            "email_verified": is_email_verified(user),
            "email_verification_enabled": bool(self.emailer.enabled),
            "created_at": user.get("created_at"),
            "has_avatar": bool(user.get("avatar_data")),
            "avatar_updated_at": user.get("avatar_updated_at"),
            "preferences": self.get_preferences(user),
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
