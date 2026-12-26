"""Dashboard GitHub Fix job logic (torch-free, mocked runner)."""
import os
import threading
import unittest
from unittest import mock

from server import github_fix_api as api


def ok_runner(repo, issue, task, dry_run, auto_merge, token, out):
    out(f"working on {repo} with token {token}")
    return {"pr_url": None if dry_run else "https://github.com/o/r/pull/9",
            "changed_files": ["a.py"], "branch": "kodra/fix-issue-1",
            "dry_run": dry_run, "auto_merge": auto_merge,
            "merged": bool(auto_merge), "merge_commit": "abc123" if auto_merge else None,
            "merge_error": None, "summary": "done"}


class GitHubFixApiTests(unittest.TestCase):
    def setUp(self):
        api.reset_jobs_for_tests()

    def tearDown(self):
        api.reset_jobs_for_tests()

    def test_done_job_with_pr_url_and_redacted_log(self):
        job = api.start_job("o/r", issue=1, runner=ok_runner,
                            token="secret-token", synchronous=True)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["pr_url"], "https://github.com/o/r/pull/9")
        self.assertEqual(job["changed_files"], ["a.py"])
        self.assertNotIn("secret-token", " ".join(job["log"]))
        self.assertEqual(api.get_job(job["job_id"])["status"], "done")

    def test_dry_run_job_has_no_pr(self):
        job = api.start_job("o/r", task="fix it", dry_run=True,
                            runner=ok_runner, token="t", synchronous=True)
        self.assertEqual(job["status"], "done")
        self.assertIsNone(job["pr_url"])
        self.assertTrue(job["dry_run"])

    def test_auto_merge_job_reports_merged(self):
        job = api.start_job("o/r", task="fix it", auto_merge=True,
                            runner=ok_runner, token="t", synchronous=True)
        self.assertTrue(job["auto_merge"])
        self.assertTrue(job["merged"])
        self.assertEqual(job["merge_commit"], "abc123")

    def test_auto_merge_never_with_dry_run(self):
        job = api.start_job("o/r", task="fix it", dry_run=True,
                            auto_merge=True, runner=ok_runner, token="t",
                            synchronous=True)
        self.assertFalse(job["auto_merge"])
        self.assertFalse(job["merged"])

    def test_missing_token_raises_503_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(api.GitHubTokenMissingError):
                api.start_job("o/r", issue=1, runner=ok_runner,
                              synchronous=True)

    def test_token_from_env(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "env-token"}):
            job = api.start_job("o/r", issue=1, runner=ok_runner,
                                synchronous=True)
        self.assertEqual(job["status"], "done")
        self.assertNotIn("env-token", str(job))

    def test_second_job_while_running_is_busy(self):
        started, release = threading.Event(), threading.Event()

        def slow(repo, issue, task, dry_run, auto_merge, token, out):
            started.set()
            release.wait(5)
            return ok_runner(repo, issue, task, dry_run, auto_merge, token, out)

        job = api.start_job("o/r", issue=1, runner=slow, token="t")
        self.assertTrue(started.wait(5))
        with self.assertRaises(api.GitHubFixBusyError):
            api.start_job("o/r", issue=2, runner=ok_runner, token="t")
        release.set()
        for _ in range(100):
            if api.get_job(job["job_id"])["status"] == "done":
                break
            threading.Event().wait(0.05)
        self.assertEqual(api.get_job(job["job_id"])["status"], "done")
        # Slot freed: a new job can start.
        job2 = api.start_job("o/r", issue=2, runner=ok_runner, token="t",
                             synchronous=True)
        self.assertEqual(job2["status"], "done")

    def test_runner_error_is_redacted(self):
        def boom(repo, issue, task, dry_run, auto_merge, token, out):
            raise RuntimeError(f"failed with {token}")

        job = api.start_job("o/r", issue=1, runner=boom,
                            token="secret-token", synchronous=True)
        self.assertEqual(job["status"], "error")
        self.assertNotIn("secret-token", job["error"])

    def test_validation(self):
        for kwargs in ({"repo": "nope", "issue": 1},
                       {"repo": "o/r"},
                       {"repo": "o/r", "issue": 1, "task": "x"},
                       {"repo": "o/r", "task": "  "}):
            with self.assertRaises(Exception, msg=str(kwargs)):
                api.start_job(runner=ok_runner, token="t",
                              synchronous=True, **kwargs)

    def test_unknown_job(self):
        self.assertIsNone(api.get_job("missing"))

    def test_list_repos_maps_fields_and_skips_malformed(self):
        seen = {}

        class FakeClient:
            def __init__(self, token):
                seen["token"] = token

            def list_repos(self):
                return [
                    {"full_name": "o/r", "private": True,
                     "default_branch": "main",
                     "updated_at": "2026-12-25T00:00:00Z",
                     "clone_url": "https://example.invalid/o/r.git"},
                    {"full_name": "not-a-repo"},
                    {"private": False},
                    "junk",
                ]

        result = api.list_repos(token="secret-token",
                                client_factory=FakeClient)
        self.assertEqual(seen["token"], "secret-token")
        self.assertEqual(result, {"success": True, "repos": [{
            "full_name": "o/r", "private": True,
            "default_branch": "main",
            "updated_at": "2026-12-25T00:00:00Z"}]})
        self.assertNotIn("secret-token", str(result))

    def test_list_repos_missing_token(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(api.GitHubTokenMissingError):
                api.list_repos()

    def test_list_issues_excludes_prs_and_malformed(self):
        seen = {}

        class FakeClient:
            def __init__(self, token):
                seen["token"] = token

            def list_issues(self, owner, name):
                seen["repo"] = (owner, name)
                return [
                    {"number": 7, "title": "Login bug",
                     "updated_at": "2026-12-25T00:00:00Z",
                     "body": "details not returned"},
                    {"number": 8, "title": "A PR",
                     "pull_request": {"url": "https://example.invalid"}},
                    {"number": "9", "title": "bad number"},
                    {"number": 10},
                    "junk",
                ]

        result = api.list_issues("o/r", token="secret-token",
                                 client_factory=FakeClient)
        self.assertEqual(seen, {"token": "secret-token", "repo": ("o", "r")})
        self.assertEqual(result, {"success": True, "repo": "o/r", "issues": [{
            "number": 7, "title": "Login bug",
            "updated_at": "2026-12-25T00:00:00Z"}]})
        self.assertNotIn("secret-token", str(result))

    def test_list_issues_bad_repo_and_missing_token(self):
        with self.assertRaises(ValueError):
            api.list_issues("nope", token="t")
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(api.GitHubTokenMissingError):
                api.list_issues("o/r")

    def test_list_issues_error_is_redacted(self):
        class BoomClient:
            def __init__(self, token):
                self.token = token

            def list_issues(self, owner, name):
                raise RuntimeError(f"failed with {self.token}")

        with self.assertRaises(Exception) as ctx:
            api.list_issues("o/r", token="secret-token",
                            client_factory=BoomClient)
        self.assertNotIn("secret-token", str(ctx.exception))

    def test_list_repos_error_is_redacted(self):
        class BoomClient:
            def __init__(self, token):
                self.token = token

            def list_repos(self):
                raise RuntimeError(f"failed with {self.token}")

        with self.assertRaises(Exception) as ctx:
            api.list_repos(token="secret-token", client_factory=BoomClient)
        self.assertNotIn("secret-token", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
