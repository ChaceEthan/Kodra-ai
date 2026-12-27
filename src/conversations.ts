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
        title: titleFromTask(entries[0].task),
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
          ? titleFromTask(entries[0].task)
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
