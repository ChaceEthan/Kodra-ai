"""Phase 03 design engine: styles, pages, branding, visual QA."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.design_engine import (  # noqa: E402
    PAGE_PLANS, STYLES, contrast_ratio, design_catalog,
    design_prompt_block, extract_branding, select_style, visual_qa)
from server.build_api import (  # noqa: E402
    engine_prompt_block, select_engine_plan, template_catalog,
    validate_build_html)

# Acceptance: 6 reference projects, distinct visual identities.
REFERENCE = [
    ("Build a premium corporate website for a consulting company",
     "corporate", "business"),
    ("Build a church website with sermons and giving",
     "church", "church"),
    ("Build a school management system with students and fees",
     "education", "school_mgmt"),
    ("Build an e-commerce store selling electronics with cart",
     "ecommerce", "ecommerce"),
    ("Build a SaaS dashboard landing page with pricing",
     "saas", "saas"),
    ("Build a mobile-first customer portal for booking",
     "mobile-first", "booking"),
]


class DesignEngineTests(unittest.TestCase):
    def test_all_styles_have_tokens(self):
        self.assertEqual(len(STYLES), 13)
        for sid, s in STYLES.items():
            for key in ("label", "primary", "accent", "bg", "surface",
                        "text", "muted", "radius", "shadow", "font",
                        "spacing", "dark", "keywords"):
                self.assertIn(key, s, sid)
            # Body text must be readable on its background.
            self.assertGreaterEqual(
                contrast_ratio(s["text"], s["bg"]), 4.5, sid)

    def test_reference_projects_distinct_styles_and_pages(self):
        seen = set()
        for prompt, style_id, template in REFERENCE:
            plan = select_engine_plan(prompt)
            self.assertEqual(plan["design"]["id"], style_id, prompt)
            # PR #89: pages pruned to those justified by prompt
            self.assertTrue(set(plan["pages"]) <=
                            set(PAGE_PLANS[template]) |
                            {"Login/Sign up"}, prompt)
            self.assertTrue(plan["pages"], prompt)
            seen.add(style_id)
        self.assertEqual(len(seen), 6)

    def test_school_mgmt_page_discovery_complete(self):
        pages = PAGE_PLANS["school_mgmt"]
        for page in ("Dashboard", "Students", "Attendance",
                     "Examinations", "Finance/Fees", "Reports",
                     "Settings", "Login"):
            self.assertIn(page, pages)

    def test_user_override_and_picker_and_dark(self):
        self.assertEqual(select_style(
            "Build a shop, luxury elegant gold design")["id"], "luxury")
        self.assertEqual(select_style(
            "Build a blog. Design style: minimalist")["id"],
            "minimalist")
        dark = select_style("Build a business website, dark mode")
        self.assertTrue(dark["dark"])
        self.assertEqual(select_style(
            "Build a luxury hotel, light theme")["dark"], False)

    def test_branding_extraction_applies_tokens(self):
        brand = extract_branding(
            "Build a store called TechNova selling phones, "
            "brand colors #7c3aed and #f59e0b")
        self.assertEqual(brand["name"], "TechNova")
        style = select_style(
            "Build a store called TechNova, colors #7c3aed #f59e0b")
        self.assertEqual(style["primary"], "#7c3aed")
        self.assertEqual(style["accent"], "#f59e0b")

    def test_design_block_in_generation_prompt(self):
        block = engine_prompt_block(
            "Build a school management system with fees")
        for needle in ("DESIGN INTELLIGENCE", "Educational",
                       "--primary:#4338ca", "PAGE PLAN", "Attendance",
                       "COMPONENT LIBRARY", "RESPONSIVE 320-1920",
                       "empty state", "4.5:1"):
            self.assertIn(needle, block)
        self.assertIn("Style:", design_prompt_block("Build a shop"))

    def test_visual_qa_catches_problems(self):
        bad = ("<html><head><title>X</title><style>"
               "body{color:#aaaaaa;background:#bbbbbb;font-size:9px}"
               ".w{width:1200px}</style></head><body><main>"
               "<img src='x.jpg'><p>hello world content here</p>"
               "</main></body></html>")
        joined = "; ".join(visual_qa(bad))
        for needle in ("viewport", "overflow-x", "alt text", "onerror",
                       "font-size", "fixed width", "contrast"):
            self.assertIn(needle, joined)
        # And the quality gate surfaces them for self-repair.
        self.assertTrue(any("visual QA" in p for p in
                            validate_build_html(bad, "Build a site")))

    def test_visual_qa_clean_doc_passes(self):
        good = ("<html><head><meta name=\"viewport\" content=\"x\">"
                "<style>body{overflow-x:hidden;color:#111827;"
                "background:#ffffff;font-size:16px}</style></head>"
                "<body><main><img src='x.jpg' alt='Phone' "
                "onerror=\"this.style.display='none'\">"
                "</main></body></html>")
        self.assertEqual(visual_qa(good), [])

    def test_admin_catalog_has_design(self):
        cat = template_catalog()
        self.assertEqual(len(cat["design"]["styles"]), 13)
        self.assertIn("school_mgmt", cat["design"]["page_plans"])
        self.assertEqual(len(design_catalog()["styles"]), 13)


if __name__ == "__main__":
    unittest.main()
