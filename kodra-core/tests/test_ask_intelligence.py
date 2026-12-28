"""Ask intelligence modes (PR #109): Deep Think must genuinely
differ from Auto - two read-only passes, larger budget, bypasses
canned knowledge, 3 credits vs 1, idempotent request ids."""
import os
import sys
import tempfile
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.providers import ScriptedProvider
from server.agent_api import (
    DEEP_ANALYZE_STEPS, deep_analyze_task, deep_verify_task,
    effective_max_steps, normalize_intelligence, run_agent_task,
)
from server.schemas import AgentRunReq
from server.usage_meter import (
    ACTION_CREDITS, ACTION_RESERVE_USD, reserve_transition,
    settle_transition,
)


class RecordingProvider(ScriptedProvider):
    def __init__(self, responses):
        super().__init__(responses)
        self.prompts = []

    def complete(self, system, messages, **kw):
        self.prompts.append(str(messages))
        return super().complete(system, messages, **kw)


class TestAskIntelligence(unittest.TestCase):
    def _run(self, responses, intelligence, task="Explain recursion"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        provider = RecordingProvider(responses)
        result = run_agent_task(
            task, "ask", True, 12, provider, tmp.name,
            intelligence=intelligence)
        return result, provider, tmp.name

    def test_normalize_and_budgets(self):
        self.assertEqual(normalize_intelligence("deep"), "deep")
        self.assertEqual(normalize_intelligence("junk"), "auto")
        self.assertEqual(normalize_intelligence(None), "auto")
        self.assertEqual(effective_max_steps("ask", 12, "auto"), 8)
        self.assertEqual(
            effective_max_steps("ask", 12, "deep"), DEEP_ANALYZE_STEPS)
        self.assertGreater(DEEP_ANALYZE_STEPS, 8)

    def test_auto_single_pass(self):
        result, provider, _ = self._run(
            ['{"final": "auto answer"}'], "auto")
        self.assertTrue(result["success"])
        self.assertEqual(result["final_answer"], "auto answer")
        self.assertEqual(result["reasoning_passes"], 1)
        self.assertEqual(result["intelligence_mode"], "auto")
        self.assertEqual(len(provider.prompts), 1)

    def test_deep_two_passes_analyze_then_verify(self):
        result, provider, _ = self._run(
            ['{"final": "draft answer"}',
             '{"final": "verified answer"}'], "deep")
        self.assertTrue(result["success"])
        self.assertEqual(result["final_answer"], "verified answer")
        self.assertEqual(result["reasoning_passes"], 2)
        self.assertEqual(len(provider.prompts), 2)
        self.assertIn("ANALYSIS PASS", provider.prompts[0])
        self.assertIn("VERIFICATION PASS", provider.prompts[1])
        self.assertIn("draft answer", provider.prompts[1])

    def test_deep_bypasses_canned_knowledge_auto_uses_it(self):
        task = "How do I explain code or an error with Kodra?"
        auto, provider, _ = self._run([], "auto", task=task)
        self.assertTrue(auto["success"])
        self.assertEqual(auto["reasoning_passes"], 0)
        self.assertEqual(len(provider.prompts), 0)
        deep, provider, _ = self._run(
            ['{"final": "deep draft"}', '{"final": "deep final"}'],
            "deep", task=task)
        self.assertEqual(deep["final_answer"], "deep final")
        self.assertEqual(len(provider.prompts), 2)

    def test_deep_stays_read_only(self):
        create = ('{"tool": "create_file", "args": '
                  '{"relative_path": "x.py", "content": "x=1\\n"}}')
        result, _, workspace = self._run(
            [create, '{"final": "draft"}', '{"final": "final"}'],
            "deep", task="create x.py")
        self.assertFalse(os.path.exists(os.path.join(workspace, "x.py")))
        denied = [s for s in result["steps"]
                  if s.get("status") == "denied"]
        self.assertEqual(len(denied), 1)

    def test_deep_verify_failure_returns_analysis(self):
        result, _, _ = self._run(
            ['{"final": "draft only"}'], "deep")
        # ScriptedProvider exhausts -> verify pass fails; draft kept
        # or honest failure, never a fabricated verified answer.
        if result["success"]:
            self.assertEqual(result["final_answer"], "draft only")
            self.assertEqual(result["reasoning_passes"], 1)

    def test_prompts_are_structured(self):
        self.assertIn("plan", deep_analyze_task("q").lower())
        self.assertIn("edge cases", deep_analyze_task("q"))
        self.assertIn("correct any", deep_verify_task("q", "d"))

    def test_schema_and_credits(self):
        req = AgentRunReq(task="hi")
        self.assertEqual(req.intelligence_mode, "auto")
        req = AgentRunReq(task="hi", intelligence_mode="deep",
                          client_request_id="ask-12345678")
        self.assertEqual(req.intelligence_mode, "deep")
        with self.assertRaises(Exception):
            AgentRunReq(task="hi", intelligence_mode="turbo")
        self.assertEqual(ACTION_CREDITS["ask"], 1)
        self.assertEqual(ACTION_CREDITS["ask_deep"], 3)
        self.assertGreater(ACTION_RESERVE_USD["ask_deep"],
                           ACTION_RESERVE_USD["ask"])

    def test_duplicate_request_never_charges_twice(self):
        record = {"id": "u1", "app_plan": "free", "app_usage": {}}
        summary, changed, err = reserve_transition(
            "ask_deep", request_id="ask-dup-1")(record)
        self.assertIsNone(err)
        self.assertEqual(summary["credits_used"], 3)
        # Same id again while reserved: refused, no second charge.
        _, _, err = reserve_transition(
            "ask_deep", request_id="ask-dup-1")(record)
        self.assertIsNotNone(err)
        self.assertEqual(err.status, 409)
        # Refunded failure may retry with same id, charged once.
        settle_transition("ask_deep", 0.0, refund_credits=True,
                          request_id="ask-dup-1")(record)
        summary, _, err = reserve_transition(
            "ask_deep", request_id="ask-dup-1")(record)
        self.assertIsNone(err)
        self.assertEqual(summary["credits_used"], 3)


if __name__ == "__main__":
    unittest.main()
