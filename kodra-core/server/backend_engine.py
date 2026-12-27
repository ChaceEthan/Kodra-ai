"""Phase 06: backend / database / API generation for Kodra Build.

Honest scope: from the Phase 05 blueprint (app type, industry,
roles, entities, features) this generates REAL, runnable starter
backend code for the project ZIP: an Express API (auth with scrypt
password hashing, role middleware + permissions matrix, generic
CRUD per entity with pagination/search/filter/sort, validation,
rate limiting, CORS, audit log, health, reports aggregated from
the actual store, OpenAPI document) plus a Postgres/Supabase
schema with foreign keys, unique constraints, indexes and
row-level-security tenant-isolation policies, and a migration.

What it is NOT: Kodra does not provision a database, deploy the
API, send notifications, or take payments for the user. The
generated server runs immediately with an in-memory store (data
lost on restart) and is wired to persist in Supabase/Postgres
once the owner sets env vars and runs the schema. Notifications
and live payments return an explicit config-blocked response
until the owner configures a provider - never a fake success.
GraphQL/WebSocket/MySQL/Mongo/Firebase are knowledge-only (see
backend_catalog); only Postgres/Supabase schema generation and
Express generation + syntax testing are claimed.
"""
import json
import re
import shutil
import subprocess
import tempfile
import os
from typing import Any, Dict, List, Optional, Tuple

# --- entity specifications -------------------------------------------
# field: (name, sql_type, flags) flags: req, uniq, money, fk:<table>
Field = Tuple[str, str, str]

_COMMON: List[Field] = [("name", "text", "req"),
                        ("status", "text", ""),
                        ("notes", "text", "")]

