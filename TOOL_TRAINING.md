# Kodra tool-calling training plan

Goal: KodraGPT itself emits the agent planner protocol
(`kodra-core/agent/planner.py`) — exactly one JSON object per step,
`{"tool": "<name>", "args": {...}, "rationale": "..."}` or
`{"final": "..."}` — so the agent loop (GitHub Fix, Agent Chat Run mode)
could eventually run **without Gemini** and its quota.

Honest status today: KodraGPT is a 5.85M-parameter model, pretrained
2 epochs on ~20MB of Python and instruction-tuned on synthetic templates.
It learned Python *shape* and the Instruction/Response format; its logic
is unreliable and it has never emitted a tool call. Gemini is the agent
brain. This plan is how that changes, in order, with gates.

## The hard limit: 256-token context

`context_length` is **256 BPE tokens** (roughly 700–1,000 characters).
A real agent trajectory — system prompt with 11 tool definitions, task,
workspace listing, a file read, a patch, test output — is thousands of
tokens. The current model literally cannot see a whole trajectory, and
its positional embeddings were trained at 256.

Consequences:

- The synthetic trajectories in `datasets/tool_dataset.py` are
  deliberately tiny (avg ~1,000 chars): short tasks, 2-line files, short
  observations. They teach JSON validity, tool choice, argument shape,
  read-before-edit, run-tests-after-edit, and stopping with
  `{"final": ...}`. They do not teach real-repo reasoning.
- Before KodraGPT can drive real tasks, context must grow (see Scaling).
  Training tool-calling at 256 is still useful: format compliance is the
  prerequisite skill, and it is measurable (notebook cell 9c).

## What exists now (this change)

- `kodra-core/datasets/tool_dataset.py` — deterministic generator of
  multi-step trajectories (task → JSON tool call → Observation in the
  runtime's exact format → next JSON → `{"final": ...}`), covering
  `list_directory`, `search_files`, `search_code`, `read_file`,
  `create_file`, `edit_file`, `apply_patch`, `run_tests`, `git_status`,
  `git_diff`. `run_terminal` is never taught as a chosen action (it is
  disabled by default and never approved via the web); one family teaches
  recovering from a denied mutation, another from a planner error.
  Every assistant turn is validated with the real `Planner`, embedded
  Python is `ast.parse`-checked, examples are deduped.
- `scripts/make_tool_dataset.py` — writes `files/*.md` + `manifest.json`
  + `train.txt`/`val.txt`, same layout as the SFT dataset.
  Default 6,000 trajectories ≈ 6.1M chars (train ≈ 5.6M chars,
  ~1.6M estimated BPE tokens — clears the ≥1M-token readiness gate).
- Notebook section 9: 9a make dataset, 9b fine-tune **from the SFT
  checkpoint** (`kodra_checkpoints_sft`) into `kodra_checkpoints_tools`
  reusing the SFT tokenizer, LR 1e-4, 3 epochs; 9c eval (JSON validity +
  exact first-tool match on held-out phrasings).

## Training order (do not skip)

1. **Pretrain longer / bigger** (knowledge + logic): ~100MB permissive
   Python, more epochs, GPU. The 2-epoch CPU checkpoint is the weakest
   link; tool format on top of weak logic gives valid JSON that does the
   wrong thing.
2. **SFT** (section 8, done): instruction format.
3. **Tool tuning** (section 9): planner JSON protocol, from SFT.
4. **Scale context + model** (below), then repeat 1–3 at that size.
   Format skills transfer; weights do not resize for free.

Mixing note: pure tool data can cause catastrophic forgetting of code
ability. If val loss on code worsens, mix tool trajectories with
instruction examples (e.g. 70/30) in one manifest.

## Scaling needed for a real agent brain

| Step | Context | Params | Why |
|---|---|---|---|
| Now | 256 | 5.85M | Format learning only |
| Next | 1,024 | ~15–25M | One file + one observation in view |
| Agent-grade | 4,096+ | 100M+ | Multi-step repo tasks |

Context growth requires retraining positional embeddings (train at the
new length from a checkpoint is possible but lossy; budget a real
pretraining run). Serving cost also grows: Render free tier CPU already
struggles at 256 with KV cache; a 100M model at 4k context needs a GPU
host or a much smaller quantized model. Plan hosting before training it.

## Dataset sizes and GPU time (rough, T4)

- Tool tuning run (this dataset): 6k trajectories, ~1.6M tokens/epoch,
  3 epochs, batch 32 → minutes to ~1h on a T4; hours on CPU (the SFT run
  took an evening on CPU — prefer GPU/Kaggle).
- Useful next dataset: 50k–200k trajectories with real-repo shapes
  (longer files, real test output), ideally distilled from a strong
  model's successful runs with permission/licensing sorted out.
- Pretraining at 25M params / 100MB corpus: several T4-hours per epoch.
  At 100M+ / 4k context: days of GPU — a budget decision, not a weekend.

## Eval gates before replacing Gemini

Do not remove Gemini because a sample "looks right". Require, on
held-out tasks the generator never produced:

1. **JSON validity ≥ 90%** of assistant turns parse with `Planner`
   (cell 9c measures first-step; extend to full trajectories).
2. **Exact tool match ≥ 70%** on first-step choice, and no
   `run_terminal` / secret-path attempts ever.
3. **End-to-end**: ≥ 50% of 20 small real tasks (one-file bugs in a test
   repo) completed with tests passing, zero unsafe mutations.
4. **Regression**: SFT instruction answers and code completion not
   visibly worse than the SFT checkpoint.

## Hybrid fallback (the realistic deployment)

Hybrid mode is implemented (`KODRA_AGENT_PROVIDER=hybrid`, default
stays `gemini`): KodraGPT drives the loop;
on invalid JSON, no checkpoint, or context overflow it falls back to
Gemini for that step (if quota allows); kodra-only mode stops with a
clear error instead. `provider_mode`/`last_brain` are reported per run
and per step. Only when hybrid logs show
KodraGPT succeeding alone on real tasks for weeks should Gemini become
optional. Approval gates for mutating tools stay regardless of brain —
that is a safety property of the runtime, not of the model.
