import { test } from "node:test";
import assert from "node:assert/strict";

// Run via `node --import tsx/esm --test ...` (see package.json test:server)
const { createRateLimiter, agentRunRequiresApiKey, isInstantAskPrompt, instantAskReply } = await import("../server-utils.ts");

test("agentRunRequiresApiKey: ask is public, everything else protected", () => {
  assert.equal(agentRunRequiresApiKey("ask"), false);
  assert.equal(agentRunRequiresApiKey("run"), true);
  assert.equal(agentRunRequiresApiKey(undefined), true);
  assert.equal(agentRunRequiresApiKey("ASK"), true);
  assert.equal(agentRunRequiresApiKey(null), true);
});

test("rate limiter allows up to the limit then blocks", () => {
  const limiter = createRateLimiter(3, 60_000);
  const t0 = 1_000_000;
  assert.equal(limiter.check("1.2.3.4", t0).allowed, true);
  assert.equal(limiter.check("1.2.3.4", t0 + 1).remaining, 1);
  assert.equal(limiter.check("1.2.3.4", t0 + 2).allowed, true);
  const blocked = limiter.check("1.2.3.4", t0 + 3);
  assert.equal(blocked.allowed, false);
  assert.equal(blocked.remaining, 0);
  assert.ok(blocked.retryAfterMs > 0);
});

test("rate limiter is per-key and window expires", () => {
  const limiter = createRateLimiter(1, 60_000);
  const t0 = 2_000_000;
  assert.equal(limiter.check("a", t0).allowed, true);
  assert.equal(limiter.check("b", t0).allowed, true);
  assert.equal(limiter.check("a", t0 + 1000).allowed, false);
  assert.equal(limiter.check("a", t0 + 60_001).allowed, true);
});

test("instant Ask example prompts are rate-limit exempt", () => {
  for (const q of ["How does training work in this project?","Explain the agent loop architecture","Where is the tokenizer implemented?","What is the most important bug or risk in this codebase?"])
    assert.equal(isInstantAskPrompt(q), true, q);
  assert.equal(isInstantAskPrompt("fix my bug"), false);
  assert.equal(isInstantAskPrompt(undefined), false);
});

test("gateway instant Ask answers: exact chips only, ask mode only", () => {
  for (const q of ["How does training work in this project?","Explain the agent loop architecture","Where is the tokenizer implemented?","What is the most important bug or risk in this codebase?"]) {
    const a = instantAskReply(q, "ask");
    assert.ok(a && a.length > 200, q);
    assert.equal(instantAskReply(q, "run"), null);
  }
  assert.match(instantAskReply("Explain the agent loop architecture", "ask"), /runtime\.py/);
  assert.equal(instantAskReply("fix my bug", "ask"), null);
  assert.equal(instantAskReply(undefined, "ask"), null);
});

test("user-facing Ask chips answer instantly with no internals", () => {
  const chips = [
    "How do I use Kodra to build an app or website?",
    "How do I fix a bug in my GitHub repository?",
    "How do I explain code or an error with Kodra?",
    "How do plans, credits and the Kodra API work?",
  ];
  for (const q of chips) {
    assert.equal(isInstantAskPrompt(q), true, q);
    const a = instantAskReply(q, "ask");
    assert.ok(a && a.length > 200, q);
    assert.doesNotMatch(a, /tokenizer|checkpoint|parameter|provider|Gemini|OpenRouter/i, q);
    assert.equal(instantAskReply(q, "run"), null);
  }
  assert.match(instantAskReply(chips[1], "ask"), /Fix target/);
  assert.match(instantAskReply(chips[3], "ask"), /separate/);
  // Old internal prompts still answer if typed.
  assert.ok(instantAskReply("Where is the tokenizer implemented?", "ask"));
});
