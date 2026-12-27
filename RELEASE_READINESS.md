# Kodra AI — Release Readiness (Phase 10)

**Release status: PRIVATE BETA READY — not production.**
Production approval is an explicit owner decision; nothing in this
document or in `GET /api/health/readiness` grants it automatically.

Live app: https://kodra-ai.onrender.com (Render free plan, Docker,
auto-deploy from `main`). This report describes what is actually
implemented and verified in the repository, what is partial, and what
is missing or blocked. It does not claim capabilities Kodra does not
have.

## How to check readiness live

`GET /api/health/readiness` returns config **presence only** (booleans,
a count, storage kind, sandbox-vs-live, build commit prefix) plus the
blocker list. It never returns a secret value. The admin template
catalog (`GET /api/build/templates/catalog`, admin only) carries the
same summary under `release`.

## Phase inventory (01–10)

Status key: **Implemented** = in code with tests · **Partial** = real
but narrower than the phase spec · **Missing** = not built ·
**Blocked** = needs owner/external configuration.

### Phase 01 — Production generation engine (PR #76)
- Implemented: 17-template gallery (Websites/Applications) with
  search/filter, keyword-scored intelligent selection combining
  modules (auth, payments, CRUD, charts, booking, search,
  notifications, reports), 8 verified knowledge patterns retrieved by
  keyword, visible multi-agent pipeline steps, self-repair retry on
  quality-gate failure, admin template catalog + Developer panel.
- Partial: agents are specialised roles in one provider generation,
  not separate model calls; retrieval was keyword-only until Phase 04.

### Phase 02 — Master Template Engine (PR #77)
- Implemented: 3 reference templates with real source + `manifest.json`
  (`business-website`, `school-management`, `ecommerce-store`),
  template engine (selection, module composition with dependency
  checks, source customization), `scripts/validate-templates.py`
  rejecting invalid templates, admin catalog manifests.
- Partial: only 3 master templates; the other categories still use
  checklist-guided generation. No admin template upload/edit UI.

### Phase 03 — Design system & visual intelligence (PR #78)
- Implemented: 13 design styles with tokens, automatic selection with
  user override + style-picker chips, page discovery per app type,
  component/responsive (320–1920px)/branding rules in generation,
  static visual QA in the quality gate (viewport, overflow, alt text,
  contrast ratio, fixed widths) feeding self-repair.
- Missing: visual editor (drag/edit sections), screenshot-reference
  understanding, asset upload/image generation, browser-automation
  visual testing. Visual QA is static code checks, not screenshots.

### Phase 04 — Knowledge base & retrieval (PR #79)
- Implemented: 58 curated knowledge entries (code patterns,
  docs/design/security, error solutions, 13 industry packs), hybrid
  TF-IDF + keyword retrieval with ranking, dedupe and source
  attribution, security validation rejecting secrets / prompt
  injection / malicious code, per-owner project memory, error
  solutions in self-repair, anonymized outcome stats (no prompt, code
  or identity stored), honest framework matrix.
- Partial: this is **hybrid retrieval, not vector embeddings/semantic
  RAG**. No document upload/import, no admin knowledge editor.

### Phase 05 — Orchestration (PR #80)
- Implemented: 12-agent registry, blueprint builder (type, industry,
  features, roles/permissions, pages, entities, APIs, workflows,
  tasks with dependencies), completeness verification against the
  blueprint (missing critical page = failed, never "complete"),
  persistent generation jobs with owner-only list/get/cancel/resume,
  version snapshots with restore, blueprint on the Allow plan card.
- Partial: no background queue or isolated execution; cancel stops
  job bookkeeping, not an in-flight provider call; resume needs a
  fresh Allow. Preview is single-file + demo storage.

### Phase 06 — Backend / database / API generation (PR #81)
- Implemented: backend engine deriving entities/tables with foreign
  keys, unique constraints and indexes; Postgres/Supabase
  `schema.sql` + `migrations/001_init.sql` with RLS tenant-isolation
  policies; generated Express API in the Download ZIP (scrypt auth,
  role middleware + permissions matrix, CRUD with
  pagination/search/filter/sort, validation, rate limit, audit log,
  OpenAPI, reports from real store data); tenant scoping verified
  (cross-tenant record returns 404); notifications and provider
  payments return `config_blocked` instead of faking success; manual
  payment recording is real (`pending`, duplicates rejected).
