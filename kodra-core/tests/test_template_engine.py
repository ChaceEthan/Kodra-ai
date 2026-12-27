import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
from template_engine import (load_manifests, select_template, compose_modules,
                             customize_source, validate_template, catalog)

class TestMasterTemplateEngine(unittest.TestCase):
    def test_manifests_loaded(self):
        ids = [m["id"] for m in load_manifests()]
        self.assertEqual(ids, ["business-website", "ecommerce-store", "school-management"])
        for m in load_manifests():
            for f in ["version","stack","pages","modules","env","database","test_command","validation_status"]:
                self.assertIn(f, m)
    def test_all_templates_validate(self):
        for m in load_manifests():
            self.assertEqual(validate_template(m["_dir"]), [], m["id"])
    def test_acceptance_business(self):
        m = select_template("Build a corporate business website for my agency")
        self.assertEqual(m["id"], "business-website")
    def test_acceptance_school_management(self):
        m = select_template("Build a school management system with students, fees and teacher login")
        self.assertEqual(m["id"], "school-management")
        self.assertIn("roles", m["modules"])
    def test_acceptance_custom_assembled(self):
        # guest-first: payments do not force auth; reports -> dashboard
        modules, added, errors = compose_modules(["payments", "reports"])
        self.assertNotIn("auth", modules); self.assertIn("dashboard", modules)
        modules, added, errors = compose_modules(["roles"])
        self.assertIn("auth", modules)
        self.assertEqual(errors, [])
        m = select_template("online store to sell products with cart and checkout")
        self.assertEqual(m["id"], "ecommerce-store")
    def test_customization_applies_to_source(self):
        m = select_template("business company website")
        with tempfile.TemporaryDirectory() as d:
            dest = customize_source(m["_dir"], os.path.join(d, "out"),
                                    app_name="Nexora Ltd", brand_color="#7c3aed", language="rw")
            html = open(os.path.join(dest, "index.html")).read()
            css = open(os.path.join(dest, "styles.css")).read()
            self.assertIn("Nexora Ltd", html); self.assertIn('lang="rw"', html)
            self.assertIn("#7c3aed", css); self.assertNotIn("{{APP_NAME}}", html)
    def test_catalog_has_validation(self):
        cat = catalog()
        self.assertEqual(len(cat), 3)
        self.assertTrue(all(c["validation"]["valid"] for c in cat))
    def test_no_forced_template(self):
        self.assertIsNone(select_template("write a poem about rain"))

if __name__ == "__main__":
    unittest.main()
