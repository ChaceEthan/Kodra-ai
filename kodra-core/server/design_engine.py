"""Kodra Phase 03: UI/UX Design System & Visual Intelligence.

Honest scope: deterministic style/token selection + page discovery +
component/responsive prompt spec + static visual QA checks. No
browser screenshot analysis, no image generation, no visual editor.
"""
import re
from typing import Dict, List, Optional

# style id -> tokens. Colors are light-theme base; dark variants for
# styles that are dark-first. Typography = system font stacks only
# (generated sites cannot load external fonts under the CSP).
STYLES: Dict[str, Dict] = {
    "minimalist": dict(label="Modern minimalist", primary="#111827",
        accent="#2563eb", bg="#ffffff", surface="#f9fafb", text="#111827",
        muted="#6b7280", radius="10px", shadow="0 1px 3px rgba(0,0,0,.08)",
        font="'Inter',system-ui,-apple-system,'Segoe UI',sans-serif",
        heading_weight="650", spacing="8/16/24/40", dark=False,
        keywords=("minimalist", "minimal", "clean simple", "simple clean")),
    "corporate": dict(label="Corporate enterprise", primary="#0b3b6e",
        accent="#0ea5e9", bg="#ffffff", surface="#eef4fb", text="#10233b",
        muted="#5b718c", radius="8px", shadow="0 4px 14px rgba(11,59,110,.12)",
        font="'Segoe UI',system-ui,Roboto,Helvetica,Arial,sans-serif",
        heading_weight="700", spacing="8/16/24/32", dark=False,
        keywords=("corporate", "enterprise", "company", "business",
                  "consulting", "agency", "professional services")),
    "luxury": dict(label="Premium luxury", primary="#c9a227",
        accent="#e7c65a", bg="#0c0a08", surface="#171310", text="#f5efe2",
        muted="#b8ab90", radius="4px", shadow="0 10px 30px rgba(0,0,0,.45)",
        font="Georgia,'Times New Roman',serif",
        heading_weight="600", spacing="12/24/40/64", dark=True,
        keywords=("luxury", "premium", "elegant", "gold", "hotel",
                  "boutique", "high-end", "exclusive")),
    "saas": dict(label="Modern SaaS", primary="#6d28d9", accent="#06b6d4",
        bg="#ffffff", surface="#f5f3ff", text="#17122b", muted="#655d7d",
        radius="16px", shadow="0 8px 24px rgba(109,40,217,.14)",
        font="'Inter',system-ui,-apple-system,'Segoe UI',sans-serif",
        heading_weight="750", spacing="8/16/24/32", dark=False,
        keywords=("saas", "software", "startup", "landing page",
                  "dashboard", "analytics", "platform")),
    "editorial": dict(label="Clean editorial", primary="#b91c1c",
        accent="#111827", bg="#fdfcf9", surface="#f4f1ea", text="#1c1917",
        muted="#78716c", radius="2px", shadow="none",
        font="Georgia,'Times New Roman',serif",
        heading_weight="700", spacing="8/16/32/48", dark=False,
        keywords=("editorial", "news", "magazine", "blog", "amakuru",
                  "articles", "journal")),
    "portfolio": dict(label="Creative portfolio", primary="#f43f5e",
        accent="#8b5cf6", bg="#0f0f14", surface="#1a1a22", text="#f8fafc",
        muted="#a1a1b5", radius="18px", shadow="0 12px 32px rgba(0,0,0,.4)",
        font="'Inter',system-ui,-apple-system,'Segoe UI',sans-serif",
        heading_weight="800", spacing="8/16/24/40", dark=True,
        keywords=("portfolio", "freelancer", "designer", "photographer",
                  "artist", "resume", "cv")),
    "ecommerce": dict(label="E-commerce", primary="#ea580c",
        accent="#0f766e", bg="#ffffff", surface="#fff7ed", text="#1f2937",
        muted="#6b7280", radius="14px", shadow="0 4px 16px rgba(0,0,0,.10)",
        font="'Inter',system-ui,-apple-system,'Segoe UI',sans-serif",
        heading_weight="750", spacing="8/12/16/24", dark=False,
        keywords=("shop", "store", "e-commerce", "ecommerce", "buy",
                  "products", "electronics", "fashion", "iduka")),
    "education": dict(label="Educational", primary="#4338ca",
        accent="#f59e0b", bg="#ffffff", surface="#eef2ff", text="#1e1b4b",
        muted="#5b5f8a", radius="14px", shadow="0 4px 14px rgba(67,56,202,.12)",
        font="'Segoe UI',system-ui,Roboto,Helvetica,Arial,sans-serif",
        heading_weight="700", spacing="8/16/24/32", dark=False,
        keywords=("school", "academy", "university", "college",
                  "education", "students", "ishuri", "learning")),
    "healthcare": dict(label="Healthcare", primary="#0284c7",
        accent="#14b8a6", bg="#ffffff", surface="#ecfeff", text="#0c2d3d",
        muted="#52707f", radius="14px", shadow="0 4px 14px rgba(2,132,199,.12)",
        font="'Segoe UI',system-ui,Roboto,Helvetica,Arial,sans-serif",
        heading_weight="700", spacing="8/16/24/32", dark=False,
        keywords=("hospital", "clinic", "patient", "doctor", "medical",
                  "health", "pharmacy")),
    "fintech": dict(label="Financial technology", primary="#059669",
        accent="#0ea5e9", bg="#07130f", surface="#0d2019", text="#ecfdf5",
        muted="#8fb8a8", radius="14px", shadow="0 8px 24px rgba(0,0,0,.35)",
        font="'Inter',system-ui,-apple-system,'Segoe UI',sans-serif",
        heading_weight="750", spacing="8/16/24/32", dark=True,
        keywords=("finance", "bank", "wallet", "payments app", "fintech",
                  "accounting", "budget", "money", "invoice")),
    "government": dict(label="Government & institutional", primary="#14532d",
        accent="#ca8a04", bg="#ffffff", surface="#f0fdf4", text="#14231a",
        muted="#55665c", radius="6px", shadow="0 2px 8px rgba(0,0,0,.08)",
        font="'Segoe UI',system-ui,Roboto,Helvetica,Arial,sans-serif",
        heading_weight="700", spacing="8/16/24/32", dark=False,
        keywords=("government", "ministry of", "municipal", "public "
                  "service", "institution", "ngo", "nonprofit")),
    "church": dict(label="Church & nonprofit", primary="#7c2d12",
        accent="#d97706", bg="#fffbf5", surface="#fef3c7", text="#2b1a10",
        muted="#7a5c48", radius="16px", shadow="0 6px 20px rgba(124,45,18,.12)",
        font="Georgia,'Times New Roman',serif",
        heading_weight="700", spacing="8/16/24/40", dark=False,
        keywords=("church", "itorero", "ministry", "sermon", "pastor",
                  "worship", "charity")),
    "mobile-first": dict(label="Mobile-first app", primary="#0891b2",
        accent="#f97316", bg="#f8fafc", surface="#ffffff", text="#0f172a",
        muted="#64748b", radius="20px", shadow="0 6px 20px rgba(15,23,42,.10)",
        font="'Inter',system-ui,-apple-system,'Segoe UI',sans-serif",
        heading_weight="750", spacing="8/12/16/24", dark=False,
        keywords=("mobile app", "mobile-first", "phone app", "portal",
                  "customer portal", "booking", "restaurant", "food")),
}

