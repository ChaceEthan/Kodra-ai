import { test } from "node:test";
import assert from "node:assert/strict";

const { canSeeDeveloperMode, effectiveDeveloperMode, visibleAgentModes, effectiveAgentMode } =
  await import("../src/adminAccess.ts");

// Isaac 2026-12-27: a Free account saw the Developer mode toggle.
// Only an admin account (server is_admin) or a validated admin key
// may see it; a stale localStorage preference reveals nothing.
test("normal and anonymous users never see Developer mode", () => {
  assert.equal(canSeeDeveloperMode(null, false), false);
  assert.equal(canSeeDeveloperMode({ is_admin: false }, false), false);
  assert.equal(canSeeDeveloperMode({}, false), false);
  assert.equal(effectiveDeveloperMode(true, { is_admin: false }, false), false);
  assert.equal(effectiveDeveloperMode(true, null, false), false);
});

test("admin account or validated admin key sees Developer mode", () => {
  assert.equal(canSeeDeveloperMode({ is_admin: true }, false), true);
  assert.equal(canSeeDeveloperMode(null, true), true);
  assert.equal(effectiveDeveloperMode(true, { is_admin: true }, false), true);
  assert.equal(effectiveDeveloperMode(false, { is_admin: true }, false), false);
});

// Isaac 2026-12-27: Run (approve file changes banner) confused users
// now that Build exists. Ask/Build only for normal/paid users; Run
// only for admin (is_admin or validated admin key, PR #67 gate).
test("normal, anonymous and paid users see Ask/Build only", () => {
  assert.deepEqual(visibleAgentModes(false), ["ask", "build"]);
  assert.deepEqual(visibleAgentModes(canSeeDeveloperMode(null, false)), ["ask", "build"]);
  assert.deepEqual(visibleAgentModes(canSeeDeveloperMode({ is_admin: false }, false)), ["ask", "build"]);
});

test("admin account or validated admin key sees Run", () => {
  assert.deepEqual(visibleAgentModes(true), ["ask", "build", "run"]);
  assert.deepEqual(visibleAgentModes(canSeeDeveloperMode({ is_admin: true }, false)), ["ask", "build", "run"]);
  assert.deepEqual(visibleAgentModes(canSeeDeveloperMode(null, true)), ["ask", "build", "run"]);
});

test("persisted Run falls back to Ask for non-admins", () => {
  assert.equal(effectiveAgentMode("run", false), "ask");
  assert.equal(effectiveAgentMode("run", true), "run");
  assert.equal(effectiveAgentMode("build", false), "build");
  assert.equal(effectiveAgentMode("ask", false), "ask");
});
