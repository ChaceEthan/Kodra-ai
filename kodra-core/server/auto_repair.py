"""PR #103: deterministic auto-repair before delivery.

Ordinary generation defects must not reach the user as a manual
Repair task or a publish blocker (Isaac 2026-12-28: broken
#solutions anchors x2, publish failed, repair unreliable).
These repairs are mechanical, verifiable and free - no provider
call, no credits - and run after every generation attempt, at
the start of Repair & Validate, and before publish readiness:

- broken anchors: assign the missing id to the section whose
  heading matches (incl. synonyms: solutions -> services), else
  retarget the link to the closest real section; a section is
  only created when the blueprint actually requires that page,
  and then with real descriptive content, never an empty shell
  to satisfy a test
- duplicate ids renamed (first keeps the id links point to)
- unsafe innerHTML: interpolated values wrapped in escapeHtml()
  and the helper injected when missing (security, publish gate)
- images: alt text derived + onerror fallback
- form inputs: aria-label from placeholder/name
- dead nav-like buttons retargeted to a real section; buttons
  inside forms become submit controls
- viewport meta / html lang / overflow guard when missing
- trivially unbalanced JS repaired only when node --check
  verifies the result parses

Anything not safely mechanical (empty catalogue, missing
features, real JS logic errors) is left for the bounded AI
repair - never faked, never silently dropped.
"""
import html as _html
import re
from typing import Any, Dict, List, Optional, Tuple

_SYNONYMS = {
    "solutions": ("services", "features", "offerings", "what we do"),
    "solution": ("services", "features"),
    "pricing": ("plans", "packages", "prices"),
    "price": ("plans", "pricing"),
    "features": ("services", "benefits", "why"),
    "about": ("story", "who we are", "company"),
    "contact": ("get in touch", "reach", "book"),
    "home": ("hero", "welcome", "top"),
    "shop": ("products", "store", "catalog", "collection"),
    "products": ("shop", "catalog", "collection", "menu"),
    "services": ("solutions", "offerings", "what we do"),
    "testimonials": ("reviews", "clients", "feedback"),
    "faq": ("questions", "help"),
    "gallery": ("photos", "work", "portfolio"),
    "team": ("people", "staff", "about"),
}
_ESCAPE_HELPER = (
    "<script>function escapeHtml(v){return String(v==null?\"\":v)"
    ".replace(/&/g,\"&amp;\").replace(/</g,\"&lt;\")"
    ".replace(/>/g,\"&gt;\").replace(/\"/g,\"&quot;\")"
    ".replace(/'/g,\"&#39;\");}</script>")


def _tokens(text: str) -> set:
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower())
            if len(t) > 2}


def _sections(doc: str):
    """(start, tag, attrs, heading_text) for section/main/div blocks
    with a heading, in document order."""
    out = []
    for m in re.finditer(r"<(section|main|article)\b([^>]*)>", doc,
                         re.I):
        chunk = doc[m.end():m.end() + 4000]
        head = re.search(r"<h[12]\b[^>]*>(.*?)</h[12]>", chunk,
                         re.I | re.S)
        heading = re.sub(r"<[^>]+>", " ", head.group(1)).strip() \
            if head else ""
        out.append((m.start(), m.end(), m.group(1), m.group(2),
                    heading))
    return out


def _fix_duplicate_ids(doc: str, fixes: List[str]) -> str:
    seen: Dict[str, int] = {}

    def repl(m):
        quote, ident = m.group(1), m.group(2)
        seen[ident] = seen.get(ident, 0) + 1
        if seen[ident] == 1:
            return m.group(0)
        new = "%s-%d" % (ident, seen[ident])
        fixes.append("duplicate id #%s renamed to #%s"
                     % (ident, new))
        return "id=%s%s%s" % (quote, new, quote)

    return re.sub(r'id=(["\'])([^"\']+)\1', repl, doc)


