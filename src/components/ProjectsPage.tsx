import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Archive, ArchiveRestore, Copy, FolderOpen, Globe, LayoutGrid, List, MonitorSmartphone, MoreVertical, Pencil, Plus, Search, Trash2, Upload } from "lucide-react";
import { apiFetch } from "../api";
import type { KodraUser } from "../account";
import { listZipEntries } from "../attachments";
import { PublishDialog } from "./PublishDialog";

interface Project {
  id: string; title: string; published?: boolean;
  public_path?: string | null; archived?: boolean;
  updated_at?: number; created_at?: number;
  project_type?: string; status?: string; has_html?: boolean;
  description?: string; generated?: boolean; prompt?: string;
  proposed_slug?: string; slug?: string | null;
}

const STATUS_LABEL: Record<string, string> = {
  not_started: "Not started", draft: "Not started", ready: "Ready", needs_repair: "Needs repair",
  published: "Published", archived: "Archived",
};
const STATUS_CLASS: Record<string, string> = {
  not_started: "bg-white/10 text-slate-300",
  draft: "bg-white/10 text-slate-300",
  ready: "bg-emerald-500/15 text-emerald-300",
  needs_repair: "bg-amber-500/15 text-amber-300",
  published: "bg-cyan-500/15 text-cyan-300",
  archived: "bg-white/10 text-slate-500",
};
const detailText = (data: any): string =>
  typeof data?.detail === "string" ? data.detail
  : typeof data?.detail?.message === "string" ? data.detail.message
  : "That did not work - try again.";

/** My Apps (PR #101): Published / Other apps / Drafts sections,
 *  list or grid, row click opens the workspace (no Open button),
 *  three-dot menu for secondary actions. */
