import { test } from "node:test";
import assert from "node:assert/strict";

// Run via `node --import tsx/esm --test ...` (see package.json test:server)
const { friendlyError, hasInternals, serverErrorMessage, answerTextForDisplay } =
  await import("../src/friendlyError.ts");
const { instantAskReply, isInstantAskPrompt } = await import("../server-utils.ts");

const CHIPS = [
  "How does training work in this project?",
  "Explain the agent loop architecture",
  "Where is the tokenizer implemented?",
  "What is the most important bug or risk in this codebase?",
];

// Phone regression 2026-12-27: successful instant answers were run
// through the internal-error filter, whose bare /token|checkpoint|quota/
// patterns matched the answers themselves. Only the agent-loop answer
// (no such word) displayed; the other three showed generic/busy errors
// while the server returned instant success.
test("all four instant Ask answers display verbatim on success", () => {
  for (const q of CHIPS) {
    const answer = instantAskReply(q, "ask");
    assert.ok(answer, q);
    assert.equal(answerTextForDisplay(answer, true, false), answer, q);
    assert.equal(hasInternals(answer), false, q);
  }
});

test("failed results still get friendly errors, developer mode verbatim", () => {
  assert.match(answerTextForDisplay("Gemini quota exceeded", false, false), /busy/);
  assert.equal(answerTextForDisplay("Gemini quota exceeded", false, true), "Gemini quota exceeded");
  assert.match(friendlyError("out of credits"), /out of credits/);
  assert.match(friendlyError("session expired"), /Log in again/);
  assert.match(friendlyError("Unauthorized"), /don't have access/);
});

test("serverErrorMessage reads string error bodies (gateway shape)", () => {
  assert.equal(serverErrorMessage({ success: false, error: "Kodra is busy right now. Try again in a minute." }, 429),
    "Kodra is busy right now. Try again in a minute.");
  assert.equal(serverErrorMessage({ detail: "nope" }, 400), "nope");
  assert.equal(serverErrorMessage({ error: { message: "nested" } }, 500), "nested");
  assert.equal(serverErrorMessage(null, 503), "Request failed (HTTP 503)");
});

test("instant matching tolerates case, spacing, punctuation, mode casing", () => {
  assert.ok(instantAskReply("Where is the tokenizer implemented", "ask"));
  assert.ok(instantAskReply("  where is the tokenizer implemented?  ", "Ask"));
  assert.ok(instantAskReply("HOW DOES TRAINING WORK IN THIS PROJECT?!", "ASK"));
  assert.equal(isInstantAskPrompt("Explain the agent loop architecture."), true);
  assert.equal(instantAskReply("Explain the agent loop architecture", "run"), null);
  assert.equal(instantAskReply("fix my bug", "ask"), null);
});

// PR #102: distinct build failures must not re-collapse to busy.
test("distinct build failure messages pass through verbatim", () => {
  for (const msg of [
    "Kodra's building capacity is full right now, so your app was not built. Your credits were not charged. Tap Retry build in a minute - your prompt is saved.",
    "That build took too long and stopped before finishing, so your app was not built. Your credits were not charged. Tap Retry build and Kodra will try a smaller, faster version - your prompt is saved.",
    "Kodra generated an incomplete app, so it was not saved as a finished build. Your credits were not charged. Tap Retry build and Kodra will repair the missing parts - your prompt is saved.",
  ]) {
    assert.equal(friendlyError(msg), msg);
    assert.doesNotMatch(friendlyError(msg), /Allow build/);
  }
});
