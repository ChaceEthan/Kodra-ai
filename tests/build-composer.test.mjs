import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL("../" + p, import.meta.url), "utf8");
const {
  BUILD_MODE_OPTIONS, BUILD_CREDIT_COST, resolveBuildModePref,
  shouldGenerate, structuredPlan, newBuildRequestId,
} = await import("../src/buildPlan.ts");

// PR #108: compact Build Mode dropdown inside the composer.
test("build mode options, default Auto, workflow gate", () => {
  assert.equal(resolveBuildModePref(null), "auto");
  assert.equal(resolveBuildModePref("plan"), "plan");
  assert.deepEqual(BUILD_MODE_OPTIONS.map((o) => o.label),
    ["Auto Build", "Plan First"]);
  assert.match(BUILD_MODE_OPTIONS[0].description,
    /Automatically plan and build/);
  assert.match(BUILD_MODE_OPTIONS[1].description,
    /detailed plan for user approval before building/);
  // Auto generates at once; Plan First only after approval.
  assert.equal(shouldGenerate("auto", false), true);
  assert.equal(shouldGenerate("plan", false), false);
  assert.equal(shouldGenerate("plan", true), true);
  assert.equal(BUILD_CREDIT_COST, 5);
  assert.notEqual(newBuildRequestId(), newBuildRequestId());
});

test("structured plan has every required section", () => {
  const plan = structuredPlan(
    "Build a school management system with students, fees and login");
  for (const key of ["overview", "pages", "features", "uiDirection",
                     "stack", "backend", "database", "auth", "steps"])
    assert.ok(plan[key]?.length, key);
  assert.ok(plan.pages.includes("Students"));
  assert.match(plan.auth, /Included/);
  assert.match(plan.backend, /API/);
  assert.match(plan.database, /Postgres/);
  assert.ok(plan.steps.some((s) => /auto-repair|automatically repair/i.test(s)));
  const shop = structuredPlan("Build an e-commerce store with cart");
  assert.match(shop.auth, /Not included/);
  const update = structuredPlan("make the header purple", true);
  assert.match(update.overview, /preserving everything/);
});

test("no large mode buttons above composer; dropdown inside it", () => {
  const chat = read("src/components/AgentChat.tsx");
  assert.ok(!chat.includes('role="group" aria-label="Build mode"'),
    "standalone Auto/Plan buttons removed");
  assert.ok(chat.includes("<BuildModeSelect value={buildModePref}"));
  assert.ok(chat.includes("<BuildCreditIndicator />"));
  // Single subtle indicator: no repetitive credit prose around it.
  assert.ok(!chat.includes("credits per build when logged in"));
  assert.ok(!chat.includes("credits when logged in,"));
  const studio = read("src/components/StudioPages.tsx");
  assert.equal(studio.match(/<BuildModeSelect/g).length, 2,
    "New App + workspace composers");
  assert.equal(studio.match(/<BuildCreditIndicator/g).length, 2);
  assert.ok(!studio.includes("5 credits per build · Auto Build"));
  assert.ok(!studio.includes("5 credits per build · creating"));
});

test("dropdown is stable, accessible, keyboard-safe, responsive", () => {
  const s = read("src/components/BuildModeSelect.tsx");
  for (const x of ['aria-haspopup="listbox"', 'role="listbox"',
                   'role="option"', "aria-selected", "Escape",
                   "max-w-[calc(100vw-2rem)]",
                   "onMouseDown={(e) => e.preventDefault()}"])
    assert.ok(s.includes(x), x);
  // Module-level components only (no remount/focus loss, PR #106 lesson).
  assert.ok(s.includes("export const BuildModeSelect"));
  assert.ok(s.includes("export const BuildPlanView"));
});

test("plan card actions: approve, edit, cancel - no code before approval", () => {
  const s = read("src/components/BuildModeSelect.tsx");
  for (const x of ["Approve &amp; Build", "Edit Plan", "Cancel",
                   "Project overview", "Required pages", "Features",
                   "UI design direction", "Technology stack", "Backend",
                   "Database", "Authentication", "Implementation steps",
                   "Update plan", "nothing is built or charged"])
    assert.ok(s.includes(x), x);
  const chat = read("src/components/AgentChat.tsx");
  assert.ok(chat.includes("cancelBuildPlan"));
  assert.ok(chat.includes("editBuildPlan(i, prompt)"));
  assert.ok(chat.includes('planApproved: true'));
  assert.ok(chat.includes('mode: "auto", planApproved: false'));
  const studio = read("src/components/StudioPages.tsx");
  assert.ok(studio.includes('buildMode === "plan" && !planApproved'));
  assert.ok(studio.includes('mode: "plan", planApproved: true'));
});

test("duplicate submissions guarded client and server, request id sent", () => {
  const chat = read("src/components/AgentChat.tsx");
  assert.ok(chat.includes("buildInFlightRef"));
  assert.ok(chat.includes("client_request_id: requestId"));
  assert.ok(chat.includes("build_mode: attempt?.mode"));
  const studio = read("src/components/StudioPages.tsx");
  assert.ok(studio.includes("buildingRef.current"));
  assert.ok(studio.includes("client_request_id: requestId"));
  const backend = read("kodra-core/server/backend.py");
  assert.ok(backend.includes("build_mode_error"));
  assert.ok(backend.includes("client_request_id"));
  const meter = read("kodra-core/server/usage_meter.py");
  assert.ok(meter.includes("duplicate_build"));
});

test("attachments and voice still wired in every build composer", () => {
  const chat = read("src/components/AgentChat.tsx");
  for (const x of ["Open attach menu", "Record voice message",
                   "buildImagesRef", "buildAudioRef"])
    assert.ok(chat.includes(x), x);
  const studio = read("src/components/StudioPages.tsx");
  for (const x of ["Record voice note", "attachWs", "toggleWsVoice",
                   "wsImages", "wsVoice"])
    assert.ok(studio.includes(x), x);
});
