"""
Storage backends for API keys, billing claims, users + sessions (torch-free).

Two backends, identical record-level interface:

- ``DATABASE_URL`` set  -> Postgres (Supabase/Neon/any Postgres) via
  psycopg v3, imported lazily. This is the production path: customer
  keys, usage counters, and pending billing claims survive restarts
  and redeploys. See DATABASE.md.
- ``DATABASE_URL`` unset -> the original JSON files (local dev/demo).
  WARNING: on Render's free plan that disk is ephemeral, so keys and
  claims vanish on restart. That is exactly what DATABASE_URL fixes.

Failure policy: if DATABASE_URL is set but Postgres is unreachable or
psycopg is missing, operations fail loudly (error log + friendly 503
from the API layer). We deliberately do NOT silently fall back to the
ephemeral JSON file in that case, because quietly writing customer
keys to a disk that is about to be wiped is worse than an honest 503.

Records are stored whole as JSONB (backward compatible with the JSON
file format) plus indexed columns for lookup by key hash, Paddle
subscription id, owner email, and claim hash. DATABASE_URL is a
secret: it is never logged; errors carry only the exception type.
"""
import json
import logging
import os
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

logger = logging.getLogger(__name__)


class StorageError(RuntimeError):
    """Storage backend unavailable. Message is safe to log/show: it
    never contains DATABASE_URL or credentials."""


