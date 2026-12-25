import React, { useEffect, useRef, useState } from "react";
import { apiFetch } from "../api";
import { Bot, Send, ShieldAlert } from "lucide-react";

type AgentMode = "ask" | "run";

interface AgentStep {
  type: string;
  tool?: string;
  status?: string;
  rationale?: string;
}

interface AgentRunResponse {
  success: boolean;
  status: string;
  message: string;
  final_answer: string | null;
  steps: AgentStep[];
  mode: AgentMode;
}

interface ChatEntry {
  task: string;
  mode: AgentMode;
  result?: AgentRunResponse;
  error?: string;
}

const EXAMPLES = [
  "How does training work in this project?",
  "Explain the agent loop architecture",
  "Where is the tokenizer implemented?",
];

function toolsUsed(steps: AgentStep[]): string[] {
  return steps.filter((s) => s.type === "tool_request" && s.tool).map((s) => s.tool as string);
}

export const AgentChat: React.FC = () => {
  const [task, setTask] = useState("");
  const [mode, setMode] = useState<AgentMode>("ask");
  const [approveMutations, setApproveMutations] = useState(false);
  const [loading, setLoading] = useState(false);
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [entries, loading]);

  const send = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || loading) return;
    const entryMode = mode;
    setLoading(true);
    setTask("");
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
          const detail =
            data?.detail || data?.error || `Request failed (HTTP ${res.status})`;
          setEntries((prev) => [...prev, { task: trimmed, mode: entryMode, error: detail }]);
          return;
        }
        setEntries((prev) => [...prev, { task: trimmed, mode: entryMode, result: data }]);
      })
      .catch(() => {
        setEntries((prev) => [
          ...prev,
          { task: trimmed, mode: entryMode, error: "Could not reach the Kodra backend. Please try again." },
        ]);
      })
      .finally(() => {
        setLoading(false);
        setApproveMutations(false);
      });
  };

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-3xl shadow-xl flex flex-col overflow-hidden max-w-3xl mx-auto w-full">
      {/* Compact header */}
      <div className="flex items-center gap-3 px-5 py-4 border-b border-slate-800">
        <div className="w-9 h-9 rounded-full bg-cyan-500/15 border border-cyan-500/30 flex items-center justify-center shrink-0">
          <Bot className="w-5 h-5 text-cyan-400" />
        </div>
        <div className="min-w-0">
          <h3 className="text-base font-bold text-white leading-tight">Kodra Agent</h3>
          <p className="text-xs text-slate-400 truncate">Ask about the code, or give it a task</p>
        </div>
        {/* Segmented mode toggle */}
        <div className="ml-auto flex bg-slate-950 border border-slate-800 rounded-full p-1 shrink-0">
          {(["ask", "run"] as AgentMode[]).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              disabled={loading}
              className={`px-3.5 py-1.5 rounded-full text-xs font-semibold capitalize transition-all ${
                mode === m ? "bg-cyan-500 text-slate-950" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {m}
            </button>
          ))}
        </div>
      </div>

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 sm:px-5 py-5 space-y-4 min-h-[320px] max-h-[60vh]">
        {entries.length === 0 && !loading && (
          <div className="h-full flex flex-col items-center justify-center text-center py-10 space-y-4">
            <div className="w-14 h-14 rounded-full bg-cyan-500/10 border border-cyan-500/20 flex items-center justify-center">
              <Bot className="w-7 h-7 text-cyan-400" />
            </div>
            <p className="text-sm text-slate-300 font-medium">Muraho! How can Kodra help?</p>
            <div className="flex flex-col sm:flex-row flex-wrap justify-center gap-2">
              {EXAMPLES.map((ex) => (
                <button
                  key={ex}
                  onClick={() => send(ex)}
                  className="text-xs text-slate-300 bg-slate-950 border border-slate-800 hover:border-cyan-500/40 hover:text-cyan-300 rounded-full px-3.5 py-2 transition-all"
                >
                  {ex}
                </button>
              ))}
            </div>
          </div>
        )}

        {entries.map((entry, i) => (
          <div key={i} className="space-y-2.5">
            {/* User bubble */}
            <div className="flex justify-end">
              <div className="max-w-[85%] sm:max-w-[75%] bg-cyan-600 text-white rounded-2xl rounded-br-md px-4 py-2.5">
                <p className="text-sm whitespace-pre-wrap break-words">{entry.task}</p>
              </div>
            </div>
            {/* Agent bubble */}
            <div className="flex justify-start">
              <div
                className={`max-w-[88%] sm:max-w-[78%] rounded-2xl rounded-bl-md px-4 py-3 border ${
                  entry.error
                    ? "bg-red-950/50 border-red-800/50 text-red-200"
                    : "bg-slate-950 border-slate-800 text-slate-200"
                }`}
              >
                {entry.error ? (
                  <p className="text-sm whitespace-pre-wrap break-words">{entry.error}</p>
                ) : (
                  <>
                    <p className="text-sm whitespace-pre-wrap break-words leading-relaxed">
                      {entry.result?.final_answer || entry.result?.message}
                    </p>
                    {entry.result && toolsUsed(entry.result.steps).length > 0 && (
                      <details className="mt-2.5">
                        <summary className="text-[11px] text-slate-500 cursor-pointer hover:text-slate-300 select-none">
                          Tools used: {toolsUsed(entry.result.steps).join(", ")}
                        </summary>
                        <ul className="mt-1.5 space-y-1">
                          {entry.result.steps
                            .filter((s) => s.type === "tool_request")
                            .map((s, j) => (
                              <li key={j} className="text-[11px] font-mono text-slate-500">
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
          <div className="flex justify-start">
            <div className="bg-slate-950 border border-slate-800 rounded-2xl rounded-bl-md px-4 py-3 flex items-center gap-1.5">
              {[0, 1, 2].map((d) => (
                <span
                  key={d}
                  className="w-2 h-2 rounded-full bg-cyan-400 animate-bounce"
                  style={{ animationDelay: `${d * 0.15}s` }}
                />
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Composer */}
      <div className="border-t border-slate-800 px-4 sm:px-5 py-4 space-y-3">
        {mode === "run" && (
          <label className="flex items-start gap-2.5 bg-amber-950/40 border border-amber-800/50 rounded-2xl px-3.5 py-3 cursor-pointer">
            <input
              type="checkbox"
              checked={approveMutations}
              onChange={(e) => setApproveMutations(e.target.checked)}
              disabled={loading}
              className="mt-0.5 accent-cyan-500 shrink-0"
            />
            <span className="text-xs text-amber-200 leading-relaxed">
              <span className="font-semibold inline-flex items-center gap-1">
                <ShieldAlert className="w-3.5 h-3.5" /> Approve file changes for this task.
              </span>{" "}
              Changes live on the server and reset on redeploy. Terminal stays disabled.
            </span>
          </label>
        )}

        <div className="flex items-end gap-2">
          <textarea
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
            className="flex-1 bg-slate-950 border border-slate-800 rounded-2xl px-4 py-3 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500/60 resize-none max-h-32"
          />
          <button
            onClick={() => send(task)}
            disabled={loading || !task.trim()}
            aria-label="Send"
            className="w-11 h-11 shrink-0 rounded-full bg-cyan-500 hover:bg-cyan-400 disabled:opacity-40 text-slate-950 flex items-center justify-center transition-all"
          >
            <Send className="w-5 h-5" />
          </button>
        </div>
        <p className="text-[11px] text-slate-500 text-center">
          {mode === "ask"
            ? "Ask is read-only and needs no key."
            : "Run can change server files and asks for your API key."}{" "}
          Brain: Gemini until KodraGPT is instruction-tuned.
        </p>
      </div>
    </div>
  );
};
