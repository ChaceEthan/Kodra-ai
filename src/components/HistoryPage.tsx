import React, { useEffect, useMemo, useRef, useState } from "react";
import { Archive, ArchiveRestore, MessageSquare, MoreVertical,
         Pencil, Plus, Search, Trash2 } from "lucide-react";
import { groupConversations, isAskConversation,
         searchConversations, type Conversation } from "../conversations";

interface Props {
  conversations: Conversation[];
  loggedIn: boolean;
  syncState: "idle" | "loading" | "error";
  initialQuery?: string;
  onOpen: (id: string) => void;
  onNewChat: () => void;
  onRename: (id: string, title: string) => void;
  onArchive: (id: string, archived: boolean) => void;
  onDelete: (id: string) => void;
}

const PAGE = 50;

/** Canonical Ask conversation history (PR #105): grouped, searchable,
 * server-backed when logged in. Build app chats and API projects
 * never appear here. */
export const HistoryPage: React.FC<Props> = ({
  conversations, loggedIn, syncState, initialQuery = "",
  onOpen, onNewChat, onRename, onArchive, onDelete,
}) => {
  const [query, setQuery] = useState(initialQuery);
  const [showArchived, setShowArchived] = useState(false);
  const [visibleCount, setVisibleCount] = useState(PAGE);
  const [menuId, setMenuId] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  useEffect(() => { searchRef.current?.focus(); }, []);
  useEffect(() => { setVisibleCount(PAGE); }, [query, showArchived]);

  const ask = useMemo(
    () => conversations.filter((c) => c.entries.length > 0
      && isAskConversation(c) && Boolean(c.archived) === showArchived),
    [conversations, showArchived]);
  const matched = useMemo(
    () => searchConversations(ask, query), [ask, query]);
  const groups = useMemo(
    () => groupConversations(matched.slice(0, visibleCount)), [matched, visibleCount]);

  return (
    <div className="mx-auto w-full max-w-3xl">
      <div className="flex items-center gap-3">
        <h1 className="flex-1 text-xl font-semibold text-white">History</h1>
        <button onClick={() => setShowArchived(!showArchived)}
          className="rounded-full border border-white/10 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/5">
          {showArchived ? "← History" : "Archived"}
        </button>
        <button onClick={onNewChat}
          className="flex items-center gap-1.5 rounded-full bg-cyan-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500">
          <Plus className="h-3.5 w-3.5" /> New Chat
        </button>
      </div>
      <label className="mt-4 flex items-center gap-2.5 rounded-2xl border border-white/10 bg-white/5 px-3.5 py-2.5 focus-within:border-cyan-500/50">
        <Search className="h-4 w-4 shrink-0 text-slate-400" />
        <input ref={searchRef} value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search chats" aria-label="Search chats"
          className="w-full bg-transparent text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none" />
      </label>
      {!loggedIn && (
        <p className="mt-3 text-[13px] text-slate-500">
          You are browsing as a guest: chats are kept on this device.
          Log in and they are saved to your account.
        </p>)}
      {syncState === "loading" && (
        <p className="mt-6 text-sm text-slate-400">Loading your chats…</p>)}
      {syncState === "error" && (
        <p className="mt-6 rounded-2xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-200">
          Could not reach the server, so this shows chats saved on this
          device. They will sync when you are back online.
        </p>)}
      {matched.length === 0 && syncState !== "loading" && (
        <div className="mt-10 text-center">
          <MessageSquare className="mx-auto h-8 w-8 text-slate-600" />
          <p className="mt-3 text-sm text-slate-400">
            {query ? "No chats match your search."
              : showArchived ? "No archived chats."
              : "No chats yet. Start your first conversation."}
          </p>
          {!query && !showArchived && (
            <button onClick={onNewChat}
              className="mt-4 rounded-full bg-cyan-600 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-500">
              New Chat
            </button>)}
        </div>)}
      {groups.map(({ label, items }) => (
        <section key={label} className="mt-6">
          <h2 className="px-1 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            {label}
          </h2>
          <ul className="space-y-0.5">
            {items.map((c) => (
              <li key={c.id} className="relative">
                <button onClick={() => onOpen(c.id)}
                  className="flex w-full items-center gap-3 rounded-2xl px-3 py-2.5 pr-11 text-left hover:bg-white/5">
                  <MessageSquare className="h-[18px] w-[18px] shrink-0 text-slate-500" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm text-slate-100">{c.title}</span>
                    <span className="block text-[11px] text-slate-500">
                      {new Date(c.updatedAt).toLocaleString()}
                    </span>
                  </span>
                </button>
                <button aria-label={`Actions for ${c.title}`}
                  aria-expanded={menuId === c.id}
                  onClick={() => setMenuId(menuId === c.id ? null : c.id)}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
                  <MoreVertical className="h-4 w-4" />
                </button>
                {menuId === c.id && (
                  <div className="absolute right-2 top-full z-20 w-44 rounded-2xl border border-white/10 bg-[#242424] p-1.5 shadow-2xl">
                    <button onClick={() => { setMenuId(null);
                        const t = window.prompt("Rename chat", c.title);
                        if (t?.trim()) onRename(c.id, t.trim()); }}
                      className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-200 hover:bg-white/10">
                      <Pencil className="h-4 w-4 text-slate-400" /> Rename
                    </button>
                    <button onClick={() => { setMenuId(null);
                        onArchive(c.id, !c.archived); }}
                      className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-200 hover:bg-white/10">
                      {c.archived
                        ? <><ArchiveRestore className="h-4 w-4 text-slate-400" /> Restore</>
                        : <><Archive className="h-4 w-4 text-slate-400" /> Archive</>}
                    </button>
                    <button onClick={() => { setMenuId(null);
                        if (window.confirm(
                          `Delete chat "${c.title}" permanently? This does not delete your apps or API projects.`))
                          onDelete(c.id); }}
                      className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-red-300 hover:bg-white/10">
                      <Trash2 className="h-4 w-4" /> Delete
                    </button>
                  </div>)}
              </li>))}
          </ul>
        </section>))}
      {matched.length > visibleCount && (
        <button onClick={() => setVisibleCount(visibleCount + PAGE)}
          className="mt-6 w-full rounded-2xl border border-white/10 py-2.5 text-sm text-slate-300 hover:bg-white/5">
          Load more ({matched.length - visibleCount} older)
        </button>)}
    </div>
  );
};
