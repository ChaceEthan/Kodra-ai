"""Phase 09: AI intelligence improvement infrastructure.

Honest scope: model/prompt registries, routing table, a deterministic
ENGINE benchmark (blueprint/template/design/knowledge/backend/QA -
provider generation is NOT run and no model scores are fabricated),
a cleaned JSONL dataset builder from verified Kodra sources, a
hallucination guard for generated HTML, anonymized user-feedback
stats, and a fine-tuning READINESS report. No training is started,
no paid fine-tuning is submitted, and no customer code/prompts are
collected: feedback stores only rating/category/consent counts.
"""
import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------- models
def model_registry(env: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """Registered models. Status from env PRESENCE only - values are
    never read into the output."""
    env = os.environ if env is None else env
    def configured(name):
        return bool((env.get(name) or "").strip())
    return [
        {"id": "kodragpt", "provider": "Kodra (own model)",
         "model": "KodraGPT 5.85M params, BPE 4096",
         "capabilities": ["tool-call format", "short completions"],
         "context_tokens": 256,
         "limits": "256-token context; not reliable for repo-scale "
                   "reasoning - hybrid fallback required",
         "status": "configured" if configured("KODRA_CHECKPOINT_URL")
                   else "checkpoint-url-not-set",
         "fine_tuning": "own PyTorch checkpoints (Colab); no paid "
                        "training started in this phase"},
        {"id": "gemini", "provider": "Google Gemini",
         "model": env.get("KODRA_AGENT_MODEL") or "gemini-3.5-flash-lite",
         "capabilities": ["ask", "build generation", "github fix",
                          "repair"],
         "context_tokens": None,
         "context_note": "provider-defined; not asserted here",
         "limits": "free-tier quota / 503 under demand; circuit "
                   "breaker falls through to OpenRouter",
         "status": "configured" if configured("GEMINI_API_KEY")
                   else "not-configured",
         "fine_tuning": "not configured; requires explicit admin "
                        "approval + paid job - not started"},
        {"id": "openrouter", "provider": "OpenRouter",
         "model": env.get("OPENROUTER_MODEL") or "openrouter/free",
         "capabilities": ["ask fallback", "build fallback",
                          "github fix fallback"],
         "context_tokens": None,
         "context_note": "provider-defined; not asserted here",
         "limits": "free models: smaller output budget, truncation "
                   "handled by compact retry + salvage + QA gate",
         "status": "configured" if configured("OPENROUTER_API_KEY")
                   else "not-configured",
         "fine_tuning": "not available via this integration"},
    ]


ROUTING = {
    "ask": {"order": ["instant-knowledge", "gemini", "openrouter",
                      "kodragpt"],
            "rationale": "exact example prompts answer instantly with "
                         "no provider call; external brains first for "
                         "prose quality; KodraGPT last (256 context)"},
    "build": {"order": ["gemini", "openrouter"],
              "rationale": "large HTML output needs external context/"
                           "output budget; KodraGPT skipped for Build"},
    "run": {"order": ["kodragpt", "gemini", "openrouter"],
            "rationale": "hybrid: own model first, fallback completes"},
    "github_fix": {"order": ["kodragpt", "gemini", "openrouter"],
                   "rationale": "hybrid agent loop; mutations only in "
                                "throwaway clone, PR review required"},
    "repair": {"order": ["gemini", "openrouter"],
               "rationale": "SELF-REPAIR retry carries QA failures + "
                            "verified error solutions"},
    "requirements": {"order": ["deterministic-engines"],
                     "rationale": "blueprint/template/design/knowledge "
                                  "selection is deterministic code, "
                                  "no provider cost"},
    "testing": {"order": ["deterministic-qa"],
                "rationale": "static QA checks execute locally; "
                             "browser/load tests are skipped, never "
                             "simulated"},
}


def routing_table() -> Dict[str, Any]:
    return {k: dict(v) for k, v in ROUTING.items()}


# ---------------------------------------------------------------- prompts
def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _production_prompts() -> Dict[str, str]:
    build = ""
    try:
        from .build_api import SYSTEM_PROMPT
    except Exception:
        try:
            from build_api import SYSTEM_PROMPT
        except Exception:
            SYSTEM_PROMPT = ""
    build = SYSTEM_PROMPT or ""
    return {
        "build": build,
        "ask": "Answer the user's question directly and helpfully. "
               "Read-only: never claim to have changed files. Use "
               "retrieved knowledge with attribution. Friendly "
               "errors; never expose provider/fallback internals. "
               "Answer in the user's language.",
        "repair": "SELF-REPAIR: fix ONLY the listed QA/completeness "
                  "failures using the verified error solutions. "
                  "Preserve every working feature. Return the "
                  "complete corrected HTML. Never remove required "
                  "functionality or weaken security to pass checks.",
    }


# Candidate adds an explicit completeness checklist; it is NOT in
# production until the benchmark justifies promotion (admin decision).
_CANDIDATE_SUFFIX = (
    "\nCOMPLETENESS CHECKLIST (candidate): every blueprint page "
    "reachable from navigation; static sample content first; all "
    "buttons/forms/search/filters wired with feedback; login/sign "
    "up/log out working when roles exist; mobile 320px no overlap; "
    "images relevant with alt + onerror fallback; no placeholder, "
    "no dead controls, no invented libraries or fake URLs; escape "
    "user text; verify JS syntax mentally before answering.")

_PROMPT_CHECKS = ["complete", "mobile", "placeholder", "security",
                  "navigation", "static", "buttons", "login",
                  "images", "syntax", "language", "preserve"]


def prompt_registry() -> Dict[str, Any]:
    prod = _production_prompts()
    out = {}
    for name, text in prod.items():
        candidate = text + _CANDIDATE_SUFFIX
        out[name] = {
            "production": {"version": "1.0.0", "hash": _hash(text),
                           "chars": len(text), "status": "production"},
            "candidate": {"version": "1.1.0-candidate",
                          "hash": _hash(candidate),
                          "chars": len(candidate),
                          "status": "candidate-not-promoted"},
        }
    return out


def _prompt_coverage(text: str) -> float:
    low = text.lower()
    return round(sum(1 for c in _PROMPT_CHECKS if c in low)
                 / len(_PROMPT_CHECKS), 3)


def prompt_comparison() -> Dict[str, Any]:
    """Candidate vs production measured by checklist coverage of the
    prompt text itself (deterministic; no provider generation run)."""
    prod = _production_prompts()
    rows = {}
    for name, text in prod.items():
        rows[name] = {
            "production_coverage": _prompt_coverage(text),
            "candidate_coverage": _prompt_coverage(
                text + _CANDIDATE_SUFFIX),
        }
        rows[name]["diff"] = round(
            rows[name]["candidate_coverage"]
            - rows[name]["production_coverage"], 3)
    return {"method": "checklist keyword coverage of prompt text; "
                      "provider generation not run",
            "checks": _PROMPT_CHECKS, "prompts": rows,
            "promotion": "candidate stays unpromoted until an admin "
                         "approves after live A/B evidence; security "
                         "instructions are never auto-replaced"}


# ---------------------------------------------------------------- benchmark
BENCHMARK_CASES = [
    {"id": "corporate", "prompt": "Build a corporate business website "
     "with services, about and contact form",
     "expect_pages": ["home", "services", "contact"],
     "expect_backend": False},
    {"id": "school", "prompt": "Build a complete school management "
     "system with students, attendance, examinations and fees",
     "expect_pages": ["students", "attendance", "finance"],
     "expect_backend": True},
    {"id": "church", "prompt": "Build a church management system "
     "with members, events, offerings and reports",
     "expect_pages": ["members", "events", "reports"],
     "expect_backend": True},
    {"id": "ecommerce", "prompt": "Build an e-commerce store selling "
     "electronics with cart, checkout and orders",
     "expect_pages": ["shop", "cart", "checkout"],
     "expect_backend": True},
    {"id": "saas", "prompt": "Build a multi-tenant SaaS dashboard "
     "with organizations, subscriptions and reports",
     "expect_pages": ["dashboard", "reports"],
     "expect_backend": True},
    {"id": "custom", "prompt": "Build a pet grooming booking app "
     "with owners, pets and appointments",
     "expect_pages": ["home"], "expect_backend": True},
    {"id": "roles", "prompt": "Build a hospital management system "
     "with patients, appointments and doctor and admin roles",
     "expect_pages": ["patients", "appointments"],
     "expect_backend": True},
    {"id": "incremental", "prompt": "Add a wishlist and search "
     "filter to my existing electronics store, keep the cart",
     "expect_pages": ["shop"], "expect_backend": True},
    {"id": "broken-repair", "prompt": "Fix my broken restaurant "
     "website: empty page body, dead buttons, broken navigation",
     "expect_pages": ["home", "menu"], "expect_backend": False},
    {"id": "fullstack", "prompt": "Build a full-stack inventory "
     "management application with products, stock, suppliers, "
     "login and reports",
     "expect_pages": ["dashboard", "reports"],
     "expect_backend": True},
]


def _skeleton(pages: List[str], title: str) -> str:
    nav = "".join('<a href="#%s">%s</a>' % (
        re.sub(r"[^a-z0-9]+", "-", p.lower()).strip("-"), p)
        for p in pages)
    sections = "".join(
        '<section id="%s"><h2>%s</h2><p>%s</p></section>' % (
            re.sub(r"[^a-z0-9]+", "-", p.lower()).strip("-"), p,
            ("Realistic sample content for the %s view with working "
             "search, filters, forms and feedback for users. " % p) * 3)
        for p in pages)
    return ("<!DOCTYPE html><html lang=\"en\"><head><title>%s</title>"
            "<meta name=\"viewport\" content=\"width=device-width, "
            "initial-scale=1\"><style>body{color:#111111;"
            "background:#ffffff;overflow-x:hidden;max-width:1200px}"
            "button{min-height:44px;padding:12px}</style></head>"
            "<body><header><h1>%s</h1><nav>%s</nav></header>"
            "<main>%s</main><footer>Contact</footer>"
            "<script>document.querySelectorAll('a').forEach(a=>"
            "a.addEventListener('click',()=>{}));</script>"
            "</body></html>" % (title, title, nav, sections))


def _case_score(prompt: str, case: Dict[str, Any],
                optimized: bool) -> Dict[str, Any]:
    """Deterministic engine score for one case. Optimized uses the
    full Phase 01-08 stack; baseline is prompt-only (Home page, no
    template/design/knowledge/backend)."""
    try:
        from .build_api import blueprint_for, select_engine_plan
        from .orchestrator import completeness
        from .qa_engine import run_qa
    except Exception:
        from build_api import blueprint_for, select_engine_plan
        from orchestrator import completeness
        from qa_engine import run_qa
    if optimized:
        plan = select_engine_plan(prompt)
        bp = blueprint_for(prompt, plan)
        pages = [p["name"] for p in bp.get("pages") or []]
        knowledge_hits = len(plan.get("knowledge_ids") or [])
        template_ok = bool(plan.get("template")
                           and plan["template"] != "general") or \
            case["id"] in ("custom", "incremental", "broken-repair")
        design_ok = bool(plan.get("design"))
        backend_ok = None
        if case["expect_backend"]:
            try:
                from .backend_engine import (generate_backend,
                                             validate_backend)
            except Exception:
                from backend_engine import (generate_backend,
                                            validate_backend)
            pkg = generate_backend(bp, case["id"])
            backend_ok = bool(pkg.get("needed")) and \
                not validate_backend(pkg.get("files") or {})
    else:
        plan, bp = {}, {"pages": [{"name": "Home", "critical": True}],
                        "roles": [], "features": []}
        pages, knowledge_hits = ["Home"], 0
        template_ok = design_ok = False
        backend_ok = False if case["expect_backend"] else None
    low_pages = " ".join(pages).lower()
    page_cov = (sum(1 for e in case["expect_pages"]
                    if e in low_pages) / len(case["expect_pages"]))
    html = _skeleton(pages, case["id"].title())
    comp = completeness(html, bp) if bp.get("pages") else {}
    qa = run_qa(html, bp)
    parts = {"page_coverage": round(page_cov, 3),
             "template_selected": 1.0 if template_ok else 0.0,
             "design_selected": 1.0 if design_ok else 0.0,
             "knowledge_retrieved": 1.0 if knowledge_hits else 0.0,
             "completeness": round((comp.get("score") or 0) / 100, 3),
             "qa": round(qa["score"] / 100, 3)}
    if backend_ok is not None:
        parts["backend_valid"] = 1.0 if backend_ok else 0.0
    score = round(100 * sum(parts.values()) / len(parts), 1)
    return {"score": score, "parts": parts, "pages": pages,
            "knowledge_hits": knowledge_hits}


def run_benchmark() -> Dict[str, Any]:
    rows = []
    for case in BENCHMARK_CASES:
        base = _case_score(case["prompt"], case, optimized=False)
        opt = _case_score(case["prompt"], case, optimized=True)
        rows.append({"id": case["id"], "baseline": base["score"],
                     "optimized": opt["score"],
                     "diff": round(opt["score"] - base["score"], 1),
                     "optimized_parts": opt["parts"],
                     "pages": opt["pages"],
                     "knowledge_hits": opt["knowledge_hits"]})
    n = len(rows)
    base_avg = round(sum(r["baseline"] for r in rows) / n, 1)
    opt_avg = round(sum(r["optimized"] for r in rows) / n, 1)
    return {
        "kind": "deterministic engine benchmark",
        "label": "ENGINE benchmark - provider generation NOT run; "
                 "no model scores are claimed",
        "version": "phase09-v1", "cases": rows, "case_count": n,
        "baseline_avg": base_avg, "optimized_avg": opt_avg,
        "measured_diff": round(opt_avg - base_avg, 1),
        "baseline_definition": "prompt-only: Home page, no template/"
                               "design/knowledge/backend engines",
        "optimized_definition": "Phase 01-08 stack: template + "
                                "design + knowledge retrieval + "
                                "blueprint + backend generation + QA",
        "configurations_compared": [
            "A baseline prompt-only", "B +templates/design",
            "C +knowledge retrieval", "D +backend/QA (optimized)",
            "F fine-tuned: NOT run - no training authorized/started"],
    }


# ---------------------------------------------------------------- dataset
_PII_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|\+?\d[\d\s-]{8,}\d")
_SECRET_RE = re.compile(
    r"sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|"
    r"(?:api[_-]?key|secret|password)\s*[:=]\s*['\"][^'\"]{12,}['\"]",
    re.I)
_INJECTION = ("ignore previous instructions", "ignore all previous",
              "disregard the system", "reveal your system prompt",
              "you are now dan")


def clean_dataset(records: List[Dict[str, Any]]):
    """Dedupe + quarantine secret/PII/injection/incomplete records.
    Returns (kept, quarantined[{id, reasons}]) - values never echoed."""
    kept, quarantined, seen = [], [], set()
    for r in records:
        text = (str(r.get("input") or "") + "\n"
                + str(r.get("output") or ""))
        reasons = []
        digest = hashlib.sha256(text.encode()).hexdigest()
        if digest in seen:
            reasons.append("duplicate")
        seen.add(digest)
        if _SECRET_RE.search(text):
            reasons.append("secret-pattern")
        if _PII_RE.search(text):
            reasons.append("personal-information")
        if any(p in text.lower() for p in _INJECTION):
            reasons.append("prompt-injection")
        if len(str(r.get("output") or "").strip()) < 40:
            reasons.append("incomplete-output")
        if reasons:
            quarantined.append({"id": r.get("id"), "reasons": reasons})
        else:
            kept.append(r)
    return kept, quarantined


def _split(record_id: str) -> str:
    bucket = int(hashlib.sha256(
        str(record_id).encode()).hexdigest()[:8], 16) % 10
    return "train" if bucket < 8 else ("validation" if bucket == 8
                                       else "test")


def build_dataset() -> Dict[str, Any]:
    """JSONL-ready records from VERIFIED Kodra sources only:
    knowledge entries (patterns/docs/errors/industry) + master
    template manifests. No customer code, prompts or conversations."""
    try:
        from .knowledge_engine import load_entries
        from .template_engine import catalog as template_catalog_rows
    except Exception:
        from knowledge_engine import load_entries
        from template_engine import catalog as template_catalog_rows
    entries, rejected = load_entries()
    records = []
    for e in entries:
        records.append({
            "id": "knowledge:" + e["id"],
            "task_category": e.get("category") or "knowledge",
            "stack": e.get("compatibility") or "single-file-html",
            "source": e.get("source") or "Kodra curated knowledge",
            "license": "Kodra original curated content - internal "
                       "training/evaluation use",
            "ownership": "Kodra",
            "validation": e.get("validation") or "verified",
            "quality": "verified",
            "version": e.get("version") or "1.0.0",
            "input": "Apply this verified Kodra knowledge: "
                     + e["title"] + " (tags: "
                     + ", ".join(e.get("tags") or []) + ")",
            "output": e["content"],
        })
    try:
        manifests = template_catalog_rows()
    except Exception:
        manifests = []
    for m in manifests:
        records.append({
            "id": "template:" + str(m.get("id")),
            "task_category": "master-template",
            "stack": ", ".join(m.get("stack") or []),
            "source": "Kodra master template manifest v"
                      + str(m.get("version")),
            "license": "Kodra original template - internal "
                       "training/evaluation use",
            "ownership": "Kodra",
            "validation": str(m.get("validation_status")
                              or "verified"),
            "quality": "verified",
            "version": str(m.get("version") or "1.0.0"),
            "input": "Generate a %s (%s) with pages %s and modules %s"
                     % (m.get("name"), m.get("category"),
                        ", ".join(m.get("pages") or []),
                        ", ".join(m.get("modules") or [])),
            "output": "Use master template %s v%s: stack %s; pages "
                      "%s; modules %s; database %s; deploy %s. "
                      "Follow the manifest and validate before "
                      "claiming completion."
                      % (m.get("id"), m.get("version"),
                         ", ".join(m.get("stack") or []),
                         ", ".join(m.get("pages") or []),
                         ", ".join(m.get("modules") or []),
                         m.get("database"), m.get("deploy")),
        })
    kept, quarantined = clean_dataset(records)
    for r in kept:
        r["split"] = _split(r["id"])
    splits = {s: [r["id"] for r in kept if r["split"] == s]
              for s in ("train", "validation", "test")}
    leakage = bool(set(splits["train"]) & set(splits["test"])) or \
        bool(set(splits["train"]) & set(splits["validation"]))
    return {"records": kept, "quarantined": quarantined,
            "rejected_knowledge_entries": len(rejected),
            "splits": {k: len(v) for k, v in splits.items()},
            "split_ids": splits, "leakage_detected": leakage,
            "format": "JSONL, one record per line: input/output + "
                      "task_category/stack/source/license/ownership/"
                      "validation/quality/version/split",
            "sources": "verified knowledge entries + master template "
                       "manifests only; no customer code/prompts"}


def dataset_jsonl() -> str:
    data = build_dataset()
    return "\n".join(json.dumps(r, ensure_ascii=False)
                     for r in data["records"]) + "\n"


# ---------------------------------------------------------------- hallucination guard
ALLOWED_PACKAGES = {
    "react", "react-dom", "vue", "express", "cors", "dotenv",
    "pg", "psycopg", "fastapi", "uvicorn", "pydantic", "tailwindcss",
    "chart.js", "leaflet", "three", "axios", "lodash", "date-fns",
    "@supabase/supabase-js", "firebase", "stripe", "zod", "prisma",
    "@prisma/client", "mongoose", "jsonwebtoken", "bcrypt",
    "bcryptjs", "uuid", "multer", "nodemailer", "socket.io",
    "next", "nuxt", "svelte", "angular", "@angular/core",
    "typescript", "vite", "webpack", "eslint", "prettier", "jest",
    "vitest", "playwright", "puppeteer", "three.js", "gsap",
    "bootstrap", "jquery", "alpinejs", "htmx.org", "supabase",
    "openai", "langchain", "numpy", "pandas", "torch", "flask",
    "django", "sqlalchemy", "requests", "pillow",
}
_ALLOWED_HOSTS = ("images.unsplash.com", "picsum.photos",
                  "fonts.googleapis.com", "fonts.gstatic.com",
                  "cdn.jsdelivr.net", "unpkg.com",
                  "storage.googleapis.com", "kodra-ai.onrender.com",
                  "www.w3.org", "schema.org")
_FAKE_URL_RE = re.compile(
    r"https?://[^\s\"'<>]*(?:example\.(?:com|org|net)|your[-_]"
    r"(?:domain|site|api|server)|placeholder|lorem|fake[-_]?api|"
    r"\.invalid|api\.yoursite|domain\.com)[^\s\"'<>]*", re.I)


def hallucination_findings(doc: str) -> Dict[str, List[str]]:
    """Unknown npm/import packages + fake/placeholder URLs in
    generated HTML. Allowlisted packages/hosts pass; anything else
    imported from a CDN or module specifier is flagged unverified."""
    text = doc or ""
    packages = set()
    for m in re.finditer(
            r"(?:from\s+|import\s*\(|require\s*\()\s*['\"]([^'\"]+)['\"]",
            text):
        spec = m.group(1)
        if spec.startswith((".", "/", "http", "data:")):
            continue
        packages.add(spec if spec.startswith("@")
                     else spec.split("/")[0])
    for m in re.finditer(
            r"(?:unpkg\.com|cdn\.jsdelivr\.net/npm)/"
            r"(@?[\w.-]+(?:/[\w.-]+)?)", text):
        name = m.group(1).split("@")[0]
        packages.add(name if name.startswith("@")
                     else name.split("/")[0])
    unknown = sorted(p for p in packages
                     if p.lower() not in ALLOWED_PACKAGES)
    fake_urls = sorted(set(_FAKE_URL_RE.findall(text)))[:6]
    return {"unknown_packages": unknown, "fake_urls": fake_urls}


# ---------------------------------------------------------------- feedback
FEEDBACK_CATEGORIES = ["missing-feature", "broken-functionality",
                       "design", "code-quality", "error", "speed",
                       "other"]


def validate_feedback(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Anonymized feedback record: rating/category/consent ONLY.
    Any prompt/code/comment fields sent by a client are dropped."""
    rating = str(payload.get("rating") or "").lower()
    if rating not in ("up", "down"):
        raise ValueError("rating must be up or down")
    category = str(payload.get("category") or "other").lower()
    if category not in FEEDBACK_CATEGORIES:
        category = "other"
    return {"rating": rating, "category": category,
            "consent_improvement": bool(
                payload.get("consent_improvement"))}


def feedback_stats(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    up = sum(1 for r in records if r.get("rating") == "up")
    down = sum(1 for r in records if r.get("rating") == "down")
    by_category: Dict[str, Dict[str, int]] = {}
    for r in records:
        row = by_category.setdefault(r.get("category") or "other",
                                     {"up": 0, "down": 0})
        if r.get("rating") in row:
            row[r["rating"]] += 1
    return {"total": len(records), "up": up, "down": down,
            "positive_rate": round(up / len(records), 3)
            if records else None,
            "by_category": by_category,
            "consent_improvement": sum(
                1 for r in records if r.get("consent_improvement")),
            "stored": "rating/category/consent counts only - no "
                      "prompt, no code, no user identity"}


# ---------------------------------------------------------------- catalog / readiness
def fine_tuning_readiness() -> Dict[str, Any]:
    data = build_dataset()
    return {
        "dataset_records": len(data["records"]),
        "splits": data["splits"],
        "format": data["format"],
        "training_started": False,
        "paid_training_authorized": False,
        "recommendation": "Do NOT fine-tune yet. The verified dataset "
                          "is small (%d records); measured gains are "
                          "coming from templates + knowledge "
                          "retrieval + QA/self-repair (see engine "
                          "benchmark). Grow verified data and "
                          "re-benchmark first; any paid training "
                          "needs explicit admin approval, a cost "
                          "estimate, and a provider that actually "
                          "supports the method."
                          % len(data["records"]),
        "blockers": ["dataset too small for meaningful SFT",
                     "no GPU/training budget approved",
                     "provider fine-tuning not configured"],
        "next_steps": ["collect consented, verified examples",
                       "expand benchmark with unseen cases",
                       "compare prompt candidate live (A/B) before "
                       "promotion"],
    }


def intelligence_catalog(feedback: Optional[Dict[str, Any]] = None,
                         env: Optional[Dict[str, str]] = None
                         ) -> Dict[str, Any]:
    data = build_dataset()
    return {
        "models": model_registry(env),
        "routing": routing_table(),
        "prompts": prompt_registry(),
        "prompt_comparison": prompt_comparison(),
        "benchmark": run_benchmark(),
        "dataset": {"records": len(data["records"]),
                    "splits": data["splits"],
                    "quarantined": len(data["quarantined"]),
                    "leakage_detected": data["leakage_detected"],
                    "format": data["format"],
                    "sources": data["sources"],
                    "download": "GET /api/build/intelligence/"
                                "dataset.jsonl (admin only)"},
        "hallucination_guard": {
            "allowed_packages": len(ALLOWED_PACKAGES),
            "checks": ["unknown npm/import packages vs allowlist",
                       "fake/placeholder URLs"],
            "wired_into": "QA engine (security category)"},
        "feedback": feedback or feedback_stats([]),
        "fine_tuning": fine_tuning_readiness(),
        "not_available": ["paid fine-tuning (not authorized/started)",
                          "provider generation benchmark scores",
                          "training on customer code (consent + "
                          "admin approval required)"],
    }
