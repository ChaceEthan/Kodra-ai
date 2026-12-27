import React, { useEffect, useRef, useState } from "react";
import { friendlyError } from "../friendlyError";
import { apiFetch } from "../api";
import { planLabel, sessionHeaders, type KodraUser } from "../account";
import { Check, Copy, Eye, EyeOff, KeyRound, Loader2 } from "lucide-react";
import {
  forgetSessionKey,
  keyPrefixOf,
  maskApiKey,
  rememberSessionKey,
  sessionKeyFor,
} from "../sessionKeys";
import type { BillingSection } from "../tools";

interface ApiKeyRecord {
  id: string;
  name: string;
  owner: string;
  key_prefix: string;
  scopes: string[];
  plan: string;
  monthly_quota: number;
  rate_limit_per_minute: number;
  created_at: string;
  revoked_at: string | null;
  last_used_at: string | null;
}

const inputClass =
  "w-full min-w-0 rounded-xl bg-slate-950/70 border border-slate-800 px-3.5 py-3 text-base sm:text-sm text-slate-100 placeholder:text-slate-500 shadow-inner shadow-black/20 transition focus:outline-none focus:border-cyan-500/70 focus:ring-4 focus:ring-cyan-500/10";

const cardClass =
  "space-y-4 rounded-2xl border border-slate-800/90 bg-slate-900/45 p-4 shadow-lg shadow-black/10 sm:p-5";

const labelClass = "block text-xs font-semibold uppercase tracking-wide text-slate-400";

const primaryButtonClass =
  "flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-3 text-sm font-semibold text-white shadow-lg shadow-cyan-950/30 transition hover:bg-cyan-500 focus:outline-none focus:ring-4 focus:ring-cyan-500/20 disabled:cursor-not-allowed disabled:opacity-50";

declare global {
  interface Window {
    Paddle?: any;
  }
}

let paddleScriptPromise: Promise<void> | null = null;
function loadPaddleJs(): Promise<void> {
  if (window.Paddle) return Promise.resolve();
  if (!paddleScriptPromise) {
    paddleScriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://cdn.paddle.com/paddle/v2/paddle.js";
      script.onload = () => resolve();
      script.onerror = () => reject(new Error("Could not load checkout."));
      document.head.appendChild(script);
    });
  }
  return paddleScriptPromise;
}

// Kodra subscription: using Kodra itself. Does NOT include an API key.
const APP_PLANS = [
  { id: "free", label: "Free", price: "$0", lines: ["Ask chat (read-only)", "50 credits/mo"] },
  { id: "pro", label: "Pro", price: "$19/mo", lines: ["Ask + Build + GitHub Fix", "400 credits/mo"] },
  { id: "team", label: "Team", price: "$49/mo", lines: ["Ask + Build + GitHub Fix", "1,200 credits/mo"] },
];

// Kodra API: developer API key + quota only. Does NOT unlock Build/GitHub Fix.
const API_PLANS = [
  { id: "free", label: "Free", price: "$0", lines: ["50 requests/mo", "100k tokens/mo", "5/min rate limit"] },
  { id: "pro", label: "Pro", price: "$19/mo", lines: ["1,000 requests/mo", "3M tokens/mo", "30/min rate limit"] },
  { id: "team", label: "Team", price: "$49/mo", lines: ["4,000 requests/mo", "10M tokens/mo", "120/min rate limit"] },
];

const EXAMPLES: Record<string, string> = {
  curl: `curl https://kodra-ai.onrender.com/v1/chat/completions \\
  -H "Authorization: Bearer kodra_live_..." \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "kodra-1",
    "messages": [{"role": "user", "content": "Write a Python function that reverses a string."}],
    "max_tokens": 256,
    "temperature": 0.7
  }'`,
  JavaScript: `const res = await fetch("https://kodra-ai.onrender.com/v1/chat/completions", {
  method: "POST",
  headers: {
    Authorization: "Bearer kodra_live_...",
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    model: "kodra-1",
    messages: [{ role: "user", content: "Write a Python function that reverses a string." }],
    max_tokens: 256,
    temperature: 0.7,
  }),
});
const data = await res.json();
console.log(data.choices[0].message.content);`,
  Python: `import requests

res = requests.post(
    "https://kodra-ai.onrender.com/v1/chat/completions",
    headers={"Authorization": "Bearer kodra_live_..."},
    json={
        "model": "kodra-1",
        "messages": [{"role": "user",
                      "content": "Write a Python function that reverses a string."}],
        "max_tokens": 256,
        "temperature": 0.7,
    },
    timeout=300,
)
print(res.json()["choices"][0]["message"]["content"])`,
};

interface ApiPageProps {
  user: KodraUser | null;
  developerMode: boolean;
  /** Billing section to scroll to ("app" = Billing — Kodra app,
   * "api" = API billing — Kodra API). */
  section?: BillingSection;
  /** Bumped on every Billing/API navigation tap so repeat taps
   * re-scroll even when this page is already open. */
  scrollSignal?: number;
  onOpenAccount: () => void;
  onRefreshUser: () => Promise<void> | void;
}


