"""Auth only when requested or inherent (Isaac 2026-12-27):
FlowDesk SaaS landing came with login/create account unasked."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

from auth_policy import auth_decision, auth_ui_present  # noqa: E402
import build_api  # noqa: E402
from orchestrator import build_blueprint  # noqa: E402
from qa_engine import run_qa  # noqa: E402

RICH = ("<!DOCTYPE html><html><head><meta name=\"viewport\" "
        "content=\"width=device-width\"><style>body{color:#111;"
        "background:#fff;overflow-x:hidden}img{max-width:100%}</style>"
        "</head><body><header><h1>FlowDesk</h1></header><main>"
        + "".join(
            "<article><h2>Feature %d</h2><p>Manage projects with "
            "clarity and speed for modern teams everywhere.</p>"
            "</article>" % i for i in range(8))
        + "</main><footer>FlowDesk</footer></body></html>")
WITH_LOGIN = RICH.replace(
    "</main>", "<form><label>Email</label><input type=\"email\">"
    "<label>Password</label><input type=\"password\">"
    "<button>Log in</button><button>Create account</button>"
    "</form></main>")


class AuthDecisionTest(unittest.TestCase):
    def test_public_and_guest_first_no_auth(self):
        for prompt, kind in [
                ("SaaS landing page called FlowDesk", "saas"),
                ("business website", "business"),
                ("portfolio website", "portfolio"),
                ("football blog", "blog"),
                ("restaurant website", "restaurant"),
                ("church website", "church"),
                ("school website", "school"),
                ("e-commerce store", "ecommerce"),
                ("movie streaming site", "streaming"),
                ("hotel booking website", "booking")]:
            d = auth_decision(prompt, kind)
            self.assertFalse(d["included"], prompt)

    def test_inherent_and_requested(self):
        for kind in ("school_mgmt", "church_mgmt", "hospital", "crm",
                     "finance", "inventory", "dashboard"):
            self.assertTrue(auth_decision("build it", kind)["included"],
                            kind)
        self.assertTrue(auth_decision(
            "business website with login and sign up", "business")
            ["included"])

    def test_no_login_wins(self):
        d = auth_decision("dashboard app, no login please", "dashboard")
        self.assertFalse(d["included"])
        self.assertEqual(d["mode"], "forbidden")

    def test_plan_modules_pages_prompt(self):
        plan = build_api.select_engine_plan(
            "Build a SaaS landing page called FlowDesk with pricing")
        self.assertFalse(plan["auth"]["included"])
        self.assertNotIn("auth", plan["modules"])
        self.assertFalse(any(p.lower().startswith("login")
                             for p in plan["pages"]))
        block = build_api.engine_prompt_block(
            "Build a SaaS landing page called FlowDesk")
        self.assertIn("AUTH DECISION: NOT included", block)
        shop = build_api.select_engine_plan("Build an e-commerce store")
        self.assertNotIn("auth", shop["modules"])
        mgmt = build_api.select_engine_plan(
            "Build a school management system")
        self.assertIn("auth", mgmt["modules"])
        self.assertIn("Login", mgmt["pages"])

    def test_checklists_no_forced_auth(self):
        for kind in ("ecommerce", "streaming", "restaurant", "saas",
                     "booking", "business", "blog", "portfolio"):
            self.assertNotIn("auth signup",
                             build_api.TEMPLATE_CHECKLISTS[kind], kind)
        self.assertIn("login", build_api.TEMPLATE_CHECKLISTS
                      ["school_mgmt"])

    def test_quality_gate_flags_unwanted_auth(self):
        self.assertTrue(auth_ui_present(WITH_LOGIN))
        problems = build_api.validate_build_html(
            WITH_LOGIN, "Build a SaaS landing page called FlowDesk")
        self.assertTrue(any("not requested" in p for p in problems),
                        problems)
        ok = build_api.validate_build_html(
            RICH, "Build a SaaS landing page called FlowDesk")
        self.assertFalse(any("login" in p for p in ok), ok)
        asked = build_api.validate_build_html(
            WITH_LOGIN, "Build a SaaS landing with login and sign up")
        self.assertFalse(any("not requested" in p for p in asked),
                         asked)

    def test_blueprint_and_qa(self):
        bp = build_blueprint(
            "Build a SaaS landing page called FlowDesk",
            build_api.select_engine_plan(
                "Build a SaaS landing page called FlowDesk"))
        self.assertFalse(bp["auth"]["included"])
        self.assertEqual([r["name"] for r in bp["roles"]], [])  # no auto visitor/member
        self.assertNotIn("auth", bp["features"])
        qa = run_qa(WITH_LOGIN, bp)
        case = [c for c in qa["cases"] if c["id"] == "auth-unwanted"]
        self.assertEqual(case[0]["status"], "failed")
        qa2 = run_qa(RICH, bp)
        case2 = [c for c in qa2["cases"] if c["id"] == "auth-unwanted"]
        self.assertEqual(case2[0]["status"], "passed")
        mgmt = build_blueprint("Build a school management system",
                               build_api.select_engine_plan(
                                   "Build a school management system"))
        self.assertTrue(mgmt["auth"]["included"])


if __name__ == "__main__":
    unittest.main()
