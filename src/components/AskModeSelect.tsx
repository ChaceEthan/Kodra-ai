import React, { useEffect, useRef, useState } from "react";
import { Brain, Check, ChevronDown, Coins, Sparkles } from "lucide-react";
import {
  ASK_MODE_OPTIONS, askModeCredits, type AskIntelligenceMode,
} from "../askModes";

/** Compact Ask intelligence selector inside the composer (PR #109).
 * Module-level component (stable identity, no remount) and
 * pointer-down default prevented so choosing a mode never steals
 * focus from the textarea or dismisses the mobile keyboard.
 * Auto = single pass, 1 credit. Deep Think = analyze + verify
 * passes on the backend, 3 credits. Build controls never appear
 * in Ask, and this selector never appears in Build. */
export const AskModeSelect: React.FC<{
  value: AskIntelligenceMode;
  onChange: (mode: AskIntelligenceMode) => void;
  disabled?: boolean;
}> = ({ value, onChange, disabled }) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLSpanElement>(null);
  const current = ASK_MODE_OPTIONS.find((o) => o.value === value)
    || ASK_MODE_OPTIONS[0];

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    const onPointer = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const Icon = value === "deep" ? Brain : Sparkles;
  return (
    <span ref={rootRef} className="relative shrink-0">
      <button
        type="button"
        disabled={disabled}
        aria-label="Intelligence mode"
        aria-haspopup="listbox"
        aria-expanded={open}
        title={`${current.label} - ${current.description}`}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex h-9 max-w-[118px] items-center gap-1 rounded-full border border-white/10 bg-white/5 px-2 text-[11px] sm:max-w-[132px] sm:px-2.5 sm:text-xs font-medium text-slate-200 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-50"
      >
        <Icon className="h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
        <span className="truncate">{current.label}</span>
        <ChevronDown className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true" />
      </button>
      {open && (
        <span
          role="listbox"
          aria-label="Intelligence mode"
          className="absolute bottom-full left-0 z-30 mb-2 block w-64 max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-white/10 bg-[#2a2a2a] p-1.5 shadow-2xl"
        >
          {ASK_MODE_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              role="option"
              aria-selected={value === option.value}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => { onChange(option.value); setOpen(false); }}
              className={`flex w-full items-start gap-2 rounded-xl px-3 py-2.5 text-left transition-colors hover:bg-white/10 ${value === option.value ? "bg-cyan-500/10" : ""}`}
            >
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium text-white">{option.label}</span>
                <span className="mt-0.5 block text-[11px] leading-snug text-slate-400">{option.description}</span>
              </span>
              {value === option.value && (
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
              )}
            </button>
          ))}
        </span>
      )}
    </span>
  );
};

/** Subtle real-cost indicator for the selected Ask mode. */
export const AskCreditIndicator: React.FC<{
  mode: AskIntelligenceMode;
}> = ({ mode }) => {
  const credits = askModeCredits(mode);
  return (
    <span
      title={`${credits} credit${credits === 1 ? "" : "s"} per question when logged in; greetings are free`}
      aria-label={`${credits} credits per question`}
      className="inline-flex h-9 shrink-0 items-center gap-0.5 rounded-full px-1 text-[11px] text-slate-500"
    >
      <Coins className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      {credits}
      <span className="hidden min-[420px]:inline">credits</span>
    </span>
  );
};
