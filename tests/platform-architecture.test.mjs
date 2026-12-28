import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");
test("sidebar clean: no params/diagnostics/dev toggle, has platform nav",()=>{
  const s=read("src/components/Sidebar.tsx");
  for(const x of ["Playground","History","New App","My Apps","Gallery","API Projects","API Keys","Usage & Logs","Documentation","Billing","Settings","My account","Search Chats","New Chat"]) assert.ok(s.includes(x),x);
  assert.ok(!s.includes("params</span>")); assert.ok(!s.includes("Backend {")); assert.ok(!s.includes("Developer mode\n"));
});
test("settings centre sections + developer platform",()=>{
  const s=read("src/components/SettingsPage.tsx");
  for(const x of ["General","Profile","Appearance","AI &amp; Build","Personalization","Memory &amp; Data","Voice","Connections","Notifications","Security","Subscription","Usage","Super Admin"]) assert.ok(s.includes(x),x);
  const a=read("src/components/ApiPage.tsx");
  for(const x of ["Billing","Kodra App","Kodra API","50 requests/mo","100k tokens/mo"]) assert.ok(a.includes(x),x);
  const d=read("src/components/DeveloperConsole.tsx");
  for(const x of ["Developer Console","Usage & Logs","API Playground","/v1/chat/completions"]) assert.ok(d.includes(x),x);
});
test("preferences persisted backend + gateway",()=>{
  assert.ok(read("server.ts").includes("/api/auth/preferences"));
  assert.ok(read("kodra-core/server/backend.py").includes("/api/admin/overview"));
});
