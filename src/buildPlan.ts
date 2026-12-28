// Build plan card + generating progress, derived locally from the
// prompt (no extra provider call, no credits until the user taps
// Allow build). Isaac 2026-12-27: like other AIs, Kodra should show
// the plan and ask Allow, show what it is doing while generating
// (not just dots), and let the code appear line by line.

export interface BuildBlueprint {
  appType: string;
  pages: string[];
  roles: string[];
  agents: string[];
  auth: { included: boolean; reason: string };
}

/** Auth only when requested or inherent (Isaac 2026-12-27): public
 * websites and guest-first shop/streaming/booking get no login. */
export function authDecision(prompt: string): { included: boolean; reason: string } {
  if (/\bno\s+(log ?in|sign ?up|accounts?|auth)|\bwithout\s+(log ?in|sign ?up|accounts?)|guest[ -]?only/i.test(prompt))
    return { included: false, reason: "you asked for no login" };
  if (/log ?in|log ?out|sign ?up|sign ?in|create (an )?account|(user|customer|member) accounts?|authentication|register/i.test(prompt))
    return { included: true, reason: "you asked for login/accounts" };
  if (/school management|church management|hospital|clinic|patient|\bcrm\b|finance (app|management|manager)|inventory|dashboard|admin (app|panel|system)/i.test(prompt))
    return { included: true, reason: "this app type needs accounts and roles" };
  if (/shop|store|e-?commerce|movie|film|streaming|booking|hotel|restaurant/i.test(prompt))
    return { included: false, reason: "guest-first; account only if you ask" };
  return { included: false, reason: "public website; no login needed" };
}

export interface BuildPlan {
  title: string;
  features: string[];
  blueprint: BuildBlueprint;
}

export const BUILD_AGENTS = [
  "Requirements", "Architecture", "Template", "UI/UX", "Frontend",
  "Backend", "Database", "Integration", "Security", "Testing",
  "Self-Repair", "Deployment",
] as const;

const BLUEPRINT_RULES: [RegExp, string, string[], string[]][] = [
  // PR #90: primary objective first - a marketplace SELLING school/
  // church software is a marketplace, never school management.
  [/marketplace|digital (services|products) (platform|store)|platform (for )?selling|(sell|selling) [^.]{0,80}(software|services|digital products|templates|courses)/i,
    "Digital services marketplace",
    ["Home", "Services Catalog", "Service Detail", "Digital Products", "Cart", "Checkout", "Orders", "Custom Project Request", "Admin Dashboard", "Contact"],
    ["customer", "admin"]],
  [/restaurant|cafe/i, "Restaurant website",
    ["Home", "Menu", "Order Cart", "Reservation", "About", "Contact/Hours"],
    ["user"]],
  [/school management|student management|school system/i, "School management",
    ["Login", "Dashboard", "Students", "Staff/Teachers", "Classes", "Attendance", "Examinations", "Finance/Fees", "Reports", "Settings"],
    ["admin", "teacher", "student", "parent"]],
  [/church management|church system|manage members/i, "Church management",
    ["Login", "Dashboard", "Members", "Groups/Ministries", "Events", "Offerings/Tithes", "Attendance", "Reports", "Settings"],
    ["admin", "pastor", "member"]],
  [/hospital|clinic|patient/i, "Hospital management",
    ["Login", "Dashboard", "Patients", "Appointments", "Doctors", "Departments", "Billing", "Reports", "Settings"],
    ["admin", "doctor", "receptionist", "patient"]],
  [/shop|store|e-?commerce|cart|product|electronics/i, "E-commerce",
    ["Home", "Shop/Catalog", "Product Detail", "Cart", "Checkout", "Orders", "Wishlist", "Contact"],
    ["customer", "admin"]],
  [/movie|film|streaming|cinema/i, "Movie streaming",
    ["Home", "Catalog", "Title Detail/Watch", "My List"],
    ["user"]],
  [/church|sermon|ministry|pastor/i, "Church website",
    ["Home", "About", "Ministries", "Sermons", "Events", "Give", "Prayer Request", "Contact"],
    ["user"]],
  [/business|company|agency|consulting|corporate/i, "Corporate website",
    ["Home", "Services", "About/Team", "Projects", "Contact"],
    ["user"]],
  [/crm|leads|sales pipeline/i, "CRM",
    ["Login", "Dashboard", "Leads", "Deals Pipeline", "Customers", "Tasks", "Reports", "Settings"],
    ["admin", "sales", "viewer"]],
  [/portfolio|resume|freelancer/i, "Portfolio",
    ["Home", "About", "Skills", "Projects", "Services", "Contact"],
    ["user"]],
  [/dashboard|admin|analytics/i, "Dashboard app",
    ["Login", "Dashboard", "Analytics", "Data Table", "Activity", "Settings/Profile"],
    ["admin", "viewer"]],
];

