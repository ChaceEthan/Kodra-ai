# Kodra billing (Paddle subscriptions)

Kodra sells **two separate subscriptions** through **Paddle**, the
merchant of record: Paddle runs checkout, charges the card, and
handles VAT/sales tax worldwide. Kodra never sees card details.
Paddle's fee is **5% + $0.50** per transaction, and your Paddle
account must pass Paddle's business review before live payments.

| Product | Purpose | Pro | Team | Grants |
|---|---|---|---|---|
| **Kodra subscription** | Use Kodra itself | $19/mo | $49/mo | Chat + Run mode + GitHub Fix (`app_plan`), 400 / 1,200 credits/mo. **No API key.** |
| **Kodra API** | Developer API | $19/mo | $49/mo | API key + 1,000 requests or 3M tokens/mo (Pro), 4,000 or 10M (Team) (`api_plan`). **No Run/GitHub Fix.** |

Buying one never grants the other. Free: Ask chat (read-only,
50 credits/mo) + 50 API requests or 100k tokens/mo on a free key.

## Pricing safety (credits + hard caps)

Prices stay $19/$49; safety comes from caps enforced in code
(`kodra-core/server/usage_meter.py`), checked **before** paid work
starts, resetting on the 1st (UTC):

- **App credits:** Ask = 1, Run = 5, GitHub Fix = 10; greetings are
  free. Free 50/mo, Pro 400/mo, Team 1,200/mo.
- **Hard provider-spend cap** (conservative estimate at Gemini
  Flash-Lite rates $0.30/1M input + $2.50/1M output, +25% buffer,
  every fallback step metered): Free $0.50/mo, Pro $7/mo, Team
  $18/mo. Each action reserves its worst-case cost up front
  (Ask $0.05, Run $0.30, GitHub Fix $0.90) and settles to the
  metered estimate after, never above the reservation.
- **Margin math:** Paddle takes 5% + $0.50, so Pro nets $17.55 and
  Team $46.05. Worst-case provider spend is capped at $7 / $18, so
  margin before fixed hosting stays >= $10.55 / $28.05 per customer
  even if they use everything. Render Standard ($25/mo) is covered
  by ~3 Pro customers.
- **API:** request OR token cap, whichever first (table in API.md).
  Worst case all-output tokens: Pro 3M x $2.50/1M = $7.50 < $17.55
  net; Team 10M = $25.00 < $46.05 net.
- Admin `KODRA_API_KEY` bypasses credits; anonymous Ask stays
  gateway rate-limited. Exhausted credits return a friendly 429
  with no provider internals. Usage persists on the user/key record
  (Postgres in production, JSON fallback locally).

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
- **GitHub Fix for other users** still uses the server
  `GITHUB_TOKEN` (Isaac's repos). Paid app users pass the
  entitlement gate, but per-user GitHub App/OAuth is required
  before selling GitHub Fix publicly.
- **Provider quota:** paid usage spends Gemini/OpenRouter quota;
  free-tier provider keys will run out under paying load.
- Cancellation downgrades immediately rather than at period end
  (v1 simplification).

## Email verification + password reset (Resend)

Signup sends a verification link (24h, single-use); password reset
links expire in 1h, are single-use, and sign the user out
everywhere. Tokens are stored only as SHA-256 hashes. Unverified
users can log in and use Ask chat, but Paddle checkout and linking
an API key bought with the same email require a verified email.
Accounts created before this feature are grandfathered as verified.

Setup (Isaac, once):

1. Create a free account at resend.com (free tier: 3,000
   emails/month, 100/day).
2. Resend dashboard -> API Keys -> Create API Key.
3. Render -> Kodra-ai -> Environment: add `RESEND_API_KEY` with
   that key (Render only — never GitHub or chat), optionally
   `EMAIL_FROM` and `APP_BASE_URL=https://kodra-ai.onrender.com`.
   Save and wait for Live.
4. Test: create a new Kodra account with your own email, click the
   verification link; then log out and use Forgot password.

**Important:** the default sender `onboarding@resend.dev` can only
send to the Resend account owner's own email address. Before public
launch, add and verify a custom domain in Resend (Domains -> Add
Domain, DNS records) and set `EMAIL_FROM` to an address on it,
e.g. `Kodra <hello@yourdomain.com>`. Without `RESEND_API_KEY`,
email features are disabled and signup/login/checkout keep working
(new accounts are marked verified) so nobody is locked out.
