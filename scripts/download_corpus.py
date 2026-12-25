"""Download a permissive-license code corpus subset for KodraGPT training.

Usage (Colab or local, no auth, stdlib only):
    python scripts/download_corpus.py --output-dir data/corpus --max-mb 20

Writes <output-dir>/files/*.py, manifest.json, train.txt, val.txt.
Default source: transformersbook/codeparrot via the HF datasets-server
rows API, filtered to permissive licenses only. See TRAINING.md.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "kodra-core")
if CORE not in sys.path:
    sys.path.insert(0, CORE)

from datasets.download_corpus import DEFAULT_DATASET, PERMISSIVE_LICENSES, download_corpus


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--dataset", default=DEFAULT_DATASET)
    p.add_argument("--config", default="default")
    p.add_argument("--split", default="train")
    p.add_argument("--max-mb", type=float, default=20.0, help="Cap on kept clean code (MB). 20MB ~= 5M BPE tokens.")
    p.add_argument("--licenses", default=",".join(sorted(PERMISSIVE_LICENSES)),
                   help="Comma-separated license allowlist (per-file license field).")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--val-ratio", type=float, default=0.05)
    p.add_argument("--stride", type=int, default=50, help="Row-offset stride between pages (diversifies repos).")
    args = p.parse_args()

    summary = download_corpus(
        output_dir=args.output_dir, dataset=args.dataset, config=args.config,
        split=args.split, max_mb=args.max_mb,
        allowed_licenses={l.strip() for l in args.licenses.split(",") if l.strip()},
        seed=args.seed, val_ratio=args.val_ratio, stride=args.stride,
        progress=lambda s: print(f"scanned={s.scanned} kept={s.kept} kept_mb={s.kept_bytes/1e6:.1f}", flush=True),
    )
    print(json.dumps(summary, indent=2))
    print(f"Manifest: {summary['manifest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
