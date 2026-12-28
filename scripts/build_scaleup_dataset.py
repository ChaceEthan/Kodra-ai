#!/usr/bin/env python3
"""Build the Kodra scale-up dataset. Example (Track A 50k tool target):
python scripts/build_scaleup_dataset.py --tool-count 50000 --output data/scaleup
"""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kodra-core"))
from datasets.scaleup_dataset import write_dataset

if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--tool-count", type=int, default=5000)
    p.add_argument("--output", default="data/scaleup"); p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    print(json.dumps(write_dataset(Path(__file__).resolve().parents[1], a.output, a.tool_count, a.seed), indent=2))
