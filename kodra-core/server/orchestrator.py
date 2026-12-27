"""Phase 05: multi-agent orchestration for Kodra Build.

Honest scope: agents are specialised roles in one coordinated
pipeline (shared blueprint + task graph + per-agent prompt sections
+ completeness verification), sharing the existing provider - not
12 separate models, and generation is still one provider call with
a self-repair retry. What IS real: the blueprint is built before
generation, tasks/dependencies/status are recorded in a persistent
job, generated HTML is verified against the blueprint (missing
critical pages/features = not complete, feeds self-repair), and
project versions can be restored.
"""
import html as _html
import re
import time
import uuid
from typing import Any, Dict, List, Optional

AGENTS: List[Dict[str, Any]] = [
    {"id": "requirements", "label": "Requirements Agent",
     "responsibilities": "Parse the request into type, industry, features, roles, pages and workflows; record assumptions.",
     "permissions": ["read:prompt", "write:blueprint"], "tools": ["blueprint"]},
    {"id": "architecture", "label": "Architecture Agent",
     "responsibilities": "Choose stack, structure, entities, APIs and integration boundaries.",
     "permissions": ["read:blueprint", "write:blueprint"], "tools": ["blueprint"]},
    {"id": "template", "label": "Template Agent",
     "responsibilities": "Select a validated master template and compose compatible modules.",
     "permissions": ["read:templates", "write:blueprint"], "tools": ["template_engine"]},
    {"id": "uiux", "label": "UI/UX Agent",
     "responsibilities": "Design style, tokens, layouts, navigation and responsive behaviour.",
     "permissions": ["read:design", "write:blueprint"], "tools": ["design_engine"]},
    {"id": "frontend", "label": "Frontend Agent",
     "responsibilities": "Generate pages, components, forms, navigation and interactions.",
     "permissions": ["write:html"], "tools": ["provider"]},
    {"id": "backend", "label": "Backend Agent",
     "responsibilities": "Business logic and API endpoints (ZIP Express scaffold; demo data layer in preview).",
     "permissions": ["write:api-plan"], "tools": ["provider", "zip_scaffold"]},
    {"id": "database", "label": "Database Agent",
     "responsibilities": "Entities, relationships and Supabase schema in the ZIP.",
     "permissions": ["write:schema-plan"], "tools": ["zip_scaffold"]},
    {"id": "integration", "label": "Integration Agent",
     "responsibilities": "Connect forms, auth, search, cart/orders and data flows; no dead controls.",
     "permissions": ["write:html"], "tools": ["provider"]},
    {"id": "security", "label": "Security Agent",
     "responsibilities": "Auth/roles, input validation, escaping, no secrets, tenant isolation.",
     "permissions": ["read:html", "write:findings"], "tools": ["quality_gate"]},
    {"id": "testing", "label": "Testing Agent",
     "responsibilities": "Quality gate + blueprint completeness verification; never pass incomplete work.",
     "permissions": ["read:html", "write:findings"], "tools": ["quality_gate", "completeness"]},
    {"id": "repair", "label": "Self-Repair Agent",
     "responsibilities": "Fix exactly the verified failures, then retest (bounded retries).",
     "permissions": ["write:html"], "tools": ["provider", "error_solutions"]},
    {"id": "deployment", "label": "Deployment Agent",
     "responsibilities": "Publish link, ZIP export and deployment instructions.",
     "permissions": ["write:export"], "tools": ["publish", "zip_scaffold"]},
]
AGENT_IDS = [a["id"] for a in AGENTS]

# (agent, objective, depends_on agent ids)
_TASK_GRAPH = [
    ("requirements", "Structured requirements + assumptions", []),
    ("architecture", "Stack, entities, APIs, workflows", ["requirements"]),
    ("template", "Select template + compose modules", ["requirements"]),
    ("uiux", "Style, tokens, page layouts", ["architecture"]),
    ("frontend", "Generate all pages/components/interactions",
     ["template", "uiux"]),
    ("backend", "API endpoints + business logic plan", ["architecture"]),
    ("database", "Schema, relationships, migrations plan", ["architecture"]),
    ("integration", "Wire forms/auth/search/data flows",
     ["frontend", "backend", "database"]),
    ("security", "Auth, roles, validation, secret scan", ["integration"]),
    ("testing", "Quality gate + completeness vs blueprint", ["security"]),
    ("repair", "Repair verified failures and retest", ["testing"]),
    ("deployment", "Publish link + ZIP + deploy notes", ["testing"]),
]

