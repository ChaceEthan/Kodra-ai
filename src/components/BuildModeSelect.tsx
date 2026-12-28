import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Coins, Pencil, Play, X } from "lucide-react";
import {
  BUILD_CREDIT_COST, BUILD_MODE_OPTIONS, structuredPlan,
  type BuildModePref,
} from "../buildPlan";

/** Compact Build Mode dropdown inside the composer (PR #108),
 * replacing the two large Auto Build / Plan First buttons that used
 * to sit above it. Module-level component with stable identity, and
 * pointer-down default is prevented so choosing a mode never steals
 * focus from the prompt textarea or dismisses the mobile keyboard. */
export const BuildModeSelect: React.FC<{
  value: BuildModePref;
  onChange: (mode: BuildModePref) => void;
  disabled?: boolean;
}> = ({ value, onChange, disabled }) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLSpanElement>(null);
  const current = BUILD_MODE_OPTIONS.find((o) => o.value === value)
    || BUILD_MODE_OPTIONS[0];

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

  return (
    <span ref={rootRef} className="relative shrink-0">
      <button
        type="button"
        disabled={disabled}
        aria-label="Build mode"
        aria-haspopup="listbox"
        aria-expanded={open}
        title={`${current.label} - ${current.description}`}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex h-9 max-w-[118px] items-center gap-0.5 rounded-full border border-white/10 bg-white/5 px-2 text-[11px] sm:max-w-[132px] sm:px-2.5 sm:text-xs font-medium text-slate-200 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-50"
      >
        <span className="truncate">{current.label}</span>
        <ChevronDown className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true" />
      </button>
      {open && (
        <span
          role="listbox"
          aria-label="Build mode"
          className="absolute bottom-full left-0 z-30 mb-2 block w-64 max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-white/10 bg-[#2a2a2a] p-1.5 shadow-2xl"
        >
          {BUILD_MODE_OPTIONS.map((option) => (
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

/** The single subtle credit indicator (PR #108): actual cost shown
 * before any chargeable build, nothing repeated around it. */
export const BuildCreditIndicator: React.FC<{ className?: string }> = ({ className = "" }) => (
  <span
    title={`${BUILD_CREDIT_COST} credits per build when logged in`}
    aria-label={`${BUILD_CREDIT_COST} credits per build`}
    className={`inline-flex h-9 shrink-0 items-center gap-0.5 rounded-full px-1 text-[11px] text-slate-500 ${className}`}
  >
    <Coins className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
    {BUILD_CREDIT_COST}
    <span className="hidden min-[420px]:inline">credits</span>
  </span>
);

/** Structured Plan First card: overview, pages, features, UI, stack,
 * backend, database, auth and steps, with Approve & Build / Edit
 * Plan / Cancel. Nothing is generated or charged before approval. */
export const BuildPlanView: React.FC<{
  prompt: string;
  isUpdate?: boolean;
  onApprove: () => void;
  onEdit: (prompt: string) => void;
  onCancel: () => void;
}> = ({ prompt, isUpdate, onApprove, onEdit, onCancel }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(prompt);
  const plan = structuredPlan(prompt, isUpdate);
  const sections: [string, string][] = [
    ["Project overview", plan.overview],
    ["UI design direction", plan.uiDirection],
    ["Technology stack", plan.stack],
    ["Backend", plan.backend],
    ["Database", plan.database],
    ["Authentication", plan.auth],
  ];
  return (
    <div className="overflow-hidden rounded-2xl border border-cyan-500/25 bg-[#1c1c1c]">
      <div className="px-4 py-3.5">
        <p className="text-sm font-semibold text-white">{plan.title}</p>
        <p className="mt-1 text-xs text-slate-400">
          Review the plan - nothing is built or charged until you approve
          ({BUILD_CREDIT_COST} credits when logged in).
        </p>
        {editing ? (
          <div className="mt-3">
            <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-500" htmlFor="kodra-plan-edit">
              Edit plan
            </label>
            <textarea
              id="kodra-plan-edit"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              rows={5}
              maxLength={12000}
              autoFocus
              className="mt-1.5 w-full resize-y rounded-xl border border-white/10 bg-white/5 px-3 py-2.5 text-sm leading-relaxed text-white placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
            />
            <div className="mt-2.5 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={!draft.trim()}
                onClick={() => { setEditing(false); onEdit(draft.trim()); }}
                className="rounded-full bg-cyan-500 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-400 disabled:opacity-50"
              >
                Update plan
              </button>
              <button
                type="button"
                onClick={() => { setDraft(prompt); setEditing(false); }}
                className="rounded-full border border-white/15 px-4 py-2 text-sm text-slate-200 hover:text-white"
              >
                Back
              </button>
            </div>
          </div>
        ) : (
          <>
            <dl className="mt-3 space-y-2.5 text-[13px] leading-relaxed">
              {sections.map(([label, text]) => (
                <div key={label}>
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</dt>
                  <dd className="mt-0.5 text-slate-300">{text}</dd>
                </div>
              ))}
              <div>
                <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Required pages</dt>
                <dd className="mt-0.5 text-slate-300">{plan.pages.join(" → ")}</dd>
              </div>
              <div>
                <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Features</dt>
                <dd>
                  <ul className="mt-1 space-y-1">
                    {plan.features.map((f) => (
                      <li key={f} className="flex items-start gap-2 text-slate-200">
                        <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" /> {f}
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
              <div>
                <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Implementation steps</dt>
                <dd>
                  <ol className="mt-1 list-decimal space-y-1 pl-5 text-slate-300">
                    {plan.steps.map((s) => <li key={s}>{s}</li>)}
                  </ol>
                </dd>
              </div>
            </dl>
            <div className="mt-4 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={onApprove}
                className="inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-400"
              >
                <Play className="h-4 w-4" aria-hidden="true" /> Approve &amp; Build
              </button>
              <button
                type="button"
                onClick={() => { setDraft(prompt); setEditing(true); }}
                className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-4 py-2 text-sm text-slate-200 hover:text-white"
              >
                <Pencil className="h-4 w-4" aria-hidden="true" /> Edit Plan
              </button>
              <button
                type="button"
                onClick={onCancel}
                className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-4 py-2 text-sm text-slate-200 hover:text-white"
              >
                <X className="h-4 w-4" aria-hidden="true" /> Cancel
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
};