def redact_database_url(url: Optional[str]) -> str:
    """scheme://host:port/dbname with user/password stripped."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://{host}{port}{parts.path}"
    except ValueError:
        return "<unparseable database url>"


def normalize_database_url(url: str) -> str:
    """postgres:// -> postgresql:// (psycopg accepts both, other tools
    may not); default sslmode=require for non-local hosts (Supabase /
    Neon require TLS) unless the URL already specifies sslmode."""
    url = (url or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    parts = urlsplit(url)
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    host = (parts.hostname or "").lower()
    if "sslmode" not in params and host not in ("", "localhost",
                                                 "127.0.0.1", "::1"):
        params["sslmode"] = "require"
        url = urlunsplit(parts._replace(query=urlencode(params)))
    return url


def storage_kind(env: Optional[Dict[str, str]] = None) -> str:
    env = os.environ if env is None else env
    return "postgres" if (env.get("DATABASE_URL") or "").strip() else "file"


# A mutate transition receives the current record (or None) and returns
# (result, changed, error). The backend persists the (in-place mutated)
# record iff changed, inside the same lock/transaction, then returns
# (result, error); the caller raises error afterwards. This makes
# read-modify-write operations (usage increment, claim-once wipe,
# revoke, plan update) atomic on both backends.
Transition = Callable[[Optional[Dict[str, Any]]],
                      Tuple[Any, bool, Optional[BaseException]]]


def _load_json_records(path: Optional[str], field: str) -> List[Dict[str, Any]]:
    if not path:
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    records = data.get(field) if isinstance(data, dict) else None
    return records if isinstance(records, list) else []


def _save_json_records(path: str, field: str,
                       records: List[Dict[str, Any]]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({field: records}, f, indent=2)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)  # hashes (+ brief claim plaintext): private
    except OSError:
        pass


def _feedback_stats(records):
    try:
        from .intelligence_engine import feedback_stats
    except Exception:
        try:
            from intelligence_engine import feedback_stats
        except Exception:
            return {"total": len(records)}
    return feedback_stats(records)


def _outcome_stats(records):
    total = len(records)
    ok = sum(1 for r in records if r.get("success"))
    by_template = {}
    for r in records:
        t = by_template.setdefault(r.get("template") or "general",
                                   {"total": 0, "success": 0})
        t["total"] += 1
        t["success"] += 1 if r.get("success") else 0
    return {"total": total, "success": ok,
            "success_rate": round(ok / total, 3) if total else None,
            "by_template": by_template}


class JsonStorage:
    """Original JSON-file backend. One lock per file; atomic replace."""

    kind = "file"

    def __init__(self, keys_path: Optional[str] = None,
                 claims_path: Optional[str] = None,
                 users_path: Optional[str] = None,
                 sessions_path: Optional[str] = None):
        self.keys_path = keys_path
        self.claims_path = claims_path
        self.users_path = users_path
        self.sessions_path = sessions_path or (
            users_path + ".sessions.json" if users_path else None)
        self.projects_path = (
            users_path + ".projects.json" if users_path else None)
        self._keys_lock = threading.Lock()
        self._claims_lock = threading.Lock()
        self._users_lock = threading.Lock()
        self._sessions_lock = threading.Lock()
        self._projects_lock = threading.Lock()

    # -- keys ----------------------------------------------------------
    def key_all(self) -> List[Dict[str, Any]]:
        with self._keys_lock:
            return [dict(r) for r in _load_json_records(self.keys_path, "keys")]

    def key_insert(self, record: Dict[str, Any]) -> None:
        with self._keys_lock:
            records = _load_json_records(self.keys_path, "keys")
            records.append(record)
            _save_json_records(self.keys_path, "keys", records)

    def key_get_by_hash(self, key_hash: str) -> Optional[Dict[str, Any]]:
        for record in self.key_all():
            if record.get("key_hash") == key_hash:
                return record
        return None

    def key_get_by_subscription(self, subscription_id: str,
                                ) -> Optional[Dict[str, Any]]:
        for record in self.key_all():
            if record.get("paddle_subscription_id") == subscription_id:
                return record
        return None

    def mutate_key(self, key_id: str, transition: Transition,
                   ) -> Tuple[Any, Optional[BaseException]]:
        with self._keys_lock:
            records = _load_json_records(self.keys_path, "keys")
            record = next((r for r in records if r.get("id") == key_id), None)
            result, changed, error = transition(record)
            if changed and record is not None:
                _save_json_records(self.keys_path, "keys", records)
            return result, error

    # -- claims --------------------------------------------------------
    def claim_prune(self, now: float) -> None:
        with self._claims_lock:
            claims = _load_json_records(self.claims_path, "claims")
            kept = [c for c in claims
                    if float(c.get("expires_at") or 0) > now
                    or c.get("status") == "claimed"]
            if len(kept) != len(claims):
                _save_json_records(self.claims_path, "claims", kept)

    def claim_insert(self, record: Dict[str, Any]) -> None:
        with self._claims_lock:
            claims = _load_json_records(self.claims_path, "claims")
            claims.append(record)
            _save_json_records(self.claims_path, "claims", claims)

    def claim_get_by_hash(self, claim_hash: str) -> Optional[Dict[str, Any]]:
        with self._claims_lock:
            for claim in _load_json_records(self.claims_path, "claims"):
                if claim.get("claim_hash") == claim_hash:
                    return dict(claim)
        return None

    def mutate_claim(self, claim_hash: str, transition: Transition,
                     ) -> Tuple[Any, Optional[BaseException]]:
        with self._claims_lock:
            claims = _load_json_records(self.claims_path, "claims")
            claim = next((c for c in claims
                          if c.get("claim_hash") == claim_hash), None)
            result, changed, error = transition(claim)
            if changed and claim is not None:
                _save_json_records(self.claims_path, "claims", claims)
            return result, error


    # -- users + sessions ----------------------------------------------
    def user_all(self) -> List[Dict[str, Any]]:
        with self._users_lock:
            return [dict(r) for r in _load_json_records(self.users_path, "users")]

    def user_insert(self, record: Dict[str, Any]) -> bool:
        with self._users_lock:
            records = _load_json_records(self.users_path, "users")
            if any(r.get("email") == record.get("email")
                   or r.get("id") == record.get("id") for r in records):
                return False
            records.append(record)
            _save_json_records(self.users_path, "users", records)
            return True

    def _user_get(self, field: str, value: Any) -> Optional[Dict[str, Any]]:
        with self._users_lock:
            for record in _load_json_records(self.users_path, "users"):
                if value and record.get(field) == value:
                    return dict(record)
        return None

    def user_get_by_email(self, email: str):
        return self._user_get("email", email)

    def user_get_by_id(self, user_id: str):
        return self._user_get("id", user_id)

    def user_get_by_app_subscription(self, subscription_id: str):
        return self._user_get("app_paddle_subscription_id", subscription_id)

    def user_get_by_record_field(self, field: str, value: str):
        # e.g. verify_token_hash / reset_token_hash lookup.
        return self._user_get(field, value)

    def mutate_user(self, user_id: str, transition: Transition,
                    ) -> Tuple[Any, Optional[BaseException]]:
        with self._users_lock:
            records = _load_json_records(self.users_path, "users")
            record = next((r for r in records if r.get("id") == user_id), None)
            result, changed, error = transition(record)
            if changed and record is not None:
                _save_json_records(self.users_path, "users", records)
            return result, error

    def session_insert(self, record: Dict[str, Any]) -> None:
        with self._sessions_lock:
            records = _load_json_records(self.sessions_path, "sessions")
            records.append(record)
            _save_json_records(self.sessions_path, "sessions", records)

    def session_get_by_hash(self, token_hash: str):
        with self._sessions_lock:
            for record in _load_json_records(self.sessions_path, "sessions"):
                if record.get("token_hash") == token_hash:
                    return dict(record)
        return None

    def session_delete(self, token_hash: str) -> None:
        with self._sessions_lock:
            records = _load_json_records(self.sessions_path, "sessions")
            kept = [r for r in records if r.get("token_hash") != token_hash]
            if len(kept) != len(records):
                _save_json_records(self.sessions_path, "sessions", kept)

    def session_delete_all(self, user_id: str) -> None:
        with self._sessions_lock:
            records = _load_json_records(self.sessions_path, "sessions")
            kept = [r for r in records if r.get("user_id") != user_id]
            if len(kept) != len(records):
                _save_json_records(self.sessions_path, "sessions", kept)

    def session_prune(self, now: float) -> None:
        with self._sessions_lock:
            records = _load_json_records(self.sessions_path, "sessions")
            kept = [r for r in records
                    if float(r.get("expires_at") or 0) > now]
            if len(kept) != len(records):
                _save_json_records(self.sessions_path, "sessions", kept)

    # -- build projects -------------------------------------------------
    def project_insert(self, record):
        with self._projects_lock:
            records = _load_json_records(self.projects_path, "projects")
            records.append(record)
            _save_json_records(self.projects_path, "projects", records)

    def project_list(self, user_id):
        with self._projects_lock:
            records = _load_json_records(self.projects_path, "projects")
        mine = [dict(r) for r in records if r.get("user_id") == user_id
                and not r.get("deleted_at")]
        return sorted(mine, key=lambda r: r.get("updated_at") or 0,
                      reverse=True)

    def project_get(self, project_id):
        with self._projects_lock:
            records = _load_json_records(self.projects_path, "projects")
        for r in records:
            if r.get("id") == project_id:
                return dict(r)
        return None

    def project_get_by_slug(self, slug):
        with self._projects_lock:
            records = _load_json_records(self.projects_path, "projects")
        for r in records:
            if r.get("public_slug") == slug and r.get("published"):
                return dict(r)
        return None

    def project_slug_owner(self, slug):
        """Project id owning a slug (published or not), for custom
        slug uniqueness. Soft-deleted projects free their slug."""
        with self._projects_lock:
            records = _load_json_records(self.projects_path, "projects")
        for r in records:
            if r.get("public_slug") == slug and not r.get("deleted_at"):
                return r.get("id")
        return None

    def project_update(self, record):
        with self._projects_lock:
            records = _load_json_records(self.projects_path, "projects")
            for i, r in enumerate(records):
                if r.get("id") == record.get("id"):
                    records[i] = record
                    _save_json_records(self.projects_path, "projects",
                                       records)
                    return True
        return False

    def project_delete(self, project_id, user_id):
        with self._projects_lock:
            records = _load_json_records(self.projects_path, "projects")
            kept = [r for r in records
                    if not (r.get("id") == project_id
                            and r.get("user_id") == user_id)]
            if len(kept) == len(records):
                return False
            _save_json_records(self.projects_path, "projects", kept)
            return True

    # -- learning outcomes (stats only, never private code) ----------
    @property
    def _outcomes_path(self):
        return (self.projects_path + ".outcomes.json"
                if self.projects_path else None)

    def outcome_insert(self, record):
        with self._projects_lock:
            records = _load_json_records(self._outcomes_path, "outcomes")
            records.append(record)
            _save_json_records(self._outcomes_path, "outcomes",
                               records[-1000:])

    def outcome_stats(self):
        with self._projects_lock:
            records = _load_json_records(self._outcomes_path, "outcomes")
        return _outcome_stats(records)

    # -- build feedback (Phase 09: anonymized counts only) ----------
    @property
    def _feedback_path(self):
        return (self.projects_path + ".feedback.json"
                if self.projects_path else None)

    def feedback_insert(self, record):
        with self._projects_lock:
            records = _load_json_records(self._feedback_path,
                                         "feedback")
            records.append(record)
            _save_json_records(self._feedback_path, "feedback",
                               records[-5000:])

    def feedback_stats(self):
        with self._projects_lock:
            records = _load_json_records(self._feedback_path,
                                         "feedback")
        return _feedback_stats(records)

    # -- generation jobs (Phase 05 orchestration) --------------------
    @property
    def _jobs_path(self):
        return (self.projects_path + ".jobs.json"
                if self.projects_path else None)

    def job_insert(self, record):
        with self._projects_lock:
            records = _load_json_records(self._jobs_path, "jobs")
            records.append(record)
            _save_json_records(self._jobs_path, "jobs", records[-500:])

    def job_get(self, job_id):
        with self._projects_lock:
            records = _load_json_records(self._jobs_path, "jobs")
        for r in records:
            if r.get("id") == job_id:
                return dict(r)
        return None

    def job_update(self, record):
        with self._projects_lock:
            records = _load_json_records(self._jobs_path, "jobs")
            for i, r in enumerate(records):
                if r.get("id") == record.get("id"):
                    records[i] = record
                    _save_json_records(self._jobs_path, "jobs", records)
                    return True
        return False

    def job_list(self, user_id, limit=50):
        with self._projects_lock:
            records = _load_json_records(self._jobs_path, "jobs")
        mine = [dict(r) for r in records
                if r.get("user_id") == user_id]
        return sorted(mine, key=lambda r: r.get("updated_at") or 0,
                      reverse=True)[:limit]

    def job_list_all(self, limit=500):
        with self._projects_lock:
            records = _load_json_records(self._jobs_path, "jobs")
        return [dict(r) for r in records[-limit:]]

    # -- API projects (PR #101: separate from generated apps) ----
    @property
    def _api_projects_path(self):
        return (self.projects_path + ".api-projects.json"
                if self.projects_path else None)

    def api_project_insert(self, record):
        with self._projects_lock:
            records = _load_json_records(self._api_projects_path,
                                         "api_projects")
            records.append(record)
            _save_json_records(self._api_projects_path,
                               "api_projects", records)

    def api_project_list(self, user_id):
        with self._projects_lock:
            records = _load_json_records(self._api_projects_path,
                                         "api_projects")
        mine = [dict(r) for r in records
                if r.get("user_id") == user_id]
        return sorted(mine, key=lambda r: r.get("updated_at") or 0,
                      reverse=True)

    def api_project_get(self, project_id):
        with self._projects_lock:
            records = _load_json_records(self._api_projects_path,
                                         "api_projects")
        for r in records:
            if r.get("id") == project_id:
                return dict(r)
        return None

    def api_project_update(self, record):
        with self._projects_lock:
            records = _load_json_records(self._api_projects_path,
                                         "api_projects")
            for i, r in enumerate(records):
                if r.get("id") == record.get("id") and \
                        r.get("user_id") == record.get("user_id"):
                    records[i] = record
                    _save_json_records(self._api_projects_path,
                                       "api_projects", records)
                    return True
        return False

    def api_project_delete(self, project_id, user_id):
        with self._projects_lock:
            records = _load_json_records(self._api_projects_path,
                                         "api_projects")
            kept = [r for r in records
                    if not (r.get("id") == project_id
                            and r.get("user_id") == user_id)]
            if len(kept) == len(records):
                return False
            _save_json_records(self._api_projects_path,
                               "api_projects", kept)
            return True

    # -- API request logs (PR #104: metadata only, no prompts) ----
    @property
    def _api_logs_path(self):
        return (self.projects_path + ".api-logs.json"
                if self.projects_path else None)

    def api_log_insert(self, record):
        with self._projects_lock:
            records = _load_json_records(self._api_logs_path, "api_logs")
            records.append(record)
            _save_json_records(self._api_logs_path, "api_logs",
                               records[-5000:])

    def api_log_list(self, user_id, limit=1000):
        with self._projects_lock:
            records = _load_json_records(self._api_logs_path, "api_logs")
        mine = [dict(r) for r in records if r.get("user_id") == user_id]
        return sorted(mine, key=lambda r: r.get("created_at") or 0,
                      reverse=True)[:limit]

    # -- Ask conversations (PR #105: server history, owner-only) --
    @property
    def _conversations_path(self):
        return (self.projects_path + ".conversations.json"
                if self.projects_path else None)

    def conversation_list(self, user_id):
        with self._projects_lock:
            records = _load_json_records(self._conversations_path,
                                         "conversations")
        mine = [dict(r) for r in records if r.get("user_id") == user_id]
        return sorted(mine, key=lambda r: r.get("updated_at") or 0,
                      reverse=True)

    def conversation_get(self, conversation_id):
        with self._projects_lock:
            records = _load_json_records(self._conversations_path,
                                         "conversations")
        for r in records:
            if r.get("id") == conversation_id:
                return dict(r)
        return None

    def conversation_upsert(self, record):
        """Idempotent by id; never overwrites another user's record."""
        with self._projects_lock:
            records = _load_json_records(self._conversations_path,
                                         "conversations")
            for i, r in enumerate(records):
                if r.get("id") == record.get("id"):
                    if r.get("user_id") != record.get("user_id"):
                        return False
                    records[i] = record
                    _save_json_records(self._conversations_path,
                                       "conversations", records)
                    return True
            records.append(record)
            _save_json_records(self._conversations_path,
                               "conversations", records)
            return True

    def conversation_delete(self, conversation_id, user_id):
        with self._projects_lock:
            records = _load_json_records(self._conversations_path,
                                         "conversations")
            kept = [r for r in records
                    if not (r.get("id") == conversation_id
                            and r.get("user_id") == user_id)]
            if len(kept) == len(records):
                return False
            _save_json_records(self._conversations_path,
                               "conversations", kept)
            return True


