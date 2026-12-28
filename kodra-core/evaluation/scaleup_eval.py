"""Scale-up eval harness: candidate vs current hybrid, with decision gates.

Predictions are supplied as {case_id: text} so the same harness scores
KodraGPT (Track A), a fine-tuned open model (Track B), or the live hybrid
baseline. Gates: tool JSON validity >= 90%, exact first-tool match >= 70%;
candidate must not regress Ask/Build keyword checks vs baseline to promote.
No score is produced without real predictions.
"""
from __future__ import annotations
import json

CASES = [
    {"id": "ask-explain", "task_type": "ask", "prompt": "Explain what a REST API is in simple words.", "must_include": ["request", "response"]},
    {"id": "ask-debug", "task_type": "ask", "prompt": "Python says IndexError: list index out of range. What causes it and how do I fix it?", "must_include": ["index", "length"]},
    {"id": "build-shop", "task_type": "build", "prompt": "Build an e-commerce store with cart and checkout.", "must_include": ["cart", "checkout"]},
    {"id": "build-school", "task_type": "build", "prompt": "Build a school management app with students and fees.", "must_include": ["student", "fee"]},
    {"id": "ask-auth", "task_type": "ask", "prompt": "What is the difference between authentication and authorization?", "must_include": ["who", "permission"]},
    {"id": "ask-db", "task_type": "ask", "prompt": "How should I design tables for a shop with orders?", "must_include": ["orders", "products"]},
    {"id": "ask-rw", "task_type": "ask", "prompt": "Sobanura API mu Kinyarwanda, utange urugero.", "must_include": ["request", "response"]},
    {"id": "ask-security", "task_type": "ask", "prompt": "How do I stop SQL injection and XSS in my web app?", "must_include": ["parameter", "escape"]},
    {"id": "build-restaurant", "task_type": "build", "prompt": "Build a restaurant website with a menu and table reservations.", "must_include": ["menu", "reservation"]},
    {"id": "build-blog-rw", "task_type": "build", "prompt": "Nubakira website ya blog y'amakuru y'umupira w'amaguru mu Kinyarwanda.", "must_include": ["amakuru", "amakipe"]},
    {"id": "build-portfolio", "task_type": "build", "prompt": "Build a portfolio website for a photographer, no login.", "must_include": ["projects", "contact"]},
    {"id": "build-marketplace", "task_type": "build", "prompt": "Build a digital services marketplace where customers buy services and request custom projects.", "must_include": ["services", "cart"]},
    {"id": "fix-read-first", "task_type": "github_fix", "prompt": "Fix the off-by-one bug in calc.py.", "expected_tool": "read_file"},
    {"id": "fix-search", "task_type": "github_fix", "prompt": "Find where the login function is defined.", "expected_tool": "search_code"},
    {"id": "fix-list", "task_type": "github_fix", "prompt": "What files are in this project?", "expected_tool": "list_directory"},
    {"id": "fix-tests", "task_type": "github_fix", "prompt": "Run the test suite and report failures.", "expected_tool": "run_tests"},
]

def _first_json(text: str):
    try:
        return json.loads(text.strip())
    except Exception:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try: return json.loads(text[start:end + 1])
            except Exception: return None
        return None

def score(predictions: dict) -> dict:
    tool_cases = [c for c in CASES if c["task_type"] == "github_fix"]
    valid = matched = answered = 0
    per_case = {}
    for c in CASES:
        text = str(predictions.get(c["id"], ""))
        if c["task_type"] == "github_fix":
            obj = _first_json(text)
            ok_json = isinstance(obj, dict) and ("tool" in obj or "final" in obj)
            ok_tool = bool(obj) and obj.get("tool") == c["expected_tool"]
            valid += ok_json; matched += ok_tool
            per_case[c["id"]] = {"json_valid": ok_json, "tool_match": ok_tool}
        else:
            ok = bool(text) and all(k in text.lower() for k in c["must_include"])
            answered += ok; per_case[c["id"]] = {"passed": ok}
    n_tool = len(tool_cases); n_other = len(CASES) - n_tool
    return {"json_validity": valid / n_tool if n_tool else 0,
            "tool_match": matched / n_tool if n_tool else 0,
            "ask_build_pass": answered / n_other if n_other else 0,
            "per_case": per_case}

def decision(candidate: dict, baseline: dict | None = None) -> dict:
    gates = {"json_validity>=0.90": candidate["json_validity"] >= 0.90,
             "tool_match>=0.70": candidate["tool_match"] >= 0.70}
    if baseline is not None:
        gates["no_ask_build_regression"] = candidate["ask_build_pass"] >= baseline["ask_build_pass"]
    return {"gates": gates, "promote": all(gates.values()),
            "verdict": "PROMOTE candidate" if all(gates.values()) else "HOLD: keep current hybrid, fix failing gates"}