/** Local blueprint summary for the Allow plan card (Phase 05).
 * The server builds the authoritative blueprint before generating
 * and verifies the result against it. */
const BACKEND_TYPES = /marketplace|school management|church management|hospital|clinic|\bcrm\b|finance|inventory|dashboard|shop|store|e-?commerce|booking|hotel|restaurant/i;
export function selectedAgents(prompt: string, authIncluded: boolean): string[] {
  const backend = BACKEND_TYPES.test(prompt) || authIncluded;
  const agents = ["Requirements", "Architecture", "Template", "UI/UX", "Frontend"];
  if (backend) agents.push("Backend", "Database", "Integration");
  else if (/search|form|video|cart/i.test(prompt)) agents.push("Integration");
  agents.push("Security", "Testing", "Self-Repair", "Deployment");
  return agents;
}
function prunePages(pages: string[], prompt: string): string[] {
  const justified: Record<string, RegExp> = {
    "Testimonials": /testimonial|review/i, "Pricing": /pricing|price|plan/i,
    "Gallery/Items": /gallery|photo|item/i, "Contact/Booking": /contact|book/i,
    "Give": /give|donate|offering/i, "Prayer Request": /prayer/i,
    "Wishlist": /wishlist|favorite/i, "My List": /my list|watchlist|favorite/i,
  };
  return pages.filter((pg) => !justified[pg] || justified[pg].test(prompt));
}

export function blueprintFromPrompt(prompt: string): BuildBlueprint {
  const auth = authDecision(prompt);
  for (const [pattern, appType, pages, roles] of BLUEPRINT_RULES) {
    if (pattern.test(prompt)) {
      const pruned = prunePages(pages, prompt);
      const kept = auth.included ? pruned
        : pruned.filter((p) => !/^login/i.test(p));
      return {
        appType, auth,
        pages: auth.included && !kept.some((p) => /^login/i.test(p))
          ? [...kept, "Login/Sign up"] : kept,
        roles: auth.included ? roles : [],
        agents: selectedAgents(prompt, auth.included),
      };
    }
  }
  return {
    appType: "Custom website / app",
    pages: prunePages(["Home", "Features/Services", "Gallery/Items", "Testimonials", "Contact/Booking"], prompt)
      .concat(auth.included ? ["Login/Sign up"] : []),
    roles: auth.included ? ["user"] : [],
    agents: selectedAgents(prompt, auth.included),
    auth,
  };
}

const FEATURE_RULES: [RegExp, string][] = [
  [/search/i, "Search"],
  [/filter|genre|categor/i, "Filters by category"],
  [/watch|video|stream|trailer|movie|film/i, "Video player with test videos"],
  [/photo|poster|image|gallery/i, "Photos / posters"],
  [/cart|shop|store|buy|checkout|product/i, "Shop with cart"],
  [/book|reserv|appointment/i, "Booking form"],
  [/contact|form/i, "Contact form"],
  [/blog|news|article/i, "News / blog articles"],
  [/dashboard|admin|statistic|chart/i, "Dashboard with stats"],
  [/chat|message/i, "Chat / messages"],
  [/map|location/i, "Map / location section"],
  [/pay|price|pricing|subscription/i, "Pricing section"],
  [/to-?do|task list|my list|watchlist|favorites?/i, "My list, saved on this device"],
  [/menu|restaurant|food/i, "Menu with prices"],
  [/fixture|match|team|sport|football/i, "Matches / fixtures and teams"],
  [/modal|detail/i, "Detail view for each item"],
  [/trending|popular|new release/i, "Trending and new sections"],
];

