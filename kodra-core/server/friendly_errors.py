"""User-facing error messages.

Internal failures (provider names, quotas, token windows, finish
reasons, stack details) are for server logs only. Normal users get a
short, friendly English message that tells them what to do next.
"""
import logging
import re

log = logging.getLogger("kodra")

BUSY = "Kodra is busy right now. Try again in a minute."
SMALLER = "Kodra couldn't complete that. Try a smaller, more specific task."
TRY_AGAIN = "Kodra couldn't complete that. Please try again."
NOT_SET_UP = "Kodra isn't fully set up yet. Please try again later."
NO_ACCESS = "You don't have access to do that. Check your key and try again."
FIX_FAILED = "Kodra couldn't finish that fix. Try a smaller, more specific task."

_INTERNAL = re.compile(
    r"gemini|groq|openrouter|llama|fallback|kodragpt|provider|finishreason|malformed|quota|"
    r"token|window|api[_ ]?key|github_token|traceback|http \d{3}|"
    r"render|checkpoint|brain|local step|empty response|rate.?limit|"
    r"--max-steps|max_steps|stopped after \d+ steps",
    re.IGNORECASE,
)


def friendly_error(raw: object = "", *, context: str = "agent") -> str:
    """Map any internal error text to a safe user-facing message."""
    text = str(raw or "")
    low = text.lower()
    if any(k in low for k in ("already running", "already in progress",
                              "busy", "429", "503", "quota", "rate limit", "resource_exhausted", "resource exhausted", "unavailable", "overloaded", "capacity",
                              "rate_limit", "too many requests")):
        return BUSY
    if any(k in low for k in ("timeout", "timed out", "taking longer")):
        return "That took too long. Try a smaller, more specific task."
    if any(k in low for k in ("context", "window", "too large",
                              "too long", "exceeds", "max_tokens",
                              "max steps", "max_steps", "--max-steps",
                              "stopped after", "narrower",
                              "narrow the")):
        return SMALLER
    if any(k in low for k in ("unauthorized", "invalid api key",
                              "invalid_admin_key", "403", "401")):
        return NO_ACCESS
    if any(k in low for k in ("is not set", "not configured",
                              "not_configured", "missing token",
                              "no trained checkpoint", "no checkpoint")):
        return NOT_SET_UP
    if context == "github_fix":
        return FIX_FAILED
    return SMALLER if context == "agent" else TRY_AGAIN


def log_and_friendly(raw: object, *, context: str = "agent") -> str:
    """Log the detailed error server-side; return the friendly version."""
    if raw:
        log.warning("kodra %s error (detail for logs only): %s",
                    context, str(raw)[:2000])
    return friendly_error(raw, context=context)


def is_safe_user_text(text: object) -> bool:
    """True when text contains no internal implementation details."""
    return not _INTERNAL.search(str(text or ""))


def sanitize_steps(steps):
    """Strip provider/brain/error detail from agent steps for users."""
    clean = []
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        item = {k: v for k, v in step.items()
                if k not in ("brain", "provider_mode", "last_brain")}
        if item.get("type") in ("provider_error", "planner_error"):
            item = {"type": "error", "step": item.get("step"),
                    "message": SMALLER}
        elif "message" in item and not is_safe_user_text(item["message"]):
            item["message"] = SMALLER
        if "observation" in item and not is_safe_user_text(item["observation"]):
            item.pop("observation", None)
        clean.append(item)
    return clean
