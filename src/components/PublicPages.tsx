import React from "react";
import {
  ArrowRight,
  Check,
  Code2,
  GitPullRequest,
  KeyRound,
  MessageSquareCode,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { KodraLogo } from "./KodraLogo";
import type { KodraUser } from "../account";

export type PublicRoute = "/" | "/pricing" | "/terms" | "/privacy" | "/refund" | "/contact" | "/support";

export interface PublicPageProps {
  user: KodraUser | null;
  onNavigate: (path: string) => void;
  onOpenAccount: (mode: "login" | "signup") => void;
  onOpenBilling: (section: "app" | "api") => void;
}

const linkProps = (props: PublicPageProps, path: string) => ({
  href: path,
  onClick: (e: React.MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    e.preventDefault();
    props.onNavigate(path);
  },
});

function Header(props: PublicPageProps) {
  return (
    <header className="sticky top-0 z-40 border-b border-white/10 bg-[#111]/90 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-4 sm:px-6 lg:px-8">
        <a {...linkProps(props, "/")} className="flex items-center gap-2.5" aria-label="Kodra home">
          <KodraLogo className="h-8 w-8" />
          <span className="text-lg font-bold tracking-tight text-white">Kodra</span>
        </a>
        <nav aria-label="Public" className="ml-6 hidden items-center gap-6 text-sm text-slate-300 md:flex">
          <a {...linkProps(props, "/pricing")} className="hover:text-white">Pricing</a>
          <a {...linkProps(props, "/terms")} className="hover:text-white">Terms</a>
          <a {...linkProps(props, "/privacy")} className="hover:text-white">Privacy</a>
          <a {...linkProps(props, "/support")} className="hover:text-white">Support</a>
          <a {...linkProps(props, "/contact")} className="hover:text-white">Contact</a>
        </nav>
        <div className="ml-auto flex items-center gap-2">
          {props.user ? (
            <a {...linkProps(props, "/app")} className="rounded-full bg-cyan-600 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-500">
              Open Kodra
            </a>
          ) : (
            <>
              <button onClick={() => props.onOpenAccount("login")} className="rounded-full px-3 py-2 text-sm font-semibold text-slate-200 hover:bg-white/10">
                Log in
              </button>
              <button onClick={() => props.onOpenAccount("signup")} className="rounded-full bg-cyan-600 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-500">
                Create account
              </button>
            </>
          )}
        </div>
      </div>
    </header>
  );
}

function Footer(props: PublicPageProps) {
  const links: [string, string][] = [
    ["Pricing", "/pricing"],
    ["Terms", "/terms"],
    ["Privacy", "/privacy"],
    ["Refund & cancellation", "/refund"],
    ["Support", "/support"],
    ["Contact", "/contact"],
    ["Open Kodra", "/app"],
  ];
  return (
    <footer className="border-t border-white/10 bg-[#111]">
      <div className="mx-auto flex max-w-7xl flex-col gap-5 px-4 py-10 sm:px-6 md:flex-row md:items-center lg:px-8">
        <div className="flex items-center gap-2.5">
          <KodraLogo className="h-7 w-7" />
          <div>
            <p className="font-semibold text-white">Kodra AI</p>
            <p className="text-xs text-slate-500">An AI coding agent for developers.</p>
          </div>
        </div>
        <nav aria-label="Footer" className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-slate-400 md:ml-auto">
          {links.map(([label, path]) => (
            <a key={path} {...linkProps(props, path)} className="hover:text-white">{label}</a>
          ))}
        </nav>
      </div>
      <div className="border-t border-white/5 px-4 py-4 text-center text-xs text-slate-600">
        © 2026 Kodra AI. AI can make mistakes — review code and pull requests before merging.
      </div>
    </footer>
  );
}

function Shell(props: PublicPageProps & { children: React.ReactNode }) {
  return (
    <div className="h-full overflow-y-auto bg-[#161616] text-slate-200">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-cyan-600 focus:px-4 focus:py-2 focus:text-white">
        Skip to content
      </a>
      <Header {...props} />
      <main id="main">{props.children}</main>
      <Footer {...props} />
    </div>
  );
}

const appPlans = [
  { name: "Free", price: "$0", note: "50 credits/mo", features: ["Ask chat (read-only)", "Explore code and ask questions", "No Build projects saved or GitHub Fix"] },
  { name: "Pro", price: "$19/mo", note: "400 credits/mo", features: ["Ask + Build websites/apps", "GitHub Fix — get a PR in chat", "Ask 1 credit · Deep Think 3 · Build 5 · GitHub Fix 10"] },
  { name: "Team", price: "$49/mo", note: "1,200 credits/mo", features: ["Ask + Build websites/apps", "GitHub Fix for your team", "Ask 1 credit · Deep Think 3 · Build 5 · GitHub Fix 10"] },
];

const apiPlans = [
  { name: "Free", price: "$0", note: "50 requests or 100k tokens/mo · 5/min", features: ["Model kodra-1", "Chat completions API", "Usage endpoint"] },
  { name: "Pro", price: "$19/mo", note: "1,000 requests or 3M tokens/mo · 30/min", features: ["Model kodra-1", "Higher monthly quota", "Per-user API keys"] },
  { name: "Team", price: "$49/mo", note: "4,000 requests or 10M tokens/mo · 120/min", features: ["Model kodra-1", "Team-scale quota", "Per-user API keys"] },
];

function PlanCards({
  plans,
  cta,
  onCta,
}: {
  plans: typeof appPlans;
  cta: string;
  onCta: () => void;
}) {
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {plans.map((plan) => (
        <article
          key={plan.name}
          className={`rounded-3xl border p-6 ${plan.name === "Pro" ? "border-cyan-500/50 bg-cyan-500/[0.07]" : "border-white/10 bg-white/[0.03]"}`}
        >
          <div className="flex items-center justify-between">
            <h3 className="text-lg font-semibold text-white">{plan.name}</h3>
            {plan.name === "Pro" && <span className="rounded-full bg-cyan-500/15 px-2.5 py-1 text-xs font-semibold text-cyan-300">Popular</span>}
          </div>
          <p className="mt-4 text-4xl font-bold tracking-tight text-white">{plan.price}</p>
          <p className="mt-1 text-sm text-slate-400">{plan.note}</p>
          <ul className="mt-5 space-y-2.5 text-sm text-slate-300">
            {plan.features.map((feature) => (
              <li key={feature} className="flex gap-2"><Check className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" />{feature}</li>
            ))}
          </ul>
          <button onClick={onCta} className="mt-6 w-full rounded-xl bg-white/10 px-4 py-3 text-sm font-semibold text-white hover:bg-cyan-600">
            {plan.name === "Free" ? "Start free" : cta}
          </button>
        </article>
      ))}
    </div>
  );
}

