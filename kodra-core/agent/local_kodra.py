"""Wiring for the local KodraGPT provider (torch imported lazily).

Two paths, one model in memory:
  - Server: server/backend.py registers a provider wrapping its already
    loaded model/tokenizer/generator via register_shared_local_provider(),
    so the agent never loads a second copy.
  - CLI / GitHub Fix: get_local_provider() lazy-loads the checkpoint
    from disk once (singleton + lock). Path: KODRA_CHECKPOINT_PATH, else
    $KODRA_CHECKPOINT_DIR/kodra_gpt_latest.pt, else
    kodra-core/checkpoints/kodra_gpt_latest.pt.

Importing this module must stay torch-free so tests and the dashboard
API logic can use it without torch installed.
"""
import os
import threading
from typing import Callable, Optional, Union

from agent.providers import KodraLocalError, KodraLocalProvider

_lock = threading.Lock()
_shared: Optional[KodraLocalProvider] = None
_disk_provider: Optional[KodraLocalProvider] = None
_disk_key: Optional[tuple] = None

_CORE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def register_shared_local_provider(provider: KodraLocalProvider) -> None:
    """Backend hook: reuse the server's loaded model (no second copy)."""
    global _shared
    with _lock:
        _shared = provider


def shared_local_provider() -> Optional[KodraLocalProvider]:
    with _lock:
        return _shared


def checkpoint_path() -> str:
    explicit = os.environ.get("KODRA_CHECKPOINT_PATH", "").strip()
    if explicit:
        return explicit
    directory = os.environ.get("KODRA_CHECKPOINT_DIR", "").strip() or os.path.join(
        _CORE_DIR, "checkpoints")
    return os.path.join(directory, "kodra_gpt_latest.pt")


def make_local_provider(generate_fn: Callable[..., str],
                        tokenizer=None,
                        context_length: int = 256,
                        trained_checkpoint_loaded: Union[bool, Callable[[], bool]] = False,
                        ) -> KodraLocalProvider:
    """Build a provider around an existing generator/tokenizer pair."""
    count = (lambda text: len(tokenizer.encode(text))) if tokenizer is not None else None
    return KodraLocalProvider(
        generate_fn, count_tokens=count, context_length=context_length,
        trained_checkpoint_loaded=trained_checkpoint_loaded)


def _load_from_disk(path: str) -> KodraLocalProvider:
    if not os.path.isfile(path):
        raise KodraLocalError(
            f"No KodraGPT checkpoint at {path}. Train one (notebook "
            "section 9, TOOL_TRAINING.md), set KODRA_CHECKPOINT_PATH, or "
            "use KODRA_AGENT_PROVIDER=hybrid/gemini.")
    try:
        import torch
        from configs.config import ModelConfig
        from inference.generator import CodeGenerator
        from model.gpt_model import KodraGPT
        from tokenizer.factory import load_tokenizer, tokenizer_from_dict
    except ImportError as e:
        raise KodraLocalError(
            f"Local KodraGPT provider needs torch: {e}") from None

    try:
        ckpt = torch.load(path, map_location="cpu", weights_only=True)
    except Exception as e:
        raise KodraLocalError(
            f"Could not load KodraGPT checkpoint {path}: "
            f"{e.__class__.__name__}: {e}") from None

    config = ModelConfig()
    for field_name in ("vocab_size", "context_length", "embedding_dim",
                       "transformer_layers", "attention_heads", "dropout"):
        value = (ckpt.get("config") or {}).get(field_name)
        if value is not None:
            setattr(config, field_name, value)

    tokenizer = None
    if ckpt.get("tokenizer"):
        try:
            tokenizer = tokenizer_from_dict(ckpt["tokenizer"])
        except Exception:
            tokenizer = None
    if tokenizer is None:
        tokenizer_file = os.environ.get("KODRA_TOKENIZER_PATH", "").strip() or os.path.join(
            os.path.dirname(path), "kodra_tokenizer.json")
        if os.path.isfile(tokenizer_file):
            tokenizer = load_tokenizer(tokenizer_file)
    if tokenizer is None:
        raise KodraLocalError(
            "Checkpoint has no embedded tokenizer and no "
            "kodra_tokenizer.json next to it; the local provider needs "
            "the exact tokenizer the checkpoint trained with.")
    config.vocab_size = tokenizer.vocab_size

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = KodraGPT(config)
    try:
        model.load_state_dict(ckpt["model_state_dict"])
    except Exception as e:
        raise KodraLocalError(
            f"Checkpoint weights do not match its config: {e}") from None
    model.to(device)
    model.eval()
    generator = CodeGenerator(model, tokenizer, device)
    generate_lock = threading.Lock()

    def generate(prompt: str, max_new_tokens: int, temperature: float) -> str:
        # Greedy-ish: top_k=1 makes sampling deterministic regardless of
        # the (low) temperature; one generation at a time on small CPUs.
        with generate_lock:
            full = generator.generate(
                prompt, max_new_tokens=max_new_tokens,
                temperature=max(temperature, 0.01), top_k=1)
        decoded_prompt = tokenizer.decode(tokenizer.encode(prompt))
        return full[len(decoded_prompt):] if full.startswith(decoded_prompt) else full

    return make_local_provider(
        generate, tokenizer=tokenizer,
        context_length=config.context_length,
        trained_checkpoint_loaded=True)


def get_local_provider() -> KodraLocalProvider:
    """Shared backend provider if registered, else disk singleton."""
    shared = shared_local_provider()
    if shared is not None:
        return shared
    global _disk_provider, _disk_key
    path = checkpoint_path()
    try:
        stat = os.stat(path)
        key = (path, stat.st_mtime, stat.st_size)
    except OSError:
        key = (path, None, None)
    with _lock:
        if _disk_provider is not None and _disk_key == key:
            return _disk_provider
        provider = _load_from_disk(path)  # raises KodraLocalError
        _disk_provider = provider
        _disk_key = key
        return provider


def reset_local_provider_for_tests() -> None:
    global _shared, _disk_provider, _disk_key
    with _lock:
        _shared = None
        _disk_provider = None
        _disk_key = None
