"""
Dashboard GitHub Fix jobs (torch-free, unit-testable).

POST /api/github/fix starts one background job that runs the existing
agent/github_fix.py flow (clone -> agent fix in clone -> branch -> PR);
GET /api/github/fix/{job_id} polls it. The FastAPI routes in
server/backend.py are thin wrappers around start_job()/get_job() here,
mirroring server/agent_api.py.

Safety:
- GITHUB_TOKEN comes from the server environment only. It is never
  accepted from the request body, never returned, and redacted from
  job log lines and error messages (agent.github_fix.redact).
- One job at a time per process; concurrent starts get
  GitHubFixBusyError (HTTP 409). Jobs are in-memory: a server restart
  loses them (the PR, if opened, is on GitHub either way).
- The underlying flow never pushes the default/base branch and keeps
  run_terminal disabled (see agent/github_fix.py).
"""
import os
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from server.friendly_errors import friendly_error, is_safe_user_text, log_and_friendly
from agent.github_fix import (
    GitHubClient,
    GitHubFixError,
    parse_repo,
    redact,
    run_fix_detailed,
)

# Runner: (repo, issue, task, dry_run, auto_merge, token, out) -> result
# dict with pr_url / changed_files / branch / dry_run / auto_merge /
# merged / merge_commit / merge_error / summary.
Runner = Callable[..., Dict[str, Any]]

_lock = threading.Lock()
_jobs: Dict[str, Dict[str, Any]] = {}
_active_job_id: Optional[str] = None
_MAX_LOG_LINES = 200


class GitHubFixBusyError(RuntimeError):
    """Another GitHub fix job is already queued/running (HTTP 409)."""


class GitHubTokenMissingError(RuntimeError):
    """GITHUB_TOKEN is not set on the server (HTTP 503)."""


