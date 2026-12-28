import { test } from "node:test";
import assert from "node:assert/strict";

const { planFromPrompt, blueprintFromPrompt, buildStepIndex, formatElapsed, revealedLines, codeRevealUnits, buildLooksIncomplete } =
  await import("../src/buildPlan.ts");

// Isaac 2026-12-27: Allow plan card, generating steps, code reveal.
test("plan derived locally from Zira Movies prompt", () => {
  const plan = planFromPrompt(
    "Build a complete movie streaming website called Zira Movies with search, genre filters, Watch Now video, Sign up / Log in / Log out, My List");
  assert.match(plan.title, /Zira Movies/);
  for (const f of ["Sign up / Log in / Log out", "Search",
                   "Video player with test videos"])
    assert.ok(plan.features.includes(f), f);
});

test("update plan and default plan", () => {
  assert.equal(planFromPrompt("add fixtures", true).title, "Update your project");
  assert.ok(planFromPrompt("build something nice").features.length >= 2);
});

test("generating steps advance with elapsed time", () => {
  // Real stages only: stays on "Creating files" while the single
  // server request runs; never fakes later completion.
  assert.equal(buildStepIndex(0), 1);
  assert.equal(buildStepIndex(10), 2);
  assert.equal(buildStepIndex(90), 2);
  assert.equal(formatElapsed(75), "1:15");
});

test("code reveal is progressive and completes", () => {
  assert.equal(revealedLines(500, 0), 0);
  const mid = revealedLines(500, 1000);
  assert.ok(mid > 0 && mid < 500);
  assert.equal(revealedLines(500, 60000), 500);
  assert.equal(revealedLines(0, 1000), 0);
});

// Isaac 2026-12-27: published Zira Movies was header + search +
// footer, body empty - preview must flag it and offer Rebuild.
test("preview self-check flags empty body, passes rich static page", () => {
  const empty = `<!DOCTYPE html><html><body>
    <header><h1>ZIRA MOVIES</h1><input placeholder="Search movies"></header>
    <main id="app"></main>
    <footer>© 2025 Zira Movies. Demo streaming platform stored locally.</footer>
    <script>renderMovies(movies)</script></body></html>`;
  assert.equal(buildLooksIncomplete(empty), true);
  // PR #101: ungenerated empty app is Not started, not incomplete.
  assert.equal(buildLooksIncomplete(""), false);
  const rich = `<!DOCTYPE html><html><body><header><h1>Zira</h1></header>
    <main><h2>Trending now</h2>${"<article><h3>Movie</h3><p>A great film with a full description for viewers.</p></article>".repeat(6)}</main>
    <footer>Zira</footer></body></html>`;
  assert.equal(buildLooksIncomplete(rich), false);
});

test("reveal units chunk few-long-line html", () => {
  assert.ok(codeRevealUnits("<html>" + "x".repeat(2000) + "</html>").length > 5);
  assert.equal(codeRevealUnits(Array(50).fill("<p>x</p>").join("\n")).length, 50);
});

// Phase 05: plan card blueprint summary (pages/roles/agents).
test("blueprint summary for school management and custom", () => {
  const bp = blueprintFromPrompt("Build a complete school management system with students and fees");
  assert.equal(bp.appType, "School management");
  assert.ok(bp.pages.includes("Students"));
  assert.ok(bp.roles.includes("teacher"));
  assert.equal(bp.agents.length, 12); // management needs all
  const plan = planFromPrompt("Build an e-commerce store with cart and checkout");
  assert.equal(plan.blueprint.appType, "E-commerce");
  assert.ok(plan.blueprint.pages.includes("Checkout"));
  assert.equal(blueprintFromPrompt("something unusual").appType, "Custom website / app");
});

// Isaac 2026-12-27: not every website/app gets login/create account.
test("auth only when requested or inherent", () => {
  const saas = planFromPrompt("Build a SaaS landing page called FlowDesk with pricing");
  assert.equal(saas.blueprint.auth.included, false);
  assert.ok(!saas.features.includes("Sign up / Log in / Log out"));
  assert.ok(!saas.blueprint.pages.some((p) => /^login/i.test(p)));
  const shop = blueprintFromPrompt("Build an e-commerce store with cart");
  assert.equal(shop.auth.included, false);
  assert.deepEqual(shop.roles, []);
  const mgmt = blueprintFromPrompt("Build a school management system");
  assert.equal(mgmt.auth.included, true);
  assert.ok(mgmt.pages.includes("Login"));
  const asked = planFromPrompt("Build a business website with login and sign up");
  assert.equal(asked.blueprint.auth.included, true);
  assert.ok(asked.features.includes("Sign up / Log in / Log out"));
  const forbidden = blueprintFromPrompt("Build a dashboard app, no login");
  assert.equal(forbidden.auth.included, false);
  assert.ok(!forbidden.pages.some((p) => /^login/i.test(p)));
});

// PR #89 prompt-first: distinct blueprints, justified pages only,
// static projects get no backend/database agents.
test("prompt-first distinct blueprints and agent selection", () => {
  const portfolio = blueprintFromPrompt("Build a professional developer portfolio");
  const school = blueprintFromPrompt("Build a school management system with students and fees");
  const church = blueprintFromPrompt("Build a church management system with members and offerings");
  const custom = blueprintFromPrompt("Build a pet grooming appointment app");
  const sets = new Set([portfolio, school, church, custom].map((b) => b.pages.join("|")));
  assert.equal(sets.size, 4);
  assert.ok(portfolio.pages.includes("Projects"));
  assert.ok(!portfolio.agents.includes("Database"));
  assert.ok(!portfolio.agents.includes("Backend"));
  assert.deepEqual(portfolio.roles, []);
  assert.ok(school.agents.includes("Database"));
  assert.ok(church.roles.includes("pastor"));
  assert.ok(!custom.pages.includes("Testimonials"));
  assert.ok(!custom.pages.includes("Gallery/Items"));
});
