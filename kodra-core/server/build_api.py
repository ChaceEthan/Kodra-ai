"""Kodra Build mode v2: describe a website/app, get one HTML file.

The model returns a complete single-file HTML/CSS/JS document. The
frontend previews it in a sandboxed iframe (allow-scripts only, no
same-origin), so generated code can never touch the Kodra session.
Projects save per account through server/storage.py (Postgres in
production, JSON file locally).
"""
import html as _html
import logging
import re
import secrets
import time
import uuid
from typing import Any, Dict, List, Optional

MAX_HTML_CHARS = 200_000
MAX_PROJECTS_PER_USER = 50

SYSTEM_PROMPT = """BUILD MODE. You are Kodra, an AI product builder like
Google AI Studio. Reply with ONLY one complete HTML document - no
markdown fences, no explanation. Start <!DOCTYPE html>, end </html>.

COMPLETE, NOTHING MISSING:
- Build every feature the user asked for, fully working in vanilla
  JS: navigation/views, search, filters, sort, detail modal/page,
  forms with validation + success/error messages, empty states,
  toasts. No placeholder/dead buttons, no lorem ipsum, rich
  realistic sample data (12+ items for catalogs/movies/products).
- Language: whole site in the user's language (Kinyarwanda if they
  wrote Kinyarwanda). Invent a good name when asked to choose.

MOBILE-FIRST LAYOUT (critical, test at 360px wide):
- <meta name="viewport" content="width=device-width, initial-scale=1">
- *{box-sizing:border-box} body{margin:0;overflow-x:hidden}
- Font sizes with clamp(): h1 clamp(1.8rem,8vw,4rem); never fixed
  huge px that overflow. Long words wrap: overflow-wrap:anywhere.
- Header/nav flex-wrap:wrap; logo and search never overlap - search
  goes full-width on its own row under 640px.
- Grids: repeat(auto-fill,minmax(150px,1fr)) so cards are 2 columns
  on phones; hero text never overlaps buttons; position:absolute
  only inside a relative parent with padding so text stays clear.
- Touch targets >=44px, sticky header ok, footer complete.

PHOTOS AND VIDEOS (test assets, must actually load):
- Use real https test images: https://picsum.photos/seed/<word>/600/900
  for posters/cards, /seed/<word>/1200/600 for heroes. Different seed
  per item. Every <img> gets alt, loading="lazy", a CSS gradient
  background behind it, and onerror="this.style.display='none'" so a
  failed image shows the gradient + title, never a broken icon.
- Videos: use sample MP4s, e.g.
  https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4
  (also ElephantsDream, ForBiggerBlazes, ForBiggerEscapes,
  ForBiggerFun, ForBiggerJoyrides, ForBiggerMeltdowns, Sintel,
  SubaruOutbackOnStreetAndDirt, TearsOfSteel .mp4 in same folder).
  <video controls preload="metadata" poster="picsum url">; Watch
  buttons open the player/modal and play the matching sample video.
- No other external files/CDNs/fonts/APIs; inline <style>/<script>.

LOGIN / SIGNUP / LOGOUT (when the app needs accounts, or a
streaming/shop/social app where users expect it):
- Working Sign up, Log in, Log out UI (modal or view), email +
  password validation, duplicate-account and wrong-password errors.
- Demo auth stored locally: keep users in a safe storage wrapper
  (try localStorage, catch -> in-memory object, because sandboxed
  previews block localStorage). Store only a simple hash of the
  password (e.g. SHA-256 via crypto.subtle with fallback), never
  plain text. Session persists across reload where storage allows.
- Header shows user name/avatar + Log out when signed in, Log in /
  Sign up when not. Gate protected actions (Watch, Buy, Post,
  Favorite) behind login with a friendly prompt. Favorites/watchlist
  per user when relevant.
- Label it subtly as demo account stored on this device.

RULES:
- Forms: onsubmit preventDefault, never navigate/submit anywhere.
- Keep document under 22000 characters (compact CSS/JS, no repetition) so it finishes in one reply. No secrets/API keys/tracking.
- Accessible labels, aria-labels on icon buttons, focus states.
"""


COMPACT_SUFFIX = """
COMPACT RETRY: the previous attempt did not finish. Build the SAME
site but much more compact: under 16000 characters total, 8 sample
items, short CSS (group selectors), short JS, only the features the
user explicitly asked for (keep login/logout if asked). It MUST end
with </html> - a complete smaller site beats a truncated big one.
"""

log = logging.getLogger("kodra.build")


class BuildFailed(ValueError):
    """Build could not finish. kind="busy" (provider/timeout/truncated
    after retry) vs "invalid" (no usable document). Message is always
    user-safe; the safe reason is logged server-side only."""

    def __init__(self, kind: str):
        self.kind = kind
        super().__init__(
            "Kodra is busy building right now. Your credits were not "
            "charged - tap Allow build again in a minute."
            if kind == "busy" else
            "Kodra could not finish that build. Your credits were not "
            "charged - try again, or describe a slightly smaller site.")


def build_messages(prompt: str,
                   current_html: Optional[str] = None) -> List[Dict[str, str]]:
    if current_html:
        user = (
            "Update this existing single-file website/app according to "
            "the request. Return the COMPLETE updated HTML document "
            "only, keeping what already works.\n\nRequest: "
            + prompt.strip()
            + "\n\nCurrent HTML:\n" + current_html[:60000])
    else:
        user = "Build this website/app:\n\n" + prompt.strip()
    return [{"role": "user", "content": user}]


