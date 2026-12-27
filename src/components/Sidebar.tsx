import React, { useEffect, useState } from "react";
import { Archive, ArchiveRestore, ChevronUp, Code2, Copy, FolderOpen, Globe, GitPullRequest, HelpCircle, LayoutGrid, LogIn, LogOut, MessageSquarePlus, Pencil, Search, Settings, Trash2, Upload, User, X } from "lucide-react";
import { apiFetch } from "../api";
import { planLabel, type KodraUser } from "../account";
import { visibleTools, type BillingSection } from "../tools";
import { KodraLogo } from "./KodraLogo";
import type { Conversation } from "../conversations";

interface SidebarProps {
  conversations: Conversation[];
  activeConversationId: string | null;
  activeView: string; // "chat" or a tool id
  paramCount: string;
  backendConnected?: boolean;
  checkpointLoaded?: boolean;
  developerMode: boolean;
  /** Admin only: normal users never see the Developer mode toggle. */
  showDeveloperMode?: boolean;
  developerModeBusy?: boolean;
  onToggleDeveloperMode: () => void;
  onNewChat: () => void;
  onSelectConversation: (id: string) => void;
  onRenameConversation: (id: string, title: string) => void;
  onDeleteConversation: (id: string) => void;
  onOpenTool: (id: string) => void;
  /** Open the chat with the GitHub repo picker attached (no separate page). */
  onFixRepo: () => void;
  /** Open a saved Build project in the chat (Build mode). */
  onOpenProject: (id: string) => void;
  /** Open Billing & API scrolled to the app or API billing section. */
  onOpenBilling: (section: BillingSection) => void;
  /** Open Settings (account, email verification, password, logout). */
  onOpenSettings: () => void;
  user: KodraUser | null;
  onOpenAccount: () => void;
  onNavigate?: (path: string) => void;
  onOpenTemplates?: () => void;
  onArchiveConversation?: (id: string, archived: boolean) => void;
  onOpenSettingsSection?: (section: string) => void;
  onLogout: () => void;
  onClose?: () => void; // mobile drawer
}

