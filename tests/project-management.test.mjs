import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");

test("My Apps compact: sections, search, New App, three-dot only",()=>{
  const page=read("src/components/ProjectsPage.tsx");
  for(const x of ["My Apps","New App","Search apps","Import",
    '"published"','"draft"',"Published","Other apps","Drafts",
    "Not started","Rename","Deployment",
    "Delete","Auto detect","Import Project","GitHub repository",
    "moved to trash","Undo","Needs repair"])
    assert.ok(page.includes(x),x);
  assert.ok(!page.includes(">\n                Open</button>"));
  // No excessive per-card button rows remain.
  assert.ok(!page.includes("Visit site"));
  assert.ok(!page.includes("Copy link"));
});

test("Publish dialog: slug, readiness, repair, visit/copy",()=>{
  const d=read("src/components/PublishDialog.tsx");
  for(const x of ["publish-readiness","Repair & Validate","Visit Website",
    "Copy Link","Update Deployment","URL slug","blockers"])
    assert.ok(d.includes(x),x);
});

test("Workspace compact toolbar, 4 tabs, device icons, secondary menu",()=>{
  const c=read("src/components/AgentChat.tsx");
  for(const x of ["Back to My Apps","Project menu","Visual editor",
    "Mobile","Tablet","Desktop",
    "Refresh preview","Fullscreen preview","Exact viewport width"])
    assert.ok(c.includes(x),x);
  assert.ok(c.includes('["chat", "preview", "code", "files"]'));
  assert.ok(!c.includes('"terminal", "tests"] as const'));
});

test("Gateway proxies all project routes incl repair",()=>{
  const s=read("server.ts");
  for(const x of ['app.post("/api/build/projects", proxyToPy)',
    "/publish-readiness","/repair","/restore-deleted","/duplicate",
    "/rename","/archive","/versions","app.put(\"/api/build/projects/:projectId\""])
    assert.ok(s.includes(x),x);
});
