import React, { useEffect, useState } from "react";
import { forgotPassword, planLabel, resendVerification, type KodraUser } from "../account";
import type { BillingSection } from "../tools";
import { apiFetch } from "../api";
import { DEFAULT_PREFERENCES, loadLocalPreferences, savePreferences, saveProfileName, validateProfileName, type KodraPreferences } from "../preferences";

interface Props {
  user: KodraUser | null;
  section?: string;
  isAdmin?: boolean;
  developerMode?: boolean;
  developerModeBusy?: boolean;
  onToggleDeveloperMode?: () => void;
  onOpenTool?: (id: string) => void;
  onOpenAccount: () => void;
  onOpenBilling: (section: BillingSection) => void;
  onLogout: () => void;
  onPreferencesChange?: (p: KodraPreferences) => void;
}
const SECTIONS = ["general","profile","appearance","ai","personalization","memory","voice","connections","notifications","security","subscription","usage","developer"] as const;
const LABELS: Record<string,string> = {general:"General",profile:"Profile",appearance:"Appearance",ai:"AI & Build",personalization:"Personalization",memory:"Memory & Data",voice:"Voice",connections:"Connections",notifications:"Notifications",security:"Security",subscription:"Subscription",usage:"Usage",developer:"Developer"};
const card="rounded-2xl border border-white/10 bg-white/[0.03] p-4 sm:p-5";
const btn="inline-flex items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500 disabled:opacity-60";
const ghost="inline-flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/5 px-4 py-2.5 text-sm font-semibold text-slate-200 hover:bg-white/10 disabled:opacity-60";
const input="w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2.5 text-sm text-white focus:outline-none focus:ring-2 focus:ring-cyan-500/50";
const note="mt-2 text-[13px] leading-relaxed text-slate-500";

// Module-level (stable identity): defining these inside SettingsPage
// created a NEW component type on every render, so React remounted the
// whole subtree -- including the focused <input> -- on every keystroke,
// closing the Android keyboard after one character (PR #106 root cause).
const Row=({label,children}:{label:string,children:React.ReactNode})=>(
  <label className="mt-4 block"><span className="mb-1.5 block text-sm text-slate-300">{label}</span>{children}</label>);
const Select=({value,onChange,options}:{value:string,onChange:(v:any)=>void,options:[string,string][]})=>(
  <select className={input} value={value} onChange={e=>onChange(e.target.value)}>
    {options.map(([v,l])=><option key={v} value={v}>{l}</option>)}</select>);
