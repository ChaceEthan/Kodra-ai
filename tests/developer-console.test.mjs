import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");

test("Sidebar developer console group + account",()=>{
  const s=read("src/components/Sidebar.tsx");
  for(const x of ["EXPLORE","Playground","History","BUILD","New App","My Apps","Gallery",
    "Developer Console","Overview","API Projects","API Keys","Usage & Logs","Models",
    "API Playground","Documentation","MANAGE","Billing","Settings","Account",
    "Help & Support","My Account","Log out","aria-expanded"])
    assert.ok(s.includes(x),x);
});

test("Developer console tabs, projects, keys, usage, playground, docs",()=>{
  const s=read("src/components/DeveloperConsole.tsx");
  for(const x of ["Developer Console","New API Project","idempotency_key",
    "Search API projects","Manage keys","View usage","Delete project",
    "Rotate","Revoke","account-wide","Usage & Logs","Requests by day",
    "kodra-1","Run request","Stop","Streaming is not supported yet",
    "Getting started","Authentication","Rate limits & quotas","Errors",
    "Copy code","/api/developer/overview","/api/developer/usage",
    "/v1/chat/completions","never prompts"])
    assert.ok(s.includes(x),x);
  // No duplicate ApiProjectsPage left in StudioPages
  assert.ok(!read("src/components/StudioPages.tsx").includes("ApiProjectsPage"));
});

test("Unified billing tabs, no duplicated console in billing",()=>{
  const s=read("src/components/ApiPage.tsx");
  for(const x of ["Billing","Kodra App","Kodra API",'role="tablist"',
    "400 credits/mo","1,200 credits/mo","50 requests/mo",
    "1,000 requests/mo","4,000 requests/mo","/api/developer/overview"])
    assert.ok(s.includes(x),x);
  for(const x of ["Developer overview","Model catalogue","Quick start",
    "Check usage","API playground","Kodra Developers"])
    assert.ok(!s.includes(x),x);
});

test("Gateway proxies developer console routes",()=>{
  const s=read("server.ts");
  for(const x of ["/api/developer/overview","/api/developer/usage",
    "/api/developer/models","/api/developer/projects/:projectId",
    "/api/auth/keys/:keyId/rotate","/api/auth/keys/:keyId/project"])
    assert.ok(s.includes(x),x);
});

test("App routes developer tabs and billing tab",()=>{
  const s=read("src/App.tsx");
  for(const x of ["DeveloperConsole","developerTab",'setView("billing")',
    '"api-usage": "usage"',"docs: \"docs\""])
    assert.ok(s.includes(x),x);
});
