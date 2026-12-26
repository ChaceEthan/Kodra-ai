"""Transactional email via Resend (stdlib only, torch-free).

Env (Render -> Environment only; never commit values):
- RESEND_API_KEY: Resend API key. Unset = email features disabled
  gracefully (signup/login still work, nobody is locked out).
- EMAIL_FROM: sender, default "Kodra <onboarding@resend.dev>".
  NOTE: onboarding@resend.dev can only send to the Resend account
  owner's own email until a custom domain is verified in Resend —
  verify a domain before public launch (see BILLING.md).
- APP_BASE_URL: public site URL for links in emails,
  default https://kodra-ai.onrender.com.
"""
import json
import os
import re
import urllib.error
import urllib.request
from typing import Optional

RESEND_API_URL = "https://api.resend.com/emails"
DEFAULT_FROM = "Kodra <onboarding@resend.dev>"
DEFAULT_BASE_URL = "https://kodra-ai.onrender.com"
USER_AGENT = "Kodra/1.0 (+https://kodra-ai.onrender.com)"


def _safe_error_detail(raw: bytes) -> str:
    """Extract Resend's error name/message for logs, safely.

    Never returns anything looking like an API key, caps length,
    and ignores non-JSON bodies entirely.
    """
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    parts = []
    for field in ("name", "message"):
        value = data.get(field)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    detail = ": ".join(parts)
    detail = re.sub(r"re_[A-Za-z0-9_\-]{8,}", "[redacted]", detail)
    detail = re.sub(r"\s+", " ", detail).strip()
    return detail[:200]


class EmailError(RuntimeError):
    pass


class EmailSender:
    """Thin Resend REST client. ``opener`` is injectable for tests."""

    def __init__(self, api_key: Optional[str] = None,
                 sender: Optional[str] = None,
                 base_url: Optional[str] = None,
                 opener=None):
        self._api_key = api_key
        self._sender = sender
        self._base_url = base_url
        self._opener = opener or urllib.request.urlopen

    @property
    def api_key(self) -> str:
        raw = self._api_key if self._api_key is not None \
            else (os.environ.get("RESEND_API_KEY") or "")
        # Defensive: dashboard pastes sometimes add surrounding
        # whitespace or quotes, which Resend would reject as a bad key.
        key = raw.strip()
        if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
            key = key[1:-1].strip()
        return key

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    @property
    def configured(self) -> bool:
        """Boolean only, for status endpoints. Never expose the key."""
        return self.enabled

    @property
    def sender(self) -> str:
        return self._sender or os.environ.get("EMAIL_FROM") or DEFAULT_FROM

    @property
    def base_url(self) -> str:
        url = (self._base_url or os.environ.get("APP_BASE_URL")
               or DEFAULT_BASE_URL)
        return url.rstrip("/")

    def send(self, to: str, subject: str, text: str) -> None:
        if not self.enabled:
            raise EmailError("email_not_configured")
        payload = json.dumps({
            "from": self.sender,
            "to": [to],
            "subject": subject,
            "text": text,
        }).encode("utf-8")
        request = urllib.request.Request(
            RESEND_API_URL, data=payload, method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            })
        try:
            with self._opener(request, timeout=15) as response:
                status = getattr(response, "status", 200)
                if status >= 300:
                    raise EmailError(f"resend_http_{status}")
        except EmailError:
            raise
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = _safe_error_detail(e.read(4096))
            except Exception:
                detail = ""
            suffix = f": {detail}" if detail else ""
            raise EmailError(f"resend_http_{e.code}{suffix}") from None
        except Exception as e:  # network etc.; never leak the key
            raise EmailError(type(e).__name__) from None

    def send_verification(self, to: str, token: str) -> None:
        link = f"{self.base_url}/verify-email?token={token}"
        self.send(
            to,
            "Verify your Kodra email",
            "Welcome to Kodra!\n\n"
            "Confirm this email address to unlock subscriptions and "
            "link any Kodra API plan bought with this email:\n\n"
            f"{link}\n\n"
            "This link expires in 24 hours and can be used once. "
            "If you did not create a Kodra account, ignore this email.")

    def send_password_reset(self, to: str, token: str) -> None:
        link = f"{self.base_url}/reset-password?token={token}"
        self.send(
            to,
            "Reset your Kodra password",
            "Someone asked to reset the password for this Kodra "
            "account.\n\n"
            f"Choose a new password here:\n\n{link}\n\n"
            "This link expires in 1 hour and can be used once. "
            "Resetting signs you out everywhere. "
            "If this was not you, ignore this email — your password "
            "stays the same.")
