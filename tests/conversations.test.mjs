import assert from "node:assert/strict";
import test from "node:test";
import {
  applyEntriesUpdate,
  newConversation,
  resolveActiveConversation,
} from "../src/conversations.ts";

const entry = (task) => ({ id: `e_${task}`, task, mode: "ask", status: "done" });

test("first send from clean draft shows entries instead of snapping back to empty", () => {
  const draft = newConversation();
  let conversations = [];
  // AgentChat appends the user entry, then patches in the answer.
  conversations = applyEntriesUpdate(conversations, draft, draft.id, (prev) => [
    ...prev,
    entry("hello"),
  ]);
  const active = resolveActiveConversation(conversations, draft, draft.id);
  assert.equal(active.entries.length, 1);
  assert.equal(active.entries[0].task, "hello");
  assert.equal(active.title, "hello");

  conversations = applyEntriesUpdate(conversations, draft, draft.id, (prev) => [
    ...prev,
    entry("answer"),
  ]);
  assert.equal(conversations.length, 1, "no duplicate conversation");
  assert.equal(
    resolveActiveConversation(conversations, draft, draft.id).entries.length,
    2,
  );
});

test("empty update never creates a blank history entry", () => {
  const draft = newConversation();
  assert.deepEqual(applyEntriesUpdate([], draft, draft.id, []), []);
  assert.equal(resolveActiveConversation([], draft, draft.id), draft);
});

test("old chat from history resolves and updates in place", () => {
  const draft = newConversation();
  const old = { ...newConversation(), title: "Old", entries: [entry("before")] };
  const conversations = applyEntriesUpdate([old], draft, old.id, (prev) => [
    ...prev,
    entry("after"),
  ]);
  assert.equal(conversations.length, 1);
  assert.equal(
    resolveActiveConversation(conversations, draft, old.id).entries.length,
    2,
  );
});