_TYPE_KEYWORDS = [
    ("school_mgmt", ("school management", "student management",
                     "school system", "attendance system")),
    ("church_mgmt", ("church management", "church system",
                     "manage members", "tithe system")),
    ("hospital", ("hospital", "clinic", "patient", "medical")),
    ("crm", ("crm", "leads", "sales pipeline")),
    ("finance", ("finance app", "accounting", "expenses",
                 "budget app", "invoicing", "financial management")),
    ("inventory", ("inventory", "stock management", "warehouse")),
    ("church", ("church", "itorero", "sermon", "ministry", "pastor")),
    ("school", ("school", "academy", "ishuri", "university")),
    ("business", ("business", "company", "agency", "consulting",
                  "corporate")),
    ("ecommerce", ("shop", "store", "e-commerce", "ecommerce",
                   "cart", "product", "electronics", "iduka")),
    ("streaming", ("movie", "film", "streaming", "cinema")),
    ("restaurant", ("restaurant", "menu", "cafe", "burger", "pizza")),
    ("blog", ("blog", "news", "amakuru", "magazine")),
    ("portfolio", ("portfolio", "resume", "freelancer")),
    ("booking", ("booking", "hotel", "reservation", "guest house")),
    ("saas", ("saas", "landing page", "software", "startup")),
    ("dashboard", ("dashboard", "admin", "analytics")),
]

_INDUSTRY = {
    "school_mgmt": "education", "school": "education",
    "church_mgmt": "church", "church": "church",
    "hospital": "healthcare", "crm": "crm", "finance": "finance",
    "inventory": "inventory", "ecommerce": "retail",
    "business": "business", "booking": "hospitality",
    "restaurant": "hospitality", "streaming": "media",
    "blog": "media", "saas": "saas", "portfolio": "creative",
    "dashboard": "saas", "general": "custom",
}

_ROLES = {
    "school_mgmt": [("admin", ["all"]), ("teacher", ["students:read",
                     "attendance:write", "exams:write"]),
                    ("student", ["own:read"]), ("parent", ["own-child:read"])],
    "church_mgmt": [("admin", ["all"]), ("pastor", ["members:read",
                     "events:write"]), ("member", ["own:read", "give"])],
    "hospital": [("admin", ["all"]), ("doctor", ["patients:read",
                  "appointments:write"]), ("receptionist",
                  ["appointments:write", "billing:write"]),
                 ("patient", ["own:read"])],
    "crm": [("admin", ["all"]), ("sales", ["leads:write", "deals:write"]),
            ("viewer", ["reports:read"])],
    "finance": [("admin", ["all"]), ("accountant", ["transactions:write"]),
                ("viewer", ["reports:read"])],
    "inventory": [("admin", ["all"]), ("storekeeper", ["stock:write"]),
                  ("viewer", ["reports:read"])],
    "ecommerce": [("customer", ["shop", "cart", "checkout", "orders:own"]),
                  ("admin", ["products:write", "orders:read"])],
    "dashboard": [("admin", ["all"]), ("viewer", ["read"])],
}
_DEFAULT_ROLES = [("user", ["account:own"])]  # only when auth requested

_ENTITIES = {
    "school_mgmt": ["students", "teachers", "classes", "attendance",
                    "examinations", "fees"],
    "church_mgmt": ["members", "groups", "events", "offerings",
                    "attendance"],
    "hospital": ["patients", "appointments", "doctors",
                 "departments", "invoices"],
    "crm": ["leads", "deals", "customers", "tasks"],
    "finance": ["transactions", "budgets", "invoices", "accounts"],
    "inventory": ["products", "suppliers", "stock_movements"],
    "ecommerce": ["products", "categories", "cart_items", "orders",
                  "customers"],
    "streaming": ["titles", "watchlist", "users"],
    "restaurant": ["dishes", "orders", "reservations"],
    "booking": ["rooms", "bookings", "guests"],
    "blog": ["articles", "categories", "subscribers"],
    "business": ["services", "projects", "inquiries"],
    "church": ["sermons", "events", "ministries", "donations"],
    "school": ["programs", "admissions", "news"],
    "saas": ["plans", "subscriptions", "users"],
    "dashboard": ["records", "users"],
    "portfolio": ["projects", "inquiries"],
    "general": ["items", "inquiries"],
}

_WORKFLOWS = {
    "school_mgmt": ["student registration", "attendance marking",
                    "examination results", "fee payment", "reports"],
    "church_mgmt": ["member registration", "event planning",
                    "offering recording", "attendance", "reports"],
    "hospital": ["patient registration", "appointment booking",
                 "billing", "reports"],
    "ecommerce": ["browse/search", "add to cart", "checkout",
                  "order tracking"],
    "crm": ["lead capture", "deal pipeline", "follow-up tasks"],
    "finance": ["record income/expense", "budget tracking",
                "invoice issue", "reports"],
    "inventory": ["add product", "stock in/out", "low-stock alert"],
    "booking": ["search rooms", "book + confirm", "my bookings"],
    "streaming": ["browse", "watch", "my list"],
    "restaurant": ["browse menu", "order", "reserve table"],
}
_DEFAULT_WORKFLOWS = ["browse content", "contact / inquiry"]

_FEATURE_RULES = [
    (r"log ?in|sign ?up|create account|user account|register",
     "auth", ("log in", "sign in", "kwinjira")),
    (r"search", "search", ("search",)),
    (r"cart|checkout|shop|store", "cart", ("cart",)),
    (r"checkout|order", "checkout", ("checkout", "place order")),
    (r"pay|fees|tithe|offering|giving|donate|invoice|billing",
     "payments", ("pay", "fee", "offering", "invoice", "billing",
                  "donate", "giving")),
    (r"report|analytics|statistic", "reports", ("report",)),
    (r"book|appointment|reservation", "booking",
     ("book", "appointment", "reservation")),
    (r"watch|video|stream|sermon", "video", ("<video", "watch")),
    (r"contact|form|apply|prayer", "form", ("<form",)),
    (r"table|records|students|members|patients|leads|inventory",
     "crud_table", ("<table", "add ", "edit", "delete")),
    (r"chart|dashboard|analytics", "charts", ("<svg", "chart", "canvas")),
]

