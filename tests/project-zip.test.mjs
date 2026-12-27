import { test } from "node:test";
import assert from "node:assert/strict";

const { createZip, crc32, projectZip, projectSlug } =
  await import("../src/projectZip.ts");

// Isaac 2026-12-27: download all code together as one ZIP for VS Code.
test("zip contains index.html and README.md, store-only", () => {
  const zip = projectZip("Le Gourmet", "<!DOCTYPE html><html><body>hi</body></html>");
  const text = new TextDecoder("latin1").decode(zip);
  assert.equal(zip[0], 0x50); // P
  assert.equal(zip[1], 0x4b); // K
  assert.ok(text.includes("index.html"));
  assert.ok(text.includes("README.md"));
  assert.ok(text.includes("VS Code"));
  // End-of-central-directory record present.
  assert.ok(text.includes("PK\x05\x06"));
});

test("crc32 matches the standard check value", () => {
  assert.equal(crc32(new TextEncoder().encode("123456789")), 0xcbf43926);
});

test("slug is filename-safe", () => {
  assert.equal(projectSlug("Le Gourmet Artisanal!"), "le-gourmet-artisanal");
  assert.equal(projectSlug("!!!"), "kodra-project");
  assert.ok(createZip([{ name: "a.txt", content: "x" }]).length > 22);
});
