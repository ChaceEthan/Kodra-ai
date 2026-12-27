"""Build mode v1: HTML extraction, prompt, project storage."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent.providers import ScriptedProvider  # noqa: E402
from server.build_api import (  # noqa: E402
    PUBLIC_SITE_CSP, SLUG_RE, BuildFailed, build_messages,
    extract_html, generate_build, new_project, public_project,
    publish_project, title_from_html,
    unpublish_project)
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

    def test_publish_unpublish_and_slug_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = JsonStorage(users_path=os.path.join(tmp, "users.json"))
            rec = new_project("u1", "Umupira News", "blog", DOC)
            storage.project_insert(rec)
            self.assertFalse(public_project(rec)["published"])
            self.assertIsNone(public_project(rec)["public_path"])
            publish_project(rec)
            storage.project_update(rec)
            slug = rec["public_slug"]
            self.assertTrue(SLUG_RE.match(slug))
            self.assertEqual(public_project(rec)["public_path"],
                             "/p/" + slug)
            found = storage.project_get_by_slug(slug)
            self.assertEqual(found["id"], rec["id"])
            unpublish_project(rec)
            storage.project_update(rec)
            self.assertIsNone(storage.project_get_by_slug(slug))
            self.assertIsNone(public_project(rec)["public_path"])

    def test_public_site_csp_sandboxes_generated_code(self):
        self.assertIn("sandbox allow-scripts", PUBLIC_SITE_CSP)
        self.assertIn("connect-src 'none'", PUBLIC_SITE_CSP)
        self.assertNotIn("allow-same-origin", PUBLIC_SITE_CSP)
        # v2: test photos/videos load, Kodra API still unreachable.
        self.assertIn("img-src https:", PUBLIC_SITE_CSP)
        self.assertIn("media-src https:", PUBLIC_SITE_CSP)
        self.assertIn("form-action 'none'", PUBLIC_SITE_CSP)

    def test_salvage_closes_truncated_document(self):
        doc = extract_html(
            "<!DOCTYPE html><html><head><title>Zira</title></head>"
            "<body><h1>Zira Movies streaming</h1><script>var x=1")
        self.assertTrue(doc.endswith("</script></body></html>"))

    def test_generate_retries_compact_after_provider_failure(self):
        class Flaky:
            def __init__(self):
                self.calls = 0
            def complete(self, system, messages):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("provider timeout 503")
                self.system = system
                return DOC
        provider = Flaky()
        out = generate_build(provider, "Build Zira Movies with login")
        self.assertEqual(provider.calls, 2)
        self.assertIn("COMPACT RETRY", provider.system)
        self.assertEqual(out["title"], "Umupira News")

    def test_generate_truncated_then_complete_retry_wins(self):
        truncated = ("<!DOCTYPE html><html><head><title>Half</title>"
                     "</head><body><h1>Half built site here</h1>")
        provider = ScriptedProvider([truncated, DOC])
        out = generate_build(provider, "Build a movie site")
        self.assertEqual(out["title"], "Umupira News")

    def test_generate_salvage_when_retry_also_truncates(self):
        truncated = ("<!DOCTYPE html><html><head><title>Half</title>"
                     "</head><body><h1>Half built site here</h1>"
                     "<script>go()")
        provider = ScriptedProvider([truncated, "no html at all"])
        out = generate_build(provider, "Build a movie site")
        self.assertTrue(out["html"].endswith("</html>"))

    def test_generate_busy_message_never_more_specifically(self):
        class Down:
            def complete(self, system, messages):
                raise RuntimeError("HTTP 503 overloaded")
        with self.assertRaises(BuildFailed) as ctx:
            generate_build(Down(), "Build a big movie site")
        self.assertEqual(ctx.exception.kind, "busy")
        self.assertIn("busy building", str(ctx.exception))
        self.assertNotIn("specifically", str(ctx.exception))
        self.assertIn("not charged", str(ctx.exception))

    def test_system_prompt_v2_complete_sites(self):
        from server.build_api import SYSTEM_PROMPT
        for needle in ("MOBILE-FIRST", "clamp()", "picsum.photos",
                       "gtv-videos-bucket", "onerror", "LOGIN",
                       "localStorage", "360px"):
            self.assertIn(needle, SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