const Playground: React.FC<{inputClass:string,cardClass:string}> = ({inputClass,cardClass}) => {
  const [key,setKey]=useState(""); const [prompt,setPrompt]=useState("Say hello from Kodra");
  const [out,setOut]=useState(""); const [busy,setBusy]=useState(false);
  const run=async()=>{ setBusy(true); setOut("");
    try{ const res=await fetch("/v1/chat/completions",{method:"POST",
      headers:{"Content-Type":"application/json",Authorization:`Bearer ${key.trim()}`},
      body:JSON.stringify({model:"kodra-1",messages:[{role:"user",content:prompt}]})});
      const data=await res.json().catch(()=>null);
      setOut(res.ok ? (data?.choices?.[0]?.message?.content||JSON.stringify(data,null,2))
                    : (data?.error?.message||`HTTP ${res.status}`));
    }catch(e:any){ setOut(e?.message||"Request failed."); } finally{ setBusy(false); } };
  return <section id="dev-playground" className={`${cardClass} scroll-mt-4`}>
    <h3 className="text-base font-bold text-white">API playground</h3>
    <p className="text-sm text-slate-400">Real call to <code className="text-cyan-300">POST /v1/chat/completions</code> with your own key (kept in this page only, counts against your quota).</p>
    <input className={`${inputClass} font-mono`} placeholder="kodra_live_…" value={key} onChange={e=>setKey(e.target.value)} aria-label="API key for playground"/>
    <textarea className={inputClass} rows={3} value={prompt} onChange={e=>setPrompt(e.target.value)} aria-label="Playground prompt"/>
    <button className="rounded-xl bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50" disabled={busy||!key.trim()} onClick={run}>{busy?"Running…":"Run"}</button>
    {out&&<pre className="whitespace-pre-wrap break-words rounded-xl bg-slate-950/60 p-3 text-sm text-slate-200">{out}</pre>}
  </section>;
};

