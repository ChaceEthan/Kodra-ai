"""Kodra training scale-up dataset builder (torch-free, deterministic).

Builds chat-format JSONL from Kodra-owned, curated sources only:
knowledge/*.json (58 verified entries), templates/*/manifest.json, and the
synthetic tool-calling generator (datasets/tool_dataset.py, scalable to the
50k-example Track A target). No customer code, no secrets: every record is
secret-scanned and license-tagged, deduped by normalized-content hash, and
split train/val/test deterministically by hash (no leakage of duplicates).
"""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path

ALLOWED_LICENSES = {"Kodra-original", "MIT", "Apache-2.0", "BSD", "ISC", "CC0", "Unlicense"}
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|postgres://[^:]+:[^@]+@)")

def _hash(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text.strip().lower()).encode()).hexdigest()

def _split(h: str) -> str:
    n = int(h[:8], 16) % 100
    return "train" if n < 90 else ("val" if n < 95 else "test")

def _record(task_type, user, assistant, source, license_="Kodra-original", step=None):
    if license_ not in ALLOWED_LICENSES:
        return None
    blob = user + "\n" + assistant
    if SECRET_RE.search(blob) or not user.strip() or not assistant.strip():
        return None
    h = _hash(blob)
    rec = {"id": h[:16], "task_type": task_type, "source": source, "license": license_,
           "split": _split(h),
           "messages": [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]}
    if step is not None:
        rec["step"] = step
    return rec

# Exact prefix the B4 full-eval cell puts before each GitHub Fix prompt.
# Training user text must match it, or the model never sees the eval format.
PROTOCOL = ('Follow the Kodra agent protocol: one JSON tool call per step, '
            'read before edit, run tests after edit, finish with {"final": ...}.')

def _valid_step(text: str, taught_tools) -> bool:
    """Assistant turn must be ONLY one JSON tool call or {"final": ...}."""
    try:
        obj = json.loads(text)
    except ValueError:
        return False
    if not isinstance(obj, dict):
        return False
    if "final" in obj:
        return bool(str(obj["final"]).strip())
    return obj.get("tool") in taught_tools and isinstance(obj.get("args"), dict)

def _tool_records(ex, taught_tools):
    """One record per assistant step of a synthetic trajectory.

    B4 HOLD root cause (2026-12-28): the old builder stored str(ex) -- the
    ToolExample dataclass repr -- as the assistant message and omitted the
    task from the user message, so the model learned to emit ToolExample(...)
    text (JSON validity 0.0, tool match 0.0). Now: user = PROTOCOL + task
    (exactly the B4 prompt for step 0; later steps append prior assistant
    JSON + observations as history), assistant = only that step's JSON.
    """
    records, history, step = [], [], 0
    for role, text in ex.turns:
        if role == "assistant":
            if _valid_step(text, taught_tools):
                user = f"{PROTOCOL}\nTask: {ex.task}"
                if history:
                    user += "\n\nPrevious steps:\n" + "\n".join(history)
                r = _record("github_fix", user, text,
                            f"synthetic:tool_dataset:{ex.category}", step=step)
                if r:
                    r["first"] = not history
                    records.append(r)
            history.append(f"Assistant: {text}")
            step += 1
        else:
            history.append(text)
    return records