# Generous synonyms so a real page is recognised however labelled.
_PAGE_SYNONYMS = {
    "login": ("log in", "login", "sign in", "kwinjira"),
    "login/sign up": ("log in", "login", "sign up", "sign in"),
    "dashboard": ("dashboard", "overview", "stat"),
    "students": ("student",),
    "staff/teachers": ("teacher", "staff"),
    "classes": ("class",),
    "attendance": ("attendance", "present", "absent"),
    "examinations": ("exam", "result", "grade"),
    "finance/fees": ("fee", "finance", "payment", "paid"),
    "reports": ("report", "summary"),
    "settings": ("setting", "profile"),
    "members": ("member",),
    "groups/ministries": ("ministr", "group", "department"),
    "events": ("event", "calendar"),
    "offerings/tithes": ("offering", "tithe", "giving"),
    "patients": ("patient",),
    "appointments": ("appointment", "book"),
    "doctors": ("doctor",),
    "departments": ("department",),
    "billing": ("billing", "invoice"),
    "leads": ("lead",),
    "deals pipeline": ("deal", "pipeline", "won", "lost"),
    "customers": ("customer", "client"),
    "tasks": ("task", "reminder"),
    "transactions": ("transaction", "income", "expense"),
    "budgets": ("budget",),
    "invoices": ("invoice",),
    "products": ("product",),
    "suppliers": ("supplier",),
    "stock movements": ("stock", "movement"),
    "low-stock alerts": ("low stock", "low-stock", "alert"),
    "home": ("home", "welcome", "hero", "<h1"),
    "shop/catalog": ("shop", "catalog", "product", "browse", "card", "price"),
    "services catalog": ("service", "catalog", "card", "price"),
    "service detail": ("service", "detail", "view", "modal"),
    "digital products": ("digital product", "product", "download"),
    "custom project request": ("custom project", "request", "quote"),
    "admin dashboard": ("admin", "dashboard", "manage"),
    "product detail": ("detail", "quick view", "view product", "modal"),
    "cart": ("cart", "basket"),
    "checkout": ("checkout", "place order"),
    "orders": ("order",),
    "wishlist": ("wishlist", "favorite", "favourite", "heart"),
    "contact": ("contact",),
    "catalog": ("catalog", "trending", "browse", "movie", "card", "<article", "story", "grid"),
    "title detail/watch": ("watch", "play", "<video", "trailer"),
    "my list": ("my list", "watchlist", "favorite"),
    "menu": ("menu", "dish"),
    "order cart": ("cart", "order"),
    "reservation": ("reserve", "reservation", "book a table"),
    "about": ("about",),
    "reviews": ("review", "testimonial"),
    "contact/hours": ("contact", "opening hours", "hours"),
    "rooms/listings": ("room", "listing", "suite"),
    "detail": ("detail", "view", "modal"),
    "booking": ("book", "check-in", "check in"),
    "my bookings": ("my booking", "booking", "confirmation"),
    "faq": ("faq", "frequently asked", "question"),
    "features": ("feature",),
    "pricing": ("pricing", "price", "plan"),
    "dashboard preview": ("dashboard", "preview", "stat"),
    "services": ("service",),
    "about/team": ("about", "team"),
    "projects": ("project", "case stud", "portfolio", "work"),
    "testimonials": ("testimonial", "review", "what our"),
    "ministries": ("ministr",),
    "sermons": ("sermon", "watch", "listen"),
    "give": ("give", "donate", "offering"),
    "prayer request": ("prayer",),
    "programs": ("program", "course", "class"),
    "admissions": ("admission", "apply"),
    "news/events": ("news", "event"),
    "gallery": ("gallery", "photo"),
    "articles": ("article", "latest", "news", "post"),
    "article reader": ("read more", "article", "modal"),
    "categories": ("categor",),
    "trending": ("trending", "popular"),
    "newsletter/subscribe": ("newsletter", "subscribe"),
    "skills": ("skill",),
    "features/services": ("feature", "service"),
    "gallery/items": ("gallery", "item", "card"),
    "contact/booking": ("contact", "book", "form"),
    "analytics": ("analytics", "chart", "stat"),
    "data table": ("table", "record"),
    "activity": ("activity", "recent"),
    "settings/profile": ("setting", "profile"),
}

_CRITICAL = {
    "school_mgmt": ["Login", "Dashboard", "Students"],
    "church_mgmt": ["Login", "Dashboard", "Members"],
    "hospital": ["Login", "Dashboard", "Patients"],
    "crm": ["Login", "Dashboard", "Leads"],
    "finance": ["Login", "Dashboard", "Transactions"],
    "inventory": ["Login", "Dashboard", "Products"],
    "ecommerce": ["Home", "Shop/Catalog", "Cart", "Checkout"],
    "marketplace": ["Home", "Services Catalog", "Cart", "Checkout"],
    "business": ["Home", "Services", "Contact"],
    "church": ["Home", "Sermons", "Events"],
    "streaming": ["Home", "Catalog", "Title Detail/Watch"],
    "dashboard": ["Login", "Dashboard"],
    "booking": ["Home", "Rooms/Listings", "Booking"],
    "restaurant": ["Home", "Menu"],
    "saas": ["Home", "Features", "Pricing"],
    "school": ["Home", "Programs", "Admissions"],
    "blog": ["Home", "Articles"],
    "portfolio": ["Home", "Projects", "Contact"],
    "general": ["Home"],
}


def detect_type(prompt: str) -> str:
    # PR #90: primary objective first (marketplace selling school
    # software != school management); keyword score is fallback on
    # incidental-stripped text only.
    try:
        from .requirements import classify, prompt_for_scoring
    except Exception:
        try:
            from requirements import classify, prompt_for_scoring
        except Exception:
            classify = prompt_for_scoring = None
    if classify:
        cls = classify(prompt or "")
        if cls.get("type"):
            return cls["type"]
        prompt = prompt_for_scoring(prompt or "")
    low = " " + (prompt or "").lower() + " "
    best, best_score = "general", 0
    for kind, words in _TYPE_KEYWORDS:
        score = sum(2 if " " in w else 1 for w in words if w in low)
        if score > best_score:
            best, best_score = kind, score
    return best


