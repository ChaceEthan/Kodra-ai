# Kodra Agent

**KODRA AGENT RUNTIME: IMPLEMENTED, PLUGGABLE PROVIDER.** The agent loop
(model → planner → approval → tool execution → observation → final answer)
is implemented and tested, with a CLI. Brain selection is
`KODRA_AGENT_PROVIDER=gemini|kodra|hybrid` (default `gemini`):
`kodra` uses the loaded KodraGPT checkpoint in the tool-trajectory
format (experimental — 256-token context, ~5.85M params, strict JSON
validation), `hybrid` tries KodraGPT first and then the external
fallback chain on invalid JSON / no checkpoint / context overflow.
In `gemini` and `hybrid` modes the external chain is
**Gemini → Groq → OpenRouter** (only configured keys; HTTP 429/quota
moves to the next brain). Free keys: console.groq.com
(`GROQ_API_KEY`/`GROQ_MODEL`, default `llama-3.3-70b-versatile`),
openrouter.ai (`OPENROUTER_API_KEY`/`OPENROUTER_MODEL`, default
`meta-llama/llama-3.3-70b-instruct:free`). Responses and
`GET /api/agent/status` report `provider_mode` and which brain answered
last (`last_brain` / `last_brain_used`). See `TOOL_TRAINING.md` for the
eval gates before trusting local mode.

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
`--model` overrides the Gemini model (`KODRA_AGENT_MODEL`, default
`gemini-3.5-flash-lite`), `--provider gemini|kodra|hybrid` overrides
`KODRA_AGENT_PROVIDER` for one run. Local mode loads
`KODRA_CHECKPOINT_PATH` (or `kodra-core/checkpoints/kodra_gpt_latest.pt`)
once; in the server it reuses the backend's already-loaded model.

## Dashboard Agent Chat

`POST /api/agent/run` (API-key protected, logic in `server/agent_api.py`)
runs one task server-side for the dashboard's Agent Chat tab, using the
server's `KODRA_AGENT_PROVIDER` brain and the repo root as workspace. It is stricter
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
| `providers.py` | Pluggable brains: `GeminiProvider`, `GroqProvider`/`OpenRouterProvider` (OpenAI-compatible free fallbacks), `KodraLocalProvider` (strict JSON steps), `FallbackChainProvider`/`HybridProvider` (KodraGPT → Gemini → Groq → OpenRouter), `ScriptedProvider` (tests) |
| `local_kodra.py` | Local wiring: backend-registered shared model, else lazy disk-checkpoint singleton (torch imported lazily) |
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

- Reliable KodraGPT-only agency: local/hybrid modes exist, but at
  256-token context the local brain only fits tiny tasks; scaling and
  eval gates are in `TOOL_TRAINING.md`.
- Repository context / retrieval (`REPOSITORY VECTOR INDEX: NOT_YET_IMPLEMENTED`).
  `VECTOR_DB_PROVIDER` / `VECTOR_DB_PATH` are a configuration boundary only;
  nothing reads or writes embeddings today. The loop instead starts from a
  top-level directory listing + `git status` and explores with tools.
- A packaged `kodra` console-script entry point and the VS Code extension
  (Phase 3).
