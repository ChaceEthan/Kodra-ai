import React, { useCallback, useEffect, useState } from "react";
import { Check, Copy, ExternalLink, Globe, Loader2, ShieldAlert, Wrench, X } from "lucide-react";
import { apiFetch } from "../api";

export interface PublishableProject {
  id: string;
  title: string;
  published?: boolean;
  public_path?: string | null;
  proposed_slug?: string;
  slug?: string | null;
}

interface Readiness {
  ready: boolean;
  generated?: boolean;
  lifecycle?: string;
  can_repair?: boolean;
  blockers: string[];
  proposed_slug?: string;
  public_path?: string | null;
  project?: PublishableProject & { html?: string };
}

const detailText = (data: any): string =>
  typeof data?.detail === "string" ? data.detail
  : typeof data?.detail?.message === "string" ? data.detail.message
  : "That did not work - try again.";

/** Professional publishing dialog (PR #100): name, proposed URL with
 *  configurable slug, real readiness/validation, Publish/Update,
 *  specific blockers + Repair & Validate, Visit/Copy when live. */
export const PublishDialog: React.FC<{
  project: PublishableProject;
  onClose: () => void;
  onChanged: (project: any) => void;
}> = ({ project, onClose, onChanged }) => {
  const [slug, setSlug] = useState(project.slug || project.proposed_slug || "");
  const [readiness, setReadiness] = useState<Readiness | null>(null);
  const [busy, setBusy] = useState<"load" | "publish" | "repair" | null>("load");
  const [note, setNote] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [published, setPublished] = useState(!!project.published);
  const [publicPath, setPublicPath] = useState<string | null>(project.public_path || null);

  const load = useCallback(async () => {
    setBusy("load");
    try {
      const res = await apiFetch(`/api/build/projects/${project.id}/publish-readiness`);
      const data = await res.json().catch(() => null);
      if (res.ok && data) {
        setReadiness(data);
        if (!project.slug && data.proposed_slug) setSlug(data.proposed_slug);
        if (data.public_path) { setPublicPath(data.public_path); setPublished(true); }
      } else setNote(detailText(data));
    } catch { setNote("Couldn't check readiness - try again."); }
    finally { setBusy(null); }
  }, [project.id, project.slug]);
  useEffect(() => { void load(); }, [load]);

  const publish = async () => {
    setBusy("publish"); setNote(null);
    try {
      const res = await apiFetch(`/api/build/projects/${project.id}/publish`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slug: slug.trim().toLowerCase() }),
      });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.project) {
        setPublished(true);
        setPublicPath(data.project.public_path || null);
        setReadiness({ ready: true, blockers: [] });
        setNote("Published - your website is live.");
        onChanged(data.project);
      } else {
        if (Array.isArray(data?.detail?.blockers))
          setReadiness({ ready: false, blockers: data.detail.blockers });
        setNote(detailText(data));
      }
    } catch { setNote("Publishing failed - try again."); }
    finally { setBusy(null); }
  };

  const repair = async () => {
    setBusy("repair"); setNote(null);
    try {
      const res = await apiFetch(`/api/build/projects/${project.id}/repair`, { method: "POST" });
      const data = await res.json().catch(() => null);
      if (res.ok && data) {
        setReadiness({ ready: !!data.ready, blockers: data.blockers || [] });
        setNote(data.ready
          ? (data.repaired ? "Repaired and validated - ready to publish." : "Already ready to publish.")
          : "Repair ran, but blockers remain below.");
        if (data.project) onChanged(data.project);
      } else setNote(detailText(data));
    } catch { setNote("Repair failed - try again."); }
    finally { setBusy(null); }
  };

  const unpublish = async () => {
    setBusy("publish");
    try {
      const res = await apiFetch(`/api/build/projects/${project.id}/unpublish`, { method: "POST" });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.project) {
        setPublished(false); setPublicPath(null);
        setNote("Unpublished - the link is offline, slug kept.");
        onChanged(data.project);
      } else setNote(detailText(data));
    } catch { setNote("That did not work - try again."); }
    finally { setBusy(null); }
  };

  const url = publicPath ? window.location.origin + publicPath : null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-3 sm:items-center"
      role="dialog" aria-modal="true" aria-label={`Publish ${project.title}`}
      onClick={onClose}>
      <div className="w-full max-w-md rounded-2xl border border-white/10 bg-[#1c1c1c] p-5"
        onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start gap-3">
          <Globe className="mt-0.5 h-5 w-5 shrink-0 text-cyan-300" />
          <div className="min-w-0 flex-1">
            <h3 className="truncate text-base font-semibold text-white">
              {published ? "Deployment" : "Publish"} · {project.title}
            </h3>
            <p className="mt-0.5 text-xs text-slate-400">
              Static website on Kodra hosting. Full-stack backends ship in the ZIP for your own host.
            </p>
          </div>
          <button onClick={onClose} aria-label="Close"
            className="rounded-full p-1.5 text-slate-400 hover:bg-white/10 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>

        <label className="mt-4 block text-xs font-medium text-slate-300">Website URL</label>
        <div className="mt-1.5 flex items-center gap-1 rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-sm">
          <span className="shrink-0 text-slate-500">{window.location.origin}/p/</span>
          <input value={slug} onChange={(e) => setSlug(e.target.value)}
            aria-label="URL slug" spellCheck={false}
            className="min-w-0 flex-1 bg-transparent text-white focus:outline-none" />
        </div>
        <p className="mt-1 text-[11px] text-slate-500">Lowercase letters, numbers and hyphens. Renaming the project never changes this URL.</p>

        <div className="mt-4 rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-3 text-sm">
          {busy === "load" ? (
            <p className="flex items-center gap-2 text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" /> Checking readiness…</p>
          ) : readiness && readiness.generated === false ? (
            <p className="text-slate-300">Not started yet - build this app first, then publish it. Nothing to repair.</p>
          ) : readiness?.ready ? (
            <p className="flex items-center gap-2 text-emerald-300">
              <Check className="h-4 w-4" /> Ready to publish - validation passed.</p>
          ) : readiness ? (
            <div>
              <p className="flex items-center gap-2 font-medium text-amber-300">
                <ShieldAlert className="h-4 w-4" /> Needs repair before publishing</p>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-amber-200/90">
                {readiness.blockers.slice(0, 6).map((b, i) => <li key={i}>{b}</li>)}
              </ul>
              <button onClick={() => void repair()} disabled={busy !== null}
                className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-black hover:bg-amber-400 disabled:opacity-60">
                {busy === "repair" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wrench className="h-3.5 w-3.5" />}
                {busy === "repair" ? "Repairing…" : "Repair & Validate (5 credits)"}
              </button>
              <p className="mt-1.5 text-[11px] text-slate-500">
                Fixes the existing project in place (previous version saved). Refunded if repair fails.
              </p>
            </div>
          ) : <p className="text-slate-400">Readiness unknown.</p>}
        </div>

        {note && <p className="mt-3 text-xs text-slate-300">{note}</p>}

        {published && url && (
          <div className="mt-4 flex flex-wrap gap-2">
            <a href={url} target="_blank" rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/40 px-3.5 py-2 text-xs font-medium text-cyan-200 hover:text-white">
              <ExternalLink className="h-3.5 w-3.5" /> Visit Website</a>
            <button onClick={() => { void navigator.clipboard?.writeText(url); setCopied(true); }}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-3.5 py-2 text-xs text-slate-200 hover:bg-white/10">
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? "Copied" : "Copy Link"}</button>
            <button onClick={() => void unpublish()} disabled={busy !== null}
              className="rounded-full border border-white/15 px-3.5 py-2 text-xs text-slate-400 hover:bg-white/10 disabled:opacity-60">
              Unpublish</button>
          </div>
        )}

        <button onClick={() => void publish()}
          disabled={busy !== null || !slug.trim() || (readiness !== null && !readiness.ready)}
          className="mt-5 w-full rounded-full bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-50">
          {busy === "publish" ? "Publishing…" : published ? "Update Deployment" : "Publish"}
        </button>
      </div>
    </div>
  );
};
