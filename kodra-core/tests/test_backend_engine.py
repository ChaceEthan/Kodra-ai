"""Phase 06 acceptance: school / church / ecommerce /
multi-tenant SaaS / custom backend generation, tenant isolation,
permissions, pagination, generated-code validation."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.backend_engine import (  # noqa: E402
    backend_catalog, entity_specs, generate_backend, needs_backend,
    paginate, permission_allowed, permissions_matrix, tenant_filter,
    validate_backend)
from server.orchestrator import build_blueprint  # noqa: E402


def pkg(prompt, title="Test App"):
    return generate_backend(build_blueprint(prompt), title, prompt)


class AcceptanceTest(unittest.TestCase):
    def test_school_backend(self):
        b = pkg("Build a complete school management system with "
                "students, attendance, examinations and fees")
        self.assertTrue(b["needed"])
        for e in ("students", "teachers", "classes", "attendance",
                  "examinations", "fees"):
            self.assertIn(e, b["entities"])
        schema = b["files"]["supabase/schema.sql"]
        self.assertIn("references classes(id)", schema)
        self.assertIn("admission_no text not null unique", schema)
        self.assertEqual(validate_backend(b["files"]), [])

    def test_church_backend(self):
        b = pkg("Build a church management system with members, "
                "events and offerings")
        self.assertTrue(b["needed"])
        for e in ("members", "events", "offerings", "groups"):
            self.assertIn(e, b["entities"])
        self.assertIn("references members(id)",
                      b["files"]["supabase/schema.sql"])
        self.assertEqual(validate_backend(b["files"]), [])

    def test_ecommerce_backend(self):
        b = pkg("Build an e-commerce store with products, cart "
                "and checkout")
        self.assertTrue(b["needed"])
        for e in ("products", "orders", "customers", "categories"):
            self.assertIn(e, b["entities"])
        api = json.loads(b["files"]["server/openapi.json"])
        self.assertIn("/api/products", api["paths"])
        self.assertIn("/api/orders/{id}", api["paths"])
        self.assertEqual(validate_backend(b["files"]), [])

    def test_multi_tenant_saas_backend(self):
        b = pkg("Build a multi-tenant SaaS platform where each "
                "organization has its own users and subscription")
        self.assertTrue(b["needed"])
        self.assertIn("organizations", b["entities"])
        self.assertIn("subscriptions", b["entities"])
        schema = b["files"]["supabase/schema.sql"]
        self.assertIn("create policy tenant_isolation", schema)
        self.assertIn("current_setting('app.tenant_id'", schema)
        index = b["files"]["server/index.js"]
        self.assertIn("tenantFilter(store[entity.name], "
                      "req.user.tenant_id)", index)
        self.assertEqual(validate_backend(b["files"]), [])

    def test_custom_backend(self):
        b = pkg("Build a pet grooming booking system with owners, "
                "pets and appointments")
        self.assertTrue(b["needed"])
        self.assertEqual(b["entities"],
                         ["owners", "pets", "appointments"])
        self.assertIn("references pets(id)",
                      b["files"]["supabase/schema.sql"])
        self.assertEqual(validate_backend(b["files"]), [])

    def test_static_sites_get_no_backend(self):
        for prompt in ("Build a business website for a consulting "
                       "company",
                       "Build a portfolio website for a photographer",
                       "Build a football news blog"):
            b = pkg(prompt)
            self.assertFalse(b["needed"], prompt)
            self.assertEqual(b["files"], {})

    def test_generated_files_complete(self):
        b = pkg("Build a school management system")
        for name in ("server/index.js", "server/logic.js",
                     "server/package.json", "server/openapi.json",
                     "server/permissions.json", "server/.env.example",
                     "server/README.md", "supabase/schema.sql",
                     "supabase/migrations/001_init.sql",
                     "supabase/SQLITE.md"):
            self.assertIn(name, b["files"], name)
        env = b["files"]["server/.env.example"]
        self.assertIn("REQUIRED", env)
        self.assertIn("OPTIONAL", env)
        index = b["files"]["server/index.js"]
        for needle in ("scryptSync", "rate limited", "Access-Control-Allow-Origin",
                       "/api/health", "/api/reports/summary",
                       "config_blocked", "duplicate reference",
                       "audit("):
            self.assertIn(needle, index, needle)
        # Never fake success.
        self.assertNotIn("payment successful", index.lower())
        self.assertNotIn("notification sent", index.lower())


class LogicTest(unittest.TestCase):
    def test_permissions_matrix(self):
        bp = build_blueprint("school management system")
        matrix = permissions_matrix(bp, entity_specs(bp))
        self.assertTrue(permission_allowed(matrix, "admin",
                                           "students", "delete"))
        self.assertTrue(permission_allowed(matrix, "teacher",
                                           "students", "create"))
        self.assertFalse(permission_allowed(matrix, "student",
                                            "students", "delete"))
        self.assertFalse(permission_allowed(matrix, "nobody",
                                            "students", "read"))

    def test_tenant_isolation(self):
        rows = [{"id": 1, "tenant_id": "a"}, {"id": 2,
                                              "tenant_id": "b"},
                {"id": 3, "tenant_id": "a"}]
        self.assertEqual([r["id"] for r in tenant_filter(rows, "a")],
                         [1, 3])
        self.assertEqual(tenant_filter(rows, "c"), [])

    def test_pagination_search_filter_sort(self):
        rows = [{"name": "n%d" % i, "status": "open" if i % 2
                 else "closed", "tenant_id": "a"}
                for i in range(25)]
        page = paginate(rows, page=2, per_page=10)
        self.assertEqual((page["total"], len(page["data"]),
                          page["pages"]), (25, 10, 3))
        found = paginate(rows, search="n7")
        self.assertEqual(found["total"], 1)
        closed = paginate(rows, filters={"status": "closed"})
        self.assertEqual(closed["total"], 13)
        desc = paginate(rows, sort="-name", per_page=3)
        self.assertEqual(desc["data"][0]["name"], "n9")

    def test_needs_backend_rules(self):
        self.assertTrue(needs_backend(
            {"app_type": "ecommerce"}, "shop"))
        self.assertFalse(needs_backend(
            {"app_type": "business"}, "company site"))
        self.assertTrue(needs_backend(
            {"app_type": "general"}, "multi-tenant saas platform"))

    def test_catalog_honest(self):
        catalog = backend_catalog()
        self.assertIn("PostgreSQL", catalog["generate_schema"])
        for tech in ("GraphQL", "WebSocket", "MySQL", "MongoDB",
                     "Firebase"):
            self.assertIn(tech, catalog["knowledge_only"])
        self.assertIn("config-blocked", catalog["notifications"])
        self.assertIn("never fake", catalog["payments"])


@unittest.skipUnless(shutil.which("node"), "node not available")
class GeneratedJsSmokeTest(unittest.TestCase):
    def test_logic_js_runs(self):
        b = pkg("Build a school management system")
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "logic.js"), "w") as fh:
                fh.write(b["files"]["server/logic.js"])
            script = (
                "import {permissionAllowed, tenantFilter, paginate,"
                " validateRecord} from './logic.js';"
                "const m={admin:{students:['read','delete']},"
                "student:{students:['read']}};"
                "console.log(permissionAllowed(m,'admin','students',"
                "'delete'), permissionAllowed(m,'student','students',"
                "'delete'));"
                "const rows=[{id:1,tenant_id:'a',name:'Ann'},"
                "{id:2,tenant_id:'b',name:'Bob'}];"
                "console.log(tenantFilter(rows,'a').length,"
                " paginate(rows,{search:'bob'}).total);"
                "console.log(validateRecord({fields:[{name:'amount',"
                "type:'numeric',required:true}]},{}).length);")
            run = subprocess.run(
                ["node", "--input-type=module", "-e", script],
                cwd=tmp, capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("true false", run.stdout)
            self.assertIn("1 1", run.stdout)
            self.assertIn("1", run.stdout.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
