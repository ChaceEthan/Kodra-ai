import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, Menu } from "lucide-react";
import { apiFetch, storedApiKey, storeApiKey, validateAdminKey } from "./api";
import { Sidebar } from "./components/Sidebar";
import { KodraLogo } from "./components/KodraLogo";
import { ArchitectureView } from "./components/ArchitectureView";
import { FileExplorer } from "./components/FileExplorer";
import { TokenizerWorkbench } from "./components/TokenizerWorkbench";
import { AttentionVisualizer } from "./components/AttentionVisualizer";
import { TrainingDashboard } from "./components/TrainingDashboard";
import { GenerationPlayground } from "./components/GenerationPlayground";
import { TestRunner } from "./components/TestRunner";
import { AgentChat, type AgentMode, type EntriesUpdate } from "./components/AgentChat";
import { ApiPage } from "./components/ApiPage";
import { SettingsPage } from "./components/SettingsPage";
import { ProjectsPage } from "./components/ProjectsPage";
import { AppWorkspacePage, GalleryPage, NewAppPage } from "./components/StudioPages";
import { DeveloperConsole, type DeveloperTab } from "./components/DeveloperConsole";
import { HistoryPage } from "./components/HistoryPage";
import { AccountModal } from "./components/AccountModal";
import { ResetPasswordPage, VerifyEmailPage } from "./components/EmailAuthPages";
import { ContactPage, LandingPage, PricingPage, PrivacyPage, RefundPage, SupportPage, TermsPage, type PublicRoute } from "./components/PublicPages";
import { cachedUser, fetchMe, logout, planLabel, type KodraUser } from "./account";
import { TOOLS, isDeveloperTool, type BillingSection } from "./tools";
import { canSeeDeveloperMode, effectiveAgentMode, effectiveDeveloperMode, visibleAgentModes } from "./adminAccess";
import {
  applyEntriesUpdate,
  loadConversations,
  resolveActiveConversation,
  ownerForUser,
  type ConversationOwner,
  newConversation,
  saveActiveConversationId,
  saveConversations,
  deleteServerConversation,
  fetchServerConversation,
  fetchServerConversations,
  importLocalConversations,
  mergeServerConversations,
  syncConversation,
  type Conversation,
} from "./conversations";
import { ModelConfigUI } from "./types";
import { applyPreferences, loadLocalPreferences, saveLocalPreferences, type KodraPreferences } from "./preferences";

const DEVELOPER_MODE_STORAGE_KEY = "kodra.developerMode.v1";