export function planFromPrompt(prompt: string, isUpdate = false): BuildPlan {
  const text = prompt.trim();
  const named = text.match(
    /(?:called|named|name it|izina(?: rya| ryitwa)?)\s+["']?([A-Z][\w&' -]{1,40}?)(?:["',.]|$)/i,
  );
  const features: string[] = [];
  if (authDecision(text).included)
    features.push("Sign up / Log in / Log out");
  for (const [pattern, label] of FEATURE_RULES) {
    if (pattern.test(text) && !features.includes(label)) features.push(label);
  }
  if (!isUpdate) {
    if (!features.length) features.push("Home page with hero section", "Content sections");
    features.push("Mobile-friendly design", "Live preview + Publish link + Download ZIP");
  } else if (!features.length) {
    features.push("Apply your change", "Keep everything that already works");
  }
  return {
    blueprint: blueprintFromPrompt(text),
    title: isUpdate
      ? "Update your project"
      : named
        ? `Build “${named[1].trim()}”`
        : "Build your website / app",
    features: features.slice(0, 8),
  };
}

// Real stages only (PR #89): plan is derived locally before approval,
// then ONE generation request runs server-side (requirements,
// architecture/template selection, generation, validation, bounded
// auto-repair) - we never mark server stages complete before the
// response actually arrives.
export const BUILD_STEPS = [
  "Analyzing requirements",
  "Planning architecture, pages and template",
  "Generating application files",
  "Validating and auto-repairing",
  "Preparing live preview",
] as const;

/** Which generating step to show after `elapsedSec` seconds. The
 * server generates in one request, so steps are time-based staging,
 * honestly labeled "Building" - never fake streamed tokens. */
export function buildStepIndex(elapsedSec: number): number {
  // While the single request is in flight we honestly stay on
  // "Creating files"; later stages complete only on response.
  return elapsedSec < 1 ? 1 : 2;
}

export function formatElapsed(elapsedSec: number): string {
  const s = Math.max(0, Math.floor(elapsedSec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Lines of received code revealed after `elapsedMs` of the staged
 * reveal (total reveal clamped to ~1.2-4.5s however long the file). */
export function revealedLines(totalLines: number, elapsedMs: number): number {
  if (totalLines <= 0) return 0;
  const duration = Math.min(4500, Math.max(1200, totalLines * 12));
  const ratio = Math.min(1, Math.max(0, elapsedMs / duration));
  return Math.min(totalLines, Math.ceil(totalLines * ratio));
}

/** Preview self-check (Isaac 2026-12-27: published Zira Movies was
 * header + search + footer, body empty). The sandboxed iframe has
 * no same-origin access, so check the HTML statically: visible
 * text outside header/footer/nav/script/style must be substantial,
 * mirroring the server quality gate. */
export function buildLooksIncomplete(html: string): boolean {
  // PR #101 lifecycle: ungenerated (empty) is Not started, never
  // an incomplete/failed build - no Repair warning for it.
  if (!html || !html.trim()) return false;
  let body = html;
  const bodyMatch = html.match(/<body\b[^>]*>([\s\S]*)<\/body>/i);
  if (bodyMatch) body = bodyMatch[1];
  const main = body.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
  const fragment = main
    ? main[1]
    : body.replace(/<(header|footer|nav)\b[\s\S]*?<\/\1>/gi, " ");
  const text = fragment
    .replace(/<!--[\s\S]*?-->/g, " ")
    .replace(/<(script|style)\b[\s\S]*?<\/\1>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return text.length < 150;
}

/** Units for the code reveal: real lines when the file has them,
 * otherwise fixed-size chunks (generated HTML can be few long lines). */
export function codeRevealUnits(html: string): string[] {
  const lines = html.split("\n");
  if (lines.length >= 40) return lines;
  const chunks: string[] = [];
  for (let i = 0; i < html.length; i += 160) chunks.push(html.slice(i, i + 160));
  return chunks.length ? chunks : [""];
}

/** Auto Build (default: Kodra analyzes, plans internally, generates,
 * validates and auto-repairs with no approval click) vs Plan First
 * (structured plan, then Approve & Build). The compact dropdown in
 * the composer is the one selector; preference persists. */
export type BuildModePref = "auto" | "plan";
export const BUILD_MODE_KEY = "kodra.buildMode.v1";
export const BUILD_CREDIT_COST = 5;
export const BUILD_MODE_OPTIONS: {
  value: BuildModePref; label: string; description: string;
}[] = [
  { value: "auto", label: "Auto Build",
    description: "Automatically plan and build the application." },
  { value: "plan", label: "Plan First",
    description: "Generate a detailed plan for user approval before building." },
];
export function resolveBuildModePref(value: string | null): BuildModePref {
  return value === "plan" ? "plan" : "auto";
}

/** Code generation may start immediately in Auto Build; in Plan
 * First only after the user approves the plan. The server enforces
 * the same rule, so a stray/repeated request cannot skip approval. */
export function shouldGenerate(mode: BuildModePref, planApproved: boolean): boolean {
  return mode === "auto" || planApproved;
}

/** One id per build attempt, sent as client_request_id. Repeated
 * submissions of the same attempt (double tap, refresh resend) are
 * deduplicated server-side and never charged twice; a retry after
 * a refunded failure may reuse it and is charged once. */
export function newBuildRequestId(): string {
  const c = (globalThis as any).crypto;
  if (c?.randomUUID) return `build-${c.randomUUID()}`;
  return `build-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export interface StructuredBuildPlan {
  title: string;
  overview: string;
  pages: string[];
  features: string[];
  uiDirection: string;
  stack: string;
  backend: string;
  database: string;
  auth: string;
  steps: string[];
}

/** Structured Plan First plan, derived locally from the same
 * blueprint the server builds authoritatively before generating.
 * No provider call and no credits until Approve & Build. */
export function structuredPlan(prompt: string, isUpdate = false): StructuredBuildPlan {
  const plan = planFromPrompt(prompt, isUpdate);
  const bp = plan.blueprint;
  const needsBackend = bp.agents.includes("Backend");
  const style = prompt.match(/design style:\s*([^.]+)/i)?.[1]?.trim();
  return {
    title: plan.title,
    overview: isUpdate
      ? `Update the existing ${bp.appType.toLowerCase()} project, preserving everything that already works.`
      : `A ${bp.appType.toLowerCase()} built from your description, with a working live preview, publish link and Download ZIP.`,
    pages: bp.pages,
    features: plan.features,
    uiDirection: style
      ? `${style} design, responsive from 320px phones to desktop, no overlapping text.`
      : "Modern, clean design matched to the app type, responsive from 320px phones to desktop, no overlapping text.",
    stack: needsBackend
      ? "HTML/CSS/JavaScript preview; Express API + Postgres schema/migrations in the Download ZIP for your host."
      : "HTML/CSS/JavaScript, single-file preview with split files in the Download ZIP; Kodra static publishing.",
    backend: needsBackend
      ? "API routes, validation and role permissions scaffolded in the ZIP (Kodra preview itself is static - no hosted full-stack claim)."
      : "No backend needed for this app type; forms and lists work in the preview.",
    database: needsBackend
      ? "Postgres tables with relationships, indexes and row-level security in the ZIP schema."
      : "No database needed; demo data lives in the app and device storage where a list must persist.",
    auth: bp.auth.included
      ? `Included - ${bp.auth.reason}. Roles: ${bp.roles.join(", ") || "user"}.`
      : `Not included - ${bp.auth.reason}.`,
    steps: [
      "Analyze requirements and select template/components",
      "Plan pages, architecture, backend and database",
      "Generate the application files",
      "Validate and automatically repair detected errors",
      "Present the working preview for edits, publish or ZIP download",
    ],
  };
}
