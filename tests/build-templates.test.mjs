import { test } from "node:test";
import assert from "node:assert/strict";

const { BUILD_TEMPLATES } = await import("../src/buildTemplates.ts");

// Isaac 2026-12-27: template gallery like template marketplaces,
// original Kodra templates (not copies of paid ones).
test("gallery has 22 templates with complete prompts", () => {
  assert.equal(BUILD_TEMPLATES.length, 22);
  const ids = BUILD_TEMPLATES.map((t) => t.id);
  for (const id of ["ecommerce", "streaming", "restaurant",
    "football-blog", "portfolio", "saas", "dashboard", "booking", "marketplace", "agency", "real-estate", "learning", "game"]) {
    assert.ok(ids.includes(id), id);
  }
  for (const t of BUILD_TEMPLATES) {
    assert.ok(t.title && t.description && t.gradient && t.icon);
    assert.ok(t.features.length >= 3);
    assert.ok(t.prompt.length > 200, t.id);
    assert.ok(!/themeforest/i.test(t.prompt));
  }
});

test("template prompts ask for complete working features", () => {
  const byId = Object.fromEntries(BUILD_TEMPLATES.map((t) => [t.id, t]));
  assert.match(byId.ecommerce.prompt, /cart drawer/i);
  assert.match(byId.ecommerce.prompt, /checkout/i);
  assert.match(byId.streaming.prompt, /sample test video/i);
  assert.match(byId["football-blog"].prompt, /Kinyarwanda/);
  assert.match(byId.saas.prompt, /pricing/i);
  assert.match(byId.booking.prompt, /confirmation number/i);
  assert.match(byId.dashboard.prompt, /chart/i);
});

test("gallery categories websites vs applications", () => {
  const web = BUILD_TEMPLATES.filter((t) => t.category === "Websites");
  const app = BUILD_TEMPLATES.filter((t) => t.category === "Applications");
  assert.ok(web.length >= 9 && app.length >= 6);
  for (const id of ["business", "church", "school", "school-mgmt",
    "church-mgmt", "hospital", "crm", "finance", "inventory"]) {
    assert.ok(BUILD_TEMPLATES.some((t) => t.id === id), id);
  }
});

test("design style picker styles match design engine ids", async () => {
  const { BUILD_STYLES } = await import("../src/buildTemplates.ts");
  assert.equal(BUILD_STYLES[0].id, "auto");
  const ids = BUILD_STYLES.map((s) => s.id);
  for (const id of ["minimalist", "corporate", "luxury", "saas",
    "editorial", "portfolio", "ecommerce", "education", "healthcare",
    "fintech", "church", "mobile-first"]) {
    assert.ok(ids.includes(id), id);
  }
});

test("gallery: login only where inherent", () => {
  const byId = Object.fromEntries(BUILD_TEMPLATES.map((t) => [t.id, t]));
  for (const id of ["ecommerce", "streaming", "restaurant", "saas", "booking"]) {
    assert.ok(!byId[id].features.some((f) => /^login$|^sign up$/i.test(f)), id);
    assert.ok(!/sign up \/ log in/i.test(byId[id].prompt), id);
  }
  assert.match(byId.dashboard.prompt, /log in/i);
  assert.match(byId["school-mgmt"].prompt, /log in/i);
});
