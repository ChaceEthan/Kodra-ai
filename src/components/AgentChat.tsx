import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "../api";
import { ArrowLeft, ArrowUp, Briefcase, CalendarCheck, Camera, Check, Code2, Copy, Download, Eye, FileArchive, FileText, Film, Globe, GitPullRequest, Image as ImageIcon, LayoutDashboard, Link2, Loader2, Maximize2, Mic, MoreVertical, Pause, Monitor, Plus, RefreshCw, Rocket, ShieldAlert, ShoppingCart, Smartphone, Tablet, Pencil, Play, RotateCcw, Trophy, UtensilsCrossed, Heart, BookOpen, ThumbsUp, ThumbsDown, X } from "lucide-react";
import { KodraLogo } from "./KodraLogo";
import { PublishDialog } from "./PublishDialog";
import { TypingText } from "./TypingText";
import { effectiveAgentMode } from "../adminAccess";
import { projectSlug, projectZip, splitProject, type BackendPackage } from "../projectZip";
import { friendlyError, hasInternals, serverErrorMessage, answerTextForDisplay } from "../friendlyError";
import { BUILD_STYLES, BUILD_TEMPLATES } from "../buildTemplates";
import { BUILD_MODE_KEY, BUILD_STEPS, buildLooksIncomplete, buildStepIndex, formatElapsed, codeRevealUnits, newBuildRequestId, planFromPrompt, resolveBuildModePref, revealedLines, type BuildModePref } from "../buildPlan";
import { BuildCreditIndicator, BuildModeSelect, BuildPlanView } from "./BuildModeSelect";
import { AskCreditIndicator, AskModeSelect } from "./AskModeSelect";
import { ASK_MODE_KEY, ASK_SUGGESTIONS, askContextPrefix, newAskRequestId, resolveAskMode, type AskIntelligenceMode } from "../askModes";
import { attachmentKind, IMAGE_ACCEPT, imageAttachmentContext, imagePayloads, processImageFile, sentImages, isValidReferenceUrl, listZipEntries, referenceContext, textAttachmentContext, validateAttachment, zipAttachmentContext, type Attachment, type ImagePayload } from "../attachments";
import { fixTargetMismatch, isValidRepo, normalizeRepo } from "../repoAttach";
import { blobToVoiceNote, formatDuration, MAX_RECORDING_SECONDS, normalizeAudioMime, openMicrophoneStream, pickRecordingMimeType, stopStream, voiceErrorMessage, VOICE_UNSUPPORTED_MESSAGE, waveformBars, type VoiceBubble, type VoiceNotePayload } from "../voice";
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
  transcript?: string;
}

export interface BuildProjectState {
  title: string;
  html: string;
  projectId?: string | null;
  saved?: boolean;
  message?: string;
  published?: boolean;
  publicPath?: string | null;
  versionsCount?: number;
  backend?: BackendPackage | null;
  qa?: QaReport | null;
  orchestration?: {
    completeness?: { status?: string; score?: number;
                     implemented?: string[]; missing?: string[] } | null;
    attempts?: number | null;
    job?: { id?: string; status?: string;
            agents_completed?: string[];
            events?: { at: number; type: string; detail: string }[] } | null;
  } | null;
}

export interface QaReport {
  score: number;
  ready_for_review: boolean;
  blockers: string[];
  passed: number; failed: number; skipped: number; blocked: number;
  categories: Record<string, { passed: number; failed: number;
                               skipped: number; blocked: number }>;
  failures?: { category: string; severity: string; detail: string;
               repair_plan?: string }[];
  score_cap?: number | null;
  method?: string;
}

export interface ChatEntry {
  task: string;
  /** Attached images shown large in the user bubble (processed
   * data URLs, persisted in local history with a size guard). */
  images?: { name: string; dataUrl: string }[];
  /** Recorded voice note shown first in the user bubble. */
  voice?: VoiceBubble;
  mode: AgentMode;
  result?: AgentRunResponse;
  error?: string;
  /** Present when the task was sent with a GitHub repo attached. */
  githubFix?: GitHubFixState;
  build?: BuildProjectState;
  /** Project this build targeted (null = new app), so Retry build
   * resends the same prompt to the same project (PR #102). */
  buildProjectId?: string | null;
  buildIterating?: boolean;
  /** Plan-approval / generating state for a Build request. The user
   * prompt entry appears immediately; credits charge only on Allow. */
  buildPlan?: {
    title: string;
    features: string[];
    blueprint?: { appType: string; pages: string[]; roles: string[];
                  auth?: { included: boolean; reason: string };
                  agents: string[] };
    status: "plan" | "building" | "revealing";
    /** Mode chosen in the composer dropdown for this attempt. */
    mode?: BuildModePref;
    /** Idempotency id: repeated submissions never charge twice. */
    requestId?: string;
    startedAt?: number;
    pendingBuild?: BuildProjectState;
    /** Rebuild from scratch: do not send the broken current HTML. */
    fresh?: boolean;
  };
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
  openTemplatesSignal?: number;
  onBackToProjects?: () => void;
}

