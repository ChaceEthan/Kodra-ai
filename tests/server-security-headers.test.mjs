import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const { securityHeadersFor, isSpaRoute } = await import("../server-utils.ts");

test("gateway security headers on app and API routes", () => {
  for (const path of ["/", "/app", "/pricing", "/support", "/api/status", "/api/health/readiness"]) {
    const headers = securityHeadersFor(path);
    assert.equal(headers["Content-Security-Policy"], "frame-ancestors 'self'", path);
    assert.equal(headers["X-Content-Type-Options"], "nosniff", path);
    assert.equal(headers["Referrer-Policy"], "strict-origin-when-cross-origin", path);
    // Voice input (mic) and attachment camera need (self); blocking
    // them with () makes Chrome deny silently with no prompt.
    assert.match(headers["Permissions-Policy"], /microphone=\(self\)/, path);
    assert.match(headers["Permissions-Policy"], /camera=\(self\)/, path);
    assert.match(headers["Permissions-Policy"], /geolocation=\(\)/, path);
    assert.doesNotMatch(headers["Permissions-Policy"], /microphone=\(\)/, path);
  }
});

test("published /p sites keep their backend sandbox CSP", () => {
  const headers = securityHeadersFor("/p/abc123");
  assert.equal(headers["Content-Security-Policy"], undefined);
  assert.equal(headers["X-Content-Type-Options"], "nosniff");
  // Generated sites never get mic/camera/geolocation.
  assert.equal(
    headers["Permissions-Policy"],
    "camera=(), microphone=(), geolocation=()",
  );
});

test("support page is a public SPA route", () => {
  assert.equal(isSpaRoute("/support"), true);
  assert.equal(isSpaRoute("/support/"), true);
});

test("robots and sitemap expose public pages only", () => {
  const robots = fs.readFileSync(new URL("../public/robots.txt", import.meta.url), "utf8");
  for (const disallowed of ["Disallow: /app", "Disallow: /api/", "Disallow: /p/"]) {
    assert.ok(robots.includes(disallowed), disallowed);
  }
  const sitemap = fs.readFileSync(new URL("../public/sitemap.xml", import.meta.url), "utf8");
  for (const page of ["/pricing", "/support", "/contact", "/terms", "/privacy", "/refund"]) {
    assert.ok(sitemap.includes(`https://kodra-ai.onrender.com${page}`), page);
  }
  assert.ok(!sitemap.includes("/app"));
  assert.ok(!sitemap.includes("/p/"));
});
