import json
import os
import sys
import unittest
from unittest import mock

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.local_kodra import (
    get_local_provider,
    register_shared_local_provider,
    reset_local_provider_for_tests,
)
from agent.providers import (
    HybridProvider,
    KodraLocalError,
    KodraLocalProvider,
    ProviderError,
    ScriptedProvider,
    build_provider,
    format_tool_prompt,
    last_brain_used,
    parse_local_step,
    resolve_provider_mode,
)

TASK = [{"role": "user", "content": "Task: Fix add in calc.py\n\nWorkspace top-level entries:\ncalc.py\ntests"}]
VALID = '{"tool": "read_file", "args": {"relative_path": "calc.py"}, "rationale": "Read first."}'


def local(output=VALID, trained=True, context=256, count=None):
    calls = []

    def generate(prompt, max_new_tokens, temperature):
        calls.append((prompt, max_new_tokens, temperature))
        if isinstance(output, Exception):
            raise output
        return output

    provider = KodraLocalProvider(
        generate, count_tokens=count or (lambda t: len(t) // 4),
        context_length=context, trained_checkpoint_loaded=trained)
    provider.calls = calls
    return provider


class TestSelection(unittest.TestCase):
    def tearDown(self):
        reset_local_provider_for_tests()

    def test_default_is_gemini_and_env_selects(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_provider_mode(), "gemini")
        with mock.patch.dict(os.environ, {"KODRA_AGENT_PROVIDER": " Hybrid "}):
            self.assertEqual(resolve_provider_mode(), "hybrid")
        with mock.patch.dict(os.environ, {"KODRA_AGENT_PROVIDER": "nope"}):
            with self.assertRaises(ProviderError):
                resolve_provider_mode()

    def test_build_kodra_and_hybrid_with_injected_local(self):
        fake = local()
        self.assertIs(build_provider("kodra", local_factory=lambda: fake), fake)
        hybrid = build_provider(
            "hybrid", local_factory=lambda: fake,
            api_key="test-key-not-real")
        self.assertIsInstance(hybrid, HybridProvider)
        self.assertEqual(hybrid.provider_mode, "hybrid")
        self.assertTrue(hybrid.is_external)
        self.assertFalse(fake.is_external)

    def test_shared_provider_reused_not_reloaded(self):
        fake = local()
        register_shared_local_provider(fake)
        self.assertIs(get_local_provider(), fake)

    def test_missing_checkpoint_file_clear_error(self):
        with mock.patch.dict(os.environ, {
                "KODRA_CHECKPOINT_PATH": "/nonexistent/kodra_gpt_latest.pt"}):
            with self.assertRaises(KodraLocalError) as ctx:
                get_local_provider()
        self.assertIn("No KodraGPT checkpoint", str(ctx.exception))


class TestLocalProvider(unittest.TestCase):
    def test_prompt_matches_tool_dataset_format(self):
        messages = TASK + [
            {"role": "assistant", "content": VALID},
            {"role": "user", "content": "Observation: tool 'read_file' status=ok\ndata:\ndef add(a, b):\n    return a + b + 1\nReply with the next JSON step object."},
        ]
        prompt = format_tool_prompt(messages)
        self.assertTrue(prompt.startswith("### Task:\nFix add in calc.py"))
        self.assertIn("Workspace top-level entries:\ncalc.py", prompt)
        self.assertIn(f"### Assistant:\n{VALID}", prompt)
        self.assertIn("### Observation:\nObservation: tool 'read_file'", prompt)
        self.assertNotIn("Reply with the next JSON step", prompt)
        self.assertTrue(prompt.endswith("### Assistant:\n"))

    def test_valid_step_greedy_and_brain_recorded(self):
        provider = local(VALID + "\n<|endoftext|>\n### Observation:\njunk")
        out = provider.complete("system (ignored)", TASK)
        self.assertEqual(json.loads(out)["tool"], "read_file")
        self.assertEqual(provider.last_brain, "kodra")
        self.assertEqual(last_brain_used(), "kodra")
        _prompt, max_new, temperature = provider.calls[0]
        self.assertEqual(max_new, 96)
        self.assertLessEqual(temperature, 0.1)

    def test_invalid_outputs_rejected_strictly(self):
        for bad in ("Sure! " + VALID, "```json\n" + VALID + "\n```",
                    '{"tool": "nope", "args": {}}',
                    '{"tool": "run_terminal", "args": {"command": "ls"}}',
                    '{"tool": "read_file", "args": []}',
                    '{"final": ""}', '{"tool": "read_file", "args": {}, "x": 1}',
                    VALID + " trailing", ""):
            with self.assertRaises(KodraLocalError, msg=bad):
                parse_local_step(bad)

    def test_no_checkpoint_clear_error(self):
        provider = local(trained=False)
        with self.assertRaises(KodraLocalError) as ctx:
            provider.complete("s", TASK)
        self.assertIn("No trained KodraGPT checkpoint", str(ctx.exception))
        self.assertEqual(provider.calls, [])

    def test_context_overflow_clear_error(self):
        provider = local(context=256, count=lambda t: 10000)
        with self.assertRaises(KodraLocalError) as ctx:
            provider.complete("s", TASK)
        self.assertIn("256-token window", str(ctx.exception))

    def test_long_history_compacted_to_fit(self):
        messages = TASK + [
            {"role": "assistant", "content": VALID},
            {"role": "user", "content": "Observation: " + "x" * 5000},
        ]
        provider = local('{"final": "done"}', count=lambda t: len(t) // 4)
        out = provider.complete("s", messages)
        self.assertEqual(json.loads(out), {"final": "done"})
        self.assertLessEqual(len(provider.calls[0][0]) // 4, 256 - 96)


class TestHybrid(unittest.TestCase):
    def test_local_success_no_gemini(self):
        gemini = ScriptedProvider(['{"final": "gemini"}'])
        hybrid = HybridProvider(lambda: local(), lambda: gemini)
        out = hybrid.complete("s", TASK)
        self.assertEqual(json.loads(out)["tool"], "read_file")
        self.assertEqual(gemini.calls, [])
        self.assertEqual(hybrid.last_brain, "kodra")
        self.assertEqual(hybrid.local_success_count, 1)

    def test_invalid_local_json_falls_back(self):
        gemini = ScriptedProvider(['{"final": "gemini answer"}'])
        hybrid = HybridProvider(lambda: local("not json"), lambda: gemini)
        out = hybrid.complete("s", TASK)
        self.assertEqual(json.loads(out), {"final": "gemini answer"})
        self.assertEqual(hybrid.last_brain, "gemini")
        self.assertEqual(hybrid.fallback_count, 1)
        self.assertIn("not a JSON step", hybrid.last_fallback_reason)

    def test_no_checkpoint_falls_back(self):
        gemini = ScriptedProvider(['{"final": "ok"}'])

        def missing():
            raise KodraLocalError("No KodraGPT checkpoint at /x")

        hybrid = HybridProvider(missing, lambda: gemini)
        self.assertEqual(json.loads(hybrid.complete("s", TASK)), {"final": "ok"})
        self.assertFalse(hybrid.has_trained_checkpoint())

    def test_both_fail_reports_both(self):
        def no_gemini():
            raise ProviderError("GEMINI_API_KEY is not set")

        hybrid = HybridProvider(lambda: local("junk"), no_gemini)
        with self.assertRaises(ProviderError) as ctx:
            hybrid.complete("s", TASK)
        self.assertIn("KodraGPT local step failed", str(ctx.exception))
        self.assertIn("GEMINI_API_KEY", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
