"""Build mode v1: HTML extraction, prompt, project storage."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent.providers import ScriptedProvider  # noqa: E402
from server.build_api import (  # noqa: E402
    build_messages, extract_html, generate_build, new_project,
    public_project, title_from_html)
from server.storage import JsonStorage  # noqa: E402
from server.usage_meter import ACTION_CREDITS  # noqa: E402

DOC = ("<!DOCTYPE html><html><head><title>Umupira News</title></head>"
       "<body><h1>Amakuru</h1><script>console.log(1)</script>"
       "</body></html>")


class BuildApiTests(unittest.TestCase):
    def test_extract_strips_fences_and_prose(self):
        self.assertEqual(extract_html("Here:\n```html\n" + DOC + "\n```"),
                         DOC)

    def test_extract_rejects_non_html(self):
        self.assertIsNone(extract_html("no site here"))
        self.assertIsNone(extract_html("<html><head></head></html>"))

    def test_title(self):
        self.assertEqual(title_from_html(DOC), "Umupira News")

    def test_generate_football_blog_prompt(self):
        provider = ScriptedProvider([DOC])
        out = generate_build(
            provider,
            "Build a football news blog in Kinyarwanda, teams worldwide")
        self.assertEqual(out["title"], "Umupira News")
        system = provider.calls[0]["system_prompt"]
        self.assertIn("BUILD MODE", system)
        self.assertIn("Kinyarwanda", system)
        self.assertIn("football", provider.calls[0]["messages"][0]["content"])

    def test_iterate_includes_current_html(self):
        msgs = build_messages("add fixtures", DOC)
        self.assertIn("add fixtures", msgs[0]["content"])
        self.assertIn("Umupira News", msgs[0]["content"])

    def test_build_credits(self):
        self.assertEqual(ACTION_CREDITS["build"], 5)

    def test_project_storage_roundtrip_per_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = JsonStorage(users_path=os.path.join(tmp, "users.json"))
            rec = new_project("u1", "Umupira News", "blog", DOC)
            storage.project_insert(rec)
            storage.project_insert(new_project("u2", "Other", "x", DOC))
            mine = storage.project_list("u1")
            self.assertEqual([r["title"] for r in mine], ["Umupira News"])
            self.assertEqual(storage.project_get(rec["id"])["html"], DOC)
            rec["title"] = "Updated"
            self.assertTrue(storage.project_update(rec))
            self.assertEqual(storage.project_list("u1")[0]["title"],
                             "Updated")
            self.assertFalse(storage.project_delete(rec["id"], "u2"))
            self.assertTrue(storage.project_delete(rec["id"], "u1"))
            self.assertEqual(storage.project_list("u1"), [])

    def test_public_project_hides_html_by_default(self):
        rec = new_project("u1", "T", "p", DOC)
        self.assertNotIn("html", public_project(rec))
        self.assertEqual(public_project(rec, include_html=True)["html"],
                         DOC)


if __name__ == "__main__":
    unittest.main()
