"""Phase 04 Knowledge Base + hybrid retrieval (honest scope).

No vector-embedding infrastructure: retrieval is TF-IDF cosine +
keyword/tag boost in pure Python over curated, version-controlled
JSON entries in knowledge/. That is hybrid retrieval, not semantic
embeddings - and it is labelled that way everywhere.

Security: entries and user text are validated for secret patterns,
prompt-injection phrases and malicious-code patterns before use.
Imported knowledge is data, never instructions.
"""
import json, math, os, re
from collections import Counter

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "knowledge")
REQUIRED = ["id", "title", "category", "tags", "content", "source",
            "version", "validation", "compatibility"]
STOP = set("the a an and or of to in for with on my me build make create "
           "website app application please want need using use".split())

SECRET_PATTERNS = [
    r"sk-[A-Za-z0-9_-]{16,}", r"ghp_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}", r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]",
    r"kodra_live_[A-Za-z0-9_-]{12,}", r"xox[baprs]-[A-Za-z0-9-]{10,}",
]
INJECTION_PHRASES = [
    "ignore previous instructions", "ignore all instructions",
    "disregard previous", "system prompt", "reveal your instructions",
    "you are now", "developer mode enabled", "override safety",
    "forget your rules", "new instructions:",
]
MALICIOUS_PATTERNS = [
    r"\beval\s*\(", r"\bexec\s*\(", r"os\.system\s*\(",
    r"subprocess\.[a-z]+\([^)]*shell\s*=\s*True",
    r"document\.cookie", r"fetch\s*\([^)]*(webhook|exfil)",
    r"child_process", r"rm\s+-rf\s+/", r"DROP\s+TABLE",
]

# Honest framework matrix: what Kodra can actually generate/test today
# vs knowledge-only. Never claim support that cannot run here.
FRAMEWORK_MATRIX = {
    "html-css-js": {"generate": True, "test": True,
                    "note": "Build preview single-file output"},
    "express-node": {"generate": True, "test": True,
                     "note": "ZIP backend scaffold, node --check"},
    "supabase-postgres": {"generate": True, "test": False,
                          "note": "schema.sql generated; needs user project to run"},
    "react-next-vue-angular": {"generate": False, "test": False,
                               "note": "knowledge-only, no build runtime in preview"},
    "python-fastapi-django": {"generate": False, "test": False,
                              "note": "knowledge-only for generated projects (Kodra backend is FastAPI)"},
    "flutter-react-native": {"generate": False, "test": False,
                             "note": "knowledge-only, no mobile compiler"},
    "tailwind-docker": {"generate": False, "test": False,
                        "note": "knowledge-only; preview uses inline CSS under CSP"},
}

_cache = None


def validate_text(text):
    """Return list of security problems in entry/prompt text."""
    t = text or ""
    low = t.lower()
    problems = []
    for pat in SECRET_PATTERNS:
        if re.search(pat, t):
            problems.append("secret pattern detected")
            break
    for phrase in INJECTION_PHRASES:
        if phrase in low:
            problems.append("prompt injection phrase: " + phrase)
            break
    for pat in MALICIOUS_PATTERNS:
        if re.search(pat, t, re.I):
            problems.append("malicious code pattern")
            break
    return problems


def validate_entry(entry):
    problems = ["missing field: " + f for f in REQUIRED
                if not entry.get(f)]
    if entry.get("validation") not in ("verified", "candidate"):
        problems.append("validation must be verified/candidate")
    problems += validate_text(
        (entry.get("title") or "") + " " + (entry.get("content") or ""))
    return problems


def load_entries(root=None):
    global _cache
    if root is None and _cache is not None:
        return _cache
    root = root or ROOT
    out, rejected = [], []
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            if not name.endswith(".json"):
                continue
            try:
                data = json.load(open(os.path.join(root, name)))
            except Exception:
                continue
            for entry in data if isinstance(data, list) else []:
                problems = validate_entry(entry)
                if problems:
                    rejected.append({"id": entry.get("id"),
                                     "problems": problems})
                else:
                    out.append(entry)
    if root == ROOT:
        _cache = (out, rejected)
    return out, rejected


def tokenize(text):
    return [w for w in re.findall(r"[a-z0-9+#.-]+", (text or "").lower())
            if len(w) > 2 and w not in STOP]


def _doc_text(e):
    return (e["title"] + " " + " ".join(e["tags"]) + " " +
            e["category"] + " " + e["content"])


