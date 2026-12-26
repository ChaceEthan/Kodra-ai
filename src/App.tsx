import React, { useEffect, useMemo, useState } from "react";
import { ArrowLeft, Menu } from "lucide-react";
import { apiFetch } from "./api";
import { Sidebar } from "./components/Sidebar";
import { ArchitectureView } from "./components/ArchitectureView";
import { FileExplorer } from "./components/FileExplorer";
import { TokenizerWorkbench } from "./components/TokenizerWorkbench";
import { AttentionVisualizer } from "./components/AttentionVisualizer";
import { TrainingDashboard } from "./components/TrainingDashboard";
import { GenerationPlayground } from "./components/GenerationPlayground";
import { TestRunner } from "./components/TestRunner";
import { AgentChat, type AgentMode, type ChatEntry } from "./components/AgentChat";
import { GitHubFix } from "./components/GitHubFix";
import { ApiPage } from "./components/ApiPage";
import { TOOLS } from "./tools";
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

export default function App() {
  // Chat is the home screen; tools open on demand from the sidebar / + menu.
  const [view, setView] = useState<string>("chat");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [mode, setMode] = useState<AgentMode>("ask");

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

  const openTool = (id: string) => {
    setView(id);
    setSidebarOpen(false);
  };

  const updateEntries = (entries: ChatEntry[]) => {
    if (!activeConversation) return;
    const id = activeConversation.id;
    setConversations((prev) =>
      prev.map((c) =>
        c.id === id
          ? {
              ...c,
              entries,
              title:
                c.entries.length === 0 && entries.length > 0
                  ? titleFromTask(entries[0].task)
                  : c.title,
              updatedAt: Date.now(),
            }
          : c,
      ),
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
      onNewChat={startNewChat}
      onSelectConversation={selectConversation}
      onRenameConversation={renameConversation}
      onDeleteConversation={deleteConversation}
      onOpenTool={openTool}
      onClose={() => setSidebarOpen(false)}
    />
  );

  return (
    <div className="flex h-dvh bg-[#212121] font-sans text-slate-100 antialiased selection:bg-cyan-500/30">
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

      <div className="flex min-w-0 flex-1 flex-col">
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
              <span className="truncate text-[15px] font-medium text-slate-200">
                Kodra
                <span className="ml-2 hidden text-xs font-normal text-slate-500 sm:inline">
                  {activeConversation?.title !== "New chat" ? activeConversation?.title : ""}
                </span>
              </span>
              {/* Ask / Run */}
              <div className="ml-auto flex shrink-0 rounded-full border border-white/10 bg-white/5 p-1">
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
                onOpenTool={openTool}
              />
            )
          ) : (
            <div className="h-full overflow-y-auto">
              <div className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
                {view === "overview" && (
                  <ArchitectureView config={modelConfig} setConfig={setModelConfig} />
                )}
                {view === "explorer" && <FileExplorer />}
                {view === "tokenizer" && <TokenizerWorkbench />}
                {view === "attention" && <AttentionVisualizer />}
                {view === "training" && <TrainingDashboard />}
                {view === "generation" && <GenerationPlayground />}
                {view === "github-fix" && <GitHubFix />}
                {view === "api" && <ApiPage />}
                {view === "tests" && <TestRunner />}
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