export const ApiPage: React.FC<ApiPageProps> = ({
  user,
  developerMode,
  section = "app",
  scrollSignal = 0,
  onOpenAccount,
  onRefreshUser,
}) => {
  const [example, setExample] = useState<keyof typeof EXAMPLES>("curl");
  const [name, setName] = useState("");
  const [keys, setKeys] = useState<ApiKeyRecord[]>([]);
  const [newKey, setNewKey] = useState<string | null>(null);
  // Reveal state for just-generated keys (masked by default) and for
  // keys whose plaintext is still in this browser session.
  const [showNewKey, setShowNewKey] = useState(false);
  const [showPurchasedKey, setShowPurchasedKey] = useState(false);
  const [revealedKeyIds, setRevealedKeyIds] = useState<ReadonlySet<string>>(new Set());
  const [, setSessionKeysVersion] = useState(0);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [usageKey, setUsageKey] = useState("");
  const [usage, setUsage] = useState<any>(null);
  const [billing, setBilling] = useState<any>(null);
  const [subscribing, setSubscribing] = useState<string | null>(null);
  const [billingNote, setBillingNote] = useState<string | null>(null);
  const [apiBillingNote, setApiBillingNote] = useState<string | null>(null);
  const [purchasedKey, setPurchasedKey] = useState<string | null>(null);
  const appBillingRef = useRef<HTMLElement | null>(null);
  const apiBillingRef = useRef<HTMLElement | null>(null);
  // Guards against duplicate Revoke taps before React re-renders.
  const revokingRef = useRef<Set<string>>(new Set());

  const scrollToSection = (target: BillingSection) => {
    const el = target === "app" ? appBillingRef.current : apiBillingRef.current;
    el?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  // Scroll to the requested billing section on mount and on every
  // Billing/API navigation tap. rAF + a short timeout let the mobile
  // drawer close and the page lay out first.
  useEffect(() => {
    if (!scrollSignal) return;
    const raf = requestAnimationFrame(() => scrollToSection(section));
    const timer = window.setTimeout(() => scrollToSection(section), 80);
    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, scrollSignal]);

  const loadKeys = async () => {
    // Always ask the server: the user object from signup/login may not
    // carry api_keys yet, and a key bought before signup (linked by
    // owner_email) must show up reliably after login/refresh.
    if (!developerMode && !user) {
      setKeys([]);
      return;
    }
    try {
      const res = developerMode
        ? await apiFetch("/v1/admin/keys")
        : await fetch("/api/auth/keys", { headers: { ...sessionHeaders() } });
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(friendlyError(data?.error?.message || data?.detail || `HTTP ${res.status}`));
      // Revoked keys stay in the backend for audit/security, but
      // they never show in the visible list again.
      setKeys(
        (Array.isArray(data?.data) ? data.data : []).filter(
          (k: ApiKeyRecord) => !k.revoked_at,
        ),
      );
    } catch (e: any) {
      // Fall back to keys already on the user object, if any.
      if (!developerMode && Array.isArray(user?.api_keys)) {
        setKeys(user.api_keys.filter((k: ApiKeyRecord) => !k.revoked_at));
      } else {
        setError(e?.message || "Could not load API keys.");
      }
    }
  };

  useEffect(() => {
    fetch("/api/billing/config")
      .then((r) => r.json())
      .then(setBilling)
      .catch(() => setBilling({ enabled: false }));
    loadKeys();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [developerMode, user?.id, user?.api_plan, user?.api_keys?.length]);

  const createKey = async () => {
    if (!name.trim()) {
      setError("Give the key a name, e.g. the customer's app.");
      return;
    }
    setError(null);
    setShowNewKey(false);
    setNewKey(null);
    setCopiedKey(null);
    if (!developerMode && !user) {
      onOpenAccount();
      return;
    }
    setBusy(true);
    try {
      // Developer mode: admin key (Free). Normal logged-in user: own
      // key linked to the account, plan follows their api_plan.
      const res = developerMode
        ? await apiFetch("/v1/admin/keys", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: name.trim(), plan: "free" }),
          })
        : await fetch("/api/auth/keys", {
            method: "POST",
            headers: { "Content-Type": "application/json", ...sessionHeaders() },
            body: JSON.stringify({ name: name.trim() }),
          });
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(friendlyError(data?.error?.message || `HTTP ${res.status}`));
      rememberSessionKey(data.key, data.record?.id ?? data.id);
      setSessionKeysVersion((v) => v + 1);
      setShowNewKey(false);
      setNewKey(data.key);
      setName("");
      if (!developerMode) await onRefreshUser();
      await loadKeys();
    } catch (e: any) {
      setError(e?.message || "Could not create the key.");
    } finally {
      setBusy(false);
    }
  };

  const revokeKey = async (id: string) => {
    // No confirmation dialog: tapping Revoke revokes immediately and
    // the key disappears from the list at once (optimistic). The
    // backend record stays revoked for audit/security.
    if (revokingRef.current.has(id)) return;
    revokingRef.current.add(id);
    setError(null);
    let removed: ApiKeyRecord | undefined;
    let removedIndex = -1;
    setKeys((prev) => {
      removedIndex = prev.findIndex((k) => k.id === id);
      removed = removedIndex >= 0 ? prev[removedIndex] : undefined;
      return prev.filter((k) => k.id !== id);
    });
    try {
      const res = developerMode
        ? await apiFetch(`/v1/admin/keys/${id}`, { method: "DELETE" })
        : await fetch(`/api/auth/keys/${id}`, {
            method: "DELETE",
            headers: { ...sessionHeaders() },
          });
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(friendlyError(data?.error?.message || `HTTP ${res.status}`));
      // Revoked: drop any session plaintext for this key immediately.
      forgetSessionKey({ id, key_prefix: removed?.key_prefix });
      setSessionKeysVersion((v) => v + 1);
      if (removed && newKey && keyPrefixOf(newKey) === removed.key_prefix) setNewKey(null);
      if (removed && purchasedKey && keyPrefixOf(purchasedKey) === removed.key_prefix) {
        setPurchasedKey(null);
      }
      await onRefreshUser();
      await loadKeys();
    } catch (e: any) {
      // Put the key back where it was so the user can retry.
      if (removed) {
        const restore = removed;
        const at = removedIndex;
        setKeys((prev) =>
          prev.some((k) => k.id === id)
            ? prev
            : [...prev.slice(0, Math.max(0, at)), restore, ...prev.slice(Math.max(0, at))],
        );
      }
      setError(e?.message || "Could not revoke the key. It is still active — try again.");
    } finally {
      revokingRef.current.delete(id);
    }
  };


  const copyKey = async (key: string) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(key);
      } else {
        const ta = document.createElement("textarea");
        ta.value = key;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((current) => (current === key ? null : current)), 2000);
    } catch {
      setError("Could not copy the key. Tap the eye to reveal it and copy it manually.");
    }
  };

  const toggleRevealed = (id: string) =>
    setRevealedKeyIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  // Masked-by-default key card with eye show/hide + copy again.
  const generatedKeyCard = (
    plaintext: string,
    shown: boolean,
    onToggle: () => void,
    heading: string,
  ) => (
    <div className="rounded-2xl border border-emerald-800/60 bg-emerald-950/40 px-4 py-3.5">
      <p className="text-sm font-semibold text-emerald-300">{heading}</p>
      <p className="mt-1 text-xs leading-5 text-emerald-200/80">
        Save it somewhere safe. You can reveal and copy it again in this
        browser session only — after that it cannot be recovered, because
        the server stores only a hash.
      </p>
      <div className="mt-2 flex items-center gap-2 rounded-xl bg-slate-950/70 px-3 py-2.5">
        <p className="min-w-0 flex-1 break-all font-mono text-xs leading-5 text-emerald-200">
          {shown ? plaintext : maskApiKey(plaintext)}
        </p>
        <button
          type="button"
          onClick={onToggle}
          aria-label={shown ? "Hide API key" : "Show API key"}
          aria-pressed={shown}
          title={shown ? "Hide API key" : "Show API key"}
          className="shrink-0 rounded-lg p-2 text-emerald-200 transition hover:bg-white/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
        >
          {shown ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
        </button>
      </div>
      <button
        type="button"
        onClick={() => copyKey(plaintext)}
        className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-emerald-800/70 px-3 py-3 text-sm font-semibold text-emerald-100 transition hover:bg-emerald-700/70 sm:w-auto sm:rounded-lg sm:py-2 sm:text-xs"
      >
        {copiedKey === plaintext ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
        {copiedKey === plaintext ? "Copied" : "Copy key"}
      </button>
    </div>
  );

  const pollClaim = async (claimId: string, purpose: string) => {
    const setNote = purpose === "app" ? setBillingNote : setApiBillingNote;
    setNote(
      purpose === "app"
        ? "Payment received — activating your Kodra app subscription…"
        : "Payment received — preparing your API key…",
    );
    for (let attempt = 0; attempt < 45; attempt++) {
      const res = await fetch(`/api/billing/claim/${encodeURIComponent(claimId)}`);
      const data = await res.json().catch(() => null);
      if (data?.status === "ready" && purpose === "app") {
        await onRefreshUser();
        setNote(
          `Your Kodra ${planLabel(data.app_plan || data.plan)} subscription is active. Build and GitHub Fix are unlocked.`,
        );
        return;
      }
      if (data?.status === "ready" && data.api_key) {
        rememberSessionKey(data.api_key);
        setSessionKeysVersion((v) => v + 1);
        setShowPurchasedKey(false);
        setPurchasedKey(data.api_key);
        setNote(null);
        await onRefreshUser();
        await loadKeys();
        return;
      }
      if (data?.status === "claimed") {
        await onRefreshUser();
        if (purpose === "api") await loadKeys();
        setNote(
          purpose === "app"
            ? `Your Kodra ${planLabel(data.app_plan || data.plan)} subscription is active. Build and GitHub Fix are unlocked.`
            : "Your key was already shown. Create a replacement key below if you lost it.",
        );
        return;
      }
      if (!res.ok && res.status !== 404) {
        throw new Error(friendlyError(data?.error?.message || "Could not confirm your subscription."));
      }
      // Webhook may land before the claim flips to paid: refresh the
      // account while polling so Current plan updates reliably.
      if (attempt % 3 === 2) await onRefreshUser();
      await new Promise((r) => setTimeout(r, 2000));
    }
    await onRefreshUser();
    setNote(
      "Payment is taking a while to confirm. Refresh this page in a minute — if your plan still has not changed, contact support with your account email."
    );
  };

  const subscribe = async (purpose: "app" | "api", planId: string) => {
    setError(null);
    setShowPurchasedKey(false);
    setPurchasedKey(null);
    if (!user) {
      (purpose === "app" ? setBillingNote : setApiBillingNote)(
        "Log in first — your subscription is attached to your account.");
      onOpenAccount();
      return;
    }
    const available = billing?.products?.[purpose]?.plans?.[planId]?.available;
    if (!billing?.enabled || available === false) {
      (purpose === "app" ? setBillingNote : setApiBillingNote)(
        billing?.configuration_error
          ? "Billing setup needs attention before this subscription can be sold."
          : "That subscription is not set up yet.");
      return;
    }
    setSubscribing(`${purpose}:${planId}`);
    try {
      const res = await fetch("/api/billing/checkout-session", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...sessionHeaders() },
        body: JSON.stringify({ purpose, plan: planId }),
      });
      const session = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(friendlyError(session?.error?.message || "Billing is not set up yet."));
      }
      await loadPaddleJs();
      if (session.environment === "sandbox") {
        window.Paddle.Environment.set("sandbox");
      }
      window.Paddle.Initialize({ token: session.client_token });
      window.Paddle.Checkout.open({
        items: [{ priceId: session.price_id, quantity: 1 }],
        customer: { email: session.email },
        customData: session.custom_data || {
          claim_id: session.claim_id,
          purpose,
          plan: planId,
          user_id: session.user_id,
          email: session.email,
        },
        settings: { displayMode: "overlay" },
        eventCallback: (event: any) => {
          if (event?.name === "checkout.completed") {
            pollClaim(session.claim_id, purpose).catch((e: any) =>
              setError(e?.message || "Could not confirm your subscription."),
            );
          }
        },
      });
    } catch (e: any) {
      setError(e?.message || "Could not start checkout.");
    } finally {
      setSubscribing(null);
    }
  };

  const renderPlans = (
    purpose: "app" | "api",
    plans: typeof APP_PLANS,
    currentPlan: string,
  ) => (
    <div className="grid grid-cols-1 gap-3 pt-2 sm:grid-cols-3 sm:gap-3">
      {plans.map((p) => {
        const isCurrent = currentPlan === p.id;
        const busyKey = `${purpose}:${p.id}`;
        return (
          <div
            key={p.id}
            className={`relative flex min-w-0 flex-col rounded-2xl border p-5 text-left sm:p-4 sm:text-center ${
              p.id === "pro"
                ? "border-cyan-500/40 bg-cyan-500/[0.06] shadow-lg shadow-cyan-950/20"
                : "border-slate-800 bg-slate-950/45"
            }`}
          >
            {p.id === "pro" && (
              <span className="absolute -top-2.5 right-4 whitespace-nowrap rounded-full bg-cyan-500 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-slate-950 shadow-lg shadow-cyan-950/30 sm:left-1/2 sm:right-auto sm:-translate-x-1/2">
                Popular
              </span>
            )}
            <p className="text-base font-bold text-white sm:mt-1 sm:text-sm">{p.label}</p>
            <p className="mt-1 text-2xl font-bold tracking-tight text-cyan-300 sm:text-lg">{p.price}</p>
            {p.lines.map((line, i) => (
              <p
                key={line}
                className={`text-sm leading-6 sm:text-[11px] sm:leading-4 ${
                  i === 0 ? "mt-3 text-slate-300 sm:mt-2 sm:text-slate-400" : "text-slate-400 sm:mb-3 sm:text-slate-500"
                }`}
              >
                {line}
              </p>
            ))}
            {isCurrent ? (
              <p className="mt-4 rounded-xl border border-emerald-800/60 bg-emerald-950/40 px-4 py-3 text-center text-sm font-semibold text-emerald-300 sm:mt-auto sm:rounded-lg sm:px-2 sm:py-2 sm:text-xs">
                Current plan
              </p>
            ) : p.id !== "free" ? (
              <button
                onClick={() => subscribe(purpose, p.id)}
                disabled={subscribing !== null}
                className="mt-4 flex w-full items-center justify-center gap-1.5 rounded-xl bg-cyan-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-cyan-500 focus:outline-none focus:ring-4 focus:ring-cyan-500/20 disabled:cursor-not-allowed disabled:opacity-50 sm:mt-auto sm:rounded-lg sm:px-2 sm:py-2 sm:text-xs"
              >
                {subscribing === busyKey && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {user ? "Subscribe" : "Log in to subscribe"}
              </button>
            ) : (
              <p className="mt-4 rounded-xl border border-slate-800 px-4 py-3 text-center text-sm font-semibold text-slate-400 sm:mt-auto sm:rounded-lg sm:px-2 sm:py-2 sm:text-xs">
                Included
              </p>
            )}
          </div>
        );
      })}
    </div>
  );

  const checkUsage = async () => {
    setError(null);
    setUsage(null);
    try {
      // Plain fetch: the pasted user key must not be mixed with the
      // dashboard's stored admin key.
      const res = await fetch("/v1/usage", {
        headers: { Authorization: `Bearer ${usageKey.trim()}` },
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(friendlyError(data?.error?.message || `HTTP ${res.status}`));
      setUsage(data);
    } catch (e: any) {
      setError(e?.message || "Could not load usage.");
    }
  };

  return (
    <div className="mx-auto w-full min-w-0 max-w-3xl space-y-4 pb-10 sm:space-y-5">
      <header className="flex items-start gap-3 sm:gap-3.5">
        <div className="flex h-10 w-10 shrink-0 sm:h-11 sm:w-11 items-center justify-center rounded-2xl border border-cyan-500/25 bg-cyan-500/10 shadow-lg shadow-cyan-950/20">
          <KeyRound className="h-5 w-5 text-cyan-400" />
        </div>
        <div className="min-w-0">
          <h2 className="text-xl font-bold tracking-tight text-white">Kodra Developers</h2>
          <p className="mt-1 max-w-xl text-sm leading-6 text-slate-400">
            Two separate billings: <strong className="text-slate-200">Billing — Kodra app</strong> for
            using Kodra itself, and <strong className="text-slate-200">API billing — Kodra API</strong> for
            developers building with model{" "}
            <code className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[13px] text-cyan-300">kodra-1</code>.
            Buying one does not include the other.
          </p>
          {user && (
            <p className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
              <button
                type="button"
                onClick={() => scrollToSection("app")}
                aria-label={`Kodra app ${planLabel(user.app_plan)} plan — go to Billing for the Kodra app`}
                title="Billing — Kodra app"
                className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-semibold text-cyan-300 transition-colors hover:bg-cyan-500/20 hover:text-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              >
                Kodra app {planLabel(user.app_plan)}
              </button>
              <button
                type="button"
                onClick={() => scrollToSection("api")}
                aria-label={`API ${planLabel(user.api_plan)} plan — go to API billing for the Kodra API`}
                title="API billing — Kodra API"
                className="rounded-full border border-slate-600 bg-slate-800 px-2 py-0.5 font-semibold text-slate-300 transition-colors hover:bg-slate-700 hover:text-white focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              >
                API {planLabel(user.api_plan)}
              </button>
              <span className="px-1 py-0.5 text-slate-500">{user.email}</span>
            </p>
          )}
        </div>
      </header>

      <nav aria-label="Developer platform" className="flex gap-1 overflow-x-auto pb-1">
        {[["Overview","dev-overview"],["API Keys","kodra-create-api-key"],["Usage","kodra-check-usage"],["Models","dev-models"],["Playground","dev-playground"],["Billing","kodra-api-plans"]].map(([label,id])=>(
          <button key={id} onClick={()=>document.getElementById(id)?.scrollIntoView({behavior:"smooth"})}
            className="whitespace-nowrap rounded-full border border-white/10 px-3.5 py-1.5 text-sm text-slate-300 hover:bg-white/10 hover:text-white">{label}</button>))}
      </nav>
      <section id="dev-overview" className={`${cardClass} scroll-mt-4`}>
        <h3 className="text-base font-bold text-white">Developer overview</h3>
        <div className="grid grid-cols-2 gap-3">
          {(() => { const plan = API_PLANS.find(x=>x.id===(user?.api_plan||"free")) || API_PLANS[0];
            return [[plan.lines[0].split(" ")[0],"Monthly request limit · "+plan.label+" API plan"],
                    [plan.lines[1].split(" ")[0],"Monthly token limit"],
                    [plan.lines[2].split(" ")[0],"Rate limit"],
                    ["API "+planLabel(user?.api_plan),"Current plan"]].map(([v,l])=>(
            <div key={l} className="rounded-2xl bg-slate-950/50 p-4"><p className="text-xs text-slate-500">{l}</p>
            <p className="mt-1 text-2xl font-bold text-white">{v}</p></div>)); })()}
        </div>
        <p className="text-sm text-slate-400">Request logs: per-request log history is not stored yet — usage totals above and per key are real.</p>
      </section>
      <section id="dev-models" className={`${cardClass} scroll-mt-4`}>
        <h3 className="text-base font-bold text-white">Model catalogue</h3>
        <p className="text-sm leading-6 text-slate-400"><code className="text-cyan-300">kodra-1</code> — Kodra hybrid agent.
        KodraGPT is Kodra's own small model (5.85M parameters, 256-token local context, experimental);
        production answers may use external provider models as fallback. Capabilities: chat, code help,
        image and voice understanding via the app. Limitations: small local model, free-provider quotas.</p>
      </section>
      <Playground inputClass={inputClass} cardClass={cardClass} />
      {error && (
        <p role="alert" className="break-words rounded-2xl border border-red-800/60 bg-red-950/40 px-4 py-3 text-sm leading-6 text-red-300">
          {error}
        </p>
      )}

      <section ref={appBillingRef} className={`${cardClass} scroll-mt-4`} aria-labelledby="kodra-app-plans">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 id="kodra-app-plans" className="text-base font-bold tracking-tight text-white">
              Billing — Kodra app
            </h3>
            <span className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-[11px] font-semibold text-cyan-300">
              Current: Kodra app {planLabel(user?.app_plan)}
              {user?.app_subscription_status ? ` · ${user.app_subscription_status}` : ""}
            </span>
          </div>
          <p className="mt-1 text-sm leading-6 text-slate-400">
            Monthly access to use Kodra itself — chat, Build, and GitHub Fix.
            This does <strong className="text-slate-200">not</strong> include an API key.
          </p>
          {user?.credits && (
            <p className="mt-2 text-sm text-slate-300">
              <span className="font-semibold text-cyan-300">
                {user.credits.credits_remaining.toLocaleString()}
              </span>{" "}
              / {user.credits.credits_total.toLocaleString()} credits left
              this month · Ask 1 · Build 5 · GitHub Fix 10 · resets on the
              1st (UTC)
            </p>
          )}
        </div>
        {renderPlans("app", APP_PLANS, user?.app_plan || "free")}
        {billing && billing.products?.app?.plans?.pro?.available === false && (
          <p className="rounded-xl border border-slate-800 bg-slate-950/45 px-3.5 py-2.5 text-xs leading-5 text-slate-400">
            {billing.configuration_error
              ? "Kodra app billing setup needs attention — app and API prices must be different products."
              : "Kodra app subscriptions are not open yet."}
          </p>
        )}
        {billingNote && <p className="text-sm leading-6 text-cyan-300">{billingNote}</p>}
      </section>

      <section ref={apiBillingRef} className={`${cardClass} scroll-mt-4`} aria-labelledby="kodra-api-plans">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 id="kodra-api-plans" className="text-base font-bold tracking-tight text-white">
              API billing — Kodra API
            </h3>
            <span className="rounded-full border border-slate-600 bg-slate-800 px-2 py-0.5 text-[11px] font-semibold text-slate-300">
              Current: API {planLabel(user?.api_plan)}
              {user?.api_subscription_status ? ` · ${user.api_subscription_status}` : ""}
            </span>
          </div>
          <p className="mt-1 text-sm leading-6 text-slate-400">
            For developers: an API key with monthly quota and rate limit.
            This does <strong className="text-slate-200">not</strong> unlock Build or GitHub Fix.
          </p>
        </div>
        {renderPlans("api", API_PLANS, user?.api_plan || "free")}
        {billing && !billing.enabled && (
          <p className="rounded-xl border border-slate-800 bg-slate-950/45 px-3.5 py-2.5 text-xs leading-5 text-slate-400">
            Subscriptions are not open yet. You can still create a free API key below.
          </p>
        )}
        {apiBillingNote && <p className="text-sm leading-6 text-cyan-300">{apiBillingNote}</p>}
        {purchasedKey &&
          generatedKeyCard(
            purchasedKey,
            showPurchasedKey,
            () => setShowPurchasedKey((v) => !v),
            "API subscription active — your API key is ready.",
          )}
        <p className="text-xs leading-5 text-slate-500">
          Payments are processed securely by Paddle. API keys are stored hashed on the server; a new key can be revealed and copied again only in the browser session that created it.
        </p>
      </section>

      <section className={cardClass} aria-labelledby="kodra-api-quick-start">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 id="kodra-api-quick-start" className="text-base font-bold tracking-tight text-white">Quick start</h3>
            <p className="mt-1 text-sm leading-6 text-slate-400">Send your first request with your API key.</p>
          </div>
          <div className="grid w-full grid-cols-3 rounded-xl border border-slate-800 bg-slate-950/60 p-1 sm:flex sm:w-auto" role="tablist" aria-label="Code example language">
            {(Object.keys(EXAMPLES) as (keyof typeof EXAMPLES)[]).map((lang) => (
              <button
                key={lang}
                role="tab"
                aria-selected={example === lang}
                onClick={() => setExample(lang)}
                className={`min-w-0 rounded-lg px-2 py-2 text-xs font-semibold transition sm:px-3 sm:py-1.5 ${
                  example === lang
                    ? "bg-cyan-500/15 text-cyan-300 shadow-inner shadow-cyan-950/30"
                    : "text-slate-400 hover:text-slate-100"
                }`}
              >
                {lang}
              </button>
            ))}
          </div>
        </div>
        <pre className="max-w-full overflow-x-auto whitespace-pre rounded-2xl border border-slate-800 bg-slate-950 p-3.5 font-mono text-[11px] leading-6 text-slate-300 shadow-inner shadow-black/30 sm:p-4">
          {EXAMPLES[example]}
        </pre>
        <p className="break-all font-mono text-[11px] leading-5 text-slate-500">
          POST /v1/chat/completions · GET /v1/models · GET /v1/usage
        </p>
      </section>

      <section className={cardClass} aria-labelledby="kodra-create-api-key">
        <div>
          <h3 id="kodra-create-api-key" className="text-base font-bold tracking-tight text-white">
            {developerMode || user ? "Create an API key" : "Your API keys"}
          </h3>
          <p className="mt-1 text-sm leading-6 text-slate-400">
            {developerMode
              ? "Give the key a name you will recognize. New keys start on the Free plan."
              : user
                ? `Give the key a name you will recognize. New keys use your current Kodra API ${planLabel(user.api_plan)} plan and are linked to your account.`
                : "Log in to see the API keys linked to your account."}
          </p>
        </div>
        {(developerMode || user) && (
          <>

        <div className="space-y-2">
          <label className={labelClass} htmlFor="kodra-key-name">Key name</label>
          <input id="kodra-key-name" className={inputClass} placeholder="e.g. Acme app" value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && name.trim() && !busy) createKey();
            }}
            autoComplete="off" />
        </div>
        <button onClick={createKey} disabled={busy || !name.trim()} className={primaryButtonClass}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
          {busy ? "Creating key…" : "Create key"}
        </button>

        {newKey &&
          generatedKeyCard(
            newKey,
            showNewKey,
            () => setShowNewKey((v) => !v),
            "Your new API key is ready.",
          )}

          </>
        )}

        {!developerMode && user && keys.length === 0 && (
          <p className="rounded-xl border border-slate-800 bg-slate-950/45 px-3.5 py-2.5 text-xs leading-5 text-slate-400">
            No API key yet. Create one above with a key name — it will
            use your current Kodra API {planLabel(user.api_plan)} plan.
          </p>
        )}
        {!user && !developerMode && (
          <button onClick={onOpenAccount} className={primaryButtonClass}>
            Log in / Create account
          </button>
        )}

        {keys.length > 0 && (
          <div className="space-y-2.5 border-t border-slate-800/80 pt-4">
            <h4 className="text-sm font-bold text-white">Your keys</h4>
            <ul className="space-y-2">
              {keys.map((k) => {
                const sessionPlaintext = sessionKeyFor(k);
                const revealed = revealedKeyIds.has(k.id);
                return (
                <li key={k.id}
                  className="flex flex-col gap-3 rounded-2xl border border-slate-800 bg-slate-950/55 px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between">
                  <span className="min-w-0">
                    <span className="flex min-w-0 flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-semibold text-slate-100">{k.name}</span>
                      <span className="shrink-0 rounded-full border border-cyan-500/25 bg-cyan-500/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-cyan-300">
                        {k.plan}
                      </span>
                    </span>
                    <span className="mt-1 block truncate font-mono text-[11px] leading-5 text-slate-500">
                      {k.key_prefix}… · {k.monthly_quota.toLocaleString()}/mo
                      {k.owner ? ` · ${k.owner}` : ""}
                    </span>
                  </span>
                  {sessionPlaintext && (
                    <span className="flex min-w-0 items-center gap-1.5 sm:order-none">
                      <span className="min-w-0 flex-1 break-all font-mono text-[11px] leading-5 text-emerald-200">
                        {revealed ? sessionPlaintext : maskApiKey(sessionPlaintext)}
                      </span>
                      <button
                        type="button"
                        onClick={() => toggleRevealed(k.id)}
                        aria-label={revealed ? `Hide API key ${k.name}` : `Show API key ${k.name}`}
                        aria-pressed={revealed}
                        title={revealed ? "Hide API key" : "Show API key"}
                        className="shrink-0 rounded-lg p-2 text-slate-300 transition hover:bg-white/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
                      >
                        {revealed ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                      <button
                        type="button"
                        onClick={() => copyKey(sessionPlaintext)}
                        aria-label={`Copy API key ${k.name}`}
                        title="Copy API key"
                        className="flex shrink-0 items-center gap-1 rounded-lg p-2 text-slate-300 transition hover:bg-white/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
                      >
                        {copiedKey === sessionPlaintext ? (
                          <Check className="h-4 w-4 text-emerald-300" />
                        ) : (
                          <Copy className="h-4 w-4" />
                        )}
                        {copiedKey === sessionPlaintext && (
                          <span className="text-[11px] font-semibold text-emerald-300">Copied</span>
                        )}
                      </button>
                    </span>
                  )}
                  <button onClick={() => revokeKey(k.id)}
                      aria-label={`Revoke API key ${k.name}`}
                      className="w-full shrink-0 rounded-xl border border-red-900/70 px-3 py-2.5 text-sm font-semibold text-red-300 transition hover:border-red-700 hover:bg-red-950/50 hover:text-red-200 sm:w-auto sm:rounded-lg sm:px-2.5 sm:py-1.5 sm:text-xs">
                    Revoke
                  </button>
                </li>
                );
              })}
            </ul>
          </div>
        )}
      </section>

      <section className={cardClass} aria-labelledby="kodra-check-usage">
        <div>
          <h3 id="kodra-check-usage" className="text-base font-bold tracking-tight text-white">Check usage</h3>
          <p className="mt-1 text-sm leading-6 text-slate-400">
            Paste an API key to see how much of this month's quota it has used.
          </p>
        </div>
        <div className="space-y-2">
          <label className={labelClass} htmlFor="kodra-usage-key">API key</label>
          <input id="kodra-usage-key" className={`${inputClass} font-mono`} placeholder="kodra_live_…" value={usageKey}
            onChange={(e) => setUsageKey(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && usageKey.trim()) checkUsage();
            }}
            autoCapitalize="off" autoCorrect="off" autoComplete="off" />
        </div>
        <button onClick={checkUsage} disabled={!usageKey.trim()}
          className="w-full rounded-xl border border-slate-700 bg-slate-800 px-4 py-3 text-sm font-semibold text-white transition hover:bg-slate-700 focus:outline-none focus:ring-4 focus:ring-cyan-500/15 disabled:cursor-not-allowed disabled:opacity-50">
          Load usage
        </button>
        {usage && (
          <div className="grid grid-cols-1 gap-2 text-center min-[420px]:grid-cols-3">
            <div className="min-w-0 rounded-2xl border border-slate-800 bg-slate-950/55 px-3 py-3.5">
              <p className="text-base font-bold text-white">{Number(usage.requests_used ?? 0).toLocaleString()}</p>
              <p className="mt-0.5 text-[11px] leading-4 text-slate-500">Used</p>
            </div>
            <div className="min-w-0 rounded-2xl border border-slate-800 bg-slate-950/55 px-3 py-3.5">
              <p className="text-base font-bold text-white">{Number(usage.requests_remaining ?? 0).toLocaleString()}</p>
              <p className="mt-0.5 text-[11px] leading-4 text-slate-500">Remaining</p>
            </div>
            <div className="min-w-0 rounded-2xl border border-slate-800 bg-slate-950/55 px-3 py-3.5">
              <p className="text-base font-bold text-white">{Number(usage.monthly_quota ?? 0).toLocaleString()}</p>
              <p className="mt-0.5 text-[11px] leading-4 text-slate-500">Monthly quota</p>
            </div>
            <p className="text-xs leading-5 text-slate-500 min-[420px]:col-span-3">
              {Number(usage.total_tokens ?? 0).toLocaleString()} tokens used this month (estimated).
            </p>
          </div>
        )}
      </section>
    </div>
  );
};
