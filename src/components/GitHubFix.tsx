import React, { useEffect, useRef, useState } from "react";
import { friendlyError } from "../friendlyError";
import { apiFetch } from "../api";
import { GitPullRequest, Loader2 } from "lucide-react";
import { CompactSelect } from "./CompactSelect";

interface FixJob {
  job_id: string;
  status: "queued" | "running" | "done" | "error";
  repo: string;
  issue: number | null;
  task: string | null;
  dry_run: boolean;
  pr_url: string | null;
  changed_files: string[];
  branch: string | null;
  summary: string | null;
  error: string | null;
  log: string[];
}

interface RepoOption {
  full_name: string;
  private: boolean;
  default_branch: string | null;
  updated_at: string | null;
}

interface IssueOption {
  number: number;
  title: string;
  updated_at: string | null;
}

const inputClass =
  "w-full rounded-lg bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500";

export const GitHubFix: React.FC = () => {
  const [repo, setRepo] = useState("");
  const [repos, setRepos] = useState<RepoOption[]>([]);
  const [reposLoading, setReposLoading] = useState(true);
  const [reposError, setReposError] = useState<string | null>(null);
  const [manualRepo, setManualRepo] = useState(false);
  const [issue, setIssue] = useState("");
  const [issues, setIssues] = useState<IssueOption[]>([]);
  const [issuesLoading, setIssuesLoading] = useState(false);
  const [issuesError, setIssuesError] = useState<string | null>(null);
  const [task, setTask] = useState("");
  const [dryRun, setDryRun] = useState(true);
  const [job, setJob] = useState<FixJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const pollRef = useRef<number | null>(null);

  const busy = starting || job?.status === "queued" || job?.status === "running";

  useEffect(() => () => {
    if (pollRef.current) window.clearInterval(pollRef.current);
  }, []);

  const loadRepos = async () => {
    setReposLoading(true);
    setReposError(null);
    try {
      // apiFetch prompts for KODRA_API_KEY once on 401 and retries.
      const res = await apiFetch("/api/github/repos");
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(friendlyError(data?.detail || data?.error || `HTTP ${res.status}`));
      }
      const list: RepoOption[] = Array.isArray(data?.repos) ? data.repos : [];
      setRepos(list);
      if (list.length === 0) setManualRepo(true);
    } catch (e: any) {
      setReposError(e?.message || "Could not load your repositories.");
      setManualRepo(true);
    } finally {
      setReposLoading(false);
    }
  };

  useEffect(() => {
    loadRepos();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const issuesReqRef = useRef(0);

  const loadIssues = async (forRepo: string) => {
    const reqId = ++issuesReqRef.current;
    setIssuesLoading(true);
    setIssuesError(null);
    try {
      const res = await apiFetch(
        `/api/github/issues?repo=${encodeURIComponent(forRepo)}`
      );
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(friendlyError(data?.detail || data?.error || `HTTP ${res.status}`));
      }
      if (issuesReqRef.current !== reqId) return; // repo changed meanwhile
      setIssues(Array.isArray(data?.issues) ? data.issues : []);
    } catch (e: any) {
      if (issuesReqRef.current !== reqId) return;
      setIssues([]);
      setIssuesError(e?.message || "Could not load issues.");
    } finally {
      if (issuesReqRef.current === reqId) setIssuesLoading(false);
    }
  };

  // Load open issues whenever a valid owner/name repo is chosen
  // (debounced so manual typing doesn't fire per keystroke).
  useEffect(() => {
    setIssue("");
    const trimmed = repo.trim();
    if (!/^[\w.-]+\/[\w.-]+$/.test(trimmed)) {
      issuesReqRef.current++;
      setIssues([]);
      setIssuesError(null);
      setIssuesLoading(false);
      return;
    }
    const t = window.setTimeout(() => loadIssues(trimmed), 500);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repo]);

  const poll = (jobId: string) => {
    if (pollRef.current) window.clearInterval(pollRef.current);
    pollRef.current = window.setInterval(async () => {
      try {
        const res = await apiFetch(`/api/github/fix/${jobId}`);
        const data = await res.json().catch(() => null);
        if (!res.ok) throw new Error(friendlyError(data?.detail || data?.error || `HTTP ${res.status}`));
        setJob(data);
        if (data.status === "done" || data.status === "error") {
          if (pollRef.current) window.clearInterval(pollRef.current);
        }
      } catch (e: any) {
        if (pollRef.current) window.clearInterval(pollRef.current);
        setError(e?.message || "Lost contact with the job. Check GitHub for the PR.");
      }
    }, 3000);
  };

  const start = async () => {
    const trimmedRepo = repo.trim();
    const issueNum = issue.trim() ? Number(issue.trim()) : null;
    const trimmedTask = task.trim() || null;
    if (!trimmedRepo.includes("/")) {
      setError("Repo must look like owner/name, e.g. ChaceEthan/Kodra-ai");
      return;
    }
    if ((issueNum === null) === (trimmedTask === null)) {
      setError("Describe the task, or pick an open issue (not both).");
      return;
    }
    if (issueNum !== null && (!Number.isInteger(issueNum) || issueNum < 1)) {
      setError("Issue number must be a positive whole number.");
      return;
    }
    setError(null);
    setJob(null);
    setStarting(true);
    try {
      // apiFetch prompts for KODRA_API_KEY once on 401 and retries.
      const res = await apiFetch("/api/github/fix", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          repo: trimmedRepo,
          issue: issueNum,
          task: trimmedTask,
          dry_run: dryRun,
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(friendlyError(data?.detail || data?.error || `Request failed (HTTP ${res.status})`));
      }
      setJob(data);
      poll(data.job_id);
    } catch (e: any) {
      setError(e?.message || "Could not start the fix job.");
    } finally {
      setStarting(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto space-y-4">
      <div>
        <h2 className="text-lg font-bold text-white flex items-center gap-2">
          <GitPullRequest className="w-5 h-5 text-cyan-400" /> GitHub Fix
        </h2>
        <p className="text-sm text-slate-400 mt-1">
          Give Kodra a repo and a task (or pick an open issue). It clones the repo,
          fixes the code, and opens a pull request for you to review.
          Nothing is pushed to the main branch.
        </p>
      </div>

      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <div>
          <label className="block text-xs font-semibold text-slate-300 mb-1">Repository</label>
          {reposLoading ? (
            <p className="flex items-center gap-2 text-sm text-slate-400 py-2">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading your repositories…
            </p>
          ) : !manualRepo && repos.length > 0 ? (
            <>
              <CompactSelect
                ariaLabel="Repository"
                placeholder="Select a repository…"
                searchPlaceholder="Search repositories…"
                value={repo}
                onChange={setRepo}
                options={repos.map((r) => ({
                  value: r.full_name,
                  title: r.full_name.split("/").pop() || r.full_name,
                  subtitle: `${r.full_name.split("/")[0]}${r.default_branch ? ` · ${r.default_branch}` : ""}`,
                  locked: r.private,
                }))}
              />
              <button
                type="button"
                onClick={() => setManualRepo(true)}
                className="mt-1 text-xs text-cyan-400 underline"
              >
                Type owner/name manually instead
              </button>
            </>
          ) : (
            <>
              <input
                className={inputClass}
                placeholder="owner/name"
                value={repo}
                onChange={(e) => setRepo(e.target.value)}
                autoCapitalize="off"
                autoCorrect="off"
              />
              {repos.length > 0 && (
                <button
                  type="button"
                  onClick={() => setManualRepo(false)}
                  className="mt-1 text-xs text-cyan-400 underline"
                >
                  Choose from your repositories instead
                </button>
              )}
            </>
          )}
          {reposError && !reposLoading && (
            <p className="mt-1 text-xs text-amber-400 break-words">
              Could not load repositories: {reposError}{" "}
              <button type="button" onClick={loadRepos} className="underline">
                Retry
              </button>
            </p>
          )}
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-300 mb-1">
            Task
          </label>
          <textarea
            className={inputClass}
            rows={3}
            placeholder="Describe what to fix, e.g. Fix the login redirect bug"
            value={task}
            onChange={(e) => {
              setTask(e.target.value);
              if (e.target.value.trim()) setIssue("");
            }}
          />
          <p className="mt-1 text-xs text-slate-500">
            Just describe the problem — no issue needed.
          </p>
        </div>
        <div className="text-center text-xs text-slate-500">
          — or pick an open issue —
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-300 mb-1">
            Issue (optional)
          </label>
          {!repo.trim() ? (
            <p className="text-sm text-slate-500 py-1">
              Select a repository first to see its open issues.
            </p>
          ) : issuesLoading ? (
            <p className="flex items-center gap-2 text-sm text-slate-400 py-2">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading open
              issues…
            </p>
          ) : issuesError ? (
            <p className="text-xs text-amber-400 break-words py-1">
              Could not load issues: {issuesError}{" "}
              <button
                type="button"
                onClick={() => loadIssues(repo.trim())}
                className="underline"
              >
                Retry
              </button>{" "}
              — or just describe a task above.
            </p>
          ) : issues.length === 0 ? (
            <p className="text-sm text-slate-500 py-1">
              No open issues in this repo — describe a task above.
            </p>
          ) : (
            <CompactSelect
              ariaLabel="Issue"
              placeholder="No issue — use the task above"
              searchPlaceholder="Search issues…"
              value={issue}
              onChange={(v) => { setIssue(v); if (v) setTask(""); }}
              options={issues.map((i) => ({
                value: String(i.number),
                title: `#${i.number}`,
                subtitle: i.title,
              }))}
            />
          )}
          {issue && (
            <p className="mt-1 text-xs text-slate-500">
              Kodra will fix issue #{issue}. Typing a task above switches
              back to task mode.
            </p>
          )}
        </div>
        <label className="flex items-center justify-between gap-3 text-sm text-slate-300">
          <span>
            Dry run
            <span className="block text-xs text-slate-500">
              Preview changed files only — no branch, no PR.
            </span>
          </span>
          <input
            type="checkbox"
            className="w-5 h-5 accent-cyan-500"
            checked={dryRun}
            onChange={(e) => setDryRun(e.target.checked)}
          />
        </label>
        <button
          onClick={start}
          disabled={busy}
          className="w-full rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white font-semibold py-2.5 text-sm flex items-center justify-center gap-2"
        >
          {busy && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy ? "Kodra is working…" : dryRun ? "Preview fix" : "Fix and open PR"}
        </button>
        {error && (
          <p className="text-sm text-red-400 bg-red-950/50 border border-red-800/60 rounded-lg px-3 py-2 break-words">
            {error}
          </p>
        )}
      </div>

      {job && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2 text-sm">
          <p className="text-slate-300">
            Status:{" "}
            <span className="font-semibold text-white">
              {job.status === "queued" && "Queued"}
              {job.status === "running" && "Running — cloning, fixing, opening PR…"}
              {job.status === "done" && (job.dry_run ? "Dry run complete" : "Done")}
              {job.status === "error" && "Failed"}
            </span>
          </p>
          {job.pr_url && (
            <a
              href={job.pr_url}
              target="_blank"
              rel="noreferrer"
              className="block text-cyan-400 underline break-all"
            >
              {job.pr_url}
            </a>
          )}
          {job.summary && <p className="text-slate-400 break-words">{friendlyError(job.summary)}</p>}
          {job.changed_files.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-slate-300">Changed files</p>
              <ul className="font-mono text-xs text-slate-400 break-all">
                {job.changed_files.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            </div>
          )}
          {job.error && <p className="text-red-400 break-words">{friendlyError(job.error)}</p>}
          {job.log.length > 0 && (
            <details>
              <summary className="text-xs text-slate-500 cursor-pointer">Log</summary>
              <pre className="mt-1 text-[11px] text-slate-400 whitespace-pre-wrap break-words max-h-48 overflow-y-auto">
                {job.log.join("\n")}
              </pre>
            </details>
          )}
        </div>
      )}
    </div>
  );
};
