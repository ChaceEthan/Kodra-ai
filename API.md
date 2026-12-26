# Kodra API v1

OpenAI-compatible-ish chat API for external developers. Model: **`kodra-1`**.

> **Status: early / experimental.** KodraGPT is a small (~5.85M parameter)
> model with a 256-token local context, fine-tuned for instruction answers
> and tool-calling format. In production the API runs the **hybrid agent**
> in read-only Ask mode: KodraGPT first, Gemini fallback. Expect a coding
> assistant that can read the server workspace — not a frontier model.
> Billing is **Paddle** (merchant of record): subscribe on the dashboard
> API page and the key is issued by webhook — see [BILLING.md](BILLING.md).
> Keys/usage persist in **Postgres when `DATABASE_URL` is set** — see
> [DATABASE.md](DATABASE.md) and set it before selling access for real.

Base URL (production): `https://kodra-ai.onrender.com`
Local: `http://localhost:3000`

## Authentication

Every `/v1` request needs a per-user key:

```
Authorization: Bearer kodra_live_...
```

(`X-API-Key: kodra_live_...` also works.) Keys are created by the admin
(see below), shown **once**, and stored only as SHA-256 hashes. Each key
has scopes (`chat`, `models`, `usage`), a plan, a monthly request quota,
and a per-minute rate limit.

## Endpoints

### POST /v1/chat/completions

Scope: `chat`. Counts against the monthly quota and rate limit.

```bash
curl https://kodra-ai.onrender.com/v1/chat/completions \
  -H "Authorization: Bearer kodra_live_..." \
  -H "Content-Type: application/json" \
  -d '{
    "model": "kodra-1",
    "messages": [
      {"role": "system", "content": "Be brief."},
      {"role": "user", "content": "Write a Python function that reverses a string."}
    ],
    "max_tokens": 256,
    "temperature": 0.7
  }'
```

Request fields:

| Field | Type | Default | Notes |
|---|---|---|---|
| `model` | string | `kodra-1` | Only `kodra-1` exists today |
| `messages` | array | — | 1–50 items, roles `system`/`user`/`assistant`, ≤32k chars total, ≥1 user message |
| `max_tokens` | int | 256 | 1–1024 |
| `temperature` | number | 0.7 | 0–2 |
| `stream` | bool | false | Streaming is **not** supported yet (`400`) |

Response (OpenAI-shaped, plus an `x_kodra` extra saying which brain
actually answered — `kodra`, `gemini`, or `null` for greetings):

```json
{
  "id": "chatcmpl-…",
  "object": "chat.completion",
  "created": 1766700000,
  "model": "kodra-1",
  "choices": [{
    "index": 0,
    "message": {"role": "assistant", "content": "def reverse(s):\n    return s[::-1]"},
    "finish_reason": "stop"
  }],
  "usage": {"prompt_tokens": 21, "completion_tokens": 12, "total_tokens": 33},
  "x_kodra": {"brain": "gemini", "provider_mode": "hybrid"}
}
```

Token counts are estimates (~4 chars/token) — do not bill on them alone.
In agent mode `max_tokens`/`temperature` are validated and accounted, but
the agent loop decides the actual answer length; set
`KODRA_PUBLIC_API_MODE=generate` on the server for direct KodraGPT
generation that honors them exactly (experimental, small model).

JavaScript:

```js
const res = await fetch("https://kodra-ai.onrender.com/v1/chat/completions", {
  method: "POST",
  headers: {
    Authorization: "Bearer kodra_live_...",
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    model: "kodra-1",
    messages: [{ role: "user", content: "Write a Python function that reverses a string." }],
    max_tokens: 256,
    temperature: 0.7,
  }),
});
const data = await res.json();
console.log(data.choices[0].message.content);
```

Python:

```python
import requests

res = requests.post(
    "https://kodra-ai.onrender.com/v1/chat/completions",
    headers={"Authorization": "Bearer kodra_live_..."},
    json={
        "model": "kodra-1",
        "messages": [{"role": "user",
                      "content": "Write a Python function that reverses a string."}],
        "max_tokens": 256,
        "temperature": 0.7,
    },
    timeout=300,  # agent runs can take a while; one at a time per server
)
print(res.json()["choices"][0]["message"]["content"])
```

### GET /v1/models

Scope: `models`. Returns the OpenAI-style model list (`kodra-1`).

### GET /v1/usage

Scope: `usage`. This key's plan, monthly quota, requests used/remaining
this calendar month (UTC), and estimated token totals.

### Admin: key management

Protected by the server admin key **`KODRA_API_KEY`** (Bearer or
X-API-Key). If `KODRA_API_KEY` is not set on the server, these return
`503 admin_not_configured` — key creation is never left open. The
dashboard **API** tab wraps these endpoints.