_BACKEND_TYPES = {"school_mgmt", "church_mgmt", "hospital", "crm",
                  "finance", "inventory", "dashboard", "ecommerce",
                  "booking", "restaurant"}
# Pages that must be justified by the prompt (or inherent type),
# never auto-added to every project (PR #89).
_JUSTIFIED_PAGES = {
    "gallery": r"gallery|photos?|pictures",
    "gallery/items": r"gallery|photos?|items|catalog|products?",
    "testimonials": r"testimonials?|reviews?",
    "reviews": r"reviews?|testimonials?",
    "pricing": r"pricing|prices?|plans?|subscription",
    "contact/booking": r"contact|book|appointment|reserv",
    "faq": r"faq|frequently asked|questions",
    "newsletter/subscribe": r"newsletter|subscribe|mailing list",
    "trending": r"trending|popular",
    "wishlist": r"wishlist|favorites?|favourites?",
    "my list": r"my list|watchlist|favorites?|favourites?",
    "give": r"give|donate|offering|tithe",
    "prayer request": r"prayer",
}
_INHERENT_PAGES = {"saas": {"pricing"}, "booking": {"contact/booking"}}


def prune_pages(pages, prompt, app_type):
    low = (prompt or "").lower()
    keep = []
    for page in pages:
        key = page.lower()
        pattern = _JUSTIFIED_PAGES.get(key)
        if pattern and key not in _INHERENT_PAGES.get(app_type, set()) \
                and not re.search(pattern, low):
            continue
        keep.append(page)
    return keep or ["Home"]


def needs_backend(app_type, auth_included, features):
    return bool(app_type in _BACKEND_TYPES or auth_included
                or set(features) & {"payments", "crud_table",
                                    "checkout", "booking"})


def select_agents(app_type, auth_included, features, backend):
    """Only agents the project actually needs: a static portfolio
    gets no backend/database agents; management gets all relevant."""
    agents = ["requirements", "architecture", "template", "uiux",
              "frontend"]
    if backend:
        agents += ["backend", "database", "integration"]
    elif set(features) & {"form", "search", "cart", "video"}:
        agents.append("integration")
    agents += ["security", "testing", "repair", "deployment"]
    return agents


def plan_tasks(selected=None) -> List[Dict[str, Any]]:
    selected = selected or AGENT_IDS
    order = {a: i + 1 for i, a in enumerate(selected)}
    tasks = []
    for agent, objective, deps in _TASK_GRAPH:
        if agent not in order:
            continue
        tasks.append({
            "id": "t%d" % order[agent], "agent": agent,
            "objective": objective,
            "depends_on": ["t%d" % order[d] for d in deps
                           if d in order],
            "status": "planned", "retry_limit": 2, "attempts": 0,
            "validation": "output present and checked by testing agent",
        })
    return tasks