const TEMPLATE_ICONS: Record<string, React.FC<{ className?: string }>> = {
  cart: ShoppingCart, film: Film, utensils: UtensilsCrossed,
  trophy: Trophy, briefcase: Briefcase, rocket: Rocket,
  chart: LayoutDashboard, calendar: CalendarCheck, heart: Heart, book: BookOpen,
};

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
  mode: requestedMode,
  developerMode,
  onOpenTool,
  attachFixSignal = 0,
  onAttachFixConsumed,
  openProjectSignal = null,
  openTemplatesSignal = 0,
  onBackToProjects,
}) => {
  // Run was removed from the UI for everyone; a stale Run selection
  // falls back to Ask and can never send a Run task from here.
  const mode = effectiveAgentMode(requestedMode);
  const [task, setTask] = useState("");
  const [templateQuery, setTemplateQuery] = useState("");
  const [templateCategory, setTemplateCategory] = useState<"All" | "Websites" | "Applications">("All");
  const [buildStyle, setBuildStyle] = useState<string>("auto");
  const [showTemplates, setShowTemplates] = useState(false);
  const [workspaceTab, setWorkspaceTab] = useState<Record<number, "chat"|"preview"|"code"|"files"|"terminal"|"tests">>({});
  // Auto Build is the default (PR #90): submit builds immediately,
  // credit cost shown in the composer; Plan First keeps Allow.
  const [buildModePref, setBuildModePref] = useState<BuildModePref>(() => {
    try { return resolveBuildModePref(window.localStorage.getItem(BUILD_MODE_KEY)); }
    catch { return "auto"; }
  });
  const chooseBuildMode = (pref: BuildModePref) => {
    setBuildModePref(pref);
    try { window.localStorage.setItem(BUILD_MODE_KEY, pref); } catch { /* private mode */ }
  };
  // Ask intelligence (PR #109): Auto default, Deep Think = backend
  // analyze + verify passes. Build controls stay in Build only.
  const [askMode, setAskMode] = useState<AskIntelligenceMode>(() => {
    try { return resolveAskMode(window.localStorage.getItem(ASK_MODE_KEY)); }
    catch { return "auto"; }
  });
  const chooseAskMode = (m: AskIntelligenceMode) => {
    setAskMode(m);
    try { window.localStorage.setItem(ASK_MODE_KEY, m); } catch { /* private mode */ }
  };
  const askAbortRef = useRef<AbortController | null>(null);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  useEffect(() => { if (openTemplatesSignal) setShowTemplates(true); }, [openTemplatesSignal]);
  // Plan First: image payloads waiting for Allow, by entry index.
  const buildImagesRef = useRef<Map<number, ImagePayload[]>>(new Map());
  const buildInFlightRef = useRef<Set<string>>(new Set());
  const buildAudioRef = useRef<Map<number, VoiceNotePayload>>(new Map());
  const [websiteRef, setWebsiteRef] = useState("");
  const cameraRef = useRef<HTMLInputElement>(null);
  const photoRef = useRef<HTMLInputElement>(null);
  const filesRef = useRef<HTMLInputElement>(null);
  const zipRef = useRef<HTMLInputElement>(null);
  const buildAbortRef = useRef<AbortController | null>(null);
  const importRef = useRef<HTMLInputElement>(null);
  const [loading, setLoading] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  // GitHub Fix attachment: repo chip above the composer, same chat.
  const [fixAttached, setFixAttached] = useState(false);
  const [fixRepo, setFixRepo] = useState("");
  const [fixDryRun, setFixDryRun] = useState(true);
  const [fixAutoMerge, setFixAutoMerge] = useState(false);
  const [attachError, setAttachError] = useState<string | null>(null);
  // Voice notes (PR #96): mic RECORDS audio (MediaRecorder),
  // send uploads it for transcription - no typing into composer.
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [micRequesting, setMicRequesting] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [voiceRetryable, setVoiceRetryable] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const recordStreamRef = useRef<MediaStream | null>(null);
  const recordChunksRef = useRef<Blob[]>([]);
  const recordStartRef = useRef(0);
  const recordTimerRef = useRef<number | null>(null);
  const recordActionRef = useRef<"send" | "cancel">("cancel");
  const voiceRequestRef = useRef(0);
  const [playingVoice, setPlayingVoice] = useState<number | null>(null);
  const voiceAudioRef = useRef<HTMLAudioElement | null>(null);
  const [publishBusy, setPublishBusy] = useState<number | null>(null);
  const [publishDialog, setPublishDialog] = useState<number | null>(null);
  const [workspaceMenu, setWorkspaceMenu] = useState<number | null>(null);
  const [visualOpen, setVisualOpen] = useState<ReadonlySet<number>>(new Set());
  const [previewNonce, setPreviewNonce] = useState<Record<number, number>>({});
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);
  const [codeView, setCodeView] = useState<ReadonlySet<number>>(new Set());
  const [codeTab, setCodeTab] = useState<Record<number, string>>({});
  // Phase 08 device preview studio: viewport simulation widths
  // (null = full desktop width) + landscape. Simulation only -
  // not physical-device testing.
  const [deviceWidth, setDeviceWidth] = useState<Record<number, number | null>>({});
  const [landscape, setLandscape] = useState<Record<number, boolean>>({});
  const [editDraft, setEditDraft] = useState<Record<number, string>>({});
  const [visualTitle, setVisualTitle] = useState<Record<number, string>>({});
  const [visualColor, setVisualColor] = useState<Record<number, string>>({});
  const [editBusy, setEditBusy] = useState<number | null>(null);
  const [editMsg, setEditMsg] = useState<Record<number, string>>({});
  const [feedbackMsg, setFeedbackMsg] = useState<Record<number, string>>({});
  const [feedbackCategory, setFeedbackCategory] = useState<Record<number, string>>({});
  const [feedbackConsent, setFeedbackConsent] = useState<Record<number, boolean>>({});
  const previewRefs = useRef(new Map<number, HTMLDivElement>());
  const entryRefs = useRef(new Map<number, HTMLDivElement>());
  const [nowMs, setNowMs] = useState(() => Date.now());
  const buildingActive = entries.some(
    (e) => e.buildPlan?.status === "building" || e.buildPlan?.status === "revealing");
  useEffect(() => {
    if (!buildingActive) return;
    const t = window.setInterval(() => setNowMs(Date.now()), 250);
    return () => window.clearInterval(t);
  }, [buildingActive]);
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
  const buildPending = entries.some((e) => e.buildPlan);
  const busy = loading || fixRunning || typingPending || buildPending;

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

  const cleanupRecording = useCallback(() => {
    if (recordTimerRef.current) window.clearInterval(recordTimerRef.current);
    recordTimerRef.current = null;
    stopStream(recordStreamRef.current);
    recordStreamRef.current = null;
    recorderRef.current = null;
    setRecording(false);
    setRecordSeconds(0);
  }, []);

  const finishRecording = useCallback((action: "send" | "cancel") => {
    recordActionRef.current = action;
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      try { recorder.stop(); return; } catch { /* fall through */ }
    }
    cleanupRecording();
  }, [cleanupRecording]);

  const startRecording = useCallback(async () => {
    if (typeof MediaRecorder === "undefined") {
      setVoiceError(VOICE_UNSUPPORTED_MESSAGE);
      setVoiceRetryable(true);
      return;
    }
    const requestId = ++voiceRequestRef.current;
    setVoiceError(null);
    setVoiceRetryable(false);
    setMicRequesting(true);
    const opened = await openMicrophoneStream(
      navigator.mediaDevices, window.isSecureContext);
    if (requestId !== voiceRequestRef.current) {
      if (opened.ok) stopStream(opened.stream);
      return;
    }
    setMicRequesting(false);
    if (!opened.ok) {
      setVoiceError(opened.message);
      setVoiceRetryable(true);
      return;
    }
    const stream = opened.stream as MediaStream;
    recordStreamRef.current = stream;
    recordChunksRef.current = [];
    const mime = pickRecordingMimeType(
      typeof MediaRecorder.isTypeSupported === "function"
        ? (m) => MediaRecorder.isTypeSupported(m) : undefined);
    let recorder: MediaRecorder;
    try {
      recorder = mime ? new MediaRecorder(stream, { mimeType: mime })
                      : new MediaRecorder(stream);
    } catch {
      cleanupRecording();
      setVoiceError(voiceErrorMessage(undefined));
      setVoiceRetryable(true);
      return;
    }
    recorderRef.current = recorder;
    recorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) recordChunksRef.current.push(e.data);
    };
    recorder.onstop = () => {
      const seconds = (Date.now() - recordStartRef.current) / 1000;
      const action = recordActionRef.current;
      const blob = new Blob(recordChunksRef.current,
        { type: normalizeAudioMime(recorder.mimeType || mime) });
      cleanupRecording();
      if (action !== "send") return; // cancelled: discard, send nothing
      if (seconds < 0.5 || blob.size === 0) {
        setVoiceError(voiceErrorMessage("too-short"));
        setVoiceRetryable(true);
        return;
      }
      void blobToVoiceNote(blob, seconds)
        .then(({ payload, bubble }) => sendVoiceNote(payload, bubble))
        .catch(() => {
          setVoiceError(voiceErrorMessage(undefined));
          setVoiceRetryable(true);
        });
    };
    recordStartRef.current = Date.now();
    setRecordSeconds(0);
    setRecording(true);
    recorder.start(250);
    recordTimerRef.current = window.setInterval(() => {
      const secs = (Date.now() - recordStartRef.current) / 1000;
      setRecordSeconds(secs);
      if (secs >= MAX_RECORDING_SECONDS) finishRecording("send");
    }, 200);
    // sendVoiceNote is defined below; hoisted via function ref pattern
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cleanupRecording, finishRecording]);

  const toggleVoice = () => {
    if (recording || micRequesting) return;
    void startRecording();
  };

  const togglePlayVoice = (index: number, dataUrl: string) => {
    if (playingVoice === index) {
      voiceAudioRef.current?.pause();
      setPlayingVoice(null);
      return;
    }
    voiceAudioRef.current?.pause();
    const audio = new Audio(dataUrl);
    voiceAudioRef.current = audio;
    audio.onended = () => setPlayingVoice(null);
    audio.onerror = () => setPlayingVoice(null);
    setPlayingVoice(index);
    void audio.play().catch(() => setPlayingVoice(null));
  };

  // Never leave the microphone recording after leaving the chat.
  useEffect(() => () => {
    voiceRequestRef.current += 1;
    if (recordTimerRef.current) window.clearInterval(recordTimerRef.current);
    try { recorderRef.current?.stop(); } catch { /* noop */ }
    stopStream(recordStreamRef.current);
    voiceAudioRef.current?.pause();
  }, []);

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
      if (entry.buildPlan?.status === "building" ||
          entry.buildPlan?.status === "revealing") {
        // Reloaded mid-build: the request is gone. A saved project
        // (if it finished server-side) is under My projects.
        onEntriesChange((prev) => prev.map((e, i) => i === index
          ? { task: e.task, mode: e.mode,
              error: "That build was interrupted. If it finished, it is saved under My Apps in the menu - otherwise tap Build and send it again." }
          : e));
      }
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

  // Build flow (Isaac 2026-12-27, like other AIs): the prompt shows
  // immediately and stays fully visible, Kodra shows a short plan
  // and asks Allow (credits charge only then), generating shows
  // progress steps + timer, then the received code appears line by
  // line before the preview.
  const importProjectFile = async (file: File) => {
    if (file.size > 1_000_000) {
      append({ task: `Import project: ${file.name}`, mode: "build",
        error: "File is larger than 1 MB - import a single HTML file under 1 MB." });
      return;
    }
    try {
      const html = await file.text();
      const res = await apiFetch("/api/build/projects/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, html }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) {
        append({ task: `Import project: ${file.name}`, mode: "build",
          error: typeof data?.detail === "string" ? data.detail : "Import failed - try another .html file." });
        return;
      }
      await openProject(data.project.id);
    } catch {
      append({ task: `Import project: ${file.name}`, mode: "build", error: "Import failed - try again." });
    }
  };

  const addAttachmentFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    setToolsOpen(false);
    let imageCount = attachments.filter((a) => a.kind === "image").length;
    let totalCount = attachments.length;
    for (const file of Array.from(files)) {
      const error = validateAttachment(file.name, file.type, file.size, totalCount, imageCount);
      if (error) { setAttachError(error); continue; }
      setAttachError(null);
      const kind = attachmentKind(file.name, file.type);
      const base = { id: `${Date.now()}-${file.name}`, name: file.name,
                     size: file.size };
      try {
        if (kind === "image") {
          // Any entry point (camera/photo/files/ZIP picker): an
          // image always routes to vision, downscaled first.
          const processed = await processImageFile(file);
          imageCount += 1; totalCount += 1;
          setAttachments((prev) => [...prev, { ...base, kind,
            previewUrl: processed.previewUrl,
            imageData: processed.data,
            mimeType: processed.mimeType,
            context: imageAttachmentContext(file.name),
            note: "Kodra will read this image" }]);
        } else if (kind === "zip") {
          totalCount += 1;
          const entriesList = listZipEntries(await file.arrayBuffer());
          setAttachments((prev) => [...prev, { ...base, kind,
            context: zipAttachmentContext(file.name, entriesList),
            note: entriesList.length
              ? `${entriesList.length} files listed (not extracted)`
              : "Could not list contents" }]);
        } else {
          totalCount += 1;
          const text = await file.text();
          setAttachments((prev) => [...prev, { ...base, kind: "text",
            context: textAttachmentContext(file.name, text),
            note: `${text.length} characters read` }]);
        }
      } catch {
        setAttachError(`${file.name} could not be read - try another file.`);
      }
    }
  };

  const addWebsiteReference = () => {
    const url = websiteRef.trim();
    if (!isValidReferenceUrl(url)) {
      setAttachError("Enter a valid http(s) website URL as a reference.");
      return;
    }
    setAttachError(null);
    setAttachments((prev) => [...prev, {
      id: `${Date.now()}-ref`, name: url, kind: "reference", size: 0,
      context: referenceContext(url), note: "Website reference" }]);
    setWebsiteRef("");
    setToolsOpen(false);
  };

  const attachmentContext = () =>
    attachments.map((a) => a.context).join("");
  const attachmentSuffix = () => {
    const files = attachments.filter((a) => a.kind !== "image");
    return files.length
      ? `\n📎 ${files.map((a) => a.name).join(", ")}` : "";
  };

  const sendBuild = (raw: string, display?: string, images: ImagePayload[] = [], displayImages: { name: string; dataUrl: string }[] = [], audio?: VoiceNotePayload, voiceBubble?: VoiceBubble) => {
    const trimmed = buildStyle !== "auto" && !/design style:/i.test(raw)
      ? `${raw} Design style: ${buildStyle}.` : raw;
    const plan = planFromPrompt(trimmed, !!currentBuild);
    const index = entries.length;
    if (images.length) buildImagesRef.current.set(index, images);
    if (audio) buildAudioRef.current.set(index, audio);
    const auto = buildModePref === "auto";
    const requestId = newBuildRequestId();
    append({
      task: display || trimmed, mode: "build",
      buildProjectId: currentBuild?.projectId || null,
      buildIterating: !!currentBuild,
      images: displayImages.length ? displayImages : undefined,
      voice: voiceBubble,
      buildPlan: { title: plan.title, features: plan.features, blueprint: plan.blueprint,
                   status: auto ? "building" : "plan",
                   mode: buildModePref, requestId },
    });
    setTask("");
    setToolsOpen(false);
    // Keep the whole prompt visible above the plan/progress card.
    window.setTimeout(() => {
      stickToBottomRef.current = false;
      entryRefs.current.get(index)?.scrollIntoView({ block: "start", behavior: "smooth" });
    }, 60);
    // Auto Build: Kodra analyzes/plans internally and builds at
    // once, no approval click. Plan First waits for Approve & Build;
    // nothing is generated or charged before that.
    if (auto) runBuild(index, trimmed, false, images, audio,
      { projectId: currentBuild?.projectId || null, html: currentBuild?.html || null },
      { mode: "auto", planApproved: false, requestId });
  };

  // Edit Plan: revise the prompt in the plan card, plan recomputes,
  // attachments/voice for this entry are preserved, still no charge.
  const editBuildPlan = (index: number, prompt: string) => {
    const entry = entries[index];
    if (!entry?.buildPlan || entry.buildPlan.status !== "plan" || !prompt.trim()) return;
    const plan = planFromPrompt(prompt, !!entry.buildIterating);
    onEntriesChange((prev) => prev.map((e, i) => i === index && e.buildPlan
      ? { ...e, task: prompt,
          buildPlan: { ...e.buildPlan, title: plan.title,
                       features: plan.features, blueprint: plan.blueprint } }
      : e));
  };

  // Cancel plan: no generation, no charge; prompt returns to the
  // composer so the user loses nothing.
  const cancelBuildPlan = (index: number) => {
    const entry = entries[index];
    if (!entry?.buildPlan || entry.buildPlan.status !== "plan") return;
    buildImagesRef.current.delete(index);
    buildAudioRef.current.delete(index);
    onEntriesChange((prev) => prev.filter((_, i) => i !== index));
    setTask(entry.task);
    window.setTimeout(() => textareaRef.current?.focus(), 60);
  };

  // Preview self-check failed: rebuild the same prompt from
  // scratch (never iterate on the broken HTML), plan + Allow again.
  const rebuildBuild = (index: number) => {
    const prompt = entries[index]?.task || "";
    if (!prompt || prompt.startsWith("Open project:")) return;
    const plan = planFromPrompt(prompt, false);
    const newIndex = entries.length;
    const auto = buildModePref === "auto";
    const requestId = newBuildRequestId();
    append({
      task: prompt, mode: "build", buildProjectId: null, buildIterating: false,
      buildPlan: { title: plan.title, features: plan.features,
                   blueprint: plan.blueprint,
                   status: auto ? "building" : "plan", fresh: true,
                   mode: buildModePref, requestId },
    });
    if (auto) runBuild(newIndex, prompt, true, [], undefined, undefined,
      { mode: "auto", planApproved: false, requestId });
    window.setTimeout(() => {
      stickToBottomRef.current = false;
      entryRefs.current.get(newIndex)?.scrollIntoView({ block: "start", behavior: "smooth" });
    }, 60);
  };

  const buildTargetFor = (index: number) => {
    const entry = entries[index];
    const prevBuild = entries.slice(0, index).reverse()
      .find((e) => e.build)?.build;
    return {
      projectId: entry?.buildProjectId ?? null,
      html: entry?.buildIterating ? prevBuild?.html || null : null,
    };
  };

  const allowBuild = (index: number) => {
    const entry = entries[index];
    if (!entry?.buildPlan || entry.buildPlan.status !== "plan") return;
    runBuild(index, entry.task, !!entry.buildPlan.fresh,
      buildImagesRef.current.get(index) || [],
      buildAudioRef.current.get(index), buildTargetFor(index),
      { mode: entry.buildPlan.mode || "plan", planApproved: true,
        requestId: entry.buildPlan.requestId || newBuildRequestId() });
  };

  // Failed build (PR #102): Retry resends the SAME prompt to the
  // SAME project with the same attachments and the same request id
  // (the failed attempt was refunded, so the retry charges once).
  // Auto Build runs at once; Plan First shows the plan again so
  // credits are only charged after Approve & Build.
  const retryBuild = (index: number) => {
    const entry = entries[index];
    if (!entry || entry.mode !== "build" || !entry.error) return;
    const plan = planFromPrompt(entry.task, !!entry.buildIterating);
    const auto = buildModePref === "auto";
    const requestId = entry.buildPlan?.requestId || newBuildRequestId();
    onEntriesChange((prev) => prev.map((e, i) => i === index
      ? { task: e.task, mode: "build" as AgentMode,
          images: e.images, voice: e.voice,
          buildProjectId: e.buildProjectId, buildIterating: e.buildIterating,
          buildPlan: { title: plan.title, features: plan.features,
                       blueprint: plan.blueprint,
                       status: auto ? "building" as const : "plan" as const,
                       fresh: !e.buildIterating,
                       mode: buildModePref, requestId } }
      : e));
    if (auto) runBuild(index, entry.task, !entry.buildIterating,
      buildImagesRef.current.get(index) || [],
      buildAudioRef.current.get(index), buildTargetFor(index),
      { mode: "auto", planApproved: false, requestId });
  };

  const runBuild = (index: number, trimmed: string, fresh: boolean, images: ImagePayload[] = [], audio?: VoiceNotePayload,
    target?: { projectId: string | null; html: string | null },
    attempt?: { mode: BuildModePref; planApproved: boolean; requestId: string }) => {
    // Duplicate-submission guard: the same attempt can never run
    // twice from this client, and the server deduplicates by
    // request id across refreshes/repeated requests.
    const requestId = attempt?.requestId || newBuildRequestId();
    if (buildInFlightRef.current.has(requestId)) return;
    buildInFlightRef.current.add(requestId);
    stickToBottomRef.current = false;
    entryRefs.current.get(index)?.scrollIntoView({ block: "start", behavior: "smooth" });
    onEntriesChange((prev) => prev.map((e, i) => i === index && e.buildPlan
      ? { ...e, buildPlan: { ...e.buildPlan, status: "building" as const, startedAt: Date.now() } }
      : e));
    setLoading(true);
    const controller = new AbortController();
    buildAbortRef.current = controller;
    apiFetch("/api/build/generate", {
      method: "POST",
      signal: controller.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: trimmed,
        build_mode: attempt?.mode || "auto",
        plan_approved: attempt?.planApproved || false,
        client_request_id: requestId,
        images: images.length ? images : undefined,
        audio: audio || undefined,
        project_id: fresh ? null
          : target ? target.projectId : currentBuild?.projectId || null,
        current_html: fresh ? null
          : target ? target.html : currentBuild?.html || null,
      }),
    })
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (!res.ok || !data?.html) {
          const detail = serverErrorMessage(data, res.status);
          onEntriesChange((prev) => prev.map((e, i) => i === index
            ? { task: trimmed, mode: "build" as AgentMode,
                images: e.images, voice: e.voice,
                buildProjectId: e.buildProjectId,
                buildIterating: e.buildIterating,
                error: hasInternals(detail) ? friendlyError(detail) : detail }
            : e));
          return;
        }
        const build: BuildProjectState = {
          title: data.title || "My Kodra project",
          html: data.html,
          projectId: data.project?.id
            || (fresh ? null : target?.projectId ?? currentBuild?.projectId) || null,
          saved: !!data.saved,
          message: data.message,
          published: !!data.project?.published,
          publicPath: data.project?.public_path || null,
          versionsCount: data.project?.versions_count || 0,
          orchestration: data.orchestration || null,
          qa: data.orchestration?.qa || null,
          backend: data.backend || null,
        };
        onEntriesChange((prev) => prev.map((e, i) => i === index && e.buildPlan
          ? { ...e, buildPlan: { ...e.buildPlan, status: "revealing" as const,
                                 startedAt: Date.now(), pendingBuild: build } }
          : e));
      })
      .catch((err) => onEntriesChange((prev) => prev.map((e, i) => i === index
        ? { task: trimmed, mode: "build" as AgentMode,
            images: e.images, voice: e.voice,
            buildProjectId: e.buildProjectId,
            buildIterating: e.buildIterating,
            error: err?.name === "AbortError"
              ? "Build cancelled. If the server had already finished, the project is saved under My Apps."
              : "Kodra could not reach the builder, so your app was not built. Your credits were not charged. Tap Retry build - your prompt is saved." }
        : e)))
      .finally(() => { setLoading(false); buildAbortRef.current = null;
                       buildInFlightRef.current.delete(requestId); });
  };

  // Staged code reveal: when the received code has fully appeared,
  // swap the plan card for the preview card.
  useEffect(() => {
    const idx = entries.findIndex((e) => e.buildPlan?.status === "revealing");
    if (idx < 0) return;
    const plan = entries[idx].buildPlan!;
    const total = codeRevealUnits(plan.pendingBuild?.html || "").length;
    if (revealedLines(total, nowMs - (plan.startedAt || nowMs)) >= total) {
      onEntriesChange((prev) => prev.map((e, i) => i === idx && e.buildPlan?.pendingBuild
        ? { task: e.task, mode: e.mode, images: e.images, voice: e.voice,
            build: e.buildPlan.pendingBuild }
        : e));
      stickToBottomRef.current = true;
      window.setTimeout(scrollToBottom, 60);
    }
  }, [entries, nowMs, onEntriesChange, scrollToBottom]);

  const openProject = useCallback(async (id: string) => {
    try {
      const res = await apiFetch(`/api/build/projects/${id}`);
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) return;
      onEntriesChange((prev) => [...prev, {
        task: `Open project: ${data.project.title}`,
        mode: "build" as AgentMode,
        build: { title: data.project.title, html: data.project.html || "",
                 message: data.project.html ? undefined
                   : "Empty project - describe what you want to build below.",
                 projectId: data.project.id, saved: true,
                 published: !!data.project.published,
                 publicPath: data.project.public_path || null,
                 versionsCount: data.project.versions_count || 0,
                 qa: data.project.html ? (data.project.qa || null) : null,
                 backend: data.project.backend || null },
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
      } else if (typeof data?.detail === "string") {
        // Readiness gate / archived: show why, friendly.
        setEditMsg((prev) => ({ ...prev, [index]: data.detail }));
      }
    } catch { /* button stays; user can retry */ }
    setPublishBusy(null);
  };

  const restorePrevious = async (index: number, build: BuildProjectState) => {
    if (!build.projectId) return;
    try {
      const listRes = await apiFetch(`/api/build/projects/${build.projectId}/versions`);
      const list = await listRes.json().catch(() => null);
      const latest = list?.versions?.[0];
      if (!listRes.ok || !latest?.id) return;
      const res = await apiFetch(
        `/api/build/projects/${build.projectId}/versions/${latest.id}/restore`,
        { method: "POST" });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.project?.html) {
        onEntriesChange((prev) => prev.map((e, i) => i === index && e.build
          ? { ...e, build: { ...e.build, title: data.project.title,
              html: data.project.html,
              versionsCount: data.project.versions_count || 0,
              message: "Restored the previous version. Restore again to undo." } }
          : e));
      }
    } catch { /* button stays; user can retry */ }
  };

  // Phase 08 code/visual editor save: PUT snapshots the previous
  // version server-side, QA rechecks, secret/critical rejected.
  const saveEdit = async (index: number, build: BuildProjectState,
                          payload: { html?: string; title?: string;
                                     brand_color?: string }) => {
    if (!build.projectId || editBusy !== null) return;
    setEditBusy(index);
    try {
      const res = await apiFetch(`/api/build/projects/${build.projectId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.project?.html) {
        onEntriesChange((prev) => prev.map((e, i) => i === index && e.build
          ? { ...e, build: { ...e.build, title: data.project.title,
              html: data.project.html, qa: data.project.qa || e.build.qa,
              backend: data.project.backend || e.build.backend,
              versionsCount: data.project.versions_count || 0,
              orchestration: { ...e.build.orchestration,
                completeness: data.completeness || e.build.orchestration?.completeness },
              message: "Saved. Restore previous version undoes this edit." } }
          : e));
        setEditDraft((prev) => { const n = { ...prev }; delete n[index]; return n; });
        setEditMsg((prev) => ({ ...prev, [index]: "Saved - preview updated." }));
      } else {
        setEditMsg((prev) => ({ ...prev, [index]:
          (typeof data?.detail === "string" && data.detail)
          || "Could not save that edit." }));
      }
    } catch {
      setEditMsg((prev) => ({ ...prev, [index]: "Could not save - try again." }));
    }
    setEditBusy(null);
  };

  // Phase 09 feedback: rating/category/consent only - the server
  // drops anything else; no prompt or code is sent.
  const sendFeedback = async (index: number, rating: "up" | "down") => {
    try {
      const res = await apiFetch("/api/build/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rating,
          category: feedbackCategory[index] || "other",
          consent_improvement: !!feedbackConsent[index] }),
      });
      setFeedbackMsg((prev) => ({ ...prev, [index]: res.ok
        ? "Thanks - feedback recorded (rating only, no code sent)."
        : "Could not record feedback - try again." }));
    } catch {
      setFeedbackMsg((prev) => ({ ...prev, [index]:
        "Could not record feedback - try again." }));
    }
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
    const blob = new Blob([projectZip(build.title, build.html, build.backend) as BlobPart],
      { type: "application/zip" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${projectSlug(build.title)}.zip`;
    a.click();
    URL.revokeObjectURL(url);
  };


  const downloadQaReport = (build: BuildProjectState) => {
    if (!build.qa) return;
    const blob = new Blob([JSON.stringify(
      { title: build.title, qa: build.qa }, null, 2)],
      { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${projectSlug(build.title)}-test-report.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const send = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    if (recording) finishRecording("cancel");
    if (fixAttached) {
      sendFix(trimmed);
      return;
    }
    if (mode === "build") {
      const ctx = attachmentContext();
      const display = trimmed + attachmentSuffix();
      const images = imagePayloads(attachments);
      const displayImages = sentImages(attachments);
      setAttachments([]);
      sendBuild(trimmed + ctx, display, images, displayImages);
      return;
    }
    const entryMode = mode;
    const askDisplay = trimmed + attachmentSuffix();
    const askImages = imagePayloads(attachments);
    const askDisplayImages = sentImages(attachments);
    const askContext = attachmentContext();
    const intelligence = askMode;
    // One id per question: double taps / refresh resends / the 409
    // busy retry can never charge credits twice (server ledger).
    const requestId = newAskRequestId();
    const contextPrefix = askContextPrefix(entries);
    setAttachments([]);
    stickToBottomRef.current = true;
    setLoading(true);
    setTask("");
    setToolsOpen(false);
    const controller = new AbortController();
    askAbortRef.current = controller;
    const runOnce = () =>
      apiFetch("/api/agent/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({
          task: contextPrefix + trimmed + askContext,
          mode: entryMode,
          intelligence_mode: intelligence,
          client_request_id: requestId,
          approve_mutations: false,
          images: askImages.length ? askImages : undefined,
        }),
      });
    runOnce()
      .then(async (res) => {
        if (res.status === 409) {
          // Retry once only when another run held the lock (that
          // attempt was refunded server-side, same request id).
          const peek = await res.clone().json().catch(() => null);
          const detail = serverErrorMessage(peek, 409);
          if (/already running/i.test(detail)) {
            await new Promise((r) => setTimeout(r, 4000));
            if (!controller.signal.aborted) return runOnce();
          }
        }
        return res;
      })
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const detail = serverErrorMessage(data, res.status);
          append({ task: askDisplay, mode: entryMode, images: askDisplayImages.length ? askDisplayImages : undefined, error: developerMode ? detail : friendlyError(detail) });
          return;
        }
        append({ task: askDisplay, mode: entryMode, images: askDisplayImages.length ? askDisplayImages : undefined, result: data });
      })
      .catch((err) => {
        append({
          task: askDisplay,
          mode: entryMode,
          images: askDisplayImages.length ? askDisplayImages : undefined,
          error: err?.name === "AbortError"
            ? "Cancelled. Kodra stopped waiting for this answer - ask again when ready."
            : "Kodra couldn't complete that. Please try again.",
        });
      })
      .finally(() => {
        if (askAbortRef.current === controller) askAbortRef.current = null;
        setLoading(false);
      });
  };

  // Voice note send: bubble first, audio to backend for
  // transcription; Ask answers it, Build builds from it.
  const sendVoiceNote = (payload: VoiceNotePayload, bubble: VoiceBubble) => {
    if (busy) return;
    if (fixAttached) {
      setVoiceError("Voice notes work in Ask and Build. Remove the repo attachment, or type the fix task.");
      setVoiceRetryable(false);
      return;
    }
    const typed = task.trim();
    if (mode === "build") {
      const images = imagePayloads(attachments);
      const displayImages = sentImages(attachments);
      setAttachments([]);
      sendBuild(typed || "Voice message", typed || "Voice message",
                images, displayImages, payload, bubble);
      return;
    }
    const askImages = imagePayloads(attachments);
    const askDisplayImages = sentImages(attachments);
    const requestId = newAskRequestId();
    const controller = new AbortController();
    askAbortRef.current = controller;
    setAttachments([]);
    stickToBottomRef.current = true;
    setLoading(true);
    setTask("");
    setToolsOpen(false);
    const runOnce = () => apiFetch("/api/agent/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        task: typed || "Voice message",
        mode: "ask",
        intelligence_mode: askMode,
        client_request_id: requestId,
        approve_mutations: false,
        images: askImages.length ? askImages : undefined,
        audio: payload,
      }),
    });
    runOnce()
      .then(async (res) => {
        if (res.status === 409) {
          const peek = await res.clone().json().catch(() => null);
          if (/already running/i.test(serverErrorMessage(peek, 409))) {
            await new Promise((r) => setTimeout(r, 4000));
            if (!controller.signal.aborted) return runOnce();
          }
        }
        return res;
      })
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const detail = serverErrorMessage(data, res.status);
          append({ task: typed || "Voice message", mode: "ask",
                   images: askDisplayImages.length ? askDisplayImages : undefined,
                   voice: bubble,
                   error: developerMode ? detail : friendlyError(detail) });
          return;
        }
        append({ task: typed || "Voice message", mode: "ask",
                 images: askDisplayImages.length ? askDisplayImages : undefined,
                 voice: data?.transcript
                   ? { ...bubble, transcript: data.transcript } : bubble,
                 result: data });
      })
      .catch((err) => append({
        task: typed || "Voice message", mode: "ask", voice: bubble,
        error: err?.name === "AbortError"
          ? "Cancelled. Kodra stopped waiting for this answer."
          : "Kodra couldn't hear that voice message. Please try again.",
      }))
      .finally(() => {
        if (askAbortRef.current === controller) askAbortRef.current = null;
        setLoading(false);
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
              <h2 className="text-3xl font-semibold tracking-tight text-white sm:text-4xl">
                {mode === "build" && !fixAttached
                  ? "What do you want to build?"
                  : fixAttached ? "Hello! How can Kodra help?"
                  : "How can Kodra help?"}
              </h2>
              <p className="mt-2 max-w-md text-sm text-slate-400">
                {fixAttached
                  ? `Describe what to fix${fixRepo.trim() ? ` in ${fixRepo.trim()}` : ""} and Kodra will do it right here in this chat.`
                  : mode === "build"
                    ? "Turn your ideas into real websites and applications."
                    : "Ask, learn, solve problems and explore ideas."}
              </p>
              {mode === "build" && !fixAttached ? (
                <div className="mt-6 w-full text-left">
                  <div className="flex flex-wrap justify-center gap-2">
                    <button onClick={() => { setTask("Build a website for "); textareaRef.current?.focus(); }}
                      className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-[13px] text-slate-200 hover:border-cyan-500/40">Build a website</button>
                    <button onClick={() => { setTask("Create an app that "); textareaRef.current?.focus(); }}
                      className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-[13px] text-slate-200 hover:border-cyan-500/40">Create an app</button>
                    <button onClick={() => importRef.current?.click()}
                      className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-[13px] text-slate-200 hover:border-cyan-500/40">Import project</button>
                    <button onClick={() => setShowTemplates((v) => !v)} aria-expanded={showTemplates}
                      className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-[13px] text-slate-200 hover:border-cyan-500/40">
                      {showTemplates ? "Hide templates" : "Explore templates"}</button>
                  </div>
                  <input ref={importRef} type="file" accept=".html,text/html" className="hidden"
                    aria-label="Import project HTML file"
                    onChange={(e) => { const f = e.target.files?.[0]; if (f) void importProjectFile(f); e.target.value = ""; }} />
                  <p className="mt-3 text-center text-xs text-slate-500">
                    Describe anything below - no template needed. Kodra works out the pages, design and backend.
                  </p>
                  {showTemplates && (<>
                  <p className="mb-3 mt-6 text-center text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Template Library (optional) · Design settings
                  </p>
                  <div className="mb-3 flex flex-wrap items-center justify-center gap-2">
                    {(["All", "Websites", "Applications"] as const).map((c) => (
                      <button key={c} onClick={() => setTemplateCategory(c)}
                        className={`rounded-full px-3 py-1 text-xs ${templateCategory === c ? "bg-cyan-500 text-white" : "bg-white/10 text-slate-300"}`}>{c}</button>
                    ))}
                    <input value={templateQuery} onChange={(e) => setTemplateQuery(e.target.value)}
                      placeholder="Search templates…" aria-label="Search templates"
                      className="w-40 rounded-full border border-white/10 bg-white/5 px-3 py-1 text-xs text-white placeholder:text-slate-500" />
                  </div>
                  <div className="mb-3 flex flex-wrap items-center justify-center gap-1.5" aria-label="Design style">
                    {BUILD_STYLES.map((st) => (
                      <button key={st.id} onClick={() => setBuildStyle(st.id)}
                        className={`rounded-full px-2.5 py-1 text-[11px] ${buildStyle === st.id ? "bg-violet-500 text-white" : "bg-white/5 text-slate-400 hover:bg-white/10"}`}>{st.label}</button>
                    ))}
                  </div>
                  {developerMode && (
                    <div className="mb-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-left text-[11px] text-amber-200">
                      <b>Template Control Centre (admin)</b> — {BUILD_TEMPLATES.length} templates
                      ({BUILD_TEMPLATES.filter((t) => t.category === "Websites").length} websites,{" "}
                      {BUILD_TEMPLATES.filter((t) => t.category === "Applications").length} applications).
                      Master templates with manifests + validation: business-website, school-management, ecommerce-store. Design styles: {BUILD_STYLES.length - 1} token styles. Knowledge base: 58 verified entries, 13 industry packs, hybrid TF-IDF+keyword retrieval (no vector embeddings), error solutions, project memory, 12-agent orchestrator + blueprint completeness + persistent jobs/versions, Phase 06 backend engine (Express API + Postgres/RLS schema in ZIP for management/ecommerce/SaaS, none for static), Phase 07 QA engine (static checks, quality score + release gate + test report; no browser automation), Phase 08 preview/export/deploy (device viewport simulation, code + visual editor with version snapshot, duplicate/rename/archive, .html import, deploy configs in ZIP - Kodra publish link is the only live deployment; Render/Vercel/Netlify/Docker are config exports, no fake cloud), Phase 09 intelligence (model/prompt registry, engine benchmark baseline vs optimized, cleaned JSONL dataset admin download, hallucination guard in QA, anonymized feedback; no paid training started), Phase 10 release readiness (security headers, GET /api/health/readiness presence-only + blockers, RELEASE_READINESS.md, SEO robots/sitemap, /support FAQ; status PRIVATE BETA READY, not production), learning + job stats in catalog API: GET /api/build/templates/catalog (admin key).
                      <span className="mt-1 block text-amber-200/70">{BUILD_TEMPLATES.map((t) => t.id).join(" · ")}</span>
                    </div>
                  )}
                  <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                    {BUILD_TEMPLATES.filter((t) =>
                      (templateCategory === "All" || t.category === templateCategory) &&
                      (t.title + " " + t.description + " " + t.features.join(" ")).toLowerCase().includes(templateQuery.toLowerCase())
                    ).map((t) => {
                      const Icon = TEMPLATE_ICONS[t.icon] || Rocket;
                      return (
                        <button key={t.id} onClick={() => send(t.prompt)}
                          className="overflow-hidden rounded-2xl border border-white/10 bg-white/5 text-left transition hover:border-cyan-500/50 hover:bg-white/10">
                          <span className={`flex h-20 items-center justify-center bg-gradient-to-br ${t.gradient}`}>
                            <Icon className="h-9 w-9 text-white drop-shadow" />
                          </span>
                          <span className="block p-3">
                            <span className="block text-sm font-semibold text-white">{t.title}</span>
                            <span className="mt-0.5 block text-xs text-slate-400">{t.description}</span>
                            <span className="mt-2 flex flex-wrap gap-1">
                              {t.features.map((f) => (
                                <span key={f} className="rounded-full bg-white/10 px-2 py-0.5 text-[10px] text-slate-300">{f}</span>
                              ))}
                            </span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                  </>)}
                </div>
              ) : (
              <div className="mt-7 flex flex-wrap justify-center gap-2">
                {fixAttached ? FIX_EXAMPLES.map((ex) => (
                  <button
                    key={ex}
                    onClick={() => {
                      setTask(ex);
                      textareaRef.current?.focus();
                    }}
                    className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-[13px] text-slate-300 transition-colors hover:border-cyan-500/40 hover:text-cyan-300"
                  >
                    {ex}
                  </button>
                )) : ASK_SUGGESTIONS.map((sug) => (
                  <button
                    key={sug.label}
                    onClick={() => {
                      setTask(sug.starter);
                      textareaRef.current?.focus();
                    }}
                    className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-[13px] text-slate-300 transition-colors hover:border-cyan-500/40 hover:text-cyan-300"
                  >
                    {sug.label}
                  </button>
                ))}
              </div>
              )}
            </div>
          ) : (
            <div className="space-y-7 py-8">
              {entries.map((entry, i) => (
                <div key={i} ref={(el) => { if (el) entryRefs.current.set(i, el); }} className="scroll-mt-4 space-y-5">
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
                    {/* Attached image FIRST, large above the prompt
                        text - like Muse - then the text bubble. */}
                    {entry.voice && (
                      <div className="max-w-[85%] rounded-3xl bg-[#2f2f2f] px-3.5 py-2.5 text-white sm:max-w-[75%]">
                        <div className="flex items-center gap-2.5">
                          <button disabled={!entry.voice.dataUrl}
                            onClick={() => togglePlayVoice(i, entry.voice!.dataUrl)}
                            aria-label={playingVoice === i ? "Pause voice message" : "Play voice message"}
                            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-cyan-500 text-white hover:bg-cyan-400">
                            {playingVoice === i
                              ? <Pause className="h-4 w-4" aria-hidden="true" />
                              : <Play className="h-4 w-4" aria-hidden="true" />}
                          </button>
                          <span className="flex h-6 items-center gap-[2px]" aria-hidden="true">
                            {waveformBars(entry.voice.durationSeconds + i).map((h, n) => (
                              <span key={n} style={{ height: `${h}px` }}
                                className={`w-[3px] rounded-full ${playingVoice === i ? "bg-cyan-300" : "bg-slate-400"}`} />
                            ))}
                          </span>
                          <span className="shrink-0 text-xs text-slate-300">
                            {formatDuration(entry.voice.durationSeconds)}
                          </span>
                        </div>
                        {entry.voice.transcript && (
                          <p className="mt-1.5 whitespace-pre-wrap break-words text-[13px] leading-relaxed text-slate-300">
                            {entry.voice.transcript}
                          </p>
                        )}
                      </div>
                    )}
                    {entry.images?.map((img, n) => (
                      <img key={n} src={img.dataUrl} alt={img.name}
                        className="max-h-[440px] w-auto max-w-[85%] rounded-3xl object-contain sm:max-w-lg" />
                    ))}
                    {!(entry.voice && entry.task === "Voice message") && (
                    <div className="max-w-[85%] rounded-3xl bg-[#2f2f2f] px-4 py-2.5 text-white sm:max-w-[75%]">
                      <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{entry.task}</p>
                    </div>
                    )}
                  </div>
                  {/* Kodra message: plain text, no bubble */}
                  <div className="flex gap-3">
                    <KodraLogo className="mt-0.5 h-7 w-7" />
                    <div className="min-w-0 flex-1 pt-0.5">
                      {entry.buildPlan ? (
                        <BuildPlanCard
                          plan={entry.buildPlan}
                          prompt={entry.task}
                          isUpdate={!!entry.buildIterating}
                          nowMs={nowMs}
                          onAllow={() => allowBuild(i)}
                          onEdit={(prompt) => editBuildPlan(i, prompt)}
                          onCancelPlan={() => cancelBuildPlan(i)}
                          onCancel={() => buildAbortRef.current?.abort()}
                        />
                      ) : entry.build ? (
                        <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#1c1c1c]">
                          <div className="relative flex items-center gap-2 border-b border-white/10 px-3 py-2">
                            {onBackToProjects && (
                              <button onClick={onBackToProjects} aria-label="Back to My Apps"
                                className="shrink-0 rounded-full p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
                                <ArrowLeft className="h-4 w-4" />
                              </button>)}
                            <span className="min-w-0 flex-1 truncate text-sm font-semibold text-white">{entry.build.title}</span>
                            <span className="hidden shrink-0 text-[11px] text-slate-500 sm:block">
                              {entry.build.saved ? "Saved" : "Not saved"}{entry.build.published ? " · Published" : ""}
                            </span>
                            {entry.build.projectId && (
                              <button onClick={() => setPublishDialog(i)}
                                className="inline-flex shrink-0 items-center gap-1 rounded-full bg-cyan-500 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-cyan-400">
                                <Globe className="h-3 w-3" /> {entry.build.published ? "Deployment" : "Publish"}
                              </button>)}
                            <button aria-label="Project menu"
                              onClick={() => setWorkspaceMenu(workspaceMenu === i ? null : i)}
                              className="shrink-0 rounded-full p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
                              <MoreVertical className="h-4 w-4" />
                            </button>
                            {workspaceMenu === i && (
                              <div className="absolute right-2 top-full z-30 mt-1 w-56 overflow-hidden rounded-xl border border-white/10 bg-[#242424] py-1.5 shadow-xl">
                                {([["terminal", "Build log"], ["tests", "Tests"]] as const).map(([tab, label]) => (
                                  <button key={tab}
                                    onClick={() => { setWorkspaceMenu(null);
                                      setWorkspaceTab((prev) => ({ ...prev, [i]: tab }));
                                      setCodeView((prev) => { const n = new Set(prev); n.delete(i); return n; }); }}
                                    className="flex w-full px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10">{label}</button>
                                ))}
                                {!!entry.build.versionsCount && entry.build.projectId && (
                                  <button onClick={() => { setWorkspaceMenu(null); void restorePrevious(i, entry.build!); }}
                                    className="flex w-full px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10">
                                    Version history - restore previous</button>)}
                                <button onClick={() => { setWorkspaceMenu(null);
                                    setVisualOpen((prev) => { const n = new Set(prev);
                                      if (n.has(i)) n.delete(i); else n.add(i); return n; }); }}
                                  className="flex w-full px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10">
                                  Visual editor</button>
                                <button onClick={() => { setWorkspaceMenu(null); downloadZip(entry.build!); }}
                                  className="flex w-full px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10">
                                  Export ZIP (VS Code)</button>
                                <button onClick={() => { setWorkspaceMenu(null); downloadHtml(entry.build!); }}
                                  className="flex w-full px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10">
                                  Export HTML</button>
                                {entry.build.published && entry.build.projectId && (
                                  <button onClick={() => { setWorkspaceMenu(null); void setPublished(i, entry.build!, false); }}
                                    className="flex w-full px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10">
                                    Unpublish</button>)}
                              </div>)}
                          </div>
                          <div className="flex gap-1 overflow-x-auto border-b border-white/10 px-3 pt-2" role="tablist" aria-label="Project workspace">
                            {(["chat", "preview", "code", "files"] as const).map((tab) => {
                              const active = (workspaceTab[i] || (codeView.has(i) ? "code" : "preview")) === tab;
                              return (
                                <button key={tab} role="tab" aria-selected={active}
                                  onClick={() => {
                                    if (tab === "chat") { textareaRef.current?.focus(); return; }
                                    setWorkspaceTab((prev) => ({ ...prev, [i]: tab }));
                                    setCodeView((prev) => { const n = new Set(prev);
                                      if (tab === "code") n.add(i); else n.delete(i); return n; });
                                  }}
                                  className={`shrink-0 rounded-t-lg px-3 py-1.5 text-xs capitalize ${active ? "bg-white/10 font-semibold text-white" : "text-slate-400 hover:text-white"}`}>
                                  {tab}
                                </button>
                              );
                            })}
                            <span className="ml-auto hidden shrink-0 py-1.5 text-[10px] text-slate-500 sm:block">Ask for changes in chat below</span>
                          </div>
                          {!codeView.has(i) && workspaceTab[i] !== "terminal" && workspaceTab[i] !== "tests" && workspaceTab[i] !== "files" && (
                            <div className="flex items-center gap-1 border-b border-white/10 px-3 py-1.5">
                              {([["Mobile", Smartphone, 390], ["Tablet", Tablet, 768], ["Desktop", Monitor, null]] as const).map(([label, Icon, w]) => (
                                <button key={label} title={label} aria-label={`${label} preview`}
                                  onClick={() => setDeviceWidth((prev) => ({ ...prev, [i]: w }))}
                                  className={`rounded-full p-2 ${deviceWidth[i] === w || (w === null && !deviceWidth[i])
                                    ? "bg-white/10 text-cyan-200" : "text-slate-400 hover:text-white"}`}>
                                  <Icon className="h-4 w-4" />
                                </button>))}
                              <select aria-label="Exact viewport width"
                                value={deviceWidth[i] ? String(deviceWidth[i]) : ""}
                                onChange={(e) => setDeviceWidth((prev) => ({ ...prev,
                                  [i]: e.target.value ? Number(e.target.value) : null }))}
                                className="rounded-full border border-white/10 bg-[#111] px-2 py-1 text-[11px] text-slate-300">
                                <option value="">Width</option>
                                {[320, 375, 390, 768, 1024, 1440].map((w) =>
                                  <option key={w} value={w}>{w}px</option>)}
                              </select>
                              <button title="Landscape" aria-label="Landscape preview"
                                onClick={() => setLandscape((prev) => ({ ...prev, [i]: !prev[i] }))}
                                className={`rounded-full px-2 py-1 text-[11px] ${landscape[i] ? "bg-white/10 text-cyan-200" : "text-slate-400 hover:text-white"}`}>
                                Landscape</button>
                              <span className="ml-auto flex items-center gap-1">
                                <button title="Refresh preview" aria-label="Refresh preview"
                                  onClick={() => setPreviewNonce((prev) => ({ ...prev, [i]: (prev[i] || 0) + 1 }))}
                                  className="rounded-full p-2 text-slate-400 hover:bg-white/10 hover:text-white">
                                  <RefreshCw className="h-4 w-4" /></button>
                                <button title="Fullscreen preview" aria-label="Fullscreen preview"
                                  onClick={() => previewRefs.current.get(i)?.requestFullscreen?.().catch(() => {})}
                                  className="rounded-full p-2 text-slate-400 hover:bg-white/10 hover:text-white">
                                  <Maximize2 className="h-4 w-4" /></button>
                              </span>
                            </div>
                          )}
                          {entry.build.projectId && visualOpen.has(i) && !codeView.has(i) && workspaceTab[i] !== "terminal" && workspaceTab[i] !== "tests" && workspaceTab[i] !== "files" && (
                            <div className="flex flex-wrap items-center gap-1.5 border-b border-white/10 px-3.5 py-2">
                              <span className="text-[11px] text-slate-400">Visual editor:</span>
                              <input value={visualTitle[i] ?? entry.build.title}
                                onChange={(e) => setVisualTitle((prev) => ({ ...prev, [i]: e.target.value }))}
                                aria-label="Site title"
                                className="min-w-0 flex-1 rounded-lg border border-white/10 bg-white/5 px-2 py-1 text-xs text-white" />
                              <input type="color" value={visualColor[i] || "#06b6d4"}
                                onChange={(e) => setVisualColor((prev) => ({ ...prev, [i]: e.target.value }))}
                                aria-label="Brand color"
                                className="h-7 w-9 cursor-pointer rounded border border-white/10 bg-transparent" />
                              <button disabled={editBusy === i}
                                onClick={() => saveEdit(i, entry.build!, {
                                  title: visualTitle[i] ?? entry.build!.title,
                                  brand_color: visualColor[i] || "#06b6d4" })}
                                className="rounded-full bg-cyan-500 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-cyan-400 disabled:opacity-60">
                                {editBusy === i ? "Saving..." : "Apply"}
                              </button>
                            </div>
                          )}
                          {publishDialog === i && entry.build.projectId && (
                            <PublishDialog
                              project={{ id: entry.build.projectId, title: entry.build.title,
                                published: entry.build.published,
                                public_path: entry.build.publicPath }}
                              onClose={() => setPublishDialog(null)}
                              onChanged={(project) => onEntriesChange((prev) => prev.map((e, j) =>
                                j === i && e.build ? { ...e, build: { ...e.build,
                                  title: project.title || e.build.title,
                                  html: project.html || e.build.html,
                                  published: !!project.published,
                                  publicPath: project.public_path || null } } : e))}
                            />)}
                          {editMsg[i] && (
                            <p className="border-b border-white/10 px-3.5 py-2 text-xs text-amber-200">{editMsg[i]}</p>
                          )}
                          {buildLooksIncomplete(entry.build.html) && (
                            <div className="flex flex-wrap items-center gap-2 border-b border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5">
                              <ShieldAlert className="h-4 w-4 shrink-0 text-amber-300" />
                              <span className="min-w-0 flex-1 text-xs text-amber-200">
                                This build looks incomplete - the page body is empty.
                              </span>
                              {entry.build.projectId ? (
                                <button onClick={() => setPublishDialog(i)}
                                  className="rounded-full bg-amber-500 px-3 py-1 text-[11px] font-semibold text-black hover:bg-amber-400">
                                  Repair &amp; Validate
                                </button>) : (
                                <button onClick={() => rebuildBuild(i)}
                                  className="rounded-full bg-amber-500 px-3 py-1 text-[11px] font-semibold text-black hover:bg-amber-400">
                                  Rebuild
                                </button>)}
                            </div>
                          )}
                          {workspaceTab[i] === "terminal" ? (
                            <div className="p-3.5">
                              <p className="text-xs font-semibold text-white">Build log</p>
                              <p className="mt-0.5 text-[11px] text-slate-500">Real job events recorded by the server - not a shell terminal; generated code never runs on Kodra's server.</p>
                              <pre className="mt-2 max-h-[320px] overflow-auto whitespace-pre-wrap rounded-lg bg-black/60 p-3 font-mono text-[11px] leading-relaxed text-emerald-200">{[
                                ...(entry.build.orchestration?.job?.events || []).map((ev) =>
                                  `${new Date(ev.at * 1000).toLocaleTimeString()} ${ev.type}: ${ev.detail}`),
                                entry.build.orchestration?.attempts
                                  ? `generation attempts: ${entry.build.orchestration.attempts}` : "",
                                entry.build.orchestration?.completeness
                                  ? `completeness: ${entry.build.orchestration.completeness.status} (${entry.build.orchestration.completeness.score}%)` : "",
                                entry.build.qa
                                  ? `quality: ${entry.build.qa.score}/100, ${entry.build.qa.passed} passed, ${entry.build.qa.failed} failed, ${entry.build.qa.skipped} skipped` : "",
                              ].filter(Boolean).join("\n") || "No job events recorded for this project (opened from history or anonymous preview)."}</pre>
                            </div>
                          ) : workspaceTab[i] === "tests" ? (
                            <div className="p-3.5 text-xs text-slate-300">
                              <p className="font-semibold text-white">Tests (static QA - no browser automation)</p>
                              {entry.build.qa ? (<>
                                <p className="mt-1">Score {entry.build.qa.score}/100
                                  {entry.build.qa.score_cap ? ` (capped at ${entry.build.qa.score_cap} by failed checks)` : ""}
                                  {" · "}{entry.build.qa.passed} passed · {entry.build.qa.failed} failed · {entry.build.qa.skipped} skipped (never counted as passed)</p>
                                <p className="mt-1 text-[11px] text-slate-500">{Object.entries(entry.build.qa.categories)
                                  .map(([cat, c]) => `${cat} ${c.passed}✓${c.failed ? ` ${c.failed}✗` : ""}${c.skipped ? ` ${c.skipped} skipped` : ""}`)
                                  .join(" · ")}</p>
                                {!!entry.build.qa.failures?.length && (
                                  <ul className="mt-2 space-y-1.5">
                                    {entry.build.qa.failures.map((f, j) => (
                                      <li key={j} className="rounded-lg bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
                                        <b>{f.category} · {f.severity}</b> - {f.detail}
                                        {f.repair_plan ? <span className="block text-amber-200/70">Repair: {f.repair_plan}</span> : null}
                                      </li>))}
                                  </ul>)}
                                <button onClick={() => downloadQaReport(entry.build!)}
                                  className="mt-3 inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                                  <Download className="h-3 w-3" /> Test report JSON
                                </button>
                              </>) : <p className="mt-1 text-slate-500">No QA report for this project yet - rebuild to run tests.</p>}
                            </div>
                          ) : workspaceTab[i] === "files" ? (
                            <div className="p-3.5">
                              <p className="text-xs font-semibold text-white">Project files (in Download ZIP)</p>
                              <ul className="mt-2 space-y-1 font-mono text-[11px] text-slate-300">
                                {["index.html", "styles.css", "app.js", "README.md",
                                  ...(entry.build.backend?.needed && entry.build.backend.files
                                    ? Object.keys(entry.build.backend.files) : []),
                                  "render.yaml", "vercel.json", "netlify.toml", "DEPLOY.md",
                                ].map((name) => <li key={name} className="rounded bg-white/5 px-2 py-1">{name}</li>)}
                              </ul>
                              <button onClick={() => downloadZip(entry.build!)}
                                className="mt-3 inline-flex items-center gap-1 rounded-full bg-cyan-500 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-cyan-400">
                                <FileArchive className="h-3 w-3" /> Download ZIP
                              </button>
                            </div>
                          ) : codeView.has(i) ? (() => {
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
                                <pre className="max-h-[320px] overflow-auto whitespace-pre-wrap break-all p-3.5 font-mono text-[11px] leading-relaxed text-slate-300">
                                  {tabs.find(([n]) => n === active)?.[1]}
                                </pre>
                                {entry.build.projectId ? (
                                  <div className="border-t border-white/10 p-3">
                                    <label className="text-[11px] font-medium text-slate-300">
                                      Edit full HTML (previous version is saved first)
                                    </label>
                                    <textarea
                                      value={editDraft[i] ?? entry.build.html}
                                      onChange={(e) => setEditDraft((prev) => ({ ...prev, [i]: e.target.value }))}
                                      spellCheck={false}
                                      className="mt-1.5 h-48 w-full rounded-lg border border-white/10 bg-[#111] p-2.5 font-mono text-[11px] leading-relaxed text-slate-200" />
                                    <div className="mt-2 flex items-center gap-2">
                                      <button disabled={editBusy === i}
                                        onClick={() => saveEdit(i, entry.build!, { html: editDraft[i] ?? entry.build!.html })}
                                        className="rounded-full bg-cyan-500 px-3 py-1 text-[11px] font-semibold text-white hover:bg-cyan-400 disabled:opacity-60">
                                        {editBusy === i ? "Saving..." : "Save HTML"}
                                      </button>
                                      {editMsg[i] && <span className="text-[11px] text-amber-200">{editMsg[i]}</span>}
                                    </div>
                                  </div>
                                ) : (
                                  <p className="border-t border-white/10 px-3.5 py-2 text-[11px] text-slate-500">
                                    Log in and save this project to edit its code here.
                                  </p>
                                )}
                              </div>
                            );
                          })() : (
                            <div ref={(el) => { if (el) previewRefs.current.set(i, el); }}
                              className="flex justify-center bg-[#111]">
                              <iframe key={previewNonce[i] || 0} title={entry.build.title} sandbox="allow-scripts"
                                srcDoc={entry.build.html || "<body style=\"font-family:sans-serif;padding:2rem;color:#555\">Empty project - describe what you want to build in chat below.</body>"}
                                style={deviceWidth[i] ? {
                                  width: landscape[i]
                                    ? Math.min(760, Math.round(deviceWidth[i]! * 1.7))
                                    : deviceWidth[i]!,
                                  height: landscape[i] ? 320 : 480,
                                  maxWidth: "100%",
                                } : { width: "100%", height: 480 }}
                                className="bg-white" />
                            </div>
                          )}
                          <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5">
                            <p className="min-w-0 flex-1 text-xs text-slate-400">
                              {entry.build.saved ? "Saved to your projects. " : ""}
                              {entry.build.orchestration?.completeness
                                ? `Completeness: ${entry.build.orchestration.completeness.status} (${entry.build.orchestration.completeness.score}% of blueprint pages)${entry.build.orchestration.completeness.missing?.length ? ` · missing: ${entry.build.orchestration.completeness.missing.join(", ")}` : ""}. `
                                : ""}
                              {entry.build.message || "Ask for changes in the next message."}
                            </p>
                            {!!entry.build.versionsCount && entry.build.projectId && (
                              <button onClick={() => restorePrevious(i, entry.build!)}
                                className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                                <RotateCcw className="h-3 w-3" /> Restore previous version
                              </button>
                            )}
                          </div>
                          {entry.build.html?.trim() && entry.build.qa && (
                            <div className="border-t border-white/10 px-3.5 py-2.5 text-xs text-slate-300">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-semibold text-white">
                                  Quality report: {entry.build.qa.score}/100
                                </span>
                                <span className={entry.build.qa.ready_for_review
                                  ? "text-emerald-300" : "text-amber-300"}>
                                  {entry.build.qa.ready_for_review
                                    ? "Ready for review"
                                    : "Not ready - blockers below"}
                                </span>
                                <span className="text-slate-400">
                                  {entry.build.qa.passed} passed · {entry.build.qa.failed} failed · {entry.build.qa.skipped} skipped
                                </span>
                                <button onClick={() => downloadQaReport(entry.build!)}
                                  className="ml-auto inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white">
                                  <Download className="h-3 w-3" /> Test report
                                </button>
                              </div>
                              <p className="mt-1 text-[11px] text-slate-500">
                                {Object.entries(entry.build.qa.categories)
                                  .map(([cat, c]) => `${cat} ${c.passed}✓${c.failed ? ` ${c.failed}✗` : ""}${c.skipped ? ` ${c.skipped} skipped` : ""}`)
                                  .join(" · ")}
                              </p>
                              {!!entry.build.qa.blockers?.length && (
                                <ul className="mt-1 list-disc pl-4 text-[11px] text-amber-200">
                                  {entry.build.qa.blockers.slice(0, 5).map((b, j) => (
                                    <li key={j}>{b}</li>
                                  ))}
                                </ul>
                              )}
                            </div>
                          )}
                          <div className="flex flex-wrap items-center gap-2 border-t border-white/10 px-3.5 py-2.5 text-[11px] text-slate-400">
                            <span>Was this build good?</span>
                            <button onClick={() => sendFeedback(i, "up")}
                              aria-label="Good build"
                              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-slate-300 hover:text-white">
                              <ThumbsUp className="h-3 w-3" /> Yes
                            </button>
                            <button onClick={() => sendFeedback(i, "down")}
                              aria-label="Build needs work"
                              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-slate-300 hover:text-white">
                              <ThumbsDown className="h-3 w-3" /> Needs work
                            </button>
                            <select value={feedbackCategory[i] || "other"}
                              onChange={(e) => setFeedbackCategory((prev) => ({ ...prev, [i]: e.target.value }))}
                              aria-label="Feedback category"
                              className="rounded-full border border-white/10 bg-[#111] px-2 py-1 text-slate-300">
                              <option value="other">Other</option>
                              <option value="missing-feature">Missing feature</option>
                              <option value="broken-functionality">Broken functionality</option>
                              <option value="design">Design</option>
                              <option value="code-quality">Code quality</option>
                              <option value="error">Error</option>
                              <option value="speed">Speed</option>
                            </select>
                            <label className="inline-flex items-center gap-1">
                              <input type="checkbox"
                                checked={!!feedbackConsent[i]}
                                onChange={(e) => setFeedbackConsent((prev) => ({ ...prev, [i]: e.target.checked }))} />
                              Use my rating to improve Kodra
                            </label>
                            {feedbackMsg[i] && <span className="text-emerald-300">{feedbackMsg[i]}</span>}
                          </div>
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
                        <div>
                          <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed text-red-300">
                            {developerMode ? entry.error : friendlyError(entry.error)}
                          </p>
                          {entry.mode === "build" && (
                            <button onClick={() => retryBuild(i)}
                              className="mt-2.5 inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-cyan-400">
                              <RotateCcw className="h-3.5 w-3.5" /> {buildModePref === "auto" ? "Retry build" : "Review plan"}
                            </button>
                          )}
                        </div>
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

              {loading && !buildingActive && (
                <div className="flex gap-3">
                  <KodraLogo className="mt-0.5 h-7 w-7" />
                  <div className="flex items-center gap-2 pt-2">
                    <span className="text-xs text-slate-400">
                      {mode === "ask" && askMode === "deep"
                        ? "Deep thinking - analyzing, then verifying…"
                        : "Thinking…"}
                    </span>
                    {[0, 1, 2].map((d) => (
                      <span
                        key={d}
                        className="h-2 w-2 animate-bounce rounded-full bg-slate-400"
                        style={{ animationDelay: `${d * 0.15}s` }}
                      />
                    ))}
                    <button
                      type="button"
                      onClick={() => askAbortRef.current?.abort()}
                      className="ml-1 rounded-full border border-white/15 px-3 py-1 text-xs text-slate-300 hover:text-white"
                    >
                      Cancel
                    </button>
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
          {voiceError && !recording && (
            <div role="alert" className="mb-2 rounded-2xl border border-amber-800/60 bg-amber-950/50 px-3.5 py-2.5 text-xs text-amber-200">
              <p>{voiceError}</p>
              {voiceRetryable && (
                <button
                  onClick={toggleVoice}
                  disabled={micRequesting}
                  className="mt-2 rounded-full bg-amber-200 px-3 py-1.5 text-xs font-semibold text-amber-950 transition-opacity hover:opacity-85 disabled:opacity-50"
                >
                  Try mic again
                </button>
              )}
            </div>
          )}
          {micRequesting && (
            <p role="status" className="mb-2 flex items-center gap-2 rounded-2xl border border-cyan-800/60 bg-cyan-950/50 px-3.5 py-2.5 text-xs text-cyan-200">
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
              Allow microphone access when your browser asks, then record your voice message.
            </p>
          )}

          <input ref={cameraRef} type="file" accept={IMAGE_ACCEPT} capture="environment" className="hidden"
            aria-label="Take a photo" onChange={(e) => { void addAttachmentFiles(e.target.files); e.target.value = ""; }} />
          <input ref={photoRef} type="file" accept={IMAGE_ACCEPT} multiple className="hidden"
            aria-label="Photo gallery" onChange={(e) => { void addAttachmentFiles(e.target.files); e.target.value = ""; }} />
          <input ref={filesRef} type="file" multiple className="hidden"
            aria-label="Upload files"
            accept={`.txt,.md,.json,.csv,.html,.css,.js,.ts,.tsx,.jsx,.py,.sql,.yml,.yaml,.toml,.xml,text/*,${IMAGE_ACCEPT}`}
            onChange={(e) => { void addAttachmentFiles(e.target.files); e.target.value = ""; }} />
          <input ref={zipRef} type="file" accept={`.zip,application/zip,${IMAGE_ACCEPT}`} className="hidden"
            aria-label="Upload ZIP project" onChange={(e) => { void addAttachmentFiles(e.target.files); e.target.value = ""; }} />
          {attachments.length > 0 && (
            <div className="mb-2 flex flex-wrap items-end gap-2">
              {attachments.map((a) => a.kind === "image" && a.previewUrl ? (
                <span key={a.id} className="relative block">
                  <img src={a.previewUrl} alt={a.name}
                    className="h-36 w-36 rounded-3xl object-cover sm:h-40 sm:w-40" />
                  <button aria-label={`Remove ${a.name}`}
                    onClick={() => setAttachments((prev) => prev.filter((x) => x.id !== a.id))}
                    className="absolute right-1.5 top-1.5 rounded-full bg-black/70 p-1 text-white hover:bg-black"><X className="h-3.5 w-3.5" /></button>
                  <span className="mt-1 block max-w-36 truncate text-[11px] text-cyan-300 sm:max-w-40">{a.note}</span>
                </span>
              ) : (
                <span key={a.id} className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-500/10 py-1 pl-1.5 pr-2 text-[11px] text-cyan-200">
                  <FileText className="h-3.5 w-3.5 shrink-0" />
                  <span className="max-w-[180px] truncate">{a.name}</span>
                  <span className="hidden text-cyan-400/70 sm:inline">{a.note}</span>
                  <button aria-label={`Remove ${a.name}`}
                    onClick={() => setAttachments((prev) => prev.filter((x) => x.id !== a.id))}
                    className="shrink-0 text-cyan-300 hover:text-white"><X className="h-3.5 w-3.5" /></button>
                </span>
              ))}
            </div>
          )}
          <div className="relative">
            {toolsOpen && (
              <>
                <button
                  aria-label="Close attach menu"
                  className="fixed inset-0 z-10 cursor-default"
                  onClick={() => setToolsOpen(false)}
                />
                <div className="absolute bottom-full left-0 z-20 mb-2 w-72 max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-white/10 bg-[#2a2a2a] shadow-2xl">
                  <p className="px-4 pb-1 pt-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Attach
                  </p>
                  <ul className="pb-1">
                    {[
                      { label: "Camera", hint: "Take a photo (Kodra reads it)", icon: Camera,
                        onClick: () => cameraRef.current?.click() },
                      { label: "Photo gallery", hint: "Screenshot or design reference - Kodra reads it (max 3)", icon: ImageIcon,
                        onClick: () => photoRef.current?.click() },
                      { label: "Upload files", hint: "Documents, code, CSV, JSON, images (all read)", icon: FileText,
                        onClick: () => filesRef.current?.click() },
                      { label: "Upload ZIP project", hint: "Lists files inside (not extracted)", icon: FileArchive,
                        onClick: () => zipRef.current?.click() },
                    ].map((item) => (
                      <li key={item.label}>
                        <button onClick={item.onClick}
                          className="flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-white/5">
                          <item.icon className="h-[18px] w-[18px] shrink-0 text-cyan-400" />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-sm text-white">{item.label}</span>
                            <span className="block truncate text-[11px] text-slate-500">{item.hint}</span>
                          </span>
                        </button>
                      </li>
                    ))}
                    <li className="px-4 py-2">
                      <label className="flex items-center gap-2 text-[11px] text-slate-500">
                        <Link2 className="h-4 w-4 shrink-0 text-cyan-400" /> Website reference
                      </label>
                      <span className="mt-1.5 flex gap-1.5">
                        <input value={websiteRef} onChange={(e) => setWebsiteRef(e.target.value)}
                          placeholder="https://example-site.com" aria-label="Website reference URL"
                          className="min-w-0 flex-1 rounded-lg border border-white/10 bg-white/5 px-2 py-1.5 text-xs text-white placeholder:text-slate-500" />
                        <button onClick={addWebsiteReference}
                          className="shrink-0 rounded-lg bg-cyan-500 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-cyan-400">Add</button>
                      </span>
                    </li>
                  </ul>
                  <ul className="pb-2">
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
                          <span className="block truncate text-sm text-white">Import GitHub repository</span>
                          <span className="block truncate text-[11px] text-slate-500">
                            Attach a repo, describe the fix, get a PR
                          </span>
                        </span>
                        {fixAttached && <Check className="h-4 w-4 shrink-0 text-cyan-400" />}
                      </button>
                    </li>
                  </ul>
                </div>
              </>
            )}

            {recording ? (
            <div role="status" aria-label="Recording voice message"
              className="flex items-center gap-2 rounded-[28px] border border-red-500/40 bg-[#2f2f2f] p-2 shadow-lg">
              <button onClick={() => finishRecording("cancel")}
                aria-label="Cancel recording" title="Cancel recording"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-red-300 hover:bg-white/10 hover:text-red-200">
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
              <span className="h-3 w-3 shrink-0 animate-pulse rounded-full bg-red-500" aria-hidden="true" />
              <span className="shrink-0 text-sm font-medium tabular-nums text-white">
                {formatDuration(recordSeconds)}
              </span>
              <span className="flex h-6 min-w-0 flex-1 items-center gap-[2px] overflow-hidden" aria-hidden="true">
                {waveformBars(Math.floor(recordSeconds) + 3, 36).map((h, n) => (
                  <span key={n} style={{ height: `${h}px` }}
                    className="w-[3px] shrink-0 animate-pulse rounded-full bg-red-400/80" />
                ))}
              </span>
              <span className="hidden shrink-0 text-[11px] text-slate-400 sm:block">
                Recording… max 2:00
              </span>
              <button onClick={() => finishRecording("send")}
                aria-label="Send voice message" title="Send voice message"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white text-black transition-opacity hover:opacity-85">
                <ArrowUp className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            ) : (
            <div className="flex flex-col rounded-[28px] border border-white/10 bg-[#2f2f2f] p-2 shadow-lg focus-within:border-white/20">
              <textarea
                id="kodra-composer"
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
                maxLength={12000}
                placeholder={
                  fixAttached
                    ? "Describe what to fix…"
                    : mode === "build"
                      ? currentBuild ? "Ask Kodra to make changes…" : "Describe anything you want to build…"
                      : "Ask Kodra…"
                }
                className={`max-h-40 w-full min-w-0 resize-none bg-transparent px-2 py-2 text-[15px] text-white placeholder:text-slate-500 focus:outline-none ${mode === "build" && !currentBuild && entries.length === 0 ? "min-h-[72px]" : ""}`}
              />
              <div className="flex min-w-0 items-center gap-1">
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => setToolsOpen((v) => !v)}
                aria-label="Open attach menu"
                aria-expanded={toolsOpen}
                className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-slate-300 transition-colors hover:bg-white/10 hover:text-white ${
                  toolsOpen ? "rotate-45 bg-white/10" : ""
                }`}
              >
                <Plus className="h-5 w-5 transition-transform" />
              </button>
              {mode === "build" && !fixAttached && (
                <>
                  <BuildModeSelect value={buildModePref} onChange={chooseBuildMode} />
                  <BuildCreditIndicator />
                </>
              )}
              {mode === "ask" && !fixAttached && (
                <>
                  <AskModeSelect value={askMode} onChange={chooseAskMode} />
                  <AskCreditIndicator mode={askMode} />
                </>
              )}
              <span className="min-w-0 flex-1" />
              <button
                onClick={toggleVoice}
                disabled={micRequesting}
                aria-busy={micRequesting}
                aria-label="Record voice message"
                title="Record voice message"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-slate-300 transition-colors hover:bg-white/10 hover:text-white"
              >
                {micRequesting
                  ? <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
                  : <Mic className="h-5 w-5" aria-hidden="true" />}
              </button>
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
            )}
          </div>

          <p className="mt-2.5 text-center text-[11px] text-slate-500">
            {fixAttached
              ? fixRepo.trim()
                ? `Fix target: ${normalizeRepo(fixRepo)} · ${fixDryRun ? "Dry run, no PR" : fixAutoMerge ? "Open PR + Auto-merge — Kodra will merge into main without review" : "Open PR"} — check this is the right repository before sending.`
                : "Pick a repository above first — Kodra will not reuse a previous one."
              : mode === "build"
                ? ""
                : "Ask is read-only and needs no key."}{" "}
            Kodra can make mistakes — check important code.
          </p>
        </div>
      </div>
    </div>
  );
};


const BuildPlanCard: React.FC<{
  plan: NonNullable<ChatEntry["buildPlan"]>;
  prompt: string;
  isUpdate?: boolean;
  nowMs: number;
  onAllow: () => void;
  onEdit: (prompt: string) => void;
  onCancelPlan: () => void;
  onCancel?: () => void;
}> = ({ plan, prompt, isUpdate, nowMs, onAllow, onEdit, onCancelPlan, onCancel }) => {
  if (plan.status === "plan") {
    return (
      <BuildPlanView
        prompt={prompt}
        isUpdate={isUpdate}
        onApprove={onAllow}
        onEdit={onEdit}
        onCancel={onCancelPlan}
      />
    );
  }
  const elapsedSec = Math.max(0, (nowMs - (plan.startedAt || nowMs)) / 1000);
  if (plan.status === "revealing" && plan.pendingBuild) {
    const lines = codeRevealUnits(plan.pendingBuild.html);
    const shown = revealedLines(lines.length, nowMs - (plan.startedAt || nowMs));
    return (
      <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#1c1c1c]">
        <div className="flex items-center gap-2 border-b border-white/10 px-3.5 py-2.5">
          <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
          <span className="text-sm font-semibold text-white">
            {plan.pendingBuild.title} — code received, showing it…
          </span>
          <span className="ml-auto font-mono text-[11px] text-slate-400">
            {shown}/{lines.length} lines · staged reveal, not live streaming
          </span>
        </div>
        <pre ref={(el) => { if (el) el.scrollTop = el.scrollHeight; }}
          className="max-h-[380px] overflow-auto whitespace-pre-wrap break-all p-3.5 font-mono text-[11px] leading-relaxed text-slate-300">
          {lines.slice(0, shown).join(lines.length >= 40 ? "\n" : "")}
          <span className="kodra-typing-cursor ml-0.5 inline-block h-[1em] w-[7px] translate-y-[2px] rounded-[1px] bg-cyan-300" />
        </pre>
      </div>
    );
  }
  const step = buildStepIndex(elapsedSec);
  return (
    <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#1c1c1c]">
      <div className="px-4 py-3.5">
        <div className="flex items-center gap-2">
          <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
          <p className="text-sm font-semibold text-white">Building your project…</p>
          <span className="ml-auto font-mono text-xs text-slate-400">
            {formatElapsed(elapsedSec)}
          </span>
        </div>
        <ul className="mt-3.5 space-y-2">
          {BUILD_STEPS.map((label, j) => (
            <li key={label} className={`flex items-center gap-2.5 text-[13px] ${
              j < step ? "text-slate-400" : j === step ? "font-medium text-white" : "text-slate-500"}`}>
              {j < step ? (
                <Check className="h-4 w-4 shrink-0 text-cyan-400" />
              ) : j === step ? (
                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-cyan-400" />
              ) : (
                <span className="h-4 w-4 shrink-0 rounded-full border border-white/15" />
              )}
              {label}
              {j === step && <span className="animate-pulse text-cyan-300">…</span>}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[11px] text-slate-500">
          Agents selected for this project: {plan.blueprint?.agents.join(" → ") || "selected automatically"}.
          Server stages complete only when the response arrives - no fake progress.
        </p>
        {onCancel && (
          <button onClick={onCancel}
            className="mt-3 rounded-full border border-white/15 px-3.5 py-1.5 text-xs text-slate-200 hover:text-white">
            Cancel build
          </button>
        )}
        <p className="mt-2.5 text-[11px] text-slate-500">
          Big sites usually take 20–60 seconds. Keep this page open.
        </p>
      </div>
    </div>
  );
};