- Partial: Kodra does not provision databases, deploy the API, send
  notifications or take payments. The generated API runs on an
  in-memory store; persistence needs the owner to run the schema and
  wire Supabase env vars. GraphQL/WebSocket/MySQL/Mongo/Firebase are
  knowledge-only.

### Phase 07 — QA & self-healing (PR #82)
- Implemented: test-plan traceability from blueprint, `run_qa` static
  checks (JS syntax, dead buttons, broken anchors, form labels, img
  alt/onerror, measured WCAG contrast, viewport/overflow, secret
  scan, XSS sinks, size budget, backend validation, auth presence),
  transparent quality score, release gate (critical failure blocks
  even with a high score), root-cause + repair plan per failure,
  Quality report panel + downloadable test report.
- Missing: browser automation (Playwright), screenshots/visual
  regression, load testing/Core Web Vitals, axe-core runtime scans.
  Those checks are reported **skipped**, never passed.

### Phase 08 — Preview, export, deployment (PR #83)
- Implemented: device preview chips (320/375/390/768/1024/Desktop +
  landscape, labelled viewport simulation), code editor save
  (owner-only, snapshot first, QA recheck, secret/critical rejected),
  visual quick edit (title + brand color), deploy configs in ZIP
  (`render.yaml`, `vercel.json`, `netlify.toml`, `DEPLOY.md`,
  `Dockerfile`/`docker-compose.yml` when a backend exists), publish
  readiness gate, project duplicate/rename/archive, HTML import
  (1 MB cap, secret scan, sandboxed preview only).
- Missing: cloud execution/containers, one-click external deployment,
  GitHub OAuth export, custom domains on Kodra, Monaco editor,
  drag-section visual editing.

### Phase 09 — Intelligence improvement (PR #84)
- Implemented: model registry + routing table (presence only, no
  secrets), prompt registry with versions and an unpromoted candidate,
  fixed 10-case **engine** benchmark (baseline prompt-only 32.4 vs
  Phase 01–08 stack 98.9, measured; no provider generation run, no
  model scores claimed), 61-record cleaned JSONL dataset from verified
  sources with train/validation/test split and no leakage, admin
  dataset download, hallucination guard in QA (unknown packages, fake
  URLs), anonymized user feedback (rating/category/consent only),
  fine-tuning readiness report recommending **not** to fine-tune yet.
- Missing: no fine-tuning/training started or approved; dataset is
  small; feedback is counts, not preference pairs.

### Phase 10 — Final readiness (this change)
- Implemented: gateway security headers (CSP `frame-ancestors 'self'`,
  `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: strict-origin-when-cross-origin`,
  `Permissions-Policy` denying camera/microphone/geolocation) with
  published `/p/<slug>` sites keeping their stricter backend sandbox
  CSP; `GET /api/health/readiness`; this report; SEO meta/canonical/
  Open Graph/Twitter tags, `robots.txt` + `sitemap.xml` (public pages
  only, `/app`, `/api/`, `/v1/`, `/p/` disallowed); public `/support`
  page with FAQ and email contact (no fake ticket system), linked
  from header, footer and sidebar; release summary in admin catalog.
- Verified existing: signup/login brute-force rate limit
  (`AuthRateLimiter`, per IP+email, HTTP 429) — now covered by a test.

## Platform facts (verified, not marketing)

- KodraGPT is a from-scratch PyTorch model, ~5.85M parameters,
  256-token context, trained through pretraining + instruction tuning
  + tool-calling checkpoints. It is **not** proven to complete a
  GitHub Fix or build a site alone; Ask/Build/GitHub Fix succeed
  through hybrid routing to external providers (Gemini, then
  OpenRouter free) with KodraGPT in the chain where appropriate.
- Accounts, per-account chat history and Build projects, separate
  Kodra app vs Kodra API subscriptions, credits with hard provider
  spend caps, hashed API keys, email verification/password reset via
  Resend, Settings, admin-only Developer mode
  (`KODRA_ADMIN_EMAILS`), public API v1 (`kodra-1`), landing/pricing/
  legal pages, publish share links, ZIP export — all implemented and
  previously live-verified in sandbox/free-tier conditions.
- Generated sites use demo localStorage auth in the preview; real
  cross-device accounts need the generated backend + Supabase setup
  from the ZIP. Build quality depends on external provider capacity:
  free quotas have caused busy/truncated generations.

