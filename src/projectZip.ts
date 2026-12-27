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

export function projectReadme(title: string, hasAuth = false): string {
  return `# ${title}

Built with Kodra Build mode.

## Files

- \`index.html\` - page structure
- \`styles.css\` - design (mobile-first, responsive)
- \`app.js\` - behaviour (search, filters, forms${hasAuth ? ", demo login" : ""})
${hasAuth ? "- `SUPABASE.md` - turn demo login into real accounts\n" : ""}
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

export function projectZip(title: string, html: string): Uint8Array {
  const files = splitProject(html);
  const zipFiles: ZipFile[] = [
    { name: "index.html", content: files.indexHtml },
    { name: "styles.css", content: files.stylesCss },
    { name: "app.js", content: files.appJs },
    { name: "README.md", content: projectReadme(title, files.hasAuth) },
  ];
  if (files.hasAuth) {
    zipFiles.push({ name: "SUPABASE.md", content: supabaseGuide(title) });
  }
  return createZip(zipFiles);
}
