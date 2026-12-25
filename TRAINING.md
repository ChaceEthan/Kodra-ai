# Training KodraGPT — step by step

KodraGPT is a small (~5M parameter) causal GPT written from scratch. Training
it on a real code corpus teaches it Python syntax and common patterns. It will
**not** become a coding assistant at this scale — the dashboard Agent Chat
still uses Gemini as its brain. This guide gets you a real trained checkpoint
loaded on the live site.

## The easy way: Colab (GPU, free)

1. Open `notebooks/kodra_train_colab.ipynb` in Google Colab
   (colab.research.google.com → Upload, or open it from GitHub).
2. **Runtime → Change runtime type → T4 GPU.**
3. Run the cells top to bottom:
   - clone the repo,
   - download the corpus (~20 MB permissive-license Python, no account needed),
   - mount Google Drive (so checkpoints survive disconnects),
   - train (BPE tokenizer, 3 epochs, ~20–60 min on a T4),
   - generate a sample to see what it learned.
4. Publish the checkpoint (last notebook cell) and set
   `KODRA_CHECKPOINT_URL` in Render. Done — the live site loads your trained
   model at startup.

## What the pieces do

### 1. Corpus — `scripts/download_corpus.py`

```bash
python scripts/download_corpus.py --output-dir data/corpus --max-mb 20
```

Downloads Python files from the public Hugging Face dataset
`transformersbook/codeparrot` via the datasets-server rows API (stdlib only,
no auth). Only **permissive licenses** are kept (MIT, Apache-2.0, BSD, ISC,
Unlicense, CC0 — per-file license field), then the usual quality filters run:
dedupe, secret scan, minified/generated rejection, size caps. Output:
`files/*.py`, `manifest.json`, `train.txt`, `val.txt`. The manifest is the
same format the readiness gate and trainer already used.

Options: `--dataset`, `--config`, `--split`, `--licenses`, `--max-mb`,
`--stride` (row-offset stride to diversify repos), `--seed`, `--val-ratio`.

20 MB of code ≈ 5M BPE tokens — a sensible first run for a 5M model
(roughly 1 token per parameter). More data (50 MB) + more epochs = better,
slower.

Local alternative: `scripts/prepare_training_corpus.py --source <your-dir>`
for code you own.

### 2. Tokenizer — char or BPE

- `char` (default, Phase 1): one token per character, tiny vocab.
- `bpe`: byte-level BPE, `--vocab-size 4096` recommended. Each token is a
  common code fragment (`def`, `return`, `self.`), so the 256-token context
  covers ~4× more code. Training is chunk-weighted pure Python — a 20 MB
  corpus trains in minutes, no extra dependencies.

The tokenizer artifact (`kodra_tokenizer.json`) is saved beside the
checkpoint **and embedded inside the checkpoint file**, so serving always
uses exactly the tokenizer the model trained with.

### 3. Train — `training/train.py`

```bash
cd kodra-core
python -m training.train \
  --manifest ../data/corpus/manifest.json \
  --tokenizer-type bpe --vocab-size 4096 \
  --epochs 3 --batch-size 32 --learning-rate 0.0006 \
  --checkpoint_dir ../checkpoints --require-ready
```

- `--require-ready` enforces the readiness gate (≥1M tokens, clean text,
  tokenizer round-trip) before training starts.
- `--resume ../checkpoints/kodra_gpt_latest.pt` continues from a checkpoint.
- Defaults can also live in `configs/default_config.json`
  (`tokenizer.type`, `tokenizer.vocab_size`).
- Checkpoints: `kodra_gpt_latest.pt` + `kodra_gpt_best.pt` (best val loss),
  each with config, tokenizer, step count, and dataset manifest id.
  Loading always uses `weights_only=True`.

Hyperparameters for this model size: batch 32, LR 6e-4 with warmup+cosine
(already in the trainer), context 256, 2–4 epochs over ~5M tokens. Watch
val loss: it should fall well below the ~8.3 of a random BPE model
(ln 4096); ~1.5–2.5 is a realistic good result here.

### 4. Serve the checkpoint — Render

Render's disk is ephemeral, so host the checkpoint somewhere durable and let
the backend fetch it at startup:

1. Upload `kodra_gpt_latest.pt` to a Hugging Face **model** repo
   (huggingface.co → New model → upload file), or attach it to a GitHub
   Release on this repo.
2. Copy the direct download URL, e.g.
   `https://huggingface.co/<you>/kodra-gpt/resolve/main/kodra_gpt_latest.pt`
3. Render → Kodra-ai → Environment → add:
   - `KODRA_CHECKPOINT_URL` = that URL
   - `KODRA_TOKENIZER_URL` = tokenizer JSON URL (optional; embedded already)
4. Save → deploy → check `/api/backend-health`:
   `trained_checkpoint_loaded: true`.

If the download fails, the backend still starts (random weights) and reports
`trained_checkpoint_loaded: false` — it never pretends.

Local serving works the same way: put the checkpoint in
`kodra-core/checkpoints/` (or set `KODRA_CHECKPOINT_DIR`), optionally
`KODRA_TOKENIZER_TYPE=bpe` / `KODRA_TOKENIZER_PATH=...`.

## Instruction tuning (SFT) — after pretraining

Pretraining teaches KodraGPT to *continue* code. Instruction tuning
fine-tunes that checkpoint on instruction/response examples so it learns
the shape of *answering a request*:

```bash
python scripts/make_instruction_dataset.py --output-dir data/instructions
cd kodra-core
python -m training.train \
  --manifest ../data/instructions/manifest.json \
  --tokenizer-type bpe --vocab-size 4096 \
  --tokenizer ../checkpoints/kodra_tokenizer.json \
  --resume ../checkpoints/kodra_gpt_best.pt \
  --epochs 3 --batch-size 32 --learning-rate 0.0002 \
  --checkpoint_dir ../checkpoints_sft --require-ready
```

- `scripts/make_instruction_dataset.py` generates deterministic,
  template-based Python tasks (fibonacci/factorial/primes, strings, lists,
  dicts, files, classes, error handling, short explanations) in a fixed
  `### Instruction:` / `### Response:` format ending with `<|endoftext|>`.
  Default 12,000 examples (~4.6M train chars) clears the readiness gate's
  >=1M-token floor; output layout (`files/`, `manifest.json`, `train.txt`,
  `val.txt`) matches the corpus downloader. Every response's code is
  verified to compile before it is kept. No licensing issues: the data is
  synthetic and original.
- `--tokenizer` must point at the **pretraining** tokenizer: a fresh BPE
  tokenizer would not match the checkpoint's embeddings.
- Lower LR (2e-4 vs 6e-4) and a separate `--checkpoint_dir` keep the
  pretrained checkpoint untouched; compare samples before publishing the
  SFT checkpoint via `KODRA_CHECKPOINT_URL`.
- Colab: notebook cells 8a-8c do exactly this from the Drive checkpoint.

Honest limits: template SFT on a ~5M model teaches answer format and
reinforces common patterns (e.g. a plausible `fibonacci`), and can
overfit to the templates. It does not make KodraGPT a reliable coding
assistant or able to drive the agent loop; that still needs a much bigger
model and real instruction data. Agent Chat keeps using Gemini.

## Honest limits

- ~5M parameters, 256-token context, ~5M training tokens: expect
  plausible-looking Python fragments, not correct programs.
- Corpus is Python-only by default and license-filtered, not curated;
  quality varies.
- Instruction tuning is now available (above), but KodraGPT driving the
  agent loop itself still needs a much bigger model to be useful.