# Explicit user override words win over industry selection.
_OVERRIDES = [
    ("luxury", ("luxury", "premium luxury", "elegant gold")),
    ("minimalist", ("minimalist", "minimal design", "very simple design")),
    ("corporate", ("corporate design", "enterprise design")),
    ("saas", ("saas design", "modern saas")),
    ("editorial", ("editorial design", "magazine style")),
    ("portfolio", ("creative design", "portfolio style")),
    ("mobile-first", ("mobile-first", "mobile first")),
]
# "Design style: X" sent by the gallery style picker.
_STYLE_TAG = re.compile(r"design style:\s*([a-z][a-z\- ]{2,30})", re.I)

PAGE_PLANS: Dict[str, List[str]] = {
    "school_mgmt": ["Login", "Dashboard", "Students", "Staff/Teachers",
        "Classes", "Attendance", "Examinations", "Finance/Fees",
        "Reports", "Settings"],
    "church_mgmt": ["Login", "Dashboard", "Members", "Groups/Ministries",
        "Events", "Offerings/Tithes", "Attendance", "Reports", "Settings"],
    "hospital": ["Login", "Dashboard", "Patients", "Appointments",
        "Doctors", "Departments", "Billing", "Reports", "Settings"],
    "crm": ["Login", "Dashboard", "Leads", "Deals Pipeline", "Customers",
        "Tasks", "Reports", "Settings"],
    "finance": ["Login", "Dashboard", "Transactions", "Budgets",
        "Invoices", "Reports", "Settings"],
    "inventory": ["Login", "Dashboard", "Products", "Suppliers",
        "Stock Movements", "Low-stock Alerts", "Reports", "Settings"],
    "dashboard": ["Login", "Dashboard", "Analytics", "Data Table",
        "Activity", "Settings/Profile"],
    "ecommerce": ["Home", "Shop/Catalog", "Product Detail", "Cart",
        "Checkout", "Orders", "Wishlist", "Contact"],
    "streaming": ["Home", "Catalog", "Title Detail/Watch", "My List"],
    "restaurant": ["Home", "Menu", "Order Cart", "Reservation",
        "About", "Reviews", "Contact/Hours"],
    "booking": ["Home", "Rooms/Listings", "Detail", "Booking",
        "My Bookings", "Reviews", "FAQ"],
    "saas": ["Home", "Features", "Pricing", "FAQ",
        "Dashboard preview"],
    "business": ["Home", "Services", "About/Team", "Projects",
        "Testimonials", "Pricing", "FAQ", "Contact"],
    "church": ["Home", "About", "Ministries", "Sermons", "Events",
        "Give", "Prayer Request", "Contact"],
    "school": ["Home", "About", "Programs", "Admissions", "News/Events",
        "Gallery", "FAQ", "Contact"],
    "blog": ["Home", "Articles", "Article Reader", "Categories",
        "Trending", "Newsletter/Subscribe"],
    "portfolio": ["Home", "About", "Skills", "Projects", "Services",
        "Testimonials", "Contact"],
    "general": ["Home", "Features/Services", "Gallery/Items",
        "Testimonials", "Contact/Booking"],
}

