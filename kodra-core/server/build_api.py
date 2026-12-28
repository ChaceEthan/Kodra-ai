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

PHOTOS AND VIDEOS (relevant test assets, must actually load):
- NEVER random/nature stock for products, movies or food. The user
  message includes a CURATED IMAGE LIBRARY for this site type: use
  ONLY those Unsplash URLs, matched to each item (phone photo for a
  phone, laptop for a laptop, cinema poster art for a movie).
  Append ?auto=format&fit=crop&w=800&q=80 (w=1200 for heroes).
- If no library image fits an item, use a CSS gradient card with a
  large emoji/icon + title instead of a wrong photo.
- Every <img> gets alt, loading="lazy", object-fit:cover, a CSS
  gradient background behind it, and
  onerror="this.style.display='none'" so a failed image shows the
  gradient + title, never a broken icon.
- Videos: use sample MP4s, e.g.
  https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4
  (also ElephantsDream, ForBiggerBlazes, ForBiggerEscapes,
  ForBiggerFun, ForBiggerJoyrides, ForBiggerMeltdowns, Sintel,
  SubaruOutbackOnStreetAndDirt, TearsOfSteel .mp4 in same folder).
  <video controls preload="metadata" poster="curated image url">; Watch
  buttons open the player/modal and play the matching sample video.
- No other external files/CDNs/fonts/APIs; inline <style>/<script>.

LOGIN / SIGNUP / LOGOUT (ONLY when the AUTH DECISION in the user
message says auth is included - the user asked for it, or it is a
management/dashboard/CRM/finance/inventory/hospital app):
- If AUTH DECISION says NOT included: NO Log in, Sign up, Create
  account, Log out, password fields or account gating anywhere.
  Public websites (business, portfolio, blog, restaurant, church/
  school website, SaaS landing) never get login by default.
  Shops/streaming/booking are guest-first: cart, wishlist, My
  List, orders and bookings work as guest, saved on this device.
- Working Sign up, Log in, Log out UI (modal or view), email +
  password validation, duplicate-account and wrong-password errors.
- Demo auth stored locally: keep users in a safe storage wrapper
  (try localStorage, catch -> in-memory object, because sandboxed
  previews block localStorage). Store only a simple hash of the
  password (e.g. SHA-256 via crypto.subtle with fallback), never
  plain text. Session persists across reload where storage allows.
- Header shows user name/avatar + Log out when signed in, Log in /
  Sign up when not. Gate only truly account-bound actions behind
  login with a friendly prompt. Favorites/watchlist per user.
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

PREMIUM TEMPLATE LOOK (like top template marketplaces, original
design - never copy a paid template):
- Gradient hero (brand gradient + photo or pattern), eyebrow badge,
  big headline, subtext, two CTAs, stats row (e.g. 10k+ customers,
  4.9 rating, 24/7 support) with animated count-up in JS.
- Section rhythm: eyebrow + heading + subtitle, generous padding,
  alternating section backgrounds, reveal-on-scroll animation
  (IntersectionObserver adding a class; CSS opacity/translate
  transition; content visible even if JS fails).
- Social proof: testimonials with avatar initials, stars, names;
  trust/logos row; pricing cards with popular plan highlighted and
  monthly/yearly toggle when pricing fits; FAQ accordion (details
  or JS toggle); newsletter signup with success; multi-column
  footer (brand, links, contact, socials, copyright).
- Micro-interactions: button hover lift, card hover shadow, smooth
  scroll, sticky header that gains shadow on scroll, toast messages.
- Pick the premium sections that fit the template checklist; keep
  total size compact (shared classes, no repeated inline styles).

DESIGN SYSTEM (professional, consistent):
- CSS variables for colors/radius; spacing scale 8/16/24/32px;
  max-width 1200px container; sticky header with shadow; cards with
  border-radius 16px, soft shadow, hover lift; badges (Sale/New/
  -20%), star ratings (★★★★☆ + number), prices formatted $1,299
  with old price struck through when on sale; primary/secondary
  buttons consistent; section headings with subtitle; skeleton of
  trust row (shipping/returns/secure) for shops.
- Follow the TEMPLATE CHECKLIST in the user message for this site
  type: every listed section must appear, in order, fully working.

SECURITY (critical, publish is blocked on violation):
- NEVER assign interpolated or user/catalog data to innerHTML
  (no el.innerHTML = `<div>${item.name}</div>`, no innerHTML =
  "..." + value). Build DOM with createElement + textContent, or
  pass EVERY interpolated value through an escapeHtml() helper.
  Static literal innerHTML with no data interpolation is allowed.
- Catalog/service/product/menu sections must contain 6+ real
  items as static HTML cards. A heading + description with an
  empty grid/container is a failed build, never ship it. Include
  loading, empty (no results for a search) and error states.

RULES:
- Forms: onsubmit preventDefault, never navigate/submit anywhere.
- COMPACT FIRST: target 14000-18000 characters total, hard max
  18000. Concise grouped CSS, short JS, no repetition, no long
  comments. A complete lean site that finishes beats a big one
  that truncates. No secrets/API keys/tracking.
