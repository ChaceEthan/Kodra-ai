"""Dashboard Agent Chat logic tests (torch-free).

server/agent_api.py + server/schemas.py are deliberately torch-free so
these run without importing the full backend. ScriptedProvider stands
in for Gemini; a temp dir stands in for the server workspace.
"""
import os
import sys
import tempfile
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.providers import ScriptedProvider
from server.agent_api import (
    effective_max_steps,
    greeting_reply,
    make_approval_callback,
    requires_api_key,
    run_agent_task,
)
from server.schemas import AgentRunReq

CREATE_X = '{"tool": "create_file", "args": {"relative_path": "x.py", "content": "x=1\\n"}}'
FINAL = '{"final": "done"}'


class TestApprovalCallback(unittest.TestCase):
    def test_ask_mode_never_approves(self):
        cb = make_approval_callback("ask", True)
        self.assertFalse(cb("create_file", {}, ""))
        self.assertFalse(cb("edit_file", {}, ""))

    def test_run_mode_requires_explicit_approval(self):
        self.assertFalse(make_approval_callback("run", False)("create_file", {}, ""))
        self.assertTrue(make_approval_callback("run", True)("create_file", {}, ""))

    def test_run_terminal_never_approved_from_web(self):
        cb = make_approval_callback("run", True)
        self.assertFalse(cb("run_terminal", {"command": "ls"}, ""))


class TestAgentRunSchema(unittest.TestCase):
    def test_defaults_are_safe(self):
        req = AgentRunReq(task="explain this repo")
        self.assertEqual(req.mode, "ask")
        self.assertFalse(req.approve_mutations)
        self.assertEqual(req.max_steps, 12)

    def test_bounds(self):
        for kwargs in (
            {"task": ""},
            {"task": "x" * 4001},
            {"task": "x", "mode": "yolo"},
            {"task": "x", "max_steps": 0},
            {"task": "x", "max_steps": 21},
        ):
            with self.assertRaises(Exception, msg=str(kwargs)):
                AgentRunReq(**kwargs)


class TestRunAgentTask(unittest.TestCase):
    def _run(self, responses, mode, approve):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        result = run_agent_task(
            "create x.py", mode, approve, 12,
            ScriptedProvider(responses), tmp.name,
        )
        return result, tmp.name

    def test_ask_mode_denies_mutation(self):
        result, workspace = self._run([CREATE_X, FINAL], "ask", True)
        self.assertFalse(os.path.exists(os.path.join(workspace, "x.py")))
        denied = [s for s in result["steps"] if s.get("status") == "denied"]
        self.assertEqual(len(denied), 1)
        self.assertEqual(result["status"], "completed")

    def test_run_with_approval_creates_file(self):
        result, workspace = self._run([CREATE_X, FINAL], "run", True)
        with open(os.path.join(workspace, "x.py")) as f:
            self.assertEqual(f.read(), "x=1\n")
        self.assertTrue(result["success"])
        self.assertEqual(result["final_answer"], "done")
        self.assertEqual(result["mode"], "run")

    def test_run_without_approval_denies_mutation(self):
        result, workspace = self._run([CREATE_X, FINAL], "run", False)
        self.assertFalse(os.path.exists(os.path.join(workspace, "x.py")))


class TestAuthSplitAndCaps(unittest.TestCase):
    def test_ask_is_public_run_is_protected(self):
        self.assertFalse(requires_api_key("ask"))
        self.assertTrue(requires_api_key("run"))
        self.assertTrue(requires_api_key("anything-else"))

    def test_ask_max_steps_capped_at_8(self):
        self.assertEqual(effective_max_steps("ask", 20), 8)
        self.assertEqual(effective_max_steps("ask", 3), 3)
        self.assertEqual(effective_max_steps("run", 20), 20)


class TestGreetingReply(unittest.TestCase):
    def test_english_greetings(self):
        for text in ["Hi", "hello!", "HEY", "Good morning", "bonjour"]:
            reply = greeting_reply(text)
            self.assertIsNotNone(reply, text)
            self.assertIn("Kodra", reply)

    def test_kinyarwanda_greeting_replies_in_english(self):
        reply = greeting_reply("Muraho!")
        self.assertIsNotNone(reply)
        self.assertIn("Hi! I'm Kodra", reply)
        self.assertNotIn("Muraho", reply)

    def test_small_talk_answers_without_tools(self):
        for text in ["How are you", "how are you doing?",
                     "Hi, how are you", "Muraho, umeze ute",
                     "thank you", "who are you"]:
            reply = greeting_reply(text)
            self.assertIsNotNone(reply, text)
            self.assertIn("Kodra", reply) if "thank" not in text else None

    def test_vague_single_words_clarify_without_tools(self):
        for text in ["What", "why?", "ok", "hmm"]:
            reply = greeting_reply(text)
            self.assertIsNotNone(reply, text)
            self.assertIn("say a bit more", reply)

    def test_real_questions_are_not_greetings(self):
        self.assertIsNotNone(greeting_reply("What ca you do"))
        self.assertIsNotNone(greeting_reply("What can you do?"))
        self.assertIsNone(greeting_reply("How does training work?"))
        self.assertIsNone(greeting_reply("hi, explain the tokenizer please"))
        self.assertIsNone(greeting_reply("hello " + "x" * 40))


if __name__ == "__main__":
    unittest.main()