def build_blueprint(prompt: str,
                    plan: Optional[Dict[str, Any]] = None
                    ) -> Dict[str, Any]:
    """Machine-readable project blueprint from the request.

    ``plan`` is build_api.select_engine_plan output when available
    (template/modules/pages/design/industry already selected)."""
    plan = plan or {}
    app_type = plan.get("template") or detect_type(prompt)
    spec = plan.get("requirements") or {}
    if not spec:
        try:
            from .requirements import analyze_requirements
        except Exception:
            try:
                from requirements import analyze_requirements
            except Exception:
                analyze_requirements = None
        if analyze_requirements:
            spec = analyze_requirements(prompt, fallback_type=app_type)
            app_type = spec.get("app_type") or app_type
    low = (prompt or "").lower()
    pages = list(plan.get("pages") or [])
    if not pages:
        try:
            from .design_engine import PAGE_PLANS
        except Exception:
            try:
                from design_engine import PAGE_PLANS
            except Exception:
                PAGE_PLANS = {}
        pages = list(PAGE_PLANS.get(app_type,
                                    PAGE_PLANS.get("general", ["Home"])))
    try:
        from .auth_policy import auth_decision
    except Exception:
        from auth_policy import auth_decision
    auth = (plan.get("auth") or auth_decision(prompt, app_type))
    pages = prune_pages(pages, prompt, app_type)
    if not auth["included"]:
        pages = [p for p in pages
                 if p.lower() not in ("login", "login/sign up")]
    elif not any(p.lower().startswith("login") for p in pages):
        pages = pages + ["Login/Sign up"]
    critical = [c for c in _CRITICAL.get(
                    spec.get("subtype") or app_type,
                    _CRITICAL.get(app_type, pages[:2]))
                if auth["included"]
                or c.lower() not in ("login", "login/sign up")]
    features = []
    for pattern, name, _syn in _FEATURE_RULES:
        if re.search(pattern, low) and name not in features:
            features.append(name)
    for module in plan.get("modules") or []:
        if module not in features:
            features.append(module)
    if auth["included"] and "auth" not in features:
        features.append("auth")
    if not auth["included"]:
        features = [x for x in features if x != "auth"]
    # No auto visitor/member roles: public/guest projects have no
    # account roles at all; roles exist only with auth.
    spec_roles = [(r["name"], r.get("permissions") or [])
                  for r in spec.get("roles") or []]
    roles = ((spec_roles or _ROLES.get(app_type, _DEFAULT_ROLES))
             if auth["included"] else [])
    backend = needs_backend(app_type, auth["included"], features)
    agents = select_agents(app_type, auth["included"], features,
                           backend)
    entities = ((spec.get("entities")
                 or _ENTITIES.get(app_type, _ENTITIES["general"]))
                if backend else [])
    apis = [{"method": "GET", "path": "/api/" + e,
             "auth": "role-based"} for e in entities]
    apis += [{"method": "POST", "path": "/api/" + e,
              "auth": "role-based"} for e in entities[:4]]
    if auth["included"]:
        apis.insert(0, {"method": "POST", "path": "/api/auth/login",
                        "auth": "public"})
    return {
        "version": 1,
        "app_type": app_type,
        "industry": plan.get("industry_pack")
                    or _INDUSTRY.get(app_type, "custom"),
        "template": app_type,
        "master_template": (plan.get("master_template") or {}).get("id"),
        "style": (plan.get("design") or {}).get("id"),
        "modules": [m for m in (plan.get("modules") or [])
                    if auth["included"] or m not in ("auth", "roles")],
        "auth": auth,
        "features": features,
        "pages": [{"name": p, "critical": p in critical}
                  for p in pages],
        "roles": [{"name": name, "permissions": perms}
                  for name, perms in roles],
        "entities": [{"name": e, "fields": ["id", "created_at"]}
                     for e in entities],
        "apis": apis,
        "workflows": (spec.get("workflows")
                      or _WORKFLOWS.get(app_type,
                                        _DEFAULT_WORKFLOWS)),
        "subtype": spec.get("subtype") or app_type,
        "requirements": {k: spec.get(k) for k in (
            "objective", "app_type", "subtype", "industry",
            "classification_reason", "incidental_industries",
            "audience", "features", "acceptance_criteria",
            "prompt_chars")},
        "assumptions": [
            ("Auth included: " + auth["reason"] + "."
             if auth["included"] else
             "Auth NOT included: " + auth["reason"]
             + "; everything works as guest."),
            "Single-file preview with demo storage; ZIP carries the "
            "Express API + Supabase schema for real deployment.",
            "Sample data is realistic test data, replaced by the "
            "owner's real data after deployment.",
        ],
        "needs_backend": backend,
        "agents": agents,
        "tasks": plan_tasks(agents),
        "status": "planned",
    }


def blueprint_summary(blueprint: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "app_type": blueprint.get("app_type"),
        "industry": blueprint.get("industry"),
        "template": blueprint.get("template"),
        "master_template": blueprint.get("master_template"),
        "style": blueprint.get("style"),
        "pages": [p["name"] for p in blueprint.get("pages") or []],
        "critical_pages": [p["name"] for p in
                           blueprint.get("pages") or []
                           if p.get("critical")],
        "roles": [r["name"] for r in blueprint.get("roles") or []],
        "entities": [e["name"] for e in
                     blueprint.get("entities") or []],
        "features": blueprint.get("features") or [],
        "auth": blueprint.get("auth"),
        "workflows": blueprint.get("workflows") or [],
        "agents": blueprint.get("agents") or AGENT_IDS,
        "needs_backend": blueprint.get("needs_backend"),
        "subtype": blueprint.get("subtype"),
        "requirements": blueprint.get("requirements"),
    }


