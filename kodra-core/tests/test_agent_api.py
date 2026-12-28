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
    clean_final_answer,
    effective_max_steps,
    greeting_reply,
    knowledge_reply,
    partial_answer_from_steps,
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
            {"task": "x" * 16001},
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


class TestKnowledgeReply(unittest.TestCase):
    """Ask example prompts must answer without any provider call."""

    EXAMPLES = [
        "How does training work in this project?",
        "Explain the agent loop architecture",
        "Where is the tokenizer implemented?",
        "What is the most important bug or risk in this codebase?",
    ]

    def test_all_example_prompts_answer(self):
        for q in self.EXAMPLES:
            reply = knowledge_reply(q)
            self.assertIsNotNone(reply, q)
            self.assertGreater(len(reply), 200, q)
            for name in ("Gemini", "Groq", "OpenRouter"):
                self.assertNotIn(name, reply, q)

    USER_CHIPS = [
        "How do I use Kodra to build an app or website?",
        "How do I fix a bug in my GitHub repository?",
        "How do I explain code or an error with Kodra?",
        "How do plans, credits and the Kodra API work?",
    ]

    def test_user_facing_chips_answer_without_internals(self):
        for q in self.USER_CHIPS:
            reply = knowledge_reply(q)
            self.assertIsNotNone(reply, q)
            self.assertGreater(len(reply), 200, q)
            for word in ("tokenizer", "checkpoint", "parameter",
                         "Gemini", "OpenRouter"):
                self.assertNotIn(word, reply, q)
        self.assertIn("Fix target", knowledge_reply(self.USER_CHIPS[1]))
        self.assertIn("separate", knowledge_reply(self.USER_CHIPS[3]))

    def test_training_answer_names_stages_and_docs(self):
        reply = knowledge_reply(self.EXAMPLES[0])
        for needle in ("Pretraining", "Instruction tuning",
                       "Tool-calling", "TRAINING.md", "256"):
            self.assertIn(needle, reply)

    def test_real_code_questions_fall_through(self):
        for q in ("How does auth work in server.ts?",
                  "fix the login bug",
                  "Why does checkout fail for Team users?"):
            self.assertIsNone(knowledge_reply(q), q)

    def test_ask_example_never_calls_provider(self):
        # Empty script: any provider call would raise ProviderError.
        provider = ScriptedProvider([])
        with tempfile.TemporaryDirectory() as tmp:
            result = run_agent_task(
                self.EXAMPLES[0], "ask", False, 12, provider, tmp)
        self.assertTrue(result["success"])
        self.assertEqual(result["status"], "completed")
        self.assertIn("Pretraining", result["final_answer"])
        self.assertEqual(provider.calls, [])

    def test_clean_final_answer_drops_provider_names(self):
        text = "Real answer.\n(Note: uses Gemini as its brain.)\nMore."
        cleaned = clean_final_answer(text)
        self.assertNotIn("Gemini", cleaned)
        self.assertIn("Real answer.", cleaned)

    def test_partial_answer_from_observations(self):
        steps = [{"type": "observation", "status": "ok",
                  "observation": "Observation: tool 'read_file' "
                  "status=ok\ndata:\n" + "auth code " * 40}]
        partial = partial_answer_from_steps(steps)
        self.assertIsNotNone(partial)
        self.assertIn("what I found", partial)
        self.assertIsNone(partial_answer_from_steps([]))

    def test_ask_failure_with_observations_returns_partial(self):
        # Provider reads a file, then dies: synthesis also dies.
        # User gets partial findings, not the generic failure.
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.txt"), "w") as f:
                f.write("important auth logic " * 30)
            provider = ScriptedProvider([
                '{"tool": "read_file", "args": '
                '{"relative_path": "a.txt"}}',
            ])
            result = run_agent_task(
                "explain a.txt please", "ask", False, 8, provider, tmp)
        self.assertTrue(result["success"])
        self.assertIn("important auth logic", result["final_answer"])
        self.assertNotIn("couldn't complete", result["final_answer"])


if __name__ == "__main__":
    unittest.main()
