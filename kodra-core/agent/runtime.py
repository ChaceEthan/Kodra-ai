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


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated, {len(text) - limit} more chars]"


def _format_observation(tool_name: str, result: AgentRunResult) -> str:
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
    return _truncate("\n".join(parts), _MAX_OBSERVATION_CHARS)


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
    ) -> AgentRunResult:
        """Run the agent loop for one task.

        approval_callback(tool_name, args, rationale) -> bool is asked
        before every mutating tool call when provided; with no callback,
        mutating tools that require approval are denied. read_only=True
        denies all mutating tools outright (the CLI `ask` command).
        on_event receives structured step dicts for display/logging.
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
                                  last_brain=provider.last_brain)

        for step_number in range(1, max_steps + 1):
            try:
                model_output = provider.complete(system_prompt, messages)
            except ProviderError as e:
                emit({"type": "provider_error", "step": step_number, "message": str(e),
                      "brain": provider.last_brain})
                return finish("provider_error", str(e))
            messages.append({"role": "assistant", "content": model_output})

            try:
                parsed = self.planner.parse(model_output)
            except PlannerError as e:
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
            observation = _format_observation(request.tool_name, result)
            emit({"type": "observation", "step": step_number, "tool": request.tool_name,
                  "status": result.status, "observation": observation})
            messages.append({"role": "user", "content":
                             observation + "\nReply with the next JSON step object."})

        emit({"type": "max_steps_reached", "step": max_steps})
        return finish("max_steps_reached",
                      f"Stopped after {max_steps} steps without a final answer. "
                      "Increase --max-steps or narrow the task.")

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