COMPONENT_SPEC = (
    "COMPONENT LIBRARY (use what fits, every control functional): "
    "sticky nav + mobile menu button, sidebar for apps, hero, cards, "
    "primary/secondary buttons, forms with inline validation, inputs/"
    "selects, data tables (search+sort, horizontal scroll wrapper), "
    "inline SVG charts, tabs, accordion, modal, cart/side drawer, "
    "toast notifications, pagination or load-more for long lists, "
    "breadcrumbs in apps, pricing cards, testimonials, product cards, "
    "auth view ONLY when the AUTH DECISION includes it, profile/settings view, loading skeleton state, empty "
    "state, error state. No decorative dead controls.")

RESPONSIVE_SPEC = (
    "RESPONSIVE 320-1920px: test mentally at 320/375/768/1024/1440/"
    "1920. No horizontal overflow ever (overflow-x:hidden, max-width:"
    "100% images, minmax grids, clamp() type). Tables inside "
    "overflow-x:auto wrappers. Nav collapses/wraps on phones, touch "
    "targets >=44px, modals/drawers fit 320px, charts scale via "
    "viewBox/width:100%, container max-width 1200px centered.")

_HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_NAME = re.compile(
    r"(?:called|named|name is|izina(?: rya| ni)?)\s+"
    r"([A-Z][A-Za-z0-9&' ]{1,40}?)(?:[.,;]| selling| with| that|$)")


