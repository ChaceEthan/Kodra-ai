"""Run-lock queue/release tests (torch-free, no pydantic)."""
import os
import sys
import tempfile
import threading
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.providers import ScriptedProvider
from server import agent_api
from server.agent_api import AgentBusyError, run_agent_task


class TestRunLock(unittest.TestCase):
    def test_ask_waits_for_lock_then_runs_and_releases(self):
        with tempfile.TemporaryDirectory() as ws:
            agent_api._run_lock.acquire()
            timer = threading.Timer(0.3, agent_api._run_lock.release)
            timer.start()
            try:
                result = run_agent_task(
                    "explain", "ask", False, 4,
                    ScriptedProvider(['{"final": "done"}']), ws,
                    lock_wait_seconds=5)
            finally:
                timer.join()
            self.assertTrue(result["success"])
            # Lock released even after the queued run.
            self.assertTrue(agent_api._run_lock.acquire(blocking=False))
            agent_api._run_lock.release()

    def test_lock_released_on_provider_error(self):
        class Boom:
            name = "boom"
            is_external = True
            last_brain = None
            provider_mode = "boom"
            def has_trained_checkpoint(self):
                return False
            def complete(self, system_prompt, messages):
                from agent.providers import ProviderError
                raise ProviderError("HTTP 503 high demand")

        with tempfile.TemporaryDirectory() as ws:
            result = run_agent_task("explain", "ask", False, 4, Boom(), ws,
                                    lock_wait_seconds=1)
            self.assertEqual(result["status"], "provider_error")
            self.assertIn("busy", result["message"])
            self.assertTrue(agent_api._run_lock.acquire(blocking=False))
            agent_api._run_lock.release()

    def test_run_mode_still_busy_immediately(self):
        with tempfile.TemporaryDirectory() as ws:
            agent_api._run_lock.acquire()
            try:
                with self.assertRaises(AgentBusyError):
                    run_agent_task("task", "run", False, 4,
                                   ScriptedProvider(['{"final": "x"}']), ws)
            finally:
                agent_api._run_lock.release()


if __name__ == "__main__":
    unittest.main()
