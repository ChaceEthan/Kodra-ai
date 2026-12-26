"""
Planner: turns raw model-provider output into a structured next step.

The model (currently an external provider such as Gemini - KodraGPT has no
instruction tuning / tool-calling ability yet, see agent/providers.py) must
reply with exactly ONE JSON object per step:

    {"tool": "<tool_name>", "args": {...}, "rationale": "why"}
    {"final": "<final answer for the user>"}

The parser is deliberately forgiving about presentation (markdown code
fences, surrounding prose) and strict about content (known tool name,
args must be an object). Anything else raises PlannerError; the runtime
feeds that error back to the model as an observation so it can correct
itself on the next step instead of crashing the loop.
"""
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from agent.tool_registry import TOOL_REGISTRY, ToolDefinition, list_tools


class PlannerError(ValueError):
    """Model output could not be parsed into a tool request / final answer."""


@dataclass
class ToolRequest:
    """A tool call the planner wants to make, before approval/execution."""
    tool_name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    rationale: str = ""


@dataclass
class ParsedStep:
    """Exactly one of tool_request / final_answer is set."""
    tool_request: Optional[ToolRequest] = None
    final_answer: Optional[str] = None

    @property
    def is_final(self) -> bool:
        return self.final_answer is not None


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """First balanced JSON object in `text` that looks like a planner step
    (has a "tool" or "final" key). Tolerates code fences and prose."""
    decoder = json.JSONDecoder()
    for start, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _end = decoder.raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(obj, dict) and ("tool" in obj or "final" in obj):
            return obj
    return None


class Planner:
    def parse(self, model_output: str) -> ParsedStep:
        if not model_output or not model_output.strip():
            raise PlannerError("Empty model output. Reply with one JSON object: "
                               '{"tool": "<name>", "args": {...}} or {"final": "<answer>"}.')
        obj = _extract_json_object(model_output)
        if obj is None:
            raise PlannerError(
                "Could not find a JSON step object in your reply. Reply with "
                'exactly one JSON object: {"tool": "<name>", "args": {...}, '
                '"rationale": "..."} or {"final": "<answer>"}.'
            )
        if "final" in obj:
            final = obj["final"]
            if not isinstance(final, str) or not final.strip():
                raise PlannerError('"final" must be a non-empty string.')
            if final.strip().strip(".… ") == "" or final.strip() in ("...", "…"):
                # Model copied the {"final": "..."} template literally;
                # that persisted in chat history as a stuck "..." entry.
                raise PlannerError(
                    '"final" was a placeholder. Reply with the real final '
                    'answer text, or a tool call.')
            return ParsedStep(final_answer=final)

        tool_name = obj.get("tool")
        if not isinstance(tool_name, str) or tool_name not in TOOL_REGISTRY:
            raise PlannerError(
                f"Unknown tool {tool_name!r}. Available tools: {sorted(TOOL_REGISTRY.keys())}."
            )
        args = obj.get("args", {})
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise PlannerError(f'"args" for tool "{tool_name}" must be a JSON object.')
        rationale = obj.get("rationale", "")
        if not isinstance(rationale, str):
            rationale = str(rationale)
        return ParsedStep(tool_request=ToolRequest(tool_name=tool_name, arguments=args, rationale=rationale))

    # Backwards-compatible name: previously a NotImplementedError
    # placeholder (KodraGPT could not emit tool calls). Parsing itself no
    # longer depends on KodraGPT - the external provider emits the JSON.
    def plan_next_step(self, model_output: str) -> ParsedStep:
        return self.parse(model_output)


def build_system_prompt(tools: Optional[List[ToolDefinition]] = None, read_only: bool = False) -> str:
    tools = tools if tools is not None else list_tools()
    lines = [
        "You are Kodra Agent, a coding assistant working inside a user's "
        "workspace through tools. (You are an external model provider "
        "driving Kodra's agent loop; KodraGPT itself is not instruction-"
        "tuned yet.)",
        "",
        "Reply with EXACTLY ONE JSON object per step, nothing else:",
        '  {"tool": "<tool_name>", "args": {...}, "rationale": "<short why>"}',
        '  {"final": "<your final answer to the user>"}',
        "After each tool call you will receive an Observation message with "
        "the result; then reply with the next JSON object.",
        "",
        "Tools:",
    ]
    for tool in tools:
        kind = "mutating, requires approval" if tool.mutating else "read-only"
        if tool.requires_terminal:
            kind += ", terminal"
        arg_spec = ", ".join(tool.arguments) if tool.arguments else "no arguments"
        lines.append(f"- {tool.name}({arg_spec}) [{kind}]: {tool.description}")
    lines += [
        "",
        "Rules:",
        "- Read/search before editing; never invent file contents, paths, "
        "or test results - use the tools to check.",
        "- EXPLORE BRIEFLY, THEN EDIT: you have a limited step budget. "
        "After a few reads/searches, make the smallest useful edit with "
        "apply_patch or edit_file - do not keep exploring for a perfect "
        "understanding. A small safe change now beats no change.",
        "- Never repeat the same tool call with the same arguments, and "
        "do not re-read a file you already read - its contents are in "
        "the conversation. If a search found nothing, change the query "
        "or move on to editing.",
        "- Prefer apply_patch for edits to existing files; use create_file "
        "only for new files; edit_file replaces the whole file.",
        "- After changing code, run the relevant tests (run_tests) before "
        "giving a final answer.",
        "- Paths are relative to the workspace root. You cannot access "
        "anything outside it, .env files, or .git internals.",
        "- Mutating tools may be denied by the user; if so, adapt or "
        "explain in your final answer - do not retry the same call.",
        "- Keep rationales to one short sentence. When the task is done, "
        'reply {"final": "..."} summarizing what you did and any test results.',
    ]
    if read_only:
        lines.append(
            "- READ-ONLY MODE: mutating tools will be denied. Answer the "
            "question from reading/searching only."
        )
    return "\n".join(lines)
