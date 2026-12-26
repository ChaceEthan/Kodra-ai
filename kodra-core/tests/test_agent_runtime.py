import os
import sys
import tempfile
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.tool_registry import TOOL_REGISTRY, get_tool, list_tools
from agent.permissions import PermissionPolicy, PermissionDecision
from agent.context import AgentContext
from agent.runtime import AgentRuntime, KODRA_AGENT_RUNTIME_STATUS
from agent.planner import Planner, PlannerError, build_system_prompt
from agent.providers import ScriptedProvider


class TestToolRegistry(unittest.TestCase):
    def test_all_documented_tools_present(self):
        expected = {
            "read_file", "search_files", "search_code", "list_directory",
            "create_file", "edit_file", "apply_patch", "run_tests",
            "run_terminal", "git_status", "git_diff",
        }
        self.assertEqual(set(TOOL_REGISTRY.keys()), expected)

    def test_mutating_flags_correct(self):
        for name in ("read_file", "search_files", "search_code", "list_directory", "git_status", "git_diff"):
            self.assertFalse(get_tool(name).mutating, name)
        for name in ("create_file", "edit_file", "apply_patch", "run_tests", "run_terminal"):
            self.assertTrue(get_tool(name).mutating, name)

    def test_unknown_tool_raises(self):
        with self.assertRaises(KeyError):
            get_tool("delete_everything")

    def test_list_tools(self):
        self.assertEqual(len(list_tools()), len(TOOL_REGISTRY))


class TestPermissionPolicy(unittest.TestCase):
    def test_read_only_always_allowed(self):
        policy = PermissionPolicy(require_approval=True, enable_terminal_tools=False, trained_checkpoint_loaded=False)
        self.assertEqual(policy.decide("read_file", approved=False, autonomous=True), PermissionDecision.ALLOW)

    def test_autonomous_mutation_denied_without_trained_checkpoint(self):
        policy = PermissionPolicy(require_approval=False, enable_terminal_tools=False, trained_checkpoint_loaded=False)
        # Even with require_approval=False and approved=True, autonomous
        # mutation is refused because there is no trained checkpoint.
        self.assertEqual(policy.decide("edit_file", approved=True, autonomous=True), PermissionDecision.DENY)

    def test_autonomous_mutation_allowed_with_trained_checkpoint_and_approval(self):
        policy = PermissionPolicy(require_approval=True, enable_terminal_tools=False, trained_checkpoint_loaded=True)
        self.assertEqual(policy.decide("edit_file", approved=False, autonomous=True), PermissionDecision.REQUIRES_APPROVAL)
        self.assertEqual(policy.decide("edit_file", approved=True, autonomous=True), PermissionDecision.ALLOW)

    def test_human_invoked_mutation_still_needs_approval(self):
        policy = PermissionPolicy(require_approval=True, enable_terminal_tools=False, trained_checkpoint_loaded=False)
        self.assertEqual(policy.decide("create_file", approved=False, autonomous=False), PermissionDecision.REQUIRES_APPROVAL)
        self.assertEqual(policy.decide("create_file", approved=True, autonomous=False), PermissionDecision.ALLOW)

    def test_autonomous_mutation_allowed_with_external_provider_and_approval(self):
        policy = PermissionPolicy(require_approval=True, enable_terminal_tools=False,
                                  trained_checkpoint_loaded=False, external_model_provider=True)
        self.assertEqual(policy.decide("edit_file", approved=False, autonomous=True), PermissionDecision.REQUIRES_APPROVAL)
        self.assertEqual(policy.decide("edit_file", approved=True, autonomous=True), PermissionDecision.ALLOW)

    def test_external_provider_does_not_enable_terminal(self):
        policy = PermissionPolicy(require_approval=False, enable_terminal_tools=False,
                                  trained_checkpoint_loaded=False, external_model_provider=True)
        self.assertEqual(policy.decide("run_terminal", approved=True, autonomous=True), PermissionDecision.DENY)

    def test_terminal_disabled_denies_even_with_approval(self):
        policy = PermissionPolicy(require_approval=True, enable_terminal_tools=False, trained_checkpoint_loaded=True)
        self.assertEqual(policy.decide("run_terminal", approved=True, autonomous=False), PermissionDecision.DENY)

    def test_terminal_enabled_still_requires_approval_regardless_of_require_approval_flag(self):
        policy = PermissionPolicy(require_approval=False, enable_terminal_tools=True, trained_checkpoint_loaded=True)
        self.assertEqual(policy.decide("run_terminal", approved=False, autonomous=False), PermissionDecision.REQUIRES_APPROVAL)
        self.assertEqual(policy.decide("run_terminal", approved=True, autonomous=False), PermissionDecision.ALLOW)


