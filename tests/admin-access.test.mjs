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

// Isaac 2026-12-27: Run removed completely for everyone, admin
// included. Ask/Build only; a stale persisted Run falls back to Ask.
test("everyone sees Ask/Build only, admin included", () => {
  assert.deepEqual(visibleAgentModes(), ["ask", "build"]);
  assert.deepEqual(visibleAgentModes(true), ["ask", "build"]);
  assert.deepEqual(visibleAgentModes(canSeeDeveloperMode({ is_admin: true }, false)), ["ask", "build"]);
  assert.deepEqual(visibleAgentModes(canSeeDeveloperMode(null, true)), ["ask", "build"]);
});

test("persisted Run always falls back to Ask", () => {
  assert.equal(effectiveAgentMode("run"), "ask");
  assert.equal(effectiveAgentMode("run", true), "ask");
  assert.equal(effectiveAgentMode("build"), "build");
  assert.equal(effectiveAgentMode("ask"), "ask");
});
