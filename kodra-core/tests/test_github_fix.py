import base64
import io
import json
import os
import sys
import unittest
import urllib.error
from types import SimpleNamespace
from unittest import mock

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent import github_fix
from agent.github_fix import GitHubClient, GitHubFixError
from agent.providers import ScriptedProvider

TOKEN = "ghp_testtokennotreal123"


class FakeClient:
    """Records API calls; returns canned repo/issue/PR payloads."""

    def __init__(self, issue_payload=None, merge_error=None):
        self.calls = []
        self.merge_error = merge_error
        self.issue_payload = issue_payload or {
            "title": "Login crashes on empty password",
            "body": "Steps: submit login with empty password. Expected: error message.",
        }

    def get_repo(self, owner, name):
        self.calls.append(("get_repo", owner, name))
        return {"default_branch": "main",
                "clone_url": f"https://github.com/{owner}/{name}.git"}

    def get_issue(self, owner, name, number):
        self.calls.append(("get_issue", owner, name, number))
        return self.issue_payload

    def create_pull_request(self, owner, name, title, body, head, base):
        self.calls.append(("create_pull_request", owner, name, title, body, head, base))
        return {"html_url": f"https://github.com/{owner}/{name}/pull/7",
                "number": 7}

    def merge_pull_request(self, owner, name, number):
        self.calls.append(("merge_pull_request", owner, name, number))
        if self.merge_error:
            raise GitHubFixError(self.merge_error)
        return {"merged": True, "sha": "mergecommit123",
                "message": "Pull Request successfully merged"}


class FakeGit:
    """Simulates git: clone creates the workspace dir; status is canned."""

    def __init__(self, porcelain=" M src/login.py\n?? tests/test_login.py\n",
                 current_branch=None):
        self.calls = []  # (args, cwd, env)
        self.porcelain = porcelain
        self.current_branch = current_branch
        self.branch = None

    def __call__(self, args, cwd=None, env=None):
        self.calls.append((list(args), cwd, dict(env or {})))
        if args[0] == "clone":
            os.makedirs(args[-1], exist_ok=True)
            return ""
        if args[:2] == ["checkout", "-b"]:
            self.branch = args[2]
            return ""
        if args[:2] == ["status", "--porcelain"]:
            return self.porcelain
        if args[:2] == ["rev-parse", "--abbrev-ref"]:
            return (self.current_branch or self.branch or "") + "\n"
        return ""

    def commands(self):
        return [args[0] if args[0] != "-c" else "commit" for args, _, _ in self.calls]


def fake_agent(workspace, task):
    with open(os.path.join(workspace, "patched.txt"), "w", encoding="utf-8") as f:
        f.write("fixed\n")
    return SimpleNamespace(status="completed", final_answer="fixed the crash",
                           message="fixed the crash")


class TestNamingAndParsing(unittest.TestCase):
    def test_branch_names(self):
        self.assertEqual(github_fix.branch_name(42, None), "kodra/fix-issue-42")
        self.assertEqual(github_fix.branch_name(None, "Fix the Login Bug!"),
                         "kodra/fix-fix-the-login-bug")

    def test_parse_repo(self):
        self.assertEqual(github_fix.parse_repo("ChaceEthan/Kodra-ai"),
                         ("ChaceEthan", "Kodra-ai"))
        for bad in ["nope", "a/b/c", "/x", "a/", ""]:
            with self.assertRaises(GitHubFixError):
                github_fix.parse_repo(bad)

    def test_parse_changed_files(self):
        porcelain = " M a.py\n?? b.py\nR  old.py -> new.py\nA  \"sp ace.py\"\n"
        self.assertEqual(github_fix.parse_changed_files(porcelain),
                         ["a.py", "b.py", "new.py", "sp ace.py"])
        self.assertEqual(github_fix.parse_changed_files(""), [])

    def test_redact_token_and_auth_header(self):
        basic = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
        text = f"failed with {TOKEN} and AUTHORIZATION: basic {basic} end"
        redacted = github_fix.redact(text, TOKEN)
        self.assertNotIn(TOKEN, redacted)
        self.assertNotIn(basic, redacted)
        self.assertIn("[redacted]", redacted)


class TestGitHubClient(unittest.TestCase):
    def test_request_payload_and_headers(self):
        seen = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"html_url": "https://example/pr/1"}).encode()

        def opener(req, timeout=None):
            seen["url"] = req.full_url
            seen["method"] = req.get_method()
            seen["auth"] = req.headers.get("Authorization")
            seen["payload"] = json.loads(req.data.decode())
            return Resp()

        client = GitHubClient(TOKEN, opener=opener)
        pr = client.create_pull_request("o", "r", "fix: x", "Fixes #3",
                                        "kodra/fix-issue-3", "main")
        self.assertEqual(pr["html_url"], "https://example/pr/1")
        self.assertEqual(seen["url"], "https://api.github.com/repos/o/r/pulls")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["auth"], f"Bearer {TOKEN}")
        self.assertEqual(seen["payload"], {
            "title": "fix: x", "body": "Fixes #3",
            "head": "kodra/fix-issue-3", "base": "main"})

    def test_http_error_is_redacted(self):
        def opener(req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url, 403, "Forbidden", {},
                io.BytesIO(json.dumps(
                    {"message": f"bad credentials {TOKEN}"}).encode()))

        client = GitHubClient(TOKEN, opener=opener)
        with self.assertRaises(GitHubFixError) as ctx:
            client.get_issue("o", "r", 1)
        self.assertIn("HTTP 403", str(ctx.exception))
        self.assertNotIn(TOKEN, str(ctx.exception))

    def test_list_repos_path(self):
        seen = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps([{"full_name": "o/r"}]).encode()

        def opener(req, timeout=None):
            seen["url"] = req.full_url
            seen["method"] = req.get_method()
            return Resp()

        repos = GitHubClient(TOKEN, opener=opener).list_repos()
        self.assertEqual(repos, [{"full_name": "o/r"}])
        self.assertEqual(
            seen["url"],
            "https://api.github.com/user/repos?per_page=100&sort=updated")
        self.assertEqual(seen["method"], "GET")

    def test_list_issues_path(self):
        seen = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps([{"number": 1, "title": "bug"}]).encode()

        def opener(req, timeout=None):
            seen["url"] = req.full_url
            seen["method"] = req.get_method()
            return Resp()

        issues = GitHubClient(TOKEN, opener=opener).list_issues("o", "r")
        self.assertEqual(issues, [{"number": 1, "title": "bug"}])
        self.assertEqual(
            seen["url"],
            "https://api.github.com/repos/o/r/issues"
            "?state=open&per_page=100&sort=updated")
        self.assertEqual(seen["method"], "GET")

    def test_missing_token_refused(self):
        with self.assertRaises(GitHubFixError):
            GitHubClient("")


