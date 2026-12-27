# Kodra AI Agent

> **Kodra AI Agent** is a research-oriented coding language model and future AI coding agent, built from the ground up in TypeScript/React (frontend) and Python/PyTorch (model core).
>
> *The current Phase 1 model (`kodra-tiny`) is an educational/research-scale model (~4.83M parameters). It is not yet comparable in capability to production coding assistants — see [ROADMAP](kodra-core/ROADMAP.md) for the progressive scale-up plan.*

## Official Product Identity

- **Product:** Kodra AI Agent
- **Model:** Kodra GPT (`KodraGPT`)
- **Core Engine:** Kodra Core
- **Future Agent:** Kodra Agent
- **Future VS Code Extension:** Kodra for VS Code
- **Tagline:** CODE • THINK • CREATE

## Repository Layout

```
.
├── src/                # React frontend (dashboard: architecture, tokenizer, training, tests, generation)
├── public/              # Branding assets
├── server.ts            # Express gateway: serves the frontend and proxies /api/* to the Python backend
├── package.json
│
├── kodra-core/           # Authoritative Python/PyTorch AI core
│   ├── configs/          # ModelConfig / TrainingConfig + Kodra Tiny/Small/Base/Medium size specs
│   ├── tokenizer/         # Phase 1 char tokenizer + Phase 2 byte-level BPE tokenizer
│   ├── model/             # KodraGPT: causal Pre-LN Transformer (attention, MLP, blocks)
│   ├── datasets/           # Sample corpus, DataLoader, and the scalable corpus pipeline
│   ├── training/           # Trainer (AdamW, warmup+cosine LR, grad accum/clip, AMP, checkpoints)
│   ├── evaluation/         # LM perplexity, code-completion, and syntax evaluation
│   ├── inference/          # Autoregressive code generation
│   ├── agent/              # Kodra Agent loop + CLI (external-provider driven)
│   ├── server/             # FastAPI backend serving real model/training state to the dashboard
│   ├── scripts/            # Project health verifier
│   ├── notebooks/          # Google Colab training notebook
│   └── tests/              # pytest suite
│
└── README.md
```

## Technology Stack

| Layer      | Technologies |
|------------|--------------|
| Frontend   | TypeScript, React, Vite, CSS (Tailwind) |
| Gateway    | Node.js, TypeScript, Express |
| AI Core    | Python, PyTorch |
| Model API  | FastAPI, Uvicorn |
| Testing    | pytest (Python core), TypeScript compiler (`tsc --noEmit`), Node's built-in test runner (gateway path-security tests) |
| Training   | Python/PyTorch, Google Colab-compatible notebook (`kodra-core/notebooks/`) |

