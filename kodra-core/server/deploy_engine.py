"""Phase 08: preview/export/deploy support, honest scope.

Kodra's own publish link (/p/<slug>) is the only live deployment
Kodra performs today. Render/Vercel/Netlify/Docker are CONFIG
EXPORTS inside the project ZIP: real, valid config files plus
step-by-step instructions the owner runs on their own account.
Kodra does not create cloud resources, does not hold provider
credentials, and never invents a live URL. Other providers are
not integrated and are labelled as such in the admin catalog.

Also here: visual quick-edit (title + brand colour applied to the
real source), edit/import validation (size limit + secret scan,
never echoing a secret value), and project dashboard record
operations (duplicate / rename / archive) as pure functions so
they are unit-testable without HTTP.
"""
import copy
import html as _html
import re
import time
import uuid
from typing import Any, Dict, List, Optional

MAX_IMPORT_BYTES = 1_000_000        # 1 MB single .html import
MAX_EDIT_CHARS = 1_000_000

_SECRET_RE = re.compile(
    r"sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|"
    r"(?:api[_-]?key|secret|password)\s*[:=]\s*['\"][^'\"]{12,}['\"]",
    re.I)
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def contains_secret(doc: str) -> bool:
    return bool(_SECRET_RE.search(doc or ""))


def validate_import(filename: str, doc: str) -> List[str]:
    """Problems blocking an .html import (empty list = accept).
    Imported code is never executed server-side; it only ever
    renders in the sandboxed preview / published-site CSP."""
    problems = []
    name = (filename or "").lower()
    if not name.endswith((".html", ".htm")):
        problems.append("Only .html files can be imported.")
    if not doc or not doc.strip():
        problems.append("The file is empty.")
        return problems
    if len(doc.encode("utf-8", "ignore")) > MAX_IMPORT_BYTES:
        problems.append(
            "File is larger than 1 MB - import a single HTML file "
            "under 1 MB.")
    if "<html" not in doc.lower() and "<body" not in doc.lower() \
            and "<!doctype" not in doc.lower():
        problems.append("That does not look like an HTML document.")
    if contains_secret(doc):
        # Never echo the value; tell the owner to remove + rotate.
        problems.append(
            "The file contains a credential-looking value. Remove "
            "it, rotate that secret, then import again.")
    return problems


def validate_edit(doc: str) -> List[str]:
    """Cheap hard blocks for a code-editor save. QA critical
    failures are checked separately by the caller."""
    problems = []
    if not doc or not doc.strip():
        problems.append("The HTML is empty.")
        return problems
    if len(doc) > MAX_EDIT_CHARS:
        problems.append("HTML is larger than 1 MB.")
    if contains_secret(doc):
        problems.append(
            "A credential-looking value is in the code. Remove it "
            "and rotate that secret - secrets never belong in a "
            "web page.")
    return problems


def apply_visual_edit(doc: str, title: Optional[str] = None,
                      brand_color: Optional[str] = None) -> str:
    """Apply title / brand colour to the real source HTML.

    Title: replaces <title> (inserted if missing) and the first
    <h1> text when it is plain text. Brand colour: sets the
    --brand/--primary/--accent CSS variables when the design
    uses them, otherwise injects a :root override style block
    that also recolours links/buttons using var(--brand)."""
    out = doc or ""
    if title and title.strip():
        safe = _html.escape(title.strip()[:120])
        if re.search(r"<title>.*?</title>", out, re.I | re.S):
            out = re.sub(r"<title>.*?</title>",
                         "<title>%s</title>" % safe, out,
                         count=1, flags=re.I | re.S)
        elif re.search(r"</head>", out, re.I):
            out = re.sub(r"</head>", "<title>%s</title></head>" % safe,
                         out, count=1, flags=re.I)
        # First plain-text <h1> follows the new title.
        out = re.sub(r"(<h1\b[^>]*>)[^<]{1,120}(</h1>)",
                     r"\g<1>%s\g<2>" % safe, out, count=1, flags=re.I)
    if brand_color and _HEX_RE.match(brand_color.strip()):
        color = brand_color.strip().lower()
        changed = False
        for var in ("--brand", "--primary", "--accent"):
            pat = re.compile(re.escape(var) + r"\s*:\s*[^;}]+")
            if pat.search(out):
                out = pat.sub("%s:%s" % (var, color), out)
                changed = True
        if not changed:
            style = ("<style>:root{--brand:%s;--primary:%s}"
                     "a{color:var(--brand)}"
                     "button{background:var(--brand)}</style>"
                     % (color, color))
            if re.search(r"</head>", out, re.I):
                out = re.sub(r"</head>", style + "</head>", out,
                             count=1, flags=re.I)
            else:
                out = style + out
    return out


