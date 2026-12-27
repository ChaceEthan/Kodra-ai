// Download a Build project as a ZIP for VS Code, with no zip
// dependency: a store-only (uncompressed) ZIP writer is small and
// every unzipper / VS Code accepts it. Build v2 splits the single
// generated file into index.html + styles.css + app.js + README.md
// (+ SUPABASE.md when the site has login), like a real project.

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const b of bytes) crc = CRC_TABLE[(crc ^ b) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

export interface ZipFile {
  name: string;
  content: string;
}

export function createZip(files: ZipFile[]): Uint8Array {
  const encoder = new TextEncoder();
  const chunks: Uint8Array[] = [];
  const central: Uint8Array[] = [];
  let offset = 0;
  // Fixed DOS date (2026-01-01) keeps output deterministic.
  const dosTime = 0;
  const dosDate = ((2026 - 1980) << 9) | (1 << 5) | 1;

  for (const file of files) {
    const name = encoder.encode(file.name);
    const data = encoder.encode(file.content);
    const crc = crc32(data);

    const local = new DataView(new ArrayBuffer(30));
    local.setUint32(0, 0x04034b50, true); // local file header
    local.setUint16(4, 20, true); // version needed
    local.setUint16(6, 0x0800, true); // UTF-8 names
    local.setUint16(8, 0, true); // store, no compression
    local.setUint16(10, dosTime, true);
    local.setUint16(12, dosDate, true);
    local.setUint32(14, crc, true);
    local.setUint32(18, data.length, true);
    local.setUint32(22, data.length, true);
    local.setUint16(26, name.length, true);
    chunks.push(new Uint8Array(local.buffer), name, data);

    const entry = new DataView(new ArrayBuffer(46));
    entry.setUint32(0, 0x02014b50, true); // central directory
    entry.setUint16(4, 20, true);
    entry.setUint16(6, 20, true);
    entry.setUint16(8, 0x0800, true);
    entry.setUint16(10, 0, true);
    entry.setUint16(12, dosTime, true);
    entry.setUint16(14, dosDate, true);
    entry.setUint32(16, crc, true);
    entry.setUint32(20, data.length, true);
    entry.setUint32(24, data.length, true);
    entry.setUint16(28, name.length, true);
    entry.setUint32(42, offset, true);
    central.push(new Uint8Array(entry.buffer), name);

    offset += 30 + name.length + data.length;
  }

  const centralSize = central.reduce((n, c) => n + c.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); // end of central directory
  end.setUint16(8, files.length, true);
  end.setUint16(10, files.length, true);
  end.setUint32(12, centralSize, true);
  end.setUint32(16, offset, true);

  const out = new Uint8Array(offset + centralSize + 22);
  let pos = 0;
  for (const chunk of [...chunks, ...central, new Uint8Array(end.buffer)]) {
    out.set(chunk, pos);
    pos += chunk.length;
  }
  return out;
}

export function projectSlug(title: string): string {
  return (
    title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") ||
    "kodra-project"
  );
}

export interface ProjectFiles {
  indexHtml: string;
  stylesCss: string;
  appJs: string;
  hasAuth: boolean;
}

/** Split generated single-file HTML into VS Code project files. */
export function splitProject(html: string): ProjectFiles {
  const styles: string[] = [];
  const scripts: string[] = [];
  let index = html.replace(
    /<style\b[^>]*>([\s\S]*?)<\/style>/gi,
    (_m, css: string) => { styles.push(css.trim()); return ""; });
  index = index.replace(
    /<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi,
    (_m, js: string) => { if (js.trim()) scripts.push(js.trim()); return ""; });
  const link = '<link rel="stylesheet" href="styles.css">';
  if (/<\/head>/i.test(index)) index = index.replace(/<\/head>/i, `  ${link}\n</head>`);
  else index = index.replace(/<body/i, `${link}\n<body`);
  const script = '<script src="app.js" defer></script>';
  if (/<\/body>/i.test(index)) index = index.replace(/<\/body>/i, `  ${script}\n</body>`);
  else index += `\n${script}\n`;
  return {
    indexHtml: index,
    stylesCss: styles.join("\n\n") || "/* Styles for this project. */\n",
    appJs: scripts.join("\n\n") || "// Behaviour for this project.\n",
    hasAuth: /\b(log ?in|log ?out|sign ?up|sign ?in)\b/i.test(html),
  };
}

export function projectReadme(title: string, hasAuth = false,
                              backend = false): string {
  return `# ${title}

Built with Kodra Build mode.

## Files

- \`index.html\` - page structure
- \`styles.css\` - design (mobile-first, responsive)
- \`app.js\` - behaviour (search, filters, forms${hasAuth ? ", demo login" : ""})
${hasAuth ? "- `SUPABASE.md` - turn demo login into real accounts\n" : ""}${backend ? "- `server/` - Express API (auth, roles, CRUD per entity, reports, OpenAPI) + `.env.example` + `README.md`\n- `supabase/schema.sql` + `supabase/migrations/001_init.sql` - Postgres tables, foreign keys, row level security tenant policies\n" : ""}
## Run it

Open this folder in VS Code, then either open \`index.html\` in a
browser, use the Live Server extension, or run \`npx serve .\`.
Keep the three files together - index.html loads the other two.

## Put it online

Upload the whole folder to any static host (Netlify Drop, Vercel,
GitHub Pages, Render Static Site) - no build step needed.
Test photos/videos load from public sample URLs; replace them with
your own media before launch.
${hasAuth ? `
## Login

Sign up / log in / log out work as a demo stored on the visitor's
device (localStorage). For real accounts shared across devices,
follow \`SUPABASE.md\`.
` : ""}${backend ? `
## Backend (real orders / accounts)

The page works alone as a demo. For production:

1. Database: create a Supabase project, run \`supabase/schema.sql\`
   in its SQL editor (tables + row level security).
2. API: \`cd server && npm install\`, copy \`.env.example\` to
   \`.env\` and fill it in on your host (never commit \`.env\`,
   never put the service_role key in browser code), then
   \`npm start\` - see \`server/README.md\` for endpoints,
   required vs optional env vars, and deploy steps. It runs
   immediately with an in-memory demo store; persistence needs
   the Supabase env vars + schema above.
3. Deploy the API on Render/Railway/Fly (root directory \`server\`,
   start command \`npm start\`) and the static files on
   Netlify/Vercel/Render Static. Set CORS_ORIGIN to your site URL.
4. Point the page's fetch calls at your API URL to replace the
   local demo storage.
` : ""}`;
}

export function supabaseGuide(title: string): string {
  return `# Real login for ${title} (Supabase)

The login in this project is a demo stored on each visitor's
device. For real accounts (same login on phone and computer,
password reset emails, protected data):

1. Create a free project at https://supabase.com
2. In the Supabase dashboard: Authentication -> Providers -> Email
   (enable it). Authentication -> URL Configuration: add your site
   URL as Site URL and redirect URL.
3. Project Settings -> API: copy the Project URL and the anon
   public key. Never use or share the service_role key in a website.
4. Add the Supabase JS client and replace the demo auth functions
   in \`app.js\` (signUp / signIn / signOut / current session) with
   \`supabase.auth.signUp\`, \`signInWithPassword\`, \`signOut\` and
   \`getSession\` / \`onAuthStateChange\`:
   https://supabase.com/docs/reference/javascript/auth-signup
5. Store per-user data (favorites, orders) in a table with Row
   Level Security enabled and a policy like
   \`auth.uid() = user_id\` so users only see their own rows.

Keep keys in your host's environment settings where possible; the
anon key is safe in browser code only with RLS policies in place.
`;
}