```bash
# Create (plaintext key returned once, in "key")
curl -X POST https://kodra-ai.onrender.com/v1/admin/keys \
  -H "Authorization: Bearer $KODRA_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"name": "Acme app", "owner": "dev@acme.example", "plan": "pro"}'

# List (metadata only, never hashes or plaintext)
curl https://kodra-ai.onrender.com/v1/admin/keys \
  -H "Authorization: Bearer $KODRA_API_KEY"

# Revoke (idempotent)
curl -X DELETE https://kodra-ai.onrender.com/v1/admin/keys/key_0123456789abcdef \
  -H "Authorization: Bearer $KODRA_API_KEY"
```

Create fields: `name` (required), `owner`, `plan`
(`free`|`pro`|`team`), `scopes` (subset of `chat,models,usage`; default
all), `monthly_quota` and `rate_limit_per_minute` (optional overrides of
the plan defaults).

## Plans

| Plan | Price | Monthly quota (whichever first) | Rate limit |
|---|---|---|---|
| Free | $0 | 50 requests or 100k tokens | 5/min |
| Pro | $19/mo | 1,000 requests or 3M tokens | 30/min |
| Team | $49/mo | 4,000 requests or 10M tokens | 120/min |

Token counts are metered estimates (~4 chars/token) across every
internal agent step of a request, not just the visible prompt/reply,
and are checked before a request starts. Quotas reset on the 1st
(UTC). Keys issued under older, larger quotas are clamped to the
current plan caps.

Subscribe via Paddle checkout on the dashboard Plans & API page
(log in first; key shown once after payment; see
[BILLING.md](BILLING.md)). This is the **Kodra API** subscription
only — it does not unlock Run mode/GitHub Fix in the app. The
**Kodra subscription** (app access, no API key) is a separate
Paddle product; see BILLING.md. The admin can still create keys
manually and assign plans by hand.

Logged-in users can also create their own keys on the Plans & API
page (Key name + Create key only; `POST /api/auth/keys`, list via
`GET /api/auth/keys`). The key is linked to the account
(`user_id` + `owner_email`), its plan/quota follow the account's
current `api_plan`, and the plaintext is shown once. At most **5
active keys per account** (revoke one to make room) so creating
keys cannot multiply quota without bound. Anonymous users cannot
create keys. Keys with no `owner_email` (old admin-created keys)
are never auto-linked to an account; they remain visible in the
admin/developer key list only.

## Errors

OpenAI-shaped: `{"error": {"message": "…", "type": "…", "code": "…"}}`.

| Status | Code | Meaning |
|---|---|---|
| 400 | `invalid_messages` / `invalid_max_tokens` / `invalid_temperature` / `streaming_not_supported` | Fix the request |
| 401 | `missing_api_key` / `invalid_api_key` / `revoked_api_key` | Key problem |
| 403 | `insufficient_scope` | Key lacks the needed scope |
| 404 | `model_not_found` / `key_not_found` | Unknown model or key id |
| 409 | `agent_busy` / `generation_busy` | One run at a time; retry shortly |
| 429 | `rate_limit_exceeded` | Per-minute limit; see `Retry-After` header |
| 429 | `quota_exceeded` | Monthly quota used up; resets on the 1st (UTC) |
| 502 | `agent_failed` / `empty_completion` | Brain failed; retry or narrow the ask |
| 503 | `provider_not_configured` / `admin_not_configured` | Server setup missing a key |

## Server configuration

| Env var | Default | Meaning |
|---|---|---|
| `KODRA_API_KEY` | — | Admin key for `/v1/admin/keys` (required there) |
| `DATABASE_URL` | — | Postgres for keys/usage/claims (persistent; DATABASE.md). Unset = JSON file fallback |
| `KODRA_API_KEYS_FILE` | `kodra-core/api_keys.json` | JSON fallback store (only when `DATABASE_URL` unset); imported once into Postgres |
| `KODRA_PUBLIC_API_MODE` | `agent` | `agent` = hybrid Ask mode; `generate` = direct KodraGPT |
| `KODRA_AGENT_PROVIDER` | `gemini` | Agent brain: `gemini` \| `kodra` \| `hybrid` (production: `hybrid`) |
| `PADDLE_*` | — | Billing (environment, client token, webhook secret, price ids); see BILLING.md |

## Storage (read before selling)

With `DATABASE_URL` set, keys, usage counters, and billing claims live
in Postgres and survive restarts/redeploys (setup: [DATABASE.md](DATABASE.md);
verify `"storage": "postgres"` at `/api/billing/config`). Without it,
they live in JSON files — on Render's free plan that disk is
**ephemeral** and a restart wipes every customer key. JSON fallback is
for local dev/demos only. If Postgres is configured but unreachable,
the API returns `503 storage_unavailable` instead of silently writing
to ephemeral disk.

Before charging anyone:

1. Set `DATABASE_URL` (Supabase/Neon) and run the persistence test in
   DATABASE.md.
2. Billing + accounts are wired (Paddle checkout + webhooks,
   signup/login; BILLING.md). Still add email verification and
   password reset before public launch.
3. Run on a paid instance (the free plan sleeps and allows one agent run
   at a time), and consider per-key concurrency + real tokenizer-based
   usage before token-based pricing.
