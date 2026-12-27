"""Phase 07 QA engine acceptance tests (static checks, no browser)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

from server.backend_engine import generate_backend  # noqa: E402
from server.build_api import blueprint_for  # noqa: E402
from server.qa_engine import (  # noqa: E402
    qa_catalog, qa_problems, run_qa, test_plan)


def clean_html(pages, auth=True):
    nav = "".join('<a href="#%s">%s</a>' % (
        p.lower().replace(" ", "-").replace("/", "-"), p)
        for p in pages)
    sections = "".join(
        '<section id="%s"><h2>%s</h2><p>%s content with real '
        'sample data for testing purposes here today.</p>'
        '<article><h3>Item one</h3><p>Real sample item.</p></article>'
        '<article><h3>Item two</h3><p>Real sample item.</p></article>'
        '<article><h3>Item three</h3><p>Real sample item.</p></article>'
        '</section>'
        % (p.lower().replace(" ", "-").replace("/", "-"), p, p)
        for p in pages)
    auth_html = ('<form id="auth"><label for="em">Email</label>'
                 '<input id="em" type="email">'
                 '<button type="submit">Log in</button>'
                 '<button id="signupBtn" type="button">Sign up'
                 '</button><button id="logoutBtn" type="button">'
                 'Log out</button></form>') if auth else ""
    return """<!DOCTYPE html><html lang="en"><head><title>App</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{color:#111111;background:#ffffff;overflow-x:hidden;
font-family:sans-serif} .wrap{max-width:1100px;margin:auto}
button{min-height:44px;padding:12px 16px}
@media (max-width:600px){.wrap{padding:8px}}</style></head>
<body><header><nav>%s</nav></header><main class="wrap">
<h1>Welcome</h1>%s%s
<img src="https://images.unsplash.com/photo-1497366216548-37526070297c?w=800" alt="Sample photo"
 onerror="this.style.display='none'">
<button id="goBtn" type="button">Get started</button>
</main><footer>Footer</footer>
<script>document.getElementById('goBtn')
.addEventListener('click',function(){alert('hi')});
var s=document.getElementById('signupBtn');
if(s){s.addEventListener('click',function(){});}
var l=document.getElementById('logoutBtn');
if(l){l.addEventListener('click',function(){});}</script>
</body></html>""" % (nav, sections, auth_html)


class QaEngineTests(unittest.TestCase):
    def _qa(self, prompt, auth=None):
        bp = blueprint_for(prompt)
        if auth is None:  # auth UI only when policy includes it
            auth = bool((bp.get("auth") or {}).get("included"))
        pages = [p["name"] for p in bp["pages"]]
        backend = generate_backend(bp, "App", prompt)
        return bp, run_qa(clean_html(pages, auth), bp, backend)

    def test_reference_projects_clean_pass_gate(self):
        for prompt in (
                "Build a corporate business website",
                "Build a church management system with members",
                "Build a complete school management system",
                "Build an e-commerce store with cart and checkout",
                "Build a multi-tenant SaaS platform",
                "Build a pet grooming booking app"):
            bp, report = self._qa(prompt)
            self.assertTrue(report["ready_for_review"],
                            (prompt, report["blockers"]))
            self.assertGreaterEqual(report["score"], 85, prompt)
            self.assertEqual(report["blocked"], 0)

    def test_test_plan_traceability(self):
        bp = blueprint_for("Build a complete school management system")
        plan = test_plan(bp)
        reqs = [p["requirement"] for p in plan]
        self.assertTrue(any(r.startswith("Page:") for r in reqs))
        self.assertTrue(any(r.startswith("Role:") for r in reqs))
        self.assertTrue(any(r.startswith("API:") for r in reqs))
        self.assertTrue(any("Playwright" in r for r in reqs))

    def test_injected_defects_detected(self):
        bp, clean = self._qa("Build a complete school management system")
        pages = [p["name"] for p in bp["pages"]]
        html = clean_html(pages)
        broken = html.replace(
            "</main>",
            '<a href="#nowhere">Broken</a>'
            '<button type="button">Dead action</button>'
            '<script>var k="sk-1234567890abcdefghij";</script>'
            "</main>")
        report = run_qa(broken, bp, generate_backend(bp, "A", "x"))
        details = " ".join(c["detail"] for c in report["failures"])
        self.assertIn("broken anchors", details)
        self.assertIn("dead buttons", details)
        self.assertIn("credential", details)
        self.assertFalse(report["ready_for_review"])
        self.assertTrue(qa_problems(report))  # critical -> repair
        for case in report["failures"]:
            self.assertTrue(case["root_cause"], case)
            self.assertTrue(case["repair_plan"], case)

    def test_missing_critical_page_blocks(self):
        bp = blueprint_for("Build a complete school management system")
        report = run_qa(clean_html(["Home"]), bp,
                        generate_backend(bp, "A", "x"))
        self.assertFalse(report["ready_for_review"])
        self.assertTrue(any("missing" in b
                            for b in report["blockers"]))

    def test_responsive_and_accessibility_defects(self):
        html = ("<!DOCTYPE html><html><head><title>X</title>"
                "<style>body{color:#aaaaaa;background:#bbbbbb;"
                "width:1200px}</style></head><body><main>"
                + "<p>word </p>" * 60 +
                '<img src="x.jpg"><input type="text">'
                "</main></body></html>")
        report = run_qa(html, blueprint_for("Build a blog website"))
        cats = {c["category"] for c in report["failures"]}
        self.assertIn("responsive", cats)
        self.assertIn("accessibility", cats)
        self.assertFalse(report["ready_for_review"])

    def test_score_formula_and_skipped_honest(self):
        bp, report = self._qa("Build a corporate business website",
                              auth=False)
        self.assertIn("weighted", report["score_formula"])
        self.assertIn("no browser", report["method"].lower())
        browser = [c for c in report["cases"]
                   if c["id"] == "browser"][0]
        self.assertEqual(browser["status"], "skipped")
        for cat in ("build", "functional", "responsive",
                    "accessibility", "security", "performance",
                    "api", "database", "auth"):
            self.assertIn(cat, report["categories"])

    def test_catalog_honest(self):
        catalog = qa_catalog()
        self.assertIn("Playwright/browser automation",
                      catalog["not_available"])
        self.assertIn("critical", catalog["release_gate"])


if __name__ == "__main__":
    unittest.main()
