# Kodra billing (Paddle subscriptions)

Kodra sells **two separate subscriptions** through **Paddle**, the
merchant of record: Paddle runs checkout, charges the card, and
handles VAT/sales tax worldwide. Kodra never sees card details.
Paddle's fee is **5% + $0.50** per transaction, and your Paddle
account must pass Paddle's business review before live payments.

| Product | Purpose | Pro | Team | Grants |
|---|---|---|---|---|
| **Kodra subscription** | Use Kodra itself | $19/mo | $49/mo | Chat + Run mode + GitHub Fix (`app_plan`). **No API key.** |
| **Kodra API** | Developer API | $19/mo | $49/mo | API key + quota 5,000 / 25,000 requests/mo (`api_plan`). **No Run/GitHub Fix.** |

Buying one never grants the other. Free: Ask chat (read-only) +
100 API requests/mo on a free key.

## Accounts

Checkout requires a Kodra account (email + password, signup/login/
logout in the sidebar). Passwords are hashed with scrypt; session
tokens are stored only as hashes and expire after 30 days. The
account email is used for checkout — there is no billing-email
field. API keys bought before accounts existed are linked to an
account created with the same `owner_email`, so their plan shows
as `api_plan` (app access is unaffected) and the key itself is
listed under "Your API keys" after signup/login/refresh.
Logged-in users can create additional keys themselves (Key name +
Create key); plan follows `api_plan`, max 5 active keys per
account. Keys with a blank `owner_email` are not auto-linked.

Known v1 limitations: **no email verification and no password
reset yet** — add both before public launch, since same-email key
linking is only as strong as email ownership proof.

## How it works

1. Logged-in customer clicks **Subscribe** under Kodra subscription
   or Kodra API on the Plans & API page. The backend creates a
   short-lived checkout *claim*
   (`POST /api/billing/checkout-session {purpose, plan}` with the
   session token, rate-limited per IP).
2. Paddle.js opens checkout with
   `customData {claim_id, purpose, plan, user_id, email}`.
3. Paddle calls `POST /api/billing/paddle/webhook`. The signature
   (`Paddle-Signature: ts=…;h1=…`, HMAC-SHA256 over `ts:raw_body`)
   is verified; stale (>5 min) or bad signatures get 401.
4. The **price id decides the purpose** (custom_data cannot lie):
   - App price → `app_plan`/`app_subscription_status`/period set on
     the account. No API key is issued.
   - API price → a `kodra_live_…` key with the plan's quota is
     created, linked to the account, plaintext stashed only in the
     claim record.
5. The browser polls `GET /api/billing/claim/{claim_id}`. For API
   purchases the key is shown **once**, then wiped. For app
   purchases it confirms activation and the UI refreshes the plan.
   Claims expire after 2h.
6. Renewals/upgrades adjust plan + period end. `past_due` keeps
   access (grace while Paddle retries the card) and marks status.
   `canceled`/`paused` downgrades that product to free immediately
   (the other product is untouched; "until period end" needs a
   scheduler — not in v1). Duplicate webhooks are idempotent.

Old API checkouts (custom_data without `purpose`) keep working as
API purchases because their price ids are API prices.

## Access gates

- **Ask chat**: free, read-only, rate-limited per IP.
- **Run mode + GitHub Fix** (incl. repo picker): admin
  `KODRA_API_KEY` **or** a logged-in account with paid
  `app_plan` (pro/team, active/trialing/past_due grace). Free
  accounts get a friendly upgrade message; an API plan does not
  pass. Enforced server-side in the backend.
- **Public API** (`/v1/*`): per-user `kodra_live_` key with its
  own quota/rate limit, independent of `app_plan`.

## Setup (Isaac)

### 1. Paddle products (two!)

In Paddle sandbox (later repeat in production):

1. Catalog → Products → **Kodra API** (existing) with recurring
   prices **Pro $19/month**, **Team $49/month**. Copy the `pri_…` ids.
2. Catalog → Products → New product **Kodra** (the app
   subscription) with recurring prices **Pro $19/month**,
   **Team $49/month**. Copy those `pri_…` ids too — they must be
   different prices from the API product.
3. Checkout → Checkout settings → **Default payment link**:
   `https://kodra-ai.onrender.com/` (required, or checkout shows
   "Something went wrong").
4. Authentication → client-side token (`test_…` sandbox,
   `live_…` production). Publishable, not a secret.
5. Events → Notifications → webhook destination
   `https://kodra-ai.onrender.com/api/billing/paddle/webhook`,
   events: `subscription.created`, `subscription.activated`,
   `subscription.updated`, `subscription.canceled`,
   `subscription.paused`, `subscription.past_due`,
   `transaction.completed`. Copy the secret (`pdl_ntfset_…`).
   Never commit it or paste it in chat.

### 2. Render environment variables

Render → Kodra-ai → Environment:

| Variable | Value |
|---|---|
| `PADDLE_ENVIRONMENT` | `sandbox` (later `production`) |
| `PADDLE_CLIENT_TOKEN` | client-side token |
| `PADDLE_WEBHOOK_SECRET` | webhook secret |
| `PADDLE_PRICE_PRO` / `PADDLE_PRICE_TEAM` | Kodra **API** price ids |
| `PADDLE_PRICE_APP_PRO` / `PADDLE_PRICE_APP_TEAM` | Kodra **subscription** price ids |

Save, wait for Live, check `/api/billing/config` shows
`"enabled": true` and both `products.app` / `products.api` plans
`"available": true`.

**All four price ids must be different.** App prices come from the
**Kodra** Paddle product; API prices from the **Kodra API** product.
If one `pri_…` is copied into two variables, Kodra marks the
affected plans unavailable (`configuration_error: true`), refuses
checkout, and ignores webhooks for that price rather than granting
the wrong product.

### 3. Sandbox test

1. Create an account on Kodra (same email as any earlier API
   purchase to see that key linked as `api_plan`).
2. Billing & API → **Billing — Kodra app** → Subscribe Pro, pay with
   test card `4242 4242 4242 4242`, any future expiry, any CVC.
   Expect: "Kodra Pro subscription is active", sidebar shows
   Kodra Pro, Run/GitHub Fix unlock, **no new API key**.
3. **API billing — Kodra API** → Subscribe Pro, same test card. Expect: API key
   shown once, sidebar API Pro, app plan unchanged.
4. Cancel each in Paddle sandbox; only that product downgrades.

### 4. Go live

Repeat step 1 in the production Paddle account (both products,
`live_` token, production webhook), set
`PADDLE_ENVIRONMENT=production` with production values, and do
one real small purchase of each product.

## Warnings before real launch

- **Storage:** set `DATABASE_URL` (Postgres/Supabase, DATABASE.md)
  so accounts, sessions, keys, and claims survive restarts
  (tables `kodra_users`, `kodra_sessions`, `kodra_api_keys`,
  `kodra_billing_claims` auto-create). JSON fallback on Render
  free is ephemeral — never charge customers in that mode.
- **Email verification + password reset** do not exist yet.
- **GitHub Fix for other users** still uses the server
  `GITHUB_TOKEN` (Isaac's repos). Paid app users pass the
  entitlement gate, but per-user GitHub App/OAuth is required
  before selling GitHub Fix publicly.
- **Provider quota:** paid usage spends Gemini/OpenRouter quota;
  free-tier provider keys will run out under paying load.
- Cancellation downgrades immediately rather than at period end
  (v1 simplification).
