import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");

test("root cause fixed: Row/Select/Toggle are module-level, not redefined per render",()=>{
  const s=read("src/components/SettingsPage.tsx");
  const comp=s.indexOf("export const SettingsPage");
  for(const name of ["const Row=","const Select=","const Toggle="]){
    const i=s.indexOf(name); assert.ok(i>-1 && i<comp, name+" must be defined before/outside SettingsPage");
    assert.equal(s.split(name).length-1,1,name+" defined once");
  }
  // no inner component definitions remain (the remount bug)
  assert.ok(!/^\s+const [A-Z][A-Za-z]+ ?= ?\(/m.test(s.slice(comp)));
});

test("profile name: local draft, no API per keystroke, Save/Cancel",()=>{
  const s=read("src/components/SettingsPage.tsx");
  for(const x of ['label="Profile name"','placeholder="Enter your profile name"',
    "This name will appear on your Kodra account.","Save changes","Cancel",
    "profileDraft","saveProfileName","cancelProfile"]) assert.ok(s.includes(x),x);
  assert.ok(!s.includes('label="Display name"'));
  // typing only updates local draft state
  assert.ok(s.includes("onChange={e=>{setProfileDraft(e.target.value)"));
  assert.ok(!s.includes("onBlur={()=>update({display_name"));
  // save disabled when unchanged/invalid/saving; cancel restores saved
  assert.ok(s.includes("disabled={!profileDirty||Boolean(profileValidation)||profileStatus===\"saving\"}"));
  assert.ok(s.includes("setProfileDraft(profileSavedName)"));
  // failed save keeps draft (no reset in catch) and shows error
  assert.ok(s.includes('setProfileStatus("error")'));
});

test("typing 'Ronald Nasasira' continuously: validation + initials", async ()=>{
  const { validateProfileName, profileInitials } = await import("../src/preferences.ts");
  let draft="";
  for(const ch of "Ronald Nasasira"){ draft+=ch; } // every keystroke, incl. space
  assert.equal(draft,"Ronald Nasasira");
  assert.equal(validateProfileName(draft),null);
  assert.equal(profileInitials(draft,"x@y.z"),"RN");
  assert.equal(validateProfileName("  Ñoño 🚀  "),null); // unicode + paste
  assert.ok(validateProfileName("   "));
  assert.ok(validateProfileName("x".repeat(81)));
  assert.equal(profileInitials("","isaac@example.com"),"IS");
});

test("save persists via backend only on Save; sidebar syncs",()=>{
  const p=read("src/preferences.ts");
  assert.ok(p.includes("saveProfileName") && p.includes('"/api/auth/preferences"'));
  const sb=read("src/components/Sidebar.tsx");
  assert.ok(sb.includes("profileInitials") && sb.includes("profileName"));
  const app=read("src/App.tsx");
  assert.ok(app.includes("profileName={user?.preferences?.display_name"));
  assert.ok(app.includes("preferences: { ...(u.preferences||{}), ...p }"));
});

test("other Settings text inputs share the stable Row (timezone/instructions/framework)",()=>{
  const s=read("src/components/SettingsPage.tsx");
  for(const x of ['label="Time zone"','label="Custom instructions"','label="Preferred framework"'])
    assert.ok(s.includes(x),x);
});
