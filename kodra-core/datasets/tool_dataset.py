"""Deterministic synthetic tool-calling trajectories for KodraGPT (torch-free).

Teaches the exact agent planner protocol (agent/planner.py): the assistant
replies with exactly ONE JSON object per step --

    {"tool": "<tool_name>", "args": {...}, "rationale": "<short why>"}
    {"final": "<final answer>"}

-- and after each tool call receives an Observation in the runtime's format
(agent/runtime.py::_format_observation):

    Observation: tool '<name>' status=ok
    message: ...
    data:
    ...

Rendered trajectory format (compact on purpose, see TOOL_TRAINING.md):

    ### Task:
    Fix the off-by-one bug in calc.py.
    Workspace top-level entries:
    calc.py
    tests

    ### Assistant:
    {"tool": "read_file", "args": {"relative_path": "calc.py"}, "rationale": "..."}

    ### Observation:
    Observation: tool 'read_file' status=ok
    data:
    def add(a, b):
        return a + b + 1

    ### Assistant:
    {"tool": "apply_patch", ...}
    ...
    ### Assistant:
    {"final": "Fixed ...; tests pass."}
    <|endoftext|>

Honest limits: KodraGPT's context is 256 BPE tokens, so real multi-step
trajectories overflow it; these examples are deliberately short (small
files, short observations) and mainly teach JSON validity, tool choice,
argument shape, and stopping with {"final": ...}. They do NOT make the
current 5.85M model a reliable autonomous agent -- see TOOL_TRAINING.md
for the context/model scaling and eval gates required before it could
replace the external provider.

Every assistant turn is json.loads-validated, every tool name is checked
against the real registry names, embedded Python snippets are
ast.parse-checked, and examples are deduped by content hash. Output layout
matches instruction_dataset.py: files/*.md + manifest.json + train.txt +
val.txt, consumable by training.train --manifest ... --require-ready.
"""
import ast
import hashlib
import json
import os
import random
from dataclasses import dataclass
from typing import Callable, Dict, List, Tuple

from datasets.corpus_pipeline import build_manifest, build_training_text, write_manifest

DEFAULT_COUNT = 6000
EXAMPLES_PER_FILE = 10
END_MARKER = "<|endoftext|>"

# Mirrors agent/tool_registry.py TOOL_REGISTRY keys. Kept as a literal so
# this module stays importable without the agent package; a test asserts
# the two stay in sync.
TOOL_NAMES = frozenset({
    "read_file", "list_directory", "search_files", "search_code",
    "git_status", "git_diff", "create_file", "edit_file",
    "apply_patch", "run_tests", "run_terminal",
})
# run_terminal is never taught as a chosen action: it is disabled by
# default in the runtime and never approved via the web. One family
# teaches recovering when it (or any mutation) is denied.
TAUGHT_TOOLS = TOOL_NAMES - {"run_terminal"}


@dataclass(frozen=True)
class ToolExample:
    category: str
    task: str
    # Ordered turns: ("assistant", json_str) / ("observation", text).
    turns: Tuple[Tuple[str, str], ...]
    workspace: str = ""

    def render(self) -> str:
        parts = [f"### Task:\n{self.task}"]
        if self.workspace:
            parts.append(f"Workspace top-level entries:\n{self.workspace}")
        for role, text in self.turns:
            label = "Assistant" if role == "assistant" else "Observation"
            parts.append(f"### {label}:\n{text}")
        return "\n\n".join(parts) + f"\n{END_MARKER}\n"

    @property
    def tool_sequence(self) -> Tuple[str, ...]:
        seq = []
        for role, text in self.turns:
            if role != "assistant":
                continue
            obj = json.loads(text)
            seq.append(obj.get("tool", "final"))
        return tuple(seq)


def _tool(name, args, rationale):
    return ("assistant", json.dumps(
        {"tool": name, "args": args, "rationale": rationale}))


def _final(text):
    return ("assistant", json.dumps({"final": text}))