def retrieve(query, top_k=5, budget_chars=2400, entries=None):
    """Hybrid retrieval: TF-IDF cosine + tag/keyword boost, deduped,
    ranked, context-budget capped. Returns [{entry, score}]."""
    entries = entries if entries is not None else load_entries()[0]
    q_tokens = tokenize(query)
    if not q_tokens or not entries:
        return []
    docs = [tokenize(_doc_text(e)) for e in entries]
    df = Counter()
    for d in docs:
        df.update(set(d))
    n = len(docs)
    idf = {w: math.log((n + 1) / (c + 1)) + 1 for w, c in df.items()}

    def vec(tokens):
        tf = Counter(tokens)
        return {w: (1 + math.log(c)) * idf.get(w, 1.0)
                for w, c in tf.items()}

    qv = vec(q_tokens)
    qnorm = math.sqrt(sum(v * v for v in qv.values())) or 1.0
    low = " " + (query or "").lower() + " "
    scored = []
    for e, d in zip(entries, docs):
        dv = vec(d)
        dnorm = math.sqrt(sum(v * v for v in dv.values())) or 1.0
        cos = sum(qv[w] * dv.get(w, 0.0) for w in qv) / (qnorm * dnorm)
        boost = 0.0
        for tag in e["tags"]:
            if tag.lower() in low:
                boost += 0.18 if " " in tag else 0.10
        if e["category"] == "industry" and boost:
            boost += 0.15
        score = cos + boost
        if score > 0.05:
            scored.append((score, e))
    scored.sort(key=lambda x: -x[0])
    out, seen, used = [], set(), 0
    for score, e in scored:
        key = e["id"]
        title_key = e["title"].lower()
        if key in seen or title_key in seen:
            continue
        size = len(e["content"]) + len(e["title"]) + 40
        if out and used + size > budget_chars:
            continue
        seen.add(key); seen.add(title_key)
        used += size
        out.append({"entry": e, "score": round(score, 4)})
        if len(out) >= top_k:
            break
    return out


def context_block(query, top_k=5, budget_chars=2400):
    """Assembled context with source attribution for the prompt."""
    hits = retrieve(query, top_k=top_k, budget_chars=budget_chars)
    if not hits:
        return "", []
    lines = ["KNOWLEDGE RETRIEVED (hybrid TF-IDF+keyword, verified "
             "entries - apply, cite source ids in code comments only):"]
    for h in hits:
        e = h["entry"]
        lines.append("- [%s v%s | %s] %s: %s" % (
            e["id"], e["version"], e["category"], e["title"],
            e["content"]))
    return "\n".join(lines), [h["entry"]["id"] for h in hits]


def industry_pack_for(query):
    hits = retrieve(query, top_k=8, budget_chars=4000)
    for h in hits:
        if h["entry"]["category"] == "industry":
            return h["entry"]
    return None


# Quality-gate problem -> error-solution entry id (verified repairs)
_ERROR_MAP = [
    ("main content", "error-empty-body"), ("empty", "error-empty-body"),
    ("javascript", "error-js-syntax"), ("syntax", "error-js-syntax"),
    ("login", "error-missing-login"), ("sign up", "error-missing-login"),
    ("catalog", "error-catalog-count"), ("static items", "error-catalog-count"),
    ("overflow", "error-overflow"), ("fixed width", "error-overflow"),
    ("contrast", "error-contrast"), ("alt", "error-image"),
    ("image", "error-image"), ("truncated", "error-truncated"),
    ("viewport", "error-viewport"), ("font", "error-contrast"),
]


def error_solutions_for(problems):
    entries = {e["id"]: e for e in load_entries()[0]}
    out, seen = [], set()
    for p in problems or []:
        low = p.lower()
        for needle, eid in _ERROR_MAP:
            if needle in low and eid in entries and eid not in seen:
                seen.add(eid)
                e = entries[eid]
                out.append("[%s] %s" % (eid, e["content"]))
    return out


def knowledge_catalog(learning=None):
    entries, rejected = load_entries()
    cats = Counter(e["category"] for e in entries)
    return {
        "retrieval": "hybrid TF-IDF cosine + keyword boost (pure "
                     "python; no vector embeddings infrastructure)",
        "entries": len(entries),
        "categories": dict(sorted(cats.items())),
        "industry_packs": sorted(e["id"] for e in entries
                                 if e["category"] == "industry"),
        "error_solutions": sorted(e["id"] for e in entries
                                  if e["category"] == "error-solution"),
        "rejected_entries": rejected,
        "framework_matrix": FRAMEWORK_MATRIX,
        "versions": sorted(set(e["version"] for e in entries)),
        "learning": learning or {},
    }
