"""
Kodra public API v1 logic (torch-free, unit-testable).

Versioned, OpenAI-compatible-ish surface for external developers:

    POST /v1/chat/completions   model "kodra-1", messages, max_tokens,
                                temperature -> chat.completion object
    GET  /v1/models
    GET  /v1/usage              this key's quota + usage this month
    POST /v1/admin/keys         create a per-user key (admin only)
    GET  /v1/admin/keys         list keys, metadata only (admin only)
    DELETE /v1/admin/keys/{id}  revoke a key (admin only)

Admin endpoints are protected by the existing KODRA_API_KEY (checked in
server/backend.py). Per-user keys look like ``kodra_live_<random>``, are
shown exactly once at creation, and are stored only as SHA-256 hashes.
Each key has scopes, a plan, a monthly request quota, a per-minute rate
limit, and per-month usage counters (requests + estimated tokens).

Storage: Postgres when DATABASE_URL is set (production; survives
restarts — see DATABASE.md), else a JSON file (KODRA_API_KEYS_FILE) for
local dev. WARNING: only the JSON fallback is ephemeral on Render's
free plan. Billing is Paddle (server/billing.py, BILLING.md).

The chat completer is injected by backend.py (hybrid agent in read-only
Ask mode by default, or direct KodraGPT generation), so tests drive this
module with a mock and no torch/network.
"""
import hashlib
import hmac
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

MODEL_ID = "kodra-1"
KEY_PREFIX = "kodra_live_"
VALID_SCOPES = ("chat", "models", "usage")

# Plans sold via Paddle (BILLING.md). Pricing safety (2026-12-26):
# a key stops at monthly_quota requests OR monthly_token_cap metered
# tokens per UTC month, whichever comes first. Worst case (all output
# tokens at $2.50/1M): Pro 3M tokens = $7.50 vs $17.55 net of Paddle;
# Team 10M = $25.00 vs $46.05 net. The old 5,000/25,000 request-only
# quotas could lose money and are gone; existing keys are clamped to
# these caps in effective_quota()/effective_token_cap().
PLANS: Dict[str, Dict[str, Any]] = {
    "free": {"price_usd_month": 0, "monthly_quota": 50,
             "monthly_token_cap": 100_000, "rate_limit_per_minute": 5},
    "pro": {"price_usd_month": 19, "monthly_quota": 1000,
            "monthly_token_cap": 3_000_000, "rate_limit_per_minute": 30},
    "team": {"price_usd_month": 49, "monthly_quota": 4000,
             "monthly_token_cap": 10_000_000,
             "rate_limit_per_minute": 120},
}
DEFAULT_PLAN = "free"


