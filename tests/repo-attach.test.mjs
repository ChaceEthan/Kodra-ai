import assert from "node:assert/strict";
import test from "node:test";
import {
  fixTargetMismatch,
  isValidRepo,
  normalizeRepo,
  repoFromPrUrl,
  sameRepo,
} from "../src/repoAttach.ts";

test("repo validation requires owner/name, never a bare guess", () => {
  assert.equal(isValidRepo("ChaceEthan/nexapaywallet-backend"), true);
  assert.equal(isValidRepo("nexapaywallet-backend"), false);
  assert.equal(isValidRepo(""), false);
  assert.equal(normalizeRepo(" https://github.com/ChaceEthan/Kodra-ai.git "), "ChaceEthan/Kodra-ai");
});

test("PR url repo extraction", () => {
  assert.equal(
    repoFromPrUrl("https://github.com/ChaceEthan/nexapaywallet-backend/pull/1"),
    "ChaceEthan/nexapaywallet-backend",
  );
  assert.equal(repoFromPrUrl(null), null);
  assert.equal(repoFromPrUrl("https://example.com/x"), null);
});

test("job/PR repo must match the chip the user sent", () => {
  assert.equal(
    fixTargetMismatch("ChaceEthan/nexapaywallet-backend", "ChaceEthan/nexapaywallet-backend",
      "https://github.com/ChaceEthan/nexapaywallet-backend/pull/1"),
    null,
  );
  assert.match(
    fixTargetMismatch("ChaceEthan/Kodra-ai", "ChaceEthan/nexapaywallet-backend"),
    /not the ChaceEthan\/Kodra-ai you selected/,
  );
  assert.match(
    fixTargetMismatch("ChaceEthan/Kodra-ai", "ChaceEthan/Kodra-ai",
      "https://github.com/ChaceEthan/zira-movies/pull/2"),
    /pull request is in ChaceEthan\/zira-movies/,
  );
  assert.equal(sameRepo("chaceethan/kodra-ai", "ChaceEthan/Kodra-ai"), true);
});
