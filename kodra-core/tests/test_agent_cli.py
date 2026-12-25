import os
import sys
import tempfile
import unittest
from unittest import mock

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent import cli
from agent.providers import ProviderError, ScriptedProvider


class TestAgentCli(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.mkdtemp()
        with open(os.path.join(self.workspace, "a.txt"), "w", encoding="utf-8") as f:
            f.write("hello\n")
        self.lines = []

    def out(self, text=""):
        self.lines.append(str(text))

    def output(self):
        return "\n".join(self.lines)

    def test_tools_lists_registry(self):
        code = cli.main(["tools"], out=self.out)
        self.assertEqual(code, 0)
        self.assertIn("read_file", self.output())
        self.assertIn("run_terminal", self.output())
        self.assertIn("mutating", self.output())

    def test_status_never_prints_key(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key-not-real"}):
            code = cli.main(["status", "--workspace", self.workspace], out=self.out)
        self.assertEqual(code, 0)
        self.assertIn("IMPLEMENTED_PLUGGABLE_PROVIDER", self.output())
        self.assertIn("GEMINI_API_KEY: set", self.output())
        self.assertNotIn("test-key-not-real", self.output())

    def test_run_with_scripted_provider_and_approval_prompt(self):
        provider = ScriptedProvider([
            '{"tool": "create_file", "args": {"relative_path": "x.py", "content": "x=1\\n"}, "rationale": "make it"}',
            '{"final": "created x.py"}',
        ])
        prompts = []
        code = cli.main(["run", "create x.py", "--workspace", self.workspace],
                        provider=provider,
                        input_fn=lambda prompt: prompts.append(prompt) or "y",
                        out=self.out)
        self.assertEqual(code, 0)
        self.assertEqual(len(prompts), 1)
        self.assertTrue(os.path.exists(os.path.join(self.workspace, "x.py")))
        self.assertIn("created x.py", self.output())

    def test_run_yes_auto_approves_but_terminal_still_prompts(self):
        # run_terminal is disabled by default, so it is denied before any
        # prompt; use a mutating non-terminal tool for --yes, and verify
        # the approval-callback unit behavior for terminal separately.
        provider = ScriptedProvider([
            '{"tool": "create_file", "args": {"relative_path": "x.py", "content": "x=1"}}',
            '{"final": "done"}',
        ])
        code = cli.main(["run", "create x.py", "--workspace", self.workspace, "--yes"],
                        provider=provider,
                        input_fn=lambda prompt: self.fail("should not prompt with --yes"),
                        out=self.out)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(self.workspace, "x.py")))

        approve = cli._make_approval_callback(auto_yes=True,
                                              input_fn=lambda prompt: "n", out=self.out)
        self.assertFalse(approve("run_terminal", {"command": "ls"}, ""))
        self.assertTrue(approve("create_file", {"relative_path": "y.py", "content": ""}, ""))

    def test_ask_is_read_only(self):
        provider = ScriptedProvider([
            '{"tool": "create_file", "args": {"relative_path": "y.py", "content": "y=1"}}',
            '{"final": "cannot in read-only mode"}',
        ])
        code = cli.main(["ask", "create y.py", "--workspace", self.workspace],
                        provider=provider, out=self.out)
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(os.path.join(self.workspace, "y.py")))

    def test_run_missing_key_exit_2(self):
        with mock.patch.object(cli, "build_provider",
                               side_effect=ProviderError("GEMINI_API_KEY is not set. ...")):
            code = cli.main(["run", "do something", "--workspace", self.workspace], out=self.out)
        self.assertEqual(code, 2)
        self.assertIn("GEMINI_API_KEY", self.output())


if __name__ == "__main__":
    unittest.main()