class TestAgentRuntime(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.mkdtemp()
        with open(os.path.join(self.workspace, "a.txt"), "w", encoding="utf-8") as f:
            f.write("hello\n")

    def test_read_only_tool_executes_for_real(self):
        context = AgentContext.build(self.workspace, trained_checkpoint_loaded=False)
        runtime = AgentRuntime(context)
        result = runtime.call_tool("read_file", relative_path="a.txt")
        self.assertEqual(result.status, "ok")
        self.assertIn("hello", result.tool_result.data)

    def test_mutating_tool_denied_when_autonomous_and_untrained(self):
        context = AgentContext.build(self.workspace, trained_checkpoint_loaded=False)
        runtime = AgentRuntime(context)
        result = runtime.call_tool("create_file", autonomous=True, approved=True, relative_path="x.py", content="x=1")
        self.assertEqual(result.status, "denied")
        self.assertFalse(os.path.exists(os.path.join(self.workspace, "x.py")))

    def test_mutating_tool_requires_approval_for_human_call(self):
        context = AgentContext.build(self.workspace, trained_checkpoint_loaded=False)
        runtime = AgentRuntime(context)
        result = runtime.call_tool("create_file", autonomous=False, relative_path="x.py", content="x=1")
        self.assertEqual(result.status, "requires_approval")

    def test_unknown_tool_returns_error_not_exception(self):
        context = AgentContext.build(self.workspace, trained_checkpoint_loaded=False)
        runtime = AgentRuntime(context)
        result = runtime.call_tool("nonexistent_tool")
        self.assertEqual(result.status, "error")

    def test_autonomous_task_without_provider_reports_provider_required(self):
        context = AgentContext.build(self.workspace, trained_checkpoint_loaded=True)
        runtime = AgentRuntime(context)
        result = runtime.run_autonomous_task("fix the bug")
        self.assertEqual(result.status, "provider_required")
        self.assertEqual(KODRA_AGENT_RUNTIME_STATUS, "IMPLEMENTED_PLUGGABLE_PROVIDER")


class TestPlanner(unittest.TestCase):
    def setUp(self):
        self.planner = Planner()

    def test_parses_plain_json_tool_request(self):
        step = self.planner.parse('{"tool": "read_file", "args": {"relative_path": "a.txt"}, "rationale": "check"}')
        self.assertFalse(step.is_final)
        self.assertEqual(step.tool_request.tool_name, "read_file")
        self.assertEqual(step.tool_request.arguments, {"relative_path": "a.txt"})
        self.assertEqual(step.tool_request.rationale, "check")

    def test_parses_fenced_and_prose_wrapped_json(self):
        fenced = self.planner.parse('```json\n{"tool": "git_status", "args": {}}\n```')
        self.assertEqual(fenced.tool_request.tool_name, "git_status")
        prose = self.planner.parse('I will look first. {"tool": "list_directory", "args": {}} done')
        self.assertEqual(prose.tool_request.tool_name, "list_directory")

    def test_parses_final_answer(self):
        step = self.planner.parse('{"final": "All done."}')
        self.assertTrue(step.is_final)
        self.assertEqual(step.final_answer, "All done.")

    def test_placeholder_final_raises_planner_error(self):
        for text in ('{"final": "..."}', '{"final": "…"}', '{"final": "  "}'):
            with self.assertRaises(PlannerError, msg=text):
                self.planner.parse(text)

    def test_unknown_tool_raises_planner_error(self):
        with self.assertRaises(PlannerError):
            self.planner.parse('{"tool": "delete_everything", "args": {}}')

    def test_garbage_and_non_dict_args_raise_planner_error(self):
        with self.assertRaises(PlannerError):
            self.planner.parse("no json here")
        with self.assertRaises(PlannerError):
            self.planner.parse('{"tool": "read_file", "args": ["a.txt"]}')
        with self.assertRaises(PlannerError):
            self.planner.parse("")

    def test_plan_next_step_alias_parses(self):
        step = self.planner.plan_next_step('{"final": "ok"}')
        self.assertEqual(step.final_answer, "ok")

    def test_system_prompt_lists_tools_and_protocol(self):
        prompt = build_system_prompt()
        self.assertIn("read_file", prompt)
        self.assertIn('{"final"', prompt)
        self.assertIn("READ-ONLY", build_system_prompt(read_only=True))


class TestAgentLoop(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.mkdtemp()
        with open(os.path.join(self.workspace, "a.txt"), "w", encoding="utf-8") as f:
            f.write("hello\n")

    def _runtime(self, external=True):
        context = AgentContext.build(self.workspace, trained_checkpoint_loaded=False,
                                     external_model_provider=external)
        return AgentRuntime(context)

    def test_read_then_final_completes_with_transcript(self):
        provider = ScriptedProvider([
            '{"tool": "read_file", "args": {"relative_path": "a.txt"}, "rationale": "look"}',
            '{"final": "a.txt says hello"}',
        ])
        result = self._runtime().run_task("what is in a.txt?", provider)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.final_answer, "a.txt says hello")
        self.assertTrue(any(s["type"] == "observation" and "hello" in s["observation"] for s in result.steps))
        self.assertEqual(result.transcript, result.steps)

    def test_mutating_denied_without_approval_then_final(self):
        provider = ScriptedProvider([
            '{"tool": "create_file", "args": {"relative_path": "x.py", "content": "x=1"}}',
            '{"final": "could not create the file"}',
        ])
        result = self._runtime().run_task("create x.py", provider)  # no approval callback
        self.assertEqual(result.status, "completed")
        self.assertFalse(os.path.exists(os.path.join(self.workspace, "x.py")))
        self.assertTrue(any(s.get("status") == "denied" for s in result.steps))

    def test_mutating_approved_creates_file(self):
        provider = ScriptedProvider([
            '{"tool": "create_file", "args": {"relative_path": "x.py", "content": "x=1\\n"}}',
            '{"final": "created x.py"}',
        ])
        approvals = []
        result = self._runtime().run_task(
            "create x.py", provider,
            approval_callback=lambda tool, args, why: approvals.append(tool) or True)
        self.assertEqual(result.status, "completed")
        self.assertEqual(approvals, ["create_file"])
        with open(os.path.join(self.workspace, "x.py"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "x=1\n")

    def test_planner_error_recovers(self):
        provider = ScriptedProvider(["I think I should read the file first",
                                     '{"final": "recovered"}'])
        result = self._runtime().run_task("task", provider)
        self.assertEqual(result.status, "completed")
        self.assertTrue(any(s["type"] == "planner_error" for s in result.steps))

    def test_max_steps_reached(self):
        provider = ScriptedProvider(['{"tool": "git_status", "args": {}}'] * 5)
        result = self._runtime().run_task("loop forever", provider, max_steps=3)
        self.assertEqual(result.status, "max_steps_reached")
        self.assertEqual(result.files_changed, [])
        self.assertNotIn("--max-steps", result.message)
        self.assertNotIn("Stopped after", result.message)

    def test_audit_exploration_cap_forces_synthesis_report(self):
        # Broad audit: model keeps exploring past the cap instead of
        # editing. Reads past the cap are blocked and a final-only
        # synthesis lists the issues - never 20 burned steps.
        searches = ['{"tool": "search_code", "args": {"pattern": "p%d"}}' % i
                    for i in range(8)]
        provider = ScriptedProvider(searches + [
            '{"final": "Issues found: 1. a.txt: weak. '
            'Fixed: no safe fix applied."}'])
        result = self._runtime().run_task(
            "show me the issues and fix it", provider, max_steps=20,
            exploration_cap=6, approval_callback=lambda *a: True)
        self.assertEqual(result.status, "completed")
        self.assertIn("Issues found:", result.final_answer)
        self.assertLessEqual(len(provider.calls), 10)
        self.assertTrue(any(s.get("status") == "exploration_cap"
                            for s in result.steps))

    def test_audit_cap_then_edit_still_fixes(self):
        searches = ['{"tool": "search_code", "args": {"pattern": "p%d"}}' % i
                    for i in range(6)]
        provider = ScriptedProvider(searches + [
            '{"tool": "edit_file", "args": {"relative_path": "a.txt", '
            '"new_content": "fixed\\n"}}',
            '{"final": "Issues found: 1. a.txt. Fixed: a.txt."}'])
        result = self._runtime().run_task(
            "audit and fix", provider, max_steps=20,
            exploration_cap=6, approval_callback=lambda *a: True)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.files_changed, ["a.txt"])

    def test_fix_max_steps_synthesizes_issues_report(self):
        provider = ScriptedProvider([
            '{"tool": "read_file", "args": {"relative_path": "a.txt"}}',
            '{"tool": "search_code", "args": {"pattern": "hello"}}',
            '{"final": "Issues found: 1. a.txt: hello. '
            'Fixed: no safe fix applied."}'])
        result = self._runtime().run_task(
            "audit and fix", provider, max_steps=2,
            approval_callback=lambda *a: True)
        self.assertEqual(result.status, "completed")
        self.assertIn("Issues found:", result.final_answer)

    def test_repeated_identical_call_corrected_and_not_reexecuted(self):
        read = '{"tool": "read_file", "args": {"relative_path": "a.txt"}}'
        provider = ScriptedProvider([read, read, '{"final": "done"}'])
        result = self._runtime().run_task("fix it", provider, max_steps=10)
        self.assertEqual(result.status, "completed")
        self.assertTrue(any(s.get("status") == "loop_detected"
                            for s in result.steps))
        seen = "\n".join(m["content"] for c in provider.calls
                         for m in c["messages"])
        self.assertIn("LOOP DETECTED", seen)              # 2nd repeat blocked

    def test_exploration_budget_reminder_then_edit(self):
        reads = ['{"tool": "search_code", "args": {"pattern": "p%d"}}' % i
                 for i in range(8)]
        provider = ScriptedProvider(reads + [
            '{"tool": "edit_file", "args": {"relative_path": "a.txt", '
            '"new_content": "fixed\\n"}}',
            '{"final": "edited"}',
        ])
        result = self._runtime().run_task(
            "fix it", provider, max_steps=20,
            approval_callback=lambda *a: True)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.files_changed, ["a.txt"])
        seen = "\n".join(m["content"] for c in provider.calls
                         for m in c["messages"])
        self.assertIn("Exploration budget reached", seen)

    def test_max_steps_after_edit_reports_files_changed(self):
        provider = ScriptedProvider([
            '{"tool": "edit_file", "args": {"relative_path": "a.txt", '
            '"new_content": "fixed\\n"}}',
            '{"tool": "search_code", "args": {"pattern": "x"}}',
            '{"tool": "search_code", "args": {"pattern": "y"}}',
        ])
        result = self._runtime().run_task(
            "fix it", provider, max_steps=3,
            approval_callback=lambda *a: True)
        self.assertEqual(result.status, "max_steps_reached")
        self.assertEqual(result.files_changed, ["a.txt"])
        self.assertIn("changes", result.message)

    def test_provider_error_status(self):
        provider = ScriptedProvider([])  # exhausted immediately
        result = self._runtime().run_task("task", provider)
        self.assertEqual(result.status, "provider_error")

    def test_bad_tool_args_become_observation_not_crash(self):
        provider = ScriptedProvider([
            '{"tool": "read_file", "args": {"wrong_arg": 1}}',
            '{"final": "adapted"}',
        ])
        result = self._runtime().run_task("task", provider)
        self.assertEqual(result.status, "completed")
        self.assertTrue(any(s.get("status") == "error" for s in result.steps))

    def test_ask_prose_reply_is_final_answer(self):
        prose = ("Training runs in kodra-core/training/train.py: it "
                 "tokenizes the corpus, then optimizes KodraGPT with "
                 "AdamW and saves checkpoints each epoch.")
        provider = ScriptedProvider([prose])
        result = self._runtime().run_task(
            "How does training work?", provider, read_only=True)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.final_answer, prose)

    def test_ask_provider_error_after_read_synthesizes_final(self):
        provider = ScriptedProvider([
            '{"tool": "read_file", "args": {"relative_path": "a.txt"}}',
            # next loop step: provider exhausted -> ProviderError,
            # synthesis call consumes the final scripted reply
        ])
        # ScriptedProvider raises when empty; give synthesis a reply by
        # failing once via a wrapper instead.
        from agent.providers import ProviderError

        class Flaky(ScriptedProvider):
            def __init__(self, responses):
                super().__init__(responses)
                self.failed = False

            def complete(self, system_prompt, messages):
                if len(self.calls) == 1 and not self.failed:
                    self.failed = True
                    self.calls.append({"system_prompt": system_prompt,
                                       "messages": messages})
                    raise ProviderError("quota 429")
                return super().complete(system_prompt, messages)

        provider = Flaky([
            '{"tool": "read_file", "args": {"relative_path": "a.txt"}}',
            '{"final": "a.txt says hello, from observations"}',
        ])
        result = self._runtime().run_task(
            "what is in a.txt?", provider, read_only=True)
        self.assertEqual(result.status, "completed")
        self.assertIn("hello", result.final_answer)

    def test_ask_max_steps_synthesizes_final(self):
        provider = ScriptedProvider([
            '{"tool": "read_file", "args": {"relative_path": "a.txt"}}',
            '{"tool": "search_code", "args": {"pattern": "hello"}}',
            '{"final": "synthesized answer"}',
        ])
        result = self._runtime().run_task(
            "what is in a.txt?", provider, max_steps=2, read_only=True)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.final_answer, "synthesized answer")

    def test_read_only_mode_denies_mutation_even_with_approval_callback(self):
        provider = ScriptedProvider([
            '{"tool": "create_file", "args": {"relative_path": "y.py", "content": "y=1"}}',
            '{"final": "read-only, so no"}',
        ])
        result = self._runtime().run_task("create y.py", provider,
                                          approval_callback=lambda *a: True, read_only=True)
        self.assertEqual(result.status, "completed")
        self.assertFalse(os.path.exists(os.path.join(self.workspace, "y.py")))


if __name__ == "__main__":
    unittest.main()