- Accessible labels, aria-labels on icon buttons, focus states.
"""


def _u(photo_id: str) -> str:
    return "https://images.unsplash.com/photo-" + photo_id


# Curated, category-matched Unsplash photos. Random stock (picsum)
# put mountains on electronics cards for Isaac - never again.
IMAGE_LIBRARY = {
    "electronics": [
        ("smartphone", _u("1511707171634-5f897ff02aa9")),
        ("smartphone in hand", _u("1592750475338-74cb14b21085")),
        ("laptop", _u("1496181133206-80ce9b88a853")),
        ("macbook laptop", _u("1517336714731-489689fd1ca8")),
        ("tv living room", _u("1593359677879-a4bb92f829d1")),
        ("headphones", _u("1505740420928-5e560c06d30e")),
        ("headphones product", _u("1583394838336-acd977736f90")),
        ("smartwatch", _u("1546868871-7041f2a55e12")),
        ("watch product", _u("1523275335684-37898b6baf30")),
        ("camera", _u("1526170375885-4d8ecf77b99f")),
        ("speaker", _u("1608043152269-423dbba4e7e1")),
        ("desk setup gadgets", _u("1498049794561-7780e7231661")),
    ],
    "movies": [
        ("cinema screen", _u("1489599849927-2ee91cede3ba")),
        ("film projector", _u("1478720568477-152d9b164e26")),
        ("movie camera", _u("1440404653325-ab127d49abc1")),
        ("popcorn cinema", _u("1517604931442-7e0c8ed2963c")),
        ("dark cinema seats", _u("1524985069026-dd778a71c7b4")),
        ("film strip", _u("1594909122845-11baa439b7bf")),
    ],
    "food": [
        ("plated dish", _u("1504674900247-0877df9cc836")),
        ("restaurant interior", _u("1517248135467-4c7edcad34c4")),
        ("fine dining", _u("1414235077428-338989a2e8c0")),
        ("burger", _u("1568901346375-23c9450c58cd")),
        ("pizza", _u("1513104890138-7c749659a591")),
        ("coffee and pastry", _u("1495474472287-4d71bcdd2085")),
    ],
    "football": [
        ("football ball", _u("1579952363873-27f3bade9f55")),
        ("stadium", _u("1522778119026-d647f0596c20")),
        ("players match", _u("1560272564-c83b66b1ad12")),
        ("boots and ball", _u("1511886929837-354d827aae26")),
    ],
    "fashion": [
        ("clothing store", _u("1441986300917-64674bd600d8")),
        ("clothes rack", _u("1445205170230-053b83016050")),
        ("sneaker", _u("1542291026-7eec264c27ff")),
        ("sunglasses", _u("1572635196237-14b3f281503f")),
    ],
    "travel": [
        ("traveler map", _u("1488646953014-85cb44e25828")),
        ("mountain trip", _u("1503220317375-aaad61436b1b")),
        ("beach resort", _u("1507525428034-b723cf961d3e")),
        ("city hotel", _u("1566073771259-6a8506099945")),
    ],
    "business": [
        ("office building", _u("1486406146926-c627a92ad1ab")),
        ("modern office", _u("1497366216548-37526070297c")),
        ("team meeting", _u("1522071820081-009f0129c71c")),
        ("analytics dashboard", _u("1551288049-bebda4e38f71")),
    ],
    "blog": [
        ("writing coffee laptop", _u("1499750310107-5fef28a66643")),
        ("news papers", _u("1504711434969-e33886168f5c")),
        ("workspace desk", _u("1499951360447-b19be8fe80f5")),
    ],
}

TEMPLATE_CHECKLISTS = {
    "ecommerce": (
        "E-COMMERCE TEMPLATE - all sections required: sticky header "
        "(logo, search, wishlist count, cart count) > hero "
        "with featured product + Shop now > category chips/cards > "
        "deals section with live countdown timer > product grid "
        "(photo, badge, name, stars, price + old price, Add to "
        "Cart, wishlist heart) > product detail modal (qty, specs) "
        "> cart drawer (qty +/-, remove, subtotal, shipping, total) "
        "> checkout form (name, address, payment choice, Place "
        "order -> success + order number, orders saved on this device as guest) > "
        "trust row > footer with "
        "newsletter signup. Search + category filter + sort by "
        "price/rating all working."),
    "marketplace": (
        "DIGITAL SERVICES MARKETPLACE TEMPLATE - all required: "
        "sticky header (logo, search, cart count, account when auth "
        "included) > hero > category chips (the industries/services "
        "being SOLD are catalog categories only - never build a "
        "school/church management UI) > SERVICES CATALOG grid with "
        "6+ static service cards (photo/icon, title, category, "
        "description, price, rating, Add to Cart / View) > service "
        "detail modal/page > DIGITAL PRODUCTS grid 4+ cards > "
        "custom project request form with success + reference > "
        "cart drawer (qty, remove, totals) > checkout form -> "
        "order number, orders saved > admin dashboard view "
        "(manage service listings add/edit/delete, orders list, "
        "custom requests list) > footer. Search + category filter "
        "working. Catalog grids are NEVER empty."),
    "streaming": (
        "STREAMING TEMPLATE - all required: sticky header (logo, "
        "search, My List) > hero featured title with Watch "
        "Now + More Info > genre chips > Trending row > New "
        "Releases row > catalog grid (poster, title, year, rating, "
        "duration) > detail modal with sample video player > My "
        "> List saved on this device as guest > footer. Search "
        "+ genre filter working, Watch plays the sample video."),
    "restaurant": (
        "RESTAURANT TEMPLATE - all required: header (logo, nav, "
        "Reserve button) > hero with dish photo > menu "
        "categories > dish cards (photo, name, description, price, "
        "Add) > cart/order drawer with total > checkout/reservation "
        "form (date, time, guests) with success > about/chef "
        "section > reviews > opening hours + location > footer. "
        "Search + category filter working."),
    "blog": (
        "BLOG/NEWS TEMPLATE - all required: header (logo, nav "
        "categories, search, subscribe) > featured story hero > "
        "latest articles grid (photo, category badge, title, "
        "excerpt, author, date, read time) > article reader modal/"
        "view with full text > trending sidebar/list > newsletter "
        "signup with success > footer. Search + category filter "
        "working."),
    "portfolio": (
        "PORTFOLIO TEMPLATE - all required: header nav > hero "
        "(name, role, photo, CTA) > about > skills with bars > "
        "projects grid (photo, title, tags, detail modal) > "
        "services > testimonials > contact form with success > "
        "footer with socials."),
    "dashboard": (
        "DASHBOARD TEMPLATE - all required: sidebar/topbar nav > "
        "stat cards (value, change badge) > chart (inline SVG/canvas"
        " bars or line) > data table with search + sort > recent "
        "activity list > settings/profile form > auth login/logout "
        "> footer/status row."),
    "saas": (
        "SAAS LANDING TEMPLATE - all required: sticky nav (logo, "
        "features, pricing, FAQ, Get started) > gradient "
        "hero (badge, headline, CTAs, dashboard visual, stats row) "
        "> trust/logos row > features grid with icons > how it "
        "works 3 steps > pricing (Free/Pro/Team, monthly/yearly "
        "toggle, popular highlighted) > testimonials > FAQ "
        "accordion > final CTA + "
        "newsletter > multi-column footer."),
    "booking": (
        "BOOKING TEMPLATE - all required: sticky header (logo, "
        "nav, Book now) > hero photo + booking search "
        "(check-in, check-out, guests) > rooms/listings grid "
        "(photo, amenities, rating, price/night) > detail modal > "
        "booking form with nights x price total + confirmation "
        "number, bookings saved on this device as guest > amenities/features > "
        "reviews > gallery > FAQ > "
        "newsletter > footer. Search/filter by guests/price."),

    "business": ("BUSINESS TEMPLATE - all required: sticky nav > hero "
        "with office photo + stats > services grid > about/team > "
        "projects/case studies > testimonials > pricing/packages > "
        "FAQ > contact form with success > multi-column footer."),
    "church": ("CHURCH TEMPLATE - all required: nav > warm hero "
        "'Welcome Home' + Watch online > service times > ministries "
        "cards (kids/youth/women/men) > sermons list with sample "
        "video/audio player > events calendar list > giving/donate "
        "form with success > prayer request form > pastor/about > "
        "footer with location + contact."),
    "school": ("SCHOOL WEBSITE TEMPLATE - all required: nav > hero "
        "with students photo + Apply now > stats (students/teachers/"
        "results) > about/mission/vision > programs/classes grid > "
        "admissions steps + application form with success > news/"
        "events > gallery > testimonials (parents) > FAQ > footer."),
    "school_mgmt": ("SCHOOL MANAGEMENT APP - all required: login > "
        "sidebar dashboard (students/teachers/classes/fees stat "
        "cards + chart) > students table CRUD (add/edit/delete/"
        "search, saved) > teachers table > classes list > attendance "
        "marking > fees/payments list + record payment > reports > "
        "settings > logout. Role shown (admin/teacher)."),
    "church_mgmt": ("CHURCH MANAGEMENT APP - all required: login > "
        "dashboard (members/offerings/events stat cards + chart) > "
        "members table CRUD search > groups/ministries > events CRUD "
        "> offerings/tithes records + add > attendance > reports > "
        "settings > logout."),
    "hospital": ("HOSPITAL/CLINIC APP - all required: login > "
        "dashboard (patients/appointments/doctors stat cards + chart) "
        "> patients table CRUD search > appointments booking form + "
        "list with status > doctors list > departments > billing/"
        "invoices list > settings > logout. No real medical advice."),
    "crm": ("CRM APP - all required: login > dashboard (leads/deals/"
        "revenue stat cards + chart) > leads table CRUD search + "
        "status filter > deals pipeline columns (New/Contacted/Won/"
        "Lost, move deal) > customers list > tasks/reminders > "
        "reports > settings > logout."),
    "finance": ("FINANCE APP - all required: login > dashboard "
        "(balance/income/expenses stat cards + chart) > transactions "
        "table CRUD search + category filter > add income/expense "
        "form > budgets with progress bars > invoices list > reports "
        "> settings > logout. Money formatted."),
    "inventory": ("INVENTORY APP - all required: login > dashboard "
        "(products/stock value/low stock stat cards + chart) > "
        "products table CRUD search + category filter + stock badges "
        "> add/edit product form > suppliers list > stock movements "
        "list > low-stock alerts > reports > settings > logout."),
    "general": (
        "GENERAL TEMPLATE - all required: sticky header nav > hero "
        "with photo + CTA > features/services grid > gallery or "
        "items grid with detail modal > testimonials > pricing or "
        "info section if relevant > contact/booking form with "
        "success > footer with newsletter. Search/filter when "
        "there is a catalog."),
}

_TYPE_KEYWORDS = [
    ("school_mgmt", ("school management", "student management",
                     "manage students", "school system", "attendance system")),
    ("church_mgmt", ("church management", "manage members",
                     "church system", "tithe system")),
    ("hospital", ("hospital", "clinic", "patient", "doctor appointment",
                  "medical")),
    ("crm", ("crm", "leads", "sales pipeline", "customers management")),
    ("finance", ("finance app", "accounting", "expenses", "budget app",
                 "invoicing", "financial management")),
    ("inventory", ("inventory", "stock management", "warehouse")),
    ("church", ("church", "itorero", "sermon", "ministry", "pastor")),
    ("school", ("school website", "school", "academy", "ishuri",
                "university", "college website")),
    ("business", ("business website", "company website", "agency",
                  "consulting", "corporate")),
    ("ecommerce", ("shop", "store", "e-commerce", "ecommerce",
                   "buy", "cart", "product", "electronics",
                   "igurisha", "iduka")),
    ("streaming", ("movie", "film", "streaming", "watch", "cinema",
                   "series")),
    ("restaurant", ("restaurant", "food", "menu", "cafe", "coffee",
                    "burger", "pizza")),
    ("blog", ("blog", "news", "amakuru", "article", "magazine")),
    ("portfolio", ("portfolio", "resume", "cv ", "freelancer")),
    ("dashboard", ("dashboard", "admin", "analytics")),
    ("booking", ("booking", "hotel", "reserve a room", "reservation",
                 "guest house", "airbnb")),
    ("saas", ("saas", "landing page", "software", "app landing",
              "startup", "pricing plans")),
]

_IMAGE_KEYWORDS = [
    ("electronics", ("electronic", "phone", "laptop", "tv",
                     "headphone", "gadget", "computer", "tech")),
    ("movies", ("movie", "film", "streaming", "cinema")),
    ("food", ("restaurant", "food", "menu", "cafe", "burger",
              "pizza", "coffee")),
    ("football", ("football", "soccer", "umupira", "stadium")),
    ("fashion", ("fashion", "cloth", "shoe", "sneaker", "dress")),
    ("travel", ("travel", "hotel", "tour", "flight", "beach")),
    ("business", ("business", "company", "office", "agency",
                  "dashboard", "analytics", "finance")),
    ("blog", ("blog", "news", "amakuru", "article")),
]


def detect_build_type(prompt: str) -> str:
    return select_engine_plan(prompt)["template"]



# --- Production Engine Phase 1 (Isaac 2026-12-27) ---
# Honest scope: keyword-scored template/module selection + curated
# knowledge retrieval (NOT vector RAG), one provider generation with
# per-agent prompt sections, quality-gate self-repair retry.
PIPELINE_STAGES = ["Requirements", "Architecture", "UI/UX",
                   "Frontend", "Backend", "Database", "Security",
                   "Testing", "Repair", "Preview"]

MODULES = {
    "auth": ("login", "log in", "sign up", "signup", "create account",
             "user account", "register"),
    "payments": ("pay", "payment", "checkout", "fees", "tithe",
                 "offering", "donate", "giving", "invoice", "billing"),
    "crud_table": ("manage", "management", "table", "records",
                   "students", "members", "patients", "inventory",
                   "leads", "products list"),
    "charts": ("dashboard", "report", "analytics", "statistics",
               "chart", "finance"),
    "search_filter": ("search", "filter", "catalog", "list"),
    "booking": ("book", "booking", "appointment", "reservation",
                "reserve"),
    "notifications": ("notification", "reminder", "alert", "email"),
    "reports": ("report", "export", "print", "summary"),
}
MODULE_GUIDANCE = {
    "auth": "AUTH module: signup/login/logout, validation, wrong-password error, session, gated actions, hashed password in safe storage.",
    "payments": "PAYMENTS module: amount summary, payment method choice, confirm -> success + reference number, records saved locally (demo, no real charge).",
    "crud_table": "CRUD module: data table with search, add/edit/delete via modal form with validation, changes saved and reflected in stat cards.",
    "charts": "CHARTS module: inline SVG bar/line chart from the sample data, stat cards with change badges.",
    "search_filter": "SEARCH module: live search + category/status filter + sort, empty state message.",
    "booking": "BOOKING module: date/time form, availability/total calculation, confirmation number, bookings saved locally as guest unless auth is included.",
    "notifications": "NOTIFICATIONS module: toast messages for every action + notifications list/panel.",
    "reports": "REPORTS module: summary cards + printable report view (window.print) from current data.",
}

# Curated knowledge base: verified patterns retrieved by keyword.
KNOWLEDGE_BASE = [
    (("login", "sign up", "account", "auth"), "Safe demo auth pattern",
     "store users in safeStorage wrapper (try localStorage, catch -> memory); hash password with simple hash fn; session key; gate buttons; logout clears session only."),
    (("cart", "shop", "checkout", "store"), "Cart pattern",
     "cart array {id,qty}; drawer render() recomputes subtotal/shipping/total; qty +/- and remove; checkout validates form then order number + clear cart."),
    (("table", "manage", "records", "students", "members", "patients", "inventory", "leads"), "CRUD table pattern",
     "records array + renderTable(filter); modal form for add/edit with required-field validation; delete with confirm; persist via safeStorage; stat cards recomputed from records."),
    (("chart", "dashboard", "report", "analytics"), "Chart pattern",
     "inline SVG bars from data array with max scaling and labels; no external chart library (CSP blocks it)."),
    (("form", "contact", "apply", "register", "book"), "Form validation pattern",
     "preventDefault; check required + email regex + min lengths; inline error text; success toast + reset; never submit to network."),
    (("api", "fetch", "backend", "database"), "API-ready pattern",
     "wrap data access in api object (list/create/update/remove) backed by safeStorage now, so fetch() to the ZIP backend can replace it later; handle loading + error states."),
    (("video", "movie", "stream", "watch", "sermon"), "Video pattern",
     "modal with <video controls> sample MP4, poster image, close stops playback; My List per user."),
    (("search", "filter", "catalog"), "Search/filter pattern",
     "input event -> filter items by name+category; chips set active category; show count + empty state."),
]

def select_engine_plan(prompt: str):
    """Intelligent selection: score templates by keywords, combine
    modules, retrieve knowledge patterns. Returns dict."""
    # PR #90 root-cause fix: primary-objective classification first;
    # legacy keyword scoring only as fallback, and only over the
    # prompt with selling/catalog clauses stripped (a marketplace
    # selling school software is not a school management system).
    try:
        from .requirements import (analyze_requirements, classify,
                                   prompt_for_scoring)
    except Exception:
        from requirements import (analyze_requirements, classify,
                                  prompt_for_scoring)
    cls = classify(prompt or "")
    scoring_prompt = prompt_for_scoring(prompt or "")
    low = " " + scoring_prompt.lower() + " "
    scores = {}
    for kind, words in _TYPE_KEYWORDS:
        scores[kind] = sum(2 if " " in w else 1 for w in words if w in low)
    kind = cls["type"] or (max(scores, key=lambda k: scores[k])
                           if scores and max(scores.values())
                           else "general")
    spec = analyze_requirements(prompt or "", fallback_type=kind)
    kind = spec["app_type"]
    modules = [m for m, words in MODULES.items()
               if any(w in low for w in words)]
    try:
        from .auth_policy import auth_decision
    except Exception:
        from auth_policy import auth_decision
    if spec["subtype"] == "marketplace":
        for _m in ("search_filter", "payments"):
            if _m not in modules:
                modules.append(_m)
    auth = auth_decision(prompt, kind)
    if auth["included"] and "auth" not in modules:
        modules.append("auth")
    if not auth["included"]:
        modules = [m for m in modules if m != "auth"]
    knowledge = [(t, b) for words, t, b in KNOWLEDGE_BASE
                 if any(w in low for w in words)][:4]
    # Phase 02: master template engine (real source templates + manifests)
    master = None; composed = modules; added = []
    try:
        from .template_engine import select_template, compose_modules
    except Exception:
        try:
            from template_engine import select_template, compose_modules
        except Exception:
            select_template = compose_modules = None
    if select_template:
        m = select_template(prompt)
        if m:
            master = {k: v for k, v in m.items() if not k.startswith("_")}
            composed, added, _ = compose_modules(list(dict.fromkeys(modules + m.get("modules", []))))
            if not auth["included"]:
                composed = [x for x in composed
                            if x not in ("auth", "roles")]
    design = None; pages = []
    try:
        from .design_engine import select_style, PAGE_PLANS
    except Exception:
        try:
            from design_engine import select_style, PAGE_PLANS
        except Exception:
            select_style = PAGE_PLANS = None
    if select_style:
        st = select_style(scoring_prompt, kind)
        design = {"id": st["id"], "label": st["label"],
                  "reason": st["reason"], "dark": st["dark"],
                  "primary": st["primary"], "accent": st["accent"]}
        pages = list(spec.get("pages")
                     or PAGE_PLANS.get(kind, PAGE_PLANS["general"]))
        try:
            from .orchestrator import prune_pages as _prune
        except Exception:
            from orchestrator import prune_pages as _prune
        pages = _prune(pages, prompt, kind)
        if not auth["included"]:
            pages = [p for p in pages
                     if p.lower() not in ("login", "login/sign up")]
        elif not any(p.lower().startswith("login") for p in pages):
            pages = pages + ["Login/Sign up"]
    # Phase 04: hybrid knowledge retrieval + industry pack
    knowledge_ids = []; industry = None
    try:
        from .knowledge_engine import retrieve, industry_pack_for
    except Exception:
        try:
            from knowledge_engine import retrieve, industry_pack_for
        except Exception:
            retrieve = industry_pack_for = None
    if retrieve:
        knowledge_ids = [h["entry"]["id"] for h in retrieve(scoring_prompt)]
        pack = industry_pack_for(scoring_prompt)
        industry = pack["id"] if pack else None
        if spec["subtype"] == "marketplace":
            industry = "industry-retail"
    return {"template": kind, "subtype": spec["subtype"],
            "requirements": spec,
            "auth": auth, "modules": composed, "knowledge": knowledge,
            "knowledge_ids": knowledge_ids, "industry_pack": industry,
            "master_template": master, "modules_added_for_dependencies": added,
            "design": design, "pages": pages}

def blueprint_for(prompt: str, plan=None):
    try:
        from .orchestrator import build_blueprint
    except Exception:
        try:
            from orchestrator import build_blueprint
        except Exception:
            return None
    return build_blueprint(prompt, plan or select_engine_plan(prompt))


def engine_prompt_block(prompt: str) -> str:
    plan = select_engine_plan(prompt)
    lines = ["\n\nPRODUCTION ENGINE PLAN (follow every agent section):",
             "Selected template: " + plan["template"] + ((" (master: " + plan["master_template"]["id"] + " v" + plan["master_template"]["version"] + ", pages: " + ", ".join(plan["master_template"]["pages"]) + ")") if plan.get("master_template") else ""),
             "Modules: " + (", ".join(plan["modules"]) or "core"),
             ("AUTH DECISION: included (%s) - build working Sign up / "
              "Log in / Log out." % plan["auth"]["reason"]
              if plan.get("auth", {}).get("included") else
              "AUTH DECISION: NOT included (%s) - do NOT add Log in, "
              "Sign up, Create account, Log out or password fields; "
              "everything works as guest."
              % plan.get("auth", {}).get("reason", "not requested")),
             "Requirements agent: include every feature the user asked, nothing placeholder.",
             "Architecture agent: single-file app, sections in template order, data arrays at top of script.",
             "UI/UX agent: premium design system, mobile-first, loading/empty/error states.",
             "Frontend agent: all buttons/forms/filters working, static sample content first.",
             "Backend agent: data layer object ready for the ZIP Express API; demo storage now.",
             "Database agent: sample records shaped like tables (id + fields), saved locally (per user only when auth is included).",
             "Security agent: escape user text, validate inputs, no external scripts; hashed demo passwords only when auth is included.",
             "Testing agent: mentally click every button; no dead links, no broken JS.",
             "TEMPLATE CHECKLIST:\n" + TEMPLATE_CHECKLISTS.get(
                 plan.get("subtype") or plan["template"],
                 TEMPLATE_CHECKLISTS[plan["template"]])]
    for m in plan["modules"]:
        if m in MODULE_GUIDANCE: lines.append(MODULE_GUIDANCE[m])
    try:
        from .requirements import requirements_prompt_block
    except Exception:
        from requirements import requirements_prompt_block
    if plan.get("requirements"):
        lines.append(requirements_prompt_block(plan["requirements"]))
    try:
        from .design_engine import design_prompt_block
    except Exception:
        try:
            from design_engine import design_prompt_block
        except Exception:
            design_prompt_block = None
    if design_prompt_block:
        try:
            from .requirements import prompt_for_scoring as _pfs
        except Exception:
            from requirements import prompt_for_scoring as _pfs
        lines.append(design_prompt_block(_pfs(prompt), plan["template"]))
    block = ""
    try:
        from .knowledge_engine import context_block
    except Exception:
        try:
            from knowledge_engine import context_block
        except Exception:
            context_block = None
    if context_block:
        try:
            from .requirements import prompt_for_scoring as _pfs2
        except Exception:
            from requirements import prompt_for_scoring as _pfs2
        block, _ids = context_block(_pfs2(prompt))
    if block:
        lines.append(block)
    elif plan["knowledge"]:
        lines.append("KNOWLEDGE RETRIEVED (apply these verified patterns):")
        for title, body in plan["knowledge"]:
            lines.append("- %s: %s" % (title, body))
    blueprint = blueprint_for(prompt, plan)
    if blueprint:
        try:
            from .orchestrator import blueprint_prompt_block
        except Exception:
            from orchestrator import blueprint_prompt_block
        lines.append(blueprint_prompt_block(blueprint))
    return "\n".join(lines)

def template_catalog():
    master = []
    try:
        from .template_engine import catalog as _catalog
        master = _catalog()
    except Exception:
        try:
            from template_engine import catalog as _catalog
            master = _catalog()
        except Exception:
            master = []
    design = {}
    try:
        from .design_engine import design_catalog
        design = design_catalog()
    except Exception:
        try:
            from design_engine import design_catalog
            design = design_catalog()
        except Exception:
            design = {}
    knowledge = {}
    try:
        from .knowledge_engine import knowledge_catalog
        knowledge = knowledge_catalog()
    except Exception:
        try:
            from knowledge_engine import knowledge_catalog
            knowledge = knowledge_catalog()
        except Exception:
            knowledge = {}
    orchestration = {}
    try:
        from .orchestrator import agents_catalog
        orchestration = agents_catalog()
    except Exception:
        try:
            from orchestrator import agents_catalog
            orchestration = agents_catalog()
        except Exception:
            orchestration = {}
    backend = {}
    try:
        from .backend_engine import backend_catalog
        backend = backend_catalog()
    except Exception:
        try:
            from backend_engine import backend_catalog
            backend = backend_catalog()
        except Exception:
            backend = {}
    qa = {}
    try:
        from .qa_engine import qa_catalog
        qa = qa_catalog()
    except Exception:
        try:
            from qa_engine import qa_catalog
            qa = qa_catalog()
        except Exception:
            qa = {}
    deployment = {}
    try:
        from .deploy_engine import deployment_catalog
        deployment = deployment_catalog()
    except Exception:
        try:
            from deploy_engine import deployment_catalog
            deployment = deployment_catalog()
        except Exception:
            deployment = {}
    intelligence = {}
    try:
        from .intelligence_engine import intelligence_catalog
        intelligence = intelligence_catalog()
    except Exception:
        try:
            from intelligence_engine import intelligence_catalog
            intelligence = intelligence_catalog()
        except Exception:
            intelligence = {}
    return {"templates": sorted(TEMPLATE_CHECKLISTS.keys()),
            "intelligence": intelligence,
            "deployment": deployment,
            "qa": qa,
            "backend": backend,
            "orchestration": orchestration,
            "design": design,
            "master_templates": master,
            "modules": sorted(MODULES.keys()),
            "knowledge_patterns": len(KNOWLEDGE_BASE),
            "knowledge": knowledge,
            "pipeline": PIPELINE_STAGES}

def image_library_for(prompt: str) -> str:
    low = " " + (prompt or "").lower() + " "
    chosen = []
    for cat, words in _IMAGE_KEYWORDS:
        if any(w in low for w in words):
            chosen.append(cat)
    if not chosen:
        chosen = ["business", "blog"]
    lines = []
    for cat in chosen[:2]:
        for label, url in IMAGE_LIBRARY[cat]:
            lines.append("- %s (%s): %s" % (label, cat, url))
    return "\n".join(lines)


COMPACT_SUFFIX = """
COMPACT RETRY: the previous attempt did not finish. Build the SAME
site but much leaner: 10000-12000 characters total, 8 sample items,
very short grouped CSS, minimal JS, only the features the user
explicitly asked for (keep login/logout if asked). It MUST end
with </html> - a complete smaller site beats a truncated big one.
"""

LEAN_SUFFIX = """
FINAL LEAN RETRY: two attempts did not finish. Build the SAME site
at its smallest complete size: 8000-10000 characters total, 6 sample
items, one short <style> block, minimal JS, no optional sections
(testimonials/FAQ/newsletter) unless the user explicitly asked for
them, but keep every explicitly requested feature working. Reply
with ONLY the HTML document and it MUST end with </html>.
"""

log = logging.getLogger("kodra.build")

# Distinct, honest failure kinds (PR #102). Isaac's screenshot showed
# one collapsed "busy - tap Allow build" message in Auto Build, where
# there is no Allow button, for what could have been capacity, a
# timeout, or the quality gate. Each kind gets its own user-safe
# message (no provider names, no Allow wording - the UI shows a
# Retry build button in Auto and Allow in Plan First) and the real
# reason is logged server-side per attempt.
BUILD_FAILURE_MESSAGES = {
    "capacity": (
        "Kodra's building capacity is full right now, so your app "
        "was not built. Your credits were not charged. Tap Retry "
        "build in a minute - your prompt is saved."),
    "timeout": (
        "That build took too long and stopped before finishing, so "
        "your app was not built. Your credits were not charged. "
        "Tap Retry build and Kodra will try a smaller, faster "
        "version - your prompt is saved."),
    "incomplete": (
        "Kodra generated an incomplete app, so it was not saved as "
        "a finished build. Your credits were not charged. Tap "
        "Retry build and Kodra will repair the missing parts - "
        "your prompt is saved."),
    "invalid": (
        "Kodra could not finish that build. Your credits were not "
        "charged. Tap Retry build, or describe a slightly smaller "
        "site - your prompt is saved."),
}

_CAPACITY_MARKERS = ("429", "503", "502", "504", "quota",
                     "rate limit", "rate_limit", "overloaded",
                     "unavailable", "high demand", "capacity",
                     "resource_exhausted", "resource exhausted",
                     "too many requests", "cooling down", "busy")
_TIMEOUT_MARKERS = ("timeout", "timed out", "deadline exceeded",
                    "taking longer")


def classify_build_failure(text: str) -> str:
    """Map one internal failure reason to a user-safe kind."""
    low = (text or "").lower()
    if any(k in low for k in _TIMEOUT_MARKERS):
        return "timeout"
    if any(k in low for k in _CAPACITY_MARKERS):
        return "capacity"
    return "incomplete"


def classify_provider_failure(exc: BaseException) -> str:
    """Classify a provider-chain failure. The chain attaches every
    brain's failure (server-side only); when brains failed for
    different reasons, capacity wins over timeout because waiting
    and retrying is the actionable next step either way, and the
    mixed reasons are logged in full."""
    failures = getattr(exc, "failures", None) or []
    kinds = [classify_build_failure(str(err))
             for _name, err in failures if err]
    if not kinds:
        return classify_build_failure(str(exc))
    if "capacity" in kinds:
        return "capacity"
    if "timeout" in kinds:
        return "timeout"
    return "incomplete"


class BuildFailed(ValueError):
    """Build could not finish. kind is one of capacity / timeout /
    incomplete / invalid (legacy "busy" maps to capacity). Message
    is always user-safe; reasons are logged server-side only."""

    def __init__(self, kind: str):
        self.kind = "capacity" if kind == "busy" else kind
        if self.kind not in BUILD_FAILURE_MESSAGES:
            self.kind = "invalid"
        super().__init__(BUILD_FAILURE_MESSAGES[self.kind])


def build_messages(prompt: str,
                   current_html: Optional[str] = None,
                   memory: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
    if current_html:
        user = (
            "Update this existing single-file website/app according to "
            "the request. Return the COMPLETE updated HTML document "
            "only, keeping what already works.\n\nRequest: "
            + prompt.strip()
            + "\n\nCURATED IMAGE LIBRARY (replace any wrong/"
              "random photos with these, matched to each item):\n"
            + image_library_for(prompt)
            + memory_prompt_block(memory)
            + "\n\nCurrent HTML:\n" + current_html[:60000])
    else:
        user = ("Build this website/app:\n\n" + prompt.strip()
                + engine_prompt_block(prompt)
                + "\n\nCURATED IMAGE LIBRARY (use only these, "
                  "matched to each item; append "
                  "?auto=format&fit=crop&w=800&q=80):\n"
                + image_library_for(prompt))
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
    r"restaurant|menu|gallery|portfolio|listing|hotel|recipe|"
    r"marketplace|services|digital products", re.I)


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
    # Phase 03 visual QA: static checks, issues feed self-repair.
    try:
        from .design_engine import visual_qa
    except Exception:
        try:
            from design_engine import visual_qa
        except Exception:
            visual_qa = None
    if visual_qa:
        problems.extend(visual_qa(doc))
    # PR #90 hard failures: unsafe innerHTML + empty catalogue
    # (SkillNova). These feed SELF-REPAIR and block publish.
    try:
        from .qa_engine import empty_catalogue_sections, unsafe_innerhtml
    except Exception:
        try:
            from qa_engine import (empty_catalogue_sections,
                                   unsafe_innerhtml)
        except Exception:
            empty_catalogue_sections = unsafe_innerhtml = None
    if unsafe_innerhtml and unsafe_innerhtml(doc):
        problems.append(
            "security: innerHTML assigned interpolated data - "
            "replace with createElement + textContent or pass "
            "every interpolated value through escapeHtml()")
    if empty_catalogue_sections:
        for section in empty_catalogue_sections(doc):
            problems.append(
                "empty catalogue section: %s has a heading but "
                "fewer than 3 items - render 6+ real items as "
                "static HTML cards" % section)
    # Rich content: a missing minor signal (one auth label, search,
    # video tag, a couple of cards) must not reject an otherwise
    # complete site - that turned good builds into "busy" for Isaac.
    # Hard failures above (empty body, broken JS) still reject.
    rich = len(main_text) >= 600 and len(visible) >= 1000
    minor: List[str] = []
    p = (prompt or "").lower()
    try:
        from .auth_policy import auth_decision, auth_ui_present
    except Exception:
        from auth_policy import auth_decision, auth_ui_present
    auth = auth_decision(prompt, detect_build_type(prompt)
                         if prompt else "general")
    if not auth["included"] and prompt and auth_ui_present(doc):
        # Hard problem (feeds SELF-REPAIR): Isaac - not every
        # website/app should come with login/create account.
        problems.append(
            "login/signup present but not requested (%s); remove "
            "all auth UI and make it work as guest" % auth["reason"])
    if auth["included"]:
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
                   current_html: Optional[str] = None,
                   memory: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """Provider completion -> {title, html}, bounded retries.

    Big sites truncate (output cap), hit free-capacity limits, or
    time out, which used to surface as one generic "busy" failure.
    Now: attempt 1 normal, attempt 2 compact + SELF-REPAIR (the
    chain falls through every configured brain, OpenRouter free
    included), and - only when the first two failed fast enough
    that the gateway deadline still leaves room - attempt 3 lean.
    A truncated-but-usable document is kept as salvage. Final
    failure raises BuildFailed with the distinct kind of the last
    attempt (capacity / timeout / incomplete); every attempt's
    reason is logged server-side."""
    log.warning("kodra build pipeline stages=%s template=%s modules=%s",
                ">".join(PIPELINE_STAGES),
                select_engine_plan(prompt)["template"],
                ",".join(select_engine_plan(prompt)["modules"]) or "core")
    blueprint = blueprint_for(prompt)
    salvage: Optional[str] = None
    last_reason = "no attempt"
    last_kind = "invalid"
    quality_note = ""
    attempts_done = 0
    started = time.monotonic()
    try:
        extra_deadline = float(os.environ.get(
            "KODRA_BUILD_EXTRA_ATTEMPT_DEADLINE_SECONDS", "110"))
    except ValueError:
        extra_deadline = 110.0
    for attempt in range(3):
        if attempt == 2 and time.monotonic() - started > extra_deadline:
            log.warning(
                "kodra build lean attempt skipped elapsed=%.1fs "
                "deadline=%.0fs last_kind=%s",
                time.monotonic() - started, extra_deadline, last_kind)
            break
        attempts_done = attempt + 1
        system = SYSTEM_PROMPT if attempt == 0 else (
            SYSTEM_PROMPT
            + (COMPACT_SUFFIX if attempt == 1 else LEAN_SUFFIX)
            + quality_note)
        try:
            text = provider.complete(
                system, build_messages(prompt, current_html, memory))
        except Exception as e:  # ProviderError + surprises; chain tried all
            last_kind = classify_provider_failure(e)
            failures = getattr(e, "failures", None) or []
            detail = "; ".join("%s: %s" % (name, str(err)[:160])
                                for name, err in failures) \
                or str(e)[:300]
            last_reason = "%s: %s" % (type(e).__name__, detail)
            quality_note = (
                "\nSELF-REPAIR: the previous attempt produced no "
                "document. Reply with ONLY the complete HTML "
                "document, compact, ending with </html>.")
            log.warning(
                "kodra build attempt=%d failed kind=%s reason=%s",
                attempt + 1, last_kind, last_reason)
            continue
        doc = extract_html(text)
        if doc is None:
            # Empty / prose-only reply: generation incomplete, not
            # capacity. Next attempt is told exactly that.
            last_kind = "incomplete"
            last_reason = "no usable html (%d chars)" % len(text or "")
            quality_note = (
                "\nSELF-REPAIR: the previous reply contained no "
                "usable HTML document. Reply with ONLY the complete "
                "HTML document, compact, static content in the "
                "body, ending with </html>. No explanation.")
            log.warning(
                "kodra build attempt=%d incomplete kind=%s reason=%s",
                attempt + 1, last_kind, last_reason)
            continue
        # PR #103: deterministic auto-repair BEFORE delivery -
        # broken anchors / duplicate ids / unsafe innerHTML /
        # alt+labels / dead nav buttons are fixed mechanically
        # (free, verified) instead of reaching the user as a
        # manual Repair task or a publish blocker.
        try:
            from .auto_repair import auto_repair
        except Exception:
            try:
                from auto_repair import auto_repair
            except Exception:
                auto_repair = None
        repair_fixes = []
        if auto_repair:
            doc, repair_fixes = auto_repair(doc, blueprint)
            if repair_fixes:
                log.warning("kodra build auto-repair fixes=%s",
                            "; ".join(repair_fixes[:8]))
        problems = validate_build_html(doc, prompt)
        report = None
        if blueprint:
            try:
                from .orchestrator import completeness
            except Exception:
                from orchestrator import completeness
            report = completeness(doc, blueprint)
            # Missing a critical blueprint page = not complete:
            # feed self-repair, never present as success.
            problems = problems + [
                "blueprint critical page missing: " + name
                for name in report["missing_critical"]]
        # Phase 07 QA: critical QA failures (e.g. embedded secret)
        # reject like other gate failures; major QA findings join
        # the SELF-REPAIR note when a retry already happens, so a
        # heuristic never turns a good build "busy" on its own.
        qa_report = None
        qa_major: List[str] = []
        try:
            from .qa_engine import qa_problems, run_qa
        except Exception:
            try:
                from qa_engine import qa_problems, run_qa
            except Exception:
                run_qa = None
        if run_qa:
            try:
                qa_report = run_qa(doc, blueprint)
                problems = problems + [
                    x for x in qa_problems(qa_report)
                    if "js-syntax" not in x
                    and "missing" not in x.lower()]
                qa_major = qa_problems(qa_report, ("major",))
            except Exception:
                qa_report = None
        if not problems and _is_complete(text):
            if attempt:
                log.warning("kodra build recovered on compact retry")
            return {"title": title_from_html(doc), "html": doc,
                    "attempts": attempt + 1, "qa": qa_report,
                    "auto_repair_fixes": repair_fixes,
                    "blueprint": blueprint, "completeness": report}
        if not problems and len(_main_visible_text(doc)) >= 600:
            # Truncated after rich static content and valid JS:
            # accept the salvage now instead of spending a second
            # provider call (and ~a minute) chasing </html>.
            log.warning(
                "kodra build accepting rich salvaged document "
                "(%d chars)", len(doc))
            return {"title": title_from_html(doc), "html": doc,
                    "attempts": attempt + 1, "qa": qa_report,
                    "auto_repair_fixes": repair_fixes,
                    "blueprint": blueprint, "completeness": report}
        if problems:
            # Broken/empty document: never save/publish it as
            # success. Retry compact with the problems named. This
            # is generation incomplete - never report it as
            # capacity/busy (PR #102).
            last_kind = "incomplete"
            last_reason = "quality gate: " + "; ".join(problems)
            solutions = []
            try:
                from .knowledge_engine import error_solutions_for
            except Exception:
                try:
                    from knowledge_engine import error_solutions_for
                except Exception:
                    error_solutions_for = None
            if error_solutions_for:
                solutions = error_solutions_for(problems)
            quality_note = (
                "\nSELF-REPAIR (Testing agent failed, Repair agent): fix exactly these errors: "
                + "; ".join(problems)
                + ". Render all sample items as static HTML, keep "
                "the JavaScript valid, and include every requested "
                "feature visibly in the page body."
                + (("\nQA FINDINGS (also fix):\n"
                    + "\n".join("- " + x for x in qa_major[:6]))
                   if qa_major else "")
                + (("\nVERIFIED ERROR SOLUTIONS (apply):\n"
                    + "\n".join("- " + x for x in solutions))
                   if solutions else ""))
        else:
            # Truncated but passes the gate: keep as salvage while
            # the compact retry tries for a complete document.
            salvage = doc
            last_kind = "incomplete"
            last_reason = "truncated document salvaged (%d chars)" % len(doc)
        log.warning(
            "kodra build attempt=%d incomplete kind=%s reason=%s",
            attempt + 1, last_kind, last_reason)
    if salvage is not None:
        log.warning("kodra build returning salvaged document")
        report = None
        if blueprint:
            try:
                from .orchestrator import completeness
            except Exception:
                from orchestrator import completeness
            report = completeness(salvage, blueprint)
        return {"title": title_from_html(salvage), "html": salvage,
                "attempts": attempts_done, "blueprint": blueprint,
                "completeness": report}
    log.warning(
        "kodra build failed attempts=%d kind=%s elapsed=%.1fs "
        "reason=%s", attempts_done, last_kind,
        time.monotonic() - started, last_reason)
    raise BuildFailed(last_kind)


def project_memory(prompt: str, previous: Optional[Dict[str, Any]] = None):
    """Phase 04 project memory: requirements/template/style/modules/
    features, isolated inside the owner's project record. No private
    code is used for broader learning."""
    plan = select_engine_plan(prompt)
    prev = previous or {}
    history = list(prev.get("history") or [])[-9:]
    history.append(prompt[:500])
    return {
        "requirements": prev.get("requirements") or prompt,
        "template": plan["template"],
        "master_template": (plan["master_template"] or {}).get("id"),
        "style": (plan.get("design") or {}).get("id"),
        "modules": plan["modules"],
        "auth": plan.get("auth"),
        "pages": plan.get("pages") or [],
        "industry_pack": plan.get("industry_pack"),
        "knowledge_ids": plan.get("knowledge_ids") or [],
        "history": history,
        "requirements_spec": {
            k: (plan.get("requirements") or {}).get(k) for k in
            ("objective", "app_type", "subtype", "industry",
             "incidental_industries", "features", "pages",
             "acceptance_criteria")},
    }


def memory_prompt_block(memory: Optional[Dict[str, Any]]) -> str:
    if not memory:
        return ""
    return ("\n\nPROJECT MEMORY (preserve every working feature; "
            "change only what the request asks): template=%s style=%s "
            "modules=%s pages=%s original requirements: %s" % (
                memory.get("template"), memory.get("style"),
                ",".join(memory.get("modules") or []),
                ",".join(memory.get("pages") or []),
                (memory.get("requirements") or "")[:800]))


PROJECT_TYPES = ("auto", "website", "application", "import")


def project_type_label(record: Dict[str, Any]) -> str:
    kind = str(record.get("project_type") or "").lower()
    if kind in ("website", "application"):
        return kind
    template = str((record.get("memory") or {}).get("template") or "")
    if any(k in template for k in ("mgmt", "dashboard", "crm",
                                   "finance", "inventory", "hospital",
                                   "school", "church_mgmt", "saas")):
        return "application"
    prompt = (record.get("prompt") or "").lower()
    if any(k in prompt for k in ("management system", "dashboard",
                                 "crm", "admin panel", " app")):
        return "application"
    return "website"


LIFECYCLE_STATES = ("not_started", "planning", "generating",
                    "building", "testing", "ready", "needs_repair",
                    "publishing", "published", "deployment_failed")


def is_generated(record: Dict[str, Any]) -> bool:
    """Only actual generated/imported source may be validated,
    scored, repaired or published (PR #101 lifecycle fix)."""
    return bool((record.get("html") or "").strip())


def project_status(record: Dict[str, Any]) -> str:
    """Lifecycle derived from real record state: never a fake
    progress state. An ungenerated app is Not started - it is not
    a failed build, so no quality score/repair/publish applies.
    Published wins; a stored readiness verdict or the quality
    gate decides Ready vs Needs repair for generated apps."""
    if record.get("deleted_at"):
        return "deleted"
    if record.get("archived"):
        return "archived"
    if record.get("published") and record.get("public_slug"):
        return "published"
    if not is_generated(record):
        return "not_started"
    cached = record.get("readiness_status")
    if cached in ("ready", "needs_repair"):
        return cached
    problems = validate_build_html(record.get("html") or "",
                                   record.get("prompt") or "")
    return "needs_repair" if problems else "ready"


def slugify_title(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-",
                  (title or "").lower()).strip("-")[:48].strip("-")
    return slug or "kodra-project"


CUSTOM_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
RESERVED_SLUGS = {"api", "app", "admin", "pricing", "terms",
                  "privacy", "support", "login", "signup", "p",
                  "kodra", "www"}


def valid_custom_slug(slug: str) -> bool:
    return bool(CUSTOM_SLUG_RE.match(slug or "")) \
        and slug not in RESERVED_SLUGS and "--" not in slug


def new_project(user_id: str, title: str, prompt: str,
                doc: str, project_type: str = "auto",
                title_custom: bool = False) -> Dict[str, Any]:
    now = time.time()
    return {
        "id": uuid.uuid4().hex,
        "user_id": user_id,
        "title": title,
        "title_custom": bool(title_custom),
        "project_type": (project_type if project_type in
                         PROJECT_TYPES else "auto"),
        "prompt": prompt,
        "description": "",
        "html": doc,
        "memory": project_memory(prompt) if prompt else {},
        "created_at": now,
        "updated_at": now,
        "published": False,
        "public_slug": None,
        "deleted_at": None,
        "readiness_status": None,
    }


def new_empty_project(user_id: str, title: str,
                      project_type: str = "auto") -> Dict[str, Any]:
    """Empty draft created from New Project: real persistent record,
    no build credits charged until the user actually builds."""
    title = (title or "").strip()[:120] or "Untitled project"
    return new_project(user_id, title, "", "",
                       project_type=project_type, title_custom=True)


def _project_description(record: Dict[str, Any]) -> str:
    prompt = " ".join((record.get("prompt") or "").split())
    if prompt:
        return prompt[:140] + ("…" if len(prompt) > 140 else "")
    if not is_generated(record):
        return "Not started yet - describe what to build."
    return "Built with Kodra."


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
        "memory": {k: (record.get("memory") or {}).get(k) for k in
                   ("template", "style", "modules", "industry_pack")},
        "versions_count": len(record.get("versions") or []),
        "archived": bool(record.get("archived")),
        "project_type": project_type_label(record),
        "status": project_status(record),
        "lifecycle": project_status(record),
        "generated": is_generated(record),
        "description": (record.get("description")
                        or _project_description(record)),
        "has_html": is_generated(record),
        # Owner-only view: the slug is shown so the publish dialog
        # can prefill it; the public path stays published-only.
        "slug": record.get("public_slug"),
        "proposed_slug": (record.get("public_slug")
                          or slugify_title(record.get("title") or "")),
    }
    try:
        from .orchestrator import public_versions
    except Exception:
        try:
            from orchestrator import public_versions
        except Exception:
            public_versions = None
    if public_versions:
        out["versions"] = public_versions(record)
    if include_html:
        out["html"] = record.get("html") or ""
        # Owner workspace only: the last failed build's prompt, so
        # Retry build survives a refresh (PR #102). The project
        # itself stays Not started / unchanged on failure.
        out["last_build_prompt"] = record.get("last_build_prompt") or ""
        out["last_build_error_kind"] = (
            record.get("last_build_error_kind") or None)
    return out