def _direct_first_step_records():
    """Generic first-tool templates (varied files/functions/phrasings).

    Teaches the common first move -- read a named file, search for a
    definition, list the project, run the tests -- without copying any
    scaleup_eval prompt verbatim (no eval leakage; a test asserts that).
    """
    files = ["calc.py", "app.py", "main.py", "utils.py", "shop.py",
             "auth.py", "parser.py", "models.py", "routes.py", "helpers.py",
             "src/app.py", "src/auth.py", "lib/utils.py", "core/engine.py"]
    funcs = ["authenticate", "parse_config", "send_email", "render_page", "add",
             "discount", "validate_user", "load_data", "save_record", "slugify"]
    read_phrases = ["Fix the bug in {f}.", "There is a bug in {f}; fix it.",
                    "Users report wrong results from {f}. Fix it.",
                    "Debug {f} and fix the problem."]
    search_phrases = ["Find where the {fn} function is defined.",
                      "Where is {fn} defined?",
                      "Locate the definition of {fn}."]
    list_phrases = ["List the files in this project.",
                    "What files does this project contain?",
                    "Show me the project structure.",
                    "Explore the workspace and list its main files."]
    test_phrases = ["Run the tests and tell me what fails.",
                    "Run the test suite and report any failures.",
                    "Check whether the tests pass."]
    records = []
    def add(task, tool, args, rationale):
        r = _record("github_fix", f"{PROTOCOL}\nTask: {task}",
                    json.dumps({"tool": tool, "args": args, "rationale": rationale}),
                    "synthetic:direct_first_step", step=0)
        if r:
            r["first"] = True
            records.append(r)
    for f in files:
        for p in read_phrases:
            add(p.format(f=f), "read_file", {"relative_path": f},
                "Read the named file before editing.")
    for fn in funcs:
        for p in search_phrases:
            add(p.format(fn=fn), "search_code", {"pattern": f"def {fn}"},
                "Locate the function definition.")
    for p in list_phrases:
        add(p, "list_directory", {"relative_path": "."},
            "See the workspace layout first.")
    for p in test_phrases:
        add(p, "run_tests", {"test_path": "tests/"},
            "Run the test suite and report failures.")
    return records

def build_records(repo_root: str | Path, tool_count: int = 5000, seed: int = 42) -> list[dict]:
    root = Path(repo_root); records = []
    for path in sorted((root / "knowledge").glob("*.json")):
        for e in json.loads(path.read_text()):
            r = _record("ask", f"Explain and apply: {e.get('title','')} ({', '.join(e.get('tags',[]))})",
                        str(e.get("content", "")), f"knowledge/{path.name}:{e.get('id','')}")
            if r: records.append(r)
    for manifest in sorted((root / "templates").glob("*/manifest.json")):
        m = json.loads(manifest.read_text())
        r = _record("build", f"Build a {m.get('name','')} ({m.get('category','')}). Pages: {', '.join(m.get('pages',[]))}. Stack: {', '.join(m.get('stack',[]))}.",
                    f"Blueprint: pages {m.get('pages',[])}; modules {m.get('modules',[])}; database {m.get('database','none')}; test: {m.get('test_command','')}; deploy: {m.get('deploy','')}.",
                    f"templates/{manifest.parent.name}/manifest.json")
        if r: records.append(r)
    if tool_count > 0:
        import sys; sys.path.insert(0, str(root / "kodra-core"))
        from datasets.tool_dataset import generate_examples, TAUGHT_TOOLS
        for ex in generate_examples(count=tool_count, seed=seed):
            records.extend(_tool_records(ex, TAUGHT_TOOLS))
        records.extend(_direct_first_step_records())
    seen, out = set(), []
    for r in records:
        if r["id"] not in seen:
            seen.add(r["id"]); out.append(r)
    return out

def write_dataset(repo_root, output_dir, tool_count=5000, seed=42) -> dict:
    records = build_records(repo_root, tool_count, seed)
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    counts = {}
    for split in ("train", "val", "test"):
        rows = [r for r in records if r["split"] == split]
        counts[split] = len(rows)
        (out / f"{split}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + ("\n" if rows else ""))
    manifest = {"total": len(records), "splits": counts,
                "task_types": {t: sum(1 for r in records if r["task_type"] == t) for t in sorted({r["task_type"] for r in records})},
                "sources": "Kodra curated knowledge + template manifests + synthetic tool trajectories only; no customer code/secrets",
                "tool_count_requested": tool_count, "seed": seed}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest
