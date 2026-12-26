"""
Kodra GitHub fix flow: issue (or free-text task) -> agent fix -> PR.

Usage (from kodra-core/):
    export GITHUB_TOKEN=...     # fine-grained PAT, see GITHUB_FIX.md
    export GEMINI_API_KEY=...   # default brain; or KODRA_AGENT_PROVIDER=
                                # kodra|hybrid for the local checkpoint
    python -m agent.github_fix --repo owner/name --issue 42
    python -m agent.github_fix --repo owner/name --task "fix the login bug"
    python -m agent.github_fix --repo owner/name --issue 42 --dry-run

Flow: fetch the issue via the GitHub REST API (stdlib urllib), shallow
clone the repo into a temporary workspace, create branch
``kodra/fix-issue-N`` (or ``kodra/fix-<slug>`` for --task), run the
existing agent loop (agent/runtime.py run_task) inside that clone,
commit whatever changed, push the branch, and open a pull request
linking the issue (``Fixes #N``). The PR URL is printed.

Safety:
  * GITHUB_TOKEN is read from the environment only, never printed, and
    redacted from every error message. Git authentication uses an
    ``http.extraheader`` passed through the child process environment
    (GIT_CONFIG_*), so the token never appears in a clone URL, in argv,
    or in git's own output.
  * The agent's mutating tools are auto-approved ONLY inside the fresh
    temporary clone (that is the point of the flow: the result is a PR
    a human reviews, not a direct change). run_terminal stays disabled
    and is never auto-approved.
  * Pushing to the repository's default branch (or the base branch) is
    refused outright; only the kodra/fix-* branch is ever pushed.
  * No changes -> no commit, no push, no PR (exit 1).
  * --dry-run stops after the agent run and reports the changed files;
    nothing is committed, pushed, or opened.
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

# Allow `python -m agent.github_fix` from kodra-core/ (normal case) and
# direct `python agent/github_fix.py` alike, mirroring agent/cli.py.
_SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SYS_DIR not in sys.path:
    sys.path.insert(0, _SYS_DIR)

from agent.context import AgentContext
from agent.providers import ModelProvider, ProviderError, build_provider
from agent.runtime import AgentRuntime
from configs.env import load_dotenv_once

GITHUB_API_BASE = "https://api.github.com"
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_BRANCH_PREFIX = "kodra/fix-"
_COMMIT_NAME = "Kodra Agent"
_COMMIT_EMAIL = "kodra-agent@users.noreply.github.com"


class GitHubFixError(RuntimeError):
    """User-facing failure; message must already be token-redacted."""


def redact(text: str, token: Optional[str]) -> str:
    """Strip the token (and its base64 basic-auth form) from text."""
    if not text:
        return text
    out = str(text)
    if token:
        out = out.replace(token, "[redacted]")
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        out = out.replace(basic, "[redacted]")
    # Belt and braces: any Authorization header value, whoever set it.
    out = re.sub(r"(?i)(authorization:\s*(?:basic|bearer)\s+)\S+", r"\1[redacted]", out)
    return out


def parse_repo(repo: str) -> Tuple[str, str]:
    if not _REPO_RE.match(repo or ""):
        raise GitHubFixError(f"Invalid --repo {repo!r}: expected owner/name")
    owner, name = repo.split("/", 1)
    return owner, name


def slugify(text: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:limit].rstrip("-") or "task")


_BROAD_AUDIT_RE = re.compile(
    r"(show|list|find|review|audit|check|identify|look for).{0,60}"
    r"(issues?|bugs?|problems?|errors?)|"
    r"(issues?|bugs?|problems?).{0,40}(fix|repair)|"
    r"fix (it|them|all|everything|the app|this app)\b", re.I)


def is_broad_audit_task(task: Optional[str]) -> bool:
    """Vague audit-and-fix asks ('show me the issues and fix it').

    These used to burn the whole step budget exploring and end in the
    generic failure. They get a bounded audit-then-fix-one plan and,
    if no safe edit is possible, an issues report instead of an error.
    """
    return bool(task and _BROAD_AUDIT_RE.search(task))


def branch_name(issue: Optional[int], task: Optional[str]) -> str:
    if issue is not None:
        return f"{_BRANCH_PREFIX}issue-{issue}"
    return f"{_BRANCH_PREFIX}{slugify(task or 'task')}"


class GitHubClient:
    """Minimal GitHub REST client (stdlib urllib). Token never logged."""

    def __init__(self, token: str, api_base: str = GITHUB_API_BASE,
                 opener: Callable[..., Any] = urllib.request.urlopen):
        if not token:
            raise GitHubFixError("GITHUB_TOKEN is not set (see GITHUB_FIX.md)")
        self._token = token
        self.api_base = api_base.rstrip("/")
        self._opener = opener

    def request(self, method: str, path: str,
                payload: Optional[Dict[str, Any]] = None) -> Any:
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            f"{self.api_base}{path}", data=data, method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "kodra-agent",
            })
        try:
            with self._opener(req, timeout=30) as resp:
                body = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read().decode("utf-8", "replace")).get("message", "")
            except Exception:
                pass
            raise GitHubFixError(redact(
                f"GitHub API {method} {path} failed: HTTP {e.code} {detail}".strip(),
                self._token)) from None
        except urllib.error.URLError as e:
            raise GitHubFixError(redact(
                f"GitHub API {method} {path} failed: {e.reason}", self._token)) from None
        return json.loads(body) if body else {}

    def list_repos(self) -> List[Dict[str, Any]]:
        """Repos the token can access, most recently updated first."""
        result = self.request(
            "GET", "/user/repos?per_page=100&sort=updated")
        if not isinstance(result, list):
            raise GitHubFixError("GitHub API returned an unexpected repo list")
        return result

    def list_issues(self, owner: str, name: str) -> List[Dict[str, Any]]:
        """Open issues, most recently updated first. Note: GitHub's
        issues endpoint also returns pull requests (marked with a
        `pull_request` key); callers filter those out."""
        result = self.request(
            "GET",
            f"/repos/{owner}/{name}/issues"
            "?state=open&per_page=100&sort=updated")
        if not isinstance(result, list):
            raise GitHubFixError("GitHub API returned an unexpected issue list")
        return result

    def get_repo(self, owner: str, name: str) -> Dict[str, Any]:
        return self.request("GET", f"/repos/{owner}/{name}")

    def get_issue(self, owner: str, name: str, number: int) -> Dict[str, Any]:
        return self.request("GET", f"/repos/{owner}/{name}/issues/{number}")

    def create_pull_request(self, owner: str, name: str, title: str, body: str,
                            head: str, base: str) -> Dict[str, Any]:
        return self.request("POST", f"/repos/{owner}/{name}/pulls",
                            {"title": title, "body": body, "head": head, "base": base})

    def merge_pull_request(self, owner: str, name: str, number: int) -> Dict[str, Any]:
        """Squash-merge a PR. Only called when the user explicitly
        enabled auto-merge for this one task."""
        return self.request("PUT", f"/repos/{owner}/{name}/pulls/{number}/merge",
                            {"merge_method": "squash"})


def _git_auth_env(token: str) -> Dict[str, str]:
    """Auth for git clone/push via environment config, not argv/URL.

    git reads GIT_CONFIG_COUNT/GIT_CONFIG_KEY_n/GIT_CONFIG_VALUE_n as if
    they were `git -c` options, so the extraheader (and the token in it)
    never shows up in the process list or in git's error output.
    """
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
        "GIT_TERMINAL_PROMPT": "0",
    }


# git runner: (args, cwd, extra_env) -> stdout text; raises GitHubFixError.
GitRunner = Callable[[List[str], Optional[str], Dict[str, str]], str]


def make_git_runner(token: str) -> GitRunner:
    def run_git(args: List[str], cwd: Optional[str] = None,
                extra_env: Optional[Dict[str, str]] = None) -> str:
        env = dict(os.environ)
        env.update(extra_env or {})
        proc = subprocess.run(["git"] + args, cwd=cwd, env=env,
                              capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise GitHubFixError(redact(
                f"git {' '.join(args[:2])} failed: {detail[:500]}", token))
        return proc.stdout
    return run_git


def parse_changed_files(porcelain: str) -> List[str]:
    """Paths from `git status --porcelain` (handles renames/quoting)."""
    files = []
    for line in porcelain.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip()
        if " -> " in path:  # rename: keep the new path
            path = path.split(" -> ", 1)[1]
        if path.startswith('"') and path.endswith('"'):
            try:
                path = json.loads(path)
            except ValueError:
                path = path.strip('"')
        if path:
            files.append(path)
    return files


# Broad audit fixes: hard exploration cap so steps remain for the fix
# attempt and the final issues report (prompt wording alone let the
# agent explore for all 20 steps and return no report).
_BROAD_AUDIT_EXPLORATION_CAP = 6

_INTERNAL_SUMMARY_RE = re.compile(
    r"--max-steps|max_steps|stopped after \d+ steps", re.I)


def _safe_summary(final: Any) -> str:
    """Agent summary for users/PR body; internal wording never leaks."""
    text = str(final or "").strip()
    if not text or _INTERNAL_SUMMARY_RE.search(text):
        return ""
    return text


_FIXED_CLAIM_RE = re.compile(r"(?im)^(\s*)Fixed\s*:\s*(.*)$")


def _reconcile_report(report: str, changed: List[str]) -> str:
    """Make the report match what actually happened on disk.

    Regression (2026-12-26 nexapaywallet-backend): the synthesis
    claimed 'Fixed: Changed const allowAnyOrigin...' but no file was
    actually edited, so nothing was pushed and no PR opened - while
    the header said 'no safe change'. A fix claim with zero changed
    files is a suggestion, not a fix, and must be labeled as such.
    """
    if changed or not report:
        return report
    def _rewrite(match: "re.Match[str]") -> str:
        indent, rest = match.group(1), match.group(2).strip()
        if re.match(r"(?i)(none|no\b|not\b|nothing)", rest):
            return f"{indent}Not fixed: {rest}"
        return (f"{indent}Suggested fix (not applied): {rest}")
    out, count = _FIXED_CLAIM_RE.subn(_rewrite, report)
    if count:
        out += ("\n\nNote: no files were actually changed in this run, "
                "so nothing was pushed and no pull request was opened.")
    return out


def _default_agent_runner(workspace: str, task: str, provider: ModelProvider,
                          max_steps: int, out: Callable[[str], None],
                          exploration_cap: Optional[int] = None) -> Any:
    """Run the existing agent loop inside the clone.

    Mutating tools auto-approve here and only here: the workspace is a
    throwaway clone and the outcome is a PR for human review.
    run_terminal is forced off and never approved.
    """
    context = AgentContext.build(
        workspace,
        trained_checkpoint_loaded=provider.has_trained_checkpoint(),
        external_model_provider=bool(getattr(provider, "is_external", False)))
    context.permissions.enable_terminal_tools = False
    context.tools.enable_terminal_tools = False

    def approve(tool_name: str, args: Dict[str, Any], rationale: str) -> bool:
        if tool_name == "run_terminal":
            return False
        out(f"  [auto-approved in clone] {tool_name}")
        return True

    def on_event(event: Dict[str, Any]) -> None:
        if event.get("type") == "tool_request":
            out(f"[{event['step']}] {event['tool']}")
        elif event.get("type") == "provider_error":
            out(f"Provider error: {event.get('message')}")

    return AgentRuntime(context).run_task(
        task, provider, approval_callback=approve,
        max_steps=max_steps, on_event=on_event,
        exploration_cap=exploration_cap)


def run_fix_detailed(repo: str, issue: Optional[int] = None, task: Optional[str] = None,
            base: Optional[str] = None, dry_run: bool = False,
            auto_merge: bool = False,
            max_steps: int = 20, keep_workspace: bool = False,
            token: Optional[str] = None,
            client: Optional[GitHubClient] = None,
            provider: Optional[ModelProvider] = None,
            git_runner: Optional[GitRunner] = None,
            agent_runner: Optional[Callable[..., Any]] = None,
            out: Callable[[str], None] = print) -> str:
    """Run the whole flow; return a JSON-ready result dict.

    Keys: pr_url (None on dry-run), changed_files, branch, dry_run,
    auto_merge, merged, merge_commit, merge_error, summary.
    Auto-merge is per-task opt-in only and never applies to dry runs:
    after the PR opens it is squash-merged into the base branch; if
    the merge fails (conflicts/checks) the PR stays open for review.
    """
    if (issue is None) == (task is None):
        raise GitHubFixError("Give exactly one of --issue N or --task \"...\"")
    auto_merge = bool(auto_merge) and not dry_run
    owner, name = parse_repo(repo)
    token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
    if client is None:
        client = GitHubClient(token)  # raises if token missing
    if git_runner is None:
        git_runner = make_git_runner(token)
    auth_env = _git_auth_env(token) if token else {}

    repo_info = client.get_repo(owner, name)
    default_branch = repo_info.get("default_branch") or "main"
    base = base or default_branch
    branch = branch_name(issue, task)
    if branch == default_branch or branch == base:
        raise GitHubFixError(f"Refusing to work on branch {branch!r}: "
                             "it is the base/default branch")

    if issue is not None:
        issue_info = client.get_issue(owner, name, issue)
        if "pull_request" in issue_info:
            raise GitHubFixError(f"#{issue} is a pull request, not an issue")
        title = (issue_info.get("title") or f"issue #{issue}").strip()
        body = (issue_info.get("body") or "").strip()
        agent_task = (f"Fix GitHub issue #{issue} in {owner}/{name}: {title}\n\n"
                      f"{body}\n\nMake the smallest change that fixes this issue. "
                      "Do not commit or push; just edit the files.").strip()
        pr_title = f"fix: {title}"[:120]
    else:
        assert task is not None
        if is_broad_audit_task(task):
            agent_task = (
                f"{task}\n\n"
                "Work in two bounded phases. Phase 1 (audit, at most 6 "
                "read/search steps): inspect the entry points, routes/"
                "handlers, auth, and config; note the top issues you "
                "actually find (file + what is wrong). Phase 2: pick the "
                "ONE highest-impact issue that can be fixed with a small, "
                "safe change and fix only that one. Do not try to fix "
                "everything. Your final answer MUST start with "
                "'Issues found:' followed by a short numbered list, then "
                "'Fixed:' naming the one change you made - or, if no safe "
                "fix is possible, say so and explain why. "
                "Do not commit or push; just edit the files.")
            pr_title = "fix: highest-impact issue from audit"
        else:
            agent_task = (f"{task}\n\nMake the smallest change that does this. "
                          "Do not commit or push; just edit the files.")
            pr_title = f"fix: {task.strip().splitlines()[0]}"[:120]

    tmp_root = tempfile.mkdtemp(prefix="kodra-github-fix-")
    workspace = os.path.join(tmp_root, name)
    try:
        clone_url = repo_info.get("clone_url") or f"https://github.com/{owner}/{name}.git"
        out(f"Cloning {owner}/{name} (base {base}) into a temporary workspace...")
        git_runner(["clone", "--depth", "1", "--branch", base, clone_url, workspace],
                   None, auth_env)
        git_runner(["checkout", "-b", branch], workspace, {})

        if agent_runner is not None:
            result = agent_runner(workspace, agent_task)
        else:
            if provider is None:
                provider = build_provider()  # KODRA_AGENT_PROVIDER
            result = _default_agent_runner(
                workspace, agent_task, provider, max_steps, out,
                exploration_cap=(_BROAD_AUDIT_EXPLORATION_CAP
                                 if is_broad_audit_task(task) else None))
        status = getattr(result, "status", "unknown")
        # Only a real final answer is a report/summary. The runtime
        # message on step exhaustion is not an issues list and must
        # never be presented as one.
        final = _safe_summary(getattr(result, "final_answer", None))
        message = _safe_summary(getattr(result, "message", ""))
        out(f"Agent finished ({status}).")

        changed = parse_changed_files(
            git_runner(["status", "--porcelain"], workspace, {}))
        # The report must match reality: a 'Fixed:' claim with zero
        # changed files becomes a labeled suggestion (no push/PR).
        final = _reconcile_report(final, changed)
        if changed and status == "max_steps_reached":
            # Step budget ran out after a real edit: keep the work and
            # still commit/push/open the PR below.
            out("Agent hit the step limit but changed files; "
                "opening the PR with those changes.")
        if not changed:
            report = final
            if status == "provider_error":
                # Honest busy + whatever partial findings exist, not
                # the generic "smaller task" failure.
                detail = "Kodra is busy right now. Try again in a minute."
                if report and "busy" not in report.lower():
                    detail += f" Partial findings: {report[:1500]}"
                raise GitHubFixError(detail)
            if status == "max_steps_reached" and not report:
                raise GitHubFixError(
                    "Kodra could not finish that audit this time. "
                    "Try again in a minute, or name one area to check "
                    "(for example auth or routes).")
            if is_broad_audit_task(task) and len(report) >= 40:
                # Audit finished but no safe edit: the issues report
                # IS the result - return it instead of failing.
                out("Audit complete; no safe change made, returning report.")
                return {"pr_url": None, "changed_files": [],
                        "branch": branch, "dry_run": dry_run,
                        "auto_merge": auto_merge, "merged": False,
                        "merge_commit": None, "merge_error": None,
                        "provider_mode": getattr(result, "provider_mode", None),
                        "last_brain": getattr(result, "last_brain", None),
                        "summary": report[:4000]}
            raise GitHubFixError(
                "Kodra made no changes, so no PR was opened. "
                + (f"Kodra said: {(report or message)[:300]}"
                   if (report or message) else
                   "Try a smaller, more specific task."))
        out("Changed files:")
        for path in changed:
            out(f"  {path}")

        if dry_run:
            out("Dry run: stopping before commit/push/PR.")
            return {"pr_url": None, "changed_files": changed, "branch": branch,
                    "dry_run": True, "auto_merge": False, "merged": False,
                    "merge_commit": None, "merge_error": None,
                    "provider_mode": getattr(result, "provider_mode", None),
                    "last_brain": getattr(result, "last_brain", None),
                    "summary": (f"Preview only (dry-run): {len(changed)} file(s) would be committed on {branch}. No push or pull request was made.\n\n{final[:3500]}"
                                if final
                                else f"Preview only (dry-run): {len(changed)} file(s) would be committed on {branch}. No push or pull request was made.")}

        # Final guard right before pushing: never push base/default.
        current = git_runner(["rev-parse", "--abbrev-ref", "HEAD"],
                             workspace, {}).strip()
        if current != branch or current in (base, default_branch):
            raise GitHubFixError(
                f"Refusing to push: current branch is {current!r}, "
                f"expected {branch!r} (base={base!r}, default={default_branch!r})")

        # Changed files in Open PR mode MUST end in commit+push+PR.
        # Any failure here is an honest error naming the branch -
        # never an 'audit complete / no safe change' result.
        stage = "commit"
        try:
            git_runner(["add", "-A"], workspace, {})
            commit_msg = pr_title + (f"\n\nFixes #{issue}" if issue is not None else "")
            git_runner(["-c", f"user.name={_COMMIT_NAME}",
                        "-c", f"user.email={_COMMIT_EMAIL}",
                        "commit", "-m", commit_msg], workspace, {})
            stage = "push"
            out(f"Pushing branch {branch}...")
            git_runner(["push", "origin", branch], workspace, auth_env)

            pr_body_lines = [
                "Opened by Kodra Agent (GitHub fix flow).",
                "",
                f"Agent status: {status}",
            ]
            if final:
                pr_body_lines += ["", "Agent summary:", "", final[:2000]]
            pr_body_lines += ["", "Changed files:"] + [f"- `{p}`" for p in changed]
            if issue is not None:
                pr_body_lines += ["", f"Fixes #{issue}"]
            stage = "open the pull request"
            pr = client.create_pull_request(owner, name, pr_title,
                                            "\n".join(pr_body_lines), branch, base)
        except GitHubFixError as e:
            pushed = (" The branch was pushed; open the pull request "
                      f"manually from branch {branch}."
                      if stage == "open the pull request" else
                      " Nothing was pushed.")
            raise GitHubFixError(
                f"Kodra changed {len(changed)} file(s) "
                f"({', '.join(changed[:5])}) on branch {branch} but "
                f"could not {stage}: {redact(str(e), token)}.{pushed}"
            ) from None
        url = pr.get("html_url") or ""
        out(f"Pull request opened: {url}")
        merged = False
        merge_commit = None
        merge_error = None
        if auto_merge:
            number = pr.get("number")
            if not isinstance(number, int):
                m = re.search(r"/pull/(\d+)", url)
                number = int(m.group(1)) if m else None
            try:
                if number is None:
                    raise GitHubFixError("could not determine the pull request number")
                out(f"Auto-merge on: merging pull request #{number} into {base}...")
                result_merge = client.merge_pull_request(owner, name, number)
                if not result_merge.get("merged"):
                    raise GitHubFixError(str(result_merge.get("message") or "GitHub did not merge the pull request"))
                merged = True
                merge_commit = result_merge.get("sha") or None
                out(f"Merged into {base}: {merge_commit or url}")
            except Exception as e:
                # PR stays open for review; report honestly, job done.
                merge_error = redact(str(e), token)[:500]
                out(f"Auto-merge could not complete: {merge_error}")
        if merged:
            summary = f"Merged into {base}: {url}"
            if merge_commit:
                summary += f"\nMerge commit: {merge_commit}"
        elif auto_merge:
            summary = (f"Pull request opened: {url}\n\nAuto-merge could not "
                       f"complete, so the pull request was left open for "
                       f"your review. Reason: {merge_error}")
        else:
            summary = f"Pull request opened: {url}"
        if final:
            summary += f"\n\n{final[:3500]}"
        return {"pr_url": url or None, "changed_files": changed,
                "branch": branch, "dry_run": False,
                "auto_merge": auto_merge, "merged": merged,
                "merge_commit": merge_commit, "merge_error": merge_error,
                "provider_mode": getattr(result, "provider_mode", None),
                "last_brain": getattr(result, "last_brain", None),
                "summary": summary}
    finally:
        if keep_workspace:
            out(f"Workspace kept at {workspace}")
        else:
            shutil.rmtree(tmp_root, ignore_errors=True)



def run_fix(*args: Any, **kwargs: Any) -> str:
    """CLI-compatible wrapper: PR URL, or the dry-run summary string."""
    result = run_fix_detailed(*args, **kwargs)
    return result["pr_url"] or result["summary"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kodra-github-fix",
        description="Fix a GitHub issue with the Kodra agent and open a PR "
                    "(see GITHUB_FIX.md). Requires GITHUB_TOKEN and a provider "
                    "(GEMINI_API_KEY by default; see KODRA_AGENT_PROVIDER).")
    parser.add_argument("--repo", required=True, help="owner/name")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--issue", type=int, help="issue number to fix")
    group.add_argument("--task", help="free-text task instead of an issue")
    parser.add_argument("--base", default=None,
                        help="base branch (default: the repo's default branch, usually main)")
    parser.add_argument("--auto-merge", action="store_true",
                        help="after opening the PR, squash-merge it into the base branch without review (never with --dry-run)")
    parser.add_argument("--dry-run", action="store_true",
                        help="run the agent and report changes; do not commit/push/open a PR")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--model", default=None,
                        help="provider model override (default: KODRA_AGENT_MODEL or gemini-3.5-flash-lite)")
    parser.add_argument("--provider", default=None, choices=["gemini", "kodra", "hybrid"],
                        help="agent brain (default: KODRA_AGENT_PROVIDER or gemini)")
    parser.add_argument("--keep-workspace", action="store_true",
                        help="keep the temporary clone for inspection")
    return parser


def main(argv: Optional[List[str]] = None,
         provider: Optional[ModelProvider] = None,
         client: Optional[GitHubClient] = None,
         git_runner: Optional[GitRunner] = None,
         agent_runner: Optional[Callable[..., Any]] = None,
         out: Callable[[str], None] = print) -> int:
    args = build_parser().parse_args(argv)
    load_dotenv_once()
    token = os.environ.get("GITHUB_TOKEN", "")
    if provider is None and agent_runner is None:
        try:
            provider = build_provider(args.provider, model=args.model)
        except ProviderError as e:
            out(f"Cannot start Kodra Agent: {redact(str(e), token)}")
            return 2
    try:
        run_fix(args.repo, issue=args.issue, task=args.task, base=args.base,
                dry_run=args.dry_run, auto_merge=args.auto_merge,
                max_steps=args.max_steps,
                keep_workspace=args.keep_workspace, token=token,
                client=client, provider=provider, git_runner=git_runner,
                agent_runner=agent_runner, out=out)
    except GitHubFixError as e:
        out(f"Error: {redact(str(e), token)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
