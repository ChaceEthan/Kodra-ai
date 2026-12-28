import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft, Camera, Check, Copy, Download, FileArchive, FolderOpen,
  Globe, Image as ImageIcon, LayoutGrid, Loader2, Maximize, Mic,
  Monitor, MoreVertical, Paperclip, Pencil, Plus, RefreshCw, Search,
  RotateCcw, Send, Smartphone, Sparkles, Square, Tablet, Trash2, Upload, X,
} from "lucide-react";
import { apiFetch } from "../api";
import { friendlyError, serverErrorMessage } from "../friendlyError";
import type { KodraUser } from "../account";
import { BUILD_TEMPLATES, type BuildTemplate } from "../buildTemplates";
import { KodraLogo } from "./KodraLogo";
import { PublishDialog } from "./PublishDialog";
import { BuildCreditIndicator, BuildModeSelect, BuildPlanView } from "./BuildModeSelect";
import { BUILD_MODE_KEY, newBuildRequestId, resolveBuildModePref, type BuildModePref } from "../buildPlan";
import { projectZip, splitProject } from "../projectZip";
import { listZipEntries, processImageFile, type ImagePayload } from "../attachments";
import { blobToVoiceNote, openMicrophoneStream, pickRecordingMimeType, type VoiceNotePayload } from "../voice";

// Gateway errors arrive as {error: "..."}, backend as {detail} -
// read both (PR #102: workspace used to drop gateway messages).
const detailText = (data: any, status = 0): string =>
  friendlyError(serverErrorMessage(data, status));

export const LIFECYCLE_LABEL: Record<string, string> = {
  not_started: "Not started", draft: "Not started", planning: "Planning",
  generating: "Generating", building: "Building", testing: "Testing",
  ready: "Ready", needs_repair: "Needs repair", publishing: "Publishing",
  published: "Published", deployment_failed: "Deployment failed",
  archived: "Archived",
};