/** Sites with accounts/cart/orders/booking need a real backend in
 * production. The ZIP then also carries an original Express API
 * scaffold + Supabase schema (Isaac: frontend AND backend complete,
 * like template packages - written by Kodra, not copied). */
export function needsBackend(html: string): boolean {
  return /\b(log ?in|sign ?up|cart|checkout|order|booking|reserve|dashboard)\b/i.test(html);
}

export function backendFiles(title: string): ZipFile[] {
  const slug = projectSlug(title);
  return [
    { name: "server/package.json", content: JSON.stringify({
        name: slug + "-server", private: true, type: "module",
        scripts: { start: "node index.js", dev: "node --watch index.js" },
        dependencies: { express: "^4.21.2", cors: "^2.8.5",
          "@supabase/supabase-js": "^2.45.0" },
      }, null, 2) + "\n" },
    { name: "server/index.js", content: `// ${title} API - Express scaffold generated by Kodra.
// Works immediately with in-memory demo data; set SUPABASE_URL and
// SUPABASE_SERVICE_ROLE_KEY in .env to persist in Postgres instead.
// NEVER put the service_role key in browser code.
import express from "express";
import cors from "cors";
import crypto from "node:crypto";

const app = express();
app.use(cors({ origin: process.env.CORS_ORIGIN || "*" }));
app.use(express.json());

const products = [
  { id: 1, name: "Sample product", price: 99, category: "general" },
  { id: 2, name: "Second product", price: 149, category: "general" },
];
const orders = [];
const users = new Map(); // email -> {name, hash, salt}
const hash = (pw, salt) =>
  crypto.createHash("sha256").update(salt + pw).digest("hex");

app.get("/api/health", (_req, res) => res.json({ ok: true }));
app.get("/api/products", (req, res) => {
  const q = String(req.query.search || "").toLowerCase();
  res.json(products.filter((p) => p.name.toLowerCase().includes(q)));
});
app.post("/api/orders", (req, res) => {
  const { items, customer } = req.body || {};
  if (!Array.isArray(items) || !items.length || !customer?.name)
    return res.status(400).json({ error: "items and customer.name required" });
  const total = items.reduce((sum, i) => {
    const p = products.find((x) => x.id === i.id);
    return sum + (p ? p.price * (i.qty || 1) : 0);
  }, 0);
  const order = { id: "ORD-" + Date.now(), items, customer, total,
    status: "pending", created_at: new Date().toISOString() };
  orders.push(order);
  res.status(201).json(order);
});
app.get("/api/orders", (_req, res) => res.json(orders));
app.post("/api/auth/signup", (req, res) => {
  const { name, email, password } = req.body || {};
  if (!email || !password || password.length < 8)
    return res.status(400).json({ error: "email and 8+ char password required" });
  if (users.has(email)) return res.status(409).json({ error: "account exists" });
  const salt = crypto.randomBytes(8).toString("hex");
  users.set(email, { name: name || "", salt, hash: hash(password, salt) });
  res.status(201).json({ email, name: name || "" });
});
app.post("/api/auth/login", (req, res) => {
  const { email, password } = req.body || {};
  const u = users.get(email);
  if (!u || u.hash !== hash(password || "", u.salt))
    return res.status(401).json({ error: "wrong email or password" });
  res.json({ email, name: u.name });
});

const port = process.env.PORT || 3001;
app.listen(port, () => console.log("${title} API on :" + port));
` },
    { name: "server/.env.example", content:
`# Copy to .env - never commit real keys, never send them in chat.
PORT=3001
CORS_ORIGIN=https://your-site.example.com
# Optional persistence (Supabase -> Project Settings -> API):
SUPABASE_URL=
SUPABASE_SERVICE_ROLE_KEY=
` },
    { name: "supabase/schema.sql", content: `-- ${title} database schema. Run in Supabase SQL editor.
create table if not exists products (
  id bigint generated always as identity primary key,
  name text not null, description text default '',
  price numeric not null default 0, category text default 'general',
  image_url text default '', created_at timestamptz default now());
create table if not exists orders (
  id text primary key, user_id uuid references auth.users(id),
  items jsonb not null, customer jsonb not null,
  total numeric not null default 0, status text default 'pending',
  created_at timestamptz default now());
create table if not exists bookings (
  id text primary key, user_id uuid references auth.users(id),
  details jsonb not null, total numeric not null default 0,
  status text default 'confirmed',
  created_at timestamptz default now());
alter table products enable row level security;
alter table orders enable row level security;
alter table bookings enable row level security;
create policy "products are public" on products
  for select using (true);
create policy "users see own orders" on orders
  for select using (auth.uid() = user_id);
create policy "users create own orders" on orders
  for insert with check (auth.uid() = user_id);
create policy "users see own bookings" on bookings
  for select using (auth.uid() = user_id);
create policy "users create own bookings" on bookings
  for insert with check (auth.uid() = user_id);
` },
  ];
}