def extract_branding(prompt: str) -> Dict[str, Optional[str]]:
    """Brand name + explicit hex colors from the prompt, if given."""
    text = prompt or ""
    name = None
    m = _NAME.search(text)
    if m:
        name = m.group(1).strip()
    colors = _HEX.findall(text)
    return {"name": name,
            "primary": colors[0].lower() if colors else None,
            "accent": colors[1].lower() if len(colors) > 1 else None}


def select_style(prompt: str, template: str = "") -> Dict:
    """Intelligent style selection: picker tag > explicit override >
    industry keywords > template default. Dark/light words adjust."""
    low = " " + (prompt or "").lower() + " "
    style_id = None
    reason = "industry"
    tag = _STYLE_TAG.search(prompt or "")
    if tag:
        wanted = tag.group(1).strip().lower().replace(" ", "-")
        for sid, s in STYLES.items():
            if wanted in (sid, s["label"].lower().replace(" ", "-")) \
                    or wanted in sid:
                style_id, reason = sid, "user picker"
                break
    if not style_id:
        for sid, words in _OVERRIDES:
            if any(w in low for w in words):
                style_id, reason = sid, "user override"
                break
    if not style_id:
        scores = {sid: sum(1 for w in s["keywords"] if w in low)
                  for sid, s in STYLES.items()}
        best = max(scores, key=lambda k: scores[k])
        if scores[best]:
            style_id = best
    if not style_id:
        style_id = {"school_mgmt": "education", "school": "education",
                    "church_mgmt": "church", "church": "church",
                    "hospital": "healthcare", "finance": "fintech",
                    "ecommerce": "ecommerce", "saas": "saas",
                    "dashboard": "saas", "blog": "editorial",
                    "portfolio": "portfolio", "business": "corporate",
                    "booking": "luxury", "restaurant": "mobile-first",
                    "streaming": "portfolio"}.get(template, "minimalist")
        reason = "template default"
    style = dict(STYLES[style_id])
    style["id"] = style_id
    style["reason"] = reason
    if re.search(r"\bdark (mode|theme|design)\b", low) and not style["dark"]:
        style.update(bg="#0f1115", surface="#1a1d24", text="#f3f4f6",
                     muted="#9ca3af", dark=True)
        style["reason"] += " + dark"
    if re.search(r"\blight (mode|theme|design)\b", low) and style["dark"]:
        style.update(bg="#ffffff", surface="#f6f7f9", text="#14181f",
                     muted="#5f6b7a", dark=False)
        style["reason"] += " + light"
    brand = extract_branding(prompt)
    if brand["primary"]:
        style["primary"] = brand["primary"]
    if brand["accent"]:
        style["accent"] = brand["accent"]
    style["brand"] = brand
    return style


