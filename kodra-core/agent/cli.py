"""
Kodra Agent CLI.

Usage (from kodra-core/):
    python -m agent.cli run "fix the failing test" --workspace ..
    python -m agent.cli ask "how does training work?" --workspace ..
    python -m agent.cli tools
    python -m agent.cli status

Brain selection: KODRA_AGENT_PROVIDER=gemini (default; GEMINI_API_KEY),
kodra (experimental local checkpoint), or hybrid (KodraGPT first,
Gemini fallback) - see agent/providers.py.
Mutating tools prompt for approval before running (--yes skips the prompt
except for run_terminal, which always prompts and is disabled by default).
`ask` is read-only: mutating tools are always denied.
"""
import argparse
import json
import os
import sys
from typing import Any, Callable, Dict, List, Optional

# Allow `python -m agent.cli` from kodra-core/ (normal case) and direct
# `python agent/cli.py` from kodra-core/ alike.
_SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SYS_DIR not in sys.path:
    sys.path.insert(0, _SYS_DIR)

from agent.context import AgentContext
from agent.providers import ModelProvider, ProviderError, build_provider, resolve_provider_mode
from agent.runtime import KODRA_AGENT_RUNTIME_STATUS, AgentRuntime
from agent.tool_registry import list_tools
from configs.env import load_dotenv_once, load_runtime_config

_MAX_DISPLAY_CHARS = 600


