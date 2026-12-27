"""Kodra Build mode v2: describe a website/app, get one HTML file.

The model returns a complete single-file HTML/CSS/JS document. The
frontend previews it in a sandboxed iframe (allow-scripts only, no
same-origin), so generated code can never touch the Kodra session.
Projects save per account through server/storage.py (Postgres in
production, JSON file locally).
"""
import html as _html
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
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
  realistic sample data (8-12 items for catalogs/movies/products).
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

STATIC CONTENT FIRST (critical):
- Render the sample data in static HTML too: hero, cards/items,
  articles, prices and headings must be real HTML in the document,
  NOT created only by JavaScript. If JS fails, the page must still
  show the full content. JS then enhances (search/filter/modal/
  auth) and may re-render from the same data.
- Never ship an empty <main> or a page that is only header +
  search + footer. Every section the user asked for appears in
  the static HTML with its sample items visible.

RULES:
- Forms: onsubmit preventDefault, never navigate/submit anywhere.
- COMPACT FIRST: target 14000-18000 characters total, hard max
  18000. Concise grouped CSS, short JS, no repetition, no long
  comments. A complete lean site that finishes beats a big one
  that truncates. No secrets/API keys/tracking.
- Accessible labels, aria-labels on icon buttons, focus states.
"""


COMPACT_SUFFIX = """
COMPACT RETRY: the previous attempt did not finish. Build the SAME
site but much leaner: 10000-12000 characters total, 8 sample items,
very short grouped CSS, minimal JS, only the features the user
explicitly asked for (keep login/logout if asked). It MUST end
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


def _visible_text(fragment: str) -> str:
    """Text a visitor sees without JS: drop script/style/comments,
    strip tags, unescape, collapse whitespace."""
    text = re.sub(r"<!--.*?-->", " ", fragment, flags=re.S)
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text,
                  flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", _html.unescape(text)).strip()


def _main_visible_text(doc: str) -> str:
    """Visible text outside header/footer/nav - the page body.
    Isaac's broken Zira Movies was header + search + footer only."""
    body = doc
    match = re.search(r"<body\b[^>]*>(.*)</body>", doc, re.I | re.S)
    if match:
        body = match.group(1)
    main = re.search(r"<main\b[^>]*>(.*?)</main>", body, re.I | re.S)
    if main:
        return _visible_text(main.group(1))
    stripped = re.sub(r"<(header|footer|nav)\b.*?</\1>", " ", body,
                      flags=re.I | re.S)
    return _visible_text(stripped)


def _js_syntax_ok(doc: str) -> bool:
    """Syntax-check inline scripts with node --check when node is
    available (it is in the Docker image); otherwise fall back to a
    bracket-balance scan. A JS syntax error = blank JS-rendered
    page, which is exactly the failure this gate exists to catch."""
    scripts = [s for attrs, s in re.findall(
        r"<script\b([^>]*)>(.*?)</script>", doc, re.I | re.S)
        if "src=" not in attrs.lower() and s.strip()]
    if not scripts:
        return True
    node = shutil.which("node")
    if node:
        for script in scripts:
            path = None
            try:
                with tempfile.NamedTemporaryFile(
                        "w", suffix=".js", delete=False,
                        encoding="utf-8") as fh:
                    fh.write(script)
                    path = fh.name
                proc = subprocess.run(
                    [node, "--check", path], capture_output=True,
                    timeout=5)
                if proc.returncode != 0:
                    return False
            except Exception:
                return True  # checker unavailable: don't block builds
            finally:
                if path:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass
        return True
    joined = "\n".join(scripts)
    joined = re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\""
                    r"|`(?:\\.|[^`\\])*`", "''", joined)
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: List[str] = []
    for ch in joined:
        if ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack


_CATALOG_RE = re.compile(
    r"movie|film|stream|shop|store|product|catalog|blog|news|"
    r"restaurant|menu|gallery|portfolio|listing|hotel|recipe", re.I)