export function suggestAppName(prompt: string): string {
  const named = prompt.match(/called\s+([A-Z][\w&' -]{1,40}?)(?:[.,\n]|$)/);
  if (named) return named[1].trim();
  const words = prompt.replace(/^(build|create|make|nubakira|kora)\s+(a|an|the)?\s*/i, "")
    .split(/\s+/).filter(Boolean).slice(0, 4).join(" ");
  return words ? words.replace(/^\w/, (c) => c.toUpperCase()) : "Untitled app";
}

/* ---------------- New App ---------------- */

export const NewAppPage: React.FC<{
  user: KodraUser | null;
  initialPrompt?: string;
  onOpenAccount: () => void;
  onOpenApp: (id: string, autoBuildPrompt?: string) => void;
  onOpenGallery: () => void;
  onImportGitHub: () => void;
}> = ({ user, initialPrompt, onOpenAccount, onOpenApp, onOpenGallery, onImportGitHub }) => {
  const [prompt, setPrompt] = useState(initialPrompt || "");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [attachOpen, setAttachOpen] = useState(false);
  const [attached, setAttached] = useState<string[]>([]);
  const [images, setImages] = useState<ImagePayload[]>([]);
  const [context, setContext] = useState("");
  const [recording, setRecording] = useState(false);
  const [voice, setVoice] = useState<VoiceNotePayload | null>(null);
  const [buildMode, setBuildMode] = useState<BuildModePref>(() => {
    try { return resolveBuildModePref(window.localStorage.getItem(BUILD_MODE_KEY)); }
    catch { return "auto"; }
  });
  const chooseBuildMode = (mode: BuildModePref) => {
    setBuildMode(mode);
    try { window.localStorage.setItem(BUILD_MODE_KEY, mode); } catch { /* private mode */ }
  };
  // Plan First: structured plan awaiting approval. No project is
  // created and no credits charged until Approve & Build.
  const [pendingPlan, setPendingPlan] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const startedRef = useRef(0);
  useEffect(() => { if (initialPrompt) setPrompt(initialPrompt); }, [initialPrompt]);

  const attach = async (file: File) => {
    setAttachOpen(false);
    try {
      if (/^image\//.test(file.type) || /\.(png|jpe?g|webp|gif)$/i.test(file.name)) {
        const processed = await processImageFile(file);
        setImages((prev) => [...prev, { name: file.name, mime_type: processed.mimeType, data: processed.data }].slice(0, 3));
      } else if (/\.zip$/i.test(file.name)) {
        const entries = listZipEntries(await file.arrayBuffer());
        setContext((c) => c + `\n[ZIP ${file.name} contents - recreate this project structure: ${entries.slice(0, 80).join(", ")}]`);
      } else {
        const text = (await file.text()).slice(0, 8000);
        setContext((c) => c + `\n[File ${file.name}]\n${text}`);
      }
      setAttached((a) => [...a, file.name]);
    } catch { setNote("Could not read that file - try another."); }
  };

  const toggleVoice = async () => {
    if (recording) { recorderRef.current?.stop(); return; }
    const opened = await openMicrophoneStream(navigator.mediaDevices, window.isSecureContext);
    if (!opened.ok) { setNote(opened.message); return; }
    const stream = opened.stream as MediaStream;
    const mime = pickRecordingMimeType((m) => typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(m));
    const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    chunksRef.current = []; startedRef.current = Date.now();
    rec.ondataavailable = (e) => { if (e.data.size) chunksRef.current.push(e.data); };
    rec.onstop = async () => {
      setRecording(false);
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(chunksRef.current, { type: rec.mimeType || "audio/webm" });
      const seconds = Math.max(1, Math.round((Date.now() - startedRef.current) / 1000));
      const { payload } = await blobToVoiceNote(blob, seconds);
      setVoice(payload); setAttached((a) => [...a, "Voice note"]);
    };
    recorderRef.current = rec; rec.start(); setRecording(true);
  };

  const create = async (build: boolean, planApproved = false) => {
    if (!user) { onOpenAccount(); return; }
    if (busy) return;
    const fullPrompt = (prompt.trim() + context).trim();
    if (build && !fullPrompt && !voice) { setNote("Describe what you want to build first."); return; }
    if (build && buildMode === "plan" && !planApproved) {
      setPendingPlan(fullPrompt || "Voice message");
      setNote(null);
      return;
    }
    setBusy(true); setNote(null);
    try {
      const title = name.trim() || suggestAppName(prompt);
      const res = await apiFetch("/api/build/projects", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, project_type: "auto", prompt: fullPrompt }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) { setNote(detailText(data)); return; }
      // Hand attachments to the workspace build via session storage
      // (request-scoped on the server, never stored there).
      if (build && (images.length || voice)) {
        try { sessionStorage.setItem(`kodra.buildAttach.${data.project.id}`,
          JSON.stringify({ images, audio: voice })); } catch { /* prompt still builds */ }
      }
      onOpenApp(data.project.id, build ? (fullPrompt || "Voice message") : undefined);
    } catch { setNote("Could not create the app - try again."); }
    finally { setBusy(false); }
  };

  const shortcuts: [string, () => void][] = [
    ["Build a website", () => setPrompt("Build a complete professional website for ")],
    ["Create an app", () => setPrompt("Build a complete web application that ")],
    ["Import project", () => setAttachOpen(true)],
    ["Explore gallery", onOpenGallery],
  ];
  return (
    <div className="mx-auto w-full max-w-3xl px-1 py-8 sm:py-14">
      <div className="flex items-center gap-2.5"><KodraLogo className="h-8 w-8" />
        <span className="text-sm font-semibold text-white">Kodra Studio</span></div>
      <h1 className="mt-8 text-3xl font-semibold tracking-tight text-white sm:text-4xl">What do you want to build?</h1>
      <p className="mt-2 text-sm text-slate-400">Turn your ideas into real websites and applications. No template required.</p>

      <div className="relative mt-6 rounded-3xl border border-white/10 bg-white/[0.04] p-3 focus-within:border-cyan-500/50">
        <input value={name} onChange={(e) => setName(e.target.value)}
          placeholder="App name (optional - Kodra suggests one)"
          aria-label="App name (optional)"
          className="w-full bg-transparent px-2 pb-2 text-sm font-medium text-white placeholder:text-slate-500 focus:outline-none" />
        <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={5}
          placeholder="Describe your website or app - pages, features, style, language…"
          aria-label="Describe what you want to build"
          className="w-full resize-none bg-transparent px-2 text-[15px] leading-relaxed text-white placeholder:text-slate-500 focus:outline-none" />
        {!!attached.length && <p className="flex flex-wrap gap-1.5 px-2 pb-1">
          {attached.map((a, i) => <span key={i} className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] text-slate-300">{a}</span>)}</p>}
        <div className="flex flex-wrap items-center gap-1.5 px-1 pt-1">
          <div className="relative">
            <button onClick={() => setAttachOpen(!attachOpen)} aria-label="Attach"
              className="rounded-full p-2 text-slate-300 hover:bg-white/10 hover:text-white"><Paperclip className="h-5 w-5" /></button>
            {attachOpen && (
              <div className="absolute bottom-full left-0 z-30 mb-2 w-60 rounded-2xl border border-white/10 bg-[#242424] p-1.5 shadow-2xl">
                {[["Camera / Photos / Screenshots", Camera], ["Files / ZIP archive", Upload]].map(([label, Icon]: any) => (
                  <button key={label} onClick={() => fileRef.current?.click()}
                    className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm text-slate-200 hover:bg-white/10">
                    <Icon className="h-4 w-4 text-slate-400" />{label}</button>))}
                <button onClick={() => { setAttachOpen(false); onImportGitHub(); }}
                  className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm text-slate-200 hover:bg-white/10">
                  <FolderOpen className="h-4 w-4 text-slate-400" />GitHub repository</button>
              </div>)}
          </div>
          <input ref={fileRef} type="file" className="hidden" aria-label="Attach file"
            accept="image/*,.zip,.html,.htm,.txt,.md,.csv,.json,.js,.ts,.css"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) void attach(f); e.target.value = ""; }} />
          <BuildModeSelect value={buildMode} onChange={chooseBuildMode} />
          <BuildCreditIndicator />
          <button onClick={() => void toggleVoice()} aria-label={recording ? "Stop recording" : "Record voice note"}
            className={`rounded-full p-2 hover:bg-white/10 ${recording ? "text-red-400" : "text-slate-300 hover:text-white"}`}>
            {recording ? <Square className="h-5 w-5" /> : <Mic className="h-5 w-5" />}</button>
          {recording && <span className="text-xs text-red-300">Recording… tap to stop</span>}
          <span className="min-w-0 flex-1" />
          <button onClick={() => void create(false)} disabled={busy}
            aria-label="Save draft - creating a draft is free" title="Creating a draft is free"
            className="rounded-full border border-white/15 px-3.5 py-2 text-[13px] text-slate-200 hover:bg-white/10 disabled:opacity-50">Save draft</button>
          <button onClick={() => void create(true)} disabled={busy}
            className="inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-400 disabled:opacity-50">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Build</button>
        </div>
      </div>
      {pendingPlan !== null && (
        <div className="mt-4">
          <BuildPlanView
            prompt={pendingPlan}
            onApprove={() => { setPendingPlan(null); void create(true, true); }}
            onEdit={(next) => { setPrompt(next); setPendingPlan(next); }}
            onCancel={() => setPendingPlan(null)}
          />
        </div>
      )}
      {note && <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-2.5 text-sm text-amber-200">{note}</p>}
      <div className="mt-5 flex flex-wrap gap-2">
        {shortcuts.map(([label, fn]) => (
          <button key={label} onClick={fn}
            className="rounded-full border border-white/12 px-3.5 py-2 text-[13px] text-slate-300 hover:bg-white/10 hover:text-white">{label}</button>))}
      </div>
    </div>
  );
};

/* ---------------- Gallery ---------------- */

const GALLERY_CATEGORIES = ["Featured", "All apps", "Websites", "Dashboards",
  "E-commerce", "Business", "Education", "Games and 3D", "Images and Design",
  "Entertainment", "Productivity", "Booking systems", "Management systems"];
const TEMPLATE_CATEGORY: Record<string, string[]> = {
  ecommerce: ["E-commerce", "Featured"], streaming: ["Entertainment", "Featured"],
  restaurant: ["Websites", "Booking systems"], "football-blog": ["Entertainment", "Websites"],
  portfolio: ["Images and Design", "Websites", "Featured"], saas: ["Business", "Websites"],
  dashboard: ["Dashboards", "Productivity", "Featured"], booking: ["Booking systems", "Websites"],
  business: ["Business", "Websites"], church: ["Websites"], school: ["Education", "Websites"],
  "school-mgmt": ["Education", "Management systems", "Featured"],
  "church-mgmt": ["Management systems"], hospital: ["Management systems"],
  crm: ["Business", "Productivity", "Dashboards"], finance: ["Dashboards", "Productivity"],
  inventory: ["Business", "Management systems"], marketplace: ["E-commerce", "Business", "Featured"],
  agency: ["Images and Design", "Business", "Websites"], "real-estate": ["Business", "Websites"],
  learning: ["Education", "Featured"], game: ["Games and 3D", "Entertainment"],
};

function demoHtml(t: BuildTemplate): string {
  const cards = t.features.map((f) =>
    `<div style="background:#fff;border:1px solid #e5e7eb;border-radius:16px;padding:18px"><h3 style="margin:0 0 6px">${f}</h3><p style="margin:0;color:#64748b">Included in this template.</p></div>`).join("");
  return `<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="font-family:system-ui;margin:0;background:#f8fafc;color:#0f172a">
<header style="padding:28px 20px;background:linear-gradient(135deg,#0891b2,#1d4ed8);color:#fff">
<p style="margin:0;opacity:.85;font-size:12px">TEMPLATE DEMO PREVIEW</p>
<h1 style="margin:6px 0">${t.title}</h1><p style="margin:0;opacity:.9">${t.description}</p></header>
<main style="padding:20px;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))">${cards}</main>
<p style="padding:0 20px 24px;color:#64748b;font-size:13px">Build or remix this template and Kodra generates the full working app from the prompt below.</p>
</body></html>`;
}

export const GalleryPage: React.FC<{
  user: KodraUser | null;
  onOpenAccount: () => void;
  onUseInBuild: (prompt: string) => void;
  onOpenApp: (id: string, autoBuildPrompt?: string) => void;
}> = ({ user, onOpenAccount, onUseInBuild, onOpenApp }) => {
  const [category, setCategory] = useState("Featured");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<BuildTemplate | null>(null);
  const [customize, setCustomize] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const visible = BUILD_TEMPLATES.filter((t) =>
    (category === "All apps" || (TEMPLATE_CATEGORY[t.id] || []).includes(category)) &&
    (!query || `${t.title} ${t.description}`.toLowerCase().includes(query.toLowerCase())));

  const remix = async () => {
    if (!selected) return;
    if (!user) { onOpenAccount(); return; }
    setBusy(true); setNote(null);
    try {
      const res = await apiFetch("/api/build/gallery/remix", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ template_id: selected.id, title: selected.title,
          description: selected.description, prompt: selected.prompt,
          customization: customize }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) { setNote(detailText(data)); return; }
      onOpenApp(data.project.id,
        selected.prompt + (customize ? `\n\nCustomization: ${customize}` : ""));
    } catch { setNote("Remix failed - try again."); }
    finally { setBusy(false); }
  };

  return (
    <div className="mx-auto w-full max-w-6xl">
      <h1 className="text-3xl font-semibold tracking-tight text-white">Built with Kodra</h1>
      <p className="mt-2 text-sm text-slate-400">Discover, explore, and customize websites and applications built with Kodra AI.</p>
      <label className="mt-5 flex max-w-md items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3.5 py-2">
        <Search className="h-4 w-4 text-slate-500" />
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search gallery"
          aria-label="Search gallery" className="min-w-0 flex-1 bg-transparent text-sm text-white placeholder:text-slate-500 focus:outline-none" />
      </label>
      <div className="mt-4 flex gap-1.5 overflow-x-auto pb-1">
        {GALLERY_CATEGORIES.map((c) => (
          <button key={c} onClick={() => setCategory(c)}
            className={`shrink-0 rounded-full px-3 py-1.5 text-[13px] ${category === c
              ? "bg-white font-semibold text-black" : "border border-white/12 text-slate-300 hover:bg-white/10"}`}>{c}</button>))}
      </div>
      {visible.length === 0
        ? <p className="py-16 text-center text-sm text-slate-500">No templates in this category yet.</p>
        : <div className="mt-5 grid grid-cols-1 gap-4 min-[480px]:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {visible.map((t) => (
              <button key={t.id} onClick={() => { setSelected(t); setCustomize(""); }}
                className="overflow-hidden rounded-2xl border border-white/10 bg-white/[0.03] text-left transition hover:border-cyan-500/40">
                <span className={`flex h-32 items-end bg-gradient-to-br ${t.gradient} p-4`}>
                  <span><LayoutGrid className="mb-2 h-6 w-6 text-white/90" />
                    <span className="block text-[11px] font-medium uppercase tracking-wider text-white/80">Template preview</span></span>
                </span>
                <span className="block p-4">
                  <span className="block truncate text-[15px] font-semibold text-white">{t.title}</span>
                  <span className="mt-1 block text-[13px] leading-snug text-slate-400">{t.description}</span>
                  <span className="mt-2 block text-[11px] text-slate-500">{(TEMPLATE_CATEGORY[t.id] || [t.category]).join(" · ")}</span>
                </span>
              </button>))}
          </div>}

      {selected && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 sm:items-center sm:p-4"
          role="dialog" aria-modal="true" aria-label={selected.title} onClick={() => setSelected(null)}>
          <div className="max-h-[92dvh] w-full max-w-2xl overflow-y-auto rounded-t-3xl border border-white/10 bg-[#1c1c1c] p-5 sm:rounded-3xl"
            onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <h2 className="truncate text-xl font-semibold text-white">{selected.title}</h2>
                <p className="mt-1 text-sm text-slate-400">{selected.description}</p>
              </div>
              <button onClick={() => setSelected(null)} aria-label="Close"
                className="rounded-full p-1.5 text-slate-400 hover:bg-white/10 hover:text-white"><X className="h-5 w-5" /></button>
            </div>
            <iframe title={`${selected.title} demo`} sandbox="allow-scripts" srcDoc={demoHtml(selected)}
              className="mt-4 h-72 w-full rounded-2xl border border-white/10 bg-white" />
            <p className="mt-2 text-[11px] text-slate-500">Try this app: sandboxed template demo. Remix generates the full app; the original is never modified.</p>
            <div className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
              <div><h3 className="font-semibold text-white">Included features</h3>
                <ul className="mt-1.5 space-y-1 text-slate-400">{selected.features.map((f) =>
                  <li key={f} className="flex gap-1.5"><Check className="mt-0.5 h-3.5 w-3.5 text-emerald-400" />{f}</li>)}</ul></div>
              <div><h3 className="font-semibold text-white">Technologies</h3>
                <p className="mt-1.5 text-slate-400">HTML, CSS, JavaScript preview · ZIP export with backend scaffold when the app needs one · Kodra static publishing.</p>
                <h3 className="mt-3 font-semibold text-white">Remix ideas</h3>
                <p className="mt-1.5 text-slate-400">Change the brand and colors, add your own products or pages, switch language.</p></div>
            </div>
            <h3 className="mt-4 text-sm font-semibold text-white">Original build prompt</h3>
            <p className="mt-1.5 max-h-32 overflow-y-auto rounded-xl bg-white/5 p-3 text-[13px] leading-relaxed text-slate-300">{selected.prompt}</p>
            <input value={customize} onChange={(e) => setCustomize(e.target.value)}
              placeholder="Customization (optional) - e.g. purple brand, in Kinyarwanda"
              aria-label="Customization prompt"
              className="mt-3 w-full rounded-xl border border-white/10 bg-white/5 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none" />
            {note && <p className="mt-3 text-sm text-amber-200">{note}</p>}
            <div className="mt-4 flex flex-wrap gap-2">
              <button onClick={() => void remix()} disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-cyan-400 disabled:opacity-50">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Remix with Kodra</button>
              <button onClick={() => onUseInBuild(selected.prompt)}
                className="rounded-full border border-white/15 px-4 py-2.5 text-sm text-slate-200 hover:bg-white/10">Use in Build</button>
              <button onClick={() => void navigator.clipboard?.writeText(selected.prompt)}
                className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-4 py-2.5 text-sm text-slate-200 hover:bg-white/10">
                <Copy className="h-4 w-4" /> Copy prompt</button>
            </div>
          </div>
        </div>)}
    </div>
  );
};