Kodra GPT is a from-scratch PyTorch model — it does not call Claude, Gemini,
or OpenAI, and none of those providers are required to train, evaluate, or
generate with it. The one exception is the Kodra Agent CLI: its loop is
currently driven by an external provider (Gemini) because KodraGPT is not
instruction-tuned yet. See [Environment Configuration](#environment-configuration).

*Kodra AI Agent is not comparable in capability to Claude Code or other
production coding assistants yet — see [ROADMAP](kodra-core/ROADMAP.md).*

## Environment Configuration

Copy `.env.example` to `.env` and adjust as needed:
```bash
cp .env.example .env
```
`.env` is gitignored and must never be committed. Every variable has a safe
local-development default, so the app runs correctly even with no `.env`
file at all. See the comments in `.env.example` for the full list —
notably: the gateway/backend host+port, `KODRA_MODEL_SIZE`, `KODRA_DEVICE`,
`KODRA_ALLOWED_ORIGINS` (CORS), and the agent tool safety flags
(`KODRA_REQUIRE_TOOL_APPROVAL`, `KODRA_ENABLE_TERMINAL_TOOLS`).
`KODRA_AGENT_PROVIDER` selects the agent brain: `gemini` (default),
`kodra` (experimental local checkpoint), or `hybrid` (KodraGPT first,
external fallback). In `gemini` and `hybrid` modes the external brains
form a fallback chain — **Gemini → Groq → OpenRouter** (only providers
whose key is set) — so a Gemini free-tier quota failure (HTTP 429)
moves on to Groq/OpenRouter instead of failing the task. Free keys:
[console.groq.com](https://console.groq.com) (`GROQ_API_KEY`, default
model `llama-3.3-70b-versatile`, override `GROQ_MODEL`) and
[openrouter.ai](https://openrouter.ai) (`OPENROUTER_API_KEY`, default
model `openrouter/free`, override
`OPENROUTER_MODEL`). On Render, add them under **Environment** (never
in git). `GEMINI_API_KEY` is not needed to train, evaluate, or
generate with KodraGPT itself. `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`
remain reserved for optional future use.

## Security

The gateway binds `127.0.0.1` by default, so a fresh checkout is only
reachable from your own machine. If you set `APP_HOST=0.0.0.0` to reach it
from other devices, also set `KODRA_API_KEY`: when configured, mutating
endpoints (generate, tokenize, train start/stop/reset, run tests) and the
file endpoints require it (`Authorization: Bearer <key>` or `X-API-Key`),
on both the gateway and the FastAPI backend, and the dashboard prompts for
it. Never expose the train/tests endpoints to the public internet — they
start training jobs and execute the test suite. Put any non-local
deployment behind a trusted network or a reverse proxy with TLS.

## Quickstart

### Frontend + backend (recommended)
```bash
npm install
cd kodra-core && python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Windows
# .venv/bin/pip install -r requirements.txt   # macOS/Linux
cd ..
npm run dev   # starts the Express gateway on :3000, which spawns the FastAPI backend on :8000
```

### Python core only
```bash
cd kodra-core
python -m scripts.verify_project       # end-to-end health check
python -m pytest tests/ -q             # full test suite
python ../scripts/download_corpus.py --output-dir ../data/corpus --max-mb 20  # permissive-license corpus
python -m training.train --manifest ../data/corpus/manifest.json --tokenizer-type bpe --epochs 3 --require-ready
python -m evaluation.evaluator --full  # LM + code-completion + syntax evaluation
```

### Training KodraGPT

Real corpus download (permissive licenses only), BPE tokenizer, Colab GPU
notebook, and serving the trained checkpoint on Render via
`KODRA_CHECKPOINT_URL` are documented step by step in
[TRAINING.md](TRAINING.md). Notebook: `notebooks/kodra_train_colab.ipynb`.

### Kodra Agent CLI

The agent loop (planner + approval-gated tools) is implemented; the brain
is `KODRA_AGENT_PROVIDER=gemini` (default), `kodra` (experimental local
checkpoint, 256-token context), or `hybrid` (KodraGPT first, then the
Gemini → Groq → OpenRouter fallback chain on invalid JSON / no
checkpoint / context overflow / quota):

```bash
cd kodra-core
export GEMINI_API_KEY=...   # or set it in the repo-root .env
python -m agent.cli run "fix the failing test" --workspace ..
python -m agent.cli ask "how does training work?" --workspace ..  # read-only
python -m agent.cli tools
python -m agent.cli status
```

Mutating tools prompt for approval (`--yes` auto-approves except
`run_terminal`, which always prompts and is disabled by default). See
[kodra-core/agent/README.md](kodra-core/agent/README.md).

To fix a GitHub issue and open a PR automatically:

```bash
cd kodra-core
export GITHUB_TOKEN=<fine-grained PAT>  # see GITHUB_FIX.md
python -m agent.github_fix --repo owner/name --issue 42
```

See [GITHUB_FIX.md](GITHUB_FIX.md) for token permissions and safety notes.

Kodra has user accounts (email + password, scrypt-hashed; session
tokens hashed at rest) with **two separate Paddle subscriptions**:
the **Kodra subscription** grants monthly access to use Kodra
itself (chat, Run mode, GitHub Fix; `app_plan`, no API key), and
the **Kodra API** subscription grants a developer API key + quota
(`api_plan`, no Run/GitHub Fix). Buying one never grants the other.
External developers call the versioned, OpenAI-compatible-ish
**public API** (`POST /v1/chat/completions`, model `kodra-1`,
per-user `kodra_live_…` keys with scopes, monthly quota, and rate
limits). Accounts, sessions, keys, usage, and billing claims
persist in **Postgres when `DATABASE_URL` is set** (JSON-file
fallback for local dev). See [API.md](API.md),
[BILLING.md](BILLING.md), and [DATABASE.md](DATABASE.md).

The dashboard also has an **Agent Chat** tab (`POST /api/agent/run`,
API-key protected) that runs the same loop server-side with the
server's provider (`KODRA_AGENT_PROVIDER`; Gemini by default) — this is
how the agent works on the Render
deployment. **Ask** mode is read-only. **Run** mode changes files only
when you tick "Approve file changes for this task"; changes land in the
server workspace, which is **ephemeral on Render** (lost on
redeploy/restart). Terminal commands are never approved from the web,
and only one agent task runs at a time.

### Tests
```bash
npm run lint          # TypeScript type check
npm run test:server   # gateway path-security tests (Node's built-in test runner)
cd kodra-core && python -m pytest tests/ -q   # Python core test suite
```

See [kodra-core/README.md](kodra-core/README.md) for full details on the model core.

### Deploy on Render

The repo ships a `Dockerfile` (Node gateway + Python backend in one
container; the gateway spawns FastAPI itself) and a `render.yaml`
Blueprint:

1. Render Dashboard → **New → Blueprint** → select this repository.
2. When prompted, paste your Google AI Studio key as `GEMINI_API_KEY`.
   It is stored only in Render, never in Git.
3. `KODRA_API_KEY` is generated automatically; read it under
   **Environment** in Render — the dashboard prompts for it once.
4. Deploy. Render injects `PORT`; the gateway binds `0.0.0.0` via
   `APP_HOST` from the Blueprint.

Notes: the free plan sleeps when idle and has limited RAM — PyTorch may
need a paid instance if the backend runs out of memory. Checkpoints and
training data are not persisted on Render's ephemeral disk.

## Master Template Engine (Phase 02)
Reference templates with real source + `manifest.json` live in `templates/`
(business-website, school-management, ecommerce-store). Engine:
`kodra-core/server/template_engine.py` (selection, module composition with
dependency checks, customization, validation). Validate all:
`python3 scripts/validate-templates.py`. Admin catalog:
`GET /api/build/templates/catalog`.
