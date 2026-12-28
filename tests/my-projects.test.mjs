import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");
test("My projects is a page; sidebar shows Recent chats only",()=>{
  const s=read("src/components/Sidebar.tsx");
  assert.ok(s.includes("Recent chats"));
  assert.ok(s.includes("onOpenProjects"));
  assert.ok(!s.includes("/api/build/projects"),"sidebar must not list build projects");
  assert.ok(!s.includes("scrollIntoView"),"My projects must open a page, not scroll");
  const page=read("src/components/ProjectsPage.tsx");
  assert.ok(page.includes('"/api/build/projects"'));
  for(const x of ["Open","Publish","Rename","Duplicate","Archive","Delete","Import","New Project","Search projects"])
    assert.ok(page.includes(x),x);
  const app=read("src/App.tsx");
  assert.ok(app.includes('setView("projects")'));
  assert.ok(app.includes("<ProjectsPage"));
});