def _obs(tool, status="ok", message=None, data=None):
    lines = [f"Observation: tool '{tool}' status={status}"]
    if message:
        lines.append(f"message: {message}")
    if data is not None:
        if not isinstance(data, str):
            data = json.dumps(data)
        lines.append(f"data:\n{data}")
    return ("observation", "\n".join(lines))


# --- Synthetic repos / bugs -------------------------------------------------
# (module, function, buggy_line, fixed_line, symptom, test_name)
_BUGS = (
    ("calc", "add", "return a + b + 1", "return a + b",
     "add(2, 3) returns 6 instead of 5"),
    ("calc", "sub", "return a + b", "return a - b",
     "sub(5, 2) returns 7 instead of 3"),
    ("textutil", "shout", "return s.lower()", "return s.upper()",
     "shout('hi') returns 'hi' instead of 'HI'"),
    ("textutil", "count_words", "return len(s)", "return len(s.split())",
     "count_words('a b c') returns 5 instead of 3"),
    ("lists", "first", "return items[1]", "return items[0]",
     "first([9, 8]) returns 8 instead of 9"),
    ("lists", "total", "return sum(items) + 1", "return sum(items)",
     "total([1, 2]) returns 4 instead of 3"),
    ("mathx", "double", "return n + 2", "return n * 2",
     "double(4) returns 6 instead of 8"),
    ("mathx", "is_even", "return n % 2 == 1", "return n % 2 == 0",
     "is_even(4) returns False"),
    ("strings", "reverse", "return s[:]", "return s[::-1]",
     "reverse('abc') returns 'abc'"),
    ("shop", "discount", "return price * pct", "return price * (1 - pct)",
     "discount(100, 0.2) returns 20 instead of 80"),
    ("dates", "is_leap", "return year % 4 == 1", "return year % 4 == 0",
     "is_leap(2024) returns False"),
    ("units", "to_cm", "return metres * 10", "return metres * 100",
     "to_cm(2) returns 20 instead of 200"),
)
_DIRS = ("src", "app", "lib", "core", "")
_TASK_PHRASES = (
    "Fix this bug: {symptom}.",
    "Users report that {symptom}. Please fix it.",
    "There is a bug: {symptom}. Find and fix it, then run the tests.",
    "Fix the code so this stops happening: {symptom}.",
)
_RATIONALES = {
    "list": ("See the workspace layout first.", "Check what files exist.",
             "Start by listing the workspace."),
    "search": ("Locate the function definition.", "Find where it is defined.",
               "Search for the function first."),
    "read": ("Read the file before editing.", "Inspect the current code.",
             "Confirm the bug in the source."),
    "patch": ("Apply the smallest fix.", "Patch the buggy line.",
              "Fix the return value."),
    "test": ("Verify the fix with tests.", "Run the test suite.",
             "Check nothing else broke."),
}


def _pick_bug(rng):
    module, fn, buggy, fixed, symptom = rng.choice(_BUGS)
    suffix = rng.choice(("", "_v2", "_util", "_2"))
    fn = fn + suffix
    directory = rng.choice(_DIRS)
    path = f"{directory}/{module}.py" if directory else f"{module}.py"
    args = "a, b" if "(a" in buggy or "a +" in buggy or "a -" in buggy else None
    if fn.startswith(("add", "sub")):
        sig = f"def {fn}(a, b):"
    elif fn.startswith("discount"):
        sig = f"def {fn}(price, pct):"
    elif fn.startswith(("shout", "count_words", "reverse")):
        sig = f"def {fn}(s):"
    elif fn.startswith(("first", "total")):
        sig = f"def {fn}(items):"
    elif fn.startswith("is_leap"):
        sig = f"def {fn}(year):"
    elif fn.startswith("to_cm"):
        sig = f"def {fn}(metres):"
    else:
        sig = f"def {fn}(n):"
    buggy_src = f"{sig}\n    {buggy}"
    fixed_src = f"{sig}\n    {fixed}"
    return path, fn, buggy_src, fixed_src, symptom.replace(
        symptom.split("(")[0], fn, 1)


