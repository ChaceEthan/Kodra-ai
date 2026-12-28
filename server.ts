import path from "path";
import fs from "fs";
import { fileURLToPath } from "url";
import dotenv from "dotenv";
import express from "express";
import { spawn } from "child_process";
import { createServer as createViteServer } from "vite";
import {
  resolveWithinRoot,
  resolvePort,
  parseAllowedOrigins,
  isDotPath,
  exceedsFileSizeLimit,
  isApiKeyAuthorized,
  agentRunRequiresApiKey,
  isInstantAskPrompt,
  instantAskReply,
  createRateLimiter,
  isSpaRoute,
  securityHeadersFor,
  validateImageAttachments,
  validateAudioAttachment,
  hasAudioAttachment,
  hasImageAttachments,
} from "./server-utils";

// This file lives at the repository root, so resolve paths relative to it
// rather than process.cwd() - the gateway must start reliably whether it's
// launched from the repo root (the normal `npm run dev` case) or from some
// other working directory.
//
// The production build (esbuild --format=cjs) empties out `import.meta` at
// bundle time, so `import.meta.url` is undefined there and fileURLToPath
// throws - fall back to process.cwd(), which is the repo root for both
// `npm run dev` (tsx, ESM) and `npm start` (node dist/server.cjs, CJS).
function resolveRepoRoot(): string {
  try {
    return path.dirname(fileURLToPath(import.meta.url));
  } catch {
    return process.cwd();
  }
}
const REPO_ROOT = resolveRepoRoot();
dotenv.config({ path: path.join(REPO_ROOT, ".env") });

// --- Environment-driven configuration (safe local-dev defaults) ------------
// Bind localhost by default; set APP_HOST=0.0.0.0 only behind a trusted
// network/reverse proxy (and set KODRA_API_KEY - see README "Security").
const APP_HOST = process.env.APP_HOST || "127.0.0.1";
// APP_PORT wins locally; PaaS hosts (Render, Railway, Fly) inject PORT.
const APP_PORT = resolvePort(process.env.APP_PORT || process.env.PORT, 3000);
const APP_URL = process.env.APP_URL || `http://localhost:${APP_PORT}`;
const LOG_LEVEL = (process.env.LOG_LEVEL || "INFO").toUpperCase();

const KODRA_BACKEND_HOST = process.env.KODRA_BACKEND_HOST || "127.0.0.1";
const KODRA_BACKEND_PORT = resolvePort(process.env.KODRA_BACKEND_PORT, 8000);
const KODRA_BACKEND_URL =
  process.env.KODRA_BACKEND_URL || `http://${KODRA_BACKEND_HOST}:${KODRA_BACKEND_PORT}`;

const KODRA_CORE_DIR = path.resolve(REPO_ROOT, process.env.KODRA_CORE_DIR || "./kodra-core");

const PROXY_TIMEOUT_MS = resolvePort(process.env.KODRA_PROXY_TIMEOUT_MS, 120000);
// Agent runs take minutes (multiple model + tool steps), far beyond the
// normal proxy timeout.
const AGENT_PROXY_TIMEOUT_MS = resolvePort(process.env.KODRA_AGENT_PROXY_TIMEOUT_MS, 300000);
// Public Ask mode abuse guard: per-IP hourly cap (read-only, but each
// request spends Gemini quota). Run mode stays behind KODRA_API_KEY.
const AGENT_ASK_RATE_LIMIT = resolvePort(process.env.KODRA_AGENT_ASK_RATE_LIMIT_PER_HOUR, 30);
const ASK_MAX_STEPS = 8;
const ASK_DEEP_MAX_STEPS = 10; // Deep Think analyze pass (PR #109)

const ALLOWED_ORIGINS = parseAllowedOrigins(process.env.KODRA_ALLOWED_ORIGINS);

// When set, mutating and file endpoints require this key (Bearer or
// X-API-Key). Unset keeps the zero-config local-dev behavior.
const KODRA_API_KEY = process.env.KODRA_API_KEY || "";

