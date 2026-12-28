"""Phase 07: automated QA, quality scoring and self-healing input.

Honest scope: these are REAL static checks executed on the
generated HTML and the generated backend package (JS syntax via
node --check, dead-button / broken-anchor discovery, label/alt/
contrast/viewport checks, secret + XSS-sink scans, size budget,
blueprint completeness, backend OpenAPI/schema/RLS/permissions
validation). There is NO browser automation (no Playwright) and
no screenshot/visual-regression testing in this phase, so browser,
visual and load results are reported as skipped/blocked - never
fabricated as passed. Failures carry a root cause and a repair
plan (mapped to verified knowledge error solutions where one
exists) and feed the existing bounded SELF-REPAIR retry.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional

CATEGORIES = ["build", "functional", "responsive", "accessibility",
              "security", "performance", "api", "database", "auth"]
_WEIGHT = {"critical": 3, "major": 2, "minor": 1}
_SECRET_RE = re.compile(
    r"sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|"
    r"(?:api[_-]?key|secret|password)\s*[:=]\s*['\"][^'\"]{12,}['\"]",
    re.I)
_REPAIR = {
    "js-syntax": ("Generated JavaScript is not parseable.",
                  "Rewrite the broken script block with valid syntax; "
                  "keep every feature, retest with node --check."),
    "dead-button": ("Button has no click handler, submit type, or "
                    "JS reference - a decorative control.",
                    "Wire the button to its intended action (event "
                    "listener or form submit) with visible feedback."),
    "broken-anchor": ("Navigation link points at a missing section id.",
                      "Add the target section/id or fix the href so "
                      "every nav link reaches a real view."),
    "missing-page": ("Blueprint critical page is absent from the HTML.",
                     "Add the missing page/view, reachable from "
                     "navigation, with real sample content."),
    "secret": ("A credential-looking value is embedded in the page.",
               "Remove the secret from client code; use environment "
               "variables on the server and rotate the exposed value."),
    "xss-sink": ("innerHTML is assigned interpolated/user data.",
                 "Replace with createElement + textContent, or pass "
                 "EVERY interpolated value through escapeHtml(); "
                 "then rerun QA - publishing stays blocked while "
                 "this critical finding remains."),
    "empty-catalogue": ("Catalogue/services section has a heading "
                        "but no/few items - empty grid, JS-only "
                        "rendering that failed, or missing data.",
                        "Render 6+ real items as static HTML cards "
                        "in the section; JS enhances search/filter "
                        "but content must exist without JS."),
    "viewport": ("Missing viewport meta breaks mobile layout.",
                 "Add <meta name=\"viewport\" content=\"width="
                 "device-width, initial-scale=1\">."),
    "overflow": ("Fixed widths / no overflow guard cause horizontal "
                 "scroll on phones.",
                 "Use max-width:100%, overflow-x:hidden on body, "
                 "fluid grids and clamp() type."),
    "contrast": ("Body text contrast is below WCAG AA.",
                 "Darken text or lighten background to >=4.5:1."),
    "img-alt": ("Images without alt text / onerror fallback.",
                "Add descriptive alt and an onerror gradient/icon "
                "fallback to every image."),
    "form-label": ("Form inputs without an associated label.",
                   "Add <label for> or aria-label to every input."),
    "auth-missing": ("Blueprint needs accounts but no login UI/API.",
                     "Add sign up / log in / log out with validation "
                     "and session state."),
    "backend": ("Generated backend package failed validation.",
                "Regenerate/fix the backend files named in the "
                "finding; keep tenant isolation and permissions."),
    "hallucination": ("Invented library/package or fake/placeholder URL.",
                      "Use only verified packages (allowlist) and real "
                      "URLs, or implement it in plain JS/CSS."),
    "size": ("Page exceeds the size budget for fast mobile loads.",
             "Trim CSS/JS, reuse classes, lazy-load images."),
}


def _case(cid, category, requirement, status, severity, detail):
    root, repair = _REPAIR.get(cid.split(":")[0], ("", ""))
    return {"id": cid, "category": category,
            "requirement": requirement, "status": status,
            "severity": severity, "detail": detail,
            "root_cause": root if status == "failed" else "",
            "repair_plan": repair if status == "failed" else ""}


def test_plan(blueprint: Optional[Dict[str, Any]] = None
              ) -> List[Dict[str, Any]]:
    """Traceability: every blueprint requirement -> test cases."""
    bp = blueprint or {}
    plan = []
    for page in bp.get("pages") or []:
        plan.append({"requirement": "Page: " + page["name"],
                     "category": "functional",
                     "test": "page signal present and reachable",
                     "mandatory": bool(page.get("critical"))})
    for feat in bp.get("features") or []:
        plan.append({"requirement": "Feature: " + str(feat),
                     "category": "functional",
                     "test": "feature signal present in HTML",
                     "mandatory": True})
    for role in bp.get("roles") or []:
        plan.append({"requirement": "Role: " + role["name"],
                     "category": "auth",
                     "test": "role in permissions matrix / auth UI",
                     "mandatory": True})
    for api in bp.get("apis") or []:
        plan.append({"requirement": "API: %s %s" % (
            api.get("method"), api.get("path")),
            "category": "api", "test": "endpoint in OpenAPI/backend",
            "mandatory": False})
    for ent in bp.get("entities") or []:
        plan.append({"requirement": "Entity: " + ent["name"],
                     "category": "database",
                     "test": "table in schema with tenant isolation",
                     "mandatory": False})
    for cat, test in (
            ("build", "JS syntax + document structure"),
            ("responsive", "viewport/overflow/fluid layout"),
            ("accessibility", "labels/alt/contrast/headings"),
            ("security", "secret scan + XSS sinks"),
            ("performance", "size budget")):
        plan.append({"requirement": cat + " baseline",
                     "category": cat, "test": test,
                     "mandatory": True})
    plan.append({"requirement": "browser automation (Playwright)",
                 "category": "functional",
                 "test": "real browser interaction",
                 "mandatory": False,
                 "note": "not available in this phase - skipped, "
                         "never simulated"})
    return plan


def _js_ok(doc: str) -> bool:
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", doc,
                         re.I | re.S)
    scripts = [s for s in scripts if s.strip()]
    if not scripts:
        return True
    node = shutil.which("node")
    if not node:
        joined = "\n".join(scripts)
        return joined.count("{") == joined.count("}")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "inline.js")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n;\n".join(scripts))
        run = subprocess.run([node, "--check", path],
                             capture_output=True, text=True,
                             timeout=30)
        return run.returncode == 0


def _contrast(doc: str) -> Optional[float]:
    body = re.search(r"body\s*\{([^}]*)\}", doc.lower())
    if not body:
        return None
    rules = body.group(1)
    color = re.search(r"(?<![-\w])color:\s*(#[0-9a-f]{3,6})", rules)
    bg = re.search(r"background(?:-color)?:\s*(#[0-9a-f]{3,6})", rules)
    if not (color and bg):
        return None
    try:
        from .design_engine import contrast_ratio
    except Exception:
        try:
            from design_engine import contrast_ratio
        except Exception:
            return None
    return contrast_ratio(color.group(1), bg.group(1))


def unsafe_innerhtml(doc: str) -> bool:
    """Interpolated innerHTML assignment without escapeHtml on the
    same statement. Static literal innerHTML is allowed."""
    for stmt in re.findall(r"\.innerHTML\s*\+?=\s*[^;]+", doc or ""):
        if "${" in stmt or re.search(r'["\'`]\s*\+|\+\s*[A-Za-z_$]', stmt):
            if "escapehtml" not in stmt.lower():
                return True
    return False


def empty_catalogue_sections(doc: str) -> List[str]:
    """Headings that promise a catalogue/services/products/menu
    but whose section contains <3 items (SkillNova empty
    Digital Services page). Static check on visible HTML."""
    body = doc or ""
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", body,
                  flags=re.I | re.S)
    foot = body.lower().rfind("<footer")
    if foot > 0:
        body = body[:foot]
    heads = list(re.finditer(r"<h2\b[^>]*>(.*?)</h2>", body,
                             re.I | re.S))
    bad = []
    for i, head in enumerate(heads):
        title = re.sub(r"<[^>]+>", " ", head.group(1)).strip()
        if not re.search(r"catalog|services|products|menu|"
                         r"listings|shop|collection|courses|"
                         r"digital services", title, re.I):
            continue
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        chunk = body[head.end():end].lower()
        items = max(
            len(re.findall(r"<article\b", chunk)),
            len(re.findall(r'class="[^"]*(?:card|item|service|'
                           r'product|dish|listing)', chunk)),
            len(re.findall(r"<h[34]\b", chunk)),
            len(re.findall(r"<li\b", chunk)))
        if items < 3:
            bad.append(title[:60] or "catalogue")
    # Empty grid/catalog container with no item children at all.
    for m in re.finditer(
            r'<(div|section|ul)\b[^>]*(?:id|class)="[^"]*'
            r'(?:grid|catalog|services|products|listings)[^"]*"'
            r'[^>]*>(.*?)</\1>', body, re.I | re.S):
        inner = re.sub(r"<[^>]+>", " ", m.group(2)).strip()
        if len(inner) < 10 and "<article" not in m.group(2).lower():
            bad.append("empty catalogue container")
            break
    return bad


def run_qa(html: str, blueprint: Optional[Dict[str, Any]] = None,
           backend_package: Optional[Dict[str, Any]] = None
           ) -> Dict[str, Any]:
    doc = html or ""
    low = doc.lower()
    bp = blueprint or {}
    cases: List[Dict[str, Any]] = []
    add = cases.append

    # --- build ---
    add(_case("structure", "build", "complete HTML document",
              "passed" if ("<html" in low and "<title" in low
                           and "</html>" in low) else "failed",
              "major", "html/title/closing tags present"
              if "</html>" in low else "document truncated/incomplete"))
    add(_case("js-syntax", "build", "inline JavaScript parses",
              "passed" if _js_ok(doc) else "failed", "critical",
              "node --check on inline scripts"))
    visible = re.sub(r"<[^>]+>", " ",
                     re.sub(r"<(script|style)\b.*?</\1>", " ", doc,
                            flags=re.I | re.S))
    add(_case("content", "build", "visible content present",
              "passed" if len(visible.split()) >= 40 else "failed",
              "critical", "%d visible words" % len(visible.split())))
    # completeness vs blueprint
    if bp.get("pages"):
        try:
            from .orchestrator import completeness
        except Exception:
            from orchestrator import completeness
        report = completeness(doc, bp)
        for name in report["implemented"]:
            add(_case("page:" + name, "functional", "Page: " + name,
                      "passed", "major", "page signal present"))
        for name in report["missing"]:
            crit = name in report["missing_critical"]
            add(_case("missing-page:" + name, "functional",
                      "Page: " + name, "failed",
                      "critical" if crit else "minor",
                      "blueprint page missing from HTML"))
    empty_cat = empty_catalogue_sections(doc)
    add(_case("empty-catalogue", "functional",
              "catalogue sections contain real items",
              "failed" if empty_cat else "passed", "major",
              ("empty catalogue section(s): "
               + ", ".join(empty_cat[:4])) if empty_cat
              else "catalogue sections have items"))
    add(_case("browser", "functional", "browser automation",
              "skipped", "minor",
              "no Playwright/browser worker in this phase - "
              "static checks only, not simulated"))

    # --- functional: dead buttons + broken anchors + forms ---
    scripts = "\n".join(re.findall(
        r"<script\b[^>]*>(.*?)</script>", doc, re.I | re.S))
    dead = []
    for attrs, label in re.findall(
            r"<button\b([^>]*)>(.*?)</button>", doc, re.I | re.S):
        a = attrs.lower()
        if "onclick" in a or 'type="submit"' in a \
                or "type='submit'" in a:
            continue
        ident = re.search(r'id=["\']([^"\']+)', attrs, re.I)
        cls = re.search(r'class=["\']([^"\']+)', attrs, re.I)
        data = re.findall(r"(data-[\w-]+)", a)
        wired = (ident and ident.group(1) in scripts) or \
            (cls and any(c in scripts
                         for c in cls.group(1).split())) or \
            any(d in scripts for d in data) or \
            "queryselectorall('button" in scripts.lower() or \
            'queryselectorall("button' in scripts.lower() or \
            "addeventlistener('click'" in scripts.lower() and \
            ("closest('button" in scripts.lower()
             or 'closest("button' in scripts.lower()
             or "target" in scripts.lower())
        if not wired:
            text = re.sub(r"<[^>]+>", "", label).strip()[:40]
            dead.append(text or "(icon button)")
    add(_case("dead-button", "functional",
              "every button performs an action",
              "failed" if dead else "passed", "major",
              ("dead buttons: " + ", ".join(dead[:6])) if dead
              else "all buttons wired"))
    ids = set(re.findall(r'id=["\']([^"\']+)', doc))
    broken = [h for h in re.findall(r'href=["\']#([^"\']+)', doc)
              if h and h not in ids]
    add(_case("broken-anchor", "functional",
              "navigation links reach real sections",
              "failed" if broken else "passed", "major",
              ("broken anchors: " + ", ".join("#" + b
                                              for b in broken[:6]))
              if broken else "all anchors resolve"))
    forms = re.findall(r"<form\b[^>]*>(.*?)</form>", doc, re.I | re.S)
    if forms:
        no_submit = [f for f in forms
                     if "<button" not in f.lower()
                     and 'type="submit"' not in f.lower()]
        add(_case("form-submit", "functional",
                  "forms can be submitted",
                  "failed" if no_submit else "passed", "major",
                  "%d form(s) without a submit control"
                  % len(no_submit) if no_submit
                  else "%d form(s) submittable" % len(forms)))

    # --- responsive ---
    add(_case("viewport", "responsive", "viewport meta",
              "passed" if 'name="viewport"' in low
              or "name='viewport'" in low else "failed", "major",
              "mobile viewport declared"))
    fixed = [int(n) for n in re.findall(
        r"(?<![-\w])width:\s*(\d{3,})px", low) if int(n) > 480]
    overflow_ok = "overflow-x" in low and not (
        fixed and "max-width" not in low)
    add(_case("overflow", "responsive",
              "no horizontal overflow at 320-414px",
              "passed" if overflow_ok else "failed", "major",
              "overflow-x guard + fluid widths" if overflow_ok
              else "missing overflow guard or fixed width %dpx"
              % (max(fixed) if fixed else 0)))
    fluid = ("@media" in low or "clamp(" in low
             or "max-width" in low)
    add(_case("fluid", "responsive", "fluid/responsive layout",
              "passed" if fluid else "failed", "minor",
              "media queries / clamp / max-width present"))

    # --- accessibility ---
    imgs = re.findall(r"<img\b[^>]*>", doc, re.I)
    no_alt = [i for i in imgs if "alt=" not in i.lower()]
    no_fb = [i for i in imgs if "onerror" not in i.lower()]
    add(_case("img-alt", "accessibility", "image alt text",
              "failed" if no_alt else "passed", "minor",
              "%d/%d images missing alt" % (len(no_alt), len(imgs))))
    add(_case("img-fallback", "functional", "image fallback",
              "failed" if no_fb else "passed", "minor",
              "%d/%d images missing onerror fallback"
              % (len(no_fb), len(imgs))))
    inputs = re.findall(r"<(?:input|select|textarea)\b[^>]*>", doc,
                        re.I)
    label_fors = set(re.findall(r'<label[^>]*for=["\']([^"\']+)',
                                doc, re.I))
    unlabeled = []
    for tag in inputs:
        t = tag.lower()
        if 'type="hidden"' in t or 'type="submit"' in t:
            continue
        ident = re.search(r'id=["\']([^"\']+)', tag)
        if "aria-label" in t or (ident and ident.group(1)
                                 in label_fors):
            continue
        unlabeled.append(tag[:60])
    add(_case("form-label", "accessibility",
              "every input has a label",
              "failed" if unlabeled else "passed", "minor",
              "%d unlabeled input(s)" % len(unlabeled)))
    add(_case("headings", "accessibility", "heading + lang",
              "passed" if ("<h1" in low and "lang=" in low)
              else "failed", "minor", "h1 and html lang present"))
    ratio = _contrast(doc)
    if ratio is None:
        add(_case("contrast", "accessibility", "text contrast",
                  "skipped", "minor",
                  "body colors not plain hex - not measurable "
                  "statically"))
    else:
        add(_case("contrast", "accessibility",
                  "body contrast >= 4.5:1 (WCAG AA)",
                  "passed" if ratio >= 4.5 else "failed", "major",
                  "measured %.1f:1" % ratio))
    touch = ("min-height:44" in low.replace(" ", "")
             or "min-height: 44" in low
             or re.search(r"button[^{]*\{[^}]*padding:\s*1[0-9]px",
                          low))
    add(_case("touch-target", "accessibility",
              "touch targets >= 44px (hint)",
              "passed" if touch else "failed", "minor",
              "button sizing hint present" if touch
              else "no 44px touch-target sizing found"))

    # --- security ---
    secret = _SECRET_RE.search(doc)
    add(_case("secret", "security", "no embedded secrets",
              "failed" if secret else "passed", "critical",
              "credential-looking value in page (value withheld)"
              if secret else "secret scan clean"))
    xss = unsafe_innerhtml(doc)
    add(_case("xss-sink", "security", "no unsafe innerHTML sinks",
              "failed" if xss else "passed", "critical",
              "innerHTML assigned interpolated data" if xss
              else "no interpolated innerHTML"))
    dangerous = [n for n in ("eval(", "document.write",
                             "javascript:") if n in low]
    add(_case("dangerous", "security", "no eval/document.write",
              "failed" if dangerous else "passed", "major",
              ", ".join(dangerous) if dangerous else "clean"))
    inline = len(re.findall(r"\son\w+=", doc, re.I))
    add(_case("inline-handlers", "security",
              "inline event handlers minimised",
              "passed" if inline <= 20 else "failed", "minor",
              "%d inline handler(s)" % inline))

    # --- hallucination guard (Phase 09) ---
    try:
        from .intelligence_engine import hallucination_findings
    except Exception:
        from intelligence_engine import hallucination_findings
    hall = hallucination_findings(doc)
    hall_detail = []
    if hall["unknown_packages"]:
        hall_detail.append("unknown packages: "
                           + ", ".join(hall["unknown_packages"][:6]))
    if hall["fake_urls"]:
        hall_detail.append("fake/placeholder URLs: "
                           + ", ".join(hall["fake_urls"][:3]))
    add(_case("hallucination", "security",
              "no invented packages or fake URLs",
              "failed" if hall_detail else "passed", "major",
              "; ".join(hall_detail) if hall_detail
              else "imports/CDN packages allowlisted, URLs real"))

    # --- performance ---
    size_kb = len(doc.encode("utf-8")) // 1024
    add(_case("size", "performance", "page size budget <= 200KB",
              "passed" if size_kb <= 200 else "failed", "minor",
              "%dKB single-file page" % size_kb))
    add(_case("load-test", "performance", "load/Core Web Vitals",
              "skipped", "minor",
              "needs a browser + deployed URL - not measured, "
              "not fabricated"))

    # --- api / database / auth ---
    pkg = backend_package or {}
    files = pkg.get("files") or {}
    needs = bool(pkg.get("needed"))
    if needs and files:
        try:
            from .backend_engine import validate_backend
        except Exception:
            from backend_engine import validate_backend
        problems = validate_backend(files)
        add(_case("backend:api", "api",
                  "generated API validates (syntax/OpenAPI)",
                  "failed" if problems else "passed", "critical",
                  "; ".join(problems[:4]) if problems
                  else "node --check + OpenAPI valid"))
        schema = files.get("supabase/schema.sql") or ""
        add(_case("backend:db", "database",
                  "schema with FK + RLS tenant isolation",
                  "passed" if ("references tenants(id)" in schema
                               and "row level security" in schema)
                  else "failed", "critical",
                  "tables/FK/RLS present"))
        try:
            matrix = json.loads(
                files.get("server/permissions.json") or "{}")
        except Exception:
            matrix = {}
        add(_case("backend:auth", "auth",
                  "permissions matrix + auth endpoints",
                  "passed" if matrix and "/api/auth/login" in (
                      files.get("server/openapi.json") or "")
                  else "failed", "major",
                  "roles: " + ", ".join(sorted(matrix))))
    elif needs:
        for cat in ("api", "database"):
            add(_case("backend:" + cat, cat,
                      "backend package present", "blocked",
                      "major", "blueprint needs a backend but no "
                      "package was supplied to QA"))
    else:
        for cat in ("api", "database"):
            add(_case("backend:" + cat, cat, "backend required",
                      "skipped", "minor",
                      "static site - no backend needed"))
    roles = [r["name"] for r in bp.get("roles") or []]
    if isinstance(bp.get("auth"), dict):
        auth_needed = bool(bp["auth"].get("included"))
    else:
        auth_needed = any(r in ("admin", "member", "customer",
                                "teacher", "student", "manager")
                          for r in roles) or "auth" in (
                              bp.get("features") or [])
    if auth_needed:
        has_auth = bool(re.search(r"log ?in|sign ?in", low)) and \
            bool(re.search(r"sign ?up|register|create account",
                           low))
        add(_case("auth-missing", "auth",
                  "login/sign-up UI for roles " + ",".join(roles),
                  "passed" if has_auth else "failed", "major",
                  "auth UI present" if has_auth
                  else "no login/sign-up found"))
    else:
        try:
            from .auth_policy import auth_ui_present
        except Exception:
            from auth_policy import auth_ui_present
        unwanted = auth_ui_present(doc)
        add(_case("auth-unwanted", "auth",
                  "no login/signup unless requested or inherent",
                  "failed" if unwanted else "passed", "major",
                  "login/signup present but not requested - remove "
                  "auth UI, work as guest" if unwanted
                  else "no auth needed and none present"))

    # --- scoring + release gate (transparent) ---
    categories: Dict[str, Dict[str, int]] = {}
    for cat in CATEGORIES:
        categories[cat] = {"passed": 0, "failed": 0,
                           "skipped": 0, "blocked": 0}
    earned = possible = 0
    blockers, failures = [], []
    for case in cases:
        categories[case["category"]][case["status"]] += 1
        if case["status"] in ("passed", "failed"):
            possible += _WEIGHT[case["severity"]]
            if case["status"] == "passed":
                earned += _WEIGHT[case["severity"]]
        if case["status"] == "failed":
            failures.append(case)
            if case["severity"] in ("critical", "major"):
                blockers.append("%s: %s" % (case["category"],
                                            case["detail"]))
        if case["status"] == "blocked":
            blockers.append("%s: %s" % (case["category"],
                                        case["detail"]))
    score = round(100 * earned / possible) if possible else 0
    # PR #90 honest caps: a high score must never hide a security
    # failure or missing mandatory requirement (93/100 with failed
    # security was misleading). Skipped/blocked are never counted
    # as passed (excluded above, reported separately).
    critical_failed = any(c["severity"] == "critical"
                          for c in failures)
    major_failed = any(c["severity"] == "major" for c in failures)
    score_cap = None
    if critical_failed:
        score_cap = 59
    elif major_failed:
        score_cap = 79
    if score_cap is not None:
        score = min(score, score_cap)
    ready = not blockers and not critical_failed
    # Verified repair knowledge for the failures (Phase 04).
    solutions = []
    try:
        from .knowledge_engine import error_solutions_for
    except Exception:
        try:
            from knowledge_engine import error_solutions_for
        except Exception:
            error_solutions_for = None
    if error_solutions_for and failures:
        solutions = error_solutions_for(
            [c["detail"] + " " + c["requirement"]
             for c in failures])
    # PR #103 evidence report: structured requirements with ids
    # and states, verified against the actual HTML/cases above.
    # Skipped is never passed; blockers override any score.
    requirements = []
    for i, case in enumerate(cases, 1):
        state = {"passed": "verified", "failed": "failed",
                 "skipped": "skipped",
                 "blocked": "blocked"}[case["status"]]
        requirements.append({
            "id": "REQ-%03d" % i, "name": case["requirement"],
            "category": case["category"], "state": state,
            "severity": case["severity"],
            "evidence": case["detail"]})
    evidence = {
        "requirements": requirements,
        "verified": sum(1 for r in requirements
                        if r["state"] == "verified"),
        "missing": [r["name"] for r in requirements
                    if r["state"] == "failed"],
        "passed": sum(1 for c in cases if c["status"] == "passed"),
        "failed": len(failures),
        "skipped": sum(1 for c in cases
                       if c["status"] == "skipped"),
        "blocked": sum(1 for c in cases
                       if c["status"] == "blocked"),
        "security_blockers": [c["detail"] for c in failures
                              if c["category"] == "security"],
        "readiness": ("ready_to_publish" if ready
                      else "needs_repair"),
        "browser_tests": "skipped - no Playwright/browser worker "
                         "in this infrastructure; static checks "
                         "only, never simulated as passed",
    }
    return {
        "evidence": evidence,
        "requirements": requirements,
        "score": score,
        "score_formula": "100 * weighted passed / weighted "
                         "(passed+failed); weights critical=3, "
                         "major=2, minor=1; skipped/blocked "
                         "excluded (never counted as passed); "
                         "critical failure caps score at 59, major "
                         "at 79; any critical/major failure blocks "
                         "release regardless of score",
        "ready_for_review": ready,
        "score_cap": score_cap,
        "blockers": blockers,
        "categories": categories,
        "passed": sum(1 for c in cases if c["status"] == "passed"),
        "failed": len(failures),
        "skipped": sum(1 for c in cases
                       if c["status"] == "skipped"),
        "blocked": sum(1 for c in cases
                       if c["status"] == "blocked"),
        "cases": cases,
        "failures": failures,
        "repair_solutions": solutions,
        "test_plan": test_plan(bp),
        "method": "static checks executed on generated HTML + "
                  "backend package (node --check, DOM-signal "
                  "discovery, scans); no browser automation/"
                  "Playwright, no screenshots, no load test - "
                  "those are skipped, never simulated",
    }


def qa_problems(report: Dict[str, Any],
                severities=("critical",)) -> List[str]:
    """Failure strings for the SELF-REPAIR prompt."""
    return ["QA %s %s: %s (repair: %s)" % (
        c["category"], c["severity"], c["detail"],
        c["repair_plan"])
        for c in report.get("failures") or []
        if c["severity"] in severities]


def qa_catalog() -> Dict[str, Any]:
    return {
        "categories": CATEGORIES,
        "checks": sorted(_REPAIR.keys()) + [
            "structure", "content", "form-submit", "fluid",
            "headings", "touch-target", "dangerous",
            "inline-handlers", "backend:api", "backend:db",
            "backend:auth"],
        "method": "static execution on generated HTML/backend; "
                  "JS via node --check",
        "not_available": ["Playwright/browser automation",
                          "screenshot visual regression",
                          "load testing / Core Web Vitals",
                          "axe-core runtime scan"],
        "release_gate": "ready_for_review only with zero "
                        "critical/major failures and no blocked "
                        "backend; score never overrides a "
                        "critical failure",
        "self_healing": "QA failures feed the bounded SELF-REPAIR "
                        "retry with root cause + repair plan + "
                        "verified error solutions",
    }
