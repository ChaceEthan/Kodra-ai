import React, { useCallback, useEffect, useState } from "react";
import { Archive, ArchiveRestore, Copy, ExternalLink, FolderOpen, Globe, Link2, Pencil, Trash2, Upload } from "lucide-react";
import { apiFetch } from "../api";
import type { KodraUser } from "../account";

interface Project { id: string; title: string; published?: boolean; public_path?: string | null; archived?: boolean; updated_at?: string; created_at?: string }

/** My projects: the one place Build projects live. The sidebar shows
 *  Recent chats only; tapping "My projects" opens this page, fed by
 *  the same GET /api/build/projects the sidebar list used. */
export const ProjectsPage: React.FC<{
  user: KodraUser | null;
  onOpenProject: (id: string) => void;
  onOpenAccount: () => void;
}> = ({ user, onOpenProject, onOpenAccount }) => {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!user) { setProjects([]); setLoading(false); return; }
    setLoading(true);
    try {
      const res = await apiFetch("/api/build/projects");
      const data = await res.json().catch(() => null);
      if (!res.ok) { setNote("Couldn't load your projects. Try again."); setProjects([]); return; }
      setProjects(data.projects || []); setNote(null);
    } catch { setNote("Couldn't load your projects. Try again."); }
    finally { setLoading(false); }
  }, [user]);
  useEffect(() => { void load(); }, [load]);

  const act = async (id: string, action: string, body?: Record<string, unknown>) => {
    try {
      const res = await apiFetch(`/api/build/projects/${id}/${action}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) { setNote(typeof data?.detail === "string" ? data.detail : "That did not work - try again."); return; }
      setNote(null); await load();
    } catch { setNote("That did not work - try again."); }
  };
  const remove = async (pr: Project) => {
    if (!window.confirm(`Delete project "${pr.title}"?`)) return;
    try { await apiFetch(`/api/build/projects/${pr.id}`, { method: "DELETE" }); await load(); }
    catch { setNote("That did not work - try again."); }
  };
  const rename = (pr: Project) => {
    const title = window.prompt("Rename project", pr.title);
    if (title?.trim()) void act(pr.id, "rename", { title: title.trim() });
  };
  const importHtml = async (file: File) => {
    if (file.size > 1_000_000) { setNote("File is larger than 1 MB - import a single HTML file under 1 MB."); return; }
    try {
      const html = await file.text();
      const res = await apiFetch("/api/build/projects/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, html }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) { setNote(typeof data?.detail === "string" ? data.detail : "Import failed - try another .html file."); return; }
      setNote(null); onOpenProject(data.project.id);
    } catch { setNote("Import failed - try again."); }
  };

  if (!user) return (
    <div className="mx-auto max-w-xl py-16 text-center">
      <FolderOpen className="mx-auto h-10 w-10 text-slate-500" />
      <h2 className="mt-4 text-xl font-semibold text-white">My projects</h2>
      <p className="mt-2 text-sm text-slate-400">Log in to see the websites and apps you built with Kodra.</p>
      <button onClick={onOpenAccount} className="mt-5 rounded-full bg-cyan-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500">Log in</button>
    </div>);

  return (
    <div className="mx-auto w-full max-w-4xl">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-2xl font-semibold text-white">My projects</h2>
          <p className="mt-1 text-sm text-slate-400">Websites and apps you built with Kodra.</p>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-white/15 px-3.5 py-2 text-sm text-slate-200 hover:bg-white/10" title="Import a single .html file (max 1 MB)">
          <Upload className="h-4 w-4" /> Import HTML
          <input type="file" accept=".html,.htm,text/html" className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) void importHtml(f); e.target.value = ""; }} />
        </label>
      </div>
      {note && <p className="mt-4 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3 text-sm text-amber-200">{note}</p>}
      {loading ? <p className="py-16 text-center text-sm text-slate-500">Loading your projects…</p>
      : projects.length === 0 ? (
        <div className="py-16 text-center">
          <FolderOpen className="mx-auto h-10 w-10 text-slate-600" />
          <p className="mt-4 text-sm text-slate-400">No projects yet - use Build mode to create one.</p>
        </div>)
      : (
        <ul className="mt-6 space-y-3">
          {projects.map((pr) => (
            <li key={pr.id} className="rounded-2xl border border-white/10 bg-white/[0.04] p-4">
              <div className="flex flex-wrap items-center gap-2">
                <button onClick={() => onOpenProject(pr.id)} className="min-w-0 flex-1 truncate text-left text-[15px] font-medium text-white hover:text-cyan-200" title={pr.title}>
                  <span className={pr.archived ? "text-slate-500 line-through" : ""}>{pr.title}</span>
                </button>
                {pr.archived && <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] uppercase text-slate-400">Archived</span>}
                {pr.published && <span className="inline-flex items-center gap-1 rounded-full bg-cyan-500/15 px-2 py-0.5 text-[11px] font-medium text-cyan-300"><Globe className="h-3 w-3" /> Published</span>}
              </div>
              <div className="mt-3 flex flex-wrap gap-1.5 text-[13px]">
                <button onClick={() => onOpenProject(pr.id)} className="rounded-full bg-white px-3.5 py-1.5 font-semibold text-black hover:bg-slate-200">Open</button>
                {pr.published && pr.public_path ? (<>
                  <a href={pr.public_path} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-white/10"><ExternalLink className="h-3.5 w-3.5" /> Visit site</a>
                  <button onClick={() => { void navigator.clipboard?.writeText(window.location.origin + pr.public_path); setNote("Link copied."); }} className="inline-flex items-center gap-1 rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-white/10"><Link2 className="h-3.5 w-3.5" /> Copy link</button>
                  <button onClick={() => void act(pr.id, "unpublish")} className="rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-white/10">Unpublish</button>
                </>) : !pr.archived && (
                  <button onClick={() => void act(pr.id, "publish")} className="inline-flex items-center gap-1 rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-white/10"><Globe className="h-3.5 w-3.5" /> Publish</button>)}
                <button onClick={() => rename(pr)} className="inline-flex items-center gap-1 rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-white/10"><Pencil className="h-3.5 w-3.5" /> Rename</button>
                <button onClick={() => void act(pr.id, "duplicate")} className="inline-flex items-center gap-1 rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-white/10"><Copy className="h-3.5 w-3.5" /> Duplicate</button>
                <button onClick={() => void act(pr.id, "archive", { archived: !pr.archived })} className="inline-flex items-center gap-1 rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-white/10">
                  {pr.archived ? <ArchiveRestore className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />} {pr.archived ? "Unarchive" : "Archive"}</button>
                <button onClick={() => void remove(pr)} className="inline-flex items-center gap-1 rounded-full border border-white/15 px-3 py-1.5 text-slate-200 hover:bg-red-500/20 hover:text-red-200"><Trash2 className="h-3.5 w-3.5" /> Delete</button>
              </div>
            </li>))}
        </ul>)}
    </div>);
};
