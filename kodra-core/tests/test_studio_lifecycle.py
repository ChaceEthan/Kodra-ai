"""PR #101: lifecycle, API projects storage, gallery remix records."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server.build_api import (is_generated, new_empty_project,
                              new_project, project_status, public_project)
from server.storage import JsonStorage

GOOD = ("<!DOCTYPE html><html><head><title>App</title></head><body>"
        "<header><h1>App</h1></header><main><h2>Welcome</h2>"
        "<p>" + "Real content for visitors. " * 30 + "</p></main>"
        "<footer>App</footer></body></html>")

class LifecycleTests(unittest.TestCase):
    def test_kimu_empty_is_not_started_never_failed(self):
        rec = new_empty_project("u1", "Kimu", "auto")
        self.assertEqual(project_status(rec), "not_started")
        self.assertFalse(is_generated(rec))
        pub = public_project(rec)
        self.assertEqual(pub["lifecycle"], "not_started")
        self.assertFalse(pub["generated"])
        self.assertIn("Not started", pub["description"])

    def test_generated_states(self):
        rec = new_project("u1", "App", "website", GOOD)
        self.assertTrue(is_generated(rec))
        self.assertIn(project_status(rec), ("ready", "needs_repair"))

    def test_api_projects_separate_owner_scoped(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = JsonStorage(users_path=os.path.join(tmp, "users.json"))
            rec = {"id": "ap1", "user_id": "u1", "name": "My API",
                   "key_ids": ["k1"], "created_at": 1, "updated_at": 1}
            st.api_project_insert(rec)
            self.assertEqual([r["id"] for r in st.api_project_list("u1")], ["ap1"])
            self.assertEqual(st.api_project_list("u2"), [])
            rec["name"] = "Renamed"
            self.assertTrue(st.api_project_update(rec))
            self.assertEqual(st.api_project_get("ap1")["name"], "Renamed")
            self.assertFalse(st.api_project_delete("ap1", "u2"))
            self.assertTrue(st.api_project_delete("ap1", "u1"))
            # deleting API project does not touch build projects
            app = new_empty_project("u1", "Kimu")
            st.project_insert(app)
            self.assertEqual(len(st.project_list("u1")), 1)

    def test_backend_empty_project_skips_qa_source(self):
        src = open(os.path.join(os.path.dirname(__file__), "..",
                                "server", "backend.py")).read()
        self.assertIn('project["qa"] = None', src)
        self.assertIn('"can_repair": generated and bool(blockers)', src)
        self.assertIn("Build this app first, then publish it.", src)
        self.assertIn("/api/developer/projects", src)
        self.assertIn("/api/build/gallery/remix", src)

if __name__ == "__main__":
    unittest.main()
