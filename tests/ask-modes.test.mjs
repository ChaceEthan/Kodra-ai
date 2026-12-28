import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL("../" + p, import.meta.url), "utf8");
const {
  ASK_MODE_OPTIONS, ASK_SUGGESTIONS, askContextPrefix,
  askModeCredits, newAskRequestId, resolveAskMode,
} = await import("../src/askModes.ts");

// PR #109: Ask intelligence selector + welcome refinement.
test("Auto default, Deep Think real cost shown", () => {
  assert.equal(resolveAskMode(null), "auto");
  assert.equal(resolveAskMode("deep"), "deep");
  assert.equal(resolveAskMode("junk"), "auto");
  assert.deepEqual(ASK_MODE_OPTIONS.map((o) => o.label),
    ["Auto", "Deep Think"]);
  assert.equal(askModeCredits("auto"), 1);
  assert.equal(askModeCredits("deep"), 3);
  assert.match(ASK_MODE_OPTIONS[1].description, /analyzes, then verifies/);
  assert.notEqual(newAskRequestId(), newAskRequestId());
});

test("compact suggestions insert functional starters", () => {
  assert.deepEqual(ASK_SUGGESTIONS.map((s) => s.label),
    ["Explain code", "Debug an error", "Analyze a project",
     "Help me learn"]);
  for (const s of ASK_SUGGESTIONS) assert.ok(s.starter.length > 5);
});

test("conversation context is bounded and Ask-only", () => {
  assert.equal(askContextPrefix([]), "");
  const entries = [
    { task: "build me a site", mode: "build",
      result: { final_answer: "built" } },
    { task: "what is recursion?", mode: "ask",
      result: { final_answer: "A function calling itself." } },
  ];
  const prefix = askContextPrefix(entries);
  assert.match(prefix, /Earlier in this conversation/);
  assert.match(prefix, /what is recursion/);
  assert.ok(!prefix.includes("build me a site"));
  assert.match(prefix, /\[New question\]/);
});

test("welcome, selector only in Ask, Build untouched controls", () => {
  const chat = read("src/components/AgentChat.tsx");
  assert.ok(chat.includes('"How can Kodra help?"'));
  assert.ok(chat.includes(
    "Ask, learn, solve problems and explore ideas."));
  assert.ok(chat.includes("ASK_SUGGESTIONS.map"));
  // Intelligence selector in Ask only; Build selector in Build only.
  assert.ok(chat.includes(
    '{mode === "ask" && !fixAttached && ('));
  assert.ok(chat.includes("<AskModeSelect value={askMode}"));
  assert.ok(chat.includes("<AskCreditIndicator mode={askMode} />"));
  assert.ok(chat.includes("<BuildModeSelect value={buildModePref}"));
  // Payload carries mode + idempotency id + context; cancel wired.
  assert.ok(chat.includes("intelligence_mode: intelligence"));
  assert.ok(chat.includes("intelligence_mode: askMode"));
  assert.ok(chat.includes("client_request_id: requestId"));
  assert.ok(chat.includes("askContextPrefix(entries)"));
  assert.ok(chat.includes("askAbortRef.current?.abort()"));
  assert.ok(chat.includes("Deep thinking - analyzing, then verifying"));
});

test("selector stable, accessible, keyboard-safe", () => {
  const s = read("src/components/AskModeSelect.tsx");
  for (const x of ['aria-haspopup="listbox"', 'role="listbox"',
                   'role="option"', "aria-selected", "Escape",
                   "max-w-[calc(100vw-2rem)]",
                   "onMouseDown={(e) => e.preventDefault()}",
                   "export const AskModeSelect"])
    assert.ok(s.includes(x), x);
});

test("gateway: Deep Think bypasses instant, larger step cap", () => {
  const server = read("server.ts");
  assert.ok(server.includes("ASK_DEEP_MAX_STEPS = 10"));
  assert.ok(server.includes(
    '(req.body as any)?.intelligence_mode === "deep"'));
  const backend = read("kodra-core/server/backend.py");
  assert.ok(backend.includes('"ask_deep" if intelligence == "deep"'));
  assert.ok(backend.includes("request_id=ask_request_id"));
  const agent = read("kodra-core/server/agent_api.py");
  assert.ok(agent.includes("deep_analyze_task"));
  assert.ok(agent.includes("deep_verify_task"));
  assert.ok(agent.includes("read_only=(mode == \"ask\")"));
});
