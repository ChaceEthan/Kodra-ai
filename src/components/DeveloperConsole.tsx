import React, { useCallback, useEffect, useRef, useState } from "react";
import { BarChart3, BookOpen, Check, Copy, FolderOpen, KeyRound,
  LayoutDashboard, MoreVertical, Play, Plus, Search, Square, X } from "lucide-react";
import { planLabel, sessionHeaders, type KodraUser } from "../account";
import { apiFetch } from "../api";
import { friendlyError } from "../friendlyError";
import { forgetSessionKey, maskApiKey, rememberSessionKey, sessionKeyFor } from "../sessionKeys";

export type DeveloperTab = "overview" | "projects" | "keys" | "usage" | "models" | "playground" | "docs";
const input = "w-full min-w-0 rounded-xl border border-white/10 bg-black/30 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/50";
const card = "rounded-2xl border border-white/10 bg-white/[0.03] p-4 sm:p-5";
const btn = "inline-flex items-center justify-center gap-1.5 rounded-full bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500 disabled:opacity-50";
const ghost = "inline-flex items-center justify-center gap-1.5 rounded-full border border-white/15 bg-white/5 px-3.5 py-2 text-sm font-medium text-slate-200 hover:bg-white/10 disabled:opacity-50";
const detail = (d: any) => friendlyError(d?.error?.message || d?.detail || "Something went wrong. Try again.");
const fmtDate = (v: any) => !v ? "—" : new Date(typeof v === "number" ? v * 1000 : v).toLocaleDateString();
const fmtTime = (v: any) => !v ? "—" : new Date(typeof v === "number" ? v * 1000 : v).toLocaleString();

async function req(path: string, init?: RequestInit) {
  const res = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...sessionHeaders(), ...(init?.headers || {}) } });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(detail(data));
  return data;
}

/* ---------- canonical API keys (global + project share this) ---------- */
export const ApiKeysManager: React.FC<{
  user: KodraUser | null; projectId?: string | null; projects?: any[];
  onOpenAccount: () => void; onChanged?: () => void;
}> = ({ user, projectId, projects = [], onOpenAccount, onChanged }) => {
  const [keys, setKeys] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [selProject, setSelProject] = useState(projectId || "");
  const [secret, setSecret] = useState<string | null>(null);
  const [show, setShow] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSelProject(projectId || ""); }, [projectId]);
  const load = useCallback(async () => {
    if (!user) return;
    try { const d = await req("/api/auth/keys"); setKeys((d.data || []).filter((k: any) => !k.revoked_at)); }
    catch (e: any) { setError(e.message); }
  }, [user]);
  useEffect(() => { void load(); }, [load]);
  const visible = projectId ? keys.filter((k) => k.project_id === projectId) : keys;
  const act = async (fn: () => Promise<void>) => {
    setBusy(true); setError("");
    try { await fn(); await load(); onChanged?.(); }
    catch (e: any) { setError(e.message); } finally { setBusy(false); }
  };
  const create = () => act(async () => {
    const d = await req("/api/auth/keys", { method: "POST",
      body: JSON.stringify({ name: name.trim(), project_id: selProject || undefined }) });
    rememberSessionKey(d.key, d.record?.id); setSecret(d.key); setShow(false); setName("");
  });
  const rotate = (k: any) => {
    if (!window.confirm(`Rotate "${k.name}"? The old key stops working immediately.`)) return;
    void act(async () => {
      const d = await req(`/api/auth/keys/${k.id}/rotate`, { method: "POST", body: "{}" });
      rememberSessionKey(d.key, d.record?.id); setSecret(d.key); setShow(false);
    });
  };
  const revoke = (k: any) => void act(async () => {
    setKeys((p) => p.filter((x) => x.id !== k.id));
    await req(`/api/auth/keys/${k.id}`, { method: "DELETE" });
    forgetSessionKey({ id: k.id, key_prefix: k.key_prefix });
  });
  const assign = (k: any, pid: string) => void act(async () => {
    await req(`/api/auth/keys/${k.id}/project`, { method: "PUT",
      body: JSON.stringify({ project_id: pid || null }) });
  });
  if (!user) return <div className={`${card} text-center`}>
    <p className="text-sm text-slate-400">Log in to manage API keys.</p>
    <button className={`${btn} mt-3`} onClick={onOpenAccount}>Log in</button></div>;
  return <div className="space-y-4">
    <div className={card}>
      <h3 className="font-semibold text-white">Create an API key</h3>
      <p className="mt-1 text-[13px] text-slate-400">Quota is account-wide across all keys — creating keys does not multiply it. The full secret is shown once; only a hash is stored.</p>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
        <input className={input} placeholder="Key name" aria-label="Key name" value={name}
          onChange={(e) => setName(e.target.value)} />
        {!projectId && projects.length > 0 && (
          <select className={`${input} sm:w-52`} aria-label="API project" value={selProject}
            onChange={(e) => setSelProject(e.target.value)}>
            <option value="">No project</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>)}
        <button className={`${btn} shrink-0`} disabled={busy || !name.trim()} onClick={create}>
          <KeyRound className="h-4 w-4" /> Create key</button>
      </div>
      {secret && <div className="mt-3 rounded-xl border border-emerald-800/60 bg-emerald-950/40 p-3">
        <p className="text-sm font-semibold text-emerald-300">Save this key now — shown once.</p>
        <p className="mt-1 break-all font-mono text-xs text-emerald-200">{show ? secret : maskApiKey(secret)}</p>
        <div className="mt-2 flex gap-2">
          <button className={ghost} onClick={() => setShow(!show)}>{show ? "Hide" : "Show"}</button>
          <button className={ghost} onClick={async () => { await navigator.clipboard?.writeText(secret); setCopied(true); }}>
            {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} Copy</button>
        </div></div>}
      {error && <p role="alert" className="mt-3 text-sm text-red-300">{error}</p>}
    </div>
    {visible.length === 0
      ? <p className="py-8 text-center text-sm text-slate-500">No API keys{projectId ? " in this project" : ""} yet.</p>
      : <ul className="divide-y divide-white/5 rounded-2xl border border-white/10">
        {visible.map((k) => { const plain = sessionKeyFor(k); return (
          <li key={k.id} className="flex flex-wrap items-center gap-2 px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium text-white">{k.name}
                <span className="ml-2 rounded-full bg-cyan-500/10 px-2 py-0.5 text-[10px] font-bold uppercase text-cyan-300">{k.plan}</span>
                <span className="ml-1.5 text-[11px] text-emerald-300">Active</span></p>
              <p className="truncate font-mono text-[11px] text-slate-500">
                {plain && show ? plain : `${k.key_prefix}…`} · created {fmtDate(k.created_at)} · last used {k.last_used_at ? fmtTime(k.last_used_at) : "never"}</p>
            </div>
            {!projectId && projects.length > 0 && (
              <select aria-label={`Project for ${k.name}`} value={k.project_id || ""}
                onChange={(e) => assign(k, e.target.value)}
                className="rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-xs text-slate-200">
                <option value="">No project</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>)}
            <button className={ghost} disabled={busy} onClick={() => rotate(k)}>Rotate</button>
            <button className="rounded-full border border-red-900/70 px-3.5 py-2 text-sm font-medium text-red-300 hover:bg-red-950/50"
              disabled={busy} onClick={() => revoke(k)}>Revoke</button>
          </li>); })}
      </ul>}
  </div>;
};