# PR #103 root cause: custom slugs like "kimu"/"my-site" passed
# publish validation (3-64 chars) but failed this 8+ regex at
# /p/<slug>, so the published site returned "Site not found".
SLUG_RE = re.compile(
    r"^(?:[a-z0-9][a-z0-9-]{1,62}[a-z0-9]|[A-Za-z0-9_-]{8,64})$")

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


def publish_health(record: Dict[str, Any]) -> List[str]:
    """Pre-publish health check on the actual artifact: complete
    index document, resolvable slug, no localhost/placeholder
    assets. [] means healthy."""
    problems = []
    doc = record.get("html") or ""
    if not doc.strip():
        return ["nothing built yet"]
    if "</html>" not in doc.lower():
        problems.append("index document is truncated (no </html>)")
    slug = record.get("public_slug") or ""
    if slug and not SLUG_RE.match(slug):
        problems.append("published URL slug would not resolve")
    for src in re.findall(r"(?:src|href)=['\"]([^'\"]+)", doc):
        if src.startswith(("http://localhost", "http://127.0.0.1",
                           "https://example.com",
                           "https://placeholder")):
            problems.append("placeholder/local asset: " + src[:60])
            break
    return problems


def publish_project(record: Dict[str, Any],
                    slug: Optional[str] = None) -> Dict[str, Any]:
    if slug:
        record["public_slug"] = slug
    elif not record.get("public_slug"):
        record["public_slug"] = new_public_slug()
    record["published"] = True
    record["readiness_status"] = "ready"
    # Deployment snapshot: /p/<slug> serves THIS version until a
    # successful republish, so edits or a failed update never
    # break the live site (PR #103).
    record["published_html"] = record.get("html") or ""
    record["published_at"] = time.time()
    record["published_version"] = int(
        record.get("published_version") or 0) + 1
    record["updated_at"] = time.time()
    return record


def unpublish_project(record: Dict[str, Any]) -> Dict[str, Any]:
    record["published"] = False
    record["updated_at"] = time.time()
    return record
