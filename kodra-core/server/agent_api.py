"""
Dashboard Agent Chat logic (torch-free, unit-testable).

The FastAPI endpoint in server/backend.py is a thin wrapper around
run_agent_task(); keeping the logic here means tests can drive it with a
ScriptedProvider and a temp workspace without importing torch or the
full backend.

Safety model for the web surface (stricter than the CLI, where a human
approves each tool call interactively):
- mode="ask" is read-only: mutating tools are denied outright.
- mode="run" only executes mutating tools when the user explicitly
  ticked "approve file changes" for that task (approve_mutations).
- run_terminal is NEVER approved from the web, regardless of mode or
  the approval checkbox.
- One run at a time per process; concurrent requests get AgentBusyError.
"""
import os
import re
import threading
from typing import Any, Callable, Dict, Optional

from agent.context import AgentContext
from agent.providers import ModelProvider
from agent.runtime import AgentRuntime
from server.friendly_errors import log_and_friendly, sanitize_steps

_run_lock = threading.Lock()

# Public Ask mode is step-capped server-side (gateway enforces the same).
ASK_MAX_STEPS = 8


def requires_api_key(mode: str) -> bool:
    """Auth split: read-only ask is public; anything else needs the key."""
    return mode != "ask"


def effective_max_steps(mode: str, requested: int) -> int:
    if mode == "ask":
        return max(1, min(requested, ASK_MAX_STEPS))
    return requested


_GREETINGS_EN = {
    "hi", "hello", "hey", "hiya", "yo", "hi there", "hello there",
    "hey there", "good morning", "good afternoon", "good evening",
    "bonjour", "salut", "hola",
}
_GREETINGS_RW = {
    "muraho", "bwakeye", "mwiriwe", "amakuru", "amahoro",
    "muraho neza", "bwakeye neza",
}


_SMALL_TALK = {
    "how are you", "how are you doing", "how are you today",
    "how is it going", "hows it going", "how do you feel",
    "are you ok", "are you okay", "whats up", "what is up",
    "amakuru yawe", "umeze ute", "umeze neza",
    "thank you", "thanks", "murakoze", "bye", "goodbye",
    "see you", "who are you", "what is your name",
    "what can you do",
}
_VAGUE = {
    "what", "why", "how", "when", "where", "who", "which", "huh",
    "ok", "okay", "yes", "no", "yeah", "yep", "nope", "hmm", "eh",
    "and", "so", "then", "really", "seriously",
}
_GREETING_PREFIX = re.compile(
    r"^(hi|hello|hey|muraho|bwakeye|mwiriwe|good morning|"
    r"good afternoon|good evening)[ ,]+(.+)$")


def greeting_reply(task: str) -> Optional[str]:
    """Instant reply for a greeting / small talk, else None.

    Saves a provider call (quota + latency) and tool use for
    "Hi" / "How are you"-style messages. Only matches short,
    small-talk-only text; real questions fall through to the agent.
    """
    if len(task.strip()) > 40:
        return None
    normalized = re.sub(r"[^a-zà-ÿ ]", "", task.lower()).strip()
    normalized = re.sub(r"\s+", " ", normalized)
    if normalized in _VAGUE:
        # "What" / "why" / "ok" alone: clarify instantly instead of
        # sending a content-free task to the agent, which used tools
        # and answered with meta commentary about the prompt.
        return (
            "Could you say a bit more? Ask me about the code — for "
            "example: \"How does training work in this project?\" — "
            "or switch to Run mode to give me a task."
        )
    prefixed = _GREETING_PREFIX.match(normalized)
    core = prefixed.group(2) if prefixed else normalized
    if normalized in _GREETINGS_RW or normalized in _GREETINGS_EN:
        return (
            "Hi! I'm Kodra, an AI coding partner. Ask me about this "
            "codebase — for example: \"How does training work in this "
            "project?\" — or switch to Run mode to give me a task."
        )
    if re.fullmatch(r"what (ca|can|could|do) you do( for me)?", core) or core in ("what do you do", "your capabilities", "help me"):
        return ("I'm Kodra, an AI coding partner. I can explain this "
                "codebase in Ask mode, do tasks in Run mode, and fix "
                "GitHub repos from the + menu.")
    if core in _SMALL_TALK or normalized in _SMALL_TALK:
        if core.startswith(("thank", "murakoze")):
            return "You're welcome! Ask me anything about the code, or switch to Run mode to give me a task."
        if core in ("bye", "goodbye", "see you"):
            return "Goodbye! I'll be here when you need help with the code."
        if core in ("who are you", "what is your name", "what can you do"):
            return (
                "I'm Kodra, an AI coding partner. I can explain this "
                "codebase in Ask mode, do tasks in Run mode, and fix "
                "GitHub repos from the + menu."
            )
        return (
            "I'm doing great, thank you! I'm Kodra, ready to help "
            "with your code — ask me a question, or switch to Run "
            "mode to give me a task."
        )
    return None