class TestRunFix(unittest.TestCase):
    def setUp(self):
        self.lines = []

    def out(self, text=""):
        self.lines.append(str(text))

    def run_flow(self, client=None, git=None, agent=fake_agent, **kwargs):
        return github_fix.run_fix(
            "owner/repo", token=TOKEN, client=client or FakeClient(),
            git_runner=git or FakeGit(), agent_runner=agent, out=self.out,
            **kwargs)

    def test_issue_flow_opens_pr_linking_issue(self):
        client, git = FakeClient(), FakeGit()
        url = self.run_flow(client=client, git=git, issue=42)
        self.assertEqual(url, "https://github.com/owner/repo/pull/7")
        # clone shallow from base, branch, add, commit, push - in order
        self.assertEqual(git.commands(),
                         ["clone", "checkout", "status", "rev-parse",
                          "add", "commit", "push"])
        clone_args, _, clone_env = git.calls[0]
        self.assertIn("--depth", clone_args)
        self.assertNotIn(TOKEN, " ".join(clone_args))  # token not in argv/URL
        self.assertIn("GIT_CONFIG_VALUE_0", clone_env)  # auth via env only
        push_args, _, push_env = git.calls[-1]
        self.assertEqual(push_args, ["push", "origin", "kodra/fix-issue-42"])
        self.assertIn("GIT_CONFIG_VALUE_0", push_env)
        # PR payload
        _, _, _, title, body, head, base = client.calls[-1]
        self.assertEqual(head, "kodra/fix-issue-42")
        self.assertEqual(base, "main")
        self.assertIn("Login crashes", title)
        self.assertIn("Fixes #42", body)
        self.assertIn("src/login.py", body)
        self.assertNotIn(TOKEN, "\n".join(self.lines))

    def test_task_flow_branch_and_no_issue_link(self):
        client, git = FakeClient(), FakeGit()
        self.run_flow(client=client, git=git, task="Fix the login bug")
        _, _, _, title, body, head, base = client.calls[-1]
        self.assertEqual(head, "kodra/fix-fix-the-login-bug")
        self.assertNotIn("Fixes #", body)
        self.assertNotIn("get_issue", [c[0] for c in client.calls])

    def test_dry_run_stops_before_commit_push_pr(self):
        client, git = FakeClient(), FakeGit()
        result = self.run_flow(client=client, git=git, issue=42, dry_run=True)
        self.assertIn("dry-run", result)
        self.assertEqual(git.commands(), ["clone", "checkout", "status"])
        self.assertNotIn("create_pull_request", [c[0] for c in client.calls])
        self.assertIn("src/login.py", "\n".join(self.lines))

    def test_max_steps_with_changes_still_opens_pr(self):
        def tired_agent(workspace, task):
            return SimpleNamespace(
                status="max_steps_reached", final_answer=None,
                message="Stopped after 20 steps, but 1 file(s) were changed")
        client, git = FakeClient(), FakeGit()
        url = self.run_flow(client=client, git=git, agent=tired_agent,
                            task="Fix the login bug")
        self.assertEqual(url, "https://github.com/owner/repo/pull/7")
        self.assertIn("push", git.commands())
        self.assertIn("create_pull_request", [c[0] for c in client.calls])

    def test_no_changes_refused(self):
        client, git = FakeClient(), FakeGit(porcelain="")
        with self.assertRaises(GitHubFixError) as ctx:
            self.run_flow(client=client, git=git, issue=42)
        self.assertIn("no changes", str(ctx.exception).lower())
        self.assertNotIn("push", git.commands())
        self.assertNotIn("create_pull_request", [c[0] for c in client.calls])

    def test_broad_audit_task_detection(self):
        self.assertTrue(github_fix.is_broad_audit_task(
            "Please show me the issues of this app and fix it"))
        self.assertTrue(github_fix.is_broad_audit_task(
            "Review this app for bugs and fix the most important problem"))
        self.assertFalse(github_fix.is_broad_audit_task("Fix the login bug"))

    def test_broad_audit_no_safe_fix_returns_report(self):
        seen = {}
        def audit_agent(workspace, task):
            seen["task"] = task
            return SimpleNamespace(
                status="completed",
                final_answer="Issues found:\n1. backend/server.js: no auth on wallet routes.\nFixed: none - needs a design decision.",
                message="report")
        client, git = FakeClient(), FakeGit(porcelain="")
        result = github_fix.run_fix_detailed(
            "owner/repo", task="Please show me the issues of this app and fix it",
            token=TOKEN, client=client, git_runner=git,
            agent_runner=audit_agent, out=self.out)
        self.assertIsNone(result["pr_url"])
        self.assertIn("Issues found:", result["summary"])
        self.assertIn("at most 6", seen["task"])
        self.assertNotIn("push", git.commands())
        self.assertNotIn("create_pull_request", [c[0] for c in client.calls])

    def test_broad_audit_with_fix_opens_pr_and_reports(self):
        def audit_agent(workspace, task):
            return SimpleNamespace(
                status="completed",
                final_answer="Issues found:\n1. Missing auth check.\nFixed: added auth check.",
                message="done")
        client, git = FakeClient(), FakeGit()
        result = github_fix.run_fix_detailed(
            "owner/repo", task="show me the issues and fix it",
            token=TOKEN, client=client, git_runner=git,
            agent_runner=audit_agent, out=self.out)
        self.assertEqual(result["pr_url"], "https://github.com/owner/repo/pull/7")
        self.assertIn("Issues found:", result["summary"])

    def test_broad_audit_step_exhaustion_no_internal_leak(self):
        # Regression (2026-12-26 screenshot): the internal step message
        # was returned as the audit report. It must become a friendly
        # error, never a summary.
        def tired_agent(workspace, task):
            return SimpleNamespace(
                status="max_steps_reached", final_answer=None,
                message="Stopped after 20 steps without a final answer. "
                        "Increase --max-steps or narrow the task.")
        git = FakeGit(porcelain="")
        with self.assertRaises(GitHubFixError) as ctx:
            self.run_flow(git=git, agent=tired_agent,
                          task="Audit this repository only. List the top 3 "
                               "remaining issues and fix the most important one")
        self.assertNotIn("--max-steps", str(ctx.exception))
        self.assertNotIn("Stopped after", str(ctx.exception))
        self.assertIn("could not finish that audit", str(ctx.exception))

    def test_fixed_claim_without_changes_becomes_suggestion(self):
        # Regression (2026-12-26 nexapaywallet-backend): report said
        # 'Fixed: Changed const allowAnyOrigin...' but no file was
        # edited, nothing pushed, header said no safe change.
        def claiming_agent(workspace, task):
            return SimpleNamespace(
                status="completed",
                final_answer=("Issues found:\n1. CORS allows any origin.\n"
                              "Fixed: Changed const allowAnyOrigin = true "
                              "to false in backend/server.js."),
                message="done")
        client, git = FakeClient(), FakeGit(porcelain="")
        result = github_fix.run_fix_detailed(
            "owner/repo", task="Audit this repository and fix the top issue",
            token=TOKEN, client=client, git_runner=git,
            agent_runner=claiming_agent, out=self.out)
        self.assertIsNone(result["pr_url"])
        self.assertEqual(result["changed_files"], [])
        self.assertNotIn("\nFixed:", result["summary"])
        self.assertIn("Suggested fix (not applied):", result["summary"])
        self.assertIn("nothing was pushed", result["summary"])
        self.assertNotIn("push", git.commands())

    def test_changed_files_summary_says_pr_opened(self):
        client, git = FakeClient(), FakeGit()
        result = github_fix.run_fix_detailed(
            "owner/repo", task="show me the issues and fix it",
            token=TOKEN, client=client, git_runner=git,
            agent_runner=fake_agent, out=self.out)
        self.assertEqual(result["pr_url"],
                         "https://github.com/owner/repo/pull/7")
        self.assertTrue(result["summary"].startswith(
            "Pull request opened: https://github.com/owner/repo/pull/7"))
        self.assertIn("push", git.commands())

    def test_push_failure_is_honest_with_branch(self):
        class PushFailGit(FakeGit):
            def __call__(self, args, cwd=None, env=None):
                if args[0] == "push":
                    self.calls.append((list(args), cwd, dict(env or {})))
                    raise GitHubFixError("git push failed: rejected")
                return super().__call__(args, cwd, env)
        client, git = FakeClient(), PushFailGit()
        with self.assertRaises(GitHubFixError) as ctx:
            self.run_flow(client=client, git=git,
                          task="show me the issues and fix it")
        msg = str(ctx.exception)
        self.assertIn("could not push", msg)
        self.assertIn("kodra/fix-", msg)
        self.assertIn("Nothing was pushed", msg)
        self.assertNotIn("create_pull_request", [c[0] for c in client.calls])

    def test_pr_failure_after_push_names_branch(self):
        class PrFailClient(FakeClient):
            def create_pull_request(self, *a):
                raise GitHubFixError("GitHub API failed: HTTP 422")
        git = FakeGit()
        with self.assertRaises(GitHubFixError) as ctx:
            self.run_flow(client=PrFailClient(), git=git, issue=42)
        msg = str(ctx.exception)
        self.assertIn("could not open the pull request", msg)
        self.assertIn("branch was pushed", msg)
        self.assertIn("kodra/fix-issue-42", msg)

    def test_provider_busy_no_changes_is_honest(self):
        def busy_agent(workspace, task):
            return SimpleNamespace(status="provider_error", final_answer=None,
                                   message="HTTP 503 overloaded")
        git = FakeGit(porcelain="")
        with self.assertRaises(GitHubFixError) as ctx:
            self.run_flow(git=git, agent=busy_agent,
                          task="show me the issues and fix it")
        self.assertIn("busy", str(ctx.exception).lower())

    def test_refuses_push_when_on_default_branch(self):
        client = FakeClient()
        git = FakeGit(current_branch="main")
        with self.assertRaises(GitHubFixError) as ctx:
            self.run_flow(client=client, git=git, issue=42)
        self.assertIn("Refusing to push", str(ctx.exception))
        self.assertNotIn("push", git.commands())
        self.assertNotIn("create_pull_request", [c[0] for c in client.calls])

    def test_issue_that_is_a_pr_refused(self):
        client = FakeClient(issue_payload={"title": "x", "pull_request": {}})
        with self.assertRaises(GitHubFixError):
            self.run_flow(client=client, issue=9)

    def test_exactly_one_of_issue_or_task(self):
        with self.assertRaises(GitHubFixError):
            self.run_flow()
        with self.assertRaises(GitHubFixError):
            self.run_flow(issue=1, task="x")


