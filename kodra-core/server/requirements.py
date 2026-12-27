"""Structured requirements analysis for Kodra Build (PR #90).

Root cause of the SkillNova misclassification: every classifier in
the pipeline (build_api._TYPE_KEYWORDS, orchestrator.detect_type,
template_engine.KEYWORDS, design style keywords, knowledge industry
packs) scored FLAT keyword presence over the whole prompt. A prompt
for "SkillNova Digital, a digital services marketplace ... selling
website development, school management software and church
management software" contains the exact phrases "school management"
and "church management" (2 points each, plus students/teachers/
members/fees in a long spec), so school_mgmt outscored ecommerce
even though school/church software is only a CATALOG CATEGORY the
marketplace sells - not the application being built.

Fix: primary-objective detection runs BEFORE keyword scoring.
Selling/marketplace/store/platform-selling phrasing makes the
project a marketplace (ecommerce) and demotes industry keywords
found inside selling/catalog clauses to incidental categories.
The structured spec below is stored in the blueprint/plan and fed
to the generation prompt, so classification, pages, roles and
features all derive from the same requirements - not from
whichever keyword happened to score highest.

Honest scope: deterministic structured analysis (objective
patterns + clause analysis + feature extraction), not an LLM
semantic parser. It is regression-tested on the A-F prompt set.
"""
import re
from typing import Any, Dict, List

MAX_PROMPT_CHARS = 12000

# --- primary objective patterns (ordered, first match wins) -------
_MARKETPLACE = re.compile(
    r"\bmarketplace\b"
    r"|\bdigital (services|products|goods) (platform|store|shop)\b"
    r"|\b(platform|website|app) (for |where [^.]{0,60})?"
    r"(selling|sell|buying and selling)\b"
    r"|\b(sell|selling|sells) [^.]{0,80}\b(software|services|"
    r"digital products|templates|courses)\b"
    r"|\bservices (marketplace|platform|catalog|directory)\b", re.I)

# Clauses that list what is SOLD/OFFERED: industry words inside them
# describe catalog items, not the app being built.
_INCIDENTAL_CLAUSE = re.compile(
    r"\b(selling|sell|sells|offering|offers|services include|"
    r"products include|catalog(?:ue)? includes?|categories include|"
    r"such as|including|e\.g\.?)\b[^.;\n]*", re.I)

_INDUSTRY_WORDS = {
    "education": r"school|student|teacher|academy|university",
    "church": r"church|sermon|ministry|pastor|tithe",
    "healthcare": r"hospital|clinic|patient|doctor",
    "hospitality": r"hotel|restaurant|booking",
    "retail": r"shop|store|products|electronics|fashion",
}

# Management types are inherent-auth; they must be the OBJECT being
# built, not an item in a catalog.
_MANAGEMENT = [
    ("school_mgmt", re.compile(
        r"school management (system|app|software|platform)|"
        r"student management (system|app)|manage (a |the )?school|"
        r"school system (for|with|to manage)", re.I)),
    ("church_mgmt", re.compile(
        r"church management (system|app|software|platform)|"
        r"manage (a |the )?church|church system (for|with|to manage)",
        re.I)),
    ("hospital", re.compile(
        r"hospital management|clinic management|patient management|"
        r"hospital (system|app)|clinic (system|app)", re.I)),
    ("crm", re.compile(r"\bcrm\b|customer relationship", re.I)),
    ("inventory", re.compile(
        r"inventory (management|system|app)|stock management", re.I)),
    ("finance", re.compile(
        r"finance (app|management|manager)|accounting (app|system)|"
        r"budget app|invoicing (app|system)", re.I)),
]