function logDebug(...args: any[]) {
  if (LOG_LEVEL === "DEBUG") {
    console.log("[Kodra AI Agent][debug]", ...args);
  }
}

async function startServer() {
  const app = express();
  // Behind Render's proxy, req.ip should be the real client for rate limits.
  app.set("trust proxy", 1);

  // Keep the exact raw bytes: Paddle webhook signatures are HMACs over the
  // raw body, so re-serializing parsed JSON would break verification.
  // Phase 10 security headers on every gateway response. Published
  // /p/<slug> sites keep the backend sandbox CSP (securityHeadersFor
  // omits CSP there so the raw proxy headers win).
  app.use((req, res, next) => {
    for (const [name, value] of Object.entries(securityHeadersFor(req.path))) {
      res.setHeader(name, value);
    }
    next();
  });

  app.use(
    express.json({
      limit: "20mb", // 3 images x 4 MB base64 + prompt
      verify: (req: any, _res, buf) => {
        req.rawBody = buf;
      },
    })
  );

  // Minimal same-origin-friendly CORS guard for the gateway itself. The
  // frontend is normally served by this same process, so this mostly
  // matters when the dev server is hit cross-origin (e.g. a separate Vite
  // preview) or when the gateway is used as a pure API by another client.
  app.use((req, res, next) => {
    const origin = req.headers.origin;
    if (origin && ALLOWED_ORIGINS.includes(origin)) {
      res.setHeader("Access-Control-Allow-Origin", origin);
      res.setHeader("Access-Control-Allow-Credentials", "true");
    }
    res.setHeader("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS");
    res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization, X-API-Key, X-Session-Token");
    if (req.method === "OPTIONS") {
      res.sendStatus(204);
      return;
    }
    next();
  });

  // Spawn Python FastAPI backend process
  let pyProcess: any = null;
  function startFastAPI() {
    console.log(
      `[Kodra AI Agent] Spawning Python FastAPI backend on ${KODRA_BACKEND_HOST}:${KODRA_BACKEND_PORT}...`
    );
    const venvPython =
      process.platform === "win32"
        ? path.join(KODRA_CORE_DIR, ".venv", "Scripts", "python.exe")
        : path.join(KODRA_CORE_DIR, ".venv", "bin", "python");
    const pythonBin = fs.existsSync(venvPython)
      ? venvPython
      : process.platform === "win32"
      ? "python"
      : "python3";
    pyProcess = spawn(
      pythonBin,
      ["-m", "uvicorn", "server.backend:app", "--host", KODRA_BACKEND_HOST, "--port", String(KODRA_BACKEND_PORT)],
      {
        cwd: KODRA_CORE_DIR,
        env: { ...process.env, PYTHONPATH: KODRA_CORE_DIR },
      }
    );

    pyProcess.stdout.on("data", (data: any) => {
      console.log(`[FastAPI stdout] ${data.toString().trim()}`);
    });

    pyProcess.stderr.on("data", (data: any) => {
      console.error(`[FastAPI stderr] ${data.toString().trim()}`);
    });

    pyProcess.on("exit", (code: number) => {
      console.log(`[FastAPI] Exited with code ${code}`);
    });
  }

  if (fs.existsSync(KODRA_CORE_DIR)) {
    startFastAPI();
  } else {
    console.warn(`[Kodra AI Agent] KODRA_CORE_DIR not found at ${KODRA_CORE_DIR} - backend not started.`);
  }

  // API-key gate for mutating/file endpoints. A no-op when KODRA_API_KEY
  // is unset (local development); otherwise requires Bearer/X-API-Key.
  function requireApiKey(req: express.Request, res: express.Response, next: express.NextFunction) {
    const authorized = isApiKeyAuthorized(
      req.headers.authorization,
      req.headers["x-api-key"] as string | undefined,
      KODRA_API_KEY
    );
    if (!authorized) {
      res.status(401).json({ success: false, error: "Unauthorized" });
      return;
    }
    next();
  }

  // Agent Chat auth split: Ask (read-only) is public but rate-limited per
  // IP and step-capped; Run (can change files) requires the API key.
  const askRateLimiter = createRateLimiter(AGENT_ASK_RATE_LIMIT, 60 * 60 * 1000);
  function agentRunGate(req: express.Request, res: express.Response, next: express.NextFunction) {
    const mode = (req.body as any)?.mode;
    if (agentRunRequiresApiKey(mode)) {
      // Run mode: backend enforces admin KODRA_API_KEY OR a paid Kodra
      // app subscription session (app_plan pro/team). The gateway
      // cannot validate sessions, so it forwards credentials and the
      // backend decides. Ask stays public + rate-limited below.
      next();
      return;
    }
    // Instant knowledge prompts spend no provider quota: never rate-limit.
    const deepThink = (req.body as any)?.intelligence_mode === "deep";
    if (!deepThink && !hasImageAttachments(req.body) &&
        isInstantAskPrompt((req.body as any)?.task)) { next(); return; }
    const decision = askRateLimiter.check(req.ip || req.socket.remoteAddress || "unknown");
    if (!decision.allowed) {
      res.setHeader("Retry-After", String(Math.ceil(decision.retryAfterMs / 1000)));
      res.status(429).json({
        success: false,
        error: "Kodra is busy right now. Try again in a minute.",
      });
      return;
    }
    const requested = Number((req.body as any)?.max_steps);
    const cap = deepThink ? ASK_DEEP_MAX_STEPS : ASK_MAX_STEPS;
    (req.body as any).max_steps =
      Number.isFinite(requested) && requested > 0 ? Math.min(requested, cap) : cap;
    next();
  }

  // Helper to proxy requests to FastAPI backend with a configurable timeout
  // and correct upstream-status/error propagation. `upstreamPath` overrides
  // the request path when the gateway route differs from the backend route.
  // Route handler form (Express passes `next` as the third argument, so
  // the upstream-path override must live in a separate internal function).
  async function proxyToPy(req: express.Request, res: express.Response) {
    return proxyRequest(req, res);
  }

  async function proxyRequest(
    req: express.Request,
    res: express.Response,
    upstreamPath?: string,
    timeoutMs: number = PROXY_TIMEOUT_MS
  ) {
    const url = `${KODRA_BACKEND_URL}${upstreamPath || req.originalUrl}`;
    logDebug(`Proxying ${req.method} ${req.originalUrl} -> ${url}`);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);

    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      // Forward credentials so the backend can enforce the same API key.
      if (req.headers.authorization) headers["Authorization"] = req.headers.authorization;
      const xApiKey = req.headers["x-api-key"];
      if (typeof xApiKey === "string") headers["X-API-Key"] = xApiKey;
      const sessionToken = req.headers["x-session-token"];
      if (typeof sessionToken === "string") headers["X-Session-Token"] = sessionToken;
      // Paddle webhook auth is its HMAC signature header (no admin key).
      const paddleSignature = req.headers["paddle-signature"];
      if (typeof paddleSignature === "string") headers["Paddle-Signature"] = paddleSignature;
      if (req.ip) headers["X-Forwarded-For"] = req.ip;
      const options: RequestInit = {
        method: req.method,
        headers,
        signal: controller.signal,
      };
      if (req.method !== "GET" && req.method !== "HEAD") {
        // Forward exact bytes when we have them (webhook signatures);
        // agentRunGate mutates req.body, so only trust rawBody untouched
        // for the billing webhook.
        const rawBody = (req as any).rawBody as Buffer | undefined;
        options.body =
          req.originalUrl.startsWith("/api/billing/paddle/webhook") && rawBody
            ? new Uint8Array(rawBody)
            : JSON.stringify(req.body);
      }
      const pyRes = await fetch(url, options);
      const text = await pyRes.text();

      let data: any;
      try {
        data = JSON.parse(text);
      } catch {
        // FastAPI/uvicorn returned a non-JSON body (e.g. an HTML error page
        // or plain-text traceback) - surface it without leaking internals.
        data = { success: false, error: "Kodra couldn't complete that. Please try again." };
      }
      const retryAfter = pyRes.headers.get("retry-after");
      if (retryAfter) res.setHeader("Retry-After", retryAfter);
      res.status(pyRes.status).json(data);
    } catch (err: any) {
      const timedOut = err?.name === "AbortError";
      console.error(`[Kodra AI Agent] Proxy error for ${req.originalUrl}: ${timedOut ? "timeout" : err?.message}`);
      res.status(503).json({
        success: false,
        error: timedOut
          ? (req.originalUrl.startsWith("/api/build/")
            ? "That build took too long and stopped before finishing. Check My Apps first - if it is not there, tap Retry build and Kodra will try a smaller, faster version."
            : "That took too long. Try a smaller, more specific task.")
          : "Kodra is busy right now. Try again in a minute.",
        indicators: {
          backend_connected: false,
          model_initialized: false,
          trained_checkpoint_loaded: false,
          dataset_loaded: false,
          training_running: false,
          checkpoint_available: false,
          inference_available: false,
        },
      });
    } finally {
      clearTimeout(timer);
    }
  }

  // Helper to read directory recursively
  function getFileTree(dirPath: string, relativeDir: string = ""): any[] {
    if (!fs.existsSync(dirPath)) return [];
    const items = fs.readdirSync(dirPath, { withFileTypes: true });
    const result: any[] = [];

    for (const item of items) {
      if (item.name.startsWith(".") || item.name === "__pycache__" || item.name === "checkpoints") {
        continue;
      }
      const relPath = relativeDir ? `${relativeDir}/${item.name}` : item.name;
      const fullPath = path.join(dirPath, item.name);

      if (item.isDirectory()) {
        result.push({
          name: item.name,
          path: relPath,
          type: "directory",
          children: getFileTree(fullPath, relPath),
        });
      } else {
        const stats = fs.statSync(fullPath);
        result.push({
          name: item.name,
          path: relPath,
          type: "file",
          size: stats.size,
        });
      }
    }
    return result;
  }

  // --- API Endpoints ---

  // FastAPI Proxies. POST (mutating) routes require the API key when one
  // is configured; read-only status routes stay open for the dashboard.
  app.get("/api/status", proxyToPy);
  app.get("/api/model-info", proxyToPy);
  app.post("/api/tokenize", requireApiKey, proxyToPy);
  app.post("/api/generate", requireApiKey, proxyToPy);
  app.post("/api/train/start", requireApiKey, proxyToPy);
  app.post("/api/train/stop", requireApiKey, proxyToPy);
  app.post("/api/train/reset", requireApiKey, proxyToPy);
  app.get("/api/train/metrics", proxyToPy);
  app.post("/api/tests/run", requireApiKey, proxyToPy);
  app.get("/api/agent/status", proxyToPy);
  // Build mode: generating a project spends provider quota, so the
  // same per-IP hourly limiter as public Ask guards anonymous use;
  // logged-in users are credit-metered by the backend.
  app.post("/api/build/generate", (req, res, next) => {
    const imageError = validateImageAttachments(req.body)
      || validateAudioAttachment(req.body);
    if (imageError) {
      res.status(422).json({ success: false, error: imageError });
      return;
    }
    const decision = askRateLimiter.check(req.ip || req.socket.remoteAddress || "unknown");
    if (!decision.allowed) {
      res.setHeader("Retry-After", String(Math.ceil(decision.retryAfterMs / 1000)));
      res.status(429).json({ success: false, error: "Kodra's building capacity is full right now, so your app was not built. Your credits were not charged. Tap Retry build in a minute - your prompt is saved." });
      return;
    }
    next();
  }, (req, res) => proxyRequest(req, res, undefined, AGENT_PROXY_TIMEOUT_MS));
  app.get("/api/build/templates/catalog", proxyToPy);
  // Admin dataset download: raw JSONL pass-through (proxyToPy is
  // JSON-only); credentials forwarded, backend enforces admin.
  app.get("/api/build/intelligence/dataset.jsonl", async (req, res) => {
    try {
      const headers: Record<string, string> = {};
      if (req.headers.authorization) headers["Authorization"] = req.headers.authorization;
      const k = req.headers["x-api-key"];
      if (typeof k === "string") headers["X-API-Key"] = k;
      const upstream = await fetch(
        `${KODRA_BACKEND_URL}/api/build/intelligence/dataset.jsonl`,
        { headers });
      const body = await upstream.text();
      const cd = upstream.headers.get("content-disposition");
      if (cd) res.setHeader("Content-Disposition", cd);
      res.status(upstream.status)
        .type(upstream.headers.get("content-type") || "application/x-ndjson")
        .send(body);
    } catch {
      res.status(503).json({ success: false, error: "Kodra is busy right now. Try again in a minute." });
    }
  });
  app.post("/api/build/feedback", proxyToPy);
  app.get("/api/build/projects", proxyToPy);
  app.post("/api/build/projects", proxyToPy);
  app.post("/api/build/projects/import", proxyToPy);
  app.get("/api/build/projects/:projectId", proxyToPy);
  app.put("/api/build/projects/:projectId", proxyToPy);
  app.delete("/api/build/projects/:projectId", proxyToPy);
  app.get("/api/build/projects/:projectId/publish-readiness", proxyToPy);
  app.post("/api/build/projects/:projectId/publish", proxyToPy);
  app.post("/api/build/projects/:projectId/unpublish", proxyToPy);
  // Repair runs a bounded generation: same long timeout as Build.
  app.post("/api/build/projects/:projectId/repair", (req, res) =>
    proxyRequest(req, res, undefined, AGENT_PROXY_TIMEOUT_MS));
  app.post("/api/build/projects/:projectId/restore-deleted", proxyToPy);
  app.post("/api/build/projects/:projectId/duplicate", proxyToPy);
  app.post("/api/build/projects/:projectId/rename", proxyToPy);
  app.post("/api/build/projects/:projectId/archive", proxyToPy);
  app.get("/api/build/projects/:projectId/versions", proxyToPy);
  app.post("/api/build/gallery/remix", proxyToPy);
  app.get("/api/build/jobs", proxyToPy);
  app.get("/api/build/jobs/:jobId", proxyToPy);
  app.post("/api/build/projects/:projectId/versions/:versionId/restore", proxyToPy);
  // Public share link for a published Build site. Raw proxy: the
  // backend serves generated HTML with a sandbox CSP; forward the
  // body and the security headers untouched (never JSON-wrapped).
  app.get("/p/:slug", async (req, res) => {
    try {
      const upstream = await fetch(
        `${KODRA_BACKEND_URL}/p/${encodeURIComponent(req.params.slug)}`);
      const body = await upstream.text();
      for (const h of ["content-security-policy", "x-content-type-options",
                       "referrer-policy", "cache-control"]) {
        const v = upstream.headers.get(h);
        if (v) res.setHeader(h, v);
      }
      res.status(upstream.status)
        .type(upstream.headers.get("content-type") || "text/html")
        .send(body);
    } catch {
      res.status(503).type("text/html")
        .send("<h1>Kodra is busy right now. Try again in a minute.</h1>");
    }
  });
  // GitHub Fix: can push branches/open PRs with the server-side
  // GITHUB_TOKEN. Backend enforces admin KODRA_API_KEY OR a paid
  // Kodra app subscription session; gateway forwards credentials.
  app.get("/api/github/repos", proxyToPy);
  app.get("/api/github/issues", proxyToPy);
  app.post("/api/github/fix", proxyToPy);
  app.get("/api/github/fix/:jobId", proxyToPy);
  // User accounts: signup/login/logout/me (backend validates the
  // session token; passwords are hashed server-side with scrypt).
  app.post("/api/auth/signup", proxyToPy);
  app.post("/api/auth/login", proxyToPy);
  app.post("/api/auth/logout", proxyToPy);
  app.post("/api/auth/verify-email", proxyToPy);
  app.post("/api/auth/resend-verification", proxyToPy);
  app.post("/api/auth/forgot-password", proxyToPy);
  app.post("/api/auth/reset-password", proxyToPy);
  app.get("/api/auth/me", proxyToPy);
  app.get("/api/auth/preferences", proxyToPy);
  app.put("/api/auth/preferences", proxyToPy);
  app.get("/api/auth/profile-picture", proxyToPy);
  app.put("/api/auth/profile-picture", proxyToPy);
  app.delete("/api/auth/profile-picture", proxyToPy);
  app.get("/api/admin/overview", proxyToPy);
  app.get("/api/auth/keys", proxyToPy);
  app.post("/api/auth/keys", proxyToPy);
  app.delete("/api/auth/keys/:keyId", proxyToPy);
  app.post("/api/auth/keys/:keyId/rotate", proxyToPy);
  app.put("/api/auth/keys/:keyId/project", proxyToPy);
  // Developer Console (PR #104): one canonical API surface.
  app.get("/api/conversations", proxyToPy);
  app.post("/api/conversations/import", proxyToPy);
  app.get("/api/conversations/:conversationId", proxyToPy);
  app.put("/api/conversations/:conversationId", proxyToPy);
  app.delete("/api/conversations/:conversationId", proxyToPy);
  app.get("/api/developer/overview", proxyToPy);
  app.get("/api/developer/usage", proxyToPy);
  app.get("/api/developer/models", proxyToPy);
  app.get("/api/developer/projects", proxyToPy);
  app.post("/api/developer/projects", proxyToPy);
  app.get("/api/developer/projects/:projectId", proxyToPy);
  app.put("/api/developer/projects/:projectId", proxyToPy);
  app.delete("/api/developer/projects/:projectId", proxyToPy);
  app.post("/api/agent/run", (req, res, next) => {
    // Exact Ask example prompts answer in the gateway itself, before
    // rate limit/auth/credits/provider/backend - they can never show
    // "busy" or a generic failure (phone regression 2026-12-27).
    const imageError = validateImageAttachments(req.body)
      || validateAudioAttachment(req.body);
    if (imageError) {
      res.status(422).json({ success: false, error: imageError });
      return;
    }
    // Image/voice attached: never an instant/canned answer - the
    // backend must answer from the media itself.
    // Deep Think bypasses canned instant answers: it must really
    // run the analyze + verify workflow on the backend.
    const reply = hasImageAttachments(req.body) || hasAudioAttachment(req.body)
        || (req.body as any)?.intelligence_mode === "deep"
      ? null
      : instantAskReply((req.body as any)?.task, (req.body as any)?.mode);
    if (reply !== null) {
      res.json({ success: true, status: "completed", message: reply, final_answer: reply, steps: [], mode: "ask", provider_mode: "kodra", last_brain: null, instant: true });
      return;
    }
    next();
  }, agentRunGate, (req, res) =>
    proxyRequest(req, res, undefined, AGENT_PROXY_TIMEOUT_MS)
  );
  // Public API v1 (see API.md): per-user kodra_live_ keys are validated
  // by the backend (scopes/quota/rate limit), NOT by the gateway admin
  // key - so these proxy without requireApiKey. Admin key management
  // stays behind KODRA_API_KEY at both layers.
  app.post("/v1/chat/completions", (req, res) =>
    proxyRequest(req, res, undefined, AGENT_PROXY_TIMEOUT_MS)
  );
  app.get("/v1/models", proxyToPy);
  app.get("/v1/usage", proxyToPy);
  app.post("/v1/admin/keys", requireApiKey, proxyToPy);
  app.get("/v1/admin/keys", requireApiKey, proxyToPy);
  app.delete("/v1/admin/keys/:keyId", requireApiKey, proxyToPy);
  // Gateway path differs from the backend's /api/health, so pass it
  // explicitly instead of proxying the request path (which 404s upstream).
  // Paddle billing (BILLING.md): checkout-session requires a logged-in
  // account (backend checks the session); claim_id is a random secret;
  // webhook is HMAC-signature authenticated at the backend.
  app.get("/api/billing/config", proxyToPy);
  app.post("/api/billing/checkout-session", proxyToPy);
  app.get("/api/billing/claim/:claimId", proxyToPy);
  app.post("/api/billing/paddle/webhook", proxyToPy);
  app.get("/api/health/readiness", proxyToPy);
  app.get("/api/backend-health", (req, res) => proxyRequest(req, res, "/api/health"));

  // Gateway-level health check: real state only, no fabricated fields.
  app.get("/api/health", async (req, res) => {
    let backendReachable = false;
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 2000);
      const r = await fetch(`${KODRA_BACKEND_URL}/api/health`, { signal: controller.signal });
      clearTimeout(timer);
      backendReachable = r.ok;
    } catch {
      backendReachable = false;
    }
    res.json({
      success: true,
      gateway: "ok",
      backend_reachable: backendReachable,
      backend_url: KODRA_BACKEND_URL,
    });
  });

  // File tree & content
  app.get("/api/files", requireApiKey, (req, res) => {
    try {
      const tree = getFileTree(KODRA_CORE_DIR);
      res.json({ success: true, tree });
    } catch (error: any) {
      res.status(500).json({ success: false, error: error.message });
    }
  });

  app.get("/api/file-content", requireApiKey, (req, res) => {
    try {
      const filePath = req.query.path as string;
      if (!filePath) {
        return res.status(400).json({ success: false, error: "Path required" });
      }
      if (isDotPath(filePath)) {
        return res.status(403).json({ success: false, error: "Access denied" });
      }
      const fullPath = resolveWithinRoot(KODRA_CORE_DIR, filePath);
      if (fullPath === null) {
        return res.status(403).json({ success: false, error: "Access denied" });
      }
      if (!fs.existsSync(fullPath)) {
        return res.status(404).json({ success: false, error: "File not found" });
      }
      const stats = fs.statSync(fullPath);
      if (!stats.isFile()) {
        return res.status(400).json({ success: false, error: "Path is not a regular file" });
      }
      if (exceedsFileSizeLimit(stats.size)) {
        return res.status(413).json({ success: false, error: "File too large" });
      }
      const content = fs.readFileSync(fullPath, "utf-8");
      res.json({ success: true, path: filePath, content });
    } catch (error: any) {
      res.status(500).json({ success: false, error: error.message });
    }
  });

  // Download Colab Notebook JSON
  app.get("/api/colab", (req, res) => {
    try {
      const colabPath = path.join(KODRA_CORE_DIR, "notebooks", "kodra_ai_training.ipynb");
      if (fs.existsSync(colabPath)) {
        const jsonContent = fs.readFileSync(colabPath, "utf-8");
        res.setHeader("Content-Type", "application/json");
        res.setHeader("Content-Disposition", "attachment; filename=kodra_ai_training.ipynb");
        res.send(jsonContent);
      } else {
        res.status(404).json({ success: false, error: "Colab notebook not found" });
      }
    } catch (error: any) {
      res.status(500).json({ success: false, error: error.message });
    }
  });

  // Vite middleware in development
  if (process.env.NODE_ENV !== "production") {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: "spa",
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.join(process.cwd(), "dist");
    // index.html must never be cached: a stale phone bundle kept calling
    // old code after deploys (2026-12-27 Ask regression). Hashed assets
    // stay cacheable; only the entry HTML revalidates every load.
    app.use(
      express.static(distPath, {
        setHeaders: (res, filePath) => {
          if (filePath.endsWith("index.html")) {
            res.setHeader("Cache-Control", "no-cache, no-store, must-revalidate");
          }
        },
      })
    );
    app.get("*", (req, res) => {
      if (!isSpaRoute(req.path)) {
        return res.status(404).json({ success: false, error: "Not found" });
      }
      res.setHeader("Cache-Control", "no-cache, no-store, must-revalidate");
      res.sendFile(path.join(distPath, "index.html"));
    });
  }

  app.listen(APP_PORT, APP_HOST, () => {
    console.log(`[Kodra AI Agent] Server running on ${APP_URL} (bound to ${APP_HOST}:${APP_PORT})`);
    logDebug("Config:", { APP_URL, KODRA_BACKEND_URL, KODRA_CORE_DIR, ALLOWED_ORIGINS, LOG_LEVEL });
  });
}

startServer();

export { };