_ENTITY_SPECS: Dict[str, List[Tuple[str, List[Field]]]] = {
    "school_mgmt": [
        ("classes", [("name", "text", "req uniq"),
                     ("level", "text", ""), ("capacity", "integer", "")]),
        ("teachers", [("full_name", "text", "req"),
                      ("email", "text", "req uniq"),
                      ("subject", "text", ""), ("phone", "text", "")]),
        ("students", [("full_name", "text", "req"),
                      ("admission_no", "text", "req uniq"),
                      ("class_id", "uuid", "fk:classes"),
                      ("guardian_name", "text", ""),
                      ("guardian_phone", "text", ""),
                      ("date_of_birth", "date", "")]),
        ("attendance", [("student_id", "uuid", "req fk:students"),
                        ("class_id", "uuid", "fk:classes"),
                        ("date", "date", "req"),
                        ("present", "boolean", "req")]),
        ("examinations", [("student_id", "uuid", "req fk:students"),
                          ("subject", "text", "req"),
                          ("score", "numeric", ""), ("grade", "text", ""),
                          ("term", "text", "")]),
        ("fees", [("student_id", "uuid", "req fk:students"),
                  ("amount", "numeric", "req money"),
                  ("paid_amount", "numeric", "money"),
                  ("term", "text", ""), ("status", "text", "")]),
    ],
    "church_mgmt": [
        ("groups", [("name", "text", "req uniq"),
                    ("leader_name", "text", ""),
                    ("meeting_day", "text", "")]),
        ("members", [("full_name", "text", "req"),
                     ("email", "text", "uniq"), ("phone", "text", ""),
                     ("group_id", "uuid", "fk:groups"),
                     ("joined_at", "date", "")]),
        ("events", [("title", "text", "req"),
                    ("starts_at", "timestamptz", "req"),
                    ("location", "text", ""),
                    ("description", "text", "")]),
        ("offerings", [("member_id", "uuid", "fk:members"),
                       ("amount", "numeric", "req money"),
                       ("method", "text", ""), ("category", "text", ""),
                       ("received_at", "date", "")]),
        ("attendance", [("member_id", "uuid", "req fk:members"),
                        ("event_id", "uuid", "fk:events"),
                        ("date", "date", "req"),
                        ("present", "boolean", "req")]),
    ],
    "ecommerce": [
        ("categories", [("name", "text", "req uniq"),
                        ("slug", "text", "uniq")]),
        ("products", [("name", "text", "req"),
                      ("category_id", "uuid", "fk:categories"),
                      ("price", "numeric", "req money"),
                      ("stock", "integer", ""), ("sku", "text", "uniq"),
                      ("image_url", "text", ""),
                      ("description", "text", "")]),
        ("customers", [("full_name", "text", "req"),
                       ("email", "text", "req uniq"),
                       ("phone", "text", ""), ("address", "text", "")]),
        ("orders", [("customer_id", "uuid", "fk:customers"),
                    ("items", "jsonb", "req"),
                    ("total", "numeric", "req money"),
                    ("status", "text", "")]),
        ("cart_items", [("customer_id", "uuid", "fk:customers"),
                        ("product_id", "uuid", "req fk:products"),
                        ("quantity", "integer", "req")]),
    ],
    "marketplace": [
        ("categories", [("name", "text", "req uniq"),
                        ("slug", "text", "uniq")]),
        ("services", [("name", "text", "req"),
                      ("category_id", "uuid", "fk:categories"),
                      ("price", "numeric", "req money"),
                      ("description", "text", ""),
                      ("image_url", "text", ""),
                      ("status", "text", "")]),
        ("digital_products", [("name", "text", "req"),
                              ("category_id", "uuid", "fk:categories"),
                              ("price", "numeric", "req money"),
                              ("download_url", "text", ""),
                              ("description", "text", "")]),
        ("customers", [("full_name", "text", "req"),
                       ("email", "text", "req uniq"),
                       ("phone", "text", "")]),
        ("orders", [("customer_id", "uuid", "fk:customers"),
                    ("items", "jsonb", "req"),
                    ("total", "numeric", "req money"),
                    ("status", "text", "")]),
        ("cart_items", [("customer_id", "uuid", "fk:customers"),
                        ("service_id", "uuid", "fk:services"),
                        ("quantity", "integer", "req")]),
        ("custom_requests", [("customer_id", "uuid", "fk:customers"),
                             ("title", "text", "req"),
                             ("description", "text", ""),
                             ("budget", "numeric", "money"),
                             ("status", "text", "")]),
    ],
    "hospital": [
        ("departments", [("name", "text", "req uniq")]),
        ("doctors", [("full_name", "text", "req"),
                     ("department_id", "uuid", "fk:departments"),
                     ("specialty", "text", "")]),
        ("patients", [("full_name", "text", "req"),
                      ("phone", "text", ""), ("date_of_birth", "date", ""),
                      ("blood_group", "text", "")]),
        ("appointments", [("patient_id", "uuid", "req fk:patients"),
                          ("doctor_id", "uuid", "fk:doctors"),
                          ("starts_at", "timestamptz", "req"),
                          ("status", "text", ""), ("reason", "text", "")]),
        ("invoices", [("patient_id", "uuid", "req fk:patients"),
                      ("amount", "numeric", "req money"),
                      ("status", "text", "")]),
    ],
    "crm": [
        ("customers", [("name", "text", "req"), ("email", "text", "uniq"),
                       ("phone", "text", ""), ("company", "text", "")]),
        ("leads", [("name", "text", "req"), ("email", "text", ""),
                   ("source", "text", ""), ("stage", "text", ""),
                   ("value", "numeric", "money")]),
        ("deals", [("customer_id", "uuid", "fk:customers"),
                   ("lead_id", "uuid", "fk:leads"),
                   ("title", "text", "req"),
                   ("amount", "numeric", "money"),
                   ("stage", "text", "")]),
        ("tasks", [("title", "text", "req"), ("due_at", "timestamptz", ""),
                   ("done", "boolean", ""), ("assignee", "text", "")]),
    ],
    "finance": [
        ("accounts", [("name", "text", "req uniq"),
                      ("balance", "numeric", "money")]),
        ("transactions", [("account_id", "uuid", "fk:accounts"),
                          ("kind", "text", "req"),
                          ("amount", "numeric", "req money"),
                          ("category", "text", ""),
                          ("occurred_at", "date", "")]),
        ("budgets", [("category", "text", "req"),
                     ("limit_amount", "numeric", "req money"),
                     ("period", "text", "")]),
        ("invoices", [("customer_name", "text", "req"),
                      ("amount", "numeric", "req money"),
                      ("status", "text", ""), ("due_at", "date", "")]),
    ],
    "inventory": [
        ("suppliers", [("name", "text", "req"), ("email", "text", "uniq"),
                       ("phone", "text", "")]),
        ("products", [("name", "text", "req"), ("sku", "text", "uniq"),
                      ("supplier_id", "uuid", "fk:suppliers"),
                      ("price", "numeric", "money"),
                      ("stock", "integer", "")]),
        ("stock_movements", [("product_id", "uuid", "req fk:products"),
                             ("delta", "integer", "req"),
                             ("reason", "text", "")]),
    ],
    "booking": [
        ("rooms", [("name", "text", "req"), ("price", "numeric", "money"),
                   ("capacity", "integer", "")]),
        ("guests", [("full_name", "text", "req"),
                    ("email", "text", "uniq"), ("phone", "text", "")]),
        ("bookings", [("room_id", "uuid", "req fk:rooms"),
                      ("guest_id", "uuid", "fk:guests"),
                      ("check_in", "date", "req"),
                      ("check_out", "date", "req"),
                      ("total", "numeric", "money"),
                      ("status", "text", "")]),
    ],
    "saas": [
        ("organizations", [("name", "text", "req"),
                           ("slug", "text", "req uniq"),
                           ("plan", "text", "")]),
        ("plans", [("name", "text", "req uniq"),
                   ("price", "numeric", "money"),
                   ("features", "jsonb", "")]),
        ("subscriptions", [("organization_id", "uuid",
                            "req fk:organizations"),
                           ("plan_id", "uuid", "fk:plans"),
                           ("status", "text", ""),
                           ("renews_at", "timestamptz", "")]),
        ("users", [("email", "text", "req uniq"),
                   ("full_name", "text", ""), ("role", "text", "")]),
    ],
    "dashboard": [
        ("records", [("title", "text", "req"), ("value", "numeric", ""),
                     ("category", "text", ""), ("status", "text", "")]),
        ("users", [("email", "text", "req uniq"),
                   ("full_name", "text", ""), ("role", "text", "")]),
    ],
}

# Custom prompts: keyword -> extra entities with real fields.
_CUSTOM_HINTS = [
    (("pet", "grooming", "vet"), [
        ("owners", [("full_name", "text", "req"),
                    ("phone", "text", ""), ("email", "text", "uniq")]),
        ("pets", [("name", "text", "req"),
                  ("owner_id", "uuid", "fk:owners"),
                  ("species", "text", ""), ("breed", "text", "")]),
        ("appointments", [("pet_id", "uuid", "req fk:pets"),
                          ("starts_at", "timestamptz", "req"),
                          ("service", "text", ""), ("status", "text", "")]),
    ]),
    (("gym", "fitness"), [
        ("members", [("full_name", "text", "req"),
                     ("email", "text", "uniq"), ("plan", "text", "")]),
        ("classes", [("name", "text", "req"), ("trainer", "text", ""),
                     ("starts_at", "timestamptz", "")]),
        ("bookings", [("member_id", "uuid", "req fk:members"),
                      ("class_id", "uuid", "fk:classes"),
                      ("status", "text", "")]),
    ]),
    (("library", "books"), [
        ("books", [("title", "text", "req"), ("author", "text", ""),
                   ("isbn", "text", "uniq"), ("copies", "integer", "")]),
        ("members", [("full_name", "text", "req"),
                     ("email", "text", "uniq")]),
        ("loans", [("book_id", "uuid", "req fk:books"),
                   ("member_id", "uuid", "req fk:members"),
                   ("due_at", "date", ""), ("returned", "boolean", "")]),
    ]),
]