const Toggle=({label,value,onChange}:{label:string,value:boolean,onChange:(v:boolean)=>void})=>(
  <button type="button" aria-pressed={value} onClick={()=>onChange(!value)}
    className="mt-3 flex w-full items-center justify-between rounded-xl border border-white/10 bg-black/20 px-3 py-2.5 text-sm text-slate-200">
    {label}<span className={`relative h-5 w-9 rounded-full ${value?"bg-cyan-500":"bg-white/15"}`}>
    <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all ${value?"left-[18px]":"left-0.5"}`}/></span></button>);

export const SettingsPage: React.FC<Props> = ({user, section="general", isAdmin, developerMode, developerModeBusy, onToggleDeveloperMode, onOpenTool, onOpenAccount, onOpenBilling, onLogout, onPreferencesChange}) => {
  const [active,setActive]=useState<string>(SECTIONS.includes(section as any)?section:"general");
  useEffect(()=>{ if(SECTIONS.includes(section as any)) setActive(section); },[section]);
  const [prefs,setPrefs]=useState<KodraPreferences>(()=>({...loadLocalPreferences(), ...(user?.preferences||{})}));
  const [saved,setSaved]=useState("");
  const [verify,setVerify]=useState("idle"); const [reset,setReset]=useState("idle");
  const [admin,setAdmin]=useState<any>(null);
  // Profile name: local draft only while typing -- no API request, no
  // prefs/global update per keystroke, so focus/cursor/keyboard stay put.
  const [profileDraft,setProfileDraft]=useState(()=>prefs.display_name||"");
  const [profileSavedName,setProfileSavedName]=useState(()=>prefs.display_name||"");
  const [profileStatus,setProfileStatus]=useState<"idle"|"saving"|"saved"|"error">("idle");
  const [profileError,setProfileError]=useState("");
  const profileUserRef=React.useRef(user?.id||null);
  useEffect(()=>{ // account switch / fresh login: reseed from saved value
    if((user?.id||null)!==profileUserRef.current){
      profileUserRef.current=user?.id||null;
      const name=user?.preferences?.display_name||"";
      setProfileDraft(name); setProfileSavedName(name); setProfileStatus("idle");
    }},[user]);
  const profileValidation=validateProfileName(profileDraft);
  const profileDirty=profileDraft.trim()!==profileSavedName.trim();
  const saveProfile=async()=>{
    if(!profileDirty||profileValidation||profileStatus==="saving") return;
    setProfileStatus("saving"); setProfileError("");
    try{
      const p=await saveProfileName(prefs, profileDraft.trim());
      setPrefs(p); setProfileSavedName(p.display_name); setProfileDraft(p.display_name);
      setProfileStatus("saved"); onPreferencesChange?.(p);
    }catch(e:any){ setProfileStatus("error");
      setProfileError(e?.message||"Could not save your profile name. Your changes are still here -- try again."); }
  };
  const cancelProfile=()=>{ setProfileDraft(profileSavedName); setProfileStatus("idle"); setProfileError(""); };
  const update=(patch:Partial<KodraPreferences>)=>{
    const next={...prefs,...patch}; setPrefs(next); setSaved("Saving…");
    savePreferences(next, Boolean(user)).then((p)=>{setPrefs(p);setSaved(user?"Saved to your account.":"Saved on this device.");onPreferencesChange?.(p);})
      .catch(()=>setSaved("Saved on this device; account save failed."));
  };
  useEffect(()=>{ if(active==="developer"&&isAdmin){ apiFetch("/api/admin/overview").then(r=>r.json()).then(setAdmin).catch(()=>{}); } },[active,isAdmin]);

  return <div className="mx-auto w-full max-w-5xl">
    <h1 className="text-xl font-semibold text-white">Settings</h1>
    <p className="mt-1 text-sm text-slate-400">Your account and preferences. Billing and API management live in their own canonical pages.</p>
    {saved&&<p className="mt-2 text-[13px] text-emerald-300" role="status">{saved}</p>}
    <div className="mt-5 flex flex-col gap-4 md:flex-row">
      <nav aria-label="Settings sections" className="flex shrink-0 gap-1 overflow-x-auto md:w-52 md:flex-col">
        {SECTIONS.filter(s=>s!=="developer"||isAdmin).map(s=>(
          <button key={s} onClick={()=>setActive(s)} aria-current={active===s?"page":undefined}
            className={`whitespace-nowrap rounded-xl px-3 py-2.5 text-left text-sm ${active===s?"bg-white/10 font-semibold text-white":"text-slate-400 hover:bg-white/5"}`}>{LABELS[s]}</button>))}
      </nav>
      <div className="min-w-0 flex-1">
      {active==="general"&&<section className={card}><h2 className="font-semibold text-white">General</h2>
        <Row label="Language"><Select value={prefs.language} onChange={v=>update({language:v})} options={[["en","English"],["rw","Kinyarwanda"]]}/></Row>
        <Row label="Time zone"><input className={input} value={prefs.timezone} onChange={e=>setPrefs({...prefs,timezone:e.target.value})} onBlur={()=>update({timezone:prefs.timezone})}/></Row>
        <Row label="Default workspace"><Select value={prefs.default_mode} onChange={v=>update({default_mode:v})} options={[["ask","Ask"],["build","Build"]]}/></Row>
        <p className={note}>Language sets the page language; Kodra answers in the language you write or speak.</p></section>}
      {active==="profile"&&<section className={card}><h2 className="font-semibold text-white">Profile</h2>
        {user?<><p className="mt-3 break-all text-sm text-slate-200">{user.email}</p>
        <p className={note}>{user.email_verified===false?"Email not verified.":"Email verified."} Account created {user.created_at?new Date(user.created_at).toLocaleDateString():"—"}.</p>
        {user.email_verified===false&&<button className={`${btn} mt-3`} disabled={verify!=="idle"}
          onClick={async()=>{setVerify("sending");try{await resendVerification();setVerify("sent");}catch{setVerify("error");}}}>
          {verify==="sent"?"Verification email sent":"Resend verification email"}</button>}
        <Row label="Profile name"><input className={input} value={profileDraft} placeholder="Enter your profile name"
          autoComplete="name" maxLength={80} aria-invalid={Boolean(profileDirty&&profileValidation)}
          onChange={e=>{setProfileDraft(e.target.value); if(profileStatus!=="saving") setProfileStatus("idle");}}/></Row>
        <p className={note}>This name will appear on your Kodra account.</p>
        {profileDirty&&profileValidation&&<p className="mt-1 text-[13px] text-amber-300" role="alert">{profileValidation}</p>}
        {profileStatus==="saved"&&<p className="mt-1 text-[13px] text-emerald-300" role="status">Profile name saved.</p>}
        {profileStatus==="error"&&<p className="mt-1 text-[13px] text-red-300" role="alert">{profileError}</p>}
        <div className="mt-3 flex gap-2">
          <button type="button" className={ghost} disabled={!profileDirty||profileStatus==="saving"} onClick={cancelProfile}>Cancel</button>
          <button type="button" className={btn} disabled={!profileDirty||Boolean(profileValidation)||profileStatus==="saving"} onClick={saveProfile}>
            {profileStatus==="saving"?"Saving…":"Save changes"}</button>
        </div>
        <p className={note}>Profile photo upload is not available yet.</p></>
        :<><p className={note}>Log in to manage your profile.</p><button className={`${btn} mt-3`} onClick={onOpenAccount}>Log in / Create account</button></>}</section>}
      {active==="appearance"&&<section className={card}><h2 className="font-semibold text-white">Appearance</h2>
        <Row label="Theme"><Select value={prefs.theme} onChange={v=>update({theme:v})} options={[["dark","Dark"],["light","Light"],["system","System"]]}/></Row>
        <Row label="Accent color"><Select value={prefs.accent} onChange={v=>update({accent:v})} options={[["cyan","Cyan"],["violet","Violet"],["emerald","Emerald"],["amber","Amber"]]}/></Row></section>}
      {active==="ai"&&<section className={card}><h2 className="font-semibold text-white">AI &amp; Build</h2>
        <Row label="Build authorization"><Select value={prefs.build_mode} onChange={v=>update({build_mode:v})} options={[["auto","Auto Build"],["plan","Plan First"]]}/></Row>
        <p className={note}>Auto Build starts immediately (5 credits shown before sending). Plan First shows the plan and waits for Allow. Automatic error repair and staged code reveal are always on; true live code streaming is not available yet.</p></section>}
      {active==="personalization"&&<section className={card}><h2 className="font-semibold text-white">Personalization</h2>
        <Row label="Custom instructions"><textarea className={input} rows={4} value={prefs.custom_instructions}
          placeholder="e.g. Answer in Kinyarwanda, keep code simple"
          onChange={e=>setPrefs({...prefs,custom_instructions:e.target.value})} onBlur={()=>update({custom_instructions:prefs.custom_instructions})}/></Row>
        <Row label="Response style"><Select value={prefs.response_style} onChange={v=>update({response_style:v})} options={[["concise","Concise"],["balanced","Balanced"],["detailed","Detailed"]]}/></Row>
        <Row label="Preferred framework"><input className={input} value={prefs.preferred_framework} placeholder="e.g. React"
          onChange={e=>setPrefs({...prefs,preferred_framework:e.target.value})} onBlur={()=>update({preferred_framework:prefs.preferred_framework})}/></Row></section>}
      {active==="memory"&&<section className={card}><h2 className="font-semibold text-white">Memory &amp; Data</h2>
        <Toggle label="Project memory" value={prefs.project_memory} onChange={v=>update({project_memory:v})}/>
        <Toggle label="Allow my data to improve Kodra" value={prefs.data_improvement_consent} onChange={v=>update({data_improvement_consent:v})}/>
        <p className={note}>Chats are stored on this device per account. Data export and account deletion are not available yet — contact Support and we will handle your request manually.</p></section>}
      {active==="voice"&&<section className={card}><h2 className="font-semibold text-white">Voice</h2>
        <Row label="Speech language"><Select value={prefs.voice_language} onChange={v=>update({voice_language:v})} options={[["auto","Automatic"],["en","English"],["rw","Kinyarwanda"]]}/></Row>
        <p className={note}>Microphone permission is controlled by your browser (site settings). Voice notes are transcribed and never stored on the server.</p></section>}
      {active==="connections"&&<section className={card}><h2 className="font-semibold text-white">Connections</h2>
        <p className={note}>GitHub Fix currently uses Kodra's server connection to repositories you pick in chat. Per-user GitHub OAuth connect/disconnect is not available yet.</p></section>}
      {active==="notifications"&&<section className={card}><h2 className="font-semibold text-white">Notifications</h2>
        {(Object.keys(prefs.notifications) as (keyof typeof prefs.notifications)[]).map(k=>(
          <Toggle key={k} label={`${k[0].toUpperCase()+k.slice(1)} alerts`} value={prefs.notifications[k]}
            onChange={v=>update({notifications:{...prefs.notifications,[k]:v}})}/>))}
        <p className={note}>Preferences are saved; email/push delivery for these alerts is not wired up yet.</p></section>}
      {active==="security"&&<section className={card}><h2 className="font-semibold text-white">Security</h2>
        {user?<><p className={note}>Send a password reset link to {user.email}. It expires in 1 hour and signs you out everywhere.</p>
        <button className={`${ghost} mt-3`} disabled={reset!=="idle"}
          onClick={async()=>{setReset("sending");try{await forgotPassword(user.email);setReset("sent");}catch{setReset("error");}}}>
          {reset==="sent"?"Reset email sent":"Send password reset email"}</button>
        <p className={note}>Two-factor authentication, active-session list and login history are not available yet.</p>
        <button className={`${ghost} mt-3`} onClick={onLogout}>Log out</button></>
        :<button className={btn} onClick={onOpenAccount}>Log in</button>}</section>}
      {active==="subscription"&&<section className={card}><h2 className="font-semibold text-white">Subscription</h2>
        {user?<><p className="mt-3 text-sm text-slate-200">Kodra app: <b>{planLabel(user.app_plan)}</b>{user.app_current_period_end?` · renews/ends ${new Date(user.app_current_period_end).toLocaleDateString()}`:""}</p>
        <p className="mt-1 text-sm text-slate-200">Kodra API: <b>{planLabel(user.api_plan)}</b> (separate product)</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <button className={btn} onClick={()=>onOpenBilling("app")}>Manage Kodra subscription</button>
          <button className={ghost} onClick={()=>onOpenBilling("api")}>Kodra API billing</button></div>
        <p className={note}>Upgrade, downgrade and cancellation happen in Billing via Paddle. Invoices/payment methods live in Paddle and are not duplicated here yet.</p></>
        :<button className={btn} onClick={onOpenAccount}>Log in</button>}</section>}
      {active==="usage"&&<section className={card}><h2 className="font-semibold text-white">Usage</h2>
        {user?.credits?<><p className="mt-3 text-2xl font-bold text-white">{user.credits.credits_remaining.toLocaleString()} <span className="text-sm font-normal text-slate-400">/ {user.credits.credits_total.toLocaleString()} credits left</span></p>
        <p className={note}>Used this month: {user.credits.credits_used.toLocaleString()}. Ask 1 · Build 5 · GitHub Fix 10. Resets monthly. API usage and logs are in the Developer Console.</p></>
        :<p className={note}>Log in to see your credits.</p>}</section>}
      {active==="developer"&&isAdmin&&<section className={card}><h2 className="font-semibold text-white">Developer</h2>
        <Toggle label={developerModeBusy?"Checking key…":"Developer mode"} value={Boolean(developerMode)} onChange={()=>onToggleDeveloperMode?.()}/>
        <p className={note}>Admin only. Shows internal tools, diagnostics and model details — never shown to normal users.</p>
        {developerMode&&<div className="mt-3 flex flex-wrap gap-2">
          {[["overview","Architecture"],["explorer","Codebase"],["training","Training"],["tokenizer","Tokenizer"],["attention","Attention"],["tests","Tests"],["generation","Code Completion"]].map(([id,label])=>(
            <button key={id} className={ghost} onClick={()=>onOpenTool?.(id)}>{label}</button>))}</div>}
        <h3 className="mt-6 font-semibold text-white">Super Admin Control Centre</h3>
        {admin?<div className="mt-3 grid grid-cols-2 gap-3 text-sm">
          {[["Users",admin.users?.total],["API keys active",admin.api_keys?.active],["Build jobs",admin.build_jobs?.total],["Release",admin.release?.release_status||admin.release?.status||"—"]].map(([l,v]:any)=>(
            <div key={l} className="rounded-xl bg-black/20 p-3"><p className="text-slate-500">{l}</p><p className="mt-1 font-bold text-white">{v??"—"}</p></div>))}
          <p className={`${note} col-span-2`}>App plans {JSON.stringify(admin.users?.app_plans||{})} · API plans {JSON.stringify(admin.users?.api_plans||{})}. {admin.revenue_note}</p></div>
        :<p className={note}>Loading platform summary…</p>}</section>}
      </div>
    </div>
  </div>;
};
