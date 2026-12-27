import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "../api";
import { ArrowUp, Check, Code2, Copy, Download, Eye, FileArchive, Globe, GitPullRequest, Loader2, Maximize2, Monitor, Plus, ShieldAlert, Smartphone } from "lucide-react";
import { KodraLogo } from "./KodraLogo";
import { TypingText } from "./TypingText";
import { visibleTools } from "../tools";
import { projectSlug, projectZip, splitProject } from "../projectZip";
import { friendlyError, serverErrorMessage, answerTextForDisplay } from "../friendlyError";
import { fixTargetMismatch, isValidRepo, normalizeRepo } from "../repoAttach";
import {
  GitHubFixMessage,
  RepoAttachBar,
  fixStateFromJob,
  isFixActive,
  type FixJob,
  type GitHubFixState,
} from "./GitHubFix";

export type AgentMode = "ask" | "build" | "run";

interface AgentStep {
  type: string;
  tool?: string;
  status?: string;
  rationale?: string;
  brain?: string;
}

interface AgentRunResponse {
  success: boolean;
  status: string;
  message: string;
  final_answer: string | null;
  steps: AgentStep[];
  mode: AgentMode;
  provider_mode?: string;
  last_brain?: string | null;
}

export interface BuildProjectState {
  title: string;
  html: string;
  projectId?: string | null;
  saved?: boolean;
  message?: string;
  published?: boolean;
  publicPath?: string | null;
}

export interface ChatEntry {
  task: string;
  mode: AgentMode;
  result?: AgentRunResponse;
  error?: string;
  /** Present when the task was sent with a GitHub repo attached. */
  githubFix?: GitHubFixState;
  build?: BuildProjectState;
}

export type EntriesUpdate = ChatEntry[] | ((prev: ChatEntry[]) => ChatEntry[]);

interface AgentChatProps {
  entries: ChatEntry[];
  onEntriesChange: (update: EntriesUpdate) => void;
  mode: AgentMode;
  developerMode: boolean;
  onOpenTool: (id: string) => void;
  /** Increment to attach the repo picker (e.g. from the sidebar). */
  attachFixSignal?: number;
  /** Sidebar "My projects" asks to open this saved project. */
  openProjectSignal?: { id: string; nonce: number } | null;
  /** Called once the attach signal is consumed, so remounts don't re-attach. */
  onAttachFixConsumed?: () => void;
}

const EXAMPLES = [
  "How do I use Kodra to build an app or website?",
  "How do I fix a bug in my GitHub repository?",
  "How do I explain code or an error with Kodra?",
  "How do plans, credits and the Kodra API work?",
];

const BUILD_EXAMPLES = [
  "Build a football news blog in Kinyarwanda, teams from all over the world",
  "Build a landing page for my shop with a contact form",
  "Build a to-do app with add, complete and filter",
  "Build a restaurant menu website with prices",
];

const FIX_EXAMPLES = [
  "Review this app for bugs and fix the most important problem you find",
  "Fix the login redirect bug",
  "Add a README with setup instructions",
];

function toolsUsed(steps: AgentStep[]): string[] {
  return steps.filter((s) => s.type === "tool_request" && s.tool).map((s) => s.tool as string);
}

