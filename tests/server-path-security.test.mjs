import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";

// Run via `node --import tsx/esm --test ...` (see package.json test:server)
// so this TypeScript import resolves without a separate build step.
const { resolveWithinRoot, isDotPath, exceedsFileSizeLimit } = await import("../server-utils.ts");

const ROOT = path.resolve("kodra-core");

test("allows a normal nested path", () => {
  const result = resolveWithinRoot(ROOT, "model/gpt_model.py");
  assert.equal(result, path.join(ROOT, "model", "gpt_model.py"));
});

test("allows the root itself", () => {
  const result = resolveWithinRoot(ROOT, ".");
  assert.equal(result, ROOT);
});

test("rejects simple ../ traversal", () => {
  const result = resolveWithinRoot(ROOT, "../package.json");
  assert.equal(result, null);
});

test("rejects deep ../ traversal to an absolute-looking target", () => {
  const result = resolveWithinRoot(ROOT, "../../../../etc/passwd");
  assert.equal(result, null);
});

test("rejects an absolute path outside the root", () => {
  const result = resolveWithinRoot(ROOT, path.resolve("package.json"));
  assert.equal(result, null);
});

test("rejects a sibling directory that string-prefixes the root name", () => {
  // e.g. root ".../kodra-core" vs sibling ".../kodra-core-secrets/x.txt"
  const siblingAbsolute = ROOT + "-secrets" + path.sep + "x.txt";
  const result = resolveWithinRoot(ROOT, siblingAbsolute);
  assert.equal(result, null);
});

test("rejects encoded traversal that still resolves outside after decoding", () => {
  const decoded = decodeURIComponent("..%2F..%2Fpackage.json");
  const result = resolveWithinRoot(ROOT, decoded);
  assert.equal(result, null);
});

test("rejects a symlink inside the root that points outside it", async (t) => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "kodra-root-"));
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), "kodra-outside-"));
  try {
    fs.writeFileSync(path.join(outside, "secret.txt"), "top secret");
    try {
      fs.symlinkSync(outside, path.join(tmp, "link"), "junction");
    } catch {
      t.skip("symlink creation not permitted on this machine");
      return;
    }
    assert.equal(resolveWithinRoot(tmp, "link/secret.txt"), null);
    // A normal file inside the root is still allowed.
    fs.writeFileSync(path.join(tmp, "ok.txt"), "ok");
    assert.equal(resolveWithinRoot(tmp, "ok.txt"), path.join(tmp, "ok.txt"));
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});

test("isDotPath flags dotfiles and dot-directories", () => {
  assert.equal(isDotPath(".env"), true);
  assert.equal(isDotPath(".git/config"), true);
  assert.equal(isDotPath("configs/.env.local"), true);
  assert.equal(isDotPath("model/gpt_model.py"), false);
  assert.equal(isDotPath("./model/gpt_model.py"), false);
});

test("exceedsFileSizeLimit enforces the 1 MiB cap", () => {
  assert.equal(exceedsFileSizeLimit(1024), false);
  assert.equal(exceedsFileSizeLimit(1024 * 1024), false);
  assert.equal(exceedsFileSizeLimit(1024 * 1024 + 1), true);
});