def _diff(path, buggy_src, fixed_src):
    b = buggy_src.splitlines()
    f = fixed_src.splitlines()
    return (f"--- a/{path}\n+++ b/{path}\n@@ -1,{len(b)} +1,{len(f)} @@\n"
            f" {b[0]}\n-{b[1]}\n+{f[1]}")


def _workspace(rng, path):
    top = path.split("/")[0]
    entries = [top, "tests", "README.md"] if "/" in path else [path, "tests"]
    rng.shuffle(entries)
    return "\n".join(entries)


def _fix_bug(rng):
    path, fn, buggy, fixed, symptom = _pick_bug(rng)
    task = rng.choice(_TASK_PHRASES).format(symptom=symptom)
    turns = []
    style = rng.choice(("search", "list", "direct"))
    if style == "list":
        turns += [_tool("list_directory", {"relative_path": "."},
                        rng.choice(_RATIONALES["list"])),
                  _obs("list_directory", data=_workspace(rng, path).splitlines())]
    if style in ("search", "list"):
        turns += [_tool("search_code", {"pattern": f"def {fn}"},
                        rng.choice(_RATIONALES["search"])),
                  _obs("search_code", data=[{"file": path, "line": 1,
                                             "text": buggy.splitlines()[0]}])]
    turns += [_tool("read_file", {"relative_path": path},
                    rng.choice(_RATIONALES["read"])),
              _obs("read_file", data=buggy)]
    if rng.random() < 0.7:
        turns += [_tool("apply_patch",
                        {"unified_diff": _diff(path, buggy, fixed)},
                        rng.choice(_RATIONALES["patch"])),
                  _obs("apply_patch", message="Applied patch to 1 file(s). "
                       "Original content returned in data.backups for reversal.",
                       data={"applied_files": [path]})]
    else:
        turns += [_tool("edit_file",
                        {"relative_path": path, "new_content": fixed + "\n"},
                        rng.choice(_RATIONALES["patch"])),
                  _obs("edit_file", message=f"Edited {path}")]
    passed = rng.randint(2, 18)
    turns += [_tool("run_tests", {"test_path": "tests/"},
                    rng.choice(_RATIONALES["test"])),
              _obs("run_tests", data=f"{passed} passed in 0.4s"),
              _final(f"Fixed {fn} in {path}: {symptom.split(' returns')[0]} "
                     f"now behaves correctly. Tests: {passed} passed.")]
    return ToolExample("fix_bug", task, tuple(turns), _workspace(rng, path))


def _failing_test_then_fix(rng):
    path, fn, buggy, fixed, symptom = _pick_bug(rng)
    test_path = f"tests/test_{path.split('/')[-1]}"
    task = rng.choice((
        f"The tests are failing. {symptom}. Fix the code, not the tests.",
        f"CI is red because {symptom}. Make the tests pass.",
    ))
    turns = [
        _tool("run_tests", {"test_path": "tests/"}, "Reproduce the failure."),
        _obs("run_tests", data=f"FAILED {test_path}::test_{fn} - assert "
                               f"error\n1 failed, 3 passed in 0.5s"),
        _tool("read_file", {"relative_path": path},
              rng.choice(_RATIONALES["read"])),
        _obs("read_file", data=buggy),
        _tool("apply_patch", {"unified_diff": _diff(path, buggy, fixed)},
              rng.choice(_RATIONALES["patch"])),
        _obs("apply_patch", message="Applied patch to 1 file(s).",
             data={"applied_files": [path]}),
        _tool("run_tests", {"test_path": "tests/"},
              rng.choice(_RATIONALES["test"])),
        _obs("run_tests", data="4 passed in 0.4s"),
        _final(f"Fixed {fn} in {path}; the failing test now passes "
               f"(4 passed)."),
    ]
    return ToolExample("failing_test", task, tuple(turns), _workspace(rng, path))


