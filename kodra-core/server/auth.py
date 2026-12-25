"""
API-key authorization for the Kodra backend (torch-free, unit-testable).

Mirrors the Express gateway: when KODRA_API_KEY is set, mutating endpoints
require it as "Authorization: Bearer <key>" or "X-API-Key: <key>". When it
is unset, requests are allowed, matching the zero-config local-dev setup.
"""
import hmac
import re
from typing import Optional

_BEARER_RE = re.compile(r"^Bearer\s+(.+)$", re.IGNORECASE)


def api_key_matches(provided: Optional[str], expected: str) -> bool:
    """Constant-time comparison of a provided key against the expected one."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided, expected)


def is_authorized(
    authorization: Optional[str],
    x_api_key: Optional[str],
    expected: str,
) -> bool:
    """True if the request may call a protected endpoint.

    An empty `expected` key means auth is disabled (local development).
    """
    if not expected:
        return True
    if api_key_matches(x_api_key, expected):
        return True
    if authorization:
        match = _BEARER_RE.match(authorization.strip())
        if match and api_key_matches(match.group(1), expected):
            return True
    return False