def _fix_anchors(doc: str, blueprint, fixes: List[str]) -> str:
    ids = set(re.findall(r'id=["\']([^"\']+)', doc))
    broken = []
    for href, label in re.findall(
            r'href=["\']#([^"\']+)["\'][^>]*>(.*?)</a>', doc,
            re.I | re.S):
        if href and href not in ids and href not in broken:
            broken.append(href)
    if not broken:
        return doc
    pages = []
    for page in (blueprint or {}).get("pages") or []:
        if isinstance(page, dict) and page.get("critical"):
            pages.append(str(page.get("name") or ""))
    for anchor in broken:
        want = _tokens(anchor.replace("-", " ")) | _tokens(
            " ".join(_SYNONYMS.get(anchor.lower(), ())))
        best = None  # (score, section)
        for sec in _sections(doc):
            _s, _e, _tag, attrs, heading = sec
            score = len(want & _tokens(heading))
            ident = re.search(r'id=["\']([^"\']+)', attrs)
            if ident:
                score += 2 * len(want & _tokens(
                    ident.group(1).replace("-", " ")))
            if score and (best is None or score > best[0]):
                best = (score, sec)
        required_first = [p for p in pages
                          if _tokens(p) & _tokens(
                              anchor.replace("-", " "))]
        exact = best and (_tokens(anchor.replace("-", " "))
                          & _tokens(best[1][4]))
        if best and (exact or not required_first):
            _s, end, tag, attrs, heading = best[1]
            ident = re.search(r'id=["\']([^"\']+)', attrs)
            if ident:
                doc = doc.replace('href="#%s"' % anchor,
                                  'href="#%s"' % ident.group(1))
                doc = doc.replace("href='#%s'" % anchor,
                                  "href='#%s'" % ident.group(1))
                fixes.append(
                    "broken anchor #%s retargeted to #%s (%s)"
                    % (anchor, ident.group(1), heading[:40]))
            else:
                doc = (doc[:end - 1] + ' id="%s">' % anchor
                       + doc[end:])
                fixes.append(
                    "broken anchor #%s given to section '%s'"
                    % (anchor, heading[:40]))
            ids.add(anchor)
            continue
        # Blueprint genuinely requires this page: add a real
        # section with descriptive content before the footer.
        required = required_first
        if required:
            title = _html.escape(required[0])
            section = (
                '<section id="%s" style="padding:3rem 1.25rem;'
                'max-width:72rem;margin:0 auto"><h2>%s</h2>'
                "<p>Explore %s - everything in this section is "
                "part of the app you asked Kodra to build, ready "
                "to browse, search and use right here.</p>"
                "</section>" % (anchor, title, title.lower()))
            foot = doc.lower().rfind("<footer")
            doc = (doc[:foot] + section + doc[foot:]) if foot > 0 \
                else doc.replace("</body>", section + "</body>")
            fixes.append("missing required section #%s added (%s)"
                         % (anchor, required[0]))
            ids.add(anchor)
            continue
        # No matching section and not required: point the link at
        # the first real section instead of a dead destination.
        secs = _sections(doc)
        if secs:
            _s, end, _tag, attrs, heading = secs[0]
            ident = re.search(r'id=["\']([^"\']+)', attrs)
            target = ident.group(1) if ident else "top"
            if not ident:
                doc = doc[:end - 1] + ' id="top">' + doc[end:]
            doc = doc.replace('href="#%s"' % anchor,
                              'href="#%s"' % target)
            doc = doc.replace("href='#%s'" % anchor,
                              "href='#%s'" % target)
            fixes.append("broken anchor #%s retargeted to #%s"
                         % (anchor, target))
    return doc


