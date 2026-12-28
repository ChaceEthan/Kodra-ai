"""PR #100: project management, status, slugs, soft delete."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.build_api import (  # noqa: E402
    new_empty_project, new_project, project_status, public_project,
    publish_project, slugify_title, valid_custom_slug,
    validate_build_html)
from server.storage import JsonStorage  # noqa: E402

_CARDS = "".join(
    "<article class=\"card\"><h3>Service %d</h3>"
    "<p>Professional digital service number %d with clear pricing, "
    "delivery time and support for businesses everywhere.</p></article>"
    % (n, n) for n in range(1, 9))
GOOD = ("<!DOCTYPE html><html><head><title>SkillNova Digital</title>"
        "<meta name=\"viewport\" content=\"width=device-width, "
        "initial-scale=1\"><style>body{margin:0;overflow-x:hidden;"
        "color:#111827;background:#ffffff;font-size:16px}</style>"
        "</head><body><header><h1>SkillNova Digital</h1></header>"
        "<main><h2>Digital Services</h2><p>Websites, software and "
        "digital products for growing businesses, delivered with "
        "care and honest pricing every time.</p>" + _CARDS +
        "</main><footer>SkillNova</footer>"
        "<script>console.log(1)</script></body></html>")

# SkillNova root cause fixture: empty catalogue + interpolated
# innerHTML (pre-PR90 build) must block publish as Needs repair.
BROKEN = ("<!DOCTYPE html><html><head><title>SkillNova Digital</title>"
          "</head><body><header><h1>SkillNova Digital</h1></header>"
          "<main><h2>Digital Services</h2>"
          "<p>Our services for you.</p><div id=\"grid\"></div></main>"
          "<footer>SkillNova</footer><script>"
          "grid.innerHTML = items.map(i => `<div>${i.name}</div>`)"
          ".join('');</script></body></html>")


class ProjectManagementTests(unittest.TestCase):
    def test_empty_draft_no_html_status_not_started(self):
        rec = new_empty_project("u1", "My Idea", "application")
        self.assertEqual(rec["html"], "")
        self.assertTrue(rec["title_custom"])
        self.assertEqual(project_status(rec), "not_started")
        pub = public_project(rec)
        self.assertEqual(pub["status"], "not_started")
        self.assertFalse(pub["generated"])
        self.assertEqual(pub["project_type"], "application")
        self.assertFalse(pub["has_html"])
        self.assertEqual(pub["proposed_slug"], "my-idea")

    def test_status_ready_published_needs_repair(self):
        rec = new_project("u1", "SkillNova Digital",
                          "digital services marketplace", GOOD)
        self.assertEqual(project_status(rec), "ready")
        publish_project(rec, "skillnova-digital")
        self.assertEqual(project_status(rec), "published")
        self.assertEqual(public_project(rec)["public_path"],
                         "/p/skillnova-digital")
        broken = new_project("u1", "SkillNova Digital",
                             "digital services marketplace", BROKEN)
        self.assertEqual(project_status(broken), "needs_repair")
        problems = validate_build_html(BROKEN, broken["prompt"])
        self.assertTrue(any("innerHTML" in p for p in problems))

    def test_custom_slug_validation(self):
        self.assertTrue(valid_custom_slug("skillnova-digital"))
        self.assertFalse(valid_custom_slug("SkillNova"))
        self.assertFalse(valid_custom_slug("ab"))
        self.assertFalse(valid_custom_slug("-bad-slug-"))
        self.assertFalse(valid_custom_slug("admin"))
        self.assertFalse(valid_custom_slug("double--hyphen"))
        self.assertEqual(slugify_title("SkillNova Digital!"),
                         "skillnova-digital")

    def test_soft_delete_hides_and_frees_slug(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = JsonStorage(
                users_path=os.path.join(tmp, "users.json"))
            rec = new_project("u1", "Site", "website", GOOD)
            publish_project(rec, "my-site")
            storage.project_insert(rec)
            self.assertEqual(storage.project_slug_owner("my-site"),
                             rec["id"])
            rec["deleted_at"] = 123.0
            rec["published"] = False
            storage.project_update(rec)
            self.assertEqual(storage.project_list("u1"), [])
            self.assertIsNone(storage.project_slug_owner("my-site"))
            self.assertIsNone(storage.project_get_by_slug("my-site"))
            # record still exists for Undo
            self.assertIsNotNone(storage.project_get(rec["id"]))


if __name__ == "__main__":
    unittest.main()
