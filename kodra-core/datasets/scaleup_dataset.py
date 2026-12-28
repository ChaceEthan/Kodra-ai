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

def _record(task_type, user, assistant, source, license_="Kodra-original"):
    if license_ not in ALLOWED_LICENSES:
        return None
    blob = user + "\n" + assistant
    if SECRET_RE.search(blob) or not user.strip() or not assistant.strip():
        return None
    h = _hash(blob)
    return {"id": h[:16], "task_type": task_type, "source": source, "license": license_,
            "split": _split(h),
            "messages": [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]}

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
        from datasets.tool_dataset import generate_examples
        for ex in generate_examples(count=tool_count, seed=seed):
            text = getattr(ex, "text", None) or str(ex)
            r = _record("github_fix", "Follow the Kodra agent protocol: one JSON tool call per step, read before edit, run tests after edit, finish with {\"final\": ...}.",
                        text, "synthetic:tool_dataset")
            if r: records.append(r)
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