## Security findings

Fixed/verified in code:
- Gateway security headers added in Phase 10 (above); published sites
  keep sandbox CSP (opaque origin, `connect-src 'none'`,
  `form-action 'none'`), preview iframe is `allow-scripts` only.
- Passwords/session tokens/API keys stored hashed (scrypt/SHA-256);
  email tokens hashed, single-use, expiring; reset invalidates
  sessions. Auth rate limit per IP+email. Ask/Build gateway rate
  limits; Run/GitHub Fix require admin key or paid app plan.
- Owner isolation on projects/jobs/versions/feedback dataset admin
  gate; secret scans on import/edit/QA/knowledge/dataset; provider
  names and internals hidden from normal users; Developer mode
  admin-only server-side.
- Paddle webhook HMAC verification over raw body; duplicate price-ID
  guard so app/API entitlements cannot cross-grant.

Known risks / not done:
- No independent security audit or penetration test; no MFA.
- GitHub Fix uses the owner's server `GITHUB_TOKEN` (see blockers).
- No isolated execution environment: generated code is never executed
  on the Kodra server (preview is a sandboxed iframe; import is
  scan-only), and unsafe execution features stay disabled.
- Legal pages are drafts pending lawyer review.
- Any credential ever pasted into chat must be rotated by the owner;
  rotation of previously exposed values is unconfirmed.

## Test evidence (this change, run locally)

- Gateway: `npm run test:server` — **64/64 passed** (60 existing +
  4 new security-header/SEO/support tests).
- Python: `python3 -m unittest discover -s tests` in `kodra-core` —
  **443 ran, 432 passed, 1 skipped, 0 failures**; 10 test modules
  error on import in this environment only (8 need `torch`, 2 need
  `pydantic`, neither installed here) — they are not code failures
  and must run in CI/Colab with dependencies installed.
- `npm run lint` (tsc) clean; `npm run build` succeeds and the built
  `dist/` contains `robots.txt`/`sitemap.xml` and the security
  headers in `dist/server.cjs`.
- Not run: browser/device testing, load testing, live provider
  generation benchmark, torch training tests.

## Release blockers and exact owner next actions

In order. Each is also reported by `/api/health/readiness` until done.

1. **Verified custom email domain** — buy/choose a domain, verify it
   in Resend, set `EMAIL_FROM` (and `APP_BASE_URL`) in Render, retest
   verification/reset mail to a non-owner address. Until then mail
   only reaches the Resend account owner.
2. **Custom domain + non-sleeping hosting** — attach the domain to
   Render (or move hosting), confirm HTTPS, set `APP_BASE_URL`.
   Needed for email, Paddle Live and a professional launch.
3. **Paddle Live** — separate live account, business verification,
   production products/prices/token/webhook/default payment link,
   payout + tax details, then set production env values in Render
   (never in chat/GitHub) and test a real small checkout + refund.
4. **Paid AI provider capacity** — put Gemini/OpenRouter on a paid
   tier with a spend alert, then set
   `KODRA_PAID_PROVIDER_CONFIRMED=1` in Render so readiness reflects
   it. Free quotas are the current busy/truncation ceiling.
5. **Per-user GitHub access** — implement GitHub App/OAuth so each
   customer connects their own repositories; stop using the owner's
   token for customer work. (Engineering task, not just config.)
6. **Legal review** — lawyer review of Terms/Privacy/Refund drafts
   for the seller's jurisdiction before taking real payments.
7. **Rotate exposed credentials** — rotate/revoke anything ever
   pasted into chat (tokens, database password, API keys); new values
   go only into Render/Kodra, never chat.
8. **Confirm admin setup** — `KODRA_ADMIN_EMAILS` set in Render to the
   owner's email; verify Developer mode shows for admin and is hidden
   for a normal account.
9. **CI** — add the prepared CI workflow (or grant workflows
   permission) so torch/pydantic tests run on every PR.
10. **Staged launch** — private beta with a few invited users first,
    watch provider spend, generation failure rate and feedback; only
    then decide on public launch. Do not announce production until
    blockers 1–6 are cleared and re-verified live.

## Recommended release status

**PRIVATE BETA READY.** Kodra is genuinely usable by invited testers
today (Ask, Build, GitHub Fix on the owner's repos, sandbox billing),
but email delivery, real payments, provider capacity, per-user
GitHub access, hosting/domain and legal review block a public
production release.