def design_prompt_block(prompt: str, template: str = "") -> str:
    style = select_style(prompt, template)
    pages = PAGE_PLANS.get(template, PAGE_PLANS["general"])
    try:  # PR #89: only pages justified by the prompt
        from .orchestrator import prune_pages
    except Exception:
        try:
            from orchestrator import prune_pages
        except Exception:
            prune_pages = None
    if prune_pages:
        pages = prune_pages(list(pages), prompt, template)
    brand = style["brand"]
    lines = [
        "\n\nDESIGN INTELLIGENCE (Phase 03, follow exactly):",
        "Style: %s (%s, selected by %s) - distinct identity, do not "
        "reuse a generic look." % (style["label"], style["id"],
                                   style["reason"]),
        "Design tokens as CSS variables on :root: --primary:%s; "
        "--accent:%s; --bg:%s; --surface:%s; --text:%s; --muted:%s; "
        "--radius:%s; --shadow:%s; font-family:%s; heading weight %s; "
        "spacing scale %spx. %s theme. Use the variables everywhere "
        "so branding is consistent on every view." % (
            style["primary"], style["accent"], style["bg"],
            style["surface"], style["text"], style["muted"],
            style["radius"], style["shadow"], style["font"],
            style["heading_weight"], style["spacing"],
            "Dark" if style["dark"] else "Light"),
        "PAGE PLAN (discovered pages, all connected by nav as SPA "
        "views/sections, none missing): " + " > ".join(pages) + ".",
        COMPONENT_SPEC,
        RESPONSIVE_SPEC,
        "Accessibility: alt text on images, aria-labels on icon "
        "buttons, labels on inputs, focus-visible outlines, text "
        "contrast at least 4.5:1, body font >=15px.",
    ]
    if brand["name"]:
        lines.append("Brand name: %s (logo text, title, footer)."
                     % brand["name"])
    if brand["primary"]:
        lines.append("User brand color %s is --primary; derive "
                     "gradients/hover from it." % brand["primary"])
    return "\n".join(lines)


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    vals = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        vals.append(c / 12.92 if c <= 0.03928
                    else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def contrast_ratio(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def visual_qa(doc: str) -> List[str]:
    """Static visual QA (no browser): issues that trigger the
    self-repair retry. Honest checks only - no fabricated scores."""
    issues: List[str] = []
    low = doc.lower()
    if 'name="viewport"' not in low and "name='viewport'" not in low:
        issues.append("visual QA: missing viewport meta (mobile "
                      "layout will break)")
    if "overflow-x" not in low:
        issues.append("visual QA: no overflow-x guard (horizontal "
                      "scroll risk on phones)")
    imgs = re.findall(r"<img\b[^>]*>", doc, re.I)
    no_alt = [i for i in imgs if "alt=" not in i.lower()]
    no_fallback = [i for i in imgs if "onerror" not in i.lower()]
    if no_alt:
        issues.append("visual QA: %d image(s) missing alt text"
                      % len(no_alt))
    if no_fallback:
        issues.append("visual QA: %d image(s) missing onerror "
                      "fallback (broken-image icon risk)"
                      % len(no_fallback))
    tiny = [int(n) for n in re.findall(r"font-size:\s*(\d+)px", low)
            if int(n) < 11]
    if tiny:
        issues.append("visual QA: unreadable font-size %dpx (<11px)"
                      % min(tiny))
    fixed = [int(n) for n in re.findall(
        r"(?<![-\w])width:\s*(\d{3,})px", low) if int(n) > 480]
    if fixed and "max-width" not in low:
        issues.append("visual QA: fixed width %dpx with no max-width "
                      "(overflow at 320-375px)" % max(fixed))
    # Body text/background contrast when both are plain hex in CSS.
    body = re.search(r"body\s*\{([^}]*)\}", low)
    if body:
        rules = body.group(1)
        color = re.search(r"(?<![-\w])color:\s*(#[0-9a-f]{3,6})", rules)
        bg = re.search(r"background(?:-color)?:\s*(#[0-9a-f]{3,6})", rules)
        if color and bg:
            ratio = contrast_ratio(color.group(1), bg.group(1))
            if ratio < 3.0:
                issues.append(
                    "visual QA: body text contrast %.1f:1 is too low "
                    "(need >=4.5:1)" % ratio)
    return issues


def design_catalog() -> Dict:
    return {"styles": [
        {"id": sid, "label": s["label"], "primary": s["primary"],
         "accent": s["accent"], "bg": s["bg"], "surface": s["surface"],
         "text": s["text"], "radius": s["radius"], "font": s["font"],
         "dark": s["dark"]}
        for sid, s in STYLES.items()],
        "page_plans": {k: v for k, v in PAGE_PLANS.items()}}
