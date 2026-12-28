import path from "path";
import fs from "fs";
import crypto from "crypto";

/**
 * Resolves `relativePath` against `root` and verifies the canonical result is
 * actually inside `root` - not merely string-prefixed by it.
 *
 * A naive `fullPath.startsWith(root)` check is bypassable in two ways:
 *   1. `../` traversal that `path.resolve` would normally contain, but only
 *      if you check the *resolved* path (never the raw input string).
 *   2. A sibling directory that happens to share `root`'s name as a string
 *      prefix, e.g. root "/work/kodra-core" vs sibling
 *      "/work/kodra-core-secrets" - the latter *starts with* the former as
 *      a string despite being a completely different, unrelated directory.
 *
 * This function resolves both root and target to absolute, normalized paths
 * and requires the target to equal the root or be nested under it via an
 * actual path separator, which closes both bypasses.
 */
export function resolveWithinRoot(root: string, relativePath: string): string | null {
  const resolvedRoot = path.resolve(root);
  const full = path.resolve(resolvedRoot, relativePath);
  if (full !== resolvedRoot && !full.startsWith(resolvedRoot + path.sep)) {
    return null;
  }
  // Symlink check: a link inside the root must not point outside it.
  // Resolve the nearest existing ancestor of the target (the target itself
  // when it exists) and require its real location to stay inside the real
  // root. The lexical path is returned so callers/tests see stable paths.
  try {
    const realRoot = fs.realpathSync(resolvedRoot);
    let existing = full;
    while (!fs.existsSync(existing)) {
      const parent = path.dirname(existing);
      if (parent === existing) break;
      existing = parent;
    }
    const realExisting = fs.realpathSync(existing);
    const cmp = (p: string) => (process.platform === "win32" ? p.toLowerCase() : p);
    if (cmp(realExisting) !== cmp(realRoot) && !cmp(realExisting).startsWith(cmp(realRoot) + path.sep)) {
      return null;
    }
  } catch {
    // Root does not exist (yet) - the lexical check above already passed;
    // the caller will report the missing file/directory.
  }
  return full;
}

/** True if any path segment is a dotfile/dot-directory (e.g. ".env",
 * ".git/config"), which the file-content endpoint must never serve.
 * A lone "." (current directory) is not a dotfile. */
export function isDotPath(relativePath: string): boolean {
  return relativePath
    .split(/[\\/]+/)
    .some((segment) => segment.length > 1 && segment.startsWith("."));
}

export const MAX_FILE_CONTENT_BYTES = 1024 * 1024; // 1 MiB

/** True if a file of `sizeBytes` exceeds the file-content size limit. */
export function exceedsFileSizeLimit(sizeBytes: number, limit: number = MAX_FILE_CONTENT_BYTES): boolean {
  return sizeBytes > limit;
}