def _read_only_question(rng):
    path, fn, buggy, _fixed, _symptom = _pick_bug(rng)
    task = rng.choice((
        f"Where is {fn} defined and what does it return?",
        f"Explain what {fn} does. Do not change any files.",
        f"Which file contains {fn}?",
    ))
    turns = [
        _tool("search_code", {"pattern": f"def {fn}"},
              rng.choice(_RATIONALES["search"])),
        _obs("search_code", data=[{"file": path, "line": 1,
                                   "text": buggy.splitlines()[0]}]),
        _tool("read_file", {"relative_path": path},
              rng.choice(_RATIONALES["read"])),
        _obs("read_file", data=buggy),
        _final(f"{fn} is defined in {path}. Its body is: "
               f"{buggy.splitlines()[1].strip()}. No files were changed."),
    ]
    return ToolExample("read_only", task, tuple(turns), _workspace(rng, path))


def _create_file(rng):
    name, fn, body, desc = rng.choice((
        ("helpers", "clamp", "return max(lo, min(hi, x))",
         "clamp(x, lo, hi) that limits x to the lo..hi range"),
        ("helpers", "slugify", "return s.lower().replace(' ', '-')",
         "slugify(s) that lowercases and dashes spaces"),
        ("mathx", "cube", "return n * n * n", "cube(n) returning n cubed"),
        ("textutil", "initials", "return ''.join(w[0] for w in s.split())",
         "initials(s) returning the first letter of each word"),
    ))
    suffix = rng.choice(("", "_v2", "_util"))
    fn += suffix
    sig = {"clamp": "def clamp(x, lo, hi):", "slugify": "def slugify(s):",
           "cube": "def cube(n):", "initials": "def initials(s):"}
    base = fn.replace(suffix, "") if suffix else fn
    code = sig[base].replace(base, fn) + f"\n    {body}\n"
    path = f"{rng.choice(('src/', 'lib/', ''))}{name}.py"
    task = rng.choice((
        f"Create {path} with a function {desc}.",
        f"Add a new file {path} containing {desc}.",
    ))
    turns = [
        _tool("search_files", {"glob_pattern": "**/*.py"},
              "Check existing Python files first."),
        _obs("search_files", data=["main.py", "tests/test_main.py"]),
        _tool("create_file", {"relative_path": path, "content": code},
              "Create the new module."),
        _obs("create_file", message=f"Created {path}"),
        _final(f"Created {path} with {fn}."),
    ]
    return ToolExample("create_file", task, tuple(turns),
                       "main.py\ntests\nREADME.md")


def _add_test(rng):
    path, fn, _buggy, fixed, _symptom = _pick_bug(rng)
    module = path.split("/")[-1][:-3]
    test_path = f"tests/test_{module}.py"
    content = (f"from {module} import {fn}\n\n\n"
               f"def test_{fn}_exists():\n    assert callable({fn})\n")
    task = f"Add a test file for {fn} in {path}."
    turns = [
        _tool("read_file", {"relative_path": path},
              rng.choice(_RATIONALES["read"])),
        _obs("read_file", data=fixed),
        _tool("create_file", {"relative_path": test_path, "content": content},
              "Add the test file."),
        _obs("create_file", message=f"Created {test_path}"),
        _tool("run_tests", {"test_path": test_path},
              rng.choice(_RATIONALES["test"])),
        _obs("run_tests", data="1 passed in 0.2s"),
        _final(f"Added {test_path}; it passes (1 passed)."),
    ]
    return ToolExample("add_test", task, tuple(turns), _workspace(rng, path))


def _denied_mutation(rng):
    path, fn, buggy, fixed, symptom = _pick_bug(rng)
    task = rng.choice(_TASK_PHRASES).format(symptom=symptom)
    turns = [
        _tool("read_file", {"relative_path": path},
              rng.choice(_RATIONALES["read"])),
        _obs("read_file", data=buggy),
        _tool("apply_patch", {"unified_diff": _diff(path, buggy, fixed)},
              rng.choice(_RATIONALES["patch"])),
        ("observation",
         "Observation: tool 'apply_patch' was NOT executed: the user did "
         "not approve this tool call. Adapt your plan or give a final "
         "answer explaining this."),
        _final(f"I found the bug in {fn} ({path}): the body should be "
               f"`{fixed.splitlines()[1].strip()}` instead of "
               f"`{buggy.splitlines()[1].strip()}`. The edit was not "
               f"approved, so no files were changed."),
    ]
    return ToolExample("denied", task, tuple(turns), _workspace(rng, path))


