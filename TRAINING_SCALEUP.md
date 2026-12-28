# Kodra training scale-up plan

Honest status: KodraGPT today is 5.85M params, 256-token context, hybrid with
external providers doing the real Ask/Build/GitHub Fix work. **No training run
is claimed by this plan.** All times/costs below are labeled estimates.
Notebook: `notebooks/kodra_scaleup_colab.ipynb` (Colab/Kaggle, T4 GPU).

## Track A — KodraGPT from scratch, bigger
- Target: context 256 → **1024**, ~5.85M → **~25M params** (estimate: 8 layers,
  8 heads, 512 embedding, 8192 BPE vocab), **50k tool examples**
  (`scripts/build_scaleup_dataset.py --tool-count 50000`).
- Positional embeddings do not resize for free: this is a fresh pretraining
  run (~100MB permissive corpus) → SFT → tool tuning, in that order.
- Estimate: several T4-hours per pretraining epoch; free Colab/Kaggle quotas
  mean multiple sessions. Even at 25M/1024 it will not match Gemini/Claude
  logic — it teaches format + narrow tool use, measurable by the gates below.
- Value: ownership, learning, a fallback that is truly Kodra's. Not a
  near-term replacement brain.

## Track B — recommended: fine-tune a permissive open coding model
- Base: **Qwen/Qwen2.5-Coder-1.5B-Instruct, Apache-2.0** (verified against the
  model repo LICENSE; re-verify before use. Warning: the 3B size is under the
  Qwen Research License, not Apache-2.0 — do not use 3B commercially).
  7B is also Apache-2.0 if GPU budget grows.
- Method: **QLoRA** (4-bit, LoRA r=16/alpha=32, lr 2e-4, 2–3 epochs, seq 2048)
  — estimate: fits a free T4, ~1–3 h for 5–10k examples.
- Data: `kodra-core/datasets/scaleup_dataset.py` — Kodra curated knowledge
  (58 entries), template manifests, synthetic tool trajectories, verified
  fixes only. **No customer code, no secrets** (secret scan + license
  allowlist enforced), dedupe by content hash, deterministic 90/5/5
  train/val/test split.
- Serving options (estimates): GGUF Q4 (~1GB) on a small CPU VPS = slow but
  cheap; GPU host (e.g. rented T4/L4) = fast, monthly cost; hosted inference
  API for the same open model = pay per token, no ops. Compare against paid
  Gemini/OpenRouter before committing — fine-tuning wins on control/privacy,
  not automatically on price.

## Eval gates (both tracks, `kodra-core/evaluation/scaleup_eval.py`)
Same Ask/Build/GitHub Fix cases for candidate and current hybrid baseline.
Promote only if all hold: **tool JSON validity ≥ 90%**, **exact tool match
≥ 70%**, no Ask/Build regression vs baseline. Otherwise HOLD and keep hybrid.

## Publish / rollback
Publish checkpoint/adapter to Drive/Hugging Face → set new URL/env in Render →
verify `/api/agent/status` + live Ask/Build/GitHub Fix test. Rollback: restore
previous `KODRA_CHECKPOINT_URL`/provider env, redeploy. Keep the old
checkpoint until the new one passes live tests.

## Decision gates for Isaac
1. Dataset built + manifest counts look right → approve training run.
2. Eval gates pass → approve publish to a test env.
3. Live test passes → approve replacing hybrid order. Any gate fails = stop,
   keep hybrid, no shame — that is the gate working.

## Isaac's exact steps (one at a time)
1. Open Colab → upload `notebooks/kodra_scaleup_colab.ipynb` → Runtime → T4 GPU.
2. Run Section 1 (dataset) → send Muse the manifest output.
3. Wait for Muse's go-ahead, then run Track B training cells.
4. Send Muse the eval `decision()` output before publishing anything.
