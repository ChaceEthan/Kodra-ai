# Kodra Agent

**KODRA AGENT RUNTIME: IMPLEMENTED, EXTERNAL PROVIDER.** The agent loop
(model → planner → approval → tool execution → observation → final answer)
is implemented and tested, with a CLI. It is currently driven by an
external model provider (Gemini), because KodraGPT (~4.83M params,
character-level, no instruction tuning) cannot emit structured tool calls
yet. Do not describe KodraGPT itself as the agent brain until it is
instruction-tuned to drive this loop. See `GET /api/agent/status` for live
status.

## Usage

```bash
cd kodra-core
export GEMINI_API_KEY=...        # or put it in the repo-root .env
python -m agent.cli run "fix the failing test" --workspace ..
python -m agent.cli ask "how does training work?" --workspace ..   # read-only
python -m agent.cli tools
python -m agent.cli status
```

`run` prompts for approval before each mutating tool (`--yes` auto-approves
except `run_terminal`, which always prompts and is disabled by default).
`ask` denies all mutating tools. `--max-steps` bounds the loop (default 12),
`--model` overrides the provider model (`KODRA_AGENT_MODEL`, default
`gemini-3.5-flash-lite`).

## Dashboard Agent Chat

`POST /api/agent/run` (API-key protected, logic in `server/agent_api.py`)
runs one task server-side for the dashboard's Agent Chat tab, using the
server's `GEMINI_API_KEY` and the repo root as workspace. It is stricter
than the CLI: `ask` mode is read-only; `run` mode mutates only when the
request explicitly sets `approve_mutations` for that task;
`run_terminal` is never approved from the web; one run at a time (409
while busy). On Render the workspace filesystem is ephemeral, so file
changes do not survive redeploys/restarts.

## What's implemented

| Module | Status |
|---|---|
| `tools.py` | All 11 tools implemented and tested: `read_file`, `search_files`, `search_code`, `list_directory`, `git_status`, `git_diff` (read-only, execute immediately); `create_file`, `edit_file`, `apply_patch`, `run_tests`, `run_terminal` (mutating, approval-gated) |
| `tool_registry.py` | Catalog of the tools, mutating flags, and argument specs shared by the planner prompt and CLI |
| `permissions.py` | `PermissionPolicy` - the single place that decides ALLOW / REQUIRES_APPROVAL / DENY for a tool call |
| `context.py` | `AgentContext` - shared state container (workspace, tools, permissions) |
| `providers.py` | Pluggable model providers: `GeminiProvider` (REST, stdlib only) and `ScriptedProvider` (tests/demos) |
| `planner.py` | Parses one JSON step per model reply (`{"tool": ...}` or `{"final": ...}`), tolerating fences/prose; builds the system prompt |
| `runtime.py` | `AgentRuntime.run_task()` - the full loop with approval callback, step events, planner-error recovery, and a step bound. `call_tool()` still dispatches single tools directly |
| `cli.py` | `run` / `ask` / `tools` / `status` commands (`python -m agent.cli ...`) |

## Safety model

- Mutating tools require explicit human approval by default
  (`KODRA_REQUIRE_TOOL_APPROVAL=true`); the CLI prompts per call, and
  `ask` mode denies them outright.
- `run_terminal` is disabled by default (`KODRA_ENABLE_TERMINAL_TOOLS=false`)
  and, even when enabled, always requires approval (including with `--yes`)
  and is filtered against a denylist of destructive command patterns.
- **Autonomous mutation is refused unless a trained checkpoint is loaded
  or an external provider is driving the loop.** A randomly-initialized
  KodraGPT calling a mutating tool with nobody in the loop is a hard
  `DENY` in `PermissionPolicy`, independent of any approval flag - see
  `test_agent_runtime.py::TestPermissionPolicy`.
- Tools cannot escape the workspace (symlink-safe path checks), read
  `.env*` files, or read `.git` internals.

## Not implemented yet

- KodraGPT as the loop's model (needs instruction tuning on tool-call
  data; see `training/instruction_schema.py`).
- Repository context / retrieval (`REPOSITORY VECTOR INDEX: NOT_YET_IMPLEMENTED`).
  `VECTOR_DB_PROVIDER` / `VECTOR_DB_PATH` are a configuration boundary only;
  nothing reads or writes embeddings today. The loop instead starts from a
  top-level directory listing + `git status` and explores with tools.
- A packaged `kodra` console-script entry point and the VS Code extension
  (Phase 3).
