"""
Kodra Agent runtime: the model -> planner -> permission check -> tool
execution -> observation loop.

    provider -> planner.parse -> approval (mutating) -> call_tool
             -> observation -> provider ... -> {"final": ...}

Provider selection is KODRA_AGENT_PROVIDER=gemini|kodra|hybrid
(default gemini). KodraGPT tool-calling is experimental: 256-token
context, ~5.85M params, strict JSON validation, and hybrid mode falls
back to Gemini on any local failure (see agent/providers.py).

Safety is unchanged from the scaffolding phase and enforced here, not by
the model: read-only tools execute immediately; mutating tools require
human approval by default (approval_callback); run_terminal stays
disabled unless explicitly enabled and always requires approval;
autonomous mutation is refused unless a trained checkpoint is loaded OR
an external provider is driving (agent/permissions.py).
"""
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from agent.context import AgentContext
from agent.permissions import PermissionDecision
from agent.planner import Planner, PlannerError, ToolRequest, build_system_prompt
from agent.providers import ModelProvider, ProviderError
from agent.tool_registry import get_tool
from agent.tools import ToolResult, ToolStatus

# Loop implemented with pluggable brains: gemini (default), kodra
# (experimental local checkpoint), hybrid (kodra first, gemini fallback).
KODRA_AGENT_RUNTIME_STATUS = "IMPLEMENTED_PLUGGABLE_PROVIDER"

_MAX_OBSERVATION_CHARS = 4000
_MAX_CONTEXT_CHARS = 2000

# Anti-loop guardrails (live issue: agent read/searched for all 20 steps
# and never edited). Read-only steps before the first edit trigger an
# escalating "edit now" reminder; identical repeated calls are corrected
# and, from the third repeat, not re-executed.
_EXPLORATION_BUDGET = 8
_EDIT_TOOLS = {"create_file", "edit_file", "apply_patch"}

# Re-exported for backwards compatibility (previously defined here).
__all__ = [
    "KODRA_AGENT_RUNTIME_STATUS", "AgentRuntime", "AgentRunResult",
    "AgentStep", "AgentStepKind", "ToolRequest",
]


class AgentStepKind(str, Enum):
    TOOL_REQUEST = "tool_request"
    OBSERVATION = "observation"
    MODEL_CONTINUATION = "model_continuation"


@dataclass
class AgentStep:
    """One step in the model<->tool loop, for transcript reconstruction."""
    kind: AgentStepKind
    tool_request: Optional[ToolRequest] = None
    tool_result: Optional[ToolResult] = None
    model_text: Optional[str] = None


@dataclass
class AgentRunResult:
    status: str
    message: str
    tool_result: Optional[ToolResult] = None
    # Loop results (run_task); empty/None for single call_tool dispatches.
    steps: List[Dict[str, Any]] = field(default_factory=list)
    transcript: List[Dict[str, Any]] = field(default_factory=list)
    final_answer: Optional[str] = None
    provider_mode: Optional[str] = None
    last_brain: Optional[str] = None
    # Files successfully edited during the loop (relative paths when the
    # tool names one). Lets callers (GitHub Fix) still open a PR when the
    # step budget runs out after a real change was made.
    files_changed: List[str] = field(default_factory=list)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated, {len(text) - limit} more chars]"


def _format_observation(tool_name: str, result: AgentRunResult,
                        limit: int = _MAX_OBSERVATION_CHARS) -> str:
    parts = [f"Observation: tool '{tool_name}' status={result.status}"]
    if result.message:
        parts.append(f"message: {result.message}")
    if result.tool_result is not None and result.tool_result.data is not None:
        data = result.tool_result.data
        if not isinstance(data, str):
            try:
                data = json.dumps(data, default=str)
            except (TypeError, ValueError):
                data = str(data)
        parts.append(f"data:\n{data}")
    return _truncate("\n".join(parts), limit)


