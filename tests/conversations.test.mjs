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

import { groupConversations, isAskConversation,
         mergeServerConversations, searchConversations }
  from "../src/conversations.ts";
import { readFileSync } from "node:fs";

test("search matches title and message content, newest first", () => {
  const a = { ...newConversation(), title: "Alpha", updatedAt: 100,
              entries: [entry("hello")] };
  const b = { ...newConversation(), title: "Beta", updatedAt: 200,
              entries: [{ task: "q", mode: "ask",
                          result: { final_answer: "python help" } }] };
  assert.deepEqual(searchConversations([a, b], "python").map((c) => c.title),
                   ["Beta"]);
  assert.deepEqual(searchConversations([a, b], "").map((c) => c.title),
                   ["Beta", "Alpha"]);
});

test("history groups by recency", () => {
  const now = new Date("2026-12-28T12:00:00").getTime();
  const mk = (daysAgo) => ({ ...newConversation(),
    updatedAt: now - daysAgo * 86_400_000, entries: [entry("x")] });
  const groups = groupConversations(
    [mk(0), mk(1), mk(3), mk(10), mk(60)], now);
  assert.deepEqual(groups.map((g) => g.label),
    ["Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older"]);
});

test("server merge dedupes by id, newest wins; build chats excluded", () => {
  const local = { ...newConversation(), id: "c_1", updatedAt: 200,
                  entries: [entry("local")] };
  const stale = { ...local, updatedAt: 100, entries: [entry("stale")] };
  const fresh = { ...newConversation(), id: "c_2", updatedAt: 300,
                  entries: [entry("from server")] };
  const merged = mergeServerConversations([local], [stale, fresh]);
  assert.deepEqual(merged.map((c) => c.id), ["c_2", "c_1"]);
  assert.equal(merged[1].entries[0].task, "local");
  assert.equal(isAskConversation(
    { entries: [{ task: "b", mode: "build" }] }), false);
  assert.equal(isAskConversation(
    { entries: [{ task: "a", mode: "ask" }] }), true);
});

test("sidebar: New Chat + Search Chats, Developers exactly once", () => {
  const src = readFileSync(new URL("../src/components/Sidebar.tsx",
                                   import.meta.url), "utf8");
  assert.match(src, /New Chat/);
  assert.match(src, /Search Chats/);
  assert.equal((src.match(/>Developers</g) ?? []).length, 1);
  assert.doesNotMatch(src, /\["DEVELOPERS"/);
  for (const label of ["EXPLORE", "BUILD", "Playground", "History",
                       "New App", "My Apps", "Gallery",
                       "Developer Console", "Documentation",
                       "Billing", "Settings", "Help & Support"]) {
    assert.ok(src.includes(label), label);
  }
});