def blueprint_prompt_block(blueprint: Dict[str, Any]) -> str:
    s = blueprint_summary(blueprint)
    return (
        "\n\nORCHESTRATOR BLUEPRINT (authoritative - build ALL of it, "
        "every page reachable from navigation as a view/section):\n"
        "Type: %s | Industry: %s | Roles: %s\n"
        "Auth: %s (%s)\n"
        "Pages: %s\nEntities: %s\nWorkflows: %s\n"
        "Agents selected for THIS project only: %s. Do not add "
        "unrelated features (gallery/testimonials/booking/pricing/"
        "chat) that the prompt did not ask for. Testing agent will "
        "verify each critical page "
        "exists in the HTML; missing critical pages fail the build."
        % (s["app_type"], s["industry"], ", ".join(s["roles"]) or "none (public)",
           "included" if (s.get("auth") or {}).get("included")
           else "NOT included - no login/signup UI",
           (s.get("auth") or {}).get("reason", "not requested"),
           " > ".join(s["pages"]),
           ", ".join(s["entities"]) or "none (static)",
           "; ".join(s["workflows"]),
           ">".join(s["agents"])))


def _visible(doc: str) -> str:
    text = re.sub(r"<!--.*?-->", " ", doc or "", flags=re.S)
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text,
                  flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", _html.unescape(text)).lower()


def completeness(doc: str,
                 blueprint: Dict[str, Any]) -> Dict[str, Any]:
    """Verify generated HTML against the blueprint. Real checks
    only: page/feature signals in the document. Missing a critical
    page/feature => status failed, complete=False - never claim
    completion for incomplete work."""
    if not doc:
        return {"status": "planned", "complete": False, "score": 0,
                "implemented": [], "missing": [
                    p["name"] for p in blueprint.get("pages") or []],
                "missing_critical": [
                    p["name"] for p in blueprint.get("pages") or []
                    if p.get("critical")],
                "features_implemented": [], "features_missing": []}
    low = doc.lower()
    visible = _visible(doc)
    haystack = low + " " + visible
    implemented, missing, missing_critical = [], [], []
    for page in blueprint.get("pages") or []:
        name = page["name"]
        synonyms = _PAGE_SYNONYMS.get(name.lower(),
                                      (name.lower(),))
        if any(s in haystack for s in synonyms):
            implemented.append(name)
        else:
            missing.append(name)
            if page.get("critical"):
                missing_critical.append(name)
    feat_ok, feat_missing = [], []
    wanted = set(blueprint.get("features") or [])
    for _pattern, name, synonyms in _FEATURE_RULES:
        if name not in wanted:
            continue
        if any(s in haystack for s in synonyms):
            feat_ok.append(name)
        else:
            feat_missing.append(name)
    total = len(blueprint.get("pages") or []) or 1
    score = round(100 * len(implemented) / total)
    if missing_critical:
        status = "failed"
    elif score >= 80 and not feat_missing:
        status = "verified"
    elif score >= 60:
        status = "tested"
    else:
        status = "implemented"
    return {"status": status, "complete": status == "verified",
            "score": score, "implemented": implemented,
            "missing": missing,
            "missing_critical": missing_critical,
            "features_implemented": feat_ok,
            "features_missing": feat_missing}


def completeness_problems(doc: str,
                          blueprint: Dict[str, Any]) -> List[str]:
    report = completeness(doc, blueprint)
    return ["blueprint critical page missing: " + name
            for name in report["missing_critical"]]


# --- persistent generation jobs -------------------------------------

def new_job(user_id: Optional[str], prompt: str,
            blueprint: Dict[str, Any],
            project_id: Optional[str] = None) -> Dict[str, Any]:
    now = time.time()
    return {
        "id": uuid.uuid4().hex, "user_id": user_id,
        "prompt": prompt or "", "project_id": project_id,
        "status": "running", "blueprint": blueprint_summary(blueprint),
        "tasks": blueprint.get("tasks") or plan_tasks(),
        "attempts": 0, "completeness": None, "error": None,
        "created_at": now, "updated_at": now,
        "events": [{"at": now, "type": "job_created",
                    "detail": "blueprint ready; generation started"}],
    }


