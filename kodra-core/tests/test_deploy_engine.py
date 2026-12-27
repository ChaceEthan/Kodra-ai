"""Phase 08 preview/export/deploy acceptance tests.

Honest scope: Kodra publish link is the only live deployment;
Render/Vercel/Netlify/Docker are config exports in the ZIP.
No fake cloud, no invented URLs.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

from server.build_api import blueprint_for, template_catalog  # noqa: E402
from server.deploy_engine import (  # noqa: E402
    MAX_IMPORT_BYTES, apply_visual_edit, deploy_files,
    deployment_catalog, duplicate_record, rename_record,
    set_archived, validate_edit, validate_import)
from server.qa_engine import run_qa  # noqa: E402

DOC = """<!DOCTYPE html><html lang="en"><head><title>Old Name</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>:root{--brand:#111111;--primary:#222222}
body{color:#111111;background:#ffffff;overflow-x:hidden}
.wrap{max-width:1100px;margin:auto}button{min-height:44px;padding:12px}
@media (max-width:600px){.wrap{padding:8px}}</style></head>
<body><header><nav><a href="#services">Services</a>
<a href="#about">About Team</a><a href="#projects">Projects</a>
<a href="#testimonials">Testimonials</a><a href="#pricing">Pricing</a>
<a href="#faq">FAQ</a><a href="#contact">Contact</a></nav></header>
<main class="wrap"><h1>Old Name</h1>
<p>Welcome to our company. We build reliable products for small
businesses, schools and shops, with honest pricing, friendly
support and real sample content for every visitor today.</p>
<section id="services"><h2>Services</h2><p>Design, hosting and
support services explained clearly for customers.</p></section>
<section id="about"><h2>About Team</h2><p>Our team story and
the people behind the work we deliver daily.</p></section>
<section id="projects"><h2>Projects</h2><p>Recent projects with
results, photos and customer stories included here.</p></section>
<section id="testimonials"><h2>Testimonials</h2><p>Customers
say the service is fast, kind and dependable always.</p></section>
<section id="pricing"><h2>Pricing</h2><p>Starter ten dollars,
growth twenty dollars, team forty dollars monthly.</p></section>
<section id="faq"><h2>FAQ</h2><p>Common questions answered in
plain language for new customers joining us.</p></section>
<section id="contact"><h2>Contact</h2><p>Email us any time and
we reply within one working day, guaranteed.</p></section>
<form id="auth"><label for="em">Email</label>
<input id="em" type="email">
<button type="submit">Log in</button>
<button id="signupBtn" type="button">Sign up</button>
<button id="logoutBtn" type="button">Log out</button></form>
<button id="go" type="button">Shop now</button></main>
<footer>Footer</footer>
<script>document.getElementById('go')
.addEventListener('click',function(){});
document.getElementById('signupBtn')
.addEventListener('click',function(){});
document.getElementById('logoutBtn')
.addEventListener('click',function(){});</script>
</body></html>"""


class DeployEngineTests(unittest.TestCase):
    def test_deploy_files_static_and_backend(self):
        static = deploy_files("My Shop", False)
        for name in ("render.yaml", "vercel.json", "netlify.toml",
                     "DEPLOY.md"):
            self.assertIn(name, static)
        self.assertNotIn("Dockerfile", static)
        json.loads(static["vercel.json"])  # valid JSON
        self.assertIn("runtime: static", static["render.yaml"])
        self.assertNotIn("-api", static["render.yaml"])
        self.assertIn("YOUR OWN hosting", static["DEPLOY.md"])
        self.assertIn("does not create cloud", static["DEPLOY.md"])

        full = deploy_files("School App", True)
        for name in ("Dockerfile", "docker-compose.yml"):
            self.assertIn(name, full)
        self.assertIn("school-app-api", full["render.yaml"])
        self.assertIn("sync: false", full["render.yaml"])
        self.assertIn("USER node", full["Dockerfile"])
        self.assertIn("never commit real secrets",
                      full["docker-compose.yml"])
        # No invented live URLs / credentials anywhere.
        blob = "\n".join(full.values())
        self.assertNotIn("onrender.com", blob)
        self.assertNotIn("vercel.app", blob)
        self.assertNotIn("netlify.app", blob)

    def test_catalog_honest_matrix(self):
        cat = deployment_catalog()
        by_id = {p["id"]: p["status"] for p in cat["providers"]}
        self.assertEqual(by_id["kodra-publish"], "live")
        for pid in ("render", "vercel", "netlify", "docker"):
            self.assertEqual(by_id[pid], "config-export", pid)
        for pid in ("railway", "cloudflare", "fly",
                    "aws-gcp-azure", "github", "custom-domain"):
            self.assertEqual(by_id[pid], "not-integrated", pid)
        self.assertIn("viewport simulation", cat["preview"])
        # Admin catalog carries it.
        self.assertIn("deployment", template_catalog())

    def test_visual_edit_title_and_brand(self):
        out = apply_visual_edit(DOC, "TechNova", "#7C3AED")
        self.assertIn("<title>TechNova</title>", out)
        self.assertIn("<h1>TechNova</h1>", out)
        self.assertIn("--brand:#7c3aed", out)
        self.assertIn("--primary:#7c3aed", out)
        # No CSS vars in source -> override block injected.
        plain = "<html><head><title>X</title></head><body>hi</body></html>"
        out2 = apply_visual_edit(plain, None, "#ff0000")
        self.assertIn("--brand:#ff0000", out2)
        # Bad colour / empty title change nothing dangerous.
        self.assertEqual(apply_visual_edit(DOC, "", "red;evil"), DOC)
        # Title is escaped, not injected.
        out3 = apply_visual_edit(DOC, "<script>x</script>", None)
        self.assertNotIn("<title><script>", out3)

    def test_edit_and_import_validation(self):
        self.assertEqual(validate_edit(DOC), [])
        self.assertTrue(validate_edit(""))
        secret = DOC + "<script>var k='sk-" + "a" * 24 + "'</script>"
        problems = validate_edit(secret)
        self.assertTrue(problems)
        self.assertNotIn("sk-", problems[0])  # value never echoed

        self.assertEqual(validate_import("site.html", DOC), [])
        self.assertTrue(validate_import("site.zip", DOC))
        self.assertTrue(validate_import("site.html", ""))
        self.assertTrue(validate_import("site.html", "just text"))
        self.assertTrue(validate_import("site.html", secret))
        big = "<html><body>" + "x" * MAX_IMPORT_BYTES + "</body></html>"
        self.assertTrue(any("1 MB" in p
                            for p in validate_import("s.html", big)))

    def test_dashboard_record_ops(self):
        record = {"id": "abc", "user_id": "u1", "title": "Shop",
                  "html": DOC, "published": True,
                  "public_slug": "slug123456", "archived": False,
                  "versions": [{"id": "v1", "html": DOC}]}
        copy_record = duplicate_record(record)
        self.assertNotEqual(copy_record["id"], "abc")
        self.assertEqual(copy_record["title"], "Shop copy")
        self.assertFalse(copy_record["published"])
        self.assertIsNone(copy_record["public_slug"])
        self.assertEqual(copy_record["user_id"], "u1")
        copy_record["versions"].append({"id": "v2"})
        self.assertEqual(len(record["versions"]), 1)  # deep copy

        self.assertIsNone(rename_record(dict(record), "  "))
        renamed = rename_record(dict(record), "New Name")
        self.assertEqual(renamed["title"], "New Name")

        archived = set_archived(dict(record), True)
        self.assertTrue(archived["archived"])
        self.assertFalse(archived["published"])  # site offline
        self.assertEqual(archived["public_slug"], "slug123456")
        unarchived = set_archived(archived, False)
        self.assertFalse(unarchived["archived"])

    def test_readiness_gate_inputs(self):
        # Clean page: no QA blockers -> publish allowed.
        bp = blueprint_for("Build a corporate business website")
        qa = run_qa(DOC, bp, {"needed": False, "files": {}})
        critical = [f for f in qa["failures"]
                    if f["severity"] == "critical"]
        self.assertEqual(critical, [], qa["failures"])
        # Dead button + broken nav -> blockers -> publish blocked.
        broken = DOC.replace(
            '<button id="go" type="button">Shop now</button>',
            '<a href="#nowhere">Go</a><button>Dead</button>')
        qa2 = run_qa(broken, bp, {"needed": False, "files": {}})
        self.assertTrue(qa2["blockers"], qa2)
        self.assertFalse(qa2["ready_for_review"])


if __name__ == "__main__":
    unittest.main()
