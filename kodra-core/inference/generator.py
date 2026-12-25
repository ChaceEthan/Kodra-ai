import torch
import torch.nn.functional as F
from model.gpt_model import KodraGPT
from tokenizer.char_tokenizer import CharTokenizer

class CodeGenerator:
    """
    Autoregressive inference and code completion generator for Kodra AI.
    Supports temperature sampling and top-k filtering.
    """
    def __init__(self, model: KodraGPT, tokenizer: CharTokenizer, device: torch.device):
        self.model = model
        self.tokenizer = tokenizer
        self.device = device
        self.model.to(device)

    @torch.inference_mode()
    def generate(
        self,
        prompt: str,
        max_new_tokens: int = 64,
        temperature: float = 0.7,
        top_k: int = 40,
    ) -> str:
        """Autoregressively extends `prompt` and returns prompt + generated
        continuation as one decoded string (never the continuation alone).
        This is a fixed, documented contract: `generate(p, ...)` always
        starts with `p` (after a tokenizer encode/decode round-trip), so
        callers - including the evaluator - see exactly what the model
        produced with no hidden post-processing or prompt-stripping. A
        caller that wants only the new text must slice it off explicitly,
        e.g. `generate(p)[len(p):]`, rather than relying on this method to
        do it implicitly.

        Uses a KV cache (prefill the prompt once, then one token per step)
        whenever prompt + max_new_tokens fits the context window. Without
        it every step recomputes the whole sequence: on a ~0.1-CPU host
        (Render free) 64 tokens took >120s and timed out at the gateway.
        Longer requests fall back to the legacy sliding-window recompute.
        """
        self.model.eval()
        tokens = self.tokenizer.encode(prompt)
        if not tokens:
            tokens = [0]
        context = self.model.config.context_length
        idx = torch.tensor([tokens], dtype=torch.long, device=self.device)

        def sample(logits):
            logits = logits[:, -1, :] / max(1e-5, temperature)
            if top_k is not None and top_k > 0:
                v, _ = torch.topk(logits, min(top_k, logits.size(-1)))
                logits[logits < v[:, [-1]]] = -float("Inf")
            probs = F.softmax(logits, dim=-1)
            return torch.multinomial(probs, num_samples=1)

        if len(tokens) + max_new_tokens <= context:
            # Prefill: one forward over the prompt, caching K/V per layer.
            logits, _, caches = self.model(idx, use_cache=True)
            pos = len(tokens)
            for step in range(max_new_tokens):
                idx_next = sample(logits)
                idx = torch.cat((idx, idx_next), dim=1)
                if step == max_new_tokens - 1:
                    break
                logits, _, caches = self.model(
                    idx_next, kv_caches=caches, use_cache=True, start_pos=pos
                )
                pos += 1
        else:
            for _ in range(max_new_tokens):
                idx_cond = idx[:, -context:]
                logits, _ = self.model(idx_cond)
                idx = torch.cat((idx, sample(logits)), dim=1)

        return self.tokenizer.decode(idx[0].tolist())
