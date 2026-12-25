"""Download a small, permissively-licensed code corpus subset (torch-free).

Source: Hugging Face datasets-server `/rows` API (stdlib urllib only, no
`datasets` dependency, no auth for public datasets). Default dataset is
`transformersbook/codeparrot` (Python files from GitHub via BigQuery;
fields: repo_name, path, copies, size, content, license). We keep ONLY
permissive licenses (MIT/Apache/BSD/ISC/Unlicense/CC0 by default), run the
same quality/secret filters as the local corpus pipeline, dedupe by
SHA-256, cap total size, and write plain .py files + a manifest that is
compatible with datasets/corpus_pipeline.build_training_text and the
training readiness gate.

Honest limits: rows are served in dataset order, so we stride through
offsets to diversify repos; this is a small research corpus, not a
curated dataset. License is taken from the dataset's per-file field.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Set

from datasets.corpus_pipeline import (
    DEFAULT_QUALITY_FILTERS,
    build_manifest,
    build_training_text,
    contains_secret,
    write_manifest,
)

ROWS_API = "https://datasets-server.huggingface.co/rows"
DEFAULT_DATASET = "transformersbook/codeparrot"
PERMISSIVE_LICENSES = frozenset({
    "mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause",
    "isc", "unlicense", "cc0-1.0",
})
CODE_FIELDS = ("content", "code", "text")


@dataclass
class DownloadStats:
    scanned: int = 0
    kept: int = 0
    kept_bytes: int = 0
    rejected_license: int = 0
    rejected_quality: int = 0
    rejected_secret: int = 0
    duplicates: int = 0
    license_counts: Dict[str, int] = field(default_factory=dict)


def build_rows_url(dataset: str, config: str, split: str, offset: int, length: int) -> str:
    query = urllib.parse.urlencode({
        "dataset": dataset, "config": config, "split": split,
        "offset": offset, "length": min(length, 100),
    })
    return f"{ROWS_API}?{query}"


def fetch_rows_page(url: str, opener: Optional[Callable] = None, timeout: float = 60.0,
                    retries: int = 6, sleep_fn: Callable[[float], None] = time.sleep) -> List[Dict]:
    """GET one /rows page; returns the list of row dicts. `opener` is
    injectable for tests. Retries HTTP 429/5xx with backoff (anonymous
    datasets-server calls are rate-limited, especially from Colab)."""
    open_fn = opener or urllib.request.urlopen
    headers = {"User-Agent": "kodra-ai corpus downloader"}
    token = os.environ.get("HF_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    delay = 5.0
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, headers=headers)
        try:
            with open_fn(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return [entry.get("row", {}) for entry in payload.get("rows", [])]
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == retries:
                raise
            retry_after = e.headers.get("Retry-After") if e.headers else None
            wait = float(retry_after) if retry_after and str(retry_after).isdigit() else delay
            print(f"HF rate limit (HTTP {e.code}); waiting {wait:.0f}s then retrying...")
            sleep_fn(min(wait, 120.0))
            delay = min(delay * 2, 120.0)
    raise RuntimeError("unreachable")


def extract_code(row: Dict) -> Optional[str]:
    for name in CODE_FIELDS:
        value = row.get(name)
        if isinstance(value, str) and value.strip():
            return value
    return None


def accept_record(
    row: Dict,
    allowed_licenses: Set[str],
    seen_hashes: Set[str],
    min_chars: int = 200,
    max_chars: int = 100_000,
) -> Optional[str]:
    """Return the code text if this row passes license/quality/secret/
    dedupe checks, else None. Mutates seen_hashes for accepted rows."""
    license_name = str(row.get("license", "")).strip().lower()
    if license_name not in allowed_licenses:
        return None
    code = extract_code(row)
    if code is None or not (min_chars <= len(code) <= max_chars):
        return None
    if contains_secret(code):
        return None
    if any(not f(code) for f in DEFAULT_QUALITY_FILTERS):
        return None
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
    if digest in seen_hashes:
        return None
    seen_hashes.add(digest)
    return code


def download_corpus(
    output_dir: str,
    dataset: str = DEFAULT_DATASET,
    config: str = "default",
    split: str = "train",
    max_mb: float = 20.0,
    allowed_licenses: Optional[Set[str]] = None,
    seed: int = 42,
    val_ratio: float = 0.05,
    stride: int = 50,
    max_scanned: int = 200_000,
    opener: Optional[Callable] = None,
    progress: Optional[Callable[[DownloadStats], None]] = None,
) -> Dict:
    """Download until ~max_mb of clean code is kept, then write files,
    manifest.json, train.txt and val.txt under output_dir. Returns a
    summary dict. Raises RuntimeError if nothing usable was downloaded."""
    allowed = {l.lower() for l in (allowed_licenses or PERMISSIVE_LICENSES)}
    max_bytes = int(max_mb * 1_000_000)
    files_dir = os.path.join(output_dir, "files")
    os.makedirs(files_dir, exist_ok=True)

    stats = DownloadStats()
    seen: Set[str] = set()
    offset = 0
    page = 100
    while stats.kept_bytes < max_bytes and stats.scanned < max_scanned:
        url = build_rows_url(dataset, config, split, offset, page)
        rows = fetch_rows_page(url, opener=opener)
        if not rows:
            break
        for row in rows:
            stats.scanned += 1
            license_name = str(row.get("license", "")).strip().lower()
            code = accept_record(row, allowed, seen)
            if code is None:
                if license_name not in allowed:
                    stats.rejected_license += 1
                else:
                    stats.rejected_quality += 1
                continue
            digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
            path = os.path.join(files_dir, f"{digest[:16]}.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write(code)
            stats.kept += 1
            stats.kept_bytes += len(code.encode("utf-8"))
            stats.license_counts[license_name] = stats.license_counts.get(license_name, 0) + 1
            if stats.kept_bytes >= max_bytes:
                break
        if progress:
            progress(stats)
        offset += page * max(1, stride)

    if stats.kept == 0:
        raise RuntimeError(
            f"No usable rows from {dataset} (scanned {stats.scanned}). "
            "Check dataset/config/split names and license allowlist."
        )

    manifest = build_manifest(
        files_dir, seed=seed, val_ratio=val_ratio, test_ratio=0.0,
        license="permissive:" + ",".join(sorted(stats.license_counts)),
        source=f"huggingface:{dataset}",
    )
    # Manifest root must point at files_dir for build_training_text.
    manifest_path = os.path.join(output_dir, "manifest.json")
    write_manifest(manifest, manifest_path)
    for split_name in ("train", "val"):
        text = build_training_text(manifest, split=split_name)
        with open(os.path.join(output_dir, f"{split_name}.txt"), "w", encoding="utf-8") as f:
            f.write(text)

    return {
        "dataset": dataset,
        "output_dir": output_dir,
        "manifest": manifest_path,
        "scanned": stats.scanned,
        "kept_files": manifest.num_files,
        "total_chars": manifest.total_chars,
        "approx_mb": round(manifest.total_chars / 1_000_000, 2),
        "license_counts": stats.license_counts,
        "split_counts": manifest.split_counts,
        "rejected_license": stats.rejected_license,
        "rejected_quality_or_secret_or_dup": stats.rejected_quality,
    }