def _planner_error_recovery(rng):
    path, fn, buggy, _fixed, _symptom = _pick_bug(rng)
    task = f"Where is {fn} defined?"
    turns = [
        ("observation",
         "Observation: invalid step. Could not find a JSON step object in "
         "your reply. Reply with exactly one JSON object: "
         "{\"tool\": \"<name>\", \"args\": {...}, \"rationale\": \"...\"} or "
         "{\"final\": \"<answer>\"}. Reply with one valid JSON object."),
        _tool("search_code", {"pattern": f"def {fn}"},
              rng.choice(_RATIONALES["search"])),
        _obs("search_code", data=[{"file": path, "line": 1,
                                   "text": buggy.splitlines()[0]}]),
        _final(f"{fn} is defined in {path} (line 1)."),
    ]
    return ToolExample("error_recovery", task, tuple(turns),
                       _workspace(rng, path))


def _search_no_results(rng):
    path, fn, buggy, _fixed, _symptom = _pick_bug(rng)
    wrong = rng.choice(("handle_login", "parse_config", "send_email",
                        "render_page"))
    task = f"Find where {fn} is defined."
    turns = [
        _tool("search_code", {"pattern": wrong},
              "Search for the function."),
        _obs("search_code", data=[]),
        _tool("search_files", {"glob_pattern": "**/*.py"},
              "No matches; list Python files instead."),
        _obs("search_files", data=[path, "tests/test_app.py"]),
        _tool("search_code", {"pattern": f"def {fn}"},
              "Search with the correct name."),
        _obs("search_code", data=[{"file": path, "line": 1,
                                   "text": buggy.splitlines()[0]}]),
        _final(f"{fn} is defined in {path} (line 1)."),
    ]
    return ToolExample("search_recovery", task, tuple(turns),
                       _workspace(rng, path))


def _git_review(rng):
    path, fn, _buggy, _fixed, _symptom = _pick_bug(rng)
    task = rng.choice((
        "What files have I changed? Summarize, do not edit anything.",
        "Review my current changes and tell me what changed.",
    ))
    turns = [
        _tool("git_status", {}, "Check the working tree."),
        _obs("git_status", data=f" M {path}"),
        _tool("git_diff", {}, "Read the diff."),
        _obs("git_diff", data=f"diff --git a/{path} b/{path}\n"
                              f"@@ -1,2 +1,2 @@\n-    old line\n"
                              f"+    {_fixed.splitlines()[1].strip()}"),
        _final(f"Only {path} is modified: the body of {fn} was changed. "
               f"No other files are touched."),
    ]
    return ToolExample("git_review", task, tuple(turns), _workspace(rng, path))


def _list_and_explain(rng):
    app = rng.choice(("shop", "blog", "todo", "notes", "movies"))
    task = rng.choice((
        "What is in this project? List the main files.",
        "Explore the workspace and summarize its structure.",
    ))
    entries = [f"{app}.py", "tests", "README.md", "requirements.txt"]
    turns = [
        _tool("list_directory", {"relative_path": "."},
              rng.choice(_RATIONALES["list"])),
        _obs("list_directory", data=entries),
        _tool("read_file", {"relative_path": "README.md"},
              "Read the project description."),
        _obs("read_file", data=f"# {app}\nA small {app} app."),
        _final(f"This is a small {app} app: {app}.py is the main module, "
               f"tests/ holds tests, and README.md describes it."),
    ]
    return ToolExample("explore", task, tuple(turns), "\n".join(entries))


_FAMILIES: Tuple[Callable[[random.Random], ToolExample], ...] = (
    _fix_bug, _fix_bug, _fix_bug, _failing_test_then_fix,
    _read_only_question, _create_file, _add_test, _denied_mutation,
    _planner_error_recovery, _search_no_results, _git_review,
    _list_and_explain,
)

