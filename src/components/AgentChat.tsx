import React, { useEffect, useRef, useState } from "react";
import { apiFetch } from "../api";
import { ArrowUp, Bot, Plus, ShieldAlert } from "lucide-react";
import { visibleTools } from "../tools";

export type AgentMode = "ask" | "run";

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

export interface ChatEntry {
  task: string;
  mode: AgentMode;
  result?: AgentRunResponse;
  error?: string;
}

interface AgentChatProps {
  entries: ChatEntry[];
  onEntriesChange: (entries: ChatEntry[]) => void;
  mode: AgentMode;
  developerMode: boolean;
  onOpenTool: (id: string) => void;
}

const EXAMPLES = [
  "How does training work in this project?",
  "Explain the agent loop architecture",
  "Where is the tokenizer implemented?",
  "Fix the most important bug you find",
];

function toolsUsed(steps: AgentStep[]): string[] {
  return steps.filter((s) => s.type === "tool_request" && s.tool).map((s) => s.tool as string);
}

export const AgentChat: React.FC<AgentChatProps> = ({ entries, onEntriesChange, mode, developerMode, onOpenTool }) => {
  const [task, setTask] = useState("");
  const [approveMutations, setApproveMutations] = useState(false);
  const [loading, setLoading] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  // Latest entries for async appends (props may change while a request runs).
  const entriesRef = useRef(entries);
  entriesRef.current = entries;

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [entries, loading]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [task]);

  const append = (entry: ChatEntry) => onEntriesChange([...entriesRef.current, entry]);

  const send = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || loading) return;
    const entryMode = mode;
    setLoading(true);
    setTask("");
    setToolsOpen(false);
    apiFetch("/api/agent/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        task: trimmed,
        mode: entryMode,
        approve_mutations: entryMode === "run" && approveMutations,
      }),
    })
      .then(async (res) => {
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const detail = data?.detail || data?.error || `Request failed (HTTP ${res.status})`;
          append({ task: trimmed, mode: entryMode, error: detail });
          return;
        }
        append({ task: trimmed, mode: entryMode, result: data });
      })
      .catch(() => {
        append({
          task: trimmed,
          mode: entryMode,
          error: "Could not reach the Kodra backend. Please try again.",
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
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl px-4 sm:px-6">
          {empty ? (
            <div className="flex min-h-[55vh] flex-col items-center justify-center py-10 text-center">
              <div className="mb-5 flex h-14 w-14 items-center justify-center rounded-full border border-cyan-500/25 bg-cyan-500/10">
                <Bot className="h-7 w-7 text-cyan-400" />
              </div>
              <h2 className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">
                Muraho! How can Kodra help?
              </h2>
              <p className="mt-2 max-w-md text-sm text-slate-400">
                Ask about the code, or switch to Run and give Kodra a task.
                Tools live in the sidebar and the + menu.
              </p>
              <div className="mt-7 flex flex-wrap justify-center gap-2">
                {EXAMPLES.map((ex) => (
                  <button
                    key={ex}
                    onClick={() => send(ex)}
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
                  <div className="flex justify-end">
                    <div className="max-w-[85%] rounded-3xl bg-[#2f2f2f] px-4 py-2.5 text-white sm:max-w-[75%]">
                      <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{entry.task}</p>
                    </div>
                  </div>
                  {/* Kodra message: plain text, no bubble */}
                  <div className="flex gap-3">
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-cyan-500/25 bg-cyan-500/10">
                      <Bot className="h-4 w-4 text-cyan-400" />
                    </div>
                    <div className="min-w-0 flex-1 pt-0.5">
                      {entry.error ? (
                        <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed text-red-300">
                          {entry.error}
                        </p>
                      ) : (
                        <>
                          <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed text-slate-100">
                            {entry.result?.final_answer || entry.result?.message}
                          </p>
                          {entry.result && toolsUsed(entry.result.steps).length > 0 && (
                            <details className="mt-3">
                              <summary className="cursor-pointer select-none text-xs text-slate-500 hover:text-slate-300">
                                Tools used: {toolsUsed(entry.result.steps).join(", ")}
                                {entry.result.last_brain ? ` · brain: ${entry.result.last_brain}` : ""}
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
                  <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-cyan-500/25 bg-cyan-500/10">
                    <Bot className="h-4 w-4 text-cyan-400" />
                  </div>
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
      <div className="shrink-0 px-4 pb-4 pt-2 sm:px-6 sm:pb-6">
        <div className="mx-auto w-full max-w-3xl">
          {mode === "run" && (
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
                disabled={loading}
                rows={1}
                maxLength={4000}
                placeholder={mode === "ask" ? "Ask Kodra…" : "Describe the task…"}
                className="max-h-40 flex-1 resize-none bg-transparent px-1.5 py-2 text-[15px] text-white placeholder:text-slate-500 focus:outline-none"
              />
              <button
                onClick={() => send(task)}
                disabled={loading || !task.trim()}
                aria-label="Send"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white text-black transition-opacity hover:opacity-85 disabled:opacity-30"
              >
                <ArrowUp className="h-5 w-5" />
              </button>
            </div>
          </div>

          <p className="mt-2.5 text-center text-[11px] text-slate-500">
            {mode === "ask"
              ? "Ask is read-only and needs no key."
              : "Run can change server files and asks for your API key."}{" "}
            Kodra can make mistakes — check important code.
          </p>
        </div>
      </div>
    </div>
  );
};