def list_repos(token: Optional[str] = None,
               client_factory: Optional[Callable[[str], Any]] = None
               ) -> Dict[str, Any]:
    """Repos the server GITHUB_TOKEN can access, for the dashboard
    dropdown. Raises GitHubTokenMissingError (503) if no token;
    GitHubFixError (redacted) if the GitHub API call fails. Only
    display fields are returned; the token never leaves the server."""
    server_token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
    if not server_token:
        raise GitHubTokenMissingError(
            "GITHUB_TOKEN is not set on the server. Add it in Render -> "
            "Environment (see GITHUB_FIX.md), then redeploy.")
    client = (client_factory or GitHubClient)(server_token)
    try:
        raw = client.list_repos()
    except Exception as e:
        raise GitHubFixError(redact(str(e), server_token)[:1000]) from None
    repos: List[Dict[str, Any]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        full_name = item.get("full_name")
        if not isinstance(full_name, str):
            continue
        try:
            parse_repo(full_name)
        except GitHubFixError:
            continue
        repos.append({
            "full_name": full_name,
            "private": bool(item.get("private")),
            "default_branch": item.get("default_branch"),
            "updated_at": item.get("updated_at"),
        })
    return {"success": True, "repos": repos}


def list_issues(repo: str, token: Optional[str] = None,
                client_factory: Optional[Callable[[str], Any]] = None
                ) -> Dict[str, Any]:
    """Open issues of `repo` for the dashboard dropdown (pull requests
    excluded). Raises ValueError (422) for a malformed repo,
    GitHubTokenMissingError (503) if no token, GitHubFixError
    (redacted, 502) if the GitHub API call fails."""
    try:
        owner, name = parse_repo((repo or "").strip())
    except GitHubFixError as e:
        raise ValueError(str(e)) from None
    server_token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
    if not server_token:
        raise GitHubTokenMissingError(
            "GITHUB_TOKEN is not set on the server. Add it in Render -> "
            "Environment (see GITHUB_FIX.md), then redeploy.")
    client = (client_factory or GitHubClient)(server_token)
    try:
        raw = client.list_issues(owner, name)
    except Exception as e:
        raise GitHubFixError(redact(str(e), server_token)[:1000]) from None
    issues: List[Dict[str, Any]] = []
    for item in raw or []:
        if not isinstance(item, dict) or "pull_request" in item:
            continue
        number = item.get("number")
        title = item.get("title")
        if not isinstance(number, int) or isinstance(number, bool) \
                or number < 1 or not isinstance(title, str):
            continue
        issues.append({
            "number": number,
            "title": title,
            "updated_at": item.get("updated_at"),
        })
    return {"success": True, "repo": f"{owner}/{name}", "issues": issues}


def _default_runner(repo: str, issue: Optional[int], task: Optional[str],
                    dry_run: bool, auto_merge: bool, token: str,
                    out: Callable[[str], None]) -> Dict[str, Any]:
    return run_fix_detailed(repo, issue=issue, task=task, dry_run=dry_run,
                            auto_merge=auto_merge, token=token, out=out)


def _safe_summary(summary: Optional[str]) -> Optional[str]:
    """Keep the agent's issues report; drop only unsafe lines instead
    of discarding the whole summary over one internal word."""
    if not summary:
        return None
    lines = [ln for ln in str(summary).splitlines() if is_safe_user_text(ln)]
    text = "\n".join(lines).strip()
    return text[:4000] or None


def _public(job: Dict[str, Any]) -> Dict[str, Any]:
    """JSON-ready copy; never includes the token (it is not stored)."""
    return {
        "success": job["status"] != "error",
        "job_id": job["job_id"],
        "status": job["status"],  # queued | running | done | error
        "repo": job["repo"],
        "issue": job["issue"],
        "task": job["task"],
        "dry_run": job["dry_run"],
        "auto_merge": job.get("auto_merge", False),
        "merged": job.get("merged", False),
        "merge_commit": job.get("merge_commit"),
        "merge_error": job.get("merge_error"),
        "pr_url": job["pr_url"],
        "changed_files": list(job["changed_files"]),
        "branch": job["branch"],
        "summary": _safe_summary(job["summary"]),
        "provider_mode": "kodra",
        "last_brain": None,
        "error": (friendly_error(job["error"], context="github_fix")
                  if job["error"] else None),
        # Detailed log stays server-side; users see only safe lines.
        "log": [line for line in job["log"] if is_safe_user_text(line)],
        "created_at": job["created_at"],
        "finished_at": job["finished_at"],
    }


def validate_request(repo: str, issue: Optional[int],
                     task: Optional[str]) -> Optional[str]:
    """Normalize/validate inputs; returns the cleaned task or raises
    ValueError (HTTP 422) with a user-facing message."""
    parse_repo((repo or "").strip())  # raises GitHubFixError if malformed
    cleaned_task = (task or "").strip() or None
    if issue is not None and cleaned_task is not None:
        raise ValueError("Give either an issue number or a task, not both.")
    if issue is None and cleaned_task is None:
        raise ValueError("Give an issue number or describe the task.")
    if issue is not None and issue < 1:
        raise ValueError("Issue number must be positive.")
    return cleaned_task


def start_job(repo: str, issue: Optional[int] = None,
              task: Optional[str] = None, dry_run: bool = False,
              auto_merge: bool = False,
              runner: Optional[Runner] = None,
              token: Optional[str] = None,
              synchronous: bool = False) -> Dict[str, Any]:
    """Queue a fix job and return its public status dict.

    Raises GitHubTokenMissingError (503) if no server token,
    GitHubFixBusyError (409) if a job is already active, ValueError /
    GitHubFixError (422) for bad input. `synchronous` runs inline and
    exists for tests.
    """
    global _active_job_id
    cleaned_task = validate_request(repo, issue, task)
    repo = repo.strip()
    server_token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
    if not server_token:
        raise GitHubTokenMissingError(
            "GITHUB_TOKEN is not set on the server. Add it in Render -> "
            "Environment (see GITHUB_FIX.md), then redeploy.")
    with _lock:
        if _active_job_id is not None:
            raise GitHubFixBusyError(
                "A GitHub fix job is already running. Wait for it to "
                "finish, then retry.")
        job_id = uuid.uuid4().hex[:12]
        job: Dict[str, Any] = {
            "job_id": job_id, "status": "queued", "repo": repo,
            "issue": issue, "task": cleaned_task, "dry_run": bool(dry_run),
            # Auto-merge is per-task opt-in; never with a dry run.
            "auto_merge": bool(auto_merge) and not dry_run,
            "merged": False, "merge_commit": None, "merge_error": None,
            "pr_url": None, "changed_files": [], "branch": None,
            "summary": None, "error": None, "log": [],
            "provider_mode": None, "last_brain": None,
            "created_at": time.time(), "finished_at": None,
        }
        _jobs[job_id] = job
        _active_job_id = job_id

    def work() -> None:
        global _active_job_id
        with _lock:
            job["status"] = "running"

        def out(line: str) -> None:
            with _lock:
                job["log"].append(redact(str(line), server_token))
                del job["log"][:-_MAX_LOG_LINES]

        try:
            result = (runner or _default_runner)(
                repo, issue, cleaned_task, bool(dry_run),
                job["auto_merge"], server_token, out)
            with _lock:
                job["status"] = "done"
                job["pr_url"] = result.get("pr_url")
                job["merged"] = bool(result.get("merged"))
                job["merge_commit"] = result.get("merge_commit")
                job["merge_error"] = result.get("merge_error")
                job["changed_files"] = list(result.get("changed_files") or [])
                job["branch"] = result.get("branch")
                job["summary"] = result.get("summary")
                job["provider_mode"] = result.get("provider_mode")
                job["last_brain"] = result.get("last_brain")
        except Exception as e:  # GitHubFixError or unexpected; redact both
            with _lock:
                job["status"] = "error"
                detail = redact(str(e), server_token)[:1000]
                log_and_friendly(detail, context="github_fix")
                job["error"] = detail  # mapped to friendly in _public()
        finally:
            with _lock:
                job["finished_at"] = time.time()
                if _active_job_id == job_id:
                    _active_job_id = None

    if synchronous:
        work()
    else:
        threading.Thread(target=work, name=f"github-fix-{job_id}",
                         daemon=True).start()
    with _lock:
        return _public(job)


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    with _lock:
        job = _jobs.get(job_id)
        return _public(job) if job is not None else None


def reset_jobs_for_tests() -> None:
    global _active_job_id
    with _lock:
        _jobs.clear()
        _active_job_id = None
