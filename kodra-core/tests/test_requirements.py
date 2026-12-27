"""PR #90 master correction regression tests.

SkillNova root cause: flat keyword scoring classified a digital
services MARKETPLACE selling school/church management software as
a school management system. Primary-objective classification must
win; catalog categories are incidental.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.build_api import (blueprint_for, select_engine_plan,
                              validate_build_html)
from server.orchestrator import (advance_job, detect_type, new_job,
                                 public_job)
from server.qa_engine import (empty_catalogue_sections, run_qa,
                              unsafe_innerhtml)
from server.requirements import (analyze_requirements, classify,
                                 summarize_long_prompt)
from server.template_engine import select_template

SKILLNOVA = (
    "Build SkillNova Digital, a digital services marketplace and "
    "digital products platform selling website development, school "
    "management software and church management software. Include "
    "service catalogue, service detail pages, digital product "
    "catalogue, customer accounts, shopping cart, order "
    "management, custom project requests, administrator dashboard, "
    "file uploads and secure downloads.")

PROMPTS = {
    "A_portfolio": "Build a professional developer portfolio "
                   "website without authentication",
    "B_restaurant": "Build a professional restaurant website with "
                    "a public menu",
    "C_marketplace": SKILLNOVA,
    "D_school": "Build a complete school management system with "
                "student registration, attendance, examinations "
                "and fees",
    "E_church": "Build a church management application with "
                "members, groups, events and offerings",
    "F_custom": "Build a pet grooming appointment app for a small "
                "salon with no existing template",
}


class ClassificationTests(unittest.TestCase):
    def test_a_portfolio_no_auth(self):
        spec = analyze_requirements(PROMPTS["A_portfolio"])
        self.assertEqual(spec["app_type"], "portfolio")
        self.assertEqual(spec["roles"], [])
        plan = select_engine_plan(PROMPTS["A_portfolio"])
        self.assertFalse(plan["auth"]["included"])

    def test_b_restaurant_menu(self):
        spec = analyze_requirements(PROMPTS["B_restaurant"])
        self.assertEqual(spec["app_type"], "restaurant")
        self.assertIn("Menu", spec["pages"])
        self.assertIn("menu", spec["features"]["explicit"]
                      + spec["features"]["necessary"])

    def test_c_marketplace_not_school_or_church(self):
        cls = classify(SKILLNOVA)
        self.assertEqual(cls["type"], "ecommerce")
        self.assertEqual(cls["subtype"], "marketplace")
        self.assertIn("education", cls["incidental_industries"])
        self.assertIn("church", cls["incidental_industries"])
        spec = analyze_requirements(SKILLNOVA)
        self.assertEqual(spec["name"], "SkillNova Digital")
        for page in ("Services Catalog", "Cart", "Checkout",
                     "Orders", "Custom Project Request",
                     "Admin Dashboard"):
            self.assertIn(page, spec["pages"])
        for forbidden in ("Students", "Attendance", "Examinations",
                          "Members", "Offerings/Tithes"):
            self.assertNotIn(forbidden, spec["pages"])
        self.assertNotIn("students", spec["entities"])
        self.assertIn("services", spec["entities"])
        # Whole pipeline agrees: plan, blueprint, template, type.
        plan = select_engine_plan(SKILLNOVA)
        self.assertEqual(plan["template"], "ecommerce")
        self.assertEqual(plan["subtype"], "marketplace")
        self.assertEqual(plan["industry_pack"], "industry-retail")
        self.assertEqual(plan["master_template"]["id"],
                         "ecommerce-store")
        self.assertTrue(plan["auth"]["included"])  # accounts asked
        bp = blueprint_for(SKILLNOVA, plan)
        self.assertEqual(bp["app_type"], "ecommerce")
        self.assertEqual(bp["subtype"], "marketplace")
        page_names = [p["name"] for p in bp["pages"]]
        self.assertIn("Services Catalog", page_names)
        self.assertNotIn("Students", page_names)
        self.assertEqual(detect_type(SKILLNOVA), "ecommerce")
        self.assertEqual(select_template(SKILLNOVA)["id"],
                         "ecommerce-store")

    def test_d_school_management(self):
        spec = analyze_requirements(PROMPTS["D_school"])
        self.assertEqual(spec["app_type"], "school_mgmt")
        self.assertIn("Students", spec["pages"])
        self.assertIn("teacher",
                      [r["name"] for r in spec["roles"]])

    def test_e_church_management(self):
        spec = analyze_requirements(PROMPTS["E_church"])
        self.assertEqual(spec["app_type"], "church_mgmt")
        self.assertIn("Members", spec["pages"])

    def test_f_custom_not_forced(self):
        spec = analyze_requirements(PROMPTS["F_custom"])
        self.assertNotIn(spec["app_type"],
                         ("school_mgmt", "church_mgmt", "hospital"))
        plan = select_engine_plan(PROMPTS["F_custom"])
        self.assertNotEqual(plan["template"], "school_mgmt")

    def test_distinct_blueprints_a_to_f(self):
        sets = []
        for prompt in PROMPTS.values():
            bp = blueprint_for(prompt)
            sets.append(tuple(p["name"] for p in bp["pages"]))
        self.assertEqual(len(set(sets)), len(sets))

    def test_long_prompt_not_silently_truncated(self):
        long_prompt = ("Build a marketplace. " + " ".join(
            "Requirement %d: include feature page %d with search."
            % (i, i) for i in range(300)))
        spec = analyze_requirements(long_prompt)
        self.assertEqual(spec["original_prompt"], long_prompt)
        self.assertEqual(spec["prompt_chars"], len(long_prompt))
        summary = summarize_long_prompt(long_prompt, limit=1000)
        self.assertTrue(summary["truncated"])
        self.assertEqual(summary["original_chars"],
                         len(long_prompt))
        self.assertIn("note", summary)


EMPTY_CATALOG_DOC = """<!DOCTYPE html><html lang="en"><head>
<title>SkillNova Digital</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{margin:0;overflow-x:hidden;color:#111111;
background:#ffffff;font-size:16px} .grid{display:grid}</style></head>
<body><header><h1>SkillNova Digital</h1></header><main>
<h2>Digital Services</h2><p>Browse our digital services below.</p>
<div class="services-grid"></div>
<h2>About us</h2><p>%s</p></main>
<footer>SkillNova</footer>
<script>const el=document.body;
el.innerHTML=`<div>${item.name}</div>`;</script>
</body></html>""" % ("We build digital products for clients. " * 30)


class QualityGateTests(unittest.TestCase):
    def test_empty_catalogue_and_innerhtml_detected(self):
        self.assertTrue(empty_catalogue_sections(EMPTY_CATALOG_DOC))
        self.assertTrue(unsafe_innerhtml(EMPTY_CATALOG_DOC))
        self.assertFalse(unsafe_innerhtml(
            "el.innerHTML=`<div>${escapeHtml(item.name)}</div>`;"))
        self.assertFalse(unsafe_innerhtml(
            "el.innerHTML='<b>static</b>';"))
        problems = validate_build_html(EMPTY_CATALOG_DOC, SKILLNOVA)
        joined = " ".join(problems)
        self.assertIn("innerHTML", joined)
        self.assertIn("empty catalogue", joined)

    def test_qa_score_capped_by_security_failure(self):
        qa = run_qa(EMPTY_CATALOG_DOC,
                    {"pages": [], "features": [], "roles": [],
                     "auth": {"included": False}})
        self.assertLessEqual(qa["score"], 59)
        self.assertEqual(qa["score_cap"], 59)
        self.assertFalse(qa["ready_for_review"])
        self.assertTrue(qa["blockers"])
        # Skipped never counted as passed.
        self.assertGreater(qa["skipped"], 0)
        passed_cases = [c for c in qa["cases"]
                        if c["status"] == "passed"]
        self.assertEqual(qa["passed"], len(passed_cases))

    def test_job_events_recorded(self):
        bp = blueprint_for(PROMPTS["D_school"])
        job = new_job("user1", PROMPTS["D_school"], bp)
        advance_job(job, ["requirements"], running_agent="frontend")
        advance_job(job, ["frontend", "testing"],
                    status="completed", attempts=1)
        public = public_job(job)
        self.assertGreaterEqual(len(public["events"]), 3)
        self.assertEqual(public["prompt"], PROMPTS["D_school"])


if __name__ == "__main__":
    unittest.main()
