import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");

test("Sidebar studio sections",()=>{
  const s=read("src/components/Sidebar.tsx");
  for(const x of ["EXPLORE","Playground","History","BUILD","New App","My Apps","Gallery",
    "Developer Console","API Projects","API Keys","Usage & Logs","Documentation","MANAGE","Billing","Settings",
    "Collapse sidebar"]) assert.ok(s.includes(x),x);
});

test("New App prompt-first, no blank preview, draft free",()=>{
  const s=read("src/components/StudioPages.tsx");
  for(const x of ["What do you want to build?","Build a website","Create an app",
    "Import project","Explore gallery","Save draft","creating a draft is free",
    "GitHub repository","Record voice note"]) assert.ok(s.includes(x),x);
});

test("Gallery Built with Kodra, categories, remix",()=>{
  const s=read("src/components/StudioPages.tsx");
  for(const x of ["Built with Kodra","Discover, explore, and customize",
    "Featured","E-commerce","Games and 3D","Booking systems","Management systems",
    "Remix with Kodra","Use in Build","Copy prompt","Original build prompt",
    "sandbox"]) assert.ok(s.includes(x),x);
});

test("Workspace dedicated, empty state, publish gated, split",()=>{
  const s=read("src/components/StudioPages.tsx");
  for(const x of ["Not started yet","No preview yet","Publish unlocks after",
    "Resize panels","Refresh preview","Fullscreen preview","real job events",
    "Back","My Apps"]) assert.ok(s.includes(x),x);
  const app=read("src/App.tsx");
  assert.ok(app.includes("/app/apps/"));
  assert.ok(app.includes("AppWorkspacePage"));
});

test("Empty build never incomplete/QA in chat",()=>{
  const plan=read("src/buildPlan.ts");
  assert.ok(plan.includes("if (!html || !html.trim()) return false;"));
  const chat=read("src/components/AgentChat.tsx");
  assert.ok(chat.includes("entry.build.html?.trim() && entry.build.qa"));
  const pub=read("src/components/PublishDialog.tsx");
  assert.ok(pub.includes("generated === false"));
  assert.ok(pub.includes("Nothing to repair"));
});

test("Gateway proxies studio routes",()=>{
  const s=read("server.ts");
  for(const x of ["/api/developer/projects","/api/build/gallery/remix","/api/build/jobs"])
    assert.ok(s.includes(x),x);
});
