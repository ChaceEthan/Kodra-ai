import { test } from "node:test";
import assert from "node:assert/strict";

const { canSeeDeveloperMode, effectiveDeveloperMode } =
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
