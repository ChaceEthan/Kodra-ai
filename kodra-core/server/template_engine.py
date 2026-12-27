"""Master Template Engine (Phase 02): real manifests + source templates.

Loads templates/*/manifest.json, scores selection, composes modules with
dependency checks, customizes source (name/color/language), validates.
Honest scope: 3 reference templates with working source; other kinds fall
back to checklist generation in build_api.
"""
import json, os, re, shutil, subprocess

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "templates")
REQUIRED = ["id","name","description","category","version","stack","platforms",
            "pages","modules","dependencies","env","database","integrations",
            "build_command","test_command","deploy","compatibility","validation_status"]
# module -> required modules
# Guest-first: payments/orders/crud work without an account;
# only roles truly require auth (Isaac 2026-12-27).
MODULE_DEPS = {"payments":[],"orders":["cart"],"roles":["auth"],
               "reports":["dashboard"],"crud":[],"notifications":[],
               "audit":["dashboard"],"export":["dashboard"]}
KEYWORDS = {
 "business-website":["business","company","corporate","agency","consulting"],
 "school-management":["school management","students","fees","teacher","class","school system","school app"],
 "ecommerce-store":["ecommerce","e-commerce","shop","store","sell","products","cart","checkout"],
}

def load_manifests(root=None):
    root = root or ROOT; out=[]
    if not os.path.isdir(root): return out
    for name in sorted(os.listdir(root)):
        p=os.path.join(root,name,"manifest.json")
        if os.path.isfile(p):
            try:
                m=json.load(open(p)); m["_dir"]=os.path.join(root,name); out.append(m)
            except Exception: pass
    return out

def select_template(prompt, manifests=None):
    # PR #90: a marketplace SELLING school/church software is an
    # ecommerce store, never the school-management template.
    try:
        from .requirements import classify, prompt_for_scoring
    except Exception:
        try:
            from requirements import classify, prompt_for_scoring
        except Exception:
            classify = prompt_for_scoring = None
    if classify:
        cls = classify(prompt or "")
        if cls.get("subtype") == "marketplace":
            for m in (manifests or load_manifests()):
                if m["id"] == "ecommerce-store":
                    return m
            return None
        prompt = prompt_for_scoring(prompt or "")
    text=(prompt or "").lower(); best=None; best_score=0
    for m in (manifests or load_manifests()):
        score=sum(2 if " " in k else 1 for k in KEYWORDS.get(m["id"],[]) if k in text)
        score+=sum(1 for mod in m.get("modules",[]) if mod in text)
        if score>best_score: best,best_score=m,score
    return best if best_score>0 else None

def compose_modules(requested):
    """Resolve dependencies; returns (modules, added, errors)."""
    modules=list(dict.fromkeys(requested or [])); added=[]
    changed=True
    while changed:
        changed=False
        for mod in list(modules):
            for dep in MODULE_DEPS.get(mod,[]):
                if dep not in modules:
                    modules.append(dep); added.append(dep); changed=True
    return modules, added, []

def customize_source(template_dir, dest, app_name="My App", brand_color="#2563eb", language="en"):
    if os.path.exists(dest): shutil.rmtree(dest)
    shutil.copytree(template_dir, dest)
    for base,_,files in os.walk(dest):
        for f in files:
            if f.endswith((".html",".css",".js",".md",".json")):
                p=os.path.join(base,f); s=open(p,errors="ignore").read()
                s=s.replace("{{APP_NAME}}",app_name).replace("{{BRAND_COLOR}}",brand_color)
                s=re.sub(r'<html lang="[^"]*"', f'<html lang="{language}"', s)
                open(p,"w").write(s)
    return dest

def validate_template(template_dir):
    errors=[]
    mp=os.path.join(template_dir,"manifest.json")
    if not os.path.isfile(mp): return ["missing manifest.json"]
    try: m=json.load(open(mp))
    except Exception as e: return [f"manifest invalid json: {e}"]
    for f in REQUIRED:
        if f not in m: errors.append(f"manifest missing {f}")
    for f in ["index.html","styles.css","app.js","README.md"]:
        if not os.path.isfile(os.path.join(template_dir,f)): errors.append(f"missing {f}")
    if m.get("database") not in (None,"none"):
        for f in ["server/index.js","server/package.json","supabase/schema.sql",".env.example"]:
            if not os.path.isfile(os.path.join(template_dir,f)): errors.append(f"missing {f}")
    # JS syntax
    for base,_,files in os.walk(template_dir):
        for f in files:
            if f.endswith(".js"):
                r=subprocess.run(["node","--check",os.path.join(base,f)],capture_output=True,text=True)
                if r.returncode!=0: errors.append(f"js syntax {f}: {r.stderr.strip()[:200]}")
    return errors

def catalog():
    out=[]
    for m in load_manifests():
        errs=validate_template(m["_dir"])
        item={k:v for k,v in m.items() if not k.startswith("_")}
        item["validation"]={"valid":not errs,"errors":errs}
        out.append(item)
    return out
