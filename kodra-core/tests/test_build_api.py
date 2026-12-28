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
    publish_project, title_from_html, validate_build_html,
    unpublish_project)
from server.storage import JsonStorage  # noqa: E402
from server.usage_meter import ACTION_CREDITS  # noqa: E402

_CARDS = "".join(
    "<article class=\"card\"><h3>Story %d</h3>"
    "<p>Full match report and analysis for story %d with goals, "
    "lineups and reactions from fans around the world.</p></article>"
    % (n, n) for n in range(1, 9))
DOC = ("<!DOCTYPE html><html><head><title>Umupira News</title>"
       "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
       "<style>body{margin:0;overflow-x:hidden;color:#111827;background:#ffffff;font-size:16px}</style></head>"
       "<body><header><h1>Amakuru</h1>"
       "<input type=\"search\" placeholder=\"Search\">"
       "</header>"
       "<main><h2>Top stories today</h2>"
       "<p>Welcome to Umupira News, your home for football news "
       "from teams all over the world, updated every day.</p>"
       + _CARDS +
       "<video controls src=\"https://example.com/test.mp4\"></video>"
       "</main><footer>Umupira News</footer>"
       "<script>console.log(1)</script>"
       "</body></html>")

# Isaac 2026-12-27: published Zira Movies was header + search +
# footer only, body empty. This must never pass as success.
EMPTY_BODY_DOC = (
    "<!DOCTYPE html><html><head><title>Zira Movies</title></head>"
    "<body><header><h1>ZIRA MOVIES</h1>"
    "<input placeholder=\"Search movies, genres...\">"
    "</header><main id=\"app\"></main>"
    "<footer>© 2025 Zira Movies. Demo streaming platform stored "
    "locally.</footer>"
    "<script>renderMovies(movies)</script></body></html>")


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
        # Truncated AFTER the full static content: salvage is usable
        # and passes the quality gate, so it may be returned.
        truncated = DOC.replace("</main>", "").split("<video")[0]
        provider = ScriptedProvider([truncated, "no html at all"])
        out = generate_build(provider, "Build a football news blog")
        self.assertTrue(out["html"].endswith("</html>"))

    def test_quality_gate_rejects_empty_body(self):
        problems = validate_build_html(
            EMPTY_BODY_DOC,
            "Build Zira Movies streaming with search, Watch Now, "
            "Sign up / Log in / Log out")
        joined = "; ".join(problems)
        self.assertIn("empty main", joined)
        self.assertIn("catalog", joined)
        self.assertIn("login requested but missing", joined)
        self.assertIn("no <video>", joined)

    def test_quality_gate_accepts_rich_static_doc(self):
        self.assertEqual(validate_build_html(
            DOC, "Build a football news blog with search, login, "
                 "watch video"), [])

    def test_quality_gate_rejects_broken_js(self):
        broken = DOC.replace("console.log(1)", "function go( {")
        problems = validate_build_html(broken, "Build a blog")
        self.assertTrue(any("syntax error" in p for p in problems))

    def test_generate_empty_body_retries_then_recovers(self):
        provider = ScriptedProvider([EMPTY_BODY_DOC, DOC])
        out = generate_build(
            provider,
            "Build Zira Movies with search, login and watch video")
        self.assertEqual(out["title"], "Umupira News")
        # Compact retry was told exactly what failed the gate.
        self.assertIn("SELF-REPAIR",
                      provider.calls[1]["system_prompt"])
        self.assertIn("empty main",
                      provider.calls[1]["system_prompt"])

    def test_generate_broken_fails_incomplete_no_charge(self):
        # PR #102: quality-gate rejection is generation incomplete,
        # never capacity/"busy", and never says tap Allow build.
        provider = ScriptedProvider(
            [EMPTY_BODY_DOC, EMPTY_BODY_DOC, EMPTY_BODY_DOC])
        with self.assertRaises(BuildFailed) as ctx:
            generate_build(provider, "Build Zira Movies with login")
        self.assertEqual(ctx.exception.kind, "incomplete")
        self.assertIn("incomplete app", str(ctx.exception))
        self.assertIn("Retry build", str(ctx.exception))
        self.assertNotIn("Allow build", str(ctx.exception))
        self.assertIn("not charged", str(ctx.exception))
        self.assertEqual(len(provider.calls), 3)
        self.assertIn("FINAL LEAN RETRY",
                      provider.calls[2]["system_prompt"])

    def test_generate_capacity_message_distinct(self):
        class Down:
            def complete(self, system, messages):
                raise RuntimeError("HTTP 503 overloaded")
        with self.assertRaises(BuildFailed) as ctx:
            generate_build(Down(), "Build a big movie site")
        self.assertEqual(ctx.exception.kind, "capacity")
        self.assertIn("capacity is full", str(ctx.exception))
        self.assertIn("Retry build", str(ctx.exception))
        self.assertNotIn("Allow build", str(ctx.exception))
        self.assertNotIn("specifically", str(ctx.exception))
        self.assertIn("not charged", str(ctx.exception))

    def test_generate_timeout_message_distinct(self):
        class Slow:
            def complete(self, system, messages):
                raise RuntimeError("provider timeout after 90s")
        with self.assertRaises(BuildFailed) as ctx:
            generate_build(Slow(), "Build a big movie site")
        self.assertEqual(ctx.exception.kind, "timeout")
        self.assertIn("took too long", str(ctx.exception))
        self.assertIn("smaller, faster", str(ctx.exception))
        self.assertNotIn("Allow build", str(ctx.exception))

    def test_generate_empty_reply_is_incomplete_and_recovers(self):
        provider = ScriptedProvider(["", "no html", DOC])
        out = generate_build(provider, "Build a football news blog")
        self.assertEqual(out["title"], "Umupira News")
        self.assertEqual(out["attempts"], 3)
        self.assertIn("no usable HTML",
                      provider.calls[1]["system_prompt"])

    def test_classify_provider_chain_failures(self):
        from server.build_api import classify_provider_failure

        class Chain(Exception):
            pass
        mixed = Chain("joined")
        mixed.failures = [("gemini", "timeout after 90s"),
                          ("openrouter", "HTTP 429 quota")]
        self.assertEqual(classify_provider_failure(mixed), "capacity")
        only_timeout = Chain("joined")
        only_timeout.failures = [("gemini", "timed out"),
                                 ("openrouter", "timeout")]
        self.assertEqual(
            classify_provider_failure(only_timeout), "timeout")

    def test_compact_first_sizes(self):
        from server.build_api import COMPACT_SUFFIX, SYSTEM_PROMPT
        self.assertIn("14000-18000", SYSTEM_PROMPT)
        self.assertIn("8-12 items", SYSTEM_PROMPT)
        self.assertIn("10000-12000", COMPACT_SUFFIX)

    def test_quality_gate_rich_doc_minor_signal_ignored(self):
        # Rich static content but no login/video labels: a minor
        # missing signal must not reject the whole build as busy.
        rich = DOC.replace("<button>Log in</button>", "") \
            .replace("<button>Sign up</button>", "") \
            .replace("<button>Log out</button>", "") \
            .replace("<video controls src=\"https://example.com/test.mp4\"></video>", "")
        self.assertEqual(validate_build_html(
            rich, "Build a shop with login and watch video"), [])

    def test_rich_salvage_accepted_without_second_call(self):
        truncated = DOC.replace("</main>", "").split("<video")[0]
        provider = ScriptedProvider([truncated])
        out = generate_build(provider, "Build a football news blog")
        self.assertTrue(out["html"].endswith("</html>"))
        self.assertEqual(len(provider.calls), 1)

    def test_system_prompt_v2_complete_sites(self):
        from server.build_api import SYSTEM_PROMPT
        for needle in ("MOBILE-FIRST", "clamp()", "CURATED IMAGE LIBRARY", "NEVER random",
                       "DESIGN SYSTEM", "TEMPLATE CHECKLIST",
                       "gtv-videos-bucket", "onerror", "LOGIN",
                       "localStorage", "360px", "STATIC CONTENT",
                       "empty <main>"):
            self.assertIn(needle, SYSTEM_PROMPT)


    def test_relevant_images_and_template_injected(self):
        msgs = build_messages(
            "Build an e-commerce electronics shop with cart")
        user = msgs[0]["content"]
        self.assertIn("E-COMMERCE TEMPLATE", user)
        self.assertIn("deals section with live countdown", user)
        self.assertIn("images.unsplash.com", user)
        self.assertIn("smartphone (electronics)", user)
        self.assertNotIn("picsum", user)

    def test_movie_template_and_cinema_images(self):
        from server.build_api import detect_build_type
        self.assertEqual(detect_build_type("movie streaming site"),
                         "streaming")
        user = build_messages("Build a movie streaming website")[0]["content"]
        self.assertIn("STREAMING TEMPLATE", user)
        self.assertIn("cinema screen (movies)", user)

    def test_football_blog_images(self):
        user = build_messages(
            "Nubakira blog y'amakuru y'umupira w'amaguru")[0]["content"]
        self.assertIn("football", user)

    def test_premium_template_design_and_new_types(self):
        from server.build_api import SYSTEM_PROMPT, detect_build_type
        for needle in ("PREMIUM TEMPLATE LOOK", "testimonials",
                       "FAQ accordion", "multi-column",
                       "reveal-on-scroll", "never copy a paid template"):
            self.assertIn(needle, SYSTEM_PROMPT)
        self.assertEqual(
            detect_build_type("SaaS landing page with pricing plans"),
            "saas")
        self.assertEqual(
            detect_build_type("hotel booking website"), "booking")
        user = build_messages(
            "Build a SaaS landing page for my software")[0]["content"]
        self.assertIn("SAAS LANDING TEMPLATE", user)
        user = build_messages(
            "Build a hotel booking website")[0]["content"]
        self.assertIn("BOOKING TEMPLATE", user)

    def test_production_engine_selection_modules_knowledge(self):
        from server.build_api import (select_engine_plan,
                                      template_catalog, PIPELINE_STAGES)
        plan = select_engine_plan(
            "school management system with fees payments and reports")
        self.assertEqual(plan["template"], "school_mgmt")
        self.assertIn("payments", plan["modules"])  # modules combine
        self.assertIn("crud_table", plan["modules"])
        self.assertTrue(plan["knowledge"])
        self.assertEqual(select_engine_plan(
            "church website with sermons")["template"], "church")
        self.assertEqual(select_engine_plan(
            "hospital patient appointments")["template"], "hospital")
        self.assertEqual(select_engine_plan(
            "inventory stock management")["template"], "inventory")
        user = build_messages("Build a CRM with leads")[0]["content"]
        for needle in ("PRODUCTION ENGINE PLAN", "Requirements agent",
                       "Security agent", "Testing agent",
                       "KNOWLEDGE RETRIEVED", "CRM APP"):
            self.assertIn(needle, user)
        cat = template_catalog()
        self.assertGreaterEqual(len(cat["templates"]), 17)
        self.assertEqual(cat["pipeline"], PIPELINE_STAGES)
        self.assertIn("Repair", PIPELINE_STAGES)


if __name__ == "__main__":
    unittest.main()
