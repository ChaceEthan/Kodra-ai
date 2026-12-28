"""PR #103: deterministic auto-repair, preview/publish root causes."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.auto_repair import auto_repair
from server.build_api import (SLUG_RE, generate_build, new_project,
                              publish_health, publish_project,
                              valid_custom_slug)
from server.qa_engine import run_qa, unsafe_innerhtml

BROKEN = """<!doctype html><html><head><title>Shop</title></head>
<body><header><nav><a href="#solutions">Solutions</a>
<a href="#solutions">Our solutions</a><a href="#products">Shop</a>
</nav></header><main>
<section id="services"><h2>Our Services</h2><p>We build stores,
dashboards and booking systems for small businesses everywhere,
with care, support and honest pricing for every customer.</p>
</section>
<section id="products"><h2>Products</h2>
<article><h3>Phone</h3><p>A great phone for everyone.</p>
<img src="https://images.example-cdn.com/phone.jpg"></article>
<article><h3>Laptop</h3><p>A fast laptop for work.</p></article>
<article><h3>Watch</h3><p>A smart watch for health.</p></article>
</section>
<div id="dup">one</div><div id="dup">two</div>
<form><input name="email" placeholder="Email address">
<button>Subscribe</button></form>
<button>Products</button>
<div id="list"></div>
</main><footer>Shop footer with contact details and links.</footer>
<script>
const items = [{name: "<b>Phone</b>"}];
document.getElementById('list').innerHTML =
  items.map(i => `<p>${i.name}</p>`).join('');
</script></body></html>"""


class AutoRepairTest(unittest.TestCase):
    def test_broken_solutions_anchor_repaired(self):
        fixed, fixes = auto_repair(BROKEN)
        self.assertNotIn('href="#solutions"', fixed)
        self.assertIn('href="#services"', fixed)
        self.assertTrue(any("solutions" in f for f in fixes))
        qa = run_qa(fixed)
        self.assertNotIn("broken-anchor",
                         [c["id"] for c in qa["failures"]])

    def test_duplicate_ids_innerhtml_images_labels(self):
        fixed, _ = auto_repair(BROKEN)
        self.assertIn('id="dup-2"', fixed)
        self.assertFalse(unsafe_innerhtml(fixed))
        self.assertIn("escapeHtml(i.name)", fixed)
        self.assertIn("function escapeHtml", fixed)
        self.assertIn("alt=", fixed)
        self.assertIn("onerror=", fixed)
        self.assertIn('aria-label="Email Address"', fixed)
        self.assertIn('type="submit"', fixed)
        self.assertIn('name="viewport"', fixed)
        self.assertIn('lang="en"', fixed)

    def test_idempotent(self):
        fixed, _ = auto_repair(BROKEN)
        again, fixes = auto_repair(fixed)
        self.assertEqual(again, fixed)
        self.assertEqual(fixes, [])

    def test_js_balance_verified_repair(self):
        doc = BROKEN.replace("join('');", "join('');\n"
                             "function go(){ return 1;")
        fixed, fixes = auto_repair(doc)
        self.assertTrue(any("JavaScript" in f for f in fixes))

    def test_blueprint_required_section_added_real(self):
        bp = {"pages": [{"name": "Solutions", "critical": True}]}
        doc = BROKEN.replace('id="services"', 'id="offerings"') \
                    .replace("Our Services", "Welcome")
        fixed, fixes = auto_repair(doc, bp)
        self.assertIn('id="solutions"', fixed)

    def test_evidence_report(self):
        qa = run_qa(auto_repair(BROKEN)[0])
        ev = qa["evidence"]
        self.assertGreater(ev["verified"], 0)
        self.assertIn("skipped", ev)
        self.assertTrue(all(r["id"].startswith("REQ-")
                            for r in ev["requirements"]))
        self.assertIn("skipped", ev["browser_tests"])
        if qa["blockers"]:
            self.assertEqual(ev["readiness"], "needs_repair")
            self.assertFalse(qa["ready_for_review"])


class PublishRootCauseTest(unittest.TestCase):
    def test_short_custom_slug_resolves(self):
        for slug in ("kimu", "my-site", "skillnova-digital"):
            self.assertTrue(valid_custom_slug(slug), slug)
            self.assertTrue(SLUG_RE.match(slug), slug)

    def test_publish_snapshot_and_health(self):
        rec = new_project("u1", "Shop", "build a shop", BROKEN)
        self.assertEqual(publish_health(rec), [])
        publish_project(rec, "kimu")
        self.assertEqual(rec["published_html"], BROKEN)
        self.assertEqual(rec["published_version"], 1)
        rec["html"] = "<html>edited draft</html>"
        # Live site keeps the published snapshot until republish.
        self.assertEqual(rec["published_html"], BROKEN)
        bad = new_project("u1", "X", "x",
                          '<html><img src="http://localhost/a.png">')
        self.assertTrue(publish_health(bad))


_CARDS = "".join(
    "<article class=\"card\"><h3>Story %d</h3><p>Full match "
    "report and analysis for story %d with goals, lineups and "
    "reactions from fans around the world.</p></article>"
    % (n, n) for n in range(1, 9))
RICH = ("<!DOCTYPE html><html><head><title>Umupira News</title>"
        "<meta name=\"viewport\" content=\"width=device-width\">"
        "<style>body{overflow-x:hidden}</style></head><body>"
        "<header><h1>Amakuru</h1><nav>"
        "<a href=\"#solutions\">Solutions</a></nav>"
        "<input type=\"search\" placeholder=\"Search\"></header>"
        "<main><section id=\"services\"><h2>Our Services</h2>"
        "<p>Welcome to Umupira News, your home for football news "
        "from teams all over the world, updated every day.</p>"
        + _CARDS + "</section></main>"
        "<footer>Umupira News</footer>"
        "<script>console.log(1)</script></body></html>")


class _Provider:
    def complete(self, system, messages):
        return RICH


class GenerationAutoRepairTest(unittest.TestCase):
    def test_generation_repairs_before_delivery(self):
        result = generate_build(
            _Provider(), "Build a football news blog in "
                         "Kinyarwanda, teams worldwide")
        self.assertNotIn('href="#solutions"', result["html"])
        self.assertTrue(result.get("auto_repair_fixes"))


if __name__ == "__main__":
    unittest.main()
