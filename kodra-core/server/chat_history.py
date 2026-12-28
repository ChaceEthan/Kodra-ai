"""Server-side Ask conversation history (PR #105, torch-free).

Root cause of the History bug: Ask chats lived only in browser
localStorage (per account namespace), while the studio History entry
merely reopened the sidebar -- there was no server record at all, so
chats vanished across devices/logout and History could show nothing.
This module is the pure logic for the canonical server store:
sanitising client entries, auto titles, search and summaries.
Ownership is enforced by the routes/storage layer (user_id).
"""
import json
import re
import time
from typing import Any, Dict, List, Optional

MAX_ENTRIES = 200
MAX_ENTRY_CHARS = 60_000
MAX_TITLE = 120
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

# Heavy / app-specific payloads never belong in Ask history: build
# HTML lives in My Apps, image/voice bytes stay on the device (only
# names + transcripts are references), plan state is transient.
_DROP_ENTRY_KEYS = {"build", "buildPlan", "buildIterating"}


def valid_conversation_id(cid: Any) -> bool:
    return isinstance(cid, str) and bool(_ID_RE.match(cid))


def _clean_text(value: Any, limit: int) -> str:
    return str(value or "")[:limit]


def sanitize_entry(entry: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(entry, dict):
        return None
    # Ask/GitHub-fix chat only; Build entries belong to the app
    # workspace and must not leak into general History.
    if entry.get("mode") == "build" and not entry.get("githubFix"):
        return None
    out: Dict[str, Any] = {}
    for key, value in entry.items():
        if key in _DROP_ENTRY_KEYS:
            continue
        if key == "images" and isinstance(value, list):
            out["images"] = [{"name": _clean_text(i.get("name"), 200),
                              "dataUrl": ""}
                             for i in value[:8] if isinstance(i, dict)]
        elif key == "voice" and isinstance(value, dict):
            out["voice"] = {
                "durationSeconds": value.get("durationSeconds") or value.get("durationSec"),
                "transcript": _clean_text(value.get("transcript"), 4000),
                "dataUrl": "",
            }
        elif key == "result" and isinstance(value, dict):
            keep = {k: value[k] for k in
                    ("answer", "final_answer", "final", "text", "mode",
                     "brain", "last_brain", "transcript", "error") if k in value}
            if isinstance(keep.get("answer"), str):
                keep["answer"] = keep["answer"][:20000]
            out["result"] = keep
        elif key == "githubFix" and isinstance(value, dict):
            out["githubFix"] = {k: value[k] for k in
                                ("repo", "mode", "status", "prUrl",
                                 "branch", "summary") if k in value}
        elif isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value[:20000] if isinstance(value, str) else value
    if not str(out.get("task") or "").strip() and not out.get("voice"):
        return None
    if len(json.dumps(out, default=str)) > MAX_ENTRY_CHARS:
        out = {"task": _clean_text(out.get("task"), 4000),
               "mode": out.get("mode") or "ask",
               "error": out.get("error")}
    return out


def sanitize_entries(entries: Any) -> List[Dict[str, Any]]:
    if not isinstance(entries, list):
        return []
    cleaned = [sanitize_entry(e) for e in entries[-MAX_ENTRIES:]]
    return [e for e in cleaned if e]


def title_from_entries(entries: List[Dict[str, Any]]) -> str:
    for entry in entries:
        task = re.sub(r"\s+", " ", str(entry.get("task") or "")).strip()
        voice = (entry.get("voice") or {}).get("transcript") or ""
        text = task or re.sub(r"\s+", " ", str(voice)).strip()
        if text and text.lower() not in ("voice message", "new chat"):
            return text[:57] + ("…" if len(text) > 58 else "")
    return "New chat"


def build_record(user_id: str, cid: str, payload: Dict[str, Any],
                 existing: Optional[Dict[str, Any]] = None,
                 now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Upsert record from a client payload. Returns None when there
    is nothing worth persisting (empty draft -- New Chat must not
    create a database conversation)."""
    now = time.time() if now is None else now
    entries = sanitize_entries(payload.get("entries"))
    if not entries and not existing:
        return None
    if payload.get("entries") is not None and not entries and existing:
        entries = existing.get("entries") or []
    title = _clean_text(payload.get("title"), MAX_TITLE).strip()
    if not title or title.lower() in ("new chat", "voice message"):
        title = (existing or {}).get("title") or title_from_entries(entries)
        if title.lower() in ("new chat", "voice message"):
            title = title_from_entries(entries)
    created = payload.get("created_at") or payload.get("createdAt")
    updated = payload.get("updated_at") or payload.get("updatedAt")
    # Client timestamps are epoch ms; server records use seconds.
    def _sec(v, fallback):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return fallback
        return v / 1000.0 if v > 1e11 else v
    return {
        "id": cid,
        "user_id": user_id,
        "title": title,
        "archived": bool(payload.get("archived",
                                     (existing or {}).get("archived"))),
        "entries": entries,
        "created_at": _sec(created, (existing or {}).get("created_at", now)),
        "updated_at": _sec(updated, now),
    }


def summary(record: Dict[str, Any]) -> Dict[str, Any]:
    entries = record.get("entries") or []
    preview = ""
    for entry in reversed(entries):
        result = entry.get("result") or {}
        preview = str(result.get("final_answer") or result.get("answer")
                      or entry.get("task") or "")
        if preview:
            break
    return {
        "id": record["id"],
        "title": record.get("title") or "New chat",
        "archived": bool(record.get("archived")),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "entry_count": len(entries),
        "preview": re.sub(r"\s+", " ", preview).strip()[:160],
    }


def matches_query(record: Dict[str, Any], query: str) -> bool:
    q = query.strip().lower()
    if not q:
        return True
    if q in str(record.get("title") or "").lower():
        return True
    for entry in record.get("entries") or []:
        result = entry.get("result") or {}
        haystack = " ".join([
            str(entry.get("task") or ""),
            str(result.get("final_answer") or result.get("answer") or ""),
            str((entry.get("voice") or {}).get("transcript") or ""),
        ]).lower()
        if q in haystack:
            return True
    return False


def list_page(records: List[Dict[str, Any]], *, query: str = "",
              archived: Optional[bool] = None, limit: int = 50,
              offset: int = 0) -> Dict[str, Any]:
    limit = min(100, max(1, int(limit or 50)))
    offset = max(0, int(offset or 0))
    matched = [r for r in records
               if (archived is None or bool(r.get("archived")) == archived)
               and matches_query(r, query)]
    matched.sort(key=lambda r: r.get("updated_at") or 0, reverse=True)
    page = matched[offset:offset + limit]
    return {"conversations": [summary(r) for r in page],
            "total": len(matched), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(matched)}
