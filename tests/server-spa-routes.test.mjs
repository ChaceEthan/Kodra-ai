import { test } from "node:test";
import assert from "node:assert/strict";

const { SPA_PUBLIC_ROUTES, isSpaRoute } = await import("../server-utils.ts");

test("public landing, app, pricing and legal routes use SPA fallback", () => {
  for (const route of ["/", "/app", "/pricing", "/terms", "/privacy", "/refund", "/contact", "/verify-email", "/reset-password"]) {
    assert.equal(isSpaRoute(route), true, route);
    assert.ok(SPA_PUBLIC_ROUTES.includes(route));
  }
  assert.equal(isSpaRoute("/pricing/"), true);
});

test("app workspace route uses SPA fallback (preview refresh)", () => {
  assert.equal(isSpaRoute("/app/apps/abc123def456"), true);
  assert.equal(isSpaRoute("/app/apps/abc123def456/"), true);
  assert.equal(isSpaRoute("/app/apps"), false);
  assert.equal(isSpaRoute("/app/apps/a/b"), false);
});

test("API, versioned API and asset paths do not use SPA fallback", () => {
  for (const route of ["/api/status", "/v1/models", "/assets/index.js", "/branding/kodra_logo.svg", "/unknown"]) {
    assert.equal(isSpaRoute(route), false, route);
  }
});
