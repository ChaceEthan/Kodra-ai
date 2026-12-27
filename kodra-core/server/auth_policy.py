"""Auth policy for Kodra Build (Isaac 2026-12-27).

Not every website/app should come with login/create account.
Auth is included only when the user explicitly asked for it, or
when the app type truly needs accounts (management/dashboard/
CRM/finance/inventory/hospital/school/church management).
Public websites get no login; e-commerce/streaming/booking are
guest-first (cart, My List and bookings work locally as guest).
An explicit "no login" in the prompt always wins.
"""
import re
from typing import Any, Dict, Optional

# App types where accounts are inherent to the product.
AUTH_INHERENT = {
    "school_mgmt", "church_mgmt", "hospital", "crm", "finance",
    "inventory", "dashboard",
}
# Guest-first: account only when explicitly requested.
AUTH_GUEST_FIRST = {"ecommerce", "streaming", "booking", "restaurant"}
# Public websites: no login unless explicitly requested.
AUTH_PUBLIC = {
    "business", "portfolio", "blog", "church", "school", "saas",
    "general",
}

_NO_AUTH = re.compile(
    r"\bno\s+(log ?in|sign ?up|sign ?in|accounts?|auth(?:entication)?|"
    r"registration)\b|\bwithout\s+(log ?in|sign ?up|accounts?|"
    r"auth(?:entication)?|registration)\b|\bguest[ -]?only\b|"
    r"\bnta\s+(login|kwinjira|account)\b", re.I)
_YES_AUTH = re.compile(
    r"\blog ?in\b|\blog ?out\b|\bsign ?up\b|\bsign ?in\b|"
    r"\bcreate (an )?account\b|\b(user|customer|member) accounts?\b|\baccounts? (system|page|login)\b|"
    r"\bauth(?:entication)?\b|\bregister(ed|ation)?\b|"
    r"\bkwiyandikisha\b|\bkwinjira\b", re.I)


def auth_decision(prompt: str = "",
                  template: Optional[str] = None) -> Dict[str, Any]:
    """{included, mode, reason} - mode is requested / inherent /
    guest_first / public / forbidden."""
    text = prompt or ""
    kind = template or "general"
    if _NO_AUTH.search(text):
        return {"included": False, "mode": "forbidden",
                "reason": "you asked for no login"}
    if _YES_AUTH.search(text):
        return {"included": True, "mode": "requested",
                "reason": "you asked for login/accounts"}
    if kind in AUTH_INHERENT:
        return {"included": True, "mode": "inherent",
                "reason": "this app type needs accounts and roles"}
    if kind in AUTH_GUEST_FIRST:
        return {"included": False, "mode": "guest_first",
                "reason": "guest-first; account only if you ask"}
    return {"included": False, "mode": "public",
            "reason": "public website; no login needed"}


def auth_ui_present(doc: str) -> bool:
    """Visible login/signup UI: a password field, or both a
    log-in and a sign-up/create-account label in visible text."""
    low = (doc or "").lower()
    if re.search(r'type\s*=\s*["\']password["\']', low):
        return True
    visible = re.sub(r"<(script|style)\b.*?</\1>", " ", low,
                     flags=re.I | re.S)
    visible = re.sub(r"<[^>]+>", " ", visible)
    has_login = bool(re.search(r"\blog ?in\b|\bsign ?in\b", visible))
    has_signup = bool(re.search(
        r"\bsign ?up\b|\bcreate account\b|\bregister\b", visible))
    return has_login and has_signup
