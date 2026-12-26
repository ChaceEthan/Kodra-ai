# Kodra database (Postgres) — persistent accounts, API keys & billing

User accounts, login sessions, customer API keys, usage counters,
and pending Paddle billing claims live in **Postgres when
`DATABASE_URL` is set**. Without it, Kodra
falls back to JSON files — fine for local dev, but on Render's free
plan that disk is ephemeral and a restart **wipes customer keys**.
Set `DATABASE_URL` before charging anyone.

Tables (`kodra_users`, `kodra_sessions`, `kodra_api_keys`,
`kodra_billing_claims`) are created
automatically on first use. If the tables are empty and legacy JSON
files exist, their records are imported once (idempotent; restarts
never duplicate). Records are stored whole as JSONB plus indexed
columns for lookup by key hash / Paddle subscription / owner email.

If `DATABASE_URL` is set but Postgres is unreachable, the API returns
a friendly `503 storage_unavailable` and logs the failure — it does
**not** silently fall back to the ephemeral JSON file, because quietly
writing customer keys to a disk that will be wiped is worse than an
honest error. Check Render Logs for `Postgres storage ... failed`.

## Setup with Supabase (free tier)

1. Go to [supabase.com](https://supabase.com) → **New project**.
   Name it e.g. `kodra`, set a strong database password (save it in
   your password manager — you will need it in the connection string),
   pick the region closest to your Render service (Oregon → US West),
   and wait for the project to finish provisioning.
2. In the project: **Project Settings → Database → Connection string
   → URI**. Choose the **Connection pooling** string (host contains
   `pooler.supabase.com`, port **6543**, transaction mode) — that is
   the right choice for a small web service like Kodra on Render.
   It looks like:
   `postgresql://postgres.<project-ref>:[YOUR-PASSWORD]@aws-0-<region>.pooler.supabase.com:6543/postgres`
   Replace `[YOUR-PASSWORD]` with the password from step 1.
3. In **Render → Kodra-ai → Environment**, add:
   - `DATABASE_URL` = the full URI from step 2.
   **Only** in Render. Never in chat, GitHub, or code — it contains
   your database password.
4. **Save** and wait for the deploy to show **Live**.
5. Verify: open `https://kodra-ai.onrender.com/api/billing/config`
   (or `/api/agent/status`) — it must say `"storage": "postgres"`.
   `"storage": "file"` means `DATABASE_URL` is not set on the running
   service yet.
6. Persistence test: on the Kodra API page create a test key (or run
   the Paddle sandbox checkout), then in Render do **Manual Deploy →
   Deploy latest commit** (or wait for any redeploy) and confirm the
   key still appears in the key list and `GET /v1/usage` still works
   with it. Before this change, that redeploy would have wiped it.

Notes:

- TLS: Kodra adds `sslmode=require` automatically for non-local hosts
  unless your URL already sets `sslmode`.
- Prepared statements are disabled in the driver
  (`prepare_threshold=None`), which Supabase's transaction-mode pooler
  (PgBouncer) requires.
- Supabase free projects pause after a week of inactivity; a paused
  database makes the API return 503 until you unpause it in the
  Supabase dashboard. Upgrade or keep it warm before real launch.

## Alternative: Neon

[neon.tech](https://neon.tech) free Postgres works the same way:
create a project, copy the pooled connection string from the
dashboard, set it as `DATABASE_URL` in Render, verify
`"storage": "postgres"`.

## Local development

Leave `DATABASE_URL` unset: keys/claims go to
`kodra-core/api_keys.json` / `kodra-core/billing_claims.json`
(override with `KODRA_API_KEYS_FILE` / `KODRA_BILLING_FILE`).
To test against a local Postgres instead:
`DATABASE_URL=postgresql://user:pass@localhost:5432/kodra`.