export const ProjectsPage: React.FC<{
  user: KodraUser | null;
  onOpenProject: (id: string) => void;
  onOpenAccount: () => void;
  onImportGitHub?: () => void;
  onNewApp?: () => void;
}> = ({ user, onOpenProject, onOpenAccount, onImportGitHub, onNewApp }) => {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [note, setNote] = useState<string | null>(null);
  const [undoId, setUndoId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"all" | "published" | "draft">("all");
  const [layout, setLayout] = useState<"list" | "grid">("list");
  const [menuId, setMenuId] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [publishProject, setPublishProject] = useState<Project | null>(null);
  const [deleteProject, setDeleteProject] = useState<Project | null>(null);
  const [renameProject, setRenameProject] = useState<Project | null>(null);
  const [newName, setNewName] = useState("");
  const [newType, setNewType] = useState("auto");
  const [creating, setCreating] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    if (!user) { setProjects([]); setLoading(false); return; }
    setLoading(true);
    try {
      const res = await apiFetch("/api/build/projects");
      const data = await res.json().catch(() => null);
      if (!res.ok) { setNote("Couldn't load your apps. Try again."); setProjects([]); return; }
      const list: Project[] = data.projects || [];
      list.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
      setProjects(list);
    } catch { setNote("Couldn't load your apps. Try again."); }
    finally { setLoading(false); }
  }, [user]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const close = () => setMenuId(null);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, []);

  const visible = useMemo(() => projects.filter((pr) => {
    if (filter === "published" && !pr.published) return false;
    if (filter === "draft" && pr.published) return false;
    return !query || pr.title.toLowerCase().includes(query.toLowerCase());
  }), [projects, filter, query]);

  const act = async (id: string, action: string, body?: Record<string, unknown>) => {
    setMenuId(null);
    try {
      const res = await apiFetch(`/api/build/projects/${id}/${action}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) { setNote(detailText(data)); return; }
      setNote(null); await load();
    } catch { setNote("That did not work - try again."); }
  };

  const createProject = async () => {
    if (creating) return;
    if (newType === "import") { setNewOpen(false); setImportOpen(true); return; }
    setCreating(true);
    try {
      const res = await apiFetch("/api/build/projects", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: newName.trim(), project_type: newType }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) { setNote(detailText(data)); return; }
      setNewOpen(false); setNewName("");
      onOpenProject(data.project.id);
    } catch { setNote("Couldn't create the project - try again."); }
    finally { setCreating(false); }
  };

  const importFile = async (file: File) => {
    setImportOpen(false);
    try {
      let body: Record<string, unknown>;
      if (/\.zip$/i.test(file.name)) {
        if (file.size > 10_000_000) { setNote("ZIP is larger than 10 MB."); return; }
        const entries = listZipEntries(await file.arrayBuffer());
        if (!entries.length) { setNote("Couldn't list that ZIP's contents."); return; }
        body = { filename: file.name, zip_entries: entries };
      } else {
        if (file.size > 1_000_000) { setNote("File is larger than 1 MB - import a single HTML file under 1 MB."); return; }
        body = { filename: file.name, html: await file.text() };
      }
      const res = await apiFetch("/api/build/projects/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.project) { setNote(detailText(data)); return; }
      if (data.message) setNote(data.message);
      onOpenProject(data.project.id);
    } catch { setNote("Import failed - try again."); }
  };

  const confirmDelete = async () => {
    if (!deleteProject) return;
    const pr = deleteProject;
    setDeleteProject(null);
    try {
      const res = await apiFetch(`/api/build/projects/${pr.id}`, { method: "DELETE" });
      if (!res.ok) { setNote("That did not work - try again."); return; }
      setUndoId(pr.id);
      setNote(`"${pr.title}" moved to trash - published site offline.`);
      await load();
    } catch { setNote("That did not work - try again."); }
  };

  if (!user) return (
    <div className="mx-auto max-w-xl py-16 text-center">
      <FolderOpen className="mx-auto h-10 w-10 text-slate-500" />
      <h2 className="mt-4 text-xl font-semibold text-white">My Apps</h2>
      <p className="mt-2 text-sm text-slate-400">Log in to see the websites and apps you built with Kodra.</p>
      <button onClick={onOpenAccount} className="mt-5 rounded-full bg-cyan-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500">Log in</button>
    </div>);

  const menuItem = "flex w-full items-center gap-2 px-3.5 py-2 text-left text-[13px] text-slate-200 hover:bg-white/10";

  return (
    <div className="mx-auto w-full max-w-4xl">
      <div className="flex flex-wrap items-center gap-2.5">
        <h2 className="min-w-0 flex-1 text-2xl font-semibold text-white">My Apps</h2>
        <button onClick={() => setImportOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-3.5 py-2 text-sm text-slate-200 hover:bg-white/10">
          <Upload className="h-4 w-4" /> Import
        </button>
        <button onClick={() => (onNewApp ? onNewApp() : setNewOpen(true))}
          className="inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-400">
          <Plus className="h-4 w-4" /> New App
        </button>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <label className="flex min-w-0 flex-1 items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3.5 py-2">
          <Search className="h-4 w-4 shrink-0 text-slate-500" />
          <input value={query} onChange={(e) => setQuery(e.target.value)}
            placeholder="Search apps" aria-label="Search apps"
            className="min-w-0 flex-1 bg-transparent text-sm text-white placeholder:text-slate-500 focus:outline-none" />
        </label>
        <span className="flex rounded-full border border-white/12 p-0.5">
          {([["list", List], ["grid", LayoutGrid]] as const).map(([value, Icon]) => (
            <button key={value} onClick={() => setLayout(value)} aria-label={`${value} view`}
              className={`rounded-full p-1.5 ${layout === value ? "bg-white text-black" : "text-slate-400 hover:text-white"}`}>
              <Icon className="h-4 w-4" /></button>))}
        </span>
        {(["all", "published", "draft"] as const).map((f) => (
          <button key={f} onClick={() => setFilter(f)}
            className={`rounded-full px-3.5 py-2 text-[13px] capitalize ${filter === f
              ? "bg-white font-semibold text-black" : "border border-white/15 text-slate-300 hover:bg-white/10"}`}>
            {f === "all" ? "All" : f === "draft" ? "Drafts" : "Published"}
          </button>
        ))}
      </div>

      {note && (
        <p className="mt-4 flex flex-wrap items-center gap-2 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-2.5 text-sm text-amber-200">
          <span className="min-w-0 flex-1">{note}</span>
          {undoId && (
            <button onClick={() => { void act(undoId, "restore-deleted"); setUndoId(null); setNote(null); }}
              className="rounded-full bg-amber-500 px-3 py-1 text-xs font-semibold text-black hover:bg-amber-400">
              Undo</button>
          )}
        </p>
      )}

      {loading ? <p className="py-16 text-center text-sm text-slate-500">Loading your apps…</p>
      : visible.length === 0 ? (
        <div className="py-16 text-center">
          <FolderOpen className="mx-auto h-10 w-10 text-slate-600" />
          <p className="mt-4 text-sm text-slate-400">
            {projects.length ? "No apps match." : "No apps yet - create your first one."}</p>
          {!projects.length && (
            <button onClick={() => (onNewApp ? onNewApp() : setNewOpen(true))}
              className="mt-4 inline-flex items-center gap-1.5 rounded-full bg-cyan-500 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-400">
              <Plus className="h-4 w-4" /> New App</button>
          )}
        </div>)
      : (
        <div>
          {([["Published", visible.filter((pr) => pr.published)],
             ["Other apps", visible.filter((pr) => !pr.published && pr.has_html)],
             ["Drafts", visible.filter((pr) => !pr.published && !pr.has_html)]] as [string, Project[]][])
            .filter(([, items]) => items.length > 0)
            .map(([section, items]) => (
            <section key={section} className="mt-6">
              <h3 className="text-[13px] font-semibold uppercase tracking-wider text-slate-500">{section}</h3>
              <ul className={layout === "grid"
                ? "mt-3 grid grid-cols-1 gap-3 min-[480px]:grid-cols-2"
                : "mt-3 divide-y divide-white/[0.06] overflow-visible rounded-2xl border border-white/10 bg-white/[0.03]"}>
              {items.map((pr) => {
                const status = pr.status || (pr.published ? "published" : pr.has_html ? "ready" : "not_started");
                return (
                <li key={pr.id} onClick={() => onOpenProject(pr.id)}
                  className={`relative flex cursor-pointer items-center gap-3 px-3.5 py-3 hover:bg-white/[0.04] ${
                    layout === "grid" ? "rounded-2xl border border-white/10 bg-white/[0.03]" : ""}`}>
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-cyan-500/10 text-cyan-300">
                    {pr.project_type === "application"
                      ? <LayoutGrid className="h-5 w-5" />
                      : <MonitorSmartphone className="h-5 w-5" />}
                  </span>
                  <span className="min-w-0 flex-1" title={pr.title}>
                    <span className={`block truncate text-[15px] font-medium text-white ${pr.archived ? "text-slate-500 line-through" : ""}`}>
                      {pr.title}</span>
                    <span className="block truncate text-xs text-slate-500">
                      {pr.description || (pr.has_html ? "Built with Kodra." : "Not started yet - describe what to build.")}
                    </span>
                    <span className="block text-[11px] capitalize text-slate-600">
                      {pr.project_type || "website"}
                      {pr.updated_at ? ` · Updated ${new Date(pr.updated_at * 1000).toLocaleDateString()}` : ""}
                    </span>
                  </span>
                  <span className={`hidden shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium sm:inline-flex ${STATUS_CLASS[status] || STATUS_CLASS.not_started}`}>
                    {STATUS_LABEL[status] || status}</span>
                  <div className="relative shrink-0">
                    <button aria-label={`Actions for ${pr.title}`}
                      onClick={(e) => { e.stopPropagation(); setMenuId(menuId === pr.id ? null : pr.id); }}
                      className="rounded-full p-2 text-slate-400 hover:bg-white/10 hover:text-white">
                      <MoreVertical className="h-4 w-4" />
                    </button>
                    {menuId === pr.id && (
                      <div className="absolute right-0 top-full z-30 mt-1 w-52 overflow-hidden rounded-xl border border-white/10 bg-[#242424] py-1.5 shadow-xl"
                        onClick={(e) => e.stopPropagation()}>
                        <button className={menuItem} onClick={() => { setMenuId(null); setRenameProject(pr); setNewName(pr.title); }}>
                          <Pencil className="h-3.5 w-3.5" /> Rename</button>
                        <button className={menuItem} disabled={!pr.has_html}
                          title={pr.has_html ? "" : "Build this app first"}
                          onClick={() => { setMenuId(null); setPublishProject(pr); }}>
                          <Globe className="h-3.5 w-3.5" /> {pr.published ? "Deployment" : pr.has_html ? "Publish" : "Publish (build first)"}</button>
                        <button className={menuItem} onClick={() => void act(pr.id, "duplicate")}>
                          <Copy className="h-3.5 w-3.5" /> Duplicate</button>
                        <button className={menuItem} onClick={() => void act(pr.id, "archive", { archived: !pr.archived })}>
                          {pr.archived ? <ArchiveRestore className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                          {pr.archived ? "Unarchive" : "Archive"}</button>
                        <button className={`${menuItem} text-red-300 hover:bg-red-500/15`}
                          onClick={() => { setMenuId(null); setDeleteProject(pr); }}>
                          <Trash2 className="h-3.5 w-3.5" /> Delete</button>
                      </div>
                    )}
                  </div>
                </li>); })}
              </ul>
            </section>))}
        </div>)}

      {newOpen && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-3 sm:items-center"
          role="dialog" aria-modal="true" aria-label="New Project" onClick={() => setNewOpen(false)}>
          <div className="w-full max-w-sm rounded-2xl border border-white/10 bg-[#1c1c1c] p-5"
            onClick={(e) => e.stopPropagation()}>
            <h3 className="text-base font-semibold text-white">New Project</h3>
            <label className="mt-4 block text-xs font-medium text-slate-300">Project name</label>
            <input value={newName} onChange={(e) => setNewName(e.target.value)}
              placeholder="e.g. SkillNova Digital" autoFocus
              className="mt-1.5 w-full rounded-xl border border-white/10 bg-white/5 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none" />
            <label className="mt-4 block text-xs font-medium text-slate-300">Project type</label>
            <div className="mt-1.5 grid grid-cols-2 gap-2">
              {[["auto", "Auto detect"], ["website", "Website"],
                ["application", "Application"], ["import", "Import existing"]].map(([value, label]) => (
                <button key={value} onClick={() => setNewType(value)}
                  className={`rounded-xl border px-3 py-2.5 text-[13px] ${newType === value
                    ? "border-cyan-500/60 bg-cyan-500/10 font-medium text-cyan-200"
                    : "border-white/10 text-slate-300 hover:bg-white/5"}`}>
                  {label}</button>
              ))}
            </div>
            <p className="mt-3 text-[11px] text-slate-500">
              Creating an empty project is free - credits only apply when Kodra builds.</p>
            <div className="mt-5 flex gap-2">
              <button onClick={() => setNewOpen(false)}
                className="flex-1 rounded-full border border-white/15 px-4 py-2.5 text-sm text-slate-200 hover:bg-white/10">Cancel</button>
              <button onClick={() => void createProject()} disabled={creating}
                className="flex-1 rounded-full bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-cyan-400 disabled:opacity-60">
                {creating ? "Creating…" : "Create"}</button>
            </div>
          </div>
        </div>
      )}

      {importOpen && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-3 sm:items-center"
          role="dialog" aria-modal="true" aria-label="Import Project" onClick={() => setImportOpen(false)}>
          <div className="w-full max-w-sm rounded-2xl border border-white/10 bg-[#1c1c1c] p-5"
            onClick={(e) => e.stopPropagation()}>
            <h3 className="text-base font-semibold text-white">Import Project</h3>
            <div className="mt-4 space-y-2">
              <button onClick={() => fileRef.current?.click()}
                className="w-full rounded-xl border border-white/10 px-4 py-3 text-left text-sm text-slate-200 hover:bg-white/5">
                HTML file <span className="block text-xs text-slate-500">Single .html up to 1 MB - previewed sandboxed</span>
              </button>
              <button onClick={() => fileRef.current?.click()}
                className="w-full rounded-xl border border-white/10 px-4 py-3 text-left text-sm text-slate-200 hover:bg-white/5">
                ZIP project <span className="block text-xs text-slate-500">Contents listed &amp; validated, not extracted or executed</span>
              </button>
              {onImportGitHub && (
                <button onClick={() => { setImportOpen(false); onImportGitHub(); }}
                  className="w-full rounded-xl border border-white/10 px-4 py-3 text-left text-sm text-slate-200 hover:bg-white/5">
                  GitHub repository <span className="block text-xs text-slate-500">Attach a repo in chat, describe the fix, get a PR</span>
                </button>
              )}
            </div>
            <input ref={fileRef} type="file" accept=".html,.htm,.zip,text/html,application/zip"
              className="hidden" aria-label="Import project file"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) void importFile(f); e.target.value = ""; }} />
            <button onClick={() => setImportOpen(false)}
              className="mt-4 w-full rounded-full border border-white/15 px-4 py-2.5 text-sm text-slate-200 hover:bg-white/10">Cancel</button>
          </div>
        </div>
      )}

      {renameProject && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-3 sm:items-center"
          role="dialog" aria-modal="true" aria-label="Rename project" onClick={() => setRenameProject(null)}>
          <div className="w-full max-w-sm rounded-2xl border border-white/10 bg-[#1c1c1c] p-5"
            onClick={(e) => e.stopPropagation()}>
            <h3 className="text-base font-semibold text-white">Rename project</h3>
            <input value={newName} onChange={(e) => setNewName(e.target.value)} autoFocus
              aria-label="Project name"
              className="mt-4 w-full rounded-xl border border-white/10 bg-white/5 px-3.5 py-2.5 text-sm text-white focus:outline-none" />
            <p className="mt-2 text-[11px] text-slate-500">Files, history and the published URL stay unchanged.</p>
            <div className="mt-5 flex gap-2">
              <button onClick={() => setRenameProject(null)}
                className="flex-1 rounded-full border border-white/15 px-4 py-2.5 text-sm text-slate-200 hover:bg-white/10">Cancel</button>
              <button disabled={!newName.trim()}
                onClick={() => { const pr = renameProject; setRenameProject(null); void act(pr.id, "rename", { title: newName.trim() }); }}
                className="flex-1 rounded-full bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-cyan-400 disabled:opacity-50">Save</button>
            </div>
          </div>
        </div>
      )}

      {deleteProject && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-3 sm:items-center"
          role="dialog" aria-modal="true" aria-label="Delete project" onClick={() => setDeleteProject(null)}>
          <div className="w-full max-w-sm rounded-2xl border border-white/10 bg-[#1c1c1c] p-5"
            onClick={(e) => e.stopPropagation()}>
            <h3 className="text-base font-semibold text-white">Delete “{deleteProject.title}”?</h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-400">
              The project moves to trash: its source leaves My Apps and
              {deleteProject.published ? " its published website goes offline" : " it stays unpublished"}.
              You can Undo right after deleting. Other apps are not affected.
            </p>
            <div className="mt-5 flex gap-2">
              <button onClick={() => setDeleteProject(null)}
                className="flex-1 rounded-full border border-white/15 px-4 py-2.5 text-sm text-slate-200 hover:bg-white/10">Cancel</button>
              <button onClick={() => void confirmDelete()}
                className="flex-1 rounded-full bg-red-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-red-400">Delete</button>
            </div>
          </div>
        </div>
      )}

      {publishProject && (
        <PublishDialog project={publishProject}
          onClose={() => setPublishProject(null)}
          onChanged={() => void load()} />
      )}
    </div>);
};
