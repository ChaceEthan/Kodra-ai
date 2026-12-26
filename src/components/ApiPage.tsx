import React, { useEffect, useState } from "react";
import { friendlyError } from "../friendlyError";
import { apiFetch } from "../api";
import { Check, Copy, KeyRound, Loader2 } from "lucide-react";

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

const PLANS = [
  { id: "free", label: "Free", price: "$0", quota: "100 requests/mo", rate: "5/min" },
  { id: "pro", label: "Pro", price: "$19/mo", quota: "5,000 requests/mo", rate: "30/min" },
  { id: "team", label: "Team", price: "$49/mo", quota: "25,000 requests/mo", rate: "120/min" },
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

export const ApiPage: React.FC = () => {
  const [example, setExample] = useState<keyof typeof EXAMPLES>("curl");
  const [name, setName] = useState("");
  const [keys, setKeys] = useState<ApiKeyRecord[]>([]);
  const [newKey, setNewKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [usageKey, setUsageKey] = useState("");
  const [usage, setUsage] = useState<any>(null);
  const [billing, setBilling] = useState<any>(null);
  const [billingEmail, setBillingEmail] = useState("");
  const [subscribing, setSubscribing] = useState<string | null>(null);
  const [billingNote, setBillingNote] = useState<string | null>(null);
  const [purchasedKey, setPurchasedKey] = useState<string | null>(null);

  const loadKeys = async () => {
    try {
      const res = await apiFetch("/v1/admin/keys");
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(friendlyError(data?.error?.message || data?.detail || `HTTP ${res.status}`));
      setKeys(Array.isArray(data?.data) ? data.data : []);
    } catch (e: any) {
      setError(e?.message || "Could not load API keys.");
    }
  };

  useEffect(() => {
    fetch("/api/billing/config")
      .then((r) => r.json())
      .then(setBilling)
      .catch(() => setBilling({ enabled: false }));
    loadKeys();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const createKey = async () => {
    if (!name.trim()) {
      setError("Give the key a name, e.g. the customer's app.");
      return;
    }
    setError(null);
    setNewKey(null);
    setCopiedKey(null);
    setBusy(true);
    try {
      const res = await apiFetch("/v1/admin/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), plan: "free" }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(friendlyError(data?.error?.message || `HTTP ${res.status}`));
      setNewKey(data.key);
      setName("");
      await loadKeys();
    } catch (e: any) {
      setError(e?.message || "Could not create the key.");
    } finally {
      setBusy(false);
    }
  };

  const revokeKey = async (id: string) => {
    if (!window.confirm("Revoke this key? Apps using it will stop working.")) return;
    try {
      const res = await apiFetch(`/v1/admin/keys/${id}`, { method: "DELETE" });
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(friendlyError(data?.error?.message || `HTTP ${res.status}`));
      await loadKeys();
    } catch (e: any) {
      setError(e?.message || "Could not revoke the key.");
    }
  };


  const copyKey = async (key: string) => {
    try {
      await navigator.clipboard?.writeText(key);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((current) => (current === key ? null : current)), 2000);
    } catch {
      setError("Could not copy the key. Copy it manually before leaving this page.");
    }
  };

  const pollClaim = async (claimId: string) => {
    setBillingNote("Payment received — preparing your API key…");
    for (let attempt = 0; attempt < 45; attempt++) {
      const res = await fetch(`/api/billing/claim/${encodeURIComponent(claimId)}`);
      const data = await res.json().catch(() => null);
      if (data?.status === "ready" && data.api_key) {
        setPurchasedKey(data.api_key);
        setBillingNote(null);
        return;
      }
      if (data?.status === "claimed") {
        setBillingNote("Your key was already shown. Contact support if you lost it.");
        return;
      }
      if (!res.ok && res.status !== 404) {
        throw new Error(friendlyError(data?.error?.message || "Could not fetch your key."));
      }
      await new Promise((r) => setTimeout(r, 2000));
    }
    setBillingNote(
      "Payment is taking a while to confirm. Keep this page open a bit longer, or contact support with your email."
    );
  };

  const subscribe = async (planId: string) => {
    setError(null);
    setPurchasedKey(null);
    if (!billing?.enabled) {
      setBillingNote("Billing is not set up yet.");
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(billingEmail.trim())) {
      setError("Enter your email first — your API key is issued to it.");
      return;
    }
    setSubscribing(planId);
    try {
      const res = await fetch("/api/billing/checkout-session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: billingEmail.trim(), plan: planId }),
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
        customData: { claim_id: session.claim_id, plan: planId, email: session.email },
        settings: { displayMode: "overlay" },
        eventCallback: (event: any) => {
          if (event?.name === "checkout.completed") {
            pollClaim(session.claim_id).catch((e: any) =>
              setError(e?.message || "Could not fetch your key.")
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
          <h2 className="text-xl font-bold tracking-tight text-white">Kodra API</h2>
          <p className="mt-1 max-w-xl text-sm leading-6 text-slate-400">
            Build with model <code className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[13px] text-cyan-300">kodra-1</code>{" "}
            using your own secure API key, monthly quota, and rate limit.
          </p>
        </div>
      </header>

      {error && (
        <p role="alert" className="break-words rounded-2xl border border-red-800/60 bg-red-950/40 px-4 py-3 text-sm leading-6 text-red-300">
          {error}
        </p>
      )}

      <section className={cardClass} aria-labelledby="kodra-api-plans">
        <div>
          <h3 id="kodra-api-plans" className="text-base font-bold tracking-tight text-white">Plans</h3>
          <p className="mt-1 text-sm leading-6 text-slate-400">
            Choose a plan for your app. Paid subscriptions are issued to your billing email.
          </p>
        </div>

        <div className="space-y-2">
          <label className={labelClass} htmlFor="kodra-billing-email">Billing email</label>
          <input id="kodra-billing-email" className={inputClass} placeholder="you@example.com" type="email"
            value={billingEmail} onChange={(e) => setBillingEmail(e.target.value)}
            autoCapitalize="off" autoComplete="email" />
        </div>

        <div className="grid grid-cols-1 gap-3 pt-2 sm:grid-cols-3 sm:gap-3">
          {PLANS.map((p) => (
            <div key={p.id}
              className={`relative flex min-w-0 flex-col rounded-2xl border p-5 text-left sm:p-4 sm:text-center ${
                p.id === "pro"
                  ? "border-cyan-500/40 bg-cyan-500/[0.06] shadow-lg shadow-cyan-950/20"
                  : "border-slate-800 bg-slate-950/45"
              }`}>
              {p.id === "pro" && (
                <span className="absolute -top-2.5 right-4 whitespace-nowrap rounded-full bg-cyan-500 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-slate-950 shadow-lg shadow-cyan-950/30 sm:left-1/2 sm:right-auto sm:-translate-x-1/2">
                  Popular
                </span>
              )}
              <p className="text-base font-bold text-white sm:mt-1 sm:text-sm">{p.label}</p>
              <p className="mt-1 text-2xl font-bold tracking-tight text-cyan-300 sm:text-lg">{p.price}</p>
              <p className="mt-3 text-sm leading-6 text-slate-300 sm:mt-2 sm:text-[11px] sm:leading-4 sm:text-slate-400">{p.quota}</p>
              <p className="text-sm leading-6 text-slate-400 sm:text-[11px] sm:leading-4 sm:mb-3 sm:text-slate-500">{p.rate} rate limit</p>
              {p.id !== "free" ? (
                <button onClick={() => subscribe(p.id)} disabled={subscribing !== null}
                  className="mt-4 flex w-full items-center justify-center gap-1.5 rounded-xl bg-cyan-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-cyan-500 focus:outline-none focus:ring-4 focus:ring-cyan-500/20 disabled:cursor-not-allowed disabled:opacity-50 sm:mt-auto sm:rounded-lg sm:px-2 sm:py-2 sm:text-xs">
                  {subscribing === p.id && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Subscribe
                </button>
              ) : (
                <p className="mt-4 rounded-xl border border-slate-800 px-4 py-3 text-center text-sm font-semibold text-slate-400 sm:mt-auto sm:rounded-lg sm:px-2 sm:py-2 sm:text-xs">
                  Included
                </p>
              )}
            </div>
          ))}
        </div>

        {billing && !billing.enabled && (
          <p className="rounded-xl border border-slate-800 bg-slate-950/45 px-3.5 py-2.5 text-xs leading-5 text-slate-400">
            Subscriptions are not open yet. You can still create a free API key below.
          </p>
        )}
        {billingNote && <p className="text-sm leading-6 text-cyan-300">{billingNote}</p>}
        {purchasedKey && (
          <div className="rounded-2xl border border-emerald-800/60 bg-emerald-950/40 px-4 py-3.5">
            <p className="text-sm font-semibold text-emerald-300">
              Subscription active — copy your API key now. It is shown once.
            </p>
            <p className="mt-2 break-all rounded-xl bg-slate-950/70 px-3 py-2.5 font-mono text-xs leading-5 text-emerald-200">{purchasedKey}</p>
            <button
              onClick={() => copyKey(purchasedKey)}
              className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-emerald-800/70 px-3 py-3 text-sm font-semibold text-emerald-100 transition hover:bg-emerald-700/70 sm:w-auto sm:rounded-lg sm:py-2 sm:text-xs">
              {copiedKey === purchasedKey ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copiedKey === purchasedKey ? "Copied" : "Copy key"}
            </button>
          </div>
        )}
        <p className="text-xs leading-5 text-slate-500">
          Payments are processed securely by Paddle. API keys are shown once and stored hashed.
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
          <h3 id="kodra-create-api-key" className="text-base font-bold tracking-tight text-white">Create an API key</h3>
          <p className="mt-1 text-sm leading-6 text-slate-400">
            Give the key a name you will recognize. New keys start on the Free plan.
          </p>
        </div>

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

        {newKey && (
          <div className="rounded-2xl border border-emerald-800/60 bg-emerald-950/40 px-4 py-3.5">
            <p className="text-sm font-semibold text-emerald-300">
              Copy this key now — it is shown once.
            </p>
            <p className="mt-2 break-all rounded-xl bg-slate-950/70 px-3 py-2.5 font-mono text-xs leading-5 text-emerald-200">{newKey}</p>
            <button
              onClick={() => copyKey(newKey)}
              className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-emerald-800/70 px-3 py-3 text-sm font-semibold text-emerald-100 transition hover:bg-emerald-700/70 sm:w-auto sm:rounded-lg sm:py-2 sm:text-xs">
              {copiedKey === newKey ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copiedKey === newKey ? "Copied" : "Copy key"}
            </button>
          </div>
        )}

        {keys.length > 0 && (
          <div className="space-y-2.5 border-t border-slate-800/80 pt-4">
            <h4 className="text-sm font-bold text-white">Your keys</h4>
            <ul className="space-y-2">
              {keys.map((k) => (
                <li key={k.id}
                  className="flex flex-col gap-3 rounded-2xl border border-slate-800 bg-slate-950/55 px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between">
                  <span className="min-w-0">
                    <span className="flex min-w-0 flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-semibold text-slate-100">{k.name}</span>
                      <span className="shrink-0 rounded-full border border-cyan-500/25 bg-cyan-500/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-cyan-300">
                        {k.plan}
                      </span>
                      {k.revoked_at && (
                        <span className="shrink-0 rounded-full border border-red-800/60 bg-red-950/50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-red-300">
                          Revoked
                        </span>
                      )}
                    </span>
                    <span className="mt-1 block truncate font-mono text-[11px] leading-5 text-slate-500">
                      {k.key_prefix}… · {k.monthly_quota.toLocaleString()}/mo
                      {k.owner ? ` · ${k.owner}` : ""}
                    </span>
                  </span>
                  {!k.revoked_at && (
                    <button onClick={() => revokeKey(k.id)}
                      className="w-full shrink-0 rounded-xl border border-red-900/70 px-3 py-2.5 text-sm font-semibold text-red-300 transition hover:border-red-700 hover:bg-red-950/50 hover:text-red-200 sm:w-auto sm:rounded-lg sm:px-2.5 sm:py-1.5 sm:text-xs">
                      Revoke
                    </button>
                  )}
                </li>
              ))}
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