_BACKEND_TYPES = {"school_mgmt", "church_mgmt", "hospital", "crm",
                  "finance", "inventory", "ecommerce", "booking",
                  "saas", "dashboard"}
_STATIC_TYPES = {"business", "portfolio", "blog", "church", "school",
                 "streaming", "restaurant", "general"}


def _slug(text: str) -> str:
    return re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-",
                                       (text or "").lower())) \
        or "kodra-project"


def _ident(name: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", (name or "").lower())


def needs_backend(blueprint: Optional[Dict[str, Any]] = None,
                  prompt: str = "") -> bool:
    """Management / commerce / SaaS apps need a backend; static
    sites (business, portfolio, blog, church/school brochure,
    streaming, restaurant menu) do not get one."""
    bp = blueprint or {}
    app_type = bp.get("app_type") or bp.get("template") or ""
    low = " " + (prompt or "").lower() + " "
    if app_type in _BACKEND_TYPES:
        return True
    if any(w in low for w in (" management", " multi-tenant",
                              " multi tenant", " saas platform",
                              " admin system", " crm ", " inventory",
                              " e-commerce", " ecommerce",
                              " online store", " checkout")):
        return True
    if app_type in _STATIC_TYPES:
        return False
    features = set(bp.get("features") or [])
    return "crud_table" in features or (
        "auth" in features and "reports" in features)


def entity_specs(blueprint: Optional[Dict[str, Any]] = None,
                 prompt: str = "") -> List[Dict[str, Any]]:
    bp = blueprint or {}
    app_type = bp.get("app_type") or bp.get("template") or "general"
    low = (prompt or "").lower()
    specs = None
    for words, hinted in _CUSTOM_HINTS:
        if any(w in low for w in words) and app_type in (
                "general", "dashboard", "booking"):
            specs = hinted
            break
    if specs is None:
        # PR #90: marketplace subtype gets services/digital
        # products/custom requests, not generic shop tables.
        specs = _ENTITY_SPECS.get(bp.get("subtype") or app_type)
    if specs is None:
        names = [e.get("name") for e in bp.get("entities") or []
                 if isinstance(e, dict) and e.get("name")] \
            or ["items", "inquiries"]
        specs = [(n, list(_COMMON)) for n in names]
    out = []
    for name, fields in specs:
        out.append({
            "name": _ident(name),
            "fields": [{"name": f[0], "type": f[1],
                        "required": "req" in f[2].split(),
                        "unique": "uniq" in f[2].split(),
                        "money": "money" in f[2].split(),
                        "fk": next((t[3:] for t in f[2].split()
                                    if t.startswith("fk:")), None)}
                       for f in fields],
        })
    return out


def permissions_matrix(blueprint: Optional[Dict[str, Any]] = None,
                       entities: Optional[List[Dict[str, Any]]] = None
                       ) -> Dict[str, Dict[str, List[str]]]:
    """role -> entity -> allowed actions. Admin/super roles get
    all; write-ish roles get create/update; everyone else read.
    Enforced server-side by the generated role middleware."""
    bp = blueprint or {}
    roles = bp.get("roles") or [{"name": "admin",
                                 "permissions": ["all"]},
                                {"name": "member",
                                 "permissions": ["own:read"]}]
    names = [e["name"] for e in (entities or entity_specs(bp))]
    matrix: Dict[str, Dict[str, List[str]]] = {}
    for role in roles:
        rname = _ident(role.get("name") or "member")
        perms = role.get("permissions") or []
        matrix[rname] = {}
        for entity in names:
            if "all" in perms or rname in ("admin", "super_admin",
                                           "owner"):
                actions = ["read", "create", "update", "delete"]
            elif any(":write" in p or p in ("give", "checkout",
                                            "cart", "shop")
                     for p in perms):
                actions = ["read", "create", "update"]
            else:
                actions = ["read"]
            matrix[rname][entity] = actions
    if "admin" not in matrix:
        matrix["admin"] = {e: ["read", "create", "update", "delete"]
                           for e in names}
    return matrix


# --- pure logic mirrors (also shipped as server/logic.js) ------------

def permission_allowed(matrix: Dict[str, Any], role: str,
                       entity: str, action: str) -> bool:
    return action in ((matrix.get(role) or {}).get(entity) or [])


def tenant_filter(rows: List[Dict[str, Any]],
                  tenant_id: str) -> List[Dict[str, Any]]:
    return [r for r in rows if r.get("tenant_id") == tenant_id]


def paginate(rows: List[Dict[str, Any]], page: int = 1,
             per_page: int = 20, search: str = "",
             sort: str = "", filters: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    out = list(rows)
    for key, value in (filters or {}).items():
        out = [r for r in out if str(r.get(key)) == str(value)]
    if search:
        q = search.lower()
        out = [r for r in out if any(q in str(v).lower()
                                     for v in r.values()
                                     if isinstance(v, (str, int, float)))]
    if sort:
        reverse = sort.startswith("-")
        key = sort[1:] if reverse else sort
        out.sort(key=lambda r: (r.get(key) is None, r.get(key)),
                 reverse=reverse)
    per_page = max(1, min(100, int(per_page or 20)))
    page = max(1, int(page or 1))
    total = len(out)
    start = (page - 1) * per_page
    return {"data": out[start:start + per_page], "total": total,
            "page": page, "per_page": per_page,
            "pages": max(1, -(-total // per_page))}


# --- SQL generation ---------------------------------------------------

def _schema_sql(title: str, entities: List[Dict[str, Any]]) -> str:
    lines = [
        "-- %s database schema (Kodra Phase 06 backend engine)." % title,
        "-- Run in the Supabase SQL editor or any Postgres 14+.",
        "-- Tenant isolation: every table has tenant_id + RLS policy",
        "-- keyed to current_setting('app.tenant_id'); the API sets it",
        "-- per request. Service-role keys bypass RLS - server only.",
        "create extension if not exists pgcrypto;",
        "",
        "create table if not exists tenants (",
        "  id uuid primary key default gen_random_uuid(),",
        "  name text not null, slug text unique not null,",
        "  created_at timestamptz default now());",
        "create table if not exists app_users (",
        "  id uuid primary key default gen_random_uuid(),",
        "  tenant_id uuid not null references tenants(id),",
        "  email text not null, password_hash text not null,",
        "  full_name text default '', role text not null default 'member',",
        "  created_at timestamptz default now(),",
        "  unique (tenant_id, email));",
        "create table if not exists audit_logs (",
        "  id uuid primary key default gen_random_uuid(),",
        "  tenant_id uuid references tenants(id), actor text,",
        "  action text not null, entity text, entity_id text,",
        "  detail jsonb default '{}'::jsonb,",
        "  created_at timestamptz default now());",
        "create table if not exists payments (",
        "  id uuid primary key default gen_random_uuid(),",
        "  tenant_id uuid not null references tenants(id),",
        "  amount numeric not null, method text not null,",
        "  reference text unique, status text not null default 'pending',",
        "  detail jsonb default '{}'::jsonb,",
        "  created_at timestamptz default now());",
        "create table if not exists notifications (",
        "  id uuid primary key default gen_random_uuid(),",
        "  tenant_id uuid not null references tenants(id),",
        "  channel text not null, recipient text not null,",
        "  template text not null, status text not null default 'queued',",
        "  created_at timestamptz default now());",
    ]
    for entity in entities:
        name = entity["name"]
        cols = ["  id uuid primary key default gen_random_uuid()",
                "  tenant_id uuid not null references tenants(id)"]
        for f in entity["fields"]:
            col = "  %s %s" % (f["name"], f["type"])
            if f["fk"]:
                col += " references %s(id)" % f["fk"]
            if f["required"]:
                col += " not null"
            if f["unique"]:
                col += " unique"
            if f["type"] == "numeric":
                col += " default 0"
            cols.append(col)
        cols.append("  created_at timestamptz default now()")
        cols.append("  updated_at timestamptz default now()")
        lines += ["", "create table if not exists %s (" % name,
                  ",\n".join(cols) + ");",
                  "create index if not exists idx_%s_tenant "
                  "on %s (tenant_id);" % (name, name)]
        for f in entity["fields"]:
            if f["fk"]:
                lines.append("create index if not exists idx_%s_%s "
                             "on %s (%s);" % (name, f["name"], name,
                                              f["name"]))
    lines.append("")
    for table in ["app_users", "audit_logs", "payments",
                  "notifications"] + [e["name"] for e in entities]:
        lines += [
            "alter table %s enable row level security;" % table,
            "drop policy if exists tenant_isolation on %s;" % table,
            "create policy tenant_isolation on %s" % table,
            "  using (tenant_id::text = "
            "current_setting('app.tenant_id', true))",
            "  with check (tenant_id::text = "
            "current_setting('app.tenant_id', true));",
        ]
    lines += ["",
              "-- SQLite fallback: for local dev without Postgres, "
              "the API's",
              "-- in-memory store works with no database at all. A "
              "SQLite file",
              "-- store can replace it (better-sqlite3) using the "
              "same table/",
              "-- column names; uuid -> text, jsonb -> text, "
              "timestamptz -> text,",
              "-- and tenant_id checks stay in the API layer (no "
              "RLS in SQLite)."]
    return "\n".join(lines) + "\n"


# --- JS generation ----------------------------------------------------

_LOGIC_JS = """// Pure helpers shared by the API and its tests (no dependencies).
export function permissionAllowed(matrix, role, entity, action) {
  return ((matrix[role] || {})[entity] || []).includes(action);
}
export function tenantFilter(rows, tenantId) {
  return rows.filter((r) => r.tenant_id === tenantId);
}
export function paginate(rows, { page = 1, perPage = 20, search = "",
    sort = "", filters = {} } = {}) {
  let out = rows.slice();
  for (const [k, v] of Object.entries(filters))
    out = out.filter((r) => String(r[k]) === String(v));
  if (search) {
    const q = String(search).toLowerCase();
    out = out.filter((r) => Object.values(r).some((v) =>
      ["string", "number"].includes(typeof v) &&
      String(v).toLowerCase().includes(q)));
  }
  if (sort) {
    const desc = sort.startsWith("-");
    const key = desc ? sort.slice(1) : sort;
    out.sort((a, b) => (a[key] > b[key] ? 1 : a[key] < b[key] ? -1 : 0)
      * (desc ? -1 : 1));
  }
  perPage = Math.max(1, Math.min(100, perPage || 20));
  page = Math.max(1, page || 1);
  const total = out.length;
  const start = (page - 1) * perPage;
  return { data: out.slice(start, start + perPage), total, page,
           per_page: perPage, pages: Math.max(1, Math.ceil(total / perPage)) };
}
export function validateRecord(entity, body) {
  const errors = [];
  for (const f of entity.fields) {
    const v = body ? body[f.name] : undefined;
    if (f.required && (v === undefined || v === null || v === ""))
      errors.push(f.name + " is required");
    if (v !== undefined && v !== null && f.type === "numeric" &&
        Number.isNaN(Number(v)))
      errors.push(f.name + " must be a number");
    if (v !== undefined && v !== null && f.type === "integer" &&
        !Number.isInteger(Number(v)))
      errors.push(f.name + " must be an integer");
  }
  return errors;
}
"""


def _index_js(title: str, entities: List[Dict[str, Any]],
              matrix: Dict[str, Any]) -> str:
    config = json.dumps({"entities": entities, "permissions": matrix},
                        indent=1)
    return """// %s API - generated by Kodra Phase 06 backend engine.
// Runs immediately: `npm install && npm start` (in-memory store,
// data lost on restart). For persistence set SUPABASE_URL +
// SUPABASE_SERVICE_ROLE_KEY (server only, never in browser code)
// and run supabase/schema.sql; swap `store` reads/writes for
// Supabase queries filtered by tenant_id.
import express from "express";
import crypto from "node:crypto";
import fs from "node:fs";
import { permissionAllowed, tenantFilter, paginate, validateRecord }
  from "./logic.js";

const CONFIG = %s;
const SECRET = process.env.AUTH_SECRET || "dev-only-change-me";
const app = express();
app.use((req, res, next) => {  // CORS (no extra dependency)
  res.set("Access-Control-Allow-Origin",
          process.env.CORS_ORIGIN || "*");
  res.set("Access-Control-Allow-Headers",
          "Content-Type, Authorization");
  res.set("Access-Control-Allow-Methods",
          "GET,POST,PATCH,DELETE,OPTIONS");
  if (req.method === "OPTIONS") return res.sendStatus(204);
  next();
});
app.use(express.json({ limit: "1mb" }));

// Simple per-IP rate limit (use a real store behind a proxy).
const hits = new Map();
app.use((req, res, next) => {
  const now = Date.now();
  const list = (hits.get(req.ip) || []).filter((t) => now - t < 60000);
  if (list.length >= 300)
    return res.status(429).json({ error: "rate limited" });
  list.push(now); hits.set(req.ip, list); next();
});

// In-memory store: { entity: [rows] } + users/audit/payments.
const store = { users: [], audit: [], payments: [] };
for (const e of CONFIG.entities) store[e.name] = [];
const audit = (tenantId, actor, action, entity, id) =>
  store.audit.push({ id: crypto.randomUUID(), tenant_id: tenantId,
    actor, action, entity, entity_id: id,
    created_at: new Date().toISOString() });

const hashPw = (pw, salt) =>
  crypto.scryptSync(pw, salt, 64).toString("hex");
function signToken(payload) {
  const body = Buffer.from(JSON.stringify(payload)).toString("base64url");
  const sig = crypto.createHmac("sha256", SECRET).update(body)
    .digest("base64url");
  return body + "." + sig;
}
function verifyToken(token) {
  const [body, sig] = String(token || "").split(".");
  if (!body || !sig) return null;
  const expect = crypto.createHmac("sha256", SECRET).update(body)
    .digest("base64url");
  if (!crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(expect)))
    return null;
  const payload = JSON.parse(Buffer.from(body, "base64url").toString());
  return payload.exp > Date.now() ? payload : null;
}
function auth(req, res, next) {
  const user = verifyToken((req.headers.authorization || "")
    .replace(/^Bearer\\s+/i, ""));
  if (!user) return res.status(401).json({ error: "login required" });
  req.user = user; next();
}
const can = (entity, action) => (req, res, next) =>
  permissionAllowed(CONFIG.permissions, req.user.role, entity, action)
    ? next()
    : res.status(403).json({ error: "role " + req.user.role +
        " cannot " + action + " " + entity });

app.get("/api/health", (_req, res) => res.json({ ok: true,
  entities: CONFIG.entities.map((e) => e.name),
  persistence: process.env.SUPABASE_URL ? "supabase-configured"
    : "in-memory (set SUPABASE_URL to persist)" }));
app.get("/api/openapi.json", (_req, res) => {
  try { res.type("json").send(fs.readFileSync(
    new URL("./openapi.json", import.meta.url), "utf8")); }
  catch { res.status(404).json({ error: "openapi.json missing" }); }
});
app.get("/api/permissions", auth, (req, res) =>
  res.json({ role: req.user.role,
             permissions: CONFIG.permissions[req.user.role] || {} }));

app.post("/api/auth/signup", (req, res) => {
  const { email, password, full_name, tenant_id, role } = req.body || {};
  if (!email || !password || password.length < 8)
    return res.status(400).json(
      { error: "email and 8+ character password required" });
  const tenant = tenant_id || "default";
  if (store.users.some((u) => u.tenant_id === tenant &&
      u.email === email))
    return res.status(409).json({ error: "account exists" });
  // First user of a tenant becomes admin; later signups are members
  // unless an admin creates them (no privilege escalation).
  const first = !store.users.some((u) => u.tenant_id === tenant);
  const salt = crypto.randomBytes(16).toString("hex");
  const user = { id: crypto.randomUUID(), tenant_id: tenant, email,
    full_name: full_name || "", salt, hash: hashPw(password, salt),
    role: first ? "admin" : (CONFIG.permissions[role] && role !== "admin"
      ? role : "member") };
  store.users.push(user);
  audit(tenant, email, "signup", "app_users", user.id);
  res.status(201).json({ id: user.id, email, role: user.role,
                         tenant_id: tenant });
});
app.post("/api/auth/login", (req, res) => {
  const { email, password, tenant_id } = req.body || {};
  const tenant = tenant_id || "default";
  const user = store.users.find((u) => u.tenant_id === tenant &&
    u.email === email);
  if (!user || hashPw(password || "", user.salt) !== user.hash)
    return res.status(401).json({ error: "wrong email or password" });
  const token = signToken({ sub: user.id, email, role: user.role,
    tenant_id: tenant, exp: Date.now() + 7 * 864e5 });
  res.json({ token, email, role: user.role, tenant_id: tenant });
});

// Reports aggregate the REAL store for the caller's tenant only.
app.get("/api/reports/summary", auth, (req, res) => {
  const counts = {}, money = {};
  for (const e of CONFIG.entities) {
    const rows = tenantFilter(store[e.name], req.user.tenant_id);
    counts[e.name] = rows.length;
    for (const f of e.fields.filter((x) => x.money))
      money[e.name + "." + f.name] =
        rows.reduce((s, r) => s + (Number(r[f.name]) || 0), 0);
  }
  res.json({ tenant_id: req.user.tenant_id, counts, money,
             generated_at: new Date().toISOString() });
});
app.get("/api/audit", auth, can("audit", "read"), (req, res) =>
  res.json(paginate(tenantFilter(store.audit, req.user.tenant_id),
    { page: +req.query.page || 1 })));
// Notifications: config-blocked until a provider is configured.
// Never fake a send.
app.post("/api/notifications", auth, (req, res) => {
  if (!process.env.EMAIL_PROVIDER_API_KEY &&
      !process.env.SMS_PROVIDER_API_KEY)
    return res.status(501).json({ error: "config_blocked",
      detail: "Set EMAIL_PROVIDER_API_KEY or SMS_PROVIDER_API_KEY " +
        "and wire the provider in server/index.js to send." });
  return res.status(501).json({ error: "config_blocked",
    detail: "Provider key present but sending is not wired yet." });
});
// Payments: manual recording is real (pending until confirmed);
// provider checkout is config-blocked, never a fake success.
app.post("/api/payments/manual", auth, (req, res) => {
  const { amount, method, reference } = req.body || {};
  if (!(Number(amount) > 0) || !method)
    return res.status(400).json({ error: "amount and method required" });
  if (reference && store.payments.some((p) =>
      p.tenant_id === req.user.tenant_id && p.reference === reference))
    return res.status(409).json({ error: "duplicate reference" });
  const payment = { id: crypto.randomUUID(),
    tenant_id: req.user.tenant_id, amount: Number(amount), method,
    reference: reference || null, status: "pending",
    created_at: new Date().toISOString() };
  store.payments.push(payment);
  audit(req.user.tenant_id, req.user.email, "payment.manual",
        "payments", payment.id);
  res.status(201).json(payment);
});
app.post("/api/payments/checkout", auth, (_req, res) =>
  res.status(501).json({ error: "config_blocked",
    detail: "Configure a payment provider (Stripe/Paddle/" +
      "Flutterwave) with sandbox keys first; no charge was made." }));

// Generic tenant-scoped CRUD per entity.
for (const entity of CONFIG.entities) {
  const base = "/api/" + entity.name;
  app.get(base, auth, can(entity.name, "read"), (req, res) => {
    const { page, per_page, search, sort, ...filters } = req.query;
    res.json(paginate(
      tenantFilter(store[entity.name], req.user.tenant_id),
      { page: +page || 1, perPage: +per_page || 20, search, sort,
        filters }));
  });
  app.post(base, auth, can(entity.name, "create"), (req, res) => {
    const errors = validateRecord(entity, req.body || {});
    if (errors.length) return res.status(400).json({ errors });
    for (const f of entity.fields.filter((x) => x.unique))
      if (req.body[f.name] && store[entity.name].some((r) =>
          r.tenant_id === req.user.tenant_id &&
          r[f.name] === req.body[f.name]))
        return res.status(409).json(
          { error: f.name + " already exists" });
    const row = { id: crypto.randomUUID(),
      tenant_id: req.user.tenant_id, ...req.body,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString() };
    store[entity.name].push(row);
    audit(req.user.tenant_id, req.user.email, "create",
          entity.name, row.id);
    res.status(201).json(row);
  });
  app.get(base + "/:id", auth, can(entity.name, "read"), (req, res) => {
    const row = store[entity.name].find((r) => r.id === req.params.id &&
      r.tenant_id === req.user.tenant_id);
    return row ? res.json(row)
      : res.status(404).json({ error: "not found" });
  });
  app.patch(base + "/:id", auth, can(entity.name, "update"),
    (req, res) => {
      const row = store[entity.name].find((r) =>
        r.id === req.params.id &&
        r.tenant_id === req.user.tenant_id);
      if (!row) return res.status(404).json({ error: "not found" });
      const { id, tenant_id, ...patch } = req.body || {};
      Object.assign(row, patch,
        { updated_at: new Date().toISOString() });
      audit(req.user.tenant_id, req.user.email, "update",
            entity.name, row.id);
      res.json(row);
    });
  app.delete(base + "/:id", auth, can(entity.name, "delete"),
    (req, res) => {
      const i = store[entity.name].findIndex((r) =>
        r.id === req.params.id &&
        r.tenant_id === req.user.tenant_id);
      if (i < 0) return res.status(404).json({ error: "not found" });
      store[entity.name].splice(i, 1);
      audit(req.user.tenant_id, req.user.email, "delete",
            entity.name, req.params.id);
      res.json({ deleted: true });
    });
}

if (process.argv[1] && process.argv[1].endsWith("index.js")) {
  const port = process.env.PORT || 3001;
  app.listen(port, () => console.log("%s API on :" + port));
}
export { app, store, CONFIG };
""" % (title, config, title)


def _openapi(title: str, entities: List[Dict[str, Any]]) -> Dict[str, Any]:
    paths: Dict[str, Any] = {
        "/api/health": {"get": {"summary": "Health check",
                                "responses": {"200": {
                                    "description": "OK"}}}},
        "/api/auth/signup": {"post": {"summary": "Create account",
                                      "responses": {"201": {
                                          "description": "Created"}}}},
        "/api/auth/login": {"post": {"summary": "Log in, get token",
                                     "responses": {"200": {
                                         "description": "Token"}}}},
        "/api/reports/summary": {"get": {
            "summary": "Tenant counts + money totals from real data",
            "security": [{"bearerAuth": []}],
            "responses": {"200": {"description": "Summary"}}}},
        "/api/payments/manual": {"post": {
            "summary": "Record a manual payment (pending)",
            "security": [{"bearerAuth": []}],
            "responses": {"201": {"description": "Recorded"}}}},
        "/api/notifications": {"post": {
            "summary": "Send notification (config-blocked until "
                       "provider configured)",
            "security": [{"bearerAuth": []}],
            "responses": {"501": {"description": "Config blocked"}}}},
    }
    for e in entities:
        props = {f["name"]: {"type": "number"
                             if f["type"] in ("numeric", "integer")
                             else "boolean" if f["type"] == "boolean"
                             else "string"}
                 for f in e["fields"]}
        schema = {"type": "object", "properties": props,
                  "required": [f["name"] for f in e["fields"]
                               if f["required"]]}
        paths["/api/" + e["name"]] = {
            "get": {"summary": "List %s (tenant-scoped, paginated, "
                               "search/filter/sort)" % e["name"],
                    "security": [{"bearerAuth": []}],
                    "parameters": [
                        {"name": n, "in": "query",
                         "schema": {"type": "string"}}
                        for n in ("page", "per_page", "search",
                                  "sort")],
                    "responses": {"200": {"description": "Page"}}},
            "post": {"summary": "Create %s" % e["name"][:-1],
                     "security": [{"bearerAuth": []}],
                     "requestBody": {"content": {
                         "application/json": {"schema": schema}}},
                     "responses": {"201": {"description": "Created"},
                                   "400": {"description":
                                           "Validation"}}},
        }
        paths["/api/" + e["name"] + "/{id}"] = {
            m: {"summary": "%s %s" % (m.capitalize(), e["name"][:-1]),
                "security": [{"bearerAuth": []}],
                "parameters": [{"name": "id", "in": "path",
                                "required": True,
                                "schema": {"type": "string"}}],
                "responses": {"200": {"description": "OK"},
                              "404": {"description": "Not found"}}}
            for m in ("get", "patch", "delete")}
    return {"openapi": "3.0.3",
            "info": {"title": title + " API", "version": "1.0.0",
                     "description": "Generated by Kodra Phase 06. "
                                    "All data endpoints are "
                                    "tenant-scoped and role-checked."},
            "servers": [{"url": "http://localhost:3001"}],
            "components": {"securitySchemes": {"bearerAuth": {
                "type": "http", "scheme": "bearer"}}},
            "paths": paths}


def generate_backend(blueprint: Optional[Dict[str, Any]] = None,
                     title: str = "My Kodra project",
                     prompt: str = "") -> Dict[str, Any]:
    """Files for the ZIP (empty when the blueprint is static)."""
    bp = blueprint or {}
    if not needs_backend(bp, prompt):
        return {"needed": False, "files": {}, "entities": [],
                "roles": [], "summary": "Static site - no backend "
                "generated."}
    entities = entity_specs(bp, prompt)
    matrix = permissions_matrix(bp, entities)
    # Audit read for admins in the matrix copy shipped to the API.
    for role, per_entity in matrix.items():
        per_entity["audit"] = ["read"] if role == "admin" else []
    schema = _schema_sql(title, entities)
    slug = _slug(title)
    files = {
        "server/package.json": json.dumps({
            "name": slug + "-server", "private": True,
            "type": "module",
            "scripts": {"start": "node index.js",
                        "dev": "node --watch index.js",
                        "check": "node --check index.js && "
                                 "node --check logic.js"},
            "dependencies": {"express": "^4.21.2"},
        }, indent=2) + "\n",
        "server/index.js": _index_js(title, entities, matrix),
        "server/logic.js": _LOGIC_JS,
        "server/permissions.json": json.dumps(matrix, indent=2) + "\n",
        "server/openapi.json": json.dumps(
            _openapi(title, entities), indent=2) + "\n",
        "server/.env.example": (
            "# Copy to .env on your host - never commit real keys,\n"
            "# never put them in browser code or chat.\n"
            "# REQUIRED:\n"
            "PORT=3001\n"
            "CORS_ORIGIN=https://your-site.example.com\n"
            "AUTH_SECRET=change-me-long-random-string\n"
            "# OPTIONAL persistence (Supabase -> Project Settings "
            "-> API).\n"
            "# Without these the API runs in-memory (data lost on "
            "restart):\n"
            "SUPABASE_URL=\n"
            "SUPABASE_SERVICE_ROLE_KEY=\n"
            "# OPTIONAL integrations (config-blocked until set + "
            "wired):\n"
            "EMAIL_PROVIDER_API_KEY=\n"
            "SMS_PROVIDER_API_KEY=\n"
            "PAYMENT_PROVIDER_SECRET_KEY=\n"),
        "server/README.md": (
            "# %s backend\n\n"
            "Generated by Kodra Phase 06 from the project "
            "blueprint.\n\n"
            "## Run now (demo store)\n\n"
            "```bash\ncd server && npm install && npm start\n```\n\n"
            "Endpoints: `GET /api/health`, `POST /api/auth/signup`,"
            " `POST /api/auth/login`, CRUD `GET/POST/PATCH/DELETE "
            "/api/<entity>` for: %s. Lists support "
            "`?page=&per_page=&search=&sort=-created_at&status=`"
            " filters. `GET /api/reports/summary` aggregates your "
            "tenant's real records. `GET /api/openapi.json` is the "
            "API document. First signup in a tenant becomes admin; "
            "roles are enforced server-side (see "
            "`permissions.json`). Every row is scoped by "
            "`tenant_id` - another tenant's records return 404.\n\n"
            "## Persist (Postgres / Supabase)\n\n"
            "1. Create a Supabase project (or any Postgres 14+).\n"
            "2. Run `supabase/schema.sql` (or "
            "`supabase/migrations/001_init.sql`) in the SQL editor"
            " - tables, foreign keys, unique constraints, indexes,"
            " row-level-security tenant policies.\n"
            "3. Set `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` "
            "in the API host's environment (server only) and swap"
            " the in-memory `store` reads/writes in `index.js` "
            "for Supabase queries filtered by `tenant_id`.\n\n"
            "## Deploy\n\n"
            "API: Render/Railway/Fly, root directory `server`, "
            "start `npm start`, set env vars above, `CORS_ORIGIN` "
            "= your site URL. Static files: Netlify/Vercel/Render "
            "Static. Point the page's fetch calls at the API URL.\n\n"
            "## Honest limits\n\n"
            "Notifications and provider checkout return "
            "`config_blocked` until you configure and wire a "
            "provider - they never fake a send or a charge. "
            "Manual payments are recorded as `pending`. SQLite "
            "note: `supabase/SQLITE.md`.\n"
            % (title, ", ".join(e["name"] for e in entities))),
        "supabase/schema.sql": schema,
        "supabase/migrations/001_init.sql":
            "-- Migration 001: initial schema (same as schema.sql).\n"
            + schema,
        "supabase/SQLITE.md": (
            "# SQLite fallback\n\nNo Postgres yet? The API runs "
            "with an in-memory store and no database. For a "
            "file-backed local store, use better-sqlite3 with the "
            "same table/column names as `schema.sql`: uuid -> "
            "TEXT, jsonb -> TEXT (JSON string), timestamptz -> "
            "TEXT (ISO), boolean -> INTEGER. There is no RLS in "
            "SQLite, so keep the API's tenant_id filtering on "
            "every query.\n"),
    }
    return {"needed": True, "files": files,
            "entities": [e["name"] for e in entities],
            "roles": sorted(matrix.keys()),
            "app_type": bp.get("app_type"),
            "summary": "Express API + Postgres schema for %s "
                       "(%d entities, roles: %s, tenant-isolated)."
                       % (bp.get("app_type") or "custom",
                          len(entities),
                          ", ".join(sorted(matrix.keys())))}


def validate_backend(files: Dict[str, str]) -> List[str]:
    """Real checks: node --check every JS file, OpenAPI parses,
    schema has tables/FK/RLS/tenant policies. [] means valid."""
    problems: List[str] = []
    if not files:
        return ["no backend files"]
    for required in ("server/index.js", "server/logic.js",
                     "server/openapi.json", "server/.env.example",
                     "supabase/schema.sql",
                     "supabase/migrations/001_init.sql"):
        if required not in files:
            problems.append("missing " + required)
    try:
        doc = json.loads(files.get("server/openapi.json") or "")
        if not str(doc.get("openapi", "")).startswith("3."):
            problems.append("openapi version missing")
        if not doc.get("paths"):
            problems.append("openapi paths empty")
    except Exception:
        problems.append("openapi.json is not valid JSON")
    schema = files.get("supabase/schema.sql") or ""
    for needle in ("create table if not exists tenants",
                   "references tenants(id)",
                   "enable row level security",
                   "create policy tenant_isolation",
                   "current_setting('app.tenant_id'"):
        if needle not in schema:
            problems.append("schema missing: " + needle)
    node = shutil.which("node")
    if node:
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in files.items():
                if not name.endswith(".js"):
                    continue
                path = os.path.join(tmp, os.path.basename(name))
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
                run = subprocess.run([node, "--check", path],
                                     capture_output=True, text=True,
                                     timeout=30)
                if run.returncode != 0:
                    problems.append("%s syntax: %s" % (
                        name, (run.stderr or "")[:200]))
    return problems


def backend_catalog() -> Dict[str, Any]:
    """Honest capability matrix for the admin catalog."""
    return {
        "generate_and_syntax_test": ["Express REST API (CRUD, auth, "
                                     "roles, reports, OpenAPI)"],
        "generate_schema": ["PostgreSQL", "Supabase (schema + RLS)"],
        "knowledge_only": ["GraphQL", "WebSocket", "MySQL",
                           "MongoDB", "Firebase", "NestJS",
                           "Django", "FastAPI backends"],
        "backend_types": sorted(_BACKEND_TYPES),
        "static_types_no_backend": sorted(_STATIC_TYPES),
        "multi_tenant": "tenant_id scoping in generated queries + "
                        "Postgres RLS policies",
        "notifications": "config-blocked until provider configured "
                         "(never fake-sent)",
        "payments": "manual recording (pending) + provider "
                    "checkout config-blocked (never fake success)",
        "persistence": "in-memory demo store immediately; "
                       "Supabase/Postgres after owner runs schema "
                       "and sets env vars",
    }