export function LandingPage(props: PublicPageProps) {
  const features = [
    [MessageSquareCode, "One chat for coding", "Ask questions, run tasks, and fix repositories without jumping between tools."],
    [GitPullRequest, "GitHub Fix in chat", "Pick a repository, describe the task, and get a pull request back in the same conversation."],
    [Code2, "Built for developers", "Code completion, repository context, and clear summaries of what changed."],
    [KeyRound, "Kodra API", "Use model kodra-1 from your own app with per-user API keys, quotas, and usage tracking."],
  ] as const;
  const faqs = [
    ["Is the Kodra subscription the same as the Kodra API?", "No. The Kodra subscription gives you access to use Kodra itself, including Build and GitHub Fix. The Kodra API is bought separately and gives API keys and quota for building with kodra-1."],
    ["Do I need an account to try Kodra?", "You can open Kodra and use Ask chat. Create an account when you want a subscription, API keys, or paid features."],
    ["Does Kodra merge code for me?", "No. GitHub Fix opens a pull request for your review. You stay in control of merging."],
    ["How are subscriptions billed?", "Paid plans are billed monthly in USD through Paddle, our merchant of record. Taxes may apply depending on your location."],
  ];
  return (
    <Shell {...props}>
      <section className="relative overflow-hidden">
        <div aria-hidden className="absolute inset-0 bg-[radial-gradient(circle_at_50%_-10%,rgba(34,211,238,0.22),transparent_55%)]" />
        <div className="relative mx-auto max-w-7xl px-4 py-20 text-center sm:px-6 sm:py-28 lg:px-8">
          <KodraLogo className="mx-auto h-16 w-16" />
          <p className="mt-6 inline-flex items-center gap-2 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 text-xs font-semibold text-cyan-300">
            <Sparkles className="h-3.5 w-3.5" /> AI coding agent
          </p>
          <h1 className="mx-auto mt-6 max-w-4xl text-4xl font-bold tracking-tight text-white sm:text-6xl">
            Describe the task. Kodra helps you ship the fix.
          </h1>
          <p className="mx-auto mt-6 max-w-2xl text-base leading-7 text-slate-400 sm:text-lg">
            Chat with Kodra, attach a GitHub repository, and get a pull request back in the same conversation — or build with the Kodra API and model kodra-1.
          </p>
          <div className="mt-9 flex flex-col justify-center gap-3 sm:flex-row">
            {props.user ? (
              <a {...linkProps(props, "/app")} className="inline-flex items-center justify-center gap-2 rounded-full bg-cyan-600 px-6 py-3.5 font-semibold text-white hover:bg-cyan-500">
                Open Kodra <ArrowRight className="h-4 w-4" />
              </a>
            ) : (
              <>
                <button onClick={() => props.onOpenAccount("signup")} className="inline-flex items-center justify-center gap-2 rounded-full bg-cyan-600 px-6 py-3.5 font-semibold text-white hover:bg-cyan-500">
                  Create account <ArrowRight className="h-4 w-4" />
                </button>
                <a {...linkProps(props, "/app")} className="inline-flex items-center justify-center rounded-full border border-white/15 px-6 py-3.5 font-semibold text-white hover:bg-white/10">
                  Open Kodra
                </a>
              </>
            )}
            <a {...linkProps(props, "/pricing")} className="inline-flex items-center justify-center rounded-full px-6 py-3.5 font-semibold text-cyan-300 hover:bg-cyan-500/10">
              See pricing
            </a>
          </div>
          <div className="mx-auto mt-14 max-w-3xl rounded-3xl border border-white/10 bg-black/30 p-5 text-left shadow-2xl sm:p-7">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">In one chat</p>
            <div className="mt-4 space-y-3 text-sm leading-6">
              <p className="ml-auto w-fit max-w-[90%] rounded-2xl bg-cyan-600 px-4 py-3 text-white">Fix the most important bug in this repository.</p>
              <p className="w-fit max-w-[90%] rounded-2xl bg-white/[0.07] px-4 py-3 text-slate-200">I reviewed the repository, made a small safe change, and opened a pull request for your review.</p>
            </div>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8" aria-labelledby="how">
        <h2 id="how" className="text-3xl font-bold text-white">How it works</h2>
        <div className="mt-8 grid gap-4 md:grid-cols-3">
          {[
            ["1. Ask or attach a repo", "Start in the main chat. For a fix, attach the GitHub repository you want Kodra to work on."],
            ["2. Describe the outcome", "Write the task in plain language. Kodra reads the relevant code and plans a small, safe change."],
            ["3. Review the PR", "Kodra returns changed files, a summary, and a pull request link. You review and decide whether to merge."],
          ].map(([title, body]) => (
            <article key={title} className="rounded-3xl border border-white/10 bg-white/[0.03] p-6">
              <h3 className="font-semibold text-white">{title}</h3>
              <p className="mt-2 text-sm leading-6 text-slate-400">{body}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8" aria-labelledby="features">
        <h2 id="features" className="text-3xl font-bold text-white">What Kodra does</h2>
        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {features.map(([Icon, title, body]) => (
            <article key={title} className="rounded-3xl border border-white/10 bg-white/[0.03] p-6">
              <Icon className="h-7 w-7 text-cyan-400" />
              <h3 className="mt-4 font-semibold text-white">{title}</h3>
              <p className="mt-2 text-sm leading-6 text-slate-400">{body}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="grid gap-4 lg:grid-cols-2">
          <article className="rounded-3xl border border-cyan-500/30 bg-cyan-500/[0.06] p-7">
            <h2 className="text-2xl font-bold text-white">Billing — Kodra app</h2>
            <p className="mt-3 leading-7 text-slate-300">A monthly subscription to use Kodra itself: Ask chat, Build, and GitHub Fix. It does not include Kodra API quota.</p>
            <button onClick={() => props.onOpenBilling("app")} className="mt-6 rounded-full bg-cyan-600 px-5 py-3 text-sm font-semibold text-white hover:bg-cyan-500">View Kodra plans</button>
          </article>
          <article className="rounded-3xl border border-white/10 bg-white/[0.03] p-7">
            <h2 className="text-2xl font-bold text-white">API billing — Kodra API</h2>
            <p className="mt-3 leading-7 text-slate-300">A separate subscription for developers building with model kodra-1: API keys, monthly quota, and usage. It does not unlock Build or GitHub Fix.</p>
            <button onClick={() => props.onOpenBilling("api")} className="mt-6 rounded-full bg-white/10 px-5 py-3 text-sm font-semibold text-white hover:bg-white/20">View API plans</button>
          </article>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 pb-16 sm:px-6 lg:px-8" aria-labelledby="pricing-preview">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 id="pricing-preview" className="text-3xl font-bold text-white">Simple pricing</h2>
            <p className="mt-2 text-slate-400">Kodra app plans start free. Pro is $19/mo and Team is $49/mo.</p>
          </div>
          <a {...linkProps(props, "/pricing")} className="font-semibold text-cyan-300 hover:text-cyan-200">Compare all plans →</a>
        </div>
        <div className="mt-8"><PlanCards plans={appPlans} cta="Subscribe" onCta={() => props.onOpenBilling("app")} /></div>
      </section>

      <section className="mx-auto max-w-4xl px-4 pb-20 sm:px-6" aria-labelledby="faq">
        <h2 id="faq" className="text-3xl font-bold text-white">Frequently asked questions</h2>
        <div className="mt-8 divide-y divide-white/10 rounded-3xl border border-white/10 bg-white/[0.03]">
          {faqs.map(([q, a]) => (
            <details key={q} className="group p-6">
              <summary className="cursor-pointer font-semibold text-white">{q}</summary>
              <p className="mt-3 text-sm leading-6 text-slate-400">{a}</p>
            </details>
          ))}
        </div>
        <div className="mt-10 rounded-3xl border border-cyan-500/30 bg-cyan-500/[0.07] p-8 text-center">
          <ShieldCheck className="mx-auto h-8 w-8 text-cyan-400" />
          <h2 className="mt-4 text-2xl font-bold text-white">Start building with Kodra</h2>
          <p className="mt-2 text-slate-400">Open the chat, ask a question, or attach a repository for a fix.</p>
          <a {...linkProps(props, "/app")} className="mt-6 inline-flex rounded-full bg-cyan-600 px-6 py-3.5 font-semibold text-white hover:bg-cyan-500">Open Kodra</a>
        </div>
      </section>
    </Shell>
  );
}

export function PricingPage(props: PublicPageProps) {
  return (
    <Shell {...props}>
      <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <p className="text-sm font-semibold uppercase tracking-wider text-cyan-400">Pricing</p>
        <h1 className="mt-3 text-4xl font-bold tracking-tight text-white sm:text-5xl">Two products. Two separate subscriptions.</h1>
        <p className="mt-5 max-w-3xl leading-7 text-slate-400">
          Buying the Kodra app subscription does not include the Kodra API, and buying the Kodra API does not unlock the Kodra app. Prices are in USD. Taxes may apply and are calculated at checkout by Paddle, our merchant of record.
        </p>

        <h2 className="mt-14 text-3xl font-bold text-white">Billing — Kodra app</h2>
        <p className="mt-2 text-slate-400">Use Kodra itself for the month: Ask, Build, and GitHub Fix.</p>
        <div className="mt-7"><PlanCards plans={appPlans} cta="Subscribe to Kodra" onCta={() => props.onOpenBilling("app")} /></div>

        <h2 className="mt-16 text-3xl font-bold text-white">API billing — Kodra API</h2>
        <p className="mt-2 text-slate-400">Build with model kodra-1 using API keys, monthly quota, and usage tracking.</p>
        <div className="mt-7"><PlanCards plans={apiPlans} cta="Subscribe to Kodra API" onCta={() => props.onOpenBilling("api")} /></div>

        <div className="mt-12 rounded-3xl border border-white/10 bg-white/[0.03] p-7 text-sm leading-7 text-slate-400">
          <h2 className="text-lg font-semibold text-white">Billing notes</h2>
          <ul className="mt-3 list-disc space-y-1 pl-5">
            <li>Paid subscriptions renew monthly until cancelled.</li>
            <li>Checkout and payment processing are handled by Paddle.</li>
            <li>App credits and API quotas reset monthly (UTC); API plans stop at the request or token cap, whichever comes first. Rate limits apply per minute.</li>
            <li>See our <a {...linkProps(props, "/refund")} className="text-cyan-300 hover:text-cyan-200">refund and cancellation policy</a>.</li>
          </ul>
        </div>
      </section>
    </Shell>
  );
}

type Section = { title: string; body: React.ReactNode };

function LegalPage(props: PublicPageProps & { title: string; intro: string; sections: Section[] }) {
  return (
    <Shell {...props}>
      <article className="mx-auto max-w-4xl px-4 py-16 sm:px-6">
        <p className="text-sm font-semibold uppercase tracking-wider text-cyan-400">Kodra AI</p>
        <h1 className="mt-3 text-4xl font-bold tracking-tight text-white">{props.title}</h1>
        <p className="mt-4 text-sm text-slate-500">Effective date: 26 December 2026</p>
        <p className="mt-6 leading-7 text-slate-300">{props.intro}</p>
        <div className="mt-10 space-y-9">
          {props.sections.map((section) => (
            <section key={section.title}>
              <h2 className="text-xl font-semibold text-white">{section.title}</h2>
              <div className="mt-3 space-y-3 text-[15px] leading-7 text-slate-400">{section.body}</div>
            </section>
          ))}
        </div>
      </article>
    </Shell>
  );
}

const contactLink = <a href="mailto:digimboni@gmail.com" className="text-cyan-300 hover:text-cyan-200">digimboni@gmail.com</a>;

export function TermsPage(props: PublicPageProps) {
  return (
    <LegalPage
      {...props}
      title="Terms of Service"
      intro="These Terms govern your use of the Kodra AI service, including the Kodra app, GitHub Fix, and the Kodra API. By creating an account or using Kodra, you agree to these Terms."
      sections={[
        { title: "The service", body: <p>Kodra is an AI coding assistant. It can answer questions, work on coding tasks, open GitHub pull requests when you ask it to, and provide API access to model kodra-1. Features may change as the service develops, and some features may be in beta.</p> },
        { title: "Accounts", body: <p>You are responsible for your account, password, API keys, and activity under them. Provide accurate information, keep credentials secret, and notify us promptly of unauthorized use. You must be old enough to enter a binding contract in your jurisdiction.</p> },
        { title: "Subscriptions and payment", body: <><p>The Kodra app subscription and the Kodra API subscription are separate products. Buying one does not include the other. Paid plans are billed monthly in USD through Paddle, which acts as merchant of record for checkout, payment processing, and applicable taxes.</p><p>Subscriptions renew automatically each month until cancelled. You can cancel future renewals at any time; cancellation and refunds are described in our <a {...linkProps(props, "/refund")} className="text-cyan-300">refund and cancellation policy</a>. We may change prices or plan limits prospectively with reasonable notice.</p></> },
        { title: "API keys and quotas", body: <p>API keys are personal to your account and must not be shared or resold. Monthly quotas and rate limits apply by plan. We may throttle, suspend, or revoke keys that exceed limits, create security risk, or are used in violation of these Terms. Keep keys secret; anyone with a key can use your quota.</p> },
        { title: "Acceptable use", body: <p>Do not use Kodra to break the law, infringe rights, attack or overload systems, distribute malware, evade quotas or security controls, scrape in violation of third-party terms, or generate content that is illegal or harmful. Do not submit secrets or personal data you are not authorized to process.</p> },
        { title: "GitHub access and pull requests", body: <p>When you ask Kodra to fix a repository, you authorize it to access that repository and open branches and pull requests. You are responsible for reviewing every change, test result, and pull request before merging or deploying. Kodra does not merge code for you.</p> },
        { title: "AI output disclaimer", body: <p>AI output can be incomplete, incorrect, insecure, or unsuitable for your purpose. Kodra does not guarantee that code will work, that bugs will be found or fixed, or that output is free of third-party rights. You are responsible for testing and reviewing all output before use.</p> },
        { title: "Your content and intellectual property", body: <p>You retain your rights in code, prompts, repositories, and other content you submit. You grant Kodra a limited licence to process that content to provide and secure the service. Subject to third-party rights, you may use output generated for you in your projects. Kodra, its logo, software, and models remain the property of Kodra AI or its licensors.</p> },
        { title: "Availability and beta features", body: <p>We aim to keep Kodra available but do not guarantee uninterrupted or error-free service. Maintenance, provider outages, quota limits, and beta features may affect availability. The service is provided “as is” and “as available” to the extent permitted by law.</p> },
        { title: "Limitation of liability", body: <p>To the extent permitted by law, Kodra AI is not liable for indirect, incidental, special, consequential, or punitive damages, or for lost profits, data, or goodwill. Our total liability arising from the service is capped at the amount you paid us for the service in the three months before the event giving rise to the claim, or USD 50 if you paid nothing.</p> },
        { title: "Suspension and termination", body: <p>You may stop using Kodra and cancel subscriptions at any time. We may suspend or terminate access for material breach, non-payment, security risk, abuse, or legal requirements. Provisions that by nature should survive termination will survive.</p> },
        { title: "Governing law and contact", body: <p>These Terms are governed by the laws of Rwanda, without regard to conflict-of-law rules. Questions about these Terms can be sent to {contactLink}.</p> },
      ]}
    />
  );
}

export function PrivacyPage(props: PublicPageProps) {
  return (
    <LegalPage
      {...props}
      title="Privacy Policy"
      intro="This policy explains what data Kodra AI collects, why we use it, and the choices you have. We do not sell personal data."
      sections={[
        { title: "Data we collect", body: <><p>Account data: email address, hashed password, session tokens stored hashed, plan and subscription status.</p><p>Billing data: Paddle customer and subscription identifiers, plan, status, and billing period. Card details are handled by Paddle and are not stored by Kodra.</p><p>Content you submit: chats, tasks, code, repository names and contents Kodra accesses at your request, pull-request details, and API requests and responses needed to operate the service.</p><p>Usage and technical data: API key identifiers and hashes, request counts and token estimates, timestamps, IP address, device/browser information, error and security logs, and local/session storage used by the web app.</p></> },
        { title: "How we use data", body: <p>We use data to create and secure accounts, provide chat, Build, GitHub Fix, and the API, process subscriptions, enforce quotas and acceptable use, prevent abuse, debug and improve reliability, and communicate about your account or service changes.</p> },
        { title: "Processors and third parties", body: <p>We use service providers for hosting and database storage, payment processing through Paddle, GitHub integration, and third-party AI model providers that may process prompts, code context, and tasks to generate responses. Providers process data only as needed to provide their services, subject to their terms and privacy commitments. We may disclose data where required by law or to protect rights, safety, and security.</p> },
        { title: "Cookies and browser storage", body: <p>Kodra uses local storage for sign-in session and preferences such as chat history and developer mode, and session storage for newly generated API keys so you can reveal or copy them during the same browser session. We do not use this storage to sell personal data.</p> },
        { title: "Retention and deletion", body: <p>We retain account, billing, usage, and content data while your account is active and as needed for security, legal, tax, and dispute purposes. Chat history stored in your browser remains under your control. You can request account or data deletion by contacting us; some records may need to be retained where legally required.</p> },
        { title: "Security", body: <p>Passwords, session tokens, and API keys are stored hashed. We use access controls and transport encryption where available. No system is perfectly secure, so keep your password and API keys secret and report suspected compromise promptly.</p> },
        { title: "Your rights", body: <p>Depending on your location, you may have rights to access, correct, export, restrict, object to, or delete personal data, and to withdraw consent where processing is based on consent. Contact {contactLink} to make a request. We may need to verify your identity.</p> },
        { title: "Children", body: <p>Kodra is not directed to children under 13, or the minimum age required in your jurisdiction. If you believe a child has provided personal data, contact us so we can delete it.</p> },
        { title: "Changes and contact", body: <p>We may update this policy as Kodra changes. Material changes will be posted here with a new effective date. Privacy questions can be sent to {contactLink}.</p> },
      ]}
    />
  );
}

export function RefundPage(props: PublicPageProps) {
  return (
    <LegalPage
      {...props}
      title="Refund & Cancellation Policy"
      intro="This policy applies to Kodra app subscriptions and Kodra API subscriptions purchased through Paddle."
      sections={[
        { title: "Cancel anytime", body: <p>You may cancel a subscription at any time to stop future renewals. Unless we tell you otherwise, cancellation takes effect at the end of the current paid billing period, and access continues until then. Cancelling the Kodra app subscription does not cancel the Kodra API subscription, and vice versa.</p> },
        { title: "Refund requests", body: <p>Contact {contactLink} within 14 days of a charge if you were charged twice, a technical problem prevented use of the paid service, or the service was materially not as described. Include the account email, product (Kodra app or Kodra API), plan, and charge date. Do not send card details.</p> },
        { title: "How refunds are processed", body: <p>Approved refunds are processed through Paddle to the original payment method. Timing depends on Paddle and your bank or card issuer. Taxes and fees are handled according to Paddle’s process and applicable law.</p> },
        { title: "API usage and exceptions", body: <p>Refunds may be reduced or declined where substantial API quota or paid features were used, where a request is made after the 14-day window without a qualifying problem, or in cases of abuse, fraud, chargeback misuse, or violation of the Terms. This policy does not limit rights you may have under consumer law.</p> },
      ]}
    />
  );
}

export function ContactPage(props: PublicPageProps) {
  return (
    <Shell {...props}>
      <section className="mx-auto max-w-4xl px-4 py-16 sm:px-6">
        <p className="text-sm font-semibold uppercase tracking-wider text-cyan-400">Contact</p>
        <h1 className="mt-3 text-4xl font-bold tracking-tight text-white">Talk to Kodra AI</h1>
        <p className="mt-5 max-w-2xl leading-7 text-slate-400">
          For account, billing, privacy, refund, or product questions, email us. Include your account email and, for billing questions, whether the product is the Kodra app or the Kodra API. Never send passwords, API keys, or card details by email.
        </p>
        <a href="mailto:digimboni@gmail.com" className="mt-8 inline-flex rounded-full bg-cyan-600 px-6 py-3.5 font-semibold text-white hover:bg-cyan-500">
          digimboni@gmail.com
        </a>
        <div className="mt-12 grid gap-4 sm:grid-cols-3">
          {[
            ["Pricing", "/pricing", "Compare Kodra app and Kodra API plans."],
            ["Terms", "/terms", "Rules for using Kodra and the API."],
            ["Privacy", "/privacy", "How Kodra handles your data."],
          ].map(([label, path, body]) => (
            <a key={path} {...linkProps(props, path)} className="rounded-3xl border border-white/10 bg-white/[0.03] p-6 hover:bg-white/[0.06]">
              <h2 className="font-semibold text-white">{label}</h2>
              <p className="mt-2 text-sm leading-6 text-slate-400">{body}</p>
            </a>
          ))}
        </div>
      </section>
    </Shell>
  );
}

const faqs: [string, string][] = [
  ["How do I build a website or app with Kodra?",
   "Open Kodra, choose Build mode, describe the website or app you want, choose Auto Build or Plan First in the composer, and approve the plan if you picked Plan First. Kodra generates a live preview you can edit, publish with a share link, or download as a ZIP with the full code."],
  ["How does GitHub Fix work?",
   "In the chat, attach GitHub Fix, pick the repository, and describe the task in plain words - no issue number needed. Kodra opens a pull request in that repository for you to review. Choose Dry run, Open PR, or Open PR + Auto-merge per task."],
  ["Kodra says it is busy. What should I do?",
   "Wait a minute and tap Retry. Busy means the AI providers could not finish that time; your credits are not charged for a failed build. A smaller, more specific description also helps."],
  ["What is the difference between the Kodra app and the Kodra API?",
   "They are separate subscriptions. The Kodra app gives you Ask, Build and GitHub Fix for the month. The Kodra API gives developers API keys and quota for model kodra-1. Buying one does not include the other."],
  ["How do credits work?",
   "Ask costs 1 credit (Deep Think 3), Build costs 5, GitHub Fix costs 10, and simple greetings are free. Free includes 50 credits a month, Pro 400 and Team 1,200. Failed builds are refunded."],
  ["I did not receive the verification or password-reset email.",
   "Check spam first, then use Resend verification in Settings. If it still does not arrive, email us from your account address and we will help. Never send your password or API keys by email."],
  ["Can I use the code Kodra generates?",
   "Yes. Download the ZIP for the full project (frontend, plus a backend scaffold and database schema when your app needs them), or publish the site with a Kodra share link. Review generated code before using it in production - AI can make mistakes."],
  ["How do I cancel or ask for a refund?",
   "You can cancel a subscription at any time to stop future renewals. For refund requests within 14 days of a charge, see the refund and cancellation policy and email us with your account email, product and charge date."],
];

export function SupportPage(props: PublicPageProps) {
  return (
    <Shell {...props}>
      <section className="mx-auto max-w-4xl px-4 py-16 sm:px-6">
        <p className="text-sm font-semibold uppercase tracking-wider text-cyan-400">Support</p>
        <h1 className="mt-3 text-4xl font-bold tracking-tight text-white">Help &amp; FAQ</h1>
        <p className="mt-5 max-w-2xl leading-7 text-slate-400">
          Answers to the questions people ask most. Still stuck? Email us - include your account email and what you were trying to do. Never send passwords, API keys, or card details.
        </p>
        <a href="mailto:digimboni@gmail.com" className="mt-8 inline-flex rounded-full bg-cyan-600 px-6 py-3.5 font-semibold text-white hover:bg-cyan-500">
          Email digimboni@gmail.com
        </a>
        <div className="mt-12 space-y-3">
          {faqs.map(([question, answer]) => (
            <details key={question} className="rounded-3xl border border-white/10 bg-white/[0.03] px-6 py-5">
              <summary className="cursor-pointer font-semibold text-white">{question}</summary>
              <p className="mt-3 text-sm leading-6 text-slate-400">{answer}</p>
            </details>
          ))}
        </div>
        <div className="mt-12 grid gap-4 sm:grid-cols-3">
          {[
            ["Pricing", "/pricing", "Compare Kodra app and Kodra API plans."],
            ["Refund policy", "/refund", "Cancellation and refund rules."],
            ["Contact", "/contact", "Account, billing and privacy questions."],
          ].map(([label, path, body]) => (
            <a key={path} {...linkProps(props, path)} className="rounded-3xl border border-white/10 bg-white/[0.03] p-6 hover:bg-white/[0.06]">
              <h2 className="font-semibold text-white">{label}</h2>
              <p className="mt-2 text-sm leading-6 text-slate-400">{body}</p>
            </a>
          ))}
        </div>
      </section>
    </Shell>
  );
}