# --- project dashboard record operations (pure) -------------------

def duplicate_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """A copy is a new unpublished project; versions/memory carry
    over, the public slug never does (no shared live link)."""
    now = time.time()
    out = copy.deepcopy(record)
    out["id"] = uuid.uuid4().hex
    out["title"] = ((record.get("title") or "My Kodra project")
                    + " copy")[:120]
    out["published"] = False
    out["public_slug"] = None
    out["archived"] = False
    out["deleted_at"] = None
    out["created_at"] = now
    out["updated_at"] = now
    return out


def rename_record(record: Dict[str, Any],
                  title: str) -> Optional[Dict[str, Any]]:
    title = (title or "").strip()
    if not title:
        return None
    record["title"] = title[:120]
    record["updated_at"] = time.time()
    return record


def set_archived(record: Dict[str, Any],
                 archived: bool) -> Dict[str, Any]:
    record["archived"] = bool(archived)
    if archived:
        # Archiving takes the site offline; the slug is kept so
        # unarchive + publish restores the same link.
        record["published"] = False
    record["updated_at"] = time.time()
    return record


# --- deploy config export (ZIP) -----------------------------------

def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-",
                  (title or "").lower()).strip("-") or "kodra-project"


def deploy_files(title: str, has_backend: bool) -> Dict[str, str]:
    """Real provider config files for the exported project.

    Static site at the ZIP root (index.html/styles.css/app.js);
    optional Express API in server/. These configs are what the
    owner deploys on their own Render/Vercel/Netlify/Docker -
    Kodra does not deploy them and claims no live URL."""
    slug = _slug(title)
    files = {
        "render.yaml": (
            "# Render blueprint for %s (exported by Kodra).\n"
            "# Deploy: Render dashboard -> New -> Blueprint -> pick\n"
            "# the repo/folder containing this file. Static site\n"
            "# only; add the API service below if you use server/.\n"
            "services:\n"
            "  - type: web\n"
            "    name: %s\n"
            "    runtime: static\n"
            "    buildCommand: echo \"static site, no build\"\n"
            "    staticPublishPath: .\n"
            % (title, slug)
            + ("  - type: web\n"
               "    name: %s-api\n"
               "    runtime: node\n"
               "    rootDir: server\n"
               "    buildCommand: npm install\n"
               "    startCommand: npm start\n"
               "    envVars:\n"
               "      - key: CORS_ORIGIN\n"
               "        sync: false\n"
               "      - key: SUPABASE_URL\n"
               "        sync: false\n"
               "      - key: SUPABASE_SERVICE_ROLE_KEY\n"
               "        sync: false\n" % slug
               if has_backend else "")),
        "vercel.json": (
            '{\n  "$schema": "https://openapi.vercel.sh/vercel.json",\n'
            '  "cleanUrls": true,\n'
            '  "headers": [{\n'
            '    "source": "/(.*)",\n'
            '    "headers": [\n'
            '      { "key": "X-Content-Type-Options",'
            ' "value": "nosniff" },\n'
            '      { "key": "Referrer-Policy",'
            ' "value": "no-referrer" }\n'
            '    ]\n  }]\n}\n'),
        "netlify.toml": (
            "# Netlify config for %s (exported by Kodra).\n"
            "[build]\n"
            "  publish = \".\"\n"
            "  command = \"echo 'static site, no build'\"\n\n"
            "[[headers]]\n"
            "  for = \"/*\"\n"
            "  [headers.values]\n"
            "    X-Content-Type-Options = \"nosniff\"\n"
            "    Referrer-Policy = \"no-referrer\"\n" % title),
        "DEPLOY.md": _deploy_md(title, slug, has_backend),
    }
    if has_backend:
        files["Dockerfile"] = (
            "# API image for %s (server/). Static files are served\n"
            "# by your static host; this runs only the Express API.\n"
            "FROM node:20-alpine\n"
            "WORKDIR /app\n"
            "COPY server/package*.json ./\n"
            "RUN npm install --omit=dev\n"
            "COPY server/ ./\n"
            "ENV PORT=3001\n"
            "EXPOSE 3001\n"
            "USER node\n"
            "CMD [\"node\", \"index.js\"]\n" % title)
        files["docker-compose.yml"] = (
            "# Local/full-stack run for %s: API on :3001, static\n"
            "# site on :8080. Copy server/.env.example to .env and\n"
            "# fill it in locally - never commit real secrets.\n"
            "services:\n"
            "  api:\n"
            "    build: .\n"
            "    ports:\n"
            "      - \"3001:3001\"\n"
            "    env_file:\n"
            "      - .env\n"
            "  web:\n"
            "    image: nginx:alpine\n"
            "    ports:\n"
            "      - \"8080:80\"\n"
            "    volumes:\n"
            "      - ./:/usr/share/nginx/html:ro\n" % title)
    return files


