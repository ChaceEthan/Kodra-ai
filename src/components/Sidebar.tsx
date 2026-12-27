import React, { useEffect, useState } from "react";
import { Archive, ArchiveRestore, Code2, Copy, FolderOpen, Globe, GitPullRequest, LogIn, LogOut, MessageSquarePlus, Pencil, Search, Settings, Trash2, Upload, X } from "lucide-react";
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
  onLogout,
  onClose,
}) => {
  const [query, setQuery] = useState("");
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
    (c) => c.entries.length > 0 && c.title.toLowerCase().includes(query.trim().toLowerCase()),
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
        {developerMode && (
          <span className="text-[11px] text-slate-500">{paramCount} params</span>
        )}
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
                  <button
                    onClick={() => onDeleteConversation(c.id)}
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

        {/* My projects (Build mode) */}
        {user && (
          <>
            <p className="flex items-center gap-1.5 px-3 pt-5 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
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

        {/* Tools */}
        <p className="px-3 pt-5 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Tools
        </p>
        <ul className="space-y-0.5 pb-3">
          <li>
            <button
              onClick={onFixRepo}
              className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm text-slate-300 transition-colors hover:bg-white/5"
            >
              <GitPullRequest className="h-[18px] w-[18px] shrink-0 text-cyan-400" />
              <span className="min-w-0">
                <span className="block truncate">Fix a GitHub repo</span>
                <span className="block truncate text-[11px] text-slate-500">
                  Right in this chat — get a PR
                </span>
              </span>
            </button>
          </li>
          {visibleTools(developerMode).map((tool) => {
            const Icon = tool.icon;
            const active = activeView === tool.id;
            return (
              <li key={tool.id}>
                <button
                  onClick={() => onOpenTool(tool.id)}
                  className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm transition-colors ${
                    active ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5"
                  }`}
                >
                  <Icon className={`h-[18px] w-[18px] shrink-0 ${active ? "text-cyan-400" : "text-slate-400"}`} />
                  <span className="min-w-0">
                    <span className="flex items-center gap-1.5">
                      <span className="truncate">{tool.label}</span>
                      {tool.developerOnly && (
                        <span className="shrink-0 rounded bg-cyan-500/15 px-1 py-px text-[9px] font-semibold uppercase tracking-wide text-cyan-300">
                          Dev
                        </span>
                      )}
                    </span>
                    <span className="block truncate text-[11px] text-slate-500">{tool.hint}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      {/* Settings: account, email verification, password */}
      <div className="border-t border-white/10 px-3 py-2">
        <button
          onClick={onOpenSettings}
          aria-current={activeView === "settings" ? "page" : undefined}
          className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm transition-colors ${
            activeView === "settings" ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5"
          }`}
        >
          <Settings className={`h-[18px] w-[18px] shrink-0 ${activeView === "settings" ? "text-cyan-400" : "text-slate-400"}`} />
          <span className="min-w-0 flex-1">
            <span className="block truncate">Settings</span>
            <span className="block truncate text-[11px] text-slate-500">
              Account, email, password
            </span>
          </span>
          {user && user.email_verified === false && (
            <span
              aria-label="Email not verified"
              title="Email not verified — open Settings"
              className="h-2 w-2 shrink-0 rounded-full bg-amber-400"
            />
          )}
        </button>
      </div>

      {/* Account: Kodra subscription (app) vs Kodra API plan */}
      <div className="border-t border-white/10 px-3 py-2.5">
        {user ? (
          <div className="rounded-xl bg-white/5 px-3 py-2.5">
            <button
              type="button"
              onClick={onOpenSettings}
              title="Account settings"
              className="block max-w-full truncate text-left text-sm font-medium text-white hover:text-cyan-200"
            >
              {user.email}
            </button>
            <p className="mt-1 flex flex-wrap gap-1.5 text-[11px]">
              <button
                type="button"
                onClick={() => onOpenBilling("app")}
                aria-label={`Kodra ${planLabel(user.app_plan)} plan — open Billing for the Kodra app`}
                title="Billing — Kodra app"
                className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-semibold text-cyan-300 transition-colors hover:bg-cyan-500/20 hover:text-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              >
                Kodra {planLabel(user.app_plan)}
              </button>
              <button
                type="button"
                onClick={() => onOpenBilling("api")}
                aria-label={`API ${planLabel(user.api_plan)} plan — open API billing for the Kodra API`}
                title="API billing — Kodra API"
                className="rounded-full border border-slate-600 bg-slate-800 px-2 py-0.5 font-semibold text-slate-300 transition-colors hover:bg-slate-700 hover:text-white focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              >
                API {planLabel(user.api_plan)}
              </button>
            </p>
            {user.credits && (
              <p className="mt-2 text-[11px] text-slate-400">
                <span className="font-semibold text-cyan-300">
                  {user.credits.credits_remaining.toLocaleString()}
                </span>{" "}
                / {user.credits.credits_total.toLocaleString()} credits
                left this month
              </p>
            )}
            <button
              onClick={onLogout}
              className="mt-2 flex items-center gap-2 rounded-lg px-1 py-1 text-[13px] text-slate-400 transition-colors hover:text-white"
            >
              <LogOut className="h-4 w-4" /> Log out
            </button>
          </div>
        ) : (
          <button
            onClick={onOpenAccount}
            className="flex w-full items-center gap-2.5 rounded-xl bg-cyan-600 px-3 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-cyan-500"
          >
            <LogIn className="h-[18px] w-[18px] shrink-0" />
            Log in / Create account
          </button>
        )}
      </div>

      <nav aria-label="Kodra pages" className="flex flex-wrap gap-x-3 gap-y-1 border-t border-white/10 px-4 py-2.5 text-[11px] text-slate-500">
        {[["Pricing", "/pricing"], ["Terms", "/terms"], ["Privacy", "/privacy"], ["Refunds", "/refund"], ["Support", "/support"], ["Contact", "/contact"]].map(([label, href]) => (
          <a
            key={href}
            href={href}
            onClick={(e) => {
              if (!onNavigate || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
              e.preventDefault();
              onNavigate(href);
            }}
            className="hover:text-slate-200"
          >
            {label}
          </a>
        ))}
      </nav>

      {/* Footer: Developer mode toggle, admin only — normal users
          do not see it (or the dev status) at all. */}
      {showDeveloperMode && (
      <div className="border-t border-white/10 px-3 py-2.5">
        {developerMode && (
          <p className="flex items-center gap-2 px-2 pb-2 text-[11px] text-slate-500">
            <span className={`h-1.5 w-1.5 rounded-full ${backendConnected ? "bg-emerald-400" : "bg-slate-600"}`} />
            Backend {backendConnected ? "connected" : "offline"}
            <span className={`ml-2 h-1.5 w-1.5 rounded-full ${checkpointLoaded ? "bg-emerald-400" : "bg-slate-600"}`} />
            Checkpoint {checkpointLoaded ? "loaded" : "not loaded"}
          </p>
        )}
        <button
          onClick={onToggleDeveloperMode}
          disabled={developerModeBusy}
          aria-pressed={developerMode}
          className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-300 transition-colors hover:bg-white/5 disabled:opacity-50"
        >
          <Code2 className={`h-[18px] w-[18px] shrink-0 ${developerMode ? "text-cyan-400" : "text-slate-500"}`} />
          <span className="flex-1 text-left">
            Developer mode
            <span className="block text-[11px] text-slate-500">
              {developerModeBusy
                ? "Checking key…"
                : developerMode
                  ? "Developer tools visible"
                  : "Admin only"}
            </span>
          </span>
          <span
            className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${
              developerMode ? "bg-cyan-500" : "bg-white/15"
            }`}
          >
            <span
              className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all ${
                developerMode ? "left-[18px]" : "left-0.5"
              }`}
            />
          </span>
        </button>
      </div>
      )}
    </div>
  );
};