export const Sidebar: React.FC<SidebarProps> = ({
  conversations,
  activeConversationId,
  activeView,
  paramCount,
  backendConnected,
  checkpointLoaded,
  developerMode,
  showDeveloperMode,
  developerModeBusy,
  onToggleDeveloperMode,
  onNewChat,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onOpenTool,
  onFixRepo,
  onOpenProject,
  onOpenBilling,
  onOpenSettings,
  user,
  onOpenAccount,
  onNavigate,
  onOpenTemplates,
  onArchiveConversation,
  onOpenSettingsSection,
  onLogout,
  onClose,
}) => {
  const [query, setQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  // Build projects live here in the menu (Isaac 2026-12-27), not as
  // a chip above the composer.
  const [projects, setProjects] = useState<
    Array<{ id: string; title: string; published?: boolean;
            archived?: boolean }>>([]);
  const [importNote, setImportNote] = useState<string | null>(null);
  const [projectsNote, setProjectsNote] = useState<string | null>(null);
  useEffect(() => {
    if (!user) { setProjects([]); setProjectsNote(null); return; }
    let cancelled = false;
    apiFetch("/api/build/projects")
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (cancelled) return;
        if (!res.ok) { setProjects([]); return; }
        setProjects(data.projects || []);
        setProjectsNote((data.projects || []).length
          ? null : "No projects yet - use Build mode to create one.");
      })
      .catch(() => { if (!cancelled) setProjectsNote("Couldn't load projects."); });
    return () => { cancelled = true; };
  }, [user]);
  const deleteProject = async (id: string) => {
    try {
      await apiFetch(`/api/build/projects/${id}`, { method: "DELETE" });
      setProjects((prev) => prev.filter((pr) => pr.id !== id));
    } catch { /* ignore */ }
  };
  // Phase 08 dashboard actions: duplicate / rename / archive,
  // plus .html import (read locally, secret-scanned server-side).
  const projectAction = async (id: string, action: string,
                               body?: Record<string, unknown>) => {
    try {
      const res = await apiFetch(`/api/build/projects/${id}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) {
        setImportNote(typeof data?.detail === "string"
          ? data.detail : "That did not work - try again.");
        return;
      }
      setImportNote(null);
      if (action === "duplicate") {
        setProjects((prev) => [data.project, ...prev]);
      } else {
        setProjects((prev) => prev.map((pr) =>
          pr.id === id ? { ...pr, ...data.project } : pr));
      }
    } catch { setImportNote("That did not work - try again."); }
  };
  const renameProject = (pr: { id: string; title: string }) => {
    const title = window.prompt("Rename project", pr.title);
    if (title && title.trim()) void projectAction(pr.id, "rename", { title: title.trim() });
  };
  const importHtml = async (file: File) => {
    if (file.size > 1_000_000) {
      setImportNote("File is larger than 1 MB - import a single HTML file under 1 MB.");
      return;
    }
    try {
      const html = await file.text();
      const res = await apiFetch("/api/build/projects/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, html }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) {
        setImportNote(typeof data?.detail === "string"
          ? data.detail : "Import failed - try another .html file.");
        return;
      }
      setImportNote(null);
      setProjectsNote(null);
      setProjects((prev) => [data.project, ...prev]);
      onOpenProject(data.project.id);
    } catch { setImportNote("Import failed - try again."); }
  };
  const visible = conversations.filter(
    (c) => c.entries.length > 0 && Boolean(c.archived) === showArchived &&
      c.title.toLowerCase().includes(query.trim().toLowerCase()),
  );

  const rename = (c: Conversation) => {
    const title = window.prompt("Rename chat", c.title);
    if (title && title.trim()) onRenameConversation(c.id, title.trim());
  };

  return (
    <div className="flex h-full w-72 flex-col bg-[#171717] text-slate-200">
      {/* Brand */}
      <div className="flex items-center gap-2.5 px-4 pt-4 pb-2">
        <KodraLogo className="h-7 w-7" />
        <span className="text-[15px] font-semibold tracking-tight text-white">Kodra</span>
        {onClose && (
          <button
            onClick={onClose}
            aria-label="Close menu"
            className="ml-auto rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-white lg:hidden"
          >
            <X className="h-5 w-5" />
          </button>
        )}
      </div>

      {/* New chat + search */}
      <div className="space-y-1 px-3 pt-2">
        <button
          onClick={onNewChat}
          className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium text-white transition-colors hover:bg-white/10"
        >
          <MessageSquarePlus className="h-[18px] w-[18px] text-cyan-400" />
          New chat
        </button>
        <label className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-400 focus-within:bg-white/5">
          <Search className="h-[18px] w-[18px] shrink-0" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search chats"
            className="w-full bg-transparent text-slate-200 placeholder:text-slate-500 focus:outline-none"
          />
        </label>
      </div>


      <nav aria-label="Kodra" className="space-y-0.5 px-3 pt-1">
        {[
          ["My projects", FolderOpen, () => document.getElementById("kodra-my-projects")?.scrollIntoView({behavior:"smooth"})],
          ["Template library", LayoutGrid, () => (onOpenTemplates ? onOpenTemplates() : onNewChat())],
          ["Repositories", GitPullRequest, onFixRepo],
          ["Developer platform", Code2, () => onOpenBilling("api")],
        ].map(([label, Icon, fn]: any) => (
          <button key={label} onClick={fn} className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-300 hover:bg-white/5">
            <Icon className="h-[18px] w-[18px] text-slate-400" />{label}
          </button>
        ))}
      </nav>
      {/* Chat history */}
      <div className="mt-3 min-h-0 flex-1 overflow-y-auto px-3">
        <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Chats
        </p>
        {visible.length === 0 && (
          <p className="px-3 py-2 text-[13px] text-slate-500">
            {conversations.length === 0 ? "No chats yet. Start one above." : "No matches."}
          </p>
        )}
        <ul className="space-y-0.5">
          {visible.map((c) => {
            const active = activeView === "chat" && c.id === activeConversationId;
            return (
              <li key={c.id} className="group relative">
                <button
                  onClick={() => onSelectConversation(c.id)}
                  className={`w-full truncate rounded-xl px-3 py-2.5 pr-16 text-left text-sm transition-colors ${
                    active ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5"
                  }`}
                  title={c.title}
                >
                  {c.title}
                </button>
                <span className="absolute right-1.5 top-1/2 flex -translate-y-1/2 gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 max-lg:opacity-60">
                  <button
                    onClick={() => rename(c)}
                    aria-label={`Rename ${c.title}`}
                    className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-white"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </button>
                  <button onClick={() => onArchiveConversation?.(c.id, !c.archived)}
                    aria-label={`${c.archived ? "Unarchive" : "Archive"} ${c.title}`}
                    className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
                    {c.archived ? <ArchiveRestore className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                  </button>
                  <button
                    onClick={() => { if (window.confirm(`Delete chat "${c.title}"?`)) onDeleteConversation(c.id); }}
                    aria-label={`Delete ${c.title}`}
                    className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-red-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </span>
              </li>
            );
          })}
        </ul>

        <button onClick={() => setShowArchived(!showArchived)} className="px-3 py-1 text-[12px] text-slate-500 hover:text-slate-200">
          {showArchived ? "← Recent chats" : "Archived chats"}
        </button>
        {/* My projects (Build mode) */}
        {user && (
          <>
            <p id="kodra-my-projects" className="flex items-center gap-1.5 px-3 pt-5 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <FolderOpen className="h-3.5 w-3.5" /> My projects
              <label className="ml-auto inline-flex cursor-pointer items-center gap-1 rounded-full border border-white/10 px-2 py-0.5 text-[10px] font-medium normal-case tracking-normal text-slate-300 hover:text-white"
                title="Import a single .html file (max 1 MB)">
                <Upload className="h-3 w-3" /> Import HTML
                <input type="file" accept=".html,.htm,text/html" className="hidden"
                  onChange={(e) => { const f = e.target.files?.[0];
                    if (f) void importHtml(f); e.target.value = ""; }} />
              </label>
            </p>
            {importNote && (
              <p className="px-3 py-1 text-[12px] text-amber-200">{importNote}</p>
            )}
            {projectsNote && (
              <p className="px-3 py-1 text-[13px] text-slate-500">{projectsNote}</p>
            )}
            <ul className="space-y-0.5">
              {projects.map((pr) => (
                <li key={pr.id} className="group relative">
                  <button
                    onClick={() => onOpenProject(pr.id)}
                    className="flex w-full items-center gap-1.5 truncate rounded-xl px-3 py-2.5 pr-28 text-left text-sm text-slate-300 transition-colors hover:bg-white/5"
                    title={pr.title}
                  >
                    <span className={`min-w-0 flex-1 truncate ${pr.archived ? "text-slate-500 line-through" : ""}`}>{pr.title}</span>
                    {pr.archived && (
                      <span className="shrink-0 rounded bg-white/10 px-1 text-[9px] uppercase text-slate-400">Archived</span>
                    )}
                    {pr.published && (
                      <Globe className="h-3.5 w-3.5 shrink-0 text-cyan-300" aria-label="Published" />
                    )}
                  </button>
                  <span className="absolute right-1.5 top-1/2 flex -translate-y-1/2 gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 max-lg:opacity-60">
                    <button onClick={() => renameProject(pr)}
                      aria-label={`Rename ${pr.title}`} title="Rename"
                      className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button onClick={() => void projectAction(pr.id, "duplicate")}
                      aria-label={`Duplicate ${pr.title}`} title="Duplicate"
                      className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
                      <Copy className="h-3.5 w-3.5" />
                    </button>
                    <button onClick={() => void projectAction(pr.id, "archive", { archived: !pr.archived })}
                      aria-label={`${pr.archived ? "Unarchive" : "Archive"} ${pr.title}`}
                      title={pr.archived ? "Unarchive" : "Archive (takes published site offline)"}
                      className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
                      {pr.archived ? <ArchiveRestore className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                    </button>
                    <button onClick={() => deleteProject(pr.id)}
                      aria-label={`Delete ${pr.title}`} title="Delete"
                      className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-red-300">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}

      </div>

      {/* Help, Settings, account menu. Diagnostics, billing details
          and Developer mode live in Settings, not the sidebar. */}
      <div className="border-t border-white/10 px-3 py-2">
        <button onClick={() => onNavigate?.("/support")}
          className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm text-slate-300 hover:bg-white/5">
          <HelpCircle className="h-[18px] w-[18px] text-slate-400" /> Help &amp; Support
        </button>
        <button onClick={onOpenSettings}
          aria-current={activeView === "settings" ? "page" : undefined}
          className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm ${activeView === "settings" ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5"}`}>
          <Settings className="h-[18px] w-[18px] text-slate-400" /> Settings
          {user && user.email_verified === false && (
            <span aria-label="Email not verified" title="Email not verified — open Settings"
              className="ml-auto h-2 w-2 rounded-full bg-amber-400" />)}
        </button>
        {user ? (
          <div className="relative mt-1">
            {accountOpen && (
              <div className="absolute bottom-full left-0 right-0 mb-2 rounded-2xl border border-white/10 bg-[#242424] p-1.5 shadow-2xl">
                {[["Profile", "profile"], ["Subscription", "subscription"],
                  ["Usage", "usage"], ["Settings", "general"]].map(([label, sec]) => (
                  <button key={sec} onClick={() => { setAccountOpen(false);
                      onOpenSettingsSection ? onOpenSettingsSection(sec) : onOpenSettings(); }}
                    className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm text-slate-200 hover:bg-white/10">
                    <User className="h-4 w-4 text-slate-400" />{label}
                  </button>))}
                <button onClick={onLogout}
                  className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm text-slate-200 hover:bg-white/10">
                  <LogOut className="h-4 w-4 text-slate-400" /> Log out
                </button>
              </div>)}
            <button onClick={() => setAccountOpen(!accountOpen)} aria-expanded={accountOpen}
              className="flex w-full items-center gap-2.5 rounded-2xl bg-white/5 px-3 py-2.5 text-left hover:bg-white/10">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-cyan-600/30 text-xs font-bold text-cyan-200">
                {user.email.slice(0, 2).toUpperCase()}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-white">My account</span>
                <span className="block truncate text-[11px] text-slate-500">Kodra {planLabel(user.app_plan)}</span>
              </span>
              <ChevronUp className={`h-4 w-4 text-slate-400 transition-transform ${accountOpen ? "" : "rotate-180"}`} />
            </button>
          </div>
        ) : (
          <button onClick={onOpenAccount}
            className="mt-1 flex w-full items-center gap-2.5 rounded-xl bg-cyan-600 px-3 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500">
            <LogIn className="h-[18px] w-[18px]" /> Log in / Create account
          </button>
        )}
      </div>
    </div>
  );
};
