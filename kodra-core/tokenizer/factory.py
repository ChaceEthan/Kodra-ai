"""Tokenizer factory: one place that knows char vs BPE.

Torch-free on purpose so training scripts, the backend, and tests can all
use it. A tokenizer artifact is plain JSON (see each tokenizer's save/load),
so it can be embedded inside a checkpoint dict and reloaded anywhere.
"""
import json
import os
from typing import Any, Dict, Union

from .bpe_tokenizer import ByteLevelBPETokenizer
from .char_tokenizer import CharTokenizer

Tokenizer = Union[CharTokenizer, ByteLevelBPETokenizer]
TOKENIZER_TYPES = ("char", "bpe")
DEFAULT_BPE_VOCAB_SIZE = 4096


def build_tokenizer(tokenizer_type: str = "char", vocab_size: int = DEFAULT_BPE_VOCAB_SIZE) -> Tokenizer:
    kind = (tokenizer_type or "char").strip().lower()
    if kind == "char":
        return CharTokenizer()
    if kind == "bpe":
        return ByteLevelBPETokenizer(vocab_size=vocab_size)
    raise ValueError(f"Unknown tokenizer type {tokenizer_type!r}; expected one of {TOKENIZER_TYPES}")


def tokenizer_to_dict(tokenizer: Tokenizer) -> Dict[str, Any]:
    """Serialize a trained tokenizer to a JSON-safe dict (checkpoint-safe:
    only str/int/list/dict, so torch.load(weights_only=True) accepts it)."""
    if isinstance(tokenizer, ByteLevelBPETokenizer):
        return {
            "tokenizer_type": "bpe",
            "tokenizer_version": tokenizer.tokenizer_version,
            "vocab_size": tokenizer.vocab_size,
            "target_vocab_size": tokenizer.target_vocab_size,
            "special_tokens": list(tokenizer.special_tokens),
            "merges": [[a, b, n] for (a, b), n in sorted(tokenizer.merges.items(), key=lambda kv: kv[1])],
            "itos": {str(k): list(v) for k, v in tokenizer.itos.items()},
        }
    return {
        "tokenizer_type": "char",
        "tokenizer_version": tokenizer.tokenizer_version,
        "vocab_size": tokenizer.vocab_size,
        "stoi": dict(tokenizer.stoi),
        "itos": {str(k): v for k, v in tokenizer.itos.items()},
    }


def tokenizer_from_dict(data: Dict[str, Any]) -> Tokenizer:
    kind = data.get("tokenizer_type", "char")
    tok = build_tokenizer(kind)
    if kind == "bpe":
        tok.special_tokens = list(data["special_tokens"])
        tok.target_vocab_size = data.get("target_vocab_size", data["vocab_size"])
        tok.vocab_size = data["vocab_size"]
        tok.merges = {(int(a), int(b)): int(n) for a, b, n in data["merges"]}
        tok.itos = {int(k): bytes(v) for k, v in data["itos"].items()}
    else:
        tok.stoi = {str(k): int(v) for k, v in data["stoi"].items()}
        tok.itos = {int(k): v for k, v in data["itos"].items()}
        tok.vocab_size = len(tok.stoi)
    return tok


def load_tokenizer(path: str) -> Tokenizer:
    """Load a tokenizer JSON artifact, sniffing its type from the file."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return tokenizer_from_dict(data)


def save_tokenizer(tokenizer: Tokenizer, path: str) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(tokenizer_to_dict(tokenizer), f, indent=2)
