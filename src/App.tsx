import React, { useEffect, useMemo, useState } from "react";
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
import { AccountModal } from "./components/AccountModal";
import { fetchMe, logout, planLabel, type KodraUser } from "./account";
import { TOOLS, isDeveloperTool, type BillingSection } from "./tools";
import {
  loadActiveConversationId,
  loadConversations,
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
  const [accountOpen, setAccountOpen] = useState(false);
  // Billing & API page section targeting: Billing -> app section,
  // API -> API billing section. The signal re-scrolls on every tap,
  // even when the page is already open.
  const [billingSection, setBillingSection] = useState<BillingSection>("app");
  const [billingScrollSignal, setBillingScrollSignal] = useState(0);

  useEffect(() => {
    fetchMe().then(setUser).catch(() => setUser(null));
  }, []);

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

  const [conversations, setConversations] = useState<Conversation[]>(() => loadConversations());
  const [activeConversationId, setActiveConversationId] = useState<string | null>(() =>
    loadActiveConversationId(),
  );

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

  // Ensure there is always an active conversation to chat in.
  useEffect(() => {
    if (conversations.length === 0) {
      const fresh = newConversation();
      setConversations([fresh]);
      setActiveConversationId(fresh.id);
    } else if (!conversations.some((c) => c.id === activeConversationId)) {
      setActiveConversationId(conversations[0].id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversations.length]);

  useEffect(() => saveConversations(conversations), [conversations]);
  useEffect(() => saveActiveConversationId(activeConversationId), [activeConversationId]);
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
    conversations.find((c) => c.id === activeConversationId) ?? conversations[0] ?? null;

  const startNewChat = () => {
    setView("chat");
    setSidebarOpen(false);
    // Reuse the current chat if it is still empty instead of piling up blanks.
    if (activeConversation && activeConversation.entries.length === 0) return;
    const fresh = newConversation();
    setConversations((prev) => [fresh, ...prev]);
    setActiveConversationId(fresh.id);
  };

  const selectConversation = (id: string) => {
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
        setActiveConversationId(next[0]?.id ?? null);
        setView("chat");
      }
      return next;
    });

  const openBilling = (section: BillingSection) => {
    setBillingSection(section);
    setBillingScrollSignal((n) => n + 1);
    setView(section === "app" ? "billing" : "api");
    setSidebarOpen(false);
  };

  const openTool = (id: string) => {
    if (!developerMode && isDeveloperTool(id)) return;
    if (id === "billing") return openBilling("app");
    if (id === "api") return openBilling("api");
    setView(id);
    setSidebarOpen(false);
  };

  // GitHub Fix has no page of its own: it attaches to the chat composer.
  const openFixRepo = () => {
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
    setConversations((prev) =>
      prev.map((c) => {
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
      }),
    );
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
      user={user}
      onOpenAccount={() => {
        setSidebarOpen(false);
        setAccountOpen(true);
      }}
      onLogout={handleLogout}
      onClose={() => setSidebarOpen(false)}
    />
  );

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
                  onClick={() => setAccountOpen(true)}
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
                {activeTool?.label ?? "Kodra"}
              </span>
            </>
          )}
        </header>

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
                {(view === "api" || view === "billing") && (
                  <ApiPage
                    user={user}
                    developerMode={developerMode}
                    section={billingSection}
                    scrollSignal={billingScrollSignal}
                    onOpenAccount={() => setAccountOpen(true)}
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
