import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");
test("+ menu keeps only important attach items, no internal dev tools",()=>{
  const s=read("src/components/AgentChat.tsx");
  for(const x of ["Camera","Photo gallery","Upload files","Upload ZIP project","Website reference","Import GitHub repository"])
    assert.ok(s.includes(x),x);
  for(const x of ["Code Completion","Model Architecture","Codebase Explorer","Training & Loss","Tokenizer Workbench","Causal Attention","visibleTools"])
    assert.ok(!s.includes(x),x);
});
test("dev tools gated to Settings > Developer admin only",()=>{
  const t=read("src/tools.ts");
  assert.match(t,/id: "generation"[^}]*developerOnly: true/);
  const app=read("src/App.tsx");
  assert.ok(app.includes('{developerMode && view === "generation"'));
  const settings=read("src/components/SettingsPage.tsx");
  assert.ok(settings.includes('active==="developer"&&isAdmin'));
  for(const x of ["Architecture","Codebase","Training","Tokenizer","Attention","Code Completion"])
    assert.ok(settings.includes(x),x);
});
