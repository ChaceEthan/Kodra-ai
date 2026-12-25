"""Fetch a trained checkpoint/tokenizer from a URL at startup (torch-free).

Render's disk is ephemeral, so the durable copy of a checkpoint lives
outside (Hugging Face model repo file, GitHub Release asset, ...). Set
KODRA_CHECKPOINT_URL to its direct HTTPS download URL and the backend
downloads it once into the checkpoint dir. Failures are non-fatal: the
backend still starts with a randomly-initialized model and reports
trained_checkpoint_loaded=false honestly.
"""
import os
import urllib.parse
import urllib.request
from typing import Callable, Optional

MAX_CHECKPOINT_BYTES = 500_000_000  # Kodra Tiny ckpt is ~25MB; cap abuse


def is_valid_checkpoint_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url or "")
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(parsed.netloc)


def ensure_file_from_url(
    url: str,
    dest_path: str,
    opener: Optional[Callable] = None,
    timeout: float = 120.0,
    max_bytes: int = MAX_CHECKPOINT_BYTES,
) -> bool:
    """Download url -> dest_path atomically if dest doesn't already exist.
    Returns True if dest exists afterwards. Never raises."""
    if os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0:
        return True
    if not is_valid_checkpoint_url(url):
        return False
    tmp_path = dest_path + ".download"
    try:
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "kodra-ai checkpoint fetch"})
        open_fn = opener or urllib.request.urlopen
        total = 0
        with open_fn(request, timeout=timeout) as response, open(tmp_path, "wb") as out:
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"download exceeds {max_bytes} bytes")
                out.write(chunk)
        if total == 0:
            raise ValueError("downloaded file is empty")
        os.replace(tmp_path, dest_path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False