/* ---------- usage & logs ---------- */
const UsageLogs: React.FC<{ projectId?: string }> = ({ projectId }) => {
  const [data, setData] = useState<any>(null);
  const [filters, setFilters] = useState({ status: "", key_id: "", model: "", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    const q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (projectId) q.set("project_id", projectId);
    Object.entries(filters).forEach(([k, v]) => {
      if (!v) return;
      q.set(k, k.startsWith("date_") ? String(new Date(v).getTime() / 1000) : v);
    });
    try { setData(await req(`/api/developer/usage?${q}`)); }
    catch (e: any) { setError(e.message); }
  }, [filters, page, projectId]);
  useEffect(() => { void load(); }, [load]);
  const ent = data?.entitlement;
  const byDay: Record<string, number> = {};
  (data?.logs || []).forEach((l: any) => {
    const d = fmtDate(l.created_at); byDay[d] = (byDay[d] || 0) + 1;
  });
  const maxDay = Math.max(1, ...Object.values(byDay));
  return <div className="space-y-4">
    {ent && <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {[[`${ent.usage.requests.toLocaleString()} / ${ent.monthly_quota.toLocaleString()}`, "Requests this month"],
        [`${ent.usage.total_tokens.toLocaleString()} / ${ent.monthly_token_cap.toLocaleString()}`, "Tokens this month"],
        [ent.requests_remaining.toLocaleString(), "Requests remaining"],
        [`${ent.rate_limit_per_minute}/min`, "Rate limit"]].map(([v, l]) => (
        <div key={l} className={card}><p className="text-xs text-slate-500">{l}</p>
          <p className="mt-1 text-lg font-bold text-white">{v}</p></div>))}
    </div>}
    {!projectId && <div className="flex flex-wrap gap-2">
      <select aria-label="Status filter" className={`${input} w-auto`} value={filters.status}
        onChange={(e) => { setFilters({ ...filters, status: e.target.value }); setPage(1); }}>
        <option value="">All statuses</option><option value="success">Success</option><option value="failed">Failed</option>
      </select>
      <select aria-label="Key filter" className={`${input} w-auto`} value={filters.key_id}
        onChange={(e) => { setFilters({ ...filters, key_id: e.target.value }); setPage(1); }}>
        <option value="">All keys</option>
        {(data?.keys || []).map((k: any) => <option key={k.id} value={k.id}>{k.name} ({k.key_prefix}…)</option>)}
      </select>
      <input aria-label="Model filter" className={`${input} w-36`} placeholder="Model" value={filters.model}
        onChange={(e) => { setFilters({ ...filters, model: e.target.value }); setPage(1); }} />
      <input aria-label="From date" type="date" className={`${input} w-auto`} value={filters.date_from}
        onChange={(e) => { setFilters({ ...filters, date_from: e.target.value }); setPage(1); }} />
      <input aria-label="To date" type="date" className={`${input} w-auto`} value={filters.date_to}
        onChange={(e) => { setFilters({ ...filters, date_to: e.target.value }); setPage(1); }} />
    </div>}
    {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    {Object.keys(byDay).length > 0 && <div className={card} aria-label="Requests by day">
      <p className="text-xs font-medium text-slate-400">Requests by day (this page)</p>
      <div className="mt-2 flex items-end gap-2 overflow-x-auto">
        {Object.entries(byDay).map(([d, n]) => (
          <div key={d} className="flex min-w-10 flex-col items-center gap-1">
            <div className="w-6 rounded-t bg-cyan-500/70" style={{ height: `${8 + (n / maxDay) * 56}px` }} />
            <span className="text-[10px] text-slate-500">{n}</span>
            <span className="whitespace-nowrap text-[10px] text-slate-500">{d}</span>
          </div>))}
      </div></div>}
    {!data ? <p className="py-8 text-center text-sm text-slate-500">Loading usage…</p>
      : data.logs.length === 0 ? <p className="py-8 text-center text-sm text-slate-500">No API requests logged yet. Logs store metadata only — never prompts or keys.</p>
      : <div className="overflow-x-auto rounded-2xl border border-white/10">
        <table className="w-full min-w-[640px] text-left text-[13px]">
          <thead className="bg-white/5 text-slate-400"><tr>
            {["Time", "Request", "Key", "Model", "Tokens", "Status", "Latency"].map((h) =>
              <th key={h} className="px-3.5 py-2.5 font-medium">{h}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-white/5">
            {data.logs.map((l: any) => <tr key={l.id} className="text-slate-300">
              <td className="whitespace-nowrap px-3.5 py-2.5">{fmtTime(l.created_at)}</td>
              <td className="px-3.5 py-2.5 font-mono text-[11px]">{l.id}</td>
              <td className="px-3.5 py-2.5">{l.key_name || l.key_id}</td>
              <td className="px-3.5 py-2.5">{l.model}</td>
              <td className="px-3.5 py-2.5">{l.total_tokens?.toLocaleString()}</td>
              <td className={`px-3.5 py-2.5 font-medium ${l.status < 300 ? "text-emerald-300" : "text-red-300"}`}>
                {l.status}{l.error_code ? ` · ${l.error_code}` : ""}</td>
              <td className="px-3.5 py-2.5">{l.latency_ms} ms</td>
            </tr>)}
          </tbody></table></div>}
    {data && data.pages > 1 && <div className="flex items-center gap-2">
      <button className={ghost} disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
      <span className="text-sm text-slate-400">Page {data.page} of {data.pages} · {data.total} requests</span>
      <button className={ghost} disabled={page >= data.pages} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
  </div>;
};

/* ---------- projects ---------- */
const Projects: React.FC<{ user: KodraUser; onOpenAccount: () => void }> = ({ user, onOpenAccount }) => {
  const [projects, setProjects] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [modal, setModal] = useState(false);
  const [name, setName] = useState(""); const [desc, setDesc] = useState("");
  const [creating, setCreating] = useState(false);
  const idemRef = useRef("");
  const [menuId, setMenuId] = useState<string | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [detailTab, setDetailTab] = useState("overview");
  const [detailData, setDetailData] = useState<any>(null);
  const load = useCallback(async () => {
    try { const d = await req("/api/developer/projects"); setProjects(d.projects || []); }
    catch (e: any) { setError(e.message); } finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!detailId) return;
    req(`/api/developer/projects/${detailId}`).then(setDetailData)
      .catch((e) => setError(e.message));
  }, [detailId]);
  const create = async () => {
    if (creating || !name.trim()) return;
    setCreating(true);
    try {
      await req("/api/developer/projects", { method: "POST", body: JSON.stringify({
        name: name.trim(), description: desc.trim(), idempotency_key: idemRef.current }) });
      setModal(false); setName(""); setDesc(""); await load();
    } catch (e: any) { setError(e.message); } finally { setCreating(false); }
  };
  const save = async (pr: any, patch: any) => {
    try { await req(`/api/developer/projects/${pr.id}`, { method: "PUT", body: JSON.stringify(patch) }); await load(); }
    catch (e: any) { setError(e.message); }
  };
  const remove = async (pr: any) => {
    if (!window.confirm(`Delete API project "${pr.name}"? Its API keys are NOT revoked — they become unassigned and keep working. Historical usage is preserved.`)) return;
    try { await req(`/api/developer/projects/${pr.id}`, { method: "DELETE" }); setDetailId(null); await load(); }
    catch (e: any) { setError(e.message); }
  };
  const visible = projects.filter((p) => p.name.toLowerCase().includes(query.toLowerCase()));

  if (detailId && detailData) {
    const pr = detailData.project;
    return <div className="space-y-4">
      <button className={ghost} onClick={() => { setDetailId(null); setDetailData(null); void load(); }}>← API Projects</button>
      <div><h3 className="text-lg font-semibold text-white">{pr.name}</h3>
        <p className="text-sm text-slate-400">{pr.description || "Developer API project"} · created {fmtDate(pr.created_at)}</p></div>
      <nav className="flex gap-1 overflow-x-auto" aria-label="Project sections">
        {["overview", "keys", "usage", "settings"].map((t) => (
          <button key={t} onClick={() => setDetailTab(t)}
            className={`whitespace-nowrap rounded-full px-3.5 py-1.5 text-sm capitalize ${detailTab === t ? "bg-white text-black font-semibold" : "border border-white/10 text-slate-300 hover:bg-white/10"}`}>
            {t === "keys" ? "API Keys" : t}</button>))}
      </nav>
      {detailTab === "overview" && <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[[pr.key_count, "API keys"], [pr.requests_used?.toLocaleString(), "Requests this month"],
          [pr.total_tokens?.toLocaleString(), "Tokens this month"],
          [pr.last_activity ? fmtTime(pr.last_activity) : "—", "Last activity"]].map(([v, l]) => (
          <div key={String(l)} className={card}><p className="text-xs text-slate-500">{l}</p>
            <p className="mt-1 truncate text-lg font-bold text-white">{v}</p></div>))}
      </div>}
      {detailTab === "keys" && <ApiKeysManager user={user} projectId={pr.id} projects={projects}
        onOpenAccount={onOpenAccount} onChanged={() => void load()} />}
      {detailTab === "usage" && <UsageLogs projectId={pr.id} />}
      {detailTab === "settings" && <div className={`${card} space-y-3`}>
        <label className="block text-sm text-slate-300">Name
          <input className={`${input} mt-1`} defaultValue={pr.name} id="pr-name" /></label>
        <label className="block text-sm text-slate-300">Description
          <input className={`${input} mt-1`} defaultValue={pr.description || ""} id="pr-desc" /></label>
        <div className="flex flex-wrap gap-2">
          <button className={btn} onClick={() => void save(pr, {
            name: (document.getElementById("pr-name") as HTMLInputElement).value,
            description: (document.getElementById("pr-desc") as HTMLInputElement).value })}>Save</button>
          <button className="rounded-full border border-red-900/70 px-4 py-2.5 text-sm font-medium text-red-300 hover:bg-red-950/50"
            onClick={() => void remove(pr)}>Delete project</button>
        </div>
        <p className="text-[13px] text-slate-500">Deleting removes only this project grouping. Keys keep working unassigned; usage history is preserved.</p>
      </div>}
    </div>;
  }

  return <div className="space-y-4">
    <div className="flex flex-wrap gap-2">
      <label className="flex min-w-0 flex-1 items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3.5">
        <Search className="h-4 w-4 shrink-0 text-slate-500" />
        <input className="w-full bg-transparent py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none"
          placeholder="Search API projects" aria-label="Search API projects" value={query}
          onChange={(e) => setQuery(e.target.value)} /></label>
      <button className={btn} onClick={() => { idemRef.current = crypto.randomUUID?.() || String(Date.now()); setModal(true); }}>
        <Plus className="h-4 w-4" /> New Project</button>
    </div>
    {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    {loading ? <p className="py-10 text-center text-sm text-slate-500">Loading API projects…</p>
      : visible.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">
          {projects.length ? "No matches." : "No API projects yet. Create one to group your API keys — separate from My Apps."}</p>
      : <ul className="divide-y divide-white/5 rounded-2xl border border-white/10">
        {visible.map((pr) => <li key={pr.id} className="relative flex items-center gap-3 px-4 py-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-cyan-500/10 text-cyan-300">
            <FolderOpen className="h-4 w-4" /></span>
          <button className="min-w-0 flex-1 text-left" onClick={() => { setDetailTab("overview"); setDetailId(pr.id); }}>
            <span className="block truncate text-sm font-medium text-white">{pr.name}</span>
            <span className="block truncate text-xs text-slate-500">
              {pr.key_count} key{pr.key_count === 1 ? "" : "s"} · created {fmtDate(pr.created_at)}
              {pr.last_activity ? ` · last activity ${fmtTime(pr.last_activity)}` : ""}</span>
          </button>
          <button aria-label={`Actions for ${pr.name}`} className="rounded-full p-2 text-slate-400 hover:bg-white/10"
            onClick={() => setMenuId(menuId === pr.id ? null : pr.id)}><MoreVertical className="h-4 w-4" /></button>
          {menuId === pr.id && <div className="absolute right-3 top-full z-20 w-48 rounded-2xl border border-white/10 bg-[#242424] p-1.5 shadow-2xl">
            {[["Open project", "overview"], ["Manage keys", "keys"], ["View usage", "usage"]].map(([label, tab]) => (
              <button key={tab} className="block w-full rounded-xl px-3 py-2 text-left text-sm text-slate-200 hover:bg-white/10"
                onClick={() => { setMenuId(null); setDetailTab(tab); setDetailId(pr.id); }}>{label}</button>))}
            <button className="block w-full rounded-xl px-3 py-2 text-left text-sm text-slate-200 hover:bg-white/10"
              onClick={() => { setMenuId(null); const n = window.prompt("Rename API project", pr.name);
                if (n?.trim()) void save(pr, { name: n.trim() }); }}>Rename</button>
            <button className="block w-full rounded-xl px-3 py-2 text-left text-sm text-red-300 hover:bg-red-950/50"
              onClick={() => { setMenuId(null); void remove(pr); }}>Delete project</button>
          </div>}
        </li>)}
      </ul>}
    {modal && <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-3 sm:items-center" role="dialog" aria-label="New API project">
      <div className="w-full max-w-md rounded-3xl border border-white/10 bg-[#1d1d1d] p-5">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-white">New API Project</h3>
          <button aria-label="Close" onClick={() => setModal(false)} className="rounded-full p-1.5 text-slate-400 hover:bg-white/10"><X className="h-5 w-5" /></button>
        </div>
        <label className="mt-4 block text-sm text-slate-300">Project name
          <input className={`${input} mt-1`} value={name} autoFocus onChange={(e) => setName(e.target.value)} placeholder="e.g. Tigo integration" /></label>
        <label className="mt-3 block text-sm text-slate-300">Description (optional)
          <input className={`${input} mt-1`} value={desc} onChange={(e) => setDesc(e.target.value)} /></label>
        <div className="mt-5 flex justify-end gap-2">
          <button className={ghost} onClick={() => setModal(false)}>Cancel</button>
          <button className={btn} disabled={creating || !name.trim()} onClick={() => void create()}>
            {creating ? "Creating…" : "Create project"}</button>
        </div>
      </div></div>}
  </div>;
};

/* ---------- playground + docs ---------- */
const EXAMPLES: Record<string, string> = {
  curl: `curl https://kodra-ai.onrender.com/v1/chat/completions \\
  -H "Authorization: Bearer kodra_live_..." \\
  -H "Content-Type: application/json" \\
  -d '{"model":"kodra-1","messages":[{"role":"user","content":"Write a Python function that reverses a string."}],"max_tokens":256,"temperature":0.7}'`,
  JavaScript: `const res = await fetch("https://kodra-ai.onrender.com/v1/chat/completions", {
  method: "POST",
  headers: { Authorization: "Bearer kodra_live_...", "Content-Type": "application/json" },
  body: JSON.stringify({ model: "kodra-1",
    messages: [{ role: "user", content: "Write a Python function that reverses a string." }],
    max_tokens: 256, temperature: 0.7 }),
});
const data = await res.json();
console.log(data.choices[0].message.content);`,
  Python: `import requests
res = requests.post(
    "https://kodra-ai.onrender.com/v1/chat/completions",
    headers={"Authorization": "Bearer kodra_live_..."},
    json={"model": "kodra-1",
          "messages": [{"role": "user", "content": "Write a Python function that reverses a string."}],
          "max_tokens": 256, "temperature": 0.7}, timeout=300)
print(res.json()["choices"][0]["message"]["content"])`,
};
const CodeBlock: React.FC<{ code: string }> = ({ code }) => {
  const [copied, setCopied] = useState(false);
  return <div className="relative">
    <pre className="max-w-full overflow-x-auto whitespace-pre rounded-2xl border border-white/10 bg-black/40 p-3.5 font-mono text-[11px] leading-6 text-slate-300">{code}</pre>
    <button aria-label="Copy code" className="absolute right-2 top-2 rounded-lg bg-white/10 p-2 text-slate-200 hover:bg-white/20"
      onClick={async () => { await navigator.clipboard?.writeText(code); setCopied(true); }}>
      {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}</button>
  </div>;
};

const Playground: React.FC<{ projects: any[] }> = ({ projects }) => {
  const [projectId, setProjectId] = useState("");
  const [key, setKey] = useState("");
  const [system, setSystem] = useState("");
  const [prompt, setPrompt] = useState("Say hello from Kodra");
  const [temp, setTemp] = useState(0.7); const [maxTokens, setMaxTokens] = useState(256);
  const [busy, setBusy] = useState(false); const [out, setOut] = useState<any>(null);
  const abortRef = useRef<AbortController | null>(null);
  const run = async () => {
    setBusy(true); setOut(null);
    const ctrl = new AbortController(); abortRef.current = ctrl;
    const started = performance.now();
    try {
      const messages = [...(system.trim() ? [{ role: "system", content: system }] : []),
        { role: "user", content: prompt }];
      const res = await fetch("/v1/chat/completions", { method: "POST", signal: ctrl.signal,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${key.trim()}` },
        body: JSON.stringify({ model: "kodra-1", messages, temperature: temp, max_tokens: maxTokens }) });
      const data = await res.json().catch(() => null);
      setOut({ status: res.status, latency: Math.round(performance.now() - started), data });
    } catch (e: any) {
      setOut({ status: 0, latency: Math.round(performance.now() - started),
        data: { error: { message: e?.name === "AbortError" ? "Request stopped." : (e?.message || "Request failed.") } } });
    } finally { setBusy(false); }
  };
  return <div className="space-y-4">
    <div className={`${card} space-y-3`}>
      <p className="text-sm text-slate-400">Real request to <code className="text-cyan-300">POST /v1/chat/completions</code>.
        Counts against your API quota, not App credits. Your key stays in this page's memory only.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        <select aria-label="API project" className={input} value={projectId} onChange={(e) => setProjectId(e.target.value)}>
          <option value="">No project selected</option>
          {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select aria-label="Model" className={input} value="kodra-1" disabled><option value="kodra-1">kodra-1</option></select>
      </div>
      <input type="password" autoComplete="off" className={`${input} font-mono`} placeholder="kodra_live_…"
        aria-label="API key" value={key} onChange={(e) => setKey(e.target.value)} />
      <input className={input} placeholder="System message (optional)" aria-label="System message"
        value={system} onChange={(e) => setSystem(e.target.value)} />
      <textarea className={input} rows={3} aria-label="User message" value={prompt}
        onChange={(e) => setPrompt(e.target.value)} />
      <div className="flex flex-wrap items-center gap-4 text-sm text-slate-300">
        <label>Temperature {temp.toFixed(1)}
          <input type="range" min={0} max={2} step={0.1} value={temp} aria-label="Temperature"
            onChange={(e) => setTemp(Number(e.target.value))} className="ml-2 align-middle" /></label>
        <label>Max tokens
          <input type="number" min={1} max={1024} value={maxTokens} aria-label="Max tokens"
            onChange={(e) => setMaxTokens(Number(e.target.value))} className={`${input} ml-2 w-24`} /></label>
        <span className="text-slate-500">Streaming is not supported yet.</span>
      </div>
      <div className="flex gap-2">
        <button className={btn} disabled={busy || !key.trim() || !prompt.trim()} onClick={() => void run()}>
          <Play className="h-4 w-4" /> {busy ? "Running…" : "Run request"}</button>
        {busy && <button className={ghost} onClick={() => abortRef.current?.abort()}>
          <Square className="h-4 w-4" /> Stop</button>}
      </div>
      {out && <div className="space-y-2">
        <p className="text-sm text-slate-300">HTTP {out.status || "—"} · {out.latency} ms
          {out.data?.usage ? ` · ${out.data.usage.total_tokens} tokens` : ""}</p>
        <pre className="max-w-full overflow-x-auto whitespace-pre-wrap break-words rounded-2xl bg-black/40 p-3.5 text-sm text-slate-200">
          {out.data?.choices?.[0]?.message?.content || out.data?.error?.message || JSON.stringify(out.data, null, 2)}</pre>
      </div>}
    </div>
    <div className={card}><h3 className="mb-3 font-semibold text-white">Code examples</h3>
      <div className="space-y-3">{Object.entries(EXAMPLES).map(([lang, code]) => (
        <div key={lang}><p className="mb-1 text-xs font-medium text-slate-400">{lang}</p><CodeBlock code={code} /></div>))}
      </div></div>
  </div>;
};

const Docs: React.FC = () => {
  const [lang, setLang] = useState<keyof typeof EXAMPLES>("curl");
  const section = (title: string, body: React.ReactNode) => (
    <section className={card}><h3 className="font-semibold text-white">{title}</h3>
      <div className="mt-2 space-y-2 text-sm leading-6 text-slate-400">{body}</div></section>);
  return <div className="space-y-4">
    {section("Getting started", <p>Create an API project, create a key inside it, then send your first
      request below. Kodra App and Kodra API are separate subscriptions; API usage never spends App credits.</p>)}
    {section("Authentication", <p>Send your key as <code className="text-cyan-300">Authorization: Bearer kodra_live_…</code>
      (or <code className="text-cyan-300">X-API-Key</code>). Keys are stored hashed, shown in full only once,
      and can be rotated or revoked in API Keys.</p>)}
    {section("Chat completions", <>
      <p><code className="text-cyan-300">POST /v1/chat/completions</code> with model <code className="text-cyan-300">kodra-1</code>,
        messages (system/user/assistant), optional max_tokens (1–1024) and temperature (0–2). Streaming is not supported yet.</p>
      <div className="flex gap-1" role="tablist" aria-label="Example language">
        {(Object.keys(EXAMPLES) as (keyof typeof EXAMPLES)[]).map((l) => (
          <button key={l} role="tab" aria-selected={lang === l} onClick={() => setLang(l)}
            className={`rounded-full px-3 py-1.5 text-xs font-semibold ${lang === l ? "bg-cyan-500/15 text-cyan-300" : "text-slate-400 hover:text-white"}`}>{l}</button>))}
      </div>
      <CodeBlock code={EXAMPLES[lang]} />
      <p>Response: OpenAI-shaped <code className="text-cyan-300">chat.completion</code> with
        choices[0].message.content and usage token counts (estimates, ~4 chars/token).</p></>)}
    {section("Models & usage", <p><code className="text-cyan-300">GET /v1/models</code> lists kodra-1.
      <code className="text-cyan-300"> GET /v1/usage</code> returns account-wide quota, usage and remaining allowance for your key's account.</p>)}
    {section("Rate limits & quotas", <p>Free: 50 requests + 100k tokens/month, 5/min. Pro ($19): 1,000 + 3M, 30/min.
      Team ($49): 4,000 + 10M, 120/min. Limits are enforced account-wide across all keys and projects, whichever cap comes first.</p>)}
    {section("Errors", <p>Errors use <code className="text-cyan-300">{"{error:{message,type,code}}"}</code>:
      401 invalid/revoked key, 403 missing scope, 404 unknown model, 422 invalid input,
      429 rate limit or monthly quota (see Retry-After), 502 could not complete, 503 storage unavailable.</p>)}
  </div>;
};

/* ---------- console shell ---------- */
const TABS: [DeveloperTab, string, any][] = [
  ["overview", "Overview", LayoutDashboard], ["projects", "API Projects", FolderOpen],
  ["keys", "API Keys", KeyRound], ["usage", "Usage & Logs", BarChart3],
  ["models", "Models", BookOpen], ["playground", "API Playground", Play],
  ["docs", "Documentation", BookOpen],
];

export const DeveloperConsole: React.FC<{
  user: KodraUser | null; tab: DeveloperTab;
  onTab: (t: DeveloperTab) => void; onOpenAccount: () => void;
  onOpenBilling: (section: "app" | "api") => void;
}> = ({ user, tab, onTab, onOpenAccount, onOpenBilling }) => {
  const [overview, setOverview] = useState<any>(null);
  const [projects, setProjects] = useState<any[]>([]);
  const [models, setModels] = useState<any[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!user) return;
    req("/api/developer/overview").then(setOverview).catch((e) => setError(e.message));
    req("/api/developer/projects").then((d) => setProjects(d.projects || [])).catch(() => {});
    if (tab === "models") req("/api/developer/models").then((d) => setModels(d.data || [])).catch((e) => setError(e.message));
  }, [user, tab]);
  if (!user) return <div className="mx-auto max-w-xl py-16 text-center">
    <h1 className="text-xl font-semibold text-white">Developer Console</h1>
    <p className="mt-2 text-sm text-slate-400">Log in to manage API projects, keys and usage — separate from your Kodra apps.</p>
    <button className={`${btn} mt-5`} onClick={onOpenAccount}>Log in</button></div>;
  return <div className="mx-auto w-full max-w-4xl">
    <h1 className="text-2xl font-semibold text-white">{tab === "docs" ? "Documentation" : "Developer Console"}</h1>
    <p className="mt-1 text-sm text-slate-400">Kodra API for developers — separate from Kodra App credits and My Apps.</p>
    <nav aria-label="Developer Console" className="mt-4 flex gap-1 overflow-x-auto pb-1">
      {TABS.map(([id, label, Icon]) => (
        <button key={id} onClick={() => onTab(id)} aria-current={tab === id ? "page" : undefined}
          className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 py-1.5 text-sm ${
            tab === id ? "bg-white font-semibold text-black" : "border border-white/10 text-slate-300 hover:bg-white/10"}`}>
          <Icon className="h-4 w-4" />{label}</button>))}
    </nav>
    {error && <p role="alert" className="mt-3 text-sm text-red-300">{error}</p>}
    <div className="mt-4">
      {tab === "overview" && (!overview
        ? <p className="py-10 text-center text-sm text-slate-500">Loading developer overview…</p>
        : <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[[`API ${planLabel(overview.api_plan)}`, "Current API plan"],
              [`${overview.requests_used.toLocaleString()} / ${overview.monthly_quota.toLocaleString()}`, "Requests this month"],
              [`${overview.total_tokens.toLocaleString()} / ${overview.monthly_token_cap.toLocaleString()}`, "Tokens this month"],
              [`${overview.rate_limit_per_minute}/min`, "Rate limit"],
              [overview.active_projects, "Active API projects"],
              [overview.active_keys, "Active API keys"],
              [overview.successful_requests, "Successful requests (logged)"],
              [overview.failed_requests, "Failed requests (logged)"],
              [overview.average_latency_ms == null ? "—" : `${overview.average_latency_ms} ms`, "Average latency"],
              [overview.service_status, "API service status"]].map(([v, l]) => (
              <div key={String(l)} className={card}><p className="text-xs text-slate-500">{l}</p>
                <p className="mt-1 truncate text-lg font-bold capitalize text-white">{v}</p></div>))}
          </div>
          <div className={card}><h3 className="font-semibold text-white">Recent API activity</h3>
            {overview.recent_activity.length === 0
              ? <p className="mt-2 text-sm text-slate-500">No logged requests yet.</p>
              : <ul className="mt-2 divide-y divide-white/5">
                {overview.recent_activity.map((l: any) => (
                  <li key={l.id} className="flex flex-wrap gap-x-3 py-2 text-[13px] text-slate-300">
                    <span>{fmtTime(l.created_at)}</span><span>{l.key_name || l.key_id}</span>
                    <span className={l.status < 300 ? "text-emerald-300" : "text-red-300"}>{l.status}</span>
                    <span>{l.total_tokens} tokens · {l.latency_ms} ms</span></li>))}
              </ul>}
            <p className="mt-2 text-xs text-slate-500">{overview.logs_note}</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button className={ghost} onClick={() => onTab("projects")}>API Projects</button>
              <button className={ghost} onClick={() => onTab("keys")}>API Keys</button>
              <button className={ghost} onClick={() => onTab("usage")}>Usage & Logs</button>
              <button className={ghost} onClick={() => onOpenBilling("api")}>API Billing</button>
            </div></div>
        </div>)}
      {tab === "projects" && <Projects user={user} onOpenAccount={onOpenAccount} />}
      {tab === "keys" && <ApiKeysManager user={user} projects={projects} onOpenAccount={onOpenAccount} />}
      {tab === "usage" && <UsageLogs />}
      {tab === "models" && <div className="space-y-3">
        {models.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">Loading models…</p>
          : models.map((m: any) => <div key={m.id} className={card}>
            <h3 className="font-semibold text-white"><code className="text-cyan-300">{m.id}</code>
              <span className="ml-2 text-xs font-medium capitalize text-emerald-300">{m.availability}</span></h3>
            <p className="mt-1.5 text-sm leading-6 text-slate-400">{m.description}</p>
            <dl className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
              {[["Capabilities", (m.capabilities || []).join(", ")],
                ["Local context", `${m.context_window} tokens`],
                ["Max output", `${m.max_output_tokens} tokens`],
                ["Streaming", m.streaming ? "Supported" : "Not supported"]].map(([k, v]) => (
                <div key={k}><dt className="text-xs text-slate-500">{k}</dt>
                  <dd className="mt-0.5 text-slate-200">{v}</dd></div>))}
            </dl>
            <p className="mt-2 text-[13px] text-slate-500">{m.context_note}</p>
            <p className="mt-1 font-mono text-[11px] text-slate-500">{(m.endpoints || []).join(" · ")}</p>
          </div>)}
      </div>}
      {tab === "playground" && <Playground projects={projects} />}
      {tab === "docs" && <Docs />}
    </div>
  </div>;
};