def salvage_html(doc: str) -> str:
    """Close a truncated document so the preview still renders:
    drop a trailing partial tag, close open script/style/body/html."""
    doc = re.sub(r"<[^>]*$", "", doc.rstrip())
    low = doc.lower()
    for tag in ("script", "style"):
        if low.count("<" + tag) > low.count("</" + tag + ">"):
            doc += "</" + tag + ">"
    if "</body>" not in low:
        doc += "</body>"
    if "</html>" not in low:
        doc += "</html>"
    return doc


def extract_html(text: str) -> Optional[str]:
    """Pull the HTML document out of a model reply, else None.
    Truncated documents (no </html>) are salvaged by closing tags."""
    if not text:
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:html)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.lower().find("<!doctype html")
    if start < 0:
        start = cleaned.lower().find("<html")
    if start < 0:
        return None
    doc = cleaned[start:]
    end = doc.lower().rfind("</html>")
    if end >= 0:
        doc = doc[:end + len("</html>")]
    if "<body" not in doc.lower() or len(doc) > MAX_HTML_CHARS:
        return None
    # A stub with almost no body content is not a usable site.
    body = doc.lower().split("<body", 1)[1]
    if len(re.sub(r"<[^>]+>", "", body).strip()) < 20 and "<script" not in body:
        return None
    doc = salvage_html(doc)
    if not doc.lower().startswith("<!doctype"):
        doc = "<!DOCTYPE html>\n" + doc
    return doc


def _is_complete(text: str) -> bool:
    return bool(text) and "</html>" in text.lower()


def title_from_html(doc: str, fallback: str = "My Kodra project") -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", doc, re.I | re.S)
    if match:
        title = _html.unescape(re.sub(r"\s+", " ", match.group(1))).strip()
        if title:
            return title[:120]
    return fallback


def generate_build(provider, prompt: str,
                   current_html: Optional[str] = None) -> Dict[str, str]:
    """Provider completion -> {title, html}, with one compact retry.

    Big sites truncate (output cap) or time out on free brains, which
    used to surface as a generic failure. Now: a truncated-but-usable
    document is kept as salvage, one compact retry runs (the chain
    falls through to the next brain), and only then do we return the
    salvage or raise BuildFailed with an honest busy message."""
    salvage: Optional[str] = None
    last_reason = "no attempt"
    for attempt, system in enumerate(
            (SYSTEM_PROMPT, SYSTEM_PROMPT + COMPACT_SUFFIX)):
        try:
            text = provider.complete(
                system, build_messages(prompt, current_html))
        except Exception as e:  # ProviderError + surprises; chain tried all
            last_reason = "%s: %s" % (type(e).__name__, str(e)[:200])
            log.warning("kodra build attempt=%d failed reason=%s",
                        attempt + 1, last_reason)
            continue
        doc = extract_html(text)
        if doc is not None and _is_complete(text):
            if attempt:
                log.warning("kodra build recovered on compact retry")
            return {"title": title_from_html(doc), "html": doc}
        if doc is not None:
            salvage = doc
            last_reason = "truncated document salvaged (%d chars)" % len(doc)
        else:
            last_reason = "no usable html (%d chars)" % len(text or "")
        log.warning("kodra build attempt=%d incomplete reason=%s",
                    attempt + 1, last_reason)
    if salvage is not None:
        log.warning("kodra build returning salvaged document")
        return {"title": title_from_html(salvage), "html": salvage}
    log.warning("kodra build failed after retry reason=%s", last_reason)
    busy = any(k in last_reason.lower() for k in (
        "timeout", "timed out", "429", "503", "quota", "busy",
        "truncated", "empty", "unavailable", "overloaded", "error"))
    raise BuildFailed("busy" if busy else "invalid")


def new_project(user_id: str, title: str, prompt: str,
                doc: str) -> Dict[str, Any]:
    now = time.time()
    return {
        "id": uuid.uuid4().hex,
        "user_id": user_id,
        "title": title,
        "prompt": prompt[:2000],
        "html": doc,
        "created_at": now,
        "updated_at": now,
        "published": False,
        "public_slug": None,
    }


def public_project(record: Dict[str, Any],
                   include_html: bool = False) -> Dict[str, Any]:
    out = {
        "id": record.get("id"),
        "title": record.get("title") or "My Kodra project",
        "prompt": record.get("prompt") or "",
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "published": bool(record.get("published")),
        "public_slug": (record.get("public_slug")
                        if record.get("published") else None),
        "public_path": ("/p/" + record["public_slug"]
                        if record.get("published")
                        and record.get("public_slug") else None),
    }
    if include_html:
        out["html"] = record.get("html") or ""
    return out


SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# Published sites are user-generated code served from Kodra's own
# origin, so they run in an opaque-origin sandbox: scripts work,
# but the page cannot read Kodra cookies, storage, or DOM, and
# cannot call Kodra's API or submit forms anywhere. https images
# and media ARE allowed so test photos/videos load (Isaac v2).
PUBLIC_SITE_CSP = (
    "sandbox allow-scripts; default-src 'none'; "
    "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "img-src https: data: blob:; media-src https: data: blob:; "
    "font-src data:; connect-src 'none'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'self'")


def new_public_slug() -> str:
    """Unguessable share slug (~96 bits)."""
    return secrets.token_urlsafe(12)


def publish_project(record: Dict[str, Any]) -> Dict[str, Any]:
    if not record.get("public_slug"):
        record["public_slug"] = new_public_slug()
    record["published"] = True
    record["updated_at"] = time.time()
    return record


def unpublish_project(record: Dict[str, Any]) -> Dict[str, Any]:
    record["published"] = False
    record["updated_at"] = time.time()
    return record
