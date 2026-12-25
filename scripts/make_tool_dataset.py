"""Generate the synthetic tool-calling trajectory dataset for KodraGPT.

Usage (Colab or local, stdlib only, deterministic):
    python scripts/make_tool_dataset.py --output-dir data/tools

Writes <output-dir>/files/*.md, manifest.json, train.txt, val.txt in the
same layout as scripts/make_instruction_dataset.py, so training.train can
consume it directly. Default 6,000 multi-step trajectories (~6M chars)
clears the readiness gate's >=1M BPE-token floor. See TOOL_TRAINING.md
for the honest plan and limits (256-token context is the big one).
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "kodra-core")
if CORE not in sys.path:
    sys.path.insert(0, CORE)

from datasets.tool_dataset import DEFAULT_COUNT, write_tool_dataset


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--count", type=int, default=DEFAULT_COUNT,
                   help="Number of trajectories (default %(default)s).")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--val-ratio", type=float, default=0.05)
    args = p.parse_args()

    summary = write_tool_dataset(
        output_dir=args.output_dir, count=args.count,
        seed=args.seed, val_ratio=args.val_ratio,
    )
    print(json.dumps(summary, indent=2))
    print(f"Manifest: {summary['manifest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
