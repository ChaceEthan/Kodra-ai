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
    ["Home", "Shop/Catalog", "Product Detail", "Cart", "Checkout", "Orders", "Wishlist", "Login/Sign up", "Contact"],
    ["customer", "admin"]],
  [/movie|film|streaming|cinema/i, "Movie streaming",
    ["Home", "Catalog", "Title Detail/Watch", "My List", "Login/Sign up"],
    ["visitor", "member"]],
  [/church|sermon|ministry|pastor/i, "Church website",
    ["Home", "About", "Ministries", "Sermons", "Events", "Give", "Prayer Request", "Contact"],
    ["visitor", "member"]],
  [/business|company|agency|consulting|corporate/i, "Corporate website",
    ["Home", "Services", "About/Team", "Projects", "Testimonials", "Pricing", "FAQ", "Contact"],
    ["visitor", "member"]],
  [/crm|leads|sales pipeline/i, "CRM",
    ["Login", "Dashboard", "Leads", "Deals Pipeline", "Customers", "Tasks", "Reports", "Settings"],
    ["admin", "sales", "viewer"]],
  [/dashboard|admin|analytics/i, "Dashboard app",
    ["Login", "Dashboard", "Analytics", "Data Table", "Activity", "Settings/Profile"],
    ["admin", "viewer"]],
];

/** Local blueprint summary for the Allow plan card (Phase 05).
 * The server builds the authoritative blueprint before generating
 * and verifies the result against it. */
export function blueprintFromPrompt(prompt: string): BuildBlueprint {
  for (const [pattern, appType, pages, roles] of BLUEPRINT_RULES) {
    if (pattern.test(prompt))
      return { appType, pages, roles, agents: [...BUILD_AGENTS] };
  }
  return {
    appType: "Custom website / app",
    pages: ["Home", "Features/Services", "Gallery/Items", "Testimonials", "Contact/Booking"],
    roles: ["visitor", "member"],
    agents: [...BUILD_AGENTS],
  };
}

const FEATURE_RULES: [RegExp, string][] = [
  [/log ?in|sign ?up|account|register/i, "Sign up / Log in / Log out"],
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
  [/to-?do|task list|my list|watchlist|favorites?/i, "My list, saved per user"],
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

export const BUILD_STEPS = [
  "Requirements",
  "Architecture",
  "UI/UX design",
  "Frontend",
  "Backend + database",
  "Security check",
  "Testing + repair",
  "Preparing preview",
] as const;

/** Which generating step to show after `elapsedSec` seconds. The
 * server generates in one request, so steps are time-based staging,
 * honestly labeled "Building" - never fake streamed tokens. */
export function buildStepIndex(elapsedSec: number): number {
  const marks = [3, 7, 14, 26, 40, 52, 68];
  for (let i = 0; i < marks.length; i++) if (elapsedSec < marks[i]) return i;
  return 7;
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
  if (!html) return true;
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