class PublicApiError(RuntimeError):
    """Error in OpenAI shape: {error: {message, type, code}}."""

    def __init__(self, status: int, code: str, message: str,
                 retry_after: Optional[int] = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after

    def body(self) -> Dict[str, Any]:
        return {"error": {"message": self.message,
                          "type": _error_type(self.status),
                          "code": self.code}}


def _error_type(status: int) -> str:
    return {
        400: "invalid_request_error",
        401: "authentication_error",
        403: "permission_error",
        404: "not_found_error",
        409: "conflict_error",
        422: "invalid_request_error",
        429: "rate_limit_error",
        502: "api_error",
        503: "api_error",
    }.get(status, "api_error")


def hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token). Usage accounting only;
    KodraGPT/Gemini tokenizers differ, so never bill on this alone."""
    return max(1, (len(text) + 3) // 4) if text else 0


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _month_key(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def extract_api_key(authorization: Optional[str],
                    x_api_key: Optional[str]) -> Optional[str]:
    """Bearer wins over X-API-Key (the dashboard sends the admin key as
    X-API-Key; a pasted user key travels as Bearer and must take
    precedence on /v1 routes)."""
    if authorization:
        parts = authorization.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    return x_api_key.strip() if x_api_key and x_api_key.strip() else None


class ApiKeyStore:
    """Hashed per-user keys + monthly usage, over server/storage.py.

    Backend is Postgres when DATABASE_URL is set, else the JSON file at
    ``path`` (local dev; ephemeral on Render free — see DATABASE.md).
    If Postgres is configured but unreachable, operations raise a
    friendly 503 instead of silently falling back to ephemeral disk.
    """

    def __init__(self, path: Optional[str] = None, backend: Any = None):
        if backend is None:
            from server.storage import JsonStorage
            backend = JsonStorage(keys_path=path)
        self.path = path
        self.backend = backend
        self.storage_kind = getattr(backend, "kind", "file")
        self._rate_windows: Dict[str, List[float]] = {}
        self._rate_lock = threading.Lock()

    def _call(self, fn, *args):
        from server.storage import StorageError
        try:
            return fn(*args)
        except StorageError:
            raise PublicApiError(
                503, "storage_unavailable",
                "Kodra storage is unavailable right now. "
                "Try again in a minute.") from None

    # -- admin ---------------------------------------------------------
    def create_key(self, name: str, owner: str = "", plan: str = DEFAULT_PLAN,
                   scopes: Optional[List[str]] = None,
                   monthly_quota: Optional[int] = None,
                   rate_limit_per_minute: Optional[int] = None,
                   owner_email: str = "",
                   paddle_customer_id: Optional[str] = None,
                   paddle_subscription_id: Optional[str] = None,
                   subscription_status: Optional[str] = None,
                   current_period_end: Optional[str] = None,
                   user_id: Optional[str] = None,
                   ) -> Tuple[Dict[str, Any], str]:
        """Returns (public record, plaintext key). Plaintext is returned
        here once and never stored; only its SHA-256 hash is kept."""
        name = (name or "").strip()
        if not name:
            raise PublicApiError(422, "invalid_name", "A key name is required.")
        plan = (plan or DEFAULT_PLAN).strip().lower()
        if plan not in PLANS:
            raise PublicApiError(
                422, "invalid_plan",
                f"Unknown plan {plan!r}. Available: {', '.join(PLANS)}.")
        scopes = list(scopes) if scopes else list(VALID_SCOPES)
        bad = [s for s in scopes if s not in VALID_SCOPES]
        if bad:
            raise PublicApiError(
                422, "invalid_scope",
                f"Unknown scope(s): {', '.join(bad)}. "
                f"Available: {', '.join(VALID_SCOPES)}.")
        quota = monthly_quota if monthly_quota is not None else PLANS[plan]["monthly_quota"]
        rate = (rate_limit_per_minute if rate_limit_per_minute is not None
                else PLANS[plan]["rate_limit_per_minute"])
        if not isinstance(quota, int) or isinstance(quota, bool) or quota < 0:
            raise PublicApiError(422, "invalid_quota",
                                 "monthly_quota must be a non-negative integer.")
        if not isinstance(rate, int) or isinstance(rate, bool) or rate < 1:
            raise PublicApiError(422, "invalid_rate_limit",
                                 "rate_limit_per_minute must be a positive integer.")
        plaintext = KEY_PREFIX + secrets.token_urlsafe(32)
        record = {
            "id": "key_" + secrets.token_hex(8),
            "name": name,
            "owner": (owner or "").strip(),
            "key_hash": hash_key(plaintext),
            "key_prefix": plaintext[: len(KEY_PREFIX) + 6],
            "scopes": scopes,
            "plan": plan,
            "monthly_quota": quota,
            "monthly_token_cap": PLANS[plan]["monthly_token_cap"],
            "rate_limit_per_minute": rate,
            "owner_email": (owner_email or "").strip().lower(),
            "user_id": user_id,
            "paddle_customer_id": paddle_customer_id,
            "paddle_subscription_id": paddle_subscription_id,
            "subscription_status": subscription_status,
            "current_period_end": current_period_end,
            "created_at": _now_iso(),
            "revoked_at": None,
            "last_used_at": None,
            "usage": {},
        }
        self._call(self.backend.key_insert, record)
        return public_record(record), plaintext

    def list_keys(self) -> List[Dict[str, Any]]:
        return [public_record(k) for k in self._call(self.backend.key_all)]

    def revoke_key(self, key_id: str) -> Dict[str, Any]:
        def transition(record):
            if record is None:
                return None, False, PublicApiError(
                    404, "key_not_found", f"No API key with id {key_id!r}.")
            changed = not record.get("revoked_at")
            if changed:
                record["revoked_at"] = _now_iso()
            return public_record(record), changed, None
        result, error = self._call(self.backend.mutate_key, key_id, transition)
        if error is not None:
            raise error
        return result

    def revoke_own_key(self, key_id: str, user_id: str,
                       email: str) -> Dict[str, Any]:
        """Revoke only if the key belongs to this account (by user_id
        or by the owner_email it was bought with)."""
        for key in self.list_keys():
            if key["id"] == key_id and (
                    key.get("user_id") == user_id
                    or (not key.get("user_id")
                        and (key.get("owner_email") or "").lower()
                        == (email or "").lower())):
                return self.revoke_key(key_id)
        raise PublicApiError(404, "key_not_found", "No such API key.")

    # -- billing (Paddle; see server/billing.py) -----------------------
    def find_by_subscription(self, subscription_id: Optional[str],
                             ) -> Optional[Dict[str, Any]]:
        if not subscription_id:
            return None
        record = self._call(self.backend.key_get_by_subscription,
                            subscription_id)
        return dict(record) if record else None

    def update_key(self, key_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        """Update billing fields on a key. Changing plan also resets
        quota/rate to that plan's defaults. Unknown fields are ignored."""
        allowed = {"plan", "owner_email", "user_id",
                   "paddle_customer_id", "paddle_subscription_id",
                   "subscription_status", "current_period_end"}

        def transition(record):
            if record is None:
                return None, False, None
            for field, value in fields.items():
                if field in allowed and value is not None:
                    record[field] = value
            plan = record.get("plan")
            if "plan" in fields and plan in PLANS:
                record["monthly_quota"] = PLANS[plan]["monthly_quota"]
                record["monthly_token_cap"] = \
                    PLANS[plan]["monthly_token_cap"]
                record["rate_limit_per_minute"] = \
                    PLANS[plan]["rate_limit_per_minute"]
            return public_record(record), True, None
        result, _ = self._call(self.backend.mutate_key, key_id, transition)
        return result

    # -- auth / limits -------------------------------------------------
    def authenticate(self, plaintext: Optional[str]) -> Dict[str, Any]:
        if not plaintext:
            raise PublicApiError(
                401, "missing_api_key",
                "Send your Kodra API key as 'Authorization: Bearer "
                "kodra_live_...' (or X-API-Key).")
        digest = hash_key(plaintext)
        record = self._call(self.backend.key_get_by_hash, digest)
        if record and hmac.compare_digest(
                str(record.get("key_hash", "")), digest):
            if record.get("revoked_at"):
                raise PublicApiError(401, "revoked_api_key",
                                     "This API key has been revoked.")
            return record
        raise PublicApiError(401, "invalid_api_key", "Invalid Kodra API key.")

    def require_scope(self, record: Dict[str, Any], scope: str) -> None:
        if scope not in (record.get("scopes") or []):
            raise PublicApiError(
                403, "insufficient_scope",
                f"This API key does not have the '{scope}' scope.")

    def check_rate_limit(self, record: Dict[str, Any],
                         now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        limit = int(record.get("rate_limit_per_minute") or 0)
        if limit < 1:
            return
        with self._rate_lock:
            window = [t for t in self._rate_windows.get(record["id"], [])
                      if now - t < 60.0]
            if len(window) >= limit:
                retry = max(1, int(60 - (now - window[0])) + 1)
                self._rate_windows[record["id"]] = window
                raise PublicApiError(
                    429, "rate_limit_exceeded",
                    f"Rate limit exceeded ({limit} requests/minute for "
                    f"plan '{record.get('plan')}'). Retry in {retry}s.",
                    retry_after=retry)
            window.append(now)
            self._rate_windows[record["id"]] = window

    def month_usage(self, record: Dict[str, Any],
                    month: Optional[str] = None) -> Dict[str, int]:
        usage = (record.get("usage") or {}).get(month or _month_key()) or {}
        return {
            "requests": int(usage.get("requests", 0)),
            "prompt_tokens": int(usage.get("prompt_tokens", 0)),
            "completion_tokens": int(usage.get("completion_tokens", 0)),
            "total_tokens": int(usage.get("total_tokens", 0)),
        }

    def effective_quota(self, record: Dict[str, Any]) -> int:
        """Request cap: a smaller admin override is honored, but a
        stored quota above the plan cap (keys issued under the old
        5,000/25,000 quotas) is clamped to the plan."""
        plan = PLANS.get(record.get("plan") or DEFAULT_PLAN,
                         PLANS[DEFAULT_PLAN])
        stored = int(record.get("monthly_quota") or 0)
        return min(stored, plan["monthly_quota"]) if stored else \
            plan["monthly_quota"]

    def effective_token_cap(self, record: Dict[str, Any]) -> int:
        plan = PLANS.get(record.get("plan") or DEFAULT_PLAN,
                         PLANS[DEFAULT_PLAN])
        stored = int(record.get("monthly_token_cap") or 0)
        return min(stored, plan["monthly_token_cap"]) if stored else \
            plan["monthly_token_cap"]

    def check_quota(self, record: Dict[str, Any],
                    estimated_tokens: int = 0) -> None:
        """Requests OR metered tokens, whichever cap comes first.
        estimated_tokens is this request's prompt + max completion,
        checked before work starts so one request cannot blow past
        the token cap by much."""
        quota = self.effective_quota(record)
        used = self.month_usage(record)
        if used["requests"] >= quota:
            raise PublicApiError(
                429, "quota_exceeded",
                "Monthly quota exceeded. It resets on the 1st (UTC); "
                "upgrade the plan for more.")
        cap = self.effective_token_cap(record)
        if used["total_tokens"] >= cap or (
                estimated_tokens
                and used["total_tokens"] + estimated_tokens > cap):
            raise PublicApiError(
                429, "quota_exceeded",
                "Monthly quota exceeded. It resets on the 1st (UTC); "
                "upgrade the plan for more.")

    def record_usage(self, key_id: str, prompt_tokens: int,
                     completion_tokens: int) -> Dict[str, int]:
        month = _month_key()
        empty = {"requests": 0, "prompt_tokens": 0,
                 "completion_tokens": 0, "total_tokens": 0}

        def transition(record):
            if record is None:
                return dict(empty), False, None
            usage = record.setdefault("usage", {}).setdefault(month, {
                "requests": 0, "prompt_tokens": 0,
                "completion_tokens": 0, "total_tokens": 0})
            usage["requests"] += 1
            usage["prompt_tokens"] += prompt_tokens
            usage["completion_tokens"] += completion_tokens
            usage["total_tokens"] += prompt_tokens + completion_tokens
            record["last_used_at"] = _now_iso()
            return self.month_usage(record, month), True, None
        result, _ = self._call(self.backend.mutate_key, key_id, transition)
        return result


def public_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Metadata safe to return: never the hash, never the plaintext.

    Quota/token/rate are derived from the plan config (single
    source of truth) clamped against stored values, so a legacy
    key stored with 100 requests on the Free plan displays and
    enforces the same 50 everywhere."""
    plan = PLANS.get(record.get("plan") or DEFAULT_PLAN,
                     PLANS[DEFAULT_PLAN])
    def _clamp(field):
        stored = int(record.get(field) or 0)
        return min(stored, plan[field]) if stored else plan[field]
    return {
        "id": record.get("id"),
        "name": record.get("name"),
        "owner": record.get("owner", ""),
        "key_prefix": record.get("key_prefix"),
        "scopes": list(record.get("scopes") or []),
        "plan": record.get("plan"),
        "monthly_quota": _clamp("monthly_quota"),
        "monthly_token_cap": _clamp("monthly_token_cap"),
        "rate_limit_per_minute": _clamp("rate_limit_per_minute"),
        "created_at": record.get("created_at"),
        "revoked_at": record.get("revoked_at"),
        "last_used_at": record.get("last_used_at"),
        "owner_email": record.get("owner_email", ""),
        "user_id": record.get("user_id"),
        "paddle_customer_id": record.get("paddle_customer_id"),
        "paddle_subscription_id": record.get("paddle_subscription_id"),
        "subscription_status": record.get("subscription_status"),
        "current_period_end": record.get("current_period_end"),
    }


def models_body() -> Dict[str, Any]:
    return {
        "object": "list",
        "data": [{
            "id": MODEL_ID,
            "object": "model",
            "created": 0,
            "owned_by": "kodra",
            "description": (
                "Kodra coding agent (hybrid: KodraGPT checkpoint first, "
                "Gemini fallback; read-only Ask mode over the API). "
                "Experimental: small model, 256-token local context."),
        }],
    }


def usage_body(store: ApiKeyStore, record: Dict[str, Any]) -> Dict[str, Any]:
    used = store.month_usage(record)
    quota = store.effective_quota(record)
    token_cap = store.effective_token_cap(record)
    return {
        "object": "usage",
        "key": public_record(record),
        "plan": record.get("plan"),
        "month": _month_key(),
        "monthly_quota": quota,
        "requests_used": used["requests"],
        "requests_remaining": max(0, quota - used["requests"]),
        "prompt_tokens": used["prompt_tokens"],
        "completion_tokens": used["completion_tokens"],
        "total_tokens": used["total_tokens"],
        "monthly_token_cap": token_cap,
        "tokens_remaining": max(0, token_cap - used["total_tokens"]),
        "rate_limit_per_minute": public_record(record)["rate_limit_per_minute"],
        "note": "Token counts are estimates (~4 chars/token).",
    }


# Completer contract: (messages, max_tokens, temperature) ->
#   str, or {"content": str, "brain": str|None, "provider_mode": str|None}
Completer = Callable[[List[Dict[str, str]], int, float], Any]


def validate_chat_payload(payload: Any) -> Tuple[List[Dict[str, str]], int, float]:
    if not isinstance(payload, dict):
        raise PublicApiError(400, "invalid_body", "Request body must be a JSON object.")
    model = payload.get("model", MODEL_ID)
    if model != MODEL_ID:
        raise PublicApiError(
            404, "model_not_found",
            f"Model {model!r} does not exist. Available: {MODEL_ID}.")
    if payload.get("stream"):
        raise PublicApiError(400, "streaming_not_supported",
                             "Streaming is not supported yet; omit 'stream'.")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise PublicApiError(400, "invalid_messages",
                             "'messages' must be a non-empty list.")
    if len(messages) > 50:
        raise PublicApiError(400, "invalid_messages",
                             "'messages' is capped at 50 entries.")
    cleaned: List[Dict[str, str]] = []
    total_chars = 0
    for i, message in enumerate(messages):
        if not isinstance(message, dict):
            raise PublicApiError(400, "invalid_messages",
                                 f"messages[{i}] must be an object.")
        role = message.get("role")
        content = message.get("content")
        if role not in ("system", "user", "assistant"):
            raise PublicApiError(
                400, "invalid_messages",
                f"messages[{i}].role must be system, user, or assistant.")
        if not isinstance(content, str) or not content.strip():
            raise PublicApiError(400, "invalid_messages",
                                 f"messages[{i}].content must be non-empty text.")
        total_chars += len(content)
        cleaned.append({"role": role, "content": content})
    if total_chars > 32000:
        raise PublicApiError(400, "invalid_messages",
                             "Total message content is capped at 32000 characters.")
    if not any(m["role"] == "user" for m in cleaned):
        raise PublicApiError(400, "invalid_messages",
                             "At least one user message is required.")
    max_tokens = payload.get("max_tokens", 256)
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) \
            or not 1 <= max_tokens <= 1024:
        raise PublicApiError(400, "invalid_max_tokens",
                             "'max_tokens' must be an integer between 1 and 1024.")
    temperature = payload.get("temperature", 0.7)
    if not isinstance(temperature, (int, float)) \
            or isinstance(temperature, bool) or not 0 <= float(temperature) <= 2:
        raise PublicApiError(400, "invalid_temperature",
                             "'temperature' must be a number between 0 and 2.")
    return cleaned, max_tokens, float(temperature)


def chat_completion(store: ApiKeyStore, plaintext_key: Optional[str],
                    payload: Any, completer: Completer) -> Dict[str, Any]:
    """Authenticate, enforce scope/rate/quota, run the completer, count
    usage, and return an OpenAI-shaped chat.completion body.
    Raises PublicApiError for every expected failure."""
    record = store.authenticate(plaintext_key)
    store.require_scope(record, "chat")
    messages, max_tokens, temperature = validate_chat_payload(payload)
    store.check_rate_limit(record)
    prompt_estimate = sum(estimate_tokens(m["content"]) for m in messages)
    # +8k: internal agent steps (system prompt, observations) also
    # meter against the token cap, so reserve headroom for them.
    store.check_quota(
        record, estimated_tokens=prompt_estimate + max_tokens + 8000)

    result = completer(messages, max_tokens, temperature)
    if isinstance(result, dict):
        content = str(result.get("content") or "")
        brain = result.get("brain")
        provider_mode = result.get("provider_mode")
    else:
        content, brain, provider_mode = str(result or ""), None, None
    if not content.strip():
        raise PublicApiError(502, "could_not_complete",
                             "Kodra couldn't complete that. Try a smaller, "
                             "more specific request.")

    # Metered tokens (every internal agent step, estimated by the
    # completer) count against the token cap when provided; the
    # visible prompt/completion estimate is the fallback.
    metered_in = result.get("metered_input_tokens") \
        if isinstance(result, dict) else None
    metered_out = result.get("metered_output_tokens") \
        if isinstance(result, dict) else None
    if isinstance(metered_in, int) and isinstance(metered_out, int) \
            and metered_in + metered_out > 0:
        prompt_tokens, completion_tokens = metered_in, metered_out
    else:
        prompt_tokens = prompt_estimate
        completion_tokens = min(max_tokens, estimate_tokens(content))
    store.record_usage(record["id"], prompt_tokens, completion_tokens)
    return {
        "id": "chatcmpl-" + secrets.token_hex(12),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": MODEL_ID,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": content},
            "finish_reason": "stop",
        }],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
        # Non-OpenAI extra; never reveal internal model routing.
        "x_kodra": {"brain": "kodra"},
    }