class AgentBusyError(RuntimeError):
    """Another agent run is already in progress."""


def make_approval_callback(mode: str, approve_mutations: bool) -> Callable[[str, Dict[str, Any], str], bool]:
    """Approval decision for one web-submitted task. Pure and testable."""
    def approve(tool_name: str, args: Dict[str, Any], rationale: str) -> bool:
        if tool_name == "run_terminal":
            return False  # never from the web, no exceptions
        return mode == "run" and bool(approve_mutations)
    return approve


def run_agent_task(
    task: str,
    mode: str,
    approve_mutations: bool,
    max_steps: int,
    provider: ModelProvider,
    workspace: str,
    trained_checkpoint_loaded: bool = False,
    lock_wait_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """Run one agent task and return a JSON-ready result dict.

    Raises AgentBusyError if another run holds the lock. Ask waits a
    short queue window instead of instant 409: a slow provider step
    (e.g. Gemini 503 -> fallback) can hold the lock past the moment a
    normal sequential user sends their next question.
    """
    if lock_wait_seconds is None:
        if mode == "ask":
            try:
                lock_wait_seconds = float(os.environ.get(
                    "KODRA_ASK_LOCK_WAIT_SECONDS", "25"))
            except ValueError:
                lock_wait_seconds = 25.0
        else:
            lock_wait_seconds = 0.0
    if lock_wait_seconds > 0:
        acquired = _run_lock.acquire(timeout=lock_wait_seconds)
    else:
        acquired = _run_lock.acquire(blocking=False)
    if not acquired:
        raise AgentBusyError("An agent task is already running. Wait for it to finish, then retry.")
    try:
        context = AgentContext.build(
            workspace,
            trained_checkpoint_loaded=(
                trained_checkpoint_loaded or provider.has_trained_checkpoint()),
            external_model_provider=bool(getattr(provider, "is_external", False)),
        )
        runtime = AgentRuntime(context)
        result = runtime.run_task(
            task,
            provider,
            approval_callback=make_approval_callback(mode, approve_mutations),
            max_steps=effective_max_steps(mode, max_steps),
            read_only=(mode == "ask"),
        )
        if result.status == "completed":
            message = result.message
            final_answer = result.final_answer
        else:
            # Detailed diagnostics stay in server logs; users get a
            # short friendly message with no provider internals.
            if result.status == "provider_error":
                # All brains failed (quota/busy/timeout): say so
                # honestly instead of blaming the task size.
                import logging
                logging.getLogger("kodra.accounts").warning(
                    "kodra provider_error type=%s detail=%s",
                    type(result.message).__name__,
                    str(result.message)[:500])
                message = "Kodra is busy right now. Try again in a minute."
            else:
                message = log_and_friendly(
                    f"status={result.status}: {result.message}")
            final_answer = message
        return {
            "success": result.status == "completed",
            "status": result.status,
            "message": message,
            "final_answer": final_answer,
            "steps": sanitize_steps(result.steps),
            "mode": mode,
            # Never tell users which internal model answered.
            "provider_mode": "kodra",
            "last_brain": None,
        }
    finally:
        _run_lock.release()