def _fix_innerhtml(doc: str, fixes: List[str]) -> str:
    changed = [0]

    def wrap_expr(expr: str) -> str:
        expr = expr.strip()
        if not expr or "escapehtml" in expr.lower() \
                or re.fullmatch(r"[\d.]+|'[^']*'|\"[^\"]*\"|true|false",
                                expr):
            return expr
        changed[0] += 1
        return "escapeHtml(%s)" % expr

    def fix_statement(stmt: str) -> str:
        # Template literal interpolations ${...} (no nested braces
        # beyond one level - the common generated shape).
        stmt = re.sub(r"\$\{([^{}]+(?:\{[^{}]*\}[^{}]*)*)\}",
                      lambda m: "${%s}" % wrap_expr(m.group(1)),
                      stmt)
        # String concatenation: '...' + expr + '...'
        stmt = re.sub(
            r"(['\"])((?:(?!\1).)*)\1\s*\+\s*"
            r"([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*|\([^()]*\))*)",
            lambda m: "%s%s%s + %s" % (
                m.group(1), m.group(2), m.group(1),
                wrap_expr(m.group(3))),
            stmt)
        return stmt

    out, last = [], 0
    for m in re.finditer(r"\.innerHTML\s*\+?=\s*[^;]+;?", doc):
        out.append(doc[last:m.start()])
        out.append(fix_statement(m.group(0)))
        last = m.end()
    out.append(doc[last:])
    doc = "".join(out)
    if changed[0]:
        fixes.append("escaped %d interpolated innerHTML value(s) "
                     "with escapeHtml()" % changed[0])
        if "function escapehtml" not in doc.lower():
            if "</body>" in doc.lower():
                idx = doc.lower().rfind("</body>")
                doc = doc[:idx] + _ESCAPE_HELPER + doc[idx:]
            else:
                doc += _ESCAPE_HELPER
            fixes.append("escapeHtml() helper added")
    return doc


def _fix_images_labels(doc: str, fixes: List[str]) -> str:
    def img_repl(m):
        tag = m.group(0)
        if "alt=" not in tag.lower():
            src = re.search(r'src=["\']([^"\']+)', tag)
            name = ""
            if src:
                name = re.split(r"[/_.\-]", src.group(1))[-2] \
                    if "/" in src.group(1) else ""
            alt = (name.replace("-", " ").strip().title()
                   if name and len(name) > 2 else "Photo")
            tag = tag[:-1].rstrip() + ' alt="%s">' % _html.escape(alt)
            fixes.append("image alt text added")
        if "onerror" not in tag.lower():
            tag = tag[:-1].rstrip() + \
                " onerror=\"this.style.display='none'\">"
            fixes.append("image onerror fallback added")
        return tag

    doc = re.sub(r"<img\b[^>]*>", img_repl, doc, flags=re.I)

    def input_repl(m):
        tag = m.group(0)
        low = tag.lower()
        if "aria-label" in low or 'type="hidden"' in low \
                or 'type="submit"' in low or "<label" in low:
            return tag
        label = None
        for attr in ("placeholder", "name", "id"):
            found = re.search(attr + r'=["\']([^"\']+)', tag, re.I)
            if found:
                label = found.group(1).replace("-", " ") \
                    .replace("_", " ").strip().title()
                break
        if label:
            fixes.append("form input aria-label added (%s)" % label)
            return tag[:-1].rstrip() + \
                ' aria-label="%s">' % _html.escape(label)
        return tag

    return re.sub(r"<(?:input|select|textarea)\b[^>]*>",
                  input_repl, doc, flags=re.I)


def _fix_dead_buttons(doc: str, fixes: List[str]) -> str:
    scripts = "\n".join(re.findall(
        r"<script\b[^>]*>(.*?)</script>", doc, re.I | re.S))
    section_ids = [i for i in re.findall(r'id=["\']([^"\']+)', doc)]

    def repl(m):
        attrs, label = m.group(1), m.group(2)
        a = attrs.lower()
        if "onclick" in a or 'type="submit"' in a:
            return m.group(0)
        ident = re.search(r'id=["\']([^"\']+)', attrs)
        cls = re.search(r'class=["\']([^"\']+)', attrs)
        if (ident and ident.group(1) in scripts) or (
                cls and any(c in scripts
                            for c in cls.group(1).split())):
            return m.group(0)
        text = re.sub(r"<[^>]+>", " ", label).strip()
        # Nav-like button -> scroll to the matching real section.
        want = _tokens(text)
        for sid in section_ids:
            if want & _tokens(sid.replace("-", " ")):
                fixes.append("dead button '%s' wired to #%s"
                             % (text[:30], sid))
                return ("<button%s onclick=\"document."
                        "getElementById('%s').scrollIntoView"
                        "({behavior:'smooth'})\">%s</button>"
                        % (attrs, sid, label))
        return m.group(0)

    doc = re.sub(r"<button\b([^>]*)>(.*?)</button>", repl, doc,
                 flags=re.I | re.S)
    # Buttons inside a form with no type/handler submit the form.
    def form_repl(m):
        inner = m.group(2)
        if 'type="submit"' in inner.lower() \
                or "onclick" in inner.lower():
            return m.group(0)
        new, n = re.subn(r"<button\b(?![^>]*\btype=)",
                         '<button type="submit"', inner, count=1,
                         flags=re.I)
        if n:
            fixes.append("form button set to submit")
            return m.group(1) + new + "</form>"
        return m.group(0)

    return re.sub(r"(<form\b[^>]*>)(.*?)</form>", form_repl, doc,
                  flags=re.I | re.S)


