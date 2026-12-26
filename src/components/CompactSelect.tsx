import React, { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, Lock, Search } from "lucide-react";

export interface CompactOption {
  value: string;
  title: string;
  subtitle?: string;
  locked?: boolean;
}

interface Props {
  value: string;
  options: CompactOption[];
  placeholder: string;
  searchPlaceholder: string;
  ariaLabel: string;
  onChange: (value: string) => void;
  /** Open upward — for pickers sitting above the chat composer. */
  dropUp?: boolean;
}

/** Compact custom dropdown — replaces native <select> (huge Android list). */
export const CompactSelect: React.FC<Props> = ({
  value, options, placeholder, searchPlaceholder, ariaLabel, onChange, dropUp,
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const selected = options.find((o) => o.value === value);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((o) =>
      `${o.title} ${o.subtitle ?? ""}`.toLowerCase().includes(q));
  }, [options, query]);

  useEffect(() => {
    if (!open) return;
    searchRef.current?.focus();
    const onDoc = (e: MouseEvent | TouchEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("touchstart", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("touchstart", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button" aria-label={ariaLabel} aria-haspopup="listbox" aria-expanded={open}
        onClick={() => { setOpen(!open); setQuery(""); }}
        className="flex w-full items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2.5 text-left text-sm focus:border-cyan-500 focus:outline-none"
      >
        {selected ? (
          <span className="min-w-0 flex-1 truncate">
            <span className="font-semibold text-slate-100">{selected.title}</span>
            {selected.subtitle && <span className="ml-2 text-xs text-slate-500">{selected.subtitle}</span>}
          </span>
        ) : (
          <span className="flex-1 text-slate-500">{placeholder}</span>
        )}
        {selected?.locked && <Lock className="h-3.5 w-3.5 shrink-0 text-slate-500" />}
        <ChevronDown className={`h-4 w-4 shrink-0 text-slate-500 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div
          className={`absolute inset-x-0 z-30 overflow-hidden rounded-xl border border-slate-700 bg-[#1c1c1c] shadow-2xl ${
            dropUp ? "bottom-full mb-1.5" : "top-full mt-1.5"
          }`}
        >
          <div className="flex items-center gap-2 border-b border-white/5 px-3 py-2">
            <Search className="h-4 w-4 shrink-0 text-slate-500" />
            <input
              ref={searchRef} value={query} onChange={(e) => setQuery(e.target.value)}
              placeholder={searchPlaceholder} autoCapitalize="off" autoCorrect="off"
              className="w-full bg-transparent text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none"
            />
          </div>
          <ul role="listbox" className="max-h-64 overflow-y-auto py-1">
            {filtered.length === 0 && (
              <li className="px-3 py-2.5 text-sm text-slate-500">No matches.</li>
            )}
            {filtered.map((o) => (
              <li key={o.value}>
                <button
                  type="button" role="option" aria-selected={o.value === value}
                  onClick={() => { onChange(o.value); setOpen(false); }}
                  className={`flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-white/5 ${o.value === value ? "bg-cyan-500/10" : ""}`}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold leading-tight text-slate-100">{o.title}</span>
                    {o.subtitle && <span className="block truncate text-[11px] leading-tight text-slate-500">{o.subtitle}</span>}
                  </span>
                  {o.locked && <Lock className="h-3.5 w-3.5 shrink-0 text-slate-500" />}
                  {o.value === value && <Check className="h-4 w-4 shrink-0 text-cyan-400" />}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};