_PRIMARY = [
    ("portfolio", re.compile(
        r"portfolio (website|site|page)?|personal website|"
        r"developer portfolio|resume (website|site)", re.I)),
    ("restaurant", re.compile(
        r"restaurant (website|site|app)|cafe (website|site)|"
        r"food (ordering|delivery) (app|website)", re.I)),
    ("streaming", re.compile(
        r"(movie|film|video) streaming|streaming (website|platform|app)",
        re.I)),
    ("booking", re.compile(
        r"hotel (booking|website)|booking (website|platform|app)|"
        r"reservation (system|website|app)", re.I)),
    ("blog", re.compile(
        r"(news|blog) (website|site|platform)|blog for|news blog",
        re.I)),
    ("saas", re.compile(
        r"saas (landing|website|platform|app)|landing page for (a|my|our)",
        re.I)),
    ("ecommerce", re.compile(
        r"e-?commerce|online (shop|store)|shop (website|selling)|"
        r"store (website|selling)", re.I)),
    ("dashboard", re.compile(
        r"admin (dashboard|panel)|analytics dashboard|dashboard app",
        re.I)),
    ("church", re.compile(r"church (website|site)\b", re.I)),
    ("school", re.compile(r"school (website|site)\b", re.I)),
    ("business", re.compile(
        r"(business|company|agency|corporate) (website|site)", re.I)),
]

_FEATURE_PATTERNS = [
    ("search", r"\bsearch\b"), ("filters", r"\bfilter"),
    ("cart", r"\bcart\b"), ("checkout", r"\bcheckout\b"),
    ("orders", r"\border (management|tracking|history|system)|\borders\b"),
    ("payments", r"\bpayment|pay online|checkout|billing|invoice"),
    ("booking", r"\bbook(ing)?\b|reservation|appointment"),
    ("catalog", r"\bcatalog|service (list|listing|catalog)|product (list|grid|catalog)|listings?\b"),
    ("detail_pages", r"detail (page|view|modal)|product page|service page"),
    ("admin_dashboard", r"admin (dashboard|panel)|administrator"),
    ("customer_accounts", r"customer accounts?|user accounts?|log ?in|sign ?up"),
    ("custom_requests", r"custom (project|service) requests?|request a quote|quote request"),
    ("uploads", r"file uploads?|upload (files|documents|images)"),
    ("downloads", r"secure downloads?|download (files|products|digital)"),
    ("menu", r"\bmenu\b"), ("video", r"\bvideo|watch|stream"),
    ("contact_form", r"contact form|contact page"),
    ("reports", r"\breports?\b|analytics"),
    ("crud_table", r"manage (students|members|patients|products|records)|records table|crud"),
    ("charts", r"\bcharts?\b|statistics|analytics"),
    ("wishlist", r"wishlist|favorites?"),
    ("reviews", r"\breviews?\b|testimonials?"),
    ("pricing", r"\bpricing\b|price plans?|subscription plans?"),
    ("gallery", r"\bgallery\b"),
    ("newsletter", r"newsletter|subscribe"),
]