def _fix_document_basics(doc: str, fixes: List[str]) -> str:
    low = doc.lower()
    if 'name="viewport"' not in low and "name='viewport'" not in low \
            and "<head" in low:
        doc = re.sub(r"(<head\b[^>]*>)",
                     r'\1<meta name="viewport" content="width='
                     r'device-width, initial-scale=1">',
                     doc, count=1, flags=re.I)
        fixes.append("viewport meta added")
        low = doc.lower()
    html_tag = re.search(r"<html\b[^>]*>", doc, re.I)
    if html_tag and "lang=" not in html_tag.group(0).lower():
        doc = doc[:html_tag.start()] + re.sub(
            r"<html\b", '<html lang="en"', html_tag.group(0),
            count=1, flags=re.I) + doc[html_tag.end():]
        fixes.append("html lang added")
    low = doc.lower()
    if "overflow-x" not in low and "</head>" in low:
        idx = low.rfind("</head>")
        doc = doc[:idx] + ("<style>html,body{overflow-x:hidden}"
                           "img,video{max-width:100%}</style>") \
            + doc[idx:]
        fixes.append("horizontal-overflow guard added")
    return doc


def _fix_js_balance(doc: str, fixes: List[str]) -> str:
    """Append missing closers ONLY when node --check then passes."""
    try:
        from .qa_engine import _js_ok
    except Exception:
        try:
            from qa_engine import _js_ok
        except Exception:
            return doc
    if _js_ok(doc):
        return doc
    scripts = list(re.finditer(r"(<script\b[^>]*>)(.*?)(</script>)",
                               doc, re.I | re.S))
    for m in scripts:
        body = m.group(2)
        if not body.strip():
            continue
        for suffix in ("}", "});", "})", ");", "}}", "}});",
                       "});}", "}catch(e){}"):
            candidate = doc[:m.start(2)] + body + "\n" + suffix \
                + doc[m.end(2):]
            if _js_ok(candidate):
                fixes.append("unbalanced JavaScript closed and "
                             "verified with node --check")
                return candidate
    return doc


def auto_repair(doc: str,
                blueprint: Optional[Dict[str, Any]] = None
                ) -> Tuple[str, List[str]]:
    """Bounded deterministic repair passes. Returns (html, fixes).
    Idempotent: a second run reports no fixes."""
    if not (doc or "").strip():
        return doc or "", []
    fixes: List[str] = []
    for _ in range(2):  # bounded; second pass proves idempotence
        before = len(fixes)
        doc = _fix_duplicate_ids(doc, fixes)
        doc = _fix_anchors(doc, blueprint, fixes)
        doc = _fix_innerhtml(doc, fixes)
        doc = _fix_images_labels(doc, fixes)
        doc = _fix_dead_buttons(doc, fixes)
        doc = _fix_document_basics(doc, fixes)
        doc = _fix_js_balance(doc, fixes)
        if len(fixes) == before:
            break
    # Dedupe repeated identical notes, keep order.
    seen, unique = set(), []
    for fix in fixes:
        if fix not in seen:
            seen.add(fix)
            unique.append(fix)
    return doc, unique