def advance_job(job: Dict[str, Any], done_agents: List[str],
                running_agent: Optional[str] = None,
                status: Optional[str] = None,
                attempts: Optional[int] = None,
                completeness_report: Optional[Dict[str, Any]] = None,
                error: Optional[str] = None) -> Dict[str, Any]:
    for task in job.get("tasks") or []:
        if task["agent"] in done_agents:
            task["status"] = "completed"
        elif task["agent"] == running_agent:
            task["status"] = "running"
        elif status in ("failed", "cancelled") \
                and task["status"] == "running":
            task["status"] = status
    if status:
        job["status"] = status
    if attempts is not None:
        job["attempts"] = attempts
    if completeness_report is not None:
        job["completeness"] = completeness_report
    if error is not None:
        job["error"] = error
    # Real execution events only (PR #90): recorded when the job
    # actually advances; the workspace Terminal tab polls these.
    events = job.setdefault("events", [])
    events.append({
        "at": time.time(), "type": "job_advanced",
        "detail": "completed: %s%s%s" % (
            ", ".join(done_agents) or "none",
            ("; running: " + running_agent) if running_agent else "",
            ("; status: " + status) if status else "")})
    job["events"] = events[-50:]
    job["updated_at"] = time.time()
    return job


def public_job(job: Dict[str, Any]) -> Dict[str, Any]:
    tasks = job.get("tasks") or []
    return {
        "id": job.get("id"), "status": job.get("status"),
        "project_id": job.get("project_id"),
        "prompt": job.get("prompt") or "",
        "blueprint": job.get("blueprint"),
        "tasks": [{"id": t.get("id"), "agent": t.get("agent"),
                   "objective": t.get("objective"),
                   "depends_on": t.get("depends_on"),
                   "status": t.get("status")} for t in tasks],
        "agents_completed": [t["agent"] for t in tasks
                             if t.get("status") == "completed"],
        "attempts": job.get("attempts") or 0,
        "completeness": job.get("completeness"),
        "error": job.get("error"),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
        "resumable": job.get("status") in ("failed", "cancelled",
                                           "planned"),
        "events": job.get("events") or [],
    }


def job_stats(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_status: Dict[str, int] = {}
    for job in jobs:
        key = job.get("status") or "unknown"
        by_status[key] = by_status.get(key, 0) + 1
    return {"total": len(jobs), "by_status": by_status}


def agents_catalog() -> Dict[str, Any]:
    return {"agents": AGENTS, "agent_count": len(AGENTS),
            "task_graph": [{"agent": a, "objective": o,
                            "depends_on": d}
                           for a, o, d in _TASK_GRAPH]}


# --- project version snapshots ---------------------------------------

MAX_VERSIONS = 5


def snapshot_project(record: Dict[str, Any]) -> Dict[str, Any]:
    """Push the current html onto the version stack (capped)."""
    versions = list(record.get("versions") or [])
    if record.get("html"):
        versions.append({
            "id": uuid.uuid4().hex, "at": time.time(),
            "title": record.get("title") or "My Kodra project",
            "prompt": record.get("prompt") or "",
            "html": record["html"],
        })
    record["versions"] = versions[-MAX_VERSIONS:]
    return record


def public_versions(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"id": v.get("id"), "at": v.get("at"),
             "title": v.get("title"), "prompt": v.get("prompt")}
            for v in reversed(record.get("versions") or [])]


def restore_version(record: Dict[str, Any],
                    version_id: str) -> Optional[Dict[str, Any]]:
    """Restore a snapshot; the current html becomes a new snapshot
    first, so restore itself is undoable. None if not found."""
    versions = list(record.get("versions") or [])
    target = next((v for v in versions
                   if v.get("id") == version_id), None)
    if target is None:
        return None
    snapshot_project(record)
    record["html"] = target["html"]
    record["title"] = target.get("title") or record.get("title")
    record["prompt"] = target.get("prompt") or record.get("prompt")
    record["updated_at"] = time.time()
    return record
