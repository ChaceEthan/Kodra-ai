# Kodra billing (Paddle subscriptions)

Kodra sells API plans through **Paddle**, the merchant of record: Paddle
runs checkout, charges the card, and handles VAT/sales tax worldwide.
Kodra never sees card details. Paddle's fee is **5% + $0.50** per
transaction, and your Paddle account must pass Paddle's business review
before you can take live payments.

Plans: **Pro $19/mo** (5,000 requests/mo, 30/min) and **Team $49/mo**
(25,000 requests/mo, 120/min). Free stays admin/demo only.

## How it works

1. Customer enters their email on the dashboard **API** page and clicks
   **Subscribe**. The backend creates a short-lived checkout *claim*
   (`POST /api/billing/checkout-session`, rate-limited per IP).
2. Paddle.js opens checkout with `customData {claim_id, plan, email}`.
3. Paddle calls `POST /api/billing/paddle/webhook`. The signature
   (`Paddle-Signature: ts=…;h1=…`, HMAC-SHA256 over `ts:raw_body`) is
   verified; stale (>5 min) or bad signatures get 401.
4. On `subscription.created`/`activated` (or `transaction.completed`)
   Kodra creates a `kodra_live_…` API key with the plan's quota and
   stashes the plaintext only in the claim record.
5. The browser polls `GET /api/billing/claim/{claim_id}` and shows the
   key **once**; the plaintext is then wiped. Claims expire after 2h.
6. `subscription.updated` renewals/upgrades adjust plan + period end.
   `subscription.past_due` keeps access (grace while Paddle retries the
   card) and marks the status. `subscription.canceled`/`paused`
   downgrades the key to the free quota immediately (the key keeps
   working; "until period end" needs a scheduler — not in v1).
   Duplicate webhook deliveries are idempotent: one subscription, one key.

If billing env vars are unset, checkout returns a friendly 503 and the
dashboard shows "Billing is not set up yet."

## Setup (Isaac)

### 1. Paddle account + product

1. Create an account at <https://www.paddle.com> (start in **sandbox**:
   <https://sandbox-vendors.paddle.com>).
2. Complete business verification (Paddle reviews every seller; have ID
   and a description of Kodra ready — "API access to a coding assistant").
3. Catalog → Products → create **Kodra API**.
4. Add two recurring prices to it: **Pro $19/month** and
   **Team $49/month**. Copy each price id (`pri_…`).
5. Developer tools → Authentication → create a **client-side token**
   (`test_…` in sandbox, `live_…` in production). This token is
   publishable; it is not a secret.
6. Developer tools → Notifications → add a webhook destination:
   `https://kodra-ai.onrender.com/api/billing/paddle/webhook`
   Subscribe to: `subscription.created`, `subscription.activated`,
   `subscription.updated`, `subscription.canceled`,
   `subscription.paused`, `subscription.past_due`,
   `transaction.completed`. Copy the destination's **secret key**
   (`pdl_ntfset_…`). Never commit it or paste it in chat.

### 2. Render environment variables

Render → Kodra-ai → Environment. Set (sandbox values first):

| Variable | Value |
|---|---|
| `PADDLE_ENVIRONMENT` | `sandbox` (later `production`) |
| `PADDLE_CLIENT_TOKEN` | client-side token from step 1.5 |
| `PADDLE_WEBHOOK_SECRET` | webhook secret from step 1.6 |
| `PADDLE_PRICE_PRO` | Pro price id (`pri_…`) |
| `PADDLE_PRICE_TEAM` | Team price id (`pri_…`) |

Save, wait for the deploy to go Live, then check
`https://kodra-ai.onrender.com/api/billing/config` shows
`"enabled": true` and `"environment": "sandbox"`.

### 3. Sandbox test

1. Open <https://kodra-ai.onrender.com>, go to the **API** tool.
2. Enter your email, click **Subscribe** on Pro.
3. In the Paddle sandbox checkout pay with test card
   `4242 4242 4242 4242`, any future expiry, any CVC.
4. The page should show "Subscription active" and your new
   `kodra_live_…` key once — copy it.
5. Test it: usage checker on the same page, or
   `GET /v1/usage` with `Authorization: Bearer kodra_live_…`
   should show plan `pro`, quota 5000.
6. In Paddle sandbox, cancel the subscription; the key should drop to
   plan `free` (quota 100) within a minute.

### 4. Go live

Repeat step 1 in the production Paddle account (new product/prices,
`live_` client token, production webhook destination + secret), set
`PADDLE_ENVIRONMENT=production` with the production values in Render,
and do one real small purchase to verify end to end.

## Warnings before real launch

- **Storage:** set `DATABASE_URL` (Postgres/Supabase, see DATABASE.md)
  so keys, usage, and pending claims survive restarts. Only when it is
  unset do they fall back to JSON files on Render's ephemeral disk,
  where a restart **wipes customer keys** — never charge customers in
  that mode. Verify `"storage": "postgres"` at `/api/billing/config`.
- **Provider quota:** every paid request spends Gemini/OpenRouter quota.
  Free-tier provider keys will run out under paying load; use paid
  provider keys and check plan quotas cover your per-request cost.
- **Paddle review:** live payments wait on Paddle approving the account
  and product; sandbox works immediately.
- **No self-serve account yet:** customers get a key by email + claim
  page only. If they lose the key, an admin must reissue it (dashboard
  API page shows owner email + subscription status per key).
- Cancellation downgrades immediately rather than at period end (v1
  simplification); tell customers or add a scheduler later.