# Pages/workflows/entities per resolved type. Marketplace gets its
# own set (services + digital products), never school/church pages.
_TYPE_SPEC = {
    "marketplace": {
        "pages": ["Home", "Services Catalog", "Service Detail",
                  "Digital Products", "Cart", "Checkout", "Orders",
                  "Custom Project Request", "Admin Dashboard",
                  "Contact"],
        "roles": [("customer", ["browse", "cart", "checkout",
                                 "orders:own", "requests:own"]),
                  ("admin", ["services:write", "products:write",
                             "orders:read", "requests:read"])],
        "entities": ["services", "digital_products", "categories",
                     "cart_items", "orders", "custom_requests",
                     "customers"],
        "workflows": ["browse/search services", "service detail",
                      "add to cart", "checkout + order number",
                      "custom project request", "admin manages "
                      "listings and orders"],
        "audience": "customers buying digital services/products "
                    "and the marketplace admin",
    },
    "ecommerce": {
        "pages": ["Home", "Shop/Catalog", "Product Detail", "Cart",
                  "Checkout", "Orders", "Contact"],
        "roles": [("customer", ["shop", "cart", "checkout",
                                 "orders:own"]),
                  ("admin", ["products:write", "orders:read"])],
        "entities": ["products", "categories", "cart_items",
                     "orders", "customers"],
        "workflows": ["browse/search", "add to cart", "checkout",
                      "order tracking"],
        "audience": "shoppers and the store admin",
    },
    "portfolio": {
        "pages": ["Home", "About", "Skills", "Projects", "Contact"],
        "roles": [], "entities": ["projects", "inquiries"],
        "workflows": ["browse projects", "contact"],
        "audience": "visitors, clients and employers",
    },
    "restaurant": {
        "pages": ["Home", "Menu", "Order Cart", "Reservation",
                  "About", "Contact/Hours"],
        "roles": [], "entities": ["dishes", "orders", "reservations"],
        "workflows": ["browse menu", "order", "reserve table"],
        "audience": "diners",
    },
    "school_mgmt": {
        "pages": ["Login", "Dashboard", "Students", "Staff/Teachers",
                  "Classes", "Attendance", "Examinations",
                  "Finance/Fees", "Reports", "Settings"],
        "roles": [("admin", ["all"]),
                  ("teacher", ["students:read", "attendance:write",
                               "exams:write"]),
                  ("student", ["own:read"]),
                  ("parent", ["own-child:read"])],
        "entities": ["students", "teachers", "classes",
                     "attendance", "examinations", "fees"],
        "workflows": ["student registration", "attendance marking",
                      "examination results", "fee payment",
                      "reports"],
        "audience": "school admin, teachers, students, parents",
    },
    "church_mgmt": {
        "pages": ["Login", "Dashboard", "Members",
                  "Groups/Ministries", "Events", "Offerings/Tithes",
                  "Attendance", "Reports", "Settings"],
        "roles": [("admin", ["all"]),
                  ("pastor", ["members:read", "events:write"]),
                  ("member", ["own:read", "give"])],
        "entities": ["members", "groups", "events", "offerings",
                     "attendance"],
        "workflows": ["member registration", "event planning",
                      "offering recording", "attendance", "reports"],
        "audience": "church admin, pastors, members",
    },
}

# Logically necessary features per type (not optional decoration).
_NECESSARY = {
    "marketplace": ["catalog", "detail_pages", "search", "filters",
                    "cart", "checkout", "orders"],
    "ecommerce": ["catalog", "search", "cart", "checkout"],
    "restaurant": ["menu"],
    "school_mgmt": ["crud_table", "reports"],
    "church_mgmt": ["crud_table", "reports"],
    "portfolio": ["detail_pages"],
}


def _incidental_industries(prompt: str) -> List[str]:
    found = []
    for match in _INCIDENTAL_CLAUSE.finditer(prompt or ""):
        text = match.group(0).lower()
        for industry, pattern in _INDUSTRY_WORDS.items():
            if re.search(pattern, text) and industry not in found:
                found.append(industry)
    return found


def _strip_incidental(prompt: str) -> str:
    """Prompt with selling/catalog clauses removed - what remains
    describes the application itself, safe for keyword scoring."""
    return _INCIDENTAL_CLAUSE.sub(" ", prompt or "")


