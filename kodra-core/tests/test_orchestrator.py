"""Phase 05 acceptance: 12 agents, blueprints for corporate /
church mgmt / school mgmt / ecommerce / custom, completeness
verification, persistent jobs, version snapshots."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.orchestrator import (  # noqa: E402
    AGENTS, advance_job, blueprint_summary, build_blueprint,
    completeness, job_stats, new_job, public_job, public_versions,
    restore_version, snapshot_project)
from server.storage import JsonStorage  # noqa: E402


def page(*words):
    body = " ".join(words)
    return ("<!DOCTYPE html><html><head><title>T</title></head>"
            "<body><header>Home Login Sign up</header><main><h1>Home"
            "</h1><p>" + body + " " + ("content " * 80) +
            "</p></main><footer>Contact</footer></body></html>")


class AgentsTest(unittest.TestCase):
    def test_twelve_agents_with_permissions(self):
        self.assertEqual(len(AGENTS), 12)
        ids = [a["id"] for a in AGENTS]
        for expected in ("requirements", "architecture", "template",
                         "uiux", "frontend", "backend", "database",
                         "integration", "security", "testing",
                         "repair", "deployment"):
            self.assertIn(expected, ids)
        for agent in AGENTS:
            self.assertTrue(agent["responsibilities"])
            self.assertTrue(agent["permissions"])


class BlueprintAcceptanceTest(unittest.TestCase):
    def check(self, prompt, app_type, page_name, role):
        bp = build_blueprint(prompt)
        self.assertEqual(bp["app_type"], app_type)
        names = [p["name"] for p in bp["pages"]]
        self.assertIn(page_name, names)
        self.assertIn(role, [r["name"] for r in bp["roles"]])
        self.assertTrue(bp["workflows"])
        if bp["needs_backend"]:
            self.assertTrue(bp["entities"] and bp["apis"])
        tasks = bp["tasks"]
        self.assertEqual(len(tasks), len(bp["agents"]))
        # dependencies point at earlier tasks only
        for i, task in enumerate(tasks):
            for dep in task["depends_on"]:
                self.assertLess(int(dep[1:]) - 1, i)
            self.assertEqual(task["status"], "planned")
        return bp

    def test_corporate(self):
        bp = build_blueprint("Build a corporate business website "
                             "for a consulting agency")
        self.assertEqual(bp["app_type"], "business")
        self.assertIn("Services", [p["name"] for p in bp["pages"]])
        self.assertEqual(bp["roles"], [])
        self.assertFalse(bp["needs_backend"])
        self.assertNotIn("database", bp["agents"])
        self.assertNotIn("Testimonials",
                         [p["name"] for p in bp["pages"]])

    def test_church_management(self):
        self.check("Build a church management system with members, "
                   "events and offerings", "church_mgmt", "Members",
                   "pastor")

    def test_school_management(self):
        bp = self.check(
            "Build a complete school management system with "
            "students, attendance, examinations and fees",
            "school_mgmt", "Students", "teacher")
        summary = blueprint_summary(bp)
        self.assertIn("Students", summary["critical_pages"])
        self.assertIn("fees", summary["entities"])

    def test_ecommerce(self):
        bp = build_blueprint("Build an e-commerce store selling "
                             "electronics with cart and checkout")
        self.assertEqual(bp["app_type"], "ecommerce")
        self.assertIn("Checkout", [p["name"] for p in bp["pages"]])
        self.assertEqual(bp["roles"], [])  # guest-first
        self.assertIn("backend", bp["agents"])

    def test_custom(self):
        bp = build_blueprint("Build a pet grooming appointment app "
                             "for my neighbourhood")
        self.assertEqual(bp["app_type"], "general")
        self.assertTrue(bp["pages"])
        self.assertIn("booking", bp["features"])


class PromptFirstBlueprintTest(unittest.TestCase):
    """PR #89 acceptance: distinct blueprints, justified features,
    agents only when needed."""
    def test_distinct_blueprints(self):
        portfolio = build_blueprint(
            "Build a professional developer portfolio")
        school = build_blueprint(
            "Build a school management system with students, "
            "attendance, examinations and fees")
        church = build_blueprint(
            "Build a church management application with members "
            "and offerings")
        custom = build_blueprint(
            "Build a pet grooming appointment app")
        page_sets = {tuple(p["name"] for p in bp["pages"])
                     for bp in (portfolio, school, church, custom)}
        self.assertEqual(len(page_sets), 4)
        self.assertIn("Projects",
                      [p["name"] for p in portfolio["pages"]])
        self.assertNotIn("database", portfolio["agents"])
        self.assertNotIn("backend", portfolio["agents"])
        self.assertEqual(portfolio["roles"], [])
        self.assertIn("database", school["agents"])
        self.assertIn("teacher",
                      [r["name"] for r in school["roles"]])
        self.assertIn("pastor",
                      [r["name"] for r in church["roles"]])
        self.assertEqual(custom["app_type"], "general")
        for bp in (portfolio, custom):
            names = [p["name"] for p in bp["pages"]]
            self.assertNotIn("Testimonials", names)
            self.assertNotIn("Gallery/Items", names)
            self.assertNotIn("Pricing", names)


class CompletenessTest(unittest.TestCase):
    def test_missing_critical_is_failed_never_complete(self):
        bp = build_blueprint("school management system students")
        report = completeness(page("welcome to our site"), bp)
        self.assertEqual(report["status"], "failed")
        self.assertFalse(report["complete"])
        self.assertIn("Students", report["missing_critical"])

    def test_full_school_page_verified(self):
        bp = build_blueprint(
            "school management system with students attendance "
            "examinations fees reports")
        doc = page("Dashboard Students Teachers Classes Attendance "
                   "present Examinations results Finance Fees paid "
                   "Reports summary Settings profile Log out")
        report = completeness(doc, bp)
        self.assertEqual(report["missing_critical"], [])
        self.assertIn(report["status"], ("verified", "tested"))
        self.assertGreaterEqual(report["score"], 80)

    def test_empty_doc_is_planned(self):
        bp = build_blueprint("ecommerce store cart checkout")
        report = completeness("", bp)
        self.assertEqual(report["status"], "planned")
        self.assertFalse(report["complete"])


class JobAndVersionTest(unittest.TestCase):
    def test_job_lifecycle_and_stats(self):
        bp = build_blueprint("ecommerce store with cart")
        job = new_job("user1", "ecommerce store", bp, "proj1")
        advance_job(job, ["requirements", "architecture"],
                    running_agent="frontend")
        pub = public_job(job)
        self.assertEqual(pub["agents_completed"],
                         ["requirements", "architecture"])
        self.assertFalse(pub["resumable"])
        advance_job(job, [], status="failed", attempts=2,
                    error="busy")
        self.assertTrue(public_job(job)["resumable"])
        self.assertEqual(job_stats([job])["by_status"],
                         {"failed": 1})

    def test_job_storage_roundtrip_owner_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = JsonStorage(
                users_path=os.path.join(tmp, "users.json"))
            bp = build_blueprint("church management members")
            job = new_job("user1", "church management", bp)
            storage.job_insert(job)
            self.assertEqual(storage.job_get(job["id"])["user_id"],
                             "user1")
            self.assertEqual(len(storage.job_list("user1")), 1)
            self.assertEqual(storage.job_list("other"), [])
            job["status"] = "completed"
            self.assertTrue(storage.job_update(job))
            self.assertEqual(storage.job_get(job["id"])["status"],
                             "completed")
            self.assertEqual(len(storage.job_list_all()), 1)

    def test_versions_snapshot_restore_undoable_capped(self):
        record = {"id": "p1", "title": "V1", "prompt": "one",
                  "html": "<html>v1</html>"}
        snapshot_project(record)
        record.update(title="V2", prompt="two",
                      html="<html>v2</html>")
        versions = public_versions(record)
        self.assertEqual(len(versions), 1)
        self.assertNotIn("html", versions[0])
        restored = restore_version(record, versions[0]["id"])
        self.assertEqual(restored["html"], "<html>v1</html>")
        # restore snapshotted V2 first, so it can be restored back
        back = public_versions(record)[0]
        self.assertEqual(back["title"], "V2")
        self.assertIsNone(restore_version(record, "nope"))
        for i in range(10):
            record["html"] = "<html>%d</html>" % i
            snapshot_project(record)
        self.assertLessEqual(len(record["versions"]), 5)


if __name__ == "__main__":
    unittest.main()
