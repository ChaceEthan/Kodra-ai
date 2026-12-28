import React, { useEffect, useState } from "react";
import { BookOpen, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, FolderOpen, HelpCircle, History, KeyRound, LayoutGrid, LogIn, LogOut, MessageSquarePlus, Play, Plus, Search, Settings, User, Wallet, X } from "lucide-react";
import { planLabel, type KodraUser } from "../account";
import type { BillingSection } from "../tools";
import { KodraLogo } from "./KodraLogo";
import type { Conversation } from "../conversations";
import { profileInitials } from "../preferences";
import { useAvatar } from "../avatar";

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
  /** Open the My projects page (Build projects live there, not in the sidebar). */
  onOpenProjects?: () => void;
  /** Studio navigation (PR #101): new-app, my-apps, gallery,
   *  api-projects, api-keys, api-usage, docs, billing, playground. */
  onOpenStudio?: (view: string) => void;
  /** Open the canonical History page (optionally searching). */
  onOpenHistory?: () => void;
  onLogout: () => void;
  /** Saved profile name (Settings > Profile); syncs name + initials. */
  profileName?: string;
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
  onOpenProjects,
  onOpenStudio,
  onOpenHistory,
  onLogout,
  profileName,
  onClose,
}) => {
  const [accountOpen, setAccountOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [consoleOpen, setConsoleOpen] = useState(true);
  const avatarUri = useAvatar(user?.id || null, user?.has_avatar, user?.avatar_updated_at);


  return (
    <div className={`flex h-full flex-col bg-[#171717] text-slate-200 ${collapsed ? "w-[68px]" : "w-72"}`}>
      {/* Brand */}
      <div className="flex items-center gap-2.5 px-4 pt-4 pb-2">
        <KodraLogo className="h-7 w-7" />
        {!collapsed && <span className="text-[15px] font-semibold tracking-tight text-white">Kodra</span>}
        <button onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="ml-auto hidden rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-white lg:block">
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}</button>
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

      {/* New Chat + Search Chats, immediately below the logo (PR #105).
          New Chat opens a clean Ask draft: no database row, no
          credits, no app/API project until the first message. */}
      <div className="space-y-0.5 px-3 pt-1">
        <button onClick={onNewChat} title="New Chat"
          className={`flex w-full items-center gap-2.5 rounded-xl bg-cyan-600/15 px-3 py-2.5 text-sm font-semibold text-white hover:bg-cyan-600/25 ${collapsed ? "justify-center" : ""}`}>
          <MessageSquarePlus className="h-[18px] w-[18px] shrink-0 text-cyan-400" />
          {!collapsed && "New Chat"}
        </button>
        <button onClick={() => (onOpenHistory ? onOpenHistory()
              : onOpenStudio?.("history"))} title="Search Chats"
          className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-300 hover:bg-white/5 ${collapsed ? "justify-center" : ""}`}>
          <Search className="h-[18px] w-[18px] shrink-0 text-slate-400" />
          {!collapsed && "Search Chats"}
        </button>
      </div>

      {/* One canonical navigation (PR #105): EXPLORE / BUILD /
          DEVELOPERS (once, console collapsible) / MANAGE. */}
      <nav aria-label="Kodra" className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 pt-3">
        {([
          ["EXPLORE", [["Playground", Play, () => onOpenStudio ? onOpenStudio("playground") : onNewChat()],
                       ["History", History, () => onOpenHistory ? onOpenHistory()
                          : onOpenStudio?.("history")]]],
          ["BUILD", [["New App", Plus, () => onOpenStudio ? onOpenStudio("new-app") : onNewChat()],
                     ["My Apps", FolderOpen, () => (onOpenProjects ? onOpenProjects() : onNewChat())],
                     ["Gallery", LayoutGrid, () => onOpenStudio ? onOpenStudio("gallery") : onOpenTemplates?.()]]],
        ] as [string, [string, any, () => void][]][]).map(([section, items]) => (
          <div key={section}>
            {!collapsed && <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{section}</p>}
            <div className="space-y-0.5">
              {items.map(([label, Icon, fn]) => (
                <button key={label} onClick={fn} title={label}
                  aria-current={activeView === label.toLowerCase().replace(/ /g, "-") ? "page" : undefined}
                  className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm hover:bg-white/5 ${collapsed ? "justify-center" : ""} ${
                    label === "New App" ? "font-medium text-white" : "text-slate-300"}`}>
                  <Icon className={`h-[18px] w-[18px] shrink-0 ${label === "New App" ? "text-cyan-400" : "text-slate-400"}`} />
                  {!collapsed && label}
                </button>))}
            </div>
          </div>))}
        <div>
          {!collapsed && <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Developers</p>}
          <button onClick={() => setConsoleOpen(!consoleOpen)} aria-expanded={consoleOpen}
            title="Developer Console"
            className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-300 hover:bg-white/5 ${collapsed ? "justify-center" : ""}`}>
            <KeyRound className="h-[18px] w-[18px] shrink-0 text-slate-400" />
            {!collapsed && <span className="flex-1 text-left">Developer Console</span>}
            {!collapsed && <ChevronDown className={`h-4 w-4 text-slate-500 transition-transform ${consoleOpen ? "" : "-rotate-90"}`} />}
          </button>
          {consoleOpen && !collapsed && (
            <div className="ml-4 space-y-0.5 border-l border-white/10 pl-2">
              {[["Overview", "dev-overview"], ["API Projects", "api-projects"],
                ["API Keys", "api-keys"], ["Usage & Logs", "api-usage"],
                ["Models", "dev-models"], ["API Playground", "dev-playground"]].map(([label, view]) => (
                <button key={view} onClick={() => onOpenStudio ? onOpenStudio(view) : onOpenBilling("api")}
                  className="flex w-full items-center rounded-xl px-3 py-1.5 text-left text-[13px] text-slate-400 hover:bg-white/5 hover:text-white">
                  {label}</button>))}
            </div>)}
          <button onClick={() => onOpenStudio ? onOpenStudio("docs") : onOpenBilling("api")}
            title="Documentation"
            className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-300 hover:bg-white/5 ${collapsed ? "justify-center" : ""}`}>
            <BookOpen className="h-[18px] w-[18px] shrink-0 text-slate-400" />
            {!collapsed && "Documentation"}
          </button>
        </div>
        <div>
          {!collapsed && <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Manage</p>}
          <div className="space-y-0.5">
            <button onClick={() => onOpenBilling("app")} title="Billing"
              className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-300 hover:bg-white/5 ${collapsed ? "justify-center" : ""}`}>
              <Wallet className="h-[18px] w-[18px] shrink-0 text-slate-400" />
              {!collapsed && "Billing"}
            </button>
            <button onClick={onOpenSettings} title="Settings"
              className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-300 hover:bg-white/5 ${collapsed ? "justify-center" : ""}`}>
              <Settings className="h-[18px] w-[18px] shrink-0 text-slate-400" />
              {!collapsed && "Settings"}
            </button>
          </div>
        </div>
      </nav>

      {/* Help, Settings, account menu. Diagnostics, billing details
          and Developer mode live in Settings, not the sidebar. */}
      <div className="border-t border-white/10 px-3 py-2">
        {!collapsed && <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Account</p>}
        <button onClick={() => onNavigate?.("/support")}
          className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm text-slate-300 hover:bg-white/5">
          <HelpCircle className="h-[18px] w-[18px] shrink-0 text-slate-400" /> {!collapsed && "Help & Support"}
        </button>
        {user && user.email_verified === false && !collapsed && (
          <button onClick={onOpenSettings} className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-[13px] text-amber-300 hover:bg-white/5">
            <span className="h-2 w-2 rounded-full bg-amber-400" /> Verify your email</button>)}
        {user ? (
          <div className="relative mt-1">
            {accountOpen && (
              <div className="absolute bottom-full left-0 right-0 mb-2 rounded-2xl border border-white/10 bg-[#242424] p-1.5 shadow-2xl">
                <div className="flex items-center gap-2.5 px-3 py-2.5">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-full bg-cyan-600/30 text-xs font-bold text-cyan-200">
                    {avatarUri ? <img src={avatarUri} alt="" className="h-full w-full object-cover" />
                      : profileInitials(profileName || user.preferences?.display_name || "", user.email)}</span>
                  <span className="min-w-0"><span className="block truncate text-sm font-medium text-white">{profileName || user.preferences?.display_name || "My account"}</span>
                  <span className="block truncate text-[11px] text-slate-500">{user.email}</span></span>
                </div>
                {[["My Account", "profile"], ["Settings", "general"]].map(([label, sec]) => (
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
              <span className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-full bg-cyan-600/30 text-xs font-bold text-cyan-200">
                {avatarUri ? <img src={avatarUri} alt="" className="h-full w-full object-cover" />
                  : profileInitials(profileName || user.preferences?.display_name || "", user.email)}</span>
              {!collapsed && <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-white">{profileName || user.preferences?.display_name || "My account"}</span>
                <span className="block truncate text-[11px] text-slate-500">Kodra {planLabel(user.app_plan)}</span>
              </span>}
              {!collapsed && <ChevronUp className={`h-4 w-4 text-slate-400 transition-transform ${accountOpen ? "" : "rotate-180"}`} />}
            </button>
          </div>
        ) : (
          <button onClick={onOpenAccount}
            className="mt-1 flex w-full items-center gap-2.5 rounded-xl bg-cyan-600 px-3 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500">
            <LogIn className="h-[18px] w-[18px] shrink-0" /> {!collapsed && "Log in / Create account"}
          </button>
        )}
      </div>
    </div>
  );
};
