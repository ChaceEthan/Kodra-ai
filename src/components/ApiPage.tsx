import React, { useEffect, useRef, useState } from "react";
import { friendlyError } from "../friendlyError";
import { planLabel, sessionHeaders, type KodraUser } from "../account";
import { Check, Copy, Eye, EyeOff, KeyRound, Loader2 } from "lucide-react";
import { maskApiKey, rememberSessionKey } from "../sessionKeys";
import type { BillingSection } from "../tools";

const cardClass =
  "space-y-4 rounded-2xl border border-slate-800/90 bg-slate-900/45 p-4 shadow-lg shadow-black/10 sm:p-5";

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


export const ApiPage: React.FC<ApiPageProps> = ({
  user,
  developerMode,
  section = "app",
  scrollSignal = 0,
  onOpenAccount,
  onRefreshUser,
}) => {
  // Reveal state for just-generated keys (masked by default) and for
  // keys whose plaintext is still in this browser session.
  const [showPurchasedKey, setShowPurchasedKey] = useState(false);
  const [, setSessionKeysVersion] = useState(0);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [billing, setBilling] = useState<any>(null);
  const [tab, setTab] = useState<BillingSection>(section);
  const [apiOverview, setApiOverview] = useState<any>(null);
  useEffect(() => { setTab(section); }, [section, scrollSignal]);
  useEffect(() => {
    if (!user) return;
    fetch("/api/developer/overview", { headers: { ...sessionHeaders() } })
      .then((r) => r.json()).then(setApiOverview).catch(() => {});
  }, [user?.id, user?.api_plan]);
  const [subscribing, setSubscribing] = useState<string | null>(null);
  const [billingNote, setBillingNote] = useState<string | null>(null);
  const [apiBillingNote, setApiBillingNote] = useState<string | null>(null);
  const [purchasedKey, setPurchasedKey] = useState<string | null>(null);
  const appBillingRef = useRef<HTMLElement | null>(null);
  const apiBillingRef = useRef<HTMLElement | null>(null);

  const scrollToSection = (target: BillingSection) => setTab(target);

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
        return;
      }
      if (data?.status === "claimed") {
        await onRefreshUser();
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

  return (
    <div className="mx-auto w-full min-w-0 max-w-3xl space-y-4 pb-10 sm:space-y-5">
      <header className="flex items-start gap-3 sm:gap-3.5">
        <div className="flex h-10 w-10 shrink-0 sm:h-11 sm:w-11 items-center justify-center rounded-2xl border border-cyan-500/25 bg-cyan-500/10 shadow-lg shadow-cyan-950/20">
          <KeyRound className="h-5 w-5 text-cyan-400" />
        </div>
        <div className="min-w-0">
          <h2 className="text-xl font-bold tracking-tight text-white">Billing</h2>
          <p className="mt-1 max-w-xl text-sm leading-6 text-slate-400">
            Two independent subscriptions under one account. Buying one
            does not include the other.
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

      <div className="grid grid-cols-2 gap-1 rounded-2xl border border-white/10 bg-white/5 p-1" role="tablist" aria-label="Billing product">
        {([["app", "Kodra App"], ["api", "Kodra API"]] as [BillingSection, string][]).map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
            className={`rounded-xl px-4 py-2.5 text-sm font-semibold ${tab === id ? "bg-white text-black" : "text-slate-300 hover:bg-white/10"}`}>
            {label}</button>))}
      </div>
      {error && (
        <p role="alert" className="break-words rounded-2xl border border-red-800/60 bg-red-950/40 px-4 py-3 text-sm leading-6 text-red-300">
          {error}
        </p>
      )}

      {tab === "app" && (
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
              this month · Ask 1 · Deep Think 3 · Build 5 · GitHub Fix 10 · resets on the
              1st (UTC)
              {user.app_current_period_end
                ? ` · renews ${new Date(user.app_current_period_end).toLocaleDateString()}`
                : ""}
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

      )}
      {tab === "api" && (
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
          {apiOverview && (
            <p className="mt-2 text-sm text-slate-300">
              <span className="font-semibold text-cyan-300">
                {Number(apiOverview.requests_remaining ?? 0).toLocaleString()}
              </span>{" "}
              / {Number(apiOverview.monthly_quota ?? 0).toLocaleString()} requests left
              this month · {Number(apiOverview.total_tokens ?? 0).toLocaleString()} /{" "}
              {Number(apiOverview.monthly_token_cap ?? 0).toLocaleString()} tokens · resets
              on the 1st (UTC)
            </p>
          )}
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

      )}
    </div>
  );
};
