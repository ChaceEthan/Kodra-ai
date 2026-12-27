import { test } from "node:test";
import assert from "node:assert/strict";

const { attachmentKind, validateAttachment, textAttachmentContext,
        imageAttachmentContext, listZipEntries, zipAttachmentContext,
        isValidReferenceUrl, imagePayloads } =
  await import("../src/attachments.ts");
const { validateImageAttachments, hasImageAttachments } =
  await import("../server-utils.ts");
const { blueprintFromPrompt, resolveBuildModePref, BUILD_CREDIT_COST } =
  await import("../src/buildPlan.ts");

// PR #90: SkillNova marketplace must not become school management
// in the plan card either.
test("marketplace blueprint, not school/church management", () => {
  const bp = blueprintFromPrompt(
    "Build SkillNova Digital, a digital services marketplace " +
    "selling website development, school management software and " +
    "church management software, with catalogue, cart, checkout, " +
    "customer accounts and admin dashboard");
  assert.equal(bp.appType, "Digital services marketplace");
  assert.ok(bp.pages.includes("Services Catalog"));
  assert.ok(!bp.pages.includes("Students"));
  assert.ok(!bp.pages.includes("Members"));
  assert.equal(bp.auth.included, true);
  assert.ok(bp.roles.includes("customer"));
  assert.ok(bp.agents.includes("Database"));
});

test("auto build is the default preference", () => {
  assert.equal(resolveBuildModePref(null), "auto");
  assert.equal(resolveBuildModePref("plan"), "plan");
  assert.equal(resolveBuildModePref("junk"), "auto");
  assert.equal(BUILD_CREDIT_COST, 5);
});

test("attachment validation is honest about unsupported files", () => {
  assert.equal(attachmentKind("notes.md", "text/markdown"), "text");
  assert.equal(attachmentKind("shot.png", "image/png"), "image");
  assert.equal(attachmentKind("app.zip", "application/zip"), "zip");
  assert.match(validateAttachment("spec.pdf", "application/pdf", 100, 0),
               /can't read this file type/);
  assert.match(validateAttachment("big.txt", "text/plain", 3_000_000, 0),
               /larger than 2 MB/);
  assert.equal(validateAttachment("a.csv", "text/csv", 100, 0), null);
  assert.match(textAttachmentContext("a.txt", "x".repeat(9000)),
               /truncated for context/);
  assert.match(imageAttachmentContext("design.png"),
               /read the attached image/);
  // PR #91 vision limits: png/jpg/webp, max 3, 4 MB.
  assert.equal(validateAttachment("s.png", "image/png", 3_000_000, 0, 0), null);
  assert.match(validateAttachment("s.png", "image/png", 5_000_000, 0, 0),
               /larger than 4 MB/);
  assert.match(validateAttachment("s.gif", "image/gif", 100, 0, 0),
               /only PNG, JPG or WebP/);
  assert.match(validateAttachment("s.png", "image/png", 100, 3, 3),
               /at most 3 images/);
  assert.deepEqual(imagePayloads([
    { kind: "image", name: "s.png", mimeType: "image/png", imageData: "AAA" },
    { kind: "text", name: "a.txt" },
  ]), [{ name: "s.png", mime_type: "image/png", data: "AAA" }]);
  assert.equal(isValidReferenceUrl("https://example.com"), true);
  assert.equal(isValidReferenceUrl("javascript:alert(1)"), false);
});

test("zip listing reads central directory, rejects traversal", () => {
  // Minimal stored ZIP built by hand: one entry "index.html".
  const name = new TextEncoder().encode("index.html");
  const evil = new TextEncoder().encode("../evil.txt");
  const local = (n) => {
    const b = new Uint8Array(30 + n.length);
    const v = new DataView(b.buffer);
    v.setUint32(0, 0x04034b50, true);
    v.setUint16(26, n.length, true);
    b.set(n, 30);
    return b;
  };
  const central = (n, offset) => {
    const b = new Uint8Array(46 + n.length);
    const v = new DataView(b.buffer);
    v.setUint32(0, 0x02014b50, true);
    v.setUint16(28, n.length, true);
    v.setUint32(42, offset, true);
    b.set(n, 46);
    return b;
  };
  const l1 = local(name), l2 = local(evil);
  const c1 = central(name, 0), c2 = central(evil, l1.length);
  const cdOffset = l1.length + l2.length;
  const eocd = new Uint8Array(22);
  const ev = new DataView(eocd.buffer);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, 2, true);
  ev.setUint16(10, 2, true);
  ev.setUint32(12, c1.length + c2.length, true);
  ev.setUint32(16, cdOffset, true);
  const all = new Uint8Array(cdOffset + c1.length + c2.length + 22);
  all.set(l1, 0); all.set(l2, l1.length);
  all.set(c1, cdOffset); all.set(c2, cdOffset + c1.length);
  all.set(eocd, cdOffset + c1.length + c2.length);
  assert.deepEqual(listZipEntries(all.buffer), ["index.html"]);
  assert.deepEqual(listZipEntries(new ArrayBuffer(10)), []);
  assert.match(zipAttachmentContext("x.zip", []), /could not list/);
});

test("gateway image validation mirrors backend vision rules", () => {
  const png = { name: "s.png", mime_type: "image/png", data: "iVBORw0KGgo=" };
  assert.equal(validateImageAttachments({ images: [png] }), null);
  assert.equal(validateImageAttachments({}), null);
  assert.equal(hasImageAttachments({ images: [png] }), true);
  assert.equal(hasImageAttachments({ images: [] }), false);
  assert.match(validateImageAttachments({ images: [png, png, png, png] }),
               /at most 3 images/);
  assert.match(validateImageAttachments(
    { images: [{ name: "a.gif", mime_type: "image/gif", data: "AAA" }] }),
    /only PNG, JPG or WebP/);
  assert.match(validateImageAttachments(
    { images: [{ name: "a.png", mime_type: "image/png", data: "!!!" }] }),
    /malformed/);
  assert.match(validateImageAttachments(
    { images: [{ name: "a.png", mime_type: "image/png",
                 data: "A".repeat(6_000_000) }] }),
    /larger than 4 MB/);
});