function loadDeveloperMode(): boolean {
  try {
    return window.localStorage.getItem(DEVELOPER_MODE_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export default function App() {
  // Chat is the home screen; tools open on demand from the sidebar / + menu.
  const [view, setView] = useState<string>("chat");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  // Bumped to attach the GitHub repo picker inside the chat composer.
  const [attachFixSignal, setAttachFixSignal] = useState(0);
  // Sidebar "My projects" -> open that Build project in the chat.
  const [openProjectSignal, setOpenProjectSignal] =
    useState<{ id: string; nonce: number } | null>(null);
  const [mode, setMode] = useState<AgentMode>(() => loadLocalPreferences().default_mode);
  const [settingsSection, setSettingsSection] = useState("general");
  const [openTemplatesSignal, setOpenTemplatesSignal] = useState(0);
  const [seedPrompt, setSeedPrompt] = useState("");
  const [workspaceAppId, setWorkspaceAppId] = useState<string | null>(null);
  const [autoBuildPrompt, setAutoBuildPrompt] = useState<string | undefined>(undefined);
  const [developerTab, setDeveloperTab] = useState<DeveloperTab>("overview");
  useEffect(() => { applyPreferences(loadLocalPreferences()); }, []);
  // Developer tools (architecture, training, tokenizer, ...) are
  // admin-only. The toggle itself is hidden from normal users: admin
  // is decided server-side (is_admin from /api/auth/me via
  // KODRA_ADMIN_EMAILS, or a validated admin KODRA_API_KEY already
  // stored on this device). The localStorage preference alone never
  // reveals anything.
  const [developerModePreference, setDeveloperMode] =
    useState<boolean>(() => loadDeveloperMode());
  const [developerModeBusy, setDeveloperModeBusy] = useState(false);
  const [adminKeyValidated, setAdminKeyValidated] = useState(false);
  const [user, setUser] = useState<KodraUser | null>(() => cachedUser());
  const [authChecked, setAuthChecked] = useState(false);
  // Cached user does not count until /api/auth/me confirms is_admin.
  const isAdmin = canSeeDeveloperMode(
    authChecked ? user : null, adminKeyValidated);
  const developerMode = effectiveDeveloperMode(
    developerModePreference, authChecked ? user : null, adminKeyValidated);
  // Run was removed from the UI for everyone (admin included):
  // Ask / Build only. A stale Run selection falls back to Ask.
  const effectiveMode = effectiveAgentMode(mode);
  const [accountOpen, setAccountOpen] = useState(false);
  const [accountMode, setAccountMode] = useState<"login" | "signup">("login");
  const [path, setPath] = useState(() => window.location.pathname.replace(/\/+$/, "") || "/");
  // Billing & API page section targeting: Billing -> app section,
  // API -> API billing section. The signal re-scrolls on every tap,
  // even when the page is already open.
  const [billingSection, setBillingSection] = useState<BillingSection>("app");
  const [billingScrollSignal, setBillingScrollSignal] = useState(0);

  // A previously stored admin key (owner's device) also counts as
  // admin — but only after the server validates it. Normal users
  // have no stored key, so nothing is shown to them.
  useEffect(() => {
    const existing = storedApiKey();
    if (!existing) return;
    let cancelled = false;
    validateAdminKey(existing).then((verdict) => {
      if (!cancelled && verdict === true) setAdminKeyValidated(true);
    });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    fetchMe()
      .then((u) => { setUser(u);
        if (u?.preferences) { const p = { ...loadLocalPreferences(), ...u.preferences };
          saveLocalPreferences(p); setMode(p.default_mode); } })
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  useEffect(() => {
    const match = window.location.pathname.match(/^\/app\/apps\/([A-Za-z0-9-]+)/);
    if (match) { setWorkspaceAppId(match[1]); setView("workspace"); }
  }, []);
  useEffect(() => {
    const onPop = () => {
      setPath(window.location.pathname.replace(/\/+$/, "") || "/");
      const match = window.location.pathname.match(/^\/app\/apps\/([A-Za-z0-9-]+)/);
      if (match) { setWorkspaceAppId(match[1]); setView("workspace"); }
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = (next: string) => {
    if (next !== path) window.history.pushState({}, "", next);
    setPath(next);
    setSidebarOpen(false);
  };

  const openAccount = (mode: "login" | "signup" = "login") => {
    setAccountMode(mode);
    setSidebarOpen(false);
    setAccountOpen(true);
  };

  useEffect(() => {
    const titles: Record<string, string> = {
      "/": "Kodra — AI Coding Agent",
      "/app": "Kodra — AI Coding Agent",
      "/pricing": "Pricing — Kodra",
      "/terms": "Terms of Service — Kodra",
      "/privacy": "Privacy Policy — Kodra",
      "/refund": "Refund & Cancellation — Kodra",
      "/contact": "Contact — Kodra",
      "/support": "Support — Kodra",
      "/verify-email": "Verify your email — Kodra",
      "/reset-password": "Reset your password — Kodra",
    };
    document.title = titles[path] ?? titles["/"];
  }, [path]);

  // Track the visual viewport (Android Chrome browser chrome + keyboard)
  // so the shell — and the chat composer pinned to its bottom — always
  // fills exactly what is visible, with no empty area below.
  useEffect(() => {
    const vv = window.visualViewport;
    const apply = () => {
      const height = vv?.height ?? window.innerHeight;
      document.documentElement.style.setProperty("--kodra-vh", `${height}px`);
    };
    apply();
    vv?.addEventListener("resize", apply);
    vv?.addEventListener("scroll", apply);
    window.addEventListener("resize", apply);
    window.addEventListener("orientationchange", apply);
    return () => {
      vv?.removeEventListener("resize", apply);
      vv?.removeEventListener("scroll", apply);
      window.removeEventListener("resize", apply);
      window.removeEventListener("orientationchange", apply);
    };
  }, []);

  const refreshUser = async () => {
    setUser(await fetchMe());
  };

  const handleLogout = async () => {
    await logout();
    setUser(null);
  };

  // Chat history is namespaced per account: a new account on this device
  // starts fresh and never sees another account's chats.
  const [, setConversationOwner] = useState<ConversationOwner>("anon");
  const ownerRef = useRef<ConversationOwner>("anon");
  const [conversations, setConversations] = useState<Conversation[]>(() =>
    loadConversations("anon"),
  );
  // The chat area always opens clean: a fresh draft conversation that
  // only joins history once the first message is sent. Old chats live
  // in the sidebar history, never restored into view on entry/login.
  const [draftConversation, setDraftConversation] = useState<Conversation>(() =>
    newConversation(),
  );
  const [activeConversationId, setActiveConversationId] = useState<string | null>(
    () => draftConversation.id,
  );

  // Switch chat namespace whenever the logged-in account changes
  // (login, logout, account switch, first auth check).
  useEffect(() => {
    if (!authChecked) return;
    const owner = ownerForUser(user?.id);
    if (owner === ownerRef.current) return;
    ownerRef.current = owner;
    setConversationOwner(owner);
    setConversations(loadConversations(owner));
    const fresh = newConversation();
    setDraftConversation(fresh);
    setActiveConversationId(fresh.id);
    setView("chat");
  }, [authChecked, user?.id]);

  const [historySync, setHistorySync] =
    useState<"idle" | "loading" | "error">("idle");

  // Server history (PR #105): on login, recover device-local Ask
  // chats into the account (idempotent import), then merge the
  // server list in -- newest copy wins, no duplicates. This is what
  // makes History survive logout/login and other devices.
  useEffect(() => {
    if (!authChecked || !user?.id) return;
    let cancelled = false;
    setHistorySync("loading");
    (async () => {
      try {
        await importLocalConversations(loadConversations(ownerForUser(user.id)));
        const page = await fetchServerConversations("", undefined, 100, 0);
        const full = await Promise.all(page.conversations.map(
          (c) => fetchServerConversation(c.id).catch(() => null)));
        if (cancelled) return;
        const server = full.filter((c): c is Conversation => c !== null);
        setConversations((prev) => mergeServerConversations(prev, server));
        setHistorySync("idle");
      } catch {
        if (!cancelled) setHistorySync("error");
      }
    })();
    return () => { cancelled = true; };
  }, [authChecked, user?.id]);

  // Persist Ask chats to the server as they change (debounced).
  // Empty drafts and Build-only chats never sync: New Chat creates
  // no database row and charges nothing.
  const syncedRef = useRef<Map<string, number>>(new Map());
  useEffect(() => {
    if (!user?.id) return;
    const timer = setTimeout(() => {
      for (const c of conversations) {
        if (c.entries.length === 0) continue;
        if (syncedRef.current.get(c.id) === c.updatedAt) continue;
        syncedRef.current.set(c.id, c.updatedAt);
        syncConversation(c).catch(() => {
          syncedRef.current.delete(c.id);
          setHistorySync("error");
        });
      }
    }, 800);
    return () => clearTimeout(timer);
  }, [conversations, user?.id]);

  const [modelConfig, setModelConfig] = useState<ModelConfigUI>({
    contextLength: 256,
    embeddingDim: 256,
    attentionHeads: 4,
    transformerLayers: 6,
    dropout: 0.1,
    vocabSize: 96,
    batchSize: 16,
    learningRate: 0.0003,
  });
  const [backendStatus, setBackendStatus] = useState<any>(null);

  useEffect(() => saveConversations(ownerRef.current, conversations), [conversations]);
  useEffect(() => saveActiveConversationId(ownerRef.current, activeConversationId), [activeConversationId]);
  useEffect(() => {
    try {
      window.localStorage.setItem(DEVELOPER_MODE_STORAGE_KEY, developerModePreference ? "1" : "0");
    } catch {
      // Storage unavailable; Developer mode just won't persist.
    }
    // Leaving Developer mode while a dev tool is open returns to chat.
    if (!developerMode && isDeveloperTool(view)) setView("chat");
  }, [developerMode, developerModePreference, view]);

  useEffect(() => {
    const fetchStatus = () => {
      apiFetch("/api/status")
        .then((res) => res.json())
        .then((data) => {
          setBackendStatus(data);
          if (data.config) {
            setModelConfig((prev) => ({
              ...prev,
              contextLength: data.config.context_length ?? prev.contextLength,
              embeddingDim: data.config.embedding_dim ?? prev.embeddingDim,
              attentionHeads: data.config.attention_heads ?? prev.attentionHeads,
              transformerLayers: data.config.transformer_layers ?? prev.transformerLayers,
              vocabSize: data.config.vocab_size ?? prev.vocabSize,
            }));
          }
        })
        .catch((err) => console.error("Error fetching status:", err));
    };
    fetchStatus();
    const interval = setInterval(fetchStatus, 3000);
    return () => clearInterval(interval);
  }, []);

  const totalParams = useMemo(() => {
    const tokenEmbedParams = modelConfig.vocabSize * modelConfig.embeddingDim;
    const posEmbedParams = modelConfig.contextLength * modelConfig.embeddingDim;
    const attnParams =
      modelConfig.embeddingDim * 3 * modelConfig.embeddingDim +
      3 * modelConfig.embeddingDim +
      (modelConfig.embeddingDim * modelConfig.embeddingDim + modelConfig.embeddingDim);
    const mlpParams =
      modelConfig.embeddingDim * (4 * modelConfig.embeddingDim) +
      4 * modelConfig.embeddingDim +
      (4 * modelConfig.embeddingDim * modelConfig.embeddingDim + modelConfig.embeddingDim);
    const lnParams = 2 * (2 * modelConfig.embeddingDim);
    const blockParams = attnParams + mlpParams + lnParams;
    const finalLnParams = 2 * modelConfig.embeddingDim;
    return (
      backendStatus?.param_count ??
      tokenEmbedParams + posEmbedParams + modelConfig.transformerLayers * blockParams + finalLnParams
    );
  }, [modelConfig, backendStatus]);
  const formattedParamCount = `${(totalParams / 1e6).toFixed(2)}M`;

  // History wins over the draft: after the first send the draft is
  // stored in history under the same id with its entries, while the
  // draft object itself stays empty.
  const activeConversation = resolveActiveConversation(
    conversations,
    draftConversation,
    activeConversationId,
  );

  const startNewChat = () => {
    navigate("/app");
    setView("chat");
    setMode("ask");
    setSidebarOpen(false);
    // Always a fresh Ask draft (remount clears input/attachments);
    // it joins history only after the first message -- no database
    // row, no credits, no app/API project for clicking New Chat.
    const fresh = newConversation();
    setDraftConversation(fresh);
    setActiveConversationId(fresh.id);
    setTimeout(() => document.getElementById("kodra-composer")?.focus(), 80);
  };

  const openHistory = () => {
    navigate("/app");
    setView("history");
    setSidebarOpen(false);
  };

  const selectConversation = (id: string) => {
    navigate("/app");
    setActiveConversationId(id);
    setView("chat");
    setSidebarOpen(false);
  };

  const renameConversation = (id: string, title: string) =>
    setConversations((prev) => prev.map((c) =>
      c.id === id ? { ...c, title, updatedAt: Date.now() } : c));

  const deleteConversation = (id: string) => {
    if (user?.id) deleteServerConversation(id).catch(() => setHistorySync("error"));
    syncedRef.current.delete(id);
    setConversations((prev) => {
      const next = prev.filter((c) => c.id !== id);
      if (id === activeConversationId) {
        const fresh = newConversation();
        setDraftConversation(fresh);
        setActiveConversationId(fresh.id);
        setView("chat");
      }
      return next;
    });
  };

  const openBilling = (section: BillingSection) => {
    navigate("/app");
    setBillingSection(section);
    setBillingScrollSignal((n) => n + 1);
    setView("billing");
    setSidebarOpen(false);
  };

  const openTool = (id: string) => {
    if (!developerMode && isDeveloperTool(id)) return;
    if (id === "billing") return openBilling("app");
    if (id === "api") return openBilling("api");
    navigate("/app");
    setView(id);
    setSidebarOpen(false);
  };

  const openSettings = (section = "general") => {
    navigate("/app");
    setSettingsSection(section);
    setView("settings");
    setSidebarOpen(false);
  };

  // GitHub Fix has no page of its own: it attaches to the chat composer.
  const openFixRepo = () => {
    navigate("/app");
    setView("chat");
    setSidebarOpen(false);
    setAttachFixSignal((n) => n + 1);
  };

  const openProject = (id: string, autoBuild?: string) => {
    navigate(`/app/apps/${id}`);
    setWorkspaceAppId(id);
    setAutoBuildPrompt(autoBuild);
    setView("workspace");
    setSidebarOpen(false);
  };

  const openStudio = (next: string) => {
    setSidebarOpen(false);
    if (next === "playground") { navigate("/app"); setView("chat"); setMode("ask"); return; }
    if (next === "history") { openHistory(); return; }
    const devTabs: Record<string, DeveloperTab> = {
      "dev-overview": "overview", "api-projects": "projects",
      "api-keys": "keys", "api-usage": "usage", "dev-models": "models",
      "dev-playground": "playground", docs: "docs",
    };
    if (devTabs[next]) {
      navigate("/app"); setDeveloperTab(devTabs[next]);
      setView("developer"); return;
    }
    navigate("/app");
    setView(next);
  };

  const toggleDeveloperMode = async () => {
    if (!isAdmin) return; // toggle is not rendered for normal users
    if (developerMode) {
      setDeveloperMode(false);
      return;
    }
    setDeveloperModeBusy(true);
    try {
      // Reuse the stored KODRA_API_KEY when it still validates.
      const existing = storedApiKey();
      if (existing && (await validateAdminKey(existing)) === true) {
        setAdminKeyValidated(true);
        setDeveloperMode(true);
        return;
      }
      // Admin account (KODRA_ADMIN_EMAILS) needs no key for the tools
      // themselves; the key only unlocks admin API endpoints.
      if (user?.is_admin === true && !existing) {
        setDeveloperMode(true);
        return;
      }
      const entered = window.prompt(
        "Developer mode is for the admin. Enter KODRA_API_KEY:",
      )?.trim();
      if (!entered) return;
      const verdict = await validateAdminKey(entered);
      if (verdict !== true && user?.is_admin !== true) {
        window.alert("That KODRA_API_KEY was rejected by the server. Developer mode stays off.");
        return;
      }
      // Only a server-validated key is stored; an admin account may
      // still open the tools if validation was impossible (offline).
      if (verdict === true) {
        storeApiKey(entered);
        setAdminKeyValidated(true);
      }
      setDeveloperMode(true);
    } finally {
      setDeveloperModeBusy(false);
    }
  };

  const updateEntries = (update: EntriesUpdate) => {
    const id = activeConversation.id;
    setConversations((prev) => applyEntriesUpdate(prev, draftConversation, id, update));
  };

  const activeTool = TOOLS.find((t) => t.id === view);

  const sidebar = (
    <Sidebar
      conversations={conversations}
      activeConversationId={activeConversation?.id ?? null}
      activeView={view}
      paramCount={formattedParamCount}
      backendConnected={backendStatus?.indicators?.backend_connected}
      checkpointLoaded={backendStatus?.indicators?.trained_checkpoint_loaded}
      developerMode={developerMode}
      showDeveloperMode={isAdmin}
      developerModeBusy={developerModeBusy}
      onToggleDeveloperMode={toggleDeveloperMode}
      onNewChat={startNewChat}
      onSelectConversation={selectConversation}
      onRenameConversation={renameConversation}
      onDeleteConversation={deleteConversation}
      onOpenTool={openTool}
      onFixRepo={openFixRepo}
      onOpenProject={openProject}
      onOpenProjects={() => { navigate("/app"); setView("my-apps"); setSidebarOpen(false); }}
      onOpenStudio={openStudio}
      onOpenBilling={openBilling}
      onOpenSettings={() => openSettings()}
      onOpenSettingsSection={openSettings}
      onOpenTemplates={() => { navigate("/app"); setView("chat"); setMode("build");
        setSidebarOpen(false); setOpenTemplatesSignal((n) => n + 1); }}
      onArchiveConversation={(id, archived) =>
        setConversations((prev) => prev.map((c) =>
          c.id === id ? { ...c, archived, updatedAt: Date.now() } : c))}
      onOpenHistory={openHistory}
      user={user}
      profileName={user?.preferences?.display_name || ""}
      onOpenAccount={() => openAccount("login")}
      onNavigate={navigate}
      onLogout={handleLogout}
      onClose={() => setSidebarOpen(false)}
    />
  );

  const publicProps = {
    user,
    onNavigate: navigate,
    onOpenAccount: openAccount,
    onOpenBilling: openBilling,
  };
  const publicRoute = (["/pricing", "/terms", "/privacy", "/refund", "/contact", "/support"] as PublicRoute[]).includes(path as PublicRoute)
    ? (path as PublicRoute)
    : null;
  const showLanding = path === "/" && authChecked && !user;
  const showPublic = showLanding || publicRoute !== null;

  if (path === "/" && !authChecked) {
    return (
      <div className="kodra-app-shell flex items-center justify-center bg-[#161616] text-slate-300">
        <div className="flex items-center gap-3"><KodraLogo className="h-9 w-9" /><span className="font-semibold text-white">Kodra</span></div>
      </div>
    );
  }

  if (path === "/verify-email" || path === "/reset-password") {
    return (
      <div className="kodra-app-shell overflow-hidden bg-[#161616] font-sans antialiased selection:bg-cyan-500/30">
        {path === "/verify-email" ? (
          <VerifyEmailPage onNavigate={navigate} />
        ) : (
          <ResetPasswordPage onNavigate={navigate} />
        )}
      </div>
    );
  }

  if (showPublic) {
    return (
      <div className="kodra-app-shell overflow-hidden bg-[#161616] font-sans antialiased selection:bg-cyan-500/30">
        {showLanding && <LandingPage {...publicProps} />}
        {publicRoute === "/pricing" && <PricingPage {...publicProps} />}
        {publicRoute === "/terms" && <TermsPage {...publicProps} />}
        {publicRoute === "/privacy" && <PrivacyPage {...publicProps} />}
        {publicRoute === "/refund" && <RefundPage {...publicProps} />}
        {publicRoute === "/contact" && <ContactPage {...publicProps} />}
        {publicRoute === "/support" && <SupportPage {...publicProps} />}
        {accountOpen && (
          <AccountModal
            initialMode={accountMode}
            onClose={() => setAccountOpen(false)}
            onAuthenticated={(u) => {
              setUser(u);
              refreshUser();
              navigate("/app");
            }}
          />
        )}
      </div>
    );
  }

  return (
    <div className="kodra-app-shell flex h-dvh overflow-hidden bg-[#212121] font-sans text-slate-100 antialiased selection:bg-cyan-500/30">
      {/* Desktop sidebar */}
      <aside className="hidden shrink-0 lg:block">{sidebar}</aside>

      {/* Mobile drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <button
            aria-label="Close menu"
            className="absolute inset-0 bg-black/60"
            onClick={() => setSidebarOpen(false)}
          />
          <div className="absolute inset-y-0 left-0 shadow-2xl">{sidebar}</div>
        </div>
      )}

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {/* Top bar */}
        <header className="flex h-14 shrink-0 items-center gap-2 px-3 sm:px-4">
          <button
            onClick={() => setSidebarOpen(true)}
            aria-label="Open menu"
            className="rounded-lg p-2 text-slate-300 hover:bg-white/10 hover:text-white lg:hidden"
          >
            <Menu className="h-5 w-5" />
          </button>

          {view === "chat" ? (
            <>
              <KodraLogo className="h-6 w-6 lg:hidden" />
              <span className="truncate text-[15px] font-medium text-slate-200">
                Kodra
                <span className="ml-2 hidden text-xs font-normal text-slate-500 sm:inline">
                  {activeConversation?.title !== "New chat" ? activeConversation?.title : ""}
                </span>
              </span>
              <div className="ml-auto flex shrink-0 items-center gap-2">
              {user ? (
                <button
                  type="button"
                  onClick={() => openBilling("app")}
                  aria-label={`Kodra ${planLabel(user.app_plan)} plan — open Billing for the Kodra app`}
                  title="Billing — Kodra app"
                  className="hidden shrink-0 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-semibold text-cyan-300 transition-colors hover:bg-cyan-500/20 hover:text-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-500/50 min-[420px]:inline"
                >
                  Kodra {planLabel(user.app_plan)}
                </button>
              ) : (
                <button
                  onClick={() => openAccount("login")}
                  className="shrink-0 rounded-full bg-cyan-600 px-3.5 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-cyan-500"
                >
                  Log in
                </button>
              )}
              {/* Ask / Build only — Run removed for everyone */}
              <div className="flex shrink-0 rounded-full border border-white/10 bg-white/5 p-1">
                {visibleAgentModes().map((m) => (
                  <button
                    key={m}
                    onClick={() => setMode(m)}
                    className={`rounded-full px-3 py-1.5 text-xs font-semibold capitalize transition-colors ${
                      effectiveMode === m ? "bg-white text-black" : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
              </div>
            </>
          ) : (
            <>
              <button
                onClick={() => setView("chat")}
                className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-slate-300 hover:bg-white/10 hover:text-white"
              >
                <ArrowLeft className="h-4 w-4" /> Chat
              </button>
              <span className="truncate text-[15px] font-medium text-slate-200">
                {{ settings: "Settings", "my-apps": "My Apps", projects: "My Apps", "new-app": "New App",
                   gallery: "Gallery", developer: developerTab === "docs" ? "Documentation" : "Developer Console",
                   billing: "Billing", api: "Billing", history: "History",
                   workspace: "App workspace" }[view]
                   ?? activeTool?.label ?? "Kodra"}
              </span>
            </>
          )}
        </header>



        {/* Main */}
        <main className="min-h-0 flex-1">
          {view === "workspace" && workspaceAppId ? (
            <AppWorkspacePage projectId={workspaceAppId} autoBuildPrompt={autoBuildPrompt}
              onBack={() => { navigate("/app"); setView("my-apps"); }} />
          ) : view === "chat" ? (
            activeConversation && (
              <AgentChat
                key={activeConversation.id}
                entries={activeConversation.entries}
                onEntriesChange={updateEntries}
                mode={effectiveMode}
                developerMode={developerMode}
                onOpenTool={openTool}
                attachFixSignal={attachFixSignal}
                openTemplatesSignal={openTemplatesSignal}
                openProjectSignal={openProjectSignal}
                onBackToProjects={() => setView("my-apps")}
                onAttachFixConsumed={() => setAttachFixSignal(0)}
              />
            )
          ) : (
            <div className="h-full overflow-y-auto">
              <div className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
                {developerMode && view === "overview" && (
                  <ArchitectureView config={modelConfig} setConfig={setModelConfig} />
                )}
                {developerMode && view === "explorer" && <FileExplorer />}
                {developerMode && view === "tokenizer" && <TokenizerWorkbench />}
                {developerMode && view === "attention" && <AttentionVisualizer />}
                {developerMode && view === "training" && <TrainingDashboard />}
                {developerMode && view === "generation" && <GenerationPlayground />}
                {(view === "my-apps" || view === "projects") && (
                  <ProjectsPage user={user} onOpenProject={openProject} onImportGitHub={openFixRepo}
                    onNewApp={() => openStudio("new-app")}
                    onOpenAccount={() => openAccount("login")} />
                )}
                {view === "history" && (
                  <HistoryPage conversations={conversations}
                    loggedIn={Boolean(user)} syncState={historySync}
                    onOpen={(id) => { setMode("ask"); selectConversation(id); }}
                    onNewChat={startNewChat}
                    onRename={renameConversation}
                    onArchive={(id, archived) =>
                      setConversations((prev) => prev.map((c) =>
                        c.id === id ? { ...c, archived, updatedAt: Date.now() } : c))}
                    onDelete={deleteConversation} />
                )}
                {view === "new-app" && (
                  <NewAppPage user={user} initialPrompt={seedPrompt}
                    onOpenAccount={() => openAccount("login")}
                    onOpenApp={openProject}
                    onOpenGallery={() => openStudio("gallery")}
                    onImportGitHub={openFixRepo} />
                )}
                {view === "gallery" && (
                  <GalleryPage user={user}
                    onOpenAccount={() => openAccount("login")}
                    onUseInBuild={(prompt) => { setSeedPrompt(prompt); openStudio("new-app"); }}
                    onOpenApp={openProject} />
                )}
                {view === "developer" && (
                  <DeveloperConsole user={user} tab={developerTab}
                    onTab={setDeveloperTab}
                    onOpenAccount={() => openAccount("login")}
                    onOpenBilling={openBilling} />
                )}
                {view === "settings" && (
                  <SettingsPage
                    user={user}
                    section={settingsSection}
                    isAdmin={isAdmin}
                    developerMode={developerMode}
                    developerModeBusy={developerModeBusy}
                    onToggleDeveloperMode={toggleDeveloperMode}
                    onOpenTool={openTool}
                    onPreferencesChange={(p: KodraPreferences) => { setMode(p.default_mode);
                      setUser((u) => u ? { ...u, preferences: { ...(u.preferences||{}), ...p } } : u); }}
                    onAvatarChange={(hasAvatar: boolean, updatedAt: string | null) =>
                      setUser((u) => u ? { ...u, has_avatar: hasAvatar, avatar_updated_at: updatedAt } : u)}
                    onOpenAccount={() => openAccount("login")}
                    onOpenBilling={openBilling}
                    onLogout={handleLogout}
                  />
                )}
                {(view === "api" || view === "billing") && (
                  <ApiPage
                    user={user}
                    developerMode={developerMode}
                    section={billingSection}
                    scrollSignal={billingScrollSignal}
                    onOpenAccount={() => openAccount("login")}
                    onRefreshUser={refreshUser}
                  />
                )}
                {developerMode && view === "tests" && <TestRunner />}
              </div>
            </div>
          )}
        </main>
      </div>

      {accountOpen && (
        <AccountModal
          initialMode={accountMode}
          onClose={() => setAccountOpen(false)}
          onAuthenticated={(u) => {
            setUser(u);
            refreshUser();
          }}
        />
      )}
    </div>
  );
}