class TestDefaultAgentRunner(unittest.TestCase):
    def test_auto_approves_in_clone_but_terminal_denied(self):
        git = FakeGit(porcelain="?? x.py\n")
        provider = ScriptedProvider([
            '{"tool": "run_terminal", "args": {"command": "echo hi"}}',
            '{"tool": "create_file", "args": {"relative_path": "x.py", "content": "x=1\\n"}}',
            '{"final": "created x.py"}',
        ])
        lines = []
        url = github_fix.run_fix(
            "owner/repo", issue=5, token=TOKEN, client=FakeClient(),
            git_runner=git, provider=provider, out=lines.append)
        self.assertEqual(url, "https://github.com/owner/repo/pull/7")
        self.assertIn("[auto-approved in clone] create_file", "\n".join(lines))


class TestCli(unittest.TestCase):
    def test_main_dry_run_with_fakes(self):
        lines = []
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}):
            code = github_fix.main(
                ["--repo", "owner/repo", "--issue", "42", "--dry-run"],
                client=FakeClient(), git_runner=FakeGit(),
                agent_runner=fake_agent, out=lines.append)
        self.assertEqual(code, 0)
        self.assertNotIn(TOKEN, "\n".join(lines))

    def test_main_missing_github_token_exit_1(self):
        lines = []
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            code = github_fix.main(
                ["--repo", "owner/repo", "--task", "fix it"],
                provider=ScriptedProvider(['{"final": "x"}']),
                out=lines.append)
        self.assertEqual(code, 1)
        self.assertIn("GITHUB_TOKEN", "\n".join(lines))




