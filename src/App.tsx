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
import { AccountModal } from "./components/AccountModal";
import { ResetPasswordPage, VerifyEmailPage } from "./components/EmailAuthPages";
import { ContactPage, LandingPage, PricingPage, PrivacyPage, RefundPage, TermsPage, type PublicRoute } from "./components/PublicPages";
import { fetchMe, logout, planLabel, type KodraUser } from "./account";
import { TOOLS, isDeveloperTool, type BillingSection } from "./tools";
import {
  loadConversations,
  ownerForUser,
  type ConversationOwner,
  newConversation,
  saveActiveConversationId,
  saveConversations,
  titleFromTask,
  type Conversation,
} from "./conversations";
import { ModelConfigUI } from "./types";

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
  const [mode, setMode] = useState<AgentMode>("ask");
  // Developer tools (architecture, training, tokenizer, ...) are admin-only:
  // hidden until Developer mode is enabled with the KODRA_API_KEY.
  const [developerMode, setDeveloperMode] = useState<boolean>(() => loadDeveloperMode());
  const [developerModeBusy, setDeveloperModeBusy] = useState(false);
  const [user, setUser] = useState<KodraUser | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [accountMode, setAccountMode] = useState<"login" | "signup">("login");
  const [path, setPath] = useState(() => window.location.pathname.replace(/\/+$/, "") || "/");
  // Billing & API page section targeting: Billing -> app section,
  // API -> API billing section. The signal re-scrolls on every tap,
  // even when the page is already open.
  const [billingSection, setBillingSection] = useState<BillingSection>("app");
  const [billingScrollSignal, setBillingScrollSignal] = useState(0);

  useEffect(() => {
    fetchMe()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  useEffect(() => {
    const onPop = () => setPath(window.location.pathname.replace(/\/+$/, "") || "/");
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

  // Pull-to-refresh (mobile): pulling down while the messages area is
  // scrolled to the top reloads the app, landing on a clean chat with
  // the session preserved. Only engages at scrollTop 0 so it never
  // fights normal chat scrolling.
  const [pullDistance, setPullDistance] = useState(0);
  const pullRef = useRef<{ startY: number; active: boolean }>({ startY: 0, active: false });
  useEffect(() => {
    const PULL_THRESHOLD = 72;
    const onTouchStart = (e: TouchEvent) => {
      const scroller = document.querySelector<HTMLElement>("[data-kodra-scroll]");
      pullRef.current = {
        startY: e.touches[0].clientY,
        active: !!scroller && scroller.scrollTop <= 0,
      };
    };
    const onTouchMove = (e: TouchEvent) => {
      if (!pullRef.current.active) return;
      const dy = e.touches[0].clientY - pullRef.current.startY;
      if (dy > 8) {
        e.preventDefault();
        setPullDistance(Math.min(dy, 110));
      }
    };
    const onTouchEnd = () => {
      const shouldRefresh = pullRef.current.active && pullDistance >= PULL_THRESHOLD;
      pullRef.current.active = false;
      setPullDistance(0);
      if (shouldRefresh) window.location.reload();
    };
    document.addEventListener("touchstart", onTouchStart, { passive: true });
    document.addEventListener("touchmove", onTouchMove, { passive: false });
    document.addEventListener("touchend", onTouchEnd, { passive: true });
    document.addEventListener("touchcancel", onTouchEnd, { passive: true });
    return () => {
      document.removeEventListener("touchstart", onTouchStart);
      document.removeEventListener("touchmove", onTouchMove);
      document.removeEventListener("touchend", onTouchEnd);
      document.removeEventListener("touchcancel", onTouchEnd);
    };
  }, [pullDistance]);

  useEffect(() => saveConversations(ownerRef.current, conversations), [conversations]);
  useEffect(() => saveActiveConversationId(ownerRef.current, activeConversationId), [activeConversationId]);
  useEffect(() => {
    try {
      window.localStorage.setItem(DEVELOPER_MODE_STORAGE_KEY, developerMode ? "1" : "0");
    } catch {
      // Storage unavailable; Developer mode just won't persist.
    }
    // Leaving Developer mode while a dev tool is open returns to chat.
    if (!developerMode && isDeveloperTool(view)) setView("chat");
  }, [developerMode, view]);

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

  const activeConversation =
    activeConversationId === draftConversation.id
      ? draftConversation
      : conversations.find((c) => c.id === activeConversationId) ?? draftConversation;

  const startNewChat = () => {
    navigate("/app");
    setView("chat");
    setSidebarOpen(false);
    // Fresh draft; it joins history only after the first message.
    if (activeConversation && activeConversation.entries.length === 0) return;
    const fresh = newConversation();
    setDraftConversation(fresh);
    setActiveConversationId(fresh.id);
  };

  const selectConversation = (id: string) => {
    navigate("/app");
    setActiveConversationId(id);
    setView("chat");
    setSidebarOpen(false);
  };

  const renameConversation = (id: string, title: string) =>
    setConversations((prev) => prev.map((c) => (c.id === id ? { ...c, title } : c)));

  const deleteConversation = (id: string) =>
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

  const openBilling = (section: BillingSection) => {
    navigate("/app");
    setBillingSection(section);
    setBillingScrollSignal((n) => n + 1);
    setView(section === "app" ? "billing" : "api");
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

  const openSettings = () => {
    navigate("/app");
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

  const toggleDeveloperMode = async () => {
    if (developerMode) {
      setDeveloperMode(false);
      return;
    }
    setDeveloperModeBusy(true);
    try {
      // Reuse the stored KODRA_API_KEY when it still validates.
      const existing = storedApiKey();
      if (existing && (await validateAdminKey(existing)) === true) {
        setDeveloperMode(true);
        return;
      }
      const entered = window.prompt(
        "Developer mode is for the admin. Enter KODRA_API_KEY:",
      )?.trim();
      if (!entered) return;
      const verdict = await validateAdminKey(entered);
      if (verdict === false) {
        window.alert("That KODRA_API_KEY was rejected by the server. Developer mode stays off.");
        return;
      }
      // Accepted, or validation impossible (offline / admin not configured):
      // keep the key for protected endpoints and enable Developer mode.
      storeApiKey(entered);
      setDeveloperMode(true);
    } finally {
      setDeveloperModeBusy(false);
    }
  };

  const updateEntries = (update: EntriesUpdate) => {
    if (!activeConversation) return;
    const id = activeConversation.id;
    setConversations((prev) => {
      if (!prev.some((c) => c.id === id)) {
        const entries = typeof update === "function" ? update([]) : update;
        if (entries.length === 0) return prev;
        return [
          {
            ...draftConversation,
            entries,
            title: titleFromTask(entries[0].task),
            updatedAt: Date.now(),
          },
          ...prev,
        ];
      }
      return prev.map((c) => {
        if (c.id !== id) return c;
        const entries = typeof update === "function" ? update(c.entries) : update;
        return {
          ...c,
          entries,
          title:
            c.entries.length === 0 && entries.length > 0
              ? titleFromTask(entries[0].task)
              : c.title,
          updatedAt: Date.now(),
        };
      });
    });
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
      developerModeBusy={developerModeBusy}
      onToggleDeveloperMode={toggleDeveloperMode}
      onNewChat={startNewChat}
      onSelectConversation={selectConversation}
      onRenameConversation={renameConversation}
      onDeleteConversation={deleteConversation}
      onOpenTool={openTool}
      onFixRepo={openFixRepo}
      onOpenBilling={openBilling}
      onOpenSettings={openSettings}
      user={user}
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
  const publicRoute = (["/pricing", "/terms", "/privacy", "/refund", "/contact"] as PublicRoute[]).includes(path as PublicRoute)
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
              {user ? (
                <button
                  type="button"
                  onClick={() => openBilling("app")}
                  aria-label={`Kodra ${planLabel(user.app_plan)} plan — open Billing for the Kodra app`}
                  title="Billing — Kodra app"
                  className="ml-auto hidden shrink-0 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-semibold text-cyan-300 transition-colors hover:bg-cyan-500/20 hover:text-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-500/50 min-[420px]:inline"
                >
                  Kodra {planLabel(user.app_plan)}
                </button>
              ) : (
                <button
                  onClick={() => openAccount("login")}
                  className="ml-auto shrink-0 rounded-full bg-cyan-600 px-3.5 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-cyan-500"
                >
                  Log in
                </button>
              )}
              {/* Ask / Run */}
              <div className="flex shrink-0 rounded-full border border-white/10 bg-white/5 p-1">
                {(["ask", "run"] as AgentMode[]).map((m) => (
                  <button
                    key={m}
                    onClick={() => setMode(m)}
                    className={`rounded-full px-3.5 py-1.5 text-xs font-semibold capitalize transition-colors ${
                      mode === m ? "bg-white text-black" : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {m}
                  </button>
                ))}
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
                {view === "settings" ? "Settings" : activeTool?.label ?? "Kodra"}
              </span>
            </>
          )}
        </header>


        {pullDistance > 8 && (
          <div
            aria-hidden
            className="pointer-events-none fixed left-1/2 top-3 z-[60] flex -translate-x-1/2 items-center gap-2 rounded-full border border-white/10 bg-[#2a2a2a] px-3 py-1.5 text-xs text-slate-300 shadow-xl"
            style={{ opacity: Math.min(pullDistance / 72, 1) }}
          >
            <span className={`h-3.5 w-3.5 rounded-full border-2 border-cyan-400 border-t-transparent ${pullDistance >= 72 ? "animate-spin" : ""}`} />
            {pullDistance >= 72 ? "Release to refresh" : "Pull to refresh"}
          </div>
        )}

        {/* Main */}
        <main className="min-h-0 flex-1">
          {view === "chat" ? (
            activeConversation && (
              <AgentChat
                key={activeConversation.id}
                entries={activeConversation.entries}
                onEntriesChange={updateEntries}
                mode={mode}
                developerMode={developerMode}
                onOpenTool={openTool}
                attachFixSignal={attachFixSignal}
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
                {view === "generation" && <GenerationPlayground />}
                {view === "settings" && (
                  <SettingsPage
                    user={user}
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
