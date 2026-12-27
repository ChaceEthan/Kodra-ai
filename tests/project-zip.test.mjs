import { test } from "node:test";
import assert from "node:assert/strict";

const { createZip, crc32, projectZip, projectSlug, splitProject } =
  await import("../src/projectZip.ts");

// Isaac 2026-12-27: download all code together as one ZIP for VS Code.
test("zip contains split project files and README.md, store-only", () => {
  const zip = projectZip("Le Gourmet", "<!DOCTYPE html><html><body>hi</body></html>");
  const text = new TextDecoder("latin1").decode(zip);
  assert.equal(zip[0], 0x50); // P
  assert.equal(zip[1], 0x4b); // K
  assert.ok(text.includes("index.html"));
  assert.ok(text.includes("styles.css"));
  assert.ok(text.includes("app.js"));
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

const SITE = `<!DOCTYPE html><html><head><title>CineZira</title>
<style>body{margin:0}.card{color:red}</style></head>
<body><h1>CineZira</h1><button>Log in</button>
<script>const x=1;console.log(x)</script>
<script src="https://example.com/lib.js"></script>
</body></html>`;

test("splitProject extracts css/js and links them", () => {
  const f = splitProject(SITE);
  assert.ok(f.stylesCss.includes(".card{color:red}"));
  assert.ok(f.appJs.includes("const x=1"));
  assert.ok(!f.indexHtml.includes(".card{color:red}"));
  assert.ok(f.indexHtml.includes('href="styles.css"'));
  assert.ok(f.indexHtml.includes('src="app.js"'));
  // External scripts stay in index.html, not swallowed into app.js.
  assert.ok(f.indexHtml.includes("example.com/lib.js"));
  assert.equal(f.hasAuth, true);
});

test("zip with login includes SUPABASE.md guide", () => {
  const text = new TextDecoder("latin1").decode(projectZip("CineZira", SITE));
  assert.ok(text.includes("SUPABASE.md"));
  assert.ok(text.includes("service_role"));
  const plain = new TextDecoder("latin1").decode(
    projectZip("Blog", "<html><body>hi</body></html>"));
  assert.ok(!plain.includes("SUPABASE.md"));
});

const { backendFiles, needsBackend } = await import("../src/projectZip.ts");

test("zip with cart/login includes backend scaffold", () => {
  const shop = "<html><body><button>Log in</button>Cart checkout order</body></html>";
  assert.equal(needsBackend(shop), true);
  assert.equal(needsBackend("<html><body>About me</body></html>"), false);
  const text = new TextDecoder("latin1").decode(projectZip("TechNova", shop));
  for (const name of ["server/index.js", "server/package.json",
    "server/.env.example", "supabase/schema.sql"]) {
    assert.ok(text.includes(name), name);
  }
  assert.ok(text.includes("/api/orders"));
  assert.ok(text.includes("row level security"));
  assert.ok(text.includes("never commit"));
  const plain = new TextDecoder("latin1").decode(
    projectZip("Blog", "<html><body>hi</body></html>"));
  assert.ok(!plain.includes("server/index.js"));
  assert.ok(backendFiles("TechNova").length >= 4);
});

test("phase06 generated backend files go in zip; static gets none", () => {
  const backend = { needed: true, files: {
    "server/index.js": "// generated api /api/students",
    "server/openapi.json": "{}",
    "supabase/schema.sql": "create policy tenant_isolation",
    "supabase/migrations/001_init.sql": "-- migration",
  } };
  const text = new TextDecoder("latin1").decode(
    projectZip("School", "<html><body>Log in dashboard</body></html>", backend));
  for (const name of ["server/index.js", "server/openapi.json",
    "supabase/migrations/001_init.sql"]) assert.ok(text.includes(name), name);
  assert.ok(text.includes("tenant_isolation"));
  const staticText = new TextDecoder("latin1").decode(
    projectZip("Biz", "<html><body>Log in cart checkout</body></html>",
      { needed: false, files: {} }));
  assert.ok(!staticText.includes("server/index.js"));
});

const { deployFiles } = await import("../src/projectZip.ts");

test("phase08 deploy configs in zip; docker only with backend", () => {
  const shop = "<html><body><button>Log in</button>Cart checkout order</body></html>";
  const text = new TextDecoder("latin1").decode(projectZip("TechNova", shop));
  for (const name of ["render.yaml", "vercel.json", "netlify.toml",
    "DEPLOY.md", "Dockerfile", "docker-compose.yml"]) {
    assert.ok(text.includes(name), name);
  }
  assert.ok(text.includes("technova-api"));
  assert.ok(text.includes("YOUR OWN hosting"));
  assert.ok(!text.includes("onrender.com"));
  const plain = new TextDecoder("latin1").decode(
    projectZip("Blog", "<html><body>hi</body></html>",
      { needed: false, files: {} }));
  assert.ok(plain.includes("render.yaml"));
  assert.ok(plain.includes("DEPLOY.md"));
  assert.ok(!plain.includes("Dockerfile"));
  assert.ok(!plain.includes("docker-compose.yml"));
  const files = deployFiles("My Shop", false);
  const vercel = files.find((f) => f.name === "vercel.json");
  assert.equal(JSON.parse(vercel.content).cleanUrls, true);
});