export const AgentChat: React.FC<AgentChatProps> = ({
  entries,
  onEntriesChange,
  mode,
  developerMode,
  onOpenTool,
  attachFixSignal = 0,
  onAttachFixConsumed,
  openProjectSignal = null,
}) => {
  const [task, setTask] = useState("");
  const [approveMutations, setApproveMutations] = useState(false);
  const [loading, setLoading] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  // GitHub Fix attachment: repo chip above the composer, same chat.
  const [fixAttached, setFixAttached] = useState(false);
  const [fixRepo, setFixRepo] = useState("");
  const [fixDryRun, setFixDryRun] = useState(true);
  const [fixAutoMerge, setFixAutoMerge] = useState(false);
  const [attachError, setAttachError] = useState<string | null>(null);
  const [publishBusy, setPublishBusy] = useState<number | null>(null);
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);
  const [codeView, setCodeView] = useState<ReadonlySet<number>>(new Set());
  const [codeTab, setCodeTab] = useState<Record<number, string>>({});
  const [device, setDevice] = useState<Record<number, "mobile" | "desktop">>({});
  const previewRefs = useRef(new Map<number, HTMLDivElement>());
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const pollersRef = useRef(new Map<string, number>());
  // Entries present at mount are restored history: they show instantly.
  // Only answers that arrive during this session get the typing reveal.
  const [initialEntryCount] = useState(() => entries.length);
  const [initialSummaryIndexes] = useState(
    () =>
      new Set(
        entries.flatMap((e, i) => (e.githubFix?.summary?.trim() ? [i] : [])),
      ),
  );
  const [typedDone, setTypedDone] = useState<ReadonlySet<number>>(new Set());
  const [summaryTypedDone, setSummaryTypedDone] = useState<ReadonlySet<number>>(new Set());
  // Auto-scroll follows the typing reveal only while the user is
  // already near the bottom; scrolling up to read pauses the follow.
  const stickToBottomRef = useRef(true);

  const fixRunning = entries.some((e) => isFixActive(e.githubFix));
  // Busy until Kodra has fully finished: request in flight, a GitHub
  // fix still polling, or the answer/summary still typing out.
  const typingPending = entries.some(
    (e, i) =>
      i >= initialEntryCount &&
      ((!!e.result && !typedDone.has(i)) ||
        (!!e.githubFix?.summary?.trim() &&
          !initialSummaryIndexes.has(i) &&
          !summaryTypedDone.has(i))),
  );
  const busy = loading || fixRunning || typingPending;

  const scrollToBottom = useCallback(() => {
    const el = scrollRef.current;
    if (el && stickToBottomRef.current) el.scrollTop = el.scrollHeight;
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [entries, loading, scrollToBottom]);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    stickToBottomRef.current =
      el.scrollHeight - el.scrollTop - el.clientHeight < 140;
  };

  const markTypedDone = useCallback((index: number) => {
    setTypedDone((prev) => {
      if (prev.has(index)) return prev;
      const next = new Set(prev);
      next.add(index);
      return next;
    });
  }, []);

  const markSummaryTypedDone = useCallback((index: number) => {
    setSummaryTypedDone((prev) => {
      if (prev.has(index)) return prev;
      const next = new Set(prev);
      next.add(index);
      return next;
    });
  }, []);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [task]);

  // Sidebar "Fix a GitHub repo" opens this chat with the picker attached.
  useEffect(() => {
    if (attachFixSignal > 0) {
      // Attaching always starts with NO repo selected: a repository
      // from an earlier message/chat must never reappear as target.
      setFixRepo("");
      setFixDryRun(true);
    setFixAutoMerge(false); // per-task only, cleared after send
      setFixAttached(true);
      setAttachError(null);
      textareaRef.current?.focus();
      onAttachFixConsumed?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attachFixSignal]);

  const append = (entry: ChatEntry) => onEntriesChange((prev) => [...prev, entry]);

  const updateFixEntry = (index: number, fix: GitHubFixState) =>
    onEntriesChange((prev) =>
      prev.map((e, i) => (i === index ? { ...e, githubFix: fix } : e)),
    );

  const stopPolling = (jobId: string) => {
    const timer = pollersRef.current.get(jobId);
    if (timer) window.clearInterval(timer);
    pollersRef.current.delete(jobId);
  };

  const pollFixJob = (index: number, jobId: string, fallback: GitHubFixState) => {
    if (pollersRef.current.has(jobId)) return;
    let latest = fallback;
    const timer = window.setInterval(async () => {
      try {
        const res = await apiFetch(`/api/github/fix/${jobId}`);
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          throw new Error(data?.detail || data?.error?.message || `Request failed (HTTP ${res.status})`);
        }
        const job = data as FixJob;
        const mismatch = fixTargetMismatch(fallback.repo, job.repo, job.pr_url);
        if (mismatch) {
          stopPolling(jobId);
          updateFixEntry(index, { ...fallback, jobId, status: "error", error: mismatch });
          return;
        }
        latest = fixStateFromJob(job);
        updateFixEntry(index, latest);
        if (job.status === "done" || job.status === "error") stopPolling(jobId);
      } catch {
        stopPolling(jobId);
        updateFixEntry(index, {
          ...latest,
          jobId,
          status: "error",
          error: "Lost contact with the job. Check GitHub for the pull request.",
        });
      }
    }, 3000);
    pollersRef.current.set(jobId, timer);
  };

  // Resume polling for fix jobs still running when this chat (re)opens;
  // a "starting" entry with no job id can no longer be confirmed.
  useEffect(() => {
    entries.forEach((entry, index) => {
      const fix = entry.githubFix;
      if (!fix || !isFixActive(fix)) return;
      if (fix.jobId) {
        pollFixJob(index, fix.jobId, fix);
      } else if (fix.status === "starting") {
        updateFixEntry(index, {
          ...fix,
          status: "error",
          error: "Kodra couldn't confirm that fix started. Check GitHub, then try again.",
        });
      }
    });
    const pollers = pollersRef.current;
    return () => {
      pollers.forEach((timer) => window.clearInterval(timer));
      pollers.clear();
    };
    // Mount only: entries here are this conversation's saved history.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const sendFix = (trimmed: string) => {
    const repo = normalizeRepo(fixRepo);
    if (!isValidRepo(repo)) {
      setAttachError("Pick a repository first — Kodra will not guess or reuse a previous one. It should look like owner/name.");
      return;
    }
    if (fixRunning) {
      setAttachError("A fix is already running. Wait for it to finish, then send the next one.");
      return;
    }
    const dryRun = fixDryRun;
    const autoMerge = !dryRun && fixAutoMerge;
    stickToBottomRef.current = true;
    const index = entries.length;
    const starting: GitHubFixState = { repo, dryRun, autoMerge, status: "starting" };
    append({ task: trimmed, mode, githubFix: starting });
    setTask("");
    setToolsOpen(false);
    setAttachError(null);
    setFixAttached(false); // attachment is consumed by this message
    setFixRepo(""); // never carry the target into the next message/chat
    setFixDryRun(true);
    setFixAutoMerge(false); // per-task only, cleared after send
    // apiFetch prompts for KODRA_API_KEY once on 401 and retries.
    apiFetch("/api/github/fix", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo, issue: null, task: trimmed, dry_run: dryRun, auto_merge: autoMerge }),
    })
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const detail = serverErrorMessage(data, res.status);
          updateFixEntry(index, { ...starting, status: "error", error: detail });
          return;
        }
        const job = data as FixJob;
        const mismatch = fixTargetMismatch(repo, job.repo, job.pr_url);
        if (mismatch) {
          updateFixEntry(index, { ...starting, status: "error", error: mismatch });
          return;
        }
        const state = fixStateFromJob(job);
        updateFixEntry(index, state);
        if (job.status === "queued" || job.status === "running") {
          pollFixJob(index, job.job_id, state);
        }
      })
      .catch(() => {
        updateFixEntry(index, {
          ...starting,
          status: "error",
          error: "Kodra couldn't complete that. Please try again.",
        });
      });
  };

  const currentBuild = [...entries].reverse().find((e) => e.build)?.build;

  const sendBuild = (trimmed: string) => {
    stickToBottomRef.current = true;
    setLoading(true);
    setTask("");
    setToolsOpen(false);
    apiFetch("/api/build/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: trimmed,
        project_id: currentBuild?.projectId || null,
        current_html: currentBuild?.html || null,
      }),
    })
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (!res.ok || !data?.html) {
          const detail = serverErrorMessage(data, res.status);
          append({ task: trimmed, mode: "build", error: friendlyError(detail) });
          return;
        }
        append({
          task: trimmed,
          mode: "build",
          build: {
            title: data.title || "My Kodra project",
            html: data.html,
            projectId: data.project?.id || currentBuild?.projectId || null,
            saved: !!data.saved,
            message: data.message,
            published: !!data.project?.published,
            publicPath: data.project?.public_path || null,
          },
        });
      })
      .catch(() => append({
        task: trimmed, mode: "build",
        error: "Kodra couldn't build that. Please try again.",
      }))
      .finally(() => setLoading(false));
  };

  const openProject = useCallback(async (id: string) => {
    try {
      const res = await apiFetch(`/api/build/projects/${id}`);
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project?.html) return;
      onEntriesChange((prev) => [...prev, {
        task: `Open project: ${data.project.title}`,
        mode: "build" as AgentMode,
        build: { title: data.project.title, html: data.project.html,
                 projectId: data.project.id, saved: true,
                 published: !!data.project.published,
                 publicPath: data.project.public_path || null },
      }]);
    } catch { /* sidebar keeps the list; user can tap again */ }
  }, [onEntriesChange]);

  // "My projects" lives in the sidebar menu; it signals us to open.
  const openedSignalRef = useRef(0);
  useEffect(() => {
    if (openProjectSignal && openProjectSignal.nonce !== openedSignalRef.current) {
      openedSignalRef.current = openProjectSignal.nonce;
      void openProject(openProjectSignal.id);
    }
  }, [openProjectSignal, openProject]);

  const setPublished = async (index: number, build: BuildProjectState,
                              publish: boolean) => {
    if (!build.projectId || publishBusy !== null) return;
    setPublishBusy(index);
    try {
      const res = await apiFetch(
        `/api/build/projects/${build.projectId}/${publish ? "publish" : "unpublish"}`,
        { method: "POST" });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.project) {
        onEntriesChange((prev) => prev.map((e, i) => i === index && e.build
          ? { ...e, build: { ...e.build,
              published: !!data.project.published,
              publicPath: data.project.public_path || null } }
          : e));
      }
    } catch { /* button stays; user can retry */ }
    setPublishBusy(null);
  };

  const copyShareLink = async (index: number, publicPath: string) => {
    const url = `${window.location.origin}${publicPath}`;
    try {
      await navigator.clipboard.writeText(url);
      setCopiedIndex(index);
      window.setTimeout(() => setCopiedIndex(null), 2000);
    } catch {
      window.prompt("Copy your website link:", url);
    }
  };

  const downloadHtml = (build: BuildProjectState) => {
    const blob = new Blob([build.html], { type: "text/html" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${build.title.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "") || "kodra-project"}.html`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadZip = (build: BuildProjectState) => {
    const blob = new Blob([projectZip(build.title, build.html) as BlobPart],
      { type: "application/zip" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${projectSlug(build.title)}.zip`;
    a.click();
    URL.revokeObjectURL(url);
  };


  const send = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    if (fixAttached) {
      sendFix(trimmed);
      return;
    }
    if (mode === "build") {
      sendBuild(trimmed);
      return;
    }
    const entryMode = mode;
    stickToBottomRef.current = true;
    setLoading(true);
    setTask("");
    setToolsOpen(false);
    const runOnce = () =>
      apiFetch("/api/agent/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          task: trimmed,
          mode: entryMode,
          approve_mutations: entryMode === "run" && approveMutations,
        }),
      });
    // One retry on 409 (another run briefly holding the server lock,
    // e.g. a slow provider fallback) instead of an instant failure.
    runOnce()
      .then(async (res) => {
        if (res.status === 409) {
          await new Promise((r) => setTimeout(r, 4000));
          return runOnce();
        }
        return res;
      })
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const detail = serverErrorMessage(data, res.status);
          append({ task: trimmed, mode: entryMode, error: developerMode ? detail : friendlyError(detail) });
          return;
        }
        append({ task: trimmed, mode: entryMode, result: data });
      })
      .catch(() => {
        append({
          task: trimmed,
          mode: entryMode,
          error: "Kodra couldn't complete that. Please try again.",
        });
      })
      .finally(() => {
        setLoading(false);
        setApproveMutations(false);
      });
  };

  const empty = entries.length === 0 && !loading;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Messages */}
      <div ref={scrollRef} onScroll={handleScroll} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 sm:px-6">
          {empty ? (
            <div className="flex flex-1 flex-col items-center justify-center py-10 text-center">
              <KodraLogo className="mb-5 h-16 w-16" />
              <h2 className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">
                Hello! How can Kodra help?
              </h2>
              <p className="mt-2 max-w-md text-sm text-slate-400">
                {fixAttached
                  ? `Describe what to fix${fixRepo.trim() ? ` in ${fixRepo.trim()}` : ""} and Kodra will do it right here in this chat.`
                  : mode === "build"
                    ? "Describe the website or app you want and Kodra builds it here with a live preview."
                    : "Ask about the code, switch to Build to create a website or app, or attach a GitHub repo from the + menu."}
              </p>
              <div className="mt-7 flex flex-wrap justify-center gap-2">
                {(fixAttached ? FIX_EXAMPLES : mode === "build" ? BUILD_EXAMPLES : EXAMPLES).map((ex) => (
                  <button
                    key={ex}
                    onClick={() => {
                      if (fixAttached) {
                        setTask(ex);
                        textareaRef.current?.focus();
                      } else {
                        send(ex);
                      }
                    }}
                    className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-[13px] text-slate-300 transition-colors hover:border-cyan-500/40 hover:text-cyan-300"
                  >
                    {ex}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="space-y-7 py-8">
              {entries.map((entry, i) => (
                <div key={i} className="space-y-5">
                  {/* User message */}
                  <div className="flex flex-col items-end gap-1.5">
                    {entry.githubFix && (
                      <span className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 text-[11px] font-medium text-cyan-300">
                        <GitPullRequest className="h-3 w-3 shrink-0" />
                        <span className="truncate">{entry.githubFix.repo}</span>
                        <span className="shrink-0 text-cyan-500">
                          · {entry.githubFix.dryRun ? "Dry run" : entry.githubFix.autoMerge ? "Open PR + Auto-merge" : "Open PR"}
                        </span>
                      </span>
                    )}
                    <div className="max-w-[85%] rounded-3xl bg-[#2f2f2f] px-4 py-2.5 text-white sm:max-w-[75%]">
                      <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{entry.task}</p>
                    </div>
                  </div>
                  {/* Kodra message: plain text, no bubble */}
                  <div className="flex gap-3">
                    <KodraLogo className="mt-0.5 h-7 w-7" />
                    <div className="min-w-0 flex-1 pt-0.5">
                      {entry.build ? (
                        <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#1c1c1c]">
                          <div className="flex flex-wrap items-center gap-2 border-b border-white/10 px-3.5 py-2.5">
                            <span className="min-w-0 flex-1 truncate text-sm font-semibold text-white">{entry.build.title}</span>
                            <button onClick={() => setCodeView((prev) => { const n = new Set(prev); if (n.has(i)) n.delete(i); else n.add(i); return n; })}
                              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                              {codeView.has(i) ? <Eye className="h-3 w-3" /> : <Code2 className="h-3 w-3" />}
                              {codeView.has(i) ? "Preview" : "Code"}
                            </button>
                            {!codeView.has(i) && (<>
                            <button onClick={() => setDevice((prev) => ({ ...prev, [i]: prev[i] === "mobile" ? "desktop" : "mobile" }))}
                              title={device[i] === "mobile" ? "Desktop preview" : "Mobile preview"}
                              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                              {device[i] === "mobile" ? <Monitor className="h-3 w-3" /> : <Smartphone className="h-3 w-3" />}
                              {device[i] === "mobile" ? "Desktop" : "Mobile"}
                            </button>
                            <button onClick={() => previewRefs.current.get(i)?.requestFullscreen?.().catch(() => {})}
                              title="Fullscreen preview"
                              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                              <Maximize2 className="h-3 w-3" /> Fullscreen
                            </button>
                            </>)}
                            <button onClick={() => downloadHtml(entry.build!)}
                              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                              <Download className="h-3 w-3" /> Download HTML
                            </button>
                            <button onClick={() => downloadZip(entry.build!)}
                              title="All code in one ZIP for VS Code"
                              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                              <FileArchive className="h-3 w-3" /> Download ZIP
                            </button>
                            {entry.build.projectId && !entry.build.published && (
                              <button onClick={() => setPublished(i, entry.build!, true)}
                                disabled={publishBusy === i}
                                className="inline-flex items-center gap-1 rounded-full bg-cyan-500 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-cyan-400 disabled:opacity-60">
                                <Globe className="h-3 w-3" />
                                {publishBusy === i ? "Publishing..." : "Publish"}
                              </button>
                            )}
                          </div>
                          {entry.build.published && entry.build.publicPath && (
                            <div className="flex flex-wrap items-center gap-2 border-b border-white/10 bg-cyan-500/5 px-3.5 py-2.5">
                              <Globe className="h-3.5 w-3.5 shrink-0 text-cyan-300" />
                              <a href={entry.build.publicPath} target="_blank" rel="noreferrer"
                                className="min-w-0 flex-1 truncate text-xs text-cyan-200 underline">
                                {`${window.location.origin}${entry.build.publicPath}`}
                              </a>
                              <button onClick={() => copyShareLink(i, entry.build!.publicPath!)}
                                className="inline-flex items-center gap-1 rounded-full border border-cyan-500/40 px-2.5 py-1 text-[11px] text-cyan-200 hover:text-white">
                                {copiedIndex === i ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                                {copiedIndex === i ? "Copied" : "Copy link"}
                              </button>
                              <button onClick={() => setPublished(i, entry.build!, false)}
                                disabled={publishBusy === i}
                                className="rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-400 hover:text-white disabled:opacity-60">
                                Unpublish
                              </button>
                            </div>
                          )}
                          {codeView.has(i) ? (() => {
                            const files = splitProject(entry.build.html);
                            const tabs: [string, string][] = [
                              ["index.html", files.indexHtml],
                              ["styles.css", files.stylesCss],
                              ["app.js", files.appJs],
                            ];
                            const active = codeTab[i] || "index.html";
                            return (
                              <div>
                                <div className="flex gap-1 border-b border-white/10 px-3 pt-2">
                                  {tabs.map(([name]) => (
                                    <button key={name}
                                      onClick={() => setCodeTab((prev) => ({ ...prev, [i]: name }))}
                                      className={`rounded-t-lg px-3 py-1.5 font-mono text-[11px] ${active === name ? "bg-white/10 text-white" : "text-slate-400 hover:text-white"}`}>
                                      {name}
                                    </button>
                                  ))}
                                </div>
                                <pre className="max-h-[480px] overflow-auto whitespace-pre-wrap break-all p-3.5 font-mono text-[11px] leading-relaxed text-slate-300">
                                  {tabs.find(([n]) => n === active)?.[1]}
                                </pre>
                              </div>
                            );
                          })() : (
                            <div ref={(el) => { if (el) previewRefs.current.set(i, el); }}
                              className="flex justify-center bg-[#111]">
                              <iframe title={entry.build.title} sandbox="allow-scripts"
                                srcDoc={entry.build.html}
                                className={`h-[480px] bg-white ${device[i] === "mobile" ? "w-[390px] max-w-full" : "w-full"}`} />
                            </div>
                          )}
                          <p className="px-3.5 py-2.5 text-xs text-slate-400">
                            {entry.build.saved ? "Saved to your projects. " : ""}
                            {entry.build.message || "Ask for changes in the next message."}
                          </p>
                        </div>
                      ) : entry.githubFix ? (
                        <GitHubFixMessage
                          fix={entry.githubFix}
                          developerMode={developerMode}
                          animateSummary={!initialSummaryIndexes.has(i)}
                          onReveal={scrollToBottom}
                          onSummaryDone={() => markSummaryTypedDone(i)}
                        />
                      ) : entry.error ? (
                        <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed text-red-300">
                          {developerMode ? entry.error : friendlyError(entry.error)}
                        </p>
                      ) : (
                        <>
                          <TypingText
                            text={(() => { const text = entry.result?.final_answer || entry.result?.message || "";
                            // A persisted "..." placeholder (or empty
                            // answer) must resolve to a real state,
                            // not sit in history forever.
                            if (!text.trim() || text.trim().replace(/[.\u2026\s]/g, "") === "")
                              return "Kodra couldn't complete that. Please try again.";
                            return answerTextForDisplay(text, entry.result?.success, developerMode); })()}
                            animate={i >= initialEntryCount}
                            onReveal={scrollToBottom}
                            onDone={() => markTypedDone(i)}
                            className="text-[15px] leading-relaxed text-slate-100"
                          />
                          {developerMode &&
                            entry.result &&
                            toolsUsed(entry.result.steps).length > 0 &&
                            (i < initialEntryCount || typedDone.has(i)) && (
                            <details className="mt-3">
                              <summary className="cursor-pointer select-none text-xs text-slate-500 hover:text-slate-300">
                                Tools used: {toolsUsed(entry.result.steps).join(", ")}
                                {developerMode && entry.result.last_brain ? ` · brain: ${entry.result.last_brain}` : ""}
                              </summary>
                              <ul className="mt-1.5 space-y-1">
                                {entry.result.steps
                                  .filter((s) => s.type === "tool_request")
                                  .map((s, j) => (
                                    <li key={j} className="font-mono text-[11px] text-slate-500">
                                      {s.tool}
                                      {s.rationale ? ` — ${s.rationale}` : ""}
                                    </li>
                                  ))}
                              </ul>
                            </details>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                </div>
              ))}

              {loading && (
                <div className="flex gap-3">
                  <KodraLogo className="mt-0.5 h-7 w-7" />
                  <div className="flex items-center gap-1.5 pt-2">
                    {[0, 1, 2].map((d) => (
                      <span
                        key={d}
                        className="h-2 w-2 animate-bounce rounded-full bg-slate-400"
                        style={{ animationDelay: `${d * 0.15}s` }}
                      />
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Composer */}
      <div
        className="shrink-0 px-4 pt-2 sm:px-6"
        style={{ paddingBottom: "max(1rem, env(safe-area-inset-bottom))" }}
      >
        <div className="mx-auto w-full max-w-3xl">
          {mode === "run" && !fixAttached && (
            <label className="mb-3 flex cursor-pointer items-start gap-2.5 rounded-2xl border border-amber-800/50 bg-amber-950/40 px-3.5 py-3">
              <input
                type="checkbox"
                checked={approveMutations}
                onChange={(e) => setApproveMutations(e.target.checked)}
                disabled={loading}
                className="mt-0.5 shrink-0 accent-cyan-500"
              />
              <span className="text-xs leading-relaxed text-amber-200">
                <span className="inline-flex items-center gap-1 font-semibold">
                  <ShieldAlert className="h-3.5 w-3.5" /> Approve file changes for this task.
                </span>{" "}
                Changes live on the server and reset on redeploy. Terminal stays disabled.
              </span>
            </label>
          )}

          {fixAttached && (
            <RepoAttachBar
              repo={fixRepo}
              onRepoChange={(repo) => {
                setFixRepo(repo);
                setAttachError(null);
              }}
              dryRun={fixDryRun}
              onDryRunChange={setFixDryRun}
              autoMerge={fixAutoMerge}
              onAutoMergeChange={setFixAutoMerge}
              onRemove={() => {
                setFixAttached(false);
                setFixRepo("");
                setFixDryRun(true);
    setFixAutoMerge(false); // per-task only, cleared after send
                setAttachError(null);
              }}
            />
          )}
          {attachError && (
            <p className="mb-2 rounded-2xl border border-red-800/60 bg-red-950/50 px-3.5 py-2.5 text-xs text-red-300">
              {attachError}
            </p>
          )}

          <div className="relative">
            {toolsOpen && (
              <>
                <button
                  aria-label="Close tools menu"
                  className="fixed inset-0 z-10 cursor-default"
                  onClick={() => setToolsOpen(false)}
                />
                <div className="absolute bottom-full left-0 z-20 mb-2 w-72 max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-white/10 bg-[#2a2a2a] shadow-2xl">
                  <p className="px-4 pb-1 pt-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Tools
                  </p>
                  <ul className="max-h-[50vh] overflow-y-auto pb-2">
                    <li>
                      <button
                        onClick={() => {
                          setToolsOpen(false);
                          if (!fixAttached) {
                            setFixRepo("");
                            setFixDryRun(true);
    setFixAutoMerge(false); // per-task only, cleared after send
                          }
                          setFixAttached(true);
                          setAttachError(null);
                          textareaRef.current?.focus();
                        }}
                        className="flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-white/5"
                      >
                        <GitPullRequest className="h-[18px] w-[18px] shrink-0 text-cyan-400" />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm text-white">Fix a GitHub repo</span>
                          <span className="block truncate text-[11px] text-slate-500">
                            Attach a repo, describe the fix, get a PR
                          </span>
                        </span>
                        {fixAttached && <Check className="h-4 w-4 shrink-0 text-cyan-400" />}
                      </button>
                    </li>
                    {visibleTools(developerMode).map((tool) => {
                      const Icon = tool.icon;
                      return (
                        <li key={tool.id}>
                          <button
                            onClick={() => {
                              setToolsOpen(false);
                              onOpenTool(tool.id);
                            }}
                            className="flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-white/5"
                          >
                            <Icon className="h-[18px] w-[18px] shrink-0 text-slate-300" />
                            <span className="min-w-0">
                              <span className="block truncate text-sm text-white">{tool.label}</span>
                              <span className="block truncate text-[11px] text-slate-500">{tool.hint}</span>
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              </>
            )}

            <div className="flex items-end gap-1.5 rounded-[28px] border border-white/10 bg-[#2f2f2f] p-2 shadow-lg focus-within:border-white/20">
              <button
                onClick={() => setToolsOpen((v) => !v)}
                aria-label="Open tools menu"
                aria-expanded={toolsOpen}
                className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-slate-300 transition-colors hover:bg-white/10 hover:text-white ${
                  toolsOpen ? "rotate-45 bg-white/10" : ""
                }`}
              >
                <Plus className="h-5 w-5 transition-transform" />
              </button>
              <textarea
                ref={textareaRef}
                value={task}
                onChange={(e) => setTask(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    send(task);
                  }
                }}
                rows={1}
                maxLength={4000}
                placeholder={
                  fixAttached
                    ? "Describe what to fix…"
                    : mode === "ask"
                      ? "Ask Kodra…"
                      : mode === "build"
                        ? currentBuild ? "Describe a change…" : "Describe the website or app to build…"
                        : "Describe the task…"
                }
                className="max-h-40 flex-1 resize-none bg-transparent px-1.5 py-2 text-[15px] text-white placeholder:text-slate-500 focus:outline-none"
              />
              <button
                onClick={() => send(task)}
                disabled={busy || !task.trim()}
                aria-label={busy ? "Kodra is working" : "Send"}
                aria-busy={busy}
                title={busy ? "Kodra is working…" : "Send"}
                className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white text-black transition-opacity hover:opacity-85 ${
                  busy ? "cursor-wait opacity-100" : "disabled:opacity-30"
                }`}
              >
                {busy ? (
                  <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
                ) : (
                  <ArrowUp className="h-5 w-5" aria-hidden="true" />
                )}
              </button>
            </div>
          </div>

          <p className="mt-2.5 text-center text-[11px] text-slate-500">
            {fixAttached
              ? fixRepo.trim()
                ? `Fix target: ${normalizeRepo(fixRepo)} · ${fixDryRun ? "Dry run, no PR" : fixAutoMerge ? "Open PR + Auto-merge — Kodra will merge into main without review" : "Open PR"} — check this is the right repository before sending.`
                : "Pick a repository above first — Kodra will not reuse a previous one."
              : mode === "ask"
                ? "Ask is read-only and needs no key."
                : mode === "build"
                  ? "Build creates a website/app preview here (5 credits when logged in)."
                  : "Run can change server files and asks for your API key."}{" "}
            Kodra can make mistakes — check important code.
          </p>
        </div>
      </div>
    </div>
  );
};
