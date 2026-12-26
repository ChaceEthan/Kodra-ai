import React, { useEffect, useState } from "react";
import { friendlyError } from "../friendlyError";
import { apiFetch } from "../api";
import { KeyRound, Loader2 } from "lucide-react";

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
  "w-full rounded-lg bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500";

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
  const [owner, setOwner] = useState("");
  const [plan, setPlan] = useState("free");
  const [keys, setKeys] = useState<ApiKeyRecord[]>([]);
  const [newKey, setNewKey] = useState<string | null>(null);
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
    setBusy(true);
    try {
      const res = await apiFetch("/v1/admin/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), owner: owner.trim(), plan }),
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
    <div className="max-w-2xl mx-auto space-y-4">
      <div>
        <h2 className="text-lg font-bold text-white flex items-center gap-2">
          <KeyRound className="w-5 h-5 text-cyan-400" /> Kodra API
        </h2>
        <p className="text-sm text-slate-400 mt-1">
          OpenAI-compatible chat API for model <code className="text-cyan-300">kodra-1</code>.
          Each customer gets their own <code className="text-cyan-300">kodra_live_…</code> key
          with a monthly quota and rate limit. Full docs: <code>API.md</code> in the repo.
        </p>
      </div>

      <div className="space-y-2">
        <input className={inputClass} placeholder="Your email for billing" type="email"
          value={billingEmail} onChange={(e) => setBillingEmail(e.target.value)}
          autoCapitalize="off" autoComplete="email" />
        <div className="grid grid-cols-3 gap-2">
          {PLANS.map((p) => (
            <div key={p.id} className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-center flex flex-col">
              <p className="text-sm font-bold text-white">{p.label}</p>
              <p className="text-cyan-300 font-semibold">{p.price}</p>
              <p className="text-[11px] text-slate-400 mt-1">{p.quota}</p>
              <p className="text-[11px] text-slate-500">{p.rate}</p>
              {p.id !== "free" && (
                <button onClick={() => subscribe(p.id)} disabled={subscribing !== null}
                  className="mt-2 w-full rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white font-semibold py-1.5 text-xs flex items-center justify-center gap-1">
                  {subscribing === p.id && <Loader2 className="w-3 h-3 animate-spin" />}
                  Subscribe
                </button>
              )}
            </div>
          ))}
        </div>
        {billing && !billing.enabled && (
          <p className="text-[11px] text-slate-500">Billing is not set up yet.</p>
        )}
        {billingNote && <p className="text-xs text-cyan-300">{billingNote}</p>}
        {purchasedKey && (
          <div className="rounded-lg bg-emerald-950/50 border border-emerald-800/60 px-3 py-2">
            <p className="text-xs text-emerald-300 font-semibold">
              Subscription active — copy your API key now, it is shown once:
            </p>
            <p className="font-mono text-xs text-emerald-200 break-all mt-1">{purchasedKey}</p>
            <button
              onClick={() => navigator.clipboard?.writeText(purchasedKey)}
              className="mt-2 rounded-lg bg-emerald-800/60 hover:bg-emerald-700/60 text-emerald-100 font-semibold px-3 py-1.5 text-xs">
              Copy key
            </button>
          </div>
        )}
      </div>
      <p className="text-[11px] text-slate-500">
        Payments are processed by Paddle (merchant of record; taxes handled by Paddle).
        Keys are stored hashed; on Render's free plan the disk is ephemeral, so move
        storage to Postgres/Supabase before selling access for real.
      </p>

      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <div className="flex gap-1">
          {(Object.keys(EXAMPLES) as (keyof typeof EXAMPLES)[]).map((lang) => (
            <button
              key={lang}
              onClick={() => setExample(lang)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium ${
                example === lang
                  ? "bg-cyan-500/15 text-cyan-400 border border-cyan-500/30"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {lang}
            </button>
          ))}
        </div>
        <pre className="text-[11px] leading-relaxed text-slate-300 bg-slate-950 border border-slate-800 rounded-lg p-3 overflow-x-auto whitespace-pre">
          {EXAMPLES[example]}
        </pre>
        <p className="text-xs text-slate-500 font-mono break-all">
          POST /v1/chat/completions · GET /v1/models · GET /v1/usage
        </p>
      </div>

      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <h3 className="text-sm font-bold text-white">Create a customer key (admin)</h3>
        <input className={inputClass} placeholder="Key name, e.g. Acme app" value={name}
          onChange={(e) => setName(e.target.value)} />
        <input className={inputClass} placeholder="Owner (email, optional)" value={owner}
          onChange={(e) => setOwner(e.target.value)} autoCapitalize="off" />
        <select className={inputClass} value={plan} onChange={(e) => setPlan(e.target.value)}
          aria-label="Plan">
          {PLANS.map((p) => (
            <option key={p.id} value={p.id}>{p.label} — {p.quota}</option>
          ))}
        </select>
        <button onClick={createKey} disabled={busy}
          className="w-full rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white font-semibold py-2.5 text-sm flex items-center justify-center gap-2">
          {busy && <Loader2 className="w-4 h-4 animate-spin" />}
          Create key
        </button>
        {newKey && (
          <div className="rounded-lg bg-emerald-950/50 border border-emerald-800/60 px-3 py-2">
            <p className="text-xs text-emerald-300 font-semibold">
              Copy this key now — it is shown once:
            </p>
            <p className="font-mono text-xs text-emerald-200 break-all mt-1">{newKey}</p>
          </div>
        )}
        {keys.length > 0 && (
          <ul className="space-y-2">
            {keys.map((k) => (
              <li key={k.id}
                className="flex items-center justify-between gap-2 text-xs bg-slate-950 border border-slate-800 rounded-lg px-3 py-2">
                <span className="min-w-0">
                  <span className="block text-slate-200 font-semibold truncate">
                    {k.name} <span className="text-slate-500 font-normal">· {k.plan}</span>
                  </span>
                  <span className="block font-mono text-slate-500 truncate">
                    {k.key_prefix}… · {k.monthly_quota}/mo
                    {k.revoked_at ? " · revoked" : ""}
                  </span>
                </span>
                {!k.revoked_at && (
                  <button onClick={() => revokeKey(k.id)}
                    className="shrink-0 text-red-400 hover:text-red-300 font-semibold">
                    Revoke
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <h3 className="text-sm font-bold text-white">Check usage</h3>
        <input className={inputClass} placeholder="kodra_live_…" value={usageKey}
          onChange={(e) => setUsageKey(e.target.value)} autoCapitalize="off" autoCorrect="off" />
        <button onClick={checkUsage} disabled={!usageKey.trim()}
          className="w-full rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-white font-semibold py-2.5 text-sm">
          Load usage
        </button>
        {usage && (
          <p className="text-sm text-slate-300">
            {usage.requests_used} / {usage.monthly_quota} requests this month
            ({usage.requests_remaining} left) · {usage.total_tokens} tokens (estimated)
          </p>
        )}
      </div>

      {error && (
        <p className="text-sm text-red-400 bg-red-950/50 border border-red-800/60 rounded-lg px-3 py-2 break-words">
          {error}
        </p>
      )}
    </div>
  );
};