/* ---------------- API Projects ---------------- */

interface ApiProject { id: string; name: string; description?: string; key_ids: string[];
  keys: any[]; created_at?: number; updated_at?: number; }

/* ---------------- App workspace ---------------- */

interface WorkspaceProject { id: string; title: string; prompt?: string; html?: string;
  status?: string; generated?: boolean; has_html?: boolean; published?: boolean;
  public_path?: string | null; proposed_slug?: string; slug?: string | null;
  qa?: any; backend?: any; versions_count?: number; updated_at?: number;
  last_build_prompt?: string; last_build_error_kind?: string | null; }

export const AppWorkspacePage: React.FC<{
  projectId: string;
  autoBuildPrompt?: string;
  onBack: () => void;
}> = ({ projectId, autoBuildPrompt, onBack }) => {
  const [project, setProject] = useState<WorkspaceProject | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"chat" | "preview" | "code" | "files">("preview");
  const [prompt, setPrompt] = useState("");
  const [building, setBuilding] = useState(false);
  const [events, setEvents] = useState<string[]>([]);
  const [messages, setMessages] = useState<{ role: string; text: string }[]>([]);
  const [note, setNote] = useState<string | null>(null);
  // PR #102: last failed build prompt - Retry build resends the
  // same prompt to the same project (Auto Build has no Allow).
  const [failedPrompt, setFailedPrompt] = useState<string | null>(null);
  const [device, setDevice] = useState<"mobile" | "tablet" | "desktop">("desktop");
  const [refresh, setRefresh] = useState(0);
  const [publishOpen, setPublishOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [codeFile, setCodeFile] = useState("index.html");
  const [editHtml, setEditHtml] = useState<string | null>(null);
  const [split, setSplit] = useState(38);
  const previewRef = useRef<HTMLDivElement>(null);
  const autoRan = useRef(false);
  const [buildMode, setBuildMode] = useState<BuildModePref>(() => {
    try { return resolveBuildModePref(window.localStorage.getItem(BUILD_MODE_KEY)); }
    catch { return "auto"; }
  });
  const chooseBuildMode = (mode: BuildModePref) => {
    setBuildMode(mode);
    try { window.localStorage.setItem(BUILD_MODE_KEY, mode); } catch { /* private mode */ }
  };
  // Plan First: plan awaiting approval; nothing generated/charged yet.
  const [pendingPlan, setPendingPlan] = useState<string | null>(null);
  const [wsImages, setWsImages] = useState<ImagePayload[]>([]);
  const [wsContext, setWsContext] = useState("");
  const [wsAttached, setWsAttached] = useState<string[]>([]);
  const [wsVoice, setWsVoice] = useState<VoiceNotePayload | null>(null);
  const [wsRecording, setWsRecording] = useState(false);
  const wsFileRef = useRef<HTMLInputElement>(null);
  const wsRecorderRef = useRef<MediaRecorder | null>(null);
  const wsChunksRef = useRef<Blob[]>([]);
  const wsStartedRef = useRef(0);
  const buildingRef = useRef(false);
  const failedRequestRef = useRef<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/build/projects/${projectId}`);
      const data = await res.json().catch(() => null);
      if (res.ok && data?.project) {
        setProject(data.project);
        // Restore a failed build after refresh: prompt + Retry,
        // project itself stayed Not started / unchanged.
        if (data.project.last_build_prompt) {
          setFailedPrompt((prev) => prev ?? data.project.last_build_prompt);
          if (!data.project.has_html) setTab("chat");
        }
      } else setNote(detailText(data, res.status));
    } catch { setNote("Could not load this app."); }
    finally { setLoading(false); }
  }, [projectId]);
  useEffect(() => { void load(); }, [load]);

  const build = useCallback(async (text: string, opts?: {
    mode?: BuildModePref; planApproved?: boolean; requestId?: string;
    images?: ImagePayload[]; audio?: VoiceNotePayload | null;
  }) => {
    if (!text.trim() || buildingRef.current) return;
    buildingRef.current = true;
    const requestId = opts?.requestId || newBuildRequestId();
    setBuilding(true); setNote(null); setEvents([]); setFailedPrompt(null);
    setMessages((m) => [...m, { role: "You", text }]);
    // Real job events via polling the persistent job record
    // (generation is one server request; no fake timer progress).
    const poll = window.setInterval(async () => {
      try {
        const res = await apiFetch("/api/build/jobs");
        const data = await res.json().catch(() => null);
        const job = (data?.jobs || []).find((j: any) => j.project_id === projectId);
        if (job) setEvents((job.events || []).map((e: any) => `${e.type}: ${e.detail}`));
      } catch { /* events are best-effort */ }
    }, 3000);
    try {
      let attach: any = {};
      try { attach = JSON.parse(sessionStorage.getItem(`kodra.buildAttach.${projectId}`) || "{}");
        sessionStorage.removeItem(`kodra.buildAttach.${projectId}`); } catch { attach = {}; }
      const res = await apiFetch("/api/build/generate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: text, project_id: projectId,
          build_mode: opts?.mode || "auto",
          plan_approved: opts?.planApproved || false,
          client_request_id: requestId,
          images: opts?.images?.length ? opts.images : attach.images || undefined,
          audio: opts?.audio || attach.audio || undefined }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        failedRequestRef.current = requestId;
        setFailedPrompt(text);
        setNote(detailText(data, res.status));
        setTab("chat");
        return;
      }
      failedRequestRef.current = null;
      setMessages((m) => [...m, { role: "Kodra", text: data.message || "Built." }]);
      const jobEvents = data.orchestration?.job?.events || [];
      setEvents([...jobEvents.map((e: any) => `${e.type}: ${e.detail}`),
        "files: index.html, styles.css, app.js, README.md"]);
      await load(); setTab("preview");
    } catch {
      failedRequestRef.current = requestId;
      setFailedPrompt(text);
      setNote("Kodra could not reach the builder, so your app was not built. "
        + "Your credits were not charged. Tap Retry build - your prompt is saved.");
      setTab("chat");
    }
    finally { window.clearInterval(poll); buildingRef.current = false; setBuilding(false); }
  }, [load, projectId]);

  useEffect(() => {
    if (autoBuildPrompt && project && !autoRan.current && !project.has_html) {
      autoRan.current = true; void build(autoBuildPrompt);
    }
  }, [autoBuildPrompt, project, build]);

  const submitBuild = (raw: string) => {
    const text = (raw.trim() + wsContext).trim() || (wsVoice ? "Voice message" : "");
    if (!text || buildingRef.current) return;
    if (buildMode === "plan") { setPendingPlan(text); setPrompt(""); return; }
    setPrompt("");
    const images = wsImages; const audio = wsVoice;
    setWsImages([]); setWsContext(""); setWsAttached([]); setWsVoice(null);
    void build(text, { mode: "auto", planApproved: false, images, audio });
  };
  const retryFailed = () => {
    if (!failedPrompt || buildingRef.current) return;
    if (buildMode === "plan") { setPendingPlan(failedPrompt); return; }
    void build(failedPrompt, { mode: "auto", planApproved: false,
      requestId: failedRequestRef.current || undefined });
  };
  const attachWs = async (file: File) => {
    try {
      if (/^image\//.test(file.type) || /\.(png|jpe?g|webp|gif)$/i.test(file.name)) {
        const processed = await processImageFile(file);
        setWsImages((prev) => [...prev,
          { name: file.name, mime_type: processed.mimeType, data: processed.data }].slice(0, 3));
      } else if (/\.zip$/i.test(file.name)) {
        const entries = listZipEntries(await file.arrayBuffer());
        setWsContext((c) => c + `\n[ZIP ${file.name} contents: ${entries.slice(0, 80).join(", ")}]`);
      } else {
        const text = (await file.text()).slice(0, 8000);
        setWsContext((c) => c + `\n[File ${file.name}]\n${text}`);
      }
      setWsAttached((a) => [...a, file.name]);
    } catch { setNote("Could not read that file - try another."); }
  };
  const toggleWsVoice = async () => {
    if (wsRecording) { wsRecorderRef.current?.stop(); return; }
    const opened = await openMicrophoneStream(navigator.mediaDevices, window.isSecureContext);
    if (!opened.ok) { setNote(opened.message); return; }
    const stream = opened.stream as MediaStream;
    const mime = pickRecordingMimeType((m) => typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(m));
    const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    wsChunksRef.current = []; wsStartedRef.current = Date.now();
    rec.ondataavailable = (e) => { if (e.data.size) wsChunksRef.current.push(e.data); };
    rec.onstop = async () => {
      setWsRecording(false);
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(wsChunksRef.current, { type: rec.mimeType || "audio/webm" });
      const seconds = Math.max(1, Math.round((Date.now() - wsStartedRef.current) / 1000));
      const { payload } = await blobToVoiceNote(blob, seconds);
      setWsVoice(payload); setWsAttached((a) => [...a, "Voice note"]);
    };
    wsRecorderRef.current = rec; rec.start(); setWsRecording(true);
  };

  const generated = !!(project?.has_html || project?.html?.trim());
  const files = useMemo(() => project?.html ? splitProject(project.html) : null, [project?.html]);
  const fileText: Record<string, string> = files ? {
    "index.html": files.indexHtml, "styles.css": files.stylesCss, "app.js": files.appJs,
  } : {};

  const download = (name: string, blob: Blob) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = url; a.download = name; a.click();
    URL.revokeObjectURL(url);
  };

  if (loading) return <p className="py-20 text-center text-sm text-slate-500">Loading workspace…</p>;
  if (!project) return (
    <div className="py-20 text-center">
      <p className="text-sm text-slate-400">{note || "App not found."}</p>
      <button onClick={onBack} className="mt-4 rounded-full border border-white/15 px-4 py-2 text-sm text-slate-200">Back to My Apps</button>
    </div>);

  const chatPanel = (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        {project.prompt && <div className="rounded-2xl bg-white/5 p-3.5 text-sm text-slate-300">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Original prompt</p>
          <p className="mt-1 leading-relaxed">{project.prompt}</p></div>}
        {!generated && !building && (
          <div className="rounded-2xl border border-dashed border-white/15 p-5 text-center">
            <Sparkles className="mx-auto h-7 w-7 text-cyan-300" />
            <p className="mt-2 text-sm font-medium text-white">Not started yet</p>
            <p className="mt-1 text-[13px] text-slate-400">Describe what you want to build below. Nothing is validated, scored or charged until you build.</p>
          </div>)}
        {messages.map((m, i) => (
          <div key={i} className="text-sm"><span className="font-semibold text-white">{m.role}: </span>
            <span className="text-slate-300">{m.text}</span></div>))}
        {building && <div className="rounded-2xl bg-white/5 p-3.5 text-[13px] text-slate-300">
          <p className="flex items-center gap-2 font-medium text-white">
            <Loader2 className="h-4 w-4 animate-spin" /> Building… (real job events, polled)</p>
          {!!events.length && <ul className="mt-2 space-y-1 font-mono text-[11px] text-emerald-200">
            {events.map((e, i) => <li key={i}>{e}</li>)}</ul>}
        </div>}
        {!building && !!events.length && (
          <details className="text-[12px] text-slate-500"><summary className="cursor-pointer">Build log</summary>
            <ul className="mt-1.5 space-y-1 font-mono text-[11px]">{events.map((e, i) => <li key={i}>{e}</li>)}</ul></details>)}
        {generated && project.qa && (
          <div className="rounded-2xl bg-white/5 p-3.5 text-[13px] text-slate-300">
            <span className="font-semibold text-white">Quality report: {project.qa.score}/100</span>
            <span className="ml-2">{project.qa.passed} passed · {project.qa.failed} failed · {project.qa.skipped} skipped (not passed)</span>
            {project.qa.evidence && <p className="mt-1 text-[12px] text-slate-400">
              Requirements verified {project.qa.evidence.verified}
              {project.qa.evidence.missing?.length ? ` · missing: ${project.qa.evidence.missing.slice(0, 3).join(", ")}` : ""}
              {" · "}{project.qa.evidence.readiness === "ready_to_publish" ? "Ready to publish" : "Needs repair before publishing"}
              {" · Browser tests skipped (no browser worker yet)"}</p>}
            {!!project.qa.blockers?.length && <ul className="mt-1.5 list-disc pl-4 text-amber-200">
              {project.qa.blockers.slice(0, 5).map((b: string, i: number) => <li key={i}>{b}</li>)}</ul>}
          </div>)}
        {note && (
          <div className="rounded-xl border border-amber-400/30 bg-amber-400/10 px-3.5 py-2.5">
            <p className="text-sm text-amber-200">{note}</p>
            {failedPrompt && !building && (
              <button onClick={retryFailed}
                className="mt-2.5 inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-cyan-400">
                <RotateCcw className="h-3.5 w-3.5" /> {buildMode === "plan" ? "Review plan" : "Retry build"}
              </button>)}
          </div>)}
        {!note && failedPrompt && !building && (
          <div className="rounded-xl border border-amber-400/30 bg-amber-400/10 px-3.5 py-2.5">
            <p className="text-sm text-amber-200">Your last build did not finish and your credits were not charged. Your prompt is saved.</p>
            <button onClick={retryFailed}
              className="mt-2.5 inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-cyan-400">
              <RotateCcw className="h-3.5 w-3.5" /> {buildMode === "plan" ? "Review plan" : "Retry build"}
            </button>
          </div>)}
      </div>
      {pendingPlan !== null && (
        <div className="shrink-0 overflow-y-auto border-t border-white/10 p-3">
          <BuildPlanView
            prompt={pendingPlan}
            isUpdate={generated}
            onApprove={() => {
              const text = pendingPlan; setPendingPlan(null);
              const images = wsImages; const audio = wsVoice;
              setWsImages([]); setWsContext(""); setWsAttached([]); setWsVoice(null);
              void build(text, { mode: "plan", planApproved: true,
                requestId: failedRequestRef.current || undefined, images, audio });
            }}
            onEdit={(next) => setPendingPlan(next)}
            onCancel={() => { setPrompt(pendingPlan); setPendingPlan(null); }}
          />
        </div>
      )}
      <div className="border-t border-white/10 p-3">
        <div className="flex flex-col rounded-2xl border border-white/10 bg-white/[0.04] p-2 focus-within:border-cyan-500/50">
          <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={2}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submitBuild(prompt); }
            }}
            placeholder={generated ? "Ask for changes…" : "Describe what you want to build…"}
            aria-label="Build prompt"
            className="w-full min-w-0 resize-none bg-transparent px-2 py-1.5 text-sm text-white placeholder:text-slate-500 focus:outline-none" />
          {!!wsAttached.length && <p className="flex flex-wrap gap-1.5 px-2 pb-1">
            {wsAttached.map((a, i) => <span key={i} className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] text-slate-300">{a}</span>)}</p>}
          <div className="flex min-w-0 flex-wrap items-center gap-1">
            <button type="button" onMouseDown={(e) => e.preventDefault()}
              onClick={() => wsFileRef.current?.click()} aria-label="Attach"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-slate-300 hover:bg-white/10 hover:text-white">
              <Paperclip className="h-5 w-5" /></button>
            <input ref={wsFileRef} type="file" className="hidden" aria-label="Attach file"
              accept="image/*,.zip,.html,.htm,.txt,.md,.csv,.json,.js,.ts,.css"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) void attachWs(f); e.target.value = ""; }} />
            <BuildModeSelect value={buildMode} onChange={chooseBuildMode} />
            <BuildCreditIndicator />
            <span className="min-w-0 flex-1" />
            <button type="button" onClick={() => void toggleWsVoice()}
              aria-label={wsRecording ? "Stop recording" : "Record voice note"}
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full hover:bg-white/10 ${wsRecording ? "text-red-400" : "text-slate-300 hover:text-white"}`}>
              {wsRecording ? <Square className="h-5 w-5" /> : <Mic className="h-5 w-5" />}</button>
            {wsRecording && <span className="text-xs text-red-300">Recording…</span>}
            <button disabled={building || (!prompt.trim() && !wsVoice)}
              onClick={() => submitBuild(prompt)}
              aria-label="Build"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-cyan-500 text-white hover:bg-cyan-400 disabled:opacity-50">
              {building ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}</button>
          </div>
        </div>
      </div>
    </div>
  );

  const previewPanel = (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-1 border-b border-white/10 px-3 py-2">
        {([["mobile", Smartphone], ["tablet", Tablet], ["desktop", Monitor]] as const).map(([d, Icon]) => (
          <button key={d} onClick={() => setDevice(d)} aria-label={`${d} preview`}
            className={`rounded-full p-2 ${device === d ? "bg-white text-black" : "text-slate-400 hover:bg-white/10 hover:text-white"}`}>
            <Icon className="h-4 w-4" /></button>))}
        <span className="ml-1 hidden text-[11px] capitalize text-slate-500 sm:inline">{device}</span>
        <span className="ml-auto flex gap-1">
          <button onClick={() => setRefresh((n) => n + 1)} aria-label="Refresh preview"
            className="rounded-full p-2 text-slate-400 hover:bg-white/10 hover:text-white"><RefreshCw className="h-4 w-4" /></button>
          <button onClick={() => void previewRef.current?.requestFullscreen?.()} aria-label="Fullscreen preview"
            className="rounded-full p-2 text-slate-400 hover:bg-white/10 hover:text-white"><Maximize className="h-4 w-4" /></button>
        </span>
      </div>
      <div ref={previewRef} className="flex min-h-0 flex-1 justify-center overflow-auto bg-[#111]">
        {generated ? (
          <iframe key={refresh} title={project.title} sandbox="allow-scripts" srcDoc={project.html}
            style={{ width: device === "mobile" ? 390 : device === "tablet" ? 768 : "100%",
              maxWidth: "100%", height: "100%", minHeight: 420 }}
            className="bg-white" />
        ) : (
          <div className="flex max-w-sm flex-col items-center justify-center p-8 text-center">
            <ImageIcon className="h-10 w-10 text-slate-600" />
            <p className="mt-3 text-sm font-medium text-white">No preview yet</p>
            <p className="mt-1 text-[13px] text-slate-400">This app has not been generated. Describe it in Chat and press Build - the real preview appears here.</p>
          </div>)}
      </div>
    </div>
  );

  const codePanel = (
    <div className="flex min-h-0 flex-1 flex-col">
      {generated && files ? <>
        <div className="flex gap-1 border-b border-white/10 px-3 pt-2">
          {Object.keys(fileText).map((name) => (
            <button key={name} onClick={() => setCodeFile(name)}
              className={`rounded-t-lg px-3 py-1.5 font-mono text-[11px] ${codeFile === name ? "bg-white/10 text-white" : "text-slate-400 hover:text-white"}`}>{name}</button>))}
        </div>
        <pre className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap break-all p-4 font-mono text-[11px] leading-relaxed text-slate-300">{fileText[codeFile]}</pre>
        <details className="border-t border-white/10 p-3">
          <summary className="cursor-pointer text-xs font-medium text-slate-300">Edit full HTML (previous version saved first)</summary>
          <textarea value={editHtml ?? project.html ?? ""} onChange={(e) => setEditHtml(e.target.value)}
            spellCheck={false} aria-label="Edit HTML"
            className="mt-2 h-44 w-full rounded-lg border border-white/10 bg-[#111] p-2.5 font-mono text-[11px] text-slate-200" />
          <button className="mt-2 rounded-full bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-cyan-400"
            onClick={async () => {
              const res = await apiFetch(`/api/build/projects/${projectId}`, {
                method: "PUT", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ html: editHtml ?? project.html }) });
              const data = await res.json().catch(() => null);
              if (res.ok) { setEditHtml(null); await load(); setNote("Saved - preview updated."); }
              else setNote(detailText(data));
            }}>Save HTML</button>
        </details>
      </> : <p className="p-8 text-center text-sm text-slate-500">No source files yet - build the app first.</p>}
    </div>
  );

  const filesPanel = (
    <div className="min-h-0 flex-1 overflow-y-auto p-4">
      {generated ? <>
        <ul className="space-y-1 font-mono text-[12px] text-slate-300">
          {["index.html", "styles.css", "app.js", "README.md",
            ...Object.keys(project.backend?.files || {}),
            "render.yaml", "vercel.json", "netlify.toml", "DEPLOY.md"]
            .map((n) => <li key={n} className="rounded bg-white/5 px-2.5 py-1.5">{n}</li>)}
        </ul>
        <p className="mt-3 text-[12px] text-slate-500">Static preview here; backend files in the ZIP run on your own host - Kodra does not claim a hosted full-stack runtime.</p>
      </> : <p className="py-8 text-center text-sm text-slate-500">No files yet - build the app first.</p>}
    </div>
  );

  const rightPanel = tab === "code" ? codePanel : tab === "files" ? filesPanel : previewPanel;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Toolbar */}
      <div className="flex shrink-0 items-center gap-2 border-b border-white/10 px-3 py-2">
        <button onClick={onBack} className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-slate-300 hover:bg-white/10 hover:text-white">
          <ArrowLeft className="h-4 w-4" /> <span className="hidden sm:inline">My Apps</span></button>
        <span className="min-w-0 flex-1 truncate text-[15px] font-medium text-white">{project.title}</span>
        <span className="hidden shrink-0 rounded-full bg-white/10 px-2.5 py-1 text-[11px] text-slate-300 sm:inline">
          {building ? "Building" : LIFECYCLE_LABEL[project.status || "not_started"] || project.status}
          {generated ? " · Saved" : ""}</span>
        <button disabled={!generated} title={generated ? "Publish" : "Build this app first, then publish"}
          onClick={() => setPublishOpen(true)}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-cyan-500 px-3.5 py-1.5 text-[13px] font-semibold text-white hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-40">
          <Globe className="h-3.5 w-3.5" /> {project.published ? "Deployment" : "Publish"}</button>
        <div className="relative shrink-0">
          <button onClick={() => setMenuOpen(!menuOpen)} aria-label="App settings menu"
            className="rounded-full p-2 text-slate-400 hover:bg-white/10 hover:text-white"><MoreVertical className="h-4 w-4" /></button>
          {menuOpen && (
            <div className="absolute right-0 top-full z-30 mt-1 w-52 overflow-hidden rounded-xl border border-white/10 bg-[#242424] py-1.5 shadow-xl">
              <button disabled={!generated} className="flex w-full items-center gap-2 px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10 disabled:opacity-40"
                onClick={() => { setMenuOpen(false);
                  download(`${project.title}.zip`, new Blob([projectZip(project.title, project.html || "", project.backend) as BlobPart], { type: "application/zip" })); }}>
                <FileArchive className="h-3.5 w-3.5" /> Export ZIP</button>
              <button disabled={!generated} className="flex w-full items-center gap-2 px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10 disabled:opacity-40"
                onClick={() => { setMenuOpen(false);
                  download("index.html", new Blob([project.html || ""], { type: "text/html" })); }}>
                <Download className="h-3.5 w-3.5" /> Export HTML</button>
              <button className="flex w-full items-center gap-2 px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10"
                onClick={async () => { setMenuOpen(false);
                  const next = window.prompt("Rename app", project.title);
                  if (!next?.trim()) return;
                  await apiFetch(`/api/build/projects/${projectId}/rename`, {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ title: next.trim() }) });
                  await load(); }}>
                <Pencil className="h-3.5 w-3.5" /> Rename</button>
            </div>)}
        </div>
      </div>
      {!generated && <p className="shrink-0 bg-white/[0.03] px-4 py-2 text-[12px] text-slate-400">
        Publish unlocks after the first successful build.</p>}

      {/* Mobile tabs */}
      <div className="flex shrink-0 gap-1 border-b border-white/10 px-3 py-1.5 lg:hidden" role="tablist" aria-label="Workspace">
        {(["chat", "preview", "code", "files"] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`rounded-full px-3.5 py-1.5 text-[13px] capitalize ${tab === t ? "bg-white font-semibold text-black" : "text-slate-400 hover:bg-white/10"}`}>{t}</button>))}
      </div>
      <div className="flex min-h-0 flex-1 lg:hidden">
        {tab === "chat" ? chatPanel : rightPanel}
      </div>

      {/* Desktop split, resizable */}
      <div className="hidden min-h-0 flex-1 lg:flex">
        <div style={{ width: `${split}%` }} className="flex min-w-0 flex-col border-r border-white/10">{chatPanel}</div>
        <div role="separator" aria-label="Resize panels"
          className="w-1.5 shrink-0 cursor-col-resize bg-white/5 hover:bg-cyan-500/40"
          onMouseDown={(e) => {
            const startX = e.clientX; const start = split;
            const move = (ev: MouseEvent) => setSplit(Math.min(65, Math.max(25,
              start + ((ev.clientX - startX) / window.innerWidth) * 100)));
            const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
            window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
          }} />
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex shrink-0 gap-1 border-b border-white/10 px-3 py-1.5" role="tablist" aria-label="Workspace panels">
            {(["preview", "code", "files"] as const).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                className={`rounded-full px-3.5 py-1.5 text-[13px] capitalize ${tab === t ? "bg-white font-semibold text-black" : "text-slate-400 hover:bg-white/10"}`}>{t}</button>))}
          </div>
          {rightPanel}
        </div>
      </div>

      {publishOpen && generated && (
        <PublishDialog project={project} onClose={() => setPublishOpen(false)}
          onChanged={() => void load()} />)}
    </div>
  );
};