def validate_build_html(doc: str, prompt: str = "") -> List[str]:
    """Quality gate: [] means usable. Catches the empty-body /
    JS-broken / feature-missing documents that used to be saved
    and published as success (Isaac 2026-12-27 Zira Movies)."""
    problems: List[str] = []
    low = doc.lower()
    visible = _visible_text(doc)
    main_text = _main_visible_text(doc)
    if len(main_text) < 150:
        problems.append(
            "empty main content (%d visible chars outside "
            "header/footer)" % len(main_text))
    if len(visible) < 300:
        problems.append("too little visible content (%d chars)"
                        % len(visible))
    if not _js_syntax_ok(doc):
        problems.append("inline JavaScript has a syntax error")
    # Rich content: a missing minor signal (one auth label, search,
    # video tag, a couple of cards) must not reject an otherwise
    # complete site - that turned good builds into "busy" for Isaac.
    # Hard failures above (empty body, broken JS) still reject.
    rich = len(main_text) >= 600 and len(visible) >= 1000
    minor: List[str] = []
    p = (prompt or "").lower()
    if re.search(r"log ?in|sign ?up|register|account", p):
        if not re.search(r"log ?in|sign ?in|kwinjira", low):
            minor.append("login requested but missing")
        if not re.search(r"sign ?up|register|create account", low):
            minor.append("sign up requested but missing")
        if not re.search(r"log ?out|sign ?out", low):
            minor.append("log out requested but missing")
    if _CATALOG_RE.search(p):
        items = len(re.findall(
            r"<article\b|<li\b|class=\"[^\"]*"
            r"(?:card|item|movie|product|post|dish)", low))
        images = low.count("<img")
        headings = len(re.findall(r"<h[234]\b", low))
        if max(items, images, headings) < 6:
            minor.append(
                "catalog requested but only %d static items "
                "(need 6+ cards/items in HTML, not JS-only)"
                % max(items, images, headings))
    if "search" in p and "search" not in low:
        minor.append("search requested but missing")
    if re.search(r"watch|video|stream|trailer", p) \
            and "<video" not in low:
        minor.append("video/watch requested but no <video>")
    if re.search(r"contact form|booking form|form\b", p) \
            and "<form" not in low:
        minor.append("form requested but missing")
    if minor:
        if rich and not problems:
            log.warning(
                "kodra build quality minor signals ignored "
                "(rich content main=%d visible=%d): %s",
                len(main_text), len(visible), "; ".join(minor))
        else:
            problems.extend(minor)
    if problems:
        log.warning("kodra build quality gate rejected: %s",
                    "; ".join(problems))
    return problems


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
    quality_note = ""
    saw_busy_failure = False
    for attempt in range(2):
        system = SYSTEM_PROMPT if attempt == 0 else (
            SYSTEM_PROMPT + COMPACT_SUFFIX + quality_note)
        try:
            text = provider.complete(
                system, build_messages(prompt, current_html))
        except Exception as e:  # ProviderError + surprises; chain tried all
            last_reason = "%s: %s" % (type(e).__name__, str(e)[:200])
            log.warning("kodra build attempt=%d failed reason=%s",
                        attempt + 1, last_reason)
            continue
        doc = extract_html(text)
        if doc is None:
            last_reason = "no usable html (%d chars)" % len(text or "")
            log.warning("kodra build attempt=%d incomplete reason=%s",
                        attempt + 1, last_reason)
            continue
        problems = validate_build_html(doc, prompt)
        if not problems and _is_complete(text):
            if attempt:
                log.warning("kodra build recovered on compact retry")
            return {"title": title_from_html(doc), "html": doc}
        if not problems and len(_main_visible_text(doc)) >= 600:
            # Truncated after rich static content and valid JS:
            # accept the salvage now instead of spending a second
            # provider call (and ~a minute) chasing </html>.
            log.warning(
                "kodra build accepting rich salvaged document "
                "(%d chars)", len(doc))
            return {"title": title_from_html(doc), "html": doc}
        if problems:
            # Broken/empty document: never save/publish it as
            # success. Retry compact with the problems named.
            saw_busy_failure = True
            last_reason = "quality gate: " + "; ".join(problems)
            quality_note = (
                "\nQUALITY FIX: the previous attempt was rejected: "
                + "; ".join(problems)
                + ". Render all sample items as static HTML, keep "
                "the JavaScript valid, and include every requested "
                "feature visibly in the page body.")
        else:
            # Truncated but passes the gate: keep as salvage while
            # the compact retry tries for a complete document.
            salvage = doc
            last_reason = "truncated document salvaged (%d chars)" % len(doc)
        log.warning("kodra build attempt=%d incomplete reason=%s",
                    attempt + 1, last_reason)
    if salvage is not None:
        log.warning("kodra build returning salvaged document")
        return {"title": title_from_html(salvage), "html": salvage}
    log.warning("kodra build failed after retry reason=%s", last_reason)
    busy = saw_busy_failure or any(k in last_reason.lower() for k in (
        "timeout", "timed out", "429", "503", "quota", "busy",
        "truncated", "empty", "unavailable", "overloaded", "error",
        "quality gate"))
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