def _truncate(text: str, limit: int = _MAX_DISPLAY_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + f"... [{len(text) - limit} more chars]"


def _format_args(args: Dict[str, Any]) -> str:
    try:
        rendered = json.dumps(args, default=str)
    except (TypeError, ValueError):
        rendered = str(args)
    return _truncate(rendered, 400)


def _make_approval_callback(auto_yes: bool, input_fn: Callable[[str], str],
                            out: Callable[[str], None]) -> Callable[[str, Dict[str, Any], str], bool]:
    def approve(tool_name: str, args: Dict[str, Any], rationale: str) -> bool:
        if auto_yes and tool_name != "run_terminal":
            out(f"  [auto-approved via --yes] {tool_name}")
            return True
        # run_terminal always prompts, even with --yes.
        out(f"  Approval needed: {tool_name} {_format_args(args)}")
        if rationale:
            out(f"  Rationale: {rationale}")
        try:
            answer = input_fn("  Approve? [y/N] ")
        except EOFError:
            return False
        return answer.strip().lower() in ("y", "yes")
    return approve


def _make_event_printer(out: Callable[[str], None]) -> Callable[[Dict[str, Any]], None]:
    def on_event(event: Dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "tool_request":
            marker = "mutating" if event.get("mutating") else "read-only"
            out(f"[{event['step']}] {event['tool']} ({marker}) {_format_args(event.get('args', {}))}")
            if event.get("rationale"):
                out(f"    why: {event['rationale']}")
        elif kind == "observation":
            first_lines = "\n".join(str(event.get("observation", "")).splitlines()[:6])
            out(f"    -> {event.get('status')}: {_truncate(first_lines)}")
        elif kind == "planner_error":
            out(f"[{event['step']}] model reply was not a valid step; asking it to correct itself")
        elif kind == "provider_error":
            out(f"Provider error: {event.get('message')}")
    return on_event


def _cmd_tools(out: Callable[[str], None]) -> int:
    out("Kodra Agent tools:")
    for tool in list_tools():
        kind = "mutating" if tool.mutating else "read-only"
        if tool.requires_terminal:
            kind += ", terminal (disabled by default)"
        arg_spec = ", ".join(tool.arguments) if tool.arguments else "no arguments"
        out(f"  {tool.name}({arg_spec}) [{kind}] - {tool.description}")
    return 0


def _cmd_status(workspace: str, out: Callable[[str], None]) -> int:
    load_dotenv_once()
    runtime_cfg = load_runtime_config()
    out(f"Runtime loop status: {KODRA_AGENT_RUNTIME_STATUS}")
    try:
        mode = resolve_provider_mode()
    except ProviderError as e:
        mode = f"invalid ({e})"
    out(f"Provider mode: {mode} (KODRA_AGENT_PROVIDER; default gemini)")
    out(f"Gemini model: {os.environ.get('KODRA_AGENT_MODEL') or 'gemini-3.5-flash-lite'}")
    out(f"GEMINI_API_KEY: {'set' if os.environ.get('GEMINI_API_KEY') else 'not set'}")
    out(f"GROQ_API_KEY: {'set' if os.environ.get('GROQ_API_KEY') else 'not set'}"
        " (fallback after Gemini)")
    out(f"OPENROUTER_API_KEY: {'set' if os.environ.get('OPENROUTER_API_KEY') else 'not set'}"
        " (fallback after Groq)")
    out(f"Workspace: {os.path.abspath(workspace)}")
    out(f"Require tool approval: {runtime_cfg.require_tool_approval}")
    out(f"Terminal tools enabled: {runtime_cfg.enable_terminal_tools}")
    return 0


def _cmd_run(task: str, workspace: str, max_steps: int, auto_yes: bool, model: Optional[str],
             read_only: bool, provider: Optional[ModelProvider],
             input_fn: Callable[[str], str], out: Callable[[str], None],
             provider_mode: Optional[str] = None) -> int:
    load_dotenv_once()
    if provider is None:
        try:
            provider = build_provider(provider_mode, model=model)
        except ProviderError as e:
            out(f"Cannot start Kodra Agent: {e}")
            return 2
    workspace_abs = os.path.abspath(workspace)
    if not os.path.isdir(workspace_abs):
        out(f"Workspace is not a directory: {workspace_abs}")
        return 2
    context = AgentContext.build(
        workspace_abs,
        trained_checkpoint_loaded=provider.has_trained_checkpoint(),
        external_model_provider=bool(getattr(provider, "is_external", False)))
    runtime = AgentRuntime(context)
    mode = "ask (read-only)" if read_only else "run"
    out(f"Kodra Agent {mode} | provider={provider.provider_mode} | workspace={workspace_abs}")
    result = runtime.run_task(
        task,
        provider,
        approval_callback=None if read_only else _make_approval_callback(auto_yes, input_fn, out),
        max_steps=max_steps,
        on_event=_make_event_printer(out),
        read_only=read_only,
    )
    if result.status == "completed":
        out("\nFinal answer:")
        out(result.final_answer or result.message)
        return 0
    out(f"\nAgent stopped ({result.status}): {result.message}")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kodra", description="Kodra Agent CLI (gemini/kodra/hybrid provider; see agent/providers.py)")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run a task; mutating tools prompt for approval")
    run.add_argument("task")
    run.add_argument("--workspace", default=".")
    run.add_argument("--max-steps", type=int, default=12)
    run.add_argument("--yes", action="store_true", help="auto-approve mutating tools (run_terminal still prompts)")
    run.add_argument("--model", default=None, help="provider model override (default: KODRA_AGENT_MODEL or gemini-3.5-flash-lite)")
    run.add_argument("--provider", default=None, choices=["gemini", "kodra", "hybrid"],
                     help="agent brain (default: KODRA_AGENT_PROVIDER or gemini)")

    ask = sub.add_parser("ask", help="Ask a question; read-only, mutating tools are denied")
    ask.add_argument("question")
    ask.add_argument("--workspace", default=".")
    ask.add_argument("--max-steps", type=int, default=12)
    ask.add_argument("--model", default=None)
    ask.add_argument("--provider", default=None, choices=["gemini", "kodra", "hybrid"])

    sub.add_parser("tools", help="List agent tools")
    status = sub.add_parser("status", help="Show agent/provider status (never prints secrets)")
    status.add_argument("--workspace", default=".")
    return parser


def main(argv: Optional[List[str]] = None, provider: Optional[ModelProvider] = None,
         input_fn: Callable[[str], str] = input, out: Callable[[str], None] = print) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "tools":
        return _cmd_tools(out)
    if args.command == "status":
        return _cmd_status(args.workspace, out)
    if args.command == "run":
        return _cmd_run(args.task, args.workspace, args.max_steps, args.yes, args.model,
                        read_only=False, provider=provider, provider_mode=args.provider,
                        input_fn=input_fn, out=out)
    if args.command == "ask":
        return _cmd_run(args.question, args.workspace, args.max_steps, auto_yes=False,
                        model=args.model, read_only=True, provider=provider,
                        provider_mode=args.provider, input_fn=input_fn, out=out)
    return 2  # pragma: no cover - argparse enforces subcommands


if __name__ == "__main__":
    raise SystemExit(main())
