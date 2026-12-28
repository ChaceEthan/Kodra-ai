import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");
test("My Apps is a page; sidebar shows History only",()=>{
  const s=read("src/components/Sidebar.tsx");
  assert.ok(s.includes("History"));
  assert.ok(s.includes("onOpenProjects"));
  assert.ok(!s.includes("/api/build/projects"),"sidebar must not list build projects");
  assert.ok(!s.includes("scrollIntoView"),"My Apps must open a page, not scroll");
  const page=read("src/components/ProjectsPage.tsx");
  assert.ok(page.includes('"/api/build/projects"'));
  for(const x of ["Publish","Rename","Duplicate","Archive","Delete","Import","New App","Search apps","Published","Other apps","Drafts"])
    assert.ok(page.includes(x),x);
  const app=read("src/App.tsx");
  assert.ok(app.includes('setView("my-apps")'));
  assert.ok(app.includes("<ProjectsPage"));
});