def _deploy_md(title: str, slug: str, has_backend: bool) -> str:
    backend = ""
    if has_backend:
        backend = (
            "\n## Backend API (server/)\n\n"
            "1. Database: create a Supabase project and run\n"
            "   `supabase/schema.sql` in its SQL editor.\n"
            "2. Copy `server/.env.example` to `.env` ON YOUR HOST\n"
            "   (never commit it, never put the service_role key\n"
            "   in browser code) and fill in the values.\n"
            "3. Deploy the API: Render/Railway/Fly with root\n"
            "   directory `server`, start `npm start` - or\n"
            "   `docker compose up` with the included Dockerfile.\n"
            "4. Set `CORS_ORIGIN` to your site URL and point the\n"
            "   page's fetch calls at the API URL.\n")
    return (
        "# Deploy %s\n\n"
        "Exported by Kodra Build mode. Kodra also gives you a\n"
        "share link (Publish in Kodra); the options below put the\n"
        "site on YOUR OWN hosting account - you run these steps,\n"
        "Kodra does not create cloud resources for you.\n\n"
        "## Option 1: Netlify (easiest)\n\n"
        "Drag this whole folder onto https://app.netlify.com/drop\n"
        "or connect a Git repo - `netlify.toml` is already set.\n\n"
        "## Option 2: Vercel\n\n"
        "`npx vercel` in this folder, or import the repo at\n"
        "https://vercel.com/new - `vercel.json` is already set.\n"
        "Framework preset: Other. No build command.\n\n"
        "## Option 3: Render\n\n"
        "Render dashboard -> New -> Blueprint, pick the repo\n"
        "containing `render.yaml` (static site%s).\n\n"
        "## Custom domain\n\n"
        "Add the domain in your host's dashboard and create the\n"
        "DNS record it shows (usually a CNAME). The host issues\n"
        "the HTTPS certificate; the domain is live only after\n"
        "DNS + certificate verification succeed there.\n"
        "%s"
        % (title, " + API service" if has_backend else "", backend))


def deployment_catalog() -> Dict[str, Any]:
    """Honest provider matrix for the admin catalog."""
    return {
        "providers": [
            {"id": "kodra-publish", "name": "Kodra publish link",
             "status": "live",
             "detail": "/p/<slug> share link served by Kodra with "
                       "sandbox CSP; QA readiness gate applies"},
            {"id": "render", "name": "Render",
             "status": "config-export",
             "detail": "render.yaml in ZIP; owner deploys on "
                       "their own account"},
            {"id": "vercel", "name": "Vercel",
             "status": "config-export",
             "detail": "vercel.json in ZIP; owner deploys"},
            {"id": "netlify", "name": "Netlify",
             "status": "config-export",
             "detail": "netlify.toml in ZIP; owner deploys"},
            {"id": "docker", "name": "Docker",
             "status": "config-export",
             "detail": "Dockerfile + docker-compose.yml for the "
                       "backend API when one is generated"},
            {"id": "railway", "name": "Railway",
             "status": "not-integrated",
             "detail": "no Kodra integration; server/ runs there "
                       "manually (root dir server, npm start)"},
            {"id": "cloudflare", "name": "Cloudflare",
             "status": "not-integrated", "detail": "no integration"},
            {"id": "fly", "name": "Fly.io",
             "status": "not-integrated", "detail": "no integration"},
            {"id": "aws-gcp-azure", "name": "AWS / GCP / Azure",
             "status": "not-integrated", "detail": "no integration"},
            {"id": "github", "name": "GitHub export",
             "status": "not-integrated",
             "detail": "no per-user GitHub OAuth yet; ZIP export "
                       "is the portable path"},
            {"id": "custom-domain", "name": "Custom domains",
             "status": "not-integrated",
             "detail": "add the domain on your own host; Kodra "
                       "publish links stay on the Kodra domain"},
        ],
        "preview": "sandboxed iframe viewport simulation "
                   "(320/375/390/768/1024/desktop + landscape); "
                   "not physical-device testing, no cloud "
                   "execution of generated code",
        "import": "single .html up to 1 MB, secret-scanned, "
                  "QA-checked, sandboxed preview only",
    }