class TestAutoMerge(unittest.TestCase):
    def _run(self, client, **kwargs):
        return github_fix.run_fix_detailed(
            "o/r", task="fix the crash", token=TOKEN, client=client,
            git_runner=FakeGit(), agent_runner=fake_agent,
            out=lambda line: None, **kwargs)

    def test_auto_merge_merges_after_pr(self):
        client = FakeClient()
        result = self._run(client, auto_merge=True)
        self.assertTrue(result["merged"])
        self.assertEqual(result["merge_commit"], "mergecommit123")
        self.assertIn("Merged into main", result["summary"])
        self.assertIn(("merge_pull_request", "o", "r", 7), client.calls)

    def test_no_auto_merge_by_default(self):
        client = FakeClient()
        result = self._run(client)
        self.assertFalse(result["merged"])
        self.assertNotIn("merge_pull_request", [c[0] for c in client.calls])
        self.assertIn("Pull request opened", result["summary"])

    def test_auto_merge_failure_leaves_pr_open(self):
        client = FakeClient(merge_error="HTTP 405 not mergeable")
        result = self._run(client, auto_merge=True)
        self.assertFalse(result["merged"])
        self.assertEqual(result["pr_url"], "https://github.com/o/r/pull/7")
        self.assertIn("left open for your review", result["summary"])

    def test_auto_merge_never_with_dry_run(self):
        client = FakeClient()
        result = self._run(client, dry_run=True, auto_merge=True)
        self.assertFalse(result["auto_merge"])
        self.assertNotIn("merge_pull_request", [c[0] for c in client.calls])

if __name__ == "__main__":
    unittest.main()