def classify(prompt: str) -> Dict[str, Any]:
    """Primary-objective classification. Returns type/subtype/
    reason/incidental industries. Marketplace wins over any
    management keyword that only appears as something sold."""
    text = prompt or ""
    incidental = _incidental_industries(text)
    if _MARKETPLACE.search(text):
        digital = bool(re.search(
            r"digital|software|services|templates|courses", text, re.I))
        return {"type": "ecommerce", "subtype": "marketplace",
                "industry": "digital_services" if digital else "retail",
                "reason": "primary objective is a marketplace/store "
                          "selling items; industry words in selling/"
                          "catalog clauses are catalog categories, "
                          "not the app type",
                "incidental_industries": incidental,
                "confidence": "high"}
    core = _strip_incidental(text)
    for kind, pattern in _MANAGEMENT:
        if pattern.search(core):
            return {"type": kind, "subtype": kind,
                    "industry": {"school_mgmt": "education",
                                 "church_mgmt": "church"}.get(
                                     kind, kind),
                    "reason": "management system is the object "
                              "being built",
                    "incidental_industries": incidental,
                    "confidence": "high"}
    for kind, pattern in _PRIMARY:
        if pattern.search(core):
            return {"type": kind, "subtype": kind,
                    "industry": kind,
                    "reason": "primary objective pattern matched "
                              "outside incidental clauses",
                    "incidental_industries": incidental,
                    "confidence": "high"}
    return {"type": None, "subtype": None, "industry": None,
            "reason": "no primary-objective pattern; keyword "
                      "scoring on incidental-stripped prompt",
            "incidental_industries": incidental,
            "confidence": "low"}


def prompt_for_scoring(prompt: str) -> str:
    """Text safe for legacy keyword scoring (incidental clauses
    removed so catalog categories cannot hijack the type)."""
    return _strip_incidental(prompt)


