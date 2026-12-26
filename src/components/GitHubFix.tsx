import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  ExternalLink,
  Eye,
  GitMerge,
  GitPullRequest,
  Loader2,
  X,
  XCircle,
} from "lucide-react";
import { apiFetch } from "../api";
import { friendlyError, hasInternals } from "../friendlyError";
import { CompactSelect } from "./CompactSelect";
import { TypingText } from "./TypingText";

/**
 * GitHub Fix lives inside the chat (no separate page):
 * - RepoAttachBar: the repo picker chip attached above the composer.
 * - GitHubFixMessage: live job progress rendered as a Kodra message.
 * The backend endpoints are unchanged (POST/GET /api/github/fix).
 */

export interface FixJob {
  job_id: string;
  status: "queued" | "running" | "done" | "error";
  repo: string;
  issue: number | null;
  task: string | null;
  dry_run: boolean;
  auto_merge?: boolean;
  merged?: boolean;
  merge_commit?: string | null;
  merge_error?: string | null;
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

/** Persisted on the chat entry so history keeps job id/status/PR link. */
export interface GitHubFixState {
  jobId?: string;
  repo: string;
  dryRun: boolean;
  autoMerge?: boolean;
  merged?: boolean;
  mergeCommit?: string | null;
  mergeError?: string | null;
  status: "starting" | "queued" | "running" | "done" | "error";
  prUrl?: string | null;
  changedFiles?: string[];
  branch?: string | null;
  summary?: string | null;
  error?: string | null;
  log?: string[];
}

export function fixStateFromJob(job: FixJob): GitHubFixState {
  return {
    jobId: job.job_id,
    repo: job.repo,
    dryRun: job.dry_run,
    autoMerge: !!job.auto_merge,
    merged: !!job.merged,
    mergeCommit: job.merge_commit ?? null,
    mergeError: job.merge_error ?? null,
    status: job.status,
    prUrl: job.pr_url,
    changedFiles: job.changed_files ?? [],
    branch: job.branch,
    summary: job.summary,
    error: job.error,
    log: job.log ?? [],
  };
}

export function isFixActive(fix?: GitHubFixState): boolean {
  return !!fix && (fix.status === "starting" || fix.status === "queued" || fix.status === "running");
}

/* ------------------------------------------------------------------ */
/* Repo picker chip attached above the composer                        */
/* ------------------------------------------------------------------ */

interface RepoAttachBarProps {
  repo: string;
  onRepoChange: (repo: string) => void;
  dryRun: boolean;
  onDryRunChange: (dryRun: boolean) => void;
  autoMerge: boolean;
  onAutoMergeChange: (autoMerge: boolean) => void;
  onRemove: () => void;
  disabled?: boolean;
}

export const RepoAttachBar: React.FC<RepoAttachBarProps> = ({
  repo,
  onRepoChange,
  dryRun,
  onDryRunChange,
  autoMerge,
  onAutoMergeChange,
  onRemove,
  disabled,
}) => {
  const [repos, setRepos] = useState<RepoOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [manual, setManual] = useState(false);

  const loadRepos = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      // apiFetch prompts for KODRA_API_KEY once on 401 and retries.
      const res = await apiFetch("/api/github/repos");
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(friendlyError(data?.detail || data?.error || `HTTP ${res.status}`));
      }
      const list: RepoOption[] = Array.isArray(data?.repos) ? data.repos : [];
      setRepos(list);
      if (list.length === 0) setManual(true);
    } catch (e: any) {
      setLoadError(e?.message || "Could not load your repositories.");
      setManual(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadRepos();
  }, [loadRepos]);

  return (
    <div className="mb-2 rounded-[24px] border border-cyan-500/30 bg-[#2a2a2a] p-3 shadow-lg">
      <div className="flex items-center gap-2">
        <GitPullRequest className="h-4 w-4 shrink-0 text-cyan-400" />
        <span className="min-w-0 truncate text-sm font-medium text-white">{repo.trim() ? `Fix target: ${repo.trim()}` : "Fix a GitHub repo — pick one"}</span>
        <button
          type="button"
          onClick={onRemove}
          disabled={disabled}
          aria-label="Remove repository"
          className="ml-auto flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-40"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-2.5 flex flex-col gap-2">
        <div className="min-w-0 flex-1">
          {loading ? (
            <p className="flex items-center gap-2 px-1 py-2.5 text-sm text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading your repositories…
            </p>
          ) : !manual && repos.length > 0 ? (
            <CompactSelect
              dropUp
              ariaLabel="Repository"
              placeholder="Select a repository…"
              searchPlaceholder="Search repositories…"
              value={repo}
              onChange={onRepoChange}
              options={repos.map((r) => ({
                value: r.full_name,
                title: r.full_name.split("/").pop() || r.full_name,
                subtitle: `${r.full_name.split("/")[0]}${r.default_branch ? ` · ${r.default_branch}` : ""}`,
                locked: r.private,
              }))}
            />
          ) : (
            <input
              value={repo}
              onChange={(e) => onRepoChange(e.target.value)}
              placeholder="owner/name"
              autoCapitalize="off"
              autoCorrect="off"
              aria-label="Repository (owner/name)"
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
            />
          )}
        </div>

        {/* Mode: Dry run / Open PR / Open PR + Auto-merge */}
        <div className="flex shrink-0 flex-wrap gap-1.5" role="group" aria-label="Fix mode">
          {([
            { key: "dry", label: "Dry run", Icon: Eye },
            { key: "pr", label: "Open PR", Icon: GitPullRequest },
            { key: "auto", label: "Open PR + Auto-merge", Icon: GitMerge },
          ] as const).map(({ key, label, Icon }) => {
            const selected = key === "dry" ? dryRun : key === "auto" ? !dryRun && autoMerge : !dryRun && !autoMerge;
            return (
              <button
                key={key}
                type="button"
                disabled={disabled}
                aria-pressed={selected}
                title={
                  key === "dry"
                    ? "Preview changed files only — no branch, no PR."
                    : key === "auto"
                      ? "Kodra will merge into main without review."
                      : "Kodra opens a pull request for your review."
                }
                onClick={() => {
                  if (key === "dry") { onDryRunChange(true); onAutoMergeChange(false); }
                  else if (key === "auto") { onDryRunChange(false); onAutoMergeChange(true); }
                  else { onDryRunChange(false); onAutoMergeChange(false); }
                }}
                className={`flex items-center gap-1.5 rounded-full border px-3 py-2.5 text-xs font-semibold transition-colors disabled:opacity-40 ${
                  selected
                    ? key === "dry"
                      ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
                      : key === "auto"
                        ? "border-red-500/50 bg-red-500/10 text-red-300"
                        : "border-cyan-500/40 bg-cyan-500/10 text-cyan-300"
                    : "border-white/10 bg-white/5 text-slate-400 hover:text-white"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            );
          })}
        </div>
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 px-1">
        <p className="text-[11px] text-slate-500">
          {dryRun
            ? "Preview only — no branch, no PR."
            : autoMerge
              ? "Warning: Kodra will merge into main without review."
              : "Kodra opens a pull request for your review. Nothing is pushed to the main branch."}
        </p>
        {!loading && repos.length > 0 && (
          <button
            type="button"
            onClick={() => setManual((v) => !v)}
            className="text-[11px] text-cyan-400 underline"
          >
            {manual ? "Choose from your repositories" : "Type owner/name instead"}
          </button>
        )}
        {loadError && !loading && (
          <p className="w-full text-[11px] text-amber-400">
            Could not load repositories: {loadError}{" "}
            <button type="button" onClick={loadRepos} className="underline">
              Retry
            </button>
          </p>
        )}
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ */
/* Live progress, rendered as a Kodra chat message                     */
/* ------------------------------------------------------------------ */

interface GitHubFixMessageProps {
  fix: GitHubFixState;
  developerMode: boolean;
  /** Type the summary out when it arrives during this session. */
  animateSummary?: boolean;
  onReveal?: () => void;
  /** Called when the summary typing reveal finishes. */
  onSummaryDone?: () => void;
}

export const GitHubFixMessage: React.FC<GitHubFixMessageProps> = ({
  fix,
  developerMode,
  animateSummary = false,
  onReveal,
  onSummaryDone,
}) => {
  const active = isFixActive(fix);
  const summary = fix.summary?.trim();
  // Show the agent's summary as-is, unless it leaks provider internals.
  const showSummary =
    !!summary && summary !== fix.error?.trim() && (developerMode || !hasInternals(summary));

  return (
    <div className="space-y-2.5">
      {/* Status line */}
      <p className="flex items-start gap-2 text-[15px] leading-relaxed text-slate-100">
        {active && <Loader2 className="mt-1 h-4 w-4 shrink-0 animate-spin text-cyan-400" />}
        {fix.status === "done" && (
          <CheckCircle2 className="mt-1 h-4 w-4 shrink-0 text-emerald-400" />
        )}
        {fix.status === "error" && <XCircle className="mt-1 h-4 w-4 shrink-0 text-red-400" />}
        <span>
          {fix.status === "starting" && `Starting on ${fix.repo}…`}
          {fix.status === "queued" && `Queued — Kodra will start on ${fix.repo} in a moment…`}
          {fix.status === "running" &&
            (fix.dryRun
              ? `Working on ${fix.repo} — cloning and previewing the fix…`
              : fix.autoMerge
                ? `Working on ${fix.repo} — cloning, fixing, opening a pull request and merging it…`
                : `Working on ${fix.repo} — cloning, fixing, opening a pull request…`)}
          {fix.status === "done" &&
            (fix.dryRun
              ? `Preview complete for ${fix.repo} — no branch or PR was created.`
              : fix.merged
                ? `Done — merged into main for ${fix.repo}.`
                : fix.prUrl
                  ? fix.autoMerge
                    ? `Done — pull request opened for ${fix.repo}, but auto-merge could not complete, so it is waiting for your review.`
                    : `Done — pull request opened for ${fix.repo}, ready for your review.`
                : fix.changedFiles && fix.changedFiles.length > 0
                  ? `Kodra changed files in ${fix.repo} but no pull request was opened — please try again.`
                  : `Audit complete for ${fix.repo} — no files were changed, so no pull request was opened. Issues found are below.`)}
          {fix.status === "error" &&
            (developerMode && fix.error ? fix.error : friendlyError(fix.error))}
        </span>
      </p>

      {showSummary && (
        <TypingText
          text={summary}
          animate={animateSummary}
          onReveal={onReveal}
          onDone={onSummaryDone}
          className="text-[15px] leading-relaxed text-slate-300"
        />
      )}

      {fix.changedFiles && fix.changedFiles.length > 0 && (
        <div>
          <p className="text-xs font-semibold text-slate-400">Changed files</p>
          <ul className="mt-1 space-y-0.5">
            {fix.changedFiles.map((f) => (
              <li key={f} className="break-all font-mono text-xs text-slate-400">
                {f}
              </li>
            ))}
          </ul>
        </div>
      )}

      {fix.prUrl && (
        <a
          href={fix.prUrl}
          target="_blank"
          rel="noreferrer"
          className="inline-flex max-w-full items-center gap-2 rounded-full border border-cyan-500/40 bg-cyan-500/10 px-4 py-2 text-sm font-semibold text-cyan-300 transition-colors hover:bg-cyan-500/20"
        >
          <GitPullRequest className="h-4 w-4 shrink-0" />
          <span className="truncate">View pull request</span>
          <ExternalLink className="h-3.5 w-3.5 shrink-0" />
        </a>
      )}
      {fix.prUrl && (
        <p className="break-all text-[11px] text-slate-500">{fix.prUrl}</p>
      )}
      {fix.branch && (
        <p className="break-all font-mono text-[11px] text-slate-500">Branch: {fix.branch}</p>
      )}
      {fix.merged && fix.mergeCommit && (
        <p className="break-all font-mono text-[11px] text-slate-500">Merge commit: {fix.mergeCommit}</p>
      )}

      {developerMode && fix.log && fix.log.length > 0 && (
        <details>
          <summary className="cursor-pointer select-none text-xs text-slate-500 hover:text-slate-300">
            Log
          </summary>
          <pre className="mt-1.5 max-h-48 overflow-y-auto whitespace-pre-wrap break-words text-[11px] text-slate-500">
            {fix.log.join("\n")}
          </pre>
        </details>
      )}
    </div>
  );
};
