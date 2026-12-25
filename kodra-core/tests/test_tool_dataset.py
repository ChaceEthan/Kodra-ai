"""Torch-free tests for datasets/tool_dataset.py."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent.planner import Planner
from agent.tool_registry import TOOL_REGISTRY
from datasets.tool_dataset import (
    TAUGHT_TOOLS, TOOL_NAMES, generate_examples, write_tool_dataset,
)


class TestToolDataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.examples = generate_examples(count=400, seed=7)

    def test_tool_names_in_sync_with_registry(self):
        self.assertEqual(TOOL_NAMES, frozenset(TOOL_REGISTRY.keys()))

    def test_every_assistant_turn_parses_with_real_planner(self):
        planner = Planner()
        for ex in self.examples:
            for role, text in ex.turns:
                if role != "assistant":
                    continue
                step = planner.parse(text)  # raises on invalid JSON/tool
                if step.tool_request is not None:
                    self.assertIn(step.tool_request.tool_name, TAUGHT_TOOLS)
                    self.assertIsInstance(step.tool_request.arguments, dict)

    def test_trajectories_end_with_final_and_never_teach_terminal(self):
        for ex in self.examples:
            self.assertEqual(ex.tool_sequence[-1], "final")
            self.assertNotIn("run_terminal", ex.tool_sequence)
            self.assertGreaterEqual(len(ex.tool_sequence), 2)

    def test_categories_and_tools_covered(self):
        categories = {ex.category for ex in self.examples}
        self.assertTrue({"fix_bug", "failing_test", "read_only",
                         "create_file", "denied"} <= categories)
        used = set()
        for ex in self.examples:
            used.update(ex.tool_sequence)
        self.assertTrue({"list_directory", "search_files", "search_code",
                         "read_file", "create_file", "edit_file",
                         "apply_patch", "run_tests", "git_status",
                         "git_diff"} <= used)

    def test_deterministic_and_unique(self):
        again = generate_examples(count=400, seed=7)
        self.assertEqual([e.render() for e in self.examples],
                         [e.render() for e in again])
        rendered = [e.render() for e in self.examples]
        self.assertEqual(len(set(rendered)), len(rendered))

    def test_render_format(self):
        text = self.examples[0].render()
        self.assertTrue(text.startswith("### Task:\n"))
        self.assertIn("### Assistant:\n{", text)
        self.assertTrue(text.rstrip().endswith("<|endoftext|>"))

    def test_write_dataset_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = write_tool_dataset(tmp, count=1000, seed=42)
            self.assertEqual(summary["examples"], 1000)
            for name in ("manifest.json", "train.txt", "val.txt"):
                self.assertTrue(os.path.exists(os.path.join(tmp, name)))
            self.assertTrue(os.listdir(os.path.join(tmp, "files")))
            with open(summary["manifest"], encoding="utf-8") as f:
                manifest = json.load(f)
            self.assertEqual(manifest["source"],
                             "kodra-synthetic-tool-trajectories")
            self.assertGreater(summary["train_chars"], 0)
            self.assertGreater(summary["val_chars"], 0)


if __name__ == "__main__":
    unittest.main()