def summarize_long_prompt(prompt: str, limit: int = 4000) -> Dict[str, Any]:
    """Never silently truncate: the full prompt is preserved in the
    spec; for provider context a structured summary keeps the
    objective + every requirement-bearing sentence."""
    text = prompt or ""
    if len(text) <= limit:
        return {"text": text, "truncated": False,
                "original_chars": len(text)}
    sentences = re.split(r"(?<=[.!?\n])\s+", text)
    keep, used = [], 0
    keywords = re.compile(
        r"must|should|include|feature|page|login|cart|checkout|"
        r"admin|dashboard|catalog|search|payment|upload|download|"
        r"order|account|role|database|api|security|responsive", re.I)
    for sentence in sentences:
        if used + len(sentence) <= limit and (
                not keep or keywords.search(sentence)):
            keep.append(sentence)
            used += len(sentence) + 1
    summary = " ".join(keep)
    if len(summary) < 400:  # fallback: head + tail, labeled
        summary = text[:limit // 2] + "\n[...middle summarized...]\n" \
            + text[-limit // 2:]
    return {"text": summary, "truncated": True,
            "original_chars": len(text),
            "note": "structured summary of a %d-char prompt; "
                    "objective and requirement sentences kept, "
                    "full prompt preserved in the project spec"
                    % len(text)}


def analyze_requirements(prompt: str,
                         fallback_type: str = "general"
                         ) -> Dict[str, Any]:
    """Structured project specification for one prompt."""
    text = prompt or ""
    cls = classify(text)
    app_type = cls["type"] or fallback_type or "general"
    subtype = cls["subtype"] or app_type
    spec_key = "marketplace" if subtype == "marketplace" else app_type
    base = _TYPE_SPEC.get(spec_key, {})
    explicit = [name for name, pattern in _FEATURE_PATTERNS
                if re.search(pattern, text, re.I)]
    necessary = [f for f in _NECESSARY.get(spec_key, [])
                 if f not in explicit]
    optional = [f for f in ("reviews", "gallery", "newsletter",
                            "wishlist", "pricing")
                if f in explicit]
    name_match = re.search(
        r"(?:called|named|name it)\s+[\"']?([A-Z][A-Za-z0-9&']*(?:\s+[A-Z][A-Za-z0-9&']*){0,2})"
        r"(?=[\"',.\s]|$)", text)
    if not name_match:
        name_match = re.search(
            r"(?i:\bbuild)\s+(?:me\s+)?([A-Z][A-Za-z0-9]+(?:\s+[A-Z]"
            r"[A-Za-z0-9]+)?)\s*[,—-]", text)
    objective = {
        "marketplace": "Sell digital services/products through a "
                       "marketplace catalog with cart, checkout "
                       "and order management",
        "ecommerce": "Sell products through an online store",
        "school_mgmt": "Manage a school: students, teachers, "
                       "classes, attendance, examinations, fees",
        "church_mgmt": "Manage a church: members, groups, events, "
                       "offerings, attendance",
        "portfolio": "Present a person, their skills and projects",
        "restaurant": "Present a restaurant menu and take orders/"
                      "reservations",
    }.get(spec_key, "Build the website/application described in "
                    "the prompt")
    summary = summarize_long_prompt(text)
    return {
        "objective": objective,
        "app_type": app_type,
        "subtype": subtype,
        "industry": cls["industry"] or app_type,
        "classification_reason": cls["reason"],
        "confidence": cls["confidence"],
        "incidental_industries": cls["incidental_industries"],
        "catalog_categories": cls["incidental_industries"],
        "name": name_match.group(1).strip() if name_match else None,
        "audience": base.get("audience", "the users described in "
                                         "the prompt"),
        "pages": list(base.get("pages") or []),
        "features": {"explicit": explicit, "necessary": necessary,
                     "optional": optional},
        "roles": [{"name": n, "permissions": p}
                  for n, p in base.get("roles") or []],
        "workflows": list(base.get("workflows") or []),
        "entities": list(base.get("entities") or []),
        "design": "responsive mobile-first, premium, accessible; "
                  "style from the design engine",
        "security": ["escape all user/catalog text before DOM "
                     "insertion (textContent/escapeHtml, never "
                     "interpolated innerHTML)",
                     "validate every form", "no secrets in client "
                     "code", "auth only when requested/inherent"],
        "integrations": [x for x in ("payments (sandbox until "
                                     "configured)", "file uploads",
                                     "secure downloads")
                         if x.split(" ")[0] in text.lower()
                         or "payment" in explicit],
        "acceptance_criteria": [
            "classification matches the primary objective",
            "every explicit feature present and working",
            "catalog sections show real items (never an empty "
            "heading-only section)",
            "no unrelated pages/features (no school/church "
            "management UI in a marketplace)",
            "quality gate + QA pass with no critical/major "
            "security findings before publish",
        ],
        "original_prompt": text,
        "prompt_chars": len(text),
        "prompt_summary": summary,
    }


def requirements_prompt_block(spec: Dict[str, Any]) -> str:
    feats = spec.get("features") or {}
    lines = [
        "\n\nSTRUCTURED REQUIREMENTS (authoritative - build THIS, "
        "not a keyword guess):",
        "Primary objective: " + str(spec.get("objective")),
        "Type: %s (subtype %s, industry %s). %s" % (
            spec.get("app_type"), spec.get("subtype"),
            spec.get("industry"),
            spec.get("classification_reason", "")),
    ]
    if spec.get("incidental_industries"):
        lines.append(
            "Incidental industries (%s) are CATALOG CATEGORIES / "
            "examples only - do NOT build a management system for "
            "them, no students/teachers/attendance/members UI."
            % ", ".join(spec["incidental_industries"]))
    if spec.get("pages"):
        lines.append("Pages: " + " > ".join(spec["pages"]))
    lines.append("Explicit features: "
                 + (", ".join(feats.get("explicit") or []) or "none"))
    lines.append("Necessary features: "
                 + (", ".join(feats.get("necessary") or []) or "none"))
    lines.append("Roles: " + (", ".join(
        r["name"] for r in spec.get("roles") or [])
        or "none (public/guest)"))
    if spec.get("entities"):
        lines.append("Entities: " + ", ".join(spec["entities"]))
    if spec.get("workflows"):
        lines.append("Workflows: " + "; ".join(spec["workflows"]))
    lines.append("Security: " + "; ".join(spec.get("security") or []))
    lines.append("Acceptance: "
                 + "; ".join(spec.get("acceptance_criteria") or []))
    return "\n".join(lines)