/** Constant-time API-key comparison (length-guarded for timingSafeEqual). */
export function apiKeyMatches(provided: string | undefined | null, expected: string): boolean {
  if (!provided || !expected) return false;
  const a = Buffer.from(provided);
  const b = Buffer.from(expected);
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

/**
 * Whether a request is authorized for a protected endpoint. When no API
 * key is configured (empty `expected`) every request is allowed, matching
 * the zero-config local-dev behavior. Otherwise the key must arrive as
 * "Authorization: Bearer <key>" or "X-API-Key: <key>".
 */
export function isApiKeyAuthorized(
  authorization: string | undefined | null,
  xApiKey: string | undefined | null,
  expected: string
): boolean {
  if (!expected) return true;
  if (apiKeyMatches(xApiKey, expected)) return true;
  if (authorization) {
    const m = /^Bearer\s+(.+)$/i.exec(authorization.trim());
    if (m && apiKeyMatches(m[1], expected)) return true;
  }
  return false;
}

/** Parses an integer port from an env var string, falling back to a safe
 * default when unset or unparsable (never throws, never returns NaN). */
export function resolvePort(raw: string | undefined, fallback: number): number {
  if (!raw) return fallback;
  const parsed = parseInt(raw, 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

/** Parses a comma-separated KODRA_ALLOWED_ORIGINS value into a trimmed,
 * non-empty list of origins, falling back to the local-dev default. */
export function parseAllowedOrigins(raw: string | undefined, fallback: string[] = ["http://localhost:3000"]): string[] {
  if (!raw || !raw.trim()) return fallback;
  const origins = raw.split(",").map((o) => o.trim()).filter(Boolean);
  return origins.length > 0 ? origins : fallback;
}

/** Agent Chat auth split: read-only "ask" mode is public (rate-limited at
 * the gateway); "run" mode can change files and requires KODRA_API_KEY.
 * Anything that is not explicitly "ask" is treated as protected. */
export function agentRunRequiresApiKey(mode: unknown): boolean {
  return mode !== "ask";
}

/** Exact Ask example prompts answered instantly from bundled knowledge
 * in the backend (no provider/credit). Exempt from the gateway Ask
 * rate limiter so they can never show "busy" - keep in sync with
 * knowledge_reply() in kodra-core/server/agent_api.py. */
const INSTANT_ASK_PROMPTS = new Set([
  "how do i use kodra to build an app or website?",
  "how do i fix a bug in my github repository?",
  "how do i explain code or an error with kodra?",
  "how do plans, credits and the kodra api work?",
  "how does training work in this project?",
  "explain the agent loop architecture",
  "where is the tokenizer implemented?",
  "what is the most important bug or risk in this codebase?",
]);
/** Normalize a prompt for instant matching: case, surrounding/extra
 * whitespace, and trailing punctuation must not matter (a phone keyboard
 * or a retyped chip question differs from the exact chip string). */
export function normalizeInstantPrompt(task: unknown): string {
  if (typeof task !== "string") return "";
  return task.trim().toLowerCase().replace(/\s+/g, " ").replace(/[?.!]+$/, "");
}
const INSTANT_ASK_NORMALIZED = new Set(
  [...INSTANT_ASK_PROMPTS].map((p) => p.replace(/[?.!]+$/, ""))
);
export function isInstantAskPrompt(task: unknown): boolean {
  return INSTANT_ASK_NORMALIZED.has(normalizeInstantPrompt(task));
}

/** Bundled answers for the exact Ask example prompts, served by the
 * GATEWAY itself before rate limit/auth/credits/provider/backend.
 * Regression 2026-12-27: Isaac's phone showed generic/busy errors for
 * these chips while anonymous API checks succeeded - the answers lived
 * only in the Python backend behind the gateway rate limiter and a
 * slow Render deploy, so a limited IP / stale backend broke them.
 * Gateway-local answers cannot be blocked by any of that. Keep in
 * sync with knowledge_reply() in kodra-core/server/agent_api.py. */
const INSTANT_ASK_ANSWERS: Record<string, string> = {
  "how do i use kodra to build an app or website?":
    "Switch to **Build** mode at the top, describe the website or app you want - for example: \"Build a football news blog in Kinyarwanda\" or \"Build a landing page for my shop with a contact form\". Kodra builds it right here: you see a live preview, can ask for changes in the next message, view or download the HTML, and logged-in projects save to your account under **My projects**. To change an existing GitHub project instead, attach the repository with the **+** button (**Fix a GitHub repo**) and Kodra opens a pull request. Tip: one clear task at a time works best.",
  "how do i fix a bug in my github repository?":
    "To fix a bug in your GitHub repository:\n\n1. Tap **+** in the chat and choose **Fix a GitHub repo**.\n2. **Pick your repository** and check the **Fix target** line shows the right one.\n3. Choose how the fix lands: **Dry run** (preview only, nothing pushed), **Open PR** (Kodra pushes a branch and opens a pull request for your review), or **Open PR + Auto-merge** (merges into `main` for you).\n4. **Describe the bug in plain words** - what happens, what should happen, and any error message you saw. No issue number needed.\n\nKodra works only on the repository you selected, and the selection clears after sending so the next task starts fresh. Review the pull request before merging unless you chose Auto-merge.",
  "how do i explain code or an error with kodra?":
    "Paste the code or the error message right here in chat and ask your question - for example:\n\n- \"Explain what this code does, step by step\"\n- \"Why am I getting this error, and how do I fix it?\"\n- \"What does this function return?\"\n\n**Ask** mode is perfect for this: it is read-only, so Kodra explains without changing anything. If you then want the fix applied to your project, attach your GitHub repository with the **+** button and describe the change, and Kodra will open a pull request with it.",
  "how do plans, credits and the kodra api work?":
    "Kodra has two separate subscriptions - buying one never includes the other:\n\n- **Kodra app** (Pro $19/month, Team $49/month) gives you access to use Kodra itself: Ask, Build, and GitHub Fix. It includes monthly credits (Pro 400, Team 1,200; Free 50) - an Ask question uses 1 credit (Deep Think 3), Build uses 5, and a GitHub Fix uses 10. Greetings are free.\n- **Kodra API** (Pro $19/month, Team $49/month) is for developers who want to call Kodra from their own code. Create a key under **API** with just a key name, copy it when it is shown, and call `POST /v1/chat/completions` with model `kodra-1`.\n\nManage both under **Billing** in the tools menu - app billing and API billing are shown separately, and your plan badges open the matching section.",
  "how does training work in this project?":
    "Training in this project has three stages:\n\n1. **Pretraining** - KodraGPT, a small (~5.85M parameter) causal GPT written from scratch in PyTorch, is trained on a permissive-license Python code corpus (`scripts/download_corpus.py`), tokenized with byte-level BPE (vocab 4096, 256-token context), usually via the Colab notebook `notebooks/kodra_train_colab.ipynb` with checkpoints saved to Drive.\n2. **Instruction tuning (SFT)** - fine-tuning on instruction/response examples (`scripts/make_instruction_dataset.py`).\n3. **Tool-calling training** - deterministic agent trajectories (`kodra-core/datasets/tool_dataset.py`, `TOOL_TRAINING.md`) teach strict JSON tool calls.\n\nThe checkpoint is served via `KODRA_CHECKPOINT_URL`. Honest limit: at this scale KodraGPT learns syntax, format, and some tool JSON - not yet reliable standalone coding logic. Full guide: `TRAINING.md`.",
  "explain the agent loop architecture":
    "The agent loop (`kodra-core/agent/runtime.py`) runs one task as a bounded cycle:\n\n1. The model receives the task plus small initial context and replies with ONE JSON step: a tool call (`{\"tool\": ..., \"args\": ...}`) or `{\"final\": \"<answer>\"}`.\n2. `kodra-core/agent/planner.py` validates it against `tool_registry.py`.\n3. Read-only tools run immediately; mutating tools need approval, are denied in Ask mode, and `run_terminal` is never approved from the web.\n4. The tool result returns as an observation and the loop repeats until a final answer or the step cap, with a final-only synthesis instead of a generic failure.\n\nGitHub Fix reuses the same loop in a throwaway clone, then commits to a `kodra/fix-*` branch and opens a pull request.",
  "where is the tokenizer implemented?":
    "The tokenizer lives in `kodra-core/tokenizer/`:\n\n- `bpe_tokenizer.py` - `ByteLevelBPETokenizer`, byte-level BPE (vocab 4096) used by the trained checkpoints.\n- `char_tokenizer.py` - `CharTokenizer`, the phase-1 one-token-per-character tokenizer.\n- `factory.py` - builds the right tokenizer from config / checkpoint metadata.\n\nThe tokenizer artifact is embedded in the checkpoint, so serving uses exactly the tokenizer the model trained with.",
  "what is the most important bug or risk in this codebase?":
    "The most important risk is **reliability of the agent brain**: KodraGPT is small (~5.85M parameters, 256-token context), so it learns syntax and tool-call format but not yet reliable coding logic. Ask/Build/GitHub Fix therefore depend on external model capacity, and when that capacity is busy, answers can slow down or fail - which is why example questions answer from bundled knowledge and failures return partial findings.\n\nOther risks: free-tier hosting that sleeps with an ephemeral disk, GitHub Fix using one server-side token instead of per-user GitHub access, and email needing a verified custom domain. Scale-up path: `TOOL_TRAINING.md`, `kodra-core/ROADMAP.md`.",
};
export function instantAskReply(task: unknown, mode: unknown): string | null {
  if (typeof mode !== "string" || mode.trim().toLowerCase() !== "ask") return null;
  const key = normalizeInstantPrompt(task);
  for (const [prompt, answer] of Object.entries(INSTANT_ASK_ANSWERS)) {
    if (normalizeInstantPrompt(prompt) === key) return answer;
  }
  return null;
}

export interface RateLimitDecision {
  allowed: boolean;
  remaining: number;
  retryAfterMs: number;
}

/**
 * Simple in-memory fixed-window rate limiter (per key, usually client IP).
 * Pure/testable: callers pass `now` in tests. State is process-local,
 * which is fine for a single-instance deployment abuse guard.
 */
export function createRateLimiter(limit: number, windowMs: number) {
  const hits = new Map<string, number[]>();
  return {
    check(key: string, now: number = Date.now()): RateLimitDecision {
      const cutoff = now - windowMs;
      const recent = (hits.get(key) || []).filter((t) => t > cutoff);
      if (recent.length >= limit) {
        hits.set(key, recent);
        return {
          allowed: false,
          remaining: 0,
          retryAfterMs: Math.max(0, recent[0] + windowMs - now),
        };
      }
      recent.push(now);
      hits.set(key, recent);
      return { allowed: true, remaining: limit - recent.length, retryAfterMs: 0 };
    },
  };
}

/** Public marketing/legal routes served by the SPA. Direct refresh on
 * these paths must return index.html, while API and asset paths must not. */
export const SPA_PUBLIC_ROUTES = [
  "/",
  "/app",
  "/pricing",
  "/terms",
  "/privacy",
  "/refund",
  "/contact",
  "/support",
  "/verify-email",
  "/reset-password",
] as const;

export function isSpaRoute(pathname: string): boolean {
  const normalized = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  if ((SPA_PUBLIC_ROUTES as readonly string[]).includes(normalized)) return true;
  // PR #103 root cause: the app workspace lives at /app/apps/:id
  // (PR #101) but was missing here, so refreshing the workspace /
  // preview returned raw {"success":false,"error":"Not found"}
  // JSON instead of the app.
  return /^\/app\/apps\/[A-Za-z0-9-]+$/.test(normalized);
}

/** Phase 10 gateway security headers. CSP is frame-ancestors only, so
 * Paddle checkout and generated-site iframes keep working; published
 * /p/<slug> sites keep their own stricter sandbox CSP from the
 * backend and must not be overwritten here.
 *
 * Permissions-Policy: the Kodra app itself needs microphone=(self)
 * for voice input (PR #93/#94) and camera=(self) for the attachment
 * camera capture. Blocking them with () makes Chrome deny the mic
 * silently - no permission prompt, even when the user allowed Chrome
 * microphone access in Android settings (Isaac, 2026-12-27).
 * (self) still blocks every cross-origin iframe. Geolocation stays
 * blocked. Published /p/<slug> generated sites keep the fully
 * blocked policy: user-generated code never gets mic/camera. */
export function securityHeadersFor(pathname: string): Record<string, string> {
  const isPublished = pathname.startsWith("/p/");
  const headers: Record<string, string> = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": isPublished
      ? "camera=(), microphone=(), geolocation=()"
      : "camera=(self), microphone=(self), geolocation=()",
  };
  if (!isPublished) {
    headers["Content-Security-Policy"] = "frame-ancestors 'self'";
  }
  return headers;
}

// --- Image attachments (PR #91): real vision, validated at the
// gateway before proxying. Mirrors kodra-core/server/vision.py:
// png/jpeg/webp only, max 3 images, max 4 MB decoded each. Base64
// is forwarded for the request only, never logged or stored here.
export const MAX_IMAGE_ATTACHMENTS = 3;
export const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
const IMAGE_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

export function validateImageAttachments(body: unknown): string | null {
  const images = (body as any)?.images;
  if (images === undefined || images === null) return null;
  if (!Array.isArray(images)) return "Attached images were malformed.";
  if (images.length > MAX_IMAGE_ATTACHMENTS)
    return `Attach at most ${MAX_IMAGE_ATTACHMENTS} images per message.`;
  for (const img of images) {
    const name = typeof img?.name === "string" && img.name ? img.name.slice(0, 120) : "image";
    const mime = String(img?.mime_type || img?.type || "").toLowerCase();
    const normalized = mime === "image/jpg" ? "image/jpeg" : mime;
    if (!IMAGE_MIME_TYPES.has(normalized))
      return `${name}: only PNG, JPG or WebP images can be read.`;
    const data = typeof img?.data === "string" ? img.data : "";
    const b64 = data.startsWith("data:") ? data.slice(data.indexOf(",") + 1) : data;
    if (!b64 || !/^[A-Za-z0-9+/]+={0,2}$/.test(b64))
      return `${name}: image data is missing or malformed.`;
    const decodedBytes = Math.floor((b64.length * 3) / 4);
    if (decodedBytes > MAX_IMAGE_BYTES)
      return `${name} is larger than 4 MB - attach a smaller image.`;
  }
  return null;
}

export function hasImageAttachments(body: unknown): boolean {
  const images = (body as any)?.images;
  return Array.isArray(images) && images.length > 0;
}

// --- Voice notes (PR #96): recorded audio, transcribed server-side.
// Mirrors kodra-core/server/voice_notes.py: webm/mp4/wav/ogg only,
// max 6 MB decoded, <=2 minutes. Base64 forwarded for the request
// only, never logged or stored here.
export const MAX_AUDIO_BYTES = 6 * 1024 * 1024;
export const MAX_AUDIO_SECONDS = 125;
const AUDIO_MIME_TYPES = new Set(["audio/webm", "audio/mp4", "audio/wav", "audio/ogg"]);

export function validateAudioAttachment(body: unknown): string | null {
  const audio = (body as any)?.audio;
  if (audio === undefined || audio === null) return null;
  if (typeof audio !== "object" || Array.isArray(audio))
    return "Voice message was malformed.";
  let mime = String(audio.mime_type || audio.type || "").toLowerCase().split(";")[0].trim();
  if (mime === "audio/x-wav" || mime === "audio/wave") mime = "audio/wav";
  if (mime === "audio/m4a") mime = "audio/mp4";
  if (!AUDIO_MIME_TYPES.has(mime))
    return "That voice format can't be read. Record again in Kodra.";
  const data = typeof audio.data === "string" ? audio.data : "";
  const b64 = data.startsWith("data:") ? data.slice(data.indexOf(",") + 1) : data;
  if (!b64 || !/^[A-Za-z0-9+/]+={0,2}$/.test(b64))
    return "Voice message data is missing or malformed.";
  if (Math.floor((b64.length * 3) / 4) > MAX_AUDIO_BYTES)
    return "Voice message is too long - keep it under 2 minutes.";
  const duration = Number(audio.duration_seconds);
  if (Number.isFinite(duration) && duration > MAX_AUDIO_SECONDS)
    return "Voice message is too long - keep it under 2 minutes.";
  return null;
}

export function hasAudioAttachment(body: unknown): boolean {
  const audio = (body as any)?.audio;
  return !!audio && typeof audio === "object";
}
