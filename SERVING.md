# Serving the fine-tuned Kodra model (Track B adapter)

Status: **v3 PROMOTE candidate (B4 JSON 1.0, tool 1.0, Ask/Build 0.5 on 2026-12-28) — serving integration in code, default OFF, nothing live until a host is chosen and env set.** The LoRA adapter trained on
2026-12-28 (Qwen2.5-Coder-1.5B-Instruct base, 8,000 examples, 500 steps)
lives in Google Drive `MyDrive/kodra_qwen_lora_v3/final`. A v4 retrain (expanded Ask/Build dataset, adapter `MyDrive/kodra_qwen_lora_v4/final`) is prepared in the notebook but NOT trained yet; it must beat v3 on the expanded 16-case B4 before replacing it. It must pass the
full eval gates in the notebook (Track B step 4: JSON validity >= 90%,
tool match >= 70%, no Ask/Build regression vs the current hybrid) before
any user traffic touches it. No eval score exists until that cell runs.

## Hard constraint: current hosting cannot serve it

Kodra runs on Render's free plan (512 MB RAM, sleeps when idle). A 1.5B
model needs roughly 1 GB even at 4-bit quantization and ~3 GB in fp16,
plus runtime overhead. **It cannot run inside the current Render
service.** Serving means a separate inference process/host that Kodra
calls over HTTPS, or a bigger host for everything.

## Options (costs are estimates, verify before buying)

### 1. Merged model -> GGUF on a small CPU VPS (cheapest self-host)
- Merge adapter into base, convert to GGUF Q4_K_M (~1 GB), serve with
  llama.cpp `llama-server` (OpenAI-compatible endpoint) behind HTTPS.
- Estimate: a 4 GB RAM / 2 vCPU VPS is roughly **$10–25/month**
  (estimate). Expect slow generation (single-digit to low tens of
  tokens/sec, estimate) — acceptable for GitHub Fix tool steps, painful
  for long Build generations. One request at a time per instance.

### 2. GPU host (fastest self-host)
- Serve merged fp16 model with vLLM or TGI on a small GPU (e.g. T4/L4
  class). Estimate: **$0.30–1.00/hour** while running (estimate);
  always-on is therefore roughly $220–730/month (estimate). Only sane
  with real paying traffic or scale-to-zero with cold starts.

### 3. Hosted inference API (no servers to run)
- Upload merged model/adapter to a hosted inference provider that
  supports custom LoRA/fine-tuned models, pay per token/request.
  Estimate: cents per thousand requests at this model size (estimate),
  but provider support for custom adapters varies — verify the exact
  provider accepts a Qwen2.5-Coder-1.5B + LoRA upload before relying
  on it, and check data-retention terms.

Recommendation order: eval gates first; then option 1 for a cheap
always-on GitHub Fix brain, keeping Gemini/OpenRouter for Ask/Build
long generations; revisit option 3 if traffic grows.

## Integration into Kodra (when gates pass)

- Add the served model as one more provider in the existing hybrid
  chain, behind an environment flag that **defaults off**, e.g.
  `KODRA_V3_ENABLED=true`, `KODRA_V3_ENDPOINT=https://host/v1/chat/completions`, `KODRA_V3_API_KEY` (optional for self-host), `KODRA_V3_MODEL=kodra-v3`. Keys live only in
  host environment settings, never in the repo or chat.
- Order: local model first for GitHub Fix tool steps only; on timeout,
  error, or invalid tool JSON, fall through to the existing
  Gemini -> OpenRouter chain exactly as today. Ask/Build stay on the
  current external-first path until separate evals say otherwise.
- User-facing errors stay friendly and never name providers/models.
- Log which brain answered (operator logs only) so promotion quality is
  measurable against the hybrid baseline.

## Rollback

Set `KODRA_V3_ENABLED=false` (or unset it) and redeploy/restart:
Kodra returns to today's hybrid behaviour with no code change. Keep the
previous adapter folders in Drive (`kodra_qwen_lora`, `kodra_qwen_lora_v2`;
new runs get a fresh folder like `kodra_qwen_lora_v4`, never overwritten in place) so a bad
adapter can be swapped back.

## License

Base model Qwen2.5-Coder-1.5B-Instruct is Apache-2.0 (verified against
the model LICENSE in TRAINING_SCALEUP.md); keep attribution/NOTICE when
redistributing merged weights. Warning from the scale-up plan still
applies: Qwen2.5-Coder-3B is Qwen Research License, **not** Apache-2.0 —
do not use it commercially.

## Isaac steps (exact)
1. Colab B5: merge the promoted adapter -> Drive merged folder (`kodra_v4_merged` for v4) (optional HF push with getpass token).
2. Choose host: CPU VPS GGUF llama-server (est. $10-25/mo), GPU vLLM (est. $0.30-1.00/hr), or hosted inference (est. cents/1k req, verify custom model support). Costs are estimates.
3. Serve OpenAI-compatible `/v1/chat/completions` over HTTPS with an API key.
4. Render env: KODRA_V3_ENABLED=true, KODRA_V3_ENDPOINT, KODRA_V3_API_KEY, KODRA_V3_MODEL=kodra-v3. Never paste key in chat/repo.
5. Verify GET /api/agent/status shows kodra_v3 enabled+endpoint_configured (booleans only), then GitHub Fix test; Ask/Build stay external-first. Rollback: KODRA_V3_ENABLED=false.
