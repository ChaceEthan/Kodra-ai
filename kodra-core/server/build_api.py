"""Kodra Build mode v1: describe a website/app, get one HTML file.

The model returns a complete single-file HTML/CSS/JS document. The
frontend previews it in a sandboxed iframe (allow-scripts only, no
same-origin), so generated code can never touch the Kodra session.
Projects save per account through server/storage.py (Postgres in
production, JSON file locally).
"""
import html as _html
import re
import secrets
import time
import uuid
from typing import Any, Dict, List, Optional

MAX_HTML_CHARS = 200_000
MAX_PROJECTS_PER_USER = 50

SYSTEM_PROMPT = """BUILD MODE. You are Kodra, an AI product builder.
Reply with ONLY one complete HTML document - no markdown fences, no
explanation before or after. Start with <!DOCTYPE html> and end with
</html>.

Rules:
- One self-contained file: inline <style> and <script>, no external
  files, fonts, images, CDNs or API calls. Use CSS gradients, shapes
  and inline SVG for visuals.
- Polished, modern, responsive (mobile first), accessible labels.
- Real working interactivity in vanilla JS (search, filter, tabs,
  forms with validation, local state) - not placeholder buttons.
- Rich realistic content, never lorem ipsum. Invent a good name when
  the user asks you to choose one.
- Language: write the site AND its content in the user's language.
  If the user writes Kinyarwanda, the whole site is in Kinyarwanda.
- Keep the document under 25000 characters so it fits one reply.
- Never include secrets, API keys, or tracking scripts.
- For a news/blog site: hero, category filter, search box, article
  cards with dates, a fixtures/results or highlights section, and a
  newsletter form that validates and confirms in-page.
"""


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


def extract_html(text: str) -> Optional[str]:
    """Pull the HTML document out of a model reply, else None."""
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
    if "<body" not in doc.lower():
        return None
    if len(doc) > MAX_HTML_CHARS:
        return None
    if not doc.lower().startswith("<!doctype"):
        doc = "<!DOCTYPE html>\n" + doc
    return doc


def title_from_html(doc: str, fallback: str = "My Kodra project") -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", doc, re.I | re.S)
    if match:
        title = _html.unescape(re.sub(r"\s+", " ", match.group(1))).strip()
        if title:
            return title[:120]
    return fallback


def generate_build(provider, prompt: str,
                   current_html: Optional[str] = None) -> Dict[str, str]:
    """One provider completion -> {title, html}. Raises ValueError
    with a friendly message when no usable document comes back."""
    text = provider.complete(SYSTEM_PROMPT,
                             build_messages(prompt, current_html))
    doc = extract_html(text)
    if doc is None:
        raise ValueError(
            "Kodra couldn't build that this time. Try describing it "
            "again, a bit more specifically.")
    return {"title": title_from_html(doc), "html": doc}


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
# cannot call out to the network or submit forms anywhere.
PUBLIC_SITE_CSP = (
    "sandbox allow-scripts; default-src 'none'; "
    "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "img-src data: blob:; media-src data: blob:; "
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