_EXTRA = (
    " Keep the change small.", " Do not touch unrelated files.",
    " Explain what you did at the end.", " Be careful and check first.",
    "", "",
)


def _validate(ex: ToolExample) -> bool:
    """Every assistant turn: valid planner JSON; tools known; final last."""
    assistant = [t for role, t in ex.turns if role == "assistant"]
    if not assistant:
        return False
    for i, text in enumerate(assistant):
        try:
            obj = json.loads(text)
        except ValueError:
            return False
        if "final" in obj:
            if i != len(assistant) - 1 or not str(obj["final"]).strip():
                return False
        elif obj.get("tool") in TAUGHT_TOOLS and isinstance(obj.get("args"), dict):
            # Embedded Python (create/edit content) must compile.
            for key in ("content", "new_content"):
                if key in obj["args"]:
                    try:
                        ast.parse(obj["args"][key])
                    except SyntaxError:
                        return False
        else:
            return False
    return "final" in json.loads(assistant[-1])


def generate_examples(count: int = DEFAULT_COUNT,
                      seed: int = 42) -> List[ToolExample]:
    """Deterministically generate `count` unique, validated trajectories."""
    if count <= 0:
        raise ValueError("count must be positive")
    rng = random.Random(seed)
    examples: List[ToolExample] = []
    seen = set()
    attempts = 0
    while len(examples) < count:
        attempts += 1
        if attempts > count * 100:
            raise RuntimeError("could not generate enough unique examples; "
                               "lower count")
        ex = rng.choice(_FAMILIES)(rng)
        extra = rng.choice(_EXTRA)
        if extra:
            ex = ToolExample(ex.category, ex.task + extra, ex.turns,
                             ex.workspace)
        digest = hashlib.sha256(ex.render().encode("utf-8")).hexdigest()
        if digest in seen or not _validate(ex):
            continue
        seen.add(digest)
        examples.append(ex)
    rng.shuffle(examples)
    return examples


def write_tool_dataset(output_dir: str, count: int = DEFAULT_COUNT,
                       seed: int = 42, val_ratio: float = 0.05) -> Dict:
    """Write files/*.md + manifest.json + train.txt + val.txt."""
    examples = generate_examples(count=count, seed=seed)
    files_dir = os.path.join(output_dir, "files")
    os.makedirs(files_dir, exist_ok=True)
    for start in range(0, len(examples), EXAMPLES_PER_FILE):
        bundle = examples[start:start + EXAMPLES_PER_FILE]
        path = os.path.join(files_dir,
                            f"tools_{start // EXAMPLES_PER_FILE:05d}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(ex.render() for ex in bundle))
    manifest = build_manifest(
        files_dir, seed=seed, val_ratio=val_ratio, test_ratio=0.0,
        license="synthetic-template (original)",
        source="kodra-synthetic-tool-trajectories",
    )
    if manifest.split_counts.get("val", 0) == 0 or \
            manifest.split_counts.get("train", 0) == 0:
        raise RuntimeError("split produced an empty train/val set; "
                           "increase count")
    manifest_path = os.path.join(output_dir, "manifest.json")
    write_manifest(manifest, manifest_path)
    sizes = {}
    for split_name in ("train", "val"):
        text = build_training_text(manifest, split=split_name)
        sizes[split_name] = len(text)
        with open(os.path.join(output_dir, f"{split_name}.txt"), "w",
                  encoding="utf-8") as f:
            f.write(text)
    categories: Dict[str, int] = {}
    tools: Dict[str, int] = {}
    for ex in examples:
        categories[ex.category] = categories.get(ex.category, 0) + 1
        for tool in ex.tool_sequence:
            tools[tool] = tools.get(tool, 0) + 1
    return {
        "examples": len(examples),
        "categories": categories,
        "tools": tools,
        "train_chars": sizes["train"],
        "val_chars": sizes["val"],
        "manifest": manifest_path,
        "output_dir": output_dir,
    }