class AgentRuntime:
    def __init__(self, context: AgentContext, planner: Optional[Planner] = None):
        self.context = context
        self.planner = planner or Planner()

    def call_tool(self, tool_name: str, approved: bool = False, autonomous: bool = False, **kwargs: Any) -> AgentRunResult:
        """Dispatches a single tool call through the permission policy."""
        try:
            decision = self.context.permissions.decide(tool_name, approved=approved, autonomous=autonomous)
        except KeyError as e:
            return AgentRunResult(status="error", message=str(e))

        if decision == PermissionDecision.DENY:
            return AgentRunResult(status="denied", message=f"Permission denied for tool '{tool_name}'")
        if decision == PermissionDecision.REQUIRES_APPROVAL:
            return AgentRunResult(status="requires_approval", message=f"Tool '{tool_name}' requires explicit approval")

        tool_def = get_tool(tool_name)
        method = getattr(self.context.tools, tool_name)
        try:
            result: ToolResult = method(approved=approved, **kwargs) if tool_def.mutating else method(**kwargs)
        except TypeError as e:
            # Bad/missing arguments from the model: an error observation it
            # can correct, not a crashed loop.
            return AgentRunResult(status="error", message=f"Invalid arguments for tool '{tool_name}': {e}")
        except Exception as e:  # tool bugs must not crash the loop either
            return AgentRunResult(status="error", message=f"Tool '{tool_name}' failed: {e.__class__.__name__}: {e}")
        self.context.history.append({"tool": tool_name, "kwargs": kwargs, "status": result.status.value})
        return AgentRunResult(status="ok" if result.status == ToolStatus.OK else result.status.value,
                              message=result.message, tool_result=result)

    def _initial_context(self) -> str:
        chunks = []
        listing = self.call_tool("list_directory", relative_path=".")
        if listing.tool_result is not None and listing.tool_result.data:
            chunks.append("Workspace top-level entries:\n" + "\n".join(listing.tool_result.data))
        status = self.call_tool("git_status")
        if status.tool_result is not None and status.tool_result.data:
            chunks.append("git status --porcelain:\n" + str(status.tool_result.data).strip())
        return _truncate("\n\n".join(chunks), _MAX_CONTEXT_CHARS)

    def run_task(
        self,
        user_task: str,
        provider: ModelProvider,
        approval_callback: Optional[Callable[[str, Dict[str, Any], str], bool]] = None,
        max_steps: int = 12,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        read_only: bool = False,
        exploration_cap: Optional[int] = None,
    ) -> AgentRunResult:
        """Run the agent loop for one task.

        approval_callback(tool_name, args, rationale) -> bool is asked
        before every mutating tool call when provided; with no callback,
        mutating tools that require approval are denied. read_only=True
        denies all mutating tools outright (the CLI `ask` command).
        on_event receives structured step dicts for display/logging.
        exploration_cap hard-limits read/search steps before the first
        edit (broad audit fixes): past the cap, reads are not executed,
        the model must edit or finish, and a second blocked read ends
        exploration with a forced final synthesis - steps are reserved
        for the fix attempt and the report, never burned exploring.
        """
        if getattr(provider, "is_external", False):
            # An external provider is (or may be, hybrid) driving:
            # autonomous mutation may proceed to the approval gate.
            self.context.external_model_provider = True
            self.context.permissions.external_model_provider = True
        if provider.has_trained_checkpoint():
            self.context.trained_checkpoint_loaded = True
            self.context.permissions.trained_checkpoint_loaded = True

        system_prompt = build_system_prompt(read_only=read_only)
        context_text = self._initial_context()
        first_message = f"Task: {user_task}"
        if context_text:
            first_message += f"\n\n{context_text}"
        messages: List[Dict[str, str]] = [{"role": "user", "content": first_message}]
        steps: List[Dict[str, Any]] = []

        def emit(event: Dict[str, Any]) -> None:
            steps.append(event)
            if on_event is not None:
                on_event(event)

        def finish(status: str, message: str, final_answer: Optional[str] = None) -> AgentRunResult:
            return AgentRunResult(status=status, message=message, steps=steps,
                                  transcript=steps, final_answer=final_answer,
                                  provider_mode=provider.provider_mode,
                                  last_brain=provider.last_brain,
                                  files_changed=list(files_changed))

        observations_seen = 0
        synthesis_provider_failed = False

        def synthesize_final(reason: str) -> Optional[str]:
            """One last final-only provider call.

            A task must not end in a generic/internal failure after the
            agent already gathered observations: if the loop hits the
            step cap, the exploration cap, or a provider error
            mid-exploration, ask once more with only the gathered
            context and an explicit final-answer instruction. Prose is
            accepted. In fix mode the report lists the issues found
            and whether a fix was applied.
            """
            if observations_seen == 0:
                return None
            compact = [messages[0]] + [
                m for m in messages[1:]
                if m.get("role") == "user"
                and str(m.get("content", "")).startswith("Observation:")
            ][-(4 if read_only else 6):]
            if read_only:
                instruction = (
                    "Stop exploring. Answer the original question "
                    "now from the observations above, as "
                    '{"final": "<answer>"}. If the observations '
                    "are incomplete, say what you found and what "
                    "remains uncertain. Do not call tools.")
            else:
                changed = (", ".join(files_changed)
                           if files_changed else "none")
                if files_changed:
                    fixed_part = (
                        "'Fixed:' stating the change already made in "
                        f"those files. Files already changed: {changed}. ")
                else:
                    # No edit tool succeeded: claiming 'Fixed:' here
                    # produced a report saying fixed while nothing
                    # was pushed (2026-12-26 nexapaywallet-backend).
                    fixed_part = (
                        "'Not fixed yet:' - NO files have been changed, "
                        "so you must NOT claim anything was fixed, "
                        "changed, or updated. Describe the one suggested "
                        "fix that should be applied next instead. ")
                instruction = (
                    "Stop exploring. Do not call tools. Reply as "
                    '{"final": "<report>"} where the report starts '
                    "with 'Issues found:' followed by a short numbered "
                    "list of the concrete issues you actually saw in "
                    "the observations (file + what is wrong), then "
                    + fixed_part +
                    "Do not invent issues you did not observe.")
            compact.append({"role": "user", "content": instruction})
            nonlocal synthesis_provider_failed
            try:
                out = provider.complete(system_prompt, compact)
            except ProviderError:
                synthesis_provider_failed = True
                return None
            try:
                parsed = self.planner.parse(out)
                if parsed.is_final:
                    return parsed.final_answer
            except PlannerError:
                pass
            text = (out or "").strip()
            if len(text) >= 40 and not text.startswith("{"):
                return text
            return None

        call_counts: Dict[str, int] = {}
        read_only_steps = 0
        blocked_reads = 0
        files_changed: List[str] = []

        for step_number in range(1, max_steps + 1):
            try:
                model_output = provider.complete(system_prompt, messages)
            except ProviderError as e:
                emit({"type": "provider_error", "step": step_number, "message": str(e),
                      "brain": provider.last_brain})
                answer = synthesize_final("provider_error")
                if answer:
                    emit({"type": "final", "step": step_number,
                          "final_answer": answer, "brain": provider.last_brain,
                          "synthesized": True})
                    return finish("completed", answer, final_answer=answer)
                return finish("provider_error", str(e))
            messages.append({"role": "assistant", "content": model_output})

            try:
                parsed = self.planner.parse(model_output)
            except PlannerError as e:
                # Ask mode: a substantial prose reply IS the answer.
                # Rejecting it for missing JSON burned steps until the
                # generic failure, even though the model had answered.
                prose = (model_output or "").strip()
                if read_only and len(prose) >= 80 and not prose.startswith("{"):
                    emit({"type": "final", "step": step_number,
                          "final_answer": prose, "brain": provider.last_brain,
                          "prose": True})
                    return finish("completed", prose, final_answer=prose)
                emit({"type": "planner_error", "step": step_number, "message": str(e),
                      "brain": provider.last_brain})
                messages.append({"role": "user", "content":
                                 f"Observation: invalid step. {e} Reply with one valid JSON object."})
                continue

            if parsed.is_final:
                emit({"type": "final", "step": step_number, "final_answer": parsed.final_answer,
                      "brain": provider.last_brain})
                return finish("completed", parsed.final_answer or "", final_answer=parsed.final_answer)

            request = parsed.tool_request
            assert request is not None  # planner guarantees one of the two
            tool_def = get_tool(request.tool_name)  # planner already validated
            emit({"type": "tool_request", "step": step_number, "tool": request.tool_name,
                  "args": request.arguments, "rationale": request.rationale,
                  "mutating": tool_def.mutating, "brain": provider.last_brain})

            signature = request.tool_name + ":" + json.dumps(
                request.arguments, sort_keys=True, default=str)
            call_counts[signature] = call_counts.get(signature, 0) + 1
            repeats = call_counts[signature]
            if repeats >= 2 and not tool_def.mutating:
                # Second identical read: the result cannot have changed
                # (counts reset after an edit). Don't burn the step
                # re-executing it; correct course instead.
                observation = (
                    f"Observation: LOOP DETECTED. You have called "
                    f"'{request.tool_name}' with the same arguments "
                    f"{repeats} times; it was NOT executed again and the "
                    "result would be identical. Stop exploring: make the "
                    "edit now with apply_patch/edit_file, or reply "
                    '{"final": "..."} if you cannot.')
                emit({"type": "observation", "step": step_number,
                      "tool": request.tool_name, "status": "loop_detected",
                      "observation": observation})
                messages.append({"role": "user", "content": observation})
                continue

            if (exploration_cap is not None and not tool_def.mutating
                    and not files_changed
                    and read_only_steps >= exploration_cap):
                # Hard audit budget: reserve the remaining steps for
                # the fix attempt and the final report. First blocked
                # read forces edit-or-finish; a second one ends
                # exploration and synthesizes the report now.
                blocked_reads += 1
                if blocked_reads >= 2:
                    emit({"type": "exploration_cap", "step": step_number,
                          "tool": request.tool_name,
                          "status": "cap_reached"})
                    break
                observation = (
                    f"Observation: AUDIT BUDGET REACHED. You have used "
                    f"{read_only_steps} exploration steps; "
                    f"'{request.tool_name}' was NOT executed. Your next "
                    "step must be an edit (apply_patch/edit_file) fixing "
                    "the ONE highest-impact issue with the smallest safe "
                    'change, or {"final": "Issues found: ... Fixed: '
                    '..."} if no safe fix is possible. No more '
                    "reading/searching.")
                emit({"type": "observation", "step": step_number,
                      "tool": request.tool_name,
                      "status": "exploration_cap",
                      "observation": observation})
                messages.append({"role": "user", "content": observation})
                continue

            approved = False
            denial: Optional[str] = None
            if tool_def.mutating:
                if read_only:
                    denial = "read-only mode: mutating tools are denied"
                elif tool_def.requires_terminal and not self.context.permissions.enable_terminal_tools:
                    denial = "run_terminal is disabled (KODRA_ENABLE_TERMINAL_TOOLS=false)"
                elif approval_callback is not None:
                    approved = bool(approval_callback(request.tool_name, request.arguments, request.rationale))
                    if not approved:
                        denial = "the user did not approve this tool call"
                elif self.context.permissions.require_approval or tool_def.requires_terminal:
                    denial = "approval required but no approval callback is available"

            if denial is not None:
                observation = (f"Observation: tool '{request.tool_name}' was NOT executed: {denial}. "
                               "Adapt your plan or give a final answer explaining this.")
                emit({"type": "observation", "step": step_number, "tool": request.tool_name,
                      "status": "denied", "observation": observation})
                messages.append({"role": "user", "content": observation})
                continue

            result = self.call_tool(request.tool_name, approved=approved,
                                    autonomous=True, **request.arguments)
            observations_seen += 1
            observation = _format_observation(
                request.tool_name, result,
                limit=2500 if read_only else _MAX_OBSERVATION_CHARS)
            emit({"type": "observation", "step": step_number, "tool": request.tool_name,
                  "status": result.status, "observation": observation})

            reminders = []
            if request.tool_name in _EDIT_TOOLS and result.status == "ok":
                path = request.arguments.get("relative_path") or "(patched files)"
                if path not in files_changed:
                    files_changed.append(str(path))
                call_counts.clear()  # state changed; re-reads are legit now
            elif not tool_def.mutating:
                read_only_steps += 1
            if repeats == 2:
                reminders.append(
                    f"SYSTEM REMINDER: that was the same '{request.tool_name}' "
                    "call with the same arguments as before. Do not repeat "
                    "calls - use what you already learned.")
            if read_only and max_steps - step_number <= 2:
                # Ask mode is step-capped: wrap up with what was
                # learned instead of exploring until the budget
                # runs out and the user gets a generic failure.
                reminders.append(
                    "SYSTEM REMINDER: only "
                    f"{max_steps - step_number} step(s) left. Stop "
                    "exploring now and reply with "
                    '{"final": "..."} summarizing your findings so '
                    "far and answering the question as well as you "
                    "can with what you already learned.")
            if (exploration_cap is not None and not files_changed
                    and read_only_steps >= exploration_cap):
                reminders.append(
                    "SYSTEM REMINDER: audit phase complete "
                    f"({read_only_steps} exploration steps). Your NEXT "
                    "step must be an edit fixing the ONE highest-impact "
                    "issue, or a final report starting 'Issues found:'. "
                    "Further reads will not be executed.")
            elif not read_only and not files_changed and read_only_steps >= _EXPLORATION_BUDGET:
                remaining = max_steps - step_number
                if remaining <= 4:
                    reminders.append(
                        f"SYSTEM REMINDER: URGENT - {read_only_steps} "
                        f"exploration steps, no edit yet, only {remaining} "
                        "steps left. Your NEXT step must be an edit "
                        "(apply_patch/edit_file) making the smallest safe "
                        'change, or {"final": "..."} explaining why not. '
                        "No more reading/searching.")
                elif read_only_steps >= _EXPLORATION_BUDGET + 4:
                    reminders.append(
                        f"SYSTEM REMINDER: {read_only_steps} exploration "
                        "steps and still no edit. Stop exploring and make "
                        "the smallest safe edit now with "
                        "apply_patch/edit_file, then finish.")
                else:
                    reminders.append(
                        f"SYSTEM REMINDER: you have used {read_only_steps} "
                        "read-only steps without editing. Exploration "
                        "budget reached: make the edit now with "
                        "apply_patch/edit_file (smallest safe change), or "
                        'reply {"final": "..."} if no change is needed.')
            suffix = ("\n" + "\n".join(reminders)) if reminders else ""
            messages.append({"role": "user", "content":
                             observation + suffix +
                             "\nReply with the next JSON step object."})

        answer = synthesize_final("max_steps")
        if answer:
            emit({"type": "final", "step": max_steps,
                  "final_answer": answer, "brain": provider.last_brain,
                  "synthesized": True})
            return finish("completed", answer, final_answer=answer)
        emit({"type": "max_steps_reached", "step": max_steps,
              "files_changed": list(files_changed)})
        if synthesis_provider_failed and not files_changed:
            # Providers (all of them) failed during synthesis: honest
            # busy, not the generic "smaller task" failure.
            return finish("provider_error",
                          "All providers failed during synthesis.")
        if files_changed:
            # A real change exists: callers (GitHub Fix) should still
            # commit/PR it instead of discarding the work.
            return finish("max_steps_reached",
                          "Kodra made changes to "
                          f"{len(files_changed)} file(s) "
                          f"({', '.join(files_changed)}) but could not "
                          "write a final summary.")
        return finish("max_steps_reached",
                      "Kodra could not finish that in time. Try again, "
                      "or give a smaller, more specific task.")

    def run_autonomous_task(self, user_task: str, provider: Optional[ModelProvider] = None, **kwargs: Any) -> AgentRunResult:
        """The full loop. Without a provider there is nothing to drive it."""
        if provider is None:
            return AgentRunResult(
                status="provider_required",
                message=(
                    "Kodra Agent's loop needs a model provider: set "
                    "KODRA_AGENT_PROVIDER=gemini (GEMINI_API_KEY), kodra "
                    "(trained local checkpoint, experimental), or hybrid "
                    "(KodraGPT first, Gemini fallback), or pass "
                    "provider=... explicitly."
                ),
            )
        return self.run_task(user_task, provider, **kwargs)
