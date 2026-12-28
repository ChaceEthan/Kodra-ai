// Ask intelligence modes (PR #109). Auto and Deep Think are NOT
// decorative: the backend runs genuinely different workflows.
// Auto = one read-only agent pass (max 8 steps), 1 credit.
// Deep Think = analyze pass + verify/synthesize pass with a larger
// step budget (read-only throughout), 3 credits. The selector shows
// the real cost before sending; greetings stay free in both modes.

export type AskIntelligenceMode = "auto" | "deep";

export const ASK_MODE_KEY = "kodra-ask-intelligence-mode";

export const ASK_MODE_OPTIONS: {
  value: AskIntelligenceMode;
  label: string;
  description: string;
  credits: number;
}[] = [
  {
    value: "auto",
    label: "Auto",
    description: "Fast answers for general questions, coding help and learning. 1 credit.",
    credits: 1,
  },
  {
    value: "deep",
    label: "Deep Think",
    description: "Multi-step reasoning: analyzes, then verifies before answering. Best for complex problems. 3 credits.",
    credits: 3,
  },
];

export function resolveAskMode(value: unknown): AskIntelligenceMode {
  return value === "deep" ? "deep" : "auto";
}

export function askModeCredits(mode: AskIntelligenceMode): number {
  return mode === "deep" ? 3 : 1;
}

/** Compact welcome suggestions. Each inserts a useful starter into
 * the composer and focuses it, so the user adds their code/error/
 * topic instead of sending a content-free prompt. */
export const ASK_SUGGESTIONS: { label: string; starter: string }[] = [
  { label: "Explain code", starter: "Explain this code:\n\n" },
  { label: "Debug an error", starter: "Help me debug this error:\n\n" },
  { label: "Analyze a project", starter: "Analyze this project: " },
  { label: "Help me learn", starter: "Help me learn " },
];

/** Conversation context sent with a follow-up Ask question so Kodra
 * remembers the thread. Bounded: last 6 Ask exchanges, truncated.
 * Returns "" for a fresh chat (instant answers still match). */
export function askContextPrefix(
  entries: { task: string; mode: string;
             result?: { final_answer?: string | null } | null }[],
): string {
  const prior = entries
    .filter((e) => e.mode === "ask" && e.result?.final_answer)
    .slice(-6);
  if (!prior.length) return "";
  const lines = prior.map((e) =>
    `User: ${e.task.slice(0, 400)}\nKodra: ${(e.result?.final_answer || "").slice(0, 600)}`);
  return `[Earlier in this conversation]\n${lines.join("\n\n")}\n\n[New question]\n`;
}

export function newAskRequestId(): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `ask-${Date.now().toString(36)}-${rand}`;
}