_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS kodra_api_keys (
        id TEXT PRIMARY KEY,
        key_hash TEXT NOT NULL UNIQUE,
        owner_email TEXT NOT NULL DEFAULT '',
        paddle_subscription_id TEXT UNIQUE,
        plan TEXT NOT NULL DEFAULT 'free',
        revoked BOOLEAN NOT NULL DEFAULT FALSE,
        record JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS kodra_api_keys_owner_email_idx "
    "ON kodra_api_keys (owner_email)",
    """
    CREATE TABLE IF NOT EXISTS kodra_users (
        id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        app_paddle_subscription_id TEXT UNIQUE,
        record JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS kodra_sessions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        expires_at TIMESTAMPTZ,
        record JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS kodra_sessions_user_idx "
    "ON kodra_sessions (user_id)",
    """
    CREATE TABLE IF NOT EXISTS kodra_build_projects (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        record JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS kodra_build_projects_user_idx "
    "ON kodra_build_projects (user_id)",
    """
    CREATE TABLE IF NOT EXISTS kodra_api_projects (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        record JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS kodra_api_projects_user_idx "
    "ON kodra_api_projects (user_id)",
    """
    CREATE TABLE IF NOT EXISTS kodra_api_request_logs (
        id TEXT PRIMARY KEY,
        user_id TEXT,
        record JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS kodra_api_logs_user_idx "
    "ON kodra_api_request_logs (user_id)",

    """
    CREATE TABLE IF NOT EXISTS kodra_conversations (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        record JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS kodra_conversations_user_idx "
    "ON kodra_conversations (user_id)",
    """
    CREATE TABLE IF NOT EXISTS kodra_learning_outcomes (
        id TEXT PRIMARY KEY,
        record JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS kodra_build_jobs (
        id TEXT PRIMARY KEY,
        user_id TEXT,
        record JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS kodra_build_jobs_user_idx "
    "ON kodra_build_jobs (user_id)",
    """
    CREATE TABLE IF NOT EXISTS kodra_build_feedback (
        id TEXT PRIMARY KEY,
        record JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS kodra_billing_claims (
        claim_hash TEXT PRIMARY KEY,
        status TEXT NOT NULL DEFAULT 'pending',
        expires_at TIMESTAMPTZ,
        record JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
]


def _key_columns(record: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        record.get("id"),
        record.get("key_hash") or "",
        record.get("owner_email") or "",
        record.get("paddle_subscription_id") or None,
        record.get("plan") or "free",
        bool(record.get("revoked_at")),
        json.dumps(record),
    )


def _claim_columns(record: Dict[str, Any]) -> Tuple[Any, ...]:
    expires = record.get("expires_at")
    return (
        record.get("claim_hash"),
        record.get("status") or "pending",
        float(expires) if expires is not None else None,
        json.dumps(record),
    )


def _user_columns(record: Dict[str, Any]) -> Tuple[Any, ...]:
    return (record.get("id"), record.get("email") or "",
            record.get("app_paddle_subscription_id") or None,
            json.dumps(record))


def _session_columns(record: Dict[str, Any]) -> Tuple[Any, ...]:
    expires = record.get("expires_at")
    return (record.get("token_hash"), record.get("user_id") or "",
            float(expires) if expires is not None else None,
            json.dumps(record))


def _as_record(value: Any) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, (str, bytes)):
        try:
            parsed = json.loads(value)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


class PostgresStorage:
    """Postgres backend. Connection per operation (thread-safe for
    FastAPI's threadpool, no pool to leak); schema auto-created and
    legacy JSON imported once, on first use."""

    kind = "postgres"

    def __init__(self, database_url: str,
                 connect_factory: Optional[Callable[[str], Any]] = None,
                 json_keys_path: Optional[str] = None,
                 json_claims_path: Optional[str] = None,
                 json_users_path: Optional[str] = None,
                 json_sessions_path: Optional[str] = None):
        self._url = normalize_database_url(database_url)
        self._connect_factory = connect_factory
        self._json_keys_path = json_keys_path
        self._json_claims_path = json_claims_path
        self._json_users_path = json_users_path
        self._json_sessions_path = json_sessions_path or (
            json_users_path + ".sessions.json" if json_users_path else None)
        self._init_lock = threading.Lock()
        self._initialized = False

    # -- connection ----------------------------------------------------
    def _connect(self):
        try:
            if self._connect_factory is not None:
                return self._connect_factory(self._url)
            import psycopg  # lazy: JSON path must work without the driver
            # prepare_threshold=None disables server-side prepared
            # statements, required behind Supabase's transaction-mode
            # pooler (port 6543) / PgBouncer.
            return psycopg.connect(self._url, connect_timeout=10,
                                   prepare_threshold=None)
        except Exception as exc:  # never include the URL/credentials
            logger.error("Postgres storage connection failed (%s) for %s",
                         type(exc).__name__, redact_database_url(self._url))
            raise StorageError(
                "Postgres storage is unavailable. Check DATABASE_URL "
                "and the database status.") from None

    def _run(self, work: Callable[[Any], Any]) -> Any:
        """Run work(cursor) in one transaction; commit on success."""
        self._ensure_initialized()
        conn = self._connect()
        try:
            cursor = conn.cursor()
            try:
                result = work(cursor)
            finally:
                cursor.close()
            conn.commit()
            return result
        except StorageError:
            self._rollback_quietly(conn)
            raise
        except Exception as exc:
            self._rollback_quietly(conn)
            logger.error("Postgres storage operation failed (%s)",
                         type(exc).__name__)
            raise StorageError(
                "Postgres storage is unavailable. Check DATABASE_URL "
                "and the database status.") from None
        finally:
            try:
                conn.close()
            except Exception:
                pass

    @staticmethod
    def _rollback_quietly(conn) -> None:
        try:
            conn.rollback()
        except Exception:
            pass

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            conn = self._connect()
            try:
                cursor = conn.cursor()
                try:
                    for statement in _SCHEMA:
                        cursor.execute(statement)
                    imported_keys = self._import_keys(cursor)
                    imported_claims = self._import_claims(cursor)
                    imported_keys += self._import_users(cursor)
                    imported_claims += self._import_sessions(cursor)
                finally:
                    cursor.close()
                conn.commit()
            except StorageError:
                self._rollback_quietly(conn)
                raise
            except Exception as exc:
                self._rollback_quietly(conn)
                logger.error("Postgres storage init failed (%s) for %s",
                             type(exc).__name__,
                             redact_database_url(self._url))
                raise StorageError(
                    "Postgres storage is unavailable. Check DATABASE_URL "
                    "and the database status.") from None
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
            if imported_keys or imported_claims:
                logger.info("Imported legacy JSON storage into Postgres: "
                            "%d key(s), %d claim(s)",
                            imported_keys, imported_claims)
            self._initialized = True

    def _import_keys(self, cursor) -> int:
        """One-time import: only when the table is empty, so restarts
        and redeploys never duplicate or resurrect revoked records."""
        cursor.execute("SELECT COUNT(*) FROM kodra_api_keys")
        if (cursor.fetchone() or [0])[0]:
            return 0
        count = 0
        for record in _load_json_records(self._json_keys_path, "keys"):
            if not record.get("id") or not record.get("key_hash"):
                continue
            cursor.execute(
                "INSERT INTO kodra_api_keys (id, key_hash, owner_email, "
                "paddle_subscription_id, plan, revoked, record) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb) "
                "ON CONFLICT DO NOTHING",
                _key_columns(record))
            count += cursor.rowcount or 0
        return count

    def _import_claims(self, cursor) -> int:
        cursor.execute("SELECT COUNT(*) FROM kodra_billing_claims")
        if (cursor.fetchone() or [0])[0]:
            return 0
        count = 0
        for record in _load_json_records(self._json_claims_path, "claims"):
            if not record.get("claim_hash"):
                continue
            cursor.execute(
                "INSERT INTO kodra_billing_claims (claim_hash, status, "
                "expires_at, record) VALUES (%s, %s, to_timestamp(%s), "
                "%s::jsonb) ON CONFLICT DO NOTHING",
                _claim_columns(record))
            count += cursor.rowcount or 0
        return count


    def _import_users(self, cursor) -> int:
        cursor.execute("SELECT COUNT(*) FROM kodra_users")
        if (cursor.fetchone() or [0])[0]:
            return 0
        count = 0
        for record in _load_json_records(self._json_users_path, "users"):
            if not record.get("id") or not record.get("email"):
                continue
            cursor.execute(
                "INSERT INTO kodra_users (id, email, "
                "app_paddle_subscription_id, record) "
                "VALUES (%s, %s, %s, %s::jsonb) ON CONFLICT DO NOTHING",
                _user_columns(record))
            count += cursor.rowcount or 0
        return count

    def _import_sessions(self, cursor) -> int:
        cursor.execute("SELECT COUNT(*) FROM kodra_sessions")
        if (cursor.fetchone() or [0])[0]:
            return 0
        count = 0
        for record in _load_json_records(self._json_sessions_path, "sessions"):
            if not record.get("token_hash"):
                continue
            cursor.execute(
                "INSERT INTO kodra_sessions (token_hash, user_id, "
                "expires_at, record) VALUES (%s, %s, to_timestamp(%s), "
                "%s::jsonb) ON CONFLICT DO NOTHING",
                _session_columns(record))
            count += cursor.rowcount or 0
        return count

    # -- keys ----------------------------------------------------------
    def key_all(self) -> List[Dict[str, Any]]:
        def work(cursor):
            cursor.execute("SELECT record FROM kodra_api_keys "
                           "ORDER BY created_at, id")
            return [r for r in (_as_record(row[0])
                                for row in cursor.fetchall()) if r]
        return self._run(work)

    def key_insert(self, record: Dict[str, Any]) -> None:
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_api_keys (id, key_hash, owner_email, "
                "paddle_subscription_id, plan, revoked, record) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)",
                _key_columns(record))
        self._run(work)

    def _key_get(self, column: str, value: str) -> Optional[Dict[str, Any]]:
        def work(cursor):
            cursor.execute(
                f"SELECT record FROM kodra_api_keys WHERE {column} = %s",
                (value,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def key_get_by_hash(self, key_hash: str) -> Optional[Dict[str, Any]]:
        return self._key_get("key_hash", key_hash)

    def key_get_by_subscription(self, subscription_id: str,
                                ) -> Optional[Dict[str, Any]]:
        return self._key_get("paddle_subscription_id", subscription_id)

    def mutate_key(self, key_id: str, transition: Transition,
                   ) -> Tuple[Any, Optional[BaseException]]:
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_api_keys WHERE id = %s "
                "FOR UPDATE", (key_id,))
            row = cursor.fetchone()
            record = _as_record(row[0]) if row else None
            result, changed, error = transition(record)
            if changed and record is not None:
                cols = _key_columns(record)
                cursor.execute(
                    "UPDATE kodra_api_keys SET key_hash = %s, "
                    "owner_email = %s, paddle_subscription_id = %s, "
                    "plan = %s, revoked = %s, record = %s::jsonb, "
                    "updated_at = now() WHERE id = %s",
                    cols[1:] + (key_id,))
            return result, error
        return self._run(work)

    # -- claims --------------------------------------------------------
    def claim_prune(self, now: float) -> None:
        def work(cursor):
            cursor.execute(
                "DELETE FROM kodra_billing_claims "
                "WHERE expires_at <= to_timestamp(%s) "
                "AND status <> 'claimed'", (now,))
        self._run(work)

    def claim_insert(self, record: Dict[str, Any]) -> None:
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_billing_claims (claim_hash, status, "
                "expires_at, record) VALUES (%s, %s, to_timestamp(%s), "
                "%s::jsonb)", _claim_columns(record))
        self._run(work)

    def claim_get_by_hash(self, claim_hash: str) -> Optional[Dict[str, Any]]:
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_billing_claims "
                "WHERE claim_hash = %s", (claim_hash,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def mutate_claim(self, claim_hash: str, transition: Transition,
                     ) -> Tuple[Any, Optional[BaseException]]:
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_billing_claims "
                "WHERE claim_hash = %s FOR UPDATE", (claim_hash,))
            row = cursor.fetchone()
            record = _as_record(row[0]) if row else None
            result, changed, error = transition(record)
            if changed and record is not None:
                cols = _claim_columns(record)
                cursor.execute(
                    "UPDATE kodra_billing_claims SET status = %s, "
                    "expires_at = to_timestamp(%s), record = %s::jsonb, "
                    "updated_at = now() WHERE claim_hash = %s",
                    cols[1:] + (claim_hash,))
            return result, error
        return self._run(work)


    # -- users + sessions ----------------------------------------------
    def user_all(self) -> List[Dict[str, Any]]:
        def work(cursor):
            cursor.execute("SELECT record FROM kodra_users LIMIT 1000")
            return [_as_record(r[0]) for r in cursor.fetchall()]
        return self._run(work)

    def user_insert(self, record: Dict[str, Any]) -> bool:
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_users (id, email, "
                "app_paddle_subscription_id, record) "
                "VALUES (%s, %s, %s, %s::jsonb) ON CONFLICT DO NOTHING",
                _user_columns(record))
            return bool(cursor.rowcount)
        return self._run(work)

    def _user_get(self, column: str, value: str):
        def work(cursor):
            cursor.execute(
                f"SELECT record FROM kodra_users WHERE {column} = %s",
                (value,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work) if value else None

    def user_get_by_email(self, email: str):
        return self._user_get("email", email)

    def user_get_by_id(self, user_id: str):
        return self._user_get("id", user_id)

    def user_get_by_app_subscription(self, subscription_id: str):
        return self._user_get("app_paddle_subscription_id", subscription_id)

    def user_get_by_record_field(self, field: str, value: str):
        # Token hashes live in the JSONB record (no column needed).
        if field not in ("verify_token_hash", "reset_token_hash"):
            return None
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_users "
                "WHERE record->>%s = %s", (field, value))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work) if value else None

    def mutate_user(self, user_id: str, transition: Transition,
                    ) -> Tuple[Any, Optional[BaseException]]:
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_users WHERE id = %s FOR UPDATE",
                (user_id,))
            row = cursor.fetchone()
            record = _as_record(row[0]) if row else None
            result, changed, error = transition(record)
            if changed and record is not None:
                cols = _user_columns(record)
                cursor.execute(
                    "UPDATE kodra_users SET email = %s, "
                    "app_paddle_subscription_id = %s, record = %s::jsonb, "
                    "updated_at = now() WHERE id = %s",
                    cols[1:] + (user_id,))
            return result, error
        return self._run(work)

    def session_insert(self, record: Dict[str, Any]) -> None:
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_sessions (token_hash, user_id, "
                "expires_at, record) VALUES (%s, %s, to_timestamp(%s), "
                "%s::jsonb)", _session_columns(record))
        self._run(work)

    def session_get_by_hash(self, token_hash: str):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_sessions WHERE token_hash = %s",
                (token_hash,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def session_delete(self, token_hash: str) -> None:
        def work(cursor):
            cursor.execute(
                "DELETE FROM kodra_sessions WHERE token_hash = %s",
                (token_hash,))
        self._run(work)

    def session_delete_all(self, user_id: str) -> None:
        def work(cursor):
            cursor.execute(
                "DELETE FROM kodra_sessions WHERE user_id = %s",
                (user_id,))
        self._run(work)

    def session_prune(self, now: float) -> None:
        def work(cursor):
            cursor.execute(
                "DELETE FROM kodra_sessions "
                "WHERE expires_at <= to_timestamp(%s)", (now,))
        self._run(work)


    # -- build projects -------------------------------------------------
    def project_insert(self, record):
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_build_projects (id, user_id, record) "
                "VALUES (%s, %s, %s::jsonb)",
                (record["id"], record["user_id"], json.dumps(record)))
        self._run(work)

    def project_list(self, user_id):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_build_projects "
                "WHERE user_id = %s ORDER BY updated_at DESC",
                (user_id,))
            return [_as_record(row[0]) for row in cursor.fetchall()]
        return [r for r in self._run(work)
                if r and not r.get("deleted_at")]

    def project_get(self, project_id):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_build_projects WHERE id = %s",
                (project_id,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def project_get_by_slug(self, slug):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_build_projects "
                "WHERE record->>'public_slug' = %s "
                "AND record->>'published' = 'true'", (slug,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def project_slug_owner(self, slug):
        def work(cursor):
            cursor.execute(
                "SELECT id FROM kodra_build_projects "
                "WHERE record->>'public_slug' = %s "
                "AND record->>'deleted_at' IS NULL", (slug,))
            row = cursor.fetchone()
            return row[0] if row else None
        return self._run(work)

    def project_update(self, record):
        def work(cursor):
            cursor.execute(
                "UPDATE kodra_build_projects SET record = %s::jsonb, "
                "updated_at = now() WHERE id = %s AND user_id = %s",
                (json.dumps(record), record["id"], record["user_id"]))
            return cursor.rowcount > 0
        return self._run(work)

    def project_delete(self, project_id, user_id):
        def work(cursor):
            cursor.execute(
                "DELETE FROM kodra_build_projects "
                "WHERE id = %s AND user_id = %s", (project_id, user_id))
            return cursor.rowcount > 0
        return self._run(work)

    def outcome_insert(self, record):
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_learning_outcomes (id, record) "
                "VALUES (%s, %s::jsonb)",
                (record["id"], json.dumps(record)))
        self._run(work)

    def outcome_stats(self):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_learning_outcomes "
                "ORDER BY created_at DESC LIMIT 1000")
            return [_as_record(r[0]) for r in cursor.fetchall()]
        return _outcome_stats([r for r in self._run(work) if r])

    def feedback_insert(self, record):
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_build_feedback (id, record) "
                "VALUES (%s, %s::jsonb)",
                (record["id"], json.dumps(record)))
        self._run(work)

    def feedback_stats(self):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_build_feedback "
                "ORDER BY created_at DESC LIMIT 5000")
            return [_as_record(r[0]) for r in cursor.fetchall()]
        return _feedback_stats([r for r in self._run(work) if r])

    def job_insert(self, record):
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_build_jobs (id, user_id, record) "
                "VALUES (%s, %s, %s::jsonb)",
                (record["id"], record.get("user_id"),
                 json.dumps(record)))
        self._run(work)

    def job_get(self, job_id):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_build_jobs WHERE id = %s",
                (job_id,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def job_update(self, record):
        def work(cursor):
            cursor.execute(
                "UPDATE kodra_build_jobs SET record = %s::jsonb, "
                "updated_at = now() WHERE id = %s",
                (json.dumps(record), record["id"]))
            return cursor.rowcount > 0
        return self._run(work)

    def job_list(self, user_id, limit=50):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_build_jobs "
                "WHERE user_id = %s ORDER BY updated_at DESC "
                "LIMIT %s", (user_id, limit))
            return [_as_record(r[0]) for r in cursor.fetchall()]
        return [r for r in self._run(work) if r]

    def job_list_all(self, limit=500):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_build_jobs "
                "ORDER BY updated_at DESC LIMIT %s", (limit,))
            return [_as_record(r[0]) for r in cursor.fetchall()]
        return [r for r in self._run(work) if r]

    # -- API projects (PR #101) -----------------------------------
    def api_project_insert(self, record):
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_api_projects (id, user_id, record) "
                "VALUES (%s, %s, %s::jsonb)",
                (record["id"], record["user_id"], json.dumps(record)))
        self._run(work)

    def api_project_list(self, user_id):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_api_projects "
                "WHERE user_id = %s ORDER BY updated_at DESC",
                (user_id,))
            return [_as_record(row[0]) for row in cursor.fetchall()]
        return [r for r in self._run(work) if r]

    def api_project_get(self, project_id):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_api_projects WHERE id = %s",
                (project_id,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def api_project_update(self, record):
        def work(cursor):
            cursor.execute(
                "UPDATE kodra_api_projects SET record = %s::jsonb, "
                "updated_at = now() WHERE id = %s AND user_id = %s",
                (json.dumps(record), record["id"], record["user_id"]))
            return cursor.rowcount > 0
        return self._run(work)

    def api_project_delete(self, project_id, user_id):
        def work(cursor):
            cursor.execute(
                "DELETE FROM kodra_api_projects "
                "WHERE id = %s AND user_id = %s",
                (project_id, user_id))
            return cursor.rowcount > 0
        return self._run(work)

    def api_log_insert(self, record):
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_api_request_logs "
                "(id, user_id, record) VALUES (%s, %s, %s::jsonb) "
                "ON CONFLICT (id) DO NOTHING",
                (record["id"], record.get("user_id"),
                 json.dumps(record)))
        self._run(work)

    def api_log_list(self, user_id, limit=1000):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_api_request_logs "
                "WHERE user_id = %s ORDER BY created_at DESC LIMIT %s",
                (user_id, limit))
            return [_as_record(r[0]) for r in cursor.fetchall()]
        return [r for r in self._run(work) if r]


    # -- Ask conversations (PR #105) --------------------------------
    def conversation_list(self, user_id):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_conversations "
                "WHERE user_id = %s ORDER BY updated_at DESC",
                (user_id,))
            return [_as_record(row[0]) for row in cursor.fetchall()]
        return [r for r in self._run(work) if r]

    def conversation_get(self, conversation_id):
        def work(cursor):
            cursor.execute(
                "SELECT record FROM kodra_conversations WHERE id = %s",
                (conversation_id,))
            row = cursor.fetchone()
            return _as_record(row[0]) if row else None
        return self._run(work)

    def conversation_upsert(self, record):
        def work(cursor):
            cursor.execute(
                "INSERT INTO kodra_conversations (id, user_id, record) "
                "VALUES (%s, %s, %s::jsonb) "
                "ON CONFLICT (id) DO UPDATE SET "
                "record = EXCLUDED.record, updated_at = now() "
                "WHERE kodra_conversations.user_id = EXCLUDED.user_id",
                (record["id"], record["user_id"], json.dumps(record)))
            return cursor.rowcount > 0
        return self._run(work)

    def conversation_delete(self, conversation_id, user_id):
        def work(cursor):
            cursor.execute(
                "DELETE FROM kodra_conversations "
                "WHERE id = %s AND user_id = %s",
                (conversation_id, user_id))
            return cursor.rowcount > 0
        return self._run(work)

def make_storage(keys_path: Optional[str] = None,
                 claims_path: Optional[str] = None,
                 users_path: Optional[str] = None,
                 sessions_path: Optional[str] = None,
                 env: Optional[Dict[str, str]] = None,
                 connect_factory: Optional[Callable[[str], Any]] = None):
    """Postgres when DATABASE_URL is set, else JSON files. The JSON
    paths are still passed to Postgres for the one-time import."""
    env = os.environ if env is None else env
    database_url = (env.get("DATABASE_URL") or "").strip()
    if database_url:
        return PostgresStorage(database_url,
                               connect_factory=connect_factory,
                               json_keys_path=keys_path,
                               json_claims_path=claims_path,
                               json_users_path=users_path,
                               json_sessions_path=sessions_path)
    return JsonStorage(keys_path=keys_path, claims_path=claims_path,
                       users_path=users_path, sessions_path=sessions_path)
