import ast
import json
import os
import shutil
import sys
import tempfile
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from datasets.corpus_pipeline import DatasetManifest, build_training_text
from datasets.instruction_dataset import (
    DEFAULT_COUNT,
    END_MARKER,
    generate_examples,
    write_instruction_dataset,
)


class TestInstructionDataset(unittest.TestCase):
    def test_deterministic_for_seed(self):
        a = [ex.render() for ex in generate_examples(count=200, seed=7)]
        b = [ex.render() for ex in generate_examples(count=200, seed=7)]
        self.assertEqual(a, b)

    def test_different_seed_differs(self):
        a = [ex.render() for ex in generate_examples(count=200, seed=7)]
        b = [ex.render() for ex in generate_examples(count=200, seed=8)]
        self.assertNotEqual(a, b)

    def test_at_least_2000_unique_formatted_examples(self):
        examples = generate_examples(count=2500, seed=42)
        rendered = [ex.render() for ex in examples]
        self.assertEqual(len(set(rendered)), 2500)
        for text in rendered:
            self.assertTrue(text.startswith("### Instruction:\n"))
            self.assertIn("\n\n### Response:\n", text)
            self.assertTrue(text.rstrip().endswith(END_MARKER))

    def test_response_code_compiles(self):
        for ex in generate_examples(count=500, seed=3):
            if "```python" not in ex.response:
                continue
            code = ex.response.split("```python", 1)[1].split("```", 1)[0]
            ast.parse(code)  # raises SyntaxError on bad template output

    def test_category_coverage(self):
        categories = {ex.category for ex in generate_examples(count=2000, seed=42)}
        for expected in ("math", "strings", "lists", "dicts", "files",
                         "classes", "errors", "algorithms", "explain"):
            self.assertIn(expected, categories)

    def test_default_count_clears_readiness_scale(self):
        # Readiness gate needs >=1M BPE tokens; ~4M train chars at roughly
        # 3+ chars/token clears it. Guard the default against shrinking.
        self.assertGreaterEqual(DEFAULT_COUNT, 10000)

    def test_write_dataset_manifest_compatible(self):
        tmp = tempfile.mkdtemp()
        try:
            summary = write_instruction_dataset(tmp, count=1000, seed=42)
            self.assertEqual(summary["examples"], 1000)
            self.assertGreater(summary["train_chars"], 0)
            self.assertGreater(summary["val_chars"], 0)
            with open(summary["manifest"], encoding="utf-8") as f:
                manifest = DatasetManifest(**json.load(f))
            train_text = build_training_text(manifest, split="train")
            val_text = build_training_text(manifest, split="val")
            self.assertIn("### Instruction:", train_text)
            self.assertIn("### Response:", val_text)
            self.assertTrue(os.path.exists(os.path.join(tmp, "train.txt")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "val.txt")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
