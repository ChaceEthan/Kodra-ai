import React, { useState } from "react";
import { apiFetch } from "../api";
import { Bot, Send, ShieldAlert, Loader2 } from "lucide-react";

type AgentMode = "ask" | "run";

interface AgentStep {
  type: string;
  step?: number;
  tool?: string;
  status?: string;
  message?: string;
  observation?: string;
  rationale?: string;
  mutating?: boolean;
  final_answer?: string;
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

function stepLabel(step: AgentStep): string {
  if (step.type === "tool_request") return `Tool: ${step.tool}${step.mutating ? " (mutating)" : ""}`;
  if (step.type === "observation") return `${step.tool} → ${step.status}`;
  if (step.type === "final") return "Final answer";
  return step.type.replace(/_/g, " ");
}

export const AgentChat: React.FC = () => {
  const [task, setTask] = useState<string>("");
  const [mode, setMode] = useState<AgentMode>("ask");
  const [approveMutations, setApproveMutations] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(false);
  const [entries, setEntries] = useState<ChatEntry[]>([]);

  const handleSend = () => {
    const trimmed = task.trim();
    if (!trimmed || loading) return;
    setLoading(true);
    const entryMode = mode;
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
          setEntries((prev) => [...prev, { task: trimmed, mode: entryMode, error: detail }]);
          return;
        }
        setEntries((prev) => [...prev, { task: trimmed, mode: entryMode, result: data }]);
      })
      .catch(() => {
        setEntries((prev) => [
          ...prev,
          { task: trimmed, mode: entryMode, error: "Could not reach the Kodra backend. Is it running?" },
        ]);
      })
      .finally(() => {
        setLoading(false);
        setTask("");
        setApproveMutations(false);
      });
  };

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl space-y-6">
      <div>
        <h3 className="text-xl font-bold text-white flex items-center gap-2">
          <Bot className="w-5 h-5 text-cyan-400" /> Kodra Agent Chat
        </h3>
        <p className="text-xs text-slate-400 mt-1">
          Run agent tasks on the server workspace. The agent brain is Gemini
          (server-side GEMINI_API_KEY) until KodraGPT is instruction-tuned.
          Ask mode is read-only; Run mode can change files only with your
          explicit approval below. Terminal commands stay disabled.
        </p>
      </div>

      {/* Conversation */}
      <div className="space-y-4">
        {entries.length === 0 && (
          <p className="text-xs text-slate-500">
            Try: "How does training work in this project?" (Ask) or
            "Add a README section explaining the agent CLI" (Run).
          </p>
        )}
        {entries.map((entry, i) => (
          <div key={i} className="space-y-2">
            <div className="bg-slate-950 border border-slate-800 rounded-xl p-4">
              <span className="text-[10px] font-mono uppercase tracking-wider text-cyan-400">
                You · {entry.mode}
              </span>
              <p className="text-sm text-slate-200 mt-1 whitespace-pre-wrap">{entry.task}</p>
            </div>
            {entry.error && (
              <div className="bg-red-950/60 border border-red-800/60 rounded-xl p-4 text-sm text-red-300">
                {entry.error}
              </div>
            )}
            {entry.result && (
              <div className="bg-slate-950 border border-slate-800 rounded-xl p-4 space-y-3">
                <span className="text-[10px] font-mono uppercase tracking-wider text-emerald-400">
                  Kodra Agent · {entry.result.status}
                </span>
                {entry.result.steps.length > 0 && (
                  <ol className="space-y-1.5">
                    {entry.result.steps
                      .filter((s) => s.type !== "final")
                      .map((step, j) => (
                        <li key={j} className="text-xs text-slate-400 font-mono">
                          <span className="text-slate-300">{stepLabel(step)}</span>
                          {step.rationale && <span> — {step.rationale}</span>}
                          {step.message && <span> — {step.message}</span>}
                        </li>
                      ))}
                  </ol>
                )}
                <p className="text-sm text-slate-200 whitespace-pre-wrap">
                  {entry.result.final_answer || entry.result.message}
                </p>
              </div>
            )}
          </div>
        ))}
        {loading && (
          <div className="flex items-center space-x-2 text-xs text-slate-400">
            <Loader2 className="w-4 h-4 animate-spin text-cyan-400" />
            <span>Agent is working… this can take a few minutes.</span>
          </div>
        )}
      </div>

      {/* Composer */}
      <div className="space-y-3">
        <div className="flex items-center space-x-2">
          {(["ask", "run"] as AgentMode[]).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              disabled={loading}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition-all ${
                mode === m
                  ? "bg-cyan-500/15 text-cyan-400 border border-cyan-500/30"
                  : "text-slate-400 hover:text-slate-200 hover:bg-slate-800/50 border border-transparent"
              }`}
            >
              {m === "ask" ? "Ask (read-only)" : "Run (can change files)"}
            </button>
          ))}
        </div>

        {mode === "run" && (
          <label className="flex items-start space-x-2 bg-amber-950/40 border border-amber-800/50 rounded-xl p-3 cursor-pointer">
            <input
              type="checkbox"
              checked={approveMutations}
              onChange={(e) => setApproveMutations(e.target.checked)}
              disabled={loading}
              className="mt-0.5 accent-cyan-500"
            />
            <span className="text-xs text-amber-200">
              <span className="font-semibold flex items-center gap-1">
                <ShieldAlert className="w-3.5 h-3.5" /> Approve file changes for this task
              </span>
              Changes happen in the server workspace — on Render that
              filesystem is ephemeral and resets on redeploy/restart, so
              download or commit anything you want to keep. Terminal
              commands stay disabled either way.
            </span>
          </label>
        )}

        <div className="flex items-end space-x-2">
          <textarea
            value={task}
            onChange={(e) => setTask(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) handleSend();
            }}
            disabled={loading}
            rows={3}
            maxLength={4000}
            placeholder={mode === "ask" ? "Ask about this codebase…" : "Describe the task for the agent…"}
            className="flex-1 bg-slate-950 border border-slate-800 rounded-xl p-3 text-sm text-slate-200 placeholder:text-slate-600 focus:outline-none focus:border-cyan-500/50 resize-y"
          />
          <button
            onClick={handleSend}
            disabled={loading || !task.trim()}
            className="flex items-center space-x-2 bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-500 hover:to-blue-500 disabled:opacity-50 text-white px-5 py-3 rounded-xl text-xs font-semibold shadow-md transition-all"
          >
            <Send className="w-4 h-4" />
            <span>{loading ? "Running…" : "Send"}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
