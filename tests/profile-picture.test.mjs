import test from "node:test"; import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL("../"+p,import.meta.url),"utf8");

test("default profile view: picture/initials, Edit only, no permanent Save/Cancel",()=>{
  const s=read("src/components/SettingsPage.tsx");
  for(const x of ["Change profile picture","Profile picture options","profileInitials(profileSavedName,user.email)",
    "Email verified.","Account created","<Pencil","editingProfile&&<>","setEditingProfile(false); showToast"])
    assert.ok(s.includes(x),x);
  assert.ok(!s.includes("Profile photo upload is not available yet"));
  // toast auto-dismisses after 3s
  assert.ok(s.includes("setTimeout(()=>setToast(\"\"),3000)"));
  // PR #106 focus fix preserved: local draft, no API per keystroke
  assert.ok(s.includes("onChange={e=>{setProfileDraft(e.target.value)"));
});

test("picture menu + crop modal wiring",()=>{
  const s=read("src/components/SettingsPage.tsx");
  for(const x of ["Take a photo","Choose from gallery","Upload image","Remove profile picture",
    'capture="environment"',"Crop preview","Drag to reposition","Zoom in","Zoom out",
    "Rotate image","Change image","Save picture","role=\"progressbar\"",
    "if(pictureBusy||!cropSrc) return"]) assert.ok(s.includes(x),x);
  // picture replaced only after server confirms
  const save=s.slice(s.indexOf("const savePicture"));
  assert.ok(save.indexOf("res.ok") < save.indexOf("setAvatar(dataUri"));
  assert.ok(s.includes('"/api/auth/profile-picture"'));
});

test("avatar validation + crop transform math",async()=>{
  const { validateAvatarFile, cropSourceRect, AVATAR_MAX_BYTES } =
    await import("../src/avatar.ts");
  assert.equal(validateAvatarFile({type:"image/png",size:1000,name:"a.png"}),null);
  assert.equal(validateAvatarFile({type:"image/webp",size:1000,name:"a.webp"}),null);
  assert.ok(validateAvatarFile({type:"image/gif",size:1000,name:"a.gif"}));
  assert.ok(validateAvatarFile({type:"image/png",size:AVATAR_MAX_BYTES+1,name:"a.png"}));
  const center=cropSourceRect(800,600,1,0,0,0);
  assert.equal(center.size,600); assert.equal(center.sx,100); assert.equal(center.sy,0);
  const zoomed=cropSourceRect(800,600,2,0,0,0);
  assert.equal(zoomed.size,300);
  const panned=cropSourceRect(800,600,1,10000,0,0); // clamped inside image
  assert.ok(panned.sx>=0 && panned.sx+panned.size<=800);
  const rotated=cropSourceRect(800,600,1,0,0,90);
  assert.equal(rotated.rotated,true); assert.equal(rotated.size,600);
});

test("global sync: sidebar + dropdown + settings share avatar state",()=>{
  const sb=read("src/components/Sidebar.tsx");
  assert.ok(sb.includes("useAvatar") && sb.includes("avatarUri ? <img"));
  const app=read("src/App.tsx");
  assert.ok(app.includes("onAvatarChange") && app.includes("has_avatar: hasAvatar"));
  const gw=read("server.ts");
  for(const m of ["get","put","delete"])
    assert.ok(gw.includes(`app.${m}("/api/auth/profile-picture", proxyToPy)`),m);
});
