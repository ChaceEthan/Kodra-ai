import React, { useState } from "react";
import { MessageSquarePlus, Pencil, Search, Trash2, X } from "lucide-react";
import { TOOLS } from "../tools";
import type { Conversation } from "../conversations";

interface SidebarProps {
  conversations: Conversation[];
  activeConversationId: string | null;
  activeView: string; // "chat" or a tool id
  paramCount: string;
  backendConnected?: boolean;
  checkpointLoaded?: boolean;
  onNewChat: () => void;
  onSelectConversation: (id: string) => void;
  onRenameConversation: (id: string, title: string) => void;
  onDeleteConversation: (id: string) => void;
  onOpenTool: (id: string) => void;
  onClose?: () => void; // mobile drawer
}

export const Sidebar: React.FC<SidebarProps> = ({
  conversations,
  activeConversationId,
  activeView,
  paramCount,
  backendConnected,
  checkpointLoaded,
  onNewChat,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onOpenTool,
  onClose,
}) => {
  const [query, setQuery] = useState("");
  const visible = conversations.filter((c) =>
    c.title.toLowerCase().includes(query.trim().toLowerCase()),
  );

  const rename = (c: Conversation) => {
    const title = window.prompt("Rename chat", c.title);
    if (title && title.trim()) onRenameConversation(c.id, title.trim());
  };

  return (
    <div className="flex h-full w-72 flex-col bg-[#171717] text-slate-200">
      {/* Brand */}
      <div className="flex items-center gap-2.5 px-4 pt-4 pb-2">
        <img
          src="/public/branding/kodra_logo_icon.svg"
          alt=""
          className="h-7 w-7 object-contain"
          onError={(e) => {
            e.currentTarget.style.display = "none";
          }}
        />
        <span className="text-[15px] font-semibold tracking-tight text-white">Kodra</span>
        <span className="text-[11px] text-slate-500">{paramCount} params</span>
        {onClose && (
          <button
            onClick={onClose}
            aria-label="Close menu"
            className="ml-auto rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-white lg:hidden"
          >
            <X className="h-5 w-5" />
          </button>
        )}
      </div>

      {/* New chat + search */}
      <div className="space-y-1 px-3 pt-2">
        <button
          onClick={onNewChat}
          className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium text-white transition-colors hover:bg-white/10"
        >
          <MessageSquarePlus className="h-[18px] w-[18px] text-cyan-400" />
          New chat
        </button>
        <label className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-400 focus-within:bg-white/5">
          <Search className="h-[18px] w-[18px] shrink-0" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search chats"
            className="w-full bg-transparent text-slate-200 placeholder:text-slate-500 focus:outline-none"
          />
        </label>
      </div>

      {/* Chat history */}
      <div className="mt-3 min-h-0 flex-1 overflow-y-auto px-3">
        <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Chats
        </p>
        {visible.length === 0 && (
          <p className="px-3 py-2 text-[13px] text-slate-500">
            {conversations.length === 0 ? "No chats yet. Start one above." : "No matches."}
          </p>
        )}
        <ul className="space-y-0.5">
          {visible.map((c) => {
            const active = activeView === "chat" && c.id === activeConversationId;
            return (
              <li key={c.id} className="group relative">
                <button
                  onClick={() => onSelectConversation(c.id)}
                  className={`w-full truncate rounded-xl px-3 py-2.5 pr-16 text-left text-sm transition-colors ${
                    active ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5"
                  }`}
                  title={c.title}
                >
                  {c.title}
                </button>
                <span className="absolute right-1.5 top-1/2 flex -translate-y-1/2 gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 max-lg:opacity-60">
                  <button
                    onClick={() => rename(c)}
                    aria-label={`Rename ${c.title}`}
                    className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-white"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </button>
                  <button
                    onClick={() => onDeleteConversation(c.id)}
                    aria-label={`Delete ${c.title}`}
                    className="rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-red-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </span>
              </li>
            );
          })}
        </ul>

        {/* Tools */}
        <p className="px-3 pt-5 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Tools
        </p>
        <ul className="space-y-0.5 pb-3">
          {TOOLS.map((tool) => {
            const Icon = tool.icon;
            const active = activeView === tool.id;
            return (
              <li key={tool.id}>
                <button
                  onClick={() => onOpenTool(tool.id)}
                  className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm transition-colors ${
                    active ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5"
                  }`}
                >
                  <Icon className={`h-[18px] w-[18px] shrink-0 ${active ? "text-cyan-400" : "text-slate-400"}`} />
                  <span className="min-w-0">
                    <span className="block truncate">{tool.label}</span>
                    <span className="block truncate text-[11px] text-slate-500">{tool.hint}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      {/* Status footer */}
      <div className="border-t border-white/10 px-5 py-3 text-[11px] text-slate-500">
        <span className="flex items-center gap-2">
          <span className={`h-1.5 w-1.5 rounded-full ${backendConnected ? "bg-emerald-400" : "bg-slate-600"}`} />
          Backend {backendConnected ? "connected" : "offline"}
          <span className={`ml-2 h-1.5 w-1.5 rounded-full ${checkpointLoaded ? "bg-emerald-400" : "bg-slate-600"}`} />
          Checkpoint {checkpointLoaded ? "loaded" : "not loaded"}
        </span>
      </div>
    </div>
  );
};
