import type { ChatEntry } from "./components/AgentChat";

export interface Conversation {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  entries: ChatEntry[];
  archived?: boolean;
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

/**
 * The active conversation: once a draft's first message lands it is
 * stored in history under the same id, so history must win over the
 * (still empty) draft object — otherwise the chat snaps back to the
 * empty state and the sent message never shows.
 */
export function resolveActiveConversation(
  conversations: Conversation[],
  draft: Conversation,
  activeId: string | null,
): Conversation {
  return conversations.find((c) => c.id === activeId) ?? draft;
}

/**
 * Apply an entries update to the active conversation. A draft that is
 * not in history yet joins history on its first non-empty update;
 * empty updates never create blank history entries.
 */
export function applyEntriesUpdate(
  conversations: Conversation[],
  draft: Conversation,
  activeId: string,
  update: ChatEntry[] | ((prev: ChatEntry[]) => ChatEntry[]),
): Conversation[] {
  if (!conversations.some((c) => c.id === activeId)) {
    const entries = typeof update === "function" ? update([]) : update;
    if (entries.length === 0) return conversations;
    return [
      {
        ...draft,
        id: activeId,
        entries,
        title: titleFromTask(entries[0].task || entries[0].voice?.transcript || ""),
        updatedAt: Date.now(),
      },
      ...conversations,
    ];
  }
  return conversations.map((c) => {
    if (c.id !== activeId) return c;
    const entries = typeof update === "function" ? update(c.entries) : update;
    return {
      ...c,
      entries,
      title:
        c.entries.length === 0 && entries.length > 0
          ? titleFromTask(entries[0].task || entries[0].voice?.transcript || "")
          : c.title,
      updatedAt: Date.now(),
    };
  });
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

/** Cap persisted image data (~1.2M chars total): newest chats keep
 * their large bubble images, oldest images drop first so history
 * text always survives localStorage limits. */
export const MAX_HISTORY_IMAGE_CHARS = 1_200_000;
export function fitConversationsForStorage(
  conversations: Conversation[],
): Conversation[] {
  let budget = MAX_HISTORY_IMAGE_CHARS;
  return conversations.map((c) => ({
    ...c,
    entries: c.entries.map((e) => {
      // Images and voice-note audio share one history budget;
      // newest keep theirs, oldest media drops, text/transcript
      // always survives.
      let out = e;
      if (e.voice?.dataUrl) {
        if (e.voice.dataUrl.length <= budget) {
          budget -= e.voice.dataUrl.length;
        } else {
          out = { ...out, voice: { ...e.voice, dataUrl: "" } };
        }
      }
      if (!out.images?.length) return out;
      const kept = out.images.filter((img) => {
        if (img.dataUrl.length > budget) return false;
        budget -= img.dataUrl.length;
        return true;
      });
      return kept.length ? { ...out, images: kept }
                         : { ...out, images: undefined };
    }),
  }));
}

export function saveConversations(owner: ConversationOwner, conversations: Conversation[]): void {
  const fitted = fitConversationsForStorage(
    conversations.slice(0, MAX_CONVERSATIONS));
  try {
    localStorage.setItem(storageKey(owner), JSON.stringify(fitted));
  } catch {
    // Still too large: retry without any images, keep the text.
    try {
      localStorage.setItem(storageKey(owner), JSON.stringify(
        fitted.map((c) => ({ ...c, entries: c.entries.map(
          (e) => ({ ...e, images: undefined,
                    voice: e.voice ? { ...e.voice, dataUrl: "" }
                                   : undefined })) }))));
    } catch {
      // Storage unavailable: chat still works for this session.
    }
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

// -- Server history (PR #105) --------------------------------------
// Ask chats persist on the server (Postgres in production) so History
// survives refresh, logout/login and device changes. localStorage
// remains an offline cache + the source for one-time recovery import.

export interface ConversationSummary {
  id: string;
  title: string;
  archived: boolean;
  created_at: number | null;
  updated_at: number | null;
  entry_count: number;
  preview: string;
}

/** Only Ask/GitHub-fix chats sync; Build app chats stay in My Apps. */
export function isAskConversation(c: Conversation): boolean {
  return c.entries.some((e) => e.mode !== "build" || e.githubFix);
}

export function conversationSearchText(c: Conversation): string {
  return [c.title, ...c.entries.flatMap((e) => [
    e.task, e.result?.final_answer ?? "", e.voice?.transcript ?? "",
  ])].join(" ").toLowerCase();
}

export function searchConversations(
  conversations: Conversation[], query: string,
): Conversation[] {
  const q = query.trim().toLowerCase();
  const sorted = [...conversations].sort((a, b) => b.updatedAt - a.updatedAt);
  return q ? sorted.filter((c) => conversationSearchText(c).includes(q))
           : sorted;
}

export type HistoryGroup = "Today" | "Yesterday" | "Previous 7 days"
  | "Previous 30 days" | "Older";

export function groupConversations(
  conversations: Conversation[], now = Date.now(),
): { label: HistoryGroup; items: Conversation[] }[] {
  const day = 86_400_000;
  const startOfToday = new Date(now).setHours(0, 0, 0, 0);
  const buckets: Record<HistoryGroup, Conversation[]> = {
    Today: [], Yesterday: [], "Previous 7 days": [],
    "Previous 30 days": [], Older: [],
  };
  for (const c of searchConversations(conversations, "")) {
    const t = c.updatedAt;
    if (t >= startOfToday) buckets.Today.push(c);
    else if (t >= startOfToday - day) buckets.Yesterday.push(c);
    else if (t >= startOfToday - 7 * day) buckets["Previous 7 days"].push(c);
    else if (t >= startOfToday - 30 * day) buckets["Previous 30 days"].push(c);
    else buckets.Older.push(c);
  }
  return (Object.keys(buckets) as HistoryGroup[])
    .filter((label) => buckets[label].length > 0)
    .map((label) => ({ label, items: buckets[label] }));
}

/** Merge server records into the local cache: newest copy wins,
 * local media (images/voice bytes the server strips) is preserved
 * when the local copy is at least as new. No duplicates by id. */
export function mergeServerConversations(
  local: Conversation[], server: Conversation[],
): Conversation[] {
  const byId = new Map(local.map((c) => [c.id, c]));
  for (const remote of server) {
    const mine = byId.get(remote.id);
    if (!mine || remote.updatedAt > mine.updatedAt) byId.set(remote.id, remote);
  }
  return [...byId.values()].sort((a, b) => b.updatedAt - a.updatedAt);
}

export function serverRecordToConversation(r: any): Conversation {
  return {
    id: r.id,
    title: r.title || "New chat",
    archived: Boolean(r.archived),
    createdAt: Math.round((r.created_at ?? 0) * 1000) || Date.now(),
    updatedAt: Math.round((r.updated_at ?? 0) * 1000) || Date.now(),
    entries: Array.isArray(r.entries) ? r.entries : [],
  };
}

async function convFetch(path: string, init: RequestInit = {}) {
  const { apiFetch } = await import("./api");
  return apiFetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
  });
}

export async function fetchServerConversations(
  query = "", archived?: boolean, limit = 50, offset = 0,
): Promise<{ conversations: ConversationSummary[]; total: number;
             has_more: boolean }> {
  const params = new URLSearchParams({ query, limit: String(limit),
                                         offset: String(offset) });
  if (archived !== undefined) params.set("archived", String(archived));
  const res = await convFetch(`/api/conversations?${params}`);
  if (!res.ok) throw new Error(`History failed (${res.status})`);
  return res.json();
}

export async function fetchServerConversation(
  id: string,
): Promise<Conversation> {
  const res = await convFetch(`/api/conversations/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error(`Conversation failed (${res.status})`);
  return serverRecordToConversation((await res.json()).conversation);
}

export async function syncConversation(c: Conversation): Promise<void> {
  if (!isAskConversation(c)) return;
  await convFetch(`/api/conversations/${encodeURIComponent(c.id)}`, {
    method: "PUT",
    body: JSON.stringify({ title: c.title, archived: Boolean(c.archived),
      createdAt: c.createdAt, updatedAt: c.updatedAt, entries: c.entries }),
  });
}

export async function importLocalConversations(
  conversations: Conversation[],
): Promise<void> {
  const ask = conversations.filter(isAskConversation).slice(0, 100);
  if (!ask.length) return;
  await convFetch("/api/conversations/import", {
    method: "POST",
    body: JSON.stringify({ conversations: ask.map((c) => ({
      id: c.id, title: c.title, archived: Boolean(c.archived),
      createdAt: c.createdAt, updatedAt: c.updatedAt, entries: c.entries,
    })) }),
  });
}

export async function deleteServerConversation(id: string): Promise<void> {
  await convFetch(`/api/conversations/${encodeURIComponent(id)}`,
                  { method: "DELETE" });
}