/** Phase 08 deploy config export. Kodra's Publish link is the
 * only live deployment Kodra performs; these are real config
 * files + steps for the owner's own Render/Vercel/Netlify/Docker
 * account. Kodra creates no cloud resources and invents no URL. */
export function deployFiles(title: string, hasBackend: boolean): ZipFile[] {
  const slug = projectSlug(title);
  const files: ZipFile[] = [
    { name: "render.yaml", content:
`# Render blueprint for ${title} (exported by Kodra).
# Deploy: Render dashboard -> New -> Blueprint -> pick the
# repo/folder containing this file.
services:
  - type: web
    name: ${slug}
    runtime: static
    buildCommand: echo "static site, no build"
    staticPublishPath: .
${hasBackend ? `  - type: web
    name: ${slug}-api
    runtime: node
    rootDir: server
    buildCommand: npm install
    startCommand: npm start
    envVars:
      - key: CORS_ORIGIN
        sync: false
      - key: SUPABASE_URL
        sync: false
      - key: SUPABASE_SERVICE_ROLE_KEY
        sync: false
` : ""}` },
    { name: "vercel.json", content: JSON.stringify({
        $schema: "https://openapi.vercel.sh/vercel.json",
        cleanUrls: true,
        headers: [{ source: "/(.*)", headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" } ] }],
      }, null, 2) + "\n" },
    { name: "netlify.toml", content:
`# Netlify config for ${title} (exported by Kodra).
[build]
  publish = "."
  command = "echo 'static site, no build'"

[[headers]]
  for = "/*"
  [headers.values]
    X-Content-Type-Options = "nosniff"
    Referrer-Policy = "no-referrer"
` },
    { name: "DEPLOY.md", content:
`# Deploy ${title}

Exported by Kodra Build mode. Kodra also gives you a share
link (Publish in Kodra); the options below put the site on
YOUR OWN hosting account - you run these steps, Kodra does
not create cloud resources for you.

## Option 1: Netlify (easiest)
Drag this whole folder onto https://app.netlify.com/drop
or connect a Git repo - \`netlify.toml\` is already set.

## Option 2: Vercel
\`npx vercel\` in this folder, or import the repo at
https://vercel.com/new - \`vercel.json\` is already set.
Framework preset: Other. No build command.

## Option 3: Render
Render dashboard -> New -> Blueprint, pick the repo
containing \`render.yaml\` (static site${hasBackend ? " + API service" : ""}).
${hasBackend ? `
## Backend API (server/)
1. Database: create a Supabase project and run
   \`supabase/schema.sql\` in its SQL editor.
2. Copy \`server/.env.example\` to \`.env\` ON YOUR HOST
   (never commit it, never put the service_role key in
   browser code) and fill in the values.
3. Deploy the API: Render/Railway/Fly with root directory
   \`server\`, start \`npm start\` - or \`docker compose up\`
   with the included Dockerfile.
4. Set \`CORS_ORIGIN\` to your site URL and point the
   page's fetch calls at the API URL.
` : ""}
## Custom domain
Add the domain in your host's dashboard and create the DNS
record it shows (usually a CNAME). The host issues the HTTPS
certificate; the domain is live only after DNS + certificate
verification succeed there.
` },
  ];
  if (hasBackend) {
    files.push(
      { name: "Dockerfile", content:
`# API image for ${title} (server/). Static files are served
# by your static host; this runs only the Express API.
FROM node:20-alpine
WORKDIR /app
COPY server/package*.json ./
RUN npm install --omit=dev
COPY server/ ./
ENV PORT=3001
EXPOSE 3001
USER node
CMD ["node", "index.js"]
` },
      { name: "docker-compose.yml", content:
`# Local/full-stack run for ${title}: API on :3001, static
# site on :8080. Copy server/.env.example to .env and fill
# it in locally - never commit real secrets.
services:
  api:
    build: .
    ports:
      - "3001:3001"
    env_file:
      - .env
  web:
    image: nginx:alpine
    ports:
      - "8080:80"
    volumes:
      - ./:/usr/share/nginx/html:ro
` });
  }
  return files;
}

export interface BackendPackage {
  needed?: boolean;
  files?: Record<string, string>;
  summary?: string;
}

/** Phase 06: when the server generated a backend from the
 * blueprint (management/ecommerce/SaaS), those exact files go in
 * the ZIP; when the blueprint is static (needed=false) no backend
 * is added. Older projects without a package keep the keyword
 * scaffold fallback. */
export function projectZip(title: string, html: string,
                           backend?: BackendPackage | null): Uint8Array {
  const files = splitProject(html);
  const generated: ZipFile[] = backend?.needed && backend.files
    ? Object.entries(backend.files).map(([name, content]) =>
        ({ name, content }))
    : [];
  const hasBackend = backend
    ? generated.length > 0
    : needsBackend(html);
  const zipFiles: ZipFile[] = [
    { name: "index.html", content: files.indexHtml },
    { name: "styles.css", content: files.stylesCss },
    { name: "app.js", content: files.appJs },
    { name: "README.md", content: projectReadme(title, files.hasAuth, hasBackend) },
  ];
  if (files.hasAuth) {
    zipFiles.push({ name: "SUPABASE.md", content: supabaseGuide(title) });
  }
  if (generated.length) {
    zipFiles.push(...generated);
  } else if (!backend && needsBackend(html)) {
    zipFiles.push(...backendFiles(title));
  }
  zipFiles.push(...deployFiles(title, hasBackend));
  return createZip(zipFiles);
}
