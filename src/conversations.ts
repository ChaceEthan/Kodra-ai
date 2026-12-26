import type { ChatEntry } from "./components/AgentChat";

export interface Conversation {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  entries: ChatEntry[];
}

/**
 * Chat history is namespaced per account so a different person logging
 * in on the same device never sees another account's chats. Anonymous
 * use has its own namespace. History stays on this device only.
 */
export type ConversationOwner = string; // "anon" or "user:<id>"

export function ownerForUser(userId: string | null | undefined): ConversationOwner {
  return userId ? `user:${userId}` : "anon";
}

const LEGACY_STORAGE_KEY = "kodra.conversations.v1";
const LEGACY_ACTIVE_KEY = "kodra.activeConversation.v1";
const MAX_CONVERSATIONS = 100;

const storageKey = (owner: ConversationOwner) => `kodra.conversations.v2.${owner}`;
const activeKey = (owner: ConversationOwner) => `kodra.activeConversation.v2.${owner}`;

export function newConversation(): Conversation {
  const now = Date.now();
  return {
    id: `c_${now.toString(36)}_${Math.random().toString(36).slice(2, 8)}`,
    title: "New chat",
    createdAt: now,
    updatedAt: now,
    entries: [],
  };
}

export function titleFromTask(task: string): string {
  const clean = task.replace(/\s+/g, " ").trim();
  return clean.length > 42 ? `${clean.slice(0, 42)}…` : clean || "New chat";
}

function parseConversations(raw: string | null): Conversation[] {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (c): c is Conversation =>
        c && typeof c.id === "string" && typeof c.title === "string" && Array.isArray(c.entries),
    );
  } catch {
    return [];
  }
}

/**
 * One-time legacy migration: pre-namespace history (shared by whoever
 * used the device) is assigned to the first logged-in account that
 * loads after the update, only if that account has no history yet.
 * Anonymous loads never claim it. After migration the legacy keys are
 * removed so no other account can pick the chats up.
 */
function migrateLegacy(owner: ConversationOwner): void {
  if (owner === "anon") return;
  try {
    if (localStorage.getItem(storageKey(owner)) !== null) return;
    const legacy = localStorage.getItem(LEGACY_STORAGE_KEY);
    if (legacy === null) return;
    localStorage.setItem(storageKey(owner), legacy);
    const legacyActive = localStorage.getItem(LEGACY_ACTIVE_KEY);
    if (legacyActive) localStorage.setItem(activeKey(owner), legacyActive);
    localStorage.removeItem(LEGACY_STORAGE_KEY);
    localStorage.removeItem(LEGACY_ACTIVE_KEY);
  } catch {
    // Storage unavailable; chat still works for this session.
  }
}

export function loadConversations(owner: ConversationOwner): Conversation[] {
  migrateLegacy(owner);
  try {
    return parseConversations(localStorage.getItem(storageKey(owner)));
  } catch {
    return [];
  }
}

export function saveConversations(owner: ConversationOwner, conversations: Conversation[]): void {
  try {
    localStorage.setItem(
      storageKey(owner),
      JSON.stringify(conversations.slice(0, MAX_CONVERSATIONS)),
    );
  } catch {
    // Storage full/unavailable: chat still works for this session.
  }
}

export function loadActiveConversationId(owner: ConversationOwner): string | null {
  migrateLegacy(owner);
  try {
    return localStorage.getItem(activeKey(owner));
  } catch {
    return null;
  }
}

export function saveActiveConversationId(owner: ConversationOwner, id: string | null): void {
  try {
    if (id) localStorage.setItem(activeKey(owner), id);
    else localStorage.removeItem(activeKey(owner));
  } catch {
    // ignore
  }
}
